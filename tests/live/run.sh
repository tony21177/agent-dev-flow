#!/bin/sh
# 在假專案上用真的 Claude Code 跑一次流程。會用到模型額度,不在單元測試裡跑。
# 用法:tests/live/run.sh <web|cli> <工作目錄> <setup|prompt 檔> [模型]
# 隔離:只讀專案層設定、不載使用者的外掛與 MCP、不留對話紀錄。
set -u
PLUGIN="$(cd "$(dirname "$0")/../.." && pwd)"
KIND="$1"; WORK="$2"; WHAT="$3"; MODEL="${4:-sonnet}"
PROJ="$WORK/$KIND"
if [ ! -d "$PROJ" ]; then
  mkdir -p "$WORK" && cp -r "$PLUGIN/tests/fixtures/$KIND" "$PROJ" || exit 1
  ( cd "$PROJ" && git init -q && git config user.name tester && git config user.email tester@example.invalid \
    && git add . && git commit -q -m "初始" ) || exit 1
fi
if [ "$WHAT" = "setup" ]; then
  PROMPT="$(cat "$PLUGIN/tests/live/setup-$KIND.txt")"
else
  PROMPT="$(cat "$WHAT")"
fi
# 假專案在暫存目錄,允許所有 Bash;真的專案請照設定指令印的建議,只允許需要的指令。
ALLOW='{"permissions":{"allow":["Read","Write","Edit","Glob","Grep","Agent","Skill","Bash"]}}'
# 這台機器才需要的環境變數(例:瀏覽器自動化工具裝在哪)放在工作目錄的 env.sh,不放進外掛。
[ -f "$WORK/env.sh" ] && . "$WORK/env.sh"
cd "$PROJ" || exit 1
exec claude -p "$PROMPT" --plugin-dir "$PLUGIN" --setting-sources project --strict-mcp-config --no-session-persistence \
  --model "$MODEL" --settings "$ALLOW" --output-format stream-json --verbose < /dev/null
