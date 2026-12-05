#!/usr/bin/env python3
"""
自前のソース保管庫（プライベート RAG・段階 1）。NotebookLM の「ソースだけを根拠に答える」部分の代わり。

保管と取り出しだけを受け持つ。読んで答えるのは、このコマンドを呼んだ Claude 自身
（別の LLM は呼ばない。API キーも要らない）。

使い方:
  python3 scripts/rag.py create "<タイトル>"                  → ノートブック ID（rag:<番号>）を表示
  python3 scripts/rag.py list                                 → ノートブック一覧
  python3 scripts/rag.py add-source <id> <URL|PDF|テキストファイル> [--title T]
  python3 scripts/rag.py retry-failed <id>                    → 失敗したソースを同じ番号で取り直す
  python3 scripts/rag.py add-text <id> <タイトル> <ファイル|->   → 手持ちの文章をソースとして追加
  python3 scripts/rag.py list-sources <id>                    → ソース一覧（失敗したものも出す）
  python3 scripts/rag.py dump <id> [--source N] [--force]     → 全ソースの本文を段落番号つきで出力
  python3 scripts/rag.py delete-source <id> <ソース番号>
  python3 scripts/rag.py search <id> "<語 語 …>" ["<語 …>" …] [--limit N] [--source N]
      → 語を含む段落を探す（全文を読むには大きすぎるノートブック用）。問い合わせを複数並べられる。
        含む語の種類が多い段落から返す。日本語のソースは日本語、英語のソースは英語の語でしか当たらない
  python3 scripts/rag.py show <id> <ソース番号-段落番号> [--context N]
      → 段落を番号で指定して、前後と合わせて読む（例: 7-12、7-12..15）
  python3 scripts/rag.py import-nblm <NotebookLM の notebook_id> [--title T]
      → NotebookLM の notebook と同じソースを写す（rag:<番号> を表示）。まず自前で取得し、
        取れなかったものだけ NotebookLM が持っている本文で補う。同じ notebook をもう一度
        指定すると、増えたソースと前回失敗したソースだけを取り込む（--redo で全件取り直し）
  python3 scripts/rag.py sync <id>
      → 写し元の NotebookLM に増えたソースを取り込む（import-nblm の再実行と同じ。rag:<番号> で指定できる）。
        追加がなければ一覧の確認だけで終わる。前回使えなかったソースは取り直さない。
        NotebookLM に届かないときは終了コード 4

<id> は「rag:3」でも「3」でもよい。
段落番号は [ソース番号-段落番号]（例: [2-14]）。判定の根拠はこの番号で示す。

置き場所: 既定は /root/x-rag（環境変数 XRAG_DIR で変更可）。
  ソースは他者の著作物を含むため、公開リポジトリの外に置く。git には入れない。
  rag.db … ノートブック・ソース・段落    raw/ … 取り込んだ原本（HTML・PDF・テキスト）

取り込めなかったソース（有料記事・本文が取れないページなど）は、黙って飛ばさず
status=failed として残す。list-sources と dump の先頭に必ず表示する。
"""
import argparse
import hashlib
import json
import logging
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.parse
from datetime import datetime, timedelta, timezone

DATA_DIR = os.environ.get("XRAG_DIR", "/root/x-rag")
DB_PATH = os.path.join(DATA_DIR, "rag.db")
RAW_DIR = os.path.join(DATA_DIR, "raw")
JST = timezone(timedelta(hours=9))

MAX_PARA = 1200      # 1 段落の上限（字）。超えたら文の切れ目で分ける
MIN_TEXT = 200       # 本文がこれ未満なら「取り込み失敗」とみなす（字）
DUMP_LIMIT = 500_000  # dump の上限（字）。超えたら全文読みには大きすぎるので止める（--force で出す）
SAME_HOST_PAUSE = 4   # 秒。同じサイトへ続けて取りに行くときの間隔
FETCH_DEADLINE = 60   # 秒。1 ソースの取得全体の上限
MAX_BYTES = 60 * 1024 * 1024
# まずブラウザとして取りに行き、拒否（403・429）されたら自動取得だと名乗って 1 回だけ取り直す
# （Wikipedia はブラウザを装った自動取得を拒否し、名乗れば通す）
UA_BROWSER = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
UA_BOT = "xrag-fetch/0.1 (personal research archive; one-off fetch)"

logging.getLogger("pypdf").setLevel(logging.ERROR)  # 壊れた相互参照の警告が大量に出る PDF がある

SCHEMA = """
CREATE TABLE IF NOT EXISTS notebooks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sources (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  notebook_id INTEGER NOT NULL,
  seq INTEGER NOT NULL,            -- ノートブック内の通し番号（段落番号の前半）
  title TEXT NOT NULL DEFAULT '',
  origin TEXT NOT NULL DEFAULT '', -- URL かファイルパス
  kind TEXT NOT NULL DEFAULT '',   -- html / pdf / text
  status TEXT NOT NULL,            -- ok / failed
  error TEXT NOT NULL DEFAULT '',
  chars INTEGER NOT NULL DEFAULT 0,
  raw_path TEXT NOT NULL DEFAULT '',
  added_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS paragraphs (
  source_id INTEGER NOT NULL,
  seq INTEGER NOT NULL,
  text TEXT NOT NULL,
  PRIMARY KEY (source_id, seq)
);
CREATE INDEX IF NOT EXISTS idx_sources_nb ON sources(notebook_id, seq);
"""
# あとから足した列（既存の DB にも追加する）
EXTRA_COLUMNS = [
    ("notebooks", "nblm_id", "TEXT NOT NULL DEFAULT ''"),   # 写し元の NotebookLM notebook_id
    ("sources", "ext_id", "TEXT NOT NULL DEFAULT ''"),      # 写し元の NotebookLM source_id
]
BRIDGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "notebooklm_browser_bridge.py")


def now() -> str:
    return datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S")


def connect():
    os.makedirs(RAW_DIR, exist_ok=True)
    os.chmod(DATA_DIR, 0o700)
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    for table, col, decl in EXTRA_COLUMNS:
        if col not in [r["name"] for r in con.execute(f"PRAGMA table_info({table})")]:
            con.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
    # 全文検索の索引（3 文字単位。日本語も英語も部分一致で引ける）。段落の追加・削除に自動で追従する
    fresh = not con.execute("SELECT 1 FROM sqlite_master WHERE name='para_fts'").fetchone()
    con.executescript("""
CREATE VIRTUAL TABLE IF NOT EXISTS para_fts USING fts5(text, content='paragraphs', content_rowid='rowid', tokenize='trigram');
CREATE TRIGGER IF NOT EXISTS paragraphs_ai AFTER INSERT ON paragraphs BEGIN
  INSERT INTO para_fts(rowid, text) VALUES (new.rowid, new.text);
END;
CREATE TRIGGER IF NOT EXISTS paragraphs_ad AFTER DELETE ON paragraphs BEGIN
  INSERT INTO para_fts(para_fts, rowid, text) VALUES ('delete', old.rowid, old.text);
END;
""")
    if fresh:
        con.execute("INSERT INTO para_fts(para_fts) VALUES ('rebuild')")
    con.commit()
    return con


def die(msg: str, code: int = 1):
    print(f"❌ {msg}", file=sys.stderr)
    sys.exit(code)


def nb_id(s: str) -> int:
    m = re.fullmatch(r"(?:rag:)?(\d+)", s.strip())
    if not m:
        die(f"ノートブック ID の形式が不正です: {s}（例: rag:3）")
    return int(m.group(1))


def get_nb(con, s: str):
    n = con.execute("SELECT * FROM notebooks WHERE id=?", (nb_id(s),)).fetchone()
    if not n:
        die(f"ノートブックが見つかりません: {s}")
    return n


# ---------------- 本文の抽出 ----------------

class FetchError(Exception):
    pass


def _get(url: str, ua: str) -> tuple[int, bytes, str]:
    """curl で取得して (HTTP ステータス, 本文, Content-Type) を返す。

    Python 標準の urllib だと応答を返さず待たせ続けるサイトがある（jpl.nasa.gov など。
    curl なら 1 秒で返る。2026-12-04 に確認）ため、取得は curl に任せる。
    """
    with tempfile.TemporaryDirectory() as td:
        body, hdr = os.path.join(td, "body"), os.path.join(td, "hdr")
        cmd = ["curl", "-sS", "-L", "--compressed", "--max-time", str(FETCH_DEADLINE), "--connect-timeout", "15",
               "--max-redirs", "8", "--max-filesize", str(MAX_BYTES), "--proto", "=http,https",
               "-A", ua, "-H", "Accept-Language: ja,en;q=0.8",
               "-H", "Accept: text/html,application/xhtml+xml,application/pdf,*/*;q=0.8",
               "-o", body, "-D", hdr, "-w", "%{http_code}\t%{content_type}", "--", url]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=FETCH_DEADLINE + 10)
        except subprocess.TimeoutExpired:
            raise FetchError(f"{FETCH_DEADLINE} 秒以内に取得できませんでした") from None
        if r.returncode != 0:
            why = {28: f"{FETCH_DEADLINE} 秒以内に取得できませんでした", 6: "サイトが見つかりません（名前を引けない）",
                   63: f"ファイルが大きすぎます（{MAX_BYTES // 1024 // 1024}MB 超）"}.get(r.returncode)
            raise FetchError(why or f"取得に失敗しました（curl {r.returncode}: {(r.stderr or '').strip()[:150]}）")
        code, _, ctype = (r.stdout or "").partition("\t")
        data = open(body, "rb").read() if os.path.exists(body) else b""
        return int(code or 0), data, ctype.lower()


def fetch(url: str) -> tuple[bytes, str]:
    url = urllib.parse.quote(url, safe=":/?#[]@!$&'()*+,;=%~")   # 日本語を含む URL（Wikipedia など）
    code, data, ctype = _get(url, UA_BROWSER)
    if code in (403, 429):
        code, data, ctype = _get(url, UA_BOT)
    if code >= 400 or code == 0:
        raise FetchError(f"HTTP {code}（サイトが取得を拒否、またはページがありません）")
    if code == 202 or (len(data) < 5000 and b"verify that you're not a robot" in data):
        # ロボット判定は回避しない（サイト側の意思）。時間を置いて retry-failed するか、本文を add-text で入れる
        raise FetchError("サイトがロボット判定を求めていて取得できません（短時間に続けて取りに行くと出ます）")
    return data, ctype


def extract_html(data: bytes, url: str) -> tuple[str, str]:
    import trafilatura
    text = trafilatura.extract(data, url=url or None, include_comments=False, include_tables=True,
                               favor_recall=True) or ""
    title = ""
    try:
        meta = trafilatura.extract_metadata(data)
        title = (meta.title or "") if meta else ""
    except Exception:
        pass
    return text, title


def _pdf_pdfium(path: str) -> tuple[str, str]:
    import pypdfium2
    doc = pypdfium2.PdfDocument(path)
    try:
        pages = []
        for i in range(len(doc)):
            page = doc[i]
            tp = page.get_textpage()
            t = (tp.get_text_range() or "").replace("\r\n", "\n").replace("\r", "\n").strip()
            tp.close()
            page.close()
            if t:
                pages.append(f"（p.{i + 1}）\n{t}")
        title = ""
        try:
            title = (doc.get_metadata_dict() or {}).get("Title", "") or ""
        except Exception:
            pass
        return "\n\n".join(pages), title
    finally:
        doc.close()


def _pdf_pypdf(path: str) -> tuple[str, str]:
    from pypdf import PdfReader
    reader = PdfReader(path)
    pages = []
    for i, page in enumerate(reader.pages, 1):
        t = (page.extract_text() or "").strip()
        if t:
            pages.append(f"（p.{i}）\n{t}")
    title = ""
    try:
        title = (reader.metadata.title or "") if reader.metadata else ""
    except Exception:
        pass
    return "\n\n".join(pages), title


def extract_pdf(path: str) -> tuple[str, str]:
    """PDF の本文とタイトルを返す。pypdfium2（Chrome と同じ PDF エンジン）で読み、使えなければ pypdf。

    pypdf は日本語の文字の対応表の一部（UniJIS-UTF16-H など）に対応しておらず、JAXA の資料や
    修士論文が文字化けした（2026-12-05）。pypdfium2 は同じ PDF を正しく読め、10 倍以上速い。
    """
    try:
        import pypdfium2  # noqa: F401
    except ImportError:
        return _pdf_pypdf(path)
    try:
        text, title = _pdf_pdfium(path)
    except Exception:  # noqa: BLE001 — 壊れた PDF などは、もう一方で試す
        return _pdf_pypdf(path)
    if len(text.strip()) < MIN_TEXT:      # ほとんど取れないときも、もう一方で試す
        alt = _pdf_pypdf(path)
        if len(alt[0]) > len(text):
            return alt
    return text, title


def garbled_ratio(text: str) -> float:
    """文字化けの度合い（0〜1）。日本語の PDF には、pypdf が文字の対応表を読めず、
    ギリシャ文字・アルメニア文字・インド系の文字などが入り混じった列になるものがある
    （例: 「ϛογϣϯ ֎ઢ」）。そういう文字が全体に占める割合を返す。"""
    body = [c for c in text if not c.isspace()]
    if len(body) < 200:
        return 0.0
    odd = sum(1 for c in body if (0x0370 <= ord(c) <= 0x1FFF) or (0xA000 <= ord(c) <= 0xABFF))
    return odd / len(body)


def _join_lines(block: str) -> str:
    """PDF の行の折り返しをつなぐ。日本語どうしは詰め、英語は空白でつなぐ（行末ハイフンは外す）"""
    out = ""
    for ln in (x.strip() for x in block.split("\n")):
        if not ln:
            continue
        if not out:
            out = ln
        elif out.endswith("-") and ln[:1].islower():
            out = out[:-1] + ln
        elif ord(out[-1]) > 0x2E7F and ord(ln[0]) > 0x2E7F:
            out += ln
        else:
            out += " " + ln
    return out


def split_paragraphs(text: str, wrapped: bool = False) -> list[str]:
    """段落に分け、長すぎる段落は文の切れ目で分ける。短い行（見出しなど）は次の段落に付ける。

    wrapped=False（HTML・テキスト）: 改行 1 つが段落の区切り。
    wrapped=True（PDF）: 改行は行の折り返しなので、空行だけを区切りにして行をつなぐ。
    """
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if wrapped:
        blocks = [re.sub(r"[ \t]+", " ", _join_lines(b)).strip() for b in re.split(r"\n\s*\n", text)]
    else:
        blocks = [re.sub(r"[ \t]+", " ", b).strip() for b in re.split(r"\n+", text)]
    blocks = [b for b in blocks if b]
    out, carry = [], ""
    for b in blocks:
        b = (carry + "\n" + b).strip() if carry else b
        carry = ""
        if len(b) < 40 and not re.search(r"[。．.!?！？]$", b):
            carry = b      # 見出しらしい短い行は、次の段落の頭に付ける
            continue
        while len(b) > MAX_PARA:
            cut = max(b.rfind(p, 0, MAX_PARA) for p in ("。", ". ", "？", "！", "\n"))
            cut = cut + 1 if cut > MAX_PARA // 3 else MAX_PARA
            out.append(b[:cut].strip())
            b = b[cut:].strip()
        if b:
            out.append(b)
    if carry:
        out.append(carry)
    return out


_last_host = ""


def _pace(url: str):
    """同じサイトに続けて取りに行くときは少し間を空ける（ロボット判定を招かないため）"""
    global _last_host
    host = urllib.parse.urlsplit(url).netloc
    if host and host == _last_host:
        time.sleep(SAME_HOST_PAUSE)
    _last_host = host


def ingest(target: str) -> dict:
    """URL・PDF・テキストファイルから本文を取り出す。失敗しても例外にせず status=failed で返す"""
    res = {"origin": target, "kind": "", "title": "", "text": "", "raw": b"", "ext": "", "error": ""}
    try:
        if re.match(r"https?://", target):
            _pace(target)
            data, ctype = fetch(target)
            res["raw"] = data
            if "pdf" in ctype or data[:5] == b"%PDF-":
                res["kind"], res["ext"] = "pdf", ".pdf"
            else:
                res["kind"], res["ext"] = "html", ".html"
        else:
            if not os.path.isfile(target):
                raise FileNotFoundError(f"ファイルがありません: {target}")
            with open(target, "rb") as f:
                data = f.read()
            res["raw"] = data
            res["origin"] = os.path.abspath(target)
            low = target.lower()
            if low.endswith(".pdf") or data[:5] == b"%PDF-":
                res["kind"], res["ext"] = "pdf", ".pdf"
            elif low.endswith((".html", ".htm")):
                res["kind"], res["ext"] = "html", ".html"
            else:
                res["kind"], res["ext"] = "text", ".txt"
        if res["kind"] == "html":
            res["text"], res["title"] = extract_html(res["raw"], target if target.startswith("http") else "")
        elif res["kind"] == "text":
            res["text"] = res["raw"].decode("utf-8", errors="replace")
        # pdf は原本を保存してから読む（store 側）
    except Exception as e:  # noqa: BLE001 — 失敗は記録して続ける
        res["error"] = (str(e) if isinstance(e, FetchError) else f"{type(e).__name__}: {e}")[:300]
    return res


def store(con, nb, res: dict, title: str = "", replace=None, ext_id: str = "") -> dict:
    """本文を段落に分けて保存する。replace に既存のソース行を渡すと、同じ番号のまま取り直した結果で置き換える"""
    if replace is not None:
        seq = replace["seq"]
        con.execute("DELETE FROM paragraphs WHERE source_id=?", (replace["id"],))
        con.execute("DELETE FROM sources WHERE id=?", (replace["id"],))
        if replace["raw_path"] and os.path.isfile(replace["raw_path"]):
            os.remove(replace["raw_path"])
    else:
        seq = (con.execute("SELECT COALESCE(MAX(seq),0) FROM sources WHERE notebook_id=?", (nb["id"],)).fetchone()[0]) + 1
    raw_path = ""
    if res["raw"]:
        h = hashlib.sha256(res["raw"]).hexdigest()[:16]
        raw_path = os.path.join(RAW_DIR, f"nb{nb['id']}_{seq:03d}_{h}{res['ext']}")
        with open(raw_path, "wb") as f:
            f.write(res["raw"])
    text, err = res["text"], res["error"]
    if not err and res["kind"] == "pdf":
        try:
            text, ptitle = extract_pdf(raw_path)
            res["title"] = res["title"] or ptitle
            g = garbled_ratio(text)
            if g > 0.10:
                err = f"PDF の文字を読み取れませんでした（文字化けが {g:.0%}。日本語の PDF で起こります）"
        except Exception as e:  # noqa: BLE001
            err = f"PDF を読めませんでした（{type(e).__name__}: {e}）"[:300]
    paras = split_paragraphs(text, wrapped=res["kind"] == "pdf") if not err else []
    chars = sum(len(p) for p in paras)
    if not err and chars < MIN_TEXT:
        err = f"本文をほとんど取り出せませんでした（{chars} 字）。有料記事・JavaScript 必須のページ・画像だけの PDF の可能性があります"
    status = "failed" if err else "ok"
    final_title = (title or res["title"] or os.path.basename(res["origin"]) or res["origin"]).strip()[:200]
    cur = con.execute(
        "INSERT INTO sources (notebook_id, seq, title, origin, kind, status, error, chars, raw_path, added_at, ext_id) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (nb["id"], seq, final_title, res["origin"], res["kind"], status, err, chars if not err else 0, raw_path, now(),
         ext_id))
    if not err:
        con.executemany("INSERT INTO paragraphs (source_id, seq, text) VALUES (?,?,?)",
                        [(cur.lastrowid, i, p) for i, p in enumerate(paras, 1)])
    con.commit()
    return {"seq": seq, "status": status, "error": err, "chars": chars, "paras": len(paras), "title": final_title}


# ---------------- NotebookLM からの写し ----------------

ROBOT_SIGNS = ("confirm you are human", "verify that you're not a robot", "verify you are human",
               "are you a robot", "complete the security check")


def clean_nblm(text: str, flow: bool) -> str:
    """NotebookLM の本文から、リンク先の URL だけの行を落とす。

    flow=True（Web ページ）: NotebookLM はページの見えている文字をそのまま持っていて、
    文中のリンクの前後でも改行する。改行を段落の区切りとして扱えないので、全体を 1 本に
    つないで返す（段落は split_paragraphs が文の切れ目で分ける）。
    メニューやボタンの文字は落とさない。繰り返しを目印に消すと、文中で何度もリンクになる
    語（機関名など）まで文から抜けてしまうため。
    """
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"\]\(https?://[^)\s]*\)", "]", text)          # [文字](URL) の URL 部分
    lines = []
    for ln in text.split("\n"):
        t = ln.strip()
        if not t or re.fullmatch(r"(https?://\S+|javascript:\S*)", t):
            continue
        lines.append(t)
    if not flow:
        return "\n".join(lines)
    return re.sub(r" ([.,;:)])", r"\1", " ".join(lines))


def nblm_problem(url: str, raw: str, cleaned: str) -> str:
    """NotebookLM が持っている本文が、根拠として使えない中身でないかを調べる。使えなければ理由を返す。

    NotebookLM は取得に失敗したページも「ソース 1 件」として数える。中身が確認画面や
    別の論文の要旨でも、文字数だけ見ると取り込めたように見える（2026-12-05 に確認）。
    """
    host = urllib.parse.urlsplit(url).netloc.lower()
    low = raw.lower()
    if any(s in low[:3000] for s in ROBOT_SIGNS) and len(cleaned) < 3000:
        return "NotebookLM 側の中身がロボット確認の画面です（本文は取り込まれていません）"
    if "researchgate.net" in host and "request full-text" in low:
        return "論文の全文がありません（紹介ページ。並んでいるのは、この論文を引用した別の論文の要旨）"
    if ("youtube.com" in host or "youtu.be" in host) and ("show transcript" in low or "skip navigation" in low):
        return "動画の字幕が取り込まれていません（説明文と関連動画の一覧だけ）"
    return ""


def _export_nblm(con, nblm: str, nb, redo: bool, retry_failed: bool = True) -> list[dict]:
    """NotebookLM から、ソースの一覧と（まだ取り込んでいない分の）本文を取り出す。失敗したら BridgeFailed"""
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "sources.jsonl")
        cmd = [sys.executable, BRIDGE, "export-sources", nblm, out]
        if nb is not None and not redo:
            # 取り込み済みの分は本文を取り出さない（追加がなければ一覧の確認だけで終わる）
            done = [s["ext_id"] for s in con.execute(
                "SELECT ext_id FROM sources WHERE notebook_id=? AND ext_id<>''"
                + ("" if not retry_failed else " AND status='ok'"), (nb["id"],))]
            skip = os.path.join(tmp, "skip.txt")
            with open(skip, "w", encoding="utf-8") as f:
                f.write("\n".join(done))
            cmd += ["--skip", skip]
        r = subprocess.run(cmd, stdout=subprocess.DEVNULL)
        if r.returncode != 0 or not os.path.isfile(out):
            raise BridgeFailed("NotebookLM から本文を取り出せませんでした（ブリッジのエラーを確認してください）")
        with open(out, encoding="utf-8") as f:
            return [json.loads(ln) for ln in f if ln.strip()]


class BridgeFailed(Exception):
    pass


def cmd_import_nblm(args):
    """NotebookLM の notebook と同じソースを、自前の保管庫へ写す。

    ソースごとに、まず自前で取得して本文を抽出する（メニューなどが混ざらず、段落も保てる）。
    自前で取れなかったものだけ、NotebookLM が持っている本文で補う（VPS からの取得だけを
    拒否するサイトがあるため）。NotebookLM 側の中身も使えない場合は、理由を付けて失敗として残す。
    """
    con = connect()
    nblm = args.nblm_id.strip()
    nb = con.execute("SELECT * FROM notebooks WHERE nblm_id=?", (nblm,)).fetchone()
    try:
        _import_nblm(con, nblm, nb, args.title, args.redo)
    except BridgeFailed as e:
        die(str(e))


def cmd_sync(args):
    """写し元の NotebookLM に増えたソースを取り込む（check-fact-lim が判定の前に呼ぶ）。

    増えた分だけを取り込む。前回使えなかったソースは取り直さない（判定のたびに時間がかかるため。
    取り直すときは import-nblm をもう一度実行する）。
    写し元のない保管庫（create で作ったもの）では何もしない。NotebookLM に届かないときは
    終了コード 4 を返す（保管庫の中身はそのまま使える）。
    """
    con = connect()
    nb = get_nb(con, args.notebook)
    if not nb["nblm_id"]:
        print(f"rag:{nb['id']} は NotebookLM の写しではありません（同期するものはありません）")
        return
    try:
        _import_nblm(con, nb["nblm_id"], nb, "", False, retry_failed=False)
    except BridgeFailed as e:
        print(f"⚠ {e}。保管庫は前回の状態のままです", file=sys.stderr)
        sys.exit(4)


def _import_nblm(con, nblm: str, nb, title_arg: str, redo: bool, retry_failed: bool = True):
    rows = _export_nblm(con, nblm, nb, redo, retry_failed)
    if not rows:
        die("この notebook にはソースがありません")
    if nb is None:
        title = title_arg.strip() or f"NotebookLM {nblm[:8]} の写し"
        cur = con.execute("INSERT INTO notebooks (title, created_at, nblm_id) VALUES (?,?,?)", (title, now(), nblm))
        con.commit()
        nb = con.execute("SELECT * FROM notebooks WHERE id=?", (cur.lastrowid,)).fetchone()
    have = {s["ext_id"]: s for s in con.execute("SELECT * FROM sources WHERE notebook_id=?", (nb["id"],)) if s["ext_id"]}
    own = filled = failed = skipped = 0
    for row in rows:
        old = have.get(row["id"])
        if row.get("skipped") or (old is not None and old["status"] == "ok" and not redo):
            skipped += 1
            continue
        raw = row.get("content") or ""
        url = row.get("url") or ""
        title = row.get("title") or ""
        is_url = bool(re.match(r"https?://", url))
        r, own_err = None, ""
        if is_url:
            r = store(con, nb, ingest(url), replace=old, ext_id=row["id"])
            if r["status"] == "ok":
                own += 1
                _report(r)
                continue
            own_err = r["error"]
            old = con.execute("SELECT * FROM sources WHERE notebook_id=? AND seq=?", (nb["id"], r["seq"])).fetchone()
        # 自前で取れなかった、または URL のないソース（貼り付けた文章など）: NotebookLM の本文を使う
        cleaned = clean_nblm(raw, flow=is_url)
        err = row.get("error") or nblm_problem(url, raw, cleaned)
        if err and own_err:
            err = f"{err}／自前の取得: {own_err}"[:300]
        res = {"origin": url or title, "kind": "nblm", "title": title,
               "text": cleaned, "raw": raw.encode("utf-8"), "ext": ".txt", "error": err}
        r = store(con, nb, res, replace=old, ext_id=row["id"])
        if r["status"] == "ok":
            filled += 1
            print(f"✓ ソース {r['seq']}: {r['title']}（{r['chars']:,} 字・{r['paras']} 段落）"
                  f"{' ← NotebookLM の本文で補完' if is_url else ''}", flush=True)
        else:
            failed += 1
            _report(r)
    gone = [s for k, s in have.items() if k not in {row["id"] for row in rows}]
    print(f"--- rag:{nb['id']}  自前で取得 {own} 件・NotebookLM の本文で補完 {filled} 件・"
          f"使えないソース {failed} 件・取り込み済み {skipped} 件 ---")
    if gone:
        print(f"（NotebookLM 側で削除されたソースが {len(gone)} 件残っています: "
              f"{', '.join(str(s['seq']) for s in gone)}。消す場合は delete-source）")
    print(f"rag:{nb['id']}")


# ---------------- コマンド ----------------

def cmd_create(args):
    con = connect()
    cur = con.execute("INSERT INTO notebooks (title, created_at) VALUES (?,?)", (args.title.strip(), now()))
    con.commit()
    print(f"rag:{cur.lastrowid}")


def cmd_list(args):
    con = connect()
    rows = con.execute(
        "SELECT n.id, n.title, n.created_at, "
        "SUM(CASE WHEN s.status='ok' THEN 1 ELSE 0 END) ok, SUM(CASE WHEN s.status='failed' THEN 1 ELSE 0 END) ng, "
        "COALESCE(SUM(s.chars),0) chars FROM notebooks n LEFT JOIN sources s ON s.notebook_id=n.id "
        "GROUP BY n.id ORDER BY n.id").fetchall()
    if not rows:
        print("ノートブックはまだありません")
    for r in rows:
        print(f"rag:{r['id']}\t{r['title']}\tソース {r['ok'] or 0} 件（失敗 {r['ng'] or 0}）\t{r['chars']:,} 字\t{r['created_at']}")


def _report(r: dict):
    if r["status"] == "ok":
        print(f"✓ ソース {r['seq']}: {r['title']}（{r['chars']:,} 字・{r['paras']} 段落）", flush=True)
    else:
        print(f"⚠ ソース {r['seq']}: 取り込み失敗 — {r['error']}", flush=True)


def cmd_add_source(args):
    con = connect()
    nb = get_nb(con, args.notebook)
    rc = 0
    for t in args.targets:
        r = store(con, nb, ingest(t), args.title if len(args.targets) == 1 else "")
        _report(r)
        if r["status"] != "ok":
            rc = 2
    sys.exit(rc)


def cmd_retry_failed(args):
    """取り込みに失敗したソースを、同じ番号のまま取り直す"""
    con = connect()
    nb = get_nb(con, args.notebook)
    rows = con.execute("SELECT * FROM sources WHERE notebook_id=? AND status='failed' ORDER BY seq", (nb["id"],)).fetchall()
    if not rows:
        print("失敗したソースはありません")
        return
    still = 0
    for s in rows:
        if not re.match(r"https?://", s["origin"]) and not os.path.isfile(s["origin"]):
            print(f"- ソース {s['seq']}: 取り直せません（元が URL でもファイルでもない）", flush=True)
            still += 1
            continue
        r = store(con, nb, ingest(s["origin"]), replace=s)
        _report(r)
        still += r["status"] != "ok"
    print(f"--- 取り直し {len(rows)} 件 → 成功 {len(rows) - still} 件・失敗のまま {still} 件 ---")


def cmd_add_text(args):
    con = connect()
    nb = get_nb(con, args.notebook)
    data = sys.stdin.buffer.read() if args.file == "-" else open(args.file, "rb").read()
    res = {"origin": "(text)" if args.file == "-" else os.path.abspath(args.file), "kind": "text", "title": args.title,
           "text": data.decode("utf-8", errors="replace"), "raw": data, "ext": ".txt", "error": ""}
    r = store(con, nb, res, args.title)
    _report(r)
    sys.exit(0 if r["status"] == "ok" else 2)


def cmd_list_sources(args):
    con = connect()
    nb = get_nb(con, args.notebook)
    rows = con.execute("SELECT * FROM sources WHERE notebook_id=? ORDER BY seq", (nb["id"],)).fetchall()
    print(f"rag:{nb['id']} {nb['title']} — ソース {len(rows)} 件")
    for s in rows:
        if s["status"] == "ok":
            print(f"  {s['seq']}\t✓ {s['kind']}\t{s['chars']:,} 字\t{s['title']}\t{s['origin']}")
        else:
            print(f"  {s['seq']}\t⚠ 失敗\t-\t{s['title']}\t{s['origin']}\t{s['error']}")


def cmd_dump(args):
    con = connect()
    nb = get_nb(con, args.notebook)
    q = "SELECT * FROM sources WHERE notebook_id=?"
    params = [nb["id"]]
    if args.source:
        q += " AND seq=?"
        params.append(args.source)
    rows = con.execute(q + " ORDER BY seq", params).fetchall()
    ok = [s for s in rows if s["status"] == "ok"]
    ng = [s for s in rows if s["status"] != "ok"]
    total = sum(s["chars"] for s in ok)
    if total > DUMP_LIMIT and not args.force:
        die(f"本文が {total:,} 字あり、全文読みの上限（{DUMP_LIMIT:,} 字）を超えています。"
            f"--source N でソースを絞るか、--force を付けてください", 3)
    print(f"# ノートブック rag:{nb['id']} {nb['title']}")
    print(f"# ソース {len(ok)} 件・本文 {total:,} 字。段落番号は [ソース番号-段落番号]")
    if ng:
        print(f"# ⚠ 取り込みに失敗したソースが {len(ng)} 件あります（以下の本文には含まれません）:")
        for s in ng:
            print(f"#   ソース {s['seq']}: {s['origin']} — {s['error']}")
    for s in ok:
        print(f"\n=== ソース {s['seq']}：{s['title']}  {s['origin']}")
        for p in con.execute("SELECT seq, text FROM paragraphs WHERE source_id=? ORDER BY seq", (s["id"],)):
            print(f"[{s['seq']}-{p['seq']}] {p['text']}")


# ---------------- 検索（全文を読むには大きすぎるノートブック用） ----------------

SEARCH_LIMIT = 5      # 1 つの問い合わせで返す段落の数（既定）


def _terms(query: str) -> list[str]:
    """問い合わせを語に分ける。空白区切り。"…" で囲むと、空白を含む語句を 1 語として扱う"""
    out = [a or b for a, b in re.findall(r'"([^"]+)"|(\S+)', query)]
    return [t.strip() for t in out if t.strip()]


def search_one(con, nb_id: int, query: str, limit: int, source: int = 0) -> list[dict]:
    """語のどれかを含む段落を探し、含む語の種類が多い順（同数なら索引の関連度順）に返す。

    索引は 3 文字単位なので、3 文字未満の語（「72」など）は索引では引けない。そういう語は、
    他の語で拾った候補の中で数えるだけにする。
    """
    terms = _terms(query)
    long_terms = [t for t in terms if len(t) >= 3]
    if not long_terms:
        return []
    match = " OR ".join('"' + t.replace('"', '""') + '"' for t in long_terms)
    sql = ("SELECT s.seq AS sseq, p.seq AS pseq, p.text AS text, bm25(para_fts) AS rank "
           "FROM para_fts JOIN paragraphs p ON p.rowid = para_fts.rowid "
           "JOIN sources s ON s.id = p.source_id "
           "WHERE para_fts MATCH ? AND s.notebook_id = ? AND s.status = 'ok'")
    params: list = [match, nb_id]
    if source:
        sql += " AND s.seq = ?"
        params.append(source)
    rows = con.execute(sql + " ORDER BY rank LIMIT ?", params + [max(limit * 20, 100)]).fetchall()
    hits = []
    for r in rows:
        low = r["text"].lower()
        n = sum(1 for t in terms if t.lower() in low)
        hits.append({"sseq": r["sseq"], "pseq": r["pseq"], "text": r["text"], "n": n, "rank": r["rank"]})
    hits.sort(key=lambda h: (-h["n"], h["rank"]))
    return hits[:limit]


def cmd_search(args):
    con = connect()
    nb = get_nb(con, args.notebook)
    shown: set[tuple[int, int]] = set()
    for q in args.query:
        terms = _terms(q)
        hits = search_one(con, nb["id"], q, args.limit, args.source)
        print(f"## 検索: {q}   → {len(hits)} 件" + ("" if hits else "（該当なし。語を変えるか、英語・原語でも試す）"))
        for h in hits:
            key = (h["sseq"], h["pseq"])
            tag = f"[{h['sseq']}-{h['pseq']}]"
            if key in shown:
                print(f"{tag} （上で表示済み）")
                continue
            shown.add(key)
            print(f"{tag}（{h['n']}/{len(terms)} 語）{h['text']}")
        print()


def cmd_show(args):
    """段落を番号で指定して読む（前後の段落も合わせて）。検索で見つけた箇所の文脈を確かめるのに使う"""
    con = connect()
    nb = get_nb(con, args.notebook)
    for ref in args.refs:
        m = re.fullmatch(r"\[?(\d+)-(\d+)(?:\.\.(\d+))?\]?", ref.strip())
        if not m:
            die(f"段落の指定が不正です: {ref}（例: 7-12 または 7-12..15）")
        sseq, a = int(m.group(1)), int(m.group(2))
        b = int(m.group(3) or a)
        s = con.execute("SELECT * FROM sources WHERE notebook_id=? AND seq=?", (nb["id"], sseq)).fetchone()
        if not s:
            die(f"ソース {sseq} が見つかりません")
        print(f"=== ソース {sseq}：{s['title']}  {s['origin']}")
        for p in con.execute("SELECT seq, text FROM paragraphs WHERE source_id=? AND seq BETWEEN ? AND ? ORDER BY seq",
                             (s["id"], a - args.context, b + args.context)):
            print(f"[{sseq}-{p['seq']}] {p['text']}")
        print()


def cmd_delete_source(args):
    con = connect()
    nb = get_nb(con, args.notebook)
    s = con.execute("SELECT * FROM sources WHERE notebook_id=? AND seq=?", (nb["id"], args.source)).fetchone()
    if not s:
        die(f"ソース {args.source} が見つかりません")
    con.execute("DELETE FROM paragraphs WHERE source_id=?", (s["id"],))
    con.execute("DELETE FROM sources WHERE id=?", (s["id"],))
    con.commit()
    if s["raw_path"] and os.path.isfile(s["raw_path"]):
        os.remove(s["raw_path"])
    print(f"ソース {args.source} を削除しました（{s['title']}）")


def main():
    ap = argparse.ArgumentParser(description="自前のソース保管庫（プライベート RAG）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("create", help="ノートブック作成")
    p.add_argument("title")
    p.set_defaults(fn=cmd_create)
    p = sub.add_parser("list", help="ノートブック一覧")
    p.set_defaults(fn=cmd_list)
    p = sub.add_parser("add-source", help="URL・PDF・テキストファイルをソース追加（複数可）")
    p.add_argument("notebook")
    p.add_argument("targets", nargs="+")
    p.add_argument("--title", default="")
    p.set_defaults(fn=cmd_add_source)
    p = sub.add_parser("retry-failed", help="失敗したソースを同じ番号で取り直す")
    p.add_argument("notebook")
    p.set_defaults(fn=cmd_retry_failed)
    p = sub.add_parser("add-text", help="文章をソース追加（ファイルか標準入力）")
    p.add_argument("notebook")
    p.add_argument("title")
    p.add_argument("file")
    p.set_defaults(fn=cmd_add_text)
    p = sub.add_parser("list-sources", help="ソース一覧")
    p.add_argument("notebook")
    p.set_defaults(fn=cmd_list_sources)
    p = sub.add_parser("dump", help="全ソースの本文を段落番号つきで出力")
    p.add_argument("notebook")
    p.add_argument("--source", type=int, default=0, help="このソース番号だけ出す")
    p.add_argument("--force", action="store_true", help="上限を超えていても出す")
    p.set_defaults(fn=cmd_dump)
    p = sub.add_parser("search", help="語を含む段落を探す（全文を読むには大きすぎるノートブック用）")
    p.add_argument("notebook")
    p.add_argument("query", nargs="+", help='問い合わせ（複数可）。1 つの問い合わせは空白区切りの語。語句は "…" で囲む')
    p.add_argument("--limit", type=int, default=SEARCH_LIMIT, help="問い合わせ 1 つあたりの段落数")
    p.add_argument("--source", type=int, default=0, help="このソース番号の中だけ探す")
    p.set_defaults(fn=cmd_search)
    p = sub.add_parser("show", help="段落を番号で指定して、前後と合わせて読む")
    p.add_argument("notebook")
    p.add_argument("refs", nargs="+", help="例: 7-12（ソース 7 の段落 12）、7-12..15（12〜15）")
    p.add_argument("--context", type=int, default=2, help="前後に足す段落の数")
    p.set_defaults(fn=cmd_show)
    p = sub.add_parser("delete-source", help="ソースを 1 件削除")
    p.add_argument("notebook")
    p.add_argument("source", type=int)
    p.set_defaults(fn=cmd_delete_source)
    p = sub.add_parser("import-nblm", help="NotebookLM の notebook が持つソースの本文を写す")
    p.add_argument("nblm_id", help="NotebookLM の notebook_id")
    p.add_argument("--title", default="", help="新しく作るノートブックのタイトル")
    p.add_argument("--redo", action="store_true", help="取り込み済みのソースも取り直す")
    p.set_defaults(fn=cmd_import_nblm)
    p = sub.add_parser("sync", help="写し元の NotebookLM に増えたソースを取り込む")
    p.add_argument("notebook")
    p.set_defaults(fn=cmd_sync)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
