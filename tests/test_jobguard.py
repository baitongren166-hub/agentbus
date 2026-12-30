"""只运行无害的本地休眠进程。"""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "core"))
import jobguard
import jobs


@unittest.skipUnless(jobguard.MAC, "macOS 进程身份")
class GuardTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / "job.json"
        self.tag = "test-" + uuid.uuid4().hex
        self.rec = dict(id=self.tag, run=self.tag, kind="zcode", start=time.time())

    def spawn(self, *args, tagged=True):
        env = dict(os.environ)
        if tagged:
            env.update(AGENTBUS_RUN=self.tag)
        p = subprocess.Popen([sys.executable, "-c", *args], env=env, start_new_session=True)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        return p

    def stop(self):
        self.file.write_text(json.dumps(self.rec))
        report = {}
        ok = jobs.stop(dict(self.rec, _file=str(self.file)), report=report)
        self.assertEqual(report["verified"], ok)
        return report

    def test_orphan_without_tag_and_late_child(self):
        out = self.file.with_suffix(".pid")
        late = self.file.with_suffix(".late")
        child = """import signal,time
signal.signal(signal.SIGTERM,signal.SIG_IGN)
time.sleep(20)"""
        worker = self.spawn("""import os,sys,signal,subprocess,time
from pathlib import Path
def launch(f, env):
    p=subprocess.Popen([sys.executable,'-c',sys.argv[1]], env=env, start_new_session=True)
    Path(f).write_text(str(p.pid))
def onstop(*_):
    launch(sys.argv[3],None)
    sys.exit(0)
signal.signal(signal.SIGTERM,onstop)
p=os.fork()
if not p:
    launch(sys.argv[2],{})
    time.sleep(1.2)
    os._exit(0)
os.waitpid(p,0)
time.sleep(20)""", child, str(out), str(late))
        self.rec.update(worker=worker.pid, worker_birth=jobguard.birth(worker.pid))
        guard = jobguard.Guard(dict(self.rec, _file=str(self.file)))
        guard.wait(worker, 1.9)
        orphan = int(out.read_text())
        self.assertIn(orphan, guard.owned)
        self.assertNotIn(orphan, jobguard.tagged(self.tag))
        self.assertNotEqual(jobguard._info(orphan).ppid, worker.pid)
        report = self.stop()
        self.assertTrue(report["verified"], report)
        self.assertIsNone(jobguard.birth(orphan))
        self.assertIsNone(jobguard.birth(int(late.read_text())))

    def test_protect_other_job_shared_tree_and_literal_tag(self):
        marker = self.file.with_suffix(".ready")
        service = self.spawn("""import time,sys,subprocess
from pathlib import Path
p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(18)'])
Path(sys.argv[1]).write_text(str(p.pid))
try: time.sleep(18)
finally: p.terminate();p.wait()""", str(marker), "serve", "--service")
        sleep = "import time;time.sleep(18)"
        other = self.spawn(sleep, "AGENTBUS_RUN="+self.tag, tagged=False)
        actual = self.spawn(sleep)
        for _ in range(40):
            if marker.exists(): break
            time.sleep(.05)
        pid = int(marker.read_text())
        stamp = jobguard.birth(pid)
        try:
            self.assertTrue(self.stop()["verified"])
            actual.wait(1)
            self.assertIsNone(other.poll())
            self.assertIsNone(service.poll())
            self.assertTrue(stamp and jobguard.birth(pid) == stamp)
        finally:
            if stamp and jobguard.birth(pid) == stamp:
                os.kill(pid,signal.SIGTERM)

    def test_reused_pid_not_signalled(self):
        p = self.spawn("import time;time.sleep(15)", tagged=False)
        self.rec.update(worker=p.pid, worker_birth=jobguard.birth(p.pid)-1)
        with patch("jobguard.os.kill") as send:
            self.stop()
            send.assert_not_called()
        self.assertIsNone(p.poll())

    def test_refused_exit_reported(self):
        p = self.spawn("import time;time.sleep(15)")
        self.rec.update(worker=p.pid,worker_birth=jobguard.birth(p.pid))
        with patch("jobguard.os.kill", side_effect=PermissionError()):
            result = self.stop()
        self.assertFalse(result["verified"])
        self.assertEqual(result["remaining"], [p.pid])

    def test_remote_stop_unconfirmed(self):
        self.rec.update(kind="opencode",session="test")
        with patch.object(jobs,"abort_session",return_value="会话中止未确认") as abort:
            self.assertFalse(self.stop()["verified"])
            abort.assert_called_once_with("opencode","test")
