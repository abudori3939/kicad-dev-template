#!/usr/bin/env python3
"""基板を検査する: DRC、回路図との一致、未配線（GND の分断を含む）、線幅。

  python3 scripts/check_board.py <.kicad_pcb> [--config <JSON>]

設定は hardware/checks.json に書く（rework_phase は check_all.py、cpl_rotation は export_fab.py が使う）。

  routed            配線工程が終わったら true にする。false の間は未配線を警告にとどめる
  width_exceptions  ネットクラスより細くてよい配線
                    [{"net": "/USB_D+", "min_width": 0.15, "reason": "0.5mm ピッチの IC から引き出すため"}]
"""
import argparse
import collections
import concurrent.futures
import os
import re
import shutil
import sys
import tempfile

from kicad_common import HARDWARE, classify, cli, describe, ignored, library_path, load_json, report

# 設定で無効にしたり、警告に下げたりしてはいけない検査
CRITICAL = {
    "shorting_items", "clearance", "tracks_crossing", "zones_intersect", "creepage", "hole_clearance", "hole_to_hole",
    "copper_edge_clearance", "courtyards_overlap", "solder_mask_bridge", "annular_width", "drill_out_of_range", "track_width",
    "unconnected_items", "invalid_outline", "items_not_allowed",
    "missing_footprint", "extra_footprint", "net_conflict", "footprint_symbol_mismatch",
}
# 必ず違反するルール。報告されなければ、.kicad_dru が読まれていない
PROBE = """
(rule "check_dru_probe" (severity error)
  (constraint assertion "A.Type == 'nothing'") (condition "A.Type == 'Footprint'"))
"""


def run_drc(pcb, out, *options):
    """(結果, 出力)。実行できなければ結果は None。"""
    code, log = cli("pcb", "drc", "--format", "json", "--severity-all", "-o", out, *options, pcb)
    return (load_json(out) if code == 0 and os.path.exists(out) else None), log


def check_copy(pcb, tmp):
    """一時コピーで塗り直して保存し、独自ルールの有効性も確かめる。(コピー, DRC の結果) を返す。"""
    base, name = os.path.splitext(pcb)[0], os.path.splitext(os.path.basename(pcb))[0]
    for ext in (".kicad_pcb", ".kicad_pro", ".kicad_dru"):
        if os.path.exists(base + ext):
            shutil.copy(base + ext, os.path.join(tmp, name + ext))
    copy, rules = os.path.join(tmp, name + ".kicad_pcb"), os.path.join(tmp, name + ".kicad_dru")
    if os.path.exists(rules):
        with open(rules, "a", encoding="utf-8") as f:
            f.write(PROBE)
    return copy, run_drc(copy, os.path.join(tmp, "copy.json"), "--refill-zones", "--save-board")[0]


def zone_areas(pcb):
    """{(ネット名, 層, ID): 塗られた面積 mm2}。

    ティアドロップだけは、読み込むたびに ID が変わるので、ネットと層ごとに合計する。
    普通の面まで合計すると、広い GND 面が、小さな放熱用の面の塗り忘れを隠す。
    """
    import pcbnew
    board, areas = pcbnew.LoadBoard(pcb), collections.Counter()
    for z in board.Zones():
        if not z.GetIsRuleArea():
            uuid = "" if z.IsTeardropArea() else z.m_Uuid.AsString()
            for layer in z.GetLayerSet().CuStack():
                areas[(z.GetNetname(), board.GetLayerName(layer), uuid)] += z.GetFilledPolysList(layer).Area() / 1e12
    return areas


def stale_zones(pcb, refilled):
    before, after = zone_areas(pcb), zone_areas(refilled)
    return [f"銅箔面 {net}（{layer}）が古い。KiCad で塗り直して保存する（保存済み {before[net, layer, uuid]:.1f}mm2、塗り直すと {area:.1f}mm2）"
            for (net, layer, uuid), area in sorted(after.items()) if abs(area - before[net, layer, uuid]) > max(0.1, 0.01 * area)]


def outdated_footprints(items):
    """プロジェクトのライブラリと形が違うフットプリント。標準ライブラリは KiCad の版で変わるので、警告のままにする。"""
    errors = []
    for v in items:
        if v["type"] != "lib_footprint_mismatch" or v.get("excluded"):
            continue
        # 説明文は KiCad の表示言語で変わるので、引用符の中だけを見る。読み取れなければ見逃さずにエラーにする
        names = re.findall(r"'([^']+)'", v["description"])
        paths = [os.path.realpath(p) for p in (library_path("fp", n) for n in names) if p]
        if not paths or any(p.startswith(os.path.realpath(HARDWARE) + os.sep) for p in paths):
            errors.append(f"{describe(v)}（ライブラリを直したなら update_board.py --update-footprints で差し替える）")
    return errors


def drc(pcb, routed, tmp):
    base = os.path.splitext(pcb)[0]
    errors, warnings = [], []
    if not os.path.exists(base + ".kicad_sch"):
        errors.append(f"{os.path.basename(base)}.kicad_sch がないため、回路図との一致を確認できない")
    os.mkdir(os.path.join(tmp, "copy"))
    with concurrent.futures.ThreadPoolExecutor() as pool:
        # 製造データは保存済みの状態から作られるので、塗り直す前と後の両方を調べる
        saved = pool.submit(run_drc, pcb, os.path.join(tmp, "saved.json"), "--schematic-parity")
        refilled = pool.submit(run_drc, pcb, os.path.join(tmp, "refilled.json"), "--refill-zones")
        copied = pool.submit(check_copy, pcb, os.path.join(tmp, "copy"))
    (d, log), (d2, log2), (copy, probe) = saved.result(), refilled.result(), copied.result()
    if d is None or d2 is None or probe is None:
        return report("DRC", errors + ["実行できない: " + (log + log2).strip()[-300:]])
    # 一致検査に失敗しても、KiCad は不一致 0 件として終わる
    # KiCad の表示言語を設定で固定していると、英語にならないことがある
    failures = ("Failed to fetch schematic netlist", "requires a fully annotated schematic", "ネットリストの取得に失敗", "完全なアノテーションが必要")
    if any(f in log for f in failures):
        errors.append("回路図との一致検査が実行されていない（回路図がないか、部品番号が未確定）")
    errors += ignored(d, CRITICAL | {"lib_footprint_mismatch"}) + outdated_footprints(d["violations"])
    for items, always in ((d["schematic_parity"], True), (d["violations"] + d2["violations"], False)):
        e, w = classify(items, CRITICAL, always)
        errors += e
        warnings += w
    open_items, w = classify(d["unconnected_items"] + d2["unconnected_items"], CRITICAL, True)
    warnings += w
    if os.path.exists(base + ".kicad_dru"):
        if not re.search(r"\(footprint ", open(pcb, encoding="utf-8").read()):
            warnings.append("部品がないため、.kicad_dru が有効か確認できない")
        elif not any("check_dru_probe" in v["description"] for v in probe["violations"]):
            errors.append(".kicad_dru に誤りがあり、独自の設計ルールが使われていない。KiCad の基板の設定で構文を確認する")
    stale = stale_zones(pcb, copy)
    open_items = list(dict.fromkeys(open_items))
    if routed:
        errors += open_items + stale
    else:
        warnings += stale
        if open_items:
            warnings.append(f"未配線 {len(open_items)} 件（配線工程の前なので許容）")
    return report("DRC", list(dict.fromkeys(errors)), list(dict.fromkeys(warnings)))


def class_width(name, classes):
    """ネットクラスの線幅。複数のクラスに属するときは、優先度の高いものから探す。"""
    names = [n.strip() for n in name.split(",")] + ["Default"]
    for c in sorted((classes[n] for n in names if n in classes), key=lambda c: c.get("priority", 0)):
        if c.get("track_width"):
            return c["track_width"]
    return None


def widths(pcb, exceptions):
    import pcbnew
    errors = [f"width_exceptions に理由がない: {e.get('net')}" for e in exceptions if not e.get("reason")]
    allowed = {e["net"]: e["min_width"] for e in exceptions}
    project = os.path.splitext(pcb)[0] + ".kicad_pro"
    if not os.path.exists(project):
        return report("線幅", [f"{os.path.basename(project)} がないため、ネットクラスが分からない"])
    classes = {c["name"]: c for c in load_json(project).get("net_settings", {}).get("classes", [])}
    if not classes.get("Default", {}).get("track_width"):
        return report("線幅", ["ネットクラスの線幅が設定されていない"])
    thin = collections.defaultdict(list)
    for t in pcbnew.LoadBoard(pcb).GetTracks():
        if t.GetClass() == "PCB_VIA":
            continue
        net, width = t.GetNetname(), pcbnew.ToMM(t.GetWidth())
        need = allowed.get(net, class_width(t.GetNetClassName(), classes))
        if width < need - 1e-6:
            thin[(net, need)].append(width)
    errors += [f"{net}: {need}mm 必要だが、{len(w)} 本が細い（最小 {min(w)}mm）" for (net, need), w in sorted(thin.items())]
    return report("線幅", errors)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("board")
    p.add_argument("--config", default=os.path.join(HARDWARE, "checks.json"))
    a = p.parse_args()
    conf = load_json(a.config)
    with tempfile.TemporaryDirectory() as tmp:
        return max(drc(a.board, conf["routed"], tmp), widths(a.board, conf["width_exceptions"]))


if __name__ == "__main__":
    sys.exit(main())
