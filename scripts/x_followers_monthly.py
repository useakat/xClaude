#!/usr/bin/env python3
"""x_followers_monthly.py — 自分の X フォロワー全件を月 1 回取得し、差分と Jaccard を計算する。

毎月 1 日に cron（run_x_followers_monthly.sh）から動く。行うこと:

  1. X API（GET /2/users/{id}/followers）で自分のフォロワーを全件取得する
     - ユーザー認証（OAuth 1.0a・投稿と同じキー）で呼ぶ。自分のデータ扱い（Owned Reads）になり
       1 件 $0.001（2026-12-02 に 100 件 = $0.10 で確認）。アプリ用 Bearer だと 1 件 $0.010 になりうる
  2. <保存先>/YYYY-MM_followers.json に保存する
  3. 先月のリストとの差分（新規フォロー・フォロー解除）を YYYY-MM_diff.json に出す
  4. 先月・3 か月前・6 か月前・1 年前のリストとの Jaccard 係数（|A∩B| / |A∪B|、ユーザー ID で比較）を計算し、
     YYYY-MM_diff.json と monthly_stats.csv（1 行 = 1 か月）に残す。比較先のファイルが無い月は空欄
  5. 結果をメールで知らせる（失敗時も）

保存先はリポジトリの外（既定 /root/x-followers）。このリポジトリは GitHub で公開されているので、
フォロワーの一覧（第三者の情報）を git に入れないため。

費用の歯止め: 現在のフォロワー数が --max（既定 20,000）を超えていたら、取得せずに通知だけする。
その月のファイルがすでにあれば取得し直さない（二重課金を防ぐ。取り直すときは --force）。

使い方:
  python3 scripts/x_followers_monthly.py                 # 今月分を取得 → 差分・Jaccard → メール
  python3 scripts/x_followers_monthly.py --no-fetch      # 取得せず、保存済みの今月分で差分・Jaccard だけ計算
  python3 scripts/x_followers_monthly.py --month 2026-12 --no-fetch --no-mail
  python3 scripts/x_followers_monthly.py --force         # 今月分があっても取り直す（課金される）

認証: リポジトリ直下 .env の X_OAUTH_CONSUMER_KEY / X_OAUTH_CONSUMER_SECRET / X_OAUTH_ACCESS_TOKEN /
      X_OAUTH_ACCESS_TOKEN_SECRET。投稿は一切しない（読み取りのみ）。
"""
import argparse
import csv
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
DATA_DIR = os.environ.get("X_FOLLOWERS_DIR", "/root/x-followers")
LOG_PATH = os.path.join(ROOT, "logs", "x_followers_monthly.log")
MAIL_TO = "useakat@gmail.com"
JST = timezone(timedelta(hours=9))

PRICE_PER_USER = 0.001       # Owned Reads の単価（USD）。メールの概算費用に使うだけ
DEFAULT_MAX = 20000          # これを超えるフォロワー数なら取得しない（費用の歯止め）
PAGE_SIZE = 1000             # API の 1 回あたりの上限
MIN_COMPLETE_RATIO = 0.95    # 取得件数がプロフィールのフォロワー数のこの割合を下回ったら「取得不完全」とみなす
USER_FIELDS = ["description", "public_metrics", "created_at", "verified", "verified_type", "protected", "location"]
# Jaccard の比較先: (列名, 何か月前)
JACCARD_SPANS = [("1m", 1), ("3m", 3), ("6m", 6), ("12m", 12)]
SPAN_LABELS = {"1m": "先月", "3m": "3 か月前", "6m": "6 か月前", "12m": "1 年前"}
MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def log(msg: str):
    line = f"[{datetime.now(JST).strftime('%Y-%m-%d %H:%M:%S JST')}] {msg}"
    print(line, flush=True)
    os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def notify(subject: str, body: str, enabled: bool):
    """send_gmail.sh でよーんに通知（失敗しても本処理は止めない）"""
    if not enabled:
        log(f"（メール送信なし）{subject}\n{body}")
        return
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as f:
        f.write(body)
        path = f.name
    try:
        r = subprocess.run(["bash", os.path.join(SCRIPTS, "send_gmail.sh"), "--to", MAIL_TO,
                            "--subject", subject, "--body-file", path],
                           capture_output=True, text=True, cwd=ROOT, timeout=120)
        if r.returncode != 0:
            log(f"⚠ 通知メールを送れませんでした: {(r.stderr or r.stdout).strip()[-300:]}")
    except Exception as e:  # noqa: BLE001
        log(f"⚠ 通知メールを送れませんでした: {e}")
    finally:
        os.unlink(path)


# ---------------- 月の計算・ファイル ----------------

def month_add(ym: str, delta: int) -> str:
    y, m = int(ym[:4]), int(ym[5:7])
    n = y * 12 + (m - 1) + delta
    return f"{n // 12:04d}-{n % 12 + 1:02d}"


def followers_path(ym: str) -> str:
    return os.path.join(DATA_DIR, f"{ym}_followers.json")


def load_followers(ym: str):
    """その月のリスト（ユーザーの dict のリスト）。無ければ None"""
    try:
        with open(followers_path(ym), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return None


def write_private(path: str, text: str):
    """本人だけ読める権限で、途中まで書いたファイルを残さないように書く"""
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    tmp = path + ".tmp"
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


# ---------------- 取得 ----------------

def load_env():
    """リポジトリ直下 .env の X_* を環境変数に入れる（すでにある値は上書きしない）"""
    try:
        with open(os.path.join(ROOT, ".env"), encoding="utf-8") as f:
            for line in f:
                m = re.match(r"\s*(X_[A-Z0-9_]+)\s*=\s*(.*)", line)
                if m:
                    os.environ.setdefault(m.group(1), m.group(2).strip().strip('"').strip("'"))
    except FileNotFoundError:
        pass


def x_client():
    import tweepy  # 取得するときだけ要る（--no-fetch では不要）
    keys = [os.getenv(k) for k in ("X_OAUTH_CONSUMER_KEY", "X_OAUTH_CONSUMER_SECRET",
                                   "X_OAUTH_ACCESS_TOKEN", "X_OAUTH_ACCESS_TOKEN_SECRET")]
    if not all(keys):
        raise RuntimeError(".env に X_OAUTH_* の 4 つのキーがありません")
    return tweepy.Client(consumer_key=keys[0], consumer_secret=keys[1], access_token=keys[2],
                         access_token_secret=keys[3], return_type=dict, wait_on_rate_limit=True)


def fetch_all(client, uid: str, expected: int):
    """フォロワーを全件取得して返す。ページ数は、想定件数から決めた上限で止める（暴走防止）"""
    out, token = [], None
    max_pages = expected // PAGE_SIZE + 3
    for page in range(1, max_pages + 1):
        r = client.get_users_followers(uid, max_results=PAGE_SIZE, pagination_token=token,
                                       user_fields=USER_FIELDS, user_auth=True)
        data = r.get("data") or []
        out += data
        token = (r.get("meta") or {}).get("next_token")
        log(f"  取得 {page} ページ目: {len(data)} 件（累計 {len(out)}）")
        if not token:
            break
    else:
        log(f"⚠ {max_pages} ページで打ち切り（まだ続きがある）")
    # 念のため ID で重複を除く（順序は保つ）
    seen, uniq = set(), []
    for u in out:
        if u["id"] not in seen:
            seen.add(u["id"])
            uniq.append(u)
    return uniq


# ---------------- 差分・Jaccard ----------------

def brief(u: dict) -> dict:
    return {"id": u["id"], "username": u.get("username", ""), "name": u.get("name", ""),
            "followers_count": (u.get("public_metrics") or {}).get("followers_count")}


def jaccard(cur_ids: set, old_ids: set):
    union = len(cur_ids | old_ids)
    inter = len(cur_ids & old_ids)
    return {"jaccard": round(inter / union, 4) if union else None, "common": inter, "union": union,
            "old_total": len(old_ids),
            # 残存率: 比較先のフォロワーのうち、いまもフォローしている割合
            "retention": round(inter / len(old_ids), 4) if old_ids else None}


def analyze(ym: str, current: list) -> dict:
    cur_ids = {u["id"] for u in current}
    res = {"month": ym, "total": len(current), "generated_at": datetime.now(JST).isoformat(timespec="seconds"),
           "diff": None, "jaccard": {}}
    prev_ym = month_add(ym, -1)
    prev = load_followers(prev_ym)
    if prev is not None:
        prev_ids = {u["id"] for u in prev}
        res["diff"] = {"compared_to": prev_ym, "previous_total": len(prev),
                       "new": [brief(u) for u in current if u["id"] not in prev_ids],
                       "unfollowed": [brief(u) for u in prev if u["id"] not in cur_ids]}
    for key, months in JACCARD_SPANS:
        old_ym = month_add(ym, -months)
        old = load_followers(old_ym)
        res["jaccard"][key] = None if old is None else {"compared_to": old_ym, **jaccard(cur_ids, {u["id"] for u in old})}
    return res


def update_stats_csv(res: dict):
    """monthly_stats.csv に 1 行 = 1 か月で残す（同じ月の行は置き換える）"""
    path = os.path.join(DATA_DIR, "monthly_stats.csv")
    header = ["month", "total", "new", "unfollowed"] + [f"{c}_{k}" for k, _ in JACCARD_SPANS for c in ("jaccard", "retention")]
    rows = {}
    try:
        with open(path, encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                rows[r["month"]] = r
    except FileNotFoundError:
        pass
    row = {"month": res["month"], "total": res["total"],
           "new": len(res["diff"]["new"]) if res["diff"] else "",
           "unfollowed": len(res["diff"]["unfollowed"]) if res["diff"] else ""}
    for k, _ in JACCARD_SPANS:
        j = res["jaccard"][k]
        row[f"jaccard_{k}"] = "" if j is None or j["jaccard"] is None else j["jaccard"]
        row[f"retention_{k}"] = "" if j is None or j["retention"] is None else j["retention"]
    rows[res["month"]] = row
    tmp = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding="utf-8", newline="", dir=DATA_DIR)
    with tmp:
        w = csv.DictWriter(tmp, fieldnames=header, extrasaction="ignore")
        w.writeheader()
        for m in sorted(rows):
            w.writerow({h: rows[m].get(h, "") for h in header})
    os.chmod(tmp.name, 0o600)
    os.replace(tmp.name, path)


def report_text(res: dict, fetched: bool) -> str:
    lines = [f"{res['month']} のフォロワー: {res['total']:,} 人"]
    if fetched:
        lines.append(f"取得の概算費用: ${res['total'] * PRICE_PER_USER:.2f}（1 件 ${PRICE_PER_USER}）")
    else:
        lines.append("（今回は取得していません。保存済みのリストで計算）")
    lines.append("")
    d = res["diff"]
    if d:
        lines += [f"■ 先月（{d['compared_to']}・{d['previous_total']:,} 人）との差分",
                  f"  新規フォロー: {len(d['new']):,} 人",
                  f"  フォロー解除: {len(d['unfollowed']):,} 人",
                  f"  純増: {res['total'] - d['previous_total']:+,} 人"]
    else:
        lines.append(f"■ 先月（{month_add(res['month'], -1)}）のリストが無いので、差分は計算していません")
    lines += ["", "■ Jaccard 係数（共通のフォロワー ÷ どちらかにいるフォロワー。1 に近いほど顔ぶれが同じ）"]
    for k, months in JACCARD_SPANS:
        j = res["jaccard"][k]
        label = f"{SPAN_LABELS[k]}（{month_add(res['month'], -months)}）"
        if j is None:
            lines.append(f"  {label}: データなし")
        else:
            ret = "" if j["retention"] is None else f" / 残存率 {j['retention'] * 100:.1f}%"
            lines.append(f"  {label}: {j['jaccard']:.4f}（共通 {j['common']:,} 人{ret}）")
    lines += ["", f"保存先: {DATA_DIR}/{res['month']}_followers.json / {res['month']}_diff.json / monthly_stats.csv"]
    return "\n".join(lines)


# ---------------- main ----------------

def main() -> int:
    ap = argparse.ArgumentParser(description="自分の X フォロワーを全件取得し、差分と Jaccard を計算する")
    ap.add_argument("--month", help="対象の月 YYYY-MM（省略時は今月・JST）")
    ap.add_argument("--no-fetch", action="store_true", help="取得せず、保存済みのリストで差分・Jaccard だけ計算する")
    ap.add_argument("--force", action="store_true", help="その月のファイルがあっても取り直す（課金される）")
    ap.add_argument("--no-mail", action="store_true", help="メールを送らず、内容をログに出すだけ")
    ap.add_argument("--max", type=int, default=DEFAULT_MAX, help=f"この人数を超えていたら取得しない（既定 {DEFAULT_MAX}）")
    args = ap.parse_args()
    mail = not args.no_mail
    this_month = datetime.now(JST).strftime("%Y-%m")
    ym = args.month or this_month
    if not MONTH_RE.match(ym):
        ap.error("--month は YYYY-MM の形で指定してください")

    try:
        current = load_followers(ym)
        fetched = False
        if args.no_fetch or (current is not None and not args.force):
            if current is None:
                raise RuntimeError(f"{followers_path(ym)} がありません（--no-fetch では取得しません）")
            if not args.no_fetch:
                log(f"{ym} のリストはすでにあるので取得しません（取り直すには --force）")
        else:
            if ym != this_month:
                raise RuntimeError(f"取得できるのは今月（{this_month}）の分だけです。過去の月は --no-fetch で計算してください")
            load_env()
            client = x_client()
            me = client.get_me(user_fields=["public_metrics"], user_auth=True)["data"]
            expected = me["public_metrics"]["followers_count"]
            log(f"{ym} の取得を開始（プロフィール上のフォロワー数 {expected:,}）")
            if expected > args.max:
                msg = (f"フォロワー数 {expected:,} 人が上限 {args.max:,} 人を超えているので、取得しませんでした。\n"
                       f"取得する場合の概算費用: ${expected * PRICE_PER_USER:.2f}\n"
                       f"取得するには: python3 scripts/x_followers_monthly.py --max {expected + 1000}")
                log("⚠ " + msg.replace("\n", " / "))
                notify(f"【Xフォロワー月次】{ym} 取得を見送りました（上限超え）", msg, mail)
                return 2
            current = fetch_all(client, me["id"], expected)
            if len(current) < expected * MIN_COMPLETE_RATIO:
                # 途中で切れたリストを正として残すと、来月の差分・Jaccard が狂う。別名で残して失敗にする
                partial = followers_path(ym) + ".partial"
                write_private(partial, json.dumps(current, ensure_ascii=False, indent=1))
                raise RuntimeError(f"取得が不完全です（{len(current):,} / {expected:,} 件）。{partial} に残しました")
            write_private(followers_path(ym), json.dumps(current, ensure_ascii=False, indent=1))
            fetched = True
            log(f"保存: {followers_path(ym)}（{len(current):,} 件）")

        res = analyze(ym, current)
        write_private(os.path.join(DATA_DIR, f"{ym}_diff.json"), json.dumps(res, ensure_ascii=False, indent=1))
        update_stats_csv(res)
        body = report_text(res, fetched)
        log("集計: " + " / ".join(ln.strip() for ln in body.split("\n") if ln.strip()))
        notify(f"【Xフォロワー月次】{ym} {res['total']:,} 人", body, mail)
        return 0
    except Exception as e:  # noqa: BLE001
        log(f"❌ 失敗: {type(e).__name__}: {e}")
        notify(f"【Xフォロワー月次】{ym} 失敗", f"x_followers_monthly.py が失敗しました。\n\n{type(e).__name__}: {str(e)[:800]}\n\n"
               f"ログ: {LOG_PATH}", mail)
        return 1


if __name__ == "__main__":
    sys.exit(main())
