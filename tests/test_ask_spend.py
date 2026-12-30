"""问一下（用本机假模型服务，不连外网）、消耗明细、共享记忆撤回。"""
import json
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "core"))
import ask
import config
import knowledge
import spend
import wallet


def _say(text):
    return [{"choices": [{"delta": {"content": c}}]} for c in text] + [{"choices": [], "usage": {"total_tokens": 7}}]


def _call(name, **args):
    a = json.dumps(args, ensure_ascii=False)
    return [{"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "c1", "function": {"name": name, "arguments": a[:4]}}]}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": a[4:]}}]}}]}]


class AskTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        root = t / "proj"
        root.mkdir()
        (root / "AGENTS.md").write_text("# 规矩\n\n封面主标题不超过 8 个字\n", "utf-8")
        (root / "项目.json").write_text(json.dumps({"当前批次": "A", "开工必读": ["AGENTS.md"]}, ensure_ascii=False), "utf-8")
        (t / "projects.json").write_text(json.dumps({"测试": {"root": str(root), "bus": str(root / "bus"), "batch": "A"}}, ensure_ascii=False), "utf-8")
        self.script, self.asked, test = [], [], self

        class Fake(BaseHTTPRequestHandler):
            def do_POST(self):
                test.asked.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                step = test.script.pop(0)
                if isinstance(step, int):
                    self.send_response(step)
                    self.end_headers()
                    return
                self.send_response(200)
                self.end_headers()
                try:
                    for d in step:
                        if isinstance(d, float):
                            time.sleep(d)
                            continue
                        self.wfile.write(f"data: {json.dumps(d)}\n\n".encode())
                        self.wfile.flush()
                except OSError:
                    pass

            def log_message(self, *a):
                pass

        self.srv = HTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        acc = {"w": {"provider": "deepseek", "base": f"http://127.0.0.1:{self.srv.server_port}", "models": ["x-pro", "x-flash"]}}
        self.patches = [patch.object(config, "PROJECTS", t / "projects.json"), patch.object(knowledge, "_store", lambda: t / "mem"),
                        patch.object(wallet, "accounts", lambda: acc), patch.object(wallet, "key_of", lambda k: "k"),
                        patch.object(config, "load_config", lambda: {})]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.srv.shutdown()
        self.srv.server_close()
        self.tmp.cleanup()

    def run_ask(self, q, *script, **kw):
        self.script[:] = script
        key = ask.start({"q": q, "project": "测试", **kw})["id"]
        for _ in range(400):
            out = ask.look(key)
            if out["state"] != "run":
                return out
            time.sleep(.01)
        self.fail("没跑完")

    def test_answer_streams_with_source(self):
        out = self.run_ask("主标题", _call("search", query="主标题"), _say("不超过 8 个字 [1]"))
        self.assertEqual((out["state"], out["text"], out["tokens"], out["model"]), ("done", "不超过 8 个字 [1]", 7, "x-flash"))
        self.assertIn("AGENTS.md", out["sources"][0]["source"])
        self.assertIn("8 个字", out["sources"][0]["text"])
        self.assertEqual(self.asked[1]["messages"][-1]["role"], "tool")

    def test_remember_is_only_a_proposal(self):
        out = self.run_ask("以后封面别用蓝色，记住", _call("remember", text="封面不用蓝色"), _say("提给你了"))
        self.assertEqual(out["propose"], [{"op": "add", "text": "封面不用蓝色", "scope": "project"}])
        name, root, _, batch = config.project("测试")
        self.assertEqual(knowledge.entries(name, root, batch, review="all"), [])  # 没点确认，什么都没写

    def test_read_stays_inside_guides(self):
        out = self.run_ask("看看", _call("read", path="../../etc/passwd"), _say("读不了"))
        self.assertEqual(out["state"], "done")
        self.assertIn("读不了", self.asked[1]["messages"][-1]["content"])

    def test_errors_reach_the_screen(self):
        self.assertEqual(self.run_ask("在吗", 402)["error"], "模型账户余额不足")
        with patch.object(wallet, "accounts", lambda: {}):
            self.assertIn("还没接模型账户", self.run_ask("在吗")["error"])
        with self.assertRaises(ValueError):
            ask.start({"q": "  "})

    def test_stop_keeps_partial_text(self):
        self.script[:] = [_say("前半") + [.6] + _say("后半")]
        key = ask.start({"q": "长一点", "project": "测试"})["id"]
        for _ in range(200):
            if ask.look(key)["text"] == "前半":
                break
            time.sleep(.01)
        ask.stop(key)
        time.sleep(.8)
        out = ask.look(key)
        self.assertTrue(out["stopped"])
        self.assertNotIn("后半", out["text"])

    def test_claude_is_never_picked(self):
        relay = {"r": {"provider": "custom", "base": "https://relay.example/v1", "models": ["claude-x", "Claude-flash"]},
                 "n": {"provider": "anthropic", "base": "https://api.anthropic.com", "models": ["m"]}}
        with patch.object(wallet, "accounts", lambda: relay):
            self.assertEqual(ask.brain({"settings": {"ask": {"account": "r", "model": "claude-x"}}}), (None, None))
            relay["r"]["models"].append("other")
            self.assertEqual(ask.brain({}), ("r", "other"))

    def test_memory_can_be_undone(self):
        name, root, _, batch = config.project("测试")
        r = knowledge.propose(name, root, "封面不用蓝色", source="我")
        self.assertEqual(knowledge.review(name, root, r["id"], True)["state"], "approved")
        self.assertEqual(knowledge.review(name, root, r["id"], False)["state"], "archived")
        self.assertEqual(knowledge.entries(name, root, batch), [])
        self.assertEqual(knowledge.review(name, root, r["id"], True)["state"], "approved")  # 点错了能撤回


class SpendTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ledger = Path(self.tmp.name) / "l.jsonl"
        self.ledger.write_text("x", "utf-8")
        spend._cache.update(key=None, rows=[])
        self.now = int(time.time())

    def tearDown(self):
        spend._cache.update(key=None, rows=[])
        self.tmp.cleanup()

    def rows(self, recs):
        with patch.object(config, "LEDGER", self.ledger), patch.object(config, "_settled", return_value=recs), \
                patch.object(config, "load_config", return_value={}), patch.object(config, "agents_dict", return_value={"g2": {"run": "codex-x"}}):
            return spend.report(7)["rows"], spend.summary(7)

    def rec(self, rid, agent, billing, cost, ago=60, **kw):
        t = self.now - ago
        return {"id": rid, "agent": agent, "billing": billing, "start": t, "end": t + 10, "seconds": 10, "cost": cost, "ok": True, "project": "P", **kw}

    def test_rows_keep_kinds_apart_and_admit_gaps(self):
        rows, total = self.rows([
            self.rec("a", "z", "deepseek", {"ok": True, "cny": 1.5}, 400, title="# 标题\n正文"),
            self.rec("b", "g2", "codex", {"ok": True, "weekly": 3, "cny": 9}, 300, tokens={"input": 100, "cache": 80, "output": 5}),
            self.rec("c", "z", "deepseek", {"ok": False}, 200),
            self.rec("d", "w", "none", {}, 100),
            self.rec("e", "g2", "codex", {"ok": True, "weekly": -80}, 50),
            self.rec("old", "z", "deepseek", {"ok": True, "cny": 99}, 30 * 86400)])
        by = {r["id"]: r for r in rows}
        self.assertNotIn("old", by)
        self.assertEqual((by["a"]["cny"], by["a"]["n"], by["a"]["k"]), (1.5, "标题", 1))
        self.assertEqual((by["b"]["cny"], by["b"]["wk"]), (0, 3))
        self.assertEqual((by["b"]["ti"], by["b"]["tc"], by["b"]["to"]), (20, 80, 5))  # codex 的输入已含缓存，不算两遍
        self.assertEqual((by["c"]["k"], by["d"]["k"]), (0, 3))
        self.assertEqual(by["e"]["wk"], 0)  # 额度重置不会变成负消耗
        self.assertEqual(total["合计"]["元"], 1.5)

    def test_missing_ledger(self):
        with patch.object(config, "LEDGER", Path(self.tmp.name) / "none"):
            self.assertEqual(spend.report()["rows"], [])


if __name__ == "__main__":
    unittest.main()
