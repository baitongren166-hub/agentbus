"""人工改向只续原会话，不启动任何真实客户端。"""
import contextlib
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

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"core"))
import agentbus, config, desk, jobs, streams

SID="sess_210a14b5-bcd0-4117-b44d-837d3b021600"
CANCEL="Error: Turn was cancelled. (traceId: 230a14b5-bcd0-4117-b44d-837d3b021600)"
SKIP="ZCode Built-in skipped (not-due)"


class ZCode(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.home=self.root/".agentbus"
        self.home.mkdir()
        for p in (patch.object(config,"HOME",self.home),
                  patch.object(config,"CONFIG",self.home/"config.json"),
                  patch.object(agentbus,"HOME",self.home),
                  patch.dict(os.environ,{"AGENTBUS_HOME":str(self.home),"AGENTBUS_SELF":"lead"},clear=True)):
            p.start()
            self.addCleanup(p.stop)
        self.path=self.home/"running"/"now.json"
        self.key="demo/order"
        self.row=dict(id=self.key,kind="zcode",project="demo",agent="zcode",worker=11001,pid_birth=42,
                      worker_birth=10,conv="main",frm="lead",task="测试",job="test",run="order")
        self.row["desk_group"]=desk.register(self.row,self.root,"原始任务")
        desk.setstate(self.key,"running")
        config.save_json(self.path,self.row)
        self.rec=dict(self.row,_file=str(self.path))

    def test_no_interrupt_or_unacknowledged_note_until_session_is_bound(self):
        with patch("jobguard.birth",return_value=10),patch.object(jobs,"interrupt_worker",return_value=True) as stop:
            with self.assertRaisesRegex(ValueError,"会话"):
                jobs.direction(self.rec,"增加说明")
            self.assertFalse(jobs.incoming(self.path))
            stop.assert_not_called()
            config.update_json(self.path,lambda r:r.update(session=SID))
            jobs.direction(self.rec,"增加说明")
            stop.assert_called_once()
            self.assertEqual([n["text"] for n in jobs.incoming(self.path)],["增加说明"])

    def test_steer_twice_while_stopping_does_not_resubmit(self):
        config.update_json(self.path,lambda r:r.update(session=SID,interrupt=time.time()))
        with patch("jobguard.birth",return_value=10),patch.object(jobs,"interrupt_worker") as stop:
            with self.assertRaisesRegex(ValueError,"改向|调整|中断"):
                jobs.direction(self.rec,"继续")
            stop.assert_not_called()
            self.assertFalse(jobs.incoming(self.path))

    def test_stderr_not_due_and_manual_cancel_are_not_failures(self):
        def feed(manual):
            r=streams.Reader("zcode")
            r.interrupted=manual
            data="\n".join([SKIP,SKIP,CANCEL,"HTTP 503 Service Unavailable",SKIP+" HTTP 429"])+"\n"
            return list(r.feed(data.encode(),err=True,end=True))
        got=feed(True)
        self.assertEqual([x["text"] for x in got if x["kind"]=="stderr"],["HTTP 503 Service Unavailable",SKIP+" HTTP 429"])
        self.assertIn(CANCEL,[x["text"] for x in feed(False) if x["kind"]=="stderr"])
        self.assertEqual(list(streams.Reader("codex").feed((SKIP+"\n").encode(),err=True))[0]["kind"],"stderr")

    def test_old_history_hides_noise_but_preserves_unexpected_cancellation_and_real_errors(self):
        desk.ingest(self.key,[streams.event("stderr",SKIP),streams.event("stderr",CANCEL)],now=10)
        desk.intervene(self.key,"steer","继续",now=30)
        desk.ingest(self.key,[streams.event("stderr",CANCEL),streams.event("stderr","HTTP 502")],now=31)
        with desk.db() as db:
            n=db.execute("SELECT count(*) FROM lines WHERE id=?",(self.key,)).fetchone()[0]
        items=desk.timeline(self.key)["items"]
        self.assertEqual([x["text"] for x in items if x["kind"]=="stderr"],[CANCEL,"HTTP 502"])
        self.assertEqual(len(desk.timeline(self.key,query="not-due")["items"]),0)
        with desk.db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM lines WHERE id=?",(self.key,)).fetchone()[0],n)

    def test_interrupted_dispatch_can_resume_before_final_result(self):
        raw=json.dumps({"type":"session.created","sessionId":SID})+"\n"
        called=[]
        def fake(*args,**kwargs):
            called.append((args,kwargs))
            return subprocess.CompletedProcess([],1,raw,CANCEL)
        with patch.object(agentbus,"_run",side_effect=fake),patch("brains.zcode_brain",return_value=contextlib.nullcontext()),contextlib.redirect_stderr(io.StringIO()):
            text,sid,_,_=agentbus.run_agent("zcode",{"name":"ZCode","run":"zcode"},self.root,"示例",None,self.root/"order")
        self.assertEqual(sid,SID)
        self.assertTrue(agentbus._looks_failed(text))
        self.assertNotIn("session.created",text)

    def test_streamed_result_and_usage(self):
        raw="\n".join(json.dumps(d) for d in [{"type":"session.resumed","sessionId":SID},
            {"type":"result","sessionId":SID,"response":"已调整","usage":{"inputTokens":26,"cacheReadTokens":14,"outputTokens":5}}])
        p=subprocess.CompletedProcess([],0,raw,"")
        with patch.object(agentbus,"_run",return_value=p),patch("brains.zcode_brain",return_value=contextlib.nullcontext()),contextlib.redirect_stderr(io.StringIO()):
            text,sid,_,tok=agentbus.run_agent("zcode",{"name":"ZCode","run":"zcode"},self.root,"示例",SID,self.root/"order")
        self.assertEqual((text,sid,tok),("已调整",SID,dict(input=12,cache=14,output=5)))

    def test_stream_exposes_only_public_text_and_collapsible_tool(self):
        import zcode_stream as zs
        data=[
            {"type":"session.created","payload":{}},
            {"type":"turn.started"},
            {"type":"model.streaming","payload":{"kind":"reasoning_delta","delta":"private_piece"}},
            {"type":"model.streaming","payload":{"kind":"text_delta","delta":"公开进度","assistantMessageId":"am"}},
            {"type":"tool.updated","payload":{"kind":"scheduled","toolCallId":"cmd","toolName":"bash","input":{"command":"echo ok"}}},
            {"type":"tool.updated","payload":{"kind":"started","toolCallId":"cmd","toolName":"bash"}},
            {"type":"tool.updated","payload":{"kind":"result","toolCallId":"cmd","result":{"success":True,"content":"ok","reasoning":"private_piece"}}},
            {"type":"session.created","sessionId":"sess_other","payload":{"secret":"private_piece"}},
            {"type":"message.upserted","payload":{"role":"user","text":"private_piece"}},
            {"type":"result","response":"完成","usage":{"inputTokens":9}}]
        raw=list(zs.records([json.dumps(dict({"sessionId":SID},**d)) for d in data]))
        self.assertNotIn("private_piece",str(raw))
        self.assertTrue(all(d["sessionId"]==SID for d in raw))
        self.assertEqual(raw[0]["type"],"session.created")
        self.assertEqual(raw[-1]["response"],"完成")
        data=("\n".join(json.dumps(x) for x in raw)+"\n").encode()
        rows=list(streams.Reader("zcode").feed(data,end=True))
        desk.ingest(self.key,rows)
        items=desk.timeline(self.key)["items"]
        cmds=[x for x in items if x["kind"]=="command"]
        self.assertEqual([x["text"] for x in cmds],["echo ok"])
        self.assertEqual(cmds[0]["status"],"completed")
        self.assertIn("ok",desk.timeline(self.key,seq=cmds[0]["seq"])["content"])
        self.assertIn("公开进度",[x["text"] for x in items])
        self.assertFalse([x for x in items if x["kind"]=="stdout"])

    def test_no_session_on_second_resume_never_restarts_zcode_blind(self):
        jobs.add_note(self.rec,"第二次改向")
        with patch.object(agentbus,"board_add"),patch.object(agentbus,"run_agent") as start:
            result=agentbus._follow_ups("zcode",{"run":"zcode"},self.root,"原任务",None,self.root/"order",self.path,"",None,"",None,self.root,"lead")
            start.assert_not_called()
            self.assertTrue(agentbus._looks_failed(result[0]))


    def test_pre_upgrade_manual_continue_keeps_both_changes_only_for_this_job(self):
        import mcp_server,desk_api
        desk.intervene(self.key,"steer","改为横版")
        desk.annotate(self.key,"control","正在按新要求续跑，未获得会话号，已带上原任务")
        desk.intervene(self.key,"steer","可以继续")
        desk.annotate(self.key,"control","正在按新要求续跑，未获会话号，已带上原任务")
        desk.finish(self.key,"ok","完成",SID)
        with patch.object(config,"project",return_value=("demo",self.root,self.home,"")), \
             patch.object(mcp_server,"start_job",return_value="test") as dispatch:
            desk_api.related(self.key,"continue",{"text":"只检查第一个"})
            actual=dispatch.call_args.args[0]
            self.assertEqual(actual["session"],SID)
            self.assertFalse(actual["new"])
            self.assertIn("改为横版",actual["task"])
            self.assertIn("可以继续",actual["task"])
            self.assertLess(actual["task"].index("改为横版"),actual["task"].index("可以继续"))
            self.assertLess(actual["task"].index("可以继续"),actual["task"].index("只检查第一个"))

    def test_matching_id_required_and_maintenance_messages_checked_exactly(self):
        import zcode_stream as zs
        with self.assertRaises(ValueError):
            list(zs.records([json.dumps({"sessionId":"sess_wrong","type":"turn.started"})],SID))
        self.assertTrue(streams.zcode_notice("ZCode Built-in unchanged revision=52 source=CDN"))
        self.assertFalse(streams.zcode_notice("ZCode Built-in unchanged revision=52 source=CDN HTTP 503"))
        self.assertFalse(streams.zcode_notice("ZCode Built-in refresh failed"))

    def test_live_brief_has_real_commands_without_auxiliary_logs(self):
        path=self.root/"active.live"
        data=[dict(type="session.created",sessionId=SID),dict(type="tool.updated",sessionId=SID,
                  payload=dict(kind="scheduled",toolCallId="r1",toolName="shell",input={"command":"echo example"}))]
        path.write_text("".join(json.dumps(item)+"\n" for item in data))
        rec=dict(self.rec,out=str(path))
        self.assertEqual(jobs.session_of(rec),SID)
        self.assertTrue(any("echo example" in i["text"] for i in jobs.events(rec)))

