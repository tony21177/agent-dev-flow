"""規格、驗收表、審查報告、出題清單的讀法。

原則:**認不得就不過,不是忽略**。前兩版逐一補「認得的寫法」,每次公開前測試都再找到新的漏網寫法;
這裡改成規定形狀:需求只看「這版做」那一節,那一節最上層每一項都要有編號;內容有沒有變看指紋,不比對某一行。
這個模組只做讀取與判斷,不印東西、不碰 git。
"""
from __future__ import annotations

import hashlib
import re

FP_LEN = 10
FP_MARK = re.compile(r"〔指紋\s*(?:([0-9a-f]{%d})\s*(?:→|->)\s*)?([0-9a-f]{%d})\s*〕" % (FP_LEN, FP_LEN))
TIERS = ("輕", "一般", "重")
TAGS = ("[實跑]", "[截圖]", "[單元]", "[讀碼]")
VERDICTS = {"過": "過", "通過": "過", "过": "過", "通过": "過",
            "不過": "不過", "不通過": "不過", "未通過": "不過", "未過": "不過", "不过": "不過", "不通过": "不過",
            "無法驗": "無法驗", "無法驗證": "無法驗", "无法验": "無法驗", "无法验证": "無法驗"}
IMAGE = re.compile(r"[\w./@+\-一-鿿]+\.(?:png|jpe?g|webp|gif)", re.I)
RESULT_REF = re.compile(r"\.adf/results/[\w.@%+=:,-]+\.json")
HEX = re.compile(r"[0-9a-f]{7,40}")

_PENDING_WORD = r"(?<![等期])待[確确][認认]|未[確确][認认]|(?<![A-Za-z])TB[CD](?![A-Za-z])"
_PENDING_BRACKET = r"[【\[((〔]待[^】\]))〕]{1,12}[確确][認认][】\]))〕]"
PENDING = re.compile(_PENDING_BRACKET + "|" + _PENDING_WORD)
# 指紋要去掉的標記:連同包著它的括號
PENDING_STRIP = re.compile(r"[【\[((〔]?\**(?:待[^】\]))〕\s]{0,12}?[確确][認认]|未[確确][認认]|TB[CD])\**[】\]))〕]?")


# ---------------------------------------------------------------- 共用

def blank_code(text: str) -> str:
    """把 ``` 區塊與 HTML 註解換成空行(行號不變):裡面的東西是範例,不算數。"""
    keep = lambda m: "\n" * m.group(0).count("\n")  # noqa: E731
    return re.sub(r"<!--.*?-->", keep, re.sub(r"(?ms)^[ \t]*```.*?^[ \t]*```[^\n]*$", keep, text), flags=re.S)


def sections(text: str) -> list[tuple[str, int, list[str]]]:
    """[(標題, 標題的行號(從 1 起), 內文各行)];第一個「## 」之前的算標題是空字串的一節。"""
    out: list[tuple[str, int, list[str]]] = [("", 0, [])]
    fence = False
    for n, line in enumerate(text.split("\n"), 1):
        if re.match(r"^[ \t]*```", line):
            fence = not fence
        m = None if fence else re.match(r"^##\s+(.+?)\s*$", line)
        if m:
            out.append((m.group(1), n, []))
        else:
            out[-1][2].append(line)
    return out


def section(text: str, title: str) -> tuple[int, str] | None:
    """標題以 title 開頭的那一節 → (第一行內文的行號, 內文);沒有回 None。"""
    for name, n, lines in sections(text):
        if name and name.startswith(title):
            return n + 1, "\n".join(lines)
    return None


def header(text: str, name: str) -> str:
    """報告開頭(前 25 行)「名稱:值」那一行的值;粗體、清單符號、半形冒號都認。"""
    for l in text.splitlines()[:25]:
        m = re.match(r"^[-*\s>]*\**" + re.escape(name) + r"\**\s*[::]\s*(.+?)\s*$", l)
        if m:
            return m.group(1).strip("*` ")
    return ""


def commit_of(value: str) -> str:
    """「commit:」那一行的編號;範圍 a..b 取 b;後面跟著說明文字也沒關係。"""
    ids = HEX.findall(value)
    return ids[-1] if ".." in value and ids else (ids[0] if ids else (value.split() or [""])[0])


def strip_marks(s: str) -> str:
    return re.sub(r"[*_`]", "", s)


# ---------------------------------------------------------------- 規格

def spec_head(text: str) -> str:
    return "\n".join(sections(blank_code(text))[0][2])


def spec_tier(text: str) -> str:
    for line in spec_head(text).splitlines():
        s = re.sub(r"[\s*_`「」]", "", line)
        m = re.match(r"^[-+]?級別[::](輕|一般|重)級?(?![一-鿿A-Za-z0-9])", s)
        if m:
            return m.group(1)
    return ""


def tier_answers(text: str) -> list[tuple[str, str]]:
    """規格開頭的是非題:[(題目, 會 / 不會)]。答案後面可以接括號說明。"""
    out = []
    for line in spec_head(text).splitlines():
        m = re.match(r"^\s*[-*+]?\s*(.+?[??])\s*\**\s*(不會|會)\**\s*(?:$|[((,,。.;;::])", line)
        if m:
            out.append((strip_marks(m.group(1)).strip(), m.group(2)))
    return out


def fingerprint(text: str) -> str:
    """級別 +「這版做」+「邊界決定」整段,去掉空白與待確認標記後的短雜湊。"""
    parts = [spec_tier(text)]
    for title in ("這版做", "邊界決定"):
        sec = section(text, title)
        parts.append(sec[1] if sec else "")
    return hashlib.sha256(_norm("\x1f".join(parts)).encode("utf-8")).hexdigest()[:FP_LEN]


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", PENDING_STRIP.sub("", s))


def fp_lines(text: str) -> list[str]:
    """拿來比對差異用:算進指紋的每一行(正規化後不是空的才留),前面標是哪一節。"""
    out = ["級別:" + spec_tier(text)]
    for title in ("這版做", "邊界決定"):
        sec = section(text, title)
        for l in (sec[1] if sec else "").split("\n"):
            if _norm(l):
                out.append(PENDING_STRIP.sub("", l).rstrip())
    return out


def fp_parts(text: str) -> dict:
    """算進指紋的內容,分三處:{"tier": 級別, "do": 「這版做」的行, "edge": 「邊界決定」的行}。"""
    out: dict = {"tier": spec_tier(text), "do": [], "edge": []}
    for key, title in (("do", "這版做"), ("edge", "邊界決定")):
        sec = section(text, title)
        out[key] = [PENDING_STRIP.sub("", l).rstrip() for l in (sec[1] if sec else "").split("\n") if _norm(l)]
    return out


PART_NAMES = (("tier", "級別"), ("do", "這版做"), ("edge", "邊界決定"))


def parts_changes(old: dict, new: dict) -> list[dict]:
    """兩份 fp_parts 差在哪:[{"part": "do", "name": "這版做", "old": [...], "new": [...]}],一塊連續的改動一筆。"""
    import difflib
    out = []
    for key, name in PART_NAMES:
        a = [old.get("tier") or ""] if key == "tier" else list(old.get(key) or [])
        b = [new.get("tier") or ""] if key == "tier" else list(new.get(key) or [])
        na, nb = [_norm(x) for x in a], [_norm(x) for x in b]
        for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, na, nb, autojunk=False).get_opcodes():
            if tag != "equal":
                out.append({"part": key, "name": name, "old": [x.strip() for x in a[i1:i2]], "new": [x.strip() for x in b[j1:j2]]})
    return out


def changes_count(ch: list[dict]) -> int:
    return sum(max(len(c["old"]), len(c["new"])) for c in ch)


def changes_text(ch: list[dict], limit: int = 12) -> list[str]:
    out = []
    for key, name in PART_NAMES:
        mine = [c for c in ch if c["part"] == key]
        if mine:
            out.append(f"「{name}」:")
            for c in mine:
                out += [f"  原本:{x[:200]}" for x in c["old"]] + [f"  現在:{x[:200]}" for x in c["new"]]
    return out[:limit] + ([f"  …(還有 {len(out) - limit} 行)"] if len(out) > limit else [])


def diff_lines(old: str, new: str, limit: int = 8) -> list[str]:
    import difflib
    a, b = fp_lines(old), fp_lines(new)
    na, nb = [_norm(x) for x in a], [_norm(x) for x in b]
    out = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, na, nb, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        out += [f"原本:{x.strip()[:160]}" for x in a[i1:i2]] + [f"現在:{x.strip()[:160]}" for x in b[j1:j2]]
    return out[:limit] + ([f"…(還有 {len(out) - limit} 行)"] if len(out) > limit else [])


def _fp_lines_in_confirmed(text: str) -> list[tuple[str, "re.Match"]]:
    sec = section(text, "已確認")
    return [(l, m) for l in (sec[1] if sec else "").split("\n") for m in [FP_MARK.search(l)] if m]


def confirm_lines(text: str) -> list[dict]:
    """「已確認」節裡帶指紋的確認行,照順序:{line, fp}。舊格式「不改行為 … 〔指紋 舊→新〕」那種行不算確認。"""
    return [{"line": l.strip(), "fp": m.group(2)} for l, m in _fp_lines_in_confirmed(text) if not m.group(1)]


def legacy_lines(text: str) -> list[str]:
    """舊格式的「不改行為」行(已經不算確認)。"""
    return [l.strip() for l, m in _fp_lines_in_confirmed(text) if m.group(1)]


def confirm_chain(text: str) -> tuple[list[dict], str]:
    """最後一條確認行(放在串列裡);沒有就回空串列與原因。"""
    lines = confirm_lines(text)
    if not lines:
        return [], "沒有帶指紋的確認行"
    return [lines[-1]], ""


def exception_ok(text: str, ident: str, approvers: list[str]) -> bool:
    """「已確認」有一行「例外:<編號> …,<能拍板的人> <日期>「原話」」。"""
    sec = section(text, "已確認")
    for l in (sec[1] if sec else "").split("\n"):
        if "例外" not in l or not re.search(r"(?<![A-Za-z0-9])" + re.escape(ident) + r"(?![A-Za-z0-9])", l):
            continue
        if any(p in l for p in approvers) and re.search(r"\d{4}[-/.年]\d{1,2}[-/.月]\d{1,2}", l) and re.search(r"「[^」]{2,}」", l):
            return True
    return False


ID_AFTER = r"(?![A-Za-z0-9#\-]|\.[0-9])"


def top_items(body: str, first_line: int, letter: str) -> tuple[list[dict], list[tuple[int, str]]]:
    """一節裡最上層的清單項目 → ([{id, line, rest, text}], [(行號, 那一行)] 不是清單項目的最上層文字)。

    id 認不得的項目 id 是 None。縮排的行屬於上一個項目。
    """
    items: list[dict] = []
    strays: list[tuple[int, str]] = []
    ident = re.compile(r"^(" + letter + r"[0-9]+[a-z]?)" + ID_AFTER)
    for k, line in enumerate(blank_code(body).split("\n")):
        n = first_line + k
        if not line.strip():
            continue
        m = re.match(r"^ ?(?:[-*+]|[0-9]+[.)、])\s+(.*)$", line)
        if m:
            head = re.sub(r"^\[[ xX]\]\s*", "", m.group(1))
            bare = re.sub(r"^[*_`]+", "", head)
            im = ident.match(bare)
            rest = re.sub(r"^[*_`\s::、,,]+", "", bare[im.end():]) if im else ""
            items.append({"id": im.group(1) if im else None, "line": n, "rest": rest, "text": line.strip()})
        elif re.match(r"^(\s{2,}|\t)", line) and items:
            continue  # 上一個項目的子項目或接續行
        else:
            strays.append((n, line.strip()))
    return items, strays


def requirements(text: str) -> dict:
    """「這版做」→ {ids: [要驗收的編號], deleted: [...], problems: [(問題, 怎麼做)], found: 有沒有這一節}。"""
    sec = section(text, "這版做")
    out = {"ids": [], "deleted": [], "problems": [], "found": bool(sec)}
    if not sec:
        return out
    items, strays = top_items(sec[1], sec[0], "R")
    how = "「這版做」每條需求寫成「- **R9** 內容」:行首一個「-」、編號是大寫 R 加半形數字(可帶一個小寫字母)、一條一項;補充說明縮排寫在那一條底下"
    for n, line in strays:
        out["problems"].append((f"規格第 {n} 行:「這版做」最上層只能是需求項目,這一行不是清單項目:「{line[:40]}」", how + ";不是需求的說明放到別的章節"))
    seen: dict[str, list[int]] = {}
    for it in items:
        if it["id"] is None:
            out["problems"].append((f"規格第 {it['line']} 行:認不得這一項的編號:「{it['text'][:40]}」", how))
            continue
        seen.setdefault(it["id"], []).append(it["line"])
        if len(seen[it["id"]]) > 1:
            continue
        (out["deleted"] if re.match(r"^[((]\s*刪除", it["rest"]) else out["ids"]).append(it["id"])
    for i, where in seen.items():
        if len(where) > 1:
            out["problems"].append((f"{i} 在「這版做」出現 {len(where)} 次(第 {'、'.join(map(str, where))} 行)", "一個編號只能有一條;新的需求接著往下編"))
    return out


def must_tests(text: str) -> dict:
    """出題清單 → {ids, problems};只讀標題含「一定要測」的那一節,沒有這一節就讀整份(標題行不算)。"""
    body, first = None, 1
    for name, n, lines in sections(text):
        if "一定要測" in name:
            body, first = "\n".join(lines), n + 1
            break
    whole = body is None
    if whole:
        body = "\n".join("" if re.match(r"^#", l) else l for l in text.split("\n"))
    items, _ = top_items(body, first, "T")
    out = {"ids": [], "problems": []}
    how = "每個一定要測的情況寫成「- **T1** 標題」,細節縮排寫在底下" + (";不是出題的內容,把出題放到「## 一、一定要測」那一節,其他的放別節" if whole else "")
    seen: dict[str, int] = {}
    for it in items:
        if it["id"] is None:
            out["problems"].append((f"出題清單第 {it['line']} 行:認不得這一項的編號:「{it['text'][:40]}」", how))
            continue
        seen[it["id"]] = seen.get(it["id"], 0) + 1
        if seen[it["id"]] == 1:
            out["ids"].append(it["id"])
    for i, c in seen.items():
        if c > 1:
            out["problems"].append((f"{i} 在「一定要測」出現 {c} 次", "一個編號只用一次"))
    return out


def pending_lines(text: str) -> list[tuple[int, str]]:
    """還標著待確認的行 → [(行號, 那一行)]。程式碼、註解、引號裡的字、「已確認」節不看。"""
    out = []
    skip_from = skip_to = -1
    for name, n, lines in sections(text):
        if name.startswith("已確認"):
            skip_from, skip_to = n, n + len(lines)
    for n, line in enumerate(blank_code(text).split("\n"), 1):
        if skip_from <= n <= skip_to:
            continue
        s = re.sub(r"`[^`\n]*`|「[^」\n]*」|『[^』\n]*』|“[^”\n]*”|\"[^\"\n]*\"", "", line)
        s = re.sub(r"[\s*_]", "", s)
        if PENDING.search(s):
            out.append((n, line.strip()))
    return out


# ---------------------------------------------------------------- 表格

def split_row(line: str) -> list[str]:
    """表格的一列切成儲存格;反引號裡的 | 與 \\| 是內容。"""
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    cells, cur, tick = [], "", False
    i = 0
    while i < len(s):
        ch = s[i]
        if ch == "\\" and i + 1 < len(s) and s[i + 1] == "|":
            cur += "|"
            i += 2
            continue
        if ch == "`":
            tick = not tick
        if ch == "|" and not tick:
            cells.append(cur.strip())
            cur = ""
        else:
            cur += ch
        i += 1
    if cur.strip():
        cells.append(cur.strip())
    return cells


def verdict(cell: str) -> str:
    """結果格 → 過 / 不過 / 無法驗 / ?。前後的符號、粗體、句號不管;多了別的字就是 ?。"""
    s = re.sub(r"^[^一-鿿A-Za-z0-9]+|[^一-鿿A-Za-z0-9]+$", "", strip_marks(cell))
    return VERDICTS.get(re.sub(r"\s+", "", s), "?")


def table_rows(text: str) -> tuple[list[dict], list[str]]:
    """有「結果」欄的表格 → ([{id, ids, evidence, result, raw}], [認不得編號的列])。

    第一格去掉粗體、反引號之後要以 R 或 T 的編號開頭,後面帶附註沒關係。有「證據」欄的表格裡認不得的列會回報。
    """
    rows, unknown, cols = [], [], None
    for line in blank_code(text).split("\n"):
        s = line.strip()
        if not s.startswith("|"):
            cols = None
            continue
        cells = split_row(s)
        if cols is None:
            cols = [strip_marks(c) for c in cells] if any(strip_marks(c) == "結果" for c in cells) else []
            continue
        if not cols or all(re.fullmatch(r":?-{2,}:?", c) for c in cells):
            continue
        d = dict(zip(cols, cells))
        first = re.sub(r"\s", "", strip_marks(cells[0])) if cells else ""
        m = re.match(r"([RT][0-9]+[a-z]?)" + ID_AFTER, first)
        if not m:
            if "證據" in cols:
                unknown.append((cells[0] if cells else "")[:30] or "(空的)")
            continue
        ids = re.findall(r"(?<![A-Za-z0-9])[RT][0-9]+[a-z]?" + ID_AFTER, first)
        rows.append({"id": m.group(1), "ids": ids, "evidence": d.get("證據", ""), "result": d.get("結果", ""), "raw": s})
    return rows, unknown


def evidence_tag(evidence: str) -> str:
    """證據欄開頭的強度標記;全形括號也認。"""
    s = strip_marks(evidence).lstrip()
    s = s.replace("【", "[", 1).replace("】", "]", 1) if s.startswith("【") else s
    return next((t for t in TAGS if s.startswith(t)), "")


def fixed_line(text: str, name: str) -> list[str]:
    """「名稱:內容」的行(行首,可帶清單符號與粗體)→ 內容。句子中間提到那幾個字不算。"""
    out = []
    for l in text.split("\n"):
        m = re.match(r"^\s*(?:[-*+]\s*)?\**" + re.escape(name) + r"\**\s*[::]\s*(.+?)\s*$", l)
        if m:
            out.append(strip_marks(m.group(1)))
    return out


def t_verdicts(acc_text: str) -> dict[str, str]:
    """驗收表裡每條 T 的結果:「T1:過 — 證據」的行,或有結果欄的表格的一列。同一條有好幾個取最差。"""
    order = ["過", "?", "無法驗", "不過"]
    got: dict[str, str] = {}

    def put(t: str, v: str) -> None:
        if t not in got or order.index(v) > order.index(got[t]):
            got[t] = v
    pat = re.compile(r"^\s*(?:[-*+]\s*)?(T[0-9]+[a-z]?)" + ID_AFTER + r"\s*[::]\s*(不過|無法驗|過)(?![一-鿿])")
    for line in acc_text.split("\n"):
        m = pat.match(strip_marks(line))
        if m:
            put(m.group(1), m.group(2))
    for r in table_rows(acc_text)[0]:
        if r["id"].startswith("T"):
            put(r["id"], verdict(r["result"]))
    return got


# ---------------------------------------------------------------- 審查報告

def review_info(text: str) -> dict:
    """審查報告的固定欄位。blocked 是 None 表示沒有「擋下:<數字>」那一行。"""
    concl = header(text, "結論")
    m = re.match(r"^\s*([0-9]+)", header(text, "擋下"))
    cats_raw = header(text, "擋下類別")
    cats = [] if re.fullmatch(r"\s*(無|沒有|none|-|—)?\s*", cats_raw, re.I) else \
        [c.strip(" *`。") for c in re.split(r"[;;、,,/]", cats_raw) if c.strip(" *`。")]
    body_items = len(set(re.findall(r"(?m)^\s*(?:[-*+]\s*|#+\s*)?\**擋下\s*([0-9]+)\s*\**\s*[::]", text)))
    lines = text.split("\n")
    top = next((i for i, l in enumerate(lines) if re.match(r"^##\s", l)), 25)  # 固定欄位都在第一個「## 」之前
    idx = [i for i, l in enumerate(lines[:min(top, 25)]) if re.match(r"^[-*\s>]*\**(結論|commit|輪次|擋下|該修|可以更好|擋下類別)\**\s*[::]", l)]
    body = "\n".join(lines[(idx[-1] + 1) if idx else 0:])
    return {"conclusion": concl, "ok": concl.startswith("可以上"), "not_reviewed": "沒審成" in concl,
            "commit": header(text, "commit"), "blocked": int(m.group(1)) if m else None, "has_cats": bool(cats_raw),
            "cats": cats, "body_items": body_items, "body": body, "body_len": len(re.sub(r"\s+", "", body))}
