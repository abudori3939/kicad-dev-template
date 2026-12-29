# kicad-dev-template

KiCad の基板設計を、仕様から製造データの出力まで Claude Code と進めるためのテンプレート。設計と検査は Claude が行い、人間は**工程ごとの承認**と**発注**を担当する。

> **作成中**: 工程ごとのスキル（`/phase0`〜`/phase8`）はまだない。設計は `docs/design/template_design.md` を参照。

## 対象

30V 以下、連続 10A 程度まで、2〜4 層の基板。製造は JLCPCB、部品実装は JLCPCB か手リフロー。商用電源の直結、BGA、RF、高速信号は対象外。

## 流れ

| 工程 | 人間が確認すること |
|---|---|
| 0 仕様・設計条件 | 電源、環境、外形、製造方法 |
| 1 基本設計、2 部品選定 | 構成、お手本回路との違い、部品の入手性 |
| 3 回路図 | 読みやすさ、設計意図 |
| 4 配置 | コネクタの位置、放熱、電流の流れ |
| 5 配線、6 完成レビュー | 基板全体 |
| 7 製造データ | 発注内容。発注は人間が行う |
| 8 不具合修正（動かないときだけ） | 原因と直し方 |

各工程は 1 つの PR になり、マージすると次へ進む。

## 始め方

1. [Claude Code](https://code.claude.com/docs) を入れる。
2. GitHub の「Use this template」でリポジトリを作り、Claude Code で開いてフォルダを信頼する（hook が有効になる）。
3. `/setup` で環境を整える。KiCad 10 などの不足を調べ、導入を手伝う。
4. `/phase0` で仕様を固める。

環境だけ調べるには `python3 scripts/check_env.py`。動作を確認しているのは Ubuntu 26.04 と KiCad 10.0.9。

## 構成

| 場所 | 内容 |
|---|---|
| `CLAUDE.md`、`REVIEW.md` | 進め方、止まる条件、レビューの基準 |
| `.claude/` | スキルと、`main` や KiCad で開いているファイルを守る hook |
| `agent_docs/kicad/` | 回路図、部品選定、配置配線の規則 |
| `agent_docs/project/` | この基板の仕様、計画、進捗、設計判断、計算書 |
| `hardware/` | KiCad プロジェクトと部品表 |
| `fab/` | 製造データ |
| `scripts/` | 環境確認、検査、自動配線など。検査は `check_all.py` でまとめて実行できる |
| `.github/workflows/` | PR ごとに検査し、回路図と基板の画像を作る |

## メモリの使いすぎを防ぐ

KiCad の検査は 1 つで約 1.5GB 使うため、スクリプトは同時に 2 つまでしか動かさない。さらに Claude Code 全体に上限をかけておくと、想定外の処理があっても PC は操作できる（Ubuntu。32GB の PC の例）。

```bash
systemd-run --user --scope -p MemoryHigh=12G -p MemoryMax=16G -p MemorySwapMax=2G claude
```

上限を超えると、PC 全体ではなくこの中の処理だけが止まる。

## 注意

- KiCad でファイルを開いている間、Claude はそのファイルを変更しない。直してほしいときは保存して閉じる。
- 自動配線の Freerouting は、利用統計の送信を無効にして使う。版の更新確認のため GitHub へ通信する。

## ライセンス

[MIT](LICENSE)
