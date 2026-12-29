#!/usr/bin/env python3
"""回路図を検査する: ERC、意図した接続との照合、文字の重なり。

  python3 scripts/check_schematic.py <最上位の .kicad_sch> [--connections <JSON>]

接続の意図は、回路図を描く前に hardware/connections.json に書く。

  {"nets": {"+5V": ["U1.8", "C1.1"], "~filter": ["R1.2", "C2.1"]}, "no_connect": ["U1.4"]}

"~" で始まる名前は、ネット名を照合しない。
"""
import argparse
import collections
import html
import os
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

from kicad_common import HARDWARE, classify, cli, ignored, load_json, report

# 設定で無効にしたり、警告に下げたりしてはいけない検査。
# pin_to_pin は、GPIO を電源につなぐだけでも警告になるので、重大度は KiCad の判定に従う
CRITICAL = {
    "pin_not_connected", "pin_to_pin", "power_pin_not_driven", "pin_not_driven", "label_dangling", "wire_dangling",
    "no_connect_connected", "duplicate_reference", "unannotated", "hier_label_mismatch", "different_unit_net",
    "bus_to_net_conflict", "missing_power_pin",
}


def erc(sch, tmp):
    out = os.path.join(tmp, "erc.json")
    code, log = cli("sch", "erc", "--format", "json", "--severity-all", "-o", out, sch)
    if code or not os.path.exists(out):
        return report("ERC", ["実行できない: " + log.strip()[-300:]])
    d = load_json(out)
    errors, warnings = classify([v for s in d["sheets"] for v in s["violations"]], CRITICAL - {"pin_to_pin"})
    return report("ERC", ignored(d, CRITICAL) + errors, warnings)


def compare(want, nets):
    """意図した接続と、実際のネット {名前: ピンの集合} を比べ、違いを返す。"""
    errors, owner = [], {}
    for name, pins in want["nets"].items():
        for p in pins:
            if p in owner:
                errors.append(f"{p} が、意図の {owner[p]} と {name} の両方にある")
            owner[p] = name
    actual = {p: n for n, pins in nets.items() for p in pins}
    for name, pins in want["nets"].items():
        missing = [p for p in pins if p not in actual]
        if missing:
            errors.append(f"{name}: 回路図にないピン {', '.join(missing)}")
        found = collections.Counter(actual[p] for p in pins if p in actual)
        if len(found) > 1:
            groups = "、".join(f"{n}（{', '.join(sorted(p for p in pins if actual.get(p) == n))}）" for n in found)
            errors.append(f"{name}: つながるはずのピンが分かれている: {groups}")
        for n in found:
            extra = sorted(p for p in nets[n] if owner.get(p) != name)
            if extra:
                errors.append(f"{name}: 意図にないピンがつながっている: {', '.join(extra)}")
            if not name.startswith("~") and n.split("/")[-1] != name.split("/")[-1]:
                errors.append(f"{name}: 回路図での名前が {n}")
    nc = set(want.get("no_connect", []))
    for n, pins in nets.items():
        alone = n.startswith("unconnected-")
        for p in sorted(pins):
            if p in owner:
                continue
            if p in nc and not alone:
                errors.append(f"{p}: 未接続のはずが {n} につながっている")
            elif p not in nc and (alone or not any(q in owner for q in pins)):
                errors.append(f"{p}（{n}）が意図に書かれていない")
    errors += [f"{p}: 未接続の指定だが回路図にない" for p in sorted(nc - set(actual))]
    return errors


def netlist(sch, connections, tmp):
    if not os.path.exists(connections):
        return report("接続の照合", [f"{connections} がない。描く前に意図した接続を書く"])
    out = os.path.join(tmp, "net.xml")
    code, log = cli("sch", "export", "netlist", "--format", "kicadxml", "-o", out, sch)
    if code or not os.path.exists(out):
        return report("接続の照合", ["ネットリストを出せない: " + log.strip()[-300:]])
    nets = {n.get("name"): {f"{x.get('ref')}.{x.get('pin')}" for x in n.iter("node")} for n in ET.parse(out).iter("net")}
    return report("接続の照合", compare(load_json(connections), nets))


def overlaps(pdf):
    """PDF の中で重なっている文字の組を返す。"""
    x = subprocess.run(["pdftotext", "-bbox", pdf, "-"], capture_output=True, text=True, check=True).stdout
    hits = []
    for page, body in enumerate(re.findall(r"<page.*?</page>", x, re.S), 1):
        words = [(*map(float, m[:4]), html.unescape(m[4])) for m in
                 re.findall(r'<word xMin="([\d.-]+)" yMin="([\d.-]+)" xMax="([\d.-]+)" yMax="([\d.-]+)">(.*?)</word>', body)]
        for i, a in enumerate(words):
            for b in words[i + 1:]:
                w = min(a[2], b[2]) - max(a[0], b[0])
                h = min(a[3], b[3]) - max(a[1], b[1])
                # 行間の余白どうしの重なりは数えない。縦書きの行は横に並ぶので、幅で判断する
                # 「1」や「IN1」のような短い文字は横書きでも縦長になり、向きが分からないので、両方向で判断する
                half_w, half_h = 0.5 * min(a[2] - a[0], b[2] - b[0]), 0.5 * min(a[3] - a[1], b[3] - b[1])
                short = min(len(a[4]), len(b[4])) <= 3
                vertical = all(t[3] - t[1] > t[2] - t[0] for t in (a, b))
                min_w = half_w if short or vertical else 1
                min_h = half_h if short or not vertical else 1
                if w > min_w and h > min_h:
                    hits.append(f"{page} ページ目: 「{a[4]}」と「{b[4]}」")
    return hits


def text(sch, tmp):
    pdf = os.path.join(tmp, "s.pdf")
    code, log = cli("sch", "export", "pdf", "-o", pdf, sch)
    if code or not os.path.exists(pdf):
        return report("文字の重なり", ["PDF を出せない: " + log.strip()[-300:]])
    return report("文字の重なり", overlaps(pdf))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("schematic")
    p.add_argument("--connections", default=os.path.join(HARDWARE, "connections.json"))
    a = p.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        return max(erc(a.schematic, tmp), netlist(a.schematic, a.connections, tmp), text(a.schematic, tmp))


if __name__ == "__main__":
    sys.exit(main())
