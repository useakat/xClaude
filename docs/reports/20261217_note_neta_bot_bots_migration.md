---
title: noteネタBot を bots/note-neta に移設し spec.md を指示書の正本に
date: 2026-12-17
tags: [workflow, infra]
sidebar:
  hidden: true
---

← [変更ログへ](../changelog/) ｜ [セッション履歴→](../../history/20261217_note_neta_bot_bots_migration/)

## 背景・動機

- noteネタBot のプロンプト本体がスケジューラ側にあり、修正のたびにルーチン設定画面を開く必要があった。
- X のテスト運用中はクレジットを使いたくない。X が認証エラーの日は0件で終わっていた。
- 同種の定型作業 bot を今後も増やすため、置き場所を `bots/` に統一したかった。

## 実施内容

- `note-neta/` を `bots/note-neta/` へ移動（bots は定型作業をルーチンで回す bot のフォルダ置き場）。
- 指示書の正本を `bots/note-neta/spec.md` に作成。ルーチン側のプロンプトは「spec.md を読んで実行」の2行のみにした。
- spec.md に設定ブロック（x_mode: dry-run / chiebukuro / youtube / period_days_aux: 30）を置き、書き換えだけで運用を切り替えられるようにした。
- 知恵袋・YouTube を補助ソースとして毎回使う構成に変更（X が5件に届かなくても使う）。
- `search_x_recent.py` に `--dry-run`（API を呼ばず想定コストのみ出力）を追加。
- `search_chiebukuro.py` に `--detail N`（質問本文・ベストアンサー・お礼）を追加。許可リストに `detail.chiebukuro.yahoo.co.jp` を追加済み。
- `knowledge.md` に補助ソースの基準（仮置き）を追記。

## 変更ファイル

| ファイル | 変更内容 |
|---|---|
| `bots/note-neta/spec.md` | 新規。指示書の正本・設定・レポート形式 |
| `bots/note-neta/knowledge.md` | 補助ソースの基準を追記 |
| `scripts/search_x_recent.py` | `--dry-run` 追加、パスを bots/ 配下に変更 |
| `scripts/search_chiebukuro.py` | `--detail` 追加、パスを bots/ 配下に変更 |
| `CLAUDE.md` | プロジェクト構造に `bots/` を追記 |

## 設計判断

- プロンプトをリポジトリに置く方式にした。貼り替えは最初の1回だけで、以降は push で反映される。
- 補助ソースを常時使うことで、X が dry-run・認証エラーの日でも0件になりにくくした。

## 確認結果

- `--dry-run` は想定コスト（検索8回・最大 $4.000）を出力し、API を呼ばないことを確認。
- 知恵袋 `--detail 2` で質問本文・ベストアンサー・お礼が取れることを確認。
- ルーチン側のプロンプトを spec.md を読む2行に貼り替え済み（よーん実施）。

## 今後の課題

- 補助ソースの基準値は仮置き。実データを見て調整する。
- X を本番に戻すときは `x_mode: live` に書き換える。
