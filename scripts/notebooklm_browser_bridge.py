#!/usr/bin/env python3
"""
NotebookLM ブラウザ経由ブリッジ（この環境側）

背景:
  NotebookLM が Gemini の notebook.google.com へ移行し、実物 Chrome でログインしても
  __Secure-1PSIDTS などのローテーション cookie が storage_state に書き出されなくなった。
  そのため「cookie をファイルに書き出して httpx で再生する」従来方式は signin に飛ばされる。

方式:
  Windows server (SSH 越し) のログイン済み Chrome を常駐させ、ページ内 fetch で
  batchexecute を叩く。cookie はブラウザが自動付与するので上記問題を回避できる。
  RPC のエンコード/デコード・結果の解析は vendor/notebooklm の実装をそのまま再利用する。

使い方:
  python3 scripts/notebooklm_browser_bridge.py list
  python3 scripts/notebooklm_browser_bridge.py create "ノート名"
  python3 scripts/notebooklm_browser_bridge.py deep-research <notebook_id> "クエリ"
  python3 scripts/notebooklm_browser_bridge.py list-sources <notebook_id> [--ids]
  python3 scripts/notebooklm_browser_bridge.py delete-source <notebook_id> <source_id>
  python3 scripts/notebooklm_browser_bridge.py export-sources <notebook_id> <出力ファイル.jsonl> [--skip <IDファイル>]

ソースの品質について:
  deep-research は既定で「Deep Research が生成した報告書」をソースに含めない。
  取り込むと AI の要約がその notebook の一次資料になり、check-fact-lim が
  AI の出力を AI で検証する循環に陥る（2026-08-14 に SOHO のノートで発覚）。
  過去に混入したものは list-sources --ids で ID を調べ delete-source で除去する。

同時実行（2026-12-05）:
  Windows 側は単一の Chrome プロファイルしか開けない。以前は 1 コマンドごとに Chrome を
  起動・終了し、ロックで 1 件ずつ順に処理していた（先客がいれば待つ）。
  いまは VPS 上の「常駐プロセス」が Chrome との接続を 1 本だけ保ち、各コマンドは
  Unix ソケット経由でその接続を共有する。複数のセッションが同時に使える
  （NotebookLM 自体は同時の依頼を受け付ける。Deep Research 2 本の同時実行を確認済み）。
  - 常駐プロセスは最初のコマンドが自動で起動し、誰も使わなくなって数分たつと自分で終了する
  - ロックは常駐プロセスが動いている間ずっと持つ（起動したコマンドから引き継ぐ）。
    常駐プロセスを使うコマンド同士はロックなしで同時に動く。旧方式のブリッジ
    （他プロジェクトのコピーや NBLM_BRIDGE_DIRECT=1）は、常駐プロセスが終わるまで待つ
  - Chrome だけが落ちたときは、常駐プロセスが気づいて終了し、次のコマンドが起動し直す
  - 起動時に前回の Chrome が残っていたら、検知して掃除し 1 回だけ再試行する
  - 環境変数 NBLM_BRIDGE_DIRECT=1 で、従来の「1 コマンド 1 接続・直列」に戻せる
  - 常駐プロセスのログ: /tmp/notebooklm_bridge_daemon.log
"""
import argparse
import asyncio
import fcntl
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

# クラウドの routine は外向き通信が HTTPS だけで、SSH で Windows に届かない。
# SSH の接続先が無く中継先（VPS の postcal /api/nb/*）がある環境では、中継クライアントへ切り替える。
# 依存（dotenv・vendor/notebooklm）を読む前に分岐する（クラウドには入っていないため）。
if (__name__ == "__main__" and not os.environ.get("NOTEBOOKLM_SSH_HOST")
        and os.environ.get("NOTEBOOKLM_RELAY_URL")):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from nb_relay_client import main as _relay_main
    sys.exit(_relay_main())

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "vendor"))

from notebooklm.auth import AuthTokens  # noqa: E402
from notebooklm.rpc.encoder import encode_rpc_request, build_request_body  # noqa: E402
from notebooklm.rpc.decoder import decode_response  # noqa: E402
from notebooklm._research import ResearchAPI  # noqa: E402
from notebooklm._notebooks import NotebooksAPI  # noqa: E402
from notebooklm._sources import SourcesAPI  # noqa: E402
from notebooklm._chat import ChatAPI  # noqa: E402

# 旧ドメイン宛の URL は、ブラウザのページ（新ドメイン）から見ると別オリジンになり
# CORS で弾かれる。ブリッジ側で新ドメインへ書き換える。
OLD_ORIGIN = "https://notebooklm.google.com"

# 接続先（user@host）は公開リポジトリに載せないため .env / 環境変数で渡す
load_dotenv(ROOT / ".env")
SSH_HOST = os.environ.get("NOTEBOOKLM_SSH_HOST", "")
REMOTE_SERVER = r"%USERPROFILE%\nbrpc_server.py"

# ブリッジは Windows の単一 Chrome プロファイル前提。セッション間で直列化する。
# flock はプロセス消滅時に必ず解放されるので、OOM や SIGKILL でも残らない。
LOCK_PATH = Path(os.environ.get("NBLM_BRIDGE_LOCK", "/tmp/notebooklm_bridge.lock"))
LOCK_WAIT = float(os.environ.get("NBLM_BRIDGE_LOCK_WAIT", "1200"))

# 常駐プロセス（Chrome との接続を複数のコマンドで共有する）
SOCK_PATH = os.environ.get("NBLM_BRIDGE_SOCK", "/tmp/notebooklm_bridge.sock")
DAEMON_LOG = os.environ.get("NBLM_BRIDGE_DAEMON_LOG", "/tmp/notebooklm_bridge_daemon.log")
DAEMON_IDLE = float(os.environ.get("NBLM_BRIDGE_IDLE", "300"))        # 秒。誰も使わなくなってから終了するまで
DAEMON_MAX_AGE = float(os.environ.get("NBLM_BRIDGE_MAX_AGE", "10800"))  # 秒。これを過ぎたら、空いた時点で終了する
#   （ページを開いたときの認証情報を使い続けるので、動かしっぱなしにはしない）
STREAM_LIMIT = 256 * 1024 * 1024   # 1 行（1 応答）の上限。チャットの応答は数 MB になる

# 残留 Chrome がプロファイルを掴んでいるときの Playwright のエラー文言
PROFILE_LOCK_SIGNS = ("Lock file can not be created", "SingletonLock", "ProcessSingleton")


class BridgeError(RuntimeError):
    """detail には表示しきれない全文（起動失敗時の stderr 全体）を保持する。"""

    def __init__(self, message: str, detail: str = ""):
        super().__init__(message)
        self.detail = detail


class SessionLock:
    """ブリッジの多重起動を防ぐ排他ロック。先客がいれば空くまで待つ。"""

    def __init__(self, path: Path = LOCK_PATH, wait: float = LOCK_WAIT):
        self.path = path
        self.wait = wait
        self.fh = None

    def acquire(self) -> None:
        self.fh = open(self.path, "w")
        deadline = time.time() + self.wait
        waited = False
        while True:
            try:
                fcntl.flock(self.fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.fh.write(f"{os.getpid()}\n")
                self.fh.flush()
                return
            except BlockingIOError:
                if not waited:
                    print("→ 他セッションがブリッジ使用中。空くまで待機します…", file=sys.stderr)
                    waited = True
                if time.time() >= deadline:
                    raise BridgeError(
                        f"ブリッジが他セッションに専有されたままです（{self.wait:.0f}秒待機）。"
                        "実行中の処理が終わってから再試行してください"
                    )
                time.sleep(2.0)

    def release(self) -> None:
        if not self.fh:
            return
        try:
            fcntl.flock(self.fh, fcntl.LOCK_UN)
            self.fh.close()
        except Exception:
            pass
        self.fh = None

    def hand_over(self) -> None:
        """ロックを保ったまま、自分の側だけ閉じる（起動した常駐プロセスが同じロックを持ち続ける）。

        flock は「開いたファイル」に付く。子プロセスに引き継いだあとは、こちらで閉じても
        子が閉じるまで解放されない。ここで LOCK_UN を呼ぶと子の分まで外れるので呼ばない。
        """
        if self.fh:
            self.fh.close()
            self.fh = None


class BrowserBridge:
    """Windows の常駐ブラウザへ RPC を中継する（stdin/stdout の JSON 行プロトコル）。"""

    def __init__(self, ssh_host: str = SSH_HOST):
        if not ssh_host:
            raise BridgeError("NOTEBOOKLM_SSH_HOST が未設定です（.env に NOTEBOOKLM_SSH_HOST=user@host を追加）")
        self.ssh_host = ssh_host
        self.proc: subprocess.Popen | None = None
        self.csrf = ""
        self.sid = ""
        self.origin = ""
        self.remote_pid: int | None = None

    # --- リモート操作の補助 ---

    def _ssh(self, command: str, timeout: float = 60.0) -> str:
        try:
            res = subprocess.run(
                ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new",
                 self.ssh_host, command],
                capture_output=True, text=True, timeout=timeout,
            )
            return res.stdout
        except Exception:
            return ""

    def _kill_stale_remote(self, timeout: float = 120.0) -> None:
        """残留 Chrome を終了し、プロファイルロックが解けるまで待つ。

        ロック取得後にしか呼ばないので、他セッションを巻き込むことはない。
        """
        self._ssh("taskkill /F /IM chrome.exe /T")
        deadline = time.time() + timeout
        while time.time() < deadline:
            time.sleep(5.0)
            out = self._ssh('tasklist /FI "IMAGENAME eq chrome.exe" | find /C "chrome.exe"')
            lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
            if lines and lines[-1] == "0":
                return
        raise BridgeError("残留 Chrome を終了できませんでした（Windows 側を確認してください）")

    def _kill_remote_session(self) -> None:
        """自分が起動したリモートプロセスだけを木ごと終了する。"""
        if self.remote_pid:
            self._ssh(f"taskkill /F /PID {self.remote_pid} /T")

    # --- 起動 ---

    def start(self, timeout: float = 180.0) -> None:
        try:
            self._spawn(timeout)
        except BridgeError as e:
            whole = str(e) + getattr(e, "detail", "")
            if not any(sign in whole for sign in PROFILE_LOCK_SIGNS):
                raise
            print("→ 前回の残留 Chrome がプロファイルを掴んでいます。掃除して再試行します…",
                  file=sys.stderr)
            self._kill_stale_remote()
            self._spawn(timeout)

    def _spawn(self, timeout: float) -> None:
        self.proc = subprocess.Popen(
            [
                "ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new",
                "-o", "ServerAliveInterval=30",
                self.ssh_host, "python", REMOTE_SERVER,
            ],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", bufsize=1,
        )
        deadline = time.time() + timeout
        while time.time() < deadline:
            line = self.proc.stdout.readline()
            if not line:
                # 全文を detail に残す（プロファイルロックの文言は末尾側に出る）
                err = self.proc.stderr.read()
                self._discard_local()
                raise BridgeError(f"ブリッジ起動に失敗しました: {err[-400:]}", detail=err)
            line = line.strip()
            if not line.startswith("{"):
                continue  # 起動時の雑多な出力は読み飛ばす
            info = json.loads(line)
            if not info.get("ready"):
                err = str(info.get("error"))
                self._discard_local()
                raise BridgeError(f"ブリッジ初期化エラー: {err}", detail=err)
            self.csrf, self.sid, self.origin = info["csrf"], info["sid"], info["origin"]
            self.remote_pid = info.get("pid")
            return
        self._discard_local()
        raise BridgeError("ブリッジ起動がタイムアウトしました")

    def _discard_local(self) -> None:
        """起動に失敗した ssh プロセスを片付ける（再試行前に呼ぶ）。"""
        if self.proc:
            try:
                self.proc.kill()
                self.proc.wait(timeout=10)
            except Exception:
                pass
            self.proc = None

    def call(self, url: str, body: str) -> dict:
        if not self.proc:
            raise BridgeError("ブリッジが起動していません")
        self.proc.stdin.write(json.dumps({"url": url, "body": body}) + "\n")
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        if not line:
            err = self.proc.stderr.read()[:400]
            raise BridgeError(f"ブリッジが応答しません: {err}")
        return json.loads(line)

    def close(self) -> None:
        """正常終了なら quit で閉じる。閉じられなければリモートを木ごと落とす。

        ここを通らずに落ちた場合（OOM / SIGKILL）は Chrome が残るが、
        次回起動時に _kill_stale_remote() が回復させる。
        """
        if not self.proc:
            return
        try:
            self.proc.stdin.write(json.dumps({"cmd": "quit"}) + "\n")
            self.proc.stdin.flush()
            self.proc.wait(timeout=20)
        except Exception:
            try:
                self.proc.kill()
            except Exception:
                pass
            # ssh を切っても Windows 側は生き残るため、PID 指定で確実に終了させる
            self._kill_remote_session()
        finally:
            self.proc = None


class BridgeDaemon:
    """Chrome との接続を 1 本だけ保ち、Unix ソケットで受けた依頼を番号つきで流す常駐プロセス。

    Windows 側（nbrpc_server.py）は番号（id）つきの依頼を同時に処理し、終わった順に返す。
    ここでは応答を番号で依頼元に振り分ける。
    """

    def __init__(self):
        self.bridge = BrowserBridge()
        self.pending: dict[int, asyncio.Future] = {}
        self.next_id = 0
        self.clients = 0
        self.last_active = time.time()
        self.started = time.time()
        self.dead = ""          # Chrome 側が切れたときの理由

    def log(self, msg: str) -> None:
        print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}", file=sys.stderr, flush=True)

    def _read_remote(self, loop) -> None:
        """Windows 側の応答を読むスレッド。番号で依頼元に渡す"""
        try:
            for line in self.bridge.proc.stdout:
                try:
                    res = json.loads(line)
                except ValueError:
                    continue
                loop.call_soon_threadsafe(self._deliver, res)
        finally:
            try:
                loop.call_soon_threadsafe(self._remote_closed)
            except RuntimeError:
                pass    # 自分から終了したあと（イベントループは閉じている）

    def _deliver(self, res: dict) -> None:
        if res.get("status") == -1 and "has been closed" in str(res.get("text", "")):
            # Chrome だけが落ちた（Windows 側のプロセスは生きている）。このまま受け続けると
            # 全部の依頼が失敗するので、終了して次のコマンドに起動し直させる
            self.dead = "Chrome が閉じられました（次のコマンドで起動し直します）"
        fut = self.pending.pop(res.pop("id", None), None)
        if fut and not fut.done():
            fut.set_result(res)

    def _remote_closed(self) -> None:
        self.dead = "Chrome 側との接続が切れました"
        for fut in self.pending.values():
            if not fut.done():
                fut.set_result({"status": -1, "text": "BRIDGE_ERROR: " + self.dead})
        self.pending.clear()

    async def _client(self, reader, writer) -> None:
        self.clients += 1
        self.last_active = time.time()
        b = self.bridge
        try:
            writer.write((json.dumps({"ready": True, "csrf": b.csrf, "sid": b.sid, "origin": b.origin}) + "\n").encode())
            await writer.drain()
            while True:
                line = await reader.readline()
                if not line:
                    break
                req = json.loads(line)
                if self.dead:
                    res = {"status": -1, "text": "BRIDGE_ERROR: " + self.dead}
                else:
                    self.next_id += 1
                    rid = self.next_id
                    fut = asyncio.get_running_loop().create_future()
                    self.pending[rid] = fut
                    b.proc.stdin.write(json.dumps({"id": rid, "url": req["url"], "body": req["body"]}) + "\n")
                    b.proc.stdin.flush()
                    res = await fut
                writer.write((json.dumps(res, ensure_ascii=False) + "\n").encode())
                await writer.drain()
                self.last_active = time.time()
        except (ConnectionError, ValueError, KeyError, OSError) as e:
            self.log(f"接続を閉じます: {type(e).__name__}: {e}")
        finally:
            self.clients -= 1
            self.last_active = time.time()
            try:
                writer.close()
            except Exception:
                pass

    async def _serve(self) -> None:
        loop = asyncio.get_running_loop()
        import threading
        threading.Thread(target=self._read_remote, args=(loop,), daemon=True).start()
        if os.path.exists(SOCK_PATH):
            os.unlink(SOCK_PATH)
        old = os.umask(0o177)     # ソケットは自分だけが使える
        try:
            server = await asyncio.start_unix_server(self._client, path=SOCK_PATH, limit=STREAM_LIMIT)
        finally:
            os.umask(old)
        self.log(f"受付開始: {SOCK_PATH}")
        while True:
            await asyncio.sleep(5)
            if self.dead:
                self.log(self.dead)
                break
            if self.clients:
                continue
            idle = time.time() - self.last_active
            if idle > DAEMON_IDLE or time.time() - self.started > DAEMON_MAX_AGE:
                break
        # 受付を先に閉じる。閉じる瞬間に入ってきた依頼は、終わるまで待ってから終了する
        server.close()
        try:
            os.unlink(SOCK_PATH)
        except OSError:
            pass
        while self.clients and not self.dead:
            await asyncio.sleep(2)
        self.log("終了します")

    def run(self) -> int:
        def on_signal(signum, _frame):
            self.log(f"シグナル {signum} を受信。Chrome 側を終了します")
            self.bridge.close()
            try:
                os.unlink(SOCK_PATH)
            except OSError:
                pass
            sys.exit(128 + signum)

        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal.signal(sig, on_signal)
        try:
            self.bridge.start()
            if not self.bridge.remote_pid:
                self.log("警告: Windows 側が旧版です（同時処理に対応していません）")
            asyncio.run(self._serve())
            return 0
        except BridgeError as e:
            self.log(f"✗ {e}")
            return 1
        finally:
            self.bridge.close()


class SocketBridge:
    """常駐プロセスにつなぐ側。BrowserBridge と同じ使い方（csrf / sid / origin / call / close）。"""

    def __init__(self):
        self.sock = None
        self.rfile = None
        self.csrf = self.sid = self.origin = ""
        import threading
        self._lock = threading.Lock()   # 1 本の接続では、依頼と応答を 1 組ずつやり取りする

    def _try_connect(self) -> bool:
        import socket
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            s.connect(SOCK_PATH)
            rfile = s.makefile("r", encoding="utf-8", newline="\n")
            line = rfile.readline()
            info = json.loads(line) if line else {}
            if not info.get("ready"):
                raise ConnectionError("常駐プロセスが応答しません")
        except (OSError, ValueError):
            s.close()
            return False
        self.sock, self.rfile = s, rfile
        self.csrf, self.sid, self.origin = info["csrf"], info["sid"], info["origin"]
        return True

    def start(self) -> None:
        if self._try_connect():
            return
        # 常駐プロセスがいない。2 つ同時に起動しないよう、起動だけロックを取る
        lock = SessionLock()
        lock.acquire()
        try:
            if self._try_connect():      # 待っている間に、他のコマンドが起動していた
                return
            log = open(DAEMON_LOG, "a", encoding="utf-8")
            # ロックは常駐プロセスに引き継ぐ。動いている間、旧方式のブリッジ（他プロジェクトの
            # コピーや NBLM_BRIDGE_DIRECT=1）は待つ。引き継がないと、旧方式が「前回の Chrome が
            # 残っている」と判断して Chrome を強制終了し、常駐プロセスの接続が壊れる（2026-12-05 に発生）
            proc = subprocess.Popen([sys.executable, os.path.abspath(__file__), "_daemon"],
                                    stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                    start_new_session=True, cwd=str(ROOT),
                                    pass_fds=[lock.fh.fileno()])
            deadline = time.time() + 420     # Chrome の起動＋残留 Chrome の掃除を含む
            while time.time() < deadline:
                if self._try_connect():
                    lock.hand_over()
                    return
                if proc.poll() is not None:
                    tail = ""
                    try:
                        with open(DAEMON_LOG, encoding="utf-8", errors="replace") as f:
                            tail = f.read()[-500:]
                    except OSError:
                        pass
                    raise BridgeError(f"常駐プロセスを起動できませんでした: {tail.strip()}", detail=tail)
                time.sleep(1.0)
            raise BridgeError("常駐プロセスの起動がタイムアウトしました")
        finally:
            lock.release()

    def call(self, url: str, body: str) -> dict:
        if not self.sock:
            raise BridgeError("ブリッジが起動していません")
        with self._lock:
            try:
                self.sock.sendall((json.dumps({"url": url, "body": body}) + "\n").encode())
                line = self.rfile.readline()
            except OSError as e:
                raise BridgeError(f"常駐プロセスとの通信に失敗しました: {e}") from e
        if not line:
            raise BridgeError("常駐プロセスが応答しません（終了した可能性があります。もう一度実行してください）")
        res = json.loads(line)
        if str(res.get("text", "")).startswith("BRIDGE_ERROR"):
            raise BridgeError(res["text"])
        return res

    def close(self) -> None:
        if self.sock:
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None


class _FakeResponse:
    """httpx.Response の最小互換（ChatAPI が直接 http_client を使うため）。"""

    def __init__(self, status_code: int, text: str):
        self.status_code = status_code
        self.text = text

    def raise_for_status(self):
        if self.status_code != 200:
            raise BridgeError(f"HTTP {self.status_code}: {self.text[:200]}")


class _FakeHttpClient:
    """post() をブリッジ経由に差し替えた httpx.AsyncClient 互換の最小実装。"""

    def __init__(self, bridge: BrowserBridge):
        self.bridge = bridge

    async def post(self, url: str, content: str = "", **_):
        url = url.replace(OLD_ORIGIN, self.bridge.origin)
        res = await asyncio.to_thread(self.bridge.call, url, content)
        return _FakeResponse(res.get("status", -1), res.get("text", ""))


class BridgeCore:
    """vendor の *API クラスが必要とする最小の core。"""

    MAX_CACHE = 50

    def __init__(self, bridge):
        self.bridge = bridge
        self.auth = AuthTokens(cookies={}, csrf_token=bridge.csrf, session_id=bridge.sid)
        self._reqid_counter = 100000
        self._http_client = _FakeHttpClient(bridge)
        self._conversations: dict[str, list] = {}

    # --- ChatAPI が使う補助 ---
    def get_http_client(self):
        return self._http_client

    def get_cached_conversation(self, conversation_id: str) -> list:
        return self._conversations.get(conversation_id, [])

    def cache_conversation_turn(self, conversation_id: str, query: str, answer: str, turn_number: int) -> None:
        turns = self._conversations.setdefault(conversation_id, [])
        turns.append({"query": query, "answer": answer, "turn_number": turn_number})
        if len(self._conversations) > self.MAX_CACHE:
            self._conversations.pop(next(iter(self._conversations)))

    def clear_conversation_cache(self, conversation_id: str | None = None) -> None:
        if conversation_id:
            self._conversations.pop(conversation_id, None)
        else:
            self._conversations.clear()

    async def get_source_ids(self, notebook_id: str) -> list:
        """ノート内の全ソースIDを返す（ChatAPI が質問対象の指定に使う）。"""
        sources = await SourcesAPI(self).list(notebook_id)
        ids = []
        for s in sources:
            sid = getattr(s, "id", None) or (s.get("id") if isinstance(s, dict) else None)
            if sid:
                ids.append(sid)
        return ids

    def _build_url(self, method, source_path: str = "/") -> str:
        from urllib.parse import urlencode
        params = {
            "rpcids": method.value,
            "source-path": source_path,
            "f.sid": self.auth.session_id,
            "rt": "c",
        }
        return f"{self.bridge.origin}/_/LabsTailwindUi/data/batchexecute?{urlencode(params)}"

    async def rpc_call(self, method, params, source_path: str = "/", allow_null: bool = False, **_):
        url = self._build_url(method, source_path)
        body = build_request_body(encode_rpc_request(method, params), self.auth.csrf_token)
        res = await asyncio.to_thread(self.bridge.call, url, body)
        if res.get("status") != 200:
            raise BridgeError(f"RPC {method.name} 失敗: status={res.get('status')} {res.get('text','')[:200]}")
        return decode_response(res["text"], method.value, allow_null=allow_null)


async def cmd_list(core, _args):
    notebooks = await NotebooksAPI(core).list()
    for nb in notebooks[:50]:
        nid = getattr(nb, "id", None) or (nb.get("id") if isinstance(nb, dict) else "")
        title = getattr(nb, "title", None) or (nb.get("title") if isinstance(nb, dict) else "")
        print(f"{nid}\t{title}")
    print(f"--- {len(notebooks)} 件 ---")


async def cmd_create(core, args):
    nb = await NotebooksAPI(core).create(args.title)
    nid = getattr(nb, "id", None) or (nb.get("id") if isinstance(nb, dict) else "")
    print(f"✓ 作成: {nid}")


def _source_field(s, name: str) -> str:
    return getattr(s, name, None) or (s.get(name) if isinstance(s, dict) else "") or ""


async def cmd_list_sources(core, args):
    sources = await SourcesAPI(core).list(args.notebook_id)
    for s in sources:
        title = _source_field(s, "title")
        if args.ids:  # delete-source に渡す source_id を出す
            print(f"{_source_field(s, 'id')}\t{title}")
        else:
            print(f"- {title}")
    print(f"--- {len(sources)} 件 ---")


async def cmd_delete_source(core, args):
    """notebook からソースを1件削除する。

    Deep Research が生成した報告書が誤ってソース化された場合など、
    照合先として不適切なソースを取り除くために使う（2026-08-14 の SOHO 事例）。
    source_id は `list-sources --ids` で確認する。
    """
    api = SourcesAPI(core)
    sources = await api.list(args.notebook_id)
    target = next((s for s in sources if _source_field(s, "id") == args.source_id), None)
    if target is None:
        raise BridgeError(f"ソースが見つかりません: {args.source_id}")
    title = _source_field(target, "title")
    await api.delete(args.notebook_id, args.source_id)
    after = len(await api.list(args.notebook_id))
    print(f"✓ 削除: {title}")
    print(f"  ソース数: {len(sources)} → {after}")


async def cmd_add_source(core, args):
    """URL を指定して notebook にソースを追加する。

    CLAUDE.md のリサーチ運用ルール「新たに信頼できるソースが見つかったら notebook に
    追加する」を実行するための口。manager 側は認証が失効しているため、ブリッジに置く。
    追加前に既存ソース数を控えて、増えたことを確認できるようにする。
    """
    api = SourcesAPI(core)
    before = len(await api.list(args.notebook_id))
    src = await api.add_url(args.notebook_id, args.url, wait=True)
    title = getattr(src, "title", None) or (
        src.get("title") if isinstance(src, dict) else ""
    )
    print(f"✓ 追加: {title or args.url}")
    print(f"  ソース数: {before} → {before + 1}")


async def cmd_add_text(core, args):
    """ローカルのテキストを notebook にソースとして追加する。

    PDF・論文など URL で渡せない一次資料を入れるための口。ライブラリには add_file も
    あるが、あちらはバイナリのレジューム アップロードで、このブリッジ（JSON 1行の
    プロキシ）を通せない。テキスト層のある PDF は抽出してからここに流す。
    """
    api = SourcesAPI(core)
    content = args.content
    if content == "-":  # 長文は標準入力から受け取る
        content = sys.stdin.read()
    content = content.strip()
    if not content:
        raise SystemExit("本文が空です")

    before = len(await api.list(args.notebook_id))
    src = await api.add_text(args.notebook_id, args.title, content, wait=True)
    title = getattr(src, "title", None) or (
        src.get("title") if isinstance(src, dict) else ""
    )
    print(f"✓ 追加: {title or args.title}（{len(content)} 字）")
    print(f"  ソース数: {before} → {before + 1}")


async def cmd_export_sources(core, args):
    """notebook の全ソースについて、NotebookLM が取り込んだ本文を JSONL に書き出す。

    1 行 1 ソース（id / title / url / source_type / content / error）。NotebookLM が
    チャットの根拠に使っている本文そのものなので、VPS から取得を拒否されるサイトの
    本文も得られる。scripts/rag.py import-nblm が、自前の保管庫へ写すために呼ぶ。
    読み取りだけで、notebook は変更しない。1 回の起動で全ソースを取る
    （ソースごとに起動し直すと、その都度 Chrome の起動を待つことになるため）。
    """
    api = SourcesAPI(core)
    sources = await api.list(args.notebook_id)
    skip = set()
    if args.skip:      # 取り込み済みのソース ID（1 行 1 件）。本文は取り出さず、一覧にだけ載せる
        with open(args.skip, encoding="utf-8") as f:
            skip = {ln.strip() for ln in f if ln.strip()}
    ok = 0
    with open(args.out, "w", encoding="utf-8") as f:
        for s in sources:
            row = {"id": _source_field(s, "id"), "title": _source_field(s, "title"),
                   "url": _source_field(s, "url"), "source_type": "", "content": "", "error": ""}
            if row["id"] in skip:
                row["skipped"] = True
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
                continue
            try:
                full = await api.get_fulltext(args.notebook_id, row["id"])
                row["content"] = full.content or ""
                row["source_type"] = str(getattr(full, "source_type", "") or "")
                row["url"] = row["url"] or (getattr(full, "url", "") or "")
                ok += 1
            except Exception as e:  # noqa: BLE001 — 1 件の失敗で全体を止めない
                row["error"] = f"{type(e).__name__}: {e}"[:300]
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            print(f"  {'✓' if not row['error'] else '⚠'} {len(row['content']):>8,} 字  {row['title'][:60]}",
                  file=sys.stderr)
    print(f"--- {len(sources)} 件中 {ok} 件の本文を書き出しました: {args.out} ---")


async def cmd_ask(core, args):
    question = args.question
    if question == "-":  # 長文は標準入力から受け取る
        question = sys.stdin.read()
    result = await ChatAPI(core).ask(args.notebook_id, question)
    # 回答本文のみ出力（references を含めると巨大になるため）
    print(getattr(result, "answer", result))


async def cmd_deep_research(core, args):
    research = ResearchAPI(core)
    print(f"→ Deep Research 開始: {args.query[:60]}", file=sys.stderr)
    started = await research.start(args.notebook_id, args.query, source="web", mode="deep")
    if not started:
        raise BridgeError("Deep Research の開始に失敗しました")
    task_id = started["task_id"]
    print(f"  task_id: {task_id}", file=sys.stderr)

    deadline = time.time() + args.timeout
    latest = None
    while time.time() < deadline:
        await asyncio.sleep(args.interval)
        latest = await research.poll(args.notebook_id)
        status = latest.get("status")
        n_src = len(latest.get("sources") or [])
        print(f"  status={status} sources={n_src}", file=sys.stderr)
        if status == "completed":
            break
    if not latest or latest.get("status") != "completed":
        raise BridgeError(f"Deep Research がタイムアウトしました（{args.timeout}秒）")

    sources = latest.get("sources") or []
    if not args.no_import and sources:
        # Deep Research が生成した「報告書」（result_type == 5）は、既定でソース化しない。
        # これを取り込むと、AI が書いた要約がその notebook の一次資料になり、
        # 以後の check-fact-lim が AI の出力を AI で検証する循環に陥る。
        # 2026-08-14、SOHO のノートで実際に誤った物理説明が2度出力された。
        to_import = sources
        if not args.with_report:
            to_import = [s for s in sources if s.get("result_type") != 5]
            dropped = len(sources) - len(to_import)
            if dropped:
                print(f"  生成報告書 {dropped} 件は取り込まない（--with-report で取り込む）",
                      file=sys.stderr)
        if to_import:
            imported = await research.import_sources(
                args.notebook_id, latest.get("task_id", task_id), to_import)
            print(f"✓ ソース取り込み: {len(imported)} 件", file=sys.stderr)

    print(json.dumps({
        "notebook_id": args.notebook_id,
        "task_id": latest.get("task_id"),
        "status": latest.get("status"),
        "summary": latest.get("summary", ""),
        "report": latest.get("report", ""),
        "sources": [{"title": s.get("title", ""), "url": s.get("url", "")} for s in sources],
    }, ensure_ascii=False, indent=2))


def main():
    ap = argparse.ArgumentParser(description="NotebookLM ブラウザ経由ブリッジ")
    sub = ap.add_subparsers(dest="command", required=True)

    sub.add_parser("list")

    p_create = sub.add_parser("create")
    p_create.add_argument("title")

    p_ls = sub.add_parser("list-sources")
    p_ls.add_argument("notebook_id")
    p_ls.add_argument("--ids", action="store_true",
                      help="source_id をタブ区切りで併記する（delete-source に渡す）")

    p_del = sub.add_parser("delete-source")
    p_del.add_argument("notebook_id")
    p_del.add_argument("source_id", help="list-sources --ids で確認したソースID")

    p_as = sub.add_parser("add-source")
    p_as.add_argument("notebook_id")
    p_as.add_argument("url", help="追加するソースの URL")

    p_at = sub.add_parser("add-text")
    p_at.add_argument("notebook_id")
    p_at.add_argument("title", help="ソースのタイトル")
    p_at.add_argument("content", help="本文。'-' を渡すと標準入力から読む")

    p_ex = sub.add_parser("export-sources")
    p_ex.add_argument("notebook_id")
    p_ex.add_argument("out", help="書き出し先（JSONL。1 行 1 ソース）")
    p_ex.add_argument("--skip", default="",
                      help="本文を取り出さないソース ID を並べたファイル（取り込み済みの分を飛ばして速くする）")

    p_ask = sub.add_parser("ask")
    p_ask.add_argument("notebook_id")
    p_ask.add_argument("question", help="質問文。'-' を渡すと標準入力から読む")

    p_dr = sub.add_parser("deep-research")
    p_dr.add_argument("notebook_id")
    p_dr.add_argument("query")
    p_dr.add_argument("--timeout", type=float, default=900.0)
    p_dr.add_argument("--interval", type=float, default=20.0)
    p_dr.add_argument("--no-import", action="store_true")
    p_dr.add_argument("--with-report", action="store_true",
                      help="Deep Research が生成した報告書もソースとして取り込む（既定では取り込まない）")

    if sys.argv[1:2] == ["_daemon"]:      # 内部用: 常駐プロセスとして動く
        sys.exit(BridgeDaemon().run())

    args = ap.parse_args()
    cmds = {
        "list": cmd_list,
        "create": cmd_create,
        "list-sources": cmd_list_sources,
        "delete-source": cmd_delete_source,
        "add-source": cmd_add_source,
        "add-text": cmd_add_text,
        "export-sources": cmd_export_sources,
        "ask": cmd_ask,
        "deep-research": cmd_deep_research,
    }

    # 既定: 常駐プロセスの接続を共有する（同時に使える）。NBLM_BRIDGE_DIRECT=1 なら従来の直列
    direct = os.environ.get("NBLM_BRIDGE_DIRECT") == "1"
    bridge = BrowserBridge() if direct else SocketBridge()
    lock = SessionLock() if direct else None

    def on_signal(signum, _frame):
        # timeout(1) の SIGTERM や Ctrl-C でも Windows 側を残さない
        # （常駐プロセスを使っているときは、自分の接続を閉じるだけ。Chrome は他のコマンドが使っている）
        print(f"\n→ シグナル {signum} を受信。終了します…", file=sys.stderr)
        bridge.close()
        if lock:
            lock.release()
        sys.exit(128 + signum)

    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, on_signal)

    try:
        if lock:
            lock.acquire()
        bridge.start()
        core = BridgeCore(bridge)
        asyncio.run(cmds[args.command](core, args))
    except BridgeError as e:
        print(f"✗ {e}", file=sys.stderr)
        sys.exit(1)
    finally:
        bridge.close()
        if lock:
            lock.release()


if __name__ == "__main__":
    main()
