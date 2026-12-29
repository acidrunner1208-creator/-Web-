#!/usr/bin/env bash
# 注目レースの記録をコミットしてサイトに反映する (raceday ワークフローから呼ぶ)
set -e
git add public/data/picks public/data/picks.json
[ -d builder/model/state/odds_log ] && git add builder/model/state/odds_log
git diff --cached --quiet && exit 0
git commit -qm "picks: $(date -u +%FT%TZ)"
git pull -q --rebase --autostash
git push -q
npx --yes wrangler@4 pages deploy public --project-name=keiba-simulator --branch=main --commit-dirty=true
