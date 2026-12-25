#!/usr/bin/env python3
"""把「包在別的指令裡才真正要跑的指令」拿出來,給 guard.py 與 adf run 用同一套規則看。

會展開的:adf run --cmd、adf run <名稱>(設定檔的指令 + 額外參數)、adf second-opinion(設定檔的外部指令)、
sh / bash -c、餵給 sh 的 heredoc / here-string / echo、eval、同一行設過的變數當指令($c)、find -exec、
npm / pnpm / yarn / bun 的 script、make 的目標。
看不到的:腳本檔的內容(sh x.sh、python3 x.py)、其他語言裡再呼叫的指令、環境變數的值。
"""
from __future__ import annotations

import json
import os
import re

from bashlex import Cmd, cmd_name, parse_bash, positionals, resolve

SHELLS = ("bash", "sh", "zsh", "dash", "ksh")
MAX_DEPTH = 8
RUN_USAGE = "用法:adf run <名稱> [要接在指令後面的字…];或 adf run [--expect-fail] --cmd \"<指令>\" --name <名>"


# ---------------------------------------------------------------- 指令比對(guard 與 adf 共用)

def cmd_tokens(c: Cmd) -> list[str]:
    """這道指令的字(去掉包裝與前面的 bash / sh)。"""
    if not c.argv:
        return []
    toks = [t.text for t in c.argv]
    if cmd_name(toks[0]) in ("bash", "sh", "zsh") and len(toks) > 1 and not toks[1].startswith("-"):
        toks = toks[1:]
    return toks


def pattern_tokens(pattern: str) -> list[str]:
    """設定檔裡寫的指令 → 要比對的字。有好幾道(a && b)時只取最後一道(真正做事的那道)。"""
    cmds = [x for x in parse_bash(pattern or "") if cmd_tokens(x)]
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
    if re.match(r"^(python|pypy)(\d+(\.\d+)*)?$", cmd_name(toks[0])):
        k = 1
        while k < len(toks) and toks[k].startswith("-") and toks[k] not in ("-c", "-m", "-"):
            k += 2 if toks[k] in ("-W", "-X") else 1  # 直譯器自己的選項(-u、-B、-W ignore…)
        if k < len(toks) and cmd_name(toks[k]) == "adf":
            return toks[k + 1:]
    return None


def manages(asub: list[str] | None) -> str:
    """是不是「代表人的同意或會改設定」的 adf 指令;是就回它的叫法。"""
    if not asub:
        return ""
    if asub[0] in ("override", "confirm", "deploy"):
        return "adf " + asub[0]
    if asub[0] == "setup" and "--dry-run" not in asub:
        for flag in ("--merge", "--remove"):
            if flag in asub:
                return "adf setup " + flag
    return ""


# ---------------------------------------------------------------- adf run 的參數(adf 自己與 hook 用同一份拆法)

def quote(a: str) -> str:
    return a if re.fullmatch(r"[\w@%+=:,./-]+", a) else "'" + a.replace("'", "'\"'\"'") + "'"


def split_run(argv: list[str]) -> dict:
    """adf run 後面的字 → {cmd, name, target, extra, expect_fail}。--cmd 後面的字全部都是指令的一部分。

    adf 會直接印用法結束的寫法丟 ValueError(訊息就是要印的字)。
    """
    name, expect, target, extra, cmd = None, False, None, [], None
    i = 0
    while i < len(argv):
        t = argv[i]
        if t == "--cmd" or t.startswith("--cmd="):
            rest = ([t[6:]] if t.startswith("--cmd=") else []) + argv[i + 1:]
            while rest:  # 結尾的 --name <名>、--expect-fail 是給 adf 的
                if len(rest) >= 3 and rest[-2] == "--name":
                    name, rest = rest[-1], rest[:-2]
                elif rest[-1].startswith("--name=") and len(rest) > 1:
                    name, rest = rest[-1][7:], rest[:-1]
                elif rest[-1] == "--expect-fail" and len(rest) > 1:
                    expect, rest = True, rest[:-1]
                else:
                    break
            if not rest or not rest[0].strip():
                raise ValueError("--cmd 後面要接指令:adf run --cmd \"<指令>\" --name <名>")
            # 第一個字本身含空白 = 加了引號的整行指令,照原樣;其餘的字逐一加引號接回去
            cmd = " ".join([rest[0] if (len(rest) == 1 or re.search(r"\s", rest[0])) else quote(rest[0])] + [quote(x) for x in rest[1:]])
            break
        if t == "--name" and i + 1 < len(argv) and target is None:
            name = argv[i + 1]
            i += 2
            continue
        if t.startswith("--name=") and target is None:
            name = t[7:]
        elif t == "--expect-fail" and target is None:
            expect = True
        elif target is None and not t.startswith("-"):
            target = t
        elif target is None:
            raise ValueError(f"adf run 看不懂「{t}」。{RUN_USAGE}")
        else:
            extra = argv[i:]
            if extra and extra[0] == "--":
                extra = extra[1:]
            break
        i += 1
    return {"cmd": cmd, "name": name, "target": target, "extra": extra, "expect_fail": expect}


def full_command(command: str, extra: list[str] | None) -> str:
    """設定檔的指令接上額外參數,就是 adf run <名稱> 真正交給 shell 的那一行。"""
    return command + ("" if not extra else " " + " ".join(quote(a) for a in extra))


# ---------------------------------------------------------------- 展開

def assignments(c: Cmd) -> dict:
    """這道指令設了哪些變數(c='…'、export c='…');後面拿 $c 當指令時要知道內容。"""
    if not c.argv:
        return dict(c.env)
    if c.name in ("export", "declare", "local", "readonly", "typeset"):
        return dict(a.split("=", 1) for a in c.args() if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", a))
    return {}


class Inner:
    """包在裡面的一段指令。

    kind:run-cmd / run-name / second / shell / eval / var / find / script
    strict:這段字就是要交給 shell 跑的(看不出指令名稱時要擋);script 是檔案裡抄來的,只看得懂的部分照查
    trusted:這段字裡哪一部分是人寫在設定檔或專案腳本裡的(那部分自己寫到的檔不算角色在改專案)
    """

    def __init__(self, kind: str, text: str, cwd: str, strict: bool = False, trusted: str | None = None,
                 in_run: bool = False, target: str = ""):
        self.kind, self.text, self.cwd, self.strict, self.trusted = kind, text, cwd, strict, trusted
        self.in_run, self.target = in_run, target


class Unknown(Exception):
    """包起來了,但看不出裡面真正要跑什麼。"""


_VAR = re.compile(r"^\$\{?([A-Za-z_][A-Za-z0-9_]*)\}?$")
_SUBST_AS_CMD = re.compile(r"(?:^|[;&|\n({])\s*(?:\$\((?!\()|`)")


def starts_with_substitution(text: str) -> bool:
    """指令名稱的位置是 $(…) 或反引號:要跑什麼得先跑過才知道。"""
    return bool(_SUBST_AS_CMD.search(text))


def _read_json(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def npm_script(c: Cmd, cur: str) -> str | None:
    """npm run x / npm test / pnpm x / yarn x → package.json 裡那個 script 的內容(含 pre / post);看不到回 None。"""
    name = c.name
    if name not in ("npm", "pnpm", "yarn", "bun"):
        return None
    pos = positionals(c.args(), ("--prefix", "-C", "--dir", "--cwd", "--filter", "-w", "--workspace"))
    if not pos:
        return None
    scripts = _read_json(os.path.join(cur, "package.json")).get("scripts")
    if not isinstance(scripts, dict):
        return None
    if pos[0] in ("run", "run-script") and len(pos) > 1:
        key = pos[1]
    elif pos[0] in ("test", "t", "tst", "start", "stop", "restart"):
        key = {"t": "test", "tst": "test"}.get(pos[0], pos[0])
    elif name != "npm" and pos[0] in scripts:
        key = pos[0]
    else:
        return None
    parts = [scripts.get(k) for k in ("pre" + key, key, "post" + key)]
    parts = [p for p in parts if isinstance(p, str) and p.strip()]
    return " && ".join(parts) if parts else None


def make_recipes(c: Cmd, cur: str) -> tuple[str, str] | None:
    """make [目標…] → (那些目標與它們依賴的目標的指令, 在哪個目錄做);看不到回 None。"""
    if c.name not in ("make", "gmake"):
        return None
    args = c.args()
    d, mk = cur, None
    k = 0
    targets = []
    while k < len(args):
        a = args[k]
        if a in ("-C", "--directory") and k + 1 < len(args):
            d = resolve(args[k + 1], d)
            k += 2
            continue
        if a in ("-f", "--file", "--makefile") and k + 1 < len(args):
            mk = args[k + 1]
            k += 2
            continue
        if a in ("-j", "-l", "-o", "-W", "-I") and k + 1 < len(args) and not args[k + 1].startswith("-"):
            k += 2
            continue
        if not a.startswith("-") and "=" not in a:
            targets.append(a)
        k += 1
    path = next((p for p in ([resolve(mk, d)] if mk else [os.path.join(d, n) for n in ("GNUmakefile", "makefile", "Makefile")])
                 if os.path.isfile(p)), None)
    if not path:
        return None
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            lines = f.read(400_000).splitlines()
    except OSError:
        return None
    rules: dict[str, tuple[list[str], list[str]]] = {}
    order: list[str] = []
    now: list[str] = []
    for line in lines:
        if line.startswith("\t"):
            for t in now:
                rules[t][1].append(re.sub(r"^[@+\-\s]+", "", line.strip()))
            continue
        m = re.match(r"^([^\s:=#][^:=#]*):(?!=)([^=]*)$", line)
        if m:
            now = m.group(1).split()
            for t in now:
                rules.setdefault(t, ([], []))
                rules[t][0].extend(m.group(2).split(";")[0].split())
                if not t.startswith(".") and t not in order:
                    order.append(t)
        elif line.strip() and not line.startswith("#"):
            now = []
    want = targets or order[:1]
    seen: list[str] = []

    def add(t: str, depth: int = 0):
        if t in seen or t not in rules or depth > 20:
            return
        seen.append(t)
        for dep in rules[t][0]:
            add(dep, depth + 1)

    for t in want:
        add(t)
    body = [l for t in seen for l in rules[t][1] if l]
    return ("\n".join(body), d) if body else None


def expansions(c: Cmd, cur: str, project: str, config: dict, variables: dict, prev: Cmd | None) -> list[Inner]:
    """這道指令裡包著哪些真正要跑的指令。看不出來丟 Unknown。"""
    out: list[Inner] = []
    if not c.argv:
        return out
    first = c.argv[0].text
    args = c.args()
    name = cmd_name(first)

    # 同一行設過的變數拿來當指令:c='git push'; $c
    if first.startswith("$") and not first.startswith("$("):
        m = _VAR.match(first)
        if m and m.group(1) in variables:
            out.append(Inner("var", variables[m.group(1)] + "".join(" " + quote(a) for a in args), cur, strict=True))
        else:
            raise Unknown(first)
        return out

    if name in SHELLS:
        k = next((i for i, a in enumerate(args) if re.fullmatch(r"-[A-Za-z]*c[A-Za-z]*", a)), None)
        if k is not None:
            if k + 1 >= len(args):
                raise Unknown(name + " -c")
            out.append(Inner("shell", args[k + 1], cur, strict=True))
        elif not [a for a in args if not a.startswith("-")]:  # 沒有腳本檔:指令從 stdin 來
            for body in c.heredocs:
                out.append(Inner("shell", body, cur, strict=True))
            for op, t in c.redirs:
                if op == "<<<":
                    out.append(Inner("shell", t.text, cur, strict=True))
            if prev is not None and prev.name in ("echo", "printf") and not c.heredocs:
                out.append(Inner("shell", " ".join(a for a in prev.args() if not re.fullmatch(r"-[neE]+", a)), cur, strict=True))
    elif name == "eval":
        out.append(Inner("eval", " ".join(args), cur, strict=True))
    elif name == "trap" and args and args[0] not in ("-l", "-p", "-", ""):
        out.append(Inner("shell", args[0], cur, strict=True))  # trap '<指令>' EXIT:離開時會跑
    elif name == "find":
        k = 0
        while k < len(args):
            if args[k] in ("-exec", "-execdir", "-ok", "-okdir"):
                j = k + 1
                while j < len(args) and args[j] not in (";", "+"):
                    j += 1
                if j > k + 1:
                    out.append(Inner("find", " ".join(quote(a) for a in args[k + 1:j]), cur))
                k = j
            k += 1

    asub = adf_sub(c)
    if asub and asub[0] == "run" and not {"-h", "--help"} & set(asub[1:2]):
        try:
            r = split_run(asub[1:])
        except ValueError:
            return out  # adf 自己會印用法結束,什麼都不會跑
        commands = config.get("commands") if isinstance(config.get("commands"), dict) else {}
        if r["cmd"]:
            out.append(Inner("run-cmd", r["cmd"], project, strict=True, in_run=True))
        elif r["target"]:
            if "$" in r["target"] or "`" in r["target"]:
                raise Unknown("adf run " + r["target"])
            if isinstance(commands.get(r["target"]), str):
                base = commands[r["target"]]
                out.append(Inner("run-name", full_command(base, r["extra"]), project, trusted=base, in_run=True, target=r["target"]))
    elif asub and asub[0] == "second-opinion" and "--dry-run" not in asub:
        so = config.get("second_opinion") if isinstance(config.get("second_opinion"), dict) else {}
        if so.get("enabled") and isinstance(so.get("command"), str) and so["command"].strip():
            out.append(Inner("second", so["command"], cur, trusted=so["command"]))

    script = npm_script(c, cur)
    if script:
        out.append(Inner("script", script, cur, trusted=script))
    mk = make_recipes(c, cur)
    if mk:
        out.append(Inner("script", mk[0], mk[1], trusted=mk[0]))
    return out


# ---------------------------------------------------------------- adf run 自己的拒絕

def run_refusal(command: str, config: dict, project: str, target: str = "") -> str:
    """這一行不能用 adf run 跑的理由;可以跑回空字串。人在終端機直接下也一樣。"""
    commands = config.get("commands") if isinstance(config.get("commands"), dict) else {}
    deploy = commands.get("deploy") if isinstance(commands.get("deploy"), str) else ""
    use_deploy = "部署只走 adf deploy(它會先看目前的 commit 有沒有 gate 通過紀錄);adf run 不能拿來部署"
    if target == "deploy":
        return use_deploy
    pat = pattern_tokens(deploy)

    def walk(text: str, cwd: str, depth: int) -> str:
        if depth > MAX_DEPTH:
            return ""
        variables: dict = {}
        prev = None
        for c in parse_bash(text):
            variables.update(assignments(c))
            if not c.argv:
                continue
            if pat and cmd_matches(c, pat):
                return "這道指令就是設定檔的部署指令(commands.deploy);" + use_deploy
            what = manages(adf_sub(c))
            if what:
                return (f"{what} 不能包在 adf run 裡:" + ("部署直接用 adf deploy" if what == "adf deploy" else
                        "它代表人的同意或會改設定,要直接執行(確認由主對話在人說了可以之後跑;放行與改設定由人在終端機跑)"))
            if (adf_sub(c) or [""])[0] == "run":
                return "adf run 不能包在 adf run 裡(兩層會等同一把鎖);裡面那一層直接寫要跑的指令"
            try:
                inner = expansions(c, cwd, project, config, variables, prev)
            except Unknown:
                inner = []
            for x in inner:
                why = walk(x.text, x.cwd, depth + 1)
                if why:
                    return why
            prev = c
        return ""

    return walk(command, project, 0)

