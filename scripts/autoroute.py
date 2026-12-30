#!/usr/bin/env python3
"""残りの配線を Freerouting で行い、結果を基板に取り込む。

  python3 scripts/autoroute.py [--skip-classes POWER,MOTOR] [--reroute] [--passes 50]

今ある配線とビアは動かさない。--reroute を付けると、固定（ロック）していない配線を消してから引き直す。
--skip-classes のネットクラスは配線しない（先に手で引くもの、銅箔面で作るもの）。
元に戻せるように、基板をコミットしてから実行する。終わったら check_board.py で調べる。
"""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile

import freerouting
from kicad_common import ROOT, find_project

sys.path.insert(0, os.path.join(ROOT, ".claude", "hooks"))
from guard_kicad_lock import locked  # noqa: E402


def shape(t):
    import pcbnew
    width = t.GetWidth(pcbnew.F_Cu) if t.GetClass() == "PCB_VIA" else t.GetWidth()
    return t.GetNetname(), t.GetLayer(), t.GetStart().x, t.GetStart().y, t.GetEnd().x, t.GetEnd().y, width


def unrouted(board):
    board.BuildConnectivity()
    return board.GetConnectivity().GetUnconnectedCount(False)


def route(pcb, skip, reroute, passes):
    """pcb を書き換え、(終了コード, 報告) を返す。失敗したら pcb は変えない。"""
    import pcbnew
    board = pcbnew.LoadBoard(pcb)
    unknown = [c for c in skip if c not in {n.GetNetClassName().split(",")[0] for n in board.GetNetsByNetcode().values()}]
    if unknown:
        return 1, "エラー: 使われていないネットクラス: " + ", ".join(unknown)
    if reroute:
        for t in list(board.GetTracks()):
            if not t.IsLocked():
                board.Delete(t)
    before, temporary = unrouted(board), {t.m_Uuid.AsString() for t in board.GetTracks() if not t.IsLocked()}
    for t in board.GetTracks():
        t.SetLocked(True)  # 固定した配線は Freerouting が動かさない
    kept = [shape(t) for t in board.GetTracks()]
    with tempfile.TemporaryDirectory() as tmp:
        name = os.path.join(tmp, "board")
        pcbnew.SaveBoard(name + ".kicad_pcb", board, True)
        shutil.copy(os.path.splitext(pcb)[0] + ".kicad_pro", name + ".kicad_pro")
        if not pcbnew.ExportSpecctraDSN(board, name + ".dsn"):
            return 1, "エラー: DSN を出力できない。外形（Edge.Cuts）が閉じているか確認する"
        # DSN だけでは一部の設計ルールが伝わらないので、.kicad_pro と .kicad_pcb も渡す
        args = ["-de", "+".join(name + e for e in (".dsn", ".kicad_pro", ".kicad_pcb")), "-do", name + ".ses", f"--router.autorouter.max_passes={passes}"]
        if skip:
            args.append("--router.autorouter.ignore_net_classes=" + ",".join(skip))
        if freerouting.run(args) or not os.path.exists(name + ".ses"):
            return 1, "エラー: Freerouting が失敗した"
        if not pcbnew.ImportSpecctraSES(board, name + ".ses"):
            return 1, "エラー: 配線結果を取り込めない"
    now = {shape(t) for t in board.GetTracks()}
    lost = [k for k in kept if k not in now]
    if lost:
        return 1, f"エラー: 固定した配線 {len(lost)} 本が変わったため、取り込まない（{lost[0][0]} など）"
    for t in board.GetTracks():
        if t.m_Uuid.AsString() in temporary:
            t.SetLocked(False)
    pcbnew.ZONE_FILLER(board).Fill(board.Zones())
    after = unrouted(board)
    pcbnew.SaveBoard(pcb, board, True)
    return 0, f"未配線 {before} → {after}。配線を {len(board.GetTracks()) - len(kept)} 本追加した"


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--skip-classes", default="")
    p.add_argument("--reroute", action="store_true")
    p.add_argument("--passes", type=int, default=50)
    a = p.parse_args()
    base, problems = find_project()
    pcb = (base or "") + ".kicad_pcb"
    if not problems and not os.path.exists(pcb):
        problems = ["基板がまだない"]
    elif not problems and locked(pcb):
        problems = ["基板を KiCad で開いている。保存して閉じてから実行する"]
    elif not problems and subprocess.run(["git", "-C", ROOT, "status", "--porcelain", "--", pcb], capture_output=True, text=True).stdout:
        problems = ["基板にコミットしていない変更がある。元に戻せるように、先にコミットする"]
    if problems:
        print("\n".join("エラー: " + m for m in problems))
        return 1
    code, message = route(pcb, [c for c in a.skip_classes.split(",") if c], a.reroute, a.passes)
    print(message)
    return code


if __name__ == "__main__":
    sys.exit(main())
