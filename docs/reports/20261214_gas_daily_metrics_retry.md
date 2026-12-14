---
title: 日次メトリクス記録（GAS）が失敗したら 30 分後に最大 3 回リトライするようにする
date: 2026-12-14
tags: [infra, bugfix]
sidebar:
  hidden: true
---

← [変更ログへ](../changelog/) ｜ [セッション履歴→](../../history/20261214_gas_daily_metrics_retry/)

## 背景・動機

「日次記録」シートの 12/13 の行で、GAS が書く列（ポスト数・引用数・セルフリプ数・リプ数・活動合計・総フォロワ数・総フォロー数・note フォロワ数）が空のままだった。Threads フォロワー・インプ・プロフの列は入っていた。

調べると、次の経緯だった。

- GAS の `recordDailyMetrics`（毎朝 5 時台のトリガー）が、12/14 の実行で「We're sorry, a server error occurred. Please wait a bit and try again.」を出して失敗していた（所要 479.89 秒、Apps Script の実行履歴）。Google 側の一時エラーで、認証切れやコードの不具合ではない
- 失敗が行を作る前だったため、05:30 の Threads フォロワー記録（`record_threads_followers.py`）が「前日行が未検出のため新規追記」で 12/13 の行を作った。この行には Threads の列だけが入った
- トリガーは 1 日 1 回で、リトライがなかったので、手で動かすまで空のまま残る

## 実施内容

- `recordDailyMetrics` を、リトライ付きの外側と、本処理 `recordDailyMetricsOnce_` に分けた
- 失敗したら 30 分後に `retryDailyMetrics` を実行するトリガーを自動で作る。最大 3 回
- 毎朝のトリガーからの実行では、リトライ回数（スクリプトプロパティ `DAILY_METRICS_RETRY_COUNT`）を 0 に戻す。前日の失敗を持ち越さないため
- 失敗は例外として投げ直すので、実行履歴と失敗通知には今までどおり残る
- `clasp push`（useakat の認証 `gas/.clasprc.json` を `--auth` で指定）で本番の GAS に反映

## 変更ファイル

| ファイル | 変更内容 |
|---|---|
| `gas/DailyMetricsRecord.js` | `recordDailyMetrics` を薄い入口にし、`runDailyMetricsWithRetry_`・`scheduleDailyMetricsRetry_`・`retryDailyMetrics`・`recordDailyMetricsOnce_` を追加（58 行追加） |

## 設計判断

- **リトライは「30 分後・最大 3 回」**：一時エラーは待てば直ることが多い。X API を何度も叩かないよう、間隔を空けて回数を絞った
- **エラーは握りつぶさず投げ直す**：失敗通知（Apps Script のトリガー設定）で気づけるように残した
- **メール送信は入れない**：送信用の権限（スコープ）の追加に再承認が要るため。代わりに、トリガー画面の失敗通知を使う
- **今回は Threads 側の競合を直していない**：Threads の記録が GAS より先に行を作ること自体は残る。GAS が後から同じ行を見つけて埋めるので、GAS が成功すれば問題は出ない

## 確認結果

| 確認したこと | 結果 |
|---|---|
| 構文チェック（`node --check`） | 通った |
| 他ファイルとの名前の衝突 | なし |
| `clasp push` | 全ファイルが反映された。グローバルの認証では「権限なし」で、`--auth .clasprc.json` で通った |
| トークンのファイル `gas/.clasprc.json` | `.gitignore` 対象で、コミットに入っていない |
| リトライが実際に動くか | **未確認**。次に一時エラーが出たときに、30 分後の再実行が作られるかを実行履歴で見る |

## 今後の課題

- 12/13 の行の空の列は、エディタで `recordDailyMetrics` を手動実行して埋める（よーんの作業）
- 実行時間の上限で強制終了された場合は、エラー処理まで届かないため、リトライは作られない
- トリガー画面の「失敗通知」を毎日にしておくと、3 回とも失敗した場合に気づける（よーんの設定）
- 再発を、Threads の記録側で防ぐ案（GAS の列が空のままなら毎朝のメールで知らせる）は未着手
