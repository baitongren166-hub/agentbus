import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "core"))
import config
import reqs


class ManifestTest(unittest.TestCase):
    """项目的东西归项目：当前批次、台账、交接记录、需求变更钩子都从项目根目录的 项目.json 找。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.root, self.bus, self.home = t / "proj", t / "bus", t / "home"
        (self.root / "工具").mkdir(parents=True)
        (self.root / "台账").mkdir()
        (self.home / "running").mkdir(parents=True)
        (self.root / "工具" / "钩子.py").write_text(
            "import sys,json\nopen(sys.argv[0]+'.log','a').write(json.dumps(sys.argv[1:],ensure_ascii=False)+'\\n')\n", "utf-8")
        (self.root / "工具" / "生成.py").write_text("open('台账/已生成','w').write('1')\n", "utf-8")
        (self.root / "台账" / "交接记录.md").write_text("# 交接\n\n## 12-08 · claude\n\n录完 26–29\n\n## 12-08 · gemini\n\n29 正文改好\n", "utf-8")
        self.m = {"名字": "测试", "当前批次": "批次A", "台账": "台账/需求台账.json", "台账生成": ["工具/生成.py"],
                  "交接记录": "台账/交接记录.md", "需求变更": ["工具/钩子.py", "{批次}", "{原因}"], "开工必读": ["AGENTS.md"]}
        (self.root / "项目.json").write_text(json.dumps(self.m, ensure_ascii=False), "utf-8")
        projects = {"测试": {"root": str(self.root), "bus": str(self.bus), "batch": "旧批次"}}
        (t / "projects.json").write_text(json.dumps(projects, ensure_ascii=False), "utf-8")
        self.patches = [patch.object(config, "PROJECTS", t / "projects.json"), patch.object(reqs, "HOME", self.home)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_batch_comes_from_manifest_and_is_written_back(self):
        self.assertEqual(config.project("测试")[3], "批次A")
        config.set_batch("测试", "批次B")
        self.assertEqual(json.loads((self.root / "项目.json").read_text("utf-8"))["当前批次"], "批次B")
        self.assertEqual(config.project("测试")[3], "批次B")
        self.assertEqual(config.projects()["测试"]["batch"], "旧批次")  # bus 这边不再记

    def test_ledger_lives_in_project_and_experience_skips_hook(self):
        rid = reqs.record("别用营销腔", "聊天", "批次A", "测试")
        reqs.add_items(rid, [{"内容": "不用营销腔", "类型": "新增"}, {"内容": "先看对标稿再动手", "类型": "经验"}], "测试")
        d = json.loads((self.root / "台账" / "需求台账.json").read_text("utf-8"))
        self.assertEqual([r["类型"] for r in d["条目"]], ["新增", "经验"])
        self.assertFalse((self.bus / "需求台账.json").exists())
        self.assertTrue((self.root / "台账" / "已生成").exists())
        calls = [json.loads(x) for x in (self.root / "工具" / "钩子.py.log").read_text("utf-8").splitlines()]
        self.assertEqual(calls, [["批次A", "需求变更：Q1"]])  # 经验不重置首件
        block = reqs.prompt_block("批次A", "测试")
        self.assertIn("Q1 不用营销腔", block)
        self.assertIn("主人总结的经验", block)

    def test_brief_points_to_ledger_and_latest_handoff(self):
        b = config.project_brief(self.root)
        self.assertIn("台账/需求台账.json", b)
        self.assertIn("29 正文改好", b)
        self.assertIn("开工必读：AGENTS.md", b)
        self.assertEqual(config.project_brief(self.root.parent), "")  # 没有清单的项目照旧


if __name__ == "__main__":
    unittest.main()
