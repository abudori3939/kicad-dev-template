#!/usr/bin/env python3
"""部品表 hardware/parts.csv を検査する: 記入漏れ、ライブラリの有無、回路図との一致、ピンとパッドの対応。

  python3 scripts/check_parts.py [--stock-days 7] [--table-only]

refs は空白区切りで書く（例: "R1 R2"）。同じ部品を使う番号は 1 行にまとめる。
assembly は次のどれか: JLCPCB、手リフロー、手はんだ、実装しない。
alternatives と margin は、該当がなければ「なし」と書く。
--stock-days を付けると、在庫を確認した日が古い行をエラーにする（製造データを出す前に使う）。
--table-only を付けるか、hardware/checks.json の rework_phase が 1 のときは、回路図とは比べない。
"""
import argparse
import csv
import datetime
import os
import re
import sys
import tempfile

from kicad_common import HARDWARE, components, find_project, library_path, load_json, report

CSV = os.path.join(HARDWARE, "parts.csv")
ASSEMBLY = ("JLCPCB", "手リフロー", "手はんだ", "実装しない")
REQUIRED = ("mpn", "manufacturer", "symbol", "footprint", "datasheet", "ratings", "usage", "margin", "alternatives", "checked_pages", "stock_checked_on")


def load():
    with open(CSV, encoding="utf-8-sig", newline="") as f:
        return [{k: (v or "").strip() for k, v in row.items() if k} for row in csv.DictReader(f)]


def refs(row):
    return row["refs"].replace(",", " ").split()


def exists(kind, name):
    """"ライブラリ:名前" のシンボルかフットプリントがあるか。"""
    lib, _, item = name.partition(":")
    path = library_path(kind, lib)
    if not path or not item:
        return False
    if kind == "fp":
        return os.path.exists(os.path.join(path, item + ".kicad_mod"))
    with open(path, encoding="utf-8") as f:
        return f'(symbol "{item}"' in f.read()


def pads(footprint):
    lib, _, item = footprint.partition(":")
    with open(os.path.join(library_path("fp", lib), item + ".kicad_mod"), encoding="utf-8") as f:
        return set(re.findall(r'\(pad "([^"]*)"', f.read()))


def check_rows(rows, stock_days=None, today=None):
    errors, seen, today = [], {}, today or datetime.date.today()
    for i, r in enumerate(rows, 2):
        where = f"{i} 行目（{r['refs'] or '部品番号なし'}）"
        if not refs(r):
            errors.append(f"{where}: refs がない")
        for ref in refs(r):
            if not re.fullmatch(r"[A-Za-z_]+\d+", ref):
                errors.append(f"{where}: {ref} は部品番号ではない。範囲で書かず、1 つずつ書く")
            if ref in seen:
                errors.append(f"{where}: {ref} は {seen[ref]} 行目にもある")
            seen[ref] = i
        if r["assembly"] not in ASSEMBLY:
            errors.append(f"{where}: assembly は {'、'.join(ASSEMBLY)} のどれか")
        need = ("symbol", "footprint") if r["assembly"] == "実装しない" else REQUIRED
        empty = [k for k in need if not r[k]]
        if empty:
            errors.append(f"{where}: 未記入 {', '.join(empty)}")
        if r["assembly"] == "JLCPCB" and not re.fullmatch(r"C\d+", r["lcsc"]):
            errors.append(f"{where}: JLCPCB で実装する部品には LCSC 番号（C で始まる番号）が要る")
        for kind, key in (("sym", "symbol"), ("fp", "footprint")):
            if r[key] and not exists(kind, r[key]):
                errors.append(f"{where}: {key} {r[key]} がライブラリにない")
        if r["stock_checked_on"] and r["assembly"] != "実装しない":
            try:
                age = (today - datetime.date.fromisoformat(r["stock_checked_on"])).days
            except ValueError:
                errors.append(f"{where}: stock_checked_on は 2026-01-31 の形で書く")
                continue
            if age < 0:
                errors.append(f"{where}: stock_checked_on が未来の日付")
            elif stock_days is not None and age > stock_days:
                errors.append(f"{where}: 在庫の確認が {age} 日前。確認し直す")
    return errors


def compare(rows, parts):
    """部品表と回路図の部品を比べ、(エラー, 警告) を返す。"""
    errors, warnings, table = [], [], {ref: r for r in rows for ref in refs(r)}
    for ref in sorted(set(table) - set(parts)):
        errors.append(f"{ref} が回路図にない")
    for ref, p in sorted(parts.items()):
        if ref not in table:
            if "exclude_from_bom" not in p["flags"]:
                errors.append(f"{ref} が部品表にない（部品でなければ、回路図で「部品表から除外」にする）")
            continue
        r = table[ref]
        for key in ("symbol", "footprint"):
            if r[key] != p[key]:
                errors.append(f"{ref}: {key} が違う（部品表 {r[key]}、回路図 {p[key] or 'なし'}）")
        if ("dnp" in p["flags"]) != (r["assembly"] == "実装しない"):
            errors.append(f"{ref}: 「実装しない」の指定が、部品表と回路図で違う")
        if p["footprint"] and exists("fp", p["footprint"]):
            missing, unused = sorted(set(p["pins"]) - pads(p["footprint"])), sorted(pads(p["footprint"]) - set(p["pins"]) - {""})
            if unused:
                warnings.append(f"{ref}: パッド {', '.join(unused)} に対応するピンがシンボルにない。放熱パッドなら、GND などにつながらない")
            if missing:
                errors.append(f"{ref}: ピン {', '.join(missing)} に対応するパッドが {p['footprint']} にない")
    return errors, warnings


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--stock-days", type=int)
    p.add_argument("--table-only", action="store_true")
    a = p.parse_args(argv)
    rows, (base, problems) = load(), find_project()
    errors, warnings = problems + check_rows(rows, a.stock_days), []
    table_only = a.table_only or load_json(os.path.join(HARDWARE, "checks.json")).get("rework_phase") == 1
    if table_only:
        print("  回路図とは比べない（工程 1 で修正中、または --table-only）")
    elif base and os.path.exists(base + ".kicad_sch"):
        with tempfile.TemporaryDirectory() as tmp:
            try:
                found, warnings = compare(rows, components(base + ".kicad_sch", tmp))
                errors += found
            except RuntimeError as e:
                errors.append(str(e))
    return report(f"部品表（{len(rows)} 行）", errors, warnings)


if __name__ == "__main__":
    sys.exit(main())
