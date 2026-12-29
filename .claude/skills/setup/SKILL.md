---
name: setup
description: KiCad 10、Freerouting、GitHub CLI など、このテンプレートに必要な環境の不足を調べ、導入と動作確認まで伴走する。check_env.py が不足を報告したとき、新しい PC で始めるとき、KiCad や Freerouting が動かないときに使う。
---

# 環境の準備

## 1. 調べる

```bash
python3 scripts/check_env.py --phase <今の工程>
```

工程が分からなければ `agent_docs/project/progress.md` を見る。「不足」だけを今回の対象にする。「後で必要」は、ユーザーが希望したときだけ入れる。Python 3.11 以上がなければ、それを最初に扱う。

## 2. まとめて説明し、承認をもらう

不足しているものごとに、用途、入手元、実行するコマンド、管理者権限の要否、おおよその容量を示す。分からない値は推測で書かない。

## 3. 導入する

管理者権限もログインも不要なものは、承認後に Claude が実行する。`sudo` とログインが必要なものは、**コマンドを 1 つずつ示してユーザーに実行してもらい**、期待される結果も書く。入力欄で `! <コマンド>` と打つと、このセッションで実行できる。パスワードを聞かれるコマンドは、別のターミナルで実行してもらう。パスワードやトークンをチャットに書かせない。

### Ubuntu

**KiCad 10**: Ubuntu 標準のリポジトリにある KiCad は古い版のことがあるため、公式 PPA を使う。

```bash
sudo add-apt-repository ppa:kicad/kicad-10.0-releases
sudo apt update
apt-cache policy kicad
sudo apt install kicad
```

`apt-cache policy kicad` の候補が `10.` で始まることを確認してから、最後の行に進む。別の版の KiCad がすでにあれば、**置き換わることを説明し、必ず了承を得る**。新しい版で保存したファイルは、古い版で開けなくなる。

**その他**:

```bash
sudo apt install git gh poppler-utils
gh auth login
```

**Git の名前とメール**: `agent_docs/common/remote_setup.md` に従う。

**Freerouting**: 管理者権限は不要。`.tools/` に入り、Git には含まれない。

```bash
python3 scripts/freerouting.py install
```

### Windows、macOS

自動導入の対象外。次の公式手順を案内し、入れた後に確認スクリプトを実行する。動作は未検証だと伝える。

- KiCad: https://www.kicad.org/download/
- GitHub CLI: https://cli.github.com/
- Freerouting: https://github.com/freerouting/freerouting/releases

Windows では、KiCad 付属の Python でないと `pcbnew` を読めないことがある。

## 4. 確認する

1 つ入れるたびに `check_env.py` を実行する。最後に動作も試す。

```bash
python3 scripts/check_env.py --phase <今の工程> --smoke
```

`--smoke` は KiCad と poppler-utils が必要なので、工程 3 より前で未導入なら付けない。

## 5. うまくいかないとき

| 症状 | よくある原因 | 対処 |
|---|---|---|
| KiCad を入れたのに 10 系にならない | PPA が有効になっていない | `apt-cache policy kicad` で候補と入手元を見る |
| `pcbnew` を読めない | conda や venv の Python を使っている | `/usr/bin/python3` で確認スクリプトを実行する |
| KiCad はあるが `kicad-cli` がない | Flatpak などで入れた | PPA 版を使うか、ユーザーに相談する |
| Freerouting のチェックサムが合わない | 取得の失敗、または配布物の変更 | 実行しない。取り直しても合わなければユーザーに報告する |

表にない失敗は、エラーを読んで原因を調べる。設定を消す、既存の版を削除するといった対処は、必ず先に確認する。

## 6. 報告する

入れたもの、確認結果、残っている不足と必要になる工程を短く報告し、元の工程に戻る。新しくつまずいた点があれば、テンプレートへ還元する候補として伝える。
