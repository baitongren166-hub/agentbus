import os
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from types import SimpleNamespace
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "core"))
import config, routing, agentbus, mcp_server


class RoutingTests(TestCase):
    def setUp(self):
        self.cfg = dict(roster={"office": ["gemini", "gemini-2", "codex"]},
                        jobs={n: {"tag:文案":"prefer"} for n in ("gemini", "gemini-2", "codex")},
                        clones={"gemini-2":{"base":"gemini"}})
        for p in (patch.dict(os.environ, {"AGENTBUS_SELF":"反重力"}, clear=True),
                  patch.object(config, "dispatch_backend", return_value="cli"),
                  patch.object(config, "cli_ready", return_value=False),
                  patch.object(agentbus, "project", return_value=("通用", Path.cwd(), Path.cwd(),"")),
                  patch.object(mcp_server, "project", return_value=("通用", Path.cwd(), Path.cwd(),"")),
                  patch.object(agentbus, "load_config", return_value=self.cfg),
                  patch.object(mcp_server, "load_config", return_value=self.cfg),
                  patch("subprocess.Popen", side_effect=AssertionError("unexpected process"))):
            p.start()
            self.addCleanup(p.stop)

    def test_origin(self):
        self.assertEqual(routing.actor("codex"), "gemini")
        for token in ("AGY_SESSION_ID", "ANTIGRAVITY_CONVERSATION_ID", "GEMINI_CLI"):
            with patch.dict(os.environ,{token:"ab"},clear=True):
                self.assertEqual(routing.actor(),"gemini")

    def test_aliases_and_clone(self):
        for target in ("GEMINI","agy","反重力","Antigravity","gemini-2"):
            with self.assertRaisesRegex(ValueError, "拦截自派"):
                routing.resolve(self.cfg,target,"gemini")

    def test_other(self):
        self.assertEqual(routing.resolve(self.cfg,"文案","gemini"), ("codex","文案"))
        self.assertEqual(routing.resolve(self.cfg,"gemini","codex"), ("gemini",None))
        with self.assertRaisesRegex(ValueError,"无法确认"):
            routing.resolve(self.cfg,"gemini","unknown")

    def test_chain(self):
        os.environ["AGENTBUS_CHAIN"]="gemini"
        with self.assertRaisesRegex(ValueError,"拦截自派"):
            routing.resolve(self.cfg,"gemini","codex")

    def test_cli(self):
        a=SimpleNamespace(agent="gemini", project="通用", sender="codex", batch="", task="local")
        with self.assertRaisesRegex(SystemExit, "拦截自派"):
            agentbus.cmd_ask(a)

    def test_mcp(self):
        with self.assertRaisesRegex(ValueError,"拦截自派"):
            mcp_server.start_job({"agent":"gemini","project":"通用","task":"local","sender":"x"})

