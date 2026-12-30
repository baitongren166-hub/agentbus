import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "core"))
import config


def _rec(rid, agent, start, end, tokens=None, before=10.0, after=9.0):
    return {"id": rid, "agent": agent, "billing": "deepseek", "start": start, "end": end, "seconds": round(end - start),
            "tokens": {"total": tokens} if tokens is not None else None,
            "before": {"ok": True, "total": before}, "after": {"ok": True, "total": after}, "cost": {"ok": True}}


class BillSplitTest(unittest.TestCase):
    def test_missing_tokens_splits_by_time(self):
        # zcode 跑 1580 秒没有 token 数，DeepSeek 18 秒的测试单夹在中间
        recs = [_rec("z", "zcode", 0, 1580, None, 83.19, 82.04), _rec("a", "api-1", 760, 778, 4421, 82.61, 82.11)]
        config._merge_overlaps(recs)
        z, a = recs
        self.assertEqual(a["cost"]["split"], "time")
        self.assertLess(a["cost"]["cny"], 0.05)
        self.assertAlmostEqual(z["cost"]["cny"] + a["cost"]["cny"], 1.15, places=2)

    def test_all_tokens_still_split_by_tokens(self):
        recs = [_rec("x", "zcode", 0, 100, 300, 10, 9), _rec("y", "api-1", 50, 150, 100, 10, 9)]
        config._merge_overlaps(recs)
        self.assertEqual(recs[0]["cost"]["split"], "tokens")
        self.assertAlmostEqual(recs[0]["cost"]["cny"], 0.75)

    def test_bill_counts_estimated(self):
        recs = [_rec("z", "zcode", 0, 1000, None), _rec("a", "api-1", 10, 20, 50)]
        with patch.object(config, "_settled", return_value=recs):
            per = {r["agent"]: r for r in config.bill()["per_agent"]}
        self.assertEqual(per["api-1"]["estimated"], 1)

    def test_quota_reset_does_not_cancel_other_usage(self):
        recs = [_rec("a", "codex", 0, 10), _rec("b", "codex", 20, 30)]
        recs[0]["cost"].update(five_hour=20.0, weekly=3.0)
        recs[1]["cost"].update(five_hour=-60.0, weekly=-80.0)
        with patch.object(config, "_settled", return_value=recs):
            got = config.bill()["per_agent"][0]
        self.assertEqual((got["five_hour"], got["weekly"]), (20.0, 3.0))


if __name__ == "__main__":
    unittest.main()
