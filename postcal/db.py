"""postcal の SQLite 層。Web アプリと cron ランナーが同時に書くので WAL + busy_timeout。

テーブル posts:
  post_date   'YYYY-MM-DD'（JST）   slot 6|12|17|20
  kind        postcal.kinds.KINDS のキー   what_id 記録用
  neta_id     ネタの出所（例 noteNeta[143] / newsTopics[21]）。z01 の投稿時に record_output.py へ渡し、
              SS1 の「短文最終使用日」を更新する紐付けキー。無ければ空（投稿時は postcal[id] にフォールバック）
  session_url この予約の原稿を作った Claude セッションの URL（予約ファイルの front-matter の session_url）。
              画面に「このセッションを開く」リンクとして出し、修正をすぐ依頼できるようにする。無ければ空
  text        本文   replies_json  セルフリプの配列（X では順に返信チェーン、Threads は ===== 連結）
  media_json  [{"name": "<uuid>.<ext>", "kind": "image"|"video", "orig": "元ファイル名"}]
  threads_enabled 0/1   note_url 任意
  status      draft → queued → posting → posted | failed（skipped は手動用）
              draft = 予約ファイルから取り込んだだけで、よーんが画面で「投稿予約」を押す前の状態。
              cron（post_scheduled.py）は queued しか拾わないので、draft は投稿されない
  memo_id     この予約の元になったメモ（memos.id。0 = 紐付けなし。画面でメモから予約を作ったときだけ入る）
  x_url / threads_url / error / posted_at   ランナーが書く
テーブル memos: ネタのメモ（長文・短文・note 記事への展開元。ネタシートとは同期しない独立のメモ）。
  title / body（マークダウン）/ status（kinds.MEMO_STATUS）/ targets（展開先 kinds.MEMO_TARGETS のカンマ区切り）
  tags（カンマ区切り）/ neta_id（任意。ネタシートの出所。予約を作るとき posts.neta_id に引き継ぐ）
同一 post_date・slot は queued/posting/posted で 1 件まで（枠 = 1 投稿）。draft は枠を占有しない
（post_date・slot は draft では「仮の日時」。投稿予約の時点で枠が空いていなければエラーにする）。

テーブル deleted_posts（post_id / deleted_at）: 画面で削除した予約の記録。
  予約ファイルから取り込んだ予約を画面で消しても、ファイルが残っていると次の取り込みで下書きが復活して
  しまうため、delete() が「削除済み」をここに残す。scripts/postcal_import.py はこれを見て再登録をやめ、
  予約ファイルを git から消して master に push する（2026-11-27〜）。id は AUTOINCREMENT で再利用されない
"""
import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "postcal", "data")
MEDIA_DIR = os.path.join(DATA_DIR, "media")
DB_PATH = os.path.join(DATA_DIR, "postcal.db")
JST = timezone(timedelta(hours=9))

SCHEMA = """
CREATE TABLE IF NOT EXISTS posts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  post_date TEXT NOT NULL,
  slot INTEGER NOT NULL,
  kind TEXT NOT NULL,
  what_id TEXT NOT NULL,
  neta_id TEXT NOT NULL DEFAULT '',
  session_url TEXT NOT NULL DEFAULT '',
  text TEXT NOT NULL,
  replies_json TEXT NOT NULL DEFAULT '[]',
  media_json TEXT NOT NULL DEFAULT '[]',
  threads_enabled INTEGER NOT NULL DEFAULT 1,
  note_url TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'queued',
  x_url TEXT NOT NULL DEFAULT '',
  threads_url TEXT NOT NULL DEFAULT '',
  error TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  posted_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_posts_date_slot ON posts(post_date, slot);
CREATE TABLE IF NOT EXISTS memos (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL,
  body TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'sleep',
  targets TEXT NOT NULL DEFAULT '',
  tags TEXT NOT NULL DEFAULT '',
  neta_id TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS deleted_posts (
  post_id INTEGER PRIMARY KEY,
  deleted_at TEXT NOT NULL
);
"""


def now_jst() -> str:
    return datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S")


def connect() -> sqlite3.Connection:
    os.makedirs(MEDIA_DIR, exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA busy_timeout=5000")
    con.executescript(SCHEMA)
    _migrate(con)
    return con


def _migrate(con):
    """既存 DB への後付けカラム（CREATE TABLE IF NOT EXISTS は列を追加しないため）"""
    cols = {r[1] for r in con.execute("PRAGMA table_info(posts)")}
    for col in ("neta_id", "session_url"):
        if col not in cols:
            con.execute(f"ALTER TABLE posts ADD COLUMN {col} TEXT NOT NULL DEFAULT ''")
    if "memo_id" not in cols:   # この予約の元になったメモ（0 = 紐付けなし）
        con.execute("ALTER TABLE posts ADD COLUMN memo_id INTEGER NOT NULL DEFAULT 0")
    con.commit()


def _row(r):
    if r is None:
        return None
    d = dict(r)
    d["replies"] = json.loads(d.pop("replies_json") or "[]")
    d["media"] = json.loads(d.pop("media_json") or "[]")
    return d


def list_range(con, start_date: str, end_date: str):
    """start_date <= post_date <= end_date の行（日付・枠順）"""
    cur = con.execute(
        "SELECT * FROM posts WHERE post_date BETWEEN ? AND ? ORDER BY post_date, slot, id",
        (start_date, end_date))
    return [_row(r) for r in cur.fetchall()]


def get(con, post_id: int):
    return _row(con.execute("SELECT * FROM posts WHERE id=?", (post_id,)).fetchone())


def slot_taken(con, post_date: str, slot: int, exclude_id=None, include_drafts=False):
    """同じ日・枠に有効な予約（queued/posting/posted）があれば その行を返す。

    include_drafts=True のときは draft（仮の日時）も埋まっているとみなす。
    インポーターが新しい下書きの仮枠を選ぶときだけ使い、複数の下書きが同じ枠に重ならないようにする。
    """
    statuses = "'queued','posting','posted','draft'" if include_drafts else "'queued','posting','posted'"
    q = f"SELECT * FROM posts WHERE post_date=? AND slot=? AND status IN ({statuses})"
    args = [post_date, slot]
    if exclude_id is not None:
        q += " AND id<>?"
        args.append(exclude_id)
    return _row(con.execute(q, args).fetchone())


def create(con, d: dict) -> int:
    """d["status"] は "queued"（既定。画面から手で登録したもの）か "draft"（予約ファイルの取り込み）"""
    status = d.get("status", "queued")
    if status not in ("queued", "draft"):
        raise ValueError(f"create() の status は queued / draft のみです: {status}")
    ts = now_jst()
    cur = con.execute(
        "INSERT INTO posts (post_date, slot, kind, what_id, neta_id, session_url, text, replies_json, media_json, "
        "threads_enabled, note_url, status, memo_id, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (d["post_date"], d["slot"], d["kind"], d["what_id"], d.get("neta_id", ""), d.get("session_url", ""), d["text"],
         json.dumps(d.get("replies", []), ensure_ascii=False),
         json.dumps(d.get("media", []), ensure_ascii=False), 1 if d.get("threads_enabled", True) else 0,
         d.get("note_url", ""), status, int(d.get("memo_id") or 0), ts, ts))
    con.commit()
    return cur.lastrowid


def update(con, post_id: int, d: dict):
    con.execute(
        "UPDATE posts SET post_date=?, slot=?, kind=?, what_id=?, neta_id=?, session_url=?, text=?, replies_json=?, "
        "media_json=?, threads_enabled=?, note_url=?, updated_at=? WHERE id=?",
        (d["post_date"], d["slot"], d["kind"], d["what_id"], d.get("neta_id", ""), d.get("session_url", ""), d["text"],
         json.dumps(d.get("replies", []), ensure_ascii=False),
         json.dumps(d.get("media", []), ensure_ascii=False), 1 if d.get("threads_enabled", True) else 0,
         d.get("note_url", ""), now_jst(), post_id))
    con.commit()


def set_status(con, post_id: int, status: str, **fields):
    cols = ["status=?", "updated_at=?"]
    args = [status, now_jst()]
    for k, v in fields.items():
        cols.append(f"{k}=?")
        args.append(v)
    args.append(post_id)
    con.execute(f"UPDATE posts SET {', '.join(cols)} WHERE id=?", args)
    con.commit()


def delete(con, post_id: int):
    """予約を消し、同じトランザクションで「削除済み」を記録する（取り込みによる復活を止めるため）"""
    con.execute("INSERT OR REPLACE INTO deleted_posts (post_id, deleted_at) VALUES (?, ?)", (post_id, now_jst()))
    con.execute("DELETE FROM posts WHERE id=?", (post_id,))
    con.commit()


def deleted_ids(con) -> set:
    """画面で削除された予約の id（postcal_import.py が再登録の抑止と予約ファイルの削除に使う）"""
    return {r[0] for r in con.execute("SELECT post_id FROM deleted_posts")}


def claim_due(con, post_date: str, slot: int):
    """その日・枠の queued 行を 1 件、原子的に posting にして返す（cron 重複時の二重投稿防止）。無ければ None"""
    r = con.execute(
        "SELECT id FROM posts WHERE post_date=? AND slot=? AND status='queued' ORDER BY id LIMIT 1",
        (post_date, slot)).fetchone()
    if not r:
        return None
    cur = con.execute("UPDATE posts SET status='posting', updated_at=? WHERE id=? AND status='queued'",
                      (now_jst(), r["id"]))
    con.commit()
    if cur.rowcount != 1:
        return None
    return get(con, r["id"])


def claim_id(con, post_id: int):
    """指定した予約（draft / queued）を原子的に posting にして返す（「今すぐ投稿」用）。

    二度押しや cron の枠と重なっても、posting にできるのは 1 回だけ。できなければ None
    """
    cur = con.execute("UPDATE posts SET status='posting', updated_at=? WHERE id=? AND status IN ('draft','queued')",
                      (now_jst(), post_id))
    con.commit()
    if cur.rowcount != 1:
        return None
    return get(con, post_id)


# ---------------- メモ ----------------

def split_csv(s: str) -> list:
    return [x for x in (s or "").split(",") if x]


def _memo(r):
    if r is None:
        return None
    d = dict(r)
    d["target_list"] = split_csv(d["targets"])
    d["tag_list"] = split_csv(d["tags"])
    return d


def memo_list(con):
    """全メモ（更新が新しい順）。紐付いた予約の本数 post_count 付き"""
    cur = con.execute(
        "SELECT m.*, (SELECT COUNT(*) FROM posts p WHERE p.memo_id=m.id) AS post_count "
        "FROM memos m ORDER BY m.updated_at DESC, m.id DESC")
    return [_memo(r) for r in cur.fetchall()]


def memo_get(con, memo_id: int):
    return _memo(con.execute("SELECT * FROM memos WHERE id=?", (memo_id,)).fetchone())


def memo_save(con, memo_id, d: dict) -> int:
    """memo_id が None なら新規。d: title, body, status, targets(list), tags(list), neta_id"""
    ts = now_jst()
    vals = (d["title"], d["body"], d["status"], ",".join(d["targets"]), ",".join(d["tags"]), d["neta_id"])
    if memo_id is None:
        cur = con.execute("INSERT INTO memos (title, body, status, targets, tags, neta_id, created_at, updated_at) "
                          "VALUES (?,?,?,?,?,?,?,?)", vals + (ts, ts))
        memo_id = cur.lastrowid
    else:
        con.execute("UPDATE memos SET title=?, body=?, status=?, targets=?, tags=?, neta_id=?, updated_at=? WHERE id=?",
                    vals + (ts, memo_id))
    con.commit()
    return memo_id


def memo_set_status(con, memo_id: int, status: str):
    con.execute("UPDATE memos SET status=?, updated_at=? WHERE id=?", (status, now_jst(), memo_id))
    con.commit()


def memo_delete(con, memo_id: int):
    """メモを消す。紐付いていた予約は残し、memo_id だけ外す"""
    con.execute("UPDATE posts SET memo_id=0 WHERE memo_id=?", (memo_id,))
    con.execute("DELETE FROM memos WHERE id=?", (memo_id,))
    con.commit()


def memo_posts(con, memo_id: int):
    cur = con.execute("SELECT * FROM posts WHERE memo_id=? ORDER BY post_date, slot, id", (memo_id,))
    return [_row(r) for r in cur.fetchall()]
