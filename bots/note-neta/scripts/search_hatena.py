#!/usr/bin/env python3
"""noteネタリサーチ用：はてなブックマークの人気記事とブックマークコメントを、反応数つき JSON で出力する（読み取り専用）。

使い方: python3 bots/note-neta/scripts/search_hatena.py --days 30 [--kw "探査機"] [--top 5] [--comments 20]
  --kw 省略時は bots/note-neta/knowledge.md の検索キーワード8個を使う。
出力: JSON（url / title / description / date / bookmarks / tags / keyword、--top の上位は comments: user を除いた text・stars・question）
  question=true は「分からない・なぜ・どうして」などの疑問・つまずきを含むコメント。基準判定は Claude 側で行う。
方式: 検索 RSS（人気順・ブクマ数つき）と、記事別のブクマ JSON（コメント）。公開情報のみ・認証なし・課金なし。1秒間隔。
"""
import argparse, html, json, re, sys, time, datetime as dt
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import quote
import requests

ROOT = Path(__file__).resolve().parents[3]  # リポジトリ直下（bots/note-neta/scripts/ から3つ上）
NS = {"rss": "http://purl.org/rss/1.0/", "dc": "http://purl.org/dc/elements/1.1/", "hatena": "http://www.hatena.ne.jp/info/xmlns#"}
Q = re.compile(r"(分から|わから|分かん|わかん|理解でき|難し|むずか|なぜ|なんで|何で|どうして|どういう|どうやって|意味が|ってこと|知りたい|教えて|\?|？)")


def keywords():
    md = (ROOT / "bots" / "note-neta" / "knowledge.md").read_text(encoding="utf-8")
    return re.findall(r"^\d+\. `([^`]+)`", md, re.M)


def search(kw):
    r = requests.get(f"https://b.hatena.ne.jp/search/text?q={quote(kw)}&mode=rss&sort=popular", timeout=30)
    r.raise_for_status()
    root = ET.fromstring(r.content)
    out = []
    for it in root.findall("rss:item", NS):
        g = lambda t: (it.findtext(t, namespaces=NS) or "").strip()
        out.append({"url": g("rss:link"), "title": g("rss:title"), "description": html.unescape(g("rss:description"))[:200],
                    "date": g("dc:date"), "bookmarks": int(g("hatena:bookmarkcount") or 0),
                    "tags": [t.text for t in it.findall("dc:subject", NS) if t.text][:6], "keyword": kw})
    return out


def comments(url, n):
    r = requests.get("https://b.hatena.ne.jp/entry/json/", params={"url": url}, timeout=30)
    r.raise_for_status()
    bm = (r.json() or {}).get("bookmarks") or []
    cs = []
    for b in bm:
        txt = (b.get("comment") or "").strip().replace("\n", " ")[:200]
        if not txt:
            continue
        cs.append({"text": txt, "stars": b.get("stars") or 0, "question": bool(Q.search(txt))})
    cs.sort(key=lambda x: (x["question"], len(x["text"])), reverse=True)
    return cs[:n]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--kw", action="append")
    ap.add_argument("--top", type=int, default=5, help="ブクマ数の多い上位N件のコメントを取る（0で取らない）")
    ap.add_argument("--comments", type=int, default=20, help="記事ごとに残すコメント数（疑問形を優先）")
    a = ap.parse_args()
    since = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=a.days)
    items, seen = [], set()
    for kw in a.kw or keywords():
        try:
            res = search(kw)
        except Exception as e:
            print(f"WARN {kw}: {e}", file=sys.stderr)
            continue
        for x in res:
            try:
                d = dt.datetime.fromisoformat(x["date"].replace("Z", "+00:00"))
            except ValueError:
                continue
            if d < since or x["url"] in seen:
                continue
            seen.add(x["url"])
            items.append(x)
        time.sleep(1)
    items.sort(key=lambda x: -x["bookmarks"])
    for x in items[:a.top]:
        try:
            x["comments"] = comments(x["url"], a.comments)
        except Exception as e:
            print(f"WARN comments {x['url']}: {e}", file=sys.stderr)
        time.sleep(1)
    print(f"[info] 該当{len(items)}件（課金なし）", file=sys.stderr)
    json.dump({"checked_at": dt.datetime.now(dt.timezone.utc).isoformat(), "items": items}, sys.stdout, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
