"""検査スクリプトの共通部品。"""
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


def violations(items):
    return [f"{v['type']}: " + " / ".join(i["description"] for i in v["items"]) for v in items]


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)
