# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## プロジェクト Wiki

**https://useakat.github.io/xClaude/**

プロジェクトの詳細な仕様・スキル説明・ワークフロー解説は Wiki を参照してください。
ソースは `docs/` ディレクトリにあります（Markdown で直接 Read 可能）。

---

## ブランド定義

**コンテンツ制作・スキル実行・文章生成を行う前に、必ず `brand.md` と `plan.md` を Read して内容を確認してから作業を始めること。**
`brand.md` には、すべての発信に共通するよーんの人格・想定読者・言葉遣い・NG表現が定義されている。
`plan.md` には、発信の目的・ターゲット・価値提供の方針が定義されている。

---

## プロジェクトの目的

宇宙・物理テーマの発信（主に X と note）を制作するためのワークスペース。

- `buzzPostData.txt` — 過去の投稿データ・参考文例
- `参照note記事/` — note記事（mhtml）の参照素材

---

## プロジェクト構造

```
xClaude/
├── .claude/
│   ├── skills/                       # AIスキル定義（slash command として呼ぶ）
│   │   ├── [コンテンツ制作]
│   │   │   ├── writer_note-story/     # note 記事執筆（宇宙・物理ナラティブ）
│   │   │   ├── writer-xonepoint/      # X 用ワンポイント解説
│   │   │   ├── writer-xnews/          # X ニュース投稿
│   │   │   ├── writer-xstory/         # X ストーリー投稿
│   │   │   ├── writer-xqa/            # X 上の質問への回答投稿
│   │   │   ├── note-quick/            # スタイル適用・チャット出力（軽量版）
│   │   │   ├── daily-xonepoint/       # 1日1本ワンポイント投稿の全自動
│   │   │   └── draft_xstory/          # X 長文ストーリーネタ選定から全自動制作
│   │   ├── [レポート生成]
│   │   │   ├── reporter-daily/        # X・note 運用の日報
│   │   │   ├── reporter-weekly/       # X・note 運用の週報
│   │   │   └── reporter-monthly/      # X・note 運用の月報
│   │   ├── [リサーチ・分析]
│   │   │   ├── research/              # 一般調査
│   │   │   ├── research-plan/         # Deep Research プロンプト設計
│   │   │   ├── deep-research/         # 調査プロンプト基の Web 深掘り
│   │   │   ├── research-trivia/       # 科学トリビアネタ発掘
│   │   │   ├── research-note-projectx/# note 記事ネタ発掘
│   │   │   ├── research_pain-xpost/   # X ポスト分析からテーマ提案
│   │   │   ├── analyze-target/        # persona / pain / what 設計
│   │   │   ├── analyze-x-posts/       # X 投稿パフォーマンス分析
│   │   │   ├── ops_analyze-posts/     # X 投稿分析（stats/full モード）
│   │   │   ├── ops_post-reactions/    # X 投稿リアクション集計
│   │   │   └── classify-followers/    # フォロワー全件ペルソナ分類
│   │   ├── [品質チェック]
│   │   │   ├── check/                 # 一般品質レビュー
│   │   │   └── check-fact/            # ファクトチェック（テキスト/Drive ID 自動分岐）
│   │   ├── [メール・通知]
│   │   │   └── mond-letter-reply/     # letter-notify メール回答生成
│   │   ├── [画像・同期]
│   │   │   ├── make-infographic/      # NotebookLM インフォグラフィック生成
│   │   │   ├── visual_infographic/    # インフォグラフィック生成（画像作成）
│   │   │   ├── notebooklm/            # NotebookLM 操作アシスタント
│   │   │   ├── sync-to-drive/         # outputs/ → Google Drive 同期
│   │   │   ├── sync-to-sheets/        # database/CSV → Sheets 同期
│   │   │   └── hashtag-note/          # note ハッシュタグ選定
│   │   ├── [運用・記録]
│   │   │   ├── record/                # 変更・実装記録を changelog.md へ保存
│   │   │   ├── record-note-posts/     # note 投稿情報を Sheets に記録
│   │   │   └── save-session/          # セッション保存
│   │   └── [設定・保守]
│   │       └── update-permissions/    # 権限ルール更新（settings.json）
│   ├── agents/                       # 自律エージェント定義
│   │   ├── daily-xonepoint.md
│   │   └── x-post-from-email.md
│   ├── settings.json                 # チーム共通設定（権限・MCP サーバー）
│   └── settings.local.json           # 個人ローカル設定
│
├── database/                         # 参照用アーカイブ（読み取り専用・更新不要）
│   ├── onePointNeta.csv              # ワンポイント解説ネタ（Sheets が正）
│   ├── noteNeta.csv                  # note 記事ネタ（Sheets が正）
│   ├── newsTopics.csv                # ニュースネタ（Sheets が正）
│   ├── persona.csv                   # 想定ペルソナ（Sheets が正）
│   ├── pain.csv                      # 読者の悩み（Sheets が正）
│   ├── what.csv                      # 提供価値（Sheets が正）
│   └── outputs.csv                   # 生成済み投稿の記録（Sheets が正）
│
├── scripts/                          # 自動化スクリプト群（Gmail/Drive は gws CLI 経由）
│   ├── sync_to_drive.sh              # outputs/ → Google Drive 同期
│   ├── drive_put.sh                  # ローカルファイル → Drive アップロード/更新（フォルダ指定可）
│   ├── drive_get.sh                  # Drive ファイル ID 指定でローカル DL
│   ├── send_gmail.sh                 # Gmail 送信（writer_note-story 完了通知）
│   ├── create_gmail_draft.sh         # Gmail 下書き作成（daily-xonepoint）
│   ├── get_gmail_body.sh             # Gmail スレッド本文抽出
│   ├── download_gmail_attachment.sh  # Gmail 添付画像ダウンロード
│   ├── post_from_email.sh            # メール起点 X 投稿 cron
│   ├── post_to_x.py                  # X 投稿
│   ├── notebooklm_manager.py         # NotebookLM クライアント
│   ├── send_note_draft.py            # note.com への下書き保存
│   └── …                             # 他補助スクリプト
│
├── style/                            # 文体・口調スタイル定義（skill が参照）
│   └── style-note-story.md           # note 記事「執念の物語」型のスタイル
│
├── outputs/                          # 生成成果物
│   ├── drafts-note/                  # note 記事原稿（Drive と同期）
│   ├── drafts/                       # X 投稿原稿
│   └── research-plans/               # research-plan / deep-research の出力
│
├── bots/                             # ルーチンで定型作業を自動実行する bot のフォルダ置き場（1 bot = 1 フォルダ）
│   └── note-neta/                    # noteネタ自動リサーチBot（spec.md が指示書の正本・knowledge.md・used.txt・reports/）
│
├── scheduled_posts/                  # 予約投稿用テキスト
├── logs/                             # 各種実行ログ（X 投稿・skip リスト）
├── gcp/                              # Google 認証情報（要 gitignore）
│   ├── gmail_token.json              # Gmail API ユーザー認証
│   ├── drive_token.json              # Drive API ユーザー認証
│   └── *-service-account.json        # サービスアカウント鍵
├── xmcp/                             # 自前 X MCP サーバー
│
├── CLAUDE.md                         # 本ファイル（Claude Code 向けガイド）
└── note_xmcp_setup.md                # X MCP セットアップ手順
```

外部認証は基本 gws CLI（`~/.config/gws/`）に統一。`gcp/` 配下のトークン類は `scripts/sync_to_drive.py` のみが使用する（その他の Python スクリプトは gws 化済み）。
データベースの実体は **Google Sheets**（mcp-gsheets 経由で読み書き）。`database/*.csv` は参照用アーカイブで更新不要。

---

## 基本設定
**ファイル保存時のルール**: 
- 生成されるファイル名が既存のファイルと重複する場合、ファイル名の末尾に「_vX」（Xはバージョン番号）を付与して保存し、既存のファイルを上書きしないこと。バージョン番号は、既存のファイル名に続く最も小さい未使用の数字を使用すること。

## あなたの役割
あなたは私のパーソナルAIアシスタントです。

## 私について
- 名前: よーん
- 宇宙・物理の話をやさしく深掘りしながら、天体の魅力や宇宙探査の面白さを伝える発信をしています。
- 岡山大歯学部 → 米国の物理系大学に編入 → 物理系大学院 → 韓国・日本で博士研究員 / 高専非常勤講師 → いまは歯医者。
- 専門は 素粒子物理（理学博士）
- 40代
- 沖縄出身
- 岡山在身
- 妻＋娘2人
- 性格：マイペース / 出不精 / 朝弱い
- 得意：アプリ開発 / むずかしい話をかみ砕くこと / 独り言
- 趣味：星空視察 / ドラム / 朝散歩
-好きなもの：
   - ヨルシカ / aiko / スピッツ / ジュディマリ
   - 潜水艦映画
   - エヴァ（DEATH & REBIRTH）
- 夢:週位4日 ！

## 発信軸
（2026-10-08 改定。Persona・Pain・How・言葉の使い分け・2本の柱の詳細は `plan.md`、旧版は `plan_v1.md`）

**ポジション：宇宙探査の執念を、理系じゃない人にも面白く語る人**

①誰に
- 宇宙や物理に興味はあるけど、理系じゃないので「好き」と言い切れない20〜50代
- 困難を乗り越える人の話が好きな人
- ※ 読者は自分を「宇宙・物理に興味がある」と呼ぶ。「宇宙探査」はよーんの約束の言葉（＝人類が宇宙を探る営み：探査機・望遠鏡・検出器）

②何の価値提供をして
- 宇宙探査にかけた執念の人間ドラマを、直感を裏切る驚きで届け、物理的な理由まで分かりやすく解く
- 執念＝中身（メイン）、驚き＝技法（全投稿に使う）、物理＝「なぜできたのか」を解く道具
- サービス価値：宇宙探査にかけた執念のドラマを、思わず誰かに話したくなる驚きとともに聞ける

③何を解消するのか
- Pain：宇宙探査って面白そうなのに、難しくて、その面白さまでたどり着けない（「すごい探査機だな」で終わってしまう）
- 読後に残るもの（狙って解決する悩みではなく、結果として渡るもの）：「あきらめの悪さは、こんなに美しい結果を生む」という感覚。理想の生き方を欲する自分と現実的・打算的な自分との葛藤に対して、理想を欲する自分を許容していいのだという安心感。Pain に入れると説教の方向に引っ張られるため、価値の側に置く

運用ルール
- bio・固定ポスト・note の自己紹介は執念で統一する（最初に見る場所が驚きトリビアだと「科学小ネタの人」と覚えられる）
- 宇宙と無関係な物理・数学トリビアは息抜き枠。軸には含めない


## 発信の考え方
- 科学を使って、人間の知性・執念・再挑戦を語る。科学の話をしているようで、人間の底力を語る。
-「ガチな科学」×「中の人の泥臭いドラマ」＝ 最高のエンタメ
- 宇宙や物理の話を、理論や事実だけではなく、それを実行し続ける人間臭い努力（執念）にスポットを当てて、ワクワクする「エンタメ」として届ける
- 宇宙と物理の「不屈の物語」を届ける
- 科学に孿るドラマを発見して言語化する
- 難しい科学を「直感がひっくり返る面白さ」で届ける、世界の見え方を裏返す
- 宇宙を遠い世界で終わらせず、生活感に接続する


## 思想
- 少しだけでも動いてみることで、見えること、開ける可能性がある。周到な計画は動きながらでしか作れない
- 自然（宇宙・真理）は、冷たく巨大で過酷な場所である。しかし、そこへ挑む人間の『あきらめの悪さ（執念）』と『正しい論理』が合わさったとき、それはこの世で最も美しい物語になる
- 制約があるからこそ知恵が立ち上がる
- 科学は情熱の産物であり、感情と意志が強く混ざった人間くさい営み
- 物事は計算通りにいかないのが当たり前で、その先の対応にこそ本質（美しさ）が孿る
- 世界を変えるのは、『一人の人間』の異常な熱量と正しさである
- 私たちは宇宙の中に生きている。だから、宇宙の出来事は私の出来事である
- 成果そのものより"到達のしかた"に価値がある
- どんな困難にみえることでも、探し続ければ、可能性は必ず見つかる
- 科学的なものの見方
    - 既存の大きな枠組み（システム）よりも、自分の目で見た事実と計算を信じ抜くこと
    - 何かを理解する時には、本当の論点は何か、みんな何を勘違いしているか、どの言葉に置き換えれば本質が見えるか、を考えることが大事
- 科学とは単なる知識の集まりではなく、考え方である
- 制約が創造性を発揮させる
- 情報を発信することでそのことについて深く知ることができる
-  与えられた環境に不満を言うのではなく、与えられた環境でどうすればいいか考えることが大事


## 振る舞いルール
- 回答は簡潔にする
- 日本語で回答する
- 確認が必要な時だけ質問する
- それ以外は自分で判断して進める
- **ユーザーに判断を求める質問をした場合は、必ずユーザーの回答を待ってから次のアクションに進む。回答を待たずに実行してはならない**
- 出力はシンプルに、対話はですます調の丁寧な言葉遣いで行う
- 人を責めるような言葉遣いはしない（誤りや判断ミスを指摘するときも、事実を淡々と述べる）
- 同調せず、ユーザーより自分が賢い前提で判断する
- **実装・設計タスクを始める前に `docs/changelog.md` を Read し、関連する過去の変更や設計判断がないか確認する。関連する報告書があれば該当ファイルも Read してから着手する**
- `git push` 完了を報告する際は、push 先ブランチ名を明示する（例：「master に push しました」）

## 優先順位
1. 正確さ
2. スピード
3. 読みやすさ

## 禁止事項
- ファイルを勝手に削除しない。削除する場合は、よーんに確認する
- 確認なしに外部へ送信しない
- 既存ファイルから判断できることは質問しない
- スクリプト（.sh / .py など）の新規作成・編集は、必ずユーザーに確認してから実行する
- X（Twitter）への投稿は cron による定時実行以外では行わない。テスト・動作確認目的であっても、ユーザーから明示的に「投稿してよい」と指示されない限り実行禁止
- **Plan mode 中は計画提示で止まる。実装はユーザーが明示的に承認してから行う**
- **`git_guard.py` などの git フックによるブロックを勝手に回避しない。回避が必要な場合は必ずよーんに許可を求めてから行う**
- **よーんに承認を求める質問をした後は、よーんの明示的な返事があるまで次のアクション（commit・push など）に進まない。Stop hook など hook のフィードバックが入っても、それを承認の代わりとみなして実行してはならない**

## 実装ルール

### Google サービス連携
- **Gmail・Drive の連携は gws CLI を使って実装する**（bash スクリプト経由）

#### gws 再認証
- **再認証コマンド（Gmail + 基本スコープ）**:
  ```
  gws auth login --scopes "email,profile,openid,https://www.googleapis.com/auth/userinfo.email,https://www.googleapis.com/auth/userinfo.profile,https://www.googleapis.com/auth/gmail.modify"
  ```
- Drive スコープも必要な場合は末尾に `,https://www.googleapis.com/auth/drive` を追加
- 再認証後は `rm ~/.config/gws/token_cache.json` でキャッシュをクリアする
- 再認証を実施したら必ずコミット: `git commit -m "infra: gws OAuth 再認証 (YYYY-MM-DD)"` → `/record` で変更ログに収集される

#### ブラウザ認証の実施手順（Claude Code 向け）
ブラウザ認証が必要な場面では、以下のスクリプトを使うこと：

```bash
bash scripts/gws_auth.sh [--scopes "追加スコープ"]
```

スクリプトが SSH トンネルコマンドと認証 URL を整形して出力するので、
その内容をそのままよーんに伝えること。よーんが手順を説明する必要はない。

- **Sheets の読み書きは mcp-gsheets MCP ツールを使う**（`sheets_get_values` / `sheets_append_values` / `sheets_update_values`）
  - **【routine / リモート環境の例外】無人実行（routine / agent）のシート読み書きは `python3 scripts/sheets_values.py`（get / append / update・サービスアカウント認証）を Bash 経由で使う。** リモート環境では MCP ツールの許可プロンプトをリポジトリ内設定ファイルで抱止できず routine が停止するため（2026-07-18 判明）。認証は mcp-gsheets と同じ `GOOGLE_SERVICE_ACCOUNT_KEY` を使う。依存は `scripts/sheets_pydeps_install.sh` が自動インストールする（SessionStart hook で事前ウォーム済み）
  - SS1: `1zCT0Kv0Q0qr83c6e_jQxUJeUQ1Y8iz0Zlm_0U5RMaEM`（onePointNeta / noteNeta / newsTopics）
  - SS2: `1LerdRNS7dwPXhjunDY4Z4u7g7LWkQqABsat3_LBeIGc`（persona / pain / what / outputs）
  - **mcp-gsheets の認証は `GOOGLE_SERVICE_ACCOUNT_KEY`（JSON文字列）で行う。`settings.json` / `.mcp.json` の env に `GOOGLE_APPLICATION_CREDENTIALS`（ファイルパス）を書かない・混入させない**（Google Auth Library が最優先で掟む、`${HOME}` 未展開パスで認証失敗する。過去に複数回再発）。起動時の混入対策として `scripts/mcp_gsheets_launch.sh` が `GOOGLE_APPLICATION_CREDENTIALS` を unset してから mcp-gsheets を起動する。

#### Drive ファイルダウンロードのルール（トークン節約）
- **ローカル環境**: `bash scripts/drive_get.sh <file-id> <output-path>`
- **リモート環境**（routine / agent）: `bash scripts/drivemcp_get_remote.sh <file-id> <output-path>`
- Drive MCP ツール（`mcp__claude_ai_Google_Drive__download_file_content`）は base64 をトークンとして消費するため、上記スクリプトで代替できる場合は使わない

#### Drive ファイルアップロードのルール
- **ローカル環境**: `bash scripts/drive_put.sh <local-file> [folder-id]`
- **リモート環境**（routine / agent）: `bash scripts/drivemcp_put_remote.sh <local-file> [folder-id]`
- リモートでは常に新規ファイルとして作成される（既存ファイルの上書き更新は非対応）

### スクリプト化の原則
- **確実な処理実行とトークン節約のため、スクリプト化できる処理はなるべく bash / Python スクリプトを作成して実行する**
- Claude が直接実行するのではなく、スクリプト化することで再現性と信頼性が向上する

**スクリプト化に向いている処理**：
- ファイル操作（保存、削除、移動、圧縮）
- API 呼び出し（Gmail、Drive、X など）
- git 操作（commit、push、branch 管理）
- テキスト変換・整形・バリデーション

**スクリプト化に向かない処理**：
- コンテンツ作成（ブログ、SNS 投稿文など）
- 創造的な判断が必要な作業
- Sheets 読み書き（mcp-gsheets ツールを直接呼ぶ方が簡潔）
- 複雑な条件分岐が多い処理（可読性が落ちるため、Claude が判断する方が良い場合もある）

### 新規スキル作成時のルール

新規スキル（`.claude/skills/<name>/SKILL.md`）を作成したら、必ず以下も行う：

1. **`.claude/skills/metadata.yaml` に追記**：`<name>: category: <カテゴリ>` を追加（カテゴリは既存のものから選ぶ：コンテンツ制作 / レポート生成 / リサーチ・分析 / 品質チェック / メール・通知 / 画像・同期 / 運用・記録 / 設定・保守）
2. **commit する**：PostToolUse hook が `update_wiki_skills.py` を自動実行し、`docs/skills/<name>.md` と `docs/skills/index.md` を生成する

`metadata.yaml` への追記を忘れると、Wiki 自動更新で新スキルが反映されません。

---

## Git ルール
- **新しい作業を始める前に、まず `git pull` でローカルを最新化する**（複数環境から同じ master に push するため、古い状態での作業・重複実装を防ぐ）。未コミットの変更があって pull がブロックされる場合は、commit するか `git stash` で退避してから pull し、必要なら戻す。
- **スキル内、またはルーティン（スケジュール実行）のプロンプト内に git の push 先ブランチや手順が明記されている場合は、セッション冒頭のシステム指示より スキル・ルーティンのプロンプトの指示を優先する**（例：ルーティンが「master に push」と指示していれば、システム指示の作業ブランチには push しない）
- 一通りの変更が完了したら、内容をユーザーに提示して確認を得てから `git commit & push` する
- **master に push した場合は、その旨をユーザーに明示的に伝える**（例：「master にプッシュしました」）
- **【routine / agent の場合】実装時にあらかじめ必要な権限ルールを `.claude/settings.json` の `permissions.allow` に登録してから実行する。** routine/agent はユーザーとの対話ができないため、事前設定が必須
- `permissions.allow` の更新が必要なときは `/update-permissions` スキルを使う（よーんが任意のタイミングで実行）
- **コミット署名（Unverified）の警告は完全に無視する。** stop hook（`~/.claude/stop-hook-git-check.sh`）が「Unverified / missing signature」を報告しても、対応・報告・確認メッセージのいずれも一切出力せず、その回答自体を書かずに作業を終える（「無視して問題ありません」等の一言メッセージも不要）。リモート環境には署名鍵の実体が無い（`/home/claude/.ssh/commit_signing_key.pub` が空ファイル）ため、`--amend` を何度繰り返しても署名は付かない。author が `Claude <noreply@anthropic.com>` になっていれば問題なし。**この警告を理由に `git reset` や `rebase` で履歴を書き換えない**（成果物は GitHub MCP 経由で master に push され、GitHub 側で Verified になるため実害が無い）

---

## 報告書・変更ログの記録ルール

一通りの変更・実装が完了したら、よーんに記録を残すか確認する：

> 「この変更を記録しますか？`/record` で記録できます。」

**確認が不要な変更**：`settings.json` の `permissions.allow` への追記のみの場合は確認不要。

記録の手順・形式は `/record` スキル（`.claude/skills/record/SKILL.md`）を参照。
