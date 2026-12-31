#!/bin/bash
# Usage: drive_find_id.sh <parent-folder-id> <path/under/parent>
# Drive の親フォルダからの相対パス（例: 20261212_題/output/thumbnail.png）をたどり、ファイル ID を標準出力に出す。
# drive_put_folder.sh で上げた投稿フォルダの画像を、postcal の予約ファイル（front-matter の drive_images）に
# 書くために使う（projects/w001/spec.md）。見つからなければ終了コード 1。読み取りだけで、Drive は変更しない。
export PATH="/home/useakat/.npm-global/bin:/usr/local/bin:/usr/bin:/bin:$PATH"
set -euo pipefail

PARENT="${1:-}"
REL="${2:-}"
if [ -z "$PARENT" ] || [ -z "$REL" ]; then
  echo "Usage: drive_find_id.sh <parent-folder-id> <path/under/parent>" >&2
  exit 1
fi

id="$PARENT"
IFS='/' read -ra PARTS <<< "$REL"
for name in "${PARTS[@]}"; do
  [ -z "$name" ] && continue
  params=$(python3 -c "
import json, sys
parent, name = sys.argv[1], sys.argv[2].replace(\"\\\\\", \"\\\\\\\\\").replace(\"'\", \"\\\\'\")
print(json.dumps({'q': f\"'{parent}' in parents and name = '{name}' and trashed = false\", 'fields': 'files(id,name)'}))
" "$id" "$name")
  id=$(gws drive files list --params "$params" 2>/dev/null \
    | python3 -c "import json,sys; s=sys.stdin.read().strip(); d=json.loads(s) if s else {}; fs=d.get('files',[]); print(fs[0]['id'] if fs else '')")
  if [ -z "$id" ]; then
    echo "エラー: Drive に見つかりません: $name（$REL）" >&2
    exit 1
  fi
done
echo "$id"
