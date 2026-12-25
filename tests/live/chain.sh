#!/bin/sh
# 依序在兩個範例專案上跑設定與輕、一般、重(一次一段,不同時跑)。用法:tests/live/chain.sh <工作目錄>
D="$(cd "$(dirname "$0")" && pwd)"; W="$1"; mkdir -p "$W"
for step in "cli setup" "cli light-cli" "cli heavy-cli" "web setup" "web light-web" "web normal-web"; do
  set -- $step
  what="$2"; [ "$what" = setup ] || what="$D/$2.txt"
  timeout 2400 "$D/run.sh" "$1" "$W" "$what" > "$W/$1-$2.jsonl" 2> "$W/$1-$2.err"
  echo "$1 $2 exit $? $(date +%H:%M)" >> "$W/chain.log"
done
