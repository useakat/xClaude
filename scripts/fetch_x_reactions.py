#!/usr/bin/env python3
"""
特定の X ポストへのリプライと引用リポストを X API で取得し、CSV に書き出す。

使い方:
  python3 scripts/fetch_x_reactions.py <ポストURL または tweet_id> --estimate
  python3 scripts/fetch_x_reactions.py <ポストURL または tweet_id> [--with-users] [--include-own]
                                       [--max-posts 1500] [--out PATH]
  python3 scripts/fetch_x_reactions.py <ポストURL または tweet_id> --resume [--max-posts 1500]

取得対象:
  - リプライ: 元ポストの会話ツリー全体（元ポストへの直接リプ＋ツリー内の返信）
  - 引用リポスト: 元ポストを直接引用した投稿

課金（X API 従量課金・返却1件ごと）を抑えるための既定動作:
  - 検索条件に常に -is:retweet を付ける（「引用リポストのリツイート」を拾わない）
  - 元ポストの投稿者本人の投稿は検索条件で除外する（--include-own で含める）
  - 投稿者情報（アカウントID・アカウント名）は取得しない（--with-users で取得。1人 $0.010 加算）
  - --max-posts（既定 1500 件・1回の実行で新たに読む件数）に達したら止める
    （ページ単位で判定するため、最大 99 件まで超過することがある）
  - 途中でエラー（上限到達の 403 など）になっても、取得済みの分は CSV に書き出す

続きからの再開:
  - 1ページ取得するごとに logs/fetch_x_reactions_state/<tweet_id>.json に途中経過を保存する
  - 途中で止まった後に --resume を付けて実行すると、完了済みの工程（リプライ／引用）は飛ばし、
    途中だった工程は「取得済みの最も古い投稿より前」だけを検索する（検索結果は新しい順に返るため）
  - --with-users / --include-own は最初の実行の指定を引き継ぐ（再開時の指定は無視）
  - 未完了の状態ファイルがあるのに --resume なしで実行すると止まる。最初から取り直すなら --fresh
  - 全件取得が完了したら、状態ファイルは自動で削除する（未完了のときは再開用に残す）

出力:
  outputs/x-reactions/<tweet_id>_reactions.csv（既存なら _v2, _v3 ...）
  標準出力の最終行に JSON サマリー（件数・概算費用・完了/未完了）

認証: リポジトリ直下 .env の X_BEARER_TOKEN（無ければ xmcp/.env）
終了コード: 0=完了 / 2=途中で停止（未取得あり） / 1=エラー
"""

import argparse
import csv
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

REPO_ROOT = Path(__file__).resolve().parent.parent
API = "https://api.x.com/2"
JST = timezone(timedelta(hours=9))
PRICE_POST = 0.005   # Posts: Read（1件あたり・USD）
PRICE_USER = 0.010   # User: Read（1件あたり・USD）
OUT_DIR = REPO_ROOT / "outputs" / "x-reactions"
STATE_DIR = REPO_ROOT / "logs" / "fetch_x_reactions_state"

TYPE_REPLY_DIRECT = "リプライ（直接）"
TYPE_REPLY_TREE = "リプライ（ツリー内の返信）"
TYPE_QUOTE = "引用リポスト"


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def load_token() -> str:
    token = os.getenv("X_BEARER_TOKEN", "").strip()
    if token:
        return token
    for env_path in (REPO_ROOT / ".env", REPO_ROOT / "xmcp" / ".env"):
        if not env_path.exists():
            continue
        for line in env_path.read_text(encoding="utf-8").splitlines():
            m = re.match(r"\s*X_BEARER_TOKEN\s*=\s*(.*)", line)
            if m and m.group(1).strip().strip("\"'"):
                return m.group(1).strip().strip("\"'")
    return ""


def extract_tweet_id(target: str) -> str:
    m = re.search(r"/status/(\d{15,25})", target)
    if m:
        return m.group(1)
    m = re.fullmatch(r"\d{15,25}", target.strip())
    return m.group(0) if m else ""


def full_text(t: dict) -> str:
    return (t.get("note_tweet") or {}).get("text") or t.get("text", "")


def refs(t: dict, ref_type: str) -> set:
    return {r["id"] for r in t.get("referenced_tweets", []) if r["type"] == ref_type}


def get_original(headers: dict, tweet_id: str) -> dict:
    r = requests.get(
        f"{API}/tweets/{tweet_id}", headers=headers, timeout=30,
        params={"tweet.fields": "created_at,public_metrics,author_id,note_tweet"},
    )
    if r.status_code != 200:
        raise RuntimeError(f"元ポスト取得失敗 {r.status_code}: {r.text[:300]}")
    data = r.json().get("data")
    if not data:
        raise RuntimeError(f"元ポストが見つかりません: {r.text[:300]}")
    return data


def iso_z(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_ts(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def search_all(headers: dict, query: str, start_time: str, with_users: bool, budget: int,
               label: str, phase: dict, users: dict, save) -> int:
    """search/all を新規 budget 件まで取得し、phase["tweets"] に追記する。

    phase["status"]: complete / budget / error。phase に取得済みがあれば、その最古より前だけを検索する（再開）。
    1ページごとに save() を呼ぶ。戻り値: この呼び出しで API から返った投稿数（課金対象）。
    """
    seen = {t["id"] for t in phase["tweets"]}
    end_time = None
    if phase["tweets"]:
        oldest = min(parse_ts(t["created_at"]) for t in phase["tweets"])
        end_time = iso_z(oldest + timedelta(seconds=1))  # 同じ秒の取りこぼしを防ぐ（重複は ID で除去）
        log(f"  [{label}] 再開: 取得済み {len(phase['tweets'])} 件、{end_time} より前を検索")
    read, token = 0, None
    phase["status"] = "error"  # 途中で落ちても未完了として残す
    while True:
        if read >= budget:
            phase["status"] = "budget"
            break
        params = {
            "query": query,
            "start_time": start_time,
            # 常に 100 件で取得する。小さい値にすると検索結果が間引かれ、取りこぼしが出る
            # （2026-11-29 検証: 10 件指定の2ページで、範囲内の 24 件が返らなかった。100 件指定では欠落なし）
            "max_results": 100,
            "tweet.fields": "created_at,public_metrics,author_id,referenced_tweets,note_tweet",
        }
        if end_time:
            params["end_time"] = end_time
        if with_users:
            params["expansions"] = "author_id"
            params["user.fields"] = "username,name"
        if token:
            params["next_token"] = token
        try:
            r = requests.get(f"{API}/tweets/search/all", headers=headers, params=params, timeout=60)
        except requests.RequestException as e:
            log(f"  [{label}] 通信エラー: {e}")
            break
        if r.status_code == 429:
            log(f"  [{label}] レート制限。20秒待機")
            time.sleep(20)
            continue
        if r.status_code != 200:
            log(f"  [{label}] ERROR {r.status_code}: {r.text[:300]}")
            break
        j = r.json()
        page = j.get("data", [])
        read += len(page)
        for t in page:
            if t["id"] not in seen:
                seen.add(t["id"])
                phase["tweets"].append(t)
        for u in j.get("includes", {}).get("users", []):
            users[u["id"]] = u
        token = j.get("meta", {}).get("next_token")
        if not token:
            phase["status"] = "complete"
        save()
        log(f"  [{label}] 累計 {len(phase['tweets'])} 件")
        if not token:
            break
        time.sleep(1.1)  # search/all は 1 リクエスト/秒
    save()
    return read


def build_rows(tweet_id: str, own_id: str, replies: list, quotes: list, users: dict, include_own: bool) -> list:
    items = {}
    for t in quotes:
        if tweet_id in refs(t, "quoted"):
            items[t["id"]] = (TYPE_QUOTE, t)
    for t in replies:
        if t["id"] == tweet_id or not refs(t, "replied_to"):
            continue
        kind = TYPE_REPLY_DIRECT if tweet_id in refs(t, "replied_to") else TYPE_REPLY_TREE
        items[t["id"]] = (kind, t)

    rows = []
    for kind, t in items.values():
        is_own = t.get("author_id") == own_id
        if is_own and not include_own:
            continue
        u = users.get(t.get("author_id"), {})
        m = t.get("public_metrics", {})
        dt = datetime.fromisoformat(t["created_at"].replace("Z", "+00:00")).astimezone(JST)
        username = u.get("username", "")
        row = [
            kind,
            dt.strftime("%Y/%m/%d %H:%M:%S"),
            f"@{username}" if username else "",
            u.get("name", ""),
            full_text(t),
            m.get("like_count", ""),
            m.get("retweet_count", ""),
            m.get("reply_count", ""),
            m.get("quote_count", ""),
            m.get("impression_count", ""),
            f"https://x.com/{username or 'i'}/status/{t['id']}",
        ]
        if include_own:
            row.insert(4, "本人" if is_own else "")
        rows.append(row)
    # リプライ → 引用リポストの順、各グループ内は古い順
    rows.sort(key=lambda r: (r[0] == TYPE_QUOTE, r[1]))
    return rows


def resolve_out_path(tweet_id: str, out: str) -> Path:
    if out:
        base = Path(out)
    else:
        base = OUT_DIR / f"{tweet_id}_reactions.csv"
    if not base.exists():
        return base
    n = 2
    while True:
        cand = base.with_name(f"{base.stem}_v{n}{base.suffix}")
        if not cand.exists():
            return cand
        n += 1


def write_csv(path: Path, rows: list, include_own: bool) -> None:
    header = ["種類", "投稿日時(JST)", "アカウントID", "アカウント名", "本文",
              "いいね", "リポスト", "リプライ", "引用", "インプレッション", "URL"]
    if include_own:
        header.insert(4, "投稿者")
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def main() -> int:
    ap = argparse.ArgumentParser(description="X ポストのリプライ・引用リポストを CSV に取得")
    ap.add_argument("target", help="ポスト URL または tweet_id")
    ap.add_argument("--estimate", action="store_true", help="元ポストだけ読んで概算費用を表示（取得はしない）")
    ap.add_argument("--with-users", action="store_true", help="アカウントID・アカウント名も取得（1人 $0.010 加算）")
    ap.add_argument("--include-own", action="store_true", help="元ポスト投稿者本人の投稿も含める")
    ap.add_argument("--max-posts", type=int, default=1500, help="この実行で新たに読む投稿数の上限（既定 1500）")
    ap.add_argument("--resume", action="store_true", help="途中で止まった取得を続きから再開する")
    ap.add_argument("--fresh", action="store_true", help="未完了の状態ファイルを無視して最初から取り直す")
    ap.add_argument("--state-dir", default=str(STATE_DIR), help="途中経過の保存先ディレクトリ")
    ap.add_argument("--out", default="", help="出力 CSV パス（既定 outputs/x-reactions/<id>_reactions.csv）")
    args = ap.parse_args()

    tweet_id = extract_tweet_id(args.target)
    if not tweet_id:
        log("ERROR: ポスト URL または tweet_id を指定してください")
        return 1
    token = load_token()
    if not token:
        log("ERROR: X_BEARER_TOKEN が未設定（.env を確認）")
        return 1
    headers = {"Authorization": f"Bearer {token}"}

    try:
        orig = get_original(headers, tweet_id)
    except RuntimeError as e:
        log(f"ERROR: {e}")
        return 1
    own_id = orig["author_id"]
    pm = orig.get("public_metrics", {})
    shown = pm.get("reply_count", 0) + pm.get("quote_count", 0)
    per_item = PRICE_POST + (PRICE_USER if args.with_users else 0)

    if args.estimate:
        # 表示数は実際の取得件数より少ないことがある（ツリー内の返信は reply_count に含まれない等）ため、2倍を上振れ目安にする
        print(json.dumps({
            "tweet_id": tweet_id,
            "created_at": orig.get("created_at"),
            "text_head": full_text(orig)[:60],
            "reply_count": pm.get("reply_count", 0),
            "quote_count": pm.get("quote_count", 0),
            "with_users": args.with_users,
            "estimate_usd": round(shown * per_item, 2),
            "estimate_usd_upper": round(shown * 2 * per_item, 2),
        }, ensure_ascii=False))
        return 0

    state_path = Path(args.state_dir) / f"{tweet_id}.json"
    state = None
    if state_path.exists() and not args.fresh:
        state = json.loads(state_path.read_text(encoding="utf-8"))
        unfinished = any(p["status"] != "complete" for p in state["phases"].values())
        if args.resume:
            if not unfinished:
                log("この取得は完了済みです。再開する続きはありません（取り直すなら --fresh）")
                return 1
        elif unfinished:
            log(f"ERROR: 未完了の取得があります（{state_path}）。続きからなら --resume、最初から取り直すなら --fresh")
            return 1
        else:
            state = None  # 完了済みの古い状態は使わず、新規に取得する
    elif args.resume:
        log(f"ERROR: 再開できる状態ファイルがありません（{state_path}）")
        return 1

    if state is None:
        state = {
            "tweet_id": tweet_id,
            "with_users": args.with_users,
            "include_own": args.include_own,
            "phases": {"replies": {"status": "pending", "tweets": []},
                       "quotes": {"status": "pending", "tweets": []}},
            "users": {},
        }
    with_users, include_own = state["with_users"], state["include_own"]
    phases, users = state["phases"], state["users"]

    def save() -> None:
        state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        tmp.replace(state_path)

    start_time = iso_z(parse_ts(orig["created_at"]) - timedelta(seconds=1))
    own_filter = "" if include_own else f" -from:{own_id}"
    queries = {
        "replies": ("リプライ", f"conversation_id:{tweet_id} -is:retweet{own_filter}"),
        "quotes": ("引用", f"quotes_of_tweet_id:{tweet_id} -is:retweet{own_filter}"),
    }

    log(f"対象: {tweet_id}（表示上 リプライ {pm.get('reply_count', 0)} / 引用 {pm.get('quote_count', 0)}）")
    read = 0
    users_before = len(users)
    try:
        for key, (label, query) in queries.items():
            if phases[key]["status"] == "complete":
                continue
            read += search_all(headers, query, start_time, with_users, args.max_posts - read,
                               label, phases[key], users, save)
            if phases[key]["status"] != "complete":
                break
    except KeyboardInterrupt:
        log("中断されました。取得済みの分を書き出します")
        save()

    rows = build_rows(tweet_id, own_id, phases["replies"]["tweets"], phases["quotes"]["tweets"], users, include_own)
    out_path = resolve_out_path(tweet_id, args.out)
    write_csv(out_path, rows, include_own)

    read_posts = 1 + read
    read_users = len(users) - users_before
    complete = all(p["status"] == "complete" for p in phases.values())
    counts = {k: sum(1 for r in rows if r[0] == k) for k in (TYPE_REPLY_DIRECT, TYPE_REPLY_TREE, TYPE_QUOTE)}
    if complete:
        # 全件取得できたら途中経過は不要なので削除する（CSV は書き出し済み）
        state_path.unlink(missing_ok=True)
        try:
            state_path.parent.rmdir()  # 空になった場合だけ消える
        except OSError:
            pass
        log("全件取得が完了しました（状態ファイルは削除済み）")
    else:
        log("未取得があります。続きは --resume で取得できます")
    print(json.dumps({
        "tweet_id": tweet_id,
        "csv": str(out_path),
        "rows": len(rows),
        "counts": counts,
        "complete": complete,
        "resumed": args.resume,
        "status": {k: p["status"] for k, p in phases.items()},
        "read_posts": read_posts,
        "read_users": read_users,
        "cost_usd_approx": round(read_posts * PRICE_POST + read_users * PRICE_USER, 2),
        "state": None if complete else str(state_path),
    }, ensure_ascii=False))
    return 0 if complete else 2


if __name__ == "__main__":
    sys.exit(main())
