"""The HUD reports only real OpenCodex request results from the local usage file."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"core"))
import desk_api,config


class RequestStatus(unittest.TestCase):
    now = 1_798_534_800

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.path = self.home/".opencodex"/"usage.jsonl"
        self.path.parent.mkdir()
        for p in [patch.object(Path, "home", return_value=self.home),
                  patch.object(config,"HOME",self.home/".agentbus"),
                  patch("time.time",return_value=self.now),
                  patch("socket.socket.connect",side_effect=AssertionError("no probe"))]:
            p.start()
            self.addCleanup(p.stop)

    def write(self, code, seconds=0, **fields):
        with self.path.open("ab") as f:
            event=dict(timestamp=(self.now+seconds)*1000,status=code,model=fields.pop("model","gpt-6.3-astra"),**fields)
            f.write((json.dumps(event)+"\n").encode())

    def current(self):
        return desk_api.pulse()["ocx"]

    def test_another_conversation_does_not_recover_a_failure(self):
        self.write(429,-10,conversationId="a")
        self.write(200,-9,conversationId="b")
        self.assertEqual(self.current()["code"],429)
        self.write(503,-8,conversationId="b")
        self.write(200,-7,conversationId="c")
        self.assertEqual(self.current()["code"],503)
        self.write(200,-6,conversationId="b")
        self.assertEqual(self.current()["code"],429)
        self.write(200,-5,conversationId="a")
        self.assertEqual(self.current()["code"],200)

    def test_only_the_affected_desktop_and_cli_lanes_are_marked(self):
        desktop=[{"agent":"codex","thread":"desktop-A","via":"desktop"},
                 {"agent":"codex","thread":"desktop-B","via":"desktop"}]
        jobs=[dict(agent="codex-2",id="job-2",kind="codex",session="worker-C")]
        import hashlib
        digest=lambda s:hashlib.sha256(s.encode()).hexdigest()[:32]
        self.write(429,-6,conversationId=digest("desktop-A"))
        self.write(200,-5,conversationId=digest("desktop-B"))
        self.write(502,-4,conversationId=digest("worker-C"))
        self.write(200,-2,conversationId=digest("desktop-B"))
        result=desk_api.pulse(sessions=desktop,running=jobs)
        lanes=result["ocxSessions"]["lanes"]
        self.assertCountEqual([(x["agent"],x["via"],x.get("job"),x["code"]) for x in lanes],
                              [("codex","desktop",None,429),("codex","desktop",None,200),("codex-2","cli","job-2",502)])
        self.assertEqual(result["ocx"]["code"],502)
        self.assertNotIn(digest("desktop-A"),json.dumps(result))
        self.assertNotIn("desktop-B",json.dumps(result))
        self.assertNotIn("worker-C",json.dumps(result))
        self.write(200,-1,conversationId=digest("worker-C"))
        recovered=desk_api.pulse(sessions=desktop,running=jobs)
        self.assertEqual(recovered["ocx"]["code"],429)
        self.assertEqual([x["key"] for x in recovered["ocxSessions"]["lanes"]],[x["key"] for x in lanes])

    def test_older_than_two_minutes_expires_independently(self):
        self.write(503,-119,conversationId="error")
        self.write(429,-16,conversationId="throttled")
        self.write(200,-2,conversationId="ok")
        self.assertEqual(self.current()["code"],503)
        with patch("time.time",return_value=self.now+2):
            self.assertEqual(self.current()["code"],429)
        with patch("time.time",return_value=self.now+105):
            self.assertEqual(self.current()["code"],200)

    def test_latest_and_minimal(self):
        self.assertIsNone(self.current())
        for i,code in enumerate([200,429,502,503,200]):
            self.write(code,i-4,provider="private",requestId="private",conversationId="private",
                       attempts=[{"status":401}],model="private/gpt-6-luna")
            self.assertEqual(self.current(),dict(code=code,at=(self.now+i-4)*1000,stale=False))
        self.assertFalse((self.home/".agentbus"/"desk.sqlite3").exists())

    def test_only_gpt_requests_and_no_tool_fallback(self):
        for model in ("deepseek-v3","codex-auto-review","qwen-coder","gemini","not-gpt-6","unknown","",None,123):
            self.write(200,-15,model=model)
        self.assertIsNone(self.current())
        self.write(429,-12,model="relay/GPT-6.3-astra")
        self.write(200,-11,model="codex-auto-review",servedModel="gpt-6.3-astra")
        self.write(503,-10,model="gemini")
        self.write(200,-9,model="gpt-5",servedModel="deepseek-v3")
        self.assertEqual(self.current()["code"],429)
        self.write(502,-7,model=None,requestedModel="gpt-6-luna")
        self.assertEqual(self.current()["code"],502)
        self.write(200,-5,model="gpt-image-2")
        self.assertEqual(self.current()["code"],200)
        self.write(503,-1,model="deepseek",requestedModel="gpt-6.3-astra")
        self.assertEqual(self.current()["code"],200)
        self.write(429,0,model="gpt-6.3-astra",requestedModel="codex-auto-review")
        self.assertEqual(self.current()["code"],200)

    def test_parallel_late_arrivals_keep_dashboard_order(self):
        self.write(429,-47,durationMs=28812)
        self.write(200,-1,durationMs=6694)
        self.write(503,-30,durationMs=55067)
        self.assertEqual(self.current()["code"],200)

    def test_partial_record_and_replacement(self):
        self.write(200,-3)
        with self.path.open("a") as f:
            f.write("not json\n"+json.dumps(dict(timestamp=self.now*1000,model="gpt-5.4",status=503))[:-2])
        self.assertEqual(self.current()["code"],200)
        with self.path.open("a") as f:f.write("3}\n")
        self.assertEqual(self.current()["code"],503)
        self.path.rename(self.path.with_suffix(".old"))
        self.assertIsNone(self.current())
        self.write(502,-10)
        self.assertEqual(self.current()["code"],502)

    def test_no_false_ok_on_incomplete_unavailable_or_invalid(self):
        self.path.write_text('{"status":200}\n{"timestamp":1798534800000,"attempts":[{"status":200}]}\n')
        self.assertIsNone(self.current())
        self.write(429,-2)
        self.write(0,-1)
        self.assertIsNone(self.current())
        self.write(200,0)
        self.assertEqual(self.current()["code"],200)
        with patch.object(Path,"stat",side_effect=PermissionError()):
            import ocx_status
            self.assertIsNone(ocx_status.latest())

    def test_same_file_no_rescan_age_and_rotation(self):
        self.write(429,-119)
        self.assertFalse(self.current()["stale"])
        with patch("time.time",return_value=self.now+4), patch.object(Path,"open",side_effect=AssertionError("unnecessary full read")):
            import ocx_status
            self.assertTrue(ocx_status.latest()["stale"])
        self.path.write_bytes(b"")
        self.assertIsNone(self.current())

    def test_binding_does_not_replay_and_usage_tail_can_be_noisy(self):
        import hashlib
        sid="chat-ABC"
        key=hashlib.sha256(sid.encode()).hexdigest()[:32]
        self.write(429,-51,conversationId=key)
        for i in range(193):
            self.write(200,-30,conversationId="ok",memo="x"*921)
        self.write(200,-54,conversationId=key)
        first=desk_api.pulse()["ocxSessions"]
        self.assertEqual(first["unmatched"][0]["code"],429)
        found=desk_api.pulse(sessions=[dict(agent="codex",thread=sid,via="desktop")])["ocxSessions"]
        self.assertEqual(found["lanes"][0]["key"],first["unmatched"][0]["key"])
        self.assertEqual(found["unmatched"],[])
        self.write(200,-1,conversationId=key)
        self.assertEqual(self.current()["code"],200)

    def test_single_error_between_refreshes_still_delivers_popup_event(self):
        self.write(429,-2,conversationId="a")
        self.write(200,-1,conversationId="a")
        self.write(200,0,conversationId="b")
        signals=desk_api.pulse(sessions=[dict(agent="codex",thread="a",via="desktop")])["ocxSessions"]
        self.assertEqual(signals["lanes"][0]["code"],200)
        self.assertEqual([f["code"] for f in signals["flashes"]],[429])
        with patch("time.time",return_value=self.now+3):
            self.assertFalse(desk_api.pulse()["ocxSessions"]["flashes"])

    def test_non_gpt_status_cannot_color_ordinary_agents_or_worker(self):
        self.write(502,-6,conversationId="worker")
        self.write(200,-3,conversationId="gpt")
        self.write(503,-2,conversationId="gpt",requestedModel="codex-auto-review")
        rows=desk_api.pulse(running=[dict(agent="plain",kind="other",session="worker"),
                           dict(agent="codex-2",kind="codex",session="worker",model="provider/Qwen-3")],
                  sessions=[dict(agent="codex",thread="gpt",via="desktop")])["ocxSessions"]
        self.assertEqual([(x["agent"],x["code"]) for x in rows["lanes"]],[("codex",200)])
        self.assertEqual([x["code"] for x in rows["unmatched"]],[502])

    def test_large_file_only_tail(self):
        with self.path.open("wb") as f:
            f.seek(280_000_000)
            f.write(b"\n")
        self.write(503)
        import tracemalloc
        tracemalloc.start()
        try:
            self.assertEqual(self.current()["code"],503)
            self.assertLess(tracemalloc.get_traced_memory()[1],1_500_000)
        finally:
            tracemalloc.stop()

if __name__=="__main__":
    unittest.main()
