#!/usr/bin/env python3
"""noteネタリサーチ用：Google サジェスト（検索窓の補完候補）から、読者が実際に検索している疑問を集める（読み取り専用）。

使い方: python3 bots/note-neta/scripts/search_suggest.py [--kw "探査機"] [--suffix "なぜ" --suffix "どうやって"]
  --kw 省略時は bots/note-neta/knowledge.md の検索キーワード8個を使う。
  --suffix 省略時は DEFAULT_SUFFIX（なぜ・どうやって・わからない・難しい・意味・仕組み）を各キーワードに付けて引く。
出力: JSON（query / suggestion。検索された順＝Google が返した順で上位ほど需要が大きい。rank 1 が最上位）
  いいね等の反応数は無い。需要の目安は「補完に出ること」と rank。基準判定は Claude 側で行う。
認証・課金なし（公開エンドポイント）。1秒あたり数回以内に間引く。
"""
import argparse, json, re, sys, time, datetime as dt
from pathlib import Path
from urllib.parse import quote
import requests

ROOT = Path(__file__).resolve().parents[3]  # リポジトリ直下（bots/note-neta/scripts/ から3つ上）
API = "https://suggestqueries.google.com/complete/search?client=firefox&hl=ja&q="
DEFAULT_SUFFIX = ["", "なぜ", "どうやって", "わからない", "難しい", "意味", "仕組み"]


def keywords():
    md = (ROOT / "bots" / "note-neta" / "knowledge.md").read_text(encoding="utf-8")
    return re.findall(r"^\d+\. `([^`]+)`", md, re.M)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--kw", action="append")
    ap.add_argument("--suffix", action="append", help="キーワードに付ける語（空文字も可）。省略時は既定の6語＋なし")
    a = ap.parse_args()
    sufs = a.suffix if a.suffix is not None else DEFAULT_SUFFIX
    out, seen, n_req = [], set(), 0
    for kw in a.kw or keywords():
        for sf in sufs:
            q = f"{kw} {sf}".strip()
            try:
                r = requests.get(API + quote(q + (" " if sf == "" else "")), timeout=20)
                r.raise_for_status()
                sugg = r.json()[1]
            except Exception as e:
                print(f"WARN {q}: {e}", file=sys.stderr)
                continue
            n_req += 1
            for i, s in enumerate(sugg, 1):
                if s.strip() == q or s in seen:
                    continue
                seen.add(s)
                out.append({"query": q, "suggestion": s, "rank": i})
            time.sleep(0.3)
    print(f"[info] リクエスト{n_req}回 / 候補{len(out)}件（課金なし）", file=sys.stderr)
    json.dump({"checked_at": dt.datetime.now(dt.timezone.utc).isoformat(), "items": out}, sys.stdout, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
