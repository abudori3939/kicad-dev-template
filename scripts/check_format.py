#!/usr/bin/env python3
"""回路図と基板のファイル形式が、使用中の KiCad の最新形式か調べる。

  python3 scripts/check_format.py [--fix] [ファイル...]   省略時はリポジトリのすべて

古い形式のままだと、KiCad で開いたときに警告が出る。--fix は KiCad 自身に変換させる。
終了コード: 0 = 最新、1 = 古い形式、変換の失敗、または KiCad で開いている
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, ".claude", "hooks"))
from guard_kicad_lock import locked  # noqa: E402

KIND = {".kicad_sch": "sch", ".kicad_pcb": "pcb"}


def version(path):
    with open(path, encoding="utf-8") as f:
        m = re.search(r"\(version\s+(\d+)\)", f.read(500))
    return m[1] if m else None


def projects(path):
    """回路図に記録されたプロジェクト名。変換の前後で変わってはいけない。"""
    with open(path, encoding="utf-8") as f:
        return set(re.findall(r'\(project\s+"([^"]*)"', f.read()))


def latest(path):
    """KiCad が最新形式で保存した内容の (形式番号, 一時ファイル)。元のファイルは変更しない。"""
    src, d = os.path.dirname(os.path.abspath(path)), tempfile.mkdtemp(prefix="kicad_format_")
    # プロジェクトと他のシートも置く。ないと、回路図内のプロジェクト名が空になり、部品番号との対応が失われる
    for f in os.listdir(src):
        if f.endswith((".kicad_pro", ".kicad_sch")):
            shutil.copy(os.path.join(src, f), d)
    tmp = os.path.join(d, os.path.basename(path))
    shutil.copy(path, tmp)
    r = subprocess.run(["kicad-cli", KIND[os.path.splitext(path)[1]], "upgrade", tmp], capture_output=True, text=True)
    ok = r.returncode == 0 and projects(tmp) == projects(path)
    return (version(tmp) if ok else None), tmp


def main(argv):
    fix = "--fix" in argv
    files = [a for a in argv if a != "--fix"]
    if not files:
        out = subprocess.run(["git", "-C", ROOT, "ls-files", "--cached", "--others", "--exclude-standard", "*.kicad_sch", "*.kicad_pcb"], capture_output=True, text=True, check=True).stdout
        files = [os.path.join(ROOT, f) for f in sorted(set(out.splitlines()))]
        files = [f for f in files if os.path.exists(f)]
    bad = 0
    for f in files:
        new, tmp = latest(f)
        old = version(f)
        if new is None:
            state, bad = "KiCad で変換できない", bad + 1
        elif new == old:
            state = "最新"
        elif not fix:
            state, bad = f"古い形式（{new} が最新）。--fix で直せる", bad + 1
        elif locked(f):
            state, bad = "KiCad で開いているため変換しない", bad + 1
        else:
            shutil.copyfile(tmp, f)
            state = f"{new} に変換した"
        shutil.rmtree(os.path.dirname(tmp))
        print(f"{os.path.relpath(f)}: {old} {state}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
