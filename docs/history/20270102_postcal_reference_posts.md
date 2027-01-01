---
title: postcal に「参考投稿」（参考になる投稿のストック）を追加 — セッション履歴
date: 2027-01-02
sidebar:
  hidden: true
---

# セッション履歴

> 2027-01-02 のセッション作業ログ。

← [報告書へ戻る](../../reports/20270102_postcal_reference_posts/)

---

## よーん *(21:56 JST)*

postcal に、参考になる投稿を保存しておく機能を追加して。そこに保存された投稿をあとから見返して参考にしたり、エージェントに渡して分析してもらったりしたい。

### Claude *(21:56 JST)*

*[ツール: `Bash`, `Bash`, `Bash`, `Bash`, `Bash`, `Write`, `Write`, `Write`, `Bash`, `Write`]*

実装は一通り書き終えたので、これから手元で動作確認（画面・API・クライアント）をします。

*[ツール: `Bash`, `Bash`, `Read`, `Read`, `Bash`, `WrapUp`]*

postcal に「参考投稿」（`/refs`）を追加しました。まだ commit していません。手元の試験環境では画面・API・クライアントとも動きましたが、本物の X からの本文取得とブックマークレットは未確認です。

## できること

- **保存**
  - X の投稿の URL を貼ると、本文と投稿者を自動で取って保存します（無料の埋め込み用 API を使用）。
  - ブックマークレットを押すと、開いている投稿の URL・全文・投稿者が入った追加画面が開きます。文字を選択していればその部分が本文になるので、X 以外のページでも使えます。
  - 本文を手で貼るだけの保存もできます（URL は空でよい）。
- **見返す**
  - 各投稿に「参考になる点」のメモとタグを付けられます。初期タグは フック・構成・締め・題材 で、自由に追加できます。
  - タグでの絞り込みと、本文・投稿者・メモの検索ができます。
  - 本文そのものを保存するので、元の投稿が消えても残ります。
- **エージェントに渡す**
  - 画面の「エージェント用にコピー」で、チェックした投稿（なければ表示中の全件）を Markdown でコピーできます。
  - Claude のセッションや routine からは `python3 scripts/postcal_ref.py list --md [--tag フック] [--q 検索語]` で同じ Markdown を取れます。`add` で追加もできます。
  - 削除は画面からだけです。

## 未確認の点

- **URL からの自動取得**：この環境から X の埋め込み用 API に届かないため、応答を模したデータでしか試していません。長文の投稿は途中で切れる可能性があり、その場合は編集画面で貼り直す形にしています。
- **ブックマークレット**：X の画面を模したページでは動きましたが、本物の X では試していません。
- **反映**：VPS で `git pull` のあと postcal の再起動が必要です。

## 変更ファイル

- 新規：`postcal/refs.py`、`postcal/templates/refs.html`、`postcal/templates/ref_form.html`、`scripts/postcal_ref.py`
- 変更：`postcal/app.py`（ルート追加）、`postcal/templates/base.html`（ナビに「参考投稿」）、`postcal/static/app.js`、`postcal/static/style.css`

`scripts/postcal_ref.py` は事前確認なしで新規作成しました（「あとで読む」の `postcal_read.py` と同じ形です）。不要なら外します。

この内容で master に commit & push してよいですか？

---

## よーん *(22:32 JST)*

cp

### Claude *(22:33 JST)*

*[ツール: `Bash`]*

master に push しました（`96057c7`）。

コミットに含めたファイル：
- 新規：`postcal/refs.py`、`postcal/templates/refs.html`、`postcal/templates/ref_form.html`、`scripts/postcal_ref.py`
- 変更：`postcal/app.py`、`postcal/templates/base.html`、`postcal/static/app.js`、`postcal/static/style.css`

画面に出すには、VPS で `git pull` のあと postcal の再起動が必要です。反映後、X の URL からの自動取得とブックマークレットを本物の投稿で一度試してください（ここでは未確認です）。

この変更を記録しますか？`/record` で記録できます。
