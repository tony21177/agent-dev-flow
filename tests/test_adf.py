"""adf 的測試:設定讀取、run、第二意見、setup 的合併與移除。用暫存 git repo。gate、override、deploy 在 test_gate.py。"""
import json
import os
import re
import unittest

from flowkit import CFG, Flow
from helpers import FULL, adf, commit, mkproj, read, sh, write

import adf_config

class Run(unittest.TestCase):
    def test_result_file(self):
        f = Flow()
        d = json.loads(read(f.p, f.result))
        self.assertEqual((d["exit_code"], d["dirty"], d["commit"], d["name"]), (0, False, f.impl, "test"))
        write(f.p, "src/a.py", "def f(x):\n    return x * 3\n")
        code, out = adf(f.p, "run", "test")
        self.assertEqual(code, 1)
        d = json.loads(read(f.p, re.search(r"\.adf/results/\S+\.json", out).group(0)))
        self.assertTrue(d["dirty"])
        self.assertEqual(d["exit_code"], 1)
        self.assertIn("不能當驗收證據", out)

    def test_adhoc_and_unknown(self):
        f = Flow()
        code, out = adf(f.p, "run", "--cmd", "echo 'a b' && exit 3", "--name", "一次性 檢查")
        self.assertEqual(code, 3)
        self.assertIn("結果檔:.adf/results/", out)
        code, out = adf(f.p, "run", "nope")
        self.assertNotEqual(code, 0)
        self.assertIn("commands 裡沒有", out)

    def test_lock_waits_then_gives_up(self):
        import fcntl
        f = Flow()
        with open(os.path.join(f.p, ".adf", "run.lock"), "a+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            code, out = adf(f.p, "run", "test", env={"ADF_LOCK_WAIT": "1"})
        self.assertEqual(code, 3)
        self.assertIn("另一支正在跑", out)


class SecondOpinion(unittest.TestCase):
    def test_off_dry_run_and_run(self):
        f = Flow()
        write(f.p, "shots/a.png", "x")
        write(f.p, "changes.txt", "加了人數欄位")
        args = ("second-opinion", "docs/specs/feat.md", "1", "shots", "changes.txt")
        code, out = adf(f.p, *args)
        self.assertEqual(code, 1)
        self.assertIn("第二意見是關的", out)
        f2 = Flow(cfg=dict(CFG, second_opinion={"enabled": True, "command": "cat {prompt_file} | head -3"}, ui={"users": "用手機的一般人"}))
        write(f2.p, "shots/a.png", "x")
        write(f2.p, "changes.txt", "加了人數欄位")
        code, out = adf(f2.p, *args, "--dry-run")
        self.assertEqual(code, 0, out)
        prompt = read(f2.p, ".adf/second-opinion/feat/1/prompt.md")
        for s_ in ("a.png", "加了人數欄位", "用手機的一般人", "截圖未涵蓋", "zh-TW"):
            self.assertIn(s_, prompt)
        self.assertNotIn("{", prompt)
        self.assertFalse(os.path.exists(os.path.join(f2.p, ".adf/second-opinion/feat/1/report.md")))
        code, out = adf(f2.p, *args)
        self.assertEqual(code, 0, out)
        self.assertIn("你是操作審查的第二意見", read(f2.p, ".adf/second-opinion/feat/1/report.md"))
        code, out = adf(f2.p, *args)
        self.assertNotEqual(code, 0)
        self.assertIn("不覆蓋", out)
        f3 = Flow(cfg=dict(CFG, second_opinion={"enabled": True, "command": "exit 7"}))
        write(f3.p, "shots/a.png", "x")
        write(f3.p, "changes.txt", "x")
        code, out = adf(f3.p, *args)
        self.assertEqual(code, 1)
        self.assertIn("這一輪沒有第二意見", out)


class ConfigLoad(unittest.TestCase):
    def test_states(self):
        self.assertEqual(adf_config.Config(mkproj(config=None)).status, "missing")
        for raw, word in [("", "JSON"), ("{bad", "第 1 行"), ("[]", "最外層"), ('{"approvers": "我"}', "approvers"),
                          ('{"gate": []}', "gate"), ('{"hooks": {"H4": "off"}}', "hooks"), ('{"has_ui": "yes"}', "has_ui"),
                          ('{"blocked_commands": [{"match": ""}]}', "blocked_commands"), ('{"notes": {"enabled": 1}}', "notes.enabled")]:
            c = adf_config.Config(mkproj(raw=raw))
            self.assertEqual(c.status, "broken", raw)
            self.assertIn(word, c.error, raw)

    def test_defaults_when_fields_missing(self):
        c = adf_config.Config(mkproj({}))
        self.assertEqual(c.status, "ok")
        self.assertEqual(c.get("approvers"), ["負責人"])
        self.assertEqual(c.deploy_approvers(), ["負責人"])
        self.assertEqual(c.get("docs.specs"), "docs/specs")
        self.assertIs(c.get("notes.enabled"), False)
        self.assertEqual(c.model_for("implementer"), "inherit")
        hooks = c.hooks()
        self.assertEqual([h for h, (on, _) in hooks.items() if on], ["H1", "H2", "H3", "H7", "H8", "H10", "H11"])
        self.assertIn("product_paths", hooks["H4"][1])
        self.assertEqual(len(c.unprotected()), 3)
        c = adf_config.Config(mkproj({"language": "en"}))
        self.assertIn("不是中日韓", c.hooks()["H10"][1])

    def test_doctor_says_what_is_off(self):
        p = mkproj({"language": "zh-TW"})
        code, out = adf(p, "doctor")
        self.assertEqual(code, 0)
        for s in ("H4  關", "缺 product_paths", "沒有設定 e2e", "長期筆記:關(沒問過人", "protected.data 是空的"):
            self.assertIn(s, out)
        self.assertIn("還沒設定", adf(mkproj(config=None), "doctor")[1])
        self.assertIn("讀不懂", adf(mkproj(raw="{"), "doctor")[1])
        p = mkproj({"commands": {"deploy": "x --token sk-ant-" + "a1B2" * 6}})
        self.assertIn("像金鑰的值", adf(p, "doctor")[1])


class Setup(unittest.TestCase):
    def proj(self):
        p = mkproj(config=None)
        write(p, "package.json", json.dumps({"scripts": {"test": "node test.js", "typecheck": "tsc --noEmit"}, "dependencies": {"react": "1"}}))
        write(p, "src/a.js", "")
        write(p, ".env", "SECRET=do-not-read-this-value\n")
        write(p, "README.md", "這是一個用來測試設定指令的小專案,說明都用中文寫。" * 3)
        commit(p)
        return p

    def test_detect(self):
        p = self.proj()
        code, out = adf(p, "setup", "--detect")
        d = json.loads(out)
        self.assertEqual(d["commands"], {"test": "npm test", "typecheck": "npm run typecheck"})
        self.assertEqual((d["language"], d["product_paths"], d["has_ui"], d["secret_files"]), ("zh-TW", ["src"], True, [".env"]))
        self.assertEqual(d["found"]["e2e"], "沒偵測到")
        self.assertNotIn("do-not-read", out)

    def test_apply_creates_and_is_idempotent(self):
        p = self.proj()
        long_md = "# 我的規則\n\n1. 自己的規則\n" + "很長的內容\n" * 300
        write(p, "CLAUDE.md", long_md)
        write(p, ".gitignore", "node_modules/\n")
        write(p, "ans.json", json.dumps({"approvers": ["負責人", "店長"], "deploy_approvers": ["負責人"], "commands": {"deploy": "沒有"},
                                         "protected": {"data": "只用測試帳號"}, "heavy_paths": ["src/pay"], "notes": {"enabled": True}}))
        code, out = adf(p, "setup", "--apply", "ans.json")
        self.assertEqual(code, 0, out)
        self.assertIn("Bash(adf:*)", out)
        for r in ("Bash(git add:*)", "Bash(git commit:*)", "Write(./**)", "Bash(npm:*)", "目前的分支"):
            self.assertIn(r, out)
        self.assertEqual(adf(p, "setup", "--rules")[1].splitlines()[0], next(l for l in out.splitlines() if l.startswith('{"permissions"')))
        # 這個專案偵測到有畫面:多印伺服器與瀏覽器的規則;缺指令時提醒
        self.assertIn("Bash(curl:*)", out)
        self.assertRegex(out, r"注意:.*serve、browser")
        c = json.loads(read(p, ".claude/agent-dev-flow.json"))
        c["commands"].update({"serve": "node src/server.js", "browser": "npx playwright"})
        write(p, ".claude/agent-dev-flow.json", json.dumps(c, ensure_ascii=False))
        ui = adf(p, "setup", "--rules")[1]
        for r in ("Bash(node:*)", "Bash(npx:*)", "啟動本機伺服器", "瀏覽器自動化工具"):
            self.assertIn(r, ui)
        self.assertNotIn("沒有 serve", ui)
        self.assertIn("最小的實跑指令", ui)  # 還沒有 e2e 指令:提醒怎麼補
        c["commands"]["e2e"] = "node e2e/smoke.js"
        write(p, ".claude/agent-dev-flow.json", json.dumps(c, ensure_ascii=False))
        self.assertNotIn("注意:", adf(p, "setup", "--rules")[1])
        del c["commands"]["e2e"]
        c["has_ui"] = False  # 沒畫面、沒伺服器的專案不多印
        del c["commands"]["serve"], c["commands"]["browser"]
        write(p, ".claude/agent-dev-flow.json", json.dumps(c, ensure_ascii=False))
        self.assertNotIn("curl", adf(p, "setup", "--rules")[1])
        c["has_ui"] = True
        write(p, ".claude/agent-dev-flow.json", json.dumps(c, ensure_ascii=False))
        cfg = json.loads(read(p, ".claude/agent-dev-flow.json"))
        self.assertEqual(cfg["approvers"], ["負責人", "店長"])
        self.assertNotIn("deploy", cfg["commands"])
        self.assertEqual(cfg["gate"]["required"], ["test", "typecheck"])
        self.assertEqual(cfg["models"]["implementer"], "opus")
        self.assertIs(cfg["notes"]["enabled"], True)
        md = read(p, "CLAUDE.md")
        self.assertTrue(md.startswith(long_md))
        self.assertEqual(md.count("agent-dev-flow:begin"), 1)
        self.assertIn("負責人、店長", md)
        block = md.split("<!-- agent-dev-flow:begin -->")[1].split("<!-- agent-dev-flow:end -->")[0]
        self.assertLessEqual(len(block.strip().splitlines()), 25)
        for f in ("docs/specs/TEMPLATE.md", "docs/flow-feedback.md", "docs/notes/INDEX.md"):
            self.assertTrue(os.path.exists(os.path.join(p, f)), f)
        self.assertEqual(read(p, ".gitignore"), "node_modules/\n.adf/\n")
        snapshot = {f: read(p, f) for f in ("CLAUDE.md", ".gitignore", ".claude/agent-dev-flow.json", "docs/specs/TEMPLATE.md")}
        code, out = adf(p, "setup", "--apply", "ans.json")
        self.assertEqual(code, 1)
        self.assertIn("不會蓋掉", out)
        code, out = adf(p, "setup", "--refresh")
        self.assertIn("沒有東西要改", out)
        self.assertEqual(snapshot, {f: read(p, f) for f in snapshot})
        # 範本裡的規格本身要過 H7 的章節檢查(把佔位的級別填上)
        from guard import spec_missing
        self.assertEqual(spec_missing(read(p, "docs/specs/TEMPLATE.md").replace("<輕 / 一般 / 重>", "輕")), [])

    def test_existing_template_kept_and_remove_restores(self):
        p = self.proj()
        write(p, "CLAUDE.md", "# 原本的\n內容\n")
        write(p, "docs/specs/TEMPLATE.md", "我自己的範本\n")
        write(p, "ans.json", "{}")
        adf(p, "setup", "--apply", "ans.json")
        self.assertEqual(read(p, "docs/specs/TEMPLATE.md"), "我自己的範本\n")
        self.assertTrue(os.path.exists(os.path.join(p, "docs/specs/TEMPLATE.agent-dev-flow.md")))
        code, out = adf(p, "setup", "--remove", "--dry-run")
        self.assertIn("沒有刪", out)
        self.assertTrue(os.path.exists(os.path.join(p, ".claude/agent-dev-flow.json")))
        code, out = adf(p, "setup", "--remove")
        self.assertEqual(code, 0, out)
        self.assertEqual(read(p, "CLAUDE.md"), "# 原本的\n內容\n")
        self.assertFalse(os.path.exists(os.path.join(p, ".claude/agent-dev-flow.json")))
        self.assertFalse(os.path.exists(os.path.join(p, ".gitignore")))
        self.assertTrue(os.path.exists(os.path.join(p, "docs/specs/TEMPLATE.md")))

    def test_merge_keeps_values(self):
        p = self.proj()
        write(p, ".claude/agent-dev-flow.json", json.dumps({"approvers": ["老闆"], "commands": {"test": "make t"}}))
        code, out = adf(p, "setup", "--merge", "--dry-run")
        self.assertIn("product_paths", out)
        self.assertEqual(json.loads(read(p, ".claude/agent-dev-flow.json")), {"approvers": ["老闆"], "commands": {"test": "make t"}})
        adf(p, "setup", "--merge")
        cfg = json.loads(read(p, ".claude/agent-dev-flow.json"))
        self.assertEqual((cfg["approvers"], cfg["commands"], cfg["product_paths"]), (["老闆"], {"test": "make t"}, ["src"]))
        self.assertNotIn("notes", cfg)  # 沒問過人的事不替人決定

    def test_answers_file_in_state_dir_is_removed(self):
        p = self.proj()
        write(p, ".adf/setup-answers.json", "{}")
        code, out = adf(p, "setup", "--apply", ".adf/setup-answers.json")
        self.assertEqual(code, 0, out)
        # 長期筆記:沒回答也是開,而且結果訊息要講怎麼關
        self.assertIs(json.loads(read(p, ".claude/agent-dev-flow.json"))["notes"]["enabled"], True)
        self.assertRegex(out, r"長期筆記:開\(.*另外呼叫一次模型.*關閉方法.*notes\.enabled 改成 false")
        self.assertIn("長期筆記:開(關閉方法", adf(p, "doctor")[1])
        self.assertFalse(os.path.exists(os.path.join(p, ".adf/setup-answers.json")))
        self.assertEqual(sh(p, "git", "status", "--porcelain", "--", ".adf").stdout, "")  # .adf/ 不進版控
        code, out = adf(p, "setup", "--remove")
        self.assertIn("--scope project", out)
        self.assertIn("還留著的", out)

    def test_notes_off_when_answered_off(self):
        p = self.proj()
        write(p, ".adf/a.json", json.dumps({"notes": {"enabled": False}}))
        code, out = adf(p, "setup", "--apply", ".adf/a.json")
        self.assertIs(json.loads(read(p, ".claude/agent-dev-flow.json"))["notes"]["enabled"], False)
        self.assertIn("長期筆記:關", out)

    def test_not_git(self):
        p = mkproj(config=None, git=False)
        write(p, "ans.json", "{}")
        code, out = adf(p, "setup", "--apply", "ans.json")
        self.assertEqual(code, 1)
        self.assertIn("請先 git init", out)
        self.assertEqual(sorted(os.listdir(p)), [".claude", "ans.json"])


if __name__ == "__main__":
    unittest.main()
