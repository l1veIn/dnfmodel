"""Regression tests for the review board. No NPK files or running server required."""
import hashlib
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "workbench"))
from character_preview import CharacterPreview


def blank(_=None):
    return Image.new("RGBA", (16, 16))


def layer(size, x, y, alpha=255):
    sprite = Image.new("RGBA", size, (180, 120, 50, alpha))
    info = dict(x=x, y=y, width=size[0], height=size[1])
    return SimpleNamespace(resolve=lambda _: info, image=lambda _: sprite)


class CharacterPreviewTests(unittest.TestCase):
    def setUp(self):
        self.layers = dict(rear=layer((6, 1), 2, 3), middle=layer((1, 2), 12, 8, 127),
                           front=layer((7, 1), 4, 13), placeholder=layer((1, 1), 15, 15, 0))
        # The shared placement function skips single rows and columns.
        self.source = SimpleNamespace(weapon_archive=lambda kind, name: self.layers[name],
                                      layer_world=lambda *_: blank(), place=Mock(side_effect=lambda *_: blank()))

    def preview(self, **options):
        spec = dict(schema=1, default_weapon="demo", note="test", native_weapon_b_after_layer="body",
                    native_weapon_x_after_layer="coat", weapons=[dict(kind="demo", label="test",
                    layers=["rear", "front"], middle_layer="middle")], **options)
        self.raw = json.dumps(spec).encode()
        return CharacterPreview(SimpleNamespace(read_bytes=lambda: self.raw),
                                SimpleNamespace(canvas=16, order=["body", "coat"]), self.source)

    def test_single_scanlines_on_both_sides_and_in_crop(self):
        expected = blank()
        for name in ("rear", "middle", "front"):
            archive = self.layers[name]
            p = archive.resolve(0)
            expected.paste(archive.image(0), (p["x"], p["y"]))
        for opt in ({}, {"keep_thin_weapon_layers": True}):
            preview = self.preview(**opt)
            for side in ("native", "new"):
                result = preview.compose(blank(), 0, side, "demo")
                self.assertEqual(result.tobytes(), expected.tobytes())
            self.assertEqual(preview.box([0], blank, blank, padding=0), [2, 3, 13, 14])
            self.assertIsNone(preview.weapon_layer("demo", "placeholder", 0).getbbox())
        self.source.place.assert_not_called()

    def test_explicit_legacy_mode_and_invalid_string(self):
        old = self.preview(keep_thin_weapon_layers=False)
        self.assertIsNone(old.compose(blank(), 0, "new", "demo").getbbox())
        self.assertEqual(self.source.place.call_count, 3)
        with self.assertRaisesRegex(ValueError, "boolean"):
            self.preview(keep_thin_weapon_layers="false")

    def test_ordinary_layers_still_use_shared_placement(self):
        self.layers["regular"] = layer((2, 3), 0, 0)
        self.preview().weapon_layer("demo", "regular", 0)
        self.source.place.assert_called_once_with(self.layers["regular"], 0)

    def test_cache_key_invalidates_previously_filtered_atlases(self):
        current = self.preview().signature
        self.assertNotEqual(current, hashlib.sha256(self.raw).hexdigest()[:16])
        self.assertEqual(current, self.preview().signature)
        self.assertNotEqual(current, self.preview(keep_thin_weapon_layers=False).signature)


if __name__ == "__main__":
    unittest.main()
