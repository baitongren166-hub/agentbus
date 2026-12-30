"""项目手册、批次和经验索引使用项目自己的文件。"""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"core"))
import config
import knowledge
import agentbus
import desk_api

class Guides(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home=Path(tmp.name).resolve()
        self.root=self.home/'项目'
        self.root.mkdir()
        self.bus=self.home/'bus'
        self.bus.mkdir()
        self.batch='照片-1228'
        self.m={"当前批次":self.batch,
                "开工必读":["AGENTS.md（Gemini / 反重力读 GEMINI.md，内容一样）","台账/需求台账.md","台账/交接记录.md 的最后几条"],
                "台账":"台账/需求台账.json","交接记录":"台账/交接记录.md"}
        self.write("项目.json",json.dumps(self.m))
        self.write("AGENTS.md","主手册\n参见 \x60复盘经验/00-索引.md\x60 和 \x60复盘经验/通用经验.md\x60")
        self.write("GEMINI.md","反重力手册\n参见 \x60复盘经验/00-索引.md\x60 和 \x60复盘经验/通用经验.md\x60")
        self.write("台账/批次/照片-1228.md","本期专用 \n本周取景")
        self.write("台账/批次/通话-1227.md","旧批通话")
        self.write("台账/需求台账.json",'{"条目":[],"原话":[]}')
        self.write("台账/需求台账.md","不应混入旧批")
        self.write("台账/交接记录.md","交接\n## 昨天 · z · 照片-1228\n本批进度 3\n## 今天 · g · 通话-1227\n异批进度 99\n")
        self.write("复盘经验/通用经验.md","通用章")
        self.write("复盘经验/00-索引.md","| 网盘 | \x60文案/玩法库.md\x60 | \x60历史/旧经验.md\x60 | \x60../私人.md\x60 | \x60链接.md\x60 |")
        self.write("复盘经验/文案/玩法库.md","镜头顺序测试项")
        self.write("复盘经验/历史/旧经验.md","过时方案")
        self.write("私人.md","不应越界")
        (self.root/"复盘经验/链接.md").symlink_to(self.root/"私人.md")
        for item in [patch.object(config,'HOME',self.bus),patch.object(config,"PROJECTS",self.home/"projects.json"),
                     patch.dict(os.environ,{"AGENTBUS_CWD":str(self.root/"台账"),"AGENTBUS_SELF":"gemini"},clear=True)]:
            item.start()
            self.addCleanup(item.stop)
        config.save_json(config.PROJECTS,{"_default":"其他","其他":{"root":str(self.home/"其他"),"bus":str(self.home/"其他/bus")},
                                         "样例":{"root":str(self.root),"bus":str(self.bus)}})

    def write(self,name,content):
        p=self.root/name
        p.parent.mkdir(exist_ok=True,parents=True)
        p.write_text(content)

    def test_lookup_follows_annotated_guide_index_and_current_batch(self):
        def lookup(k):
            return [r["source"] for r in knowledge.search("样例",self.root,k,"gemini",self.batch)]
        self.assertTrue(any("GEMINI.md" in r for r in lookup("反重力手册")))
        self.assertTrue(any("玩法库.md" in r for r in lookup("镜头顺序测试项")))
        self.assertTrue(any("照片-1228.md" in r for r in lookup("本周取景")))
        self.assertFalse(lookup("过时方案"))
        self.assertFalse(lookup("不应越界"))
        items=knowledge.search("样例",self.root,"异批进度","gemini",self.batch)
        self.assertNotIn("异批进度",json.dumps(items,ensure_ascii=False))
        self.assertFalse(lookup("不应混入旧批"))
        self.assertEqual(knowledge.entries("样例",self.root,review=True),[])

    def test_batch_handoff_and_explicit_alternative(self):
        text=config.project_brief(self.root)
        self.assertIn("复盘经验/00-索引.md",text)
        self.assertIn("台账/批次/照片-1228.md",text)
        self.assertIn("本批进度 3",text)
        self.assertNotIn("异批进度 99",text)
        other=config.project_brief(self.root,agent="gemini",batch="通话-1227")
        self.assertIn("异批进度 99",other)
        self.assertNotIn("本批进度 3",other)
        self.assertIn("GEMINI.md",other)

    def test_search_from_another_office_uses_own_registered_workspace(self):
        before=config.PROJECTS.read_bytes()
        self.assertTrue(any('玩法库.md' in r['source'] for r in desk_api.operate({"action":"search","text":"镜头顺序测试项"})))
        self.assertEqual(config.PROJECTS.read_bytes(),before)


    def test_direct_dispatch_receipt_shows_paths_without_auto_enrolment(self):
        import mcp_server
        joined=self.bus/"joined.json"
        with patch.object(mcp_server,"JOINED",joined),patch.object(mcp_server,"start_job",return_value="1228-000000-abcd"):
            args={"task":"查素材","agent":"codex"}
            receipt=mcp_server.dispatch(args)
            self.assertIn("GEMINI.md",receipt)
            self.assertIn("台账/批次/照片-1228.md",receipt)
            self.assertIn("00-索引.md",receipt)
            self.assertNotIn("本批进度",receipt)
            self.assertNotIn("异批进度",receipt)
            self.assertFalse(joined.exists())
            config.save_json(joined,{mcp_server._conv_key():{"briefed":True}})
            self.assertNotIn("00-索引.md",mcp_server.dispatch(args))
            with patch.dict(os.environ,{"AGENTBUS_DEPTH":"1"}):
                self.assertNotIn("GEMINI.md",mcp_server.dispatch(args))

