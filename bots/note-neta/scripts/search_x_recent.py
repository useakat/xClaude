#!/usr/bin/env python3
"""noteネタリサーチ用：X の直近投稿をキーワード検索し、反応数つき JSON で出力する。

使い方: python3 bots/note-neta/scripts/search_x_recent.py --hours 24 [--kw "探査機 泣ける"] [--dry-run]
  --ask  検索語に疑問語（なぜ/どうやって/分からない/知りたい/仕組み）のどれかを含む投稿だけに絞る（対策2）。
  --replies-of ID  指定投稿へのリプ（conversation_id）と引用を取得（対策1。複数可。7日以内の投稿のみ）。
  --auto-replies N  キーワード検索の結果から、いいね--auto-min 以上で返信・引用がある上位N件のリプ・引用も取得。
  --kw 省略時は bots/note-neta/knowledge.md の検索キーワード8個を使う。
キャッシュ: 同条件は1時間 bots/note-neta/logs/x_search_cache/ を再利用（--no-cache で無効）。コストは bots/note-neta/logs/x_search_cost.csv に追記。
出力: 標準出力に JSON（url / created_at / likes / replies / quotes / bookmarks / impressions / text）
除外: リポスト・自分(@usephys)の投稿・used.txt の投稿ID。URLは https://x.com/i/status/ID（--with-users で投稿者名つき）。基準判定は Claude 側で行う。
認証: X_BEARER_TOKEN（環境変数、無ければ .env / xmcp/.env）。読み取りのみ。
"""
import argparse, hashlib, json, os, re, sys, time, datetime as dt
from pathlib import Path
import requests

ROOT = Path(__file__).resolve().parents[3]  # リポジトリ直下（bots/note-neta/scripts/ から3つ上）
API = "https://api.x.com/2/tweets/search/recent"
SELF = "usephys"
PRICE_POST = 0.005  # Posts: Read（1件あたり・USD）
PRICE_USER = 0.010  # User: Read（1件あたり・USD）
CACHE_DIR = ROOT / "bots" / "note-neta" / "logs" / "x_search_cache"
COST_LOG = ROOT / "bots" / "note-neta" / "logs" / "x_search_cost.csv"
CACHE_TTL = 3600  # 秒。同条件の再実行はこの間キャッシュを返す（API課金なし）


def log_cost(a, kws, n_req, n_posts, price, cached):
    new = not COST_LOG.exists()
    COST_LOG.parent.mkdir(parents=True, exist_ok=True)
    with COST_LOG.open("a", encoding="utf-8") as f:
        if new:
            f.write("datetime_utc,range,keywords,requests,posts,usd,cached\n")
        rng = f"{a.days}d" if a.days else f"{a.hours}h"
        f.write(f"{dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')},{rng},\"{'|'.join(kws)}\",{n_req},{n_posts},{price:.3f},{int(cached)}\n")


def token():
    t = os.getenv("X_BEARER_TOKEN", "").strip()
    if t:
        return t
    for p in (ROOT / ".env", ROOT / "xmcp" / ".env"):
        if p.exists():
            for line in p.read_text(encoding="utf-8").splitlines():
                m = re.match(r"\s*X_BEARER_TOKEN\s*=\s*(.*)", line)
                if m and m.group(1).strip().strip("\"'"):
                    return m.group(1).strip().strip("\"'")
    return ""


def keywords():
    md = (ROOT / "bots" / "note-neta" / "knowledge.md").read_text(encoding="utf-8")
    return re.findall(r"^\d+\. `([^`]+)`", md, re.M)


def used():
    p = ROOT / "bots" / "note-neta" / "used.txt"
    return set(re.findall(r"/status/(\d+)", p.read_text(encoding="utf-8"))) if p.exists() else set()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=int, default=24)
    ap.add_argument("--kw", action="append")
    ap.add_argument("--max", type=int, default=100)
    ap.add_argument("--days", type=int, help="日数で指定（--hours より優先。7日超は --archive 必須）")
    ap.add_argument("--archive", action="store_true", help="全期間検索（/search/all）を使う。7日より前を探すとき")
    ap.add_argument("--no-cache", action="store_true", help="キャッシュを使わず必ずAPIを叩く")
    ap.add_argument("--with-users", action="store_true", help="投稿者名も取得（User Read $0.010/件が加算される。既定は取得しない）")
    ap.add_argument("--ask", action="store_true", help="検索語に疑問語を足して絞る")
    ap.add_argument("--replies-of", action="append", help="この投稿ID/URLのリプ・引用を取得（複数可）")
    ap.add_argument("--auto-replies", type=int, default=0, help="検索結果の上位N件のリプ・引用も取得")
    ap.add_argument("--auto-min", type=int, default=30, help="--auto-replies の対象にするいいね数の下限")
    ap.add_argument("--dry-run", action="store_true", help="APIを呼ばず課金ゼロ。想定リクエスト数と想定コストだけ出力し、items は空で返す")
    a = ap.parse_args()
    if a.dry_run:
        kws = a.kw or keywords()
        est = len(kws) * max(10, min(a.max, 100)) * PRICE_POST
        print(f"[dry-run] APIは呼びません。本番なら検索{len(kws)}回 / 最大{len(kws) * max(10, min(a.max, 100))}件 / 最大 ${est:.3f}", file=sys.stderr)
        print(json.dumps({"checked_at": dt.datetime.now(dt.timezone.utc).isoformat(), "dry_run": True, "items": []}, ensure_ascii=False, indent=1))
        return
    tk = token()
    if not tk:
        sys.exit("ERROR: X_BEARER_TOKEN が未設定")
    start = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=a.days * 24 if a.days else a.hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
    kws = a.kw or keywords()
    key = hashlib.md5(json.dumps([kws, a.hours, a.days, a.archive, a.with_users, a.max, a.ask, a.replies_of, a.auto_replies, a.auto_min], ensure_ascii=False).encode()).hexdigest()[:12]
    cf = CACHE_DIR / f"{key}.json"
    if not a.no_cache and cf.exists() and time.time() - cf.stat().st_mtime < CACHE_TTL:
        print("[cost] キャッシュ使用 / 追加課金 $0.000", file=sys.stderr)
        log_cost(a, kws, 0, 0, 0.0, True)
        sys.stdout.write(cf.read_text(encoding="utf-8"))
        return
    skip = used()
    out, seen, n_posts, n_req = [], set(), 0, 0
    users_seen = set()
    ASK = " (なぜ OR どうやって OR 分からない OR わからない OR 知りたい OR 仕組み)"
    hdr = {"Authorization": f"Bearer {tk}"}
    base_params = {"start_time": start, "max_results": max(10, min(a.max, 100)),
                   "tweet.fields": "created_at,public_metrics,author_id,note_tweet,conversation_id"}
    if a.with_users:
        base_params.update({"expansions": "author_id", "user.fields": "username"})

    def run(label, url, params, parent=None):
        nonlocal n_posts, n_req
        r = requests.get(url, headers=hdr, timeout=30, params=params)
        n_req += 1
        if r.status_code != 200:
            print(f"WARN {label}: {r.status_code} {r.text[:200]}", file=sys.stderr)
            return
        j = r.json()
        users_seen.update(u["id"] for u in j.get("includes", {}).get("users", []))
        users = {u["id"]: u["username"] for u in j.get("includes", {}).get("users", [])}
        n_posts += len(j.get("data", []))
        for t in j.get("data", []):
            m = t["public_metrics"]
            tid = t["id"]
            if tid in seen or tid in skip or tid == parent:
                continue
            seen.add(tid)
            item = {"url": f"https://x.com/{users.get(t['author_id'], 'i')}/status/{tid}", "created_at": t["created_at"], "keyword": label,
                    "likes": m["like_count"], "replies": m["reply_count"],
                    "quotes": m["quote_count"], "bookmarks": m.get("bookmark_count"),
                    "impressions": m.get("impression_count"),
                    "text": ((t.get("note_tweet") or {}).get("text") or t["text"])[:200]}
            if parent:
                item["parent"] = parent
            out.append(item)

    def tid_of(x):
        m = re.search(r"(\d{8,})", x)
        return m.group(1) if m else None

    search_url = API.replace("/recent", "/all") if a.archive else API

    def run_replies(pid):
        # リプ（同じ会話）
        run(f"reply:{pid}", search_url, {**base_params, "query": f"conversation_id:{pid} -is:retweet -from:{SELF}"}, parent=pid)
        # 引用
        qp = {k: v for k, v in base_params.items() if k != "start_time"}
        run(f"quote:{pid}", f"https://api.x.com/2/tweets/{pid}/quote_tweets", {**qp, "exclude": "retweets"}, parent=pid)

    for kw in kws:
        run(kw, search_url, {**base_params, "query": f"{kw}{ASK if a.ask else ''} -is:retweet -from:{SELF} lang:ja"})
    targets = [tid_of(x) for x in (a.replies_of or []) if tid_of(x)]
    if a.auto_replies:
        cand = [o for o in out if not o.get("parent") and o["likes"] >= a.auto_min and (o["replies"] + o["quotes"]) > 0]
        cand.sort(key=lambda o: o["likes"], reverse=True)
        targets += [tid_of(o["url"]) for o in cand[:a.auto_replies]]
    for pid in dict.fromkeys(targets):
        run_replies(pid)
    out.sort(key=lambda x: (x["likes"], x["bookmarks"] or 0), reverse=True)
    price = n_posts * PRICE_POST + (len(users_seen) * PRICE_USER if a.with_users else 0)
    print(f"[cost] 検索{n_req}回 / 取得{n_posts}件 / 推定 ${price:.3f}", file=sys.stderr)
    log_cost(a, kws, n_req, n_posts, price, False)
    body = json.dumps({"checked_at": dt.datetime.now(dt.timezone.utc).isoformat(), "items": out}, ensure_ascii=False, indent=1)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cf.write_text(body, encoding="utf-8")
    sys.stdout.write(body)


if __name__ == "__main__":
    main()
