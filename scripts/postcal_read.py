#!/usr/bin/env python3
"""postcal の「あとで読む」（ウェブページのストック）を読み書きするクライアント。API は postcal/reads.py の /api/nb/reads。

  postcal_read.py add <URL> [--tags news,ネタ] [--title タイトル] [--note メモ] [--source 名前]
  postcal_read.py list [--tag news] [--json]

add は、postcal がページを読みに行ってタイトルとサムネイルを取る（--title を付ければ、その題を使う）。
同じ URL がすでにあれば、タグを足すだけ。削除（読んだ）は画面（/reads）からだけ。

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


def _call(path: str, payload=None) -> dict:
    base, token = _endpoint()
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(base + path, data=data, method="POST" if data is not None else "GET",
                                 headers={"X-NB-Token": token, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read().decode("utf-8", "replace") or "{}")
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
    return f"#{r['id']}\t{tags}\t{r.get('title') or '(題なし)'}\t{r['url']}"


def main() -> int:
    ap = argparse.ArgumentParser(description="postcal の「あとで読む」を読み書きする")
    sub = ap.add_subparsers(dest="command", required=True)
    p = sub.add_parser("add")
    p.add_argument("url")
    p.add_argument("--tags", default="")
    p.add_argument("--title")
    p.add_argument("--note")
    p.add_argument("--source")
    p = sub.add_parser("list")
    p.add_argument("--tag")
    p.add_argument("--json", action="store_true")
    args = ap.parse_args()
    try:
        if args.command == "add":
            payload = {"url": args.url, "tags": [t for t in args.tags.split(",") if t.strip()],
                       "title": args.title, "note": args.note, "source": args.source}
            res = _call("/api/nb/reads", {k: v for k, v in payload.items() if v is not None})
            print(("追加" if res["created"] else "登録済み") + "\t" + _line(res["read"]))
            if res.get("fetch_error"):
                print(f"⚠ ページを読めませんでした: {res['fetch_error']}", file=sys.stderr)
            return 0
        q = "?" + urllib.parse.urlencode({"tag": args.tag}) if args.tag else ""
        res = _call("/api/nb/reads" + q)
        if args.json:
            print(json.dumps(res["reads"], ensure_ascii=False, indent=2))
        else:
            for r in res["reads"]:
                print(_line(r))
        return 0
    except (RuntimeError, KeyError) as e:
        print(f"✗ 「あとで読む」の操作に失敗しました: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
