---
title: update-x-analytics の DRIVE_UUID typo 修正
date: 2026-12-14
tags: [bugfix]
sidebar:
  hidden: true
---

← [変更ログへ](../changelog/) ｜ [セッション履歴→](../../history/20261214_update_x_analytics_drive_uuid_fix/)

## 背景・動機

2026-12-01 の月次リマインドroutineで「11月分CSVアップ済み」を確認後、よーんが残りの期間分（11/15〜11/30）をアップロードしたのを受けて `update-x-analytics` エージェントを実行したところ、`scripts/fetch_x_analytics_csv.py` が Drive MCP サーバーを呼び出せずエラーになった。

原因は、スクリプト内の `DRIVE_UUID = "Google_Drive"`（アンダースコア）が、実際に設定されている MCP サーバー名 `"Google-Drive"`（ハイフン）と一致していなかったこと。`get_drive_config()` が `config["mcpServers"][DRIVE_UUID]` でこのキーを引くため、不一致のまま使われ続けると Drive 検索・ダウンロードの両方が失敗する状態だった。

## 実施内容

- `scripts/fetch_x_analytics_csv.py` の `DRIVE_UUID` を `"Google_Drive"` → `"Google-Drive"` に修正
- 修正後、`update-x-analytics` を実行し、11/15〜11/30 分CSV（`account_analytics_content_2026-11-15_2026-11-30.csv`）の取込に成功（マッチ件数 56件 / CSV総投稿数 123件、168セル更新）を確認

## 変更ファイル

| ファイル | 変更内容 |
|---|---|
| `scripts/fetch_x_analytics_csv.py` | `DRIVE_UUID` を `"Google_Drive"` から `"Google-Drive"` に修正 |

## 確認結果

修正後に `update-x-analytics` を実行し、X投稿一覧シートの 詳細表示（AA）・リンククリック（AB）・フォロー増（AC）列が正常に更新されることを確認した。
