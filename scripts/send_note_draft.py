#!/usr/bin/env python3
"""
note.com に記事を下書き保存するスクリプト。

使い方:
    python3 send_note_draft.py "タイトル" "本文（Markdown）"
    python3 send_note_draft.py "タイトル" < article.md
    python3 send_note_draft.py "タイトル" --base-dir path/to/article --eyecatch thumbnail.png < article.md

本文中の Markdown 画像記法 ![alt](path) は、ローカルファイルなら note にアップロードして
figure タグとして埋め込む（--no-images で無効化）。--eyecatch でアイキャッチも設定できる。

note の非公開 API を使っているため、note 側の仕様変更で動かなくなることがある。
その場合は下書き本文だけ保存し、画像は note.com 上で手動設定に切り替えること。
"""
import os
import sys
import uuid
import re
import json
import argparse
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

NOTE_SESSION = os.getenv("NOTE_SESSION")  # .env に _note_session_v5 の値を設定

MIME_BY_SUFFIX = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
}


def _headers(json_body: bool = True) -> dict:
    h = {
        "User-Agent": "Mozilla/5.0",
        "Cookie": f"_note_session_v5={NOTE_SESSION}",
        "Accept": "application/json",
        "X-Requested-With": "XMLHttpRequest",
    }
    if json_body:
        h["Content-Type"] = "application/json"
    return h


def _mime_of(path: Path) -> str:
    mime = MIME_BY_SUFFIX.get(path.suffix.lower())
    if not mime:
        raise ValueError(f"対応していない画像形式です: {path.name}")
    return mime


def _image_size(path: Path) -> tuple:
    """画像の (幅, 高さ) を返す。Pillow が無い・読めない場合は (None, None)。"""
    try:
        from PIL import Image

        with Image.open(path) as im:
            return im.size
    except Exception:
        return (None, None)


def upload_body_image(path: Path) -> dict:
    """本文用の画像を S3 へアップロードし、埋め込み用の情報を返す。

    ① note に presigned POST を要求 → ② 返ったフィールドごと S3 に multipart POST。
    x-amz-security-token を含む全フィールドをそのまま送らないと 403 になる。
    リクエストのキーは `filename`（2026-08 の仕様変更。旧 `file_name` は invalid_param で 400）。
    埋め込み URL はレスポンスの `url` をそのまま使う（`post.key` は `img/` を含むため連結すると重複する）。
    """
    mime = _mime_of(path)

    r = requests.post(
        "https://note.com/api/v3/images/upload/presigned_post",
        headers=_headers(),
        json={"content_type": mime, "filename": path.name},
        timeout=30,
    )
    r.raise_for_status()
    data = r.json()["data"]
    action = data["action"]
    fields = data["post"]

    with path.open("rb") as fp:
        r2 = requests.post(
            action,
            data=fields,
            files={"file": (path.name, fp, mime)},
            timeout=120,
        )
    r2.raise_for_status()

    width, height = _image_size(path)
    return {
        "src": data["url"],
        "width": width,
        "height": height,
    }


def upload_eyecatch(note_id, path: Path) -> str:
    """アイキャッチ（サムネイル）画像をアップロードして URL を返す。

    本文画像と違い note のサーバへ直接 multipart で送る。note_id を同梱すると
    その下書きに紐づくため draft_save 側での指定は不要。MIME 型を明示しないと 500 になる。
    """
    mime = _mime_of(path)
    width, height = _image_size(path)

    with path.open("rb") as fp:
        r = requests.post(
            "https://note.com/api/v1/image_upload/note_eyecatch",
            headers=_headers(json_body=False),
            data={
                "note_id": str(note_id),
                "width": str(width or 1920),
                "height": str(height or 1005),
            },
            files={"file": (path.name, fp, mime)},
            timeout=120,
        )
    if r.status_code not in (200, 201):
        r.raise_for_status()
    return r.json()["data"]["url"]


_BR = "\x00BR\x00"        # keep_lines: 段落内の改行の目印
_EMPTY = "\x00EMPTY\x00"  # keep_lines: 場面の切れ目（空行2つ以上）の目印


def get_note_key(note_id) -> str:
    """下書きの ID から、その下書きの key（n…）を引く。下書き一覧から探す。"""
    for page in range(1, 20):
        r = requests.get(
            f"https://note.com/api/v2/note_list/contents?status=draft&page={page}",
            headers=_headers(False),
            timeout=30,
        )
        r.raise_for_status()
        data = r.json()["data"]
        for n in data.get("notes", []):
            if n.get("id") == int(note_id) and n.get("key"):
                return n["key"]
        if data.get("isLastPage"):
            break
    raise RuntimeError(f"下書き {note_id} の key が見つかりません")


def get_note_embed_key(url: str, note_key: str) -> tuple:
    """note 記事 URL のカード表示用の embedded-content-key を note に発行してもらう。

    エディタが URL の行で Enter を押したときに呼ぶ API（POST /api/v1/embed）と同じもの。
    multipart/form-data で url・height・embeddable_type・embeddable_key を送る。
    embeddable_key には、カードにする記事ではなく、カードを置く下書き自身の key を入れる。
    キーは URL ごとではなく、カードを作るたびに別の値が発行される。

    戻り値は (キー, <figure> の中に入れる iframe の HTML)。エディタが保存するカードは
    <figure …><iframe class="note-embed" height="211" …></iframe></figure> の形で、iframe が
    空だとカードとして表示されない。
    """
    headers = _headers(False)   # multipart の Content-Type は requests に任せる
    r = requests.post(
        "https://note.com/api/v1/embed",
        headers=headers,
        files={
            "url": (None, url),
            "height": (None, "211"),
            "embeddable_type": (None, "Note"),
            "embeddable_key": (None, note_key),
        },
        timeout=30,
    )
    r.raise_for_status()
    ec = r.json()["data"]["embedded_content"]
    iframe = ec["html_for_embed"].replace('height=""', 'height="211"', 1)
    if 'tabindex=' not in iframe:
        iframe = iframe.replace("></iframe>", ' tabindex="-1"></iframe>', 1)
    return ec["key"], iframe


def _group_plain_lines(lines: list) -> list:
    """keep_lines 用の前処理。連続する地の文の行を1行にまとめる。

    - 空行で区切られたまとまり（連続する地の文の行）を、_BR でつないだ1行にする
    - 空行が2つ以上続く箇所では、前の段落の最後に _BR を足す（段落の最後に空行が1つ入る）。
      前が見出し・画像などで足せないときだけ、_EMPTY の行（空の段落）を置く
    - 見出し・画像・引用・コードブロック・コメント・水平線は、まとめずにそのまま通す
    """
    def is_block(line: str) -> bool:
        t = line.strip()
        return (
            line.startswith(("# ", "## ", "### ", "```"))
            or t.startswith(("![", ">", "<!--"))
            or t in ("---", "***", "___")
        )

    out = []
    buf = []
    blanks = 0
    in_code = False

    last_plain = False   # out の最後が地の文の段落かどうか

    def flush():
        nonlocal last_plain
        if buf:
            out.append(_BR.join(buf))
            buf.clear()
            last_plain = True

    for line in lines:
        if line.startswith("```"):
            flush()
            in_code = not in_code
            out.append(line)
            last_plain = False
            blanks = 0
            continue
        if in_code:
            out.append(line)
            continue
        if line.strip() == "":
            flush()
            blanks += 1
            continue
        if blanks >= 2 and out:
            if last_plain:
                out[-1] += _BR          # 前の段落の最後に改行を足す（空の段落は作らない）
            else:
                out.append(_EMPTY)      # 前が見出し・画像などのときだけ空の段落で空ける
        blanks = 0
        if is_block(line):
            flush()
            out.append(line)
            last_plain = False
        else:
            buf.append(line)
    flush()
    return out


def md_to_note_html(
    md_text: str,
    image_resolver=None,
    keep_lines: bool = False,
    keep_hr: bool = False,
    note_cards: bool = False,
    embed_key_resolver=None,
) -> str:
    """Markdown を note の内部 HTML 形式に変換する。

    image_resolver は ![alt](path) の path を受け取り、埋め込み情報 dict または
    None（＝変換せずそのまま残す）を返す関数。

    keep_lines=True にすると、X 用の本文のように「数行のまとまり＋空行」で組んだ文章の
    見た目を保つ：連続する行を1段落にまとめて行内改行（<br>）にし、空行2つ以上は
    1行ぶんの空きにし、見出し（H2）が無ければ目次を入れない。既定（False）は従来どおり。

    keep_hr=True にすると、`---` の行を区切り線（<hr>）にする。既定（False）は従来どおり、
    水平線は note の本文では使わないので読み飛ばす（W002 などの `---` を変えないため）。

    note_cards=True にすると、単独行の note 記事 URL（https://note.com/<ユーザー>/n/n…）を
    カード表示の埋め込み（<figure embedded-service="note">）にする。既定（False）は普通の段落。
    embed_key_resolver は (url, identifier) を受け取って (embedded-content-key, iframe の HTML)
    を返す関数。カードはキーと iframe が無いと表示されない。None のときはどちらも無しで出力する。
    """
    lines = md_text.strip().split("\n")
    if keep_lines:
        lines = _group_plain_lines(lines)
    parts = []
    in_code_block = False
    code_lines = []
    # 目次は導入（最初の H2 の手前）に置く。ここでは位置だけ覚えておき、最後に差し込む
    toc_index = None

    img_pattern = re.compile(r"^!\[([^\]]*)\]\(([^)]+)\)\s*$")
    # 画像の直後に置いた `> …` の行は、その画像のキャプション（figcaption）にする。
    # note のエディタは alt を画面に表示するため、説明文は alt ではなくここに入れる。
    caption_pattern = re.compile(r"^>\s?(.*)$")
    last_figure_index = None   # 直前に出力した figure の parts 上の位置
    note_url_pattern = re.compile(r"^https://note\.com/[^/\s]+/n/(n[0-9a-f]+)$")

    for line in lines:
        uid = str(uuid.uuid4())

        # コードブロック処理
        if line.startswith("```"):
            if not in_code_block:
                in_code_block = True
                code_lines = []
            else:
                in_code_block = False
                code_html = "<br>".join(code_lines)
                parts.append(f'<pre name="{uid}" id="{uid}"><code>{code_html}</code></pre>')
            continue

        if in_code_block:
            code_lines.append(line.replace("<", "&lt;").replace(">", "&gt;"))
            continue

        if line.strip() == "":
            continue

        if line == _EMPTY:
            # note のエディタが空行に対して出す形（<p><br></p>）に合わせる
            parts.append(f'<p name="{uid}" id="{uid}"><br></p>')
            continue

        # HTML コメント行（`<!-- ハッシュタグ -->` など）は本文に出さない
        if line.strip().startswith("<!--"):
            continue

        # H1 は記事タイトル（note 側で別に設定する）なので本文に出さない
        if line.startswith("# "):
            continue

        # 水平線は、既定では note の本文では使わない。keep_hr=True のときだけ区切り線にする
        if line.strip() in ("---", "***", "___"):
            if keep_hr:
                parts.append(f'<hr name="{uid}" id="{uid}">')
            continue

        # 単独行の note 記事 URL は、note_cards=True のときカード表示の埋め込みにする
        if note_cards:
            url_line = line.strip()
            trailing_gap = url_line.endswith(_BR)   # 後ろに空行2つ以上が続いた印
            if trailing_gap:
                url_line = url_line[: -len(_BR)].strip()
            cm_note = note_url_pattern.match(url_line)
            if cm_note:
                src = url_line
                key_attr = ""
                iframe_html = "\n"
                if embed_key_resolver is not None:
                    embed_key, iframe_html = embed_key_resolver(src, cm_note.group(1))
                    key_attr = f' embedded-content-key="{embed_key}"'
                parts.append(
                    f'<figure name="{uid}" id="{uid}" data-src="{src}" '
                    f'data-identifier="{cm_note.group(1)}" embedded-service="note"{key_attr}>{iframe_html}</figure>'
                )
                if trailing_gap:
                    gap_uid = str(uuid.uuid4())
                    parts.append(f'<p name="{gap_uid}" id="{gap_uid}"><br></p>')
                last_figure_index = None
                continue

        # 画像行（単独行の ![alt](path) のみ figure に変換する）
        m = img_pattern.match(line.strip())
        if m:
            info = image_resolver(m.group(2)) if image_resolver else None
            if info:
                size = ""
                if info.get("width") and info.get("height"):
                    size = f' width="{info["width"]}" height="{info["height"]}"'
                # figcaption は省略できない。無いとエディタが下書きを開けず 404 になる
                # （2026-08-13 検証。note 自身の出力にも data-align と空の figcaption が入る）
                # alt は空にする。note のエディタは alt を画面に表示してしまい、note 自身の
                # 出力も alt="" のため（2026-08-15）。説明文は次行の `> …` で figcaption へ。
                last_figure_index = len(parts)
                parts.append(
                    f'<figure name="{uid}" id="{uid}" data-align="center">'
                    f'<img src="{info["src"]}" alt=""{size}>'
                    f"<figcaption></figcaption></figure>"
                )
            else:
                # 解決できなかった画像は、壊れたリンクにせず元の記法を残す
                escaped = line.strip().replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                parts.append(f'<p name="{uid}" id="{uid}">{escaped}</p>')
                last_figure_index = None
            continue

        # 画像の直後の `> …` はキャプション。直前の figure の figcaption に流し込む
        cm = caption_pattern.match(line.strip())
        if cm and last_figure_index is not None:
            cap = cm.group(1).strip().replace("<", "&lt;").replace(">", "&gt;")
            parts[last_figure_index] = parts[last_figure_index].replace(
                "<figcaption></figcaption>", f"<figcaption>{cap}</figcaption>"
            )
            last_figure_index = None
            continue

        last_figure_index = None

        # インライン変換
        def convert_inline(text):
            text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
            # URL に括弧を含むリンク（Wikipedia の …/Opportunity_(rover) など）を
            # 最初の ")" で打ち切らないよう、括弧1段のネストを許す
            text = re.sub(
                r"\[([^\]]+)\]\(((?:[^()\s]|\([^()\s]*\))+)\)",
                r'<a href="\2">\1</a>',
                text,
            )
            return text

        if line.startswith("## "):
            if toc_index is None:
                toc_index = len(parts)  # 最初の H2 の直前＝導入の直後
            parts.append(f'<h2 name="{uid}" id="{uid}">{convert_inline(line[3:])}</h2>')
        elif line.startswith("### "):
            parts.append(f'<h3 name="{uid}" id="{uid}">{convert_inline(line[4:])}</h3>')
        else:
            html = "<br>".join(convert_inline(seg) for seg in line.split(_BR))
            parts.append(f'<p name="{uid}" id="{uid}">{html}</p>')

    # keep_lines で見出しが無い記事には目次を入れない（中身のない目次になるため）
    if not (keep_lines and toc_index is None):
        toc_uid = str(uuid.uuid4())
        toc = f'<table-of-contents name="{toc_uid}" id="{toc_uid}"><br></table-of-contents>'
        parts.insert(toc_index if toc_index is not None else 0, toc)

    return "\n".join(parts)


def create_draft(
    title: str,
    body_md: str,
    base_dir: Path = None,
    eyecatch: Path = None,
    upload_images: bool = True,
    note_id: int = None,
    keep_lines: bool = False,
    keep_hr: bool = False,
    note_cards: bool = False,
) -> dict:
    """下書きを保存する。

    note_id を渡すとその下書きを上書き更新し、省略すると新規作成する。
    画像アップロードだけ失敗したときに下書きを増やさず再実行できるようにするための引数。
    """
    base_dir = Path(base_dir) if base_dir else Path.cwd()
    uploaded = []
    failed = []
    cache = {}

    def resolve(src: str):
        # すでにホストされている画像はアップロード不要でそのまま埋め込む
        if src.startswith(("http://", "https://")):
            return {"src": src, "width": None, "height": None}
        if not upload_images or src.startswith("data:"):
            return None
        if src in cache:
            return cache[src]
        path = (base_dir / src).resolve()
        if not path.is_file():
            failed.append(f"{src}（ファイルが見つかりません）")
            cache[src] = None
            return None
        try:
            info = upload_body_image(path)
            uploaded.append(src)
        except Exception as e:
            failed.append(f"{src}（{type(e).__name__}: {e}）")
            info = None
        cache[src] = info
        return info

    # ① 下書きを新規作成（ID を取得）。note_id 指定時は既存の下書きを使う
    reused = note_id is not None
    note_key = None
    if note_id is None:
        r1 = requests.post(
            "https://note.com/api/v1/text_notes",
            headers=_headers(),
            json={"draft": True, "name": title},
            timeout=30,
        )
        r1.raise_for_status()
        note_id = r1.json()["data"]["id"]
        note_key = r1.json()["data"].get("key")

    body_html = md_to_note_html(
        body_md,
        image_resolver=resolve,
        keep_lines=keep_lines,
        keep_hr=keep_hr,
        note_cards=note_cards,
        embed_key_resolver=(
            (lambda u, ident: get_note_embed_key(u, note_key or get_note_key(note_id)))
            if note_cards
            else None
        ),
    )

    # ② 本文とタイトルを保存
    r2 = requests.post(
        f"https://note.com/api/v1/text_notes/draft_save?id={note_id}",
        headers=_headers(),
        json={"name": title, "body": body_html},
        timeout=60,
    )
    r2.raise_for_status()

    # ③ アイキャッチ（任意）
    eyecatch_url = None
    if eyecatch:
        eyecatch_path = Path(eyecatch)
        if not eyecatch_path.is_absolute():
            eyecatch_path = (base_dir / eyecatch_path).resolve()
        try:
            eyecatch_url = upload_eyecatch(note_id, eyecatch_path)
        except Exception as e:
            failed.append(f"eyecatch {eyecatch}（{type(e).__name__}: {e}）")

    return {
        "note_id": note_id,
        "mode": "update" if reused else "create",
        "edit_url": f"https://note.com/notes/{note_id}/edit",
        "eyecatch_url": eyecatch_url,
        "uploaded_images": uploaded,
        "failed_images": failed,
    }


def main():
    ap = argparse.ArgumentParser(description="note.com に記事を下書き保存する")
    ap.add_argument("title", help="記事タイトル")
    ap.add_argument("body", nargs="?", help="本文 Markdown（省略時は標準入力）")
    ap.add_argument(
        "--base-dir",
        help="本文中の画像相対パスの基準ディレクトリ（既定: カレントディレクトリ）",
    )
    ap.add_argument("--eyecatch", help="アイキャッチ画像のパス（1280x672 推奨）")
    ap.add_argument(
        "--note-id",
        type=int,
        help="既存の下書き ID。指定するとその下書きを上書き更新する"
        "（画像だけ失敗したときの再実行用。省略時は新規作成）",
    )
    ap.add_argument(
        "--no-images",
        action="store_true",
        help="本文中の画像をアップロードせず Markdown のまま残す",
    )
    ap.add_argument(
        "--keep-lines",
        action="store_true",
        help="X 用の本文のように「数行のまとまり＋空行」で組んだ文章の見た目を保つ"
        "（連続する行を1段落にまとめて行内改行にし、空行2つ以上は1行空け、"
        "見出しが無ければ目次を入れない）",
    )
    ap.add_argument(
        "--keep-hr",
        action="store_true",
        help="`---` の行を区切り線にする（既定は従来どおり読み飛ばす）",
    )
    ap.add_argument(
        "--note-cards",
        action="store_true",
        help="単独行の note 記事 URL をカード表示の埋め込みにする（既定は普通の段落）",
    )
    args = ap.parse_args()

    # クラウドのセッション（NOTE_SESSION が無い）では、VPS の postcal の中継に切り替える。
    # 本文中のローカル画像は中継できない（サムネイルのみ）。
    if not NOTE_SESSION and os.getenv("NOTEBOOKLM_RELAY_URL"):
        if args.keep_lines or args.keep_hr or args.note_cards:
            print("ERROR: --keep-lines / --keep-hr / --note-cards は中継経由の保存では使えません", file=sys.stderr)
            sys.exit(1)
        import subprocess
        client = os.path.join(os.path.dirname(os.path.abspath(__file__)), "postcal_relay_client.py")
        cmd = [sys.executable, client, "note-draft", args.title, "--base-dir", args.base_dir or "."]
        if args.eyecatch:
            cmd += ["--eyecatch", args.eyecatch]
        if args.note_id:
            cmd += ["--note-id", str(args.note_id)]
        body = args.body if args.body is not None else sys.stdin.read()
        sys.exit(subprocess.run(cmd, input=body, text=True).returncode)

    if not NOTE_SESSION:
        print("ERROR: NOTE_SESSION が .env に設定されていません", file=sys.stderr)
        sys.exit(1)

    body = args.body if args.body is not None else sys.stdin.read().strip()
    if not body:
        print("ERROR: 本文が空です", file=sys.stderr)
        sys.exit(1)

    result = create_draft(
        args.title,
        body,
        base_dir=args.base_dir,
        eyecatch=args.eyecatch,
        upload_images=not args.no_images,
        note_id=args.note_id,
        keep_lines=args.keep_lines,
        keep_hr=args.keep_hr,
        note_cards=args.note_cards,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result["failed_images"]:
        # 画像が1点でも欠けた下書きは未完成。気づかず次の工程へ進まないよう明示する
        print(
            f"\nERROR: 画像 {len(result['failed_images'])} 点のアップロードに失敗しました。"
            "この下書きは未完成です。原因を直したうえで、"
            f"同じ下書きに --note-id {result['note_id']} を付けて再実行してください"
            "（新しい下書きを作らないため）。",
            file=sys.stderr,
        )
        sys.exit(2)


if __name__ == "__main__":
    main()
