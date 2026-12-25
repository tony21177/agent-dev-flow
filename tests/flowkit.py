"""gate 測試共用:一個走完流程、gate 會過的小專案;各測試複製一份再把其中一樣弄壞。

規格的確認行與驗收表的指紋都用真的 `adf confirm`、`adf stamp` 產生,不在測試裡自己算。
"""
import json
import os
import re
import shutil
import tempfile

from helpers import _DIRS, adf, sh, write

SECS = ["要解的問題", "這版做", "邊界決定", "這版不做", "資料與安全", "環境差異與提示文字", "驗證", "會踩到的 5 種情況", "計畫"]
S = "docs/specs/feat.md"
A = "docs/acceptance/feat.md"
V = "docs/reviews/feat-r1.md"
C = ".claude/agent-dev-flow.json"
MUST = "docs/specs/feat.must-test.md"

CFG = {"version": 1, "language": "zh-TW", "approvers": ["負責人"], "product_paths": ["src"], "ui_paths": ["src/ui"],
       "heavy_paths": ["src/pay"], "commands": {"test": "python3 -B -m unittest discover -s tests -q"}, "gate": {"required": ["test"]}}

WALK = "走過的路徑:" + "照說明輸入 2、0、負數、很長的數字、空的、重複送出,每一種都看了回應與錯誤訊息,跟說明寫的一致。" * 6


def spec(tier="輕", rs=("R1 輸入 2 回 4", "R2 輸入 0 回 0"), heavy_answer="不會"):
    body = {"這版做": "\n".join(f"- **{r.split()[0]}** {' '.join(r.split()[1:])}" for r in rs),
            "邊界決定": "- 輸入 0 → 回 0 → 依據:負責人說的"}
    return ("# 加倍\n- 日期:2030-01-01\n- 級別:" + tier + "(理由:測試用)\n"
            f"  - 會動到收錢嗎?{heavy_answer}\n  - 會動到個人資料嗎?不會\n  - 同一筆資料會不會好幾個人同時操作?不會\n\n"
            + "".join(f"## {s}\n{body.get(s, '內容')}\n\n" for s in SECS) + "## 已確認\n")


def review_text(n=1, concl="可以上(都走得通)", commit_="", blocked=(), body=WALK):
    """blocked:這一輪每個擋下項的類別。"""
    items = "".join(f"- 擋下 {i}:做不成\n  - 類別:{c}\n" for i, c in enumerate(blocked, 1))
    return (f"# 操作審查 feat\n結論:{concl}\ncommit:{commit_}\n輪次:{n}\n擋下:{len(blocked)}\n該修:0\n"
            f"擋下類別:{';'.join(blocked) or '無'}\n\n## 我走過的任務與路徑\n{body}\n\n## 問題清單\n{items or '擋下:沒有。'}\n"
            "- 可以更好 1:錯誤訊息可以再短一點\n  - 類別:訊息太長\n\n## 沒審到的\n無\n")


class Proj:
    """專案目錄上的小工具。"""

    def __init__(self, d):
        self.p = self.d = d

    def path(self, rel):
        return os.path.join(self.d, rel)

    def rd(self, rel):
        with open(self.path(rel), encoding="utf-8") as f:
            return f.read()

    def wr(self, rel, text):
        write(self.d, rel, text)

    def sub(self, rel, a, b, n=1):
        t = self.rd(rel)
        assert a in t, (rel, a)
        self.wr(rel, t.replace(a, b, n))

    def resub(self, rel, pat, repl, flags=re.M):
        t = self.rd(rel)
        new = re.sub(pat, repl, t, flags=flags)
        assert new != t, (rel, pat)
        self.wr(rel, new)

    def git(self, *a):
        return sh(self.d, "git", *a, check=False).stdout

    def ci(self, msg="改"):
        sh(self.d, "git", "add", "--all")
        sh(self.d, "git", "commit", "-q", "-m", msg, "--allow-empty")
        return self.head()

    def head(self):
        return self.git("rev-parse", "HEAD").strip()

    def adf(self, *a, **kw):
        return adf(self.d, *a, **kw)

    def run(self, *a):
        code, out = self.adf("run", *(a or ("test",)))
        m = re.findall(r"\.adf/results/\S+?\.json", out)
        return m[-1] if m else out

    def gate(self, *a):
        return self.adf("gate", *(a or (S,)))

    def cfg(self, **k):
        c = json.loads(self.rd(C))
        c.update(k)
        self.wr(C, json.dumps(c, ensure_ascii=False))

    def stamp(self, spec_rel=S):
        code, out = self.adf("stamp", spec_rel)
        assert code == 0, out
        return (re.search(r"(?m)^commit:(\w+)$", out).group(1), re.search(r"(?m)^規格指紋:(\w+)$", out).group(1))

    def confirm(self, quote="照做", who="負責人", spec_rel=S):
        code, out = self.adf("confirm", spec_rel, "--who", who, "--quote", quote)
        assert code == 0, out
        return self.ci("確認")

    def acceptance(self, rows=None, extra="", summary=None, result=None, commit_=None, fp=None, assumptions=True, round_="1"):
        c, f = self.stamp()
        result = result or self.result
        rows = rows or [("R1", f"[單元] `adf run test` → {result}(exit 0)", "過"), ("R2", f"[單元] {result} test_f 斷言 f(0) == 0", "過")]
        n = {k: sum(1 for r in rows if r[2] == k) for k in ("過", "不過", "無法驗")}
        concl = summary or f"過 {n['過']}、不過 {n['不過']}、無法驗 {n['無法驗']}(共 {len(rows)} 條)"
        self.wr(A, f"# 需求驗收表:feat\n結論:{concl}\ncommit:{commit_ or c}\n規格指紋:{fp or f}\n輪次:{round_}\n\n| R | 需求 | 證據 | 結果 |\n|---|---|---|---|\n"
                   + "".join(f"| {r} | 需求 | {e} | {v} |\n" for r, e, v in rows) + extra
                   + ("\n## 這版仰賴但沒驗的假設\n無\n" if assumptions else ""))

    def review(self, n=1, concl="可以上(都走得通)", commit_=None, blocked=(), body=WALK):
        self.wr(V.replace("r1", f"r{n}"), review_text(n, concl, commit_ or self.head(), blocked, body))

    def reaccept(self, review=True, result=None):
        """把驗收表(與審查報告)改成對著現在這一版:重跑測試、換 commit、換指紋、換結果檔。內容照舊。"""
        if self.git("status", "--porcelain").strip():
            self.ci("改")
        res = result or self.run()
        c, f = self.stamp()
        t = self.rd(A)
        t = re.sub(r"(?m)^commit:.*$", "commit:" + c, t)
        t = re.sub(r"(?m)^規格指紋:.*$", "規格指紋:" + f, t)
        self.wr(A, re.sub(r"\.adf/results/[\w-]+\.json", res, t))
        self.result = res
        if review:
            d = os.path.dirname(self.path(V))
            for name in (os.listdir(d) if os.path.isdir(d) else []):
                rel = os.path.join(os.path.dirname(V), name)
                self.wr(rel, re.sub(r"(?m)^commit:.*$", "commit:" + c, self.rd(rel)))
        return self.ci("驗收表")


_TEMPLATES: dict[str, tuple[str, str]] = {}


def _build(tier, cfg=None):
    d = os.path.realpath(tempfile.mkdtemp(prefix="adf g "))
    _DIRS.append(d)
    sh(d, "git", "init", "-q", ".")
    sh(d, "git", "config", "user.email", "t@example.invalid")
    sh(d, "git", "config", "user.name", "t")
    p = Proj(d)
    p.wr(C, json.dumps(cfg or CFG, ensure_ascii=False))
    p.wr(".gitignore", ".adf/\n__pycache__/\n")
    p.wr("src/a.py", "def f(x):\n    return x\n")
    p.wr("src/b.py", "NAME = '加倍'\n")
    p.wr("src/c.py", "LIMIT = 100\n")
    p.wr("src/pay/charge.py", "def fee(n):\n    return n - 100\n")
    p.wr("README.md", "# 加倍\n輸入一個數字,回兩倍。\n")
    p.wr("tests/test_a.py", "import sys, unittest\nsys.path.insert(0, 'src')\nimport a\n\nclass T(unittest.TestCase):\n"
                            "    def test_f(self):\n        self.assertEqual(a.f(2), 4)\n        self.assertEqual(a.f(0), 0)\n")
    p.ci("base")
    p.wr(S, spec(tier))
    p.ci("規格草稿")
    p.confirm()
    p.wr("src/a.py", "def f(x):\n    return x * 2\n")
    p.impl = p.ci("實作")
    p.result = p.run()
    if tier in ("一般", "重"):
        p.review(1)
    extra = ""
    if tier == "重":
        p.review(2, body=WALK + "第二輪另外走了斷線重送。")
        p.wr(MUST, "# feat:一定要測的情況\n規格指紋:" + p.stamp()[1] + "\n\n## 一、一定要測\n- **T1** 2 → 4\n  - 對到:R1\n- **T2** 0 → 0\n\n## 二、規格沒講清楚的地方\n- Q1(對到 R1):負數怎麼算?\n")
        p.ci("審查與出題")
        mut = p.run("--cmd", "python3 -c \"print('改壞後 test_f 失敗,符合預期')\"", "--name", "mutate")
        extra = f"\n## 出題對照(重級)\n- T1:過 — test_f\n- T2:過 — test_f\n\n## 改壞(重級)\n改壞:把 x * 2 改成 x → test_f 失敗;結果檔:{mut}\n"
    p.acceptance(extra=extra)
    p.ci("驗收")
    return p


def flow(tier="一般"):
    """回一份 gate 會過的專案(複製範本,所以每次都是新的)。"""
    if tier not in _TEMPLATES:
        t = _build(tier)
        _TEMPLATES[tier] = (t.d, t.result)
    src, result = _TEMPLATES[tier]
    d = os.path.realpath(tempfile.mkdtemp(prefix="adf g "))
    _DIRS.append(d)
    shutil.rmtree(d)
    shutil.copytree(src, d, symlinks=True)
    p = Proj(d)
    p.result = result
    return p


def Flow(tier="輕", cfg=None):
    """不走範本、用指定設定檔從頭建一份(給要換設定的測試用);有 .p、.impl、.result。"""
    return _build(tier, cfg)
