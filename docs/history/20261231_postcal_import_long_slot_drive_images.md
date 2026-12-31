---
title: postcal の取り込みで、長文の予約を月・金 17:00 の枠に入れ、Drive の画像を添付できるようにする — セッション履歴
date: 2026-12-31
sidebar:
  hidden: true
---

# セッション履歴

> 2026-12-31 のセッション作業ログ。

← [報告書へ戻る](../../reports/20261231_postcal_import_long_slot_drive_images/)

---

## よーん *(22:12 JST)*

scripts/postcal_import.py の未コミットの変更（drive_images と長文の既定枠）を確認して、commit して master に push して

### Claude *(22:12 JST)*

*[ツール: `Bash`, `Bash`, `Bash`, `Bash`]*

`scripts/postcal_import.py` を確認して commit し（1d465611）、master に push しました。

**変更の中身**
- **長文の既定枠**：`kind: long`（W001）の予約が入っていない新規ファイルは、月曜か金曜の 17:00 のうち、いちばん近い空き枠に入ります。`postcal/kinds.py` の週間計画（月・金 17 時＝長文）と同じ枠です。
- **drive_images**：予約ファイルの冒頭に Drive のファイル ID を書くと、取り込むときに Drive から画像を取ってきて添付します。
  - 取得には既存の `drive_get.sh` を使います。
  - png・jpg・gif だけを受け付けます。拡張子ではなくファイルの中身で判定し、サイズの上限もあります。
  - これまでの `images`（X の URL）と合わせて、4 枚までです。
  - 取得に失敗した画像は飛ばしてログに残します。投稿文の登録は止まりません。
  - 下書きを更新するとき、画像の引き継ぎは1回だけです。画面で外した画像は戻しません。この点は `images` と同じです。

**確認したこと**
- 構文に誤りはありません。参照している `kinds.IMAGE_EXT`・`kinds.MAX_IMAGES`・`db.MEDIA_DIR` はどれも存在します。
- 取り込みの試し実行（`--dry-run --no-pull`）は、エラーなく終わりました（locked 30・skip 17）。
- まだ確認していないこと：試し実行は画像を取りに行かないので、Drive からの取得は動かしていません。`drive_images` を書いた予約ファイルが初めて取り込まれるときに、ログ `logs/postcal_import.log` で確認してください。

この変更を記録しますか？`/record` で記録できます。

*[ツール: `Bash`, `Bash`]*

**変更ログ候補（未記録）**

次の変更が変更ログに記録されていません。記録するものを番号で選んでください（複数選択可）。

1. **postcal の取り込みで、長文の予約を月・金 17:00 の枠に入れ、Drive の画像を添付できるようにする**
   - 概要：
     - `kind: long` の予約は、月・金 17:00 のうちいちばん近い空き枠に入ります（週間計画の長文枠）。
     - 予約ファイルの冒頭に `drive_images` で Drive のファイル ID を書くと、取り込むときに画像を取ってきて添付します。
   - 関連コミット：`1d465611 postcal_import: drive_images で Drive の画像を添付、長文（kind: long）の既定枠を月・金 17:00 に`
   - 変更ファイル：`scripts/postcal_import.py`
   - 関連する過去の変更：
     - 「postcal のカレンダーに週間投稿計画の「計画枠」を点線の灰色枠で表示」
     - 「リライトを予約ファイル方式にして postcal で確認・予約する形に変更し…」
2. **drivemcp_put_remote.sh を、いまの Drive MCP の接続名と引数名に合わせる**
   - 概要：リモートから Drive に上げるスクリプトを2点直しました。
     - 接続名を Google_Drive に変えました。
     - `create_file` の引数を `title` / `base64Content` / `contentMimeType` / `parentId` に変え、Google 形式への変換を止めました。
   - 関連コミット：`38d328b2 fix: drivemcp_put_remote.sh を現在の Drive MCP の接続名・引数名に追従`（別のセッションの作業）
   - 変更ファイル：`scripts/drivemcp_put_remote.sh`
   - 関連する過去の変更：なし
3. **発信軸の整理を別のセッションで続けるための引き継ぎメモを追加**
   - 概要：`docs/plans/hasshinjiku_handoff.md` を新設しました。確定したこと、案の段階のこと、残りの作業、使うデータの場所を書いています。その後、リモートのセッションが5回更新しています。
   - 関連コミット：`ff6e5ef4`（作成）、`5da39764`・`0d25802f`・`d9d43082`・`f35a2155`・`a185905e`（更新）
   - 変更ファイル：`docs/plans/hasshinjiku_handoff.md`
   - 関連する過去の変更：なし

すべて記録しない場合は「スキップ」と送ってください。

---
