---
title: commit_and_sync.sh でスキル変更時に Wiki のスキルページを生成し、帰属表示の重複も直す
date: 2026-12-10
tags: [bugfix, wiki, infra]
sidebar:
  hidden: true
---

← [変更ログへ](../changelog/) ｜ [セッション履歴→](../../history/20261210_commit_and_sync_wiki_skills_attribution/)

## 背景・動機

新しいスキル `writer-note-light` をコミットしても、Wiki のスキルページ（`docs/skills/writer-note-light.md`）が作られなかった。CLAUDE.md には「コミットすれば hook が自動で生成する」と書いてあるが、実際には動いていなかった。原因は 2 つあった。

1. **hook が発火しない**。hook の条件は、コマンドが `git -C …xClaude commit …` の形のときだけ。今のコミットは `bash scripts/commit_and_sync.sh …` で行うので、条件に合わない
2. **hook が動いても、生成されたページはコミットされない**。hook はコミットの後に動いてファイルを作るだけ。過去のスキルページは、毎回 `docs(wiki): …` という手動のコミットで入っていた

調べる途中で、別の問題も見つかった。`commit_and_sync.sh` はコミットメッセージの末尾に `Co-Authored-By` を固定で付ける。呼び出し側もメッセージに付けているので、帰属表示が 2 行入っていた。

## 実施内容

- `commit_and_sync.sh` に、Wiki のスキルページの生成を組み込んだ。コミット対象に `.claude/skills/` の変更が含まれるとき、生成スクリプト（`update_wiki_skills.py`）を実行し、できた `docs/skills/` のページと `metadata.yaml` を同じコミットに入れる
- 生成に失敗しても、警告を出してコミットは続ける
- 帰属表示は、メッセージに `Co-Authored-By:` の行が無いときだけ付けるようにした
- 生成スクリプトを実行し、`writer-note-light` のページと、古くなっていた 7 ページ・スキル一覧を作り直してコミットした

## 変更ファイル

| ファイル | 変更内容 |
|---|---|
| `scripts/commit_and_sync.sh` | スキル変更時の Wiki ページ生成を追加。帰属表示を、メッセージに無いときだけ付ける形に変更 |
| `docs/skills/writer-note-light.md` | 新規（生成） |
| `docs/skills/index.md` ほか 7 ページ | 再生成（check-fact-lim、record-note-posts、reporter-monthly、reporter-monthly-ops、research_setup-sources、writer-xpromo、writer-xrewrite） |

## 設計判断

- **hook の条件を直すのではなく、コミット用のスクリプトに組み込んだ**。hook は「生成するだけでコミットしない」ので、条件を直してもページは未コミットで残る。スクリプトの中なら、生成とコミットを一度にできる
- **関係ないスキルのページの差分も一緒に入る**。生成スクリプトは全スキルのページを作り直す。入るのは「スキルの現状に合わせた更新」なので、含めてよいと判断した
- **既存の hook は残した**。`git -C … commit` の形でコミットした場合の生成は、これまでどおり動く
- **過去のコミットの帰属表示は直さない**。履歴の書き換えになるため

## 確認結果

| 確認したこと | 結果 |
|---|---|
| 生成スクリプトの単体実行 | 59 スキルのページと一覧が生成され、`writer-note-light` が一覧に出た |
| 帰属表示 | 修正後のコミット（`e821373`）で、`Co-Authored-By` が 1 行になった |
| 構文チェック | 通過 |

## 今後の課題

- **追加した自動生成の分岐そのものは、まだ通っていない**。修正のコミットがスキル本体の変更を含まなかったため。次にスキルを変更するコミットで実際に動く
- **`commit_and_sync.sh` を使わないコミット**（`git commit` を直接実行する場合など）では、これまでどおりページは作られない
- **CLAUDE.md の「hook が自動実行する」という説明**は、実際の仕組み（コミット用スクリプトが生成する）に合わせて直していない
