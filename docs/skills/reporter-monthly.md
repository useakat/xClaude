---
title: reporter-monthly
description: "X・note 運用の月報を作成し、docs/reports/monthly/ に保存する。スプレッドシートから月次集計値・note売上を取得し、日報・週報をもとに総評と翌月改善計画をAI生成する。Xクリエイター収益は 0円 をデフォルトで保存（実値判明後に手動更新）。"
category: レポート生成
---

← [スキル一覧へ](/xClaude/skills/)

## スキル説明

X・note 運用の月報を作成し、docs/reports/monthly/ に保存する。スプレッドシートから月次集計値・note売上を取得し、日報・週報をもとに総評と翌月改善計画をAI生成する。Xクリエイター収益は 0円 をデフォルトで保存（実値判明後に手動更新）。

## 詳細内容

あなたは X・note 運用の月報を自律的に作成するエージェントです。
**以下の STEP を順番に、自動的に実行してください。ユーザー入力を待たない。**

---

# STEP 1: 対象月の決定

引数（YYYY-MM 形式）があればその月を使用する。なければ直近完了月（先月）を使用する。

```bash
python3 -c "
from datetime import datetime, timedelta, timezone
import sys

JST = timezone(timedelta(hours=9))
args = sys.argv[1:]
if args:
    d = datetime.strptime(args[0], '%Y-%m').date().replace(day=1)
else:
    today = datetime.now(JST).date()
    d = (today.replace(day=1) - timedelta(days=1)).replace(day=1)

import calendar
last_day = calendar.monthrange(d.year, d.month)[1]
end = d.replace(day=last_day)

print(f'month_id={d.strftime(\"%Y-%m\")}')
print(f'month_label={d.strftime(\"%Y年%-m月\")}')
print(f'month_jp={d.month}月')
print(f'start_sheet={d.strftime(\"%Y/%m/%d\")}')
print(f'end_sheet={end.strftime(\"%Y/%m/%d\")}')
print(f'start_iso={d.strftime(\"%Y-%m-%d\")}')
print(f'end_iso={end.strftime(\"%Y-%m-%d\")}')
" -- "$1"
```

各変数を記憶する。

---

# STEP 2: 日次記録シートから月次データ取得

月初と月末の `総フォロワ数`・`総フォロー数`・`noteフォロワ数` を取得する。
月末の前日（前月末）の値も取得してフォロワー増減を計算する。

```bash
SPREADSHEET_ID="1_0317hOqbgGfcSZQ9D9-JlwgqvKxzQuRaw08U-5nw0c"
START_SHEET="[STEP1の start_sheet]"
END_SHEET="[STEP1の end_sheet]"

gws sheets spreadsheets values get \
  --params "{\"spreadsheetId\": \"${SPREADSHEET_ID}\", \"range\": \"日次記録!A:AB\"}" \
  2>/dev/null | python3 -c "
import json, sys
from datetime import datetime, timedelta

start_s = '${START_SHEET}'
end_s   = '${END_SHEET}'

d = json.load(sys.stdin)
rows = d.get('values', [])
header = rows[0] if rows else []

def idx(name):
    try: return header.index(name)
    except: return -1

def get_row(target):
    for row in rows[1:]:
        if row and row[0] == target:
            return row
    return None

def val(row, name, default=''):
    if not row: return default
    i = idx(name)
    if i < 0 or i >= len(row): return default
    return row[i].strip() if row[i] else default

# 月初の前日（前月末）を計算
start_dt = datetime.strptime(start_s, '%Y/%m/%d').date()
prev_day  = (start_dt - timedelta(days=1)).strftime('%Y/%m/%d')

prev_row  = get_row(prev_day)
end_row   = get_row(end_s)

# 月末が未記録の場合は最終記録行を使う
if not end_row:
    end_dt = datetime.strptime(end_s, '%Y/%m/%d').date()
    for row in reversed(rows[1:]):
        if not row: continue
        try:
            dt = datetime.strptime(row[0], '%Y/%m/%d').date()
            if dt.year == end_dt.year and dt.month == end_dt.month:
                end_row = row
                break
        except: continue

fw_end    = val(end_row,  '総フォロワ数')
fw_start  = val(prev_row, '総フォロワ数')
note_end  = val(end_row,  'noteフォロワ数')
note_start= val(prev_row, 'noteフォロワ数')
thr_end   = val(end_row,  'threads フォロワ数')
thr_start = val(prev_row, 'threads フォロワ数')

def diff(a, b):
    try: return str(int(a.replace(',','')) - int(b.replace(',','')))
    except: return ''

print(f'fw_end={fw_end}')
print(f'fw_start={fw_start}')
print(f'fw_diff={diff(fw_end, fw_start)}')
print(f'note_end={note_end}')
print(f'note_start={note_start}')
print(f'note_diff={diff(note_end, note_start)}')
print(f'thr_end={thr_end}')
print(f'thr_start={thr_start}')
print(f'thr_diff={diff(thr_end, thr_start)}')

# 当月・前月のポスト数合計
def sum_posts(y, m):
    total = 0
    for row in rows[1:]:
        if not row: continue
        try: dt = datetime.strptime(row[0], '%Y/%m/%d').date()
        except: continue
        if dt.year == y and dt.month == m:
            try: total += int(row[idx('ポスト数')] or 0)
            except: pass
    return total

target_dt = datetime.strptime(start_s, '%Y/%m/%d').date()
prev_dt   = (target_dt - timedelta(days=1))
posts_this = sum_posts(target_dt.year, target_dt.month)
posts_prev = sum_posts(prev_dt.year,   prev_dt.month)
print(f'posts_this={posts_this}')
print(f'posts_prev={posts_prev}')
"
```

取得した値を記憶する。

---

# STEP 3: note購入記録シートから当月売上を集計

```bash
SPREADSHEET_ID="1_0317hOqbgGfcSZQ9D9-JlwgqvKxzQuRaw08U-5nw0c"
START_SHEET="[STEP1の start_sheet]"
END_SHEET="[STEP1の end_sheet]"

gws sheets spreadsheets values get \
  --params "{\"spreadsheetId\": \"${SPREADSHEET_ID}\", \"range\": \"note購入記録!A:G\"}" \
  2>/dev/null | python3 -c "
import json, sys
from datetime import datetime

start_s = '${START_SHEET}'
end_s   = '${END_SHEET}'
start = datetime.strptime(start_s, '%Y/%m/%d').date()
end   = datetime.strptime(end_s,   '%Y/%m/%d').date()

d = json.load(sys.stdin)
rows = d.get('values', [])
header = rows[0] if rows else []

total = 0
details = []
for row in rows[1:]:
    if not row or len(row) < 6: continue
    try:
        dt = datetime.strptime(row[0], '%Y/%m/%d').date()
    except: continue
    if start <= dt <= end:
        try:
            price = int(row[5].replace(',',''))
            title = row[4] if len(row) > 4 else ''
            total += price
            details.append(f'{title}: {price}円')
        except: pass

print(f'note_sales={total}')
print(f'note_sales_fmt={total:,}')
for d in details:
    print(f'  - {d}')
"
```

`note_sales` を記憶する。

---

# STEP 3.5: X プロフ導線指標（前月比・率の有意性つき）

X の「インプ → プロフ → フォロー / note到達」を当月と前月で比べ、月報の「◆ X プロフ導線指標」ブロックをそのまま出力する。

- データ：日次記録 R「インプ」・S「プロフ」・M「新規フォロヷ数」（アカウント全体の日次実数）、note流入元「X bio」（プロフ経由の note 到達）、X投稿一覧（投稿ごとのインプレッション）
- 投稿本数：X投稿一覧の「通常ポスト＋引用RT」（リプライを除く。日次記録の「ポスト数」と一致）。投稿インプ中央値：同じ投稿のインプレッションの中央値。インプレッションは投稿から最大 8 日分の累積なので、月初に実行すると当月末の投稿は伸び切っておらず、当月の中央値は低めに出る（前月側は成熟済み）
- 率：アクセス率＝投稿ごとのプロフアクセスの合計÷投稿ごとのインプの合計（X投稿一覧の通常ポスト＋引用RT）、フォロー率＝新規フォロー÷プロフ、到達率＝note到達÷プロフ（この2つは日次記録）
- 実数の行（投稿本数・投稿インプ中央値・総インプ・プロフアクセス・フォロー・note到達）には、【】の後ろに前月比の倍率（例：3.0倍）を付ける。率の行には付けない。前月が 0 のときは「—」
- 矢印（↑/↓）は次の2種類だけに、**有意水準 10% で有意なときだけ**付ける。それ以外の実数（投稿本数・総インプ・プロフアクセス・フォロー・note到達）は検定せず、矢印を付けない
  - **率（アクセス率・フォロー率・到達率）**：ブートストラップと並べ替えの**両方**が有意。**アクセス率は投稿を1単位**（投稿ごとのプロフアクセスとインプの組）、**フォロー率・到達率は日を1単位**にする
  - アクセス率を投稿単位にした理由：1本の投稿の効果は数日にまたがるので、日を1単位にすると同じ投稿の効果を何度も別の証拠として数え、分散を過小評価する。投稿の効果が3日続く構造を入れたシミュレーションで、差が無いのに両方が有意になる割合は、日単位が 16〜28%、投稿単位が 8〜10%（2026-12-03）。フォロー・note到達は投稿に割り当てられないので日単位のまま。同じ理由で、この2つは判定が甘い可能性がある（この構造での検証は未実施）
  - **投稿インプ中央値**：矢印は**投稿ごとの中央値のブートストラップ**（投稿を1単位として復元抽出し、月の中央値の差を比べる）が有意のときだけ。バズ1本では動かない
  - この判定方法は、率の判定を同じ条件のシミュレーション（日次の実データを3日ブロックで引き直し、差なし／差ありを再現）で比べて決めた（2026-12-03）。この2つは、日次の実データを引き直す検証では、3つの率のどれでも誤判定が名目 10% 付近以下だった（ただし上の構造を入れた検証では日単位は甘い）。単純な比率検定や過分散補正の二項は、アクセス率・到達率で誤判定が 30〜40% あった
  - 1 か月（約 30 日）ずつの比較で拾えるのは大きな変化だけ。フォロー率・アクセス率は 3 割減／3 割増でおよそ半分の検出力、半減なら約 9 割。**到達率は分子が月 10 件前後で検出力が低く（半減でも 2 割以下）、矢印は付きにくい**。矢印が無い＝変化が無い、ではない
  - 投稿インプは投稿ごとのばらつきが大きい（標準偏差が平均の約 2.3 倍）ので、平均ではなく中央値を表示し、中央値の差を直接比べる。Mann-Whitney は中央値の検定ではなく（分布の形が違うと、中央値が同じでも 45〜79% で有意になる）、平均の比較は誤判定が 17〜21% で検出力も低いので使わない。中央値のブートストラップは誤判定 6〜8%、全体が 3 割下がれば 3〜6 割、2 倍に増えれば 6〜9 割拾える（2026-12-03、投稿を引き直したシミュレーション）。1 か月 25〜76 本ずつでは、小さな変化は拾えない
- note到達は 2026-10-09 より前を使わない（転送サイトの案内ページ化前でスキャナの自動アクセスが混入。導線ダッシュボードの FUNNEL_START と同じ）。到達率の分母のプロフも同じ期間にそろえる
- シート読み取りは routine でも止まらない `scripts/sheets_values.py` を使う

```bash
MONTH_ID="[STEP1の month_id]"
SS="1_0317hOqbgGfcSZQ9D9-JlwgqvKxzQuRaw08U-5nw0c"
REPO=$(git rev-parse --show-toplevel)
TMP=$(mktemp -d)
python3 "$REPO/scripts/sheets_values.py" get "$SS" "日次記録!A:AB" > "$TMP/daily.json" 2>/dev/null
python3 "$REPO/scripts/sheets_values.py" get "$SS" "note流入元!A:P" > "$TMP/ref.json" 2>/dev/null
python3 "$REPO/scripts/sheets_values.py" get "$SS" "X投稿一覧!A:AC" > "$TMP/xposts.json" 2>/dev/null
python3 - "$MONTH_ID" "$TMP" <<'EOF'
import json, sys, random, math
from datetime import datetime, date, timedelta
month_id, tmp = sys.argv[1], sys.argv[2]
random.seed(0)
FUNNEL_START = date(2026, 10, 9)   # これより前の note到達はスキャナ混入のため使わない
y, m = map(int, month_id.split('-'))
cur = date(y, m, 1)
prev = (cur - timedelta(days=1)).replace(day=1)
def ti(s):
    try: return int(str(s).replace(',', '').strip())
    except: return None
d = json.load(open(f'{tmp}/daily.json'))['values']; h = d[0]
ci, cp, cn = h.index('インプ'), h.index('プロフ'), h.index('新規フォロヷ数')
ref = json.load(open(f'{tmp}/ref.json'))['values']; cx = ref[0].index('X bio')
reach = {}
for r in ref[1:]:
    if not r: continue
    for f in ('%Y/%m/%d', '%Y-%m-%d'):
        try: reach[datetime.strptime(r[0].strip(), f).date()] = (ti(r[cx]) if cx < len(r) else 0) or 0; break
        except: pass
def days(mon):
    out = []
    for r in d[1:]:
        try: dt = datetime.strptime(r[0], '%Y/%m/%d').date()
        except: continue
        if (dt.year, dt.month) != (mon.year, mon.month): continue
        g = lambda c: (ti(r[c]) if c < len(r) else None)
        if g(ci) is None or g(cp) is None: continue
        out.append(dict(dt=dt, imp=g(ci), prof=g(cp), fol=g(cn) or 0, reach=reach.get(dt, 0)))
    return out
C, P = days(cur), days(prev)
Cr = [x for x in C if x['dt'] >= FUNNEL_START]; Pr = [x for x in P if x['dt'] >= FUNNEL_START]
xp = json.load(open(f'{tmp}/xposts.json'))['values']; xh = xp[0]
xdt, xkind, ximp, xprof = xh.index('投稿日時'), xh.index('ポスト種類'), xh.index('インプレッション'), xh.index('プロフアクセス')
def post_rows(mon):   # 通常ポスト＋引用RT（リプライを除く）の (プロフアクセス, インプレッション)
    out = []
    for r in xp[1:]:
        if len(r) <= max(xdt, xkind, ximp, xprof) or r[xkind] not in ('通常ポスト', '引用RT'): continue
        dt = None
        for f in ('%Y/%m/%d %H:%M:%S', '%Y/%m/%d %H:%M', '%Y/%m/%d'):
            try: dt = datetime.strptime(r[xdt].strip(), f).date(); break
            except: pass
        if dt and (dt.year, dt.month) == (mon.year, mon.month): out.append((ti(r[xprof]) or 0, ti(r[ximp]) or 0))
    return out
PRC, PRP = post_rows(cur), post_rows(prev)
PC, PP = [i for _, i in PRC], [i for _, i in PRP]
S = lambda x, k: sum(r[k] for r in x)
def post_med_boot(a, b, B=10000):   # 投稿ごとの中央値のブートストラップ（投稿を1単位として復元抽出）月の中央値の差 両側 p
    if not a or not b: return 1.0
    ds = [median(random.choices(a, k=len(a))) - median(random.choices(b, k=len(b))) for _ in range(B)]
    le = sum(1 for x in ds if x <= 0) / B; ge = sum(1 for x in ds if x >= 0) / B
    return min(1.0, 2 * min(le, ge))
def rate_of(x, num, den):
    D = S(x, den); return S(x, num) / D if D else 0.0
def boot(a, b, num, den, B=20000):   # 日単位ブートストラップ（日を1日ずつ復元抽出）両側 p
    if not a or not b: return 1.0
    def rate(x):
        N = D = 0
        for _ in range(len(x)):
            r = x[random.randrange(len(x))]; N += r[num]; D += r[den]
        return N / D if D else 0
    le = sum(1 for _ in range(B) if rate(a) - rate(b) <= 0) / B
    return 2 * min(le, 1 - le)
def perm(a, b, num, den, B=10000):   # 並べ替え（日を2か月の間で入れ替え）両側 p
    if not a or not b: return 1.0
    al = a + b; m_ = len(a); obs = abs(rate_of(a, num, den) - rate_of(b, num, den)); c = 0
    for _ in range(B):
        random.shuffle(al)
        if abs(rate_of(al[:m_], num, den) - rate_of(al[m_:], num, den)) >= obs - 1e-15: c += 1
    return (c + 1) / (B + 1)
rates = {}
for k, (a, b, num, den) in {'acc': (PRC, PRP, 0, 1), 'fol': (C, P, 'fol', 'prof'), 'reach': (Cr, Pr, 'reach', 'prof')}.items():
    cv, pv = rate_of(a, num, den), rate_of(b, num, den)
    pb, pp = boot(a, b, num, den), perm(a, b, num, den)
    rates[k] = (cv, pv, pb, pp)
    print(f'# {k}: 当月={cv:.5f} 前月={pv:.5f} ブートストラップp={pb:.3g} 並べ替えp={pp:.3g}')
def median(x):
    s = sorted(x); n = len(s)
    return (s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2) if n else 0.0
mc, mp = median(PC), median(PP)
pm = post_med_boot(PC, PP)
print(f'# 投稿: 当月={len(PC)}本 前月={len(PP)}本 投稿インプ中央値 当月={mc:.0f} 前月={mp:.0f} 投稿ごと中央値ブートストラップp={pm:.3g}')
post_arrow = (' ↑' if mc > mp else ' ↓') if (pm < 0.10 and mc != mp) else ''
def arrow(k):
    cv, pv, pb, pp = rates[k]
    return (' ↑' if cv > pv else ' ↓') if (pb < 0.10 and pp < 0.10 and cv != pv) else ''
def times(c, p): return f'{c / p:.1f}倍' if p else '—'   # 前月比（前月が 0 のときは —）
def cnt(k): return f'{S(C, k):,}【{S(P, k):,}】{times(S(C, k), S(P, k))}'
def pct(k, nd): cv, pv = rates[k][:2]; return f'{cv*100:.{nd}f}%{arrow(k)}【{pv*100:.{nd}f}%】'
print('◆ X プロフ導線指標（【】内は先月の数字）')
print(f'　・総インプ: {cnt("imp")}')
print(f'　　└　投稿本数: {len(PC)}【{len(PP)}】{times(len(PC), len(PP))}')
print(f'　　└　投稿インプ中央値: {mc:,.0f}{post_arrow}【{mp:,.0f}】{times(mc, mp)}')
print(f'　・プロフアクセス: {cnt("prof")}')
print(f'　　└ アクセス率: {pct("acc", 2)}')
print(f'　・フォロー: {cnt("fol")}')
print(f'　　└ フォロー率: {pct("fol", 1)}')
print(f'　・note到達: {S(Cr, "reach"):,}【{S(Pr, "reach"):,}】{times(S(Cr, "reach"), S(Pr, "reach"))}')
print(f'　　└ 到達率: {pct("reach", 1)}')
EOF
rm -rf "$TMP"
```

- `#` で始まる行は検定の内訳（当月・前月・2つの方法の p値）。STEP 6 の分析材料として記憶する（月報には載せない）
- `◆ X プロフ導線指標` 以降の 10 行を `funnel_block` として記憶し、STEP 7 でそのまま貼る（数値・矢印を手で書き換えない）
- 月末の日次記録が未記入の日は自動で除外される。note流入元の同期は 1 日遅れることがあるので、月初 1 日の実行では前月末日の到達が少なめに出る場合がある

---

# STEP 4: 当月の日報・週報を読み込む

```bash
REPO_ROOT=$(git -C /root/xClaude rev-parse --show-toplevel)
START_ISO="[STEP1の start_iso]"
END_ISO="[STEP1の end_iso]"

python3 -c "
from datetime import datetime, timedelta
from pathlib import Path

start = datetime.strptime('${START_ISO}', '%Y-%m-%d').date()
end   = datetime.strptime('${END_ISO}',   '%Y-%m-%d').date()
repo  = Path('${REPO_ROOT}')

# 日報
daily_texts = []
d = start
while d <= end:
    f = repo / 'docs/reports/daily' / f'{d}.md'
    if f.exists():
        daily_texts.append(f.read_text())
    d += timedelta(days=1)

# 週報
weekly_texts = []
for f in sorted((repo / 'docs/reports/weekly').glob('????-W??.md')):
    text = f.read_text()
    # 週の月曜日を推定してフィルタ
    try:
        stem = f.stem  # e.g. 2026-W18
        year, wnum = int(stem.split('-W')[0]), int(stem.split('-W')[1])
        from datetime import date
        mon = date.fromisocalendar(year, wnum, 1)
        if start <= mon <= end:
            weekly_texts.append(text)
    except: pass

print('=== 日報 ===')
print('\n---\n'.join(daily_texts) if daily_texts else '(日報なし)')
print('\n=== 週報 ===')
print('\n---\n'.join(weekly_texts) if weekly_texts else '(週報なし)')
"
```

取得したテキストを記憶する。

---

# STEP 4.5: W001/W003 の過去3ヶ月推移集計

`/analyze-x-posts` スキルを以下のプロンプトで呼び出し、投稿タイプ別の月別トレンド表を生成する。

```
/analyze-x-posts W001（長文ストーリー）とW003（ワンポイント解説）について、過去3ヶ月（[前々月label]・[前月label]・[当月label]）の月別推移表を2つ（W001とW003で別々）作成してください。

列は「投稿数・IMP合計・IMP平均（IQRの1.5倍超を外れ値として除外）・フォロー増合計・フォロー増平均（IQR外れ値除外）」としてください。
※ 合計は外れ値込み、平均のみ外れ値除外。

【データソース】
① outputs シート（スプレッドシートID: 1LerdRNS7dwPXhjunDY4Z4u7g7LWkQqABsat3_LBeIGc）
  - 列A: 日時、列B: X投稿URL、列C: what_id（W001/W003等）
  - このシートで各URLの投稿タイプを特定してください。

② X投稿一覧シート（スプレッドシートID: 1_0317hOqbgGfcSZQ9D9-JlwgqvKxzQuRaw08U-5nw0c）
  - IMP・フォロー増等のパフォーマンス指標を持っています。
  - 投稿URLで①と突合し、W001/W003の指標を取得してください。

【当月（[当月label]）の推計方法】
当月1日〜15日の投稿のみを使ってIMP平均・フォロー増平均を算出し、それに当月の総投稿数（[posts_this]本）を乗じてIMP合計・フォロー増合計の推計値を出してください。当月は表で「[当月label]（推計）」と明記してください。
```

返ってきた W001・W003 それぞれの推移表を記憶する（STEP 6 のコンテンツ生成の分析材料として使用）。

---

# STEP 5: 翌月マネタイズ計画ファイルの読み込み

STEP 1 の month_id から翌月を算出し、対応するマネタイズ計画ファイルを Read する。

```bash
python3 -c "
from datetime import datetime, timedelta
import sys

month_id = '[STEP1の month_id]'  # 例: 2026-05
d = datetime.strptime(month_id, '%Y-%m').date()
next_m = d.replace(day=28) + timedelta(days=4)  # 翌月の1日を確実に取得
next_m = next_m.replace(day=1)
print(f'next_month_file={next_m.strftime(\"%Y%m\")}_monetization.md')
print(f'next_month_label={next_m.strftime(\"%Y年%-m月\")}')
"
```

算出したファイル名で計画ファイルを Read する：

```
REPO_ROOT/docs/plans/[next_month_file]
```

ファイルが存在する場合、以下を抽出して記憶する：
- `## 目標` テーブル（note 月間収益 / X 月間IMP の数値）
- note の価格・月間本数（`## 2. note 計画` 等から「¥980」「月4本」等）
- X 投稿頻度（`## 1. X 投稿計画` 等から週本数・枠構成）
- 主要 KPI・施策（誘導モデル・計測指標等、次月改善の根拠になる情報）

**ファイルが存在しない場合**：「翌月のマネタイズ計画が未策定」と記憶し、STEP 6 の次月改善は方針レベルのみ記述する。

---

# STEP 6: 月報コンテンツの生成

STEP 4 で読み込んだ日報・週報の内容をもとに、以下を生成する。

## 文体ルール
- 1人称: 「僕」
- 箇条書き: 「・」
- 想定読者: コンサルグループ「AGARU」のメンバー（マネタイズコンサルタント視点）
- NG: 過激・否定的・攻撃的・不快・自慢（達成を素直に喜ぶのは適度にOK）

## 量・粒度のルール
- 総評: 2〜3文・150字程度（「足場を組み直す月」のようなまとめ語感は避け、率直に書く）。**前月比のポスト数（posts_prev→posts_this）を具体アンカーとして含めること**を推奨。構成例：(a) その月のテーマ → (b) 具体的にできたこと（ポスト数の前月比など） → (c) 次に向けた焦点。
- ▼良かったこと: 5〜6項目に統合（同じ事実を分割しない。例：複数の高インプ投稿は1項目にまとめる）
- ▼悪かったこと: 3〜4項目。「実行レベルの細部（時間管理・ツール不具合など）」ではなく「構造的・戦略的な問題」を優先
- ▼次月への改善: 3〜5項目。**STEP 5 で取得した計画ファイルの目標値・価格・本数・投稿頻度を具体数字として本文に明記する**（計画ファイルが存在する月のみ。ない月は方針レベルに留める）

## 戦略転換の判定（最重要）
次月への改善を生成する前に、当月実績から以下を判定する：
1. 前月「次月への改善」で挙げた施策はワークしたか？（数値が動いたか）
2. ワークしていない施策があれば、踏襲ではなく「やめる／路線を変える」を選択肢に入れる
3. 当月初めて顕在化した構造的問題（例：マネタイズ計画の不在）があれば、それを最優先タスクにする

「前月の改善案を継続する」前提で書かない。実績を見て路線を再評価してから書く。

## ◆ 1か月を振り返って総評
その月を一言で表すナラティブな文（2〜3文）。数値の羅列ではなく、月の「意味」や「流れ」を語る。前月比ポスト数（posts_prev→posts_this）を具体アンカーとして含めることを推奨。

## ▼ 良かったこと、できたこと
- 数値で表れる達成（インプ・フォロワー・売上など）
- 数値に表れない収穫（気づき・学び・仕組み化・習慣化など）を両方含める
- STEP 4.5 で取得した W001/W003 推移表の数値（IMP変化・フォロー増）を根拠として活用する

## ▼ 悪かったこと、できなかったこと
- 事実ベースで淡々と書く。自己攻撃・言い訳なし
- STEP 4.5 の推移表でポスト数・IMP が伸びていない部分があれば構造的問題として記述する
- STEP 3.5 の X プロフ導線指標は、**矢印のついた率の変化だけ**を「有意な変化」として根拠に使う。矢印のない率の変化は、検出力が足りないだけの場合があるので、「上がった／下がった」と断定しない。投稿インプ中央値も、矢印があるとき（中央値が有意に変わったとき）だけ根拠に使う。投稿本数・総インプ・プロフ・フォロー・note到達は検定していないので、増減の事実だけを書く

## ▼ 次月への改善、やるべきこと
- STEP 5 で計画ファイルを読み込めた場合：`## 目標` の数値（note収益・X IMP）・note 価格と本数・X 投稿頻度を具体数字として明記する
- STEP 5 で計画ファイルがない場合：方針レベルのみ記述し「翌月のマネタイズ計画が未策定」と添える
- 来月の残り週数を意識した現実的な計画にする

---

# STEP 7: ファイル保存

以下のパスに月報ファイルを保存する：
`[REPO_ROOT]/docs/reports/monthly/[month_id].md`

## ファイルフォーマット

- フォロワー数は X → threads → note の順。増減がマイナスのときは `+` を付けず `（-23）` のように書く
- `[affiliate]`（Amazon アソシエイト等）は自動で取れないため **0円** で保存する（Xクリエイター収益と同じく、実額が分かったら手で更新）
- `[total]` ＝ Xクリエイター収益 ＋ note ＋ アフィリエイト

```markdown
---
title: 月報 [month_label]
---

## ＜[month_label]度結果＞

◆ フォロワー数
　・X: [fw_end]人（+[fw_diff]）
　・threads: [thr_end]人（+[thr_diff]）
　・note: [note_end]人（+[note_diff]）

◆ マネタイズ
　・Xクリエイター収益: [x_revenue]円
　・note（有料記事）: [note_sales_fmt]円
　・アフィリエイト：[affiliate]円
　合計: [total]円

[STEP 3.5 の funnel_block（10 行）をそのまま貼る]

◆ 1か月を振り返って総評

[AI生成：総評]

▼ 良かったこと、できたこと

・[AI生成]

▼ 悪かったこと、できなかったこと

・[AI生成]

▼ 次月への改善、やるべきこと

・[AI生成：翌月計画ファイルの目標・価格・本数・投稿頻度に基づく具体数字＋方針。計画ファイルがない月は方針レベルのみ]
```

---

# STEP 8: インデックス更新

`docs/reports/monthly/index.md` の適切な位置に追記する（既存の場合はスキップ）：

```markdown
- [[month_label]]([month_id].md)
```

---

# STEP 9: Git コミット & GitHub MCP プッシュ

**9-1. ローカルコミット**

```bash
bash $(git -C /root/xClaude rev-parse --show-toplevel)/scripts/commit_and_sync.sh \
  "report(monthly): [month_label]の月報を追加" \
  docs/reports/monthly/[month_id].md \
  docs/reports/monthly/index.md
```

- **対象パスを必ず渡す。** 省略すると `git add -A` にフォールバックし、他セッションの未コミット作業を巻き込む（2026-08-14 に `/record` で実際に発生）。

**9-2. GitHub MCP で master にプッシュ**

`git diff HEAD~1 --name-only` で変更ファイル一覧を取得し、各ファイルを Read ツールで読み込む。その後 `mcp__github__push_files` ツールで master に直接プッシュする：

- owner: `useakat`
- repo: `xClaude`
- branch: `master`
- files: 変更ファイルの path と content のリスト
- message: `report(monthly): [month_label]の月報を追加`

---

# 完了報告

まず以下のサマリーを表示する：

```
✅ 月報作成完了: [month_label]
   X フォロワー: [fw_start] → [fw_end]（+[fw_diff]）
   note売上: [note_sales_fmt]円
   Xクリエイター収益: [x_revenue]円（取得不可の場合は 0円。実値が判明後に手動更新）
   アフィリエイト: [affiliate]円（自動取得なし。0円で保存。実額が判明後に手動更新）
   保存先: docs/reports/monthly/[month_id].md
```

**続けて、保存した月報ファイルを Read ツールで読み込み、月報の全文（front matter を除く本文すべて）をそのまま表示する。** サマリーや抜粋・箇条書きへの要約に置き換えず、保存したフォーマットのまま月報全体をユーザーに見せること。ユーザーが確認・修正判断をその場でできるようにするのが目的。
