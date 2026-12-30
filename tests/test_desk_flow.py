"""客观可验的进程测试。仅借 python 模拟本地队员，从不调用真实 CLI、浏览器或远程模型。"""
import unittest,sys,os,json,pathlib,subprocess,time,tempfile,signal
from pathlib import Path
from unittest.mock import patch,Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"core"))
import config,desk,desk_api,jobs,agentbus,streams,mcp_server,codex_thread

ROOT=Path(__file__).resolve().parents[1]
BINARY=[sys.executable,str(ROOT/"core/agentbus.py")]


class LocalRun(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root=Path(d.name).resolve()
        self.home=self.root/".agentbus"
        self.home.mkdir()
        self.env={k:v for k,v in os.environ.items() if k in ("LANG","TMPDIR","PYTHONPYCACHEPREFIX","PYTHONPATH")}
        self.env.update(HOME=str(self.root),AGENTBUS_HOME=str(self.home),PATH=str(self.root)+":/usr/bin:/bin",AGENTBUS_PORT="18936",AGENTBUS_SELF="alpha",AGENTBUS_CONV="a377de5ad582",AGENTBUS_RETRIES="0")
        for p in (patch.object(config,"HOME",self.home),patch.object(jobs,"RUNNING",self.home/"running"),patch.object(config,"CONFIG",self.home/"config.json"),
            patch.object(mcp_server,"JOBS",self.home/"jobs"),patch.dict(os.environ,self.env,clear=True)):
            p.start()
            self.addCleanup(p.stop)
        self.procs=[]
        self.addCleanup(self.stop_mocks)

    def stop_mocks(self):
        for p in self.procs:
            if p.poll() is None:
                p.terminate()
                try:p.wait(timeout=4)
                except subprocess.TimeoutExpired:p.kill();p.wait()
            if p.stdout:p.stdout.close()
            if p.stderr:p.stderr.close()

    def mock(self,code):
        path=self.root/"sim.py"
        path.write_text(code)
        config.save_json(self.home/"config.json",{"settings":{"setup_done":True,"tour_done":True},
            "watchdog":{"idle_min":1,"retries":0},"custom_agents":{"sim":{"name":"模拟员","run":"generic","bin":sys.executable,"cmd":[sys.executable,str(path),"{prompt}"],"billing":"none"}}})
    def spawn(self,*argv,**opts):
        p=subprocess.Popen([*BINARY,*argv],cwd=self.root,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,env=self.env,start_new_session=True,**opts)
        self.procs.append(p)
        return p
    def call(self,*argv,ok=True):
        p=self.spawn(*argv)
        out,err=p.communicate(timeout=16)
        if ok:self.assertEqual(p.returncode,0,(out,err))
        else:self.assertNotEqual(p.returncode,0)
        return out,err

    def test_run(self):
        self.mock("""import sys,os,json,pathlib,subprocess
p=pathlib.Path("交付.md")
p.write_text("正文")
for cmd in (["progress","10","20"],["submit","交付.md"]):
 subprocess.run([sys.executable,"""+repr(BINARY[1])+""",*cmd],stdout=subprocess.DEVNULL,check=True)
print("模拟回执")
""")
        out,err=self.call("ask","sim","生成20张图片","--new","--device","a")
        self.assertIn("模拟回执",out)
        w=desk.jobs()[0]
        self.assertEqual((w["state"],w["done"],w["total"]),("replied",10,20))
        self.assertNotIn("evidence",w)
        self.assertIn("交付",desk_api.details(w["id"])[0]["evidence"])
        self.assertEqual(desk_api.preview(w["id"],0)["text"],"正文")
        self.assertFalse(list((self.home/"running").glob("*.json")))
        self.assertIn("模拟回执",desk_api.raw_records(w["id"])["text"])
        self.assertIn("模拟回执",self.call("desk","--id",w["id"])[0])

    def test_no_echo_after_sync(self):
        self.mock('print("同步派活的交付")')
        out,_=self.call("ask","sim","校验","--new")
        self.assertIn("同步派活的交付",out)
        desk.tick(time.time()+20)
        self.assertFalse(self.call("news","--hook")[0].strip())
        self.assertEqual(desk.notifications()[0]["type"],"final")

    def test_detach_group(self):
        self.mock("""import time,sys
print("准备",flush=True)
time.sleep(.25)
print("完成")
""")
        f=self.root/"group.json"
        f.write_text(json.dumps([dict(agent="sim",task="处理"+str(i),device="one") for i in range(2)]))
        out,_=self.call("dispatch",str(f))
        ids=json.loads(out)["ids"]
        self.assertEqual(len(ids),2)
        deadline=time.time()+14
        while time.time()<deadline:
            results=desk.jobs()
            if len(results)==2 and all(r["end"] for r in results):break
            if time.time()>deadline-9 and len(results)<2:break
            time.sleep(.2)
        self.assertEqual(len(results),2,[x.read_text()[-680:] for x in (self.home/"jobs").glob("*.log")])
        self.assertEqual(len({r["g"] for r in results}),1)
        self.assertTrue(all(r["state"]=="replied" for r in results))
        self.assertEqual(desk.tick(time.time()+15),["final"])
        report=self.call("wait","--smart",*ids)[0]
        self.assertIn("已回 2/2",report)
        self.assertNotIn("已回 2/2",self.call("news","--hook")[0])

    def test_bulk_queue(self):
        self.mock("""import time,sys
from pathlib import Path
from os import mkdir,rmdir
mkdir('exclusive')
try:
 print('开始',flush=True)
 time.sleep(.25)
 print('完成')
finally:
 rmdir('exclusive')
""")
        f=self.root/"group.json"
        f.write_text(json.dumps([dict(agent="sim",task="检查编号"+str(i),device="shared") for i in range(9)]))
        ids=json.loads(self.call("dispatch",str(f))[0])["ids"]
        self.assertEqual(len(ids),9)
        items=desk.jobs()
        self.assertEqual(len(items),9)
        last=next(r for r in items if r["job"]==ids[-1])
        self.assertEqual(last["state"],"staged")
        self.assertTrue(mcp_server.job_state(ids[-1])[0])
        desk.group_action(last["g"],"freeze")
        time.sleep(.5)
        self.assertEqual(desk_api.details(last["id"])[0]["state"],"staged")
        desk.group_action(last["g"],"unfreeze")
        desk_api.control(dict(id=last["id"],action="stop",text="这个不用检查"))
        stop=time.time()+25
        while time.time()<stop:
            rs=desk.jobs()
            if all(r["end"] for r in rs):
                break
            self.assertLessEqual(len(list((self.home/"running").glob("*.json"))),1)
            time.sleep(.13)
        self.assertEqual(len([r for r in rs if r["state"]=="replied"]),8,[(r["job"],r["state"],desk_api.details(r["id"])[0]["reply"]) for r in rs])
        self.assertEqual(len({r["g"] for r in rs}),1)
        self.assertFalse((self.home/"jobs"/(ids[-1]+".json")).exists())
        self.assertFalse(mcp_server.job_state(ids[-1])[0])
        self.assertEqual(desk.tick(time.time()+25),["final"])
        self.assertEqual(len(desk.notifications()),1)
        self.assertIn("这个不用检查",desk.notifications()[0]["text"])

    def test_fallback_window(self):
        self.mock('print("已完成检查")')
        self.env["AGENTBUS_CONV"]="mcp-88223344"
        self.call("ask","sim","检查","--new")
        w=desk.jobs()[0]
        desk.tick(time.time()+12)
        self.env.pop("AGENTBUS_CONV")
        args=desk.wait_command([w["g"]],"mcp-88223344").split()[1:]
        report=self.call(*args)[0]
        self.assertIn("已完成检查",report)
        self.assertFalse(desk.summary([w["g"]])[0])

    def test_failed_job_does_not_block_next_dispatch(self):
        self.mock("""import sys
sys.stderr.write("HTTP 429\\nHTTP 502\\nHTTP 503")
sys.exit(1)
""")
        self.call("ask","sim","请求",ok=False)
        self.assertEqual(desk.jobs()[0]["state"],"failed")
        self.assertEqual([n["type"] for n in desk.notifications()],["health"])
        self.assertEqual(desk_api.pulse()["holds"],[])
        self.mock('print("新单成功")')
        out,_=self.call("ask","sim","第二次", "--new")
        self.assertIn("新单成功",out)
        self.assertEqual(len(desk.jobs()),2)

    def test_third_error_warns_during_retry_without_stopping_worker(self):
        self.mock("""import pathlib,sys,time,os
for i in range(3):
 print("HTTP 429 request_id=r"+str(i),file=sys.stderr,flush=True)
for i in range(80):
 if pathlib.Path(os.environ["HOME"],"proceed").exists():
  print("恢复后继续成功")
  sys.exit(0)
 time.sleep(.1)
sys.exit(1)
""")
        p=self.spawn("ask","sim","模拟恢复","--new")
        until=time.monotonic()+8
        while time.monotonic()<until and p.poll() is None and not desk.notifications():
            time.sleep(.05)
        alerts=desk.notifications()
        self.assertEqual(len(alerts),1)
        self.assertIn("429",alerts[0]["text"])
        self.assertNotIn("放行",alerts[0]["text"])
        self.assertIsNone(p.poll())
        self.assertEqual(desk.jobs()[0]["state"],"running")
        (self.root/"proceed").touch()
        out,err=p.communicate(timeout=9)
        self.assertEqual(p.returncode,0,(out,err))
        self.assertIn("恢复后继续成功",out)
        self.assertEqual(desk.jobs()[0]["state"],"replied")
        self.assertEqual(desk.tick(time.time()+16),["final"])

    def test_same_target_accepts_batch_after_429(self):
        self.mock("""import sys
sys.stderr.write("exceeded retry limit, last status: 429")
sys.exit(1)
""")
        self.call("ask","sim","先失败",ok=False)
        self.assertEqual(len(desk.notifications()),1)
        self.mock('print("可继续派活")')
        group=self.root/"dispatch.json"
        group.write_text(json.dumps([dict(agent="sim",task="再试",new=True)]))
        ids=json.loads(self.call("dispatch",str(group))[0])["ids"]
        self.assertEqual(len(ids),1)
        until=time.monotonic()+12
        while time.monotonic()<until:
            current=next((j for j in desk.jobs() if j["job"]==ids[0]),None)
            if current and current["end"]:
                break
            time.sleep(.1)
        self.assertIsNotNone(current)
        self.assertEqual(current["state"],"replied")
        self.assertFalse(desk_api.state()["holds"])

    def test_real_payment_guard_stays_separate_from_rate_alerts(self):
        self.mock('from pathlib import Path;Path("unexpected-start").touch()')
        cfg=config.load_json(self.home/"config.json",{})
        cfg["custom_agents"]["sim"]["billing"]="codex"
        config.save_json(self.home/"config.json",cfg)
        script="""import sys
sys.path.insert(0,sys.argv.pop(1))
import agentbus, quota
quota.snapshot=lambda *a,**k: dict(ok=True,weekly=100,five_hour=8,credits=50)
agentbus.main()
"""
        p=subprocess.run([sys.executable,"-c",script,str(ROOT/"core"),"ask","sim","未授权付费","--new"],
                         env=self.env,cwd=self.root,capture_output=True,text=True,timeout=12)
        self.assertNotEqual(p.returncode,0,(p.stdout,p.stderr))
        self.assertIn("付费 credits",p.stdout+p.stderr)
        self.assertFalse((self.root/"unexpected-start").exists())
        self.assertFalse(desk.holds())

    def test_redirect(self):
        self.mock("""import sys,time
if "方向B" in sys.argv[-1]:
 print("方向B已执行")
else:
 print("正在等待改向",flush=True)
 time.sleep(18)
""")
        p=self.spawn("ask","sim","原始要求","--new")
        deadline=time.time()+8
        while time.time()<deadline:
            rs=desk.jobs()
            if rs and any("正在等待改向" in x["text"] for x in desk.timeline(rs[0]["id"])["items"]):
                break
            time.sleep(.2)
        self.assertTrue(rs)
        key=rs[0]["id"]
        ans=desk_api.control(dict(action="steer",id=key,text="方向B"))
        self.assertIn("中断",ans["message"])
        out,err=p.communicate(timeout=10)
        self.assertEqual(p.returncode,0,(out,err))
        self.assertIn("方向B已执行",out)
        self.assertEqual(desk.jobs()[0]["manual"],"steer")
        self.assertEqual(desk.tick(time.time()+20),["final"])

    def test_pause_resume(self):
        self.mock("""import time,sys
if "人工调整" in sys.argv[-1]:
 print("已完成 20/20")
else:
 print("已完成 8/20",flush=True)
 time.sleep(25)
""")
        p=self.spawn("ask","sim","处理20张图","--new")
        until=time.time()+10
        while time.time()<until:
            rs=desk.jobs()
            if rs and rs[0]["done"]==8:
                break
            time.sleep(.1)
        self.assertTrue(rs)
        key=rs[0]["id"]
        self.assertEqual(rs[0]["done"],8)
        desk_api.control(dict(action="pause",id=key))
        p.communicate(timeout=6)
        self.assertEqual(desk.jobs()[0]["state"],"paused")
        self.assertFalse(desk.tick(time.time()+1800))
        res=desk_api.control(dict(action="continue",id=key,text="保持编号"))
        with self.assertRaisesRegex(ValueError,"续跑|转交"):
            desk_api.control(dict(action="continue",id=key,text="保持编号"))
        until=time.time()+12
        while time.time()<until:
            rs=desk.jobs()
            if len(rs)==2 and rs[0]["end"]:
                break
            time.sleep(.12)
        self.assertEqual(len(rs),2,[x.read_text()[-640:] for x in (self.home/"jobs").glob("*.log")])
        self.assertEqual((rs[0]["job"],rs[0]["state"],rs[0]["done"]),(res["id"],"replied",20))
        self.assertEqual((rs[0]["g"],rs[0]["id"]),(rs[1]["g"],rs[1]["child"]))
        self.assertEqual(desk.tick(time.time()+12),["final"])
        report=desk.notifications()[0]["text"]
        self.assertIn("20/20张",report)
        self.assertNotIn("40张",report)

    def test_native_turn(self):
        from collections import deque
        path=self.root/"task.json"
        config.save_json(path,dict(id="task",pid=9))
        jobs.add_note({"_file":str(path)},"只检查前两页")
        server=Mock(pending=deque())
        server.call.side_effect=[{"thread":{"id":"sid"}},{"turn":{"id":"turn1"}},{"turnId":"turn1"}]
        server.next_event.side_effect=[{"method":"turn/completed","params":{"threadId":"sid","turn":{"id":"turn1","status":"completed"}}}]
        with patch.object(codex_thread,"emit") as emit:
            self.assertTrue(codex_thread.turn(server,str(self.root),"任务",topic=False,live_file=str(path)))
            self.assertEqual(server.call.call_args.args[0],"turn/steer")
            self.assertEqual(server.call.call_args.kwargs["expectedTurnId"],"turn1")
            self.assertFalse(jobs.incoming(path))
            self.assertTrue(any(c.args[0]=="bus.steer" and c.kwargs["state"]=="accepted" for c in emit.call_args_list))

    def test_native_steer_missing_receipt(self):
        from collections import deque
        path=self.root/"task.json"
        config.save_json(path,dict(id="task",pid=9))
        jobs.add_note({"_file":str(path)},"先不要运行")
        server=Mock(pending=deque())
        server.call.side_effect=[{"thread":{"id":"sid"}},{"turn":{"id":"turn1"}},{}]
        with patch.object(codex_thread,"emit") as emit:
            with self.assertRaises(codex_thread.RpcError):
                codex_thread.turn(server,str(self.root),"模拟",topic=False,live_file=str(path))
            self.assertEqual(server.call.call_count,3)
            self.assertFalse(jobs.incoming(path))
            self.assertEqual(emit.call_args.kwargs["state"],"uncertain")

    def test_native_fallback(self):
        from collections import deque
        path=self.root/"task.json"
        config.save_json(path,dict(id="task",pid=9))
        jobs.add_note({"_file":str(path)},"调整")
        server=Mock(pending=deque())
        server.call.side_effect=[{"thread":{"id":"sid"}},{"turn":{"id":"turn1"}},codex_thread.RpcError("turn/steer: unavailable"),{}]
        with patch.object(codex_thread,"emit"):
            self.assertFalse(codex_thread.turn(server,str(self.root),"任务",topic=False,live_file=str(path)))
        self.assertEqual(server.call.call_args.args[0],"turn/interrupt")
        self.assertEqual(jobs.take_notes(path),["调整"])
        self.assertEqual(jobs.take_notes(path),[])

