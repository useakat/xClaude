"""postcal の定数: 投稿種類 → what_id、投稿枠、メディア制限、公開 URL。

Web アプリ（postcal/app.py）と cron ランナー（scripts/post_scheduled.py）の両方が参照する。
"""
import os

# 投稿種類 → (表示名, outputs に記録する what_id)。2026-11-15 よーん決定:
# 自己研鑽・フォロワー感謝は what シートに行を作らず W004（自己開示）として記録する
KINDS = {
    "short":  ("短文",         "z01"),
    "onepoint": ("ワンポイント解説", "W003"),
    "long":   ("長文",         "W001"),
    "study":  ("自己研鑽",     "W004"),
    "self":   ("自己開示",     "W004"),
    "thanks": ("フォロワー感謝", "W004"),
    "promo":  ("販促",         "W007"),
    # リライト（writer-xrewrite）。what_id は元投稿の what_id に r を付けたもの
    "rewrite_short":    ("リライト（短文）",         "z01r"),
    "rewrite_onepoint": ("リライト（ワンポイント）", "W003r"),
    "rewrite_long":     ("リライト（長文）",         "W001r"),
}

# ネタのメモ（postcal の「メモ」画面）。状態と、展開先の種別（1 メモに複数付けられる）
MEMO_STATUS = {"sleep": "寝かせ中", "active": "展開中", "done": "展開済み", "scrap": "ボツ"}
MEMO_TARGETS = {"long": "長文", "short": "短文", "note": "note", "other": "その他"}
# メモ画面の「〜にする」ボタン → 新規予約フォームの種類（note は予約を作らず展開先の記録のみ）
MEMO_SPAWN = {"long": "long", "short": "short"}

# cron の 4 枠（run_xonepoint_post.sh 06 / run_question_post.sh 12 / run_xlong_post.sh 17 / run_xshort_post.sh 20）
SLOTS = [6, 12, 17, 20]

# 週間の投稿計画（よーん決定 2026-11-29）: weekday(月=0 … 日=6) -> {枠: 投稿種類}。
# カレンダーに「計画枠」（点線の灰色枠）として出すためだけに使う。予約の登録・投稿の動きは変えない
# （下書きの仮枠の割当は scripts/postcal_import.py の SHORT_SLOTS 等が別に持つ）
WEEKLY_PLAN = {
    0: {6: "short", 17: "long"},
    1: {6: "short", 17: "short"},
    2: {6: "short", 17: "study"},
    3: {6: "short", 17: "short"},
    4: {6: "promo", 17: "long"},
    5: {6: "short", 17: "self", 20: "rewrite_short"},
    6: {6: "short", 17: "thanks"},
}
# 計画枠に出す表示名の上書き。リライトは元投稿によって 短文／ワンポイント／長文 のどれになるか
# 決まっていないので、計画枠では「リライト」とだけ出す（新規予約画面は rewrite_short を初期値にして開く）
PLAN_LABELS = {"rewrite_short": "リライト"}

# カレンダーの「短文作成」「リライト作成」ボタンが起動するクラウド routine（claude.ai の scheduled task）。
# キー -> (ボタンの表示名, routine の ID)。起動は postcal/app.py が routine の API トリガー（/fire）を呼ぶ。
# 起動用トークンは routine ごとに claude.ai の画面で発行し、postcal/data/routine_tokens.json（git 管理外）に置く:
#   {"short": "sk-ant-oat01-...", "rewrite": "sk-ant-oat01-...", "note": "sk-ant-oat01-..."}
# routine は予約ファイルを push するだけで、下書きの仮枠は従来どおり postcal_import.py が最寄りの空き枠に入れる
ROUTINES = {
    "short":   ("短文作成",     "trig_018f2gJJwYQ46UifKPtXjq27"),   # z01 X短文投稿 原稿作成
    "rewrite": ("リライト作成", "trig_01Jn62j264FebEPFm4Az1mNP"),   # X リライト投稿 原稿作成（writer-xrewrite）
    "note":    ("note 執筆",    "trig_01MxUiJnejWoPTycdRK8dtdQ"),   # ライトな note 記事の執筆補助（writer-note-light・W009）
}
# 起動時に入力を受け取る routine。キー -> 入力欄の説明。入力は API トリガーの text として渡す
# （routine のプロンプトが <routine-fire-payload> の中身をネタとして使う）
ROUTINE_INPUTS = {
    "note": "ネタ（テキスト・URL・noteNeta[126] などの参照）",
}
ROUTINE_INPUT_MAX = 4000   # 字
# 起動できたときに画面へ出す文。無いキーは既定の文（原稿ができると下書きが入ります）
ROUTINE_DONE = {
    "note": "セッションを起動しました。リンクを開いて、対話を続けてください（材料記事ができるまで 20〜30 分ほど）",
}

MB = 1024 * 1024
# 拡張子 → 上限バイト。webp は tweepy の MIME 判定（mimetypes）が None を返して落ちるので受け付けない
IMAGE_EXT = {"png": 5 * MB, "jpg": 5 * MB, "jpeg": 5 * MB, "gif": 15 * MB}
VIDEO_EXT = {"mp4": 512 * MB, "mov": 512 * MB}
MAX_IMAGES = 4          # X の 1 ツイートあたりの画像上限
VIDEO_MAX_SECONDS = 140  # X の動画長上限（UI の注意書きのみ。ffprobe が無いので検査しない）

# メディアの公開 URL（Threads API がここから取得する）。Caddy で /m/* だけ Basic 認証を外す
PUBLIC_BASE_URL = os.environ.get("POSTCAL_PUBLIC_URL", "https://post.usephys.net").rstrip("/")

STATUSES = ("draft", "queued", "posting", "posted", "failed", "skipped")


def media_url(name: str) -> str:
    return f"{PUBLIC_BASE_URL}/m/{name}"


def ext_of(filename: str) -> str:
    return filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
