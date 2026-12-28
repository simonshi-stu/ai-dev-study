#!/usr/bin/env bash
# 把某个小仓库的最新版本合并进来。用法：bash sync.sh rag/notes   不写目录就全部更新
set -euo pipefail
cd "$(dirname "$0")"
found=
while IFS='|' read -r dir repo; do
  dir=$(echo "$dir" | xargs); repo=$(echo "$repo" | xargs)
  if [ -z "$dir" ] || [ "${dir:0:1}" = "#" ]; then continue; fi
  if [ $# -gt 0 ] && [ "$1" != "$dir" ]; then continue; fi
  found=1
  git subtree pull --squash --prefix="$dir" "${BASE:-https://github.com/simonshi-stu}/$repo.git" main -m "更新 $dir" </dev/null
done < repos.txt
if [ -z "$found" ]; then echo "repos.txt 里没有 $1"; exit 1; fi

# 笔记的标题可能变了，重做网站目录
for py in python3 python py; do "$py" -c "" >/dev/null 2>&1 && break; done   # Windows 上有时只有 py 能用
"$py" -X utf8 -B site/build.py
if ! git diff --quiet -- site/catalog.js site/search.js; then
  git commit -qm "更新网站目录" -- site/catalog.js site/search.js
fi
