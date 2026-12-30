import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "core"))
import agentbus
import codex_thread
import config
import feishu
import jobs
import mcp_server


TOPIC_ENV = {"AGENTBUS_WINDOW": "1", "AGENTBUS_FEISHU": "om_topic",
             "AGENTBUS_CONV": "fs-123456789", "AGENTBUS_TOPIC_TITLE": "第一句话"}


def result(*events, status=0):
    return subprocess.CompletedProcess([], status, "\n".join(map(json.dumps, events)), "")


class RuntimeTests(unittest.TestCase):
    def run_agent(self, aid, kind, results, session=None, topic=True, extra_env=None):
        with tempfile.TemporaryDirectory() as tmp, \
                patch.dict(agentbus.os.environ, {"HOME":tmp,"CODEX_HOME":str(Path(tmp)/".codex"),**(TOPIC_ENV if topic else {}), **(extra_env or {})}, clear=True), \
                patch.object(config, "HOME", Path(tmp)/".agentbus"), \
                patch.object(agentbus, "_CUR", {}), patch.object(agentbus, "load_config", return_value={}), \
                patch.object(agentbus, "_read_text", return_value="[mcp_servers.agentbus]"), \
                patch.object(agentbus, "_run", side_effect=results) as run, \
                patch.object(agentbus, "_dsh_headless", return_value="/fake/dsh"), \
                patch.object(agentbus, "doubao_cli_cmd", return_value=["doubao", "headless"]):
            root = Path(tmp) / "目录"
            root.mkdir()
            out = agentbus.run_agent(aid, {"name": aid, "run": kind}, root, "原文", session, root / "run")
        return out, run.call_args_list

    def test_codex_selects_app_server_only_for_feishu_window(self):
        out, calls = self.run_agent("codex", "codex", [result(
            {"type": "thread.started", "thread_id": "existing"},
            {"type": "turn.completed", "reply": "答复", "usage": {"input_tokens": 10}},
        )], session="existing")
        self.assertEqual(out[:2], ("答复", "existing"))
        self.assertEqual(out[3]["input"], 10)
        args = json.loads(calls[0].kwargs["input"])
        self.assertEqual(calls[0].args[1][-1], "codex-thread")
        self.assertEqual(args["session"], "existing")
        self.assertEqual(args["title"], "第一句话")
        self.assertIn('mcp_servers.agentbus.env.AGENTBUS_FEISHU="om_topic"', args["cmd"])
        _, calls = self.run_agent("codex", "codex", [result()], topic=False,
                                  extra_env={"AGENTBUS_FEISHU": "om_topic"})
        self.assertEqual(calls[0].args[1][:2], ["codex", "exec"])

    def test_opencode_title_and_resume_use_original_id(self):
        output = result({"type": "text", "sessionID": "ses_original", "part": {"text": "答复"}})
        out, calls = self.run_agent("opencode", "opencode", [output])
        self.assertEqual(out[1], "ses_original")
        self.assertEqual(calls[0].args[1][-3:-1], ["--title", "第一句话"])
        out, calls = self.run_agent("opencode", "opencode", [result(
            {"data": {"id": "ses_original"}}), output], session="ses_original")
        self.assertEqual(out[:2], ("答复", "ses_original"))
        self.assertEqual(calls[0].args[1], ["opencode", "api", "GET", "/api/session/ses_original"])
        self.assertIn("--session", calls[1].args[1])
        _, calls = self.run_agent("opencode", "opencode", [result({"error": "missing"}, status=1)],
                                  session="ses_original")
        self.assertEqual(len(calls), 1)

    def test_doubao_maps_unique_name_and_renames_before_wait(self):
        receipt = {"accepted": True, "conversationId": "s1", "runId": "r1"}
        answer = {**receipt, "status": "completed", "reply": {"text": "答复"}}
        out, calls = self.run_agent("doubao", "doubao", [
            result({"projects": [{"name": "其他", "id": "x"}, {"name": "目录", "id": "p1"}]}),
            result(receipt), result({"verified": True}), result(answer),
        ], extra_env={"AGENTBUS_TOPIC_TITLE": "甲" + "📁" * 10})
        commands = [c.args[1] for c in calls]
        self.assertEqual(out[:2], ("答复", "s1"))
        self.assertEqual(commands[1][5:7], ["work", "--project"])
        self.assertEqual(commands[1][7], "p1")
        self.assertEqual(commands[2][3:6], ["rename", "s1", "甲" + "📁" * 9])
        self.assertEqual(commands[3][3:7], ["wait", "s1", "--run", "r1"])
        _, calls = self.run_agent("doubao", "doubao", [
            result({"projects": [{"name": "目录", "id": "p1"}, {"name": "目录", "id": "p2"}]}),
            result(receipt), result({"verified": True}), result(answer),
        ])
        self.assertNotIn("--project", calls[1].args[1])

    def test_dsh_saves_session_event_even_if_turn_fails_then_resumes(self):
        sid = "session-original"
        start = {"type": "session", "sessionId": sid}
        out, calls = self.run_agent("dsh", "dsh", [result(start, status=1)])
        self.assertEqual(out[1], sid)
        self.assertTrue(agentbus._looks_failed(out[0]))
        self.assertNotIn("--session-id", calls[0].args[1])
        out, calls = self.run_agent("dsh", "dsh", [result(
            start, {"type": "final", "sessionId": sid, "text": "续聊成功"})], session=out[1])
        self.assertEqual(out[:2], ("续聊成功", sid))
        self.assertEqual(calls[0].args[1], ["/fake/dsh", "headless", "--json", "--session-id", sid, "-"])


class CodexProtocolTests(unittest.TestCase):
    def test_persistent_project_thread_title_and_items(self):
        server = Mock()
        server.pending = []
        server.call.side_effect = [
            {"data": [], "nextCursor": "page-2"},
            {"data": [{"id": "p1", "roots": [{"path": "/tmp"}]}]},
            {"thread": {"id": "t1"}}, {}, {"turn": {"id": "r1"}},
        ]
        root = str(Path("/tmp").resolve())
        server.next_event.side_effect = [
            {"method": "item/completed", "params": {"threadId": "t1", "turnId": "r1",
                "item": {"type": "agentMessage", "text": "回答"}}},
            {"method": "thread/tokenUsage/updated", "params": {"threadId": "t1", "turnId": "r1",
                "tokenUsage": {"total": {"inputTokens": 300}, "last": {"inputTokens": 20}}}},
            {"method": "turn/completed", "params": {"threadId": "t1", "turn": {"id": "r1", "status": "completed"}}},
        ]
        with patch.object(codex_thread, "emit") as emit:
            self.assertTrue(codex_thread.turn(server, root, "原文", title="第一句"))
        self.assertEqual(server.call.call_args_list[1], call("project/list", cursor="page-2", limit=100))
        self.assertEqual(server.call.call_args_list[2], call("thread/start", ephemeral=False, cwd=root,
                         approvalPolicy="never", sandbox="danger-full-access", projectId="p1"))
        self.assertEqual(server.call.call_args_list[3], call("thread/name/set", threadId="t1", name="第一句"))
        self.assertEqual(emit.call_args_list[1], call("item.completed", item={"type": "agent_message", "text": "回答"}))
        self.assertEqual(emit.call_args.kwargs["usage"]["input_tokens"], 20)

    def test_registers_missing_root_using_native_api(self):
        server = Mock()
        server.call.side_effect = [{"data": []}, {"project": {"id": "new-id"}}]
        self.assertEqual(codex_thread.project_id(server, "/tmp/新目录"), "new-id")
        self.assertEqual(server.call.call_args.args, ("project/create",))
        self.assertEqual(server.call.call_args.kwargs["roots"], [{"path": "/tmp/新目录"}])

    def test_resume_failure_does_not_open_a_new_thread(self):
        server = Mock()
        server.call.side_effect = codex_thread.RpcError("missing")
        with self.assertRaises(codex_thread.RpcError):
            codex_thread.turn(server, "/tmp", "原文", session="missing", title="第一句")
        self.assertEqual(server.call.call_args.args, ("thread/resume",))
        self.assertEqual(server.call.call_count, 1)


class FeishuTopicTests(unittest.TestCase):
    def setUp(self):
        self.key = "om_topic"
        self.chat = {"lead": "codex", "mode": "lead", "project": "目录", "chat_id": "oc_group", "conv": "fs-123456789"}
        self.st = {"chats": {self.key: self.chat}, "enabled": True, "owner": "ou_owner",
                   "lead_job": {}, "lead_retry": {}, "mark": {}, "queue": {}}

    def test_first_owner_sentence_supplies_title_and_failed_round_keeps_routing(self):
        with patch.object(feishu, "state", return_value=self.st), \
                patch.object(feishu, "update", side_effect=lambda fn: fn(self.st)), \
                patch.object(feishu, "_face", return_value=None), patch.object(feishu, "_name", return_value="GPT"), \
                patch.object(feishu, "_root", return_value="/tmp"), patch.object(feishu, "reply", return_value="om_card") as reply, \
                patch.object(mcp_server, "start_job", return_value="job") as start:
            feishu.wake_lead(self.key, owner="第一句。第二句不进标题")
            self.st["lead_job"].clear()  # 第一轮失败，briefed 仍为假。
            feishu.wake_lead(self.key, owner="接着聊")
        self.assertEqual(self.chat["topic_title"], "第一句")
        for launched in start.call_args_list:
            self.assertFalse(launched.args[0]["new"])
            self.assertEqual(launched.kwargs["env_extra"]["AGENTBUS_TOPIC_TITLE"], "第一句")
            self.assertEqual(launched.kwargs["env_extra"]["AGENTBUS_CONV"], self.chat["conv"])
        button = reply.call_args.args[2]["body"]["elements"][-1]["columns"][0]["elements"][0]
        self.assertEqual(button["text"]["content"], "回电脑接手")

    def test_handoff_checks_owner_group_and_conversation(self):
        ev = {"context": {"open_chat_id": "oc_group"}, "operator": {"open_id": "ou_owner"},
              "action": {"value": {"act": "handoff", "key": self.key, "conv": self.chat["conv"]}}}
        with patch.object(feishu, "state", return_value=self.st), patch.object(feishu.threading, "Thread") as thread:
            self.assertEqual(feishu._on_card(ev)["toast"]["type"], "success")
            self.assertEqual(thread.call_args.kwargs["args"], (feishu._send_handoff, self.key, self.chat["conv"], "oc_group"))
            ev["context"]["open_chat_id"] = "oc_other"
            self.assertEqual(feishu._on_card(ev)["toast"]["type"], "info")
            ev["operator"]["open_id"] = "ou_other"
            self.assertEqual(feishu._on_card(ev)["toast"]["type"], "error")
            self.assertEqual(thread.call_count, 1)

    def test_title_stops_at_english_sentence_without_splitting_filename(self):
        with patch.object(feishu, "update", side_effect=lambda fn: fn(self.st)), patch.object(feishu, "_kick"):
            feishu.wake_lead(self.key, owner="Review app.js. Then explain it.")
        self.assertEqual(self.chat["topic_title"], "Review app.js")

    def test_handoff_uses_sessions_json_and_reports_missing_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = bus = Path(tmp)
            with patch("config.project", return_value=("目录", root, bus, "")):
                self.assertIn("这个话题还没开始", str(feishu._handoff_card(self.chat)))
                key = agentbus.sess_key(self.chat["lead"], self.chat["conv"])
                sid = "019a0000-1111-7222-8333-444444444444"
                (bus / "sessions.json").write_text(json.dumps({key: sid}), encoding="utf-8")
                with patch.object(feishu, "_codex_session_details", return_value=("桌面标题", "桌面项目")), \
                        patch.object(feishu, "load_config", return_value={}), \
                        patch.object(feishu, "agents_dict", return_value={"codex": {"run": "codex"}}):
                    card = feishu._handoff_card(self.chat)
        self.assertIn("项目「桌面项目」→ 会话「桌面标题」", str(card))
        self.assertIn(f"codex://threads/{sid}", str(card))

    def test_dsh_running_json_exposes_session_and_progress(self):
        with tempfile.TemporaryDirectory() as tmp:
            live = Path(tmp) / "run.live"
            live.write_text(result({"type": "session", "sessionId": "session-A"},
                                   {"type": "text", "text": "进行中"}).stdout, encoding="utf-8")
            rec = {"out": str(live), "kind": "dsh"}
            self.assertEqual(jobs.session_of(rec), "session-A")
            self.assertEqual(jobs.events(rec)[0]["text"], "进行中")
