import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "core"))
import activity
import jobs
import pf


@unittest.skipIf(pf.IS_WIN, "按环境变量找进程只在 macOS / Linux 上")
class KillTaggedTest(unittest.TestCase):
    def test_kills_detached_children_but_keeps_shared_service(self):
        tag = "test-" + uuid.uuid4().hex[:8]
        env = dict(os.environ, AGENTBUS_RUN=tag)
        # 脱离了进程组（setsid）的子进程：killpg 杀不到，按标记能找到
        sleeper = [sys.executable, "-c", "import time; time.sleep(60)"]  # /bin 下的系统程序读不到环境变量，这里用 python
        a = subprocess.Popen(sleeper, env=env, start_new_session=True)
        b = subprocess.Popen(sleeper + ["x"], env=env, start_new_session=True)
        # 几单共用的后台服务（命令行带 serve --service）：不跟着停
        svc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", "serve --service"], env=env)
        try:
            time.sleep(0.5)
            found = pf.tagged_pids(tag)
            self.assertIn(a.pid, found)
            self.assertIn(b.pid, found)
            self.assertNotIn(svc.pid, found)
            self.assertEqual(pf.kill_tagged(tag, grace=1), [])
            a.wait(5)
            b.wait(5)
            self.assertIsNone(svc.poll())
        finally:
            for p in (a, b, svc):
                p.kill()
                p.wait()


@unittest.skipIf(pf.IS_WIN, "进程树只在 macOS / Linux 上")
class TreeTest(unittest.TestCase):
    def test_descendants_include_setsid_grandchildren(self):
        # sh 起一个 setsid 出去的 python（新进程组：killpg 杀不到），再起一个 /bin/sleep（读不到环境变量）
        p = subprocess.Popen(["sh", "-c", f"{sys.executable} -c 'import os,time; os.setsid(); time.sleep(60)' & sleep 60 & wait"],
                             start_new_session=True)
        try:
            time.sleep(0.8)
            kids = pf.descendants([p.pid])
            self.assertGreaterEqual(len(kids), 2)
            pf.kill_tree(p)  # 原来的做法：只杀进程组
            p.wait()
            left = [k for k in kids if pf.pid_alive(k)]
            self.assertTrue(left)  # setsid 出去的那个还活着：这就是残留
            self.assertEqual(pf.kill_pids(left, grace=1), [])
        finally:
            p.kill()


class AbortSessionTest(unittest.TestCase):
    def test_opencode_goes_through_server_interrupt(self):
        done = subprocess.CompletedProcess([], 0, '{"interrupted":true}', "")
        with patch("jobguard.has_service", return_value=True), patch.object(subprocess, "run", return_value=done) as run:
            self.assertIn("已中止", jobs.abort_session("opencode", "ses_abc"))
        argv = run.call_args[0][0]
        self.assertEqual(argv[-2:], ["POST", "/api/session/ses_abc/interrupt?resume=false"])

    def test_other_kinds_and_missing_session_do_nothing(self):
        with patch.object(subprocess, "run") as run:
            self.assertEqual(jobs.abort_session("codex", "t1"), "")
            self.assertEqual(jobs.abort_session("opencode", None), "")
            run.assert_not_called()

    @unittest.skipUnless(pf.IS_MAC, "macOS")
    def test_absent_service_not_started(self):
        with patch("jobguard.has_service", return_value=False), patch.object(subprocess, "run") as run:
            self.assertIn("未确认", jobs.abort_session("opencode", "ses_x"))
            run.assert_not_called()

    @unittest.skipIf(pf.IS_MAC, "macOS 停单用同步核验，见 test_jobguard")
    def test_stop_aborts_session_then_sweeps(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "j.json"
            f.write_text(json.dumps({"id": "p/j", "kind": "opencode", "session": "ses_x", "run": "j"}))
            with patch.object(jobs, "abort_session") as abort, patch.object(pf, "kill_job", return_value=True), \
                    patch.object(jobs, "cleanup", return_value=("", [])) as clean:
                self.assertTrue(jobs.stop(dict(json.loads(f.read_text()), _file=str(f))))
                time.sleep(0.2)
            abort.assert_called_once_with("opencode", "ses_x")
            clean.assert_called_once()


PS = """  02:00 /Applications/Claude.app/Contents/Helpers/disclaimer --pgroup -- /Users/x/Library/Application Support/Claude/claude-code/2/claude.app/Contents/MacOS/claude --resume=aaaaaaaa-0000-0000-0000-000000000000
  02:00 /Users/x/Library/Application Support/Claude/claude-code/2/claude.app/Contents/MacOS/claude --output-format stream-json --resume=aaaaaaaa-0000-0000-0000-000000000000
  05:00 /bin/zsh -c ls ~/.claude
  10:00 /Applications/Claude.app/Contents/MacOS/Claude
"""


class ClaudeLiveTest(unittest.TestCase):
    def test_procs_only_count_real_claude(self):
        with patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, PS, "")):
            procs = activity.claude_procs()
        self.assertEqual([sid for _, sid in procs], ["aaaaaaaa-0000-0000-0000-000000000000"])

    def mid_turn(self, d, sid):
        f = Path(d) / f"{sid}.jsonl"
        f.write_text(json.dumps({"type": "assistant", "message": {"stop_reason": "tool_use"}, "cwd": "/x"}, separators=(",", ":")) + "\n")
        return str(f)

    def sessions(self, files, procs):
        with patch.object(activity, "_recent_files", return_value=files), patch.object(activity, "claude_procs", return_value=procs):
            return [x["conv"] for x in activity.sessions_claude()]

    def test_closed_claude_is_not_working(self):
        with tempfile.TemporaryDirectory() as d:
            a = self.mid_turn(d, "aaaaaaaa-0000-0000-0000-000000000000")
            b = self.mid_turn(d, "bbbbbbbb-0000-0000-0000-000000000000")
            self.assertEqual(self.sessions([a, b], []), [])                                       # 全关了
            self.assertEqual(self.sessions([a, b], [(0, "aaaaaaaa-0000-0000-0000-000000000000")]), ["aaaaaaaa-000"])
            self.assertEqual(len(self.sessions([a, b], [(0, None)])), 2)                         # 终端里开的、早就在跑
            self.assertEqual(self.sessions([a], [(time.time() + 60, None)]), [])                 # 文件停写之后才开的另一个
            self.assertEqual(len(self.sessions([a, b], None)), 2)                                # 拿不到进程表：照旧只看文件


if __name__ == "__main__":
    unittest.main()
