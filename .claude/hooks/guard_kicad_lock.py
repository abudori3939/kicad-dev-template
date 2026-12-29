#!/usr/bin/env python3
"""人間が KiCad で開いているファイルの上書きを止める PreToolUse hook。

KiCad は foo.kicad_sch を開くと、同じ場所に ~foo.kicad_sch.lck を作る。
事故防止が目的で、スクリプト内部からの書き込みまでは分からない。
KiCad ファイルへ書くスクリプトは、書く前に自分で locked() を確認する。
"""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from guard_main import resolve, split_commands, strip_prefix  # noqa: E402

KICAD_EXT = (".kicad_sch", ".kicad_pcb", ".kicad_pro", ".kicad_sym", ".kicad_mod")
WRITERS = {"cp", "mv", "rm", "tee", "truncate", "install", "rsync", "ln"}
# 作業ツリーのファイルを書き換える git の操作
GIT_TREE = {"switch", "checkout", "restore", "reset", "stash", "merge", "pull", "rebase", "cherry-pick", "revert"}
NEW_BRANCH = {"-c", "-C", "--create", "-b", "-B"}
HELP = "KiCad で保存して閉じてもらってください。KiCad が異常終了して残ったロックなら、ユーザーに確認してから削除します。"


def lock_path(path):
    return os.path.join(os.path.dirname(path), "~" + os.path.basename(path) + ".lck")


def locked(path):
    """path を KiCad が開いているか。"""
    return path.endswith(KICAD_EXT) and os.path.exists(lock_path(path))


def open_files(root):
    """root 以下で KiCad が開いているファイル。"""
    found = []
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x not in (".git", ".tools", "node_modules")]
        for f in files:
            if f.startswith("~") and f.endswith(".lck") and f[1:-4].endswith(KICAD_EXT):
                found.append(os.path.join(d, f[1:-4]))
    return found


def block(names):
    print("KiCad で開いているファイルを変更しようとしています: " + ", ".join(names) + "\n" + HELP, file=sys.stderr)
    sys.exit(2)


def check_bash(command, cwd):
    for words in split_commands(command):
        words = strip_prefix(words)
        if not words:
            continue
        name, args = os.path.basename(words[0]), words[1:]
        if name == "cd" and args:
            cwd = resolve(cwd, args[-1])
        elif name in WRITERS or (name in ("sed", "perl") and any(a.startswith(("-i", "-pi", "--in-place")) for a in args)):
            check_targets(name, args, cwd)
        elif name == "git" and args:
            while args and args[0].startswith("-"):
                args = args[2:] if args[0] in ("-C", "-c") else args[1:]
            if args and args[0] in GIT_TREE and not NEW_BRANCH & set(args) and args[1:2] != ["list"]:
                r = subprocess.run(["git", "-C", cwd, "rev-parse", "--show-toplevel"], capture_output=True, text=True)
                # .kicad_pro はプロジェクト画面を開いているだけでロックされるので、ここでは見ない
                names = [f for f in open_files(r.stdout.strip()) if not f.endswith(".kicad_pro")] if r.returncode == 0 else []
                if names:
                    block([os.path.basename(n) for n in names])


def check_targets(name, args, cwd):
    paths = [resolve(cwd, a) for a in args if not a.startswith("-")]
    if name in ("cp", "install", "rsync", "ln") and len(paths) > 1:
        sources, paths = paths[:-1], paths[-1:]  # コピー元は読むだけ
    else:
        sources = paths[:-1] if name == "mv" else []
    hit = []
    for p in paths:
        if os.path.isdir(p):
            hit += [f for f in (os.path.join(p, os.path.basename(s)) for s in sources) if locked(f)]
            if name == "rm":
                hit += open_files(p)
        elif locked(p):
            hit.append(p)
    if hit:
        block([os.path.basename(h) for h in hit])


def main():
    data = json.load(sys.stdin)
    cwd = data.get("cwd") or os.getcwd()
    tool_input = data.get("tool_input", {})
    if data.get("tool_name") == "Bash":
        check_bash(tool_input.get("command", ""), cwd)
    else:
        path = tool_input.get("file_path")
        if path and locked(resolve(cwd, path)):
            block([os.path.basename(path)])


if __name__ == "__main__":
    main()
