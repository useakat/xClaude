---
title: note企画・構成Bot を新設（bots/note-plan・毎週金曜 20:30 のクラウド定期実行）
date: 2026-12-17
tags: [workflow]
sidebar:
  hidden: true
---

← [変更ログへ](../changelog/) ｜ [セッション履歴→](../../history/20261217_note_plan_bot/)

> **追記（同日）**：このBotは、同日中に output企画Bot（`bots/output-plan/`・届け方の判断）と note構成Bot（`bots/note-structure/`・有料 note の設計図）に分割した。定期実行も「output企画 Bot」に変更済み。→ [分割の報告書](../20261217_output_plan_note_structure_split/)

## 背景・動機

- noteネタBot が集めた読者の悩みを、有料noteの企画に変える担当がいなかった。
- 企画の土台として、読者の悩み・提供できる価値（`value.md`）・リサーチで確認できた共感の大きさをつなげる。買う前に価値が伝わり、購入後に行動できる note の設計図を作る。
- 指示書はよーんが文面を用意した。noteネタBot と同じく、指示書の正本をリポジトリに置き、push で反映する形にした。

## 実施内容

- `bots/note-plan/spec.md` を新設。よーんの文面（役割・目的・リサーチレポートの扱い・前提情報の扱い・仕事の進め方・判断基準・禁止事項・1回目と2回目の出力）をそのまま入れた。直したのは `valude.md` → `value.md` の綴りのみ。
- noteネタBot にならって次を追加した。
  - 最初にやること：git pull、plan.md・value.md・brand.md、noteネタBot のテーマ台帳 `themes.csv` を読む。
  - レポートが貼られていなければ、`bots/note-neta/reports/` の最新を使い、使ったファイル名を冒頭に書く。
  - 保存：`bots/note-plan/plans/YYYY-MM-DD_compare.md`（1回目）・`_design.md`（2回目）に保存し、そのフォルダだけ master に push する。
- クラウド定期実行「note企画・構成 Bot」（`trig_01DTjMK8UWeJzKb9GdH2xLhW`）を登録。
  - 毎週金曜 20:30 JST。noteネタBot（金曜 19:30）の1時間後。
  - Sonnet 5.5、環境 Default。
  - 無人実行なので1回目の出力（企画の比較）まで。質問が必要な点は止まらず冒頭に「確認したいこと」としてまとめる。

## 変更ファイル

| ファイル | 変更内容 |
|---|---|
| `bots/note-plan/spec.md` | 新規。指示書の正本 |
| クラウド定期実行 | 「note企画・構成 Bot」を新規登録（git 管理外） |

## 設計判断

- **定期実行は1回目まで**：このBotは、よーんが1案を選んでから設計図に進む対話型。自動で回すのは企画比較までにし、設計図は案を選んだあとに別セッションで「bots/note-plan/spec.md を読んで、案Bで設計図を作って」と頼む形にした。
- **実行時刻**：よーんは「毎朝」を想定していたが、noteネタBot が週1回（金曜 19:30）のため、その1時間後にした。

## 確認結果

- `bots/note-plan/spec.md` が master にあることを確認（29ee9d1）。
- 定期実行の作成に成功し、次回実行が 2026-12-18 20:30 JST であることを確認。実行結果はまだない。

## 今後の課題

- 初回の実行結果（企画比較の質、質問の出方）を見て spec.md を調整する。
- 定期実行には Gmail・Google Drive・Claude Docs・Claude Code Remote のコネクタが自動で付いている（Botは使わない）。外すかは未定。
