#!/usr/bin/env python3
"""Stop hook(H10):主對話這一輪給人看的文字以英文為主時擋下,要求用設定的語言重寫。

只在設定檔的 language 是中日韓語系時有效(判斷方法是數中日韓文字與英文單字);其他語言自動不檢查。
- 取對話紀錄裡最後一則「人真正打的訊息」之後,主對話的文字區塊(不含工具呼叫)。
- 先去掉程式碼區塊、行內程式碼、網址、路徑、檔名、全大寫縮寫、R18 這類編號。
- 整輪:英文單字數 >= MIN_WORDS 而且 > 中日韓字數 × RATIO → 擋。
- 逐段:任何一段英文單字 >= BLOCK_MIN_WORDS 而且比中日韓字多(英文進度短句)→ 擋。
- stop_hook_active(已經重寫過一次)一律放行,避免卡在迴圈。任何錯誤一律放行。
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import adf_config  # noqa: E402

MIN_WORDS = 15
RATIO = 0.5
BLOCK_MIN_WORDS = 4  # 3 個字以下不擋(系統自動產生的短句)

CJK = re.compile(r"[぀-ヿ㐀-鿿豈-﫿가-힯]")
STRIP = [
    re.compile(r"```.*?```", re.S),
    re.compile(r"`[^`\n]*`"),
    re.compile(r"https?://\S+"),
    re.compile(r"\S*[/\\]\S*"),
    re.compile(r"\b[\w-]+\.(?:md|py|ts|tsx|js|jsx|json|sh|kt|go|rs|rb|java|sql|png|jpg|txt|log|yml|yaml|toml|html|css)\b", re.I),
    re.compile(r"\b[A-Z][A-Z0-9_]{1,}\b"),
    re.compile(r"\b[A-Za-z]+\d[\w.-]*\b"),
]
WORD = re.compile(r"\b[A-Za-z]{2,}\b")


def is_real_user(entry: dict) -> bool:
    if entry.get("type") != "user" or entry.get("isMeta"):
        return False
    c = (entry.get("message") or {}).get("content")
    if isinstance(c, str):
        return not c.startswith("<") or "<channel" in c[:200]
    if isinstance(c, list):
        return any(b.get("type") == "text" for b in c if isinstance(b, dict)) and not any(
            b.get("type") == "tool_result" for b in c if isinstance(b, dict))
    return False


def assistant_text(path: str) -> list[str]:
    entries = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            try:
                e = json.loads(line)
                if isinstance(e, dict):
                    entries.append(e)
            except ValueError:
                pass
    start = 0
    for i, e in enumerate(entries):
        if is_real_user(e):
            start = i + 1
    parts = []
    for e in entries[start:]:
        if e.get("type") != "assistant" or e.get("isSidechain"):
            continue
        if e.get("isApiErrorMessage") is True:  # Claude Code 自己印的錯誤(登入過期、額度用完),不是回覆
            continue
        for b in (e.get("message") or {}).get("content") or []:
            if isinstance(b, dict) and b.get("type") == "text":
                parts.append(b.get("text") or "")
    return parts


def count(text: str) -> tuple[int, int]:
    for r in STRIP:
        text = r.sub(" ", text)
    return len(WORD.findall(text)), len(CJK.findall(text))


def judge(blocks) -> tuple[bool, int, int, str]:
    if isinstance(blocks, str):
        blocks = [blocks]
    words, cjk = count("\n".join(blocks))
    if words >= MIN_WORDS and words > cjk * RATIO:
        return True, words, cjk, ""
    for b in blocks:
        w, c = count(b)
        if w >= BLOCK_MIN_WORDS and w > c:
            return True, words, cjk, b.strip()[:60]
    return False, words, cjk, ""


def main() -> int:
    data = json.load(sys.stdin)
    if not isinstance(data, dict) or data.get("stop_hook_active") or data.get("agent_id"):
        return 0
    cfg = adf_config.load(data.get("cwd"))
    if cfg.status != "ok" or cfg.off or not cfg.hook_on("H10"):
        return 0
    path = data.get("transcript_path")
    if isinstance(path, str) and os.path.exists(path):
        blocks = assistant_text(path)
    else:
        text = data.get("last_assistant_message")
        if not isinstance(text, str) or not text:
            return 0
        blocks = [text]
    bad, words, cjk, sample = judge(blocks)
    if not bad:
        return 0
    try:
        os.makedirs(cfg.state_dir, exist_ok=True)
        with open(os.path.join(cfg.state_dir, "hook.log"), "a", encoding="utf-8") as f:
            f.write(f"{dt.datetime.now().astimezone().isoformat(timespec='seconds')}\tH10\tmain\tStop\n")
    except OSError:
        pass
    print(json.dumps({
        "decision": "block",
        "reason": f"[H10] 這一輪給人看的文字有英文為主的段落(整輪英文單字 {words}、中日韓文字 {cjk}"
                  + (f";例如「{sample}」" if sample else "") + f");這個專案設定的語言是 {cfg.get('language')},進度短句也一樣。"
                  "請把這一輪的回覆整段用設定的語言重寫再結束(程式碼、檔名、指令照原樣放在反引號裡)。"
                  "重寫的那一則直接就是給人看的回覆:不要提到被擋下、不要加「(重寫:…)」「以下是重寫」這類說明,也不要重複貼英文原文。",
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:  # 出錯一律放行,只記是哪一類錯
        try:
            from guard import log_line
            log_line(None, "內部錯誤", "lang_check:" + type(e).__name__, "-")
        except Exception:
            pass
        sys.exit(0)
