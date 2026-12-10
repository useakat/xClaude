#!/bin/bash
# Google ドキュメントの作成と、Markdown での書き出し（W009 の下書き受け渡し用）
#
# Usage:
#   drive_doc.sh create "<タイトル>" [folder-id]      空のドキュメントを作る
#       標準出力: file_id<TAB>https://docs.google.com/document/d/<id>/edit
#   drive_doc.sh export <file-id または URL> <出力先.md>  Markdown で書き出す（読み取りのみ）
#
# 書き出しでは、Google 側が付けるエスケープ（\[1\] など）を元に戻す。
export PATH="/home/useakat/.npm-global/bin:/usr/local/bin:$PATH"
set -e

CMD="$1"

# クラウドのセッション（gws の認証が無い）では、VPS の postcal の中継に切り替える。
# 条件は NotebookLM ブリッジと同じ: NOTEBOOKLM_SSH_HOST が無く、NOTEBOOKLM_RELAY_URL がある。
if [ -z "$NOTEBOOKLM_SSH_HOST" ] && [ -n "$NOTEBOOKLM_RELAY_URL" ]; then
  HERE="$(cd "$(dirname "$0")" && pwd)"
  case "$CMD" in
    create) exec python3 "$HERE/postcal_relay_client.py" doc-create "$2" ;;
    export) exec python3 "$HERE/postcal_relay_client.py" doc-export "$2" "$3" ;;
  esac
fi

doc_id() {   # URL でも ID でも受け取る
  python3 -c "
import re, sys
s = sys.argv[1].strip()
m = re.search(r'/d/([A-Za-z0-9_-]{20,})', s)
print(m.group(1) if m else s)
" "$1"
}

case "$CMD" in
  create)
    TITLE="$2"; FOLDER="$3"
    [ -z "$TITLE" ] && { echo "Usage: drive_doc.sh create <タイトル> [folder-id]" >&2; exit 1; }
    BODY=$(python3 -c "
import json, sys
d = {'name': sys.argv[1], 'mimeType': 'application/vnd.google-apps.document'}
if sys.argv[2]: d['parents'] = [sys.argv[2]]
print(json.dumps(d, ensure_ascii=False))
" "$TITLE" "$FOLDER")
    RESULT=$(gws drive files create --json "$BODY" 2>/dev/null)
    ID=$(echo "$RESULT" | python3 -c "import json,sys; print(json.load(sys.stdin).get('id',''))")
    [ -z "$ID" ] && { echo "エラー: ドキュメントを作成できませんでした: $RESULT" >&2; exit 1; }
    echo -e "${ID}\thttps://docs.google.com/document/d/${ID}/edit"
    ;;
  export)
    ID=$(doc_id "$2"); OUTPUT="$3"
    { [ -z "$ID" ] || [ -z "$OUTPUT" ]; } && { echo "Usage: drive_doc.sh export <file-id|URL> <出力先>" >&2; exit 1; }
    mkdir -p "$(dirname "$OUTPUT")"
    # gws は -o の出力先をカレントディレクトリ内に限定するため、cd して basename で渡す
    OUTDIR=$(cd "$(dirname "$OUTPUT")" && pwd); OUTBASE=$(basename "$OUTPUT")
    TMP=".drive_doc_export.$$.md"
    ( cd "$OUTDIR" && gws drive files export \
        --params "{\"fileId\": \"$ID\", \"mimeType\": \"text/markdown\"}" \
        -o "$TMP" >/dev/null 2>&1 ) || true
    [ -s "$OUTDIR/$TMP" ] || { rm -f "$OUTDIR/$TMP"; echo "エラー: 書き出しに失敗しました（空のドキュメントか、権限がありません）: $ID" >&2; exit 1; }
    python3 - "$OUTDIR/$TMP" "$OUTDIR/$OUTBASE" <<'PY'
import re, sys
src, dst = sys.argv[1], sys.argv[2]
s = open(src, encoding="utf-8").read().replace("\r\n", "\n")
# Google の Markdown 書き出しは記号にバックスラッシュを付ける。本文の [N] や記号を元に戻す
s = re.sub(r"\\([\[\]()_*#~`>+\-.!|{}<=&])", r"\1", s)
s = re.sub(r"^(#{1,6}) \*\*(.+?)\*\*$", r"\1 \2", s, flags=re.M)   # 見出し全体に付く太字を外す
s = re.sub(r"[ \t]+\n", "\n", s)          # 行末の空白（強制改行の印）を落とす
s = re.sub(r"\n{3,}", "\n\n", s).strip() + "\n"
open(dst, "w", encoding="utf-8").write(s)
print(f"書き出し: {dst}（{len(s)} 字）", file=sys.stderr)
PY
    rm -f "$OUTDIR/$TMP"
    ;;
  *)
    echo "Usage: drive_doc.sh create <タイトル> [folder-id] | export <file-id|URL> <出力先>" >&2
    exit 1
    ;;
esac
