"""把 tests/live/run.sh 的 stream-json 輸出整理成看得懂的摘要:派了幾個子 agent、被 hook 擋幾次、最後的回覆。"""
import json
import re
import sys

agents, blocks, denied, final, cost = [], [], [], "", None
verbose = "-v" in sys.argv
for line in open(sys.argv[1], encoding="utf-8", errors="replace"):
    try:
        d = json.loads(line)
    except ValueError:
        continue
    sub = bool(d.get("parent_tool_use_id"))
    if d.get("type") == "assistant":
        for c in d["message"]["content"]:
            if c["type"] == "tool_use":
                if c["name"] in ("Agent", "Task"):
                    agents.append((c["input"].get("subagent_type"), c["input"].get("model")))
                if verbose:
                    print(("  sub " if sub else "main ") + c["name"], json.dumps(c["input"], ensure_ascii=False)[:160])
            elif c["type"] == "text" and not sub:
                final = c["text"]
    elif d.get("type") == "user":
        for c in d["message"]["content"]:
            if isinstance(c, dict) and c.get("type") == "tool_result":
                t = c.get("content")
                t = t if isinstance(t, str) else json.dumps(t, ensure_ascii=False)
                for m in re.findall(r"\[(H\d+)\][^\n\"]{0,120}", t):
                    pass
                for m in re.finditer(r"\[(H\d+)\]([^\n\"\\]{0,100})", t):
                    blocks.append(("sub" if sub else "main", m.group(1), m.group(2).strip()))
                if "requires approval" in t or "permission" in t.lower() and "denied" in t.lower():
                    denied.append(t[:150])
                if verbose and c.get("is_error"):
                    print("   ERR", t[:200].replace("\n", " | "))
    elif d.get("type") == "result":
        cost = (d.get("num_turns"), d.get("total_cost_usd"), d.get("permission_denials"))
print("派工:", len(agents), agents)
print("hook 擋下:", len(blocks))
for b in blocks:
    print("  ", b)
print("權限被拒:", len(denied), denied[:5])
print("結果:", cost)
print("最後回覆:\n" + final)
