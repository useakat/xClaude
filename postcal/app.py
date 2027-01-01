"""postcal — X 日次投稿の予約カレンダー（Web アプリ）。

予約の保管庫に徹する。投稿は cron の 4 枠（06/12/17/20）で scripts/post_scheduled.py が
この DB を読んで scripts/post_to_x.py / post_threads.py / record_output.py を呼ぶ。
このアプリ自身は X / Threads の秘密情報を持たない。

起動（systemd postcal.service）:
  /usr/bin/python3 -m uvicorn postcal.app:app --host 127.0.0.1 --port 8787
公開: Caddy が post.usephys.net → 127.0.0.1:8787（/m/* 以外は Basic 認証）。
"""
import calendar
import html
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import date, datetime, timedelta
from urllib.parse import quote

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import PlainTextResponse, RedirectResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles
from starlette.templating import Jinja2Templates

from . import db, kinds, nbapi, reads, refs, relayapi, tasks

HERE = os.path.dirname(os.path.abspath(__file__))
templates = Jinja2Templates(directory=os.path.join(HERE, "templates"))

REPLY_SPLIT_RE = re.compile(r"^[ \t]*={3,}[ \t]*$", re.M)   # post_threads.py と同じ分割マーカー
NOTE_URL_RE = re.compile(r"https?://(?:www\.)?note\.com/[A-Za-z0-9_]+/n/n[0-9a-f]{10,16}")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
WEEKDAYS = ["日", "月", "火", "水", "木", "金", "土"]


def today_jst() -> date:
    return datetime.now(db.JST).date()


def month_bounds(ym: str):
    """'YYYY-MM' → (year, month)。不正なら今月"""
    try:
        y, m = ym.split("-")
        y, m = int(y), int(m)
        if not 1 <= m <= 12:
            raise ValueError
        return y, m
    except (ValueError, AttributeError):
        t = today_jst()
        return t.year, t.month


def decorate(p: dict, today: date, hour: int) -> dict:
    """テンプレート用の派生フィールド（表示名・状態クラス）"""
    p["kind_label"] = kinds.KINDS.get(p["kind"], (p["kind"],))[0]
    p["media_urls"] = [kinds.media_url(m["name"]) for m in p["media"]]
    d = date.fromisoformat(p["post_date"])
    overdue = p["status"] == "queued" and (d < today or (d == today and p["slot"] <= hour))
    p["state"] = "overdue" if overdue else p["status"]
    return p


def ctx_common(request: Request):
    return {"request": request, "kinds": kinds.KINDS, "slots": kinds.SLOTS, "weekdays": WEEKDAYS,
            "max_images": kinds.MAX_IMAGES, "video_max_seconds": kinds.VIDEO_MAX_SECONDS}


# ---------------- カレンダー ----------------

async def calendar_view(request: Request):
    y, m = month_bounds(request.query_params.get("month", ""))
    first = date(y, m, 1)
    last = date(y, m, calendar.monthrange(y, m)[1])
    now = datetime.now(db.JST)
    today, hour = now.date(), now.hour
    weeks = calendar.Calendar(firstweekday=6).monthdatescalendar(y, m)  # 日曜始まり
    # カレンダーには月初・月末の週に前月・翌月の日も並ぶ。その日の予約も見えるよう、表示する全日付の範囲で取る
    con = db.connect()
    try:
        shown = db.list_range(con, weeks[0][0].isoformat(), weeks[-1][-1].isoformat())
    finally:
        con.close()
    by_date = {}
    for p in shown:
        decorate(p, today, hour)
        by_date.setdefault(p["post_date"], []).append(p)
    # 計画枠: 週間の投稿計画（kinds.WEEKLY_PLAN）のうち、今日以降でまだ予約（下書きを含む）が無い枠。
    # 「この日なにを投稿するんだっけ」が分かるよう、点線の灰色枠で出す。過ぎた枠には出さない
    for week in weeks:
        for d in week:
            if d < today:
                continue
            ds = d.isoformat()
            taken = {p["slot"] for p in by_date.get(ds, [])}
            for slot, kind in kinds.WEEKLY_PLAN.get(d.weekday(), {}).items():
                if slot in taken or (d == today and slot <= hour):
                    continue
                by_date.setdefault(ds, []).append(
                    {"plan": True, "slot": slot, "kind": kind, "kind_label": kinds.PLAN_LABELS.get(kind) or kinds.KINDS[kind][0]})
            if ds in by_date:
                by_date[ds].sort(key=lambda p: (p["slot"], bool(p.get("plan"))))
    # 下の「今月の予約一覧」は表示月の分だけ
    rows = [p for p in shown if first.isoformat() <= p["post_date"] <= last.isoformat()]
    prev_m = (first - timedelta(days=1)).strftime("%Y-%m")
    next_m = (last + timedelta(days=1)).strftime("%Y-%m")
    session_url = request.query_params.get("session", "")
    if not SESSION_URL_RE.match(session_url):   # 画面にリンクとして出すので claude.ai のセッションだけ通す
        session_url = ""
    ctx = ctx_common(request)
    ctx.update({"year": y, "month": m, "weeks": weeks, "by_date": by_date, "rows": rows,
                "today": today, "prev_month": prev_m, "next_month": next_m,
                "msg": request.query_params.get("msg", ""), "routines": kinds.ROUTINES,
                "routine_inputs": kinds.ROUTINE_INPUTS, "routine_input_max": kinds.ROUTINE_INPUT_MAX,
                "msg_session": session_url,
                "routine_sessions": list(reversed(_routine_sessions()))[:ROUTINE_SESSIONS_SHOW]})
    return templates.TemplateResponse(request, "calendar.html", ctx)


# ---------------- フォーム ----------------

def empty_post(post_date: str) -> dict:
    return {"id": None, "post_date": post_date, "slot": 20, "kind": "self", "what_id": "W004", "text": "",
            "replies": [], "media": [], "threads_enabled": 1, "note_url": "", "status": "queued",
            "x_url": "", "threads_url": "", "error": "", "session_url": ""}


async def new_form(request: Request):
    d = request.query_params.get("date", "")
    if not DATE_RE.match(d):
        d = today_jst().isoformat()
    post = empty_post(d)
    # カレンダーの計画枠から来たときは、その枠・種類を入れた状態で開く
    slot, kind = request.query_params.get("slot", ""), request.query_params.get("kind", "")
    if slot.isdigit() and int(slot) in kinds.SLOTS:
        post["slot"] = int(slot)
    if kind in kinds.KINDS:
        post["kind"], post["what_id"] = kind, kinds.KINDS[kind][1]
    # メモから来たときは、メモの本文をたたき台に入れ、保存で予約をメモに紐付ける
    memo_id = request.query_params.get("memo", "")
    memo = None
    if memo_id.isdigit():
        con = db.connect()
        try:
            memo = db.memo_get(con, int(memo_id))
        finally:
            con.close()
    if memo:
        post["memo_id"], post["text"] = memo["id"], memo["body"]
    ctx = ctx_common(request)
    ctx.update({"post": post, "errors": [], "memo": memo})
    return templates.TemplateResponse(request, "form.html", ctx)


async def edit_form(request: Request):
    post_id = int(request.path_params["post_id"])
    con = db.connect()
    try:
        p = db.get(con, post_id)
    finally:
        con.close()
    if not p:
        return PlainTextResponse("not found", status_code=404)
    now = datetime.now(db.JST)
    decorate(p, now.date(), now.hour)
    ctx = ctx_common(request)
    ctx.update({"post": p, "errors": [], "memo": _memo_of(p),
                "msg": request.query_params.get("msg", "")})
    return templates.TemplateResponse(request, "form.html", ctx)


def _memo_of(p: dict):
    """予約に紐付いたメモ（無ければ None）"""
    if not p.get("memo_id"):
        return None
    con = db.connect()
    try:
        return db.memo_get(con, int(p["memo_id"]))
    finally:
        con.close()


def _save_upload(upload) -> dict:
    """UploadFile を postcal/data/media/<uuid>.<ext> に保存して media 要素を返す"""
    ext = kinds.ext_of(upload.filename)
    name = f"{uuid.uuid4().hex}.{ext}"
    os.makedirs(db.MEDIA_DIR, exist_ok=True)
    upload.file.seek(0)
    with open(os.path.join(db.MEDIA_DIR, name), "wb") as out:
        shutil.copyfileobj(upload.file, out)
    kind = "video" if ext in kinds.VIDEO_EXT else "image"
    return {"name": name, "kind": kind, "orig": upload.filename}


def _remove_media_file(name: str):
    if re.fullmatch(r"[0-9a-f]{32}\.[a-z0-9]{2,5}", name):
        try:
            os.remove(os.path.join(db.MEDIA_DIR, name))
        except FileNotFoundError:
            pass


async def parse_form(request: Request, existing: dict | None):
    """フォームを検証して (data, errors, uploads) を返す。uploads は保存前の UploadFile 一覧。"""
    form = await request.form()
    errors = []
    data = {}

    post_date = (form.get("post_date") or "").strip()
    if not DATE_RE.match(post_date):
        errors.append("日付の形式が不正です")
    else:
        try:
            date.fromisoformat(post_date)
        except ValueError:
            errors.append("存在しない日付です")
    data["post_date"] = post_date

    try:
        slot = int(form.get("slot") or 0)
    except ValueError:
        slot = 0
    if slot not in kinds.SLOTS:
        errors.append("投稿時刻は 6 / 12 / 17 / 20 時のどれかを選んでください")
    data["slot"] = slot

    kind = form.get("kind") or ""
    if kind not in kinds.KINDS:
        errors.append("投稿種類を選んでください")
        data["what_id"] = ""
    else:
        data["what_id"] = kinds.KINDS[kind][1]
    data["kind"] = kind

    text = (form.get("text") or "").replace("\r\n", "\n").strip()
    if not text:
        errors.append("投稿文が空です")
    data["text"] = text

    # 続きの投稿（スレッド・セルフリプ）。カード 1 枚 = 1 投稿で、name=reply が投稿の数だけ届く。
    # カード内に ===== だけの行があれば そこでも分割する（スレッド全文を 1 枚に貼ったとき用）。
    # 旧フォームの name=replies（1 欄に ===== 区切り）も受け付ける
    reply_fields = [v for v in form.getlist("reply") if isinstance(v, str)] + [form.get("replies") or ""]
    data["replies"] = [s.strip() for raw in reply_fields
                       for s in REPLY_SPLIT_RE.split(raw.replace("\r\n", "\n")) if s.strip()]

    data["threads_enabled"] = bool(form.get("threads_enabled"))

    note_url = (form.get("note_url") or "").strip()
    if not note_url:
        m = NOTE_URL_RE.search("\n".join(data["replies"]) + "\n" + text)
        note_url = m.group(0) if m else ""
    data["note_url"] = note_url

    # neta_id（ネタの出所。フォームには項目が無いので、編集時は既存値を保つ。
    # z01 の予約には postcal_import.py が noteNeta[..] 等を入れる）
    data["neta_id"] = (existing.get("neta_id", "") if existing else "")
    # session_url（原稿を作った Claude セッション。同じくフォームに項目は無いので、編集時は既存値を保つ）
    data["session_url"] = (existing.get("session_url", "") if existing else "")

    # メディア: 既存（削除指定を除く）＋ 新規アップロード
    keep = list(existing["media"]) if existing else []
    remove = set(form.getlist("remove_media"))
    keep = [m for m in keep if m["name"] not in remove]
    data["_removed"] = [m["name"] for m in (existing["media"] if existing else []) if m["name"] in remove]

    uploads = []
    for f in form.getlist("media"):
        if not getattr(f, "filename", ""):
            continue
        ext = kinds.ext_of(f.filename)
        if ext not in kinds.IMAGE_EXT and ext not in kinds.VIDEO_EXT:
            errors.append(f"{f.filename}: 対応していない形式です（png/jpg/jpeg/gif/mp4/mov）")
            continue
        f.file.seek(0, os.SEEK_END)
        size = f.file.tell()
        f.file.seek(0)
        limit = kinds.IMAGE_EXT.get(ext) or kinds.VIDEO_EXT.get(ext)
        if size > limit:
            errors.append(f"{f.filename}: {size / kinds.MB:.1f}MB は上限 {limit // kinds.MB}MB を超えています")
            continue
        uploads.append(f)

    all_kinds = [m["kind"] for m in keep] + [("video" if kinds.ext_of(f.filename) in kinds.VIDEO_EXT else "image") for f in uploads]
    n_img, n_vid = all_kinds.count("image"), all_kinds.count("video")
    if n_vid > 1:
        errors.append("動画は 1 本までです")
    if n_vid and n_img:
        errors.append("画像と動画は同時に付けられません")
    if n_img > kinds.MAX_IMAGES:
        errors.append(f"画像は {kinds.MAX_IMAGES} 枚までです")
    names = [m["name"] for m in keep] + [f.filename for f in uploads]
    if len(names) > 1 and any(kinds.ext_of(n) == "gif" for n in names):
        errors.append("GIF は 1 枚だけで付けてください（ほかの画像・動画と一緒には付けられません）")
    data["media"] = keep
    return data, errors, uploads


def _render_form_error(request, data, errors, existing):
    p = dict(existing) if existing else empty_post(data.get("post_date") or today_jst().isoformat())
    p.update({k: v for k, v in data.items() if not k.startswith("_")})
    p["threads_enabled"] = 1 if data.get("threads_enabled") else 0
    now = datetime.now(db.JST)
    if p.get("status"):
        try:
            decorate(p, now.date(), now.hour)
        except ValueError:
            p["state"] = p["status"]
    ctx = ctx_common(request)
    ctx.update({"post": p, "errors": errors, "memo": _memo_of(p)})
    return templates.TemplateResponse(request, "form.html", ctx, status_code=400)


async def create_post(request: Request):
    data, errors, uploads = await parse_form(request, None)
    form = await request.form()
    memo_raw = (form.get("memo_id") or "").strip()
    con = db.connect()
    try:
        memo = db.memo_get(con, int(memo_raw)) if memo_raw.isdigit() else None
        if memo:   # メモから作った予約: 紐付けと、ネタ番号の引き継ぎ
            data["memo_id"] = memo["id"]
            if memo["neta_id"]:
                data["neta_id"] = memo["neta_id"]
        if not errors and db.slot_taken(con, data["post_date"], data["slot"]):
            errors.append(f"{data['post_date']} {data['slot']}時 の枠にはすでに予約があります（1 枠 1 投稿）")
        if errors:
            return _render_form_error(request, data, errors, None)
        data["media"] = data["media"] + [_save_upload(f) for f in uploads]
        post_id = db.create(con, data)
        if memo and memo["status"] == "sleep":   # 予約が 1 件できたら寝かせ中 → 展開中
            db.memo_set_status(con, memo["id"], "active")
    finally:
        con.close()
    return RedirectResponse(f"/?month={data['post_date'][:7]}&msg=登録しました（#{post_id}）", status_code=303)


async def update_post(request: Request):
    post_id = int(request.path_params["post_id"])
    con = db.connect()
    try:
        existing = db.get(con, post_id)
        if not existing:
            return PlainTextResponse("not found", status_code=404)
        if existing["status"] == "posting":
            return PlainTextResponse("投稿処理中のため編集できません", status_code=409)
        data, errors, uploads = await parse_form(request, existing)
        # 「投稿予約」（draft → queued）/「下書きに戻す」（queued → draft）。ボタンの name=action で区別する
        action = ((await request.form()).get("action") or "").strip()
        approve = action == "approve" and existing["status"] == "draft"
        unapprove = action == "unapprove" and existing["status"] == "queued"
        post_now = action == "post_now" and existing["status"] in ("draft", "queued", "failed")
        # 今すぐ投稿は枠を使わないので、仮の日時が他の予約と重なっていても止めない
        if not post_now and not errors and db.slot_taken(con, data["post_date"], data["slot"], exclude_id=post_id):
            errors.append(f"{data['post_date']} {data['slot']}時 の枠にはすでに予約があります（1 枠 1 投稿）")
        if approve and not errors:
            now = datetime.now(db.JST)
            d = date.fromisoformat(data["post_date"])
            if d < now.date() or (d == now.date() and data["slot"] <= now.hour):
                errors.append("過ぎた枠には投稿予約できません。日付・時刻を直してから「投稿予約」を押してください")
        if errors:
            return _render_form_error(request, data, errors, existing)
        data["media"] = data["media"] + [_save_upload(f) for f in uploads]
        db.update(con, post_id, data)
        # 失敗した予約を直して保存したら、再び queued に戻す（投稿済みは触らない）
        if existing["status"] == "failed":
            db.set_status(con, post_id, "queued", error="")
        if approve:
            db.set_status(con, post_id, "queued")
        elif unapprove:
            db.set_status(con, post_id, "draft")
        for name in data["_removed"]:
            _remove_media_file(name)
    finally:
        con.close()
    if post_now:
        msg = await run_in_threadpool(_run_post_now, post_id)
        return RedirectResponse(f"/?month={today_jst().strftime('%Y-%m')}&msg={quote(msg)}", status_code=303)
    msg = ("投稿予約しました" if approve else "下書きに戻しました" if unapprove else "更新しました") + f"（#{post_id}）"
    return RedirectResponse(f"/?month={data['post_date'][:7]}&msg={msg}", status_code=303)


NETA_SHEET_RE = re.compile(r"^(?:noteNeta|newsTopics)\[\d+\]$")   # ネタシートの行を指す neta_id（ボツにできるもの）
NETA_STATUS_SCRIPT = os.path.join(os.path.dirname(HERE), "scripts", "neta_sheet_status.py")
NETA_STATUS_TIMEOUT = 60   # 秒


def _scrap_neta(neta_id: str):
    """ネタシートのステータスを「ボツ」にする（scripts/neta_sheet_status.py）。戻り値は (成功か, 画面に出す文)。

    使用済みのネタは書き換えない（note・長文に使った記録を残す）。その場合も成功として扱う。
    """
    env = dict(os.environ)
    env.setdefault("HOME", "/root")
    try:
        r = subprocess.run(["/usr/bin/python3", NETA_STATUS_SCRIPT, "scrap", neta_id],
                           capture_output=True, text=True, timeout=NETA_STATUS_TIMEOUT,
                           cwd=os.path.dirname(NETA_STATUS_SCRIPT), env=env)
    except subprocess.TimeoutExpired:
        return False, "シートの更新が時間内に終わりませんでした"
    except OSError as e:
        return False, f"シートの更新を実行できませんでした（{e}）"
    try:
        res = json.loads((r.stdout or "").strip().splitlines()[-1])
    except (ValueError, IndexError):
        return False, ((r.stderr or "").strip()[-200:] or f"終了コード {r.returncode}")
    result = res.get("result")
    if result == "scrapped":
        return True, f"{neta_id} をボツにしました"
    if result == "already":
        return True, f"{neta_id} はすでにボツです"
    if result == "kept_used":
        return True, f"{neta_id} は使用済みのため、ステータスは変えていません"
    if result == "kept_other":
        return True, f"{neta_id} のステータスは「{res.get('before', '')}」のため、変えていません"
    if result == "not_found":
        return False, f"{neta_id} の行がシートに見つかりません"
    return False, str(res.get("error") or result)[:200]


async def delete_post(request: Request):
    post_id = int(request.path_params["post_id"])
    form = await request.form()
    want_scrap = form.get("scrap_neta") == "1"
    con = db.connect()
    try:
        p = db.get(con, post_id)
    finally:
        con.close()
    if not p:
        return PlainTextResponse("not found", status_code=404)
    if p["status"] in ("posting", "posted"):
        return PlainTextResponse("投稿済み・処理中の予約は削除できません", status_code=409)

    # 「ボツにして削除」: 先にシートを更新する。失敗したら削除しない（削除だけ済んでネタが残ると、
    # 気づかないまま同じネタがまた短文に選ばれるため）
    note = ""
    if want_scrap and NETA_SHEET_RE.match(p.get("neta_id") or ""):
        ok, text = await run_in_threadpool(_scrap_neta, p["neta_id"])
        if not ok:
            msg = f"ボツにできませんでした（{text}）。削除はしていません。もう一度試すか、ボツにせず削除してください"
            return RedirectResponse(f"/posts/{post_id}?msg={quote(msg)}", status_code=303)
        note = "。" + text

    con = db.connect()
    try:
        cur = db.get(con, post_id)          # シート更新の間に投稿が始まっていないかを見直す
        if not cur:
            return PlainTextResponse("not found", status_code=404)
        if cur["status"] in ("posting", "posted"):
            return PlainTextResponse("投稿済み・処理中の予約は削除できません", status_code=409)
        db.delete(con, post_id)
    finally:
        con.close()
    for m in p["media"]:
        _remove_media_file(m["name"])
    msg = f"削除しました（#{post_id}）{note}"
    return RedirectResponse(f"/?month={p['post_date'][:7]}&msg={quote(msg)}", status_code=303)


# ---------------- 今すぐ投稿（下書き・予約済み・失敗の「今すぐ投稿」ボタン） ----------------

POST_NOW_SCRIPT = os.path.join(os.path.dirname(HERE), "scripts", "post_scheduled.py")
POST_NOW_TIMEOUT = 900   # 秒。動画のアップロードと Threads 転載を含むので余裕を持たせる


def _run_post_now(post_id: int) -> str:
    """cron の枠と同じ投稿処理（scripts/post_scheduled.py）を、この予約 1 件について今すぐ実行する。

    X → 続きの投稿 → outputs 記録 → Threads 転載まで行い、画面に出す結果文を返す。
    二重投稿の防止はスクリプト側（db.claim_id）が受け持つ。
    """
    env = dict(os.environ, MIRROR_THREADS="1")   # cron のラッパーと同じく Threads にも転載する
    env.setdefault("HOME", "/root")              # systemd 配下では HOME が無いことがある（gws の認証に必要）
    try:
        r = subprocess.run(["/usr/bin/python3", POST_NOW_SCRIPT, "--id", str(post_id)],
                           capture_output=True, text=True, timeout=POST_NOW_TIMEOUT,
                           cwd=os.path.dirname(HERE), env=env)
    except subprocess.TimeoutExpired:
        return f"投稿が時間内に終わりませんでした（#{post_id}）。X を確認してから、画面を再読み込みしてください"
    except OSError as e:
        return f"投稿を実行できませんでした（{e}）"
    con = db.connect()
    try:
        p = db.get(con, post_id)
    finally:
        con.close()
    if r.returncode == 20:
        return f"投稿しませんでした（#{post_id}）。すでに投稿中・投稿済みの可能性があります"
    if r.returncode != 0 or not p or p["status"] != "posted":
        detail = ((p or {}).get("error") or (r.stdout or "").strip()[-200:] or f"終了コード {r.returncode}")
        return f"投稿に失敗しました（#{post_id}）: {detail[:200]}"
    msg = f"投稿しました（#{post_id}） {p['x_url']}"
    if p["error"]:
        msg += f" ※ 一部失敗: {p['error'][:200]}"
    return msg


# ---------------- 予約ファイルの取り込み（「更新」ボタン） ----------------

IMPORT_UNIT = "postcal-import.service"
IMPORT_LOG = os.path.join(os.path.dirname(HERE), "logs", "postcal_import.log")
IMPORT_TIMEOUT = 180   # 秒。git pull・push を含むので余裕を持たせる


def _run_import() -> str:
    """10 分ごとのタイマーと同じ取り込み（postcal-import.service）を今すぐ 1 回実行し、画面に出す結果文を返す。

    systemd の oneshot を start するので、終わるまで待つ。定期実行と重なっても二重には走らない
    （実行中なら systemd がその実行の完了を待つ）。投稿は一切しない。
    """
    try:
        offset = os.path.getsize(IMPORT_LOG)
    except OSError:
        offset = 0
    try:
        r = subprocess.run(["systemctl", "start", IMPORT_UNIT], capture_output=True, text=True,
                           timeout=IMPORT_TIMEOUT)
    except subprocess.TimeoutExpired:
        return "更新が時間内に終わりませんでした。少し待ってから画面を再読み込みしてください"
    except OSError as e:
        return f"更新を実行できませんでした（{e}）"
    # この実行で増えたログから、集計と警告を拾う
    lines = []
    try:
        with open(IMPORT_LOG, encoding="utf-8", errors="replace") as f:
            f.seek(offset)
            lines = [ln.strip() for ln in f if ln.strip()]
    except OSError:
        pass
    summary = next((ln.split("集計:", 1)[1].strip() for ln in reversed(lines) if "集計:" in ln), "")
    warn = next((ln.split("] ", 1)[-1] for ln in lines if "⚠" in ln), "")
    if r.returncode != 0:
        detail = warn or (r.stderr or "").strip()[-200:] or f"終了コード {r.returncode}"
        return f"更新に失敗しました: {detail[:200]}"
    msg = f"更新しました（{summary}）" if summary else "更新しました"
    if warn:
        msg += f" ※ {warn[:200]}"
    return msg


async def import_now(request: Request):
    msg = await run_in_threadpool(_run_import)
    month = (await request.form()).get("month") or ""
    if not re.fullmatch(r"\d{4}-\d{2}", month):
        month = today_jst().strftime("%Y-%m")
    return RedirectResponse(f"/?month={month}&msg={quote(msg)}", status_code=303)


# ---------------- routine の起動（「短文作成」「リライト作成」ボタン） ----------------

ROUTINE_FIRE_BASE = os.environ.get("POSTCAL_ROUTINE_FIRE_BASE", "https://api.anthropic.com").rstrip("/")
ROUTINE_TOKENS_PATH = os.environ.get("POSTCAL_ROUTINE_TOKENS") or os.path.join(db.DATA_DIR, "routine_tokens.json")
ROUTINE_COOLDOWN = 120   # 秒。同じ routine の連打（二重起動）を防ぐ
SESSION_URL_RE = re.compile(r"^https://claude\.ai/code/session_[A-Za-z0-9_-]+$")
SESSION_ID_RE = re.compile(r"^(?:cse_|session_)([A-Za-z0-9]{8,64})$")
ROUTINE_SESSIONS_PATH = os.path.join(db.DATA_DIR, "routine_sessions.json")   # 最近起動したセッション（git 管理外）
ROUTINE_SESSIONS_KEEP = 30    # 控える件数
ROUTINE_SESSIONS_SHOW = 5     # カレンダーに出す件数
_routine_last_fired = {}   # キー -> 最後に起動した時刻（time.monotonic）


def _session_url(body: dict) -> str:
    """起動 API の応答から、セッションの URL を取り出す。

    URL が無い・形が違うときは、セッションの ID から組み立てる（cse_XXXX / session_XXXX → /code/session_XXXX）。
    2026-12-10、本番の応答で URL が取れず、リンクが出なかったため。
    """
    url = body.get("claude_code_session_url") or ""
    if isinstance(url, str) and SESSION_URL_RE.match(url):
        return url
    m = SESSION_ID_RE.match(str(body.get("claude_code_session_id") or ""))
    return f"https://claude.ai/code/session_{m.group(1)}" if m else ""


def _routine_sessions() -> list:
    try:
        with open(ROUTINE_SESSIONS_PATH, encoding="utf-8") as f:
            rows = json.load(f)
    except (OSError, ValueError):
        return []
    return [r for r in rows if isinstance(r, dict) and SESSION_URL_RE.match(str(r.get("url") or ""))]


def _remember_session(key: str, label: str, text: str, url: str):
    rows = _routine_sessions()
    rows.append({"at": datetime.now(db.JST).strftime("%Y-%m-%d %H:%M"), "key": key, "label": label,
                 "text": " ".join(text.split())[:60], "url": url})
    tmp = ROUTINE_SESSIONS_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(rows[-ROUTINE_SESSIONS_KEEP:], f, ensure_ascii=False, indent=1)
    os.replace(tmp, ROUTINE_SESSIONS_PATH)


def _fire_routine(key: str, text: str = ""):
    """routine を API トリガーで起動する。戻り値は (画面に出す結果文, セッション URL か空文字)。

    原稿を作って予約ファイルを push するところまでが routine の仕事で、X への投稿はしない。
    text があれば API トリガーの text として渡す（routine 側には <routine-fire-payload> として届く）。
    """
    label, trig_id = kinds.ROUTINES[key]
    try:
        with open(ROUTINE_TOKENS_PATH, encoding="utf-8") as f:
            token = (json.load(f).get(key) or "").strip()
    except (OSError, ValueError):
        token = ""
    if not token:
        return f"{label}: 起動用トークンが未設定です（postcal/data/routine_tokens.json の \"{key}\"）", ""
    wait = ROUTINE_COOLDOWN - (time.monotonic() - _routine_last_fired.get(key, -ROUTINE_COOLDOWN))
    if wait > 0:
        return f"{label}: 起動したばかりです。{int(wait) + 1} 秒待ってから押してください", ""
    req = urllib.request.Request(
        f"{ROUTINE_FIRE_BASE}/v1/claude_code/routines/{trig_id}/fire",
        data=json.dumps({"text": text} if text else {}).encode("utf-8"), method="POST",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                 "anthropic-version": "2023-06-01", "anthropic-beta": "experimental-cc-routine-2026-04-01"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = json.loads(resp.read().decode("utf-8", "replace") or "{}")
    except urllib.error.HTTPError as e:
        hint = {401: "トークンが無効です", 403: "トークンが無効です", 404: "routine が見つかりません",
                429: "起動回数の上限です。時間をおいてください"}.get(e.code, "")
        return f"{label}: 起動に失敗しました（HTTP {e.code}{' ' + hint if hint else ''}）", ""
    except (urllib.error.URLError, OSError, ValueError) as e:
        return f"{label}: 起動に失敗しました（{str(e)[:120]}）", ""
    _routine_last_fired[key] = time.monotonic()
    url = _session_url(body)
    # 応答の形が変わったときに原因を追えるよう、項目名と URL の形だけを残す（ID の中身は伏せる）
    shape = re.sub(r"[A-Za-z0-9]{6,}", "…", str(body.get("claude_code_session_url") or "(なし)"))
    print(f"[routine] fire {key}: keys={sorted(body.keys())} url_shape={shape} link={'ok' if url else 'none'}",
          file=sys.stderr, flush=True)
    if url:
        try:
            _remember_session(key, label, text, url)
        except OSError as e:
            print(f"[routine] セッションの記録に失敗: {e}", file=sys.stderr, flush=True)
    else:
        return (f"{label}: 起動しましたが、セッションのリンクを取得できませんでした。"
                "claude.ai/code の一覧から開いてください"), ""
    done = kinds.ROUTINE_DONE.get(key) or "routine を起動しました。原稿ができると下書きが入ります（10〜15 分ほど。「更新」ですぐ反映）"
    return f"{label}: {done}", url


async def run_routine(request: Request):
    key = request.path_params["key"]
    if key not in kinds.ROUTINES:
        return PlainTextResponse("not found", status_code=404)
    form = await request.form()
    text = ""
    if key in kinds.ROUTINE_INPUTS:
        text = (form.get("text") or "").strip()
        if not text:
            msg, url = f"{kinds.ROUTINES[key][0]}: ネタが空です。入力してから起動してください", ""
        elif len(text) > kinds.ROUTINE_INPUT_MAX:
            msg, url = f"{kinds.ROUTINES[key][0]}: ネタが長すぎます（{len(text)} 字。上限 {kinds.ROUTINE_INPUT_MAX} 字）", ""
        else:
            msg, url = await run_in_threadpool(_fire_routine, key, text)
    else:
        msg, url = await run_in_threadpool(_fire_routine, key)
    month = form.get("month") or ""
    if not re.fullmatch(r"\d{4}-\d{2}", month):
        month = today_jst().strftime("%Y-%m")
    return RedirectResponse(f"/?month={month}&msg={quote(msg)}" + (f"&session={quote(url, safe='')}" if url else ""),
                            status_code=303)


# ---------------- ネタのメモ ----------------

def _render_md(body: str) -> str:
    """メモ本文のマークダウン → HTML。生の < はエスケープして、タグは通さない（> の引用は生かす）"""
    safe = (body or "").replace("&", "&amp;").replace("<", "&lt;")
    try:
        import markdown
        return markdown.markdown(safe, extensions=["sane_lists", "nl2br"])
    except ImportError:   # markdown が無い環境の簡易表示
        return "<pre style=\"white-space:pre-wrap\">" + html.escape(body or "") + "</pre>"


def memo_ctx(request: Request):
    ctx = ctx_common(request)
    ctx.update({"memo_status": kinds.MEMO_STATUS, "memo_targets": kinds.MEMO_TARGETS, "memo_spawn": kinds.MEMO_SPAWN})
    return ctx


def _tags_of(raw: str) -> list:
    out = []
    for x in re.split(r"[,\s、]+", raw or ""):
        x = x.strip().lstrip("#")
        if x and x not in out:
            out.append(x)
    return out


async def memo_list(request: Request):
    q = (request.query_params.get("q") or "").strip()
    status = request.query_params.get("status", "")
    tag = (request.query_params.get("tag") or "").strip()
    target = request.query_params.get("target", "")
    con = db.connect()
    try:
        memos = db.memo_list(con)
    finally:
        con.close()
    all_tags = sorted({t for m in memos for t in m["tag_list"]})
    counts = {k: sum(1 for m in memos if m["status"] == k) for k in kinds.MEMO_STATUS}
    rows = [m for m in memos
            if (not status or m["status"] == status)
            and (not tag or tag in m["tag_list"])
            and (not target or target in m["target_list"])
            and (not q or q.lower() in (m["title"] + "\n" + m["body"] + "\n" + m["tags"] + m["neta_id"]).lower())]
    ctx = memo_ctx(request)
    ctx.update({"memos": rows, "all_tags": all_tags, "counts": counts, "total": len(memos),
                "f": {"q": q, "status": status, "tag": tag, "target": target},
                "msg": request.query_params.get("msg", "")})
    return templates.TemplateResponse(request, "memos.html", ctx)


def _empty_memo() -> dict:
    return {"id": None, "title": "", "body": "", "status": "sleep", "targets": "", "tags": "", "neta_id": "",
            "target_list": [], "tag_list": [], "created_at": "", "updated_at": ""}


async def memo_new(request: Request):
    ctx = memo_ctx(request)
    ctx.update({"memo": _empty_memo(), "posts": [], "preview": "", "errors": [], "msg": ""})
    return templates.TemplateResponse(request, "memo_form.html", ctx)


async def memo_edit(request: Request):
    memo_id = int(request.path_params["memo_id"])
    con = db.connect()
    try:
        m = db.memo_get(con, memo_id)
        posts = db.memo_posts(con, memo_id) if m else []
    finally:
        con.close()
    if not m:
        return PlainTextResponse("not found", status_code=404)
    now = datetime.now(db.JST)
    for p in posts:
        decorate(p, now.date(), now.hour)
    ctx = memo_ctx(request)
    ctx.update({"memo": m, "posts": posts, "preview": _render_md(m["body"]), "errors": [],
                "msg": request.query_params.get("msg", "")})
    return templates.TemplateResponse(request, "memo_form.html", ctx)


async def memo_save(request: Request):
    raw_id = request.path_params.get("memo_id")
    form = await request.form()
    title = (form.get("title") or "").strip()
    d = {"title": title, "body": (form.get("body") or "").replace("\r\n", "\n"),
         "status": form.get("status") if form.get("status") in kinds.MEMO_STATUS else "sleep",
         "targets": [k for k in kinds.MEMO_TARGETS if k in form.getlist("targets")],
         "tags": _tags_of(form.get("tags") or ""), "neta_id": (form.get("neta_id") or "").strip()}
    action = form.get("action") or ""
    if not title:
        m = _empty_memo()
        m.update({"id": int(raw_id) if raw_id else None, "body": d["body"], "status": d["status"], "neta_id": d["neta_id"],
                  "target_list": d["targets"], "tag_list": d["tags"]})
        ctx = memo_ctx(request)
        ctx.update({"memo": m, "posts": [], "preview": "", "errors": ["タイトルを入れてください"], "msg": ""})
        return templates.TemplateResponse(request, "memo_form.html", ctx, status_code=400)
    con = db.connect()
    try:
        if raw_id and not db.memo_get(con, int(raw_id)):
            return PlainTextResponse("not found", status_code=404)
        memo_id = db.memo_save(con, int(raw_id) if raw_id else None, d)
    finally:
        con.close()
    # 「長文にする」「短文にする」: 保存してから新規予約フォームへ（メモの本文・ネタ番号を引き継ぐ）
    if action.startswith("spawn:") and action[6:] in kinds.MEMO_SPAWN:
        return RedirectResponse(f"/new?memo={memo_id}&kind={kinds.MEMO_SPAWN[action[6:]]}", status_code=303)
    return RedirectResponse(f"/memos/{memo_id}?msg=保存しました", status_code=303)


async def memo_delete(request: Request):
    memo_id = int(request.path_params["memo_id"])
    con = db.connect()
    try:
        if not db.memo_get(con, memo_id):
            return PlainTextResponse("not found", status_code=404)
        db.memo_delete(con, memo_id)
    finally:
        con.close()
    return RedirectResponse(f"/memos?msg=メモを削除しました（#{memo_id}）", status_code=303)


async def healthz(request: Request):
    return PlainTextResponse("ok")


os.makedirs(db.MEDIA_DIR, exist_ok=True)

routes = [
    Route("/", calendar_view),
    Route("/new", new_form),
    Route("/posts", create_post, methods=["POST"]),
    Route("/posts/{post_id:int}", edit_form),
    Route("/posts/{post_id:int}", update_post, methods=["POST"]),
    Route("/posts/{post_id:int}/delete", delete_post, methods=["POST"]),
    Route("/memos", memo_list),
    Route("/memos/new", memo_new),
    Route("/memos", memo_save, methods=["POST"]),
    Route("/memos/{memo_id:int}", memo_edit),
    Route("/memos/{memo_id:int}", memo_save, methods=["POST"]),
    Route("/memos/{memo_id:int}/delete", memo_delete, methods=["POST"]),
    Route("/tasks", tasks.board),                                         # タスク管理（カンバン。postcal/tasks.py）
    Route("/tasks/new", tasks.new_form),
    Route("/tasks", tasks.save, methods=["POST"]),
    Route("/tasks/{task_id:int}", tasks.edit_form),
    Route("/tasks/{task_id:int}", tasks.save, methods=["POST"]),
    Route("/tasks/{task_id:int}/move", tasks.move, methods=["POST"]),
    Route("/tasks/reorder", tasks.reorder, methods=["POST"]),
    Route("/tasks/{task_id:int}/delete", tasks.delete, methods=["POST"]),
    Route("/api/nb/tasks", tasks.api_list),                               # タスクの API（X-NB-Token 認証）
    Route("/api/nb/tasks", tasks.api_create, methods=["POST"]),
    Route("/api/nb/tasks/{task_id:int}", tasks.api_update, methods=["POST"]),
    Route("/reads", reads.index),                                         # あとで読む（postcal/reads.py）
    Route("/reads/new", reads.new_form),
    Route("/reads", reads.create, methods=["POST"]),
    Route("/reads/thumb/{name}", reads.thumb),
    Route("/reads/{read_id:int}", reads.edit_form),
    Route("/reads/{read_id:int}", reads.update, methods=["POST"]),
    Route("/reads/{read_id:int}/delete", reads.delete, methods=["POST"]),
    Route("/api/nb/reads", reads.api_list),                               # あとで読むの API（X-NB-Token 認証）
    Route("/api/nb/reads", reads.api_create, methods=["POST"]),
    Route("/refs", refs.index),                                           # 参考投稿（postcal/refs.py）
    Route("/refs/new", refs.new_form),
    Route("/refs", refs.create, methods=["POST"]),
    Route("/refs/{ref_id:int}", refs.edit_form),
    Route("/refs/{ref_id:int}", refs.update, methods=["POST"]),
    Route("/refs/{ref_id:int}/delete", refs.delete, methods=["POST"]),
    Route("/api/nb/refs", refs.api_list),                                 # 参考投稿の API（X-NB-Token 認証）
    Route("/api/nb/refs", refs.api_create, methods=["POST"]),
    Route("/import", import_now, methods=["POST"]),
    Route("/routines/{key}/run", run_routine, methods=["POST"]),
    Route("/api/nb/jobs", nbapi.create_job, methods=["POST"]),             # NotebookLM 中継（X-NB-Token 認証）
    Route("/api/nb/jobs/{job_id}", nbapi.get_job),
    Route("/api/nb/doc", relayapi.doc, methods=["POST"]),                  # Google ドキュメント中継（同じトークン）
    Route("/api/nb/note-draft", relayapi.note_draft, methods=["POST"]),    # note 下書き中継（同じトークン）
    Route("/api/nb/drive-folder", relayapi.drive_folder, methods=["POST"]),  # Drive フォルダ中継（W009 配下のみ・同じトークン）
    Route("/healthz", healthz),
    Mount("/m", StaticFiles(directory=db.MEDIA_DIR), name="media"),       # 公開（Threads が取得）
    Mount("/static", StaticFiles(directory=os.path.join(HERE, "static")), name="static"),
]

app = Starlette(routes=routes)
