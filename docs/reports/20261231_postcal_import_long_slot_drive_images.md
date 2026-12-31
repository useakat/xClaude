---
title: postcal の取り込みで、長文の予約を月・金 17:00 の枠に入れ、Drive の画像を添付できるようにする
date: 2026-12-31
tags: [workflow, infra]
sidebar:
  hidden: true
---

← [変更ログへ](../changelog/) ｜ [セッション履歴→](../../history/20261231_postcal_import_long_slot_drive_images/)

## 背景・動機

- X長文（W001）の下書きを、Gmail（件名 `【X長文】`）ではなく、予約ファイルから postcal に登録する形に切り替える（`projects/w001/spec.md`・2026-12-19）。
- その際、2つの不足があった。
  - **長文の既定の枠**：これまでの取り込みは、長文も短文パターンの空き枠に入れていた。週間計画（`kinds.WEEKLY_PLAN`）では、長文は月曜・金曜の 17 時。
  - **画像の受け渡し**：W001 の投稿フォルダの画像は git に入れない。予約ファイルの `images`（X の公開 URL）では渡せないため、Drive のファイル ID で渡す方法が要る。
- 変更は 12/19 に別のセッションで作られ、未コミットのまま残っていた。今回、内容を確認してコミットした。

## 実施内容

- **長文の既定枠**：`LONG_SLOTS = {0: [17], 4: [17]}` を追加した。
  - `kind: long` の新規予約は、今日以降でいちばん近い、月曜または金曜 17 時の空き枠に入る。
  - 枠を選ぶ優先順は、明示指定 → 販促 → リライト → 長文 → 短文パターン。
- **`drive_images`**：front-matter に Drive のファイル ID を空白区切りで書くと、取り込み時に `drive_get.sh` で取ってきて、postcal のメディアに添付する。
  - ファイル ID は形でチェックする（英数字・`_`・`-` の 20〜80 字）。
  - 種類は拡張子ではなく、ファイル先頭のバイトで判定する。png・jpg・gif のみ受け付ける。サイズは 0 バイトと上限超え（`kinds.IMAGE_EXT`）を弾く。
  - `images`（X の URL）と合わせて、X の上限 4 枚まで。
  - 取得できない画像は飛ばしてログに残す。投稿文の登録は止めない。
  - 下書きの更新時、画像の引き継ぎは1回だけ（`images_done`）。画面で外した画像は戻さない。`images` と同じ扱い。

## 変更ファイル

| ファイル | 変更内容 |
|---|---|
| `scripts/postcal_import.py` | `LONG_SLOTS` と長文の枠選び、`drive_images` の読み取り、`fetch_drive_images()`・`fetch_media()` の追加、冒頭の説明の追記 |

## 確認結果

- 構文チェック（`py_compile`）を通った。参照している `kinds.IMAGE_EXT`・`kinds.MAX_IMAGES`・`db.MEDIA_DIR`・`SCRIPTS` が存在することを確認した。
- `--dry-run --no-pull` で取り込みを試した。エラーは出ず、集計は locked 30・skip 17。
- master に push 済み（1d465611）。
- Drive からの画像取得は、まだ実際に動かしていない。dry-run では画像を取りに行かないため。

## 今後の課題

- `drive_images` を書いた予約ファイルが初めて取り込まれたら、`logs/postcal_import.log` と画面で、画像が付いたことを確かめる。
- 長文の予約ファイル方式の手順（`projects/w001/spec.md` の変更）は、2026-12-31 時点で未コミット。
