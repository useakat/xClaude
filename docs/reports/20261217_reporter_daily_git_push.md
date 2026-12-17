---
title: reporter-daily の master への push を GitHub MCP から git push に変更
date: 2026-12-17
tags: [skill, infra]
sidebar:
  hidden: true
---

← [変更ログへ](../changelog/)

## 背景・動機

日報スキル（reporter-daily）は STEP 11 で GitHub MCP（`mcp__github__push_files`）を使って master に push していた。2026-12-17、リモート環境では GitHub MCP が無く、プロキシが `gh api` の書き込みも拒否するため、この手順では push できないことが判明した。

## 実施内容

- reporter-daily の STEP 11-2 を、GitHub MCP から通常の `git push origin HEAD:master` に変更
- 拒否されたときは `git fetch origin master && git rebase origin/master` のあと1回だけ再試行する。作業ブランチへの push は行わない
- `scripts/commit_and_sync.sh` のコメントと完了メッセージを「push は git push origin HEAD:master で行う」に更新
- Wiki のスキルページ（`docs/skills/reporter-daily.md`）を再生成。同じコミットで `docs/skills/writer-xrewrite.md` も再生成された（2026-12-12 の writer-xrewrite 変更の反映分）

## 変更ファイル

| ファイル | 変更内容 |
|---|---|
| `.claude/skills/reporter-daily/SKILL.md` | STEP 11-2 を git push に変更 |
| `scripts/commit_and_sync.sh` | push 方法のコメント・メッセージを更新 |
| `docs/skills/reporter-daily.md` | Wiki のスキルページを再生成 |
| `docs/skills/writer-xrewrite.md` | Wiki のスキルページを再生成（別変更の反映） |

## 確認結果

- コミット 44e9c8e（2026-12-16 23:03 UTC）で master に反映済み。別セッションの作業で、本記録は事後に作成した
