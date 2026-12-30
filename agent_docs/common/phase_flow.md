# 工程の共通手順

どの工程スキルも、始めと終わりはこの手順で行う。スキルには、その工程だけの作業を書く。

## 始める

1. `agent_docs/project/progress.md` で現在の工程を確認する。前の工程の PR がマージされていなければ、始めずにそう伝える。
2. `main` を最新にして（`git switch main && git pull --ff-only`）、`phase<工程>/<短い名前>` のブランチを作る。
3. `python3 scripts/check_env.py --phase <工程>` で不足を調べ、あれば `/setup` に入る。
4. そのスキルが指す規則を読む。

ユーザーに聞くことは、作業を始める前にまとめて聞く。分かっていることは聞き直さず、選択肢と推奨を付ける。

## 終える

1. `python3 scripts/check_all.py` を実行する。
2. `spec.md`、`plan.md`、ADR を、決めた内容に合わせる。
3. `progress.md` を、マージされた後に読んで正しい状態にする（次の工程、完了した工程、未解決事項）。
4. コミットして push し、PR を作る。本文の書き方とレビューの進め方は `agent_docs/common/pr_review.md` に従う。
5. Reviewer がマージ OK を出したら、ユーザーが見る点を挙げて報告し、止まる。
6. テンプレートの不足やうまくいった手順に気づいたら、`progress.md` の「テンプレートへの還元」に書く（`agent_docs/common/upstream_feedback.md`）。
