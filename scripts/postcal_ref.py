#!/usr/bin/env python3
"""postcal の「参考投稿」（参考になる投稿のストック）を読み書きするクライアント。API は postcal/refs.py の /api/nb/refs。

  postcal_ref.py list [--tag フック] [--q 検索語] [--json | --md]
  postcal_ref.py add [URL] [--text 本文 | --text-file パス] [--author 投稿者] [--note 参考になる点]
                     [--tags フック,構成] [--source 名前]

list --md は、分析を頼むエージェントにそのまま渡せる Markdown（本文つき）を出す。
add は、X の URL で本文を付けなければ postcal が本文と投稿者を取りに行く（長文は途中で切れることがある）。
同じ URL がすでにあれば、タグを足し、空の欄だけ埋める。削除は画面（/refs）からだけ。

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


def _call(path: str, payload=None) -> str:
    base, token = _endpoint()
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(base + path, data=data, method="POST" if data is not None else "GET",
                                 headers={"X-NB-Token": token, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        try:
            detail = str(json.loads(e.read().decode("utf-8", "replace")).get("error", ""))
        except Exception:
            detail = ""
        raise RuntimeError(f"HTTP {e.code} {detail}".strip())
    except (urllib.error.URLError, OSError) as e:
        raise RuntimeError(f"postcal に届きません: {e}")


def _line(r: dict) -> str:
    tags = ",".join(r.get("tags") or []) or "-"
    head = " ".join((r.get("text") or "(本文なし)").split())[:60]
    return f"#{r['id']}\t{tags}\t{r.get('author') or '-'}\t{head}\t{r.get('url') or '-'}"


def main() -> int:
    ap = argparse.ArgumentParser(description="postcal の「参考投稿」を読み書きする")
    sub = ap.add_subparsers(dest="command", required=True)
    p = sub.add_parser("add")
    p.add_argument("url", nargs="?")
    p.add_argument("--text")
    p.add_argument("--text-file")
    p.add_argument("--author")
    p.add_argument("--note")
    p.add_argument("--tags", default="")
    p.add_argument("--source")
    p = sub.add_parser("list")
    p.add_argument("--tag")
    p.add_argument("--q")
    p.add_argument("--json", action="store_true")
    p.add_argument("--md", action="store_true")
    args = ap.parse_args()
    try:
        if args.command == "add":
            text = args.text
            if args.text_file:
                with open(args.text_file, encoding="utf-8") as f:
                    text = f.read()
            payload = {"url": args.url, "text": text, "author": args.author, "note": args.note,
                       "tags": [t for t in args.tags.split(",") if t.strip()], "source": args.source}
            res = json.loads(_call("/api/nb/refs", {k: v for k, v in payload.items() if v is not None}))
            print(("追加" if res["created"] else "登録済み") + "\t" + _line(res["ref"]))
            if res.get("fetch_error"):
                print(f"⚠ 本文を取れませんでした: {res['fetch_error']}", file=sys.stderr)
            return 0
        query = {k: v for k, v in (("tag", args.tag), ("q", args.q), ("format", "md" if args.md else None)) if v}
        body = _call("/api/nb/refs" + ("?" + urllib.parse.urlencode(query) if query else ""))
        if args.md:
            sys.stdout.write(body)
        elif args.json:
            print(json.dumps(json.loads(body)["refs"], ensure_ascii=False, indent=2))
        else:
            for r in json.loads(body)["refs"]:
                print(_line(r))
        return 0
    except (RuntimeError, KeyError, OSError, ValueError) as e:
        print(f"✗ 「参考投稿」の操作に失敗しました: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
