#!/usr/bin/env python3
"""NotebookLM ブリッジの中継クライアント（クラウドの routine 用）。

クラウド環境は外向き通信が HTTPS だけで、SSH で Windows の Chrome に届かない。
VPS の postcal（/api/nb/*。postcal/nbapi.py）に依頼し、そこでブリッジを動かしてもらう。

直接は呼ばない。scripts/notebooklm_browser_bridge.py が、NOTEBOOKLM_SSH_HOST が無く
NOTEBOOKLM_RELAY_URL がある環境で自動的にこちらへ切り替える。引数・標準出力・終了コードは
ブリッジと同じなので、/research_setup-sources・/check-fact-lim はそのまま動く。

環境変数:
  NOTEBOOKLM_RELAY_URL    例 https://post.usephys.net
  NOTEBOOKLM_RELAY_TOKEN  VPS の postcal/data/nb_relay_token と同じ値
対応コマンド: list / create / list-sources / add-source / ask / deep-research
  （delete-source・add-text は中継しない。必要なときはブリッジに直接届く環境で実行する）
依存: 標準ライブラリのみ。
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request

RELAY_COMMANDS = ("list", "create", "list-sources", "add-source", "ask", "deep-research")
POLL_INTERVAL = 10       # 秒
POLL_TIMEOUT = 2400      # 秒。VPS 側の上限（1800 秒）＋順番待ちの余裕
HTTP_TIMEOUT = 60


def _call(base: str, token: str, method: str, path: str, payload=None) -> dict:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(base + path, data=data, method=method,
                                 headers={"X-NB-Token": token, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
            return json.loads(resp.read().decode("utf-8", "replace") or "{}")
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read().decode("utf-8", "replace")).get("error", "")
        except Exception:
            detail = ""
        raise RuntimeError(f"HTTP {e.code} {detail}".strip())


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    base = (os.environ.get("NOTEBOOKLM_RELAY_URL") or "").rstrip("/")
    token = (os.environ.get("NOTEBOOKLM_RELAY_TOKEN") or "").strip()
    if not base or not token:
        print("✗ NOTEBOOKLM_RELAY_URL / NOTEBOOKLM_RELAY_TOKEN が未設定です", file=sys.stderr)
        return 2
    if not argv or argv[0] not in RELAY_COMMANDS:
        print(f"✗ 中継できるのは {' / '.join(RELAY_COMMANDS)} だけです", file=sys.stderr)
        return 2
    command, args, stdin = argv[0], argv[1:], ""
    if command == "ask":
        if len(args) != 2:
            print("✗ ask <notebook_id> <質問文 | ->", file=sys.stderr)
            return 2
        stdin = sys.stdin.read() if args[1] == "-" else args[1]
        args = args[:1]
    elif command == "deep-research":
        # --timeout などの調整は VPS 側の既定に任せる（中継しない）
        args = [a for a in args if not a.startswith("--")][:2]

    try:
        job = _call(base, token, "POST", "/api/nb/jobs", {"command": command, "args": args, "stdin": stdin})
        job_id = job["job_id"]
        print(f"→ 中継に依頼しました（{command} / job {job_id[:8]}）", file=sys.stderr)
        deadline = time.time() + POLL_TIMEOUT
        failures = 0
        while time.time() < deadline:
            time.sleep(POLL_INTERVAL)
            try:
                res = _call(base, token, "GET", f"/api/nb/jobs/{job_id}")
                failures = 0
            except (RuntimeError, urllib.error.URLError, OSError) as e:
                failures += 1          # 一時的な通信断は数回まで待つ
                if failures >= 6:
                    raise RuntimeError(f"結果の取得に失敗しました（{e}）")
                continue
            if res.get("status") in ("done", "error"):
                if res.get("stderr"):
                    sys.stderr.write(res["stderr"].rstrip("\n") + "\n")
                if res.get("stdout"):
                    sys.stdout.write(res["stdout"])
                rc = res.get("returncode")
                return rc if isinstance(rc, int) else 1
        print(f"✗ 中継がタイムアウトしました（{POLL_TIMEOUT} 秒）", file=sys.stderr)
        return 124
    except (RuntimeError, urllib.error.URLError, OSError, KeyError) as e:
        print(f"✗ 中継に失敗しました: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
