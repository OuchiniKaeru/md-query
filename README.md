# mdq — Obsidian-like Markdown Vault Search (SQLite FTS5)

`mdq` は Obsidian の vault のような Markdown ファイル群（`.md`）を対象に、SQLite FTS5 でインデックス化して高速に全文検索する CLI ツールです。  
このリポジトリは AI エージェントから利用するための Skill も同梱しています（`skills/mdq/`）。

---

## 前提

- Python 3.11+
- `uv` がインストール済み

> 仮想環境のアクティベートは不要です。すべて `uv run ...` で実行します。

---

## リポジトリ構成

```

md-query/
pyproject.toml
README.md
SKILL.md
mdq/
**init**.py
**main**.py
main.py
skills/
mdq/
skill.md
mdq_skill.py

````

---

## セットアップ（有効化不要）

リポジトリ直下で以下を実行します。

```bash
# 1) 仮想環境作成
uv sync

````

---

## 使い方（例）

### CLIとして

```bash
uv run mdq reindex --vault "D:/ObsidianVault"
uv run mdq search "機械学習" --vault "D:/ObsidianVault" --json
```

* `reindex` は vault を走査して `<vault>/.mdq/index.sqlite` を作成/更新します
* `search` は本文（body）の全文検索結果を JSON で返します（v0）

### Skillラッパーとして（Python）

AIエージェントなどから、Python関数として呼ぶ場合の例です。

```bash
uv run python -c "from skills.mdq.mdq_skill import reindex, search; print(reindex('D:/ObsidianVault')); print(search('D:/ObsidianVault','機械学習',limit=10))"
```

---

## コマンド一覧（v0）

### reindex

vault を走査してインデックスを作成/更新します。

```bash
uv run mdq reindex --vault "D:/ObsidianVault"
```

任意で glob 指定もできます。

```bash
uv run mdq reindex --vault "D:/ObsidianVault" --glob "**/*.md"
```

### search

本文を全文検索します（SQLite FTS5）。

```bash
uv run mdq search "transformer attention" --vault "D:/ObsidianVault" --limit 50
uv run mdq search "正則化" --vault "D:/ObsidianVault" --json
```

---

## 注意点 / 制限（v0）

* v0 は **本文FTS検索のみ**です（tag/link/meta などのフィルタは未実装）
* 行番号の出力はありません（スニペット表示のみ）
* 文字コードは基本 `utf-8` を想定します（読めないファイルは警告してスキップ）

---

## トラブルシュート

### `mdq` が見つからない / 実行できない

`uv pip install -e .` が未実行の可能性があります。以下を実行してください。

```bash
uv pip install -e .
```

もしくは `uv run python -m mdq ...` でも実行できます。

```bash
uv run python -m mdq reindex --vault "D:/ObsidianVault"
```

### `index not found` と出る

先に `reindex` を実行してください。

```bash
uv run mdq reindex --vault "D:/ObsidianVault"
```

---

## Skill（AIエージェント向け）

* 仕様: `skills/mdq/skill.md`
* 実装: `skills/mdq/mdq_skill.py`

---


## ライセンス

MIT License
