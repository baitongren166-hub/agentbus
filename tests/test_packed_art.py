"""打包版和源码版的图片寻址、透明度与缩略图兼容性。"""
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "core"))
import service
from pack_art import encode, pack
from PIL import Image


class PackedArtTest(unittest.TestCase):
    def test_stage_only(self):
        with self.assertRaises(ValueError):
            pack(ROOT / "ui")

    def test_png_roles_and_sm_are_kept(self):
        for key in ("art/v2/acts-gemini.png", "art/v2/sm/acts-opencode.png", "art/lihui/sm/gpt.png",
                    "avatars/v2-gpt.png", "app-icon.png", "brands/local.png"):
            self.assertIsNone(encode((key, Path("/nonexistent") / key)))

    def test_roundtrip_and_legacy_url(self):
        key = "art/v2/acts-opencode.png"
        original = (ROOT / "ui/assets" / key).read_bytes()
        with tempfile.TemporaryDirectory() as d:
            ui = Path(d)
            path = ui / "assets" / key
            path.parent.mkdir(parents=True)
            path.write_bytes(original)
            self.assertEqual(encode((key, path)), key)
            webp = path.with_suffix(".webp")
            with Image.open(io.BytesIO(original)) as a, Image.open(webp) as b:
                self.assertEqual(a.size, b.size)
                self.assertEqual(a.getchannel("A").tobytes(), b.getchannel("A").tobytes())
            h = service.Handler.__new__(service.Handler)
            h.directory = str(ui)
            with patch.object(service, "_PACKED_ART", {path: webp}), patch.object(service, "ART2", path.parent):
                url = service._art(path.name)
                self.assertTrue(url.startswith("assets/" + key + "?v="))
                self.assertEqual(h.translate_path("/" + url), str(webp))
                self.assertEqual(h.guess_type(str(webp)), "image/webp")
                self.assertTrue(h.translate_path("/assets/art/v2/sm/acts-opencode.png").endswith("/sm/acts-opencode.png"))
                self.assertTrue(h.translate_path("/chat/acts-opencode.png").endswith("/chat/acts-opencode.png"))
        self.assertEqual((ROOT / "ui/assets" / key).read_bytes(), original)
