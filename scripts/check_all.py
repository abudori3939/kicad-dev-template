#!/usr/bin/env python3
"""hardware/ のプロジェクトをすべて検査する。CI と PR の前に使う。

  python3 scripts/check_all.py
"""
import glob
import os
import subprocess
import sys

from kicad_common import HARDWARE, ROOT


def main():
    projects = sorted(glob.glob(os.path.join(HARDWARE, "*.kicad_pro")))
    if not projects:
        stray = glob.glob(os.path.join(HARDWARE, "*.kicad_sch")) + glob.glob(os.path.join(HARDWARE, "*.kicad_pcb"))
        print("hardware/ に .kicad_pro がない" if stray else "hardware/ に KiCad プロジェクトはまだない")
        return 1 if stray else 0
    if len(projects) > 1:
        print("hardware/ に置くプロジェクトは 1 つだけにする")
        return 1
    base = os.path.splitext(projects[0])[0]
    if not os.path.exists(base + ".kicad_sch"):
        print(f"{os.path.basename(base)}.kicad_sch がない")
        return 1
    jobs = [["check_format.py"], ["check_schematic.py", base + ".kicad_sch"]]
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
