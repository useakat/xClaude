#!/usr/bin/env python3
"""postcal のタスク（カンバン）を読み書きするクライアント。API は postcal/tasks.py の /api/nb/tasks。

  postcal_task.py list [--status todo|doing|waiting|done] [--project W001] [--source 名前] [--json]
  postcal_task.py add "<件名>" [--body 本文] [--project infra] [--status todo] [--due YYYY-MM-DD] [--priority N]
                      [--uid キー] [--source 名前] [--session-url URL] [--url URL] [--post-id N] [--memo-id N]
  postcal_task.py move <id> <todo|doing|waiting|done>
  postcal_task.py note <id> "<追記する文>"
  postcal_task.py rank <id> <N> [--source 名前]     優先順位を付ける（1 が最優先。0 で外す）

優先順位: よーんが画面で付けた順位（priority_by が yohn）は、ここからは変えられない。
変えようとすると「順位は変えていません」と出て、終了コード 3 を返す（ほかの項目は反映される）。

--uid を付けた add は、同じ uid のタスクがあれば上書きする（routine が繰り返し呼んでも重複しない。
完了済みなら「やる」に開き直す）。削除は画面（/tasks）からだけ。

つなぎ先:
- NOTEBOOKLM_RELAY_URL / NOTEBOOKLM_RELAY_TOKEN がある環境（クラウド）: その URL
- 無い環境（VPS）: http://127.0.0.1:8787 と postcal/data/nb_relay_token
依存: 標準ライブラリのみ。
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOKEN_PATH = os.path.join(ROOT, "postcal", "data", "nb_relay_token")
LOCAL_URL = "http://127.0.0.1:8787"
STATUSES = ("todo", "doing", "waiting", "done")
LABELS = {"todo": "やる", "doing": "進行中", "waiting": "待ち", "done": "完了"}


def _endpoint():
    base = (os.environ.get("NOTEBOOKLM_RELAY_URL") or "").rstrip("/")
    token = (os.environ.get("NOTEBOOKLM_RELAY_TOKEN") or "").strip()
    if base and token:
        return base, token
    try:
        with open(TOKEN_PATH, encoding="utf-8") as f:
            return LOCAL_URL, f.read().strip()
    except OSError:
        raise RuntimeError("つなぎ先がありません（NOTEBOOKLM_RELAY_URL / NOTEBOOKLM_RELAY_TOKEN も、"
                           "postcal/data/nb_relay_token もありません）")


def _call(path: str, payload=None) -> dict:
    base, token = _endpoint()
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(base + path, data=data, method="POST" if data is not None else "GET",
                                 headers={"X-NB-Token": token, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8", "replace") or "{}")
    except urllib.error.HTTPError as e:
        try:
            detail = str(json.loads(e.read().decode("utf-8", "replace")).get("error", ""))
        except Exception:
            detail = ""
        raise RuntimeError(f"HTTP {e.code} {detail}".strip())
    except (urllib.error.URLError, OSError) as e:
        raise RuntimeError(f"postcal に届きません: {e}")


def _line(t: dict) -> str:
    due = f" 期限{t['due_date']}" if t.get("due_date") else ""
    prio = f"優先{t['priority']}" if t.get("priority") else "-"
    return f"#{t['id']}\t{LABELS.get(t['status'], t['status'])}\t{prio}\t{t['project']}\t{t['title']}{due}"


def _locked(res: dict) -> int:
    if res.get("priority_locked"):
        print("⚠ よーんが付けた順位のため、順位は変えていません", file=sys.stderr)
        return 3
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="postcal のタスクを読み書きする")
    sub = ap.add_subparsers(dest="command", required=True)
    p = sub.add_parser("list")
    p.add_argument("--status", choices=STATUSES)
    p.add_argument("--project")
    p.add_argument("--source")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("add")
    p.add_argument("title")
    p.add_argument("--body")
    p.add_argument("--project")
    p.add_argument("--status", choices=STATUSES)
    p.add_argument("--due")
    p.add_argument("--priority", type=int)
    p.add_argument("--uid")
    p.add_argument("--source")
    p.add_argument("--session-url")
    p.add_argument("--url")
    p.add_argument("--post-id", type=int)
    p.add_argument("--memo-id", type=int)
    p = sub.add_parser("move")
    p.add_argument("id", type=int)
    p.add_argument("status", choices=STATUSES)
    p = sub.add_parser("note")
    p.add_argument("id", type=int)
    p.add_argument("text")
    p = sub.add_parser("rank")
    p.add_argument("id", type=int)
    p.add_argument("priority", type=int)
    p.add_argument("--source")
    args = ap.parse_args()
    try:
        if args.command == "list":
            q = {k: v for k, v in (("status", args.status), ("project", args.project)) if v}
            res = _call("/api/nb/tasks" + ("?" + urllib.parse.urlencode(q) if q else ""))
            if args.source:
                res["tasks"] = [t for t in res["tasks"] if t.get("source") == args.source]
            if args.json:
                print(json.dumps(res["tasks"], ensure_ascii=False, indent=2))
            else:
                for t in res["tasks"]:
                    print(_line(t))
            return 0
        if args.command == "add":
            payload = {"title": args.title, "body": args.body, "project": args.project, "status": args.status,
                       "due_date": args.due, "priority": args.priority, "uid": args.uid, "source": args.source, "session_url": args.session_url,
                       "url": args.url, "post_id": args.post_id, "memo_id": args.memo_id}
            res = _call("/api/nb/tasks", {k: v for k, v in payload.items() if v is not None})
            print(("追加" if res["created"] else "更新") + "\t" + _line(res["task"]))
            return _locked(res)
        if args.command == "rank":
            payload = {"priority": args.priority}
            if args.source:
                payload["source"] = args.source
            res = _call(f"/api/nb/tasks/{args.id}", payload)
            print(_line(res["task"]))
            return _locked(res)
        if args.command == "move":
            res = _call(f"/api/nb/tasks/{args.id}", {"status": args.status})
        else:
            res = _call(f"/api/nb/tasks/{args.id}", {"note": args.text})
        print(_line(res["task"]))
        return 0
    except (RuntimeError, KeyError) as e:
        print(f"✗ タスクの操作に失敗しました: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
