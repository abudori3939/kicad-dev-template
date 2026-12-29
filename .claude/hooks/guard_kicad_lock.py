#!/usr/bin/env python3
"""人間が KiCad で開いているファイルの上書きと、KiCad の大量の同時起動を止める PreToolUse hook。

KiCad は foo.kicad_sch を開くと、同じ場所に ~foo.kicad_sch.lck を作る。下位シートのロックは作らないので、
同じフォルダか親フォルダで回路図が開かれていれば、下位シートも開いているとみなす。

事故防止が目的で、スクリプト内部からの書き込みまでは分からない。
KiCad ファイルへ書くスクリプトは、書く前に自分で locked() を確認する。
"""
import fnmatch
import glob
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from guard_main import PREFIXES, split_commands, strip_heredocs, strip_prefix  # noqa: E402

KICAD_EXT = (".kicad_sch", ".kicad_pcb", ".kicad_pro", ".kicad_sym", ".kicad_mod")
SKIP_DIRS = {".git", ".tools", "node_modules", "build"}
READERS = {
    "cat", "head", "tail", "less", "more", "grep", "egrep", "fgrep", "rg", "ls", "wc", "diff", "cmp", "stat", "file", "md5sum",
    "sha256sum", "echo", "printf", "jq", "awk", "sort", "uniq", "cut", "tr", "test", "[", "[[", "touch", "mkdir", "cd", "du",
    "basename", "dirname", "realpath", "readlink", "gh", "export", "read", "strings", "tree",
}
COPIERS = {"cp", "install", "rsync", "ln", "mv"}
KICAD = {"kicad-cli", "eeschema", "pcbnew", "freerouting-cli"}
# コード中の、書き込みらしい語
WRITES = re.compile(r"""open\((?:[^()\n]|\([^()\n]*\))*["'](?:[wax]b?\+?|r\+b?|rb\+)["']|write|[Ss]ave|copy|os\.replace|rename|remove|unlink|move|truncate|subprocess|os\.system""")
UNKNOWN = re.compile(r"\$\{[^}]*\}|\$\([^)]*\)|`[^`]*`|\$\w*|`")  # 値の分からない変数やコマンド置換
INTERPRETERS = {"python", "python3", "node", "ruby", "perl", "bash", "sh", "zsh"}
HELP = "KiCad で保存して閉じてもらってください。KiCad が異常終了して残ったロックなら、ユーザーに確認してから削除します。"


def lock_path(path):
    return os.path.join(os.path.dirname(path), "~" + os.path.basename(path) + ".lck")


def locked(path):
    """path を KiCad が開いているか。"""
    path = os.path.abspath(path)
    if not path.endswith(KICAD_EXT):
        return False
    if os.path.exists(lock_path(path)):
        return True
    if path.endswith(".kicad_sch"):
        d = os.path.dirname(path)
        while True:
            if glob.glob(os.path.join(glob.escape(d), "~*.kicad_sch.lck")):
                return True
            if os.path.exists(os.path.join(d, ".git")) or os.path.dirname(d) == d:
                return False
            d = os.path.dirname(d)
    return False


def open_files(root):
    """root 以下で KiCad が開いているファイル。"""
    names = []
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
        names += [os.path.join(d, f) for f in files if f.endswith(KICAD_EXT)]
        names += [os.path.join(d, f[1:-4]) for f in files if f.startswith("~") and f.endswith(".lck") and f[1:-4].endswith(KICAD_EXT)]
    return sorted({n for n in names if locked(n)})


def git(cwd, *args):
    return subprocess.run(["git", "-C", cwd, "-c", "core.quotepath=false", *args], capture_output=True, text=True)


class Blocked(Exception):
    pass


class Guard:
    def __init__(self, project):
        self.root = os.path.realpath(project)
        self.open = open_files(self.root)
        self.text = ""

    def hit(self, files):
        files = sorted(set(files))
        if files:
            raise Blocked("、".join(os.path.relpath(f, self.root) for f in files))

    def directory(self, word, cwd, variables):
        """cd や git -C の行き先。分からなければ元の場所とみなす。"""
        paths = self.expand(word, cwd, variables, guess=False)
        return paths[0] if paths else cwd

    def expand(self, word, cwd, variables, guess=True):
        """単語が指すパスの一覧。

        変数を解決できなければ、分かっている部分（フォルダと名前）で開いているファイルと照らす。
        名前がまったく分からないときは、コマンドが KiCad ファイルに触れている場合だけ、開いているファイルかもしれないとみなす。
        """
        words = [word]
        for name, values in variables.items():
            pattern = re.compile(r"\$(?:%s\b|\{%s\})" % (name, name))
            words = [pattern.sub(lambda _: v, w) for w in words for v in (values if pattern.search(w) else [""])]
        paths = []
        for w in words:
            w = os.path.expanduser(os.path.expandvars(w))
            if "$" in w or "`" in w:
                known = w[:UNKNOWN.search(w).start()]
                name = os.path.basename(UNKNOWN.sub("*", w))
                if guess and name and (name.strip("*") or ".kicad_" in self.text):
                    folder = os.path.realpath(os.path.join(cwd, os.path.dirname(known))) if "/" in known and not glob.has_magic(known) else ""
                    paths += [f for f in self.open if f.startswith(folder.rstrip("/") + "/") and fnmatch.fnmatch(os.path.basename(f), name)]
                continue
            full = os.path.join(cwd, w)
            paths += [os.path.realpath(p) for p in (glob.glob(full) if glob.has_magic(w) else []) or [full]]
        return paths

    def under(self, paths):
        """paths と同じか、その中にある、開いているファイル。"""
        return [f for f in self.open for p in paths if f == p or f.startswith(p.rstrip("/") + "/")]

    def command(self, command, cwd):
        self.text = command
        # python3 - <<EOF のように、標準入力から渡すコード
        if re.search(r"\b(%s)\b[^\n|;]*<<" % "|".join(INTERPRETERS), command):
            kept = set(strip_heredocs(command).splitlines())
            body = "\n".join(line for line in command.splitlines() if line not in kept)
            if WRITES.search(body):
                self.hit(f for f in self.open if os.path.basename(f) in body)
        outputs, variables, previous = [], {}, cwd
        commands = split_commands(command, outputs)
        for i, words in enumerate(commands):
            while words and words[0] in PREFIXES:
                words = words[1:]
            words = strip_prefix(self.assign(words, variables, commands[i + 1] if i + 1 < len(commands) else []))
            words = strip_wrappers(words)
            for n, target in outputs:
                if n == i:
                    self.hit(set(self.expand(target, cwd, variables)) & set(self.open))
            if not words:
                continue
            name, args = os.path.basename(words[0]), words[1:]
            if name == "for" and len(args) > 2 and args[1] == "in":
                variables[args[0]] = args[2:]
            elif name == "cd":
                new = previous if args[-1:] == ["-"] else self.directory(args[-1], cwd, variables) if args else cwd
                cwd, previous = new, cwd
            elif name == "git":
                self.git(args, cwd, variables)
            else:
                self.simple(name, args, cwd, variables, command)

    @staticmethod
    def assign(words, variables, following):
        if words and words[0] in ("export", "local", "declare", "readonly", "typeset"):
            words = [w for w in words[1:] if re.match(r"\w+=", w)]
        while words and (m := re.match(r"(\w+)=(.*)", words[0], re.S)):
            # $(...) の中身は分からない。mktemp なら、開いているファイルではない
            if re.match(r"(\$\(|`)\s*mktemp\b", m[2]) or (m[2] == "$" and following[:1] == ["mktemp"]):
                variables[m[1]] = ["/dev/null/mktemp"]
            else:
                variables[m[1]] = ["${UNKNOWN}" if m[2] == "$" else m[2]]
            words = words[1:]
        return words

    def simple(self, name, args, cwd, variables, command):
        plain = [a for a in args if not a.startswith("-")]
        paths = [p for a in plain for p in self.expand(a, cwd, variables)]
        exact = set(paths) & set(self.open)
        if name == "gh" and plain[:2] == ["pr", "checkout"]:
            self.hit(f for f in self.open if not f.endswith(".kicad_pro"))
        elif name in COPIERS:
            self.copy(name, args, cwd, variables)
        elif name in ("rm", "rmdir", "shred", "unlink"):
            self.hit(self.under(paths))
        elif name == "find":
            self.find(args, cwd, variables)
        elif name == "xargs":
            inner = strip_options(args, {"-I", "-n", "-P", "-L", "-d", "-s", "-a", "-E"})
            if inner and not reads_only(os.path.basename(inner[0]), inner[1:]) and ".kicad_" in command:
                self.hit(self.open)
        elif name == "kicad-cli":
            for i, a in enumerate(args):
                if a in ("-o", "--output") and i + 1 < len(args):
                    self.hit(set(self.expand(args[i + 1], cwd, variables)) & set(self.open))
            if "upgrade" in args or "--save-board" in args:
                self.hit(exact)
        elif name == "dd":
            self.hit({p for a in args if a.startswith("of=") for p in self.expand(a[3:], cwd, variables)} & set(self.open))
        elif name == "eval" or (name in ("bash", "sh", "zsh") and any(re.fullmatch(r"-\w*c", a) for a in args)):
            self.command(" ".join(args) if name == "eval" else plain[0] if plain else "", cwd)
        elif reads_only(name, args):
            return
        elif name in INTERPRETERS:
            # このテンプレートのスクリプトは、書く前に自分でロックを確認する
            own = os.path.join(self.root, "scripts") + os.sep
            if paths and paths[0].startswith(own):
                return
            code = " ".join(args) if any(a in ("-c", "-e") for a in args) else ""
            self.hit(exact | {f for f in self.open if os.path.basename(f) in code and WRITES.search(code)})
        else:
            self.hit(exact)

    def copy(self, name, args, cwd, variables):
        target, rest, i = None, [], 0
        while i < len(args):
            a = args[i]
            if a in ("-t", "--target-directory") and i + 1 < len(args):
                target, i = args[i + 1], i + 1
            elif a.startswith("--target-directory="):
                target = a.split("=", 1)[1]
            elif not a.startswith("-"):
                rest.append(a)
            i += 1
        if target is None:
            if len(rest) < 2:
                return
            target = rest.pop()
        sources = [(p, s.endswith(("/", "/."))) for s in rest for p in self.expand(s, cwd, variables)]
        if name == "mv":
            self.hit(self.under([p for p, _ in sources]))
        for dest in self.expand(target, cwd, variables):
            self.hit({dest} & set(self.open))
            if not os.path.isdir(dest):
                continue
            if name == "rsync" and any(a.startswith("--del") for a in args):
                self.hit(self.under([dest]))
            for src, contents in sources:
                if os.path.isdir(src):
                    # cp は末尾が /. のとき、rsync は / のとき、中身だけをコピーする
                    base = dest if contents else os.path.join(dest, os.path.basename(src))
                    self.hit(f for f in self.under([base]) if os.path.exists(os.path.join(src, os.path.relpath(f, base))))
                else:
                    self.hit({os.path.join(dest, os.path.basename(src))} & set(self.open))

    def find(self, args, cwd, variables):
        action = "-delete" in args
        for flag in ("-exec", "-execdir", "-ok", "-okdir"):
            if flag in args:
                inner = args[args.index(flag) + 1:]
                action |= bool(inner) and not reads_only(os.path.basename(inner[0]), inner[1:])
        if not action:
            return
        starts = []
        for a in args:
            if a.startswith(("-", "!")):
                break
            starts += self.expand(a, cwd, variables)
        names = [args[i + 1] for i, a in enumerate(args[:-1]) if a in ("-name", "-iname")]
        self.hit(f for f in self.under(starts or [cwd]) if not names or any(fnmatch.fnmatch(os.path.basename(f), n) for n in names))

    def git(self, args, cwd, variables):
        while args and args[0].startswith("-"):
            if args[0] == "-C" and len(args) > 1:
                cwd = self.directory(args[1], cwd, variables)
            args = args[2:] if args[0] in ("-C", "-c", "--git-dir", "--work-tree") else args[1:]
        if not args or not os.path.isdir(cwd):
            return
        top = git(cwd, "rev-parse", "--show-toplevel").stdout.strip()
        # .kicad_pro はプロジェクト画面を開いているだけでロックされるので、ここでは見ない
        files = [f for f in self.open if not f.endswith(".kicad_pro") and top and f.startswith(top + os.sep)]
        if not files:
            return
        sub, args = args[0], args[1:]
        paths = args[args.index("--") + 1:] if "--" in args else None
        plain = [a for a in (args[:args.index("--")] if "--" in args else args) if not a.startswith("-")]

        def touched(words):
            return [f for f in self.under([p for w in words for p in self.expand(w, cwd, variables)]) if f in files]

        def differs(ref):
            """ref の内容にすると変わるファイル。リモートにしかないブランチも調べ、分からなければすべて変わるとみなす。"""
            r = git(top, "diff", "--name-only", ref, "--", *files)
            if r.returncode:
                r = git(top, "diff", "--name-only", "origin/" + ref, "--", *files)
            changed = {os.path.join(top, n) for n in r.stdout.splitlines()}
            return files if r.returncode else [f for f in files if f in changed]

        def is_file(word):
            return any(os.path.exists(p) for p in self.expand(word, cwd, variables)) and git(
                top, "rev-parse", "--verify", "-q", word + "^{commit}").returncode != 0

        if sub in ("switch", "checkout"):
            if paths is not None:
                return self.hit(touched(paths))
            new = [i for i, a in enumerate(args) if a in ("-c", "-C", "--create", "--force-create", "-b", "-B", "--orphan")]
            if new:
                refs = [a for a in args[new[0] + 2:] if not a.startswith("-")]
            elif sub == "checkout" and plain and is_file(plain[0]):
                return self.hit(touched(plain))
            elif sub == "checkout" and len(plain) > 1:
                return self.hit(touched(plain[1:]))
            else:
                refs = plain
            if refs:
                self.hit(differs("@{-1}" if refs[0] == "-" else refs[0]))
        elif sub == "restore":
            if "--staged" not in args and "-S" not in args or "--worktree" in args or "-W" in args:
                self.hit(touched(paths or plain))
        elif sub == "reset":
            if {"--hard", "--merge", "--keep"} & set(args):
                self.hit(differs(plain[0] if plain else "HEAD"))
        elif sub == "stash":
            action = plain[0] if plain else "push"
            if action in ("push", "save"):
                self.hit(differs("HEAD"))
            elif action in ("pop", "apply", "branch"):
                self.hit(files)
        elif sub == "merge" and {"--abort", "--quit"} & set(args):
            self.hit(differs("HEAD"))
        elif sub in ("merge", "pull", "rebase", "cherry-pick", "revert", "am"):
            self.hit(files)
        elif sub == "apply":
            if not {"--check", "--stat", "--numstat", "--summary", "--cached"} & set(args):
                self.hit(files)
        elif sub == "mv" or (sub == "rm" and "--cached" not in args):
            self.hit(touched((paths or []) + plain))
        elif sub == "clean" and any(re.fullmatch(r"-\w*f\w*|--force", a) for a in args):
            known = git(top, "ls-files", "--", *files).stdout.splitlines()
            self.hit(f for f in files if os.path.relpath(f, top) not in known)


def strip_options(words, with_value):
    while words and words[0].startswith("-"):
        words = words[2:] if words[0] in with_value else words[1:]
    return words


def strip_wrappers(words):
    """sudo や timeout を読み飛ばし、実際に動くコマンドを返す。"""
    while words and words[0] in ("sudo", "nohup", "nice", "timeout", "stdbuf"):
        wrapper = words[0]
        words = strip_options(words[1:], {"-u", "-g", "-n", "-s", "-k"})
        if wrapper == "timeout":
            words = words[1:]
        words = strip_prefix(words)
    return words


def reads_only(name, args):
    if name == "sed":
        return not any(a.startswith("--in-place") or re.match(r"-[nErsuz]*i", a) for a in args)
    if name == "perl":
        return any(a in ("-n", "-ne", "-v") for a in args) and not any(re.match(r"-(?![MIm])\w*i", a) for a in args)
    return name in READERS


def command_name(text):
    words = strip_wrappers(strip_prefix(text.split()))
    return os.path.basename(words[0]) if words else ""


def parallel_kicad(command):
    """kicad-cli などを、数を制限せずに同時に起動するコマンドか。

    1 つで約 1.5GB 使うため、並べると PC が操作不能になる。scripts/ の検査は自分で順番を待つので対象外。
    """
    for words in split_commands(command):
        words = strip_wrappers(strip_prefix(words))
        name, args = (os.path.basename(words[0]), words[1:]) if words else ("", [])
        mentions = any(re.search(r"\b%s\b" % k, a) for a in args for k in KICAD)
        if mentions and (name == "parallel" or (name == "xargs" and any(a.startswith(("-P", "--max-procs")) for a in args))):
            return True
        if mentions and name in ("bash", "sh", "zsh") and any(re.fullmatch(r"-\w*c", a) for a in args):
            if any(parallel_kicad(a) for a in args if not a.startswith("-")):
                return True
    # 引用符の中と、リダイレクトの & を除いてから、& で裏に回されるコマンドを調べる
    plain = re.sub(r"'[^']*'|\"(?:\\.|[^\"\\])*\"", "q", strip_heredocs(command))
    plain = re.sub(r"\d*>&\d*-?|&>>?|<&\d*", " ", plain.replace("|&", "|"))
    parts = re.split(r"(&&|\|\||[;\n|&()])", plain)
    for i, op in enumerate(parts):
        if op != "&":
            continue
        depth = 0
        for part in reversed(parts[:i]):  # 直前のひとまとまり（括弧の中も含む）をさかのぼる
            depth += (part == ")") - (part == "(")
            if depth < 0 or (depth == 0 and part in (";", "\n", "&")):
                break
            if command_name(part) in KICAD:
                return True
    return False


def main():
    data = json.load(sys.stdin)
    cwd = os.path.realpath(data.get("cwd") or os.getcwd())
    tool_input = data.get("tool_input", {})
    try:
        if data.get("tool_name") == "Bash":
            if parallel_kicad(tool_input.get("command", "")):
                print("KiCad を同時に起動しようとしています。1 つで約 1.5GB 使い、PC が操作不能になります。"
                      "1 つずつ実行するか、順番を待つ scripts/ の検査を使ってください。", file=sys.stderr)
                sys.exit(2)
            guard = Guard(os.environ.get("CLAUDE_PROJECT_DIR", cwd))
            if guard.open:
                guard.command(tool_input.get("command", ""), cwd)
        else:
            path = tool_input.get("file_path")
            if path and locked(os.path.realpath(os.path.join(cwd, path))):
                raise Blocked(os.path.basename(path))
    except Blocked as e:
        print(f"KiCad で開いているファイルを変更しようとしています: {e}\n{HELP}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
