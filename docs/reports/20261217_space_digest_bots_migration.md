---
title: 宇宙ダイジェストを bots/space-digest に移設し、md 版レポートを保存・push
date: 2026-12-17
tags: [workflow, infra]
sidebar:
  hidden: true
---

← [変更ログへ](../changelog/) ｜ [セッション履歴→](../../history/20261217_space_digest_bots_migration/)

## 背景・動機

- 毎朝の宇宙ダイジェストは VPS の cron で動く定型作業で、ルーチンではないが bot と同じ性格。`bots/`（1 bot = 1 フォルダ、専用ファイルはその配下）にそろえたかった。
- レポートが Gmail で届くだけで、リポジトリに残っていなかった。md 形式で保存し、リモートのセッションや note企画Bot からも読めるようにしたかった。

## 実施内容

- 移動：
  - `scripts/run_space_digest.sh`・`scripts/space_digest_fetch.py` → `bots/space-digest/scripts/`
  - `scripts/space_digest_sources.json` → `bots/space-digest/sources.json`
  - スキル `.claude/skills/space-digest/SKILL.md` → `bots/space-digest/spec.md`（スキルとしては廃止。metadata.yaml・Wiki のスキルページから削除）
  - 既読 `logs/space_digest_state.json` → `bots/space-digest/state.json`、ログ・日次の候補とメール本文（94ファイル）→ `bots/space-digest/logs/`。削除したものはない
- `claude -p` へは「spec.md を読み、その指示どおりに実行する。候補ファイル: <パス>」と渡す形にした。
- spec.md に STEP 5「md 版レポートを書く」を追加。メール本文と同じ内容を Markdown で `bots/space-digest/reports/YYYY-MM-DD.md` に書く。
- ラッパーに ④ を追加。メール送信後、md 版レポートだけを `git commit --only` で commit し、origin/master を取り込んで `git push origin HEAD:master`。失敗しても止めず、commit をローカルに残して次の push で上げる。master 以外のブランチでは commit しない。
- crontab の起動先を `/root/xClaude/bots/space-digest/scripts/run_space_digest.sh` に変更。
- `.gitignore`：`/logs/space_digest/` を外し、`/bots/space-digest/state.json`・`/bots/space-digest/logs/` を追加（reports/ は管理内）。
- Wiki（`docs/workflows/space-digest.md`・`docs/scripts/index.md`・`docs/skills/index.md`）と CLAUDE.md のプロジェクト構造を更新。

## 変更ファイル

| ファイル | 変更内容 |
|---|---|
| `bots/space-digest/scripts/run_space_digest.sh` | 移動。パス変更、md 版レポートの commit・push を追加 |
| `bots/space-digest/scripts/space_digest_fetch.py` | 移動。ソース設定・既読・出力先のパスを変更 |
| `bots/space-digest/sources.json` | 移動（旧 `scripts/space_digest_sources.json`） |
| `bots/space-digest/spec.md` | 旧スキルを指示書に。md 版レポートの手順を追加 |
| `bots/space-digest/reports/2026-12-17.md` | dry-run で作った初回の md 版レポート |
| `.gitignore` | 既読・ログの除外パスを変更 |
| `.claude/skills/metadata.yaml`・`docs/skills/index.md` | space-digest を削除 |
| `docs/workflows/space-digest.md`・`docs/scripts/index.md` | パスと push の説明を更新 |
| `CLAUDE.md` | プロジェクト構造に note-plan・space-digest を追加 |
| crontab | 起動先のパスを変更（git 管理外） |

## 設計判断

- **push する方式**（よーんの選択）：リモートのセッションや note企画Bot から読めるようにするため。
- **他セッションの作業を巻き込まない**：VPS の作業ツリーには未コミットの変更が多いため、`git commit --only` でレポートだけを commit する。取り込みに失敗した日はローカルに commit を残し、翌日以降の push で上げる。
- **既読・ログは git 管理外のまま**：毎日変わるランタイムの状態のため。既読を移さないと既読の新着が再度出るので、削除せずに移した。

## 確認結果

- `bash bots/space-digest/scripts/run_space_digest.sh --dry-run` で、収集 → claude -p → 件名生成（ニュース 8・プレス 4・論文 5）まで通り、`reports/2026-12-17.md` が生成されることを確認。
- master に5ファイルがあることを確認（e4c8dfb）。
- commit・push の部分は dry-run では動かないため未確認。2026-12-18 06:45 の本番実行が初回。
- dry-run で今朝のメール本文（`_digest.txt`）が作り直し版に上書きされた（今朝のメールはプレス6件、作り直し版は4件）。12/17 の md 版はこの作り直し版。

## 今後の課題

- 12/18 朝の `bots/space-digest/logs/space_digest.log` に「master に push しました」が出るか確認する。
