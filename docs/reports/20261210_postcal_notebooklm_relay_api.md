---
title: postcal に NotebookLM 中継 API を追加し、クラウドの routine からブリッジを使えるようにする
date: 2026-12-10
tags: [infra, workflow]
sidebar:
  hidden: true
---

← [変更ログへ](../changelog/) ｜ [セッション履歴→](../../history/20261210_z01_notebook_relay_and_fact_memo/)

実装は 2026-12-04（コミット `dda35e1`）。記録が後になったので、日付は記録日にしている。

## 背景・動機

z01（X 短文）の制作で、ネタシートの数値が一次情報とずれていて、`/check-fact` のたびに本文が書き換わった（12/4 のルーシーの回。詳細は [z01 の報告書](../20261210_z01_notebook_fact_memo/)）。W001 と同じように、書く前に NotebookLM の notebook で信頼できるソースを集める形にしたい、という要望が出た。

ただ、z01 はクラウドの routine で無人実行している。NotebookLM のブリッジ（`scripts/notebooklm_browser_bridge.py`）は、SSH 越しに Windows のログイン済み Chrome を動かす方式で、クラウドからは次の理由で届かなかった。

- クラウド環境の外向き通信は HTTPS のプロキシ経由だけで、SSH のような生の TCP 接続は通らない。
- `ssh` コマンド自体が入っていない。
- 接続先（`NOTEBOOKLM_SSH_HOST`）と鍵を環境に登録しても、解決しない。

## 実施内容

- VPS の postcal に、HTTPS の受け口 `/api/nb/jobs` を追加した。依頼を受けて VPS 上でブリッジを実行し、結果を返す。
- クラウド側の呼び出し `scripts/nb_relay_client.py` を追加した。依頼を出し、終わるまで 10 秒おきに結果を取りに行く。依存は標準ライブラリだけ。
- ブリッジ本体に切り替えを入れた。SSH の接続先が無く、中継先（`NOTEBOOKLM_RELAY_URL`）がある環境では、自動で中継クライアントに切り替わる。引数・標準出力・終了コードはブリッジと同じなので、`/research_setup-sources` と `/check-fact-lim` はそのまま動く。
- `/api/nb/*` を Caddy の Basic 認証の対象外にし、代わりに専用トークン（リクエストヘッダー `X-NB-Token`）で認証する。
- `/research_setup-sources` の事前確認（古い認証ファイルの有無）を、クラウド環境では飛ばすようにした。

## 変更ファイル

| ファイル | 変更内容 |
|---|---|
| `postcal/nbapi.py` | 新規。`POST /api/nb/jobs` で依頼を受けて番号を返し、`GET /api/nb/jobs/{id}` で結果を返す。依頼の検査、トークン認証、順番待ち |
| `scripts/nb_relay_client.py` | 新規。クラウド側の中継クライアント |
| `scripts/notebooklm_browser_bridge.py` | 冒頭に切り替えを追加（依存の読み込み前に分岐。クラウドには `dotenv` と `vendor/notebooklm` の依存が入っていないため） |
| `postcal/app.py` | 受け口のルートを 2 行追加 |
| `redirect/redirects.json` | `post.usephys.net` の `public_paths` に `/api/nb/*` を追加 |
| `.claude/skills/research_setup-sources/SKILL.md` | Step 0 にクラウド環境の例外を追記 |

## 設計判断

**窓口は postcal と同じホストにした。** VPS に既に HTTPS の受け口（Caddy）と postcal のアプリがあり、DNS や証明書の追加が要らない。パスで分け、画面側は今までどおり Basic 認証、`/api/nb/*` だけトークン認証にした。

**中継できる操作を絞った。** トークンが漏れたときの被害を小さくするため。

| 操作 | 中継 | 理由 |
|---|---|---|
| `list` / `create` / `list-sources` / `ask` / `deep-research` | する | 既存のソースを壊さない |
| `add-source` | する（`https://` の URL だけ） | Deep Research が肝心の一次情報を拾わなかったときに足せる。漏れても既存のソースは消えない |
| `add-text` | しない | 嘘の文章を「ソース」として入れられ、照合が汚染される |
| `delete-source` | しない | notebook のソースを消される。戻せない |

削除と文章の追加が必要なときは、ブリッジに直接届く環境で実行する。notebook は共通なので、結果はクラウドからも見える。

**トークン未設定なら受け口ごと無効（503）。** 認証なしで開いた状態にならない。トークンは環境変数 `POSTCAL_NB_TOKEN` か `postcal/data/nb_relay_token`（1 行）から、依頼のたびに読む。差し替えに postcal の再起動は要らない。

**「依頼して、あとで取りに行く」方式にした。** Deep Research は数分かかり、クラウドのプロキシは長い接続を切ることがある。

**検討して採らなかった案**

- VPS が前もって notebook だけ作る案：クラウド側の照合（`/check-fact-lim`）が notebook に届かないので、照合を別手段にする必要がある。
- z01 の制作ごと VPS に移す案：routine の作り直しになる。
- notebook を使わず、WebSearch で事実メモを作る案：今の環境だけで動くが、ソースの質が落ち、W001/W002 に昇格するとき notebook を引き継げない。

## 確認結果

**ローカル（偽のブリッジ）**

- トークンなし・誤ったトークンは 401。
- 許可していない操作（`delete-source`・`add-text`）、不正な notebook ID、オプション風の文字列、`http://` や `file://` の URL は拒否。
- 作成・照合・Deep Research・URL 追加の往復と、終了コードの引き継ぎを確認。

**本番（クラウド → VPS → Windows の Chrome → NotebookLM）**

よーんが VPS の反映、トークンの設置、クラウド環境の環境変数（`NOTEBOOKLM_RELAY_URL`・`NOTEBOOKLM_RELAY_TOKEN`）とネットワーク許可（`post.usephys.net`）を済ませたあとに確認した。

| 操作 | 結果 |
|---|---|
| 一覧 | 152 件を取得 |
| 作成 | `nb_ルーシー太陽電池展開不良_2026-12-04` を作成 |
| Deep Research | ソース 55 件を取り込み（下の不具合あり） |
| 照合（`ask`） | 出典つきの回答を取得 |
| URL 追加 | NASA の記事 1 件を追加（55 → 56 件） |
| `/check-fact-lim` | 中継経由で複数回完走 |

**出た不具合と原因**

Deep Research の途中で、依頼が中継から消えた（結果の取得が 404）。直後の依頼では Windows 側に Chrome が残っていて 1 回失敗し、再実行で通った。原因は、その時間帯に postcal を手で再起動していたこと。中継は依頼の状態をメモリだけで持つので、再起動すると実行中の依頼が消える。中継の不具合ではなかった。

## 今後の課題

- **postcal を再起動すると、実行中の中継が切れる。** z01 の routine が走っている時間帯（原稿作成に 10〜15 分）の再起動は避ける。無人フローの側は、失敗したら 1 回やり直し、だめなら従来の `/check-fact` に切り替える（z01 の spec に記載）。
- 結果をファイルに残す、ブリッジを postcal と別枠で動かす、といった強化は、原因が手動の再起動と分かったので見送った。
- この記録のあと、12/5 に中継の同時処理（3 件まで）が入っている。[NotebookLM ブリッジを同時に使えるようにする](../20261205_notebooklm_bridge_concurrent/) を参照。
