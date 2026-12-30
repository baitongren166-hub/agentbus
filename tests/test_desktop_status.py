"""Synthetic desktop databases with the two on-disk schemas. No live clients."""
import os
import json
import sqlite3
import sys
import tempfile
import time
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "core"))
import service
import activity
import config
import presence

OC = ".local/share/opencode/opencode.db"
ZC = ".zcode/cli/db/db.sqlite"


def databases(root):
    def create(path, sql):
        p = root / path
        p.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(p)
        db.executescript(sql)
        return db

    oc = create(OC, """
        create table session_v2(id text primary key, time_busy integer,time_idle integer,time_updated integer,
                              time_archived integer,time_suspended integer,parent_id text, idle_outcome text);
        create table session_message(id text,session_id text,type text,seq integer,time_created integer,time_updated integer,data text);
        create table session_part(session_id text,message_id text,ordinal integer,type text,time_updated integer,data text);
        create table part(time_updated integer,data text);
    """)
    zc = create(ZC, """
        create table session(id text primary key, time_updated integer,time_archived integer,time_deleted integer,parent_id text,last_outcome text);
        create table session_runtime_presence(session_id text,process_id integer);
        create table message(id text,session_id text,sequence integer,time_created integer,time_updated integer,data text);
        create table part(session_id text,message_id text,sequence integer,time_created integer,time_updated integer,data text);
    """)
    return oc, zc


class DesktopStatus(unittest.TestCase):
    def setUp(self):
        ctx = ExitStack()
        self.addCleanup(ctx.close)
        root = Path(ctx.enter_context(tempfile.TemporaryDirectory()))
        ctx.enter_context(patch.dict(os.environ, HOME=str(root), AGENTBUS_HOME=str(root)))
        self.root = root
        self.rows = ctx.enter_context(patch.object(presence, "process_rows", return_value=[]))
        self.front = ctx.enter_context(patch.object(presence, "front", return_value=None))
        self.oc, self.zc = databases(root)
        ctx.callback(self.oc.close)
        ctx.callback(self.zc.close)
        self.t = int(time.time() * 1000)
        self.inst = ctx.enter_context(patch.object(service, "installed", return_value=True))
        for obj, name, value in [
                (activity,"live_sessions",[]),(service,"_away_brief",{}),(service,"_login_ui",None),
                (service,"_balance_ui",None),(service,"deploy_info",None),(service,"brain_brief",None),
                (service,"skill_library",[]),(config,"ledger_read",[]),
                (service,"projects",{}),(config,"projects",{}),(service,"current_project",""),
                (service,"project",("通用",root,root,"")),(service,"board_tail",[]),
                (service,"bill",{}),(service,"sched_brief",{})]:
            ctx.enter_context(patch.object(obj,name,return_value=value))
        for obj, name, value in [(service,"HOME",root),(config,"HOME",root),(config,"CONFIG",root/"config.json"),
                (config,"ROOMS_FILE",root/"rooms.json"),(config,"LEAD_FILE",root/"lead.json"),
                (service,"_buswin",[]),(activity,"SOURCES",{k:activity.SOURCES[k] for k in ("opencode","zcode")}),
                (activity,"LIVE",{}),(service,"_cache",{})]:
            ctx.enter_context(patch.object(obj,name,value))

    def observe(self, agent, expected, working=True):
        self.zc.commit()
        self.oc.commit()
        state = service.state()
        a = next(x for x in state["agents"] if x["id"]==agent)
        self.assertEqual(a["state"]=="working",working, f'{agent} {expected}: {a["state"]}')
        if working:
            self.assertTrue(a["direct"])
            self.assertTrue(any(agent in room["members"] for room in state["rooms"]))
        return a

    def busy_oc(self, age=180, sid="oc"):
        t=self.t-age*1000
        self.oc.execute("insert into session_v2 values(?,?,null,?,null,null,null,null)",(sid,t,t))

    def busy_zc(self, age=180, sid="zc"):
        t=self.t-age*1000
        self.zc.execute("insert into session values(?,?,null,null,null,null)",(sid,t))
        self.zc.execute("insert into session_runtime_presence values(?,?)",(sid,os.getpid()))
        self.zc.execute("""insert into message values('m',?,1,?,?,'{"role":"assistant","time":{}}')""",(sid,t,t))

    def test_oc_long_running(self):
        self.busy_oc()
        self.observe("opencode","long turn")

    def test_zc_long_running(self):
        self.busy_zc()
        self.observe("zcode","long turn")

    def test_oc_ended(self):
        self.busy_oc()
        self.oc.execute("update session_v2 set time_idle=?,idle_outcome='succeeded'",(self.t,))
        self.oc.execute("""insert into session_message values('x','oc','assistant',1,?,?,'{"content":[{"type":"text","text":"ok"}]}')""",(self.t,self.t))
        self.observe("opencode","just finished",False)

    def test_zc_cancelled(self):
        self.busy_zc()
        self.zc.execute("update session set last_outcome='interrupted'")
        self.observe("zcode","cancelled",False)

    def test_idle_windows(self):
        self.oc.execute("insert into session_v2 values('empty',null,null,?,null,null,null,null)",(self.t,))
        self.zc.execute("insert into session values('empty',?,null,null,null,null)",(self.t,))
        self.zc.execute("insert into session_runtime_presence values('empty',?)",(os.getpid(),))
        for k in ('zcode','opencode'):
            self.observe(k,"window only",False)

    def test_oc_without_cli(self):
        self.inst.return_value=False
        self.front.return_value="opencode"
        self.busy_oc()
        a=self.observe("opencode","no CLI")
        self.assertEqual(a["open_via"],["desktop"])
        self.assertFalse(a["installed"])
        self.assertIn("桌面端",a["client_label"])

    def test_oc_two_sessions_and_suspended(self):
        self.busy_oc()
        self.busy_oc(5,"oc2")
        self.oc.execute("update session_v2 set time_idle=? where id='oc'",(self.t,))
        self.observe("opencode","second alive")
        self.oc.execute("update session_v2 set time_suspended=? where id='oc2'",(self.t,))
        self.observe("opencode","suspended",False)

    def test_oc_part_and_completed(self):
        self.busy_oc(8)
        self.oc.execute("""insert into session_part values('oc','x',1,'text',?,'{"type":"text","text":"demo"}')""",(self.t,))
        self.oc.commit()
        self.assertEqual(activity.acts_opencode()[-1][2],"demo")
        self.oc.execute("update session_v2 set time_idle=?",(self.t,))
        self.observe("opencode","part present but ended",False)

    def test_stale_flags(self):
        self.busy_oc(86400)
        self.busy_zc(86400)
        for aid in ["opencode","zcode"]:
            self.observe(aid,"expired",False)

    def test_zc_dead_pid(self):
        self.busy_zc(20)
        self.zc.execute("update session_runtime_presence set process_id=2000000000")
        self.observe("zcode","process gone",False)

    def test_zc_completed_without_outcome(self):
        self.busy_zc()
        self.zc.execute("""update message set data='{"role":"assistant","finish":"stop","time":{"completed":5}}'""")
        self.observe("zcode","message finished",False)

    def test_zc_tool_step(self):
        self.busy_zc()
        self.zc.execute("""update message set data='{"role":"assistant","finish":"tool-calls","time":{"completed":5}}'""")
        self.observe("zcode","calling tools")

    def test_zc_owner(self):
        self.busy_zc()
        pid=os.getpid()
        self.rows.return_value=[(200,1,False,"zcode","/Applications/ZCode.app/Contents/MacOS/ZCode"),
                                (pid,200,False,"node","/bin/node")]
        with patch.object(presence,"_node_title",return_value=True):
            self.assertEqual(self.observe("zcode","app child")["active_via"],["desktop"])
            self.rows.return_value=[(pid,1,True,"node","/bin/node")]
            self.assertEqual(self.observe("zcode","CLI wrapper")["active_via"],["cli"])

    def test_zc_concurrent_clients(self):
        self.busy_zc()
        self.busy_zc(4,"other")
        self.zc.execute("update session_runtime_presence set process_id=? where session_id='other'",(os.getppid(),))
        self.rows.return_value=[(os.getpid(),1,True,"zcode","/bin/zcode"),
                                (os.getppid(),1,False,"zcode","/Applications/ZCode.app/Contents/MacOS/ZCode")]
        a=self.observe("zcode","two owners")
        self.assertEqual(a["active_via"],["cli","desktop"])
        self.zc.execute("update session set last_outcome='completed' where id='other'")
        self.assertEqual(self.observe("zcode","one owner")["active_via"],["cli"])

    def test_background_and_workers(self):
        self.rows.return_value=[(201,1,False,"opencode","/bin/opencode"),
            (202,1,True,"kimi","/bin/kimi",True),(203,202,True,"qwen","/bin/qwen",True)]
        active,desk,cli,_=presence.snapshot({202})
        self.assertFalse(cli or desk or any(active.values()))


    def test_perplexity_actual_turn_survives_app_switch_and_clears_in_wal(self):
        import desktop_clients as clients
        folder=self.root/"Library/Group Containers/group.ai.perplexity.app/Database/Identities/identity-local"
        folder.mkdir(parents=True)
        db=sqlite3.connect(folder/"db.sqlite")
        self.addCleanup(db.close)
        db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE entity_thread(uuid TEXT,contextUUID TEXT,updatedAt TEXT,lastQueryDatetime TEXT,
                isArchived INTEGER,isOwnedByViewer INTEGER,payload TEXT);
            CREATE TABLE entity_remoteQueryEntry(entryUUID TEXT,contextUUID TEXT,updatedAt TEXT,isBackground INTEGER,payload TEXT);
        """)
        now=time.time()
        def row(k,status="PENDING",age=0,archived=0,owner=1):
            payload=json.dumps(dict(status=status,liveUpdatedAt=now-age,text="private synthetic content"))
            db.execute("INSERT INTO entity_thread VALUES(?,?,datetime('now'),datetime('now'),?,?,?)",
                       (k,"ctx-"+k,archived,owner,payload))
        row("end","COMPLETED")
        row("old",age=7200)
        row("other",owner=0)
        row("archived",archived=1)
        row("later",age=-3600)
        row("stop","CANCELLED")
        db.execute("INSERT INTO entity_thread VALUES('bad',null,datetime('now'),datetime('now'),0,1,'{')")
        db.commit()
        with patch.dict(clients._seen,{},clear=True):
            self.front.return_value=clients.observe("Perplexity","ai.perplexity.macv3","",331)
            self.rows.return_value=[(331,1,False,"","")]
            self.assertFalse(self.observe("perplexity","open without a current task",False)["direct"])
            self.front.return_value="codex"
            row("working")
            db.commit()
            card=self.observe("perplexity","genuine background task")
            self.assertTrue(card["in_use"])
            self.assertFalse(card["foreground"] or card["can_dispatch"])
            self.assertEqual(card["active_via"],["desktop"])
            self.assertNotIn("private synthetic",json.dumps(card))
            self.assertNotIn("ctx-working",json.dumps(card))
            self.assertFalse(any(o["agent"]=="perplexity" and o["active"] for o in service.state()["offices"]))
            db.execute("UPDATE entity_thread SET payload=? WHERE uuid='working'",(json.dumps(dict(status="COMPLETED",liveUpdatedAt=now)),))
            db.commit()
            self.assertFalse(self.observe("perplexity","final result",False)["in_use"])
            self.front.return_value="perplexity"
            self.assertTrue(self.observe("perplexity","in front, idle",False)["foreground"])
            row("another","RUNNING")
            db.commit()
            self.observe("perplexity","second conversation")
            self.rows.return_value=[]
            self.front.return_value=None
            self.assertFalse(any(a["id"]=="perplexity" for a in service.state()["agents"]))

    def test_restore_already_open_agent_after_bus_restart_without_stealing_focus(self):
        import desktop_clients as clients
        with patch.dict(clients._seen,{},clear=True):
            clients.observe("Perplexity","ai.perplexity.macv3","",331)
            clients._seen.clear()
            self.front.return_value="codex"
            self.rows.return_value=[(331,1,False,"","")]
            data='"CFBundleIdentifier"="ai.perplexity.macv3"\n"LSDisplayName"="Perplexity"\n"pid"=331'
            with patch.object(presence,"_running_bundle",return_value=data) as probe:
                card=self.observe("perplexity","open before restart",False)
                self.assertFalse(card["foreground"] or card["in_use"])
                self.assertEqual(card["open_via"],["desktop"])
                self.observe("perplexity","no repeat probe",False)
                probe.assert_called_once_with("ai.perplexity.macv3")
                self.rows.return_value=[]
                self.assertFalse(any(a["id"]=="perplexity" for a in service.state()["agents"]))

    def test_verified_new_mcp_is_lead_only_in_its_active_window(self):
        import desktop_clients as clients, mcp_server
        conv="win-65af4153"
        with patch.dict(clients._seen,{},clear=True),patch.object(mcp_server,"JOINED",self.root/"joined.json"),\
             patch.object(clients,"parent_app",return_value=None),patch("jobguard.birth",return_value=712),\
             patch.dict(os.environ,{"AGENTBUS_CONV":conv,"HOME":str(self.root),"AGENTBUS_HOME":str(self.root)},clear=True):
            previous=service.state()["lead"]
            key=mcp_server.identify_client("Aurora Studio")
            self.assertNotEqual(previous,key)
            self.assertEqual(service.state()["lead"],previous)
            config.save_json(mcp_server.JOINED,{conv:dict(agent="codex",t=time.time(),cwd=str(self.root))})
            self.assertFalse(mcp_server.gate({}))
            self.assertEqual(service.state()["lead"],previous)
            self.assertEqual(config.load_json(mcp_server.JOINED,{})[conv]["agent"],"codex")
            self.assertFalse(mcp_server.gate({"explicit":True}))
            config.save_json(mcp_server.JOINED,{conv:dict(agent="unknown",t=time.time())})
            self.assertFalse(mcp_server.gate({}))
            self.assertTrue(mcp_server.gate({"explicit":True}))
            self.assertEqual(config.load_json(mcp_server.JOINED,{})[conv]["agent"],key)
            config.save_json(mcp_server.JOINED,{conv:dict(declined=True,t=time.time())})
            self.assertFalse(mcp_server.gate({}))
            self.assertTrue(mcp_server.gate({"explicit":True}))
            config.touch_lead(key,"mcp",conv)
            st=service.state()
            self.assertEqual(st["lead"],key)
            self.assertEqual(config.load_json(config.ROOMS_FILE,{})[conv]["lead"],key)
            self.assertTrue(next(a["coordinating"] for a in st["agents"] if a["id"]==key))
            self.assertFalse(next(a["can_dispatch"] for a in st["agents"] if a["id"]==key))
            self.assertEqual([o["agent"] for o in st["offices"] if o["active"]],[key])
            with patch("time.time",return_value=time.time()+34):
                st=service.state()
                self.assertEqual(st["lead"],previous)
                self.assertFalse(any(o["active"] for o in st["offices"]))
            with patch("jobguard.birth",return_value=None):
                self.assertFalse(any(a["id"]==key for a in service.state()["agents"]))


    def test_external_caller_can_own_real_dispatch_but_cannot_be_a_worker(self):
        import desktop_clients as clients
        with patch.dict(clients._seen,{},clear=True):
            key=clients.observe("North AI","org.sample.north","",125)
            self.front.return_value=key
            self.rows.return_value=[(125,1,False,"","")]
            default=service.state()["lead"]
            config.touch_lead(key,"ask","test-owner-1")
            self.assertEqual(config.load_json(config.ROOMS_FILE,{}).get("test-owner-1",{}).get("lead"),key)
            self.assertEqual(service.state()["lead"],default)
            f=self.root/"running"/"fake.json"
            f.parent.mkdir(exist_ok=True)
            record=dict(id="fake",agent="codex",frm=key,conv="test-owner-1",start=time.time(),task="fixture",
                        pid=os.getpid(),title="fixture",backend="cli",project="通用")
            config.save_json(f,record)
            with patch("service.pf.pid_alive",return_value=True),patch("jobs.brief",return_value="任务进行中"),patch("service.live_costs",side_effect=lambda x:x):
                st=service.state()
            lead=next(a for a in st["agents"] if a["id"]==key)
            self.assertTrue(lead["coordinating"])
            self.assertFalse(lead["can_dispatch"])
            self.assertNotIn(key,config.agents_dict(config.load_config()))
            self.assertEqual(st["lead"],key)
            office=next(o for o in st["offices"] if o["active"] and o["agent"]==key)
            self.assertEqual(office["groups"][0]["members"],[key,"codex"])
            f.unlink()
            self.assertEqual(service.state()["lead"],default)
            self.assertFalse(any(o["active"] for o in service.state()["offices"] if o["agent"]==key))



    def test_external_client_identity_lifetime_and_no_implicit_office(self):
        import desktop_clients as external
        from unittest.mock import patch
        import plistlib
        import attention
        root=self.root/"Perplexity.app"
        (root/"Contents"/"Resources").mkdir(parents=True)
        bundle="ai.perplexity.macv3"
        (root/"Contents"/"Info.plist").write_bytes(plistlib.dumps({
            "CFBundleIdentifier":bundle,"CFBundleIconFile":"AppIcon"}))
        body=b'\x89PNG\r\n\x1a\n\0\0\0\rIHDR'+(128).to_bytes(4,"big")*2+b"test"
        block=b"ic07"+(len(body)+8).to_bytes(4,"big")+body
        (root/"Contents"/"Resources"/"AppIcon.icns").write_bytes(b"icns"+(len(block)+8).to_bytes(4,"big")+block)
        fields='"CFBundleIdentifier"="ai.perplexity.macv3"\n"LSDisplayName"="Perplexity"\n"LSBundlePath"="'+str(root)+'"\n"pid"=317'
        with patch.dict(external._seen,{},clear=True):
            self.rows.return_value=[(317,1,False,"","")]
            self.assertFalse(any(a["id"]=="perplexity" for a in service.state()["agents"]))
            self.front.return_value=presence.identify_front(fields)
            state=service.state()
            a=next(a for a in state["agents"] if a["id"]=="perplexity")
            self.assertEqual(a["name"],"Perplexity")
            self.assertTrue(a["foreground"] and a["observed_only"])
            self.assertEqual(a["open_via"],["desktop"])
            self.assertFalse(a["direct"] or a["active_via"] or a["state"]=="working")
            self.assertEqual(a["billing"],"manual")
            self.assertNotIn(str(root),json.dumps(a))
            self.assertFalse(any(o["agent"]=="perplexity" for o in state["offices"]))
            self.assertRegex(a["avatar"],r"^/?api/client-icon/[a-z0-9-]+\.png")
            self.assertEqual(external.icon(a["id"]),body)
            self.assertIsNone(external.icon("../config"))
            self.assertEqual(attention.classify("Perplexity",{}),"AI")
            self.assertEqual(config.agent_of_client("Perplexity Desktop"),"perplexity")
            self.front.return_value=None
            self.assertFalse(self.observe("perplexity",None,False)["foreground"])
            self.rows.return_value=[]
            self.assertFalse(any(a["id"]=="perplexity" for a in service.state()["agents"]))
            self.assertIsNone(external.icon("perplexity"))

    def test_new_client_uses_metadata_not_installation_or_generic_names(self):
        import desktop_clients as ext
        import attention
        with patch.dict(ext._seen,{},clear=True):
            for name in ("Pages","微信","腾讯会议","QuickTime Player","Brave Browser","Mail","Google Chrome","Chat Helper","AgentBus","Adobe Illustrator","Finder"):
                self.assertIsNone(ext.identify(name,"org.example.thing"))
            for name in ("Northstar AI","Seed 智能助手","NebulaAI","Nova Copilot"):
                ident=ext.identify(name,"org.example.new")
                self.assertTrue(ident and ident.startswith("desktop-"),name)
                self.assertEqual(attention.classify(name,{}),"AI")
                self.assertEqual(attention.classify(name,{name.casefold():"创作"}),"创作")
            self.assertEqual(presence.identify_front('"CFBundleIdentifier"="com.openai.codex"'),"codex")
            self.assertIsNone(presence.identify_front('"CFBundleIdentifier"="com.apple.Safari"\n"LSDisplayName"="Perplexity"\n"pid"=9'))
            self.assertIsNone(ext.icon("perplexity"))
            self.assertNotEqual(ext.identify("ChatGPT Classic","com.openai.chat"),"codex")
            self.assertNotEqual(ext.identify("AI Copilot","org.sample.test1"),ext.identify("AI Copilot","org.sample.test2"))
            self.assertFalse(ext.identify("Photoshop AI Helper","org.test.helper"))
            self.assertFalse(ext.identify("AgentBus","org.agentbus"))

    def test_real_state_to_hud_lanes_and_registration_no_sensitive_values(self):
        import hashlib
        sid="fake-native-session-A"
        key=hashlib.sha256(sid.encode()).hexdigest()[:32]
        stream=self.root/".opencodex"/"usage.jsonl"
        stream.parent.mkdir(parents=True,exist_ok=True)
        rows=[{"conversationId":k,"timestamp":self.t-4000+i*100,"status":v,"model":"gpt-6"}
              for i,(k,v) in enumerate([(key,429),("synthetic-B",200)])]
        stream.write_text("".join(json.dumps(row)+"\n" for row in rows))
        records=[dict(agent="codex",via="desktop",thread=t,conv=t[:12],title="t",t=self.t/1000,cwd="/tmp") for t in (sid,"synthetic-B")]
        with patch.object(activity,"live_sessions",return_value=records):
            full=json.loads(service.cached_state())
            hud=json.loads(service.cached_state(hud=True))
        self.assertEqual(full["desk"],hud["desk"])
        self.assertEqual(sorted(s["code"] for s in hud["desk"]["ocxSessions"]["lanes"]),[200,429])
        self.assertEqual(hud["desk"]["ocx"]["code"],429)
        self.assertFalse(any(o["active"] for o in hud["offices"]))
        for raw in (key,sid,"synthetic-B"):
            self.assertNotIn(raw,json.dumps(hud["desk"]))


    def test_opened_only(self):
        self.front.return_value="doubao"
        a=self.observe("doubao","open",False)
        self.assertTrue(a["foreground"])
        self.assertEqual(a["open_via"],["desktop"])
        self.assertFalse(a["active_via"])

    def test_client_matrix(self):
        for aid,app,exe in [("codex","ChatGPT","codex"),("opencode","OpenCode","opencode"),
            ("zcode","ZCode","zcode-cli"),("gemini","Antigravity","agy"),("dsh","DeepSeek Harness","dsh"),
            ("codebuddy","WorkBuddy","codebuddy"),("doubao","Doubao 2","doubao"),("qwen","Qwen Code","qwen"),
            ("kimi","Kimi","kimi"),("cursor","Cursor","cursor-agent")]:
            with self.subTest(aid=aid):
                desktop=(77,1,False,"electron",f"/Applications/{app}.app/Contents/MacOS/{app}")
                cli=(88,1,True,exe,"/bin/"+exe,False)
                self.rows.return_value=[desktop,cli]
                a=self.observe(aid,"idle terminals",False)
                self.assertEqual(a["open_via"],["cli","desktop"])
                self.rows.return_value=[desktop,(*cli[:-1],True)]
                a=self.observe(aid,"command in flight")
                self.assertEqual(a["active_via"],["cli"])

    def log(self,path,*records):
        p=self.root/path
        p.parent.mkdir(parents=True,exist_ok=True)
        p.write_text("".join(json.dumps(x)+"\n" for x in records))
        return p

    def test_closed_codex_and_quoted_marker(self):
        start={"type":"event_msg","payload":{"type":"task_started"}}
        end={"type":"event_msg","payload":{"type":"turn_aborted"}}
        head={"type":"session_meta","payload":{"source":"vscode","originator":"Codex Desktop"}}
        base=".codex/sessions/2026/12/12/"
        self.log(base+"desktop.jsonl",head,start,end,{"type":"tool","text":start})
        status={}
        self.assertEqual(activity.sessions_codex(status),[])
        self.assertEqual(status,{"codex":set()})
        self.log(base+"cli.jsonl",{"payload":{"source":"cli"}},start)
        self.log(base+"worker.jsonl",{"payload":{"source":"cli","originator":"codex_exec"}},start)
        self.log(base+"desktop.jsonl",head,start)
        self.assertEqual(len(activity.sessions_codex(status)),2)
        self.assertEqual(status["codex"],{"cli","desktop"})

    def test_workbuddy_sources(self):
        for base,via in [(".workbuddy","desktop"),(".codebuddy","cli")]:
            path=base+"/projects/demo/test.jsonl"
            self.log(path,{"type":"message","role":"user"})
            self.assertEqual(self.observe("codebuddy","prompt")["active_via"],[via])
            self.log(path,{"type":"message","role":"assistant","status":"completed"})
            self.observe("codebuddy","done",False)

    def test_antigravity_sources(self):
        for base,via in [("antigravity","desktop"),("antigravity-cli","cli")]:
            path=".gemini/"+base+"/brain/s/.system_generated/logs/transcript.jsonl"
            start={"type":"USER_INPUT","source":"USER_EXPLICIT"}
            self.log(path,start)
            self.assertEqual(self.observe("gemini","prompt")["active_via"],[via])
            self.log(path,start,{"type":"PLANNER_RESPONSE","status":"DONE"})
            self.observe("gemini","done",False)
            self.log(path,{"type":"USER_INPUT","source":"SYSTEM"})
            self.observe("gemini","system",False)

    def test_antigravity_waits_for_background_work(self):
        f=Path.home()/".gemini/antigravity/brain/s/.system_generated/logs/transcript.jsonl"
        stamp=lambda ago:presence.datetime.fromtimestamp(time.time()-ago).astimezone().isoformat()
        start={"type":"USER_INPUT","source":"USER_EXPLICIT","status":"DONE"}
        said={"type":"PLANNER_RESPONSE","status":"DONE","content":"跑完告诉你"}
        task={"type":"GENERIC","status":"RUNNING","created_at":stamp(60),"content":"Tool is running as a background task with task id: s/task-3 Task Description: make"}
        old={**task,"created_at":stamp(4000)}
        note=lambda text,sender="s/task-3",level="HIGH":{"type":"SYSTEM_MESSAGE","status":"DONE","content":f"<SYSTEM_MESSAGE>\n[Message] sender={sender} priority=MESSAGE_PRIORITY_{level} content={text}"}
        over=note('Task id "s/task-3" finished with result: 0')
        sub={"type":"GENERIC","status":"DONE","created_at":stamp(60),"content":'Created the following subagent: {"conversationId": "aaaaaaaa-1111-4222-8333-444444444444"}'}
        back=note("[BROWSER_HOST_FACTS subagent=aaaaaaaa-1111-4222-8333-444444444444]","system","LOW")
        fail={"type":"ERROR_MESSAGE","status":"DONE"}
        for name,rows,ago,want in (
            ("等后台任务",(start,task,said),900,True),
            ("等太久",(start,task,said),1900,False),
            ("只是进度通知",(start,task,said,note("Background command is still running after 5s: make","s/task-3","LOW"),said),60,True),
            ("任务回来，正接着干",(start,task,said,over),5,True),
            ("任务回来，说完了",(start,task,said,over,said),5,False),
            ("上一轮留下的常驻服务",(start,old,start,said),60,False),
            ("等子助手",(start,sub,said),90,True),
            ("子助手回来，说完了",(start,sub,said,back,said),5,False),
            ("报错后等重试",(start,fail),200,True),
            ("报错后没再动",(start,fail),400,False),
            ("被停掉",(start,task,{**said,"status":"CANCELED"}),5,False)):
            f.parent.mkdir(parents=True,exist_ok=True)
            f.write_text("\n".join(json.dumps(r,ensure_ascii=False) for r in rows))
            os.utime(f,(time.time()-ago,)*2)
            presence.gemini_until.cache_clear()
            self.assertEqual((presence.gemini_until(f,presence.file_key(f)) or 0)>time.time(),want,name)

    def test_kimi_sources(self):
        a="Library/Application Support/kimi-desktop/kimi-agent/conversation-statuses.json"
        b=".kimi/sessions/project/conv/wire.jsonl"
        self.log(a,{"x":"running"})
        self.log(b,{"type":"TurnBegin"})
        self.assertEqual(self.observe("kimi","both")["active_via"],["cli","desktop"])
        self.log(a,{"x":"completed"})
        self.log(b,{"type":"TurnEnd"})
        self.observe("kimi","done",False)

    def test_qwen_record_and_invalid_json(self):
        p=".qwen/tmp/demo/chats/session-1.json"
        f=self.log(p,{"messages":[{"type":"user"}]})
        self.assertEqual(self.observe("qwen","prompt")["active_via"],["cli"])
        self.log(p,{"messages":[{"type":"assistant"}]})
        self.observe("qwen","done",False)
        f.write_text('{"messages":[')
        self.busy_oc()
        self.observe("opencode","unrelated corruption")

    def test_cursor_record(self):
        p=self.root/"Library/Application Support/Cursor/User/globalStorage/state.vscdb"
        p.parent.mkdir(parents=True)
        db=sqlite3.connect(p)
        self.addCleanup(db.close)
        db.execute("create table cursorDiskKV(key text primary key,value text)")
        db.execute("insert into cursorDiskKV values('composerData:a',?)",(json.dumps(dict(status="generating",lastUpdatedAt=self.t)),))
        db.commit()
        self.assertEqual(self.observe("cursor","working")["active_via"],["desktop"])
        db.execute("update cursorDiskKV set value=?",(json.dumps(dict(status="completed",lastUpdatedAt=self.t)),))
        db.commit()
        self.observe("cursor","done",False)

    def test_dsh_multiframe(self):
        import zstandard
        p=self.root/".dsh/sessions/demo/s/session.v4.jsonl.zstd"
        p.parent.mkdir(parents=True)
        compress=zstandard.ZstdCompressor().compress
        p.write_bytes(compress(b'{"type":"turn/start"}\n'))
        self.observe("dsh","start")
        with p.open("ab") as f:f.write(compress(b'{"type":"turn/end"}\n'))
        self.observe("dsh","end",False)

    def test_wal_is_visible(self):
        self.oc.execute("pragma journal_mode=wal")
        self.busy_oc()
        self.observe("opencode","wal")
        self.oc.execute("update session_v2 set time_idle=?",(self.t,))
        self.observe("opencode","ended in wal",False)

    def test_zcode_desktop_worker_has_generic_name(self):
        self.busy_zc()
        self.rows.return_value=[(202,1,False,"zcode","/Applications/ZCode.app/Contents/MacOS/ZCode"),
                                (os.getpid(),202,False,"","")]
        self.assertEqual(self.observe("zcode","app worker")["active_via"],["desktop"])

    def test_codex_command_after_a_closed_desktop_turn(self):
        self.rows.return_value=[(15,1,True,"codex","/bin/codex",True)]
        def closed(*,status,kinds=None):
            status["codex"]=set()
            return []
        with patch.object(activity,"live_sessions",side_effect=closed):
            self.assertEqual(self.observe("codex","CLI still executing")["active_via"],["cli"])

    def test_shared_db_does_not_guess_when_both_clients_open(self):
        self.busy_oc()
        self.rows.return_value=[(71,1,False,"opencode","/Applications/OpenCode.app/Contents/MacOS/OpenCode"),
                                (72,1,True,"opencode","/bin/opencode",False)]
        a=self.observe("opencode","both clients")
        self.assertEqual(a["open_via"],["cli","desktop"])
        self.assertEqual(a["active_via"],["unknown"])
        self.assertIn("来源未确认",a["client_label"])

    def test_dispatch_keeps_independent_work_visible(self):
        self.log("running/x.json",{"id":"x","pid":os.getpid(),"agent":"qwen","backend":"cli",
                                  "frm":"codex","start":time.time(),"task":"demo","title":"test"})
        self.busy_oc()
        self.observe("opencode","unrelated dispatch")
        a=next(x for x in service.state()["agents"] if x["id"]=="qwen")
        self.assertEqual((a["state"],a["direct"],a["active_via"]),("working",False,["cli"]))
        self.assertIn("派活",a["client_label"])
