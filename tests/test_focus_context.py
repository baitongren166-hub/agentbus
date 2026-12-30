"""在隔离的前台时间线、工单库和轮次元数据上复现跨应用与跨项目。"""
import contextlib
import datetime as dt
import json
import os
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"core"))
import attention, config, desk, desk_api, focus_context as scope


class FocusContext(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base=Path(temp.name)
        self.home=self.base/".agentbus"
        self.now=int(time.time())
        self.a=self.base/"alpha"
        self.b=self.base/"beta"
        for p in (patch.dict(os.environ,{"HOME":str(self.base),"AGENTBUS_HOME":str(self.home)},clear=True),
                  patch.object(config,"HOME",self.home),patch.object(config,"CONFIG",self.home/"config.json"),
                  patch.object(config,"ROOMS_FILE",self.home/"rooms.json"),
                  patch.object(config,"PROJECTS",self.home/"projects.json")):
            p.start()
            self.addCleanup(p.stop)
        config.save_json(config.PROJECTS,{"甲项目":{"root":str(self.a)},"乙项目":{"root":str(self.b)},"_current":"乙项目"})
        attention._reset()
        self.addCleanup(attention._reset)
        attention.configure({"enabled":True})

    def event(self,name,offset,project="",sid=""):
        with patch.object(scope,"resolve",return_value=scope.tokens(project,sid)):
            attention.sample(self.now+offset,lambda:(name,"com.example",0))

    def hour(self,t,compact=False):
        return attention.metrics(now=self.now+t,compact=compact,period="hour")

    def test_cross_app_same_project_uses_short_spells_without_fragmentation(self):
        for i,name in enumerate(["Codex","Antigravity","Perplexity","Codex","Antigravity","Codex"]):
            self.event(name,i*10,"甲项目","private-"+name)
        d=self.hour(50)
        self.assertEqual(d["work"],50)
        self.assertEqual(d["effective"],{"seconds":50,"total":50,"span":3600,"away":0,"longest":50})
        f=d["fragmentation"]
        self.assertEqual([f[k] for k in ("total","interruptions","project_changes","app_changes","handoffs")],[0,0,0,4,4])
        self.assertEqual(d["control"]["observed_projects"],1)
        self.assertEqual(d["control"]["unassigned"],0)
        self.assertFalse(any("频繁" in x for x in d["hints"]))
        mini=self.hour(50,True)
        self.assertEqual(mini["work"],50)
        self.assertEqual(mini["breaks"],0)
        self.assertEqual(sum(b.get("AI",0) for b in mini["work_bins"]),50)
        self.assertEqual(mini["work_bins"],[b["by"] for b in d["bars"]])
        for private in ("private-","甲项目","Codex","Antigravity","Perplexity","root","sid"):
            self.assertNotIn(private,json.dumps(mini,ensure_ascii=False))
        with contextlib.closing(attention.connect()) as c:
            saved=str(c.execute("SELECT * FROM contexts").fetchall())
        self.assertNotIn("private-",saved)
        self.assertNotIn("甲项目",saved)

    def test_project_switch_inside_same_app_and_interruptions_are_separate(self):
        samples=[("Codex","甲项目","a"),("Codex","甲项目","b"),("Codex","乙项目","c"),
                 ("微信","",""),("腾讯会议","",""),("Antigravity","乙项目","d"),("剪映专业版","",""),
                 ("Codex","甲项目","e"),("Safari","",""),("Safari","","")]
        for i,x in enumerate(samples):
            self.event(x[0],10*i,x[1],x[2])
        d=self.hour(90)
        self.assertEqual(d["effective"],dict(seconds=60,total=90,span=3600,away=0,longest=20))
        f=d["fragmentation"]
        self.assertEqual((f["total"],f["interruptions"],f["project_changes"],f["session_changes"]),(4,2,2,2))
        self.assertEqual(d["control"]["observed_projects"],2)
        self.assertEqual(d["control"]["unassigned"],10)
        self.assertEqual(sum(b["breaks"] for b in d["bars"]),4)
        self.assertEqual(self.hour(90,True)["breaks"],4)

    def test_no_guesses_on_history_idle_pause_and_unknown_clients(self):
        self.event("Codex",0,"甲项目","a")
        self.event("Perplexity",10)
        self.event("Antigravity",20)
        self.event("Codex",30,"甲项目","b")
        self.event("Codex",40,"甲项目","b")
        attention.sample(self.now+241,lambda:("Codex","com.openai.codex",200))
        self.event("Codex",251,"乙项目","c")
        self.event("Codex",261,"乙项目","c")
        d=self.hour(261)
        self.assertEqual(d["effective"]["seconds"],50)
        self.assertEqual(d["fragmentation"]["total"],0)
        self.assertEqual(d["control"]["unassigned"],20)
        self.assertEqual(d["control"]["observed_projects"],2)
        self.assertEqual(d["by"]["离开"],10)
        attention.configure({"paused":True})
        with patch.object(scope,"resolve",side_effect=AssertionError("no context during pause")):
            attention.sample(self.now+270,lambda:("Codex","com.openai.codex",0))
        attention.erase()
        with contextlib.closing(attention.connect()) as c:
            self.assertEqual(c.execute("select count(*) from contexts").fetchone()[0],0)
        self.assertEqual(self.hour(280)["total"],0)

    def test_hour_counts_absence_and_settles_the_idle_tail(self):
        """人走开的一小时不能显示成八成在工作：离开进分母，判定前那三分钟没操作也算离开。"""
        def add(*rows):
            with contextlib.closing(attention.connect()) as c:
                c.execute("delete from samples")
                c.executemany("insert into samples values(?,?,?,?,0,0)",[(self.now-3600+t,n,app,kind) for t,n,app,kind in rows])
                c.commit()
        add((0,2760,"离开","离开"),(2760,660,"Codex","AI"),(3420,180,"微信","沟通"))
        d=self.hour(0)
        self.assertEqual((d["effective"]["seconds"],d["total"],d["effective"]["span"],d["effective"]["away"]),(660,840,3600,2760))
        mini=self.hour(0,True)
        self.assertEqual((mini["work"],mini["span"],mini["away"]),(660,3600,2760))
        # 碰一下就走：240 秒里只有前 60 秒真的在操作
        add((0,240,"Codex","AI"),(240,3360,"离开","离开"))
        d=self.hour(0)
        self.assertEqual((d["effective"]["seconds"],d["by"]["离开"]),(60,3540))
        # 听会不碰键鼠是正常的，切出来才判离开，会议时间不扣
        add((0,900,"腾讯会议","会议"),(900,2700,"离开","离开"))
        self.assertEqual(self.hour(0)["by"]["会议"],900)
        day=attention.metrics(now=self.now,period="day")
        self.assertEqual(day["effective"]["span"],day["total"])
        with contextlib.closing(attention.connect()) as c: # 原始记录不动
            self.assertEqual(c.execute("select secs from samples order by t").fetchone()[0],900)

    def test_control_uses_outstanding_deliveries_not_superseded_or_reviewed(self):
        with desk.db(True) as c:
            for group,project in [("g","甲项目"),("other","乙项目")]:
                c.execute("INSERT INTO groups(g,owner,project) VALUES(?,?,?)",(group,"codex",project))
            for i,(g,state,review) in enumerate([("g","running",None),("g","queued",None),("other","running",None),
                       ("g","replied",None),("other","replied","accepted"),("other","replied","changes"),
                       ("g","replied",None),("g","failed",None),("g","replied",None)]):
                end=None if state in {"running","queued"} else self.now-(8500 if i==8 else 10)
                c.execute("insert into work(id,g,agent,state,review,start,end) values(?,?,?,?,?,?,?)",
                          (str(i),g,"worker",state,review,self.now-(8600 if i==8 else 60),end))
            c.execute("insert into follows(parent,child) values('6','3')")
        data=self.hour(0)
        stats=data["control"]
        self.assertTrue(stats["available"])
        self.assertEqual([stats[k] for k in ("running","queued","parallel_projects","waiting","changes","failed","dispatched")],[2,1,2,1,1,1,8])
        self.assertEqual(self.hour(0,True)["waiting"],1)
        self.assertNotIn("甲项目",json.dumps(stats,ensure_ascii=False))
        with desk.db() as c:
            self.assertEqual(c.execute("select count(*) from work").fetchone()[0],9)
            self.assertEqual(c.execute("select count(*) from notes").fetchone()[0],0)

    def test_old_45_minutes_recompute_legacy_without_context(self):
        with contextlib.closing(sqlite3.connect(attention.location())) as c:
            c.execute("create table samples(t integer primary key,secs integer,app text,category text,parallel integer,waiting integer)")
            t=self.now-2748
            for i in range(8):
                for name,category,duration in (("Codex","AI",85-int(i==7)),("微信","沟通",213),("Safari","浏览",37-int(i>=6)),("Finder","其他",9-int(i==7))):
                    for start in range(0,duration,10):
                        c.execute("INSERT INTO samples VALUES(?,?,?,?,0,0)",(t+start,min(10,duration-start),name,category))
                    t+=duration
            c.commit()
        with patch.object(attention,"_heartbeat",self.now):
            result=self.hour(0)
            mini=self.hour(0,True)
        self.assertEqual(result["effective"]["seconds"],679)
        self.assertEqual(result["total"],2748)
        self.assertEqual(result["focused"],0) # compatibility only
        self.assertEqual(round(mini["work"]/mini["total"]*100),25)
        self.assertEqual(result["fragmentation"]["project_changes"],0)
        self.assertEqual(result["control"]["unassigned"],679)
        self.assertFalse(desk.file().exists())

    def test_only_foreground_interaction_assigns_a_project_not_background_file_change(self):
        def fake(sid,where,t,source="vscode"):
            f=self.base/".codex/sessions/2001/01/01"/(sid+".jsonl")
            f.parent.mkdir(parents=True,exist_ok=True)
            dtstr=dt.datetime.fromtimestamp(self.now+t,dt.timezone.utc).isoformat()
            f.write_text(json.dumps({"type":"session_meta","payload":{"id":sid,"source":source,"cwd":str(where)}})+"\n"
                 +json.dumps({"timestamp":dtstr,"type":"event_msg","payload":{"type":"task_started"}})+"\n"
                 +json.dumps({"type":"response_item","payload":{"output":"private-bg"}})+"\n")
            return f
        fake("desktop-A",self.a,-1)
        fake("background",self.b,-515)
        fake("worker",self.b,0,"exec")
        fake("raw-cli",self.b,0,"cli")
        one=scope.resolve("com.openai.codex",self.now)
        self.assertEqual(one,scope.tokens("甲项目","codex:desktop-A"))
        fake("other-desktop",self.b,-1)
        self.assertEqual(scope.resolve("com.openai.codex",self.now+3),("",""))
        self.assertEqual(scope.resolve("org.unsupported",self.now),("",""))
        self.assertEqual(scope.resolve("com.openai.codex",self.now+360),("",""))

    def test_cross_agent_confirmation_and_ambiguous_project(self):
        sid="uuid-from-other-session"
        path=self.base/".gemini/antigravity/brain"/sid/".system_generated/logs/transcript.jsonl"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(dict(type="USER_INPUT",source="USER_EXPLICIT",created_at=dt.datetime.fromtimestamp(self.now,dt.timezone.utc).isoformat(),content="private"))+"\n")
        config.save_json(self.home/"joined.json",{sid[:12]:{"agent":"gemini","cwd":str(self.a)}})
        self.assertEqual(scope.resolve("com.google.antigravity",self.now),scope.tokens("甲项目","gemini:"+sid))
        config.save_json(self.home/"joined.json",{sid[:12]:{"agent":"other","cwd":str(self.a)}})
        self.assertEqual(scope.resolve("com.google.antigravity",self.now+3)[0],"")
        self.assertEqual(scope.tokens("通用","a")[0],"")
        self.assertEqual(scope.tokens("甲项目","a")[0],scope.tokens("甲项目","b")[0])

    def test_purge_context_on_retention_and_no_false_transition_at_window(self):
        for i in range(4):
            self.event("Codex",i*10,"甲项目" if i==0 else "乙项目",str(i))
        d=self.hour(3610)
        self.assertEqual(d["fragmentation"]["project_changes"],0)
        with patch("time.time",return_value=self.now+86420):
            attention.configure({"retention":1})
        with contextlib.closing(attention.connect()) as c:
            self.assertEqual(c.execute("select count(*) from contexts where t<?",(self.now+20,)).fetchone()[0],0)

if __name__=="__main__":
    unittest.main()
