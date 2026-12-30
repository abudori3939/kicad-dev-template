"""検査スクリプトの共通部品。"""
import contextlib
import glob
import json
import os
import re
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HARDWARE = os.path.join(ROOT, "hardware")

# kicad-cli は小さな基板でも 1 つで約 1.5GB 使う。数十個を同時に動かして PC が操作不能になったことがあるため、
# 別の端末やエージェントから起動したものも含めて、PC 全体で同時に動く数を制限する
FREE_MB_FOR = (3000, 6000)  # 1 つ目、2 つ目を始めるのに必要な空きメモリ。要素の数が同時に動く上限
WAIT_SECONDS = 600
MEMORY_LIMIT = 8 << 30  # 1 プロセスの上限。異常に増え続けたら、そのプロセスだけを失敗させる
RUN_SECONDS = 300
# TMPDIR が違う端末どうしでも、同じ枠を使う
SLOTS = os.path.join("/tmp" if os.name == "posix" else tempfile.gettempdir(), f"kicad-dev-template-{getattr(os, 'getuid', lambda: 'user')()}")


def free_mb():
    """空きメモリ（MB）。調べられない OS では None。"""
    try:
        with open("/proc/meminfo", encoding="ascii") as f:
            return next(int(line.split()[1]) // 1024 for line in f if line.startswith("MemAvailable"))
    except (OSError, StopIteration):
        return None


def try_lock(f):
    """ほかのプロセスが使っていなければ確保する。プロセスが強制終了しても OS が解放する。"""
    try:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


@contextlib.contextmanager
def heavy():
    """重い処理の順番を待つ。入れ子にしない。空きメモリが分からない OS では 1 つずつ動かす。

    返す値は、起動するプロセスの pass_fds に渡す。呼び出し元だけが強制終了しても、そのプロセスが終わるまで枠が埋まる。
    """
    os.makedirs(SLOTS, mode=0o700, exist_ok=True)
    deadline, held = time.monotonic() + WAIT_SECONDS, None
    try:
        while held is None:
            free = free_mb()
            allowed = 1 if free is None else sum(free >= need for need in FREE_MB_FOR)
            for i in range(allowed):
                f = open(os.path.join(SLOTS, f"slot{i}"), "a")
                if try_lock(f):
                    held = f
                    break
                f.close()
            if held is None:
                if time.monotonic() > deadline:
                    raise TimeoutError(f"{WAIT_SECONDS} 秒待っても KiCad を動かせない（空きメモリ {free}MB）。ほかの処理を終えてからやり直す")
                time.sleep(0.2)
        yield (held.fileno(),) if os.name == "posix" else ()
    finally:
        if held:
            held.close()


def limit_memory():
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (MEMORY_LIMIT, MEMORY_LIMIT))
    except (ImportError, ValueError, OSError):
        pass


def cli(*args):
    """kicad-cli を英語表示で実行し、(終了コード, 出力) を返す。"""
    env = {**os.environ, "LC_ALL": "C", "LANG": "C", "LANGUAGE": "en"}
    try:
        with heavy() as fds:
            r = subprocess.run(["kicad-cli", *args], capture_output=True, text=True, env=env, timeout=RUN_SECONDS, pass_fds=fds,
                               preexec_fn=limit_memory if os.name == "posix" else None)
    except (subprocess.TimeoutExpired, TimeoutError) as e:
        return 1, str(e)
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


def components(sch, tmp):
    """回路図の部品を {部品番号: 情報} で返す。失敗したら RuntimeError。

    情報: value, footprint, symbol, path（基板の部品と対応づける ID）, fields, flags（dnp など）, pins {ピン番号: ネット名}
    """
    out = os.path.join(tmp, "components.xml")
    code, log = cli("sch", "export", "netlist", "--format", "kicadxml", "-o", out, sch)
    if code or not os.path.exists(out):
        raise RuntimeError("ネットリストを出せない: " + log.strip()[-300:])
    root, parts = ET.parse(out).getroot(), {}
    for c in root.iter("comp"):
        lib = c.find("libsource")
        parts[c.get("ref")] = {
            "value": c.findtext("value", ""), "footprint": c.findtext("footprint", ""),
            "symbol": f"{lib.get('lib')}:{lib.get('part')}",
            "path": c.find("sheetpath").get("tstamps") + c.findtext("tstamps").split()[0],
            "fields": {f.get("name"): f.text or "" for f in c.iter("field")},
            "flags": {p.get("name") for p in c.findall("property") if p.get("value") is None}, "pins": {},
        }
    sheets = sorted((s.get("name") for s in root.iter("sheet")), key=len, reverse=True)
    for n in root.iter("net"):
        # ネットリストでは、シートの区切りの / と、名前に含まれる / の区別が消えている。基板では後者を {slash} と書く
        prefix = next((s for s in sheets if n.get("name").startswith(s)), "")
        name = prefix + n.get("name")[len(prefix):].replace("/", "{slash}")
        for x in n.iter("node"):
            if x.get("ref") in parts:
                parts[x.get("ref")]["pins"][x.get("pin")] = name
    return parts


def library_path(kind, name):
    """ライブラリの場所。kind は "sym" か "fp"。hardware/ の一覧、KiCad 標準の順に探す。なければ None。"""
    env = {"sym": "SYMBOL", "fp": "FOOTPRINT"}[kind]
    standard = os.environ.get(f"KICAD10_{env}_DIR", f"/usr/share/kicad/{env.lower()}s")
    table, found = os.path.join(HARDWARE, f"{kind}-lib-table"), None
    if os.path.exists(table):
        with open(table, encoding="utf-8") as f:
            for m in re.finditer(r'\(name "?([^")]+)"?\).*?\(uri "?([^")]+)"?\)', f.read(), re.S):
                if m[1] == name:
                    found = m[2].replace("${KIPRJMOD}", HARDWARE).replace("${KICAD10_%s_DIR}" % env, standard)
    found = found or os.path.join(standard, name + {"sym": ".kicad_sym", "fp": ".pretty"}[kind])
    return found if os.path.exists(found) else None
