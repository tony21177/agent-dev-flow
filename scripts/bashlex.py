#!/usr/bin/env python3
"""Bash 指令的簡化解析:把一段指令切成一道道簡單指令,給 guard.py 判斷用。

- heredoc 內文、`#` 註解丟掉;引號拿掉但內容保留,並標記這個字有沒有引號。
- 只有每道指令的第一個字是指令名稱(加不加引號都一樣),所以 echo / grep / python3 -c 的引號參數裡出現關鍵字不會誤擋。
- 雙引號裡的 `$(…)`、反引號真的會執行,拆出來排在那道指令前面;heredoc 內文留在那個 `<<` 的字上(餵給 sh 時要看)。
- `bash -c "…"`、`eval`、`adf run --cmd` 這類「字串裡才是真正要跑的指令」由 expand.py 展開。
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
    pending: list[tuple[str, Tok, bool]] = []  # 這一行出現的 heredoc:(結束字, 那個 << 的字, 結束字有沒有引號)
    pre: list[list[Tok]] = []  # 雙引號裡的命令替換:比所在的那道指令先執行

    def end_word():
        if st["in_word"]:
            cur.append(Tok("".join(buf), st["quoted"]))
        buf.clear()
        st["in_word"] = False
        st["quoted"] = False

    def end_cmd():
        end_word()
        cmds.extend(pre)
        pre.clear()
        if cur:
            cmds.append(list(cur))
        cur.clear()

    i = 0
    while i < n:
        c = s[i]
        if c == "\n":
            end_cmd()
            i += 1
            for delim, tok, quoted in pending:  # heredoc 內文不當指令,收在那個 << 的字上;直到一行(去頭尾空白)等於結束字
                body: list[str] = []
                while i < n:
                    j = s.find("\n", i)
                    line = s[i:] if j < 0 else s[i:j]
                    i = n if j < 0 else j + 1
                    if line.strip() == delim:
                        break
                    body.append(line)
                tok.text = "\n".join(body)
                if not quoted:  # 結束字沒加引號:內文裡的 $(…) 與反引號會執行
                    for inner in substitutions(tok.text):
                        cmds.extend(lex(inner))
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
                if s.startswith("$(", j) or s[j] == "`":  # 雙引號裡的命令替換:真的會執行
                    end = _sub_end(s, j)
                    inner = s[j + (2 if s[j] == "$" else 1):end]
                    pre.extend(lex(inner.replace('\\"', '"')))
                    part.append(s[j:end + 1])
                    j = end + 1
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
                t = Tok("", op="<<")
                pending.append((delim, t, m.group(4) is None or "\\" in m.group(0)))
                cur.append(t)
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


def _sub_end(s: str, j: int) -> int:
    """s[j] 是 `$(` 或反引號的開頭;回結尾符號的位置(找不到回最後一個字)。"""
    n = len(s)
    if s[j] == "`":
        k = j + 1
        while k < n and s[k] != "`":
            k += 2 if s[k] == "\\" else 1
        return min(k, n - 1)
    depth = 0
    k = j + 1
    while k < n:
        if s[k] == "\\":
            k += 2
            continue
        if s[k] == "(":
            depth += 1
        elif s[k] == ")":
            depth -= 1
            if depth == 0:
                return k
        k += 1
    return n - 1


def substitutions(text: str) -> list[str]:
    """一段文字裡的 `$(…)` 與反引號內容(給沒加引號的 heredoc 內文用)。"""
    out = []
    j = 0
    while j < len(text):
        if text[j] == "\\":
            j += 2
            continue
        if text.startswith("$(", j) or text[j] == "`":
            end = _sub_end(text, j)
            out.append(text[j + (2 if text[j] == "$" else 1):end])
            j = end + 1
            continue
        j += 1
    return out


class Cmd:
    """一道簡單指令:words(不含重導向)、redirs [(符號, 目標字)]、env(前置的 X=Y)、argv(去掉包裝後的指令)。"""

    def __init__(self, toks: list[Tok]):
        self.words: list[Tok] = []
        self.redirs: list[tuple[str, Tok]] = []
        self.heredocs: list[str] = []  # heredoc 內文
        k = 0
        while k < len(toks):
            t = toks[k]
            if t.op is not None:
                if t.op == "<<":
                    self.heredocs.append(t.text)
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
        """指令名稱(basename、去掉 @版本)。第一個字加了引號("git" push)一樣是指令。"""
        if not self.argv:
            return ""
        return cmd_name(self.argv[0].text)

    def args(self) -> list[str]:
        return [t.text for t in self.argv[1:]]


_ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_KEYWORDS = {"!", "{", "}", "if", "then", "else", "elif", "fi", "do", "done", "while", "until", "time"}


# 前面的包裝指令,以及它們哪些選項後面還要吃一個值
_WRAP_VALUE_OPTS = {"sudo": ("-u", "-g", "-C", "-h", "-p", "-U"), "nohup": (), "exec": ("-a",), "command": (), "builtin": (),
                    "setsid": (), "stdbuf": ("-i", "-o", "-e"),
                    "xargs": ("-n", "-I", "-P", "-L", "-s", "-d", "-E", "-a", "--max-args", "--max-procs", "--replace")}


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
        if name in _WRAP_VALUE_OPTS:
            takes = _WRAP_VALUE_OPTS[name]
            w = w[1:]
            while w and w[0].text.startswith("-"):
                opt = w[0].text
                w = w[1:]
                if opt in takes and w:
                    w = w[1:]  # 這個選項的值
            changed = True
        elif name == "env":
            w = w[1:]
            while w and (w[0].text.startswith("-") or _ASSIGN.match(w[0].text)):
                if _ASSIGN.match(w[0].text):
                    k, v = w[0].text.split("=", 1)
                    env[k] = v
                elif w[0].text in ("-u", "--unset", "-C", "--chdir") and len(w) > 1:
                    w = w[1:]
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


# ---------------------------------------------------------------- 這道指令會寫到哪裡

def perl_inplace_files(args: list[str]) -> list[str]:
    """perl -pi -e '…' 檔…(-i 可以黏備份副檔名,可以跟別的旗標黏在一起)。"""
    inplace = False
    code_given = False
    pos = []
    k = 0
    while k < len(args):
        a = args[k]
        if a == "--":
            pos.extend(args[k + 1:])
            break
        if a.startswith("-") and a != "-" and not a.startswith("--"):
            body = a[1:]
            for j, ch in enumerate(body):
                if ch == "i":
                    inplace = True
                    break  # 後面的字是備份副檔名
                if ch in "eE":
                    code_given = True
                    if j == len(body) - 1:
                        k += 1  # 程式碼在下一個字
                    break
                if ch in "IMmCx0F":
                    break  # 後面黏的是這個旗標的值
            k += 1
            continue
        pos.append(a)
        k += 1
    if not inplace:
        return []
    return pos if code_given else pos[1:]


def _dest(args: list[str], value_opts: tuple[str, ...]) -> list[str]:
    """cp / install / ln 這類「前面是來源、最後一個是目的地」的指令:只有目的地會被寫。"""
    for k, a in enumerate(args):
        if a in ("-t", "--target-directory") and k + 1 < len(args):
            return [args[k + 1]]
        if a.startswith("--target-directory="):
            return [a.split("=", 1)[1]]
    pos = positionals(args, value_opts)
    return pos[-1:] if len(pos) > 1 else []


_REMOVERS = ("rm", "rmdir", "unlink", "shred", "mv")          # 給的是目錄時,底下的東西也跟著沒了
_ALL_POS = {"touch": ("-d", "-t", "-r", "--date", "--reference"), "truncate": ("-s", "-r", "--size", "--reference"),
            "chmod": ("--reference",), "chown": ("--reference", "--from"), "rm": (), "rmdir": (), "unlink": (), "shred": ("-n", "-s"),
            "mv": ("-S", "--suffix")}
_DEST_ONLY = {"cp": ("-S", "--suffix"), "install": ("-m", "-o", "-g", "-S", "--mode", "--owner", "--group"),
              "ln": ("-S", "--suffix")}


def _before_exec(args: list[str]) -> list[str]:
    """find 的參數裡,-exec 後面那一段是另一道指令,不是 find 自己的選項。"""
    out = []
    k = 0
    while k < len(args):
        if args[k] in ("-exec", "-execdir", "-ok", "-okdir"):
            while k < len(args) and args[k] not in (";", "+"):
                k += 1
        else:
            out.append(args[k])
        k += 1
    return out


def git_dir(c: Cmd, cur: str) -> str:
    """git -C <目錄> 指到哪裡(沒有 -C 就是目前的目錄)。"""
    args = c.args()
    k = 0
    d = cur
    while k < len(args):
        a = args[k]
        if a == "-C" and k + 1 < len(args):
            d = resolve(args[k + 1], d)
            k += 2
            continue
        if a in GIT_VALUE_OPTS:
            k += 2
            continue
        if a.startswith("-"):
            k += 1
            continue
        break
    return d


def git_touched(sub: str | None, gargs: list[str], gdir: str) -> list[str]:
    """git 會直接改寫工作區哪些檔(只算指得出路徑的:checkout / restore 帶路徑、rm、mv)。"""
    if sub == "checkout":
        if "--" in gargs:
            return gargs[gargs.index("--") + 1:]
        # 沒有 -- 時分不出是分支還是檔案:磁碟上真的有這個路徑才當成檔案
        return [a for a in positionals(gargs, ("-b", "-B", "--orphan", "--conflict")) if os.path.exists(resolve(a, gdir))]
    if sub == "restore":
        staged = any(a in ("--staged", "-S") for a in gargs)
        worktree = any(a in ("--worktree", "-W") for a in gargs)
        if staged and not worktree:
            return []  # 只動暫存區,工作區的檔沒變
        return positionals(gargs, ("-s", "--source", "--conflict", "--pathspec-from-file"))
    if sub in ("rm", "mv"):
        return [] if "--cached" in gargs else positionals(gargs)
    return []


TREE, REMOVE = 1, 2  # 路徑底下的東西也算:1 = 底下的檔被改寫(git checkout .),2 = 整個被刪掉或搬走(rm -rf、mv)


def _into(dest: str, srcs: list[str], cur: str) -> list[tuple[str, int]]:
    """cp / mv / install / ln 的目的地是目錄時,被動到的是「目錄裡跟來源同名的那個東西」,不是目錄本身。

    目的地不是目錄(或看不出來)回 [],由呼叫的地方照原本的算法。來源可能是整個目錄(cp -r),
    所以放進去的名字一律當成「底下全部被換掉」(REMOVE):`cp -r /tmp/x/.claude .` 要算動到 .claude 底下的檔。
    """
    d = resolve(dest, cur)
    if "$" in dest or not (dest.endswith("/") or dest in (".", "..") or os.path.isdir(d)):
        return []
    names = [os.path.basename(a.rstrip("/")) for a in srcs]
    return [(os.path.normpath(os.path.join(d, n)), REMOVE) for n in names if n and "$" not in n]


def touched_paths(c: Cmd, cur: str) -> list[tuple[str, int]]:
    """這道指令會寫、刪、搬的路徑:[(絕對路徑, 0 / TREE / REMOVE)]。

    給所有「不能改某些檔」的規則共用:重導向、tee、sed -i、perl -i、cp / mv / rm / install / ln / truncate / dd / touch、
    find -delete、git checkout / restore / rm / mv 帶路徑。看不出目標的(git apply、patch)見 unknown_writer。
    """
    out: list[tuple[str, int]] = [(resolve(p, cur), 0) for p in write_targets(c)]
    name, args = c.name, c.args()
    if name == "mv" and len(positionals(args, _ALL_POS["mv"])) > 1:
        pos = positionals(args, _ALL_POS["mv"])
        out += [(resolve(p, cur), REMOVE) for p in pos[:-1]]                      # 來源被搬走
        out += _into(pos[-1], pos[:-1], cur) or [(resolve(pos[-1], cur), REMOVE)]  # 目的地:目錄就只算放進去的名字
    elif name in _ALL_POS:
        out += [(resolve(p, cur), REMOVE if name in _REMOVERS else 0) for p in positionals(args, _ALL_POS[name])]
    elif name in _DEST_ONLY:
        if name == "install" and any(a in ("-d", "--directory") for a in args):
            out += [(resolve(p, cur), 0) for p in positionals(args, _DEST_ONLY[name])]
        elif name == "ln" and len(positionals(args, _DEST_ONLY[name])) == 1:
            out.append((resolve(os.path.basename(positionals(args, _DEST_ONLY[name])[0].rstrip("/")), cur), 0))
        else:
            for d in _dest(args, _DEST_ONLY[name]):
                pos = positionals(args, _DEST_ONLY[name] + ("-t", "--target-directory"))
                srcs = [a for a in pos if a != d] if any(a in ("-t", "--target-directory") or a.startswith("--target-directory=") for a in args) else pos[:-1]
                out += _into(d, srcs, cur) or [(resolve(d, cur), 0)]
    elif name == "dd":
        out += [(resolve(a[3:], cur), 0) for a in args if a.startswith("of=") and not a.startswith("of=/dev/")]
    elif name == "perl":
        out += [(resolve(p, cur), 0) for p in perl_inplace_files(args)]
    elif name == "find" and "-delete" in _before_exec(args):
        starts = []
        for a in args:
            if a.startswith("-") or a in ("(", "!"):
                break
            starts.append(a)
        out += [(resolve(p, cur), REMOVE) for p in (starts or ["."])]
    elif name == "git":
        sub, gargs = git_sub(c)
        gdir = git_dir(c, cur)
        out += [(resolve(p, gdir), REMOVE if sub in ("rm", "mv") else TREE) for p in git_touched(sub, gargs, gdir)]
    return out


def unknown_writer(c: Cmd, cur: str) -> tuple[str, str] | None:
    """會改檔、但從指令看不出改哪些檔的:回 (指令的叫法, 它在哪個目錄做);不是這類回 None。"""
    name, args = c.name, c.args()
    if name == "patch":
        return None if "--dry-run" in args else ("patch", cur)
    if name == "git":
        sub, gargs = git_sub(c)
        if sub == "apply" and not any(a in ("--check", "--stat", "--numstat", "--summary") for a in gargs):
            return "git apply", git_dir(c, cur)
        if sub == "stash" and positionals(gargs)[:1] in (["pop"], ["apply"]):
            return "git stash " + positionals(gargs)[0], git_dir(c, cur)
    return None
