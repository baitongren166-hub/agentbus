"""Codex 队员边界：看启动器收到的参数、前台检测和主位登记，不依赖真实账号。"""
import contextlib
import datetime
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "core"))
import activity
import agentbus
import config
import mcp_server

SID = "01988956-bb88-7131-ad16-c0c2f526c95c"
USER_SID = "01986999-caf5-73bb-942a-483521fe8fd2"


class Workers(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.bus = self.home / ".agentbus"
        self.personal = self.home / ".codex"
        self.root = self.home / "项目"
        for p in [self.bus, self.personal, self.root]:
            p.mkdir()
        (self.personal / "config.toml").write_text('[mcp_servers.agentbus]\ncommand="local"\n')
        (self.personal / "auth.json").write_text("placeholder")
        (self.personal / "skills"/"sample").mkdir(parents=True)
        (self.personal / "skills"/".system").mkdir()
        (self.personal / "AGENTS.md").write_text("本地规则")
        for p in [
            patch.dict(os.environ, {"HOME":str(self.home),"AGENTBUS_HOME":str(self.bus),
                "CODEX_HOME":str(self.personal),"CODEX_SQLITE_HOME":str(self.personal),
                "CODEX_THREAD_ID":USER_SID,"CODEX_SESSION_ID":USER_SID,
                "AGENTBUS_CONV":"desk-route","AGENTBUS_SELF":"gemini"}, clear=True),
            patch.object(config,"HOME",self.bus),patch.object(agentbus,"HOME",self.bus),
            patch.object(config,"CONFIG",self.bus/"config.json"),
            patch.object(config,"ROOMS_FILE",self.bus/"rooms.json"),
            patch.object(config,"LEAD_FILE",self.bus/"lead.json"),
            patch.object(mcp_server,"JOINED",self.bus/"joined.json"),
            patch.object(activity,"BUSWIN_CACHE",str(self.bus/"buswin.json")),
            patch.object(activity,"_bw",None),
        ]:
            p.start()
            self.addCleanup(p.stop)

    def launch(self, *, stay=True, session=None, more=None, wid="item"):
        cur = {"project":"p","work_id":wid,"running":self.bus/"running.json"}
        output = subprocess.CompletedProcess([],0,json.dumps({"type":"thread.started","thread_id":SID}),"")
        with patch.object(agentbus,"_CUR",cur),patch.dict(os.environ, more or {}), \
             patch.object(agentbus,"load_config",return_value={"live_steer":stay}), \
             patch.object(agentbus,"_run",return_value=output) as runner,contextlib.redirect_stderr(io.StringIO()):
            agentbus.run_agent("codex",{"name":"Codex","run":"codex"},self.root,"仅作测试",session,self.root/"test")
        call = runner.call_args
        return call.args[1],call.kwargs["env"],call.kwargs["input"]

    def test_persistent_worker_is_separate_and_retains_steering(self):
        cmd,env,body = self.launch()
        w = Path(env["CODEX_HOME"])
        self.assertNotEqual(w.resolve(),self.personal.resolve())
        self.assertEqual(w.stat().st_mode & 0o077,0)
        self.assertIn(self.bus.resolve(),w.resolve().parents)
        self.assertIn(w.resolve(),[Path(env["CODEX_SQLITE_HOME"]).resolve(),*Path(env["CODEX_SQLITE_HOME"]).resolve().parents])
        self.assertEqual(Path(os.environ["CODEX_HOME"]),self.personal)
        self.assertNotIn("CODEX_THREAD_ID",env)
        self.assertNotIn("CODEX_SESSION_ID",env)
        self.assertTrue((w/"auth.json").samefile(self.personal/"auth.json"))
        self.assertTrue((w/"skills"/"sample").samefile(self.personal/"skills"/"sample"))
        self.assertFalse((w/"skills"/".system").exists())
        self.assertTrue((w/"AGENTS.md").samefile(self.personal/"AGENTS.md"))
        self.assertFalse((w/"sessions").is_symlink())
        self.assertEqual(env["AGENTBUS_CONV"],"desk-route")
        self.assertEqual(cmd[-1],"codex-thread")
        arg=json.loads(body)
        self.assertIn('mcp_servers.agentbus.env.AGENTBUS_DESK_ID="item"',arg["cmd"])
        self.assertTrue(arg["live_file"])
        self.assertFalse(arg["topic"])
        self.log(SID,"agentbus_worker",parent=w)
        self.assertEqual(self.launch(session=SID)[1]["CODEX_HOME"],str(w))
        cmd2,e2,_ = self.launch(stay=False,session=SID)
        self.assertEqual(cmd2[:4],["codex","exec","resume",SID])
        self.assertEqual(e2["CODEX_HOME"],str(w))
        self.assertEqual(self.launch(more={"AGENTBUS_WINDOW":"1","AGENTBUS_FEISHU":"topic"})[1]["CODEX_HOME"],str(self.personal))


    def log(self, sid, origin, source="vscode", parent=None, role=None):
        day=datetime.datetime.now().strftime("%Y/%m/%d")
        folder=(parent or self.personal)/"sessions"/day
        folder.mkdir(parents=True,exist_ok=True)
        path=folder/("rollout-2026-12-28T09-00-00-"+sid+".jsonl")
        meta={"id":sid,"originator":origin,"source":source,"cwd":str(self.root)}
        if role: meta["thread_source"]=role
        records=[{"type":"session_meta","payload":meta},{"type":"event_msg","payload":{"type":"task_started"}},
                 {"type":"response_item","payload":{"type":"function_call","name":"agentbus_status"}}]
        path.write_text("".join(json.dumps(row,separators=(",",":"))+"\n" for row in records))
        return path

    def test_worker_never_surfaces_as_a_desktop_lead_even_with_previous_cache(self):
        self.log(USER_SID,"Codex Desktop")
        old=self.log(SID,"agentbus")
        self.log("123456789012","codex_exec","exec")
        self.log("223456789012","agentbus_worker")
        self.log("323456789012","Codex Desktop",{"subagent":{"other":"test"}})
        self.log("423456789012","agentbus","vscode",role="feishu")
        # A desktop-equivalent originator was already cached by the previous version.
        config.save_json(activity.BUSWIN_CACHE,{"_v":3,str(old):{"hit":True,"skip":False,"off":90,"conv":SID[:12],"cwd":str(self.root)}})
        self.assertEqual([r["conv"] for r in activity.starts_codex(100)],[USER_SID])
        self.assertEqual([r["conv"] for r in activity.sessions_codex()],[USER_SID[:12]])
        self.assertEqual([r[1] for r in activity.bus_windows()],[USER_SID[:12]])


    def test_worker_cannot_join_as_lead_even_if_explicit_and_depth_is_missing(self):
        for markers in ({"AGENTBUS_DEPTH":"1"},{"AGENTBUS_CODEX_WORKER":"1"},{"AGENTBUS_DESK_ID":"w1"}):
            with self.subTest(markers=markers), patch.dict(os.environ,markers):
                self.assertFalse(mcp_server.gate({"explicit":True}))
                self.assertIn("队员",mcp_server.hello({"explicit":True}))
                self.assertFalse(mcp_server.JOINED.exists())
                config.touch_lead("codex","mcp",SID)
                self.assertFalse(config.LEAD_FILE.exists())
                self.assertFalse(config.ROOMS_FILE.exists())
                with patch("urllib.request.urlopen") as post:
                    mcp_server._announce("Codex")
                    post.assert_not_called()
        with patch.dict(os.environ,{"AGENTBUS_HEADLESS":"1","AGENTBUS_DESK_ID":"head","AGENTBUS_FEISHU":"lead"}):
            self.assertTrue(mcp_server.gate({"explicit":True}))

    def test_watchdog_reads_only_worker_rollout_not_the_personal_copy(self):
        _,env,_=self.launch()
        worker=self.log(SID,"agentbus_worker",parent=Path(env["CODEX_HOME"]))
        desktop=self.log(SID,"agentbus")
        os.utime(desktop,(time.time()+20,time.time()+20))
        probe=agentbus._own_log_probe("codex",SID,env)
        self.assertAlmostEqual(probe(),worker.stat().st_mtime,places=4)
        self.assertEqual(probe.mine,{str(worker)})

    def test_resume_copies_only_verified_pre_upgrade_worker_once(self):
        import desk
        legacy=self.log(SID,"agentbus")
        personal=self.log(USER_SID,"Codex Desktop")
        with desk.db(True) as db:
            db.execute("INSERT INTO work(id,g,kind,session,agent,state,end,root) VALUES('old','office','codex',?,'codex','replied',?,?)",
                       (SID,time.time(),str(self.root)))
        cmd,env,body=self.launch(session=SID)
        w=Path(env["CODEX_HOME"])
        dest=w/legacy.relative_to(self.personal)
        self.assertTrue(dest.is_file())
        self.assertFalse(dest.samefile(legacy))
        self.assertEqual(dest.read_bytes(),legacy.read_bytes())
        self.assertEqual(json.loads(body)["session"],SID)
        for p in (legacy,personal):
            self.assertTrue(p.is_file())
        with dest.open("ab") as f:f.write(b"\n")
        size=dest.stat().st_size
        self.launch(session=SID)
        self.assertEqual(dest.stat().st_size,size)
        with self.assertRaises(agentbus.DispatchBlocked):
            self.launch(session=USER_SID)
        self.assertFalse((w/personal.relative_to(self.personal)).exists())

    def test_reject_storage_link_and_non_worker_thread(self):
        dest=self.bus/"codex-workers"
        dest.symlink_to(self.personal,target_is_directory=True)
        with self.assertRaises(agentbus.DispatchBlocked):
            self.launch()
        self.assertFalse((self.personal/"default").exists())

    def test_worker_session_created_before_desktop_does_not_hide_new_user_chat(self):
        self.log(USER_SID,"Codex Desktop")
        with patch.dict(activity.STARTS,{"codex":activity.starts_codex},clear=True), \
             patch.object(activity,"_dispatched_ids",return_value=set()), \
             patch.object(activity,"_dispatch_windows",return_value=[("codex",time.time(),str(self.root))]):
            self.assertEqual([x["conv"] for x in activity.new_conversations(90)],[USER_SID])


    def test_manual_handoff_requires_the_actual_worker_store(self):
        import jobs
        _,env,_=self.launch()
        w=Path(env["CODEX_HOME"])
        self.log(SID,"agentbus_worker",parent=w)
        record={"kind":"codex","agent":"codex","codex_worker":w.name,"conv":"winner"}
        cmd,extra=jobs.takeover_command(record,SID)
        self.assertEqual(cmd[:2],["codex","resume"])
        self.assertIn(SID,cmd)
        self.assertEqual(extra["CODEX_HOME"],str(w))
        self.assertEqual(extra["CODEX_SQLITE_HOME"],str(w))
        self.assertEqual(extra["AGENTBUS_CODEX_WORKER"],"1")
        self.assertNotIn("OPENAI_API_KEY",extra)
        with self.assertRaises(ValueError):
            jobs.takeover_command(record,USER_SID)
        with self.assertRaises(ValueError):
            jobs.takeover_command(dict(record,codex_worker="../.codex"),SID)
        self.assertEqual(jobs.takeover_command({"kind":"codex"},SID),(["codex","resume",SID],{}))

    def test_new_profile_cannot_cross_share_histories(self):
        first=Path(self.launch()[1]["CODEX_HOME"])
        second=Path(self.launch(more={"CODEX_HOME":str(self.home/"second")})[1]["CODEX_HOME"])
        self.assertNotEqual(first,second)
        self.log(SID,"agentbus_worker",parent=first)
        with self.assertRaises(agentbus.DispatchBlocked):
            self.launch(session=SID,more={"CODEX_HOME":str(self.home/"second")})
        self.assertFalse(any((second/"sessions").rglob("*.jsonl")))


    def test_clean_hook_environment_still_cannot_register_as_owner(self):
        # A hook host can drop all nonstandard environment keys.
        import types
        _,env,_=self.launch()
        w=Path(env["CODEX_HOME"])
        p=self.log(SID,"agentbus_worker",parent=w)
        with patch.dict(os.environ,{"HOME":str(self.home),"CODEX_HOME":str(w)},clear=True):
            self.assertTrue(config.worker_context())
        with patch.dict(os.environ,{"HOME":str(self.home)},clear=True), \
                patch.object(agentbus,"_hook_input",return_value={"cwd":str(self.root),"session_id":SID,"transcript_path":str(p)}), \
                patch.object(agentbus,"_post") as request,patch.object(agentbus,"JOINED",self.bus/"joined.json"):
            agentbus.cmd_hook(types.SimpleNamespace(agent="codex",event="session"))
            request.assert_not_called()

    def test_old_cli_thread_must_belong_to_the_requested_project(self):
        import desk
        personal=self.log(SID,"codex_exec","exec")
        with self.assertRaises(agentbus.DispatchBlocked):
            self.launch(session=SID)
        with desk.db(True) as db:
            db.execute("INSERT INTO work(id,g,kind,session,agent,state,end,root) VALUES('old','office','codex',?,'codex','replied',?,?)",
                       (SID,time.time(),str(self.home/"other")))
        with self.assertRaises(agentbus.DispatchBlocked):
            self.launch(session=SID)
        self.assertTrue(personal.is_file())

    def test_real_user_conversation_cannot_be_imported_even_with_stale_binding(self):
        import desk
        personal=self.log(USER_SID,"Codex Desktop")
        with desk.db(True) as db:
            db.execute("INSERT INTO work(id,g,kind,session,agent,state,end,root) VALUES('stale','office','codex',?,'codex','failed',?,?)",
                       (USER_SID,time.time(),str(self.root)))
        with self.assertRaises(agentbus.DispatchBlocked):
            self.launch(session=USER_SID)
        self.assertTrue(personal.is_file())
        self.assertFalse(any((self.bus/"codex-workers").rglob("*"+USER_SID+"*")))


    def test_relative_model_catalog_available_and_private_history_stays_out(self):
        (self.personal/"config.toml").write_text('model_catalog_json="opencodex-catalog.json"\n')
        (self.personal/"opencodex-catalog.json").write_text('{"models":[]}')
        for x in ("session_index.jsonl","history.jsonl","state_5.sqlite","thread_history_1.sqlite"):
            (self.personal/x).write_text("private")
        w=Path(self.launch()[1]["CODEX_HOME"])
        self.assertEqual((w/"opencodex-catalog.json").read_text(),'{"models":[]}')
        for x in ("session_index.jsonl","history.jsonl","state_5.sqlite","thread_history_1.sqlite"):
            self.assertFalse((w/x).exists())
        (self.personal/"opencodex-catalog.json").write_text('{"models":["updated"]}')
        self.assertIn("updated",(w/"opencodex-catalog.json").read_text())

