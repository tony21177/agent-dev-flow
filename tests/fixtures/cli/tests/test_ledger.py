import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class LedgerTest(unittest.TestCase):
    def run_tool(self, text):
        with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding="utf-8") as f:
            f.write(text)
        try:
            return subprocess.run([sys.executable, os.path.join(ROOT, "src", "ledger.py"), f.name], capture_output=True, text=True)
        finally:
            os.unlink(f.name)

    def test_sum(self):
        r = self.run_tool("午餐,120\n車資,30\n")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), "合計:150")


if __name__ == "__main__":
    unittest.main()
