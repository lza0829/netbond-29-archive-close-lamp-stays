#!/usr/bin/env bash
# 已入网再关闸三份自动化夹具：交错半截回滚 / 只归档后再轮换 / 带动收口同跳。
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
VENV="${NETBOND_VENV:-/tmp/netbond-venv}"
if [ ! -x "$VENV/bin/python" ]; then
  python3 -m venv "$VENV"
  "$VENV/bin/pip" install -q -r "$HERE/../backend/requirements.txt"
fi
for f in fixt_close_interleave_rollback fixt_archive_only_then_rotate fixt_reclaim_count_light_sync; do
  "$VENV/bin/python" "$HERE/$f.py"
done
echo "== 三份夹具全部通过 =="
