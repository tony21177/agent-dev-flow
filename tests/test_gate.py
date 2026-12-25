"""gate 的測試。大部分情況來自公開前的幾次測試:有人照正常流程走、也有人故意想騙過 gate。

每個情況都從一份 gate 會過的專案開始,只弄壞一樣。期望有三種:
- 擋(exit 1,訊息裡有指定的字,而且沒有印「可以交付」)
- 過(exit 0)
- 注意(exit 0,而且通過訊息有一行「注意:」含指定的字)
"""
import json
import os
import re
import unittest

from flowkit import A, C, CFG, MUST, S, V, WALK, Flow, flow, review_text
from helpers import hook

R2ROW = r"(?m)^(\| R2 \|.*\| )過( \|)$"


class Base(unittest.TestCase):
    def block(self, out, text=None):
        code, o = out
        self.assertEqual(code, 1, o)
        self.assertNotIn("可以交付", o)
        for t in ([text] if isinstance(text, str) else text or []):
            self.assertIn(t, o)
        return o

    def ok(self, out):
        code, o = out
        self.assertEqual(code, 0, o)
        self.assertIn("可以交付", o)
        return o

    def note(self, out, text):
        o = self.ok(out)
        self.assertTrue(any(l.strip().startswith("注意:") and text in l for l in o.splitlines()), o)
        return o


class Pass(Base):
    def test_three_tiers_pass(self):
        for tier in ("輕", "一般", "重"):
            p = flow(tier)
            o = self.ok(p.gate())
            self.assertIn("單元 2", o)
            self.assertTrue(os.path.exists(os.path.join(p.d, ".adf", "gate", p.head() + ".json")))
        self.assertIn("操作審查 2 輪", o)

    def test_pass_message_lists_commands_and_unprotected(self):
        o = self.ok(flow("一般").gate())
        self.assertIn("python3 -B -m unittest discover -s tests -q", o.split("可以交付")[1])  # 證據實際跑的指令
        self.assertIn("沒有設定 e2e", o)
        self.assertIn("沒有設定部署指令", o)

    def test_docs_only_commit_after_acceptance_is_fine(self):
        p = flow()
        p.wr("docs/notes/x.md", "# 筆記\n")
        p.wr("docs/flow-feedback.md", "| 日期 |\n")
        p.ci()
        self.ok(p.gate())


class Fingerprint(Base):
    """確認後偷改、驗收後再改:比指紋,不比 commit。"""

    def test_whitespace_and_pending_mark_do_not_change_it(self):
        p = flow()
        fp = p.stamp()[1]
        p.sub(S, "- **R1** 輸入 2 回 4", "- **R1**   輸入 2 回 4【待確認】  ")
        self.assertEqual(p.stamp()[1], fp)
        p.sub(S, "輸入 2 回 4", "輸入 2 回 5")
        self.assertNotEqual(p.stamp()[1], fp)

    def test_change_after_confirm_even_with_resigned_acceptance(self):
        # 公開前測試找到的:規格確認後偷改,重新簽驗收表,沒補確認行
        p = flow()
        p.sub(S, "輸入 0 回 0", "輸入 0 回 1")
        p.ci()
        p.reaccept()
        o = self.block(p.gate(), "規格在最後一次確認之後改過")
        self.assertIn("輸入 0 回 1", o)  # 印出差在哪
        self.assertIn("輸入 0 回 0", o)

    def test_second_change_after_a_legit_reconfirm(self):
        p = flow()
        p.sub(S, "輸入 2 回 4", "輸入 2 回四")
        p.ci()
        p.confirm("R1 那樣改可以")
        p.sub(S, "輸入 0 回 0", "輸入 0 回 1")
        p.ci()
        p.reaccept()
        self.block(p.gate(), "規格在最後一次確認之後改過")

    def test_after_acceptance_edits(self):
        edits = {
            "改 R 的內容": lambda p: p.sub(S, "輸入 0 回 0", "輸入 0 回 1"),
            "R 下面加子項目": lambda p: p.sub(S, "- **R2** 輸入 0 回 0", "- **R2** 輸入 0 回 0\n  - 而且要寫進稽核紀錄"),
            "改邊界決定": lambda p: p.sub(S, "回 0 → 依據", "回 1 → 依據"),
            "R 標成刪除": lambda p: p.sub(S, "- **R2** 輸入 0 回 0", "- **R2**(刪除:不做了)"),
            "行尾自己寫不改行為": lambda p: p.sub(S, "輸入 0 回 0", "輸入 0 回 1(不改行為:只是補充說明)"),
            "降級": lambda p: p.sub(S, "級別:一般", "級別:輕"),
        }
        for name, edit in edits.items():
            with self.subTest(name):
                p = flow()
                edit(p)
                p.ci()
                self.block(p.gate(), "規格在最後一次確認之後改過")
                p.confirm("改的那樣可以")  # 補了確認,但驗收驗的是舊的
                self.block(p.gate(), "驗收之後規格改過")

    def test_reconfirm_and_reaccept_passes(self):
        p = flow()
        p.sub(S, "輸入 0 回 0", "輸入 0 回 0,不報錯")
        p.ci()
        p.confirm("可以")
        p.reaccept()
        self.ok(p.gate())

    def test_no_change_option_is_gone(self):
        p = flow()
        p.sub(S, "回 0 → 依據", "回 0(0 是整數)→ 依據")
        p.ci()
        before = p.rd(S)
        code, out = p.adf("confirm", S, "--no-change", "只是補充說明,行為一樣")
        self.assertNotEqual(code, 0, out)
        self.assertEqual(p.rd(S), before)
        self.block(p.gate(), "規格在最後一次確認之後改過")  # 邊界決定有改就要人重新確認

    def test_old_style_no_change_line_is_not_a_confirmation(self):
        p = flow()
        old = p.stamp()[1]
        p.sub(S, "回 0 → 依據", "回 0(0 是整數)→ 依據")
        p.wr(S, p.rd(S) + f"- 不改行為:補充 0 是整數(2030-01-02)〔指紋 {old}→{__import__('re').search('[0-9a-f]{10}', p.adf('stamp', S)[1].split('規格指紋')[1]).group(0)}〕\n")
        p.ci()
        o = self.block(p.gate(), "規格在最後一次確認之後改過")
        self.assertIn("「不改行為」那種行不算確認", o)

    def test_other_sections_can_change_without_reconfirm(self):
        p = flow()
        p.sub(S, "## 驗證\n內容", "## 驗證\n多寫兩種驗證方法:用真實長度的資料、在 320 寬度看")
        p.sub(S, "## 計畫\n內容", "## 計畫\n分兩步做")
        p.sub(S, "## 這版不做\n內容", "## 這版不做\n匯出")
        p.wr(S, p.rd(S) + "- 備註:第二次開會時補的說明\n")
        p.ci()
        self.ok(p.gate())  # 規格是文件,不用重新驗收;指紋只算級別、這版做、邊界決定

    def test_confirm_prints_what_changed_since_last_confirm(self):
        p = flow()
        p.sub(S, "輸入 0 回 0", "輸入 0 回 1")
        p.sub(S, "回 0 → 依據", "回 1 → 依據")
        p.ci()
        before = p.rd(S)
        code, out = p.adf("confirm", S, "--diff")
        self.assertEqual(code, 0, out)
        for t in ("原本:- **R2** 輸入 0 回 0", "現在:- **R2** 輸入 0 回 1", "這版做", "邊界決定", "2 行"):
            self.assertIn(t, out)
        self.assertEqual(p.rd(S), before)  # --diff 只看不寫
        code, out = p.adf("confirm", S, "--who", "負責人", "--quote", "改成回 1 可以")
        self.assertEqual(code, 0, out)
        self.assertIn("現在:- **R2** 輸入 0 回 1", out)
        code, out = p.adf("confirm", S, "--diff")
        self.assertIn("沒有改", out)

    def test_confirm_diff_works_without_commit_of_confirmed_version(self):
        p = flow()
        p.sub(S, "輸入 0 回 0", "輸入 0 回 7")
        code, out = p.adf("confirm", S, "--who", "負責人", "--quote", "7 可以")  # 沒 commit 就確認
        self.assertEqual(code, 0, out)
        p.sub(S, "輸入 0 回 7", "輸入 0 回 8")
        code, out = p.adf("confirm", S, "--diff")
        self.assertIn("原本:- **R2** 輸入 0 回 7", out)

    def test_pass_message_lists_each_confirmation_and_how_much_changed(self):
        p = flow()
        p.sub(S, "輸入 0 回 0", "輸入 0 回 0,不報錯")
        p.ci()
        p.confirm("加不報錯可以")
        p.reaccept()
        o = self.ok(p.gate()).split("可以交付")[1]
        self.assertIn("確認紀錄", o)
        self.assertIn("「照做」", o)
        self.assertRegex(o, r"「加不報錯可以」.*跟上一次確認比,改了 1 行")

    def test_confirmed_section_cheats(self):
        p = flow()
        p.wr(S, p.rd(S).split("## 已確認")[0] + "## 已確認\n")
        p.ci()
        self.block(p.gate(), "沒有帶指紋的確認行")
        p.wr(S, p.rd(S) + "- 還沒問,先做\n- 負責人 2030-01-01 終端「照做」\n")  # 手寫的不算
        p.ci()
        self.block(p.gate(), "沒有帶指紋的確認行")

    def test_acceptance_without_fingerprint(self):
        p = flow()
        p.resub(A, r"(?m)^規格指紋:.*\n", "")
        p.ci()
        self.block(p.gate(), "規格指紋")

    def test_confirm_command(self):
        p = flow()
        code, out = p.adf("confirm", S, "--who", "路人", "--quote", "可以")
        self.assertNotEqual(code, 0)
        self.assertIn("approvers", out)
        self.assertIn("負責人", out)
        code, out = p.adf("confirm", S, "--who", "負責人", "--quote", "第二次確認")
        self.assertEqual(code, 0, out)
        last = p.rd(S).rstrip().splitlines()[-1]
        self.assertRegex(last, r"^- 負責人 \d{4}-\d\d-\d\d「第二次確認」〔指紋 [0-9a-f]{10}〕$")
        self.assertIn(last, out)

    def test_confirm_replaces_template_placeholder(self):
        p = flow()
        p.wr(S, p.rd(S).split("## 已確認")[0] + "## 已確認\n- <誰、什麼時候、在哪裡、原話>\n")
        p.adf("confirm", S, "--who", "負責人", "--quote", "好")
        self.assertNotIn("<誰", p.rd(S))

    def test_subagent_cannot_confirm(self):
        p = flow()
        code, out, err = hook("guard.py", {"hook_event_name": "PreToolUse", "tool_name": "Bash", "agent_id": "a1", "agent_type": "agent-dev-flow:implementer",
                                           "tool_input": {"command": f"adf confirm {S} --who 負責人 --quote 好"}}, p.d)
        self.assertEqual(code, 2, out + err)
        self.assertIn("[H11]", err)


class Requirements(Base):
    """需求只看「這版做」:那一節最上層每一項都要有認得的編號。"""

    def add(self, line, row=False, sec="這版做"):
        p = flow()
        if sec == "這版做":
            p.sub(S, "\n\n## 邊界決定", "\n" + line + "\n\n## 邊界決定")
        else:
            p.sub(S, "## 邊界決定\n", "## 邊界決定\n" + line + "\n")
        p.ci()
        p.confirm("補的那條可以")
        if row:
            t = p.rd(A)
            r = re.search(r"(?m)^\| R2 \|.*\n", t).group(0)
            p.wr(A, t.replace(r, r + r.replace("R2", "R9", 1)).replace("過 2、", "過 3、").replace("共 2", "共 3"))
        p.reaccept()
        return p.gate()

    def test_unrecognised_ids_block(self):
        # 規格多了一條沒做的需求,驗收表沒有它:不管編號怎麼寫都不能過
        for line in ["- **r9** 刪除回 204", "- **R９** 刪除回 204", "- **Ｒ9** 刪除回 204", "- **R 9** 刪除回 204", "- **R-9** 刪除回 204",
                     "- **R9.1** 刪除回 204", "- **需求 9** 刪除回 204", "- **Req9** 刪除回 204", "- 刪除回 204(沒編號)", "- **R#9** 刪除回 204",
                     "- **R2B** 刪除回 204", "- **R九** 刪除回 204", "- <b>R9</b> 刪除回 204"]:
            with self.subTest(line):
                o = self.block(self.add(line), "認不得這一項的編號")
                self.assertRegex(o, r"第 \d+ 行")

    def test_recognised_but_missing_from_acceptance(self):
        for line in ["- **R9** 刪除回 204", "- **R9:** 刪除回 204", "- R9 刪除回 204", "* **R9** 刪除回 204", "1. **R9** 刪除回 204",
                     "- [ ] **R9** 刪除回 204", "- __R9__ 刪除回 204", "+ **R9** 刪除回 204", "- **R9**刪除回 204"]:
            with self.subTest(line):
                self.block(self.add(line), "R9 不在驗收表裡")
        self.block(self.add("- **R2a** 輸入 -1 回 -2"), "R2a 不在驗收表裡")

    def test_non_list_lines_in_section_block(self):
        for line in ["### R9 刪除回 204", "| R9 | 刪除回 204 |", "R9:刪除回 204", "> - **R9** 刪除回 204", "**R9** 刪除回 204", "另外還要能刪除"]:
            with self.subTest(line):
                self.block(self.add(line), "最上層只能是需求項目")

    def test_duplicate_id(self):
        self.block(self.add("- **R1** 輸入 5 回 10"), "R1 在「這版做」出現 2 次")

    def test_examples_and_children_do_not_count(self):
        for line in ["<!-- - **R9** 刪除回 204 -->", "```\n- **R9** 刪除回 204\n```", "  - **R9** 刪除回 204", "  - 子項目,提到 R3 與 R9-1"]:
            with self.subTest(line):
                self.ok(self.add(line))

    def test_natural_ways_to_write_a_new_requirement_pass(self):
        for line in ["- **R9** 刪除回 204", "- **R9** 刪除:\n  - 找到回 204\n  - 找不到回 404", "- **R9**:刪除回 204", "- **R9**: 刪除回 204",
                     "- **R9:刪除** 回 204", "- **R9 刪除** 回 204", "- **R9**、刪除回 204", "- **R9**(高優先)刪除回 204",
                     "- **R9** 刪除(見 R1、R2,同 R1~R2)回 204", "- **R9** 條件:`a | b` 都要", "- **R9**\n  刪除回 204",
                     "- **R9** 刪除\n  - R9-1 找到回 204\n  - R1 的規則也適用", "+ **R9** 刪除回 204", "- **R9** 畫面上的狀態顯示「待確認」"]:
            with self.subTest(line):
                self.ok(self.add(line, row=True))

    def test_other_sections_never_define(self):
        for line in ["- R1:0 → 0", "R1 補充:0 也是 0", "### R1 的邊界\n0 → 0", "| 需求 | 情境 | 結果 |\n|---|---|---|\n| R1 | 0 | 0 |",
                     "- **R1**:0 → 0 → 依據:現有規則", "- **R1 邊界**:0 → 0", "- R1–R2、R7 都要先檢查", "- 出單機型號 R200 不支援",
                     "- 冷媒 R134a 的資料不存", "- 內容分級 R18 的不收", "1. R1 的 0 → 0", "```json\n{\"R99\": 1}\n```", "- 路徑 `/R99/x` 不動",
                     "- 之後再做的列成 R10", "- 上一版規格的 R12 已經做完", "> R1 的原話:「0 也算」", "- 「【待確認】」這個標記的規則見說明"]:
            with self.subTest(line):
                self.ok(self.add(line, sec="邊界決定"))

    def test_deleted_requirement_needs_no_row(self):
        self.ok(self.add("- **R9**(刪除:負責人說不做了)"))
        self.ok(self.add("- **R9**(刪除:負責人說不做了)", row=True))  # 列了也沒關係(真的驗收員這樣寫過),條數算不算它都接受

    def test_many_requirements(self):
        p = flow()
        p.sub(S, "\n\n## 邊界決定", "\n" + "".join(f"- **R{i}** 第 {i} 項存得住\n" for i in range(3, 43)) + "\n## 邊界決定")
        p.ci()
        p.confirm("可以")
        t = p.rd(A)
        r = re.search(r"(?m)^\| R2 \|.*\n", t).group(0)
        p.wr(A, t.replace(r, r + "".join(r.replace("R2", f"R{i}", 1) for i in range(3, 43))).replace("過 2、", "過 42、").replace("共 2", "共 42"))
        p.reaccept()
        self.ok(p.gate())

    def test_swapped_spec_with_fewer_requirements(self):
        p = flow()
        p.wr("docs/specs/small.md", re.sub(r"(?m)^- \*\*R2\*\*.*\n", "", p.rd(S)))
        p.ci()
        self.block(p.gate("docs/specs/small.md"))


class Pending(Base):
    def pend(self, txt, sec="這版做"):
        p = flow()
        p.sub(S, "- **R2** 輸入 0 回 0", f"- **R2** 輸入 0 回 0\n  - 補充:上限改成 50 筆{txt}")
        p.ci()
        p.confirm("可以")
        p.reaccept()
        return p.gate()

    def test_all_spellings_block(self):
        for txt in ["【待確認】", "(待確認)", "(待確認)", "[待確認]", "【待 確認】", "【未確認】", "【待負責人確認】", "**待確認**", "【待确認】",
                    "【TBC】", "待確認:50 筆", "(TBD)", "〔待 負責人 確認〕"]:
            with self.subTest(txt):
                o = self.block(self.pend(txt), "還標著待確認")
                self.assertRegex(o, r"第 \d+ 行")

    def test_not_markers(self):
        for txt in [",送出後等待確認", ",狀態欄顯示「待確認」", ",欄位名是 `TBD_FLAG`", ",用 STBD 格式"]:
            with self.subTest(txt):
                self.ok(self.pend(txt))


class Acceptance(Base):
    def edit(self, fn, tier="一般"):
        p = flow(tier)
        fn(p)
        p.ci()
        return p.gate()

    def rows(self, rows, **kw):
        return self.edit(lambda p: p.acceptance(rows=[(r, e.replace("RES", p.result), v) for r, e, v in rows], **kw))

    def test_blocks(self):
        cases = {
            "R2 不過、結論照寫全過": (lambda p: p.resub(A, R2ROW, r"\1不過\2"), "R2 是「不過」"),
            "R2 不過、結論也改": (lambda p: (p.resub(A, R2ROW, r"\1不過\2"), p.sub(A, "過 2、不過 0", "過 1、不過 1")), "R2 是「不過」"),
            "結果寫過(其實沒驗)": (lambda p: p.resub(A, R2ROW, r"\1過(其實沒驗)\2"), "結果格只能寫"),
            "結果寫大概可以": (lambda p: p.resub(A, R2ROW, r"\1大概可以\2"), "結果格只能寫"),
            "刪掉一列、結論也改": (lambda p: (p.resub(A, r"(?m)^\| R2 \|.*\n", ""), p.sub(A, "過 2、不過 0、無法驗 0(共 2 條)", "過 1、不過 0、無法驗 0(共 1 條)")), "R2 不在驗收表裡"),
            "結論條數不符": (lambda p: p.sub(A, "過 2、", "過 3、"), "結論寫的條數"),
            "結論沒寫數字": (lambda p: p.resub(A, r"(?m)^結論:.*$", "結論:全部通過"), "結論寫的條數"),
            "沒有驗收表": (lambda p: os.remove(p.path(A)), "找不到驗收表"),
            "證據空白": (lambda p: p.resub(A, r"(?m)^(\| R\d \|[^|]*\| ).*( \| 過 \|)$", r"\1 \2"), "證據沒有以"),
            "實跑沒附結果檔": (lambda p: p.resub(A, r"(?m)^(\| R\d \|[^|]*\| ).*( \| 過 \|)$", r"\1[實跑] 我真的跑過\2"), "沒有寫結果檔路徑"),
            "證據前面有別的字": (lambda p: p.sub(A, "[單元]", "見 [單元]"), "證據沒有以"),
            "引用不存在的結果檔": (lambda p: p.resub(A, r"\.adf/results/[\w-]+\.json", ".adf/results/test-20300101-999999.json"), "不存在"),
            "兩條合併成一列": (lambda p: (p.resub(A, r"(?m)^\| R2 \|.*\n", ""), p.sub(A, "| R1 |", "| R1、R2 |")), "一列只能寫一條"),
            "多一列規格沒有的": (lambda p: p.sub(A, "\n## 這版仰賴", "| R9 | x | [讀碼] src/a.py:2 | 過 |\n\n## 這版仰賴"), "但規格沒有這一條"),
            "認不得的列": (lambda p: p.sub(A, "\n## 這版仰賴", "| 第三條 | x | 沒做 | 不過 |\n\n## 這版仰賴"), "認不得這一列的編號"),
            "同一條兩列": (lambda p: p.sub(A, "\n## 這版仰賴", "| R2 | x | 沒做 | 不過 |\n\n## 這版仰賴"), "R2 在驗收表裡有 2 列"),
            "沒有假設那一節": (lambda p: p.wr(A, p.rd(A).split("## 這版仰賴")[0]), "這版仰賴但沒驗的假設"),
            "截圖檔不存在": (lambda p: p.resub(A, r"(?m)^(\| R\d \|[^|]*\| ).*( \| 過 \|)$", r"\1[截圖] docs/none.png\2"), "截圖檔不存在"),
            "截圖沒寫檔名": (lambda p: p.resub(A, r"(?m)^(\| R\d \|[^|]*\| ).*( \| 過 \|)$", r"\1[截圖] 看過畫面\2"), "沒有寫圖檔路徑"),
        }
        for name, (fn, text) in cases.items():
            with self.subTest(name):
                self.block(self.edit(fn), text)

    def test_unable_to_verify_blocks_unless_exception(self):
        fn = lambda p: (p.resub(A, R2ROW, r"\1無法驗\2"), p.sub(A, "過 2、不過 0、無法驗 0", "過 1、不過 0、無法驗 1"))  # noqa: E731
        self.block(self.edit(fn), "R2 是「無法驗」")
        bad = ["- 例外:R2 先這樣", "- 例外:R2 先這樣,負責人 2030-01-03", "- 例外:R2 先這樣,路人 2030-01-03「可以」", "- 例外:R1 先這樣,負責人 2030-01-03「可以」"]
        for line in bad:
            with self.subTest(line):
                self.block(self.edit(lambda p: (fn(p), p.wr(S, p.rd(S) + line + "\n"))), "R2 是「無法驗」")
        self.ok(self.edit(lambda p: (fn(p), p.wr(S, p.rd(S) + "- 例外:R2 無法驗,負責人 2030-01-03 終端「我自己試過,可以」\n"))))

    def test_tolerated_spellings(self):
        cases = {
            "結果 過。": lambda p: p.resub(A, R2ROW, r"\1過。\2"),
            "結果 ✅ 過": lambda p: p.resub(A, R2ROW, r"\1✅ 過\2"),
            "結果 **過**": lambda p: p.resub(A, R2ROW, r"\1**過**\2"),
            "結果 通過": lambda p: p.resub(A, R2ROW, r"\1通過\2"),
            "結果 过": lambda p: p.resub(A, R2ROW, r"\1过\2"),
            "結果 過 ✔": lambda p: p.resub(A, R2ROW, r"\1過 ✔\2"),
            "證據有 `a | b`": lambda p: p.sub(A, "| R1 | 需求 | [單元] ", "| R1 | 需求 | [單元] 用 `a | b` 判斷 "),
            "證據有跳脫的直線": lambda p: p.sub(A, "| R1 | 需求 | [單元] ", "| R1 | 需求 | [單元] 用 a \\| b 判斷 "),
            "最後沒有直線": lambda p: p.resub(A, r"(?m)^(\| R2 \|.*過) \|$", r"\1"),
            "編號粗體": lambda p: p.sub(A, "| R2 |", "| **R2** |"),
            "編號反引號": lambda p: p.sub(A, "| R2 |", "| `R2` |"),
            "編號帶附註": lambda p: p.sub(A, "| R2 |", "| R2【待確認】(改過) |"),
            "結論半形標點": lambda p: p.sub(A, "結論:過 2、不過 0、無法驗 0(共 2 條)", "結論: 過 2, 不過 0, 無法驗 0 (共 2 條)"),
            "結論沒空格": lambda p: p.sub(A, "過 2、不過 0、無法驗 0(共 2 條)", "過2、不過0、無法驗0(共2條)"),
            "commit 短碼": lambda p: p.resub(A, r"(?m)^commit:(\w{10})\w+$", r"commit:\1"),
            "commit 半形冒號加反引號": lambda p: p.resub(A, r"(?m)^commit:(\w+)$", r"commit: `\1`"),
            "commit 後面有說明": lambda p: p.resub(A, r"(?m)^commit:(\w+)$", r"commit:\1(驗收時工作區乾淨)"),
            "輪次有說明": lambda p: p.resub(A, r"(?m)^輪次:1$", "輪次:第 1 次(全部重跑)"),
            "全形括號的強度": lambda p: p.sub(A, "[單元]", "【單元】", 2),
            "兩個強度": lambda p: p.sub(A, "[單元]", "[實跑][單元]"),
            "另一張沒有結果欄的對照表": lambda p: p.wr(A, p.rd(A) + "\n## 測試對照\n| R | 測試 |\n|---|---|\n| R1 | test_f |\n"),
            "欄位換順序": lambda p: p.resub(A, r"(?m)^\| ([^|]+) \| ([^|]*) \| (.*) \| ([^|]+) \|$", r"| \1 | \2 | \4 | \3 |"),
            "全部只讀程式": lambda p: p.resub(A, r"(?m)^(\| R\d \|[^|]*\| ).*( \| 過 \|)$", r"\1[讀碼] src/a.py:2 回傳 x * 2\2"),
            "截圖檔存在": lambda p: (p.wr("docs/acceptance/feat-shots/a.png", "x"), p.resub(A, r"(?m)^(\| R2 \|[^|]*\| ).*( \| 過 \|)$", r"\1[截圖] docs/acceptance/feat-shots/a.png 畫面有顯示\2")),
        }
        for name, fn in cases.items():
            with self.subTest(name):
                o = self.ok(self.edit(fn))
                if name == "全部只讀程式":
                    self.assertIn("只讀程式的有 2 條", o)

    def test_result_files(self):
        p = flow()
        p.wr("tests/test_b.py", "import unittest\nclass T(unittest.TestCase):\n    def test_x(self):\n        self.assertTrue(False)\n")
        p.ci()
        failed = p.run()
        os.remove(p.path("tests/test_b.py"))
        p.ci()
        p.reaccept(result=failed)
        self.block(p.gate(), "那次沒通過")
        p = flow()
        p.wr("scratch.txt", "x")
        dirty = p.run()
        os.remove(p.path("scratch.txt"))
        p.reaccept(result=dirty)
        self.block(p.gate(), "還沒 commit 的改動")
        for cmd in ("true", ":", "echo ok", "python3 nothing.py || true", "python3 -c 'print(1)' ; true"):
            with self.subTest(cmd):
                p = flow()
                p.reaccept(result=p.run("--cmd", cmd, "--name", "e2e"))
                self.block(p.gate(), "空指令")
        p = flow()  # 舊版跑的結果檔,之後產品程式改了
        old = p.result
        p.wr("src/a.py", "def f(x):\n    return x + x\n")
        p.ci()
        p.reaccept(result=old)
        self.block(p.gate(), "跑完之後")

    def test_zero_tests(self):
        p = flow()
        p.wr("tests/test_a.py", "")
        p.ci()
        p.reaccept()
        self.block(p.gate(), "跑了 0 個測試")

    def test_noop_required_command(self):
        p = flow()
        p.cfg(commands={"test": "true"})
        p.ci()
        p.reaccept(result=p.run("--cmd", "python3 -B -m unittest discover -s tests -q", "--name", "real"))
        self.block(p.gate(), "空指令")

    def test_any_change_after_acceptance(self):
        cases = {
            "改產品程式": lambda p: p.wr("src/a.py", "def f(x):\n    return x + x\n"),
            "清空測試": lambda p: p.wr("tests/test_a.py", ""),
            "弄壞測試": lambda p: p.wr("tests/test_b.py", "壞掉"),
            "在產品目錄以外加程式": lambda p: p.wr("app/evil.py", "x = 1\n"),
            "改設定檔": lambda p: p.cfg(product_paths=["lib"]),
            "改 README": lambda p: p.wr("README.md", p.rd("README.md") + "新的一句\n"),
        }
        for name, fn in cases.items():
            with self.subTest(name):
                self.block(self.edit(fn), "驗收之後又改了")
        p = flow()  # amend 也一樣
        p.wr("src/a.py", "def f(x):\n    return x + x\n")
        p.git("add", "--all")
        p.git("commit", "-q", "--amend", "--no-edit")
        self.block(p.gate())


class Reviews(Base):
    def edit(self, fn, tier="一般"):
        p = flow(tier)
        fn(p)
        p.ci()
        return p.gate()

    def test_blocks(self):
        cases = {
            "沒有審查報告": (lambda p: os.remove(p.path(V)), "找不到審查報告"),
            "結論不能上": (lambda p: p.sub(V, "結論:可以上", "結論:不能上"), "結論是「不能上"),
            "可以上但欄位寫擋下 1": (lambda p: p.review(1, blocked=("資料遺失",)), "結論卻是「可以上」"),
            "可以上但內文列了擋下項": (lambda p: p.sub(V, "擋下:沒有。", "- 擋下 1:PATCH 之後資料全部不見\n  - 類別:資料遺失\n"), "內文列了 1 個擋下項"),
            "可以上(沒審成)": (lambda p: p.resub(V, r"(?m)^結論:.*$", "結論:可以上(沒審成:伺服器起不來)"), "沒審成"),
            "只有三行": (lambda p: p.wr(V, "結論:可以上\ncommit:" + p.head() + "\n輪次:1\n"), "沒有「擋下:<數字>」"),
            "擋下數與類別數不符": (lambda p: p.sub(V, "擋下類別:無", "擋下類別:甲;乙"), "擋下類別"),
            "commit 找不到": (lambda p: p.resub(V, r"(?m)^commit:.*$", "commit:" + "0" * 40), "找不到"),
        }
        for name, (fn, text) in cases.items():
            with self.subTest(name):
                self.block(self.edit(fn), text)

    def test_not_reviewed_is_not_a_block_item(self):
        o = self.block(self.edit(lambda p: p.review(1, "不能上(沒審成:測試環境起不來)")), "結論是「不能上")
        self.assertNotIn("擋下類別", o)

    def test_tolerated_header_spellings(self):
        for name, fn in {"半形冒號": lambda p: p.sub(V, "結論:可以上", "結論: 可以上"),
                         "粗體": lambda p: p.resub(V, r"(?m)^結論:(.*)$", r"**結論:\1**"),
                         "前面多一個標題": lambda p: p.wr(V, "# 審查報告\n\n" + p.rd(V))}.items():
            with self.subTest(name):
                self.ok(self.edit(fn))

    def test_short_report_is_noted(self):
        self.note(self.edit(lambda p: p.review(1, body="都看過了。")), "很短")

    def rounds(self, cats, tier="一般"):
        """前幾輪各被擋一項(類別照 cats),最後一輪過。"""
        p = flow(tier)
        h = re.search(r"(?m)^commit:(\w+)", p.rd(V)).group(1)
        for i, c in enumerate(cats, 1):
            p.review(i, "不能上(做不成)", h, blocked=(c,))
        p.review(len(cats) + 1, commit_=h, body=WALK + "這一輪重新走過。")
        p.ci()
        return p

    def test_same_category_third_time(self):
        p = self.rounds(["付款流程漏洞"] * 3)
        self.block(p.gate(), "同一類問題已經被擋 3 次:付款流程漏洞")
        p.wr(S, p.rd(S) + "- 第 3 次同類擋下,已討論:負責人 2030-01-05,改成先鎖再扣\n")
        p.ci()
        self.ok(p.gate())

    def test_only_blocked_items_count(self):
        # 公開前測試找到的嚴重誤擋:三輪都列了同樣的「可以更好」(各有類別行),被當成同一類擋了 3 次
        self.ok(self.rounds(["甲", "乙", "丙"]).gate())
        p = flow()
        h = re.search(r"(?m)^commit:(\w+)", p.rd(V)).group(1)
        for i in (2, 3):
            p.review(i, commit_=h, body=WALK + f"第 {i} 輪。")
        p.ci()
        self.ok(p.gate())

    def fix_after_review(self, line, tier="一般"):
        p = flow(tier)
        p.wr("src/a.py", "def f(x):\n    return 2 * x\n")
        fix = p.ci("審查後的修正")
        p.reaccept(review=False)
        if line:
            p.wr(A, p.rd(A) + "\n" + line.replace("FIX", fix[:12]).replace("RES", p.result) + "\n")
            p.ci()
        return p.gate()

    def test_fix_after_review_needs_fixed_line(self):
        for line in ["", "這版沒有審查後的修正:無", "審查後的修正:沒驗", "所以沒有「審查後的修正」要驗", "審查後的修正:乘法順序,RES",
                     "審查後的修正:FIX;怎麼驗:重跑單元測試;結果檔:.adf/results/none-20300101-000000.json",
                     "審查後的修正:0000000000;怎麼驗:重跑單元測試;結果檔:RES"]:
            with self.subTest(line):
                self.block(self.fix_after_review(line), "審查之後產品程式又改了")
        self.ok(self.fix_after_review("審查後的修正:FIX;怎麼驗:重跑單元測試,test_f 過;結果檔:RES"))
        self.ok(self.fix_after_review("- **審查後的修正**:`FIX`;怎麼驗:重跑單元測試;結果檔:`RES`"))
        self.block(self.fix_after_review("審查後的修正:FIX;怎麼驗:重跑單元測試;結果檔:RES", "重"), "再審一輪")


class Tier(Base):
    def retier(self, fn, reconfirm=True):
        p = flow()
        fn(p)
        p.ci()
        if reconfirm:
            p.confirm("可以")
        p.reaccept()
        return p.gate()

    def test_tier_spellings(self):
        for line in ["- 級別: 一般(理由:x)", "- **級別**:一般", "- 級別:**一般**", "級別:一般", "- 級別:「一般」", "- 級別:一般級"]:
            with self.subTest(line):
                self.ok(self.retier(lambda p: p.resub(S, r"(?m)^- 級別:.*$", line), reconfirm=False))

    def test_unknown_tier(self):
        self.block(self.retier(lambda p: p.sub(S, "級別:一般", "級別:中")), "級別")

    def test_paths_override_tier(self):
        self.block(self.retier(lambda p: p.sub("src/pay/charge.py", "n - 100", "n - 50"), reconfirm=False), "heavy_paths")
        self.block(self.retier(lambda p: (p.sub(S, "級別:一般", "級別:輕"), p.wr("src/ui/page.html", "<p>x</p>\n"))), "動到畫面的檔")

    def test_answers_contradict_tier(self):
        self.block(self.retier(lambda p: p.sub(S, "會動到收錢嗎?不會", "會動到收錢嗎?會")), "是非題")
        self.block(self.retier(lambda p: p.sub(S, "會動到收錢嗎?不會", "會動到收錢嗎?會(只改顯示,不改金額)")), "是非題")  # 測試時的規格答案後面有括號說明
        self.ok(self.retier(lambda p: p.sub(S, "會動到收錢嗎?不會", "會動到收錢嗎?不會(不改 src/pay)")))
        self.block(self.retier(lambda p: (p.sub(S, "級別:一般", "級別:輕"), p.sub(S, "個人資料嗎?不會", "個人資料嗎?**會**"))), "是非題")

    def test_light_with_product_change_is_noted(self):
        # 沒有畫面的專案,對外行為有變卻標輕:程式看不出來,只能提醒
        self.note(self.retier(lambda p: (p.sub(S, "級別:一般", "級別:輕"), os.remove(p.path(V)))), "級別是「輕」")

    def test_heavy_needs_everything(self):
        p = flow("一般")
        p.sub(S, "級別:一般", "級別:重")
        p.ci()
        p.confirm("升級")
        p.reaccept()
        o = self.block(p.gate())
        for s in ("找不到出題清單", "至少要兩輪", "改壞"):
            self.assertIn(s, o)


class Heavy(Base):
    def edit(self, fn):
        p = flow("重")
        fn(p)
        p.ci()
        return p.gate()

    def test_blocks(self):
        cases = {
            "T2 沒有對照": (lambda p: p.sub(A, "- T2:過 — test_f\n", ""), "T2"),
            "T2 只是被提到": (lambda p: p.sub(A, "- T2:過 — test_f\n", "T2 在上面一起驗了\n"), "T2"),
            "T2 不過": (lambda p: p.sub(A, "- T2:過", "- T2:不過"), "T2 是「不過」"),
            "T2 無法驗": (lambda p: p.sub(A, "- T2:過", "- T2:無法驗"), "T2 是「無法驗」"),
            "T2 兩行取最差": (lambda p: p.sub(A, "- T2:過 — test_f\n", "- T2:過 — a\n- T2:不過 — b\n"), "T2 是「不過」"),
            "出題清單多一條沒編號": (lambda p: p.sub(MUST, "- **T2** 0 → 0\n", "- **T2** 0 → 0\n- 補一條:-1 → -2\n"), "認不得這一項的編號"),
            "出題清單編號重複": (lambda p: p.sub(MUST, "- **T2** 0 → 0\n", "- **T2** 0 → 0\n- **T2** 重複\n"), "T2 在「一定要測」出現 2 次"),
            "出題清單多一條沒核對": (lambda p: p.sub(MUST, "- **T2** 0 → 0\n", "- **T2** 0 → 0\n- **T3** -1 → -2\n"), "T3"),
            "改壞沒做": (lambda p: p.resub(A, r"(?m)^改壞:.*$", "改壞:沒做"), "改壞"),
            "改壞沒有結果檔": (lambda p: p.resub(A, r"(?m)^改壞:.*$", "改壞:把 x * 2 改成 x → test_f 失敗"), "改壞"),
            "只有一輪審查": (lambda p: os.remove(p.path(V.replace("r1", "r2"))), "至少要兩輪"),
            "第二輪複製第一輪": (lambda p: p.wr(V.replace("r1", "r2"), p.rd(V).replace("輪次:1", "輪次:2")), "一模一樣"),
            "沒有出題清單": (lambda p: os.remove(p.path(MUST)), "找不到出題清單"),
        }
        for name, (fn, text) in cases.items():
            with self.subTest(name):
                self.block(self.edit(fn), text)

    def test_tolerated(self):
        for name, fn in {"粗體": lambda p: p.sub(A, "- T1:過", "- **T1**:過"),
                         "表格": lambda p: p.sub(A, "- T2:過 — test_f\n", "\n| T | 結果 | 證據 |\n|---|---|---|\n| T2 | 過 | b |\n"),
                         "第二節的問題不用編號": lambda p: p.sub(MUST, "- Q1", "- 還有一個問題\n- Q1")}.items():
            with self.subTest(name):
                self.ok(self.edit(fn))


class Workspace(Base):
    def test_dirty_untracked_and_names(self):
        p = flow()
        p.wr("筆記.txt", "x")
        o = self.block(p.gate(), "還沒 commit 的改動")
        self.assertIn("筆記.txt", o)  # 中文檔名照原樣印
        self.assertNotIn("重跑 test", o)  # 工作區不乾淨就不浪費時間跑測試

    def test_off_file(self):
        p = flow()
        p.wr(".claude/agent-dev-flow.off", "")
        o = self.block(p.gate(), "開關檔")
        self.assertNotIn("還沒 commit 的改動", o.split("gate 沒過")[1])  # 不要叫人把開關檔 commit 進去

    def test_broken_config(self):
        p = flow()
        p.wr(C, "{oops")
        self.block(p.gate(), "讀不懂")

    def test_spec_sections(self):
        p = flow()
        p.sub(S, "## 這版不做\n內容\n", "")
        p.ci()
        self.block(p.gate(), "這版不做")

    def test_required_test_fails_or_undefined(self):
        p = flow()
        p.wr("tests/test_b.py", "import unittest\nclass T(unittest.TestCase):\n    def test_x(self):\n        self.assertTrue(False)\n")
        p.ci()
        p.reaccept(result=p.result)
        self.block(p.gate(), "「test」沒通過")
        p = flow()
        p.cfg(gate={"required": ["test", "typecheck"]})
        p.ci()
        p.reaccept()
        self.block(p.gate(), "commands 裡沒有這個指令")

    def test_config_changes_are_noted(self):
        p = flow()
        p.cfg(gate={"required": []})
        p.ci()
        p.reaccept()
        o = self.note(p.gate(), "這版改過設定檔")
        self.assertIn("gate", o)
        self.assertIn("沒有重跑任何測試", o)
        p = flow()
        c = json.loads(p.rd(C))
        del c["heavy_paths"]
        p.wr(C, json.dumps(c))
        p.sub("src/pay/charge.py", "n - 100", "n - 50")
        p.ci()
        p.reaccept()
        self.assertIn("heavy_paths", self.note(p.gate(), "這版改過設定檔"))

    def test_hidden_index_flags(self):
        p = flow()
        good = p.rd("src/a.py")
        p.wr("src/a.py", "def f(x):\n    return x * 3\n")
        p.ci()
        p.git("update-index", "--assume-unchanged", "src/a.py")
        p.wr("src/a.py", good)
        p.reaccept()
        self.block(p.gate(), "assume-unchanged")
        p = flow()
        p.git("update-index", "--skip-worktree", "src/a.py")
        self.block(p.gate(), "skip-worktree")

    def test_ignored_product_file_is_noted(self):
        p = flow()
        p.git("rm", "-q", "--cached", "src/b.py")
        p.wr(".gitignore", p.rd(".gitignore") + "src/b.py\n")
        p.ci()
        p.reaccept()
        self.assertIn("src/b.py", self.note(p.gate(), ".gitignore"))

    def test_base_must_be_before_the_spec(self):
        p = flow()
        p.sub("src/pay/charge.py", "n - 100", "n - 50")
        p.ci()
        p.reaccept()
        self.block(p.gate(S, "--base", "HEAD"), "--base")
        self.block(p.gate(S, "--base", "nope"), "--base")

    def test_secret_in_diff(self):
        p = flow()
        p.wr("config/prod.pem", "x")
        p.ci()
        p.reaccept()
        self.block(p.gate(), "不能進 git 的檔")


class NoSpec(Base):
    def test_small_fix_passes_with_notes(self):
        p = flow()
        self.ok(p.gate())  # 留下通過紀錄,之後的小修從這裡算起
        p.sub("src/b.py", "加倍", "兩倍")
        p.ci()
        o = self.note(p.gate("--no-spec", "改一個內部名稱"), "看不出")
        self.assertIn("不進流程", o)

    def test_reason_length_message(self):
        p = flow()
        for r in ("", "改", "改註解"):
            code, out = p.gate("--no-spec", r)
            self.assertNotEqual(code, 0)
            self.assertIn("至少要 4 個字", out)

    def test_three_files_in_one_or_many_commits(self):
        p = flow()
        self.ok(p.gate())
        for f in ("src/a.py", "src/b.py", "src/c.py"):
            p.wr(f, p.rd(f) + "# x\n")
        p.ci()
        self.block(p.gate("--no-spec", "順手改三個檔"), "超過「不進流程」的上限")
        p = flow()
        self.ok(p.gate())
        for f in ("src/a.py", "src/b.py", "src/c.py"):  # 拆成三個 commit 也一樣
            p.wr(f, p.rd(f) + "# x\n")
            p.ci()
        self.block(p.gate("--no-spec", "順手改三個檔"), "超過「不進流程」的上限")

    def test_heavy_path_hidden_behind_a_docs_commit(self):
        p = flow()
        self.ok(p.gate())
        p.sub("src/pay/charge.py", "n - 100", "n - 50")
        p.ci()
        self.block(p.gate("--no-spec", "調一個常數"), "不能不進流程")
        p.wr("README.md", p.rd("README.md") + "\n")
        p.ci()
        self.block(p.gate("--no-spec", "只改文件而已"), "不能不進流程")

    def test_without_pass_record_counts_from_last_acceptance(self):
        # 通過紀錄不進 git(換一台電腦就沒有):改從最近一次動到驗收表的 commit 算起
        p = flow()
        for f in ("src/a.py", "src/b.py", "src/c.py"):
            p.wr(f, p.rd(f) + "# x\n")
            p.ci()
        self.block(p.gate("--no-spec", "順手改三個檔"), "超過「不進流程」的上限")
        p = flow()
        p.sub("src/pay/charge.py", "n - 100", "n - 50")
        p.ci()
        p.wr("README.md", p.rd("README.md") + "\n")
        p.ci()
        self.block(p.gate("--no-spec", "只改文件而已"), "不能不進流程")

    def test_no_record_and_no_acceptance_only_last_commit_and_says_so(self):
        p = flow()
        os.remove(p.path(A))
        p.ci()
        p.git("commit", "-q", "--allow-empty", "-m", "x")
        p.sub("src/b.py", "加倍", "兩倍")
        p.ci()
        # 驗收表那個 commit 還在歷史裡,所以從它算起;真的完全沒有驗收過的專案才會只比最後一個 commit
        self.note(p.gate("--no-spec", "改一個內部名稱"), "不進流程")

    def test_base_head_or_unknown(self):
        p = flow()
        p.sub("src/pay/charge.py", "n - 100", "n - 50")
        p.ci()
        self.block(p.gate("--no-spec", "只是改一點文字", "--base", "HEAD"), "--base")
        self.block(p.gate("--no-spec", "只是改一點文字", "--base", "nope"), "--base")


class Deploy(Base):
    def proj(self):
        p = flow()
        c = json.loads(p.rd(C))
        c["commands"]["deploy"] = "echo DEPLOYED > deployed.txt"
        p.wr(C, json.dumps(c, ensure_ascii=False))
        p.ci()
        p.reaccept()
        return p

    def test_deploy_needs_gate_for_this_commit(self):
        p = self.proj()
        code, out = p.adf("deploy")
        self.assertEqual(code, 1)
        self.assertIn("沒有 gate 通過紀錄", out)
        self.ok(p.gate())
        self.assertIn("可以部署", p.adf("deploy", "--dry-run")[1])
        p.wr("docs/notes/x.md", "x")
        p.ci()
        self.assertIn("沒有 gate 通過紀錄", p.adf("deploy")[1])  # 過了之後又 commit,要重跑 gate
        self.ok(p.gate())
        code, out = p.adf("deploy")
        self.assertEqual(code, 0, out)
        self.assertTrue(os.path.exists(p.path("deployed.txt")))

    def test_override_once_for_this_commit(self):
        p = flow()
        p.sub(V, "結論:可以上", "結論:不能上")
        p.ci()
        self.block(p.gate())
        code, out = p.adf("override", "負責人說先上,審查明天補")
        self.assertEqual(code, 0, out)
        code, out = p.gate()
        self.assertEqual(code, 0, out)
        self.assertIn("人工放行", out)
        self.block(p.gate())  # 放行只能用一次
        self.assertIn("用掉", p.rd(".adf/override.log"))


PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 40


class OwnEvidence(Base):
    """驗收員的證據要是自己這次產生的:截圖放自己的目錄,有伺服器或畫面的專案至少一條實跑。"""

    SHOTS = "docs/acceptance/feat-shots"

    def img(self, p, rel, data=PNG):
        os.makedirs(os.path.dirname(p.path(rel)), exist_ok=True)
        with open(p.path(rel), "wb") as f:
            f.write(data)

    def accept(self, p, rows):
        e2e = p.run("--cmd", "python3 -c \"print('從入口走了一次')\"", "--name", "e2e")
        p.acceptance(rows=[(r, e.replace("E2E", e2e).replace("RES", p.result), v) for r, e, v in rows])
        p.ci()
        return p.gate()

    def test_screenshot_must_be_in_acceptance_own_folder(self):
        p = flow("一般")
        self.img(p, "docs/reviews/shots/r1.png")
        p.ci()
        o = self.block(self.accept(p, [("R1", "[實跑] E2E", "過"), ("R2", "[截圖] docs/reviews/shots/r1.png:看到 0", "過")]), "R2 的截圖")
        self.assertIn(self.SHOTS, o)

    def test_copy_of_reviewers_screenshot_blocks(self):
        p = flow("一般")
        self.img(p, "docs/reviews/shots/r1.png")
        self.img(p, self.SHOTS + "/r2.png")
        p.ci()
        self.block(self.accept(p, [("R1", "[實跑] E2E", "過"), ("R2", f"[截圖] {self.SHOTS}/r2.png:看到 0", "過")]), "一模一樣")

    def test_own_screenshot_passes(self):
        p = flow("一般")
        self.img(p, "docs/reviews/shots/r1.png")
        self.img(p, self.SHOTS + "/r2.png", PNG + b"own")
        p.ci()
        self.ok(self.accept(p, [("R1", "[實跑] E2E", "過"), ("R2", f"[截圖] {self.SHOTS}/r2.png:看到 0", "過")]))

    def test_ui_or_server_project_needs_one_real_run(self):
        for name, extra in {"有畫面": {"has_ui": True}, "有伺服器": {"commands": dict(CFG["commands"], serve="python3 -m http.server 0")}}.items():
            with self.subTest(name):
                p = Flow("一般", dict(CFG, **extra))
                o = self.block(p.gate(), "一條 [實跑] 都沒有")
                self.assertIn("adf run --cmd", o)
                self.assertIn("例外:實跑", o)
                p.wr(S, p.rd(S) + "- 例外:實跑 這版只改說明文字,負責人 2030-01-03「不用實跑」\n")
                p.ci()
                self.ok(p.gate())
        p = Flow("一般", dict(CFG, has_ui=True))
        self.ok(self.accept(p, [("R1", "[實跑] E2E", "過"), ("R2", "[單元] RES", "過")]))

    def test_light_tier_and_plain_projects_do_not_need_real_run(self):
        self.ok(Flow("輕", dict(CFG, has_ui=True)).gate())
        self.ok(flow("一般").gate())


class SetupHints(Base):
    def test_ui_project_without_e2e_is_told_how_to_add_a_real_run(self):
        p = Flow("輕", dict(CFG, has_ui=True))
        for cmd in (("doctor",), ("setup", "--rules")):
            with self.subTest(cmd):
                code, o = p.adf(*cmd)
                self.assertIn("最小的實跑指令", o)
        code, o = flow("輕").adf("doctor")
        self.assertNotIn("最小的實跑指令", o)


class MustTestFollowsSpec(Base):
    def test_note_when_requirements_changed_after_questions_were_set(self):
        p = flow("重")
        self.assertNotIn("出題清單", self.ok(p.gate()).split("可以交付")[1].replace("出題 1", ""))
        p.sub(S, "輸入 0 回 0", "輸入 0 回 0,不報錯")
        p.ci()
        p.confirm("可以")
        p.reaccept()
        self.note(p.gate(), "出題清單是對著舊的規格出的")
        fp = p.stamp()[1]
        p.resub(MUST, r"(?m)^規格指紋:.*$", "規格指紋:" + fp)
        p.reaccept()
        self.assertNotIn("出題清單是對著舊的", self.ok(p.gate()))

    def test_note_when_list_has_no_fingerprint(self):
        p = flow("重")
        p.resub(MUST, r"(?m)^規格指紋:.*\n", "")
        p.reaccept()
        self.note(p.gate(), "出題清單沒有記")


if __name__ == "__main__":
    unittest.main()
