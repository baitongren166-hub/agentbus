import sys,os,io,unittest,tempfile,json,time,contextlib,subprocess
from pathlib import Path
from unittest.mock import patch,Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"core"))
import desk,streams,desk_api,config,attention,health,knowledge,agentbus,codex_thread,jobs


class Fixture(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.home=self.root/".agentbus"
        self.home.mkdir()
        for p in (patch.object(config,"HOME",self.home),patch.object(config,"PROJECTS",self.home/"projects.json"),patch.object(config,"CONFIG",self.home/"config.json"),
                  patch.dict(os.environ,{"AGENTBUS_HOME":str(self.home),"AGENTBUS_SELF":"alpha"},clear=False)):
            p.start()
            self.addCleanup(p.stop)
        attention._reset()
        self.tick=100
        self.keys=[]
    def add(self,i=0,task="请核对稿件",**opts):
        key="demo/"+str(i)
        rec=dict(id=key,conv=opts.pop("conv","test"),agent=opts.pop("agent","writer"),project="demo",frm="alpha",job="job"+str(i),task=task,kind="generic")
        self.keys.append(key)
        self.g=desk.register(rec,self.root,task,now=opts.pop("now",self.tick),**opts)
        desk.setstate(key,"running")
        return key


class Groups(Fixture):
    def test_hud_job_revision(self):
        def get(rev=""):
            return desk_api.request("GET","overview",{"hud":"1","rev":rev})
        empty=get()
        self.assertEqual(empty["jobs"],[])
        key=self.add()
        with patch.object(desk,"snapshot",side_effect=AssertionError("不应查询分组历史")):
            data=get(empty["rev"])
            self.assertEqual(get(data["rev"]),{"rev":data["rev"]})
        self.assertEqual(set(data),{"jobs","rev"})
        row=data["jobs"][0]
        self.assertEqual(row["id"],key)
        self.assertEqual(set(row),set("id agent state start end done total unit task project child review".split()))
        with desk.db(True) as c:
            c.execute("UPDATE work SET done=1,total=5,unit='张',reply=? WHERE id=?",("x"*65536,key))
        progress=get(data["rev"])
        self.assertEqual(progress["jobs"][0]["done"],1)
        self.assertLess(len(json.dumps(progress)),1024)
        with desk.db(True) as c:
            c.execute("UPDATE work SET reply='changed' WHERE id=?",(key,))
        self.assertEqual(get(progress["rev"]),{"rev":progress["rev"]})
        desk.finish(key,"ok","已完成",now=190)
        done=get(progress["rev"])
        self.assertEqual(done["jobs"][0]["state"],"replied")
        with desk.db(True) as c:
            c.execute("UPDATE work SET review='accepted' WHERE id=?",(key,))
        self.assertEqual(get(done["rev"])["jobs"][0]["review"],"accepted")
        normal=desk_api.request("GET","overview",{})
        self.assertIn("groups",normal)
        self.assertNotIn("rev",normal)

    def test_hud_pending_only(self):
        entries=[dict(id="a",text="保留",state="pending",extra=1),dict(id="b",text="忽略",state="approved")]
        with patch.object(config,"project",return_value=("demo",self.root,None,"b")), \
                patch.object(knowledge,"entries",return_value=entries), \
                patch.object(desk_api,"user_areas",side_effect=AssertionError):
            d=desk_api.request("GET","knowledge",{"hud":"1","project":"demo"})
        self.assertEqual(d,{"items":[dict(id="a",text="保留",state="pending")]})

    def test_single(self):
        k=self.add()
        self.assertEqual(desk.tick(140),[])
        desk.finish(k,"ok","done",now=180)
        self.assertEqual(desk.tick(181),[])
        self.assertEqual(desk.tick(189),["final"])
        with desk.db() as c:
            self.assertEqual(desk.get(c,k)["review"],None)
        self.assertIn("done",desk.summary([self.g],now=200)[0])
        self.assertFalse(desk.summary([self.g],now=202)[0])

    def test_batch(self):
        for i in range(20):
            self.add(i,expected=20)
        for i in range(10):
            desk.finish(self.keys[i],"ok","reply",now=180)
        self.assertEqual(desk.tick(180),["half"])
        self.assertIn("本组过半",desk.notifications()[0]["short"])
        self.assertIn("10/20 单",desk.notifications()[0]["short"])
        self.assertIn("已回 10/20",desk.summary([self.g],now=180)[0])
        for i in range(10,20):
            desk.finish(self.keys[i],"ok","reply",now=240)
        self.assertEqual(desk.tick(249),["final"])
        self.assertEqual(desk.tick(260),[])
        self.assertEqual(len(desk.notifications()),2)

    def test_single_bulk(self):
        k=self.add(task="生成 20 张图片")
        desk.progress(k,9,now=190)
        self.assertFalse(desk.tick(190))
        desk.ingest(k,[streams.event("say","已完成 10/20 张")],now=200)
        self.assertEqual(desk.tick(200),["half"])
        self.assertFalse(desk.tick(210))
        self.assertIn("10/20张",desk.notifications()[0]["text"])
        with self.assertRaises(ValueError):
            desk.progress(k,9)
        desk.finish(k,"ok","仅完成一半",now=280)
        self.assertEqual(desk.tick(300),["final"])
        msg,_=desk.summary([self.g],now=300)
        self.assertNotIn("已过半",msg)
        self.assertIn("10/20张",msg)
        with self.assertRaisesRegex(ValueError,"数量"):
            desk_api.review(k,True,"")

    def test_long(self):
        self.add()
        self.assertFalse(desk.tick(999))
        self.assertEqual(desk.tick(1000),["timer"])
        self.assertFalse(desk.tick(1901))
        self.assertEqual(desk.tick(2800),["timer"])
        text,active=desk.summary([self.g],now=2800)
        self.assertIn("--smart",text)
        self.assertNotIn("%",text)
        self.assertEqual(active,[self.g])
        self.assertEqual(len(desk.notifications()),1)

    def test_collapse(self):
        k=self.add(task="制作20张")
        desk.progress(k,10,now=999)
        self.assertEqual(desk.tick(1000),["half"])
        self.assertFalse(desk.tick(1002))
        desk.intervene(k,"steer","变更",now=1003)
        self.assertFalse(desk.tick(1004))
        desk.finish(k,"ok","done",now=1200)
        self.assertEqual(desk.tick(1210),["final"])
        self.assertIn("人工干预",desk.notifications()[0]["text"])

    def test_unexplained_stop(self):
        k=self.add()
        desk.intervene(k,"stop",now=106)
        desk.finish(k,"stopped","stop",now=107)
        self.assertFalse(desk.tick(135))
        self.assertEqual(desk.tick(136),["ask"])
        self.assertFalse(desk.tick(1000))
        self.assertIn("询问" if "询问" in desk.notifications()[0]["text"] else "请问",desk.notifications()[0]["text"])

    def test_manual(self):
        for i,(act,note) in enumerate((("takeover",""),("stop","无需处理"),("pause",""),("stop",""))):
            k=self.add(i,group=str(i))
            desk.intervene(k,act,note,now=150)
            desk.finish(k,"stopped","",now=151)
            if i==3:
                desk.intervene(k,"continue","继续",now=160)
        self.assertFalse(desk.tick(300))

    def test_multi_window(self):
        self.add()
        self.add(1,conv="test2")
        self.add(2,conv="test3")
        self.assertEqual(len(desk.query_groups("alpha","test2")),1)
        self.assertFalse(desk.query_groups("other","test2"))
        self.assertEqual(desk.query_groups("alpha","",["job0","job1","job2"]),[])
        self.assertEqual(len(desk.query_groups("alpha","test",["job0","job1","job2"])),1)
        self.assertFalse(desk.query_groups("beta","test",["job0"]))

    def test_listener(self):
        k=self.add()
        desk.finish(k,"ok","完成",now=200)
        desk.tick(208)
        self.assertEqual(desk.listen([self.g],"first",210),[self.g])
        self.assertFalse(desk.listen([self.g],"second",211))
        self.assertFalse(desk.summary([self.g],now=212)[0])
        self.assertIn("完成",desk.summary([self.g],mark=False,now=213)[0])
        self.assertIn("完成",desk.summary([self.g],now=214,listener="first")[0])
        self.assertFalse(desk.summary([self.g],now=260)[0])
        k=self.add(1)
        desk.finish(k,"ok","交付",now=270)
        desk.listen([self.g],"dead",280)
        self.assertIn("交付",desk.summary([self.g],now=311)[0])

    def test_frozen(self):
        self.add()
        desk.group_action(self.g,"freeze")
        with self.assertRaisesRegex(ValueError,"暂停"):
            self.add(1)
        desk.group_action(self.g,"unfreeze")
        self.add(2)

    def test_focus_gate(self):
        k=self.add()
        desk.finish(k,"ok","reply",now=180)
        attention.configure({"backlog":1})
        with self.assertRaisesRegex(ValueError,"待验收"):
            attention.review_guard("demo","")
        attention.review_guard("demo","其他")
        desk_api.review(k,True,"")
        attention.review_guard("demo","")


class Streams(Fixture):
    def test_projection(self):
        k=self.add()
        reader=streams.Reader("codex")
        blob="复核中文 "+("y "*42000)
        ls=[
        {"type":"item.started","item":{"id":"c","type":"command_execution","command":"printf 测试"}},
        {"type":"item.completed","item":{"type":"reasoning","text":"DO NOT COPY"}},
        {"type":"item.completed","item":{"id":"c","type":"command_execution","command":"printf 测试","exit_code":0,"aggregated_output":blob}},
        {"type":"item.completed","item":{"type":"agent_message","text":"已完成"}}]
        data="\n".join(json.dumps(x,ensure_ascii=False) for x in ls).encode()
        for start in range(0,len(data),31):
            chunk=data[start:start+31]
            desk.ingest(k,list(reader.feed(chunk,end=(start+31>=len(data)))))
        result=desk.timeline(k)
        cmd=result["items"][1]
        self.assertEqual([e["kind"] for e in result["items"]],["user","command","say"])
        self.assertEqual(cmd["more"],len(blob))
        first=desk.timeline(k,seq=cmd["seq"])["content"]
        second=desk.timeline(k,seq=cmd["seq"],offset=len(first))["content"]
        self.assertEqual(first+second,"printf 测试\n\n"+blob)
        self.assertEqual(len(desk.timeline(k,query="复核中文")["items"]),1)
        self.assertEqual(len(desk.timeline(k,before=cmd["seq"])["items"]),1)

    def test_streaming_output(self):
        k=self.add()
        reader=streams.Reader("codex")
        def send(*ls):
            data="".join(json.dumps(it)+"\n" for it in ls)
            desk.ingest(k,list(reader.feed(data.encode())))
        send({"type":"item.started","item":{"id":"c","type":"command_execution","command":"run verification"}},
             {"type":"bus.stream","kind":"command","item_id":"c","delta":"file 1\n"},
             {"type":"bus.stream","kind":"command","item_id":"c","delta":"file 2\n"})
        cmd=desk.timeline(k)["items"][-1]
        self.assertIn("file 2",desk.timeline(k,seq=cmd["seq"])["content"])
        send({"type":"item.completed","item":{"id":"c","type":"command_execution","command":"run verification","aggregated_output":"file 1\nfile 2\n","exit_code":0}},
             {"type":"bus.stream","kind":"say","item_id":"s","delta":"第一批"},
             {"type":"bus.stream","kind":"say","item_id":"s","delta":"已完成"})
        self.assertEqual(desk.timeline(k)["items"][-1]["text"],"第一批已完成")
        send({"type":"item.completed","item":{"id":"s","type":"agent_message","text":"第一批已完成。"}})
        lines=desk.timeline(k)["items"]
        self.assertEqual([e["kind"] for e in lines],["user","command","say"])
        self.assertEqual(lines[-1]["text"],"第一批已完成。")
        self.assertEqual(desk.timeline(k,seq=cmd["seq"])["content"].count("file 1"),1)

    def test_filter(self):
        for raw in ("Authorization: Bearer abcdefghij","api_key=abcdefghij",'{"password":"abcdefghij"}',"--token abcdefghij","?sig=abcdefghij","sk-abcdefghij","Cookie: x=abcdefghij","<think>abcdefghij</think>","OPENAI_API_KEY=abcdefghij"):
            self.assertNotIn("abcdefghij",streams.clean(raw),raw)
        self.assertNotIn("a"*330,streams.clean("a"*400))

    def test_public_json(self):
        raw=json.dumps({"command":"echo hello","headers":{"Authorization":"Bearer test-private"},"cookie":"a=private; b=more","tokens":8,
            "output":[{"type":"thinking","text":"private"},{"command":"ok","accessToken":"private"}]})
        public=streams.public_json(raw)
        self.assertNotIn("private",public)
        self.assertNotIn("more",public)
        self.assertEqual(json.loads(public)["tokens"],8)
        self.assertFalse(streams.public_json('{"method":"item/reasoning/textDelta","params":{"text":"private"}}'))
        self.assertFalse(streams.public_json('{"step_update":{"step_type":"thinking","text_delta":"private"}}'))
        chunks=b"visible\n-----BEGIN PRIVATE KEY-----\nnever reveal\n-----END PRIVATE KEY-----\n<think>\nnever show\n</think>ok\n"
        rows=list(streams.Reader("generic").feed(chunks))
        self.assertNotIn("never",str(rows))
        self.assertIn("ok",str(rows))

    def test_several_formats(self):
        for obj in (dict(type="text",part=dict(text="你好")),dict(type="assistant",message={"content":[{"type":"text","text":"你好"}]}),
                    dict(event="step_update", step_update={"step_type":"agent_response","text_delta":"你好","state":"DONE"})):
            self.assertEqual(list(streams.Reader("generic").parse(obj))[0]["text"],"你好")
        self.assertEqual(list(streams.Reader("generic").feed(b"raw\n"))[0]["kind"],"stdout")

    def test_fake_process(self):
        k=self.add()
        script="""import sys,json
print(json.dumps(dict(type="item.completed",item=dict(type="agent_message",text="hello"))))
print("warn",file=sys.stderr,end="")
"""
        with patch.object(agentbus,"_CUR",{"work_id":k}):
            agentbus._run("generic",[sys.executable,"-c",script])
        self.assertEqual([e["text"] for e in desk.timeline(k)["items"]][-2:],["hello","warn"])

    def test_advisory_only_on_third_distinct_request(self):
        k=self.add()
        w=health.ErrorWatch(k)
        for line in [{"type":"error","message":"429"},{"type":"turn.failed","error":{"message":"429"}}]:
            self.assertIsNone(w.feed(0,json.dumps(line)+"\n",True,now=100))
        self.assertIsNone(w.feed(1,"status code 502\n",now=101))
        self.assertEqual(desk.notifications(),[])
        event=w.feed(1,"HTTP 503\n",now=102)
        self.assertNotIn("hold",event)
        self.assertIn("429 / 502 / 503",event["message"])
        self.assertFalse(desk.jobs()[0].get("blocked"))
        for i in range(4,10):
            w.feed(1,"HTTP 503 request_id=r"+str(i)+"\n",now=100+i)
        self.assertEqual(len(desk.notifications(now=115)),1)
        self.assertEqual(desk.notifications(now=170),[])
        self.assertTrue(any("503" in x["text"] for x in desk.timeline(k)["items"]))
        self.assertFalse(desk.gate(self.g))
        self.assertEqual(desk_api.pulse()["holds"],[])

    def test_fast_exit_preserves_result_and_reports_failed_attempts(self):
        k=self.add()
        with patch.object(agentbus,"_CUR",{"work_id":k}):
            result=agentbus._run("generic",[sys.executable,"-c","import sys;sys.stderr.write('HTTP 429\\nHTTP 502\\nHTTP 503');sys.exit(9)"])
        self.assertEqual(result.returncode,9)
        self.assertEqual(len(desk.notifications()),1)
        self.assertFalse(desk_api.state()["holds"])

    def test_exhausted_once_and_recovery_resets_in_same_chunk(self):
        k=self.add()
        w=health.ErrorWatch(k)
        def emit(msg):
            return json.dumps(dict(type="error",message=msg))+"\n"
        completed='{"type":"turn.completed"}\n'
        w.feed(0,emit("HTTP 429")+emit("HTTP 502")+completed+emit("HTTP 503"),True)
        self.assertEqual(desk.notifications(),[])
        line=emit("exceeded retry limit HTTP 429")
        w.feed(0,line+line+completed+emit("HTTP 503")+emit("HTTP 503")+emit("HTTP 503"),True)
        self.assertEqual(len(desk.notifications()),2)
        self.assertEqual(desk_api.state()["holds"],[])
        self.assertEqual(desk.jobs()[0]["state"],"running")

    def test_streak_spans_short_jobs_but_is_scoped_and_time_bounded(self):
        start=time.time()
        for i,at in enumerate([0,180,325]):
            health.ErrorWatch(self.add(i)).feed(1,"HTTP 429\n",now=start+at)
        health.ErrorWatch(self.add(3,model="other")).feed(1,"HTTP 429\n",now=start+326)
        self.assertEqual(desk.notifications(now=start+327),[])
        health.ErrorWatch(self.add(4)).feed(1,"HTTP 503\n",now=start+328)
        self.assertEqual(len(desk.notifications(now=start+329)),1)
        self.assertIn("429 / 503",desk.notifications(now=start+329)[0]["text"])
        desk.success(self.keys[-1])
        health.ErrorWatch(self.add(5)).feed(1,"HTTP 429\n",now=start+330)
        self.assertEqual(len(desk.notifications(now=start+330)),1)

    def test_v5_health_lock_migration_leaves_user_pause_and_history(self):
        k=self.add()
        desk.group_action(self.g,"freeze")
        with desk.db(True) as c:
            c.execute("PRAGMA user_version=5")
            c.execute("INSERT OR REPLACE INTO limits VALUES ('writer|',3,?,'[\"429\"]',1,'legacy')",(time.time(),))
            c.execute("UPDATE work SET blocked=1 WHERE id=?",(k,))
            c.execute("DROP TABLE IF EXISTS request_streaks")
        desk._OPEN.discard(str(desk.file()))
        self.assertEqual(desk_api.pulse()["holds"],[])
        self.assertFalse(desk.circuit("writer",""))
        self.assertIsNone(desk.preflight("writer",""))
        self.assertEqual(desk.gate(self.g),"这组已暂停接单")
        with desk.db() as c:
            self.assertFalse(c.execute("SELECT 1 FROM limits WHERE hold=1").fetchone())
            self.assertEqual(desk.get(c,k)["task"],"请核对稿件")
        desk.group_action(self.g,"unfreeze")
        self.assertFalse(desk.gate(self.g))
        self.assertEqual(desk.jobs()[0].get("blocked",0),0)
        self.assertTrue(desk.timeline(k)["items"])

    def test_duplicate_requests_do_not_count_twice_or_wake_lead(self):
        k=self.add(now=time.time())
        watch=health.ErrorWatch(k)
        for i in (1,1,2,2):
            watch.feed(1,f"HTTP 429 request_id=sample-{i}\n")
        self.assertEqual(desk.notifications(),[])
        watch.feed(1,"HTTP 503 request_id=sample-3\n")
        self.assertEqual(len(desk.notifications()),1)
        self.assertEqual(desk.collect([self.g])[0],[])
        watch.feed(0,'{"type":"turn.completed"}\n',True)
        for i in (1,2,3):
            watch.feed(1,f"HTTP 429 request_id=new-{i}\n")
        self.assertEqual(len(desk.notifications()),2)
        desk.finish(k,"ok","正常交付")
        self.assertEqual(desk.tick(time.time()+10),["final"])
        self.assertIn("正常交付",desk.summary([self.g])[0])

    def test_notification_write_failure_is_not_a_stop_signal(self):
        import sqlite3
        k=self.add()
        with patch.object(desk,"failure",side_effect=sqlite3.OperationalError("busy")), \
                patch.object(agentbus,"_CUR",{"work_id":k}),contextlib.redirect_stderr(io.StringIO()):
            result=agentbus._run("generic",[sys.executable,"-c","import sys;print('HTTP 429',file=sys.stderr);print('recovered')"])
        self.assertEqual(result.returncode,0)
        self.assertIn("recovered",result.stdout)

    def test_non_http_failures_warn_without_changing_state(self):
        k=self.add()
        w=health.ErrorWatch(k)
        w.feed(1,"connection closed\n"*6)
        self.assertEqual(len(desk.notifications()),1)
        self.assertEqual(desk.jobs()[0]["state"],"running")
        self.assertFalse(desk.holds())


class Capsule(Fixture):
    def add_samples(self,items):
        from contextlib import closing
        with closing(attention.connect()) as c:
            c.executemany("INSERT INTO samples VALUES(?,?,?,?,?,?)",
                [(start+i,10,name,kind,1,0) for start,n,name,kind in items for i in range(0,n,10)])
            c.commit()

    def test_actual_desktop_mixture_and_broken_queue(self):
        import dispatch_queue
        self.add()
        attention.configure({"enabled":True})
        dispatch_queue.sweep(95)
        names=[
            ("TencentMeeting","com.tencent.meeting",400),
            ("Codex","com.openai.codex",0),
            ("WeChat","com.tencent.xinWeChat",1),
            ("Microsoft Edge","com.microsoft.edgemac",1),
            ("腾讯会议","com.tencent.meeting",0)]
        class OneTick(BaseException):pass
        for i,identity in enumerate(names):
            with patch.object(attention,"front",return_value=identity),patch.object(time,"time",return_value=100+i*10), \
                    patch.object(time,"sleep",side_effect=OneTick),patch.object(dispatch_queue,"sweep",side_effect=ValueError), \
                    contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(OneTick):
                    desk_api.daemon()
                with self.assertRaises(OneTick):
                    attention.capture_loop()
        data=attention.metrics(now=140,period="hour")
        self.assertEqual(data["by"],{"会议":10,"AI":10,"沟通":10,"浏览":10})
        self.assertEqual(data["apps"],[("腾讯会议",10),("Codex",10),("微信",10),("Microsoft Edge",10)])
        self.assertEqual((data["switches"],data["focused"],data["peak"]),(3,0,1))
        self.assertFalse(data["unavailable"])

    def test_short_switches_and_live_intervals(self):
        attention.configure({"enabled":True})
        for i,name in enumerate(["Codex"]*5+["微信"]+["Microsoft Edge"]*2+["腾讯会议"]*33):
            attention.sample(100+i,lambda:(name,"app.id",1))
            full=attention.metrics(now=100+i,period="hour")
            mini=attention.metrics(now=100+i,period="hour",compact=True)
            self.assertEqual(full["total"],i)
            self.assertEqual(full["total"],mini["total"])
            self.assertNotIn("latest",mini)
            self.assertFalse(mini["unavailable"])
        self.assertEqual(full["by"],{"AI":5,"沟通":1,"浏览":2,"会议":32})
        self.assertEqual(full["latest"],dict(app="腾讯会议",t=140))
        self.assertEqual(full["switches"],3)
        with contextlib.closing(attention.connect()) as c:
            self.assertLessEqual(c.execute("SELECT COUNT(*) FROM samples").fetchone()[0],7)
        with patch.object(time,"time",return_value=140):
            attention.configure({"paused":True})
        self.assertEqual(attention.metrics(now=200,period="hour")["total"],40)

    def test_bad_legacy_rows_and_self_never_green(self):
        attention.configure({"enabled":True})
        self.add_samples([(100,360,"agentbus","AI")])
        attention.sample(460,lambda:("Bus","app.agentbus.desktop",0))
        data=attention.metrics(now=461,period="hour")
        self.assertEqual((data["ignored"],data["focused"],data["total"]),(360,0,0))
        self.assertEqual(data["apps"],[])
        self.assertFalse(data["unavailable"])
        with contextlib.closing(attention.connect()) as c:
            self.assertEqual(c.execute("SELECT sum(secs) FROM samples").fetchone()[0],360)
        self.assertTrue(attention.metrics(now=500,period="hour",compact=True)["unavailable"])
        attention.sample(505,lambda:("微信","com.tencent.xinwechat",0))
        attention.sample(507,lambda:("微信","com.tencent.xinwechat",0))
        self.assertEqual(attention.metrics(now=507,period="hour")["total"],2)

    def test_interruption_sleep_and_recovery(self):
        attention.configure({"enabled":True})
        for t in [100,101,200,202]:
            attention.sample(t,lambda:("Codex","com.openai.codex",0))
        attention.sample(203,Mock(side_effect=OSError("transient")))
        data=attention.metrics(now=204,period="hour")
        self.assertTrue(data["unavailable"])
        self.assertEqual(data["total"],3)
        attention.sample(204,lambda:("微信","wx",1))
        attention.sample(205,lambda:("微信","wx",1))
        data=attention.metrics(now=205,period="hour")
        self.assertFalse(data["unavailable"])
        self.assertEqual(data["total"],4)
        self.assertEqual(data["switches"],0)

    def test_bad_work_db_exclusion_and_no_domain(self):
        attention.configure({"enabled":True,"exclude":["WeChat","腾讯会议"]})
        desk.file().write_bytes(b"invalid")
        with patch.object(attention,"domain",side_effect=AssertionError):
            for i,name in enumerate([("WeChat","com.tencent.xinwechat"),("TencentMeeting","com.tencent.meeting"),
                                      ("Edge","com.microsoft.edgemac"),("Edge","com.microsoft.edgemac")]):
                attention.sample(100+i,lambda:(*name,1))
        d=attention.metrics(now=104,period="hour")
        self.assertEqual(d["apps"],[("Microsoft Edge",1)])
        self.assertNotIn("微信",json.dumps(d,ensure_ascii=False))
        self.assertFalse(d["unavailable"])


    def test_short_work_explains_zero_without_combining_apps(self):
        attention.configure({"enabled":True})
        self.add_samples([(100,130,"Codex","AI"),(230,60,"Pages","创作"),(290,100,"微信","沟通")])
        d=attention.metrics(now=390,period="hour")
        self.assertEqual((d["focused"],d["work"],d["longest_single"]),(0,190,130))
        self.assertEqual(d["longest"],190)
        self.assertEqual(d["threshold"],180)
        self.assertEqual(attention.metrics(now=390,period="hour",compact=True)["focused"],0)

    def test_attention_run_explanation_respects_gaps_and_window(self):
        self.add_samples([(100,120,"Codex","AI"),(221,150,"Codex","AI"),(371,30,"Edge","浏览")])
        d=attention.metrics(now=410,period="hour")
        self.assertEqual(d["focused"],0)
        self.assertEqual(d["longest_single"],150)
        self.assertEqual(attention.metrics(now=3900,period="hour")["longest_single"],71)
        self.assertEqual(attention.metrics(now=3999,period="hour")["longest_single"],0)

    def test_capsule_consecutive_only(self):
        attention.configure({"enabled":True})
        self.add_samples([(100,180,"Pages","创作"),(280,170,"Codex","AI"),(450,50,"Keynote","创作"),
                          (500,20,"离开","离开"),(520,190,"微信","沟通"),(710,40,"Pages","创作")])
        d=attention.metrics(now=750,period="hour")
        self.assertEqual((d["focused"],d["total"],d["mix"]["专注"]),(180,450,180)) # 离开前 180 秒没有键鼠操作，也算离开
        self.assertEqual(d["mix"]["创作"],40)
        self.assertEqual(d["by"]["创作"],220)
        self.assertEqual(sum(sum(b["mix"].values()) for b in d["bars"]),650)
        with patch.object(attention.time,"time",return_value=750):
            attention.configure({"custom":{"微信":"创作"}})
        self.assertEqual(attention.metrics(now=750,period="hour")["focused"],370)

    def test_capsule_gap_and_boundary(self):
        attention.configure({"enabled":True})
        self.add_samples([(100,200,"Pages","创作"),(310,90,"Pages","创作"),(420,90,"Pages","创作")])
        # 一小时从第 230 秒开始。已跨界的首段只有 70 秒计入，后两段不能跨缺口合并。
        d=attention.metrics(now=3830,period="hour")
        self.assertEqual(d["total"],250)
        self.assertEqual(d["focused"],70)
        self.assertEqual(attention.metrics(now=279,period="hour")["focused"],0)
        self.assertEqual(attention.metrics(now=280,period="hour")["focused"],180)

    def test_capsule_no_probe_or_personal_data(self):
        self.assertEqual(desk_api.request("GET","capsule",{}),{"enabled":False})
        self.assertFalse(attention.location().exists())
        attention.configure({"enabled":True,"paused":True,"custom":{"private.test":"创作"},"exclude":["hide"]})
        self.add_samples([(1000,210,"private.test","浏览")])
        with patch.object(attention.time,"time",return_value=1490),patch.object(attention,"front",side_effect=AssertionError):
            brief=desk_api.request("GET","capsule",{})
            full=desk_api.request("GET","activity",{"period":"hour"})
        self.assertTrue(brief["paused"])
        self.assertEqual(brief["focused"],full["focused"])
        self.assertEqual(brief["bins"],[bar["mix"] for bar in full["bars"]])
        self.assertNotIn("private",json.dumps(brief))
        self.assertNotIn("hide",json.dumps(brief))
        attention.configure({"enabled":False})
        self.assertEqual(desk_api.request("GET","capsule",{}),{"enabled":False})


class Local(Fixture):
    def test_optin(self):
        f=Mock(return_value=("工作编辑器","com.app",0))
        now=int(time.time())-290
        attention.sample(now,f)
        f.assert_not_called()
        attention.configure(dict(enabled=True,custom={"工作编辑器":"创作"},exclude=["私人"]))
        attention.sample(now,f)
        attention.sample(now+10,lambda:("微信","wx",1))
        attention.sample(now+20,lambda:("视频号","vid",0))
        attention.sample(now+30,lambda:("私人","com.private",0))
        attention.sample(now+240,lambda:("Editor","sec",200))
        attention.sample(now+250,f)
        result=attention.metrics(2)
        self.assertEqual(result["total"],20)
        self.assertEqual(result["by"]["离开"],10)
        self.assertEqual(result["switches"],1)
        self.assertNotIn("私人",json.dumps(result["apps"],ensure_ascii=False))
        attention.configure({"paused":True})
        attention.sample(now+260,f)
        self.assertEqual(f.call_count,2)
        attention.erase()
        self.assertEqual(attention.metrics(2)["total"],0)
        self.assertFalse(attention.prefs()["enabled"])

    def test_handoff(self):
        f=self.root/"交接.md"
        f.write_text("开工\n## 今天\n检查图片。\napi_key=test-private")
        config.save_json(self.root/"项目.json",{"交接记录":"交接.md","开工必读":"开工.md"})
        brief=config.project_brief(self.root)
        self.assertIn("开工.md",brief)
        self.assertIn("检查图片",brief)
        self.assertNotIn("test-private",brief)
        (self.root/"link.md").symlink_to(f)
        config.save_json(self.root/"项目.json",{"交接记录":"link.md"})
        self.assertFalse(config.last_handoff(self.root))

    def test_intervals(self):
        t=int(time.time())
        attention.configure(dict(enabled=True))
        k=self.add()
        for i,app in enumerate(("编辑","Codex","微信","视频号","Pages")):
            attention.sample(t-3605+i*10,lambda:(app,app,0))
        r=attention.metrics(now=t,period="hour")
        self.assertEqual(r["total"],35)
        self.assertEqual(len(r["bars"]),60)
        self.assertEqual(r["bars"][0]["peak"],1)
        self.assertEqual(r["bars"][0]["working"],1)
        self.assertEqual(sum(r["bars"][0]["by"].values()),35)
        self.assertEqual(r["overlap"],20)
        self.assertEqual(r["switches"],3)
        self.assertEqual(r["longest"],10)
        self.assertEqual(attention.metrics(period="am")["total"]+attention.metrics(period="pm")["total"],attention.metrics()["total"])
        attention.configure(dict(custom={"微信":"创作"}))
        self.assertEqual(attention.metrics(now=t,period="hour")["overlap"],10)
        attention.configure(dict(custom={}))
        self.assertEqual(attention.metrics(now=t,period="hour")["overlap"],20)
        attention.configure(dict(mode="focus"))
        self.assertTrue(config.load_json(config.CONFIG,{})["settings"]["hud"]["focus"])

    def test_memory(self):
        text="封面文字应当控制行数"
        item=knowledge.propose("demo",self.root,text,scope="batch",batch="B")
        self.assertEqual(item["id"],knowledge.propose("demo",self.root,text,scope="batch",batch="B")["id"])
        self.assertFalse(knowledge.entries("demo",self.root,"B"))
        knowledge.review("demo",self.root,item["id"],True)
        self.assertFalse(knowledge.entries("demo",self.root,"A"))
        self.assertFalse(knowledge.entries("demo2",self.root,"B"))
        self.assertIn(text,knowledge.brief("demo",self.root,"writer","B","封面",""))
        self.assertNotIn(text,knowledge.brief("demo",self.root,"writer","B","录音",""))
        knowledge.review("demo",self.root,item["id"],False)
        self.assertFalse(knowledge.entries("demo",self.root,"B"))

    def test_references_and_link_boundaries(self):
        (self.root/"real.md").write_text("内容")
        (self.root/"fake.md").symlink_to(self.root/"real.md")
        with patch.object(config,"manifest",return_value={"开工必读":["real.md","fake.md","../secret.md",".private.md","not.py"]}):
            self.assertEqual(len(list(knowledge.documents(self.root))),1)
        k=self.add()
        with self.assertRaises(ValueError):
            desk_api.evidence(k,["fake.md"])
        desk_api.evidence(k,["real.md"])
        desk.finish(k,"ok","done",now=180)
        (self.root/"real.md").write_text("changed")
        with self.assertRaisesRegex(ValueError,"变更"):
            desk_api.review(k,True,"")

    def test_no_focus_tool(self):
        with self.assertRaisesRegex(ValueError,"未知操作"):
            desk_api.operate(dict(action="activity",project="通用"))

