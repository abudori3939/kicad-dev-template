"""検査スクリプトの共通部品。"""
import glob
import json
import os
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HARDWARE = os.path.join(ROOT, "hardware")


def cli(*args):
    """kicad-cli を英語表示で実行し、(終了コード, 出力) を返す。"""
    env = {**os.environ, "LC_ALL": "C", "LANG": "C", "LANGUAGE": "en"}
    r = subprocess.run(["kicad-cli", *args], capture_output=True, text=True, env=env)
    return r.returncode, r.stdout + r.stderr


def report(name, errors, warnings=()):
    """結果を表示し、終了コードを返す。"""
    for w in warnings:
        print(f"  警告: {w}")
    for e in errors:
        print(f"  エラー: {e}")
    print(f"{name}: " + (f"NG（{len(errors)} 件）" if errors else "OK"))
    return 1 if errors else 0


def describe(v):
    return f"{v['type']}: {v['description']}" + "".join(" / " + i["description"] for i in v["items"])


def classify(items, critical, always_error=False):
    """違反を (エラー, 警告) に分ける。critical は、設定で警告に下げられていてもエラーにする。"""
    errors, warnings = [], []
    for v in items:
        if v.get("excluded"):
            if v.get("comment"):
                warnings.append(f"除外済み（{v['comment']}） {describe(v)}")
            else:
                errors.append(f"理由のない除外 {describe(v)}")
        elif always_error or v["severity"] == "error" or v["type"] in critical:
            errors.append(describe(v))
        else:
            warnings.append(describe(v))
    return errors, warnings


def ignored(result, critical):
    """プロジェクトの設定で無効にされた、重要な検査。"""
    keys = sorted(c["key"] for c in result.get("ignored_checks", []) if c["key"] in critical)
    return [f"重要な検査 {k} が、プロジェクトの設定で無効になっている" for k in keys]


def find_project():
    """hardware/ 直下のプロジェクトを (拡張子を除いたパス, 問題の一覧) で返す。なければ (None, [])。"""
    files = [f for ext in ("pro", "sch", "pcb") for f in glob.glob(os.path.join(HARDWARE, "**", "*.kicad_" + ext), recursive=True)
             if not f.startswith(os.path.join(HARDWARE, "lib") + os.sep)]
    if not files:
        return None, []
    projects = [f for f in files if f.endswith(".kicad_pro")]
    if len(projects) != 1 or os.path.dirname(projects[0]) != HARDWARE:
        found = "、".join(os.path.relpath(p, ROOT) for p in projects) or "なし"
        return None, [f"プロジェクトは hardware/ の直下に 1 つだけ置く（見つかった .kicad_pro: {found}）"]
    base = os.path.splitext(projects[0])[0]
    problems = [f"{os.path.relpath(f, ROOT)} はプロジェクトと名前が違うため検査できない" for f in files
                if f.endswith(".kicad_pcb") and f != base + ".kicad_pcb"]
    if not os.path.exists(base + ".kicad_sch"):
        problems.append(f"{os.path.relpath(base, ROOT)}.kicad_sch がない")
    return base, problems


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)
