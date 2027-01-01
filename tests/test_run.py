"""adf run 的參數、預期失敗、空跑;以及其他子指令不會默默丟掉多出來的參數。"""
import json
import os
import re
import subprocess
import sys
import unittest

from flowkit import A, CFG, MUST, S, Flow, flow
from helpers import ADF, adf, clean_env, mkproj, sh, write


def result_of(project, out):
    m = re.findall(r"\.adf/results/\S+?\.json", out)
    assert m, out
    with open(os.path.join(project, m[-1]), encoding="utf-8") as f:
        return m[-1], json.load(f)


class RunArgs(unittest.TestCase):
    def proj(self):
        p = mkproj(dict(CFG))
        write(p, "e2e/x.py", "import sys\nprint('跑到了', sys.argv[1:])\nsys.exit(3)\n")
        write(p, "e2e/ok.py", "import sys\nprint('參數', '|'.join(sys.argv[1:]))\n")
        write(p, ".gitignore", ".adf/\n")
        sh(p, "git", "add", "--all")
        sh(p, "git", "commit", "-q", "-m", "base")
        return p

    def test_unquoted_command_keeps_every_word(self):
        p = self.proj()
        code, out = adf(p, "run", "--cmd", "python3", "e2e/x.py")
        self.assertEqual(code, 3, out)
        self.assertIn("跑到了", out)
        rel, d = result_of(p, out)
        self.assertEqual(d["command"], "python3 e2e/x.py")
        self.assertEqual(d["exit_code"], 3)

    def test_words_with_spaces_and_quotes_survive(self):
        p = self.proj()
        code, out = adf(p, "run", "--cmd", "python3", "e2e/ok.py", "a b", "it's", "--flag")
        self.assertEqual(code, 0, out)
        self.assertIn("參數 a b|it's|--flag", out)

    def test_quoted_command_still_works_and_extra_words_are_appended(self):
        p = self.proj()
        code, out = adf(p, "run", "--cmd", "python3 e2e/ok.py one", "two words")
        self.assertEqual(code, 0, out)
        self.assertIn("參數 one|two words", out)

    def test_name_before_or_after(self):
        p = self.proj()
        for args in (("--name", "abc", "--cmd", "python3", "e2e/ok.py"), ("--cmd", "python3", "e2e/ok.py", "--name", "abc"),
                     ("--cmd", "python3 e2e/ok.py", "--name", "abc")):
            with self.subTest(args):
                code, out = adf(p, "run", *args)
                self.assertEqual(code, 0, out)
                rel, d = result_of(p, out)
                self.assertTrue(os.path.basename(rel).startswith("abc-"), rel)
                self.assertEqual(d["command"], "python3 e2e/ok.py")

    def test_configured_command_with_extra_words(self):
        p = self.proj()
        write(p, "tests/test_a.py", "import unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        pass\n")
        code, out = adf(p, "run", "test", "-v")
        rel, d = result_of(p, out)
        self.assertTrue(d["command"].endswith(" -v"), d["command"])

    def test_failed_run_reminds_to_find_the_cause_first(self):
        p = self.proj()
        code, out = adf(p, "run", "--cmd", "python3", "e2e/x.py", "--name", "abc")
        self.assertEqual(code, 3, out)
        rel, _ = result_of(p, out)
        self.assertIn("先讀沒過的那一行判斷式", out)
        self.assertIn(".adf/triage/" + os.path.basename(rel)[:-5] + ".md", out)

    def test_no_reminder_when_passed_not_started_or_expected(self):
        p = self.proj()
        for args in (("--cmd", "python3", "e2e/ok.py"), ("--cmd", "no-such-command-xyz"),
                     ("--expect-fail", "--cmd", "python3 e2e/x.py")):
            with self.subTest(args):
                self.assertNotIn("判斷式", adf(p, "run", *args)[1])

    def test_stdin_is_closed(self):
        p = self.proj()
        r = subprocess.Popen([sys.executable, ADF, "run", "--cmd", "cat"], cwd=p, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, env=clean_env())
        try:
            r.wait(timeout=20)  # 這邊的 stdin 一直開著;沒關掉的話 cat 會一直等
        except subprocess.TimeoutExpired:
            r.kill()
            r.communicate()
            self.fail("adf run 把自己的 stdin 接給指令,卡住了")
        out = r.stdout.read()
        r.stdin.close()
        r.stdout.close()
        self.assertEqual(r.returncode, 0, out)

    def test_bare_interpreter_is_refused(self):
        p = self.proj()
        for cmd in ("python3", "node", "bash", "sh", "python3 -B"):
            with self.subTest(cmd):
                code, out = adf(p, "run", "--cmd", cmd)
                self.assertEqual(code, 2, out)
                self.assertIn("只有直譯器", out)
                self.assertNotIn("結果檔:", out)


class ExpectFail(unittest.TestCase):
    def proj(self):
        p = mkproj(dict(CFG))
        write(p, "bad.py", "import sys\nsys.exit(1)\n")
        write(p, "good.py", "print('ok')\n")
        write(p, ".gitignore", ".adf/\n")
        sh(p, "git", "add", "--all")
        sh(p, "git", "commit", "-q", "-m", "base")
        return p

    def test_failing_command_counts_as_expected(self):
        p = self.proj()
        code, out = adf(p, "run", "--expect-fail", "--cmd", "python3 bad.py", "--name", "mutate")
        self.assertEqual(code, 0, out)
        self.assertIn("預期失敗", out)
        rel, d = result_of(p, out)
        self.assertIs(d["expect_fail"], True)
        self.assertEqual(d["exit_code"], 1)

    def test_passing_command_is_not_what_was_expected(self):
        p = self.proj()
        code, out = adf(p, "run", "--expect-fail", "--cmd", "python3 good.py", "--name", "mutate")
        self.assertEqual(code, 1, out)
        self.assertIn("沒有失敗", out)

    def test_command_that_cannot_start_does_not_count(self):
        p = self.proj()
        code, out = adf(p, "run", "--expect-fail", "--cmd", "no-such-command-xyz", "--name", "mutate")
        self.assertEqual(code, 1, out)
        self.assertIn("執行不了", out)

    def heavy_with(self, *run_args):
        p = flow("重")
        res = p.run(*run_args)
        p.resub(A, r"(?m)^改壞:.*$", f"改壞:把 x * 2 改成 x → test_f 失敗;結果檔:{res}")
        p.ci()
        return p.gate()

    def test_gate_accepts_expected_failure_for_mutation(self):
        code, out = self.heavy_with("--expect-fail", "--cmd", "python3 -c \"import sys; print('test_f 失敗'); sys.exit(1)\"", "--name", "mutate")
        self.assertEqual(code, 0, out)
        self.assertIn("(預期失敗)", out)

    def test_gate_rejects_expected_failure_that_passed(self):
        code, out = self.heavy_with("--expect-fail", "--cmd", "python3 -c \"print('還是過')\"", "--name", "mutate")
        self.assertEqual(code, 1, out)
        self.assertIn("沒有失敗", out)

    def test_gate_message_gives_a_copyable_line(self):
        p = flow("重")
        p.resub(A, r"(?m)^改壞:.*$", "")
        p.ci()
        code, out = p.gate()
        self.assertEqual(code, 1, out)
        self.assertIn("adf run --expect-fail --cmd", out)


class EmptyRunEvidence(unittest.TestCase):
    def test_gate_blocks_result_of_bare_interpreter(self):
        p = flow("一般")
        rel = p.result
        d = json.loads(p.rd(rel))
        for cmd in ("python3", "node", "bash -e", "cd src && python3"):
            with self.subTest(cmd):
                d["command"] = cmd
                p.wr(rel, json.dumps(d, ensure_ascii=False))
                code, out = p.gate()
                self.assertEqual(code, 1, out)
                self.assertIn("空指令", out)
                self.assertNotIn("可以交付", out)


class OtherSubcommands(unittest.TestCase):
    def test_extra_words_are_errors_not_dropped(self):
        p = flow("一般")
        for args in (("stamp", S, "多的"), ("gate", S, "多的"), ("confirm", S, "多的", "--who", "負責人", "--quote", "好"),
                     ("doctor", "多的"), ("deploy", "多的"), ("notes", "多的"), ("setup", "--rules", "多的")):
            with self.subTest(args):
                code, out = p.adf(*args)
                self.assertNotEqual(code, 0, out)
                self.assertNotIn("可以交付", out)

    def test_setup_apply_dry_run_writes_nothing(self):
        p = mkproj(None)
        write(p, "src/a.py", "x = 1\n")
        sh(p, "git", "add", "--all")
        sh(p, "git", "commit", "-q", "-m", "base")
        os.makedirs(os.path.join(p, ".adf"), exist_ok=True)
        write(p, ".adf/setup-answers.json", json.dumps({"approvers": ["負責人"]}, ensure_ascii=False))
        before = sh(p, "git", "status", "--porcelain", "--ignored").stdout
        code, out = adf(p, "setup", "--apply", ".adf/setup-answers.json", "--dry-run")
        self.assertEqual(code, 0, out)
        self.assertIn("沒有寫檔", out)
        self.assertEqual(sh(p, "git", "status", "--porcelain", "--ignored").stdout, before)
        self.assertFalse(os.path.exists(os.path.join(p, ".claude", "agent-dev-flow.json")))
        self.assertTrue(os.path.exists(os.path.join(p, ".adf", "setup-answers.json")))


class Detect(unittest.TestCase):
    def detect(self, files):
        p = mkproj(None)
        for rel, text in files.items():
            write(p, rel, text)
        code, out = adf(p, "setup", "--detect")
        self.assertEqual(code, 0, out)
        return json.loads(out)

    def test_python_server_and_single_e2e_script(self):
        d = self.detect({"src/server.py": "from http.server import HTTPServer\nHTTPServer(('127.0.0.1', 8000), None).serve_forever()\n",
                         "e2e/charge.py": "print('e2e')\n", "tests/test_a.py": "import unittest\n"})
        self.assertEqual(d["commands"].get("serve"), "python3 src/server.py")
        self.assertEqual(d["commands"].get("e2e"), "python3 e2e/charge.py")

    def test_node_server_file_without_scripts(self):
        d = self.detect({"package.json": "{}", "server.js": "require('http').createServer(h).listen(8000)\n", "e2e/smoke.sh": "#!/bin/sh\n"})
        self.assertEqual(d["commands"].get("serve"), "node server.js")
        self.assertEqual(d["commands"].get("e2e"), "sh e2e/smoke.sh")

    def test_several_e2e_scripts_are_asked_not_guessed(self):
        d = self.detect({"e2e/a.py": "", "e2e/b.py": "", "src/lib.py": "x = 1\n"})
        self.assertNotIn("e2e", d["commands"])
        self.assertTrue(any("e2e/" in q and "a.py" in q for q in d["ask"]), d["ask"])

    def test_nothing_found_means_ask(self):
        d = self.detect({"src/lib.py": "x = 1\n"})
        self.assertNotIn("serve", d["commands"])
        asks = " ".join(d["ask"])
        self.assertIn("伺服器", asks)
        self.assertIn("curl", asks)
        self.assertIn("e2e", asks)


class MergedProblems(unittest.TestCase):
    def test_same_cause_is_reported_once(self):
        p = flow("重")
        p.sub("tests/test_a.py", "a.f(0), 0)", "a.f(0), 0)  # 改了測試")
        p.ci()
        code, out = p.gate()
        self.assertEqual(code, 1, out)
        self.assertIn("驗收之後又改了這些檔", out)
        self.assertEqual(out.count("跑完之後又改了檔"), 0, out)
        self.assertIn("1 個問題", out)

    def test_missing_state_dir_is_one_problem(self):
        p = flow("重")
        import shutil
        shutil.rmtree(p.path(".adf"))
        code, out = p.gate()
        self.assertEqual(code, 1, out)
        self.assertEqual(out.count("不存在"), 1, out)
        self.assertIn("重新驗收", out)


if __name__ == "__main__":
    unittest.main()
