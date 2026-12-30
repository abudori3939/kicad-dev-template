# CLAUDE.md

このリポジトリは kicad-dev-template から作られた、基板 1 枚を設計するためのリポジトリです。
対話・ドキュメント・PR はすべて日本語で書く。

## この基板（工程 0 で記入）

- 目的: <何をする基板か。1〜3 行>
- 上位リポジトリ: <要件の出どころ。URL またはパス。無ければ「なし」>
- 部品の選び方のクラス: <実装おまかせ / バランス / 安さ優先>
- 部品実装: <JLCPCB / 手リフロー / 手はんだ / 混在>

## 最初にすること

1. `agent_docs/project/progress.md` で現在の工程を確認する。
2. `python3 scripts/check_env.py --phase <工程>` を実行する。不足があれば `/setup` に入る。
3. その工程のスキル（下の表）に従う。

## 工程

1 行 = 1 ブランチ = 1 PR。**人間のマージが、その工程の承認になる。** 承認の前に次の工程を始めない。

| 工程 | 使うスキル | 読む規則（`agent_docs/kicad/`） | 使うスクリプト（`scripts/`） |
|---|---|---|---|
| 環境の準備 | `/setup` | | `check_env.py` |
| 0 仕様・設計条件 | `/phase0` | | |
| 1 基本設計、2 部品選定 | `/phase1` | `parts.md` | `check_parts.py` |
| 3 回路図 | `/phase3` | `schematic.md`、`parts.md` | `check_format.py`、`check_schematic.py`、`export_review.py` |
| 4 外形・設計ルール・配置 | `/phase4` | `layout.md` | `update_board.py`、`check_board.py` |
| 5 配線、6 完成レビュー | `/phase5` | `layout.md` | `autoroute.py`、`check_board.py` |
| 7 製造データ | `/phase7` | `parts.md` | `export_fab.py` |
| 8 不具合修正（動かないときだけ） | `/phase8` | 戻る工程のもの | |

始め方と終わり方は全工程で共通で、`agent_docs/common/phase_flow.md` に従う。**手順はスキルに書いてあるとおりに進め、その場の思いつきで変えない。** 変えたほうがよいと分かったら、`agent_docs/common/upstream_feedback.md` に従って残す。

工程の途中では止まらずに進め、PR とレビュー（`agent_docs/common/pr_review.md`）まで済ませて報告する。

前の工程の決定を変えるときは、理由を ADR（`agent_docs/common/adr_guide.md`）に書き、`agent_docs/common/phase_flow.md` の「前の工程に戻る」に従う。

## 対象の範囲

30V 以下、連続 10A 程度まで、2〜4 層。商用電源の直結、BGA、RF、インピーダンス管理が必要な高速信号は対象外。手リフローは 1608 以上、0.5mm ピッチの QFN まで。

## 途中で止まってユーザーに聞くとき

- `spec.md` の条件を変える必要がある、または対象外の要件が出た
- 定格の余裕が足りない、またはデータシートで確認できない
- 使用条件が分からず、部品を足すべきか決められない
- 部品の選び方で迷った（`agent_docs/kicad/parts.md` の「迷ったらユーザーに聞く」）
- 人間が編集した回路図や配置を、大きく作り直す必要がある
- 自動配線が 3 回で終わらない
- 公開や削除など、取り消せない操作が必要になった

これ以外は妥当な選択をして進め、選んだ内容を PR に書く。

## 必ず守ること

- **発注は人間が行う。** 発注サイトを操作しない。
- 部品のピン配置、定格、寸法を記憶で書かない。データシートで確かめ、ページを残す。
- 回路はデータシートの応用回路から始め、変えた点を PR の差分表に書く。
- ユーザーはその IC を知らない前提で説明する。
- 人間が KiCad で直した内容を正とし、全体を再生成して消さない。
- `main` と、KiCad で開いているファイルは変更しない（hook が止める）。
- Freerouting は `scripts/autoroute.py`（個別の引数が要るときは `scripts/freerouting.py`）から実行する。

## PC に負荷をかけすぎない

`kicad-cli` は小さな基板でも 1 つで約 1.5GB 使う。過去に数十個を同時に動かし、PC が操作不能になって Claude ごと強制終了された。

- KiCad は `scripts/` の検査から動かす。PC 全体で同時 2 つまで（空きメモリが少なければ 1 つ、足りなければ待つ）に自動で抑えている。この制限を回避したり、緩めたりしない。
- `kicad-cli` を直接使うときは 1 つずつ実行する（同時起動は hook が止める）。
- KiCad を使うサブエージェントは同時に 1 つまで。依頼文にこの節の内容を書き、「並列に実行してよい」と書かない。
- 使用量が分からない処理は、並べる前に 1 つだけ動かしてメモリ使用量を確かめる。
- メモリ不足で止まったら、同じ処理をそのまま再開しない。原因を確かめてからにする。

## サブエージェント

設計と修正は、文脈を持っている親が行う。独立したレビュー、回路図の画像だけを見た読み取り確認、長いデータシートの調査に使う。レビューのモデルは親より下げない。

## その他の文書

- GitHub の準備: `agent_docs/common/remote_setup.md`
- テンプレート自体の不満や改善: `agent_docs/common/upstream_feedback.md`
- 検査をまとめて実行: `python3 scripts/check_all.py`（CI でも動く）
- hook とスクリプトのテスト: `python3 -m unittest discover tests`
