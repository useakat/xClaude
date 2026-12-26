---
title: スキル一覧
description: Claude Code で使用できるスキルの一覧
---

スキルは `.claude/skills/` に定義されており、チャットで `/スキル名` と入力して呼び出す。

## コンテンツ制作

| スキル | 用途 |
|---|---|
| [closing-post](/xClaude/skills/closing-post/) | 本文がある X 投稿の締めの文だけを、余韻が残る形に作り直す。プロジェクトの締めの型に沿って型を分けた10案を出し、対話で絞り、候補を「素朴な読者」役のサブエージェントに本文ごと1案ずつ読ませて、余韻・読後に残るもの・唐突さを確かめ、確定する。`--auto` を付けると対話なしで案出し→読者役→選定まで自動で行う。第1引数に本文ファイルのパス（または本文そのもの）、`--n <件数>` で1回に出す案の数（既定10）を受け取る。本文は書き換えない。note には非対応。 |
| [draft_xstory](/xClaude/skills/draft_xstory/) | X長文ストーリー投稿（what_id W001）のネタ選定から下書き作成、ファクトチェック、トンマナチェック、Gmail下書き作成まで自律実行する |
| [expand-post](/xClaude/skills/expand-post/) | フック・本文・締めが揃った X 短文を元に、長文（既定700字以内）に膨らませる。短文を「素朴な読者」役に読ませて「もっと知りたいこと」を集め、驚きを支える疑問だけを選び、notebook で事実を確かめてから本文中で答える。短文のフックと締めはそのまま膨らませ、問いの答えが驚きになる構成にする。フックの引き・読者・事実・知識ある読者のチェックを、決めた順に1つずつ、最大回数まで回し、長文案を題材ごとのフォルダ（`projects/<プロジェクト>/<日付>_<題材>/`）に保存する。`--auto` で対話なしで保存まで行う。第1引数に短文の予約ファイルのパス（または短文そのもの）、`--max <字数>` で上限を受け取る。短文は書き換えない。 |
| [hook-post](/xClaude/skills/hook-post/) | 本文がある X 投稿の冒頭フックだけを作り直す。型を分けて10案を出し、対話で絞り、候補を「素朴な読者」役のサブエージェントに1案ずつ読ませて引きと想像のずれを確かめ、確定する。`--auto` を付けると対話なしで案出し→読者役→選定まで自動で行う。第1引数に本文ファイルのパス（または本文そのもの）、`--n <件数>` で1回に出す案の数（既定10）を受け取る。本文は書き換えない。note の書き出しには非対応。 |
| [long-post](/xClaude/skills/long-post/) | フック・本文・締めが揃った X 短文を元に、構成から組み直した長文（既定500〜700字）を対話で作る。短文を読者役5体に自由に読ませて「もっと知りたい点・わかりづらい点」を集め、複数の疑問に答える構成案を目次の形で8案出し、選んだ2〜3案を実際に書き比べて1案に決める。決めた案は、構成を変えない条件で、読者・事実・知識ある読者・ブランド・よーん検品を順に1つずつ回し、最後に `/closing-post` で締めを作り直して、題材ごとのフォルダ（`projects/<プロジェクト>/<日付>_<題材>/`）に保存する。第1引数に短文の予約ファイルのパス（または短文そのもの）、`--max <字数>` で上限を受け取る。短文は書き換えない。 |
| [note-quick](/xClaude/skills/note-quick/) | note-quick スキル |
| [plan-xnote-funnel](/xClaude/skills/plan-xnote-funnel/) | ネタ選定の直後に、X長文（W001）→ note（W002）の導線を前提とした「分割設計」を対話で確定する上流スキル。X長文でどこまで書くか／有料 note の“売り”に何を温存するか／セルフリプ文面まで決め、共有ブリーフ funnel-brief.md に保存する。本文は書かず、W001・W002 の制作に委譲する。 |
| [title-note](/xClaude/skills/title-note/) | 確定した本文から note 記事のタイトルを対話で決める。「タイトルだけで内容がわかる」案を型を分けて5つ出し、よーんの採否・自作案・修正指示に応じて案を出し直し、絞り込んだ候補を「素朴な読者」役のサブエージェントに1案ずつ読ませて誤読と引きを確かめ、確定する。第1引数に本文ファイルのパス（または本文そのもの）、`--max <字数>` で上限（既定50字）を受け取る。本文は書き換えない。 |
| [writer-note-light](/xClaude/skills/writer-note-light/) | よーんが自分で書くライトな note 記事（3000字前後・ジャンル不問・W009）の執筆を対話で補助する。ネタを受け取り、NotebookLM でソースを集めて材料記事（検品済み・タイトル5案つき）を書き、よーんの下書きにファクトチェック→素朴な読者チェック→知識ある読者チェックをかけて指摘と修正案を出し、最後にサムネイル・ハッシュタグ・note 下書き保存まで行う。本文は書き換えない。W002（執念の物語の有料記事）とは別系統。 |
| [writer-xnews](/xClaude/skills/writer-xnews/) | writer-xnews スキル |
| [writer-xonepoint](/xClaude/skills/writer-xonepoint/) | X用ワンポイント解説投稿を1本作成する。受け取ったネタ情報をもとに投稿原稿を生成する。 |
| [writer-xpost](/xClaude/skills/writer-xpost/) | X投稿用の汎用 writer。投稿テーマと文字数範囲を受け取り、作業フォルダの spec.md/plan.md/brand.md に従って「フォーカス決定→冒頭フック決定→本文作成」を全自動でこなし、X投稿（冒頭フック→本文→締め）を1本作成する。ユーザー確認なし。 |
| [writer-xpromo](/xClaude/skills/writer-xpromo/) | W002 の公開済み note 記事をランダムに1本選び、140字の販促投稿（本文＋note 導線セルフリプ）を3案作ってよーんに選んでもらい、採用案を予約ファイル（`outputs/scheduled-posts/w007/`）にして push する（postcal に金曜 6:00 枠の仮日時で下書き登録され、よーんが画面で「投稿予約」を押すと投稿される。X への投稿は行わない） |
| [writer-xqa](/xClaude/skills/writer-xqa/) | X 上の質問への回答投稿を 1 本作成する。長文化を避け、3 段以内・400 字以内に圧縮し、超える内容は note 誘導で切り上げる。 |
| [writer-xrewrite](/xClaude/skills/writer-xrewrite/) | 過去の伸びた X 投稿（半年以上前・未リライト・IMP 5,000 以上の全候補からランダム）を 1 本選び、4 要素に分解して「伸びた理由」を特定したうえで、回数で決まる方式（①冒頭を変える→④驚きの軸を変える→②結末先行→③主人公・視点を変える）でリライトし、z01 と同じチェック（reader/fact/critic/brand/yohn）を通して予約ファイル（`outputs/scheduled-posts/rewrite/`）を 1 本作って push する（postcal に毎週土曜 20 時枠の仮日時で下書き登録され、よーんが画面で「投稿予約」を押すと投稿される）。what_id は元の what_id に r を付ける（W001r/W003r/z01r）。ユーザー確認なし全自動。投稿は行わない。 |
| [writer-xselfreply](/xClaude/skills/writer-xselfreply/) | X 本体投稿の直下に付けるセルフリプ誘導文を作成する。本編テキストと誘導先（note 記事 URL／プロフ）を受け取り、版管理された生成ルール（現行 v1＝ボイジャー型）に従って本編のフォーカスに合わせた誘導1文＋URL を3案作り、採用案と版を logs/selfreply_records.csv に記録する。N4（セルフリプ誘導文）の検証用。 |
| [writer-xshort](/xClaude/skills/writer-xshort/) | 4シート（onePointNeta/noteNeta/newsTopics/thoughts）からランダムに1件ネタを選び、135-140文字の短文原稿を作成してGmail下書きに保存する（投稿は行わず下書き作成のみ）。ユーザー確認なし全自動。 |
| [writer-xstory](/xClaude/skills/writer-xstory/) | 宇宙探査や科学発見の執念の物語をテーマにした、X長文投稿を日本語で作成する。テーマを受け取り、Xの投稿文を出す。 |

## レポート生成

| スキル | 用途 |
|---|---|
| [reporter-daily](/xClaude/skills/reporter-daily/) | X・note・threads 運用の日報を作成し、docs/reports/daily/ に保存する。スプレッドシートから前日の数値を取得し、投稿実績をもとに特記事項をAI生成する。 |
| [reporter-monetization](/xClaude/skills/reporter-monetization/) | 月次マネタイズ運用状況レポートを作成し、docs/reports/monetization/ に保存する。X・threads 投稿の型別成績（3ヶ月推移）、note マネタイズと X/threads→note 導線（CTR/CVR/売上）、来月のマネタイズ計画案（運用・導線の修正案）を、monetization_metrics.py の集計をもとに生成する。 |
| [reporter-monthly](/xClaude/skills/reporter-monthly/) | X・note 運用の月報を作成し、docs/reports/monthly/ に保存する。スプレッドシートから月次集計値・note売上を取得し、日報・週報をもとに総評と翌月改善計画をAI生成する。Xクリエイター収益は 0円 をデフォルトで保存（実値判明後に手動更新）。 |
| [reporter-monthly-ops](/xClaude/skills/reporter-monthly-ops/) | 月次の発信運用振り返りレポートを作成し、docs/reports/ops-monthly/ に保存する。週次の発信運用振り返り（reporter-weekly-ops）の 1 か月分を束ね、運用遵守の月間達成状況・プロジェクト別の月間実績と前月比・週次アクションの消化率・学びの蒸留・仮説と施策の月次総括・来月の運用方針を出す。数値月報は reporter-monthly、売上・導線は reporter-monetization が担当（役割分担）。 |
| [reporter-weekly](/xClaude/skills/reporter-weekly/) | X・note 運用の週報を作成し、docs/reports/weekly/ に保存する。スプレッドシートから週次集計値を取得し、日報をもとに「やったこと」「来週タスク」をAI生成する。 |
| [reporter-weekly-ops](/xClaude/skills/reporter-weekly-ops/) | 週次の発信運用振り返りレポートを作成し、docs/reports/ops-weekly/ に保存する。プロジェクト別（W001/W003/z01ほか）の投稿実績と伸び・沈みの要因を分析し、前週アクションの消化確認と来週の運用アクションを生成する。数値週報は reporter-weekly、月次マネタイズは reporter-monetization が担当（役割分担）。 |

## リサーチ・分析

| スキル | 用途 |
|---|---|
| [add-neta](/xClaude/skills/add-neta/) | 与えられたネタ（URL または テキスト）を読み、5つのネタシート（newsTopics/onePointNeta/noteNeta/thoughts/teisuNeta）のどれに追加すべきか判断して、そのシートの列構成に合わせて追記する。重複チェック・No採番・追加日の記入まで自動で行う。 |
| [analyze-target](/xClaude/skills/analyze-target/) | analyze-target スキル |
| [analyze-x-posts](/xClaude/skills/analyze-x-posts/) | analyze-x-posts スキル |
| [classify-followers](/xClaude/skills/classify-followers/) | フォロワー全件をペルソナ分類し、前回分類との差分（新規・アンフォロー・消滅）を更新する。初回は全件LLM分類、2回目以降は差分のみを分類して既存JSONに追記・削除する。 |
| [deep-research](/xClaude/skills/deep-research/) | deep-research スキル |
| [fetch-x-reactions](/xClaude/skills/fetch-x-reactions/) | 特定の X ポストへのリプライ（ツリー内の返信を含む）と引用リポストの文面を X API で全件取得し、CSV にして渡す。ポスト URL または tweet_id を受け取り、費用見積もり→取得→CSV 送付まで行う。投稿者本人の投稿とリツイートは既定で除外。 |
| [ops_analyze-posts](/xClaude/skills/ops_analyze-posts/) | X投稿のパフォーマンスを集計・分析する。stats モードで平均IMP等の集計サマリー、フルモードでパターン分析＋スキル改善提案を生成・適用する。 |
| [ops_post-reactions](/xClaude/skills/ops_post-reactions/) | ops_post-reactions スキル |
| [research](/xClaude/skills/research/) | research スキル |
| [research-note-projectx](/xClaude/skills/research-note-projectx/) | research-note-projectx スキル |
| [research-plan](/xClaude/skills/research-plan/) | research-plan スキル |
| [research-trivia](/xClaude/skills/research-trivia/) | research-trivia スキル |
| [research_pain-xpost](/xClaude/skills/research_pain-xpost/) | 特定のXポストのリプライ・引用RTを取得し、読者のニーズや疑問を分析して note 記事のテーマを提案する。承認後に noteNeta シートへ追記する。 |
| [research_setup-sources](/xClaude/skills/research_setup-sources/) | テーマを受け取り NotebookLM ノートブックを作成して Deep Research でソースを収集・追加し、notebook_id を返す。 |
| [research_trivia-source](/xClaude/skills/research_trivia-source/) | research_trivia-source スキル |
| [research_xhook](/xClaude/skills/research_xhook/) | research_xhook スキル |

## 品質チェック

| スキル | 用途 |
|---|---|
| [check](/xClaude/skills/check/) | check スキル |
| [check-brand](/xClaude/skills/check-brand/) | 本文テキストを、指定した brand.md に適合させる。brand.md の「採点基準」で全項目8点以上になるまで書き直し、最後にトンマナ調整する。第1引数に brand.md パス（省略可）、残りを本文として受け取り、最終原稿とスコアサマリー・トンマナサマリーを返す。 |
| [check-critic](/xClaude/skills/check-critic/) | 原稿を「知識ある読者」になりきった別コンテキストのサブエージェントに読ませ、事実への反論・単純化しすぎの箇所・本文が触れていない前提への疑問を列挙する。改稿はせず、出力は裏取り工程（check-fact-lim / check-fact）への入力として返す。第1引数に分野ヒント（省略可）、残りを本文として受け取る。 |
| [check-fact](/xClaude/skills/check-fact/) | ファクトチェック付き品質レビュー。テキストまたは Drive ファイル ID を入力として受け付ける。 |
| [check-fact-lim](/xClaude/skills/check-fact-lim/) | ファクトチェック付き品質レビュー（NotebookLM の特定ノートブックのソースのみを根拠にする）。第1引数に notebook_id、第2引数以降にテキストまたは Drive ファイル ID を受け取る。notebook_id が「rag:<番号>」のときは、VPS 上の自前のソース保管庫（scripts/rag.py）のソースを根拠にする（予備。現在は運用で使っていない。z01 など通常の制作は NotebookLM の notebook_id を渡す）。 |
| [check-reader](/xClaude/skills/check-reader/) | 原稿を「素朴な読者」になりきったサブエージェントに読ませ、誤解を招く箇所・曖昧で意味が確定しない箇所・不自然な日本語・フック未回収を列挙して、それらがなくなるまで改稿する。第1引数にペルソナ定義ファイルパス（省略可）、残りを本文として受け取る。`--plan` を先頭に付けると【構成モード】: 執筆前の構成案（agenda）を読者役に読ませ、章ごとの疑問・期待する種明かし・難所の予感を列挙して返す（改稿はしない）。`--fold` を先頭に付けると【折り返しモード】: タイムラインで実際に見える冒頭280weight分だけを読者役に読ませ、「さらに表示」を押したくなるかを判定して改稿する。 |
| [check-yohn](/xClaude/skills/check-yohn/) | よーん本人の過去の修正指摘（W001/W002/W003/Z01 のセッション履歴・のべ1400発言）から蒸留した検品ペルソナに原稿を読ませ、「よーんならどこを直させるか」を先回りして列挙・改稿する最終検品。ユーザー提示の直前に実行し、指摘が出なくなるまで改稿する（最大3ループ）。ペルソナは共通コア＋プロジェクト別補足（w001/w003/z01）で、作業フォルダから自動選択。第1引数にペルソナ定義ファイルパス（省略可）、残りを本文（またはファイルパス）として受け取る。 |

## メール・通知

| スキル | 用途 |
|---|---|
| [mond-letter-reply](/xClaude/skills/mond-letter-reply/) | letter-notify@mond.how からの未処理レターを読み取り、Claude Opus で回答を生成して Gmail 下書きを作成する |

## 画像・同期

| スキル | 用途 |
|---|---|
| [hashtag-note](/xClaude/skills/hashtag-note/) | hashtag-note スキル |
| [make-infographic](/xClaude/skills/make-infographic/) | make-infographic スキル |
| [notebooklm](/xClaude/skills/notebooklm/) | notebooklm スキル |
| [sync-to-drive](/xClaude/skills/sync-to-drive/) | sync-to-drive スキル |
| [visual_infographic](/xClaude/skills/visual_infographic/) | visual_infographic スキル |
| [visual_section-imager](/xClaude/skills/visual_section-imager/) | draft/image-plan_final.md（H2ごとに1案へ確定済み）を入力に、まず image/plan.md・image/brand.md を読み、写真以外の各セクションについて design-brief（image/design-brief_template.md がテンプレ・design-brief_example.md が例）を作成してユーザー承認を得る。承認後、その design-brief をもとに図解・イメージのプロンプトを作成して再度承認を得る。図解プロンプトは infographic_template.md を全体ベースに「図解の構成・レイアウト」を infographic_layout_* から選択（合わなければ自由記述）。最終承認後、図解は NotebookLM で各3枚生成、イメージは外部の画像生成AI（nano banana 等）で生成してもらう。写真画像案はスキップ。 |
| [visual_section-planner](/xClaude/skills/visual_section-planner/) | 記事の本文を入力に、プロジェクトの image/plan.md・image/brand.md（セクション画像の目的・トーン）を読んでから、H2セクションごとに画像案を3つ考え、各画像（図解／イメージ／写真Web取得）の説明を、セクション分けしたmarkdown形式で出力し、draft/image-plan.md に保存する。生成プロンプトは書かず画像の説明のみ。 |

## 運用・記録

| スキル | 用途 |
|---|---|
| [record](/xClaude/skills/record/) | 変更・実装の記録を残す。docs/changelog.md と直近の git ログを照合し、未記録の変更候補をよーんに提案する。承認後に報告書と変更ログエントリを作成して git push する。 |
| [record-note-posts](/xClaude/skills/record-note-posts/) | note.com の投稿情報（ビュー・スキ・インプレッション・コメント・売上・サムネ・ハッシュタグ）を取得して Google Sheets の「note投稿一覧」シートに記録・更新し、流入元の日別内訳を「note流入元」シートへ同期する。新規記事を検知したら outputs シートにも自動記録する。 |
| [save-session](/xClaude/skills/save-session/) | save-session スキル |
| [sync-x-note-analytics](/xClaude/skills/sync-x-note-analytics/) | outputs/X投稿一覧/note投稿一覧/note購入記録 を集約して「Xnote導線記録」シートを再生成する。W001 ごとの IMP・リンクCTR・購入CVR・売上を 1 行 1 投稿の集計シートにまとめる。 |

## 設定・保守

| スキル | 用途 |
|---|---|
| [update-permissions](/xClaude/skills/update-permissions/) | このセッションでよーんが許可を求められた操作を一覧表示し、settings.json の permissions.allow への追記を提案する。 |

## 廃止・非推奨

| スキル | 用途 |
|---|---|
| [daily-xonepoint](/xClaude/skills/daily-xonepoint/) | 【非推奨】Xのワンポイント解説投稿の制作フロー。現在は projects/w003/spec.md を正として直接実行するため、このスキルは基本的に使わない。 |
| [sync-to-sheets](/xClaude/skills/sync-to-sheets/) | sync-to-sheets スキル |
| [writer_note-story](/xClaude/skills/writer_note-story/) | writer_note-story スキル |

