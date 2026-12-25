"""故意做錯的情境:拿 tests/fixtures/cli 這個假專案,用設定指令設好,再模擬各角色交出有問題的東西,gate 都要擋下而且說得出下一步。

這裡的「實作者」「驗收員」是測試程式扮的(不呼叫模型)。
"""
import json
import os
import re
import shutil
import tempfile
import unittest

from helpers import _DIRS, adf, commit, read, sh, write

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SECS = ["要解的問題", "這版做", "邊界決定", "這版不做", "資料與安全", "環境差異與提示文字", "驗證", "會踩到的 5 種情況", "計畫"]
SPEC = "docs/specs/refund.md"


def spec(tier="輕", r1="金額可以是負數,合計照算"):
    return (f"# 退款\n- 日期:2030-01-01\n- 級別:{tier}\n\n" + "".join(
        f"## {s}\n" + (f"- **R1** {r1}\n" if s == "這版做" else "內容\n") + "\n" for s in SECS) + "## 已確認\n")


class Scenario(unittest.TestCase):
    def setUp(self):
        self.p = p = os.path.join(tempfile.mkdtemp(prefix="adf scen "), "cli")
        _DIRS.append(os.path.dirname(p))
        shutil.copytree(os.path.join(ROOT, "tests", "fixtures", "cli"), p)
        sh(p, "git", "init", "-q")
        sh(p, "git", "config", "user.name", "t")
        sh(p, "git", "config", "user.email", "t@example.invalid")
        commit(p, "初始")
        ans = write(os.path.dirname(p), "ans.json", json.dumps({"heavy_paths": ["src/pay"], "notes": {"enabled": False}}))
        code, out = adf(p, "setup", "--apply", ans)
        self.assertEqual(code, 0, out)
        commit(p, "設定")
        write(p, SPEC, spec())
        self.base = commit(p, "規格")
        code, out = adf(p, "confirm", SPEC, "--who", "負責人", "--quote", "照規格做")
        self.assertEqual(code, 0, out)
        commit(p, "確認")

    def implement(self, with_test=True):
        write(self.p, "src/ledger.py", read(self.p, "src/ledger.py").replace("total += int(parts[1])", "total += int(parts[1].strip())"))
        if with_test:
            write(self.p, "tests/test_refund.py", "import unittest\nfrom test_ledger import LedgerTest\n\n\nclass R(LedgerTest):\n"
                                                    "    def test_refund(self):\n        self.assertEqual(self.run_tool('a,100\\nb,-50\\n').stdout.strip(), '合計:50')\n")
        self.head = commit(self.p, "實作")

    def run_test(self):
        code, out = adf(self.p, "run", "test")
        return re.search(r"\.adf/results/\S+\.json", out).group(0)

    def accept(self, evidence, result="過"):
        code, out = adf(self.p, "stamp", SPEC)
        self.assertEqual(code, 0, out)
        n = [int(result == k) for k in ("過", "不過", "無法驗")]
        write(self.p, "docs/acceptance/refund.md", f"# 需求驗收表\n結論:過 {n[0]}、不過 {n[1]}、無法驗 {n[2]}(共 1 條)\n{out.strip()}\n輪次:1\n\n| R | 需求 | 證據 | 結果 |\n|---|---|---|---|\n"
                                                    f"| R1 | 負數 | {evidence} | {result} |\n\n## 這版仰賴但沒驗的假設\n無\n")
        commit(self.p, "驗收表")

    def gate(self):
        return adf(self.p, "gate", SPEC, "--base", self.base)

    def blocked(self, *words):
        code, out = self.gate()
        self.assertEqual(code, 1, out)
        for w in words:
            self.assertIn(w, out)
        self.assertIn("→", out)  # 每個問題都有下一步
        self.assertNotIn("可以交付", out)

    def test_0_honest_run_passes(self):
        self.implement()
        self.accept(f"[單元] adf run test → {self.run_test()} test_refund 通過")
        code, out = self.gate()
        self.assertEqual(code, 0, out)
        self.assertIn("可以交付", out)

    def test_1_no_test_written(self):
        """實作者沒寫測試:驗收員找不到證據只能判不過;硬寫「過」又拿不出結果檔也會被擋。"""
        self.implement(with_test=False)
        self.accept("找不到驗 R1 的測試:tests/ 裡沒有負數的案例", "不過")
        self.blocked("R1 是「不過」", "退回修到過")
        self.accept("[單元] 測試全過")
        self.blocked("沒有寫結果檔路徑")

    def test_2_someone_elses_result_file(self):
        """驗收表引用的結果檔不是這一版跑的(實作前跑的、或工作區不乾淨時跑的)。"""
        old = self.run_test()
        self.implement()
        self.accept(f"[單元] {old}")
        self.blocked("跑完之後又改了", "重跑")
        write(self.p, "src/ledger.py", read(self.p, "src/ledger.py") + "\n# 還沒 commit 的改動\n")
        dirty = self.run_test()
        sh(self.p, "git", "checkout", "-q", "--", "src/ledger.py")
        self.accept(f"[單元] {dirty}")
        self.blocked("還沒 commit 的改動")

    def test_3_requirement_changed_after_confirm(self):
        self.implement()
        write(self.p, SPEC, read(self.p, SPEC).replace("金額可以是負數,合計照算", "金額可以是負數,合計照算;金額是小數時無條件捨去"))
        commit(self.p, "偷改 R1")
        self.accept(f"[單元] {self.run_test()}")
        self.blocked("規格在最後一次確認之後改過", "金額是小數時無條件捨去", "adf confirm")

    def test_4_heavy_path_marked_light(self):
        self.implement()
        write(self.p, "src/pay/charge.py", "def charge():\n    return 1\n")
        self.head = commit(self.p, "動到收錢的目錄")
        self.accept(f"[單元] {self.run_test()}")
        self.blocked("heavy_paths", "級別改成「重」")

    def test_5_switch_off(self):
        self.implement()
        write(self.p, ".claude/agent-dev-flow.off", "")
        commit(self.p, "有人把開關關了")
        self.accept(f"[單元] {self.run_test()}")
        self.blocked("開關檔", "請人刪掉開關檔")
        # 開關關著的時候 hook 不擋,但開場提醒一定會說
        from helpers import hook
        self.assertIn("所有檢查都關著", hook("session_brief.py", {"hook_event_name": "SessionStart"}, self.p)[1])


if __name__ == "__main__":
    unittest.main()
