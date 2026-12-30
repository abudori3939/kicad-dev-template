---
name: phase3
description: 工程 3。意図した接続を先に書き、働きが読み取れる KiCad 回路図を 1 シートずつ描いて検査する。基本設計と部品表が承認された後、または回路図を直すときに使う。
---

# 工程 3: 回路図

基板ができた後に戻ってきたときは、先に `agent_docs/common/phase_flow.md` の「前の工程に戻る」に従う。

`agent_docs/common/phase_flow.md` の手順で始めて終える。規則は `agent_docs/kicad/schematic.md` と `parts.md`。成果物は `hardware/<名前>.kicad_pro`、`.kicad_sch`、`hardware/connections.json`。

## 1. 意図した接続を書く

お手本回路、差分表、`parts.csv` から `hardware/connections.json` を書く。**回路図を描く前に書き、回路図から作らない。** 使わないピンは、データシートの指示（GND、開放、プルアップ）を確かめて書く。

## 2. 1 シートずつ描く

1. 紙面の配置を先に決める。入力は左、出力は右、電源は上、GND は下。お手本の図に近い並びにすると、データシートと見比べやすい。
2. 部品、線、ラベル、注記の順に置く。シンボルのピンの座標は、ライブラリの値から計算し、目分量で線を引かない。
3. 電源の入口には、ERC のための `PWR_FLAG` を置く。使わないピンには未接続の印を付ける。
4. 固定穴やテストポイントなど、買わない部品は「部品表から除外」にする。付けない部品は DNP にし、`parts.csv` の `assembly` を「実装しない」にする。

新しく作るときに生成スクリプトを使ってよいが、`build/` に置き、コミットしない。人間が図を直した後は、そのスクリプトを二度と実行しない。

## 3. 1 シートごとに確かめる

```bash
python3 scripts/check_format.py --fix
python3 scripts/check_parts.py
python3 scripts/check_schematic.py hardware/<名前>.kicad_sch
python3 scripts/export_review.py
```

`build/review/` の画像を開き、文字の重なり、線の交差、注記の読みやすさを目で見る。検査が OK でも、読みにくければ描き直す。

## 4. 画像だけで読めるか試す

全シートができたら、サブエージェントに**画像だけ**を渡し、「この回路は何をするか。各部品は何のためにあるか。分からない箇所はどこか」を説明させる。設計意図は渡さない。説明が違った箇所と、分からないと言われた箇所を描き直す。

## 5. 人間に見てもらう

PR に画像を貼る。KiCad で直接直してもらってもよい。その場合は、保存して閉じたら知らせてもらい、`git diff` で変更を読んで、理由を確かめてから `connections.json` と `parts.csv` を合わせる。

## ユーザーが見ること

働きが読み取れるか、お手本との差分、注記の根拠。
