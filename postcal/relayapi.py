"""postcal の中継 API（Google ドキュメント・note 下書き・Drive フォルダ）。/api/nb/doc・/api/nb/note-draft・/api/nb/drive-folder。

クラウドのセッション（/writer-note-light の routine）には gws の認証も note のログイン情報も無い。
VPS のこのアプリが依頼を受け、scripts/drive_doc.sh と scripts/send_note_draft.py を代わりに実行する
（2026-12-10）。パスを /api/nb/ の下に置くのは、Caddy の Basic 認証を外す設定（redirects.json の
public_paths）をそのまま使うため。認証は NotebookLM 中継と同じ X-NB-Token。

  POST /api/nb/doc         {"action": "create", "title": "..."}   → {"id", "url"}
                           {"action": "export", "id": "..."}      → {"markdown"}
  POST /api/nb/note-draft  {"title", "markdown", "note_id"?, "eyecatch_b64"?} → send_note_draft.py の結果 JSON
  POST /api/nb/drive-folder {"parent_id", "folder", "files": [{"path", "b64"}]}
                           → {"uploaded": 件数, "project", "folder", "files": {"相対パス": "file_id"}}
                           記事フォルダを scripts/drive_put_folder.sh で Drive にアップロードする（2026-12-12）。
                           files（上げたファイルの ID）は、W001 の予約ファイルの drive_images に使う（2026-12-31）

トークンが漏れたときの被害を小さくするための制限:
- 取得（export）できるのは、この中継で作ったドキュメントだけ（data/relay_docs.json に ID を控える）。
  Drive のほかのファイルは読めない。ドキュメントへの書き込み・削除はできない。
- note は下書きの作成・上書きだけ（公開はできない）。上書きできるのは、この中継で作った下書きだけ。
- Drive フォルダは書き込み専用（読み出しはできない）。書き込める先は DRIVE_PARENTS の親フォルダ（W009・W001）の配下だけ。
  フォルダ名（親フォルダごとの形式）・パス・拡張子・大きさを下の定数で制限する。返すのは、いま上げたファイルの ID だけ。
"""
import base64
import json
import os
import re
import subprocess
import sys
import tempfile
import threading

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse

from . import db, nbapi

REPO_ROOT = nbapi.REPO_ROOT
DRIVE_DOC = os.path.join(REPO_ROOT, "scripts", "drive_doc.sh")
NOTE_DRAFT = os.path.join(REPO_ROOT, "scripts", "send_note_draft.py")
REGISTRY_PATH = os.path.join(db.DATA_DIR, "relay_docs.json")   # {"docs": [id...], "notes": [id...]}

DOC_ID_RE = re.compile(r"^[A-Za-z0-9_-]{20,80}$")
NOTE_ID_RE = re.compile(r"^[A-Za-z0-9]{1,40}$")
MAX_TITLE = 200
MAX_MARKDOWN = 200_000          # 字
MAX_EYECATCH = 8 * 1024 * 1024  # バイト（復号後）
MAX_REGISTRY = 500              # 控える ID の上限（古いものから落とす）
LOCAL_IMAGE_RE = re.compile(r"^!\[[^\]]*\]\((?!https?://)[^)]+\)\s*$", re.M)

# Drive フォルダ中継：書き込める親フォルダ（Drive の xClaude/projects/w009・w001）と、その下の記事フォルダ名の形式。
# ほかの親は拒否する。W001 の投稿フォルダ名は「YYYYMMDD_日本語の題」（2026-12-31 追加）。
# 引用符・バックスラッシュ・制御文字は、drive_put_folder.sh が Drive の検索条件に名前を埋め込むため許さない
DRIVE_PARENTS = {
    "1vrm_HJ_PflZit1QKrNvbJGGYjNAeMzwh": ("w009", re.compile(r"^\d{4}-\d{2}-\d{2}_[A-Za-z0-9][A-Za-z0-9-]{0,14}$")),
    "1ZXvs-h0GngSsCOwX6fbB0rBsqO-jUaOW": ("w001", re.compile(r"^\d{8}_[^/\\'\"\x00-\x1f\x7f]{1,40}$")),
}
DRIVE_PUT_FOLDER = os.path.join(REPO_ROOT, "scripts", "drive_put_folder.sh")
FILE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{20,80}$")
PATH_PART_RE = re.compile(r"^[A-Za-z0-9._\-]+$")
DRIVE_EXTS = {".md", ".png", ".jpg", ".jpeg", ".txt", ".json"}
MAX_FILES = 200
MAX_FILE_BYTES = 8 * 1024 * 1024
MAX_TOTAL_BYTES = 24 * 1024 * 1024
MAX_DEPTH = 4                   # 記事フォルダの下のサブフォルダの深さ

_lock = threading.Lock()
_drive_lock = threading.Lock()  # アップロードは同時に1つだけ（Drive への同時書き込みを避ける）


def _registry() -> dict:
    try:
        with open(REGISTRY_PATH, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    return {"docs": list(d.get("docs") or []), "notes": list(d.get("notes") or [])}


def _remember(kind: str, value: str):
    with _lock:
        d = _registry()
        if value not in d[kind]:
            d[kind] = (d[kind] + [value])[-MAX_REGISTRY:]
            tmp = REGISTRY_PATH + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(d, f)
            os.replace(tmp, REGISTRY_PATH)


def _env() -> dict:
    env = dict(os.environ)
    env.setdefault("HOME", "/root")            # systemd 配下では HOME が無いことがある（gws の認証が読めない）
    env.pop("NOTEBOOKLM_RELAY_URL", None)      # VPS 側は必ず直接実行する（中継への再帰を防ぐ）
    return env


def _doc(body: dict):
    action = body.get("action")
    if action == "create":
        title = (body.get("title") or "").strip()
        if not title or len(title) > MAX_TITLE or title.startswith("-") or "\n" in title:
            return {"error": "invalid title"}, 400
        r = subprocess.run(["bash", DRIVE_DOC, "create", title], capture_output=True, text=True,
                           timeout=90, cwd=REPO_ROOT, env=_env())
        parts = (r.stdout or "").strip().split("\t")
        if r.returncode != 0 or len(parts) != 2 or not DOC_ID_RE.match(parts[0]):
            return {"error": "create failed", "detail": (r.stderr or "")[-300:]}, 502
        _remember("docs", parts[0])
        return {"id": parts[0], "url": parts[1]}, 200
    if action == "export":
        doc_id = body.get("id") or ""
        if not isinstance(doc_id, str) or not DOC_ID_RE.match(doc_id):
            return {"error": "invalid id"}, 400
        if doc_id not in _registry()["docs"]:
            return {"error": "this document was not created via the relay"}, 403
        with tempfile.TemporaryDirectory() as td:
            out = os.path.join(td, "doc.md")
            r = subprocess.run(["bash", DRIVE_DOC, "export", doc_id, out], capture_output=True, text=True,
                               timeout=90, cwd=REPO_ROOT, env=_env())
            if r.returncode != 0 or not os.path.exists(out):
                return {"error": "export failed", "detail": (r.stderr or "")[-300:]}, 502
            with open(out, encoding="utf-8") as f:
                return {"markdown": f.read()[:MAX_MARKDOWN * 2]}, 200
    return {"error": "unsupported action"}, 400


def _note_draft(body: dict):
    title = (body.get("title") or "").strip()
    markdown = body.get("markdown") or ""
    note_id = body.get("note_id") or ""
    eyecatch_b64 = body.get("eyecatch_b64") or ""
    if not title or len(title) > MAX_TITLE or title.startswith("-") or "\n" in title:
        return {"error": "invalid title"}, 400
    if not isinstance(markdown, str) or not markdown.strip() or len(markdown) > MAX_MARKDOWN:
        return {"error": "invalid markdown"}, 400
    if LOCAL_IMAGE_RE.search(markdown):
        return {"error": "local images in the body are not supported by the relay"}, 400
    if note_id:
        if not isinstance(note_id, str) or not NOTE_ID_RE.match(note_id):
            return {"error": "invalid note_id"}, 400
        if note_id not in _registry()["notes"]:
            return {"error": "this note draft was not created via the relay"}, 403
    with tempfile.TemporaryDirectory() as td:
        argv = [sys.executable, NOTE_DRAFT, title, "--base-dir", td]
        if eyecatch_b64:
            try:
                raw = base64.b64decode(eyecatch_b64, validate=True)
            except (ValueError, TypeError):
                return {"error": "invalid eyecatch"}, 400
            if len(raw) > MAX_EYECATCH:
                return {"error": "eyecatch too large"}, 400
            if raw[:8] == b"\x89PNG\r\n\x1a\n":
                name = "thumbnail.png"
            elif raw[:3] == b"\xff\xd8\xff":
                name = "thumbnail.jpg"
            else:
                return {"error": "eyecatch must be png or jpeg"}, 400
            with open(os.path.join(td, name), "wb") as f:
                f.write(raw)
            argv += ["--eyecatch", name]
        if note_id:
            argv += ["--note-id", note_id]
        r = subprocess.run(argv, input=markdown, capture_output=True, text=True, timeout=180,
                           cwd=REPO_ROOT, env=_env())
    try:   # 標準出力は結果の JSON（画像の失敗時は終了コード 2 でも JSON が出る）
        result = json.loads(r.stdout[r.stdout.index("{"):r.stdout.rindex("}") + 1])
    except ValueError:
        return {"error": "note draft failed", "detail": (r.stderr or "")[-300:]}, 502
    m = re.search(r"/notes/([A-Za-z0-9]+)/edit", str(result.get("edit_url") or ""))
    if m:
        _remember("notes", m.group(1))
    return {"returncode": r.returncode, "result": result}, 200


def _drive_folder(body: dict):
    parent = body.get("parent_id") or ""
    folder = body.get("folder") or ""
    files = body.get("files")
    if parent not in DRIVE_PARENTS:
        return {"error": "parent folder not allowed"}, 403
    project, folder_re = DRIVE_PARENTS[parent]
    if not isinstance(folder, str) or not folder_re.match(folder):
        return {"error": "invalid folder name"}, 400
    if not isinstance(files, list) or not files or len(files) > MAX_FILES:
        return {"error": "invalid files"}, 400
    decoded, total = [], 0
    for f in files:
        if not isinstance(f, dict) or not isinstance(f.get("path"), str) or not isinstance(f.get("b64"), str):
            return {"error": "invalid file entry"}, 400
        parts = f["path"].split("/")
        if len(parts) > MAX_DEPTH + 1 or any(not PATH_PART_RE.match(x) or x in (".", "..") or x.startswith(".")
                                              for x in parts):
            return {"error": "invalid path", "detail": f["path"][:100]}, 400
        if os.path.splitext(parts[-1])[1].lower() not in DRIVE_EXTS:
            return {"error": "extension not allowed", "detail": parts[-1][:100]}, 400
        try:
            raw = base64.b64decode(f["b64"], validate=True)
        except (ValueError, TypeError):
            return {"error": "invalid base64", "detail": f["path"][:100]}, 400
        total += len(raw)
        if len(raw) > MAX_FILE_BYTES or total > MAX_TOTAL_BYTES:
            return {"error": "too large"}, 400
        decoded.append((parts, raw))
    with _drive_lock, tempfile.TemporaryDirectory() as td:
        root = os.path.join(td, folder)
        for parts, raw in decoded:
            dest = os.path.join(root, *parts)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "wb") as fh:
                fh.write(raw)
        r = subprocess.run(["bash", DRIVE_PUT_FOLDER, root, parent], capture_output=True, text=True,
                           timeout=540, cwd=REPO_ROOT, env=_env())
    if r.returncode != 0:
        return {"error": "upload failed", "detail": (r.stderr or "")[-300:]}, 502
    sent = {"/".join(parts) for parts, _ in decoded}
    ids = {}
    for line in (r.stdout or "").splitlines():   # 「相対パス<TAB>file_id」（drive_put_folder.sh の標準出力）
        path, _, fid = line.partition("\t")
        if path in sent and FILE_ID_RE.match(fid):
            ids[path] = fid
    return {"uploaded": len(decoded), "project": project, "folder": folder, "files": ids}, 200


async def _handle(request: Request, fn):
    err = nbapi._auth_error(request)
    if err:
        return err
    try:
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError
    except Exception:
        return JSONResponse({"error": "bad request body"}, status_code=400)
    try:
        payload, status = await run_in_threadpool(fn, body)
    except subprocess.TimeoutExpired:
        payload, status = {"error": "timeout"}, 504
    return JSONResponse(payload, status_code=status)


async def doc(request: Request):
    return await _handle(request, _doc)


async def note_draft(request: Request):
    return await _handle(request, _note_draft)


async def drive_folder(request: Request):
    return await _handle(request, _drive_folder)
