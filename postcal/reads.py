"""postcal の「あとで読む」（ウェブページのストック）。予約・タスクとは独立した機能で、このファイルだけで完結する。

画面（Caddy の Basic 認証の内側）:
  GET  /reads                    一覧（?tag= で絞り込み。?view=list|card で表示の切り替え。選んだ表示は cookie に残す）
  GET  /reads/new                追加（?url=&title= で初期値。ブックマークレットから開く）
  POST /reads                    追加（ページを読みに行き、タイトルとサムネイルを取る）
  GET  /reads/{id}               編集
  POST /reads/{id}               更新（タイトル・タグ・メモ）
  POST /reads/{id}/delete        削除（「読んだ」。サムネイルのファイルも消す）
  GET  /reads/thumb/{name}       サムネイル（認証の内側で配る。公開の /m には置かない）

API（X-NB-Token 認証。トークンは NotebookLM 中継と共用）:
  GET  /api/nb/reads?tag=        一覧
  POST /api/nb/reads             追加 {url, tags?, title?, note?, source?}。同じ URL があればタグを足すだけ
  ※ API からは削除できない（削除は画面だけ）

ページの取得（fetch_meta）の安全策:
- http / https だけ。リダイレクト先も同じ検査を通す
- 名前を解決した IP アドレスが外向け（グローバル）のときだけ、その IP へつなぐ（VPS 内部・社内向けの宛先を
  読ませない。解決した IP そのものへつなぐので、名前解決のあとで宛先を変える手口も効かない）
- HTML は先頭 512KB、画像は 2MB まで。時間は 1 回 10 秒まで
- 画像は拡張子ではなく中身の先頭バイトで判定する（png / jpg / gif / webp）
"""
import http.client
import ipaddress
import os
import re
import socket
import ssl
import urllib.error
import urllib.request
import uuid
from datetime import datetime
from html.parser import HTMLParser
from urllib.parse import quote, urljoin, urlsplit

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse
from starlette.templating import Jinja2Templates

from . import db, nbapi

HERE = os.path.dirname(os.path.abspath(__file__))
templates = Jinja2Templates(directory=os.path.join(HERE, "templates"))

DEFAULT_TAGS = ("news", "ネタ", "Tips")
VIEWS = ("list", "card")
MAX_ITEMS = 2000
MAX_URL = 2000
MAX_TITLE = 300
MAX_NOTE = 2000
MAX_TAGS = 8
MAX_HTML = 512 * 1024
MAX_IMAGE = 2 * 1024 * 1024
FETCH_TIMEOUT = 10
CONNECT_TIMEOUT = 4
URL_RE = re.compile(r"^https?://[^\s\x00-\x1f\"'<>]+$")
TAG_RE = re.compile(r"^[^\s,\x00-\x1f\"'<>&/]{1,20}$")
SOURCE_RE = re.compile(r"^[^\x00-\x1f]{1,60}$")
THUMB_RE = re.compile(r"^[0-9a-f]{32}\.(png|jpg|gif|webp)$")
USER_AGENT = "Mozilla/5.0 (compatible; postcal-reader/1.0)"

SCHEMA = """
CREATE TABLE IF NOT EXISTS reads (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  url TEXT NOT NULL UNIQUE,
  title TEXT NOT NULL DEFAULT '',
  site TEXT NOT NULL DEFAULT '',
  image TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT '',
  tags TEXT NOT NULL DEFAULT '',
  source TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);
"""


def thumb_dir() -> str:
    return os.path.join(db.DATA_DIR, "read_thumbs")


def _connect():
    con = db.connect()
    con.executescript(SCHEMA)
    return con


def _now() -> str:
    return datetime.now(db.JST).strftime("%Y-%m-%d %H:%M:%S")


# ---------------- ページの取得 ----------------

def _is_public_ip(text: str) -> bool:
    try:
        ip = ipaddress.ip_address(text.split("%")[0])
    except ValueError:
        return False
    if getattr(ip, "ipv4_mapped", None):
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


def _guarded_connection(address, timeout=FETCH_TIMEOUT, source_address=None):
    """名前を解決し、外向けの IP にだけつなぐ（解決した IP そのものへつなぐので、あとから宛先を変えられない）"""
    host, port = address
    last = None
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    infos.sort(key=lambda i: i[0] != socket.AF_INET)      # IPv4 を先に試す（IPv6 がつながらない環境で待たされない）
    for info in infos[:4]:
        ip = info[4][0]
        if not _is_public_ip(ip):
            continue
        try:
            sock = socket.create_connection((ip, port), CONNECT_TIMEOUT)
            sock.settimeout(timeout if isinstance(timeout, (int, float)) else FETCH_TIMEOUT)
            return sock
        except OSError as e:
            last = e
    raise last or OSError("外向けでない宛先です")


class _HTTPConn(http.client.HTTPConnection):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = _guarded_connection


class _HTTPSConn(http.client.HTTPSConnection):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = _guarded_connection


class _HTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(_HTTPConn, req)


class _HTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_HTTPSConn, req, context=ssl.create_default_context())


class _Redirect(urllib.request.HTTPRedirectHandler):
    max_redirections = 5

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urlsplit(newurl).scheme not in ("http", "https"):
            raise urllib.error.HTTPError(newurl, code, "http / https 以外へのリダイレクト", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _opener():
    op = urllib.request.OpenerDirector()          # 既定のハンドラ（file・ftp・環境変数のプロキシ）は入れない
    for h in (_HTTPHandler(), _HTTPSHandler(), _Redirect(), urllib.request.HTTPDefaultErrorHandler(),
              urllib.request.HTTPErrorProcessor()):
        op.add_handler(h)
    return op


def _get(url: str, limit: int, accept: str):
    """(本文の先頭 limit バイト, Content-Type, 最終 URL)。limit を超えた分は読まない"""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept,
                                               "Accept-Language": "ja,en;q=0.8"})
    with _opener().open(req, timeout=FETCH_TIMEOUT) as r:
        return r.read(limit + 1), (r.headers.get("Content-Type") or ""), r.geturl()


class _Meta(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.meta = {}
        self.title = ""
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag == "title" and not self.title:
            self._in_title = True
        elif tag == "meta":
            a = {k.lower(): (v or "") for k, v in attrs}
            key = (a.get("property") or a.get("name") or "").lower()
            if key and a.get("content") and key not in self.meta:
                self.meta[key] = a["content"].strip()

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data


def _decode(raw: bytes, ctype: str) -> str:
    m = re.search(r"charset=([\w\-]+)", ctype, re.I) or re.search(rb"<meta[^>]+charset=[\"']?([\w\-]+)", raw[:4096], re.I)
    name = m.group(1) if m else "utf-8"
    name = name.decode("ascii", "replace") if isinstance(name, bytes) else name
    try:
        return raw.decode(name, "replace")
    except LookupError:
        return raw.decode("utf-8", "replace")


IMAGE_MAGIC = ((b"\x89PNG\r\n\x1a\n", "png"), (b"\xff\xd8\xff", "jpg"), (b"GIF87a", "gif"), (b"GIF89a", "gif"))


def _image_ext(head: bytes) -> str:
    for sig, ext in IMAGE_MAGIC:
        if head.startswith(sig):
            return ext
    return "webp" if head[:4] == b"RIFF" and head[8:12] == b"WEBP" else ""


def _save_thumb(image_url: str) -> str:
    """画像を取って保存し、ファイル名を返す。取れなければ空文字"""
    try:
        raw, _, _ = _get(image_url, MAX_IMAGE, "image/*")
    except Exception:  # noqa: BLE001
        return ""
    ext = _image_ext(raw[:16])
    if not ext or len(raw) > MAX_IMAGE:
        return ""
    os.makedirs(thumb_dir(), exist_ok=True)
    name = f"{uuid.uuid4().hex}.{ext}"
    with open(os.path.join(thumb_dir(), name), "wb") as f:
        f.write(raw)
    return name


def _one_line(s: str, limit: int) -> str:
    return re.sub(r"\s+", " ", s or "").strip()[:limit]


def fetch_meta(url: str) -> dict:
    """ページのタイトル・サイト名・サムネイルを取る。失敗しても例外は出さず、取れた分だけ返す"""
    out = {"title": "", "site": "", "image": "", "error": ""}
    try:
        raw, ctype, final = _get(url, MAX_HTML, "text/html,application/xhtml+xml")
    except Exception as e:  # noqa: BLE001
        out["error"] = _one_line(str(e), 120) or e.__class__.__name__
        return out
    if "html" not in ctype.lower():
        out["error"] = "HTML ではないページです"
        return out
    p = _Meta()
    try:
        p.feed(_decode(raw[:MAX_HTML], ctype))
    except Exception:  # noqa: BLE001
        pass
    m = p.meta
    out["title"] = _one_line(m.get("og:title") or m.get("twitter:title") or p.title, MAX_TITLE)
    out["site"] = _one_line(m.get("og:site_name") or "", 80)
    image = m.get("og:image") or m.get("og:image:url") or m.get("twitter:image") or m.get("twitter:image:src") or ""
    if image:
        image = urljoin(final, image)
        if URL_RE.match(image) and len(image) <= MAX_URL:
            out["image"] = _save_thumb(image)
    return out


def _remove_thumb(name: str):
    if name and THUMB_RE.match(name):
        try:
            os.remove(os.path.join(thumb_dir(), name))
        except OSError:
            pass


# ---------------- データ ----------------

def clean_tags(value) -> tuple:
    """(タグのリスト, エラー)。文字列（空白・カンマ区切り）でもリストでも受ける"""
    items = value if isinstance(value, (list, tuple)) else re.split(r"[\s,、]+", str(value or ""))
    tags = []
    for t in items:
        t = str(t).strip().lstrip("#")
        if not t or t in tags:
            continue
        if not TAG_RE.match(t):
            return [], f"タグに使えない文字があります: {t[:20]}"
        tags.append(t)
    if len(tags) > MAX_TAGS:
        return [], f"タグは {MAX_TAGS} 個までです"
    return tags, ""


def clean_url(value) -> tuple:
    url = str(value or "").strip()
    if not URL_RE.match(url) or len(url) > MAX_URL or not urlsplit(url).hostname:
        return "", "URL は http:// か https:// で始まる形で入れてください"
    return url, ""


def _pack(tags) -> str:
    return "," + ",".join(tags) + "," if tags else ""


def _row(r):
    if r is None:
        return None
    d = dict(r)
    d["tags"] = [t for t in d["tags"].split(",") if t]
    d["host"] = (urlsplit(d["url"]).hostname or "").removeprefix("www.")
    return d


def get(con, read_id: int):
    return _row(con.execute("SELECT * FROM reads WHERE id=?", (read_id,)).fetchone())


def listing(con, tag: str = ""):
    if tag:
        cur = con.execute("SELECT * FROM reads WHERE tags LIKE ? ESCAPE '\\' ORDER BY id DESC",
                          ("%," + tag.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + ",%",))
    else:
        cur = con.execute("SELECT * FROM reads ORDER BY id DESC")
    return [_row(r) for r in cur]


def tag_counts(rows) -> dict:
    counts = {t: 0 for t in DEFAULT_TAGS}
    for r in rows:
        for t in r["tags"]:
            counts[t] = counts.get(t, 0) + 1
    return counts


def add(con, url: str, tags, title: str = "", note: str = "", source: str = "", meta=None):
    """(行, 新規か)。同じ URL があれば、タグを足して返す（タイトルとメモは、空のときだけ埋める）"""
    cur = con.execute("SELECT * FROM reads WHERE url=?", (url,)).fetchone()
    if cur:
        old = _row(cur)
        merged = old["tags"] + [t for t in tags if t not in old["tags"]]
        con.execute("UPDATE reads SET tags=?, title=?, note=? WHERE id=?",
                    (_pack(merged[:MAX_TAGS]), old["title"] or title, old["note"] or note, old["id"]))
        con.commit()
        return get(con, old["id"]), False
    meta = meta or {}
    c = con.execute("INSERT INTO reads (url, title, site, image, note, tags, source, created_at) VALUES (?,?,?,?,?,?,?,?)",
                    (url, title or meta.get("title", ""), meta.get("site", ""), meta.get("image", ""), note,
                     _pack(tags), source, _now()))
    con.commit()
    return get(con, c.lastrowid), True


async def _add_with_fetch(url: str, tags, title: str, note: str, source: str):
    """(行, 新規か, 取得のエラー文)。上限を超えていれば (None, False, 文)"""
    con = _connect()
    try:
        exists = con.execute("SELECT 1 FROM reads WHERE url=?", (url,)).fetchone()
        if not exists and con.execute("SELECT COUNT(*) FROM reads").fetchone()[0] >= MAX_ITEMS:
            return None, False, f"ストックが上限（{MAX_ITEMS} 件）に達しています"
    finally:
        con.close()
    meta = {} if exists else await run_in_threadpool(fetch_meta, url)
    con = _connect()
    try:
        row, created = add(con, url, tags, title, note, source, meta)
    finally:
        con.close()
    if not created and meta.get("image"):          # 取得のあいだに別の経路で同じ URL が入った
        _remove_thumb(meta["image"])
    return row, created, meta.get("error", "")


# ---------------- 画面 ----------------

def _view(request: Request) -> str:
    v = request.query_params.get("view") or request.cookies.get("reads_view") or "list"
    return v if v in VIEWS else "list"


async def index(request: Request):
    tag = request.query_params.get("tag", "")
    if tag and not TAG_RE.match(tag):
        tag = ""
    view = _view(request)
    con = _connect()
    try:
        everything = listing(con)
    finally:
        con.close()
    rows = [r for r in everything if not tag or tag in r["tags"]]
    host = request.headers.get("host", "")
    base = ("http://" if host.startswith(("127.", "localhost")) else "https://") + host
    bookmarklet = ("javascript:location.href='" + base + "/reads/new?url='+encodeURIComponent(location.href)"
                   "+'&title='+encodeURIComponent(document.title)")
    ctx = {"request": request, "rows": rows, "total": len(everything), "tags": tag_counts(everything), "tag": tag,
           "view": view, "bookmarklet": bookmarklet, "msg": request.query_params.get("msg", "")}
    resp = templates.TemplateResponse(request, "reads.html", ctx)
    if request.query_params.get("view") in VIEWS:
        resp.set_cookie("reads_view", view, max_age=365 * 86400, path="/reads", httponly=True, samesite="lax")
    return resp


def _form(request: Request, item: dict, errors=(), status_code: int = 200):
    con = _connect()
    try:
        known = list(tag_counts(listing(con)))
    finally:
        con.close()
    extra = [t for t in item["tags"] if t not in known]
    ctx = {"request": request, "item": item, "known": known + extra, "errors": list(errors)}
    return templates.TemplateResponse(request, "read_form.html", ctx, status_code=status_code)


def _form_values(form) -> tuple:
    tags, err = clean_tags(list(form.getlist("tag")) + re.split(r"[\s,、]+", form.get("new_tags") or ""))
    v = {"title": _one_line(form.get("title") or "", MAX_TITLE), "note": (form.get("note") or "").strip()[:MAX_NOTE],
         "tags": tags}
    return v, ([err] if err else [])


async def new_form(request: Request):
    q = request.query_params
    tag = q.get("tag", "")
    item = {"id": None, "url": (q.get("url") or "")[:MAX_URL], "title": _one_line(q.get("title") or "", MAX_TITLE),
            "note": "", "tags": [tag] if tag and TAG_RE.match(tag) else [], "image": "", "site": ""}
    return _form(request, item)


async def create(request: Request):
    form = await request.form()
    v, errors = _form_values(form)
    url, err = clean_url(form.get("url"))
    if err:
        errors.insert(0, err)
    if errors:
        item = {"id": None, "url": (form.get("url") or "")[:MAX_URL], "image": "", "site": "", **v}
        return _form(request, item, errors, 400)
    row, created, fetch_error = await _add_with_fetch(url, v["tags"], v["title"], v["note"], "yohn")
    if row is None:
        item = {"id": None, "url": url, "image": "", "site": "", **v}
        return _form(request, item, [fetch_error], 400)
    if not created:
        msg = f"登録済みのページです（#{row['id']}）。タグだけ足しました"
    elif fetch_error and not row["title"]:
        msg = f"追加しました（#{row['id']}）。タイトルは取れませんでした（{fetch_error}）"
    else:
        msg = f"追加しました（#{row['id']}）"
    return RedirectResponse("/reads?msg=" + quote(msg), status_code=303)


async def edit_form(request: Request):
    con = _connect()
    try:
        item = get(con, request.path_params["read_id"])
    finally:
        con.close()
    if not item:
        return PlainTextResponse("not found", status_code=404)
    return _form(request, item)


async def update(request: Request):
    read_id = request.path_params["read_id"]
    form = await request.form()
    v, errors = _form_values(form)
    con = _connect()
    try:
        item = get(con, read_id)
        if not item:
            return PlainTextResponse("not found", status_code=404)
        if not errors:
            con.execute("UPDATE reads SET title=?, note=?, tags=? WHERE id=?",
                        (v["title"], v["note"], _pack(v["tags"]), read_id))
            con.commit()
    finally:
        con.close()
    if errors:
        item.update(v)
        return _form(request, item, errors, 400)
    return RedirectResponse("/reads?msg=" + quote(f"保存しました（#{read_id}）"), status_code=303)


def _back(form) -> str:
    tag = form.get("back_tag") or ""
    return "/reads?tag=" + quote(tag) + "&msg=" if tag and TAG_RE.match(tag) else "/reads?msg="


async def delete(request: Request):
    read_id = request.path_params["read_id"]
    form = await request.form()
    con = _connect()
    try:
        item = get(con, read_id)
        if not item:
            return PlainTextResponse("not found", status_code=404)
        con.execute("DELETE FROM reads WHERE id=?", (read_id,))
        con.commit()
    finally:
        con.close()
    _remove_thumb(item["image"])
    return RedirectResponse(_back(form) + quote(f"削除しました（#{read_id}）"), status_code=303)


async def thumb(request: Request):
    name = request.path_params["name"]
    path = os.path.join(thumb_dir(), name)
    if not THUMB_RE.match(name) or not os.path.isfile(path):
        return PlainTextResponse("not found", status_code=404)
    return FileResponse(path, headers={"Cache-Control": "private, max-age=604800", "X-Content-Type-Options": "nosniff"})


# ---------------- API ----------------

def _bad(msg, status: int = 400):
    return JSONResponse({"error": msg}, status_code=status)


def _public(r: dict) -> dict:
    return {k: r[k] for k in ("id", "url", "title", "site", "note", "tags", "source", "created_at")}


async def api_list(request: Request):
    err = nbapi._auth_error(request)
    if err:
        return err
    tag = request.query_params.get("tag", "")
    if tag and not TAG_RE.match(tag):
        return _bad("invalid tag")
    con = _connect()
    try:
        rows = listing(con, tag)
    finally:
        con.close()
    return JSONResponse({"reads": [_public(r) for r in rows]})


async def api_create(request: Request):
    err = nbapi._auth_error(request)
    if err:
        return err
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        body = None
    if not isinstance(body, dict):
        return _bad("JSON の object を送ってください")
    url, e = clean_url(body.get("url"))
    if e:
        return _bad(e)
    tags, e = clean_tags(body.get("tags") or [])
    if e:
        return _bad(e)
    title, note, source = body.get("title") or "", body.get("note") or "", body.get("source") or "api"
    if not all(isinstance(x, str) for x in (title, note, source)) or not SOURCE_RE.match(source):
        return _bad("title・note・source は文字列で送ってください")
    row, created, fetch_error = await _add_with_fetch(url, tags, _one_line(title, MAX_TITLE), note.strip()[:MAX_NOTE],
                                                      source)
    if row is None:
        return _bad(fetch_error, 409)
    return JSONResponse({"created": created, "read": _public(row), "fetch_error": fetch_error})
