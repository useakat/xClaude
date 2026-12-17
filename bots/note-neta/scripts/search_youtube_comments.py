#!/usr/bin/env python3
"""noteネタリサーチ用：YouTube の解説動画を検索し、コメントを反応数つき JSON で出力する（読み取り専用）。

使い方: python3 bots/note-neta/scripts/search_youtube_comments.py --days 30 [--kw "探査機 解説"] [--videos 5] [--comments 50]
  --kw 省略時は下の DEFAULT_KW を使う。
出力: JSON（video: url/title/channel/views/comment_count、comments: url/likes/replies/text/question）
  question=true は「分からない・なぜ・どうして」などの疑問・つまずきを含むコメント。基準判定は Claude 側で行う。
コスト: YouTube Data API v3 のクォータ（search=100/回, videos=1, commentThreads=1。無料枠 10,000/日）。標準エラーに消費量、bots/note-neta/logs/youtube_quota.csv に追記。
認証: YOUTUBE_API_KEY（環境変数）。
"""
import argparse, json, os, re, sys, datetime as dt
from pathlib import Path
import requests

ROOT = Path(__file__).resolve().parents[3]  # リポジトリ直下（bots/note-neta/scripts/ から3つ上）
B = "https://www.googleapis.com/youtube/v3/"
DEFAULT_KW = ["探査機 解説", "宇宙 解説 難しい", "宇宙探査 わかりやすく", "ブラックホール 解説", "物理 解説 わかりやすく"]
Q = re.compile(r"(分から|わから|分かん|わかん|理解でき|難し|むずか|なぜ|なんで|何で|どうして|どういう|どうやって|意味が|ってこと|知りたい|教えて|\?|？)")
units = 0


def get(ep, cost, **p):
    global units
    r = requests.get(B + ep, params={**p, "key": os.environ["YOUTUBE_API_KEY"]}, timeout=30)
    units += cost
    j = r.json()
    if "error" in j:
        raise RuntimeError(f"{ep}: {j['error'].get('message')}")
    return j


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--kw", action="append")
    ap.add_argument("--videos", type=int, default=5, help="キーワードごとに拾う動画数（再生数順）")
    ap.add_argument("--comments", type=int, default=50, help="動画ごとに取るコメント数（関連度順・最大100）")
    ap.add_argument("--top", type=int, default=8, help="コメント数の多い順に、この本数だけコメントを取る")
    a = ap.parse_args()
    if not os.getenv("YOUTUBE_API_KEY"):
        sys.exit("ERROR: YOUTUBE_API_KEY が未設定")
    since = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=a.days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    ids = {}
    for kw in a.kw or DEFAULT_KW:
        try:
            r = get("search", 100, part="snippet", q=kw, type="video", order="viewCount", publishedAfter=since,
                    maxResults=a.videos, relevanceLanguage="ja", regionCode="JP")
        except RuntimeError as e:
            print(f"WARN {kw}: {e}", file=sys.stderr)
            continue
        for i in r["items"]:
            ids.setdefault(i["id"]["videoId"], kw)
    out = []
    if ids:
        vs = get("videos", 1, part="snippet,statistics", id=",".join(list(ids)[:50]))["items"]
        vs.sort(key=lambda v: -int(v["statistics"].get("commentCount", 0)))
        for v in vs[:a.top]:
            vid = v["id"]
            try:
                c = get("commentThreads", 1, part="snippet", videoId=vid, order="relevance",
                        maxResults=min(a.comments, 100), textFormat="plainText")
            except RuntimeError as e:
                print(f"WARN comments {vid}: {e}", file=sys.stderr)
                continue
            cm = []
            for t in c.get("items", []):
                s = t["snippet"]["topLevelComment"]["snippet"]
                txt = s["textDisplay"].replace("\n", " ")[:200]
                cm.append({"url": f"https://www.youtube.com/watch?v={vid}&lc={t['snippet']['topLevelComment']['id']}",
                           "likes": s["likeCount"], "replies": t["snippet"]["totalReplyCount"],
                           "question": bool(Q.search(txt)), "text": txt})
            cm.sort(key=lambda x: (x["question"], x["likes"]), reverse=True)
            out.append({"video": {"url": f"https://www.youtube.com/watch?v={vid}", "title": v["snippet"]["title"],
                                  "channel": v["snippet"]["channelTitle"], "published": v["snippet"]["publishedAt"][:10],
                                  "views": int(v["statistics"].get("viewCount", 0)),
                                  "comment_count": int(v["statistics"].get("commentCount", 0)), "keyword": ids[vid]},
                        "comments": cm})
    print(f"[cost] YouTube API クォータ {units} ユニット消費（無料枠 10,000/日）", file=sys.stderr)
    log = ROOT / "bots" / "note-neta" / "logs" / "youtube_quota.csv"
    log.parent.mkdir(parents=True, exist_ok=True)
    new = not log.exists()
    with log.open("a", encoding="utf-8") as f:
        if new:
            f.write("datetime_utc,days,keywords,units\n")
        f.write(f"{dt.datetime.now(dt.timezone.utc):%Y-%m-%dT%H:%M:%SZ},{a.days},\"{'|'.join(a.kw or DEFAULT_KW)}\",{units}\n")
    json.dump({"checked_at": dt.datetime.now(dt.timezone.utc).isoformat(), "items": out}, sys.stdout, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
