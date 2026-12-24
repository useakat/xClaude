#!/bin/bash
# Commit changes locally (push is done separately via git push origin HEAD:master)
#
# Usage:
#   bash scripts/commit_and_sync.sh "commit message" <path> [<path>...]   # 対象限定（推奨）
#   bash scripts/commit_and_sync.sh "commit message"                      # 全変更（非推奨）
#
# 対象パスを渡すと、そのファイルだけをステージしてコミットする。
# 渡さない場合は従来どおり git add -A で全変更をステージするが、
# 複数セッションが同じリポジトリで動いていると他セッションの未コミット作業を
# 巻き込むため、警告を出す（2026-08-14 に /record で実際に発生。過去も再発多数）。

set -e

if [ -z "$1" ]; then
  echo "❌ commit message が必要です"
  echo "使用方法: bash scripts/commit_and_sync.sh \"commit message\" <path> [<path>...]"
  exit 1
fi

COMMIT_MSG="$1"
shift
PATHS=("$@")

REPO_ROOT=$(git rev-parse --show-toplevel)
cd "$REPO_ROOT"

if [ ${#PATHS[@]} -gt 0 ]; then
  echo "📝 対象をステージング: ${PATHS[*]}"
  git add -- "${PATHS[@]}"
else
  echo "⚠ 対象パス未指定のため全変更をステージします。"
  echo "  他セッションの未コミット作業を巻き込む恐れがあります。"
  echo "  対象を絞るには: bash scripts/commit_and_sync.sh \"msg\" <path> [<path>...]"
  if [ -z "$(git status --porcelain)" ]; then
    echo "✓ 変更なし"
    exit 0
  fi
  echo "📝 変更をステージング..."
  git add -A
fi

# スキル（.claude/skills/）の変更を含むコミットでは、Wiki のスキルページを生成する。
# PostToolUse hook は「git -C …xClaude commit」の形でしか発火せず、このスクリプト経由のコミットでは
# ページが作られなかった。hook は生成するだけでコミットもしないため、ここで両方を行う（2026-12-10）。
#
# 生成は全スキルぶん行うが、コミットは 2 つに分ける（2026-12-24）:
#   1. 今回のコミット … 今回変更したスキルのページ・一覧（index.md）・metadata.yaml だけを足す
#   2. 別コミット     … 残りのページ（過去のスキル変更で Wiki が追いついていなかったぶん）
# 以前は docs/skills をまるごと今回のコミットに足していたため、指定していないファイルが
# 入り、報告と実態がずれた（hook-post 新設時に check-critic など 3 ページが混ざった）。
WIKI_SYNC=0
if git diff --cached --name-only | grep -q '^\.claude/skills/'; then
  echo "📚 スキルの変更を含むため、Wiki のスキルページを生成します"
  mapfile -t CHANGED_SKILLS < <(git diff --cached --name-only \
    | sed -n 's|^\.claude/skills/\([^/]*\)/.*|\1|p' | sort -u)
  if python3 "$REPO_ROOT/scripts/update_wiki_skills.py" >/dev/null 2>&1; then
    WIKI_SYNC=1
    for s in "${CHANGED_SKILLS[@]}"; do
      [ -e "docs/skills/$s.md" ] && git add -- "docs/skills/$s.md"
    done
    [ -e docs/skills/index.md ] && git add -- docs/skills/index.md
    git add -- .claude/skills/metadata.yaml
  else
    echo "⚠ Wiki のスキルページの生成に失敗しました（コミットは続けます）"
  fi
fi

# ステージ結果の確認（対象指定時に差分が無いケースを拾う）
if git diff --cached --quiet; then
  echo "✓ 変更なし（ステージされたものがありません）"
  exit 0
fi

echo "💾 コミット: $COMMIT_MSG"
echo "   含まれるファイル:"
git diff --cached --name-only | sed 's/^/     /'

# 帰属表示は、メッセージに無いときだけ付ける（呼び出し側が付けていると 2 行になるため。2026-12-10）
if printf '%s' "$COMMIT_MSG" | grep -qi '^Co-Authored-By:'; then
  git commit -m "$COMMIT_MSG"
else
  git commit -m "$COMMIT_MSG

Co-Authored-By: Claude Opus 5 <noreply@anthropic.com>"
fi

# 今回のスキルと関係のない Wiki ページの差分は、別コミットにする。
# スキル本体に未コミットの変更があるスキルは対象から外す（別セッションが編集中の内容が
# Wiki にだけ先に入るのを防ぐ。そのページは、本体がコミットされるときに一緒に入る）。
if [ "$WIKI_SYNC" = 1 ]; then
  REST=()
  SKIPPED=()
  while IFS= read -r f; do
    [ -z "$f" ] && continue
    name=$(basename "$f" .md)
    if [ "$name" != "index" ] && [ -n "$(git status --porcelain -- ".claude/skills/$name")" ]; then
      SKIPPED+=("$f")
      continue
    fi
    REST+=("$f")
  done < <(git ls-files -m -o --exclude-standard -- docs/skills)

  if [ ${#REST[@]} -gt 0 ]; then
    git add -- "${REST[@]}"
    echo "📚 過去のスキル変更ぶんの Wiki ページを別コミットにします:"
    printf '     %s\n' "${REST[@]}"
    git commit -m "wiki: スキルページを本体に同期（過去の変更ぶん）

今回のコミットで変更したスキルとは別の、Wiki が本体に追いついていなかったページ。
commit_and_sync.sh が自動で分けたコミット。

Co-Authored-By: Claude Opus 5 <noreply@anthropic.com>"
    echo "✓ 別コミット完了（Wiki の同期・${#REST[@]} 件）"
  fi
  if [ ${#SKIPPED[@]} -gt 0 ]; then
    echo "ℹ スキル本体が未コミットのため、次の Wiki ページはコミットしていません:"
    printf '     %s\n' "${SKIPPED[@]}"
  fi
fi

echo "✓ コミット完了（push は git push origin HEAD:master で行う）"
