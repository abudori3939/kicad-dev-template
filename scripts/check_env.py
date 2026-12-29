#!/usr/bin/env python3
"""必要なツールが揃っているか調べる。何も変更しない。

  python3 scripts/check_env.py             すべて調べる
  python3 scripts/check_env.py --phase 3   工程 3 に必要なものだけで合否を決める
  python3 scripts/check_env.py --smoke     最後に小さな回路図で ERC と画像出力も試す
  python3 scripts/check_env.py --json      結果を JSON で出す

終了コード: 0 = 揃っている、1 = 不足がある、2 = 使い方の誤り
"""
import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
with open(os.path.join(ROOT, "scripts", "tools.json"), encoding="utf-8") as f:
    CONF = json.load(f)
SMOKE_SCH = """(kicad_sch (version 20250114) (generator "eeschema") (generator_version "9.0")
 (uuid "11111111-1111-4111-8111-111111111111") (paper "A4") (lib_symbols)
 (text "check_env" (exclude_from_sim no) (at 50 50 0) (effects (font (size 2 2)))
  (uuid "22222222-2222-4222-8222-222222222222"))
 (sheet_instances (path "/" (page "1"))))
"""


def run(*cmd, timeout=60):
    """(成功したか, 出力)。コマンドが無い場合も失敗として返す。"""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)
    return r.returncode == 0, (r.stdout + r.stderr).strip()


def check_python():
    need = tuple(int(x) for x in CONF["python"].split("."))
    return sys.version_info[:2] >= need, platform.python_version() + f"（{CONF['python']} 以上が必要）"


def check_git():
    ok, out = run("git", "--version")
    return ok, out if ok else "見つからない"


def check_git_identity():
    ok = all(run("git", "-C", ROOT, "config", k)[0] for k in ("user.name", "user.email"))
    return ok, "設定済み" if ok else "名前かメールが未設定。コミットできない"


def check_gh():
    if not shutil.which("gh"):
        return False, "見つからない。導入まで PR はブラウザで作る"
    ok, _ = run("gh", "auth", "status")
    return ok, "ログイン済み" if ok else "未ログイン"


def check_kicad():
    ok, out = run("kicad-cli", "version")
    if not ok:
        return False, "kicad-cli が見つからない"
    major = re.match(r"(\d+)\.", out)
    good = bool(major) and int(major[1]) == CONF["kicad_major"]
    return good, out if good else f"{out}（{CONF['kicad_major']} 系が必要。既存の版は勝手に変えない）"


def check_pcbnew():
    ok, out = run(sys.executable, "-c", "import pcbnew; print(pcbnew.Version())")
    good = ok and out.splitlines()[-1].startswith(f"{CONF['kicad_major']}.")
    return good, out.splitlines()[-1] if good else f"{sys.executable} から KiCad {CONF['kicad_major']} の pcbnew を読めない"


def check_libraries():
    v = CONF["kicad_major"]
    missing = []
    for env, sub, probe in (("SYMBOL", "symbols", "Device.kicad_sym"), ("FOOTPRINT", "footprints", "Resistor_SMD.pretty")):
        d = os.environ.get(f"KICAD{v}_{env}_DIR", f"/usr/share/kicad/{sub}")
        if not os.path.exists(os.path.join(d, probe)):
            missing.append(d)
    return not missing, "あり" if not missing else "見つからない: " + ", ".join(missing)


def check_pdftoppm():
    ok = shutil.which("pdftoppm") is not None and shutil.which("pdftotext") is not None
    return ok, "あり" if ok else "pdftoppm / pdftotext が見つからない"


def check_freerouting():
    exe = os.path.join(ROOT, ".tools", "freerouting-" + CONF["freerouting"]["version"], "freerouting-cli")
    ok = os.path.exists(exe)
    return ok, CONF["freerouting"]["version"] if ok else "未導入（scripts/freerouting.py install）"


# (名前, 用途, 必要になる工程, なくても進められるか, 確認)
CHECKS = [
    ("Python", "スクリプト全般", 0, False, check_python),
    ("Git", "変更の記録", 0, False, check_git),
    ("Git の名前とメール", "コミット", 0, False, check_git_identity),
    ("GitHub CLI", "PR の作成", 0, True, check_gh),
    ("KiCad", "作図、検査、出力", 2, False, check_kicad),
    ("KiCad の Python API", "配置と配線", 2, False, check_pcbnew),
    ("KiCad 標準ライブラリ", "シンボルとフットプリント", 2, False, check_libraries),
    ("poppler-utils", "回路図の画像化と文字の重なり検査", 3, False, check_pdftoppm),
    ("Freerouting", "自動配線", 5, False, check_freerouting),
]


def smoke():
    """空に近い回路図で、ERC と PDF、画像の出力を試す。"""
    with tempfile.TemporaryDirectory() as d:
        sch, pdf = os.path.join(d, "t.kicad_sch"), os.path.join(d, "t.pdf")
        with open(sch, "w", encoding="utf-8") as f:
            f.write(SMOKE_SCH)
        for name, cmd, product in (
            ("ERC", ["kicad-cli", "sch", "erc", "--severity-error", "--exit-code-violations", "-o", os.path.join(d, "t.rpt"), sch], "t.rpt"),
            ("PDF 出力", ["kicad-cli", "sch", "export", "pdf", "-o", pdf, sch], "t.pdf"),
            ("画像化", ["pdftoppm", "-r", "50", "-png", "-singlefile", pdf, os.path.join(d, "t")], "t.png"),
        ):
            ok, out = run(*cmd)
            if not ok or not os.path.exists(os.path.join(d, product)):
                return False, f"{name}に失敗: {out[-300:]}"
    return True, "ERC、PDF 出力、画像化が動いた"


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--phase", type=int, choices=range(9), metavar="0-8")
    p.add_argument("--smoke", action="store_true")
    p.add_argument("--json", action="store_true")
    a = p.parse_args()
    rows = []
    for name, use, phase, optional, func in CHECKS:
        ok, detail = func()
        later = a.phase is not None and phase > a.phase
        state = "ok" if ok else "later" if later else "optional" if optional else "missing"
        rows.append({"name": name, "use": use, "phase": phase, "state": state, "detail": detail})
    if a.smoke:
        ok, detail = smoke()
        rows.append({"name": "動作確認", "use": "作図と検査", "phase": 3, "state": "ok" if ok else "missing", "detail": detail})
    if a.json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
    else:
        label = {"ok": "OK      ", "missing": "不足    ", "optional": "推奨    ", "later": "後で必要"}
        for r in rows:
            print(f"[{label[r['state']]}] {r['name']}（工程 {r['phase']} から: {r['use']}） {r['detail']}")
    missing = [r["name"] for r in rows if r["state"] == "missing"]
    if missing and not a.json:
        print("\n不足: " + "、".join(missing) + "\nClaude Code で /setup を実行すると、導入を手伝います。")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
