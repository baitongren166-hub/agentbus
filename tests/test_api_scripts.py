import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "core"))
import api_agent


class ApiScriptTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "proj"
        (self.root / "工具" / "审核意见").mkdir(parents=True)
        (self.root / "工具" / "录屏").mkdir()
        (self.root / "工具" / "审核意见" / "版本.py").write_text("import sys\nprint('最新=' + '/'.join(sys.argv[1:]))\n", "utf-8")
        (self.root / "工具" / "审核意见" / "慢.py").write_text("import time\ntime.sleep(5)\n", "utf-8")
        (self.root / "工具" / "审核意见" / "说.sh").write_text("echo sh:$1\n", "utf-8")
        (self.root / "工具" / "录屏" / "剪气口.py").write_text("print('ok')\n", "utf-8")
        (self.root / "工具" / "录屏" / "别的.py").write_text("print('不该跑')\n", "utf-8")
        (self.root / "外面.py").write_text("print('不该跑')\n", "utf-8")
        (Path(self.tmp.name) / "越界.py").write_text("print('不该跑')\n", "utf-8")
        self.ps = {"_default": "x", "x": {"root": str(self.root), "bus": "/nonexistent",
                                          "scripts": ["工具/审核意见/", "工具/录屏/剪气口.py", "../越界.py", "外面.py"]}}
        self.p = patch.object(api_agent, "projects", lambda: self.ps)
        self.p.start()

    def tearDown(self):
        self.p.stop()
        self.tmp.cleanup()

    def run_script(self, script, args=None, **kw):
        return api_agent.run_script(str(self.root), script, args or [], **kw)

    def test_whitelisted_scripts_run(self):
        out, rec = self.run_script("工具/审核意见/版本.py", ["2-录制素材/批次", "80"])
        self.assertIn("退出码 0", out)
        self.assertIn("最新=2-录制素材/批次/80", out)
        self.assertTrue(rec["ok"])
        self.assertIn("sh:你好", self.run_script("工具/审核意见/说.sh", ["你好"])[0])
        self.assertIn("ok", self.run_script("工具/录屏/剪气口.py")[0])
        self.assertIn("最新=a", self.run_script("python3 工具/审核意见/版本.py", ["a"])[0])

    def test_outside_and_unlisted_are_refused(self):
        for script in ["工具/录屏/别的.py", "外面.py", "../越界.py", "工具/../外面.py", "/bin/ls", "工具/审核意见/../../外面.py",
                       "工具/审核意见/版本.py | cat", "工具/审核意见/版本.py>x", "rm 工具/审核意见/版本.py", "工具/审核意见/没有.py"]:
            out, rec = self.run_script(script)
            self.assertTrue(out.startswith("拒绝运行"), script)
            self.assertFalse(rec["ok"])
        for args in [["a | cat"], ["> x"], ["../外面"], ["a; rm -rf b"], ["$(id)"]]:
            self.assertTrue(self.run_script("工具/审核意见/版本.py", args)[0].startswith("拒绝运行"), args)

    def test_symlink_escape_is_refused(self):
        (self.root / "工具" / "审核意见" / "链.py").symlink_to(self.root / "外面.py")
        self.assertTrue(self.run_script("工具/审核意见/链.py")[0].startswith("拒绝运行"))

    def test_off_by_default(self):
        self.ps["x"].pop("scripts")
        self.assertEqual(api_agent.allowed_scripts(str(self.root)), [])
        self.assertTrue(self.run_script("工具/审核意见/版本.py")[0].startswith("拒绝运行"))

    def test_whitelist_only_keeps_tools_dir(self):
        self.assertEqual(api_agent.allowed_scripts(str(self.root)), ["工具/审核意见/", "工具/录屏/剪气口.py"])

    def test_timeout(self):
        out, rec = self.run_script("工具/审核意见/慢.py", timeout=1)
        self.assertIn("超时", out)
        self.assertEqual(rec["error"], "timeout")

    def test_agent_loop_offers_tool_and_logs_calls(self):
        replies = [{"choices": [{"message": {"content": "", "tool_calls": [
                       {"id": "c1", "function": {"name": "run_script", "arguments": json.dumps({"script": "工具/审核意见/版本.py", "args": ["d", "80"]})}}]}}]},
                   {"choices": [{"message": {"content": "最新=d/80"}}]}]
        bodies = []

        def post(base, key, body, timeout):
            bodies.append(json.loads(json.dumps(body)))
            return replies[len(bodies) - 1]

        with patch.object(api_agent, "SESS", Path(self.tmp.name) / "sess"), patch.object(api_agent, "_post", post), \
                patch.object(api_agent.wallet, "key_of", lambda a: "k"), patch.object(api_agent.wallet, "accounts", lambda: {"acc": {"base": "http://x"}}):
            text, sid, raw, tok = api_agent.run("acc", "m", "跑版本", str(self.root))
        self.assertEqual(text, "最新=d/80")
        self.assertIn("run_script", [t["function"]["name"] for t in bodies[0]["tools"]])
        self.assertIn("run_script", bodies[0]["messages"][0]["content"])
        self.assertIn("最新=d/80", bodies[1]["messages"][-1]["content"])
        logged = [json.loads(x) for x in raw.splitlines() if "run_script" in json.loads(x)]
        self.assertEqual(logged[0]["run_script"], "工具/审核意见/版本.py")
        self.assertEqual(logged[0]["args"], ["d", "80"])
        self.assertEqual(logged[0]["code"], 0)

    def test_agent_loop_without_whitelist_has_no_tool(self):
        self.ps["x"].pop("scripts")
        bodies = []

        def post(base, key, body, timeout):
            bodies.append(body)
            return {"choices": [{"message": {"content": "好"}}]}

        with patch.object(api_agent, "SESS", Path(self.tmp.name) / "sess"), patch.object(api_agent, "_post", post), \
                patch.object(api_agent.wallet, "key_of", lambda a: "k"), patch.object(api_agent.wallet, "accounts", lambda: {"acc": {"base": "http://x"}}):
            api_agent.run("acc", "m", "hi", str(self.root))
        self.assertNotIn("run_script", [t["function"]["name"] for t in bodies[0]["tools"]])
        self.assertEqual(bodies[0]["messages"][0]["content"], api_agent.SYSTEM)


if __name__ == "__main__":
    unittest.main()
