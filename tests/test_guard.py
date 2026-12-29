import json
import os
import unittest

from helpers import FULL, bash, guard, hook, mkproj, write

SUB = "agent-dev-flow:implementer"
ACC = "agent-dev-flow:acceptance"
SPEC_OK = "# x\n- 級別:輕\n" + "".join(f"## {s}\n內容\n" for s in
          ["要解的問題", "這版做", "邊界決定", "這版不做", "資料與安全", "環境差異與提示文字", "驗證", "會踩到的 5 種情況", "計畫"])


class Base(unittest.TestCase):
    def setUp(self):
        self.p = mkproj()

    def blocked(self, res, code):
        self.assertEqual(res[0], 2, res)
        self.assertIn(f"[{code}]", res[1])

    def ok(self, res):
        self.assertEqual(res, (0, ""), res)


class H1(Base):
    def test_block(self):
        for c in ["git add -A", "git add .", "cd src && git add --all", "git commit -am 'x'", "git add .env",
                  "git add config/prod.pem", "git commit -m x -- .env.local", "FOO=1 git add -A"]:
            self.blocked(bash(self.p, c), "H1")
        code, err = bash(self.p, "git add -A src")  # 後面帶目錄也一樣擋,訊息要講清楚誰可以做
        self.blocked((code, err), "H1")
        for word in ("<目錄> 也一樣會擋", "由人在 Claude Code 以外的終端機自己做"):
            self.assertIn(word, err)

    def test_pass(self):
        for c in ["git add src/a.py docs", "git add .env.example", 'echo "git add -A"', "# git add -A\nls",
                  "cat <<'EOF'\ngit add -A\nEOF", "git commit -m 'git add -A 不要用' -- src/a.py", "grep -r 'git add .' docs"]:
            self.ok(bash(self.p, c))


class IntoDir(Base):
    """cp / mv / install / ln 把東西放「進」一個目錄:動到的是目錄裡同名的那個,不是目錄本身(0.1.6)。"""

    def test_file_into_project_root_passes(self):
        for c in ["cp /tmp/x/package.json /tmp/x/pnpm-lock.yaml .", "cp /tmp/x/package.json ./", "mv /tmp/x/notes.md .",
                  "cp -t . /tmp/x/package.json", "install -m 644 /tmp/x/notes.md .", "ln -s /tmp/x/notes.md ."]:
            self.ok(bash(self.p, c, SUB))
            self.ok(bash(self.p, c))

    def test_protected_file_into_its_dir_blocked(self):
        # 0.1.5 以前:先在別處寫好再複製進 .claude/ 不會被擋
        for c in ["cp /tmp/x/settings.json .claude/", "cp -t .claude /tmp/x/settings.json", "mv /tmp/x/settings.json .claude/",
                  "install -m 644 /tmp/x/settings.local.json .claude/", "cd .claude && cp /tmp/x/settings.json ."]:
            self.blocked(bash(self.p, c, SUB), "H2")
        for c in ["cp /tmp/x/agent-dev-flow.json .claude/", "mv /tmp/x/agent-dev-flow.off .claude/", "cp -r /tmp/x/.claude .",
                  "mv /tmp/x/.claude .", "cp -t .claude /tmp/x/agent-dev-flow.json"]:
            self.blocked(bash(self.p, c), "H11")
            self.blocked(bash(self.p, c, SUB), "H11")

    def test_whole_dir_still_blocked(self):
        for c in ["mv .claude /tmp/gone", "rm -rf .claude", "mv .claude/agent-dev-flow.json /tmp/x/"]:
            self.blocked(bash(self.p, c), "H11")


class H2(Base):
    def test_sub_blocked(self):
        for c in ["git push", "git -C . push origin main", "git tag v1", "adf deploy", "npm run deploy", "cat .env",
                  "grep KEY config/.env.local", "echo x > .claude/settings.json"]:
            self.blocked(bash(self.p, c, SUB), "H2")
        self.blocked(guard(self.p, "Read", {"file_path": os.path.join(self.p, ".env")}, SUB), "H2")
        self.blocked(guard(self.p, "Edit", {"file_path": ".claude/settings.local.json"}, SUB), "H2")

    def test_sub_pass(self):
        for c in ["git status", "git tag -l", "npm run build", "cat .env.example", "echo 'git push'", "git log --oneline"]:
            self.ok(bash(self.p, c, SUB))
        self.ok(guard(self.p, "Read", {"file_path": ".env.example"}, SUB))
        self.ok(guard(self.p, "Edit", {"file_path": "src/a.py"}, SUB))

    def test_main_can_push_and_read(self):
        self.ok(bash(self.p, "git push"))
        self.ok(guard(self.p, "Read", {"file_path": ".env"}))


class Messages(Base):
    def test_h1_says_nothing_ran_and_h11_says_which_field(self):
        code, err = bash(self.p, "touch note.txt && git add -A")
        self.assertIn("這一整行指令都沒有執行", err)
        code, err = guard(self.p, "Edit", {"file_path": ".claude/agent-dev-flow.json", "old_string": "a", "new_string": "b"})
        self.assertEqual(code, 2)
        for s_ in ("[H11]", "哪個欄位", "由人自己用編輯器改", "沒有被動到"):
            self.assertIn(s_, err)


class H3(Base):
    def test_readonly_blocked(self):
        self.blocked(guard(self.p, "Write", {"file_path": "src/a.py", "content": "x"}, ACC), "H3")
        self.blocked(guard(self.p, "Write", {"file_path": "docs/specs/a.md", "content": SPEC_OK}, "agent-dev-flow:examiner"), "H3")
        for c in ["git checkout main", "git stash", "git commit -m x -- docs/acceptance/a.md", "echo x > src/a.py",
                  "sed -i s/a/b/ src/a.py", "rm src/a.py", "cp /tmp/x src/a.py"]:
            self.blocked(bash(self.p, c, ACC), "H3")

    def test_worktree_copy_outside_project(self):
        """故意弄壞是在專案外的複本裡做:那裡的 checkout、sed -i 不該被擋(實跑時誤擋過)。"""
        for c in ["cd /tmp/adf-mut1 && git checkout -q src/a.py && sed -i 's/a/b/' src/a.py && python3 -m unittest",
                  "git -C /tmp/adf-mut1 checkout -q src/a.py", "cd /tmp/adf-mut1 && git reset --hard -q"]:
            self.ok(bash(self.p, c, ACC))
        for c in ["cd /tmp/adf-mut1 && git commit -m x -- src/a.py", "cd /tmp/adf-mut1 && cd - && git checkout main",
                  f"git -C '{self.p}' checkout main", "cd /tmp/adf-mut1 && git stash"]:
            self.blocked(bash(self.p, c, ACC), "H3")

    def test_readonly_pass(self):
        self.ok(guard(self.p, "Write", {"file_path": "docs/acceptance/a.md", "content": "x"}, ACC))
        self.ok(guard(self.p, "Write", {"file_path": "/tmp/scratch/x.py", "content": "x"}, ACC))
        self.ok(guard(self.p, "Write", {"file_path": "docs/reviews/a-r1.md", "content": "x"}, "reviewer"))
        self.ok(guard(self.p, "Write", {"file_path": "docs/specs/a.must-test.md", "content": "x"}, "agent-dev-flow:examiner"))
        for c in ["git diff HEAD~1", "git worktree add /tmp/wt HEAD", "echo x > .adf/tmp.txt", "echo x > /tmp/y", "adf run test",
                  "echo 'rm src/a.py'"]:
            self.ok(bash(self.p, c, ACC))

    def test_implementer_can_write(self):
        self.ok(guard(self.p, "Write", {"file_path": "src/a.py", "content": "x"}, SUB))
        self.ok(bash(self.p, "git commit -m x -- src/a.py", SUB))


class H4(Base):
    def test_main_blocked(self):
        self.blocked(guard(self.p, "Edit", {"file_path": os.path.join(self.p, "src", "a.py")}), "H4")
        for c in ["sed -i s/a/b/ src/a.py", "echo x >> src/a.py", "cd src && echo x | tee a.py"]:
            self.blocked(bash(self.p, c), "H4")

    def test_main_pass(self):
        self.ok(guard(self.p, "Edit", {"file_path": "docs/a.md"}))
        self.ok(guard(self.p, "Edit", {"file_path": "srcx/a.py"}))
        self.ok(bash(self.p, "echo 'x > src/a.py'"))
        self.ok(bash(self.p, "cat src/a.py > /tmp/copy.py"))


class H5(Base):
    def test_deploy(self):
        self.blocked(bash(self.p, "npm run deploy"), "H5")
        self.blocked(bash(self.p, "npm run deploy -- --prod"), "H5")
        for c in ["npm run build", "adf deploy", "echo 'npm run deploy'", "npm run test"]:
            self.ok(bash(self.p, c))

    def test_blocked_commands(self):
        self.blocked(bash(self.p, "danger --now", SUB), "H5")
        self.ok(bash(self.p, "danger --now"))
        self.ok(bash(self.p, "danger --later", SUB))


class H6(Base):
    def test_model(self):
        a = {"subagent_type": "agent-dev-flow:implementer", "prompt": "x", "description": "d"}
        self.blocked(guard(self.p, "Agent", dict(a)), "H6")
        self.blocked(guard(self.p, "Agent", dict(a, model="haiku")), "H6")
        self.ok(guard(self.p, "Agent", dict(a, model="opus")))
        self.ok(guard(self.p, "Agent", dict(a, subagent_type="agent-dev-flow:reviewer")))  # 沒指定 → 不檢查
        self.ok(guard(self.p, "Agent", dict(a, subagent_type="general-purpose")))


class H7(Base):
    def test_spec(self):
        r = guard(self.p, "Write", {"file_path": "docs/specs/2030-01-01-a.md", "content": "# a\n## 這版做\n"})
        self.blocked(r, "H7")
        self.assertIn("級別", r[1])
        self.assertIn("邊界決定", r[1])
        self.ok(guard(self.p, "Write", {"file_path": "docs/specs/2030-01-01-a.md", "content": SPEC_OK}))
        na = SPEC_OK.replace("## 邊界決定\n內容\n", "不適用:邊界決定(純改文字)\n")
        self.ok(guard(self.p, "Write", {"file_path": "docs/specs/b.md", "content": na}))
        self.ok(guard(self.p, "Write", {"file_path": "docs/specs/TEMPLATE.md", "content": "x"}))
        write(self.p, "docs/specs/old.md", "x")
        self.ok(guard(self.p, "Write", {"file_path": "docs/specs/old.md", "content": "x"}))


class H8(Base):
    def test_pgrep(self):
        self.blocked(bash(self.p, "while pgrep -f 'npm test'; do sleep 1; done"), "H8")
        self.blocked(bash(self.p, "until ! pgrep -af x; do sleep 1; done", SUB), "H8")
        self.ok(bash(self.p, "pgrep -f x"))
        self.ok(bash(self.p, "while pgrep -x node; do sleep 1; done"))
        self.ok(bash(self.p, "for i in 1 2; do pgrep -f x; done"))


class H9(Base):
    def test_outbound(self):
        t = "mcp__chat__send"
        self.blocked(guard(self.p, t, {"text": "金鑰 sk-ant-" + "a1B2" * 6}), "H9")
        self.blocked(guard(self.p, t, {"text": "值是 " + "ab12" * 16}), "H9")
        self.blocked(guard(self.p, t, {"text": "ok", "files": [os.path.join(self.p, ".env")]}), "H9")
        write(self.p, ".env", "API_SECRET=super-secret-value-123\nSHORT=abc\n")
        self.blocked(guard(self.p, t, {"text": "密碼 super-secret-value-123"}), "H9")
        self.ok(guard(self.p, t, {"text": "檔案 sha256: " + "ab12" * 16}))
        self.ok(guard(self.p, t, {"text": "commit " + "ab12" * 10 + " 已上線"}))
        self.ok(guard(self.p, t, {"text": "今天做完了 abc"}))
        self.ok(guard(self.p, "mcp__other__send", {"text": "sk-ant-" + "a1B2" * 6}))


class H11(Base):
    def test_blocked(self):
        for c in ["touch .claude/agent-dev-flow.off", "echo '{}' > .claude/agent-dev-flow.json", "rm .claude/agent-dev-flow.json",
                  "adf override '趕時間'", "python3 /x/y/bin/adf override z", "adf setup --merge", "adf setup --remove",
                  "cd .claude && touch agent-dev-flow.off"]:
            self.blocked(bash(self.p, c), "H11")
            self.assertEqual(bash(self.p, c, SUB)[0], 2)
        self.blocked(guard(self.p, "Write", {"file_path": ".claude/agent-dev-flow.off", "content": ""}), "H11")
        self.blocked(guard(self.p, "Edit", {"file_path": ".claude/agent-dev-flow.json"}), "H11")
        self.assertIn("以外的終端機", bash(self.p, "adf override x")[1])

    def test_pass(self):
        for c in ["adf setup --merge --dry-run", "adf setup --detect", "adf doctor", "cat .claude/agent-dev-flow.json",
                  "echo 'touch .claude/agent-dev-flow.off'"]:
            self.ok(bash(self.p, c))


class ConfigStates(unittest.TestCase):
    ALL = [("Bash", {"command": "git add -A"}, None), ("Edit", {"file_path": "src/a.py"}, None),
           ("Bash", {"command": "git push"}, SUB), ("Bash", {"command": "touch .claude/agent-dev-flow.off"}, None)]

    def test_missing_config_passes_everything(self):
        p = mkproj(config=None)
        for tool, ti, sub in self.ALL:
            self.assertEqual(guard(p, tool, ti, sub), (0, ""))
        self.assertFalse(os.path.exists(os.path.join(p, ".adf")))

    def test_broken_config_keeps_defaults_only(self):
        for raw in ["{not json", "[]", '{"product_paths": "src"}', ""]:
            p = mkproj(raw=raw)
            self.assertEqual(bash(p, "git add -A")[0], 2, raw)
            self.assertEqual(bash(p, "git push", SUB)[0], 2, raw)
            self.assertEqual(guard(p, "Edit", {"file_path": "src/a.py"}), (0, ""), raw)
            self.assertEqual(bash(p, "npm run deploy"), (0, ""), raw)

    def test_each_missing_field_never_blocks_more(self):
        """每個欄位各缺一次:缺了只會少擋,不會多擋、不會出錯。"""
        probes = [("Edit", {"file_path": "docs/a.md"}, None), ("Bash", {"command": "ls && npm test"}, None),
                  ("Bash", {"command": "git status"}, SUB), ("Agent", {"subagent_type": "agent-dev-flow:reviewer"}, None),
                  ("mcp__chat__send", {"text": "hello"}, None), ("Read", {"file_path": "src/a.py"}, SUB)]
        for k in FULL:
            cfg = {x: v for x, v in FULL.items() if x != k}
            p = mkproj(cfg)
            for tool, ti, sub in probes:
                self.assertEqual(guard(p, tool, ti, sub), (0, ""), (k, tool))
        p = mkproj({x: v for x, v in FULL.items() if x != "product_paths"})
        self.assertEqual(guard(p, "Edit", {"file_path": "src/a.py"}), (0, ""))
        p = mkproj({x: v for x, v in FULL.items() if x != "commands"})
        self.assertEqual(bash(p, "npm run deploy"), (0, ""))
        p = mkproj({x: v for x, v in FULL.items() if x != "models"})
        self.assertEqual(guard(p, "Agent", {"subagent_type": "agent-dev-flow:implementer"}), (0, ""))
        p = mkproj({x: v for x, v in FULL.items() if x != "outbound_tools"})
        self.assertEqual(guard(p, "mcp__chat__send", {"text": "sk-ant-" + "a1B2" * 6}), (0, ""))

    def test_off_file_and_single_switch(self):
        p = mkproj()
        write(p, ".claude/agent-dev-flow.off", "")
        for tool, ti, sub in self.ALL:
            self.assertEqual(guard(p, tool, ti, sub), (0, ""))
        p = mkproj(dict(FULL, hooks={"H4": False}))
        self.assertEqual(guard(p, "Edit", {"file_path": "src/a.py"}), (0, ""))
        self.assertEqual(bash(p, "git add -A")[0], 2)


class FailOpen(unittest.TestCase):
    def test_bad_input_passes_and_logs(self):
        p = mkproj()
        os.makedirs(os.path.join(p, ".adf"))
        for raw in ["not json", "[]", '{"tool_name": "Bash", "tool_input": {"command": 5}}', ""]:
            code, out, err = hook("guard.py", None, p, raw=raw)
            self.assertEqual((code, out, err), (0, "", ""), raw)
        with open(os.path.join(p, ".adf", "hook.log"), encoding="utf-8") as f:
            log = f.read()
        self.assertGreaterEqual(log.count("內部錯誤"), 3)
        self.assertNotIn("command", log)

    def test_block_log_has_no_content(self):
        p = mkproj()
        bash(p, "git add -A secret-thing", SUB)
        with open(os.path.join(p, ".adf", "hook.log"), encoding="utf-8") as f:
            log = f.read()
        self.assertRegex(log, r"\tH1\tagent-dev-flow:implementer\tBash\n")
        self.assertNotIn("secret-thing", log)


if __name__ == "__main__":
    unittest.main()
