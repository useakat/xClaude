---
title: note企画Bot を output企画Bot（届け方の判断）と note構成Bot（有料 note の設計図）に分割
date: 2026-12-17
tags: [workflow]
sidebar:
  hidden: true
---

← [変更ログへ](../changelog/) ｜ [セッション履歴→](../../history/20261217_output_plan_note_structure_split/)

## 背景・動機

- 同日に新設した note企画・構成Bot は、どの悩みも有料 note にする前提だった。
- しかし value.md の「届けるもの」と掛け合わせると、届け方は note に限らない（1 キュレーターは X、5 は探査機図鑑など）。X の一投稿で足りる悩みまで note 化してしまう。
- 「どの悩みを、どの届け方で」（毎週の仕分け）と「note をどう組むか」（1本の深い設計）は判断の性質が違うため、Bot を分けた（よーんの提案）。

## 実施内容

- `bots/note-plan/` を `bots/output-plan/` に変更し、spec.md を「output企画Bot」に作り替えた。
  - 悩みごとの届け方の表（A 理解／B 執念共感／C すごい止まり）：悩みの中身 → 価値の型 → 届け方の候補
  - D（満足の裏の隠れた需要）は価値の型や届け方と結びつけず、ゼロベースで考えるヒントとして扱う
  - 候補から1つに決める共通ルール：
    - 1段の物理で解けるなら Xワンポイント解説
    - X長文か note かは悩みの型ではなくテーマで決める
    - 無料か有料かは「有料に耐える中身か」の3条件（AI ですぐ出ない・よーんの視点が中心・需要の根拠が強い）
    - 字数は目安（X長文 600字前後・無料 note 2000字程度・有料 note 4000字以上）で制限ではない
    - 収益はこの段階の判断に入れない
  - 出力：A 使ったレポート／B 悩みごとの届け方（全件）／C 今週の優先2〜3件／D 隠れた需要のヒント／E 次の作業
  - 保存先 `bots/output-plan/plans/YYYY-MM-DD.md`
- `bots/note-structure/spec.md`（note構成Bot）を新設。
  - output企画で「有料 note」に決まった1件を受け取り、設計図（A・D〜H）を作る
  - 定期実行なし。保存先 `bots/note-structure/designs/`
- クラウド定期実行（`trig_01DTjMK8UWeJzKb9GdH2xLhW`）を「output企画 Bot」に改名し、指示を「output-plan/spec.md に従い、悩みを全件判断」に変更。時刻は毎週金曜 20:30 JST のまま。
- noteネタBot の spec.md の参照名（note企画Bot → output企画Bot）と、CLAUDE.md のプロジェクト構造を更新。
- 同日の報告書「note企画・構成Bot を新設」に、分割したことを追記。

## 変更ファイル

| ファイル | 変更内容 |
|---|---|
| `bots/output-plan/spec.md` | 旧 `bots/note-plan/spec.md` を作り替え。届け方の表・共通ルール・出力形式 |
| `bots/note-structure/spec.md` | 新規。有料 note の設計図 |
| `bots/note-neta/spec.md` | 参照名を output企画Bot に変更（2か所） |
| `CLAUDE.md` | プロジェクト構造の bots/ を更新 |
| クラウド定期実行 | 名前と指示を変更（git 管理外） |

## 設計判断

- **X長文か note かを悩みの型で決めない**：同じ悩みの型でも、テーマによって解くのに要る字数や最適な形式が変わる（よーんの指摘）。
- **比べる軸は本質的な4つ**（届け方・説明できる深さ・反応の見え方・残り方）。読む負担・鮮度・制作の負担は工夫次第なので軸にしない。
- **note は検索からも届く**：「note流入元」シート（2026-06〜11）で Google 2,519件・Yahoo 509件に対し X 1,625件。
- **「分かりやすく届ける」は独立した型にしない**：value.md の6つの型すべての土台（よーんの指摘）。
- **X に決まったものは新しい Bot を作らない**：既存の制作の流れ（z01・W003・W001・W005）に渡す。
- **note構成Bot は有料 note のみ**：無料 note はよーんが自分で書く型（W009・writer-note-light）。

## 確認結果

- master に `bots/output-plan/spec.md`・`bots/note-structure/spec.md` があり、`bots/note-plan/` が無いことを確認（fd93bdd）。
- 定期実行の更新が成功し、次回実行が 2026-12-18 20:30 JST であることを確認。実行結果はまだない。

## 今後の課題

- 初回の output企画の結果を見て、表とルールを調整する。
- 届け方の表は output-plan/spec.md にある。value.md の「媒体との対応（案）」とは別管理になっている。
