#!/usr/bin/env python3
"""基板を検査する: DRC、回路図との一致、未配線（GND の分断を含む）、線幅。

  python3 scripts/check_board.py <.kicad_pcb> [--config <JSON>]

設定は hardware/checks.json に書く。

  routed            配線工程が終わったら true にする。false の間は未配線を警告にとどめる
  width_exceptions  ネットクラスより細くてよい配線
                    [{"net": "/USB_D+", "min_width": 0.15, "reason": "0.5mm ピッチの IC から引き出すため"}]
"""
import argparse
import collections
import os
import sys
import tempfile

from kicad_common import HARDWARE, cli, load_json, report, violations


def drc(pcb, routed, tmp):
    sch = os.path.splitext(pcb)[0] + ".kicad_sch"
    errors, out = [], os.path.join(tmp, "drc.json")
    if not os.path.exists(sch):
        errors.append(f"{os.path.basename(sch)} がないため、回路図との一致を確認できない")
    code, log = cli("pcb", "drc", "--format", "json", "--severity-all", "--schematic-parity", "--refill-zones", "-o", out, pcb)
    if code or not os.path.exists(out):
        return report("DRC", errors + ["実行できない: " + log.strip()[-300:]])
    # 一致検査に失敗しても、KiCad は不一致 0 件として終わる
    # KiCad の表示言語を設定で固定していると、英語にならないことがある
    failures = ("Failed to fetch schematic netlist", "requires a fully annotated schematic", "ネットリストの取得に失敗", "完全なアノテーションが必要")
    if any(f in log for f in failures):
        errors.append("回路図との一致検査が実行されていない（回路図がないか、部品番号が未確定）")
    d = load_json(out)
    found = d["violations"] + d["schematic_parity"]
    errors += violations(v for v in found if v["severity"] == "error")
    warnings = violations(v for v in found if v["severity"] == "warning")
    open_items = ["未配線 " + v for v in violations(d["unconnected_items"])]
    if routed:
        errors += open_items
    elif open_items:
        warnings.append(f"未配線 {len(open_items)} 件（配線工程の前なので許容）")
    return report("DRC", errors, warnings)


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
