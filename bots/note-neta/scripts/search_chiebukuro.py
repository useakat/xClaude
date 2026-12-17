#!/usr/bin/env python3
"""noteネタリサーチ用：Yahoo!知恵袋の質問をキーワード検索し、直近の質問を JSON で出力する（読み取り専用）。

使い方: python3 bots/note-neta/scripts/search_chiebukuro.py --days 2 [--kw "探査機"] [--pages 3] [--detail 10]
  --kw 省略時は bots/note-neta/knowledge.md の検索キーワード8個を使う。
出力: 標準出力に JSON（url / posted_at / answers / views / keyword / title / summary）。基準判定は Claude 側で行う。
  知恵袋に「いいね」相当は一覧に出ないため、回答数(answers)と閲覧数(views)を反応の目安にする。
方式: 検索ページ HTML の window.PROPS から取得（公開ページのみ・認証なし・API課金なし）。
"""
import argparse, json, re, sys, time, datetime as dt
from pathlib import Path
from urllib.parse import quote
import requests

ROOT = Path(__file__).resolve().parents[3]  # リポジトリ直下（bots/note-neta/scripts/ から3つ上）
JST = dt.timezone(dt.timedelta(hours=9))
UA = {"User-Agent": "Mozilla/5.0 (compatible; note-neta-research/1.0)"}


def keywords():
    md = (ROOT / "bots" / "note-neta" / "knowledge.md").read_text(encoding="utf-8")
    return re.findall(r"^\d+\. `([^`]+)`", md, re.M)


def fetch(kw, page):
    url = f"https://chiebukuro.yahoo.co.jp/search?p={quote(kw)}&flg=3&type=list" + (f"&b={(page - 1) * 10 + 1}" if page > 1 else "")
    r = requests.get(url, headers=UA, timeout=30)
    r.raise_for_status()
    i = r.text.index("window.PROPS = ") + len("window.PROPS = ")
    props, _ = json.JSONDecoder().raw_decode(r.text[i:])
    return (props.get("listSearchResults") or {}).get("listContents") or []


def detail(url):
    """質問詳細ページから質問本文・ベストアンサー・お礼を取る（detail.chiebukuro... の許可が必要）。"""
    r = requests.get(url, headers=UA, timeout=30)
    r.raise_for_status()
    i = r.text.index("window.PROPS = ") + len("window.PROPS = ")
    st = json.JSONDecoder().raw_decode(r.text[i:])[0].get("preloadedState") or {}
    q = st.get("question") or {}
    ba = st.get("bestAnswer") or {}
    norm = lambda t: re.sub(r"\s+", " ", (t or "")).strip()
    return {"question_text": norm(q.get("questionText"))[:400],
            "best_answer": norm((ba.get("answerItem") or {}).get("answerText"))[:400],
            "thanks": norm((ba.get("thanks") or {}).get("text"))[:200]}


def strip(s):
    return re.sub(r"</?em>", "", s or "")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=float, default=2, help="この日数以内に投稿された質問だけ残す")
    ap.add_argument("--kw", action="append")
    ap.add_argument("--pages", type=int, default=3, help="キーワードごとに見る検索結果ページ数（1ページ10件）")
    ap.add_argument("--detail", type=int, default=0, help="上位N件（回答数・閲覧数順）の質問詳細（本文・ベストアンサー・お礼）も取る。既定0=取らない")
    a = ap.parse_args()
    since = dt.datetime.now(JST) - dt.timedelta(days=a.days)
    out, seen, n_req = [], set(), 0
    for kw in a.kw or keywords():
        for pg in range(1, a.pages + 1):
            try:
                items = fetch(kw, pg)
            except Exception as e:
                print(f"WARN {kw} p{pg}: {e}", file=sys.stderr)
                break
            n_req += 1
            if not items:
                break
            for it in items:
                try:
                    posted = dt.datetime.strptime(it["datePosted"], "%Y/%m/%d %H:%M").replace(tzinfo=JST)
                except Exception:
                    continue
                cid = it.get("cid")
                if posted < since or cid in seen:
                    continue
                seen.add(cid)
                out.append({"url": it["url"].split("?")[0], "posted_at": posted.isoformat(), "keyword": kw,
                            "answers": it.get("numberAnswers"), "views": it.get("numberViews"),
                            "title": strip(it.get("heading")), "summary": strip(it.get("summary"))})
            time.sleep(1)
    out.sort(key=lambda x: (x["answers"] or 0, x["views"] or 0), reverse=True)
    for x in out[:a.detail]:
        try:
            x.update(detail(x["url"]))
        except Exception as e:
            print(f"WARN detail {x['url']}: {e}", file=sys.stderr)
        n_req += 1
        time.sleep(1)
    print(f"[info] リクエスト{n_req}回 / 該当{len(out)}件（課金なし）", file=sys.stderr)
    json.dump({"checked_at": dt.datetime.now(dt.timezone.utc).isoformat(), "items": out}, sys.stdout, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
