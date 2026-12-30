import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "core"))
import agentbus
import config


class SessionKeyTest(unittest.TestCase):
    """同一项目给同一个队员派活，换主位窗口也接着上次的会话；飞书话题、聊天室还是各续各的。"""

    def test_project_level_key(self):
        self.assertEqual(agentbus.sess_key("gemini", "e902f251-806f"), "gemini")
        self.assertEqual(agentbus.sess_key("gemini", ""), "gemini")
        self.assertEqual(agentbus.sess_key("zcode", "chat-大厅"), "zcode@chat-大厅")
        self.assertEqual(agentbus.sess_key("gemini", "fs-123456789"), "gemini@fs-123456789")



class SessionChoiceTest(unittest.TestCase):
    """派活接着哪个会话——同批次同岗位接着上次的；换批次、换岗位、会话太长就开新的，并列出能接的旧会话。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "台账").mkdir()
        (self.root / "项目.json").write_text(json.dumps({"会话记录": "台账/会话记录.json"}), "utf-8")
        import sessions_log
        self.s = sessions_log
        self.s.note_worker(self.root, None, "gemini", "S1", "批次A", "文案", "claude", "写 26–29 文案", "runs/1.md", {"input": 100000})
        self.s.note_worker(self.root, None, "gemini", "S1", "批次A", "文案", "claude", "改 29 正文", "runs/2.md", {"input": 200000})

    def tearDown(self):
        self.tmp.cleanup()

    def test_same_batch_and_tag_continues(self):
        sid, why, alts = self.s.choose(self.root, None, "gemini", "批次A", "文案")
        self.assertEqual(sid, "S1")
        self.assertIn("已接 2 单", why)

    def test_new_batch_opens_new_and_offers_old(self):
        sid, why, alts = self.s.choose(self.root, None, "gemini", "批次B", "文案")
        self.assertIsNone(sid)
        self.assertIn("批次A", why)
        self.assertEqual([x["会话"] for x in alts], ["S1"])  # 同岗位的旧会话列出来，派活的人可以 --session S1

    def test_other_tag_or_long_session_opens_new(self):
        self.assertIsNone(self.s.choose(self.root, None, "gemini", "批次A", "剪辑")[0])
        for i in range(14):
            self.s.note_worker(self.root, None, "gemini", "S1", "批次A", "文案", "claude", f"改第 {i} 条", "", {"input": 100000})
        sid, why, _ = self.s.choose(self.root, None, "gemini", "批次A", "文案")
        self.assertIsNone(sid)
        self.assertIn("很长", why)

    def test_record_lives_in_project(self):
        d = json.loads((self.root / "台账" / "会话记录.json").read_text("utf-8"))
        self.assertEqual(d["队员"][0]["单数"], 2)
        self.assertIn("S1", (self.root / "台账" / "会话记录.md").read_text("utf-8"))
        self.assertIn("队员 gemini 最近的会话", self.s.brief(self.root))


class BoardHookTest(unittest.TestCase):
    """协作板：钩子每一步只在板子文件变过时才去问项目脚本，有新消息才输出。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.root = t / "proj"
        (self.root / "工具").mkdir(parents=True)
        (self.root / "台账" / "协作").mkdir(parents=True)
        (self.root / "工具" / "板.py").write_text(
            "import sys,json,os\nlog=os.path.join(os.path.dirname(__file__),'calls.log')\nopen(log,'a').write(json.dumps(sys.argv[1:],ensure_ascii=False)+'\\n')\n"
            "print('[协作板] 反重力：第 1 条改好了' if sys.argv[1]=='新消息' else '')\n", "utf-8")
        m = {"协作板": "台账/协作", "协作新消息": ["工具/板.py", "新消息", "--谁", "{agent}"], "协作记主人": ["工具/板.py", "记主人", "{text}", "--对", "{agent}"]}
        (self.root / "项目.json").write_text(json.dumps(m, ensure_ascii=False), "utf-8")
        self.p = patch.object(agentbus, "BOARD_SEEN", t / "seen.json")
        self.p.start()

    def tearDown(self):
        self.p.stop()
        self.tmp.cleanup()

    def calls(self):
        f = self.root / "工具" / "calls.log"
        return [json.loads(x) for x in f.read_text("utf-8").splitlines()] if f.exists() else []

    def test_news_only_when_board_changed(self):
        self.assertEqual(agentbus.board_news("claude", str(self.root / "工具")), "")  # 还没有板：不跑脚本
        self.assertEqual(self.calls(), [])
        (self.root / "台账" / "协作" / "文案.jsonl").write_text("{}\n", "utf-8")
        self.assertIn("第 1 条改好了", agentbus.board_news("claude", str(self.root)))
        self.assertEqual(agentbus.board_news("claude", str(self.root)), "")  # 板子没再变：不再跑
        self.assertEqual(len(self.calls()), 1)
        agentbus.board_news("gemini", str(self.root), "别用网络梗")
        self.assertEqual(self.calls()[1], ["记主人", "别用网络梗", "--对", "gemini"])

    def test_tool_event_output_formats(self):
        out = json.loads(agentbus.hook_output("claude", "tool", "x"))
        self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "PostToolUse")
        self.assertIn("injectSteps", json.loads(agentbus.hook_output("gemini", "prompt", "x")))
        self.assertEqual(agentbus.board_news("claude", "/"), "")  # 不在项目里：什么都不做


if __name__ == "__main__":
    unittest.main()


class LeadNewsTest(unittest.TestCase):
    """主位窗口开着时：主人新记的台账条目下一步就送进去；第一次来只记现状。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.root = t / "proj"
        (self.root / "台账").mkdir(parents=True)
        (self.root / "项目.json").write_text(json.dumps({"台账": "台账/需求台账.json"}, ensure_ascii=False), "utf-8")
        self.led([{"id": "Q1", "内容": "旧要求", "批次": "", "类型": "新增", "状态": "生效"}])
        (self.root / "工具").mkdir()
        (self.root / "工具" / "批次.py").write_text("import json; print(json.dumps(['示例活动-12.08-12.12', 'B1']))", "utf-8")
        m = json.loads((self.root / "项目.json").read_text("utf-8")); m["批次们"] = ["工具/批次.py"]
        (self.root / "项目.json").write_text(json.dumps(m, ensure_ascii=False), "utf-8")
        self.ps = [patch.object(agentbus, "LEAD_SEEN", t / "lead_seen.json"), patch.object(agentbus, "WINDOWS", t / "windows.json"),
                   patch.object(agentbus, "BATCH_NAMES", t / "batch_names.json")]
        for x in self.ps:
            x.start()

    def tearDown(self):
        for x in self.ps:
            x.stop()
        self.tmp.cleanup()

    def led(self, items):
        (self.root / "台账" / "需求台账.json").write_text(json.dumps({"原话": [], "条目": items}, ensure_ascii=False), "utf-8")
        os.utime(self.root / "台账" / "需求台账.json", (time.time() + len(items), time.time() + len(items)))

    def test_new_items_only(self):
        self.assertEqual(agentbus.lead_news("claude", "s1", str(self.root)), "")  # 第一次：只记现状
        self.assertEqual(agentbus.lead_news("claude", "s1", str(self.root)), "")  # 没变
        self.led([{"id": "Q1", "内容": "旧要求", "批次": "", "类型": "新增", "状态": "生效"},
                  {"id": "Q2", "内容": "标题不出现打电话", "批次": "B1", "类型": "新增", "状态": "生效"},
                  {"id": "Q3", "内容": "别的批次的事", "批次": "示例活动-12.08-12.12", "类型": "新增", "状态": "生效"},
                  {"id": "Q4", "内容": "项目整体的新规矩", "批次": "", "类型": "经验", "状态": "生效"}])
        agentbus.note_batches("s1", str(self.root), '{"command": "agentbus ask --batch B1 ..."}')  # 这个窗口只碰过 B1
        out = agentbus.lead_news("claude", "s1", str(self.root))
        self.assertIn("Q2", out); self.assertIn("Q4", out); self.assertNotIn("Q1 ", out)
        self.assertNotIn("Q3", out)  # 别的批次的条目不推
        self.assertEqual(agentbus.lead_news("claude", "s1", str(self.root)), "")
        agentbus.note_batches("s1", str(self.root), "示例活动那批 23 号怎么样了", loose=True)  # 主人说简称也算
        self.assertIn("示例活动-12.08-12.12", agentbus.load_json(agentbus.WINDOWS, {})["s1"]["批次"])
        self.assertEqual(agentbus.lead_news("claude", "s2", str(self.root)), "")  # 另一个窗口第一次来：不送
        self.assertEqual(agentbus.lead_news("claude", "", str(self.root)), "")  # 没会话号：不管


class LongWindowTest(unittest.TestCase):
    def test_tip_at_thresholds(self):
        with tempfile.TemporaryDirectory() as t, patch.object(agentbus, "WINDOWS", Path(t) / "w.json"):
            tips = [agentbus.long_window_tip("s") for _ in range(260)]
            self.assertEqual([i + 1 for i, x in enumerate(tips) if x], [150, 250])
