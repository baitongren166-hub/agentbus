"""看别的应用的数据：系统在等用户点授权时，不能拖住整个服务。"""
import json, os, sqlite3, sys, tempfile, threading, time, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "core"))
import presence


class SharedDataGate(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.dir = self.home / "Library/Group Containers/group.ai.perplexity.app/Database/Identities/identity-1"
        self.dir.mkdir(parents=True)
        self.db = sqlite3.connect(self.dir / "db.sqlite")
        self.addCleanup(self.db.close)
        self.db.execute("pragma journal_mode=wal")
        self.db.execute("create table entity_thread(payload, updatedAt, isOwnedByViewer, isArchived, lastQueryDatetime)")
        self.db.execute("insert into entity_thread values(?,datetime('now'),1,0,datetime('now'))",
                        (json.dumps({"status": "RUNNING", "liveUpdatedAt": time.time()}),))
        self.db.commit()
        presence._gates.clear()
        self.addCleanup(presence._gates.clear)

    def test_reads_live_database(self):
        self.assertTrue(presence._perplexity_active(self.home))

    def test_waiting_for_permission_does_not_block(self):
        go = threading.Event()
        real = os.open

        def slow(path, flags, *a, **k):
            if "db.sqlite" in str(path):
                go.wait(5)
            return real(path, flags, *a, **k)
        with mock.patch.object(presence.os, "open", slow):
            t = time.monotonic()
            self.assertFalse(presence._perplexity_active(self.home))
            self.assertFalse(presence._perplexity_active(self.home))
            self.assertLess(time.monotonic() - t, 1)
            go.set()
            next(iter(presence._gates.values())).wait(5)
            self.assertTrue(presence._perplexity_active(self.home))

    def test_denied_is_quiet(self):
        with mock.patch.object(presence.os, "open", side_effect=PermissionError):
            self.assertFalse(presence._perplexity_active(self.home))
            self.assertFalse(presence._perplexity_active(self.home))


if __name__ == "__main__":
    unittest.main()
