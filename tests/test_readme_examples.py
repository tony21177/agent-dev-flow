"""README 第 4 節的後端 API 實跑範例要真的能跑:從 README 取出程式碼,對著小服務執行。"""
import os
import re
import shutil
import socket
import subprocess
import time
import unittest

from helpers import ROOT, mkproj, write

PY_SERVER = '''import json, os
from http.server import BaseHTTPRequestHandler, HTTPServer
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({"status": "STATUS"}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass
HTTPServer(("127.0.0.1", int(os.environ["PORT"])), H).serve_forever()
'''
NODE_SERVER = '''require("http").createServer((q, r) => { r.setHeader("Content-Type", "application/json"); r.end(JSON.stringify({status: "STATUS"})); })
  .listen(Number(process.env.PORT), "127.0.0.1");
'''


def example(kind):
    text = open(os.path.join(ROOT, "README.md"), encoding="utf-8").read()
    m = re.search(r"```sh\n(#!/bin/sh\n# e2e/smoke\.sh\(" + kind + r"\).*?)```", text, re.S)
    assert m, kind
    return m.group(1)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def listening(port):
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


class SmokeExamples(unittest.TestCase):
    def setup(self, kind, status="ok"):
        p = mkproj(None, git=False)
        write(p, "e2e/smoke.sh", example(kind))
        if kind == "Node":
            write(p, "src/server.js", NODE_SERVER.replace("STATUS", status))
        else:
            write(p, "src/server.py", PY_SERVER.replace("STATUS", status))
        return p

    def run_smoke(self, p, port):
        r = subprocess.run(["sh", "e2e/smoke.sh"], cwd=p, capture_output=True, text=True, env=dict(os.environ, PORT=str(port)),
                           stdin=subprocess.DEVNULL, timeout=90)
        return r.returncode, r.stdout + r.stderr

    def check(self, kind):
        port = free_port()
        code, out = self.run_smoke(self.setup(kind), port)
        self.assertEqual(code, 0, out)
        self.assertIn('"ok"', out)
        self.assertFalse(listening(port), "跑完之後服務還占著埠")
        # 把程式改壞 → 這支要失敗,而且一樣把服務關掉
        code, out = self.run_smoke(self.setup(kind, status="壞了"), port)
        self.assertEqual(code, 1, out)
        self.assertIn("回應不對", out)
        self.assertFalse(listening(port), "失敗之後服務還占著埠")
        # 程式根本起不來
        p = self.setup(kind)
        for f in ("src/server.js", "src/server.py"):
            if os.path.exists(os.path.join(p, f)):
                write(p, f, "這不是程式 (\n")
        code, out = self.run_smoke(p, port)
        self.assertEqual(code, 1, out)
        self.assertIn("服務起不來", out)
        # 埠被上次沒關掉的舊服務占著 → 失敗,不能打到舊的還說過
        old = self.setup("Python")
        stale = subprocess.Popen(["python3", "src/server.py"], cwd=old, env=dict(os.environ, PORT=str(port)), stdin=subprocess.DEVNULL)
        try:
            for _ in range(50):
                if listening(port):
                    break
                time.sleep(0.1)
            code, out = self.run_smoke(self.setup(kind, status="壞了"), port)
            self.assertEqual(code, 1, out)
            self.assertIn("已經有東西在聽", out)
            self.assertIsNone(stale.poll(), "不該把別人的服務關掉")
        finally:
            stale.kill()
            stale.wait()

    def test_python_example(self):
        self.check("Python")

    @unittest.skipUnless(shutil.which("node"), "這台沒有 node")
    def test_node_example(self):
        self.check("Node")

    @unittest.skipUnless(shutil.which("curl"), "這台沒有 curl")
    def test_examples_need_curl(self):
        self.assertTrue(shutil.which("curl"))


if __name__ == "__main__":
    unittest.main()
