#!/usr/bin/env python3
"""ネタシート（SS1 の noteNeta / newsTopics）のステータスを「ボツ」にする。

postcal の「この予約を削除」で「ボツにして削除」を選んだときに、postcal/app.py から呼ばれる。
z01 の routine は「ステータス ≠ ボツ」のネタから選ぶので、ボツにしたネタは短文に選ばれなくなる。

Usage:
  python3 neta_sheet_status.py scrap "noteNeta[126]"
  python3 neta_sheet_status.py scrap "newsTopics[41]" --dry-run   # 読むだけで書かない

動き（現在のステータスによる）:
  未使用・空   → 「ボツ」に書き換える            result: scrapped
  使用済み     → 書き換えない（note・長文に使った記録を残す）  result: kept_used
  ボツ         → 何もしない                      result: already
  行が無い     → 何もしない                      result: not_found（終了コード 1）
  その他の値   → 書き換えない                    result: kept_other

出力: 1 行の JSON {"result": ..., "before": 現在の値, "neta_id": ...}。失敗は終了コード 1。
列は見出し「ステータス」で、行は A 列の No で探す（列の追加でずれないように、列文字は固定しない）。
"""
import argparse
import json
import re
import sys

from record_output import SS1_SPREADSHEET_ID, get_client   # 認証と IPv4 固定はここに揃える

NETA_RE = re.compile(r"^(noteNeta|newsTopics)\[(\d+)\]$")
STATUS_HEADER = "ステータス"
SCRAP = "ボツ"
USED = "使用済み"
UNUSED = ("", "未使用")


def scrap(neta_id: str, dry_run: bool = False) -> dict:
    m = NETA_RE.match(neta_id)
    if not m:
        raise ValueError(f"neta_id の形が違います: {neta_id}")
    sheet_name, no = m.group(1), m.group(2)
    sheet = get_client().open_by_key(SS1_SPREADSHEET_ID).worksheet(sheet_name)
    header = sheet.row_values(1)
    if STATUS_HEADER not in header:
        raise RuntimeError(f"{sheet_name} に「{STATUS_HEADER}」列がありません")
    col = header.index(STATUS_HEADER) + 1      # gspread は 1 始まり
    nos = sheet.col_values(1)
    if no not in nos:
        return {"result": "not_found", "before": "", "neta_id": neta_id}
    row = nos.index(no) + 1
    before = (sheet.cell(row, col).value or "").strip()
    if before == SCRAP:
        result = "already"
    elif before == USED:
        result = "kept_used"
    elif before in UNUSED:
        result = "scrapped"
        if not dry_run:
            sheet.update_cell(row, col, SCRAP)
    else:
        result = "kept_other"
    return {"result": result, "before": before, "neta_id": neta_id}


def main() -> int:
    ap = argparse.ArgumentParser(description="ネタシートのステータスを「ボツ」にする")
    ap.add_argument("command", choices=["scrap"])
    ap.add_argument("neta_id", help='例: "noteNeta[126]"')
    ap.add_argument("--dry-run", action="store_true", help="読むだけで書かない")
    args = ap.parse_args()
    try:
        res = scrap(args.neta_id, args.dry_run)
    except Exception as e:   # 認証・通信・シートの形の違いは、まとめて失敗として返す
        print(json.dumps({"result": "error", "error": f"{type(e).__name__}: {e}"[:300], "neta_id": args.neta_id},
                         ensure_ascii=False))
        return 1
    print(json.dumps(res, ensure_ascii=False))
    return 1 if res["result"] == "not_found" else 0


if __name__ == "__main__":
    sys.exit(main())
