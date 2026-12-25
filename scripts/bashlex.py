#!/usr/bin/env python3
"""Bash 指令的簡化解析:把一段指令切成一道道簡單指令,給 guard.py 判斷用。

- heredoc 內文、`#` 註解丟掉;引號拿掉但內容保留,並標記這個字有沒有引號。
- 指令名稱只認沒有引號的字,所以 echo / grep / python3 -c 的引號參數裡出現關鍵字不會誤擋。
- 這是簡化版:`bash -c "…"`、`eval` 裡真的會執行的字串不會被看到。
"""
from __future__ import annotations

import os
import re


class Block(Exception):
    def __init__(self, code: str, msg: str):
        super().__init__(code)
        self.code = code
        self.msg = msg


# ---------------------------------------------------------------- Bash 切字

class Tok:
    __slots__ = ("text", "quoted", "op")

    def __init__(self, text: str, quoted: bool = False, op: str | None = None):
        self.text = text
        self.quoted = quoted  # 這個字有任何一部分在引號裡
        self.op = op          # 重導向符號(>、>>、<…);一般字是 None

    def __repr__(self):  # 除錯用
        return f"Tok({self.text!r},{self.quoted},{self.op})"


_HEREDOC = re.compile(r"<<(-?)\s*(?:'([^'\n]*)'|\"([^\"\n]*)\"|\\?([\w.\-]+))")
_REDIR = re.compile(r"&>>|&>|>>|>\||>&|>|<&|<>|<")
_SEPS = ("&&", "||", ";;", "|&", ";", "|", "&", "(", ")")


def lex(command: str) -> list[list[Tok]]:
    """把 Bash 指令切成簡單指令的串列,每道是 Tok 的串列(字與重導向符號)。

    - `;`、`&&`、`||`、`|`、`&`、`(`、`)`、換行、`$(`、反引號都當分隔。
    - heredoc 內文(`<<'EOF' … EOF`、`<<-`、不加引號)整段丟掉。
    - 單雙引號、`$'…'` 去掉引號符號、保留內容,並把那個字標成 quoted。
    - 字開頭的 `#` 到行尾是註解,丟掉。
    """
    s = command
    n = len(s)
    cmds: list[list[Tok]] = []
    cur: list[Tok] = []
    buf: list[str] = []
    st = {"in_word": False, "quoted": False}
    pending: list[str] = []  # 這一行出現的 heredoc 結束字

    def end_word():
        if st["in_word"]:
            cur.append(Tok("".join(buf), st["quoted"]))
        buf.clear()
        st["in_word"] = False
        st["quoted"] = False

    def end_cmd():
        end_word()
        if cur:
            cmds.append(list(cur))
        cur.clear()

    i = 0
    while i < n:
        c = s[i]
        if c == "\n":
            end_cmd()
            i += 1
            for delim in pending:  # 跳過 heredoc 內文,直到一行(去頭尾空白)等於結束字
                while i < n:
                    j = s.find("\n", i)
                    line = s[i:] if j < 0 else s[i:j]
                    i = n if j < 0 else j + 1
                    if line.strip() == delim:
                        break
            pending = []
            continue
        if c == "\\":
            if i + 1 < n and s[i + 1] == "\n":
                i += 2
                continue
            if i + 1 < n:
                buf.append(s[i + 1])
                st["in_word"] = True
            i += 2
            continue
        if c == "'" or (c == "$" and s.startswith("$'", i)):
            start = i + (2 if c == "$" else 1)
            j = s.find("'", start)
            buf.append(s[start:] if j < 0 else s[start:j])
            i = n if j < 0 else j + 1
            st["in_word"] = True
            st["quoted"] = True
            continue
        if c == '"':
            j = i + 1
            part: list[str] = []
            while j < n and s[j] != '"':
                if s[j] == "\\" and j + 1 < n and s[j + 1] in '"\\$`':
                    part.append(s[j + 1])
                    j += 2
                    continue
                part.append(s[j])
                j += 1
            buf.append("".join(part))
            i = min(j + 1, n)
            st["in_word"] = True
            st["quoted"] = True
            continue
        if c == "#" and not st["in_word"]:
            j = s.find("\n", i)
            i = n if j < 0 else j
            continue
        if c in " \t\r":
            end_word()
            i += 1
            continue
        if s.startswith("$(", i):
            end_cmd()
            i += 2
            continue
        if c == "`":
            end_cmd()
            i += 1
            continue
        if s.startswith("<<<", i):
            end_word()
            cur.append(Tok("", op="<<<"))
            i += 3
            continue
        if s.startswith("<<", i):
            m = _HEREDOC.match(s, i)
            if m:
                end_word()
                delim = next(g for g in (m.group(2), m.group(3), m.group(4)) if g is not None)
                pending.append(delim)
                cur.append(Tok("", op="<<"))
                i = m.end()
                continue
        if c in "<>" or s.startswith("&>", i):
            # 2>、2>> 這類:前面的數字是 fd,不是字
            if st["in_word"] and not st["quoted"] and "".join(buf).isdigit():
                buf.clear()
                st["in_word"] = False
            end_word()
            m = _REDIR.match(s, i)
            op = m.group(0)
            cur.append(Tok("", op=">" if op == ">|" else op))
            i = m.end()
            continue
        sep = next((x for x in _SEPS if s.startswith(x, i)), None)
        if sep:
            end_cmd()
            i += len(sep)
            continue
        buf.append(c)
        st["in_word"] = True
        i += 1
    end_cmd()
    return cmds


class Cmd:
    """一道簡單指令:words(不含重導向)、redirs [(符號, 目標字)]、env(前置的 X=Y)、argv(去掉包裝後的指令)。"""

    def __init__(self, toks: list[Tok]):
        self.words: list[Tok] = []
        self.redirs: list[tuple[str, Tok]] = []
        k = 0
        while k < len(toks):
            t = toks[k]
            if t.op is not None:
                if t.op == "<<":
                    k += 1
                    continue
                if k + 1 < len(toks) and toks[k + 1].op is None:
                    self.redirs.append((t.op, toks[k + 1]))
                    k += 2
                    continue
                k += 1
                continue
            self.words.append(t)
            k += 1
        self.first = self.words[0] if self.words else None
        self.env, self.argv = unwrap(self.words)

    @property
    def name(self) -> str:
        """指令名稱(basename、去掉 @版本);第一個字有引號時回空字串(引號裡的字不當指令)。"""
        if not self.argv or self.argv[0].quoted:
            return ""
        return cmd_name(self.argv[0].text)

    def args(self) -> list[str]:
        return [t.text for t in self.argv[1:]]


_ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_KEYWORDS = {"!", "{", "}", "if", "then", "else", "elif", "fi", "do", "done", "while", "until", "time"}


def cmd_name(text: str) -> str:
    base = os.path.basename(text)
    if base.startswith("@"):
        return base
    return base.split("@", 1)[0]


def unwrap(words: list[Tok]) -> tuple[dict, list[Tok]]:
    """去掉前面的保留字、X=Y、sudo / env / nohup / timeout 等包裝,以及 npx / pnpm dlx / pnpm exec。"""
    env: dict[str, str] = {}
    w = list(words)
    changed = True
    while w and changed:
        changed = False
        t = w[0]
        if t.quoted and not _ASSIGN.match(t.text):
            break
        if t.text in _KEYWORDS:
            w = w[1:]
            changed = True
            continue
        if _ASSIGN.match(t.text):
            k, v = t.text.split("=", 1)
            env[k] = v
            w = w[1:]
            changed = True
            continue
        name = cmd_name(t.text)
        if name in ("sudo", "nohup", "exec", "command", "builtin", "setsid", "stdbuf", "xargs"):
            w = w[1:]
            while w and w[0].text.startswith("-"):
                w = w[1:]
            changed = True
        elif name == "env":
            w = w[1:]
            while w and (w[0].text.startswith("-") or _ASSIGN.match(w[0].text)):
                if _ASSIGN.match(w[0].text):
                    k, v = w[0].text.split("=", 1)
                    env[k] = v
                w = w[1:]
            changed = True
        elif name == "nice":
            w = w[1:]
            if w and w[0].text == "-n":
                w = w[2:]
            elif w and w[0].text.startswith("-"):
                w = w[1:]
            changed = True
        elif name == "timeout":
            w = w[1:]
            while w and w[0].text.startswith("-"):
                opt = w[0].text
                w = w[1:]
                if opt in ("-s", "-k", "--signal", "--kill-after") and w:
                    w = w[1:]
            if w:
                w = w[1:]  # 時間
            changed = True
        elif name in ("npx", "pnpx", "bunx"):
            w = w[1:]
            while w and w[0].text.startswith("-"):
                opt = w[0].text
                w = w[1:]
                if opt in ("-p", "--package") and w:
                    w = w[1:]
            changed = True
        elif name in ("pnpm", "yarn") and len(w) > 1 and w[1].text in ("dlx", "exec"):
            w = w[2:]
            changed = True
    return env, w


def parse_bash(command: str) -> list[Cmd]:
    return [Cmd(t) for t in lex(command)]


def positionals(args: list[str], takes_value: tuple[str, ...] = ()) -> list[str]:
    """去掉選項後的位置參數;takes_value 裡的選項會吃掉下一個字。`--` 後面全部算位置參數。"""
    out = []
    k = 0
    while k < len(args):
        a = args[k]
        if a == "--":
            out.extend(args[k + 1:])
            break
        if a.startswith("-") and a != "-":
            if a in takes_value:
                k += 1
            k += 1
            continue
        out.append(a)
        k += 1
    return out


# ---------------------------------------------------------------- 路徑

def resolve(path: str, cwd: str) -> str:
    p = os.path.expanduser(path)
    if not os.path.isabs(p):
        p = os.path.join(cwd or os.getcwd(), p)
    return os.path.normpath(p)


def under(path: str, base: str) -> bool:
    return path == base or path.startswith(base.rstrip("/") + "/")


def has_f_flag(args: list[str]) -> bool:
    for a in args:
        if a in ("--full",):
            return True
        if a.startswith("-") and not a.startswith("--") and "f" in a[1:]:
            return True
    return False



GIT_VALUE_OPTS = ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path")
COMMIT_VALUE_SHORT = "mFCct"
COMMIT_VALUE_LONG = ("--message", "--file", "--reuse-message", "--reedit-message", "--author", "--date",
                     "--template", "--fixup", "--squash", "--cleanup", "--trailer", "--pathspec-from-file")


def git_sub(c: Cmd) -> tuple[str | None, list[str]]:
    """git 的子指令與它的參數。不是 git 回 (None, [])。"""
    if c.name != "git":
        return None, []
    args = c.args()
    k = 0
    while k < len(args):
        a = args[k]
        if a in GIT_VALUE_OPTS:
            k += 2
            continue
        if a.startswith("-"):
            k += 1
            continue
        return a, args[k + 1:]
    return None, []


def commit_info(args: list[str]) -> tuple[bool, list[str]]:
    """git commit 的參數 → (有沒有 -a / --all, 路徑)。"""
    all_flag = False
    paths: list[str] = []
    k = 0
    while k < len(args):
        a = args[k]
        if a == "--":
            paths.extend(args[k + 1:])
            break
        if a.startswith("--"):
            if a == "--all":
                all_flag = True
            elif a in COMMIT_VALUE_LONG:
                k += 1
            k += 1
            continue
        if a.startswith("-") and a != "-":
            for j, ch in enumerate(a[1:]):
                if ch == "a":
                    all_flag = True
                if ch in COMMIT_VALUE_SHORT:
                    if j == len(a) - 2:
                        k += 1  # 值在下一個字
                    break  # 這個字剩下的是值
            k += 1
            continue
        paths.append(a)
        k += 1
    return all_flag, paths


def tag_writes(args: list[str]) -> bool:
    """git tag 是不是建立 / 刪除(只列出不算)。"""
    write_opts = {"-d", "--delete", "-a", "--annotate", "-s", "--sign", "-u", "--local-user", "-f", "--force",
                  "-m", "--message", "-F", "--file", "-e", "--edit"}
    list_mode = False
    pos = []
    k = 0
    while k < len(args):
        a = args[k]
        if a in write_opts or any(a.startswith(o + "=") for o in ("--message", "--file", "--local-user")):
            return True
        if a in ("-l", "--list"):
            list_mode = True
        elif a in ("--contains", "--no-contains", "--points-at", "--merged", "--no-merged", "--sort", "--format"):
            k += 1
        elif a.startswith("-"):
            if not a.startswith("--") and any(ch in "dasufmFe" for ch in a[1:]) and not a.startswith("-n"):
                return True
        else:
            pos.append(a)
        k += 1
    return bool(pos) and not list_mode


def sed_inplace_files(args: list[str]) -> list[str]:
    inplace = False
    script_given = False
    pos = []
    k = 0
    while k < len(args):
        a = args[k]
        if a == "--":
            pos.extend(args[k + 1:])
            break
        if a.startswith("--"):
            if a == "--in-place" or a.startswith("--in-place="):
                inplace = True
            elif a in ("--expression", "--file"):
                script_given = True
                k += 1
            elif a.startswith("--expression=") or a.startswith("--file="):
                script_given = True
            k += 1
            continue
        if a.startswith("-") and a != "-":
            body = a[1:]
            for j, ch in enumerate(body):
                if ch == "i":
                    inplace = True
                    break  # -i 後面的字是備份副檔名
                if ch in "ef":
                    script_given = True
                    if j == len(body) - 1:
                        k += 1
                    break
                if ch == "l":
                    if j == len(body) - 1:
                        k += 1
                    break
            k += 1
            continue
        pos.append(a)
        k += 1
    if not inplace:
        return []
    return pos if script_given else pos[1:]


def write_targets(c: Cmd) -> list[str]:
    """這道指令會寫入的檔:> / >> / &> 的目標、tee 的檔、sed -i 的檔。"""
    out = []
    for op, t in c.redirs:
        if op in (">", ">>", "&>", "&>>", "<>"):
            out.append(t.text)
        elif op == ">&" and not re.fullmatch(r"\d+-?|-", t.text):
            out.append(t.text)
    if c.name == "tee":
        out.extend(positionals(c.args()))
    elif c.name == "sed":
        out.extend(sed_inplace_files(c.args()))
    return [p for p in out if p and not p.startswith("/dev/")]
