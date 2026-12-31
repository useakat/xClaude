#!/usr/bin/env python3
"""postcal の中継 API（Google ドキュメント・note 下書き）のクライアント（クラウドのセッション用）。

クラウド環境には gws の認証も note のログイン情報（NOTE_SESSION）も無い。VPS の postcal
（/api/nb/doc・/api/nb/note-draft。postcal/relayapi.py）に依頼して、代わりに実行してもらう。

直接は呼ばない。scripts/drive_doc.sh と scripts/send_note_draft.py が、中継の環境変数がある
環境で自動的にこちらへ切り替える。標準出力と終了コードは元のスクリプトに合わせてある。

  postcal_relay_client.py doc-create "<タイトル>"            → file_id<TAB>url
  postcal_relay_client.py doc-export <file-id|URL> <出力先>   → ファイルに保存
  postcal_relay_client.py note-draft "<タイトル>" [--base-dir DIR] [--eyecatch PATH] [--note-id ID] < 本文.md
                                                             → 結果の JSON（画像の失敗は終了コード 2）
  postcal_relay_client.py drive-folder <記事フォルダ> <親フォルダID>   → Drive に記事フォルダを丸ごと上げる（W009・W001 配下のみ）
                                                             標準出力は drive_put_folder.sh と同じ「相対パス<TAB>file_id」
環境変数: NOTEBOOKLM_RELAY_URL / NOTEBOOKLM_RELAY_TOKEN（NotebookLM 中継と共通）
制限: 取得できるのは中継で作ったドキュメントだけ。note は本文中のローカル画像に未対応（サムネイルのみ）。
依存: 標準ライブラリのみ。
"""
import argparse
import base64
import json
import os
import re
import sys
import urllib.error
import urllib.request

HTTP_TIMEOUT = 240
DRIVE_HTTP_TIMEOUT = 600   # フォルダ一式のアップロードは時間がかかる


def _call(path: str, payload: dict, timeout: int = HTTP_TIMEOUT) -> dict:
    base = (os.environ.get("NOTEBOOKLM_RELAY_URL") or "").rstrip("/")
    token = (os.environ.get("NOTEBOOKLM_RELAY_TOKEN") or "").strip()
    if not base or not token:
        raise RuntimeError("NOTEBOOKLM_RELAY_URL / NOTEBOOKLM_RELAY_TOKEN が未設定です")
    req = urllib.request.Request(base + path, data=json.dumps(payload).encode("utf-8"), method="POST",
                                 headers={"X-NB-Token": token, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", "replace") or "{}")
    except urllib.error.HTTPError as e:
        try:
            d = json.loads(e.read().decode("utf-8", "replace"))
            detail = " ".join(str(d.get(k, "")) for k in ("error", "detail")).strip()
        except Exception:
            detail = ""
        raise RuntimeError(f"HTTP {e.code} {detail}".strip())
    except (urllib.error.URLError, OSError) as e:
        raise RuntimeError(f"中継に届きません: {e}")


def doc_id(s: str) -> str:
    m = re.search(r"/d/([A-Za-z0-9_-]{20,})", s)
    return m.group(1) if m else s.strip()


def main() -> int:
    ap = argparse.ArgumentParser(description="postcal の中継 API クライアント")
    sub = ap.add_subparsers(dest="command", required=True)
    p = sub.add_parser("doc-create"); p.add_argument("title")
    p = sub.add_parser("doc-export"); p.add_argument("doc"); p.add_argument("output")
    p = sub.add_parser("note-draft")
    p.add_argument("title"); p.add_argument("--base-dir", default="."); p.add_argument("--eyecatch")
    p.add_argument("--note-id")
    p = sub.add_parser("drive-folder"); p.add_argument("folder_dir"); p.add_argument("parent_id")
    args = ap.parse_args()
    try:
        if args.command == "drive-folder":
            root = os.path.abspath(args.folder_dir)
            if not os.path.isdir(root):
                print(f"エラー: フォルダが見つかりません: {args.folder_dir}", file=sys.stderr)
                return 1
            files = []
            for dp, dns, fns in os.walk(root):
                dns[:] = [d for d in dns if not d.startswith(".")]
                for fn in sorted(fns):
                    if fn.startswith("."):
                        continue
                    full = os.path.join(dp, fn)
                    with open(full, "rb") as f:
                        files.append({"path": os.path.relpath(full, root).replace(os.sep, "/"),
                                      "b64": base64.b64encode(f.read()).decode("ascii")})
            res = _call("/api/nb/drive-folder",
                        {"parent_id": args.parent_id, "folder": os.path.basename(root), "files": files},
                        timeout=DRIVE_HTTP_TIMEOUT)
            for path, fid in sorted((res.get("files") or {}).items()):
                print(f"{path}\t{fid}")
            print(f"=== Drive アップロード完了（中継経由）: {res.get('folder')} {res.get('uploaded')} ファイル ===",
                  file=sys.stderr)
            return 0
        if args.command == "doc-create":
            res = _call("/api/nb/doc", {"action": "create", "title": args.title})
            print(f"{res['id']}\t{res['url']}")
            return 0
        if args.command == "doc-export":
            res = _call("/api/nb/doc", {"action": "export", "id": doc_id(args.doc)})
            os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
            with open(args.output, "w", encoding="utf-8") as f:
                f.write(res["markdown"])
            print(f"書き出し: {args.output}（{len(res['markdown'])} 字・中継経由）", file=sys.stderr)
            return 0
        # note-draft
        body = sys.stdin.read().strip()
        if not body:
            print("ERROR: 本文が空です", file=sys.stderr)
            return 1
        payload = {"title": args.title, "markdown": body}
        if args.note_id:
            payload["note_id"] = str(args.note_id)
        if args.eyecatch:
            path = args.eyecatch if os.path.isabs(args.eyecatch) else os.path.join(args.base_dir, args.eyecatch)
            with open(path, "rb") as f:
                payload["eyecatch_b64"] = base64.b64encode(f.read()).decode("ascii")
        res = _call("/api/nb/note-draft", payload)
        print(json.dumps(res["result"], ensure_ascii=False, indent=2))
        return int(res.get("returncode") or 0)
    except (RuntimeError, OSError, KeyError) as e:
        print(f"✗ 中継の依頼に失敗しました: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
