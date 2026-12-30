#!/usr/bin/env python3
"""hardware/ のプロジェクトをすべて検査する。CI と PR の前に使う。

  python3 scripts/check_all.py

前の工程に戻って直している間は、後の工程の成果物が古いので必ず食い違う。hardware/checks.json の rework_phase に
今いる工程（1、3、4）を書くと、それより後の工程の検査は、結果を出すだけで合否に数えない。戻り終えたら null にする。
"""
import os
import subprocess
import sys

import check_parts
from kicad_common import HARDWARE, ROOT, find_project, load_json


def main():
    base, problems = find_project()
    if problems:
        print("\n".join("エラー: " + p for p in problems))
        return 1
    if base is None:
        print("hardware/ に KiCad プロジェクトはまだない")
        return check_parts.main([]) if check_parts.load() else 0
    conf = load_json(os.path.join(HARDWARE, "checks.json"))
    phase = conf.get("rework_phase")
    if phase not in (None, 1, 3, 4):
        print("エラー: hardware/checks.json の rework_phase は 1、3、4、null のどれか")
        return 1
    if phase and conf.get("routed"):
        print("エラー: hardware/checks.json の rework_phase と routed が矛盾している。工程 4 以前を直している間は routed を false に、直し終えたら rework_phase を null にする")
        return 1
    jobs = [["check_format.py"], ["check_parts.py"], ["check_schematic.py", base + ".kicad_sch"]]
    later = {"check_schematic.py": 3, "check_board.py": 4}
    if os.path.exists(base + ".kicad_pcb"):
        jobs.append(["check_board.py", base + ".kicad_pcb"])
    running = [(j, subprocess.Popen([sys.executable, os.path.join(ROOT, "scripts", j[0]), *j[1:]],
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)) for j in jobs]
    failed = 0
    for job, p in running:
        out = p.communicate()[0]
        skipped = phase is not None and later.get(job[0], 0) > phase
        print(f"== {job[0]}{'（後の工程なので合否に数えない）' if skipped else ''}\n{out.rstrip()}")
        failed += p.returncode != 0 and not skipped
    print("\n" + (f"NG: {failed} 個の検査で問題がある" if failed else "すべて OK") + (f"（工程 {phase} に戻って修正中。後の工程は未確認）" if phase else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
