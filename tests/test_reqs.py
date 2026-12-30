import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "core"))
import config
import jobs
import reqs


class ReqsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.root, self.bus, self.home = t / "proj", t / "proj" / "bus", t / "home"
        (self.root / "工具").mkdir(parents=True)
        (self.home / "running").mkdir(parents=True)
        (self.root / "工具" / "钩子.py").write_text(
            "import sys,json\nopen(sys.argv[0]+'.log','a').write(json.dumps(sys.argv[1:],ensure_ascii=False)+'\\n')\nprint('首件已重置')\n", "utf-8")
        projects = {"测试": {"root": str(self.root), "bus": str(self.bus), "batch": "批次A",
                             "on_requirement": ["工具/钩子.py", "首件", "{批次}", "--重置", "{原因}"]}}
        (t / "projects.json").write_text(json.dumps(projects, ensure_ascii=False), "utf-8")
        self.patches = [patch.object(config, "PROJECTS", t / "projects.json"), patch.object(reqs, "HOME", self.home)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def hook_calls(self):
        f = self.root / "工具" / "钩子.py.log"
        return [json.loads(x) for x in f.read_text("utf-8").splitlines()] if f.exists() else []

    def test_record_split_and_prompt(self):
        rid = reqs.record("录屏要带上产品标志，别从任务卡片进", "飞书群", "批次A", "测试")
        self.assertEqual(reqs.pending("测试")[0][0]["id"], rid)
        made, live, notices = reqs.add_items(rid, [{"内容": "录屏全程能看到产品标志", "类型": "新增", "检查项": "成片每个镜头都能看到产品标志"}], "测试")
        self.assertEqual((made[0]["id"], made[0]["批次"], made[0]["状态"]), ("Q1", "批次A", "生效"))
        self.assertEqual(reqs.pending("测试")[0], [])
        block = reqs.prompt_block("批次A", "测试")
        self.assertIn("Q1 录屏全程能看到产品标志（检查：成片每个镜头都能看到产品标志）", block)
        self.assertNotIn("别从任务卡片进", block)  # 原话留在台账里，不附进任务书
        self.assertIn("原话在项目的需求台账里", block)
        self.assertEqual(reqs.prompt_block("批次B", "测试"), "")  # 别的批次不带
        self.assertEqual(self.hook_calls()[0][:3], ["首件", "批次A", "--重置"])
        self.assertTrue(any("需求变更脚本" in n for n in notices))

    def test_modify_retires_old_and_conflict_waits(self):
        r1 = reqs.record("片长 20 秒左右", "微信", "批次A", "测试")
        reqs.add_items(r1, [{"内容": "成片 20 秒左右", "类型": "新增"}], "测试")
        r2 = reqs.record("改成 30 秒", "电话", "批次A", "测试")
        reqs.add_items(r2, [{"内容": "成片 30 秒左右", "类型": "修改", "替代": ["Q1"]}], "测试")
        self.assertEqual([r["id"] for r in reqs.effective("批次A", "测试")], ["Q2"])
        r3 = reqs.record("还是短点好", "微信", "批次A", "测试")
        made, live, _ = reqs.add_items(r3, [{"内容": "成片 15 秒以内", "类型": "矛盾", "替代": ["Q2"]}], "测试")
        self.assertEqual((made[0]["状态"], live), ("待确认", []))
        self.assertEqual([r["id"] for r in reqs.effective("批次A", "测试")], ["Q2"])  # 没确认前旧的照常生效
        reqs.set_status("Q3", "生效", "主人拍板", "测试")
        self.assertEqual([r["id"] for r in reqs.effective("批次A", "测试")], ["Q3"])

    def test_clarification_does_not_reset_first_article(self):
        rid = reqs.record("头像就是右上角那个圆的", "聊天", "批次A", "测试")
        reqs.add_items(rid, [{"内容": "头像指右上角圆形产品标志", "类型": "澄清"}], "测试")
        self.assertEqual(self.hook_calls(), [])

    def test_running_jobs_of_the_batch_get_a_note(self):
        rec = {"id": "x1", "agent": "codex", "project": "测试", "batch": "批次A", "title": "录 18 号", "run": "r1"}
        (self.home / "running" / "r1.json").write_text(json.dumps(rec), "utf-8")
        other = dict(rec, batch="批次B", run="r2")
        (self.home / "running" / "r2.json").write_text(json.dumps(other), "utf-8")
        notes = []
        with patch.object(jobs, "add_note", lambda r, text, interrupt=False: notes.append((r["batch"], text))):
            rid = reqs.record("录屏带头像", "飞书群", "批次A", "测试")
            _, _, notices = reqs.add_items(rid, [{"内容": "录屏带头像", "类型": "新增"}], "测试")
        self.assertEqual([b for b, _ in notes], ["批次A"])
        self.assertIn("录屏带头像", notes[0][1])
        self.assertTrue(any("已通知在跑的单子" in n for n in notices))


if __name__ == "__main__":
    unittest.main()
