#!/usr/bin/env python3
"""Stop hook(H12,選用):程式改了、檢查沒過,主對話不准收工。

設定檔 stop_check.run 列了 commands 裡的指令名才有效;沒列就不檢查。
- 檔案內容(含沒 commit 的改動、未追蹤的新檔、刪檔、改名)跟上次通過時一樣就不跑。
  .md、docs 設定的目錄、.adf/ 不算;有設 stop_check.paths 就只看那些目錄。
- 沒過:exit 2,原因寫 stderr。同一個對話連續 3 次沒過都擋,第 4 次放行並警告;全部通過才歸零。
- 放行不算通過:同一份內容不再擋,但每次收工都再警告一次;內容再改就重新檢查。
- 還有子 agent 在做時先不檢查(工作區是做到一半的樣子);它做完會再叫主對話,那次收工才查。
- 部署指令不會在這裡跑。hook 自己出錯一律放行,會警告並記 hook.log。
"""
from __future__ import annotations

import datetime as dt
import fcntl
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import adf_config  # noqa: E402
import expand  # noqa: E402

MAX_BLOCKS = 3
TAIL = 40          # 每個沒過的指令附最後幾行
MAX_TIMEOUT = 540  # hooks.json 給這支 600 秒;超過會被 Claude Code 直接放行,所以自己先停
WORKING = ("subagent", "workflow", "teammate")


def warn(text: str) -> None:
    print(json.dumps({"systemMessage": text}, ensure_ascii=False))


def log(cfg: adf_config.Config, code: str, what: str) -> None:
    try:
        os.makedirs(cfg.state_dir, exist_ok=True)
        with open(os.path.join(cfg.state_dir, "hook.log"), "a", encoding="utf-8") as f:
            f.write(f"{dt.datetime.now().astimezone().isoformat(timespec='seconds')}\t{code}\tmain\t{what}\n")
    except OSError:
        pass


def fingerprint(cfg: adf_config.Config, commands: list[str]) -> str:
    docs = [d for d in (cfg.get("docs") or {}).values() if isinstance(d, str) and d.strip("./")]
    spec = [p for p in cfg.get("stop_check.paths") or [] if p.strip()] or ["."]
    r = subprocess.run(["git", "-C", cfg.project, "ls-files", "-co", "--exclude-standard", "-z", "--", *spec, ":!*.md",
                        f":!{adf_config.STATE_REL}", *(f":!{d}" for d in docs)], capture_output=True, check=True, timeout=60)
    h = hashlib.sha256("\0".join(commands).encode())  # 換了檢查指令也要重跑
    for n in sorted(set(r.stdout.split(b"\0")) - {b""}):
        p = os.path.join(os.fsencode(cfg.project), n)
        try:
            if os.path.islink(p):
                mark = b"link:" + os.readlink(p)
            else:
                with open(p, "rb") as f:
                    mark = hashlib.sha256(f.read()).digest() + (b"x" if os.stat(p).st_mode & 0o100 else b"-")
        except FileNotFoundError:
            continue  # 刪掉的檔不列入:刪除會讓指紋變一次,之後 commit 不再變
        except OSError:
            mark = b"unreadable"
        h.update(n + b"\0" + mark + b"\0")
    return h.hexdigest()


def run(command: str, project: str, left: float) -> tuple[bool, str]:
    """跑一道指令;回 (有沒有過, 輸出最後幾行)。時間到就連子行程一起停,算沒過。"""
    if left <= 0:
        return False, "時間用完,沒跑到,算沒過"
    p = subprocess.Popen(command, shell=True, cwd=project, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, errors="replace", start_new_session=True, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
    late = ""
    try:
        out, _ = p.communicate(timeout=left)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        out, _ = p.communicate()
        late = "\n超過時限(stop_check.timeout),已停掉,算沒過"
    tail = "\n".join(l[:300] for l in (out or "").splitlines()[-TAIL:])
    return p.returncode == 0 and not late, tail + late


def load(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save(path: str, data: dict) -> None:
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(path + ".tmp", path)


def main(data: dict, cfg: adf_config.Config) -> int:
    names = list(dict.fromkeys(cfg.get("stop_check.run") or []))
    if not adf_config.is_git_repo(cfg.project):
        warn("[H12] 這個專案不是 git repo,收工檢查沒辦法知道改了什麼,沒有檢查。")
        return 0
    if any(isinstance(t, dict) and t.get("type") in WORKING for t in data.get("background_tasks") or []):
        return 0
    commands = cfg.get("commands") or {}
    timeout = min(max(int(cfg.get("stop_check.timeout") or 240), 1), MAX_TIMEOUT)
    deadline = time.monotonic() + timeout
    state = os.path.join(cfg.state_dir, "stop-check")
    os.makedirs(state, exist_ok=True)
    with open(os.path.join(state, "lock"), "w") as lock:
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() > deadline:
                    warn("[H12] 另一個對話的收工檢查一直沒跑完,這次沒檢查就放行。")
                    return 0
                time.sleep(0.3)
        return check(cfg, state, re.sub(r"[^\w-]", "_", str(data.get("session_id") or "default"))[:80], names, commands, deadline)


def check(cfg: adf_config.Config, state: str, sid: str, names: list[str], commands: dict, deadline: float) -> int:
    last_f, tries_f = os.path.join(state, "last.json"), os.path.join(state, f"{sid}.tries")
    now = fingerprint(cfg, [f"{n}={commands.get(n)}" for n in names])
    last = load(last_f)
    if last.get("passed") == now:
        if "released" in last:  # 改回通過的內容了:忘掉之前的放行,同樣的錯再出現要重新擋
            save(last_f, {"passed": now})
        return 0
    if last.get("released") == now:
        warn("[H12] 提醒:目前的程式碼還沒通過收工檢查(之前連續失敗已放行)。")
        return 0

    bad: list[tuple[str, str]] = []
    for n in names:
        cmd = commands.get(n)
        why = "設定檔 commands 沒有這個指令" if not cmd else expand.run_refusal(cmd, cfg.data, cfg.project, n)
        ok, out = (False, "沒有執行:" + why) if why else run(cmd, cfg.project, deadline - time.monotonic())
        if not ok:
            bad.append((n, out))
    if not bad:
        save(last_f, {"passed": now})
        if os.path.exists(tries_f):
            os.remove(tries_f)
        return 0

    what = "、".join(n for n, _ in bad)
    tries = load(tries_f).get("n", 0) + 1
    if tries > MAX_BLOCKS:
        save(last_f, {**last, "released": now})
        os.remove(tries_f)
        log(cfg, "H12 放行", "Stop")
        warn(f"[H12] 收工檢查連續失敗,已放行,但程式碼仍未通過:{what}")
        return 0
    save(tries_f, {"n": tries})
    log(cfg, "H12", "Stop")
    msg = [f"[H12] 收工檢查沒過(第 {tries} 次;連續擋 {MAX_BLOCKS} 次後會放行):{what}。",
           "先找出原因再修;產品程式照流程派實作角色。不要改測試、檢查指令或設定檔來過關。"]
    if tries == MAX_BLOCKS:
        msg.append("這是最後一次擋下。還修不好的話,回覆裡一定要寫明「檢查沒過」、哪一項、為什麼,不能說完成。")
    msg += [f"\n--- {n}\n{out}" for n, out in bad]
    print("\n".join(msg), file=sys.stderr)
    return 2


if __name__ == "__main__":
    c = None
    try:
        d = json.load(sys.stdin)
        if isinstance(d, dict) and not d.get("agent_id"):
            c = adf_config.load(d.get("cwd"))
            if c.status == "ok" and not c.off and c.hook_on("H12"):
                sys.exit(main(d, c))
    except Exception as e:
        if c is not None:
            log(c, "內部錯誤", "stop_check:" + type(e).__name__)
            warn(f"[H12] 收工檢查自己出錯({type(e).__name__}),這次沒檢查就放行。")
    sys.exit(0)
