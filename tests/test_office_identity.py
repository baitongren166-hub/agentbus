"""Offline regression cases, no clients, services, or live state required."""
import os
import sys
import time
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from types import SimpleNamespace
import tempfile
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "core"))
import config
import jobguard
import service
import agentbus


class Offices(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = dict(roster={"office": [], "lounge": []}, jobs={})
        self.members = [dict(id=n, name=n, state="off") for n in ("gemini","codex","opencode","zcode","codex-2")]
        for p in (patch.object(service, "HOME", Path(tmp.name)),
                  patch.object(config, "LEAD_FILE", Path(tmp.name)/"lead.json"),
                  patch.object(config, "ROOMS_FILE", Path(tmp.name)/"rooms.json"),
                  patch.object(config, "ledger_read", return_value=[]),
                  patch.object(service, "_buswin", []),
                  patch.object(service, "window_title", return_value=(None,None))):
            p.start()
            self.addCleanup(p.stop)

    def offices(self, records):
        rooms = service.build_rooms({k:dict(v,id=k) for k,v in enumerate(records)},[],self.members,self.cfg)
        return service.build_offices(rooms, self.members, self.cfg)

    def test_parent(self):
        chain = {80:(b"Python",70),70:(b"language_server",60),60:(b"Antigravity",1)}
        def info(p):
            name,parent=chain[p]
            return SimpleNamespace(name=name, ppid=parent)
        with patch.object(jobguard,"_info",side_effect=info):
            self.assertEqual(jobguard.desktop_owner(80),"gemini")

    def test_sender(self):
        with patch.dict(os.environ,{},clear=True),patch.object(config.sys,"platform","darwin"),patch.object(jobguard,"desktop_owner",return_value="gemini"):
            self.assertEqual(config.whoami(),"gemini")
            self.assertEqual(agentbus._me(),"who:gemini")
            os.environ["AGENTBUS_SELF"]="opencode"
            self.assertEqual(config.whoami(),"opencode")
        self.assertEqual(config.agent_of_client("Antigravity"),"gemini")

    def test_recent_unknown_does_not_assign(self):
        config.save_json(config.LEAD_FILE,dict(agent="claude",t=time.time()))
        self.cfg["jobs"]={"claude":{"cat:coord":"prefer"}}
        self.assertIsNone(service.lead_of(self.cfg))
        self.assertEqual(self.offices([dict(agent="codex",frm="claude")]), [])
        self.assertEqual(self.offices([dict(agent="codex")]), [])

    def test_inflight(self):
        with patch.object(jobguard,"birth",return_value=7),patch.object(jobguard,"desktop_owner",return_value="gemini"):
            r=dict(agent="codex",frm="claude",pid=48,pid_birth=7)
            self.assertEqual(self.offices([r])[0]["id"],"gemini")
            self.assertEqual(self.offices([dict(r,pid_birth=8)]), [])

    def test_concurrent(self):
        rows=[dict(frm=k,agent="codex-2",conv=str(i)) for i,k in enumerate(["反重力","agy","Antigravity","codex","opencode","zcode"])]
        offices=self.offices(rows)
        self.assertEqual({o["id"]:len(o["groups"]) for o in offices},{"gemini":3,"codex":1,"opencode":1,"zcode":1})
        self.assertTrue(all(o["active"] for o in offices))

    def test_stale_history(self):
        with patch.object(config,"ledger_read",return_value=[dict(frm="claude",agent="gemini",conv="old",start=time.time(),end=time.time())]):
            self.members.append(dict(id="claude", name="old",state="off",sealed=True))
            self.assertEqual(self.offices([]),[])
            service.window_title.assert_not_called()

    def session(self, conv, agent="codex"):
        return dict(conv=conv,agent=agent,title="local",t=time.time())

    def snapshot(self, sessions, running=None):
        rooms = service.build_rooms(running or {},sessions,self.members,self.cfg)
        offices = service.build_offices(rooms,self.members,self.cfg)
        return rooms, {o["agent"]:[g for g in o["groups"] if g["active"]] for o in offices if o["active"]}

    def test_two_personal_gpt_chats_and_other_desktop_no_office(self):
        for a in self.members[:2]:
            a.update(state="working",direct=True)
        chats=[self.session(k) for k in ("one","two")]
        rooms, active = self.snapshot(chats)
        self.assertEqual(active,{})
        self.assertCountEqual([r["id"] for r in rooms],["direct:codex","direct:gemini"])
        self.assertTrue(all(not r["live"] for r in rooms))

    def test_declined_pending_old_or_foreign_record_no_office(self):
        keys=["pending","declined","seen","wrong","empty"]
        config.save_json(service.HOME/"joined.json",dict(declined=dict(agent="codex",declined=True),
                                                         wrong=dict(agent="gemini"),empty={}))
        config.save_json(config.ROOMS_FILE,{"seen":dict(via="ask",lead="codex",t=time.time())})
        with patch.object(service,"_buswin",[("codex","pending","",time.time())]), \
             patch.object(config,"ledger_read",return_value=[dict(frm="codex",agent="opencode",conv="declined",start=time.time(),end=time.time())]):
            rooms,active=self.snapshot(list(map(self.session,keys)))
            self.assertEqual(active,{})
            self.assertEqual(rooms,[])

    def test_only_confirmed_live_window_activates_an_office(self):
        key="019a2300-abc"
        config.save_json(service.HOME/"joined.json",{key:dict(agent="codex",briefed=False),"idle":dict(agent="codex")})
        rooms, active=self.snapshot([self.session(key),self.session("other")])
        self.assertEqual([r["id"] for r in rooms],[key])
        self.assertEqual(list(active),["codex"])
        self.assertEqual([g["id"] for g in active["codex"]],[key])
        self.assertTrue(active["codex"][0]["joined"])
        self.assertFalse(active["codex"][0]["dispatched"])
        self.assertFalse(self.snapshot([])[1])
        config.save_json(service.HOME/"joined.json",{key:dict(declined=True)})
        self.assertFalse(self.snapshot([self.session(key)])[1])

    def test_dispatch_without_join_does_not_borrow_a_personal_chat(self):
        job=dict(frm="codex",agent="gemini",id="a")
        chats=[self.session(k) for k in ("a1","a2")]
        _,active=self.snapshot(chats,{"a":job})
        self.assertEqual(job["room"],"agent:codex")
        self.assertEqual(list(active),["codex"])
        self.assertEqual(len(active["codex"]),1)
        g=active["codex"][0]
        self.assertTrue(g["dispatched"])
        self.assertFalse(g["joined"])
        self.assertCountEqual(g["members"],["codex","gemini"])
        self.assertFalse(self.snapshot(chats)[1])

    def test_matching_jobs_merge_per_lead_and_never_pick_arbitrary_windows(self):
        config.save_json(service.HOME/"joined.json",{k:dict(agent="codex") for k in ("a","b")})
        rows={k:dict(id=k,agent="zcode",frm="codex",conv=c) for k,c in (("1","a"),("2","a"),("3",""))}
        rooms,active=self.snapshot([self.session("a"),self.session("b")],rows)
        self.assertEqual([r["jobs"] for r in rooms if r["id"]=="a"],[["1","2"]])
        self.assertEqual(rows["3"]["room"],"agent:codex")
        self.assertEqual(set(active),{"codex"})
        self.assertTrue(next(g for g in active["codex"] if g["id"]=="a")["dispatched"])


    def test_desktop_join_requires_exact_active_window_in_same_client(self):
        self.members[0].update(state="working",direct=True,active_via=["desktop"],open_via=["desktop"])
        root=service.HOME
        config.save_json(root/"joined.json",{"approved":dict(agent="gemini")})
        def example(key, done=False):
            f=root/".gemini"/"antigravity"/"brain"/key/".system_generated"/"logs"/"transcript.jsonl"
            f.parent.mkdir(parents=True,exist_ok=True)
            f.write_text('{"type":"USER_INPUT","source":"USER_EXPLICIT"}\n'+
                         ('{"type":"PLANNER_RESPONSE"}\n' if done else ''))
        with patch.object(Path,"home",return_value=root):
            example("personal")
            self.assertFalse(self.snapshot([])[1])
            example("approved")
            rooms,active=self.snapshot([])
            self.assertEqual([r["id"] for r in rooms],["approved"])
            self.assertEqual(set(active),{"gemini"})
            self.members[0]["active_via"]=["cli"]
            self.assertFalse(self.snapshot([])[1])
            self.members[0]["active_via"]=["desktop"]
            example("approved",True)
            self.assertFalse(self.snapshot([])[1])

    def test_same_conversation_identifier_cannot_steal_another_leads_dispatch(self):
        config.save_json(service.HOME/"joined.json",{"same":dict(agent="codex")})
        jobs={"1":dict(frm="gemini",agent="opencode",conv="same",id="1")}
        _,active=self.snapshot([self.session("same")],jobs)
        self.assertEqual(set(active),{"codex","gemini"})
        self.assertNotEqual(jobs["1"]["room"],"same")
        self.assertFalse(active["codex"][0]["dispatched"])

