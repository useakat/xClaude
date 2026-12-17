---
title: noteネタBot の専用ファイルを bots/note-neta 配下に集約（ログ・検索スクリプト）
date: 2026-12-17
tags: [infra, workflow]
sidebar:
  hidden: true
---

← [変更ログへ](../changelog/) ｜ [セッション履歴→](../../history/20261217_note_neta_bot_files_consolidation/)

## 背景・動機

- Bot のログ（`x_search_cost.csv`・`youtube_quota.csv`）がリポジトリ直下の `logs/` にあり、`spec.md` の終了時の commit 対象（レポートと used.txt の2ファイル）にも入っていなかった。クラウド環境は実行のたびに作り直されるため、未コミットのログは消え、翌日以降に当日のコスト合計を出せない。
- 検索スクリプト5本も共通の `scripts/` にあり、Bot 専用なのに置き場所が散らばっていた。
- よーんの方針：今後、bot 関連のファイルは基本的にその bot のフォルダ配下に置く。

## 実施内容

- ログ2本を `bots/note-neta/logs/` へ `git mv`。X 検索のキャッシュも `bots/note-neta/logs/x_search_cache/` に変更し、`.gitignore` に追加。
- 検索スクリプト5本（`search_x_recent.py`・`search_chiebukuro.py`・`search_youtube_comments.py`・`search_suggest.py`・`search_hatena.py`）を `bots/note-neta/scripts/` へ `git mv`。リポジトリ直下の基準を `parents[3]` に変更。
- ログの書き込み先を新しい場所に変更し、フォルダが無ければ自動作成するようにした。
- `spec.md` の終了時の commit 対象を、レポート・used.txt・logs/ の3つに変更（`git add bots/note-neta/reports bots/note-neta/used.txt bots/note-neta/logs`）。レポートの検索コスト欄も新しいログを参照。
- `spec.md`（実行コマンド8か所）・`knowledge.md`（4か所）・各スクリプトの使い方を新しいパスに更新。
- `CLAUDE.md` の `bots/` に「bot 専用のファイル（指示書・設定・レポート・ログ）は、その bot のフォルダ配下に置く」を明記し、`note-neta/` の説明に `logs/`・`scripts/` を追加。

## 変更ファイル

| ファイル | 変更内容 |
|---|---|
| `bots/note-neta/logs/x_search_cost.csv`・`youtube_quota.csv` | `logs/` から移動 |
| `bots/note-neta/scripts/search_*.py`（5本） | `scripts/` から移動、ROOT とログのパスを変更 |
| `bots/note-neta/spec.md` | 実行コマンドのパス、終了時の commit 対象、検索コスト欄 |
| `bots/note-neta/knowledge.md` | スクリプトのパス |
| `CLAUDE.md` | bots/ の配置方針、note-neta/ の説明 |
| `.gitignore` | `bots/note-neta/logs/x_search_cache/` を追加 |

## 確認結果

- X `--dry-run`・知恵袋（4件取得）・サジェスト（5件取得）が新しいパスで動作。はてブ・YouTube はクォータ節約のため未実行、全5本の構文チェックは通過。
- `.claude/settings.json` の許可ルール `Bash(python3 *scripts/search_x_recent.py*)` は先頭が `*` のため新しいパスにも一致し、変更不要。

## 今後の課題

- はてブ・YouTube の新しいパスでの実行確認は、次回のルーチン実行で行う。
