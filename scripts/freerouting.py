#!/usr/bin/env python3
"""Freerouting の導入と実行。利用統計の送信を必ず無効にするため、直接ではなくこのスクリプトから使う。

  python3 scripts/freerouting.py install        公式配布元から取得し、チェックサムを照合して .tools/ に置く
  python3 scripts/freerouting.py path           導入済みなら実行ファイルの場所を表示する
  python3 scripts/freerouting.py run -- <引数>  実行する

版の更新確認のため、実行時に GitHub へ通信する（基板データは送らない）。
"""
import hashlib
import json
import os
import platform
import subprocess
import sys
import tarfile
import tempfile
import urllib.request

from kicad_common import heavy

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
with open(os.path.join(ROOT, "scripts", "tools.json"), encoding="utf-8") as f:
    CONF = json.load(f)["freerouting"]
HOME = os.path.join(ROOT, ".tools", "freerouting-" + CONF["version"])
EXE = os.path.join(HOME, "freerouting-cli")
USER_DATA = os.path.join(HOME, "user-data")
# id と version がないと Freerouting が起動に失敗する。id は個人を識別しない固定値にする
OPT_OUT = {
    "version": CONF["version"],
    "profile": {"id": "00000000-0000-0000-0000-000000000000", "email": "", "allow_telemetry": False, "allow_contact": False},
    "usage_and_diagnostic_data": {"disable_analytics": True},
}


def install():
    if os.path.exists(EXE):
        print("導入済み:", EXE)
        return 0
    key = f"{platform.system().lower()}-{platform.machine()}"
    if key not in CONF["files"]:
        print(f"{key} 用の自動導入はありません。https://github.com/freerouting/freerouting/releases を参照してください。", file=sys.stderr)
        return 1
    item = CONF["files"][key]
    url = CONF["url"].format(version=CONF["version"], file=item["file"])
    os.makedirs(HOME, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=HOME) as tmp:
        archive = os.path.join(tmp, item["file"])
        print("取得中:", url)
        with urllib.request.urlopen(url, timeout=60) as r, open(archive, "wb") as f:
            while chunk := r.read(1 << 20):
                f.write(chunk)
        with open(archive, "rb") as f:
            digest = hashlib.file_digest(f, "sha256").hexdigest()
        if digest != item["sha256"]:
            print("チェックサムが一致しないため、導入を中止しました。", file=sys.stderr)
            return 1
        with tarfile.open(archive) as t:
            t.extract("freerouting-cli", tmp, filter="data")
        new = os.path.join(tmp, "freerouting-cli")
        os.chmod(new, 0o755)
        os.replace(new, EXE)
    print("導入しました:", EXE)
    return 0


def run(args):
    if not os.path.exists(EXE):
        print("Freerouting がありません。`python3 scripts/freerouting.py install` を実行してください。", file=sys.stderr)
        return 1
    if any("usage_and_diagnostic_data" in a or "user_data_path" in a or "allow_telemetry" in a for a in args):
        print("利用統計と設定の保存先は変更できません。", file=sys.stderr)
        return 1
    os.makedirs(USER_DATA, exist_ok=True)
    # Freerouting が設定を書き換えることがあるので、毎回書き直す
    with open(os.path.join(USER_DATA, "freerouting.json"), "w", encoding="utf-8") as f:
        json.dump(OPT_OUT, f)
    with heavy() as fds:
        return subprocess.call([EXE, *args, "--usage_and_diagnostic_data.disable_analytics=true", "--user_data_path=" + USER_DATA], pass_fds=fds)


def main(argv):
    if argv == ["install"]:
        return install()
    if argv == ["path"]:
        print(EXE if os.path.exists(EXE) else "")
        return 0 if os.path.exists(EXE) else 1
    if argv[:1] == ["run"]:
        return run(argv[2:] if argv[1:2] == ["--"] else argv[1:])
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
