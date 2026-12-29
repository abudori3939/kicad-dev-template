"""hook と環境確認のテスト。実行: python3 -m unittest discover tests"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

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
    def blocked(self, command):
        return self.hook("guard_kicad_lock.py", "Bash", command=command)

    def test_without_lock_everything_passes(self):
        self.assertFalse(self.blocked("cp x hw/a.kicad_sch && git switch main"))
        self.assertFalse(self.hook("guard_kicad_lock.py", "Edit", file_path="hw/a.kicad_sch"))

    def test_open_schematic(self):
        self.touch("hw/~a.kicad_sch.lck")
        self.assertTrue(self.hook("guard_kicad_lock.py", "Edit", file_path=os.path.join(self.dir, "hw/a.kicad_sch")))
        self.assertTrue(self.hook("guard_kicad_lock.py", "Write", file_path="hw/a.kicad_sch"))
        self.assertFalse(self.hook("guard_kicad_lock.py", "Edit", file_path="hw/b.kicad_sch"))
        for c in ("cp /tmp/a.kicad_sch hw/a.kicad_sch", "cp /tmp/a.kicad_sch hw/", "cp /tmp/a.kicad_sch /tmp/b.png hw",
                  "cd hw && sed -i s/a/b/ a.kicad_sch", "mv hw/a.kicad_sch old", "rm -rf hw",
                  "git switch main", "git stash", "git pull"):
            self.assertTrue(self.blocked(c), c)
        for c in ("cp hw/a.kicad_sch /tmp/", "cat hw/a.kicad_sch", "kicad-cli sch erc hw/a.kicad_sch",
                  "sed -n 1p hw/a.kicad_sch", "cp /tmp/b.kicad_sch hw/", "git status", "git switch -c next",
                  "git stash list", "git commit -m 'git pull'"):
            self.assertFalse(self.blocked(c), c)

    def test_project_window_only(self):
        self.touch("hw/~a.kicad_pro.lck")
        self.assertTrue(self.blocked("cp x hw/a.kicad_pro"))
        self.assertFalse(self.blocked("git switch main"))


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

    def check(self, exceptions):
        conf = os.path.join(self.tmp.name, "checks.json")
        with open(conf, "w") as f:
            json.dump({"routed": False, "width_exceptions": exceptions}, f)
        r = subprocess.run([sys.executable, os.path.join(ROOT, "scripts/check_board.py"), self.pcb, "--config", conf], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)  # 回路図がないので DRC は必ず NG
        self.assertIn("一致を確認できない", r.stdout)
        return r.stdout

    def test_width(self):
        self.assertIn("VM: 0.5mm 必要だが、1 本が細い（最小 0.25mm）", self.check([]))
        self.assertIn("線幅: OK", self.check([{"net": "VM", "min_width": 0.25, "reason": "狭い"}]))
        self.assertIn("理由がない", self.check([{"net": "VM", "min_width": 0.25}]))


if __name__ == "__main__":
    unittest.main()
