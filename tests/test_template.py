"""hook と環境確認のテスト。実行: python3 -m unittest discover tests"""
import contextlib
import datetime
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOKS = os.path.join(ROOT, ".claude", "hooks")


class HookCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = os.path.realpath(self.tmp.name)
        self.git("init", "-q", "-b", "main")
        os.makedirs(os.path.join(self.dir, "hw"))
        for n in ("a.kicad_sch", "b.kicad_sch", "a.kicad_pro"):
            self.touch("hw/" + n)
        self.git("add", ".")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "x")
        self.git("switch", "-qc", "work")

    def git(self, *a):
        subprocess.run(["git", "-C", self.dir, *a], check=True, capture_output=True)

    def touch(self, p):
        with open(os.path.join(self.dir, p), "w") as f:
            f.write("x")

    def hook(self, name, tool, **tool_input):
        r = subprocess.run(
            [sys.executable, os.path.join(HOOKS, name)], text=True, capture_output=True,
            input=json.dumps({"cwd": self.dir, "tool_name": tool, "tool_input": tool_input}),
            env={**os.environ, "CLAUDE_PROJECT_DIR": self.dir},
        )
        self.assertIn(r.returncode, (0, 2), r.stderr)
        return r.returncode == 2


class KicadLock(HookCase):
    """a.kicad_sch を KiCad で開いている状態。sub/c.kicad_sch はその下位シート。"""

    def setUp(self):
        super().setUp()
        os.makedirs(os.path.join(self.dir, "hw/sub"))
        os.makedirs(os.path.join(self.dir, "bak/hw"))
        os.makedirs(os.path.join(self.dir, "other"))
        for n in ("hw/a.kicad_pcb", "hw/sub/c.kicad_sch", "bak/hw/a.kicad_sch", "bak/a.kicad_sch", "bak/b.txt", "README.md"):
            self.touch(n)
        self.git("add", ".")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "y")
        self.git("branch", "same")

    def blocked(self, command):
        return self.hook("guard_kicad_lock.py", "Bash", command=command)

    def edit(self, path, tool="Edit"):
        return self.hook("guard_kicad_lock.py", tool, file_path=path)

    def test_without_lock_everything_passes(self):
        self.assertFalse(self.blocked("cp x hw/a.kicad_sch && git switch main && rm -rf hw"))
        self.assertFalse(self.edit("hw/a.kicad_sch"))

    def test_edit(self):
        self.touch("hw/~a.kicad_sch.lck")
        self.assertTrue(self.edit(os.path.join(self.dir, "hw/a.kicad_sch")))
        self.assertTrue(self.edit("hw/a.kicad_sch", "Write"))
        self.assertTrue(self.edit("hw/sub/c.kicad_sch"), "下位シート")
        self.assertFalse(self.edit("hw/a.kicad_pcb"))
        self.assertFalse(self.edit("bak/a.kicad_sch"))

    def test_blocked_commands(self):
        self.touch("hw/~a.kicad_sch.lck")
        for c in ("cp bak/a.kicad_sch hw/a.kicad_sch", "cp bak/a.kicad_sch hw/", "cd hw && sed -i s/a/b/ a.kicad_sch",
                  "cat > hw/a.kicad_sch <<'EOF'\nx\nEOF", "sed s/a/b/ bak/a.kicad_sch > hw/a.kicad_sch", "echo x >> hw/sub/c.kicad_sch",
                  "echo x | tee hw/a.kicad_sch", "rm hw/*.kicad_sch", "cp bak/*.kicad_sch hw/", "sed -i s/a/b/ hw/*.kicad_sch",
                  'for f in hw/*.kicad_sch; do sed -i s/a/b/ "$f"; done', "F=hw/a.kicad_sch; cp bak/a.kicad_sch $F",
                  "cp bak/a.kicad_sch $UNKNOWN_DIR/a.kicad_sch", "mv hw old", "rm -rf hw", "cp -r bak/hw .", "rsync -a bak/hw/ hw/",
                  "cp -t hw bak/a.kicad_sch", "sed -Ei s/a/b/ hw/a.kicad_sch", "perl -0pi -e s/a/b/ hw/a.kicad_sch",
                  "sudo cp bak/a.kicad_sch hw/", "timeout 5 cp bak/a.kicad_sch hw/", "bash -c 'cp bak/a.kicad_sch hw/'",
                  "python3 draw.py hw/a.kicad_sch", "python3 -c \"open('hw/a.kicad_sch','w')\"", "find . -name '*.kicad_sch' -delete",
                  "find hw -name '*.kicad_sch' | xargs sed -i s/a/b/", "gh pr checkout 3", "git checkout nowhere",
                  'S=$(date +%F); cp x "hw/$S.kicad_sch"', 'N=$(ls hw | grep .kicad_sch); cp x "hw/$N"', 'D=$(pwd); cp x "$D/hw/a.kicad_sch"', 'export F=hw/a.kicad_sch; cp x "$F"',
                  "python3 -c \"import subprocess; subprocess.run(['sed','-i','s/a/b/','hw/a.kicad_sch'])\"", "python3 -c \"open('hw/a.kicad_sch','r+')\"",
                  "find hw -name '*.kicad_sch' | while read f; do sed -i s/a/b/ \"$f\"; done",
                  'for f in $(ls hw/*.kicad_sch); do sed -i s/a/b/ "$f"; done', "if true; then F=hw/a.kicad_sch; cp x $F; fi",
                  "python3 - <<'EOF'\nopen('hw/a.kicad_sch','w').write('x')\nEOF", "kicad-cli sch upgrade hw/a.kicad_sch",
                  "git switch main && git switch -c next main", "git checkout -- hw", "git restore .", "git restore hw/a.kicad_sch",
                  "git pull", "git stash pop", "git mv hw old", "git rm hw/a.kicad_sch", "git apply x.patch"):
            self.assertTrue(self.blocked(c), c)

    def test_allowed_commands(self):
        self.touch("hw/~a.kicad_sch.lck")
        for c in ("cp hw/a.kicad_sch /tmp/", "cat hw/a.kicad_sch", "grep x hw/*.kicad_sch > /tmp/x", "sed -n 1p hw/a.kicad_sch",
                  "kicad-cli sch erc -o /tmp/r hw/a.kicad_sch", "kicad-cli sch export pdf -o /tmp/a.pdf hw/a.kicad_sch",
                  'T=$(mktemp -d); rm -rf "$T"', 'T=$(mktemp -d); cp hw/a.kicad_sch "$T"; rm -rf "$T"',
                  "python3 - <<'EOF'\nprint(open('hw/a.kicad_sch').read())\nEOF", 'cd "$X" && cat hw/a.kicad_sch', "gh pr view 3",
                  'D="$(mktemp -d)"; cp hw/a.kicad_sch "$D/"; rm -rf "$D"', 'export D=$(mktemp -d); cp hw/a.kicad_sch "$D"',
                  'for f in hw/*.kicad_sch; do n=$(basename "$f" .kicad_sch); kicad-cli sch export pdf -o "/tmp/$n.pdf" "$f"; done',
                  'S=$(date +%F); cp hw/a.kicad_sch "bak/a-$S.kicad_sch"',
                  'S=$(date +%F); kicad-cli sch export pdf -o /tmp/a.pdf hw/a.kicad_sch && mv /tmp/a.pdf "/tmp/$S.pdf"',
                  "python3 - <<'EOF'\nprint(open('hw/a.kicad_sch').read().replace('a', 'b'))\nEOF", "rm -rf other", "cp bak/b.txt hw/", "find . -name '*.pyc' -delete",
                  "python3 -m unittest discover tests", "git status", "git add hw/a.kicad_sch", "git commit -m 'git pull hw/a.kicad_sch'",
                  "git switch -c next", "git switch same", "git switch -c next same", "git restore --staged README.md",
                  "git checkout -- README.md", "git reset", "git reset HEAD README.md", "git stash show", "git stash list",
                  "git merge --abort", "git -C /tmp switch main", "cp hw/a.kicad_sch other/", "mv other elsewhere"):
            self.assertFalse(self.blocked(c), c)

    def test_git_blocks_only_when_open_files_change(self):
        with open(os.path.join(self.dir, "hw/a.kicad_sch"), "w") as f:
            f.write("changed")
        self.git("switch", "-qc", "changed")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qam", "z")
        self.touch("hw/~a.kicad_sch.lck")
        for c in ("git switch same", "git switch -c next same", "git checkout same", "git reset --hard same", f"git -C {self.dir} switch same"):
            self.assertTrue(self.blocked(c), c)
            self.assertFalse(self.blocked("git switch changed"))
        self.assertFalse(self.blocked("git reset --hard"))

    def test_japanese_name_and_remote_branch(self):
        self.touch("hw/電源.kicad_sch")
        self.git("add", ".")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "z")
        self.git("branch", "before")
        with open(os.path.join(self.dir, "hw/電源.kicad_sch"), "w") as f:
            f.write("changed")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qam", "w")
        self.git("update-ref", "refs/remotes/origin/remoteonly", "before")
        self.git("update-ref", "refs/remotes/origin/samehere", "HEAD")
        self.touch("hw/~電源.kicad_sch.lck")
        for c in ("git switch before", "git checkout remoteonly", "git switch remoteonly"):
            self.assertTrue(self.blocked(c), c)
        self.assertFalse(self.blocked("git checkout samehere"))

    def test_project_window_only(self):
        self.touch("hw/~a.kicad_pro.lck")
        self.assertTrue(self.blocked("cp x hw/a.kicad_pro"))
        self.assertFalse(self.blocked("git switch main"))
        self.assertFalse(self.edit("hw/a.kicad_sch"))


class Load(unittest.TestCase):
    def most_at_once(self, free):
        """6 つのプロセスを同時に始め、同時に動いた最大数を返す。"""
        code = ("import sys, time; sys.path.insert(0, sys.argv[1]); import kicad_common as k; k.SLOTS = sys.argv[2]\n"
                f"k.free_mb = lambda: {free}\n"
                "with k.heavy():\n a = time.time(); time.sleep(0.3); print(a, time.time())")
        with tempfile.TemporaryDirectory() as d:
            jobs = [subprocess.Popen([sys.executable, "-c", code, os.path.join(ROOT, "scripts"), d], stdout=subprocess.PIPE, text=True) for _ in range(6)]
            spans = [tuple(map(float, j.communicate()[0].split())) for j in jobs]
        return max(sum(a <= t < b for a, b in spans) for t, _ in spans)

    def test_heavy_jobs_are_limited_across_processes(self):
        self.assertEqual(self.most_at_once(20000), 2)
        self.assertEqual(self.most_at_once(4000), 1, "メモリの少ない PC")
        self.assertEqual(self.most_at_once(None), 1, "空きメモリが分からない OS")

    @unittest.skipUnless(os.name == "posix", "POSIX のみ")
    def test_slot_is_kept_while_child_survives(self):
        code = ("import sys, subprocess; sys.path.insert(0, sys.argv[1]); import kicad_common as k; k.SLOTS = sys.argv[2]\n"
                "k.free_mb = lambda: 4000\nwith k.heavy() as fds:\n p = subprocess.Popen(['sleep', '30'], pass_fds=fds); print(p.pid, flush=True); p.wait()")
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        import kicad_common as k
        with tempfile.TemporaryDirectory() as d:
            parent = subprocess.Popen([sys.executable, "-c", code, os.path.join(ROOT, "scripts"), d], stdout=subprocess.PIPE, text=True)
            child = int(parent.stdout.readline())
            parent.kill()
            parent.wait()
            parent.stdout.close()
            with open(os.path.join(d, "slot0"), "a") as f:
                self.assertFalse(k.try_lock(f))
                os.kill(child, 9)
                deadline = time.monotonic() + 5
                while not k.try_lock(f):
                    self.assertLess(time.monotonic(), deadline)
                    time.sleep(0.05)

    def test_waits_when_memory_is_short(self):
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        import kicad_common as k
        with tempfile.TemporaryDirectory() as d, unittest.mock.patch.multiple(k, SLOTS=d, WAIT_SECONDS=0.3, free_mb=lambda: 500):
            code, log = k.cli("version")
        self.assertEqual(code, 1)
        self.assertIn("空きメモリ 500MB", log)

    def test_parallel_kicad_is_blocked(self):
        sys.path.insert(0, HOOKS)
        from guard_kicad_lock import parallel_kicad
        for c in ("for f in *.kicad_pcb; do kicad-cli pcb drc $f & done; wait", "ls *.kicad_pcb | xargs -P4 -I{} kicad-cli pcb drc {}",
                  "ls | xargs -P 8 -n1 kicad-cli pcb drc", "(kicad-cli sch erc a.kicad_sch) &",
                  "kicad-cli sch erc a & kicad-cli sch erc b", "bash -c 'kicad-cli sch erc a & kicad-cli sch erc b & wait'",
                  "ls | xargs -P4 -I{} sh -c 'kicad-cli pcb drc {}'"):
            self.assertTrue(parallel_kicad(c), c)
        for c in ("kicad-cli pcb drc a.kicad_pcb > /dev/null 2>&1", "kicad-cli sch erc a.kicad_sch && kicad-cli pcb drc a.kicad_pcb",
                  "python3 scripts/check_all.py & wait", "kicad-cli version &> log", "sleep 1 & wait", "kicad-cli pcb drc a.kicad_pcb |& tee log",
                  'git commit -m "Run kicad-cli in parallel & safely"', 'grep -rn "parallel" scripts | grep kicad-cli',
                  "cat > a.md <<'EOF'\nkicad-cli a & kicad-cli b &\nEOF", "gh pr create --body 'kicad-cli & parallel'"):
            self.assertFalse(parallel_kicad(c), c)


class GuardMain(HookCase):
    def test_main_is_protected(self):
        edit = {"file_path": os.path.join(self.dir, "hw/a.kicad_sch")}
        self.assertFalse(self.hook("guard_main.py", "Edit", **edit))
        self.git("switch", "-q", "main")
        self.assertTrue(self.hook("guard_main.py", "Edit", **edit))
        self.assertTrue(self.hook("guard_main.py", "Bash", command="git commit -m x"))
        self.assertTrue(self.hook("guard_main.py", "Bash", command="gh pr merge 1"))


class CheckEnv(unittest.TestCase):
    def check(self, *args, path):
        r = subprocess.run([sys.executable, os.path.join(ROOT, "scripts/check_env.py"), "--json", *args],
                           text=True, capture_output=True, env={**os.environ, "PATH": path})
        return r.returncode, {x["name"]: x["state"] for x in json.loads(r.stdout)}

    def test_empty_machine(self):
        with tempfile.TemporaryDirectory() as empty:
            code, s = self.check(path=empty)
            self.assertEqual((code, s["Git"], s["KiCad"], s["GitHub CLI"]), (1, "missing", "missing", "optional"))

    def test_wrong_kicad_and_phase(self):
        with tempfile.TemporaryDirectory() as d:
            fake = os.path.join(d, "kicad-cli")
            with open(fake, "w") as f:
                f.write("#!/bin/sh\necho 9.0.8\n")
            os.chmod(fake, 0o755)
            path = d + os.pathsep + os.environ["PATH"]
            self.assertEqual(self.check(path=path)[1]["KiCad"], "missing")
            self.assertEqual(self.check("--phase", "1", path=path)[1]["KiCad"], "later")


class Freerouting(unittest.TestCase):
    def test_telemetry_cannot_be_enabled(self):
        with tempfile.TemporaryDirectory() as d:
            code = (
                "import sys; sys.path.insert(0, sys.argv[1]); import freerouting as f, os\n"
                "f.EXE = sys.argv[2] + '/exe'; f.USER_DATA = sys.argv[2] + '/u'\n"
                "open(f.EXE, 'w').write('#!/bin/sh\\necho \"$@\"\\n'); os.chmod(f.EXE, 0o755)\n"
                "sys.exit(f.main(['run', '--'] + sys.argv[3:]))"
            )
            def run(*a):
                return subprocess.run([sys.executable, "-c", code, os.path.join(ROOT, "scripts"), d, *a], text=True, capture_output=True)
            self.assertIn("disable_analytics=true", run("--help").stdout)
            with open(os.path.join(d, "u", "freerouting.json")) as f:
                conf = json.load(f)
            self.assertFalse(conf["profile"]["allow_telemetry"])
            self.assertTrue(conf["profile"]["id"] and conf["version"])
            self.assertTrue(conf["usage_and_diagnostic_data"]["disable_analytics"])
            self.assertEqual(run("--usage_and_diagnostic_data.disable_analytics=false").returncode, 1)



class Format(unittest.TestCase):
    def test_old_format_is_found_and_fixed(self):
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        from check_env import SMOKE_SCH
        with tempfile.TemporaryDirectory() as d:
            f, lock = os.path.join(d, "a.kicad_sch"), os.path.join(d, "~a.kicad_sch.lck")
            with open(f, "w") as h:
                h.write(SMOKE_SCH)
            run = lambda *a: subprocess.run([sys.executable, os.path.join(ROOT, "scripts/check_format.py"), *a, f], capture_output=True).returncode
            self.assertEqual(run(), 1)
            open(lock, "w").close()
            self.assertEqual(run("--fix"), 1)
            os.remove(lock)
            self.assertEqual((run(), run("--fix"), run()), (1, 0, 0))

    def test_project_name_is_kept(self):
        sample = """(kicad_sch (version 20250114) (generator "eeschema") (generator_version "9.0")
 (uuid "11111111-1111-4111-8111-111111111111") (paper "A4")
 (lib_symbols (symbol "x:R" (in_bom yes) (on_board yes)))
 (symbol (lib_id "x:R") (at 50 50 0) (unit 1) (in_bom yes) (on_board yes) (dnp no)
  (uuid "33333333-3333-4333-8333-333333333333")
  (property "Reference" "R1" (at 50 50 0)) (property "Value" "1k" (at 50 52 0))
  (instances (project "a" (path "/11111111-1111-4111-8111-111111111111" (reference "R1") (unit 1)))))
 (sheet_instances (path "/" (page "1"))))"""
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "a.kicad_sch")
            for path, text in ((f, sample), (os.path.join(d, "a.kicad_pro"), "{}")):
                with open(path, "w") as h:
                    h.write(text)
            r = subprocess.run([sys.executable, os.path.join(ROOT, "scripts/check_format.py"), "--fix", f], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            with open(f) as h:
                self.assertIn('(project "a"', h.read())



class Connections(unittest.TestCase):
    NETS = {"/pwr/VIN": {"U1.1", "C1.1"}, "GND": {"U1.2", "C1.2"}, "Net-(U1-FB)": {"U1.3", "R1.1"}, "unconnected-(U1-PG-Pad4)": {"U1.4"}}
    WANT = {"nets": {"VIN": ["U1.1", "C1.1"], "GND": ["U1.2", "C1.2"], "~fb": ["U1.3", "R1.1"]}, "no_connect": ["U1.4"]}

    def compare(self, nets=None, want_nets=None):
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        from check_schematic import compare
        return " | ".join(compare({**self.WANT, "nets": want_nets or self.WANT["nets"]}, nets or self.NETS))

    def test_match(self):
        self.assertEqual(self.compare(), "")

    def test_differences(self):
        n = self.NETS
        self.assertIn("分かれている", self.compare({**n, "GND": {"U1.2"}, "X": {"C1.2"}}))
        self.assertIn("意図にないピンがつながっている", self.compare({"VIN": {"U1.1", "C1.1", "U1.2", "C1.2"}, "Net-(U1-FB)": n["Net-(U1-FB)"], "unconnected-(x)": {"U1.4"}}))
        self.assertIn("回路図にないピン R1.1", self.compare({**n, "Net-(U1-FB)": {"U1.3"}}))
        self.assertIn("回路図での名前", self.compare({**{k: v for k, v in n.items() if k != "GND"}, "GNDA": n["GND"]}))
        self.assertIn("R9.1（A）が意図に", self.compare({**n, "A": {"R9.1", "R9.2"}}))
        self.assertIn("未接続のはず", self.compare({**n, "unconnected-(U1-PG-Pad4)": set(), "PG": {"U1.4", "R9.1"}}))
        self.assertIn("両方にある", self.compare(want_nets={**self.WANT["nets"], "Y": ["U1.1"]}))


class Board(unittest.TestCase):
    """0.5mm のクラスに、0.25mm の配線を 1 本置いた基板。回路図は置かない。"""

    def setUp(self):
        import pcbnew
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.pcb = os.path.join(self.tmp.name, "b.kicad_pcb")
        b = pcbnew.CreateEmptyBoard()
        net = pcbnew.NETINFO_ITEM(b, "VM")
        b.Add(net)
        for y, w in ((10, 0.5), (20, 0.25)):
            t = pcbnew.PCB_TRACK(b)
            t.SetStart(pcbnew.VECTOR2I_MM(10, y))
            t.SetEnd(pcbnew.VECTOR2I_MM(30, y))
            t.SetWidth(pcbnew.FromMM(w))
            t.SetNet(net)
            b.Add(t)
        b.Save(self.pcb)
        with open(os.path.join(self.tmp.name, "b.kicad_pro"), "w") as f:
            json.dump({"net_settings": {"classes": [{"name": "Default", "track_width": 0.5, "priority": 2147483647}]}}, f)

    def widths(self, exceptions):
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        import check_board
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            check_board.widths(self.pcb, exceptions)
        return out.getvalue()

    def test_width(self):
        self.assertIn("VM: 0.5mm 必要だが、1 本が細い（最小 0.25mm）", self.widths([]))
        self.assertIn("線幅: OK", self.widths([{"net": "VM", "min_width": 0.25, "reason": "狭い"}]))
        self.assertIn("理由がない", self.widths([{"net": "VM", "min_width": 0.25}]))

    def test_without_schematic(self):
        conf = os.path.join(self.tmp.name, "checks.json")
        with open(conf, "w") as f:
            json.dump({"routed": False, "width_exceptions": []}, f)
        r = subprocess.run([sys.executable, os.path.join(ROOT, "scripts/check_board.py"), self.pcb, "--config", conf], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("一致を確認できない", r.stdout)


class Vertical(unittest.TestCase):
    def test_overlap_direction(self):
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        import check_schematic as c
        def hits(*boxes):
            page = "".join('<word xMin="%s" yMin="%s" xMax="%s" yMax="%s">%s</word>' % (*b[:4], b[4] if len(b) > 4 else "LONG") for b in boxes)
            with unittest.mock.patch.object(c.subprocess, "run", return_value=unittest.mock.Mock(stdout=f"<page>{page}</page>")):
                return len(c.overlaps("x"))
        self.assertEqual(hits((0, 0, 30, 9), (0, 7, 30, 16)), 0, "横書きの行間")
        self.assertEqual(hits((0, 0, 9, 30), (7, 0, 16, 30)), 0, "縦書きの行間")
        self.assertEqual(hits((0, 0, 30, 9), (20, 1, 50, 10)), 1)
        self.assertEqual(hits((0, 0, 9, 30), (1, 20, 10, 50)), 1)
        self.assertEqual(hits((0, 0, 7, 9, "IN1"), (0, 7, 7, 16, "IN2")), 0, "横書きの短い文字の行間")
        self.assertEqual(hits((0, 0, 7, 9, "IN1"), (2, 1, 9, 10, "IN2")), 1)


class Projects(unittest.TestCase):
    def check(self, *files):
        import kicad_common as k
        with tempfile.TemporaryDirectory() as d:
            for f in files:
                os.makedirs(os.path.dirname(os.path.join(d, f)) or d, exist_ok=True)
                open(os.path.join(d, f), "w").close()
            with unittest.mock.patch.object(k, "HARDWARE", d):
                base, problems = k.find_project()
                return base and os.path.basename(base), len(problems)

    def test_layouts(self):
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        self.assertEqual(self.check("lib/x.kicad_sch"), (None, 0))
        self.assertEqual(self.check("m.kicad_pro", "m.kicad_sch", "m.kicad_pcb", "sub/power.kicad_sch"), ("m", 0))
        self.assertEqual(self.check("motor/m.kicad_pro", "motor/m.kicad_sch"), (None, 1))
        self.assertEqual(self.check("m.kicad_pro", "m.kicad_sch", "board.kicad_pcb"), ("m", 1))
        self.assertEqual(self.check("m.kicad_sch"), (None, 1))


DEMO = "/usr/share/kicad/demos/pic_programmer"


@unittest.skipUnless(os.path.isdir(DEMO), "KiCad のデモがない")
class BrokenBoards(unittest.TestCase):
    """正しい基板を 1 か所ずつ壊し、検出できるか調べる。"""

    def drc(self, change=None, rules=None, project=None, routed=True):
        import pcbnew
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        import check_board
        with tempfile.TemporaryDirectory() as tmp:
            d = os.path.join(tmp, "p")
            shutil.copytree(DEMO, d)
            pcb = os.path.join(d, "pic_programmer.kicad_pcb")
            if change:
                b = pcbnew.LoadBoard(pcb)
                change(b)
                b.Save(pcb)
            if rules:
                with open(os.path.join(d, "pic_programmer.kicad_dru"), "w") as f:
                    f.write(rules)
            if project:
                path = os.path.join(d, "pic_programmer.kicad_pro")
                with open(path) as f:
                    conf = json.load(f)
                project(conf["board"]["design_settings"])
                with open(path, "w") as f:
                    json.dump(conf, f)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = check_board.drc(pcb, routed, tempfile.mkdtemp(dir=tmp))
            return code, out.getvalue()

    GOOD_RULES = '(version 1)\n(rule "a" (constraint track_width (min 0.1mm)))\n'

    def assertErrors(self, out, *patterns):
        for p in patterns:
            self.assertRegex(out, "(?m)^  エラー: .*" + p)

    def test_good_board(self):
        code, out = self.drc(rules=self.GOOD_RULES)
        self.assertEqual(code, 0, out)

    def test_routed_board_defects(self):
        """部品の欠落、塗り忘れ、括弧の足りないルール、短絡検査の無効化。"""
        def change(b):
            b.Delete(b.FindFootprintByReference("C9"))
            for z in b.Zones():
                z.UnFill()

        def off(settings):
            settings["rule_severities"]["shorting_items"] = "ignore"
        code, out = self.drc(change, self.GOOD_RULES[:-2] + "\n", off)
        self.assertEqual(code, 1)
        self.assertErrors(out, "missing_footprint.*C9", "銅箔面 GND", "独自の設計ルールが使われていない", "重要な検査 shorting_items")

    def test_small_unfilled_zone_is_not_hidden_by_large_one(self):
        import pcbnew
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        import check_board
        with tempfile.TemporaryDirectory() as tmp:
            old, new = os.path.join(tmp, "old.kicad_pcb"), os.path.join(tmp, "new.kicad_pcb")
            b = pcbnew.LoadBoard(os.path.join(DEMO, "pic_programmer.kicad_pcb"))
            big = max(b.Zones(), key=lambda z: z.GetFilledArea())
            c, r = big.GetBoundingBox().GetCenter(), pcbnew.FromMM(4)
            small = pcbnew.ZONE(b)
            small.SetLayer(big.GetFirstLayer())
            small.SetNet(big.GetNet())
            small.SetAssignedPriority(9)
            small.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_NEVER)
            small.AddPolygon(pcbnew.VECTOR_VECTOR2I([pcbnew.VECTOR2I(c.x + x * r, c.y + y * r) for x, y in ((-1, -1), (1, -1), (1, 1), (-1, 1))]))
            b.Add(small)
            pcbnew.ZONE_FILLER(b).Fill(b.Zones())
            b.Save(new)
            small.UnFill()
            b.Save(old)
            self.assertEqual(check_board.stale_zones(new, new), [])
            self.assertEqual(len(check_board.stale_zones(old, new)), 1)

    def test_unrouted_board_defects(self):
        """配線前のネットの入れ替わりと、条件式を間違えたルール。"""
        def swap(b):
            for t in list(b.GetTracks()):
                b.Delete(t)
            p, q = b.FindFootprintByReference("C1").Pads()
            n = p.GetNet()
            p.SetNet(q.GetNet())
            q.SetNet(n)
        code, out = self.drc(swap, self.GOOD_RULES.replace("(min 0.1mm))", '(min 0.1mm)) (condition "A.Foo ==== 3")'), routed=False)
        self.assertEqual(code, 1)
        self.assertErrors(out, "net_conflict", "独自の設計ルールが使われていない")
        self.assertNotRegex(out, "エラー: .*unconnected_items")


class Rework(unittest.TestCase):
    def test_later_phases_do_not_count(self):
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        import check_all
        with tempfile.TemporaryDirectory() as d:
            os.mkdir(os.path.join(d, "scripts"))
            for name in ("check_format", "check_parts", "check_schematic", "check_board"):
                with open(os.path.join(d, "scripts", name + ".py"), "w") as f:
                    f.write(f"import sys; sys.exit({name!r} in open({os.path.join(d, 'bad')!r}).read())")
            open(os.path.join(d, "b.kicad_pcb"), "w").close()

            def run(phase, bad, routed=False):
                for name, text in (("bad", bad), ("checks.json", json.dumps({"rework_phase": phase, "routed": routed}))):
                    with open(os.path.join(d, name), "w") as f:
                        f.write(text)
                with unittest.mock.patch.multiple(check_all, ROOT=d, HARDWARE=d, find_project=lambda: (os.path.join(d, "b"), [])), contextlib.redirect_stdout(io.StringIO()):
                    return check_all.main()
            for phase, bad, code in ((None, "check_board", 1), (3, "check_board", 0), (3, "check_schematic", 1), (1, "check_schematic", 0),
                                     (1, "check_parts", 1), (4, "check_board", 1), (None, "", 0), (2, "", 1)):
                self.assertEqual(run(phase, bad), code, (phase, bad))
            self.assertEqual((run(1, "", True), run(None, "", True)), (1, 0))

    def test_parts_are_not_compared_in_phase_1(self):
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        import check_parts
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "b.kicad_sch"), "w").close()

            def run(phase):
                with open(os.path.join(d, "checks.json"), "w") as f:
                    json.dump({"rework_phase": phase}, f)
                with unittest.mock.patch.multiple(check_parts, HARDWARE=d, load=lambda: [], find_project=lambda: (os.path.join(d, "b"), []), components=lambda *_: {"R1": {"flags": set()}}), \
                        contextlib.redirect_stdout(io.StringIO()):
                    return check_parts.main([])
            self.assertEqual((run(1), run(3), run(None)), (0, 1, 1))


class OutdatedFootprints(unittest.TestCase):
    def test_only_project_library_is_an_error(self):
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        import check_board
        import kicad_common
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "lib", "own.pretty"))
            with open(os.path.join(d, "fp-lib-table"), "w") as f:
                f.write('(fp_lib_table (lib (name "own") (type "KiCad") (uri "${KIPRJMOD}/lib/own.pretty")))')
            items = [{"type": "lib_footprint_mismatch", "description": text.format(lib), "items": [], **more}
                     for text in ("Footprint 'X' does not match copy in library '{}'", "フットプリント 'X' が、ライブラリ '{}' のコピーと一致しません")
                     for lib, more in (("own", {}), ("Resistor_SMD", {}), ("own", {"excluded": True}))]
            items.append({"type": "lib_footprint_mismatch", "description": "読み取れない文", "items": []})
            with unittest.mock.patch.object(kicad_common, "HARDWARE", d), unittest.mock.patch.object(check_board, "HARDWARE", d):
                self.assertEqual(len(check_board.outdated_footprints(items)), 3)


class Exclusions(unittest.TestCase):
    def test_reason_is_required(self):
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        from kicad_common import classify
        v = {"type": "courtyards_overlap", "description": "d", "items": [], "severity": "error", "excluded": True}
        self.assertEqual([len(x) for x in classify([v], set())], [1, 0])
        self.assertEqual([len(x) for x in classify([{**v, "comment": "意図どおり"}], set())], [0, 1])
        self.assertEqual([len(x) for x in classify([{**v, "excluded": False, "severity": "warning"}], {"courtyards_overlap"})], [1, 0])


class Parts(unittest.TestCase):
    ROW = {"refs": "R1 R2", "mpn": "x", "manufacturer": "x", "lcsc": "C1", "basic": "", "symbol": "Device:R", "footprint": "Resistor_SMD:R_0603_1608Metric",
           "datasheet": "x", "ratings": "x", "usage": "x", "margin": "なし", "alternatives": "なし", "assembly": "JLCPCB", "checked_pages": "1", "stock_checked_on": "2026-01-10"}

    def setUp(self):
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        import check_parts
        self.m = check_parts

    def rows(self, days=None, **change):
        return self.m.check_rows([{**self.ROW, **change}], days, datetime.date(2026, 1, 12))

    def test_rows(self):
        self.assertEqual(self.rows(days=7), [])
        for change in ({"mpn": ""}, {"refs": ""}, {"refs": "R1-R4"}, {"refs": "R1 R1"}, {"lcsc": ""}, {"assembly": "x"}, {"symbol": "Device:NoSuch"},
                       {"footprint": "NoLib:R"}, {"stock_checked_on": "1/10"}, {"stock_checked_on": "2027-01-01"}):
            self.assertEqual(len(self.rows(**change)), 1, change)
        self.assertEqual(len(self.rows(days=1)), 1)
        self.assertEqual(self.rows(assembly="手はんだ", lcsc=""), [])
        self.assertEqual(self.rows(assembly="実装しない", mpn="", lcsc="", stock_checked_on=""), [])

    def test_compare_with_schematic(self):
        part = {"symbol": "Device:R", "footprint": "Resistor_SMD:R_0603_1608Metric", "flags": set(), "pins": {"1": "A", "2": "B"}}
        good = {"R1": part, "R2": part, "H1": {**part, "flags": {"exclude_from_bom"}}}
        compare = lambda parts: self.m.compare([self.ROW], parts)[0]
        self.assertEqual(len(self.m.compare([self.ROW], {**good, "R2": {**part, "pins": {"1": "A"}}})[1]), 1, "ピンのないパッドは警告")
        self.assertEqual(compare(good), [])
        self.assertEqual(len(compare({"R1": part})), 1)
        for change in ({"footprint": "Resistor_SMD:R_0402_1005Metric"}, {"symbol": "Device:C"}, {"flags": {"dnp"}}, {"pins": {"1": "A", "3": "B"}}):
            self.assertEqual(len(compare({**good, "R2": {**part, **change}})), 1, change)
        self.assertEqual(len(compare({**good, "R9": part})), 1)


class UpdateBoard(unittest.TestCase):
    def test_build_update_and_replace(self):
        import pcbnew
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        import check_board
        import kicad_common
        import update_board
        with tempfile.TemporaryDirectory() as tmp:
            d = os.path.join(tmp, "p")
            shutil.copytree(DEMO, d)
            base = os.path.join(d, "pic_programmer")
            with unittest.mock.patch.object(kicad_common, "HARDWARE", d):
                parts = kicad_common.components(base + ".kicad_sch", tmp)
                board = pcbnew.CreateEmptyBoard()
                log, errors = update_board.apply(board, parts)
                self.assertEqual((len(log), errors), (len(parts), []))
                self.assertEqual(update_board.apply(board, parts), ([], []), "2 回目は何も変えない")
                pcbnew.SaveBoard(base + ".kicad_pcb", board, True)
                result, _ = check_board.run_drc(base + ".kicad_pcb", os.path.join(tmp, "d.json"), "--schematic-parity")
                self.assertEqual(result["schematic_parity"], [])
                # 裏面に置いた部品のフットプリントを替えても、位置と向きと面が変わらない
                f = board.FindFootprintByReference("R2")
                f.Flip(f.GetPosition(), pcbnew.FLIP_DIRECTION_TOP_BOTTOM)
                f.SetPosition(pcbnew.VECTOR2I(1000000, 2000000))
                f.SetOrientationDegrees(90)
                before = f.GetPosition().x, f.GetPosition().y, f.GetOrientationDegrees(), f.IsFlipped()
                parts["R2"]["footprint"] = "Resistor_SMD:R_0603_1608Metric"
                del parts["C1"]
                log, errors = update_board.apply(board, parts)
                f = board.FindFootprintByReference("R2")
                self.assertEqual(before, (f.GetPosition().x, f.GetPosition().y, f.GetOrientationDegrees(), f.IsFlipped()))
                self.assertEqual((len(log), len(errors)), (1, 1))
                self.assertIsNotNone(board.FindFootprintByReference("C1"))
                self.assertEqual(len(update_board.apply(board, parts, renew=["R3"])[0]), 1)
                # 旧 R5 を R99 にし、空いた R5 を新しい部品に使う。どちらの順でも、旧 R5 の場所に残るのは R99
                spot = board.FindFootprintByReference("R5").GetPosition()
                new = {**parts["R5"], "path": "/11111111-1111-4111-8111-111111111111"}
                rest = {k: v for k, v in parts.items() if k != "R5"}
                for changed in ({"R5": new, "R99": parts["R5"], **rest}, {"R99": parts["R5"], "R5": new, **rest}):
                    path = os.path.join(tmp, "copy.kicad_pcb")
                    pcbnew.SaveBoard(path, board, True)
                    copy = pcbnew.LoadBoard(path)
                    update_board.apply(copy, changed)
                    self.assertEqual(copy.FindFootprintByReference("R99").GetPosition(), spot)
                    self.assertNotEqual(copy.FindFootprintByReference("R5").GetPosition(), spot)
                update_board.apply(board, parts, delete_extra=True)
                self.assertIsNone(board.FindFootprintByReference("C1"))


class Autoroute(unittest.TestCase):
    @unittest.skipUnless(os.path.isdir(os.path.join(ROOT, ".tools")), "Freerouting が未導入")
    def test_keeps_existing_tracks(self):
        import pcbnew
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        import autoroute
        with tempfile.TemporaryDirectory() as tmp:
            pcb = os.path.join(tmp, "b.kicad_pcb")
            shutil.copy(os.path.join(DEMO, "pic_programmer.kicad_pro"), os.path.join(tmp, "b.kicad_pro"))
            b = pcbnew.LoadBoard(os.path.join(DEMO, "pic_programmer.kicad_pcb"))
            for i, t in enumerate(list(b.GetTracks())):
                if t.GetNetname() in ("GND", "VCC"):
                    t.SetLocked(i % 2 == 0)
                else:
                    b.Delete(t)
            kept = {(autoroute.shape(t), t.IsLocked()) for t in b.GetTracks()}
            pcbnew.SaveBoard(pcb, b, True)
            code, message = autoroute.route(pcb, [], False, 20)
            self.assertEqual(code, 0, message)
            after = {(autoroute.shape(t), t.IsLocked()) for t in pcbnew.LoadBoard(pcb).GetTracks()}
            self.assertLessEqual(kept, after)
            self.assertGreater(len(after), len(kept) + 50)

    @unittest.skipUnless(os.path.isdir(os.path.join(ROOT, ".tools")), "Freerouting が未導入")
    def test_skips_nets_in_several_classes(self):
        import pcbnew
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        import autoroute
        with tempfile.TemporaryDirectory() as tmp:
            pcb = os.path.join(tmp, "b.kicad_pcb")
            with open(os.path.join(DEMO, "pic_programmer.kicad_pro")) as f:
                project = json.load(f)
            net = project["net_settings"]
            net["classes"].append({**next(c for c in net["classes"] if c["name"] == "POWER"), "name": "MOTOR", "priority": 5})
            net["netclass_patterns"] = [{"netclass": "POWER", "pattern": "VCC"}, {"netclass": "MOTOR", "pattern": "VCC"}, {"netclass": "POWER", "pattern": "GND"}]
            with open(os.path.join(tmp, "b.kicad_pro"), "w") as f:
                json.dump(project, f)
            shutil.copy(os.path.join(DEMO, "pic_programmer.kicad_pcb"), pcb)
            b = pcbnew.LoadBoard(pcb)
            for t in list(b.GetTracks()):
                b.Delete(t)
            pcbnew.SaveBoard(pcb, b, True)
            for skip, absent in ((["MOTOR"], {"VCC"}), (["POWER"], {"VCC", "GND"})):
                shutil.copy(pcb, os.path.join(tmp, "c.kicad_pcb"))
                shutil.copy(os.path.join(tmp, "b.kicad_pro"), os.path.join(tmp, "c.kicad_pro"))
                code, message = autoroute.route(os.path.join(tmp, "c.kicad_pcb"), skip, False, 5)
                self.assertEqual(code, 0, message)
                nets = {t.GetNetname() for t in pcbnew.LoadBoard(os.path.join(tmp, "c.kicad_pcb")).GetTracks()}
                self.assertFalse(nets & absent)
                self.assertTrue(nets)


class Fab(unittest.TestCase):
    def test_assembly_files(self):
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        import export_fab
        turn = lambda side, angle: export_fab.jlc_rotation({"Side": side, "Rot": angle}, 0)
        self.assertEqual([turn("top", "-45"), turn("bottom", "0"), turn("bottom", "-45"), turn("bottom", "-135")], [315, 180, 225, 315])
        rows = [{**Parts.ROW, "refs": "U1 U2"}, {**Parts.ROW, "refs": "J1", "assembly": "手はんだ"}, {**Parts.ROW, "refs": "R9", "assembly": "実装しない"}]
        place = [{"Ref": r, "PosX": "1.0", "PosY": "-2.0", "Rot": "270.0", "Side": s} for r, s in (("U1", "top"), ("U2", "bottom"), ("J1", "top"))]
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(export_fab.assembly_files(rows, place, {"U1": 180}, d), [])
            with open(os.path.join(d, "cpl.csv")) as f:
                self.assertEqual(f.read().split()[-2:], ["U1,1.0mm,-2.0mm,Top,90", "U2,1.0mm,-2.0mm,Bottom,270"])
            with open(os.path.join(d, "manual_parts.csv")) as f:
                text = f.read()
            self.assertEqual([line.split(",")[0] for line in text.split("\n")[1:-1]], ["J1"])
            self.assertIn("usage", text.split("\n")[0])
            self.assertEqual(len(export_fab.assembly_files(rows, place[1:], {"J1": 90}, d)), 2)

    def test_check_finds_changed_output(self):
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        import export_fab
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "fab", "A")
            os.makedirs(out)
            for name in ("bom.csv", "gerbers.zip"):
                with open(os.path.join(out, name), "w") as f:
                    f.write(name)
            open(os.path.join(d, "b.kicad_pcb"), "w").close()
            with open(os.path.join(out, "manifest.json"), "w") as f:
                json.dump({"sources": {"x": "1"}, "outputs": export_fab.outputs(out)}, f)

            def check(sources):
                with unittest.mock.patch.multiple(export_fab, ROOT=d, find_project=lambda: (os.path.join(d, "b"), []), sources=lambda _: sources), \
                        unittest.mock.patch.object(sys, "argv", ["x", "A", "--check"]), contextlib.redirect_stdout(io.StringIO()):
                    return export_fab.main()
            self.assertEqual(check({"x": "1"}), 0)
            self.assertEqual(check({"x": "2"}), 1)
            os.mkdir(os.path.join(out, "gerbers"))
            self.assertEqual(check({"x": "1"}), 1)
            os.rmdir(os.path.join(out, "gerbers"))
            os.remove(os.path.join(out, "gerbers.zip"))
            self.assertEqual(check({"x": "1"}), 1)


if __name__ == "__main__":
    unittest.main()
