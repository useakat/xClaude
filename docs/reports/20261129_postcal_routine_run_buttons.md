---
title: postcal のカレンダーに「短文作成」「リライト作成」ボタンを追加（routine を API トリガーで起動）
date: 2026-11-29
tags: [workflow, infra]
sidebar:
  hidden: true
---

← [変更ログへ](../changelog/) ｜ [セッション履歴→](../../history/20261129_postcal_routine_run_buttons/)

## 背景・動機

よーんから、画面から短文とリライトの routine を実行させたいと依頼があった。最初の案は「計画枠から開く新規予約画面にボタンを置き、押した枠に下書きを入れる」だったが、計画を見たよーんが「カレンダーページに『短文作成』と『リライト作成』の 2 つのボタンを置く。下書きは従来どおり最寄りの空き枠に入れる」に変更した。

## 実施内容

- カレンダー画面の「↻ 更新」の右に「＋ 短文作成」「＋ リライト作成」を置いた
- 押すと確認ダイアログが出る。進めると、postcal が routine の API トリガーを呼んで起動する

| ボタン | 起動する routine | ID |
|---|---|---|
| 短文作成 | z01 X短文投稿 原稿作成 | `trig_018f2gJJwYQ46UifKPtXjq27` |
| リライト作成 | X リライト投稿 原稿作成（writer-xrewrite） | `trig_01Jn62j264FebEPFm4Az1mNP` |

- 起動できると、カレンダーに「routine を起動しました」と、そのセッションを開くリンクを表示する
- routine は予約ファイルを push するところまでを行う。下書きは、従来どおり取り込み処理が最寄りの空き枠に入れる（10 分ごと、または「更新」ボタン）
- 同じボタンは、起動から 2 分間は起動しない（二重起動の防止）
- トークンが未設定・無効、routine が見つからない、回数の上限のときは、それぞれの内容をカレンダーに表示する
- 起動用トークンは `postcal/data/routine_tokens.json` に置く（git 管理外・権限 600）。形は `{"short": "…", "rewrite": "…"}`。よーんが claude.ai の画面で 2 つ発行し、設定した

## 変更ファイル

| ファイル | 変更内容 |
|---|---|
| `postcal/kinds.py` | `ROUTINES`（ボタンのキー → 表示名・routine の ID）を追加 |
| `postcal/app.py` | `POST /routines/{key}/run`（`run_routine`）と `_fire_routine()` を追加。`calendar_view` がセッションのリンクを受け取る |
| `postcal/templates/calendar.html` | 2 つのボタンと、メッセージ内の「セッションを開く」リンクを追加。ボタンの行を 1 つにまとめた |
| `postcal/static/style.css` | ボタンの行のスタイルを変更 |
| `postcal/templates/base.html` | style.css のキャッシュ更新用の番号を変更 |

`scripts/postcal_import.py`、routine のプロンプト、`projects/z01/spec.md`、`/writer-xrewrite` は変えていない。

## 設計判断

- **起動は routine の API トリガーを使った**（`POST https://api.anthropic.com/v1/claude_code/routines/{ID}/fire`、`Authorization: Bearer <トークン>`）。VPS で `claude -p` を動かす案は、routine のプロンプトを二重に持つことになるため採らなかった
- **トークンは routine ごとに claude.ai の画面でしか発行できない**（Edit → Trigger の＋ → API → Generate token。表示は一度だけ）。そのため発行と設定はよーんの手作業にした。チャットには貼らず、サーバーのファイルに直接書く
- **下書きは最寄りの空き枠に入れる**（よーん決定）。押した枠に入れる案は、作成依頼を記録するテーブルと取り込み処理の変更が必要だった。採らなかったので、取り込み処理は変えずに済んだ
- **画面に出すセッションのリンクは `https://claude.ai/code/session_…` の形だけ通す**。URL のパラメータで渡すため、他のサイトへのリンクを作れないようにした
- 二重起動の防止は、postcal のプロセス内に最後の起動時刻を持つだけにした。postcal を再起動すると消えるが、確認ダイアログもあるので十分と判断した

## 確認結果

- 代役の API サーバーと、別ポートで起動した postcal で試験した
  - 正しいトークン：303 で「routine を起動しました」とセッションのリンクが返る。代役のサーバーには、正しいパス・`Authorization`・`anthropic-version: 2023-06-01`・`anthropic-beta: experimental-cc-routine-2026-04-01` が届いた
  - 直後にもう一度：「起動したばかりです。120 秒待ってから押してください」
  - 無効なトークン：「起動に失敗しました（HTTP 401 トークンが無効です）」
  - 存在しないキー：404
  - `session` に claude.ai 以外の URL を入れても、リンクは出ない
- 本番の postcal を再起動し、`/healthz` が 200、ボタンが 2 つ出ることを確認した。トークン未設定の時点では「起動用トークンが未設定です」と表示された
- その後よーんがトークンを設定した。2 つとも値が入っていて形式が正しいことだけ確認した（中身は表示していない）
- **本番の routine は、この報告書を書いた時点ではまだ一度も起動していない**。ブラウザでの見た目も確認していない
- X / Threads への投稿は行っていない

## 今後の課題

- 本番での初回の起動は、よーんがボタンを押して確認する
- routine の API トリガーは研究プレビュー扱いで、仕様が変わる可能性がある。変わった場合は、ボタンが失敗のメッセージを出す
- 起動回数の上限は routine ごとに 1 時間 30 回。実行分は、通常の routine と同じく利用枠を消費する
- リライトは元の投稿を routine が選ぶので、短文・ワンポイント・長文のどれになるかは起動時には分からない
