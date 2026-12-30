import json, sys, tempfile, tracemalloc, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "core"))
import activity

class IdleMemory(unittest.TestCase):
    def test_incremental_scan(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "sample.jsonl"
            with f.open("wb") as out:
                out.write(b'{"payload":{"id":"123456789012","cwd":"test"}}\n')
                for _ in range(1024):
                    out.write(b'{"text":"' + b'x'*16384 + b'"}\n')
                off = out.tell()
                out.write(b'{"payload":{"type":"function_call","name":"agentbus_')
            with patch.object(activity, "_bw", {"_v":3}), patch.object(activity,"BUSWIN_CACHE",d+"/cache"), patch.object(activity.glob,"glob",side_effect=lambda p:[str(f)] if ".codex" in p else []):
                tracemalloc.start()
                try:
                    self.assertEqual(activity.bus_windows(), [])
                    peak = tracemalloc.get_traced_memory()[1]
                finally:
                    tracemalloc.stop()
                print("scan peak MiB", round(peak/1048576,2))
                self.assertEqual(activity._bw[str(f)]["off"], off)
                with f.open("ab") as out:
                    out.write(b'news"}}\n')
                self.assertEqual(activity.bus_windows()[0][:3], ("codex","123456789012","test"))
                self.assertLess(peak, 2*1024*1024)

if __name__ == "__main__":
    unittest.main()
