#!/usr/bin/env python3
"""製造データを fab/<改版>/ に出す。発注は人間が行う。

  python3 scripts/export_fab.py A               出力する
  python3 scripts/export_fab.py A --overwrite   まだ発注していない改版を出し直す
  python3 scripts/export_fab.py A --check       出力した後に、設計と製造データが変わっていないか調べる

出すもの: gerbers.zip（ガーバーとドリル）、bom.csv と cpl.csv（JLCPCB の実装用）、manual_parts.csv（自分で実装する部品）、
<名前>.step、<名前>.pdf、manifest.json（元のコミット、設計と製造データのハッシュ）。

部品の向きは KiCad と JLCPCB で違うことがある。発注画面で向きが違った部品は、hardware/checks.json の
"cpl_rotation": {"U1": 90} に足す角度を書いて出し直す。
"""
import argparse
import csv
import datetime
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

import check_parts
from kicad_common import HARDWARE, ROOT, cli, find_project, load_json

STOCK_DAYS = 7


def git(*args):
    return subprocess.run(["git", "-C", ROOT, *args], capture_output=True, text=True, check=True).stdout.strip()


def digest(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def outputs(out):
    """製造データのハッシュ。"""
    paths = {f: os.path.join(out, f) for f in sorted(os.listdir(out)) if f != "manifest.json"}
    return {f + ("/" if os.path.isdir(p) else ""): "" if os.path.isdir(p) else digest(p) for f, p in paths.items()}


def sources(base):
    """製造データの元になるファイルのハッシュ。"""
    files = [f for f in glob.glob(os.path.join(HARDWARE, "**", "*"), recursive=True)
             if f.endswith((".kicad_sch", ".kicad_pcb", ".kicad_pro", ".kicad_dru")) and not os.path.basename(f).startswith("~")]
    files += [check_parts.CSV, os.path.join(HARDWARE, "checks.json")]
    return {os.path.relpath(f, ROOT): digest(f) for f in sorted(files)}


def write_csv(path, header, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        csv.writer(f, lineterminator="\n").writerows([header, *rows])


def jlc_rotation(place, offset):
    """JLCPCB の実装用の角度。裏面は、裏から見た角度に直す。"""
    angle = float(place["Rot"])
    return ((180 - angle if place["Side"] == "bottom" else angle) + offset) % 360


def assembly_files(rows, placement, rotation, out):
    """BOM、部品座標、自分で実装する部品の一覧を書き、エラーの一覧を返す。"""
    jlc = [r for r in rows if r["assembly"] == "JLCPCB"]
    wanted, placed = {ref for r in jlc for ref in check_parts.refs(r)}, {p["Ref"]: p for p in placement}
    errors = [f"{ref} の座標が出ていない（フットプリントの「位置ファイルから除外」を確認する）" for ref in sorted(wanted - set(placed))]
    errors += [f"cpl_rotation の {ref} は、JLCPCB で実装する部品ではない" for ref in sorted(set(rotation) - wanted)]
    write_csv(os.path.join(out, "bom.csv"), ["Comment", "Designator", "Footprint", "JLCPCB Part #"],
              [[r["mpn"], ",".join(check_parts.refs(r)), r["footprint"].split(":")[-1], r["lcsc"]] for r in jlc])
    write_csv(os.path.join(out, "cpl.csv"), ["Designator", "Mid X", "Mid Y", "Layer", "Rotation"],
              [[ref, placed[ref]["PosX"] + "mm", placed[ref]["PosY"] + "mm", placed[ref]["Side"].capitalize(),
                f"{jlc_rotation(placed[ref], rotation.get(ref, 0)):g}"] for ref in sorted(wanted & set(placed))])
    write_csv(os.path.join(out, "manual_parts.csv"), ["refs", "mpn", "manufacturer", "lcsc", "footprint", "assembly", "usage"],
              [[r[k] for k in ("refs", "mpn", "manufacturer", "lcsc", "footprint", "assembly", "usage")] for r in rows if r["assembly"] in ("手リフロー", "手はんだ")])
    return errors


def export(base, out):
    """out に書き出し、エラーの一覧を返す。"""
    import pcbnew
    pcb, name, plots = base + ".kicad_pcb", os.path.basename(base), os.path.join(out, "gerbers")
    os.makedirs(plots)
    board = pcbnew.LoadBoard(pcb)
    copper = [pcbnew.LayerName(i) for i in board.GetEnabledLayers().CuStack()]
    layers = ",".join([*copper, "F.Mask", "B.Mask", "F.Paste", "B.Paste", "F.Silkscreen", "B.Silkscreen", "Edge.Cuts"])
    pos = os.path.join(out, "pos.csv")
    for args in (["pcb", "export", "gerbers", "--layers", layers, "--subtract-soldermask", "-o", plots + os.sep, pcb],
                 ["pcb", "export", "drill", "--excellon-separate-th", "--generate-map", "--map-format", "gerberx2", "-o", plots + os.sep, pcb],
                 ["pcb", "export", "pos", "--format", "csv", "--units", "mm", "--exclude-dnp", "-o", pos, pcb],
                 ["pcb", "export", "step", "--subst-models", "-o", os.path.join(out, name + ".step"), pcb],
                 ["sch", "export", "pdf", "-o", os.path.join(out, name + ".pdf"), base + ".kicad_sch"]):
        code, log = cli(*args)
        if args[2] == "step" and code and os.path.exists(args[args.index("-o") + 1]):
            print("  警告: 一部の部品の 3D モデルが STEP に入っていない（VRML だけのモデルは変換できない）")
        elif code:
            return [f"{' '.join(args[:3])} に失敗: {log.strip()[-300:]}"]
    files = sorted(os.listdir(plots))
    if len([f for f in files if not f.endswith((".drl", ".gbrjob")) and "drl" not in f]) != len(layers.split(",")):
        return [f"ガーバーの数が層の数と合わない: {', '.join(files)}"]
    with zipfile.ZipFile(os.path.join(out, "gerbers.zip"), "w", zipfile.ZIP_DEFLATED) as z:
        for f in files:
            z.write(os.path.join(plots, f), f)
    shutil.rmtree(plots)
    with open(pos, encoding="utf-8", newline="") as f:
        placement = list(csv.DictReader(f))
    os.remove(pos)
    conf = load_json(os.path.join(HARDWARE, "checks.json"))
    return assembly_files(check_parts.load(), placement, conf.get("cpl_rotation", {}), out)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("revision")
    p.add_argument("--check", action="store_true")
    p.add_argument("--overwrite", action="store_true")
    a = p.parse_args()
    out = os.path.join(ROOT, "fab", a.revision)
    if not re.fullmatch(r"[A-Za-z0-9._-]+", a.revision) or a.revision.startswith("."):
        print("エラー: 改版は英数字で書く（例: A）")
        return 1
    base, problems = find_project()
    if problems or base is None or not os.path.exists(base + ".kicad_pcb"):
        print("\n".join("エラー: " + m for m in problems or ["基板がまだない"]))
        return 1
    if a.check:
        if not os.path.exists(os.path.join(out, "manifest.json")):
            print(f"エラー: fab/{a.revision}/ に製造データがない")
            return 1
        manifest, changed = load_json(os.path.join(out, "manifest.json")), []
        for old, new in ((manifest["sources"], sources(base)), (manifest["outputs"], outputs(out))):
            changed += sorted(f for f in {*old, *new} if f not in old or old.get(f) != new.get(f))
        print("エラー: 出力した後に変わった、消えた、または増えた: " + ", ".join(changed) if changed else "OK: 製造データは今の設計と一致している")
        return 1 if changed else 0
    if git("status", "--porcelain", "--", HARDWARE):
        print("エラー: hardware/ にコミットしていない変更がある。どの設計から出したか分からなくなるので、先にコミットする")
        return 1
    if os.path.exists(out) and not a.overwrite:
        print(f"エラー: fab/{a.revision}/ がすでにある。発注した後なら次の改版にし、まだなら --overwrite を付ける")
        return 1
    conf = load_json(os.path.join(HARDWARE, "checks.json"))
    if not conf["routed"] or conf.get("rework_phase"):
        print("エラー: hardware/checks.json の routed が false か、rework_phase が残っている。配線工程を終えてから出力する")
        return 1
    for check in (["check_parts.py", "--stock-days", str(STOCK_DAYS)], ["check_all.py"]):
        if subprocess.run([sys.executable, os.path.join(ROOT, "scripts", check[0]), *check[1:]]).returncode:
            print("エラー: 検査に通っていないため、出力しない")
            return 1
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with tempfile.TemporaryDirectory(dir=os.path.dirname(out)) as tmp:
        new = os.path.join(tmp, "new")
        errors = export(base, new)
        if errors:
            print("\n".join("エラー: " + e for e in errors))
            return 1
        with open(os.path.join(new, "manifest.json"), "w", encoding="utf-8") as f:
            json.dump({"revision": a.revision, "commit": git("rev-parse", "HEAD"), "date": datetime.date.today().isoformat(),
                       "kicad": cli("version")[1].strip(), "sources": sources(base), "outputs": outputs(new)}, f, ensure_ascii=False, indent=1)
        shutil.rmtree(out, ignore_errors=True)
        os.replace(new, out)
    print(f"fab/{a.revision}/ に出力した: " + "、".join(sorted(os.listdir(out))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
