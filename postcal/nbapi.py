"""postcal の NotebookLM 中継 API（/api/nb/*）。

クラウドの routine（z01 など）は外向き通信が HTTPS だけで、SSH で Windows の Chrome に
届かない。そこで VPS のこのアプリが HTTPS で依頼を受け、scripts/notebooklm_browser_bridge.py を
代わりに実行して結果を返す（2026-12-04）。

- 認証: リクエストヘッダー X-NB-Token。値は環境変数 POSTCAL_NB_TOKEN か
  postcal/data/nb_relay_token（1 行）。未設定なら API ごと無効（503）。
  Caddy の Basic 認証はこのパスだけ外す（redirect/redirects.json の public_paths）。
- できる操作は list / create / list-sources / add-source / ask / deep-research だけ
  （削除と文章の追加は不可。トークンが漏れたときにソースを消されたり汚染されたりしないため）。
- Deep Research は数分かかるので「依頼 → 番号を返す → 後で結果を取りに来る」方式。
  ブリッジは Chrome との接続を共有して同時に使えるので（2026-12-05）、依頼は WORKERS 件まで
  同時に処理する。

  POST /api/nb/jobs        {"command": "...", "args": [...], "stdin": "..."} → {"job_id": "..."}
  GET  /api/nb/jobs/{id}   → {"status": "queued|running|done|error", "returncode", "stdout", "stderr"}
"""
import hmac
import os
import queue
import re
import subprocess
import sys
import threading
import time
import uuid

from starlette.requests import Request
from starlette.responses import JSONResponse

from . import db

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BRIDGE = os.environ.get("POSTCAL_NB_BRIDGE") or os.path.join(REPO_ROOT, "scripts", "notebooklm_browser_bridge.py")
TOKEN_PATH = os.path.join(db.DATA_DIR, "nb_relay_token")

NOTEBOOK_ID_RE = re.compile(r"^[A-Za-z0-9-]{8,64}$")
MAX_TEXT = 60_000        # 質問文・クエリの上限（字）
MAX_TITLE = 200
MAX_URL = 2000
SOURCE_URL_RE = re.compile(r"^https://[^\s\x00-\x1f]+$")   # 追加できるソースは https の URL だけ
MAX_QUEUE = 8            # 待ち行列の上限（実行中も含む。超えたら 429）
WORKERS = 3              # 同時に処理する依頼の数
JOB_TIMEOUT = 1800       # 秒。ブリッジ 1 回の上限（Deep Research の既定 900 秒＋順番待ち）
JOB_TTL = 7200           # 秒。終わった依頼の結果を残す時間
MAX_OUTPUT = 400_000     # 返す出力の上限（字）

_jobs = {}
_jobs_lock = threading.Lock()
_queue = queue.Queue()
_worker_started = False


def _token() -> str:
    tok = (os.environ.get("POSTCAL_NB_TOKEN") or "").strip()
    if tok:
        return tok
    try:
        with open(TOKEN_PATH, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def _auth_error(request: Request):
    """認証に通れば None、通らなければ返すべきレスポンス。"""
    expected = _token()
    if not expected:
        return JSONResponse({"error": "relay disabled (token not configured)"}, status_code=503)
    given = request.headers.get("x-nb-token", "")
    if not hmac.compare_digest(given.encode(), expected.encode()):
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    return None


def _build_argv(command: str, args: list, stdin: str):
    """依頼を検査してブリッジの引数にする。戻り値は (argv, stdin)。不正なら ValueError。"""
    if not all(isinstance(a, str) for a in args):
        raise ValueError("args must be strings")

    def nb_id(v):
        if not NOTEBOOK_ID_RE.match(v):
            raise ValueError("invalid notebook_id")
        return v

    if command == "list" and not args:
        return ["list"], ""
    if command == "create" and len(args) == 1:
        title = args[0].strip()
        if not title or len(title) > MAX_TITLE or title.startswith("-"):
            raise ValueError("invalid title")
        return ["create", title], ""
    if command == "list-sources" and len(args) in (1, 2):
        argv = ["list-sources", nb_id(args[0])]
        if len(args) == 2:
            if args[1] != "--ids":
                raise ValueError("invalid option")
            argv.append("--ids")
        return argv, ""
    if command == "add-source" and len(args) == 2:
        url = args[1]
        if len(url) > MAX_URL or not SOURCE_URL_RE.match(url):
            raise ValueError("invalid url (https only)")
        return ["add-source", nb_id(args[0]), url], ""
    if command == "ask" and len(args) == 1:
        # 質問文は必ず標準入力で渡す（引数に載せない）
        if not stdin.strip() or len(stdin) > MAX_TEXT:
            raise ValueError("invalid question")
        return ["ask", nb_id(args[0]), "-"], stdin
    if command == "deep-research" and len(args) == 2:
        query = args[1]
        if not query.strip() or len(query) > MAX_TEXT or query.startswith("-"):
            raise ValueError("invalid query")
        return ["deep-research", nb_id(args[0]), query], ""
    raise ValueError("unsupported command or arguments")


def _run(job: dict):
    job["status"] = "running"
    job["started"] = time.time()
    try:
        r = subprocess.run([sys.executable, BRIDGE] + job["argv"], input=job["stdin"],
                           capture_output=True, text=True, timeout=JOB_TIMEOUT, cwd=REPO_ROOT)
        job["returncode"] = r.returncode
        job["stdout"] = (r.stdout or "")[-MAX_OUTPUT:]
        job["stderr"] = (r.stderr or "")[-20_000:]
        job["status"] = "done" if r.returncode == 0 else "error"
    except subprocess.TimeoutExpired:
        job.update(status="error", returncode=124, stderr=f"timeout ({JOB_TIMEOUT}s)")
    except OSError as e:
        job.update(status="error", returncode=127, stderr=str(e)[:500])
    job["finished"] = time.time()
    job["stdin"] = ""   # 結果を残す間、質問文は持たない


def _worker():
    while True:
        job = _queue.get()
        try:
            _run(job)
        finally:
            _queue.task_done()


def _ensure_worker():
    global _worker_started
    if not _worker_started:
        for i in range(WORKERS):
            threading.Thread(target=_worker, daemon=True, name=f"nb-relay-{i}").start()
        _worker_started = True


def _sweep():
    now = time.time()
    for jid in [j for j, v in _jobs.items() if v.get("finished") and now - v["finished"] > JOB_TTL]:
        del _jobs[jid]


async def create_job(request: Request):
    err = _auth_error(request)
    if err:
        return err
    try:
        body = await request.json()
        command = body.get("command", "")
        args = body.get("args") or []
        stdin = body.get("stdin") or ""
        if not isinstance(command, str) or not isinstance(args, list) or not isinstance(stdin, str):
            raise ValueError("bad request body")
        argv, stdin = _build_argv(command, args, stdin)
    except ValueError as e:   # JSON の解析失敗（JSONDecodeError）も含む
        return JSONResponse({"error": str(e)[:200]}, status_code=400)
    except Exception:
        return JSONResponse({"error": "bad request body"}, status_code=400)
    with _jobs_lock:
        _sweep()
        if sum(1 for v in _jobs.values() if v["status"] in ("queued", "running")) >= MAX_QUEUE:
            return JSONResponse({"error": "too many jobs"}, status_code=429)
        job_id = uuid.uuid4().hex
        job = {"status": "queued", "argv": argv, "stdin": stdin, "created": time.time(),
               "returncode": None, "stdout": "", "stderr": ""}
        _jobs[job_id] = job
        _ensure_worker()
    _queue.put(job)
    return JSONResponse({"job_id": job_id, "status": "queued"}, status_code=202)


async def get_job(request: Request):
    err = _auth_error(request)
    if err:
        return err
    with _jobs_lock:
        job = _jobs.get(request.path_params["job_id"])
        if not job:
            return JSONResponse({"error": "not found"}, status_code=404)
        return JSONResponse({k: job[k] for k in ("status", "returncode", "stdout", "stderr")})
