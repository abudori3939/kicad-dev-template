#!/usr/bin/env python3
"""レビュー用に、回路図の PDF と画像、基板の 3D 画像と銅箔の画像を build/review/ に出す。

  python3 scripts/export_review.py
"""
import os
import shutil
import subprocess
import sys

from kicad_common import ROOT, cli, find_project

OUT = os.path.join(ROOT, "build", "review")


def main():
    shutil.rmtree(OUT, ignore_errors=True)
    os.makedirs(OUT)
    base, problems = find_project()
    if problems:
        print("\n".join("エラー: " + p for p in problems))
        return 1
    failed = False
    if base:
        name = os.path.basename(base)
        if os.path.exists(base + ".kicad_sch"):
            pdf = os.path.join(OUT, name + ".pdf")
            code, log = cli("sch", "export", "pdf", "-o", pdf, base + ".kicad_sch")
            failed |= code != 0
            print(log.strip() if code else pdf)
            if not code:
                subprocess.run(["pdftoppm", "-r", "150", "-png", pdf, os.path.join(OUT, name + "_sch")], check=True)
        if os.path.exists(base + ".kicad_pcb"):
            for side in ("top", "bottom"):
                png = os.path.join(OUT, f"{name}_{side}.png")
                code, log = cli("pcb", "render", "--side", side, "-o", png, base + ".kicad_pcb")
                failed |= code != 0
                print(log.strip() if code else png)
            import pcbnew
            for i in pcbnew.LoadBoard(base + ".kicad_pcb").GetEnabledLayers().CuStack():
                layer = pcbnew.LayerName(i)
                stem = os.path.join(OUT, f"{name}_{layer.replace('.', '_')}")
                code, log = cli("pcb", "export", "pdf", "--mode-single", "--scale", "0", "--layers", layer + ",Edge.Cuts",
                                "-o", stem + ".pdf", base + ".kicad_pcb")
                failed |= code != 0
                if code:
                    print(log.strip())
                else:
                    subprocess.run(["pdftoppm", "-r", "150", "-png", "-singlefile", stem + ".pdf", stem], check=True)
                    os.remove(stem + ".pdf")
                    print(stem + ".png")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
