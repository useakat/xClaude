---
title: drivemcp_put_remote.sh を、いまの Drive MCP の接続名と引数名に合わせる
date: 2026-12-31
tags: [bugfix, infra]
sidebar:
  hidden: true
---

← [変更ログへ](../changelog/)

## 背景・動機

- `scripts/drivemcp_put_remote.sh` は、routine やリモートのセッションから Drive にファイルを上げるスクリプト（CLAUDE.md「Drive ファイルアップロードのルール」）。
- 接続名と `create_file` の引数名が古いままで、いまの Drive MCP に合っていなかった。取得側の `drivemcp_get_remote.sh` は、すでに `Google_Drive` を使っている。
- W001 の手順で、画像を Drive 経由で postcal に渡すようになった（`drive_images`）。そのため、リモートから Drive に上げる経路が要る。
- 修正は別のリモートのセッションで行った（https://claude.ai/code/session_016XC1sdmQk7QQV2aKG78LNX）。そのため、このリポジトリにはセッション履歴を置いていない。

## 実施内容

- 接続名を、UUID（`960819bd-…`）から `Google_Drive` に変えた。取得側と同じ。
- `create_file` の引数名を変えた。
  - `name` → `title`
  - `content` → `base64Content`
  - `mimeType` → `contentMimeType`
  - `parents: [folder_id]` → `parentId: folder_id`
- `disableConversionToGoogleType: True` を指定した。Google 形式に変換せず、元のファイルのまま上げるため。

## 変更ファイル

| ファイル | 変更内容 |
|---|---|
| `scripts/drivemcp_put_remote.sh` | 接続名と `create_file` の引数名を、いまの Drive MCP に合わせた |

## 確認結果

- master にコミット済み（38d328b2）。
- このセッションでは、アップロードを実際に動かして確かめていない。リモートの routine で初めて使うときに、Drive にファイルができることを確かめる。
