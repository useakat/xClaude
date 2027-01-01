"""postcal の「参考投稿」（参考になる投稿のストック）。予約・タスク・あとで読むとは独立した機能。

あとで見返す、エージェントに渡して分析してもらう、の 2 つが目的なので、URL だけでなく本文そのものを持つ
（元の投稿が消えても残る。エージェントは X を読みに行かずに済む）。

画面（Caddy の Basic 認証の内側）:
  GET  /refs                     一覧（?tag= で絞り込み、?q= で本文・投稿者・メモを検索）
  GET  /refs/new                 追加（?url= で初期値。ブックマークレットは本文と投稿者を URL の # 以降で渡す）
  POST /refs                     追加（X の URL で本文が空なら、本文と投稿者を取りに行く）
  GET  /refs/{id}                編集
  POST /refs/{id}                更新（投稿者・本文・参考になる点・タグ）
  POST /refs/{id}/delete         削除

API（X-NB-Token 認証。トークンは NotebookLM 中継と共用）:
  GET  /api/nb/refs?tag=&q=&format=md   一覧（format=md で、エージェントに渡す Markdown を返す）
  POST /api/nb/refs              追加 {url?, text?, author?, note?, tags?, source?}（url か text のどちらかは必須）。
                                 同じ URL があれば、タグを足し、空の欄だけ埋める
  ※ API からは削除できない（削除は画面だけ）

X の本文の取得（fetch_x）: 認証も費用もいらない公開の埋め込み用 API（publish.twitter.com/oembed）を使う。
長文の投稿は途中までしか返らないことがあるので、取れた本文は画面で直せるようにしてある。
通信は reads.py の安全策（外向けの IP だけ・大きさと時間の上限）をそのまま通す。
"""
import html
import json
import re
from datetime import datetime
from urllib.parse import quote, urlsplit

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, RedirectResponse

from . import db, nbapi, reads

templates = reads.templates

DEFAULT_TAGS = ("フック", "構成", "締め", "題材")
MAX_ITEMS = 5000
MAX_TEXT = 30000          # X の長文の上限（25,000 字）が入る大きさ
MAX_AUTHOR = 100
MAX_NOTE = 2000
MAX_QUERY = 100
OEMBED = "https://publish.twitter.com/oembed?omit_script=1&dnt=1&lang=ja&url="
X_STATUS_RE = re.compile(r"^https?://(?:www\.|mobile\.)?(?:twitter|x)\.com/([A-Za-z0-9_]{1,15})/status(?:es)?/(\d{5,25})")

SCHEMA = """
CREATE TABLE IF NOT EXISTS refs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  url TEXT UNIQUE,
  author TEXT NOT NULL DEFAULT '',
  text TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT '',
  tags TEXT NOT NULL DEFAULT '',
  source TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);
"""


def _connect():
    con = db.connect()
    con.executescript(SCHEMA)
    return con


def _now() -> str:
    return datetime.now(db.JST).strftime("%Y-%m-%d %H:%M:%S")


# ---------------- X の本文の取得 ----------------

def normalize_url(url: str) -> str:
    """X の投稿は https://x.com/<user>/status/<id> にそろえる（twitter.com や ?s=20 の違いで二重に入らないように）"""
    m = X_STATUS_RE.match(url)
    return f"https://x.com/{m.group(1)}/status/{m.group(2)}" if m else url


def is_x(url: str) -> bool:
    return bool(X_STATUS_RE.match(url or ""))


def parse_oembed(data: dict) -> dict:
    """埋め込み用 API の応答から 本文・投稿者 を取り出す"""
    body = ""
    m = re.search(r"<p[^>]*>(.*?)</p>", str(data.get("html") or ""), re.S)
    if m:
        body = re.sub(r"<br\s*/?>", "\n", m.group(1))
        body = html.unescape(re.sub(r"<[^>]+>", "", body)).strip()
    name = reads._one_line(str(data.get("author_name") or ""), 60)
    handle = (urlsplit(str(data.get("author_url") or "")).path or "").strip("/")
    author = f"{name} (@{handle})" if name and handle else name or (f"@{handle}" if handle else "")
    return {"text": body[:MAX_TEXT], "author": author[:MAX_AUTHOR]}


def fetch_x(url: str) -> dict:
    """X の投稿の本文と投稿者を取る。失敗しても例外は出さず、error に理由を入れて返す"""
    out = {"text": "", "author": "", "error": ""}
    try:
        raw, _, _ = reads._get(OEMBED + quote(url, safe=""), 256 * 1024, "application/json")
        out.update(parse_oembed(json.loads(raw.decode("utf-8", "replace"))))
        if not out["text"]:
            out["error"] = "本文が空でした"
    except Exception as e:  # noqa: BLE001
        out["error"] = reads._one_line(str(e), 120) or e.__class__.__name__
    return out


# ---------------- データ ----------------

def clean_url(value) -> tuple:
    """(URL か None, エラー)。空なら None（本文だけの保存）"""
    url = str(value or "").strip()
    if not url:
        return None, ""
    url, err = reads.clean_url(url)
    return (None, err) if err else (normalize_url(url), "")


def _text(value, limit: int) -> str:
    return str(value or "").replace("\r\n", "\n").replace("\r", "\n").strip()[:limit]


def to_markdown(r: dict) -> str:
    """エージェントに渡す 1 件分の Markdown"""
    lines = [f"## 参考投稿 #{r['id']}" + (f" {r['author']}" if r["author"] else "")]
    if r["url"]:
        lines.append(f"- URL: {r['url']}")
    if r["tags"]:
        lines.append("- タグ: " + ", ".join(r["tags"]))
    lines.append(f"- 保存日: {r['created_at'][:10]}")
    if r["note"]:
        lines.append("- 参考になる点: " + re.sub(r"\s*\n\s*", " / ", r["note"]))
    lines.append("")
    lines += ["> " + ln if ln else ">" for ln in (r["text"] or "（本文なし）").split("\n")]
    return "\n".join(lines)


def _row(r):
    if r is None:
        return None
    d = dict(r)
    d["url"] = d["url"] or ""
    d["tags"] = [t for t in d["tags"].split(",") if t]
    d["host"] = (urlsplit(d["url"]).hostname or "").removeprefix("www.")
    d["md"] = to_markdown(d)
    return d


def get(con, ref_id: int):
    return _row(con.execute("SELECT * FROM refs WHERE id=?", (ref_id,)).fetchone())


def listing(con, tag: str = "", q: str = ""):
    return listing_filter([_row(r) for r in con.execute("SELECT * FROM refs ORDER BY id DESC")], tag, q)


def listing_filter(rows, tag: str, q: str):
    needle = q.lower()
    return [r for r in rows if (not tag or tag in r["tags"])
            and (not q or needle in (r["text"] + "\n" + r["author"] + "\n" + r["note"]).lower())]


def tag_counts(rows) -> dict:
    counts = {t: 0 for t in DEFAULT_TAGS}
    for r in rows:
        for t in r["tags"]:
            counts[t] = counts.get(t, 0) + 1
    return counts


def add(con, url, tags, text: str = "", author: str = "", note: str = "", source: str = ""):
    """(行, 新規か)。同じ URL があれば、タグを足し、空の欄だけ埋める"""
    cur = con.execute("SELECT * FROM refs WHERE url=?", (url,)).fetchone() if url else None
    if cur:
        old = _row(cur)
        merged = old["tags"] + [t for t in tags if t not in old["tags"]]
        con.execute("UPDATE refs SET tags=?, text=?, author=?, note=? WHERE id=?",
                    (reads._pack(merged[:reads.MAX_TAGS]), old["text"] or text, old["author"] or author,
                     old["note"] or note, old["id"]))
        con.commit()
        return get(con, old["id"]), False
    c = con.execute("INSERT INTO refs (url, author, text, note, tags, source, created_at) VALUES (?,?,?,?,?,?,?)",
                    (url, author, text, note, reads._pack(tags), source, _now()))
    con.commit()
    return get(con, c.lastrowid), True


async def _add_with_fetch(url, tags, text: str, author: str, note: str, source: str):
    """(行, 新規か, 取得のエラー文)。上限を超えていれば (None, False, 文)"""
    con = _connect()
    try:
        old = get_by_url(con, url)
        if not old and con.execute("SELECT COUNT(*) FROM refs").fetchone()[0] >= MAX_ITEMS:
            return None, False, f"参考投稿が上限（{MAX_ITEMS} 件）に達しています"
    finally:
        con.close()
    error = ""
    if url and is_x(url) and not text and not (old and old["text"]):
        got = await run_in_threadpool(fetch_x, url)
        text, author, error = got["text"], author or got["author"], got["error"]
    con = _connect()
    try:
        row, created = add(con, url, tags, text, author, note, source)
    finally:
        con.close()
    return row, created, error


def get_by_url(con, url):
    return _row(con.execute("SELECT * FROM refs WHERE url=?", (url,)).fetchone()) if url else None


# ---------------- 画面 ----------------

def _filters(request: Request) -> tuple:
    tag = request.query_params.get("tag", "")
    if tag and not reads.TAG_RE.match(tag):
        tag = ""
    return tag, reads._one_line(request.query_params.get("q", ""), MAX_QUERY)


def _list_url(tag: str = "", q: str = "") -> str:
    parts = [f"{k}={quote(v)}" for k, v in (("tag", tag), ("q", q)) if v]
    return "/refs" + ("?" + "&".join(parts) if parts else "")


async def index(request: Request):
    tag, q = _filters(request)
    con = _connect()
    try:
        everything = listing(con)
    finally:
        con.close()
    rows = listing_filter(everything, tag, q)
    host = request.headers.get("host", "")
    base = ("http://" if host.startswith(("127.", "localhost")) else "https://") + host
    ctx = {"request": request, "rows": rows, "total": len(everything), "tags": tag_counts(everything), "tag": tag,
           "q": q, "bookmarklet": bookmarklet(base), "msg": request.query_params.get("msg", "")}
    return templates.TemplateResponse(request, "refs.html", ctx)


def bookmarklet(base: str) -> str:
    """開いている投稿の URL・本文・投稿者を持って追加画面を開く。本文は長いので # 以降で渡す（サーバーには送られない）。
    文字を選択していればそれを本文にする（X 以外のページでも使える）"""
    return ("javascript:(function(){var d=document,s=String(getSelection()).trim(),t='',u='',"
            "i=(location.pathname.match(/status\\/(\\d+)/)||[])[1],"
            "l=d.querySelectorAll('article[data-testid=\"tweet\"]'),a=l[0],k,e;"
            "for(k=0;i&&k<l.length;k++)if(l[k].querySelector('a[href*=\"/status/'+i+'\"]')){a=l[k];break}"
            "if(a){e=a.querySelector('[data-testid=\"tweetText\"]');if(e)t=e.innerText;"
            "e=a.querySelector('[data-testid=\"User-Name\"]');"
            "if(e)u=e.innerText.replace(/\\s+/g,' ').replace(/ ?·.*$/,'').replace(/ (@\\w+)$/,' ($1)')}"
            "location.href='" + base + "/refs/new?url='+encodeURIComponent(location.href)"
            "+'#'+encodeURIComponent(JSON.stringify({text:s||t,author:u}))})()")


def _form(request: Request, item: dict, errors=(), status_code: int = 200):
    con = _connect()
    try:
        known = list(tag_counts(listing(con)))
    finally:
        con.close()
    extra = [t for t in item["tags"] if t not in known]
    ctx = {"request": request, "item": item, "known": known + extra, "errors": list(errors), "max_text": MAX_TEXT}
    return templates.TemplateResponse(request, "ref_form.html", ctx, status_code=status_code)


def _form_values(form) -> tuple:
    tags, err = reads.clean_tags(list(form.getlist("tag")) + re.split(r"[\s,、]+", form.get("new_tags") or ""))
    v = {"author": reads._one_line(form.get("author") or "", MAX_AUTHOR), "text": _text(form.get("text"), MAX_TEXT),
         "note": _text(form.get("note"), MAX_NOTE), "tags": tags}
    return v, ([err] if err else [])


async def new_form(request: Request):
    q = request.query_params
    tag = q.get("tag", "")
    item = {"id": None, "url": (q.get("url") or "")[:reads.MAX_URL], "author": "", "text": "", "note": "",
            "tags": [tag] if tag and reads.TAG_RE.match(tag) else []}
    return _form(request, item)


async def create(request: Request):
    form = await request.form()
    v, errors = _form_values(form)
    url, err = clean_url(form.get("url"))
    if err:
        errors.insert(0, err)
    elif not url and not v["text"]:
        errors.insert(0, "URL か本文のどちらかを入れてください")
    if errors:
        return _form(request, {"id": None, "url": (form.get("url") or "")[:reads.MAX_URL], **v}, errors, 400)
    row, created, fetch_error = await _add_with_fetch(url, v["tags"], v["text"], v["author"], v["note"], "yohn")
    if row is None:
        return _form(request, {"id": None, "url": url or "", **v}, [fetch_error], 400)
    if not row["text"]:           # 本文が無いと見返せないので、そのまま編集画面へ
        why = f"（{fetch_error}）" if fetch_error else ""
        return RedirectResponse(f"/refs/{row['id']}?msg=" + quote(f"本文を取れませんでした{why}。本文を貼ってください"),
                                status_code=303)
    msg = f"追加しました（#{row['id']}）" if created else f"登録済みの投稿です（#{row['id']}）。タグを足しました"
    if created and is_x(url or "") and not v["text"]:
        msg += "。長文は途中で切れていることがあります"
    return RedirectResponse("/refs?msg=" + quote(msg), status_code=303)


async def edit_form(request: Request):
    con = _connect()
    try:
        item = get(con, request.path_params["ref_id"])
    finally:
        con.close()
    if not item:
        return PlainTextResponse("not found", status_code=404)
    msg = request.query_params.get("msg", "")
    return _form(request, item, [msg] if msg else ())


async def update(request: Request):
    ref_id = request.path_params["ref_id"]
    form = await request.form()
    v, errors = _form_values(form)
    con = _connect()
    try:
        item = get(con, ref_id)
        if not item:
            return PlainTextResponse("not found", status_code=404)
        if not errors and not item["url"] and not v["text"]:
            errors.append("本文を入れてください")
        if not errors:
            con.execute("UPDATE refs SET author=?, text=?, note=?, tags=? WHERE id=?",
                        (v["author"], v["text"], v["note"], reads._pack(v["tags"]), ref_id))
            con.commit()
    finally:
        con.close()
    if errors:
        item.update(v)
        return _form(request, item, errors, 400)
    return RedirectResponse("/refs?msg=" + quote(f"保存しました（#{ref_id}）"), status_code=303)


async def delete(request: Request):
    ref_id = request.path_params["ref_id"]
    form = await request.form()
    con = _connect()
    try:
        if not get(con, ref_id):
            return PlainTextResponse("not found", status_code=404)
        con.execute("DELETE FROM refs WHERE id=?", (ref_id,))
        con.commit()
    finally:
        con.close()
    tag = form.get("back_tag") or ""
    back = _list_url(tag if reads.TAG_RE.match(tag) else "")
    return RedirectResponse(back + ("&" if "?" in back else "?") + "msg=" + quote(f"削除しました（#{ref_id}）"),
                            status_code=303)


# ---------------- API ----------------

def _bad(msg, status: int = 400):
    return JSONResponse({"error": msg}, status_code=status)


def _public(r: dict) -> dict:
    return {k: r[k] for k in ("id", "url", "author", "text", "note", "tags", "source", "created_at")}


async def api_list(request: Request):
    err = nbapi._auth_error(request)
    if err:
        return err
    q = request.query_params
    tag = q.get("tag", "")
    if tag and not reads.TAG_RE.match(tag):
        return _bad("invalid tag")
    con = _connect()
    try:
        rows = listing(con, tag, reads._one_line(q.get("q", ""), MAX_QUERY))
    finally:
        con.close()
    if q.get("format") == "md":
        return PlainTextResponse("\n\n".join(r["md"] for r in rows) + "\n", media_type="text/markdown; charset=utf-8")
    return JSONResponse({"refs": [_public(r) for r in rows]})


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
    tags, e = reads.clean_tags(body.get("tags") or [])
    if e:
        return _bad(e)
    text, author, note = body.get("text") or "", body.get("author") or "", body.get("note") or ""
    source = body.get("source") or "api"
    if not all(isinstance(x, str) for x in (text, author, note, source)) or not reads.SOURCE_RE.match(source):
        return _bad("text・author・note・source は文字列で送ってください")
    if not url and not text.strip():
        return _bad("url か text のどちらかは必須です")
    row, created, fetch_error = await _add_with_fetch(url, tags, _text(text, MAX_TEXT),
                                                      reads._one_line(author, MAX_AUTHOR), _text(note, MAX_NOTE), source)
    if row is None:
        return _bad(fetch_error, 409)
    return JSONResponse({"created": created, "ref": _public(row), "fetch_error": fetch_error})
