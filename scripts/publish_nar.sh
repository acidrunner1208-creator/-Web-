#!/usr/bin/env bash
# 地方版の生成物をコミットし、最新の main を取り込んでからサイト全体を反映する
# (先に取り込むことで、中央版の新しいページを古い内容で上書きしない)
# 使い方: publish_nar.sh "コミットメッセージ" パス...
set -e
msg="$1"; shift
for p in "$@"; do [ -e "$p" ] && git add "$p"; done
git diff --cached --quiet && exit 0
git commit -qm "$msg: $(date -u +%FT%TZ)"
git pull -q --rebase --autostash
git push -q
npx --yes wrangler@4 pages deploy public --project-name=keiba-simulator --branch=main --commit-dirty=true
