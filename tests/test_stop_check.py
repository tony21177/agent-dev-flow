"""收工檢查(H12)的測試:專案指令用假的 check.sh,看 src/ 裡有沒有 BAD 決定過不過。"""
import json
import os
import subprocess
import sys
import threading
import unittest

from helpers import FULL, SCRIPTS, clean_env, commit, hook, mkproj, read, write

CHECK = 'echo ran >> "$RUNS"\n[ -n "$SLOW" ] && sleep "$SLOW"\nif grep -rq BAD src; then echo "原因:src 壞了"; exit 1; fi\n'


def conf(**sc):
    return dict(FULL, commands={"test": "sh check.sh", "lint": "true", "deploy": "sh deploy.sh"}, stop_check={"run": ["test"], **sc})


class StopCheck(unittest.TestCase):
    def proj(self, config=None):
        p = mkproj(config or conf())
        write(p, "check.sh", CHECK)
        write(p, "src/a.py", "1\n")
        write(p, "README.md", "r\n")
        write(p, ".gitignore", ".adf/\n*.log\n")
        commit(p)
        return p

    def stop(self, p, sid="s1", env=None, **kw):
        """回 (exit code, 檢查跑了幾次, systemMessage, stderr)"""
        runs = os.path.join(p, ".git", "runs")
        open(runs, "w").close()
        code, out, err = hook("stop_check.py", {"hook_event_name": "Stop", "session_id": sid, **kw}, p, env={"RUNS": runs, "SLOW": "", **(env or {})})
        with open(runs) as f:
            n = len(f.readlines())
        return code, n, json.loads(out)["systemMessage"] if out else "", err

    def test_off_by_default(self):
        p = self.proj({k: v for k, v in conf().items() if k != "stop_check"})
        write(p, "src/a.py", "BAD")
        self.assertEqual(self.stop(p), (0, 0, "", ""))

    def test_runs_only_when_code_changed(self):
        p = self.proj()
        self.assertEqual(self.stop(p), (0, 1, "", ""))
        self.assertEqual(self.stop(p, "s2")[1], 0)
        for f, n in [("README.md", 0), ("docs/specs/a.txt", 0), (".adf/x", 0), ("a.log", 0), ("src/a.py", 1), ("src/新 檔.py", 1), ("other.txt", 1)]:
            write(p, f, "改過")
            self.assertEqual(self.stop(p)[:2], (0, n), f)
        os.remove(os.path.join(p, "src/a.py"))
        self.assertEqual(self.stop(p)[1], 1)
        commit(p)
        self.assertEqual(self.stop(p)[1], 0)

    def test_paths_limit(self):
        p = self.proj(conf(paths=["src"]))
        self.stop(p)
        write(p, "other.txt", "x")
        self.assertEqual(self.stop(p)[1], 0)
        write(p, "src/a.py", "x")
        self.assertEqual(self.stop(p)[1], 1)

    def test_blocks_three_times_then_releases_but_not_passed(self):
        p = self.proj()
        self.stop(p)
        for n in (1, 2, 3):
            write(p, "src/a.py", f"BAD{n}")
            code, _, _, err = self.stop(p)
            self.assertEqual(code, 2)
            self.assertIn(f"第 {n} 次", err)
            self.assertIn("原因:src 壞了", err)
            self.assertEqual("最後一次擋下" in err, n == 3)
        code, _, m, _ = self.stop(p)
        self.assertEqual(code, 0)
        self.assertIn("仍未通過:test", m)
        code, n, m, _ = self.stop(p, "s2")
        self.assertEqual((code, n), (0, 0))
        self.assertIn("還沒通過", m)
        write(p, "src/a.py", "BAD again")
        self.assertEqual(self.stop(p)[0], 2)
        write(p, "src/a.py", "ok")
        self.assertEqual(self.stop(p), (0, 1, "", ""))
        self.assertIn("H12\tmain\tStop", read(p, ".adf/hook.log"))

    def test_same_break_after_repair_blocks_again(self):
        p = self.proj()
        self.stop(p)
        write(p, "src/a.py", "BAD")
        self.assertEqual([self.stop(p)[0] for _ in range(4)], [2, 2, 2, 0])
        write(p, "src/a.py", "1\n")  # 改回上次通過的內容
        self.assertEqual(self.stop(p), (0, 0, "", ""))
        write(p, "src/a.py", "BAD")
        self.assertEqual(self.stop(p)[0], 2)

    def test_pass_resets_count(self):
        p = self.proj()
        for _ in range(2):
            write(p, "src/a.py", "BAD")
            self.assertEqual([self.stop(p)[0], self.stop(p)[0]], [2, 2])
            write(p, "src/a.py", "ok")
            self.assertEqual(self.stop(p)[0], 0)

    def test_all_commands_run_and_bad_names_fail(self):
        p = self.proj(conf(run=["沒有這個", "test"]))
        code, n, _, err = self.stop(p)
        self.assertEqual((code, n), (2, 1))
        self.assertIn("commands 沒有這個指令", err)

    def test_never_deploys(self):
        for c in (conf(run=["deploy"]), dict(conf(), commands={"test": "true && sh deploy.sh", "deploy": "sh deploy.sh"})):
            p = self.proj(c)
            write(p, "deploy.sh", "touch deployed")
            code, _, _, err = self.stop(p)
            self.assertEqual(code, 2)
            self.assertIn("沒有執行", err)
            self.assertFalse(os.path.exists(os.path.join(p, "deployed")))

    def test_timeout_fails(self):
        p = self.proj(conf(timeout=1))
        code, _, _, err = self.stop(p, env={"SLOW": "20"})
        self.assertEqual(code, 2)
        self.assertIn("超過時限", err)

    def test_waits_for_subagents(self):
        p = self.proj()
        write(p, "src/a.py", "BAD")
        self.assertEqual(self.stop(p, background_tasks=[{"id": "1", "type": "subagent", "status": "running"}]), (0, 0, "", ""))
        self.assertEqual(self.stop(p, background_tasks=[{"id": "1", "type": "shell", "status": "running"}])[0], 2)

    def test_off_subagent_switches_and_errors(self):
        p = self.proj()
        write(p, "src/a.py", "BAD")
        self.assertEqual(self.stop(p, agent_id="x")[:2], (0, 0))
        write(p, ".claude/agent-dev-flow.off", "")
        self.assertEqual(self.stop(p)[:2], (0, 0))
        q = self.proj(dict(conf(), hooks={"H12": False}))
        write(q, "src/a.py", "BAD")
        self.assertEqual(self.stop(q)[:2], (0, 0))
        self.assertEqual(hook("stop_check.py", None, p, raw="不是 json")[0], 0)
        n = mkproj(conf(), git=False)
        code, out, _ = hook("stop_check.py", {"session_id": "s"}, n)
        self.assertEqual(code, 0)
        self.assertIn("不是 git repo", out)
        write(q, ".claude/agent-dev-flow.json", json.dumps(conf()))
        write(q, ".adf/stop-check", "擋住建目錄")
        code, _, m, _ = self.stop(q)
        self.assertEqual(code, 0)
        self.assertIn("沒檢查就放行", m)
        self.assertIn("內部錯誤", read(q, ".adf/hook.log"))

    def test_two_sessions_run_once(self):
        p = self.proj()
        runs = os.path.join(p, ".git", "runs")
        codes = []

        def go(sid):
            codes.append(subprocess.run([sys.executable, os.path.join(SCRIPTS, "stop_check.py")], cwd=p, text=True, capture_output=True,
                                        input=json.dumps({"session_id": sid, "cwd": p}), env=clean_env({"RUNS": runs, "SLOW": "0.5"})).returncode)
        ts = [threading.Thread(target=go, args=(s,)) for s in "ab"]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(codes, [0, 0])
        with open(runs) as f:
            self.assertEqual(len(f.readlines()), 1)

    def test_optional_not_nagged_but_in_doctor(self):
        from helpers import adf
        p = self.proj(dict(FULL))
        self.assertNotIn("H12", hook("session_brief.py", {"hook_event_name": "SessionStart"}, p)[1])
        self.assertIn("H12 關", adf(p, "doctor")[1])
        self.assertIn("H12 開", adf(self.proj(), "doctor")[1])


if __name__ == "__main__":
    unittest.main()
