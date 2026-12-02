#!/bin/bash
# 自分の X フォロワー全件を月 1 回取得し、差分と Jaccard を計算してメールする cron ラッパー（毎月 1 日 4:30）。
# cron: 30 4 1 * * /bin/bash /root/xClaude/scripts/run_x_followers_monthly.sh
# 保存先はリポジトリの外（/root/x-followers）。詳細は scripts/x_followers_monthly.py の冒頭を参照。
export PATH="/usr/local/bin:$PATH"

DIR="$(dirname "$0")"
cd "$DIR/.." || exit 1
python3 scripts/x_followers_monthly.py "$@" >> logs/x_followers_monthly.cron.log 2>&1
