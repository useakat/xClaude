#!/usr/bin/env python3
"""無料 note 用のサムネイル（文字が主役の型）を作る。

型（2026-12-12 セシリア・ペイン記事で確定）:
  - 背景: 紺地に細かい星
  - 文字: 白の極太ゴシック。3行・1行6〜7字までが目安。強調の1語だけ黄色
  - 帯:   下端に虹色の帯と黒い縞。縞の位置は記事タイトルから決まる（記事ごとに違う並び）
  - ロゴ: 帯の右端、縞のない部分に黒で置く

使い方:
  python3 scripts/make_note_thumbnail.py \\
      --title "<記事タイトル（縞の位置を決める種になる）>" \\
      --line "その発見を、" --line "彼女は論文の" --line "結論から*消した*" \\
      --out projects/.../output/images/thumbnail.png

  --line は行の数だけ並べる。黄色にしたい語を * で囲む（1か所だけにする）。
  文字が横幅・高さに収まらないときは、収まる大きさまで自動で小さくする。
  有料記事（W002・執念の物語）の写真ふうサムネイルは対象外（そちらは /lovart で作る）。
"""
import argparse
import colorsys
import hashlib
import random
import re
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

REPO = Path(__file__).resolve().parent.parent
FONT = REPO / "assets/fonts/NotoSansJP-wght.ttf"
LOGO_MASK = REPO / "assets/logo/yohn_logo_bold_mask.png"

W, H = 1280, 672          # note のサムネイルの規定サイズ
BAND = 84                 # 下端の帯の高さ
LOGO_TAB = 214            # 帯の右端、ロゴを置く区画の幅
NAVY = (11, 26, 58)
STRIPE = (5, 7, 15)       # 縞・区切り線・ロゴの黒
WHITE = "white"
YELLOW = "#ffd400"

DEFAULT_SIZE = 136        # 文字の大きさ（3行のときの基準）
LINE_RATIO = 186 / 136    # 行送り ÷ 文字の大きさ
MAX_TEXT_W = W - 2 * 60   # 文字の横幅の上限
MIN_MARGIN_V = 28         # 文字の上下に最低限あける余白


def _font(size: int, weight: int = 900) -> ImageFont.FreeTypeFont:
    f = ImageFont.truetype(str(FONT), size)
    f.set_variation_by_axes([weight])
    return f


def _background() -> Image.Image:
    """紺地に星。星の配置は毎回同じ（型の一部）。"""
    r = random.Random(5)
    im = Image.new("RGB", (W, H), NAVY)
    for _ in range(520):
        x, y = r.randint(0, W - 1), r.randint(0, H - BAND - 1)
        b = r.choice([70, 80, 90, 100, 110, 130, 150])
        im.putpixel((x, y), (b, b, min(255, b + 25)))
    stars = Image.new("RGB", (W, H), (0, 0, 0))
    sd = ImageDraw.Draw(stars)
    for _ in range(26):
        x, y = r.randint(0, W), r.randint(0, H - BAND)
        s = r.choice([1, 1, 2])
        b = r.randint(150, 215)
        sd.ellipse([x - s, y - s, x + s, y + s], fill=(b, b, 255 if b > 200 else b + 20))
    return ImageChops.add(im, stars.filter(ImageFilter.GaussianBlur(0.8)))


def _band(im: Image.Image, title: str) -> None:
    """下端の帯。虹色の地は毎回同じ、黒い縞の位置だけタイトルから決める。"""
    d = ImageDraw.Draw(im)
    y0 = H - BAND
    for x in range(W):
        r, g, b = colorsys.hsv_to_rgb(0.78 * (1 - x / W), 0.85, 0.95)
        d.line([x, y0, x, H], fill=(int(r * 255), int(g * 255), int(b * 255)))
    tab0 = W - LOGO_TAB
    rnd = random.Random(int(hashlib.sha256(title.encode()).hexdigest(), 16))
    for _ in range(34):
        x = rnd.randint(10, W - 10)
        w = rnd.choice([2, 2, 3, 4, 7])
        if x + w < tab0 - 4:          # ロゴの区画には縞を入れない
            d.line([x, y0, x, H], fill=STRIPE, width=w)
    d.line([tab0, y0, tab0, H], fill=STRIPE, width=6)
    mask = Image.open(LOGO_MASK)
    s = min((BAND - 8) / mask.height, (LOGO_TAB - 22) / mask.width)
    logo = mask.resize((int(mask.width * s), int(mask.height * s)), Image.LANCZOS)
    im.paste(STRIPE, (tab0 + 3 + (LOGO_TAB - 3 - logo.width) // 2, y0 + (BAND - logo.height) // 2), logo)


def _parse_line(line: str) -> list:
    """'結論から*消した*' → [('結論から', 白), ('消した', 黄)]"""
    parts = []
    for i, seg in enumerate(re.split(r"\*", line)):
        if seg:
            parts.append((seg, YELLOW if i % 2 == 1 else WHITE))
    return parts


def _text(im: Image.Image, rows: list, size: int) -> int:
    """文字を上下左右の中央に置く。収まらなければ小さくする。使った大きさを返す。"""
    d = ImageDraw.Draw(im)
    area_h = H - BAND
    while True:
        f = _font(size)
        lh = round(size * LINE_RATIO)
        bb = d.textbbox((0, 0), "発見論", font=f)       # 漢字の実際の上下端
        ink_top, ink_bottom = bb[1], bb[3]
        total = (ink_bottom - ink_top) + lh * (len(rows) - 1)
        widest = max(sum(d.textlength(t, font=f) for t, _ in row) for row in rows)
        if (widest <= MAX_TEXT_W and total <= area_h - 2 * MIN_MARGIN_V) or size <= 40:
            break
        size -= 2
    top = (area_h - total) // 2 - ink_top
    for i, row in enumerate(rows):
        x = (W - sum(d.textlength(t, font=f) for t, _ in row)) / 2
        for t, color in row:
            d.text((x, top + i * lh), t, font=f, fill=color)
            x += d.textlength(t, font=f)
    return size


def make_thumbnail(title: str, lines: list, size: int = DEFAULT_SIZE) -> tuple:
    im = _background()
    _band(im, title)
    used = _text(im, [_parse_line(l) for l in lines], size)
    return im, used


def main():
    ap = argparse.ArgumentParser(description="無料 note 用のサムネイル（文字が主役の型）を作る")
    ap.add_argument("--title", required=True, help="記事タイトル（帯の縞の位置を決める種）")
    ap.add_argument("--line", action="append", required=True,
                    help="サムネイルに載せる1行。行の数だけ指定。黄色にする語を * で囲む")
    ap.add_argument("--out", required=True, help="出力先の PNG パス")
    ap.add_argument("--size", type=int, default=DEFAULT_SIZE,
                    help=f"文字の大きさの上限（既定 {DEFAULT_SIZE}。収まらなければ自動で小さくなる）")
    args = ap.parse_args()

    hot = sum(l.count("*") // 2 for l in args.line)
    if any(l.count("*") % 2 for l in args.line):
        sys.exit("ERROR: * の数が合いません（強調する語を *語* のように囲んでください）")
    if hot > 1:
        print(f"注意: 黄色の強調が {hot} か所あります（型では1か所だけ）", file=sys.stderr)

    im, used = make_thumbnail(args.title, args.line, args.size)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    im.save(out)
    print(f"保存: {out}（{W}x{H}px・文字 {used}px・{len(args.line)}行）")
    if used < args.size:
        print(f"注意: 文字が収まらないため {args.size}px → {used}px に小さくしました。"
              "1行を6〜7字までにすると大きく入ります", file=sys.stderr)


if __name__ == "__main__":
    main()
