#!/usr/bin/env python3
"""agent-dev-flow 的 PreToolUse hook:把「只寫在規則裡」的事改成程式擋。

從 stdin 讀 Claude Code 給 hook 的 JSON(tool_name、tool_input、cwd;子 agent 另有 agent_id、agent_type)。
要擋:stderr 印「[H<n>] 原因;該怎麼做」、exit 2(stderr 會回給模型)。不擋:exit 0。

  H1 金鑰檔不進 git、不整包加        H2 子 agent 禁區                 H3 唯讀角色不改專案
  H4 主對話不改產品程式              H5 部署只走 adf deploy、自訂擋下   H6 派工的模型照設定
  H7 新規格要有範本章節              H8 等待迴圈不用 pgrep -f          H9 對外訊息不含金鑰
  H11 開關、設定檔、人工放行只能由人動   (H10 回覆語言在 lang_check.py,是 Stop hook)

安全設計:
  - 自己出錯一律放行:任何例外 → .adf/hook.log 記一行(時間、哪支、例外類別)→ exit 0。
  - 開關檔 .claude/agent-dev-flow.off 存在就全部放行;沒有設定檔也全部放行(開場提醒會講)。
  - 紀錄只記「時間、代號、主對話或角色名、工具名」,不記指令、訊息、檔案內容。
  - H9 讀受保護檔案的值只在記憶體比對,不印、不記。
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import adf_config  # noqa: E402
import adf_docs  # noqa: E402
from bashlex import (Block, Cmd, cmd_name, commit_info, git_sub, has_f_flag, parse_bash, positionals,  # noqa: E402
                     resolve, tag_writes, write_targets)

AGENT_TOOLS = ("Agent", "Task")
EDIT_TOOLS = ("Edit", "Write", "NotebookEdit", "MultiEdit")
TO_MAIN = "這是主對話才能做的事,把你要做的事回報給主對話"
ASK_HUMAN = "不要換寫法繞過;把這個代號和你當時要做的事回報給人,由人決定"
H11_FILE = ("開關檔與設定檔只能由人改,檔案沒有被動到;" + ASK_HUMAN
            + "。回報時寫清楚要人改設定檔的哪個欄位、改成什麼值(例:\"hooks\": {\"H4\": false}),由人自己用編輯器改")
NOT_RUN = ";這一整行指令都沒有執行(串在一起的其他指令也沒有)"
READERS = ("cat", "head", "tail", "less", "more", "grep", "egrep", "rg", "source", ".", "awk", "sed", "strings", "xxd", "base64")
FILE_CHANGERS = ("touch", "rm", "mv", "cp", "ln", "install", "truncate", "dd", "chmod")
GIT_COPY_LOCAL = ("checkout", "restore", "reset", "clean", "switch")
GIT_CHANGES = ("commit", "checkout", "switch", "reset", "stash", "restore", "merge", "rebase", "clean", "rm", "mv",
               "apply", "am", "cherry-pick", "revert", "pull", "add", "push")
ROLE_DIR_KEY = {"examiner": "docs.specs", "reviewer": "docs.reviews", "acceptance": "docs.acceptance",
                "researcher": "docs.research"}
ROLE_ZH = {"implementer": "實作", "examiner": "出題", "reviewer": "操作審查", "acceptance": "驗收", "researcher": "調研"}


def role_of(agent_type: str) -> str:
    """hook 事件的 agent_type 是「外掛名:agent 名」;去掉前綴後是不是外掛的角色。"""
    name = str(agent_type or "").split(":")[-1].strip()
    return name if name in adf_config.ROLES else ""


class Ctx:
    def __init__(self, cfg: adf_config.Config, data: dict):
        self.cfg = cfg
        self.project = cfg.project
        self.cwd = data.get("cwd") or cfg.project
        self.is_sub = bool(data.get("agent_id"))
        self.role = role_of(data.get("agent_type") or "") if self.is_sub else ""
        self.on = {h: v[0] for h, v in cfg.hooks().items()}
        self.config_path = cfg.path
        self.off_path = os.path.join(cfg.project, adf_config.OFF_REL)

    def human_cmd(self, *args: str) -> str:
        adf = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "adf")
        return f"cd {self.project} && python3 {adf} " + " ".join(args)


# ---------------------------------------------------------------- 指令比對

def cmd_tokens(c: Cmd) -> list[str]:
    """這道指令的字(去掉包裝與前面的 bash / sh);指令名稱有引號時回空。"""
    if not c.argv or c.argv[0].quoted:
        return []
    toks = [t.text for t in c.argv]
    if cmd_name(toks[0]) in ("bash", "sh", "zsh") and len(toks) > 1 and not toks[1].startswith("-"):
        toks = toks[1:]
    return toks


def pattern_tokens(pattern: str) -> list[str]:
    """設定檔裡寫的指令 → 要比對的字。有好幾道(a && b)時只取最後一道(真正做事的那道)。"""
    cmds = [x for x in parse_bash(pattern) if cmd_tokens(x)]
    return cmd_tokens(cmds[-1]) if cmds else []


def _same_first(a: str, b: str) -> bool:
    a, b = re.sub(r"^(\./)+", "", a), re.sub(r"^(\./)+", "", b)
    if "/" in b:
        return a == b or a.endswith("/" + b)
    return cmd_name(a) == b


def cmd_matches(c: Cmd, pat: list[str]) -> bool:
    toks = cmd_tokens(c)
    if not toks or not pat or not _same_first(toks[0], pat[0]):
        return False
    return all(p in toks[1:] for p in pat[1:])


def adf_sub(c: Cmd) -> list[str] | None:
    """是 adf 指令就回它的參數(adf …、/路徑/bin/adf …、python3 /路徑/adf …),不是回 None。"""
    toks = cmd_tokens(c)
    if not toks:
        return None
    if cmd_name(toks[0]) == "adf":
        return toks[1:]
    if re.match(r"^python(\d+(\.\d+)*)?$", cmd_name(toks[0])) and len(toks) > 1 and cmd_name(toks[1]) == "adf":
        return toks[2:]
    return None


# ---------------------------------------------------------------- 各條規則

def is_protected_file(ctx: Ctx, path: str, cur: str) -> bool:
    """開關檔或設定檔(H11)。"""
    p = resolve(path, cur)
    return p == os.path.normpath(ctx.off_path) or p == os.path.normpath(ctx.config_path)


def role_can_write(ctx: Ctx, path: str, cur: str) -> bool:
    """唯讀角色能寫的地方:專案外、.adf/、自己那個報告目錄(出題只能寫 *.must-test.md)。"""
    p = resolve(path, cur)
    if adf_config.rel_to(p, ctx.project) is None:
        return True
    if adf_config.rel_to(p, ctx.cfg.state_dir) is not None:
        return True
    base = ctx.cfg.abs(ctx.cfg.get(ROLE_DIR_KEY[ctx.role]))
    if adf_config.rel_to(p, base) is None:
        return False
    return ctx.role != "examiner" or p.endswith(".must-test.md")


def h3_msg(ctx: Ctx) -> str:
    where = ctx.cfg.get(ROLE_DIR_KEY[ctx.role])
    return (f"{ROLE_ZH[ctx.role]}角色只能寫自己的報告({where}/"
            + ("<規格名>.must-test.md" if ctx.role == "examiner" else "") + ")、.adf/ 與專案外的暫存目錄,不能改專案其他檔案;"
            "要改的地方寫進報告,交給主對話")


def check_bash(ctx: Ctx, command: str) -> None:
    if not isinstance(command, str):
        raise TypeError("command")
    cfg, on = ctx.cfg, ctx.on
    cmds = parse_bash(command)
    loops: list[str] = []
    cur = ctx.cwd
    deploy_pat = pattern_tokens(cfg.get("commands", {}).get("deploy", "")) if cfg.status == "ok" else []
    for c in cmds:
        name = c.name
        args = c.args()
        first = c.first.text if c.first is not None and not c.first.quoted else ""
        if first in ("while", "until"):
            loops.append("w")
        elif first in ("for", "select"):
            loops.append("f")
        elif first == "done" and loops:
            loops.pop()
        targets = write_targets(c)
        touched = list(targets)
        if name in FILE_CHANGERS:
            touched += positionals(args)
        sub, gargs = git_sub(c)
        asub = adf_sub(c)

        # H11:開關、設定檔、人工放行
        if on["H11"]:
            if any(is_protected_file(ctx, p, cur) for p in touched):
                raise Block("H11", H11_FILE)
            if asub:
                if asub[0] == "confirm" and ctx.is_sub:
                    raise Block("H11", "規格的確認行代表人的同意,只能由主對話在人說了可以之後執行;你把要確認的事列出來回報主對話")
                if asub[0] == "override":
                    raise Block("H11", "人工放行只能由人在 Claude Code 以外的終端機執行;" + ASK_HUMAN
                                + "。人要執行的指令:" + ctx.human_cmd("override", '"<理由>"'))
                if asub[0] == "setup" and ("--merge" in asub or "--remove" in asub) and "--dry-run" not in asub:
                    flag = "--merge" if "--merge" in asub else "--remove"
                    raise Block("H11", f"adf setup {flag} 會改設定檔,只能由人在 Claude Code 以外的終端機執行;"
                                       f"你可以加 --dry-run 看會改什麼。人要執行的指令:" + ctx.human_cmd("setup", flag))

        # H8:pgrep -f 等待迴圈
        if on["H8"] and "w" in loops and name == "pgrep" and has_f_flag(args):
            raise Block("H8", "不要用 pgrep -f 寫等待迴圈(它會比對到自己這道指令,永遠等不完);"
                              "等背景工作用完成通知,或用 adf run 的排隊")

        # H1:金鑰檔進 git、整包加
        if on["H1"]:
            globs = cfg.get("protected.no_commit") or adf_config.SECRET_GLOBS
            if sub == "add":
                pos = positionals(gargs, ("--pathspec-from-file", "--chmod"))
                if any(a in ("-A", "--all", "--no-ignore-removal") for a in gargs) or "." in pos or \
                        any(a.startswith("-") and not a.startswith("--") and "A" in a for a in gargs):
                    raise Block("H1", "不用 git add -A / git add .(容易把金鑰檔與暫存檔一起加進去);列出要加的檔(git add -A <目錄> 也一樣會擋);真的要整包加,由人在 Claude Code 以外的終端機自己做" + NOT_RUN)
                if any(adf_config.match_globs(p, globs) for p in pos):
                    raise Block("H1", "這個檔在「不能進 git」的清單(protected.no_commit);不要 commit 金鑰檔")
            elif sub == "commit":
                all_flag, paths = commit_info(gargs)
                if all_flag:
                    raise Block("H1", "不用 git commit -a(容易把不該進去的檔一起 commit);用 git add <路徑> 再 commit,或 git commit -- <路徑>" + NOT_RUN)
                if any(adf_config.match_globs(p, globs) for p in paths):
                    raise Block("H1", "這個檔在「不能進 git」的清單(protected.no_commit);不要 commit 金鑰檔")

        # H2:子 agent 禁區
        if ctx.is_sub and on["H2"]:
            if sub == "push":
                raise Block("H2", f"子 agent 不能 git push;{TO_MAIN}")
            if sub == "tag" and tag_writes(gargs):
                raise Block("H2", f"子 agent 不能建立或刪除 git tag;{TO_MAIN}")
            if asub and asub[:1] == ["deploy"]:
                raise Block("H2", f"子 agent 不能部署;{TO_MAIN}")
            if deploy_pat and cmd_matches(c, deploy_pat):
                raise Block("H2", f"子 agent 不能執行部署指令;{TO_MAIN}")
            if name in READERS and any(adf_config.match_globs(a, cfg.get("protected.no_read") or adf_config.SECRET_GLOBS)
                                       for a in positionals(args)):
                raise Block("H2", f"子 agent 不能讀金鑰類的檔(protected.no_read);{TO_MAIN}")
            if any(adf_config.under_any(resolve(p, cur), ctx.project, cfg.get("protected.subagent_no_edit") or [])
                   for p in touched):
                raise Block("H2", f"子 agent 不能改這個檔(protected.subagent_no_edit);{TO_MAIN}")

        # H3:唯讀角色不改專案
        if ctx.role in adf_config.READONLY_ROLES and on["H3"]:
            gdir = cur
            ga = c.args()
            if sub and "-C" in ga[:ga.index(sub)] and ga.index("-C") + 1 < len(ga):
                gdir = resolve(ga[ga.index("-C") + 1], cur)
            # 專案外的複本(git worktree)裡還原、重設檔案不算改專案;commit、stash 會動到共用的 repo,照擋
            outside = adf_config.rel_to(gdir, ctx.project) is None
            if sub in GIT_CHANGES and not (outside and sub in GIT_COPY_LOCAL):
                raise Block("H3", f"{ROLE_ZH[ctx.role]}角色不能執行會改動專案的 git {sub};"
                                  "要在別的狀態下測,用 git worktree add <專案外的暫存目錄> 開一份複本")
            if any(not role_can_write(ctx, p, cur) for p in touched):
                raise Block("H3", h3_msg(ctx))

        # H5:部署只走 adf deploy、自訂擋下的指令
        if on["H5"]:
            if not ctx.is_sub and deploy_pat and cmd_matches(c, deploy_pat):
                raise Block("H5", "不直接執行部署指令;先讓 adf gate 通過,得到能同意部署的人當次同意後用 adf deploy")
            for b in cfg.get("blocked_commands") or []:
                who = b.get("who", "all")
                if (who == "all" or (who == "sub") == ctx.is_sub) and cmd_matches(c, pattern_tokens(b["match"])):
                    raise Block("H5", (b.get("say") or "這個指令在設定檔的 blocked_commands 裡").strip())

        # H4:主對話用 Bash 寫產品程式
        if not ctx.is_sub and on["H4"]:
            if any(adf_config.under_any(resolve(p, cur), ctx.project, cfg.get("product_paths") or []) for p in targets):
                raise Block("H4", "主對話不改產品程式(product_paths);派 implementer 去改")

        if name == "cd":
            pos = positionals(args)
            if pos and pos[0] != "-":
                cur = resolve(pos[0], cur)
            elif pos:
                cur = ctx.cwd  # cd - 回到哪裡不確定,當成回到專案


def spec_missing(content: str) -> list[str]:
    """規格缺哪些東西(章節標題,或一行「不適用:章節名(理由)」;以及級別那一行)。"""
    lines = [l.strip() for l in content.splitlines()]
    miss = []
    if not adf_docs.spec_tier(content):
        miss.append("「級別:輕 / 一般 / 重」那一行")
    for sec in adf_config.SPEC_SECTIONS:
        has = any(re.match(r"^#{2,3}\s+" + re.escape(sec), l) for l in lines) or \
            any(re.match(r"^[-*]?\s*不適用\s*[::]\s*" + re.escape(sec), l) for l in lines)
        if not has:
            miss.append(sec)
    return miss


def is_spec_file(cfg: adf_config.Config, full: str) -> bool:
    rel = adf_config.rel_to(full, cfg.abs(cfg.get("docs.specs")))
    if rel is None or "/" in rel or not rel.endswith(".md"):
        return False
    return not rel.upper().startswith("TEMPLATE") and not rel.endswith(".must-test.md") and rel.lower() != "readme.md"


def check_edit(ctx: Ctx, tool: str, ti: dict) -> None:
    cfg, on = ctx.cfg, ctx.on
    for key in ("file_path", "notebook_path"):
        p = ti.get(key)
        if not isinstance(p, str) or not p:
            continue
        full = resolve(p, ctx.cwd)
        if on["H11"] and (full == os.path.normpath(ctx.off_path) or
                          (full == os.path.normpath(ctx.config_path) and os.path.exists(full))):
            raise Block("H11", H11_FILE)
        if ctx.is_sub and on["H2"]:
            if adf_config.under_any(full, ctx.project, cfg.get("protected.subagent_no_edit") or []):
                raise Block("H2", f"子 agent 不能改這個檔(protected.subagent_no_edit);{TO_MAIN}")
        if ctx.role in adf_config.READONLY_ROLES and on["H3"] and not role_can_write(ctx, p, ctx.cwd):
            raise Block("H3", h3_msg(ctx))
        if not ctx.is_sub and on["H4"] and adf_config.under_any(full, ctx.project, cfg.get("product_paths") or []):
            raise Block("H4", "主對話不改產品程式(product_paths);派 implementer 去改")
        if tool == "Write" and on["H7"] and is_spec_file(cfg, full) and not os.path.exists(full):
            content = ti.get("content")
            miss = spec_missing(content if isinstance(content, str) else "")
            if miss:
                raise Block("H7", "新規格缺這些:" + "、".join(miss) + ";照 " + cfg.get("docs.specs")
                            + "/TEMPLATE.md 補上,真的不適用就寫一行「不適用:<章節名>(理由)」")


def check_read(ctx: Ctx, ti: dict) -> None:
    p = ti.get("file_path")
    if ctx.is_sub and ctx.on["H2"] and isinstance(p, str) and \
            adf_config.match_globs(p, ctx.cfg.get("protected.no_read") or adf_config.SECRET_GLOBS):
        raise Block("H2", f"子 agent 不能讀金鑰類的檔(protected.no_read);{TO_MAIN}")


def check_agent(ctx: Ctx, ti: dict) -> None:
    if ctx.is_sub or not ctx.on["H6"]:
        return
    role = role_of(ti.get("subagent_type") or "")
    if not role:
        return
    want = ctx.cfg.model_for(role).strip().lower()
    got = str(ti.get("model") or "").strip().lower()
    if want and want != "inherit" and want not in got:
        raise Block("H6", f"派 {role}({ROLE_ZH[role]})要用設定檔指定的模型:Agent 工具的 model 參數填 {want}"
                          f"(現在是「{got or '沒填'}」)")


# H9 的金鑰樣式
_HASH_WORDS = re.compile(r"(?i)(sha-?\d*|hash|digest|checksum|commit|雜湊|指紋|md5)[^0-9a-f]{0,24}$")
HEX64 = re.compile(r"(?<![0-9a-fA-F])[0-9a-fA-F]{64}(?![0-9a-fA-F])")
KEY_PATTERNS = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"(?<![A-Za-z0-9])sk-[A-Za-z0-9_-]{16,}"),
    re.compile(r"(?<![A-Za-z0-9])(?:ghp_|gho_|ghs_|github_pat_|AIza|AKIA|xox[bp]-)[A-Za-z0-9_-]{12,}"),
    re.compile(r"(?<!\d)\d{8,10}:[A-Za-z0-9_-]{35}(?![A-Za-z0-9_-])"),
]


def looks_secret(text: str) -> bool:
    if any(p.search(text) for p in KEY_PATTERNS):
        return True
    for m in HEX64.finditer(text):
        if not _HASH_WORDS.search(text[max(0, m.start() - 40):m.start()]):
            return True  # 前面沒有「sha / 雜湊 / commit」這類字的 64 位十六進位
    return False


def protected_values(cfg: adf_config.Config) -> list[str]:
    """受保護檔案(往下找兩層)裡 KEY=VALUE 的值,長度 ≥ 12 的;只留在記憶體。"""
    vals: list[str] = []
    globs = cfg.get("protected.no_read") or adf_config.SECRET_GLOBS
    skip = {".git", "node_modules", ".adf", ".venv", "venv", "dist", "build", ".next", "target"}
    for root, dirs, files in os.walk(cfg.project):
        depth = os.path.relpath(root, cfg.project).count(os.sep) + (0 if root == cfg.project else 1)
        dirs[:] = [d for d in dirs if d not in skip] if depth < 2 else []
        for fn in files:
            if not adf_config.match_globs(fn, globs):
                continue
            try:
                with open(os.path.join(root, fn), encoding="utf-8", errors="replace") as f:
                    lines = f.read(200_000).splitlines()
            except OSError:
                continue
            for line in lines:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                v = line.split("=", 1)[1].strip().strip("'\"")
                if len(v) >= 12:
                    vals.append(v)
    return vals


def _strings(x) -> list[str]:
    if isinstance(x, str):
        return [x]
    if isinstance(x, dict):
        return [s for v in x.values() for s in _strings(v)]
    if isinstance(x, list):
        return [s for v in x for s in _strings(v)]
    return []


def check_outbound(ctx: Ctx, ti: dict) -> None:
    texts = _strings(ti)
    globs = ctx.cfg.get("protected.no_commit") or adf_config.SECRET_GLOBS
    if any(len(t) < 300 and "\n" not in t and adf_config.match_globs(t, globs) for t in texts):
        raise Block("H9", "要送出去的附件是金鑰類的檔;不能送")
    joined = "\n".join(texts)
    if looks_secret(joined) or any(v in joined for v in protected_values(ctx.cfg)):
        raise Block("H9", "要送出去的文字裡有金鑰樣式的字串;拿掉後再送,不要在回覆裡重貼那段內容")


# ---------------------------------------------------------------- 主程式

def check(cfg: adf_config.Config, data: dict) -> None:
    tool = data.get("tool_name") or ""
    ti = data.get("tool_input")
    if not isinstance(ti, dict):
        ti = {}
    ctx = Ctx(cfg, data)
    if tool == "Bash":
        check_bash(ctx, ti.get("command", ""))
    elif tool in EDIT_TOOLS:
        check_edit(ctx, tool, ti)
    elif tool == "Read":
        check_read(ctx, ti)
    elif tool in AGENT_TOOLS:
        check_agent(ctx, ti)
    if ctx.on["H9"] and tool in (cfg.get("outbound_tools") or []):
        check_outbound(ctx, ti)


def log_line(cfg: adf_config.Config | None, code: str, who: str, tool: str) -> None:
    try:
        d = cfg.state_dir if cfg else os.path.join(adf_config.find_project(), adf_config.STATE_REL)
        if (cfg is None or cfg.status == "missing") and not os.path.isdir(d):
            return  # 還沒設定的專案不替它建目錄
        os.makedirs(d, exist_ok=True)
        clean = lambda s: re.sub(r"[\t\r\n]", " ", str(s))[:80] or "-"  # noqa: E731
        with open(os.path.join(d, "hook.log"), "a", encoding="utf-8") as f:
            f.write(f"{dt.datetime.now().astimezone().isoformat(timespec='seconds')}\t{clean(code)}\t{clean(who)}\t{clean(tool)}\n")
    except Exception:
        pass


def main() -> int:
    data = None
    cfg = None
    try:
        data = json.loads(sys.stdin.read())
        if not isinstance(data, dict):
            raise TypeError("hook input")
        cfg = adf_config.load(data.get("cwd"))
        if cfg.status == "missing" or cfg.off:
            return 0
        check(cfg, data)
        return 0
    except Block as b:
        who = "main"
        if isinstance(data, dict) and data.get("agent_id"):
            who = str(data.get("agent_type") or "agent")
        log_line(cfg, b.code, who, str((data or {}).get("tool_name") or "-"))
        sys.stderr.write(f"[{b.code}] {b.msg}\n")
        return 2
    except Exception as e:  # 自己出錯一律放行
        log_line(cfg, "內部錯誤", "guard:" + type(e).__name__, str(data.get("tool_name") or "-") if isinstance(data, dict) else "-")
        return 0


if __name__ == "__main__":
    sys.exit(main())
