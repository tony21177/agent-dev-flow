#!/bin/sh
# 外掛的 hook 都從這裡啟動:找不到 python3 時不擋任何事,只在開場提醒講一聲。
script="$1"
[ $# -gt 0 ] && shift
if ! command -v python3 >/dev/null 2>&1; then
  if [ "$script" = "session_brief.py" ]; then
    echo "找不到 python3,agent-dev-flow 的檢查都沒在跑。"
  fi
  exit 0
fi
exec python3 "$(dirname "$0")/$script" "$@"
