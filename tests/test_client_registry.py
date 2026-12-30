"""自动建档不入战备。只用合成应用清单、前台事件和 MCP 初始化元数据。"""
import json
import os
import plistlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"core"))

import config
import desktop_clients as clients
import presence


class NewClients(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name)
        for p in (patch.object(config,"HOME",self.base),patch.object(config,"CONFIG",self.base/"config.json"),
                  patch.dict(clients._seen,{},clear=True),patch.dict(os.environ,{},clear=True)):
            p.start()
            self.addCleanup(p.stop)

    def package(self,name,bundle,**extra):
        root=self.base/(name+".app")/"Contents"
        root.mkdir(parents=True)
        plist=dict(CFBundleName=name,CFBundleIdentifier=bundle,**extra)
        (root/"Info.plist").write_bytes(plistlib.dumps(plist))
        return str(root.parent)

    def test_unlisted_metadata_is_enough_and_identity_survives_restart(self):
        path=self.package("Narwhal","org.seal.jelly",CFBundleURLTypes=[{"CFBundleURLSchemes":["narwhal","narwhal-mcp"]}])
        key=clients.observe("Narwhal","org.seal.jelly",path,111)
        self.assertTrue(key)
        self.assertEqual(clients.registry()[key]["name"],"Narwhal")
        self.assertEqual(clients.registry()[key]["bundle"],"org.seal.jelly")
        self.assertFalse(config.CONFIG.exists())
        f=clients.registry_path()
        self.assertEqual(f.stat().st_mode&0o777,0o600)
        self.assertNotIn(str(self.base),f.read_text())
        stamp=f.stat().st_mtime_ns
        self.assertEqual(clients.observe("Narwhal","org.seal.jelly",path,111),key)
        self.assertEqual(f.stat().st_mtime_ns,stamp)
        clients._seen.clear()
        self.assertEqual(list(clients.members(set(),None,{})),[])
        self.assertEqual(clients.observe("独角鲸","org.seal.jelly",path,112),key)
        self.assertEqual(len(clients.registry()),1)
        self.assertEqual(config.agent_of_client("独角鲸"),key)
        self.assertNotIn(key,config.agents_dict(config.load_config()))
        self.assertEqual(list(clients.members({key},key,{key:{}})),[])

    def test_unknown_mcp_client_enrolls_once_reuses_application_and_honors_worker_boundary(self):
        import mcp_server
        with patch("jobguard.birth",side_effect=lambda pid:123456 if pid==os.getpid() else 0),\
             patch("jobguard.desktop_owner",return_value=None),patch("desktop_clients.parent_app",return_value=None):
            key=mcp_server.identify_client("Northstar")
            self.assertTrue(key and key.startswith("desktop-"))
            self.assertEqual(config.sender_id(config.whoami()),key)
            self.assertEqual(clients.client_id("northstar"),key)
            self.assertEqual(mcp_server.identify_client("Northstar"),key)
            self.assertEqual(len(clients.registry()),1)
            self.assertTrue(clients.connected().get(key))
            path=self.package("Northstar","org.star.lab")
            self.assertEqual(clients.observe("Northstar","org.star.lab",path,321),key)
            self.assertEqual(len(clients.registry()),1)
            self.assertEqual(next(clients.members({key},key,{}))["id"],key)
        with patch("jobguard.birth",return_value=654321):
            self.assertEqual(clients.connected(),{})
        with patch.dict(os.environ,{"AGENTBUS_SELF":"codex"},clear=True):
            self.assertEqual(mcp_server.identify_client("Northstar"),"codex")
        with patch("config.worker_context",return_value=True):
            mcp_server.identify_client("background")
            self.assertEqual(len(clients.registry()),1)

    def test_real_parent_beats_accidentally_inherited_codex_marker(self):
        import mcp_server
        path=self.package("BlueJay","org.blue.bird")
        with patch.dict(os.environ,{"CODEX_SANDBOX":"test"},clear=True),\
             patch("desktop_clients.parent_app",return_value=("BlueJay","org.blue.bird",path,117)):
            key=mcp_server.identify_client("jay-mcp-bridge")
            self.assertTrue(key and key.startswith("desktop-"))
            self.assertEqual(clients.registry()[key]["name"],"BlueJay")
            self.assertEqual(clients.client_id("jay-mcp-bridge"),key)
            self.assertEqual(clients.client_id("BlueJay"),key)
            self.assertEqual(config.whoami(),key)
        with patch.dict(os.environ,{},clear=True),patch("desktop_clients.parent_app",return_value=None):
            self.assertEqual(mcp_server.identify_client("codex-mcp-client"),"codex")
            self.assertEqual(len(clients.registry()),1)

    def test_foreground_cli_and_desktop_reuse_identity_without_inventing_work(self):
        path=self.package("Orbit AI","org.orbit.client")
        key=clients.observe("Orbit AI","org.orbit.client",path,100)
        raw=[(100,1,False,"",""),(200,1,True,"orbit-ai-cli","/tmp/orbit-ai-cli")]
        ids=clients.terminals(raw,())
        self.assertEqual(ids,{key})
        self.assertFalse(clients.terminals(raw,{200}))
        self.assertFalse(clients.terminals([(201,1,False,"orbit-ai-cli","/tmp/orbit-ai-cli")],()))
        self.assertFalse(clients.terminals([(202,1,True,"grep","/usr/bin/grep")],()))
        self.assertFalse(clients.terminals([(203,1,True,"ssh-agent","/usr/bin/ssh-agent")],()))
        self.assertFalse(clients.terminals([(204,1,True,"security","/usr/bin/security")],()))

    def test_any_mcp_client_icon_survives_process_switch_without_ghosts(self):
        import hashlib
        path=Path(self.package("Unlisted","org.sample.unknown",CFBundleIconFile="AppIcon"))
        icon=path/"Contents/Resources/AppIcon.icns"
        icon.parent.mkdir()
        png=b'\x89PNG\r\n\x1a\n\0\0\0\rIHDR'+(128).to_bytes(4,"big")*2+b"test"
        size=len(png)
        icon.write_bytes(b"icns"+(size+16).to_bytes(4,"big")+b"ic07"+(size+8).to_bytes(4,"big")+png)
        with patch("jobguard.birth",return_value=77614):
            key=clients.register_mcp("Sample MCP",("Unlisted","org.sample.unknown",str(path),234))
            self.assertTrue(key)
            self.assertEqual(clients.icon(key),png)
            clients._seen.clear()
            current=list(clients.members(set(),None,{}))
            self.assertEqual(len(current),1)
            self.assertEqual(current[0]["id"],key)
            self.assertEqual(current[0]["open_via"],["mcp"])
            self.assertEqual(clients.icon(key),png)
            self.assertEqual(current[0]["name"],"Unlisted")
            self.assertTrue(current[0]["avatar"])
            self.assertNotIn(str(path),json.dumps(current[0]))
        self.assertEqual(list(clients.members(set(),None,{})),[])
        self.assertIsNone(clients.icon(key))
        cli=list(clients.members(set(),None,{},cli={key}))
        self.assertTrue(cli[0]["avatar"])
        self.assertEqual(clients.icon(key),png)
        self.assertEqual(list(clients.members(set(),None,{})),[])
        self.assertIsNone(clients.icon(key))

    def test_passive_client_never_becomes_office_and_live_handshake_is_scoped(self):
        import service, mcp_server, focus_context
        path=self.package("Outer","org.sample.outer")
        conv="fake-unique-1234"
        name="A"
        config.save_json(self.base/"projects.json",{name:{"root":str(self.base)}})
        with patch.object(config,"PROJECTS",self.base/"projects.json"),patch.object(service,"HOME",self.base),\
             patch.object(config,"ROOMS_FILE",self.base/"rooms.json"),patch("jobguard.birth",return_value=3322),\
             patch("desktop_clients.parent_app",return_value=("Outer","org.sample.outer",path,924)),\
             patch.dict(os.environ,{"AGENTBUS_CONV":conv},clear=True),patch("time.time",return_value=900):
            key=mcp_server.identify_client("Outer")
            self.assertEqual(list(service._confirmed_sessions([],list(clients.members({key},key,{})))),[])
            self.assertNotIn(conv[:12],clients.registry_path().read_text())
            for sid,agent,declined in [(conv,"codex",False),("other",key,False),(conv,key,True),(conv,key,False)]:
                config.save_json(self.base/"joined.json",{sid[:12]:dict(agent=agent,cwd=str(self.base),declined=declined)})
                joined=list(service._confirmed_sessions([],list(clients.members({key},key,{}))))
                matched=(sid==conv and agent==key and not declined)
                self.assertEqual(bool(joined),matched)
                project,_=focus_context.resolve("org.sample.outer",900)
                self.assertEqual(project,focus_context.tokens(name if matched else "","")[0])
            self.assertEqual(joined[0]["conv"],conv[:12])
            with patch("time.time",return_value=944):
                self.assertEqual(list(service._confirmed_sessions([],list(clients.members({key},key,{})))),[])
            with patch("jobguard.birth",return_value=3399):
                self.assertEqual(list(service._confirmed_sessions([],list(clients.members({key},key,{})))),[])
            self.assertFalse(config.CONFIG.exists())

    def test_parent_has_exact_registered_identity_without_guessing_frontmost(self):
        import jobguard
        from types import SimpleNamespace
        key=clients.observe("Lighthouse AI","org.sample.light","",789)
        parents={22:SimpleNamespace(name=b"python",ppid=23),23:SimpleNamespace(name=b"Lighthouse AI",ppid=1)}
        with patch.object(jobguard,"_info",side_effect=parents.get):
            self.assertEqual(jobguard.desktop_owner(22),key)
            parents[23].name=b"Terminal"
            self.assertIsNone(jobguard.desktop_owner(22))

    def test_mcp_activity_has_short_lifetime_and_no_fabricated_job(self):
        with patch("jobguard.birth",return_value=13177),patch("time.time",return_value=800):
            key=clients.register_mcp("Lighthouse")
            m=lambda:next(clients.members(set(),None,{}))
            self.assertTrue(m()["in_use"])
            self.assertNotEqual(m()["state"],"working")
            with patch("time.time",return_value=851):
                self.assertFalse(m()["in_use"])
                self.assertTrue(m()["connected"])
                clients.ping(key)
                self.assertTrue(m()["in_use"])
                self.assertFalse(m()["can_dispatch"])
                self.assertFalse(m()["direct"])
        self.assertFalse(list(clients.members(set(),None,{})))


    def test_helper_host_cli_matches_registered_bundle_not_process_substrings(self):
        import jobguard
        from types import SimpleNamespace
        package=Path(self.package("Bright Star AI","org.bright.desktop"))
        key=clients.observe("Bright Star AI","org.bright.desktop",str(package),320)
        exe=package/"Contents/Library/LaunchAgents/Bright Helper.app/Contents/MacOS/bridge-device"
        exe.parent.mkdir(parents=True)
        exe.touch()
        parents={12:SimpleNamespace(name=b"bash",ppid=13),13:SimpleNamespace(name=b"bridge-device",ppid=1)}
        with patch.object(jobguard,"_info",side_effect=parents.get),patch.object(jobguard,"MAC",True),\
             patch.object(os,"getppid",return_value=12),patch.object(clients,"_executable",side_effect=lambda p:str(exe) if p==13 else "/bin/bash"):
            self.assertEqual(jobguard.desktop_owner(12),key)
            self.assertEqual(config.whoami(),key)
            self.assertEqual(clients.parent_app()[:2],("Bright Star AI","org.bright.desktop"))
            with patch.dict(os.environ,{"CODEX_SANDBOX":"stale"},clear=True):
                self.assertEqual(config.whoami(),key)
            with patch.dict(os.environ,{"AGENTBUS_SELF":"codex","AGENTBUS_DEPTH":"1"},clear=True):
                self.assertEqual(config.whoami(),"codex")
            with patch.object(clients,"_executable",return_value="/usr/local/bin/bridge-device"):
                self.assertIsNone(jobguard.desktop_owner(12))
            parents[12].name=b"Terminal"
            self.assertIsNone(jobguard.desktop_owner(12))

    def test_new_clients_are_not_leads_on_open_or_when_they_are_workers(self):
        key=clients.observe("Bright AI","org.bright.app","",69)
        with patch.object(config,"LEAD_FILE",self.base/"lead.json"),patch.object(config,"ROOMS_FILE",self.base/"rooms.json"):
            for context,agent,via in [({},key,"open"),({},"not-known","ask"),({"AGENTBUS_DEPTH":"1"},key,"ask"),
                                      ({"AGENTBUS_FEISHU":"yes"},key,"mcp"),({"AGENTBUS_CHAT":"one"},key,"ask")]:
                with patch.dict(os.environ,context,clear=True):
                    config.touch_lead(agent,via,"group-1")
                    self.assertFalse(config.LEAD_FILE.exists() or config.ROOMS_FILE.exists())


    def test_unlisted_app_is_classified_in_attention_by_registration(self):
        import attention
        path=self.package("Lamp","org.lamp.assistant",NSMicrophoneUsageDescription="Use voice in the AI assistant")
        key=clients.observe("Lamp","org.lamp.assistant",path,908)
        self.assertIsNotNone(key)
        self.assertEqual(attention.classify("Lamp",{}),"AI")
        self.assertEqual(attention.classify("Lamp",{"lamp":"其他"}),"其他")
        self.assertEqual(attention.classify("news.ai",{}),"浏览")
        self.assertFalse(clients.identify("Vector","ai.vector.graphics"))
        self.assertFalse(clients.identify("Text","com.example.chat"))
        self.assertFalse(clients.identify("Mail Agent","org.example.mail"))
        self.assertFalse(clients.identify("Desktop Agent","org.foo.agent"))
        self.assertFalse(clients.identify("SSH Agent","org.test.ssh"))
        self.assertFalse(clients.identify("Signal","org.signal.client"))

    def test_same_display_name_different_bundle_ids_and_named_frontend(self):
        x=self.package("Anchor","org.a.anchor")
        y=self.package("Anchor2","org.b.anchor")
        a=clients.observe("Anchor AI","org.a.anchor",x,130)
        b=clients.observe("Anchor AI","org.b.anchor",y,131)
        self.assertNotEqual(a,b)
        self.assertIsNone(clients.client_id("Anchor AI"))
        self.assertEqual(len(clients.registry()),2)
        self.assertEqual(clients.observe("Anchor AI","org.a.anchor",x,130),a)
        self.assertEqual(clients.observe("Anchor AI","org.b.anchor",y,131),b)

    def test_unlisted_cli_metadata_and_no_fallback_to_wrapper_or_arguments(self):
        root=self.base/"bin/aurora"
        (root/"bin").mkdir(parents=True)
        (root/"package.json").write_text(json.dumps({"name":"aurora","description":"terminal AI agent",
                              "bin":{"aurora":"bin/aurora"},"keywords":["cli","llm"]}))
        path=root/"bin/aurora"
        path.write_text("do-not-run")
        rows=[(1001,1,True,"aurora",str(path))]
        active=clients.terminals(rows,())
        self.assertEqual(len(active),1)
        key=next(iter(active))
        self.assertEqual(clients.client_id("aurora"),key)
        self.assertEqual(list(clients.members(set(),None,{},active))[0]["open_via"],["cli"])
        self.assertEqual(clients.terminals([(1002,1001,True,"aurora",str(path))],{1001}),set())
        self.assertFalse(clients.terminals([(122,1,True,"python3",str(path))],()))
        self.assertEqual(len(clients.registry()),1)

    def test_generic_mcp_name_uses_verified_parent_and_aliases_are_safe(self):
        import mcp_server
        path=self.package("Other","org.sample.unbranded")
        with patch("desktop_clients.parent_app",return_value=("Other","org.sample.unbranded",path,124)):
            key=mcp_server.identify_client("mcp-client")
        self.assertTrue(key and key.startswith("desktop-"))
        self.assertIsNone(clients.client_id("mcp-client"))
        self.assertEqual(clients.client_id("Other"),key)
        with patch.dict(os.environ,{},clear=True),patch("desktop_clients.parent_app",return_value=None):
            self.assertTrue(mcp_server.identify_client("@vendor/nebula"))
            self.assertEqual(config.whoami(),clients.client_id("@vendor/nebula"))

    def test_closed_clients_are_not_duplicate_leads_and_corrupt_input_fails_closed(self):
        clients.registry_path().parent.mkdir(exist_ok=True)
        clients.registry_path().write_text('not JSON')
        self.assertFalse(clients.registry())
        self.assertFalse(clients.connected())
        self.assertEqual(clients.registry_path().read_text(),'not JSON')
        clients.registry_path().write_text('{"desktop-a":{"name":"Demo","links":true,"aliases":null}}')
        self.assertEqual(clients.connected(),{})
        self.assertIsNone(clients.client_id("Another"))

    def test_plain_apps_unsafe_and_anonymous_names_do_not_register(self):
        path=self.package("Tide","org.sample.tide",CFBundleURLTypes=[{"CFBundleURLSchemes":["chat"]}])
        self.assertIsNone(clients.observe("Tide","org.sample.tide",path,5))
        for name in ("", "unknown","mcp-client","../../bin/shell","client\nextra","https://private.invalid/☂","x"*180):
            self.assertIsNone(clients.register_mcp(name))
        self.assertEqual(clients.registry(),{})
        self.assertFalse(clients.registry_path().exists())
        self.assertFalse(config.CONFIG.exists())

    def test_social_voice_feature_is_not_an_agent(self):
        import attention
        path=self.package("Telegram","ru.keepcoder.Telegram",LSApplicationCategoryType="public.app-category.social-networking",
                          NSAudioCaptureUsageDescription="Allow voice chats with an AI Assistant")
        self.assertIsNone(clients.observe("Telegram","ru.keepcoder.Telegram",path,411))
        self.assertEqual(attention.classify("Telegram",{}),"沟通")
        for name,bundle in (("WeChat","com.tencent.xinwechat"),("TencentMeeting","com.tencent.meeting")):
            path=self.package(name,bundle,NSCameraUsageDescription="Share with an AI Assistant")
            self.assertIsNone(clients.observe(name,bundle,path,534))
        self.assertEqual(clients.registry(),{})

    def test_icon_from_asset_catalog_is_requested_once_and_never_executed(self):
        path=Path(self.package("Lamp AI","org.example.test",CFBundleExecutable="Lamp"))
        f=path/"Contents/MacOS/Lamp"
        f.parent.mkdir()
        f.write_text("Must never be executed")
        with patch("desktop_clients._system_icon",return_value=b"test-data") as read:
            key=clients.observe("Lamp AI","org.example.test",str(path),315)
            self.assertEqual(clients.icon(key),b"test-data")
            clients.observe("Lamp AI","org.example.test",str(path),315)
            read.assert_called_once_with(path)

    def test_manual_ai_identity_evidence_and_icon_safety(self):
        path=self.package("Lagoon","org.example.test",CFBundleIconFile="../../../secret")
        self.assertIsNone(clients.observe("Lagoon","org.example.test",path,134))
        key=clients.observe("Lagoon","org.example.test",path,134,tagged=True)
        self.assertIsNotNone(key)
        self.assertIsNone(clients.icon(key))
        self.assertIsNone(clients.icon(".."))
        self.assertIsNone(clients._png_from_icns(b"icns\x00\x00\x00\x10ic07\0\0\0\0"))
        self.assertIsNone(clients._png_from_icns(b"not an icon"))
        self.assertIsNone(clients._png_from_icns(b"icns\x00\x00\x00\x10ic07\xff\xff\xff\xff"))
        self.assertEqual(clients.identify("Lagoon","org.example.test"),key)

if __name__=="__main__":
    unittest.main()
