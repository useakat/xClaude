#!/usr/bin/env python3
"""月ごとの X 投稿インプレッションの差の検定（/reporter-monthly-ops 用）。

手順書: docs/workflows/x-imp-monthly-test.md
対象月と前月の通常ポスト（リプライ・引用RT を除く、投稿後 7 日以上）について、
  1. 型の構成（what_id ごとの本数）
  2. 普段の水準: log10(IMP) を「普段」と「拡散」の 2 つの正規分布の混合で表し、拡散側の形を
     全期間のデータで固定したうえで、普段の中心・普段の幅・拡散の割合が月で違うかを
     尤度比検定（p 値は月ラベルの並べ替え）で調べる。A = 全ての型、B = 型ごと（両月 MIN_TYPE_N 本以上）
  3. 拡散の出やすさ: 1 万超の本数・割合（Wilson 区間）と Fisher の正確検定
を出す。月の合計や 1 本あたり平均は比べない（数本のバズで決まり、検定にならないため）。

Usage:
  python3 x_imp_monthly_test.py --month 2026-11            # 人間可読
  python3 x_imp_monthly_test.py --month 2026-11 --json     # JSON（スキルが読む）
  python3 x_imp_monthly_test.py --month 2026-11 --as-of 2026-12-03
  python3 x_imp_monthly_test.py --month 2026-11 --cache-dir DIR
      # DIR/outputs.json, xposts.json（sheets_values.py get の出力）を使う

- 認証は sheets_values.py と同じ（GOOGLE_SERVICE_ACCOUNT_KEY か gcp/ の鍵）。読み取り専用
- 標準ライブラリだけで動く（routine でも numpy / scipy に頼らない）
- 乱数の種は固定。同じデータなら同じ結果になる
"""

import argparse
import html
import json
import math
import os
import random
import re
import sys
from collections import Counter
from datetime import date, datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

SS2 = "1LerdRNS7dwPXhjunDY4Z4u7g7LWkQqABsat3_LBeIGc"  # outputs
SS3 = "1_0317hOqbgGfcSZQ9D9-JlwgqvKxzQuRaw08U-5nw0c"  # X投稿一覧
JST = timezone(timedelta(hours=9))
KINDS = ("通常ポスト", "通常ツイート")   # リプライ・引用RT は対象外
MATURE_DAYS = 7          # 投稿後この日数たっていない投稿は除く（IMP が伸び切っていない）
SPREAD_THRESHOLD = 10000  # 「拡散」の目安（1 万超）
MIN_STAGE_N = 10         # A（全ての型）を行う最小本数（各月）
MIN_TYPE_N = 15          # B（型ごと）を行う最小本数（各月）
MIN_SHAPE_N = 40         # 型ごとの拡散側の形を決める最小本数（全期間）。足りなければ全ての型の形を使う
ALPHA = 0.10             # 「上がった／下がった」と判定する有意水準
N_PERM = 1000            # 並べ替えの回数
UNRECORDED = "未記録"
SD_FLOOR = 0.05
SQRT2PI = math.sqrt(2 * math.pi)


# ---------------------------------------------------------------- loading
def load_sheets(cache_dir=None):
    if cache_dir:
        def rd(name):
            with open(os.path.join(cache_dir, name), encoding="utf-8") as f:
                return json.load(f)["values"]
        return rd("outputs.json"), rd("xposts.json")
    from sheets_values import get_client, open_with_retry  # noqa: E402
    client = get_client()
    outputs = open_with_retry(client, SS2).worksheet("outputs").get_all_values()
    xposts = open_with_retry(client, SS3).worksheet("X投稿一覧").get_all_values()
    return outputs, xposts


def tweet_id(url):
    m = re.search(r"status/(\d+)", url or "")
    return m.group(1) if m else None


def parse_dt(s):
    s = (s or "").strip()
    for f in ("%Y/%m/%d %H:%M:%S", "%Y/%m/%d %H:%M", "%Y/%m/%d", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, f)
        except ValueError:
            pass
    return None


def to_int(s):
    try:
        return int(float(str(s).replace(",", "").strip()))
    except (ValueError, TypeError):
        return None


def base_type(t):
    """リライト（W001r・W003r・z01r など）は元投稿の型に分類する"""
    return t[:-1] if t.endswith("r") and len(t) > 1 and t != UNRECORDED else t


def load_posts(outputs, xposts, as_of):
    """通常ポストの一覧 [{date, imp, L, type, head, url}] と、成熟前で除いた投稿の日付一覧"""
    what = {}
    for r in outputs[1:]:
        if len(r) >= 3 and r[2].strip():
            tid = tweet_id(r[1])
            if tid:
                what[tid] = r[2].strip()
    h = xposts[0]
    col = {n: i for i, n in enumerate(h)}
    need = [col["投稿日時"], col["ポストURL"], col["ポスト本文"], col["ポスト種類"], col["インプレッション"]]
    cutoff = as_of - timedelta(days=MATURE_DAYS)
    posts, immature = [], []
    for r in xposts[1:]:
        if len(r) <= max(need) or r[col["ポスト種類"]] not in KINDS:
            continue
        dt = parse_dt(r[col["投稿日時"]])
        imp = to_int(r[col["インプレッション"]])
        tid = tweet_id(r[col["ポストURL"]])
        if not dt or not tid or not imp or imp <= 0:
            continue
        if dt.date() > cutoff:
            immature.append(dt.date())
            continue
        posts.append({"date": dt.date(), "imp": imp, "L": math.log10(imp), "type": base_type(what.get(tid, UNRECORDED)),
                      "head": r[col["ポスト本文"]].replace("\n", " ")[:30], "url": f"https://x.com/i/web/status/{tid}"})
    posts.sort(key=lambda p: p["date"])
    return posts, immature


# ---------------------------------------------------------------- mixture
def npdf(x, mu, sd):
    z = (x - mu) / sd
    return math.exp(-0.5 * z * z) / (sd * SQRT2PI)


def quantile(xs, q):
    s = sorted(xs)
    if not s:
        return None
    i = q * (len(s) - 1)
    lo = int(math.floor(i))
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (i - lo)


def fit_free(L):
    """全期間用: 2 成分の混合を EM で当てる。返り値 dict(w, mu1, sd1, mu2, sd2, ll)（成分 2 が拡散側）"""
    best = None
    for q1, q2 in ((0.25, 0.85), (0.35, 0.90), (0.20, 0.75), (0.40, 0.95)):
        mu1, mu2 = quantile(L, q1), quantile(L, q2)
        sd1, sd2, w = 0.3, 0.6, 0.3
        ll_prev = None
        for _ in range(500):
            r = []
            ll = 0.0
            for x in L:
                a = (1 - w) * npdf(x, mu1, sd1)
                b = w * npdf(x, mu2, sd2)
                t = a + b + 1e-300
                r.append(b / t)
                ll += math.log(t)
            s2 = sum(r)
            s1 = len(L) - s2
            if s1 < 1e-9 or s2 < 1e-9:
                break
            w = s2 / len(L)
            mu1 = sum((1 - ri) * x for ri, x in zip(r, L)) / s1
            mu2 = sum(ri * x for ri, x in zip(r, L)) / s2
            sd1 = max(math.sqrt(sum((1 - ri) * (x - mu1) ** 2 for ri, x in zip(r, L)) / s1), 0.08)
            sd2 = max(math.sqrt(sum(ri * (x - mu2) ** 2 for ri, x in zip(r, L)) / s2), 0.08)
            if ll_prev is not None and abs(ll - ll_prev) < 1e-8:
                break
            ll_prev = ll
        if mu1 > mu2:
            mu1, mu2, sd1, sd2, w = mu2, mu1, sd2, sd1, 1 - w
        if best is None or ll > best["ll"]:
            best = {"w": w, "mu1": mu1, "sd1": sd1, "mu2": mu2, "sd2": sd2, "ll": ll}
    return best


def fit_months(L, g, f2, dmu, dsd, dpi, iters=300):
    """拡散側を固定した混合を 2 か月に当てる。g は 0=前月 / 1=当月、f2 は各点の拡散側の密度（固定）。
    dmu / dsd / dpi が True の要素は月ごとに別の値を持つ。返り値 (対数尤度, mu[2], sd[2], pi[2])"""
    n = len(L)
    idx = ([i for i in range(n) if g[i] == 0], [i for i in range(n) if g[i] == 1])
    allv = sorted(L)
    med = allv[n // 2]
    mu = [med, med]
    sd = [0.25, 0.25]
    pi = [0.2, 0.2]
    if dmu:
        for k in (0, 1):
            s = sorted(L[i] for i in idx[k])
            mu[k] = s[len(s) // 2]
    ll_prev = None
    ll = 0.0
    for _ in range(iters):
        u = [0.0] * n   # 普段である確率
        ll = 0.0
        for i in range(n):
            k = g[i]
            a = (1 - pi[k]) * npdf(L[i], mu[k], sd[k])
            b = pi[k] * f2[i]
            t = a + b + 1e-300
            u[i] = a / t
            ll += math.log(t)
        if ll_prev is not None and abs(ll - ll_prev) < 1e-7:
            break
        ll_prev = ll
        su = [sum(u[i] for i in idx[0]), sum(u[i] for i in idx[1])]
        if dpi:
            pi = [min(max(1 - su[k] / max(len(idx[k]), 1), 1e-4), 0.95) for k in (0, 1)]
        else:
            p = min(max(1 - (su[0] + su[1]) / n, 1e-4), 0.95)
            pi = [p, p]
        if dmu:
            mu = [sum(u[i] * L[i] for i in idx[k]) / max(su[k], 1e-9) for k in (0, 1)]
        else:
            m = sum(u[i] * L[i] for i in range(n)) / max(su[0] + su[1], 1e-9)
            mu = [m, m]
        ss = [sum(u[i] * (L[i] - mu[k]) ** 2 for i in idx[k]) for k in (0, 1)]
        if dsd:
            sd = [max(math.sqrt(ss[k] / max(su[k], 1e-9)), SD_FLOOR) for k in (0, 1)]
        else:
            s = max(math.sqrt((ss[0] + ss[1]) / max(su[0] + su[1], 1e-9)), SD_FLOOR)
            sd = [s, s]
    return ll, mu, sd, pi


def chi2_sf1(x):
    return math.erfc(math.sqrt(max(x, 0.0) / 2))


def lr_tests(prev_L, cur_L, shape, rng):
    """普段の中心・幅・拡散の割合について、月で違うかの尤度比検定（p は並べ替え）"""
    L = list(prev_L) + list(cur_L)
    g = [0] * len(prev_L) + [1] * len(cur_L)
    f2 = [npdf(x, shape["mu2"], shape["sd2"]) for x in L]
    alts = {"center": (True, False, False), "width": (False, True, False), "share": (False, False, True)}

    def lrs(gg):
        ll0 = fit_months(L, gg, f2, False, False, False)[0]
        out = {}
        fits = {}
        for k, a in alts.items():
            fits[k] = fit_months(L, gg, f2, *a)
            out[k] = max(0.0, 2 * (fits[k][0] - ll0))
        return out, fits

    obs, fits = lrs(g)
    shared = fit_months(L, g, f2, False, False, False)
    cnt = {k: 0 for k in alts}
    gp = g[:]
    for _ in range(N_PERM):
        rng.shuffle(gp)
        lp, _f = lrs(gp)
        for k in alts:
            if lp[k] >= obs[k] - 1e-9:
                cnt[k] += 1
    res = {"shared": {"center": round(10 ** shared[1][0]), "width": round(shared[2][0], 3), "share": round(shared[3][0], 3)}}
    for k in alts:
        _ll, mu, sd, pi = fits[k]
        if k == "center":
            pv, cv = 10 ** mu[0], 10 ** mu[1]
            est = {"prev": round(pv), "cur": round(cv), "ratio": round(cv / pv, 3) if pv else None}
        elif k == "width":
            est = {"prev": round(sd[0], 3), "cur": round(sd[1], 3)}
        else:
            est = {"prev": round(pi[0], 3), "cur": round(pi[1], 3)}
        p = (cnt[k] + 1) / (N_PERM + 1)
        est.update({"lr": round(obs[k], 2), "p_perm": round(p, 4), "p_chi2": round(chi2_sf1(obs[k]), 4),
                    "significant": p < ALPHA})
        res[k] = est
    return res


# ---------------------------------------------------------------- simple checks
def geo_check(prev, cur, rng):
    """検算: 1 万未満の投稿の幾何平均の比（当月 ÷ 前月）。区間はブートストラップ、p は並べ替え"""
    a = [p["L"] for p in prev if p["imp"] < SPREAD_THRESHOLD]
    b = [p["L"] for p in cur if p["imp"] < SPREAD_THRESHOLD]
    if len(a) < 3 or len(b) < 3:
        return None
    ma, mb = sum(a) / len(a), sum(b) / len(b)
    obs = mb - ma
    al = a + b
    c = 0
    B = 5000
    for _ in range(B):
        rng.shuffle(al)
        d = sum(al[len(a):]) / len(b) - sum(al[:len(a)]) / len(a)
        if abs(d) >= abs(obs) - 1e-12:
            c += 1
    bs = []
    for _ in range(2000):
        xa = [a[rng.randrange(len(a))] for _ in a]
        xb = [b[rng.randrange(len(b))] for _ in b]
        bs.append(sum(xb) / len(xb) - sum(xa) / len(xa))
    return {"n_prev": len(a), "n_cur": len(b), "prev": round(10 ** ma), "cur": round(10 ** mb),
            "ratio": round(10 ** obs, 3), "ci95": [round(10 ** quantile(bs, 0.025), 3), round(10 ** quantile(bs, 0.975), 3)],
            "p_perm": round((c + 1) / (B + 1), 4)}


def wilson(k, n, z=1.96):
    if n == 0:
        return [None, None]
    p = k / n
    den = 1 + z * z / n
    mid = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return [round(max(0.0, mid - half), 3), round(min(1.0, mid + half), 3)]


def fisher_two_sided(k1, n1, k2, n2):
    K, N = k1 + k2, n1 + n2
    if N == 0 or n1 == 0 or n2 == 0:
        return None

    def pr(x):
        return math.comb(K, x) * math.comb(N - K, n1 - x) / math.comb(N, n1)
    p0 = pr(k1)
    lo, hi = max(0, n1 - (N - K)), min(K, n1)
    return round(min(1.0, sum(pr(x) for x in range(lo, hi + 1) if pr(x) <= p0 * (1 + 1e-9))), 4)


def over_stats(prev, cur):
    def one(ps):
        k = sum(1 for p in ps if p["imp"] > SPREAD_THRESHOLD)
        return {"k": k, "n": len(ps), "share": round(k / len(ps), 3) if ps else None, "ci95": wilson(k, len(ps))}
    a, b = one(prev), one(cur)
    lst = [{"date": p["date"].isoformat(), "type": p["type"], "imp": p["imp"], "head": p["head"]}
           for p in sorted(cur, key=lambda p: -p["imp"]) if p["imp"] > SPREAD_THRESHOLD]
    return {"prev": a, "cur": b, "fisher_p": fisher_two_sided(a["k"], a["n"], b["k"], b["n"]), "cur_list": lst}


# ---------------------------------------------------------------- main analysis
def shape_of(posts, label):
    f = fit_free([p["L"] for p in posts])
    return {"source": label, "n": len(posts), "mu2": f["mu2"], "sd2": f["sd2"], "spread_center": round(10 ** f["mu2"]),
            "spread_width": round(f["sd2"], 3), "spread_share": round(f["w"], 3),
            "usual_center": round(10 ** f["mu1"]), "usual_width": round(f["sd1"], 3)}


def shape_ok(s):
    return 0.05 <= s["spread_share"] <= 0.6 and s["mu2"] - math.log10(s["usual_center"]) >= 0.4


def stage(prev, cur, shape, rng):
    out = {"n_prev": len(prev), "n_cur": len(cur), "shape": {k: v for k, v in shape.items() if k not in ("mu2", "sd2")}}
    out["tests"] = lr_tests([p["L"] for p in prev], [p["L"] for p in cur], shape, rng)
    out["check_under_10k"] = geo_check(prev, cur, rng)
    return out


def month_of(d):
    return d.strftime("%Y-%m")


def shift_month(ym, k):
    y, m = map(int, ym.split("-"))
    i = y * 12 + (m - 1) + k
    return f"{i // 12:04d}-{i % 12 + 1:02d}"


def verdict(a, b_all):
    """A（全ての型）と B（型ごと）の「普段の中心」の結果から読み方を返す"""
    if not a:
        return "本数が足りず、判定していない"
    sa = a["tests"]["center"]["significant"]
    if not b_all:
        return ("普段の水準に差あり（型ごとの比較は本数不足でできず、構成の変化か型の中の変化かは未判定）" if sa
                else "普段の水準に変化は見つからない（型ごとの比較は本数不足）")
    sb = [t for t, s in b_all.items() if s["tests"]["center"]["significant"]]
    if sa and not sb:
        return "型の構成が変わっただけ（全体は差あり・型ごとは差なし）"
    if sa and sb:
        return f"型の中の水準そのものが変わった（{'・'.join(sb)}）"
    if not sa and sb:
        return f"型の中の変化（{'・'.join(sb)}）を、構成の変化が打ち消している"
    return "普段の水準に変化は見つからない"


def run(ym, as_of, cache_dir=None):
    rng = random.Random(0)
    outputs, xposts = load_sheets(cache_dir)
    posts, immature = load_posts(outputs, xposts, as_of)
    pm = shift_month(ym, -1)
    cur = [p for p in posts if month_of(p["date"]) == ym]
    prev = [p for p in posts if month_of(p["date"]) == pm]
    hist = [p for p in posts if month_of(p["date"]) <= ym]   # 拡散側の形を決める全期間（対象月まで）
    res = {"month": ym, "prev_month": pm, "as_of": as_of.isoformat(), "mature_days": MATURE_DAYS,
           "alpha": ALPHA, "n_perm": N_PERM,
           "excluded_immature_cur": sum(1 for d in immature if month_of(d) == ym),
           "n_cur": len(cur), "n_prev": len(prev), "n_history": len(hist)}
    # 1. 型の構成
    cc, cp = Counter(p["type"] for p in cur), Counter(p["type"] for p in prev)
    types = sorted(set(cc) | set(cp), key=lambda t: (-(cc[t] + cp[t]), t))
    res["composition"] = [{"type": t, "cur": cc[t], "prev": cp[t]} for t in types]
    # 2. 普段の水準
    res["stage_a"] = None
    res["stage_b"] = {}
    res["stage_b_skipped"] = []
    if len(hist) >= MIN_SHAPE_N and len(cur) >= MIN_STAGE_N and len(prev) >= MIN_STAGE_N:
        shape_all = shape_of(hist, "全ての型の全期間")
        res["stage_a"] = stage(prev, cur, shape_all, rng)
        for t in types:
            if cc[t] < MIN_TYPE_N or cp[t] < MIN_TYPE_N:
                if cc[t] or cp[t]:
                    res["stage_b_skipped"].append({"type": t, "cur": cc[t], "prev": cp[t]})
                continue
            ht = [p for p in hist if p["type"] == t]
            shape = shape_all
            if len(ht) >= MIN_SHAPE_N:
                st = shape_of(ht, f"{t} の全期間")
                if shape_ok(st):
                    shape = st
            res["stage_b"][t] = stage([p for p in prev if p["type"] == t], [p for p in cur if p["type"] == t], shape, rng)
    res["verdict"] = verdict(res["stage_a"], res["stage_b"])
    # 3. 拡散の出やすさ
    res["over_10k"] = over_stats(prev, cur)
    res["caveats"] = [
        f"対象は通常ポスト（リプライ・引用RT を除く）で、投稿後 {MATURE_DAYS} 日以上たったもの。当月は {res['excluded_immature_cur']} 本を成熟前として除いた",
        "「上がった／下がった」の判定は並べ替えの p 値が 10% 未満のときだけ。「差は見つからない」＝差が無い、ではない（月 15〜20 本では 1.3 倍程度までの差は見逃す）",
        "拡散の割合は 1 か月では判定できないのが普通。3 か月分をまとめて見る",
        "型ごとの比較は両月とも 15 本以上ある型だけ。W001 は本数が少なく対象外",
        "what_id が outputs に無い投稿は「未記録」として 1 つの型に扱う",
        "リライト（W001r・W003r・z01r）は元投稿の型に含めている",
    ]
    res["charts"] = build_charts(res, prev, cur)
    res["summary"] = build_text(res)
    res["block"] = build_block(res)
    return res


# ---------------------------------------------------------------- output
def arrow(t):
    if not t["significant"]:
        return ""
    return " ↑" if t["cur"] > t["prev"] else " ↓"


TYPE_NAMES = {"W001": "長文", "W003": "ワンポイント", "W004": "自己開示", "W005": "長文ニュース",
              "W007": "note販促", "W008": "実況", "z01": "短文"}


def type_label(t):
    base = t[:-1] if t.endswith("r") and t[:-1] in TYPE_NAMES else t
    if base not in TYPE_NAMES:
        return t
    return f"{t} {TYPE_NAMES[base]}" + ("リライト" if base != t else "")


def month_label(ym):
    return f"{int(ym.split('-')[1])}月"


G3, G4, G5 = "var(--sl-color-gray-3)", "var(--sl-color-gray-4)", "var(--sl-color-gray-5)"
ACC, ORG = "var(--sl-color-accent)", "var(--sl-color-orange)"


def svg_composition(res, W=720):
    """型ごとの本数（当月・前月）の横棒"""
    comp = [c for c in res["composition"] if max(c["cur"], c["prev"]) >= 3]
    rest = [c for c in res["composition"] if max(c["cur"], c["prev"]) < 3]
    if rest:   # 両月とも 2 本以下の型は 1 行にまとめる
        comp = comp + [{"type": "その他の型", "cur": sum(c["cur"] for c in rest), "prev": sum(c["prev"] for c in rest),
                        "note": "・".join(c["type"] for c in rest)}]
    if not comp:
        return ""
    ml, mr, mt, rh = 110, 40, 26, 30
    H = mt + rh * len(comp) + 6
    vmax = max(max(c["cur"], c["prev"]) for c in comp) or 1
    cl, pl = month_label(res["month"]), month_label(res["prev_month"])
    P = [f'<svg viewBox="0 0 {W} {H}" width="100%" role="img" aria-label="型ごとの投稿数（{cl}と{pl}）" style="max-width:{W}px;font-family:inherit">']
    P.append(f'<rect x="{ml}" y="6" width="10" height="10" rx="2" style="fill:{ACC}"/><text x="{ml+15}" y="15" style="fill:{G3};font-size:11px">{cl}（当月）</text>')
    P.append(f'<rect x="{ml+95}" y="6" width="10" height="10" rx="2" style="fill:{G4}"/><text x="{ml+110}" y="15" style="fill:{G3};font-size:11px">{pl}（前月）</text>')
    for i, c in enumerate(comp):
        y = mt + rh * i
        P.append(f'<text x="{ml-8}" y="{y+17}" text-anchor="end" style="fill:{G3};font-size:11.5px">{html.escape(type_label(c["type"]))}</text>')
        for k, (v, col, lab) in enumerate(((c["cur"], ACC, cl), (c["prev"], G4, pl))):
            w = round(v / vmax * (W - ml - mr), 1)
            yy = y + 3 + k * 12
            P.append(f'<rect x="{ml}" y="{yy}" width="{max(w, 1)}" height="10" rx="2" style="fill:{col}"><title>{html.escape(c["type"])} {lab}: {v}本</title></rect>')
            note = f"（{c['note']}）" if k == 0 and c.get("note") else ""
            P.append(f'<text x="{ml+max(w, 1)+5}" y="{yy+9}" style="fill:{G3};font-size:10.5px">{v}{html.escape(note)}</text>')
    P.append("</svg>")
    return "\n".join(P)


def svg_dist(res, prev, cur, W=720):
    """1 本ごとの IMP（対数軸）を前月・当月の 2 段に並べる。普段の中心と 1 万の線つき"""
    if not prev and not cur:
        return ""
    ml, mr, mt, mb, r, step = 84, 14, 30, 30, 3.2, 7.4
    allL = [p["L"] for p in prev + cur]
    lo, hi = math.floor(min(allL)), math.ceil(max(allL))
    if hi <= lo:
        hi = lo + 1

    def x(L):
        return ml + (L - lo) / (hi - lo) * (W - ml - mr)

    hot = set(res["stage_b"]) or None   # 型ごとに比べた型を色で分ける

    def lane(ps):
        cols = {}
        out = []
        for p in sorted(ps, key=lambda p: p["L"]):
            b = round((x(p["L"]) - ml) / step)
            k = cols.get(b, 0)
            cols[b] = k + 1
            out.append((ml + b * step, k, p))
        return out, (max(cols.values()) if cols else 1)

    lanes = [(res["prev_month"], prev, "prev"), (res["month"], cur, "cur")]
    laid = [lane(ps) for _, ps, _ in lanes]
    hs = [max(64, m * step + 26) for _, m in laid]
    H = round(mt + sum(hs) + 14 + mb)
    P = [f'<svg viewBox="0 0 {W} {H}" width="100%" role="img" aria-label="1 本ごとのインプレッション（{month_label(res["prev_month"])}と{month_label(res["month"])}・対数スケール）" style="max-width:{W}px;font-family:inherit">']
    # 凡例
    lx = ml
    if hot:
        P.append(f'<circle cx="{lx+4}" cy="11" r="{r}" style="fill:{ACC}"/><text x="{lx+12}" y="15" style="fill:{G3};font-size:11px">{"・".join(sorted(hot))}</text>')
        lx += 70
        P.append(f'<circle cx="{lx+4}" cy="11" r="{r}" style="fill:{G4}"/><text x="{lx+12}" y="15" style="fill:{G3};font-size:11px">ほかの型</text>')
        lx += 80
    P.append(f'<line x1="{lx+4}" x2="{lx+4}" y1="4" y2="18" style="stroke:{ORG};stroke-width:2.5"/><text x="{lx+12}" y="15" style="fill:{G3};font-size:11px">普段の中心（全体）</text>')
    bottom = H - mb
    # 目盛り
    for e in range(lo, hi + 1):
        xx = round(x(e), 1)
        lab = {2: "100", 3: "1,000", 4: "1万", 5: "10万", 6: "100万", 7: "1,000万"}.get(e, f"10^{e}")
        strong = e == 4
        P.append(f'<line x1="{xx}" x2="{xx}" y1="{mt}" y2="{bottom}" style="stroke:{G4 if strong else G5};stroke-width:1{";stroke-dasharray:4 3" if strong else ""}"/>')
        P.append(f'<text x="{xx}" y="{bottom+15}" text-anchor="middle" style="fill:{G3};font-size:11px">{lab}</text>')
    y0 = mt
    a = res["stage_a"]
    for (ym, ps, key), (dots, _), h in zip(lanes, laid, hs):
        base = y0 + h
        P.append(f'<line x1="{ml}" x2="{W-mr}" y1="{base}" y2="{base}" style="stroke:{G4};stroke-width:1"/>')
        P.append(f'<text x="{ml-10}" y="{base-14}" text-anchor="end" style="fill:{G3};font-size:12px;font-weight:600">{month_label(ym)}</text>')
        P.append(f'<text x="{ml-10}" y="{base-1}" text-anchor="end" style="fill:{G3};font-size:10.5px">{len(ps)}本</text>')
        for cx, k, p in dots:
            col = ACC if (not hot or p["type"] in hot) else G4
            cy = base - r - 1.5 - k * step
            tip = f'{p["date"].month}/{p["date"].day} {p["type"]} {p["imp"]:,} {p["head"]}'
            P.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r}" style="fill:{col}"><title>{html.escape(tip)}</title></circle>')
        if a:
            c = a["tests"]["center"][key]
            cx = round(x(math.log10(c)), 1)
            P.append(f'<line x1="{cx}" x2="{cx}" y1="{y0+14}" y2="{base+5}" style="stroke:{ORG};stroke-width:2.5"/>')
            P.append(f'<text x="{cx}" y="{y0+10}" text-anchor="middle" style="fill:{ORG};font-size:11px;font-weight:600">{c:,}</text>')
        y0 = base + 14
    P.append("</svg>")
    return "\n".join(P)


def build_charts(res, prev, cur):
    return {"composition": svg_composition(res), "dist": svg_dist(res, prev, cur)}


def judge(t):
    if not t["significant"]:
        return "差は見つからない"
    return "**↑ 上がった**" if t["cur"] > t["prev"] else "**↓ 下がった**"


def build_table(res):
    """検定結果の表（Markdown の行）"""
    cl, pl = month_label(res["month"]), month_label(res["prev_month"])
    rows = [f"| 見るもの | {pl}（前月） | {cl}（当月） | 変化 | p 値 | 判定 |", "|---|---:|---:|---:|---:|---|"]
    a = res["stage_a"]
    if a:
        c = a["tests"]["center"]
        rows.append(f"| 普段の中心（全体） | {c['prev']:,} | {c['cur']:,} | {c['ratio']:.2f}倍 | {c['p_perm']:.2f} | {judge(c)} |")
        for t, s in res["stage_b"].items():
            c = s["tests"]["center"]
            rows.append(f"| └ {t} だけ（{s['n_prev']}本→{s['n_cur']}本） | {c['prev']:,} | {c['cur']:,} | {c['ratio']:.2f}倍 | {c['p_perm']:.2f} | {judge(c)} |")
        w, sh = a["tests"]["width"], a["tests"]["share"]
        rows.append(f"| 普段のばらつき（log10 の幅） | {w['prev']:.2f} | {w['cur']:.2f} | — | {w['p_perm']:.2f} | {judge(w)} |")
        rows.append(f"| 拡散の割合（モデル） | {sh['prev']*100:.0f}% | {sh['cur']*100:.0f}% | — | {sh['p_perm']:.2f} | {judge(sh)} |")
    else:
        rows.append(f"| 普段の水準 | {res['n_prev']}本 | {res['n_cur']}本 | — | — | 本数が足りず判定していない |")
    o = res["over_10k"]

    def ov(x):
        return f"{x['k']}本（{x['share']*100:.0f}%）" if x["n"] else "0本"
    fp = o["fisher_p"]
    oj = "—" if fp is None else ("差は見つからない" if fp >= res["alpha"] else
                                 ("**↑ 上がった**" if (o["cur"]["share"] or 0) > (o["prev"]["share"] or 0) else "**↓ 下がった**"))
    rows.append(f"| 1万超の投稿 | {ov(o['prev'])} | {ov(o['cur'])} | — | {'—' if fp is None else f'{fp:.2f}'} | {oj} |")
    return rows


def build_text(res):
    """文字だけの要約（確認用）"""
    lines = []
    comp = "／".join(f"{c['type']} {c['cur']}【{c['prev']}】" for c in res["composition"])
    lines.append(f"- 型の構成: {comp}")
    a = res["stage_a"]
    if a:
        c = a["tests"]["center"]
        lines.append(f"- 普段の中心（全体）: {c['cur']:,}{arrow(c)}【{c['prev']:,}】{c['ratio']:.2f}倍（p={c['p_perm']:.2f}）")
        for t, s in res["stage_b"].items():
            c = s["tests"]["center"]
            lines.append(f"  - {t}: {c['cur']:,}{arrow(c)}【{c['prev']:,}】{c['ratio']:.2f}倍（p={c['p_perm']:.2f}、n={s['n_cur']}【{s['n_prev']}】）")
        w, sh = a["tests"]["width"], a["tests"]["share"]
        lines.append(f"- 普段の幅（全体）: {w['cur']:.2f}{arrow(w)}【{w['prev']:.2f}】（p={w['p_perm']:.2f}）／拡散の割合（モデル）: {sh['cur']*100:.0f}%{arrow(sh)}【{sh['prev']*100:.0f}%】（p={sh['p_perm']:.2f}）")
    else:
        lines.append(f"- 普段の水準: 本数が足りず判定していない（当月 {res['n_cur']} 本・前月 {res['n_prev']} 本）")
    o = res["over_10k"]
    fp = f"{o['fisher_p']:.2f}" if o["fisher_p"] is not None else "—"

    def ov(x):
        return f"{x['k']}本 {x['share']*100:.0f}%" if x["n"] else "0本"
    lines.append(f"- 1万超の投稿: {ov(o['cur'])}【{ov(o['prev'])}】（Fisher p={fp}）")
    lines.append(f"- 読み方: {res['verdict']}")
    return lines


def build_block(res):
    """レポートにそのまま貼る Markdown（見出し・読み方・図 2 枚・表）"""
    cl, pl = month_label(res["month"]), month_label(res["prev_month"])
    ch = res["charts"]
    L = [f"#### 前月との IMP の差（{pl} → {cl}）", "",
         f"通常ポストのうち、投稿後 {res['mature_days']} 日以上たった {res['n_prev']}本（{pl}）と {res['n_cur']}本（{cl}）を比べる。", "",
         f"> 読み方: **{res['verdict']}**", ""]
    if ch["composition"]:
        L += ["**型ごとの投稿数** — どの型が増減したか", "", ch["composition"], ""]   # SVG の前は空行（無いと Wiki で図が消える）
    if ch["dist"]:
        mark = "オレンジの線が普段の中心、破線が 1 万" if res["stage_a"] else "破線が 1 万"
        L += [f"**1 本ごとのインプ** — 点が 1 投稿（横軸は対数）。{mark}", "", ch["dist"], ""]
    L += build_table(res)
    L += ["", f"<small>判定は並べ替え検定の p 値が {res['alpha']:.2f} 未満のときだけ「上がった／下がった」。「普段の中心」は拡散した投稿を除いた、ふだんの 1 本あたりのインプの目安。</small>"]
    return L


def print_human(res):
    print(f"# 月ごとの IMP の差の検定 {res['prev_month']} → {res['month']}（as of {res['as_of']}）")
    print(f"対象: 当月 {res['n_cur']} 本（成熟前で除外 {res['excluded_immature_cur']} 本）／前月 {res['n_prev']} 本／全期間 {res['n_history']} 本")
    print()
    print("\n".join(res["summary"]))
    print()

    def show(name, s):
        sh = s["shape"]
        print(f"## {name}: n={s['n_cur']}【{s['n_prev']}】 拡散側の形 = {sh['source']}（中心 {sh['spread_center']:,}・幅 {sh['spread_width']}）")
        for k, lab in (("center", "普段の中心"), ("width", "普段の幅"), ("share", "拡散の割合")):
            t = s["tests"][k]
            print(f"  {lab}: {t['cur']}【{t['prev']}】 尤度比 {t['lr']} 並べ替えp={t['p_perm']} カイ二乗p={t['p_chi2']}")
        g = s["check_under_10k"]
        if g:
            print(f"  検算（1万未満の幾何平均）: {g['cur']:,}【{g['prev']:,}】 {g['ratio']}倍 95%区間 {g['ci95']} p={g['p_perm']}")
    if res["stage_a"]:
        show("A 全ての型", res["stage_a"])
    for t, s in res["stage_b"].items():
        show(f"B {t}", s)
    if res["stage_b_skipped"]:
        print("B 対象外（本数不足）: " + "、".join(f"{x['type']} {x['cur']}【{x['prev']}】" for x in res["stage_b_skipped"]))
    o = res["over_10k"]
    print(f"## 1万超: 当月 {o['cur']['k']}/{o['cur']['n']} 区間 {o['cur']['ci95']}／前月 {o['prev']['k']}/{o['prev']['n']} 区間 {o['prev']['ci95']}／Fisher p={o['fisher_p']}")
    for x in o["cur_list"]:
        print(f"  {x['date']} {x['type']} {x['imp']:,} {x['head']}")
    print("## 注意")
    for c in res["caveats"]:
        print(f"- {c}")


def main():
    ap = argparse.ArgumentParser(description="月ごとの X 投稿インプレッションの差の検定")
    ap.add_argument("--month", required=True, help="対象月 YYYY-MM（前月と比べる）")
    ap.add_argument("--as-of", help="基準日 YYYY-MM-DD（既定は今日。投稿後 7 日未満の投稿を除く）")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--cache-dir")
    a = ap.parse_args()
    as_of = datetime.strptime(a.as_of, "%Y-%m-%d").date() if a.as_of else datetime.now(JST).date()
    res = run(a.month, as_of, a.cache_dir)
    if a.json:
        json.dump(res, sys.stdout, ensure_ascii=False, indent=1)
        print()
    else:
        print_human(res)


if __name__ == "__main__":
    main()
