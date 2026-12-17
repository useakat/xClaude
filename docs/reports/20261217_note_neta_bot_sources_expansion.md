---
title: noteネタBot に Google サジェスト・はてブを追加
date: 2026-12-17
tags: [workflow, infra]
sidebar:
  hidden: true
---

← [変更ログへ](../changelog/) ｜ [セッション履歴→](../../history/20261217_note_neta_bot_sources_expansion/)

## 背景・動機

- note の検索 API は、クラウド環境・VPS のどちらからも CloudFront に 403 で遮断され、調査ソースにできなかった。
- X を dry-run にしている間は、知恵袋と YouTube だけでは悩みの需要を裏付けにくい。読者が実際に検索している疑問と、記事への反応を拾えるソースを足したかった。

## 実施内容

- 候補（Google サジェスト・はてブ・Bluesky・Reddit・Togetter・OKWAVE）をネットワーク許可リスト追加後に疎通確認し、使えるものだけを採用。
- `scripts/search_suggest.py`：キーワードに「なぜ」「どうやって」「わからない」等を付けて補完候補を集める（反応数なし・課金なし）。
- `scripts/search_hatena.py`：人気順 RSS でブクマ数つきの記事を取り、上位記事のブクマコメント（疑問形を優先）を取る（課金なし）。
- `spec.md` に設定 `suggest: on` / `hatena: on` と手順を追加。サジェストは単独では1件に数えず、他ソースの悩みの裏付けに使う。
- `knowledge.md` にはてブの基準（仮置き）と、見送ったソースと理由を追記。

## 変更ファイル

| ファイル | 変更内容 |
|---|---|
| `scripts/search_suggest.py` | 新規。Google サジェスト取得 |
| `scripts/search_hatena.py` | 新規。はてブ人気記事とコメント取得 |
| `bots/note-neta/spec.md` | ソース設定と手順を追加 |
| `bots/note-neta/knowledge.md` | はてブ・サジェストの基準、見送りソースを追記 |

## 設計判断

- Togetter は見送り。`robots.txt` が `/search?` を全クローラーに禁止し、ClaudeBot・anthropic-ai など AI クローラーをサイト全体で禁止しているため。
- Reddit・OKWAVE・Bluesky は匿名アクセスが 403（相手側の制限）。ブラウザを装う回避は行わない。
- note は検索 API が 403。ルーチンへの組み込みは見送り。

## 確認結果

- サジェスト：「探査機」で7回呼び出し、14件の候補を取得。
- はてブ：「探査機」で24件取得。ボイジャー1号の記事でブクマコメント（疑問形含む）を取得。

## 今後の課題

- はてブの基準値は仮置き。実データを見て調整する。
- X を本番に戻すときは `x_mode: live` に書き換える。
