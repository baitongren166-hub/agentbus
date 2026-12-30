import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "core"))
import agentbus
import health


def codex_error(message):
    return json.dumps({"type": "error", "message": message}) + "\n"


class ErrorTextTest(unittest.TestCase):
    def test_command_output_mentioning_502_is_not_an_error(self):
        # 真实日志里的样子：agent 读到的代码里有 502，这是命令输出，不是它自己出错
        line = json.dumps({"type": "item.completed", "item": {"type": "command_execution", "command": "sed -n 1,80p server.py",
                                                              "aggregated_output": "return 502 Bad Gateway\nstatus 502"}})
        self.assertEqual(health.error_text(line, structured_only=True), "")

    def test_plain_stdout_is_ignored_but_stderr_counts(self):
        line = "unexpected status 502 Bad Gateway"
        self.assertEqual(health.error_text(line, structured_only=True), "")
        self.assertEqual(health.classify(health.error_text(line)), "gateway")

    def test_structured_error_events(self):
        self.assertEqual(health.classify(health.error_text(codex_error("Reconnecting... 2/5 (unexpected status 502 Bad Gateway)"), True)), "gateway")
        opencode = json.dumps({"type": "error", "error": {"type": "provider.no-route", "message": "Model unavailable: deepseek1/deepseek-flash"}})
        self.assertEqual(health.classify(health.error_text(opencode, True)), "model")
        codex_item = json.dumps({"type": "item.completed", "item": {"type": "error", "message": "stream disconnected before completion"}})
        self.assertEqual(health.classify(health.error_text(codex_item, True)), "network")
        result = json.dumps({"type": "result", "is_error": True, "result": "401 Unauthorized: invalid api key"})
        self.assertEqual(health.classify(health.error_text(result, True)), "auth")


class ErrorWatchTest(unittest.TestCase):
    def test_warns_after_repeats_within_window(self):
        w = health.ErrorWatch()
        msg = codex_error("unexpected status 502 Bad Gateway")
        self.assertIsNone(w.feed(0, msg, True, now=100))
        self.assertIsNone(w.feed(0, msg, True, now=130))
        verdict = w.feed(0, msg, True, now=160)
        self.assertEqual((verdict["key"], verdict["status"], verdict["count"]), ("gateway", "network", 3))
        self.assertIn("502", verdict["message"])

    def test_old_hits_fall_out_of_window(self):
        w = health.ErrorWatch()
        msg = codex_error("unexpected status 502 Bad Gateway")
        w.feed(0, msg, True, now=0)
        w.feed(0, msg, True, now=10)
        self.assertIsNone(w.feed(0, msg, True, now=10 + health.WINDOW + 1))

    def test_model_errors_trip_sooner_and_half_lines_wait(self):
        w = health.ErrorWatch()
        line = codex_error("model not found: gpt-nonexistent")
        self.assertIsNone(w.feed(1, line[:20], now=1))  # 半行：先不判断
        self.assertIsNone(w.feed(1, line[20:], now=2))
        self.assertEqual(w.feed(1, line, now=3)["key"], "model")


class RunnerTest(unittest.TestCase):
    def test_runner_allows_native_retry_after_warning(self):
        script = ("import json,sys,time\n"
                  "for i in range(5):\n"
                  "    print(json.dumps({'type':'error','message':f'Reconnecting... {i}/5 (unexpected status 502 Bad Gateway)'}), flush=True)\n"
                  "    time.sleep(0.18)\n"
                  "print('recovered')\n")
        with patch.object(agentbus,"_CUR",{}):
            result=agentbus._run("generic",[sys.executable,"-c",script])
        self.assertIn("recovered",result.stdout)
        self.assertEqual(result.returncode,0)

    def test_runner_lets_a_normal_agent_finish(self):
        script = ("import json\n"
                  "print(json.dumps({'type':'item.completed','item':{'type':'command_execution','aggregated_output':'HTTP 502 Bad Gateway'}}))\n"
                  "print('done')\n")
        with patch.object(agentbus, "_CUR", {}):
            res = agentbus._run("generic", [sys.executable, "-c", script])
        self.assertIn("done", res.stdout)


if __name__ == "__main__":
    unittest.main()
