"""Update transaction tests with only disposable state and local, simulated jobs."""
import os
import sys
import json
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch, MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"core"))
import config
import desk
import update


class UpgradeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for stub in (patch.object(config, "HOME", self.root), patch.object(update,"CACHE",self.root/"update.json"),
                     patch.object(update,"load_config",return_value={})):
            stub.start()
            self.addCleanup(stub.stop)

    def job(self):
        desk.register(dict(id="sample/one",project="sample",agent="worker",frm="lead",job="one"),
                      self.root,"Test")

    def test_no_interrupt_or_late_dispatch(self):
        self.job()
        self.assertFalse(desk.reserve_upgrade())
        desk.setstate("sample/one","running")
        self.assertFalse(desk.reserve_upgrade())
        desk.finish("sample/one","ok","done")
        self.assertTrue(desk.reserve_upgrade())
        with self.assertRaisesRegex(ValueError,"更新"):
            self.job()

    def test_staged_and_legacy_jobs(self):
        with desk.db(True) as db:
            db.execute("INSERT INTO queue VALUES('sample','batch',0)")
        self.assertFalse(desk.reserve_upgrade())
        with desk.db(True) as db:
            db.execute("DELETE FROM queue WHERE id='sample'")
        config.save_json(self.root/"running"/"one.json", {"pid":os.getpid()})
        self.assertFalse(desk.reserve_upgrade())

    def test_expired_guard(self):
        config.save_json(self.root/"upgrade-lock.json",{"until":1})
        self.job()

    def test_previous_cache_does_not_hide_new_release(self):
        config.save_json(update.CACHE,dict(repo=update.DEFAULT_REPO,current="0.7.0",latest="0.7.0",checked=10**10))
        resp=MagicMock()
        major,minor,patch_no=map(int,update.VERSION.split("."))
        newer=f"v{major}.{minor}.{patch_no+1}"
        resp.__enter__.return_value.read.return_value=json.dumps({"tag_name":newer}).encode()
        with patch("urllib.request.urlopen",return_value=resp) as get:
            self.assertTrue(update.check()["available"])
            self.assertTrue(update.check()["available"])
            self.assertEqual(get.call_count,1)

    def test_offline_and_no_downgrade(self):
        with patch("urllib.request.urlopen",side_effect=OSError("offline")):
            self.assertFalse(update.check(True)["available"])
        config.save_json(update.CACHE,dict(repo=update.DEFAULT_REPO,current=update.VERSION,latest="0.7.0",checked=10**10))
        self.assertFalse(update.check()["available"])
