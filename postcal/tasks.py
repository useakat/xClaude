"""postcal のタスク管理（カンバン）。画面 /tasks と API /api/nb/tasks（2026-12-17）。

予約機能（posts）とは別のテーブル・別の画面。既存の db.py・予約の処理には手を入れていない。
テーブルの定義もこのファイルに置き、db.connect() の接続を借りて作る。

テーブル tasks:
  title / body      件名とメモ
  status            todo → doing → waiting → done（STATUS のキー）
  project           W001 などの区分（PROJECTS のキー。API からは英数字の任意の値も入る）
  due_date          'YYYY-MM-DD' か空
  post_id / memo_id 予約・メモへの紐付け（0 = なし）
  session_url / url Claude のセッション・外部リンク（空 = なし）
  source            誰が積んだか（画面 = yohn。API は呼び出し側が名乗る）
  uid               自動登録の重複防止キー（空 = なし。同じ uid の追加は上書きになる）
  priority          優先順位（1 が最優先。0 = なし）。output企画Bot などが付け、列の中の並びに使う
  priority_by       順位を付けた人。yohn（画面で付けた）なら、API からは順位を変えられない（Bot が上書きしない）。
                    画面で順位を空にすると '' に戻り、また API から付けられる
  position          列の中の並び順（追加順。並びの最後の決め手）。「進行中」の列だけは、これが手で決めた順になる
                    （画面のドラッグ＆ドロップで入れ替える。進行中に移したタスクは最後に入る）
  done_at           完了にした日時（完了の列は直近 DONE_DAYS 日だけ表示する）

画面（Caddy の Basic 認証の内側）:
  GET /tasks?project=            カンバン
  GET /tasks/new  POST /tasks    追加
  GET|POST /tasks/{id}           編集
  POST /tasks/{id}/move          列の移動
  POST /tasks/reorder            「進行中」の列の並べ替え（{"ids": [上から順の番号]}）
  POST /tasks/{id}/delete        削除（画面からだけ）

API（X-NB-Token 認証。中継 API と同じトークン。/api/nb/ の下なので Basic 認証は外れる）:
  GET  /api/nb/tasks?status=&project=   一覧（完了は status=done を指定したときだけ返す）
  POST /api/nb/tasks                    追加。uid が同じタスクがあれば上書き（完了済みなら開き直す）
  POST /api/nb/tasks/{id}               状態・期限・優先順位の変更と、メモへの追記（note）
列の中の並び（やる・保留）: 期限切れ → 優先順位 → 期限が近い順 → 追加順。進行中: 手で決めた順。
トークンが漏れたときの被害を小さくするため、API では削除できない。長さと件数に上限を付ける。
"""
import os
import re
from datetime import datetime, timedelta
from urllib.parse import quote

from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, RedirectResponse
from starlette.templating import Jinja2Templates

from . import db, nbapi

HERE = os.path.dirname(os.path.abspath(__file__))
templates = Jinja2Templates(directory=os.path.join(HERE, "templates"))

STATUS = {"todo": "やる", "doing": "進行中", "waiting": "保留", "done": "完了"}
PROJECTS = {
    "W001": "X 長文", "W002": "有料 note", "W003": "ワンポイント", "W007": "販促", "W009": "ライト note",
    "z01": "短文", "rewrite": "リライト", "infra": "インフラ", "ops": "運営", "other": "その他",
}
# カードの色（プロジェクトごと。左の帯とラベルに使う）。無い区分は EXTRA_COLORS から名前で決める
PROJECT_COLORS = {"W001": "#1d6fd6", "W002": "#d6336c", "W003": "#2f9e44", "W007": "#f08c00", "W009": "#9c36b5",
                  "z01": "#0c8599", "rewrite": "#a0522d", "infra": "#7a8590", "ops": "#5f3dc4",
                  "other": "#b0b7be"}
EXTRA_COLORS = ("#5f3dc4", "#c2255c", "#5c940d", "#e8590c", "#1098ad", "#364fc7")
DONE_DAYS = 14           # 完了の列に出す日数
MAX_TITLE = 200
MAX_BODY = 20_000
MAX_NOTE = 4_000
MAX_OPEN = 500           # 未完了タスクの上限（API からの追加だけ検査する）
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
PROJECT_RE = re.compile(r"^[A-Za-z0-9_-]{1,20}$")
PROJECT_NO_RE = re.compile(r"^[A-Za-z]\d+$")   # プロジェクト番号の形（W001・z01）
UID_RE = re.compile(r"^[A-Za-z0-9._:\-\[\]]{1,120}$")
SOURCE_RE = re.compile(r"^[^\x00-\x1f]{1,60}$")
SESSION_URL_RE = re.compile(r"^https://claude\.ai/code/[A-Za-z0-9_\-/]{1,120}$")
URL_RE = re.compile(r"^https://[^\s\x00-\x1f\"'<>]{1,1000}$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL,
  body TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'todo',
  project TEXT NOT NULL DEFAULT 'other',
  due_date TEXT NOT NULL DEFAULT '',
  post_id INTEGER NOT NULL DEFAULT 0,
  memo_id INTEGER NOT NULL DEFAULT 0,
  session_url TEXT NOT NULL DEFAULT '',
  url TEXT NOT NULL DEFAULT '',
  source TEXT NOT NULL DEFAULT '',
  uid TEXT NOT NULL DEFAULT '',
  position INTEGER NOT NULL DEFAULT 0,
  priority INTEGER NOT NULL DEFAULT 0,
  priority_by TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  done_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS tasks_uid ON tasks(uid);
"""
FIELDS = ("title", "body", "status", "project", "due_date", "post_id", "memo_id", "session_url", "url", "priority")
MAX_PRIORITY = 99


def _connect():
    con = db.connect()
    con.executescript(SCHEMA)
    cols = {r[1] for r in con.execute("PRAGMA table_info(tasks)")}   # 後付けの列（既存の DB 用）
    if "priority" not in cols:
        con.execute("ALTER TABLE tasks ADD COLUMN priority INTEGER NOT NULL DEFAULT 0")
        con.execute("ALTER TABLE tasks ADD COLUMN priority_by TEXT NOT NULL DEFAULT ''")
        con.commit()
    return con


# ---------------- データ ----------------

def clean(d: dict, partial: bool = False):
    """入力を検査して整える。戻り値は (値の dict, エラーの list)。partial なら渡された項目だけ見る。"""
    out, errors = {}, []

    def has(k):
        return k in d and d[k] is not None

    if has("title") or not partial:
        title = str(d.get("title") or "").strip()
        if not title or len(title) > MAX_TITLE or "\n" in title:
            errors.append(f"件名は 1〜{MAX_TITLE} 字で入れてください")
        out["title"] = title
    if has("body"):
        body = str(d["body"]).replace("\r\n", "\n")
        if len(body) > MAX_BODY:
            errors.append(f"メモは {MAX_BODY} 字までです")
        out["body"] = body
    if has("status"):
        if d["status"] not in STATUS:
            errors.append("状態が正しくありません")
        out["status"] = d["status"]
    if has("project"):
        project = str(d["project"]).strip() or "other"
        if not PROJECT_RE.match(project):
            errors.append("プロジェクトは英数字 20 字までです")
        out["project"] = project
    if has("due_date"):
        due = str(d["due_date"]).strip()
        if due and not DATE_RE.match(due):
            errors.append("期限は YYYY-MM-DD で入れてください")
        out["due_date"] = due
    for k in ("post_id", "memo_id"):
        if has(k):
            try:
                out[k] = max(0, int(d[k] or 0))
            except (TypeError, ValueError):
                errors.append(f"{k} は数字で入れてください")
    if has("priority"):
        try:
            out["priority"] = int(str(d["priority"]).strip() or 0)
            if not 0 <= out["priority"] <= MAX_PRIORITY:
                raise ValueError
        except (TypeError, ValueError):
            errors.append(f"優先順位は 1〜{MAX_PRIORITY} の数字で入れてください（空 = なし）")
    if has("session_url"):
        v = str(d["session_url"]).strip()
        if v and not SESSION_URL_RE.match(v):
            errors.append("セッションの URL は https://claude.ai/code/… の形だけです")
        out["session_url"] = v
    if has("url"):
        v = str(d["url"]).strip()
        if v and not URL_RE.match(v):
            errors.append("リンクは https:// で始まる URL だけです")
        out["url"] = v
    return out, errors


def _row(r):
    return dict(r) if r is not None else None


def get(con, task_id: int):
    return _row(con.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone())


def listing(con, status: str = "", project: str = "", with_done: bool = True):
    """やる・保留は 期限切れ → 優先順位 → 期限が近い順 → 追加順。進行中は手で決めた順（position）。
    完了は新しく完了した順で、直近 DONE_DAYS 日だけ。"""
    today = datetime.now(db.JST).strftime("%Y-%m-%d")

    def order(t):
        if t["status"] == "doing":
            return (0, 0, False, "")          # 並べ替えは安定なので、SQL の position 順が残る
        if t["due_date"] and t["due_date"] < today:
            return (0, 0, False, t["due_date"])
        return (1, t["priority"] or MAX_PRIORITY + 1, not t["due_date"], t["due_date"])
    cutoff = (datetime.now(db.JST) - timedelta(days=DONE_DAYS)).strftime("%Y-%m-%d %H:%M:%S")
    sql, args = "SELECT * FROM tasks WHERE (status!='done' OR done_at>=?)", [cutoff]
    if status:
        sql += " AND status=?"
        args.append(status)
    elif not with_done:
        sql += " AND status!='done'"
    if project:
        sql += " AND project=?"
        args.append(project)
    rows = [_row(r) for r in con.execute(sql + " ORDER BY position, id", args)]
    return (sorted((t for t in rows if t["status"] != "done"), key=order)
            + sorted((t for t in rows if t["status"] == "done"), key=lambda t: t["done_at"], reverse=True))


def insert(con, v: dict, source: str = "", uid: str = "") -> int:
    ts = db.now_jst()
    status = v.get("status", "todo")
    priority = v.get("priority", 0)
    pos = con.execute("SELECT COALESCE(MAX(position), 0) + 1 FROM tasks").fetchone()[0]
    cur = con.execute(
        "INSERT INTO tasks (title, body, status, project, due_date, post_id, memo_id, session_url, url, source, uid, "
        "position, created_at, updated_at, done_at, priority, priority_by) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (v["title"], v.get("body", ""), status, v.get("project", "other"), v.get("due_date", ""),
         v.get("post_id", 0), v.get("memo_id", 0), v.get("session_url", ""), v.get("url", ""), source, uid,
         pos, ts, ts, ts if status == "done" else "", priority, source if priority else ""))
    con.commit()
    return cur.lastrowid


def update(con, task_id: int, v: dict, by: str = ""):
    """v に入っている項目だけ書き換える。状態が変わったら done_at を合わせる。
    優先順位が変わったら、付けた人（by）を priority_by に残す（順位を外したときは空に戻す）。"""
    cur = get(con, task_id)
    sets, args = [], []
    for k in FIELDS:
        if k in v:
            sets.append(f"{k}=?")
            args.append(v[k])
    if "status" in v and v["status"] != cur["status"]:
        sets.append("done_at=?")
        args.append(db.now_jst() if v["status"] == "done" else "")
        if v["status"] == "doing":            # 進行中に移したタスクは、列の最後に入れる
            sets.append("position=?")
            args.append(con.execute("SELECT COALESCE(MAX(position), 0) + 1 FROM tasks").fetchone()[0])
    if "priority" in v and v["priority"] != cur["priority"]:
        sets.append("priority_by=?")
        args.append(by if v["priority"] else "")
    sets.append("updated_at=?")
    args.append(db.now_jst())
    con.execute(f"UPDATE tasks SET {', '.join(sets)} WHERE id=?", args + [task_id])
    con.commit()


# ---------------- 画面 ----------------

def _project_options(tasks_all, current: str = ""):
    """選択肢: 決まった区分 ＋ API から入った未知の区分"""
    opts = dict(PROJECTS)
    for p in sorted({t["project"] for t in tasks_all} | ({current} if current else set())):
        opts.setdefault(p, p)
    return opts


def _select_labels(projects: dict) -> dict:
    """プルダウン用の表示名。プロジェクト番号（W001・z01 など）は「X 長文（W001）」のように併記する"""
    return {k: (f"{l}（{k}）" if PROJECT_NO_RE.match(k) and l != k else l) for k, l in projects.items()}


def _decorate(t: dict, today: str, projects: dict) -> dict:
    t["project_label"] = projects.get(t["project"], t["project"])
    t["color"] = PROJECT_COLORS.get(t["project"]) or EXTRA_COLORS[sum(map(ord, t["project"])) % len(EXTRA_COLORS)]
    t["overdue"] = bool(t["due_date"]) and t["due_date"] < today and t["status"] != "done"
    return t


async def board(request: Request):
    project = request.query_params.get("project", "")
    con = _connect()
    try:
        everything = listing(con)
    finally:
        con.close()
    projects = _project_options(everything)
    today = datetime.now(db.JST).strftime("%Y-%m-%d")
    rows = [_decorate(t, today, projects) for t in everything if not project or t["project"] == project]
    keys = list(STATUS)
    columns = []
    for i, k in enumerate(keys):
        columns.append({"key": k, "label": STATUS[k], "tasks": [t for t in rows if t["status"] == k],
                        "prev": keys[i - 1] if i > 0 else "", "next": keys[i + 1] if i < len(keys) - 1 else ""})
    ctx = {"request": request, "columns": columns, "status": STATUS, "projects": _select_labels(projects),
           "project": project,
           "done_days": DONE_DAYS, "msg": request.query_params.get("msg", "")}
    return templates.TemplateResponse(request, "tasks.html", ctx)


def _empty() -> dict:
    return {"id": None, "title": "", "body": "", "status": "todo", "project": "other", "due_date": "", "post_id": 0,
            "memo_id": 0, "session_url": "", "url": "", "source": "", "uid": "", "created_at": "", "updated_at": "",
            "priority": 0, "priority_by": ""}


def _form(request: Request, task: dict, errors=(), status_code: int = 200):
    con = _connect()
    try:
        everything = listing(con)
    finally:
        con.close()
    ctx = {"request": request, "task": task, "status": STATUS, "errors": list(errors),
           "projects": _select_labels(_project_options(everything, task.get("project") or "")),
           "msg": request.query_params.get("msg", "")}
    return templates.TemplateResponse(request, "task_form.html", ctx, status_code=status_code)


async def new_form(request: Request):
    t = _empty()
    q = request.query_params
    if q.get("project") and PROJECT_RE.match(q["project"]):
        t["project"] = q["project"]
    if q.get("status") in STATUS:
        t["status"] = q["status"]
    return _form(request, t)


async def edit_form(request: Request):
    con = _connect()
    try:
        t = get(con, int(request.path_params["task_id"]))
    finally:
        con.close()
    if not t:
        return PlainTextResponse("not found", status_code=404)
    return _form(request, t)


async def save(request: Request):
    raw_id = request.path_params.get("task_id")
    form = await request.form()
    d = {k: form.get(k) or "" for k in FIELDS}
    v, errors = clean(d)
    if errors:
        t = _empty()
        t.update(d)
        t["id"] = int(raw_id) if raw_id else None
        return _form(request, t, errors, 400)
    con = _connect()
    try:
        if raw_id:
            task_id = int(raw_id)
            if not get(con, task_id):
                return PlainTextResponse("not found", status_code=404)
            update(con, task_id, v, by="yohn")
        else:
            task_id = insert(con, v, source="yohn")
    finally:
        con.close()
    return RedirectResponse("/tasks?msg=" + quote(f"保存しました（#{task_id}）"), status_code=303)


def _back(form) -> str:
    project = form.get("back_project") or ""
    return f"/tasks?project={project}" if PROJECT_RE.match(project) else "/tasks"


async def move(request: Request):
    task_id = int(request.path_params["task_id"])
    form = await request.form()
    status = form.get("status") or ""
    if status not in STATUS:
        return PlainTextResponse("bad status", status_code=400)
    con = _connect()
    try:
        if not get(con, task_id):
            return PlainTextResponse("not found", status_code=404)
        update(con, task_id, {"status": status})
    finally:
        con.close()
    return RedirectResponse(_back(form), status_code=303)


async def reorder(request: Request):
    """「進行中」の並べ替え。渡された番号のタスクが持つ position を、新しい順に配り直す
    （絞り込み中に並べ替えても、表示されていないタスクとの前後は変わらない）。"""
    body = await _json_body(request)
    ids = (body or {}).get("ids")
    if not isinstance(ids, list) or not ids or len(ids) > MAX_OPEN or len(set(ids)) != len(ids) \
            or not all(isinstance(i, int) and not isinstance(i, bool) for i in ids):
        return _bad("invalid ids")
    con = _connect()
    try:
        marks = ",".join("?" * len(ids))
        rows = con.execute(f"SELECT id, position FROM tasks WHERE status='doing' AND id IN ({marks})", ids).fetchall()
        if len(rows) != len(ids):
            return _bad("進行中でないタスクが含まれています。画面を読み込み直してください", 409)
        for task_id, pos in zip(ids, sorted(r["position"] for r in rows)):
            con.execute("UPDATE tasks SET position=? WHERE id=?", (pos, task_id))
        con.commit()
    finally:
        con.close()
    return JSONResponse({"ok": True})


async def delete(request: Request):
    task_id = int(request.path_params["task_id"])
    con = _connect()
    try:
        if not get(con, task_id):
            return PlainTextResponse("not found", status_code=404)
        con.execute("DELETE FROM tasks WHERE id=?", (task_id,))
        con.commit()
    finally:
        con.close()
    return RedirectResponse("/tasks?msg=" + quote(f"タスクを削除しました（#{task_id}）"), status_code=303)


# ---------------- API ----------------

def _bad(msg, status: int = 400):
    return JSONResponse({"error": msg}, status_code=status)


async def _json_body(request: Request):
    try:
        body = await request.json()
    except Exception:
        return None
    return body if isinstance(body, dict) else None


async def api_list(request: Request):
    err = nbapi._auth_error(request)
    if err:
        return err
    status = request.query_params.get("status", "")
    project = request.query_params.get("project", "")
    if (status and status not in STATUS) or (project and not PROJECT_RE.match(project)):
        return _bad("invalid filter")
    con = _connect()
    try:
        rows = listing(con, status=status, project=project, with_done=False)
    finally:
        con.close()
    return JSONResponse({"tasks": rows})


async def api_create(request: Request):
    err = nbapi._auth_error(request)
    if err:
        return err
    body = await _json_body(request)
    if body is None:
        return _bad("bad request body")
    uid = str(body.get("uid") or "").strip()
    source = str(body.get("source") or "api").strip()
    if (uid and not UID_RE.match(uid)) or not SOURCE_RE.match(source):
        return _bad("invalid uid or source")
    v, errors = clean(body)
    if errors:
        return _bad(" / ".join(errors))
    con = _connect()
    try:
        old = _row(con.execute("SELECT * FROM tasks WHERE uid=? ORDER BY id DESC LIMIT 1", (uid,)).fetchone()) if uid else None
        locked = False
        if old:
            # 同じ uid: 内容を上書きする。状態は指定があればそれ、無ければそのまま（完了済みなら開き直す）
            if "status" not in v and old["status"] == "done":
                v["status"] = "todo"
            locked = _drop_locked_priority(old, v)
            update(con, old["id"], v, by=source)
            task_id, created = old["id"], False
        else:
            n = con.execute("SELECT COUNT(*) FROM tasks WHERE status!='done'").fetchone()[0]
            if n >= MAX_OPEN:
                return _bad("too many open tasks", 429)
            task_id, created = insert(con, v, source=source, uid=uid), True
        task = get(con, task_id)
    finally:
        con.close()
    return JSONResponse({"created": created, "task": task, "priority_locked": locked})


def _drop_locked_priority(cur: dict, v: dict) -> bool:
    """よーんが画面で付けた順位は、API からは変えない。変えようとしていたら v から外して True を返す。"""
    if "priority" in v and cur["priority_by"] == "yohn" and v["priority"] != cur["priority"]:
        del v["priority"]
        return True
    return False


async def api_update(request: Request):
    err = nbapi._auth_error(request)
    if err:
        return err
    body = await _json_body(request)
    if body is None:
        return _bad("bad request body")
    task_id = int(request.path_params["task_id"])
    v, errors = clean({k: body.get(k) for k in ("status", "due_date", "priority") if k in body}, partial=True)
    note = body.get("note")
    if note is not None and (not isinstance(note, str) or not note.strip() or len(note) > MAX_NOTE):
        errors.append(f"note は 1〜{MAX_NOTE} 字です")
    if errors:
        return _bad(" / ".join(errors))
    if not v and note is None:
        return _bad("nothing to update")
    source = str(body.get("source") or "api").strip()
    if not SOURCE_RE.match(source):
        return _bad("invalid source")
    con = _connect()
    try:
        cur = get(con, task_id)
        if not cur:
            return _bad("not found", 404)
        if note is not None:
            stamp = datetime.now(db.JST).strftime("%m/%d %H:%M")
            v["body"] = ((cur["body"].rstrip() + "\n\n") if cur["body"].strip() else "") + f"[{stamp}] {note.strip()}"
            if len(v["body"]) > MAX_BODY:
                return _bad("body too long")
        locked = _drop_locked_priority(cur, v)
        update(con, task_id, v, by=source)
        task = get(con, task_id)
    finally:
        con.close()
    return JSONResponse({"task": task, "priority_locked": locked})
