#!/usr/bin/env python3
"""回路図の部品とネットを基板へ反映する（KiCad の「回路図から基板を更新」に当たる）。

  python3 scripts/update_board.py [--layers 4] [--delete-extra] [--update-footprints "U1 U2"]

基板がなければ作る。新しい部品は、今ある部品の右側に並べる。配置済みの部品と配線は動かさない。
フットプリントが変わった部品は、同じ位置と向きで差し替える。
ライブラリのフットプリントを名前を変えずに直したときは、--update-footprints に部品番号を書く。
回路図にない部品は一覧に出すだけで、--delete-extra を付けたときだけ消す（「基板だけの部品」は消さない）。
"""
import argparse
import os
import sys
import tempfile

from kicad_common import ROOT, components, find_project, library_path

sys.path.insert(0, os.path.join(ROOT, ".claude", "hooks"))
from guard_kicad_lock import locked  # noqa: E402


def apply(board, parts, delete_extra=False, renew=()):
    """parts を board に反映し、(行ったことの一覧, エラーの一覧) を返す。"""
    import pcbnew
    log, errors = [], [f"--update-footprints の {ref} は回路図にない" for ref in renew if ref not in parts]
    by_path = {f.GetPath().AsString(): f for f in board.GetFootprints() if f.GetPath().AsString()}
    # 番号で対応づけるのは、今の回路図のどの部品とも ID が合わないものだけ。番号を振り直したときに取り違えない
    current = {p["path"] for p in parts.values()}
    by_ref = {f.GetReference(): f for f in board.GetFootprints() if f.GetPath().AsString() not in current}
    box = board.GetBoundingBox()
    x0, y0 = (box.GetRight() + pcbnew.FromMM(10), box.GetTop()) if box.GetWidth() else (pcbnew.FromMM(100), pcbnew.FromMM(50))
    x, y, column, used = x0, y0, 0, set()
    for ref, p in parts.items():
        if "exclude_from_board" in p["flags"]:
            continue
        old = by_path.get(p["path"]) or by_ref.get(ref)
        lib, _, name = p["footprint"].partition(":")
        fp = old
        if old is None or ref in renew or old.GetFPIDAsString() != p["footprint"]:
            path = library_path("fp", lib)
            fp = pcbnew.FootprintLoad(path, name) if path and name else None
            if fp is None:
                errors.append(f"{ref}: フットプリント {p['footprint'] or '（未設定）'} を読めない")
                if old is not None:
                    used.add(old.m_Uuid.AsString())
                continue
            fp.SetFPID(pcbnew.LIB_ID(lib, name))
            board.Add(fp)
            if old is not None:
                if old.IsFlipped():
                    fp.Flip(fp.GetPosition(), pcbnew.FLIP_DIRECTION_TOP_BOTTOM)
                fp.SetPosition(old.GetPosition())
                fp.SetOrientation(old.GetOrientation())
                fp.SetLocked(old.IsLocked())
                log.append(f"{ref}: フットプリントを {old.GetFPIDAsString()} から {p['footprint']} に差し替えた。つながる配線を確認する")
                board.Delete(old)
            else:
                b = fp.GetBoundingBox(False)
                if y > y0 and y + b.GetHeight() > y0 + pcbnew.FromMM(100):
                    x, y, column = x + column + pcbnew.FromMM(3), y0, 0
                fp.SetPosition(pcbnew.VECTOR2I(x + fp.GetPosition().x - b.GetLeft(), y + fp.GetPosition().y - b.GetTop()))
                y, column = y + b.GetHeight() + pcbnew.FromMM(2), max(column, b.GetWidth())
                log.append(f"{ref}: 追加した")
        used.add(fp.m_Uuid.AsString())
        if old is fp and fp.GetReference() != ref:
            log.append(f"{ref}: 部品番号を {fp.GetReference()} から変えた")
        fp.SetReference(ref)
        fp.SetValue(p["value"])
        fp.SetPath(pcbnew.KIID_PATH(p["path"]))
        for key, value in p["fields"].items():
            if key not in ("Reference", "Value", "Footprint"):
                new = not fp.HasField(key)
                fp.SetField(key, value)
                if new:
                    fp.GetField(key).SetVisible(False)
        fp.SetDNP("dnp" in p["flags"])
        fp.SetExcludedFromBOM("exclude_from_bom" in p["flags"])
        for pad in fp.Pads():
            net = p["pins"].get(pad.GetNumber(), "")
            if pad.GetNetname() != net:
                if old is fp and pad.GetNetname():
                    log.append(f"{ref} のピン {pad.GetNumber()}: ネットを {pad.GetNetname()} から {net or '（なし）'} に変えた。古い配線が残っていないか確認する")
                item = board.FindNet(net) if net else None
                if net and item is None:
                    item = pcbnew.NETINFO_ITEM(board, net)
                    board.Add(item)
                pad.SetNetCode(item.GetNetCode() if item else 0)
    for f in list(board.GetFootprints()):
        if f.m_Uuid.AsString() in used or f.IsBoardOnly():
            continue
        if delete_extra:
            log.append(f"{f.GetReference()}: 回路図にないので消した")
            board.Delete(f)
        else:
            errors.append(f"{f.GetReference()} は回路図にない（消すなら --delete-extra、固定穴などは「基板だけの部品」にする）")
    return log, errors


def main():
    import pcbnew
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--layers", type=int, choices=(2, 4), help="基板を新しく作るときの層数（省略時は 2）")
    p.add_argument("--delete-extra", action="store_true")
    p.add_argument("--update-footprints", default="")
    a = p.parse_args()
    base, problems = find_project()
    if problems or base is None:
        print("\n".join("エラー: " + m for m in problems or ["hardware/ に KiCad プロジェクトがない"]))
        return 1
    pcb = base + ".kicad_pcb"
    if locked(pcb):
        print("エラー: 基板を KiCad で開いている。保存して閉じてから実行する")
        return 1
    with tempfile.TemporaryDirectory() as tmp:
        try:
            parts = components(base + ".kicad_sch", tmp)
        except RuntimeError as e:
            print("エラー:", e)
            return 1
    if os.path.exists(pcb):
        board = pcbnew.LoadBoard(pcb)
        if a.layers and a.layers != board.GetCopperLayerCount():
            print("エラー: 今ある基板の層数は、このスクリプトでは変えない")
            return 1
    else:
        board = pcbnew.CreateEmptyBoard()
        board.SetCopperLayerCount(a.layers or 2)
    log, errors = apply(board, parts, a.delete_extra, a.update_footprints.split())
    # 第 3 引数を True にしないと、設計ルールの入った .kicad_pro まで書き換わる
    pcbnew.SaveBoard(pcb, board, True)
    print("\n".join(log + ["エラー: " + e for e in errors]) or "変更なし")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
