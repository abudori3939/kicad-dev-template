#!/usr/bin/env python3
"""hardware/ のプロジェクトをすべて検査する。CI と PR の前に使う。

  python3 scripts/check_all.py
"""
import os
import subprocess
import sys

import check_parts
from kicad_common import ROOT, find_project


def main():
    base, problems = find_project()
    if problems:
        print("\n".join("エラー: " + p for p in problems))
        return 1
    if base is None:
        print("hardware/ に KiCad プロジェクトはまだない")
        return check_parts.main([]) if check_parts.load() else 0
    jobs = [["check_format.py"], ["check_parts.py"], ["check_schematic.py", base + ".kicad_sch"]]
    if os.path.exists(base + ".kicad_pcb"):
        jobs.append(["check_board.py", base + ".kicad_pcb"])
    running = [(j, subprocess.Popen([sys.executable, os.path.join(ROOT, "scripts", j[0]), *j[1:]],
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)) for j in jobs]
    failed = 0
    for job, p in running:
        out = p.communicate()[0]
        print(f"== {job[0]}\n{out.rstrip()}")
        failed += p.returncode != 0
    print("\n" + (f"NG: {failed} 個の検査で問題がある" if failed else "すべて OK"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
