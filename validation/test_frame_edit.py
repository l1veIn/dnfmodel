"""Exercise native pixel saves using temporary frame layers and output files."""
import base64
import io
import json
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "workbench"))
from frame_edit import FrameEditConflict, FrameEditor, LAYERS


class FrameEditTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.size = 8
        self.layers = self.root / "output" / "layers" / "000"
        self.layers.mkdir(parents=True)
        meta = self.root / "design" / "layered" / "workbench"
        meta.mkdir(parents=True)
        (meta / "frame_edit.json").write_text(json.dumps({"layers": "output/layers"}), "utf-8")
        self.changes = {
            "cap_b": {(1, 2): (255, 0, 0, 255), (4, 1): (100, 0, 0, 255)},
            "coat_a": {(2, 2): (255, 255, 255, 255), (2, 3): (180, 180, 180, 255)},
            "cap_a": {(1, 3): (200, 0, 200, 255), (1, 4): (240, 0, 240, 255)},
            "coat_c": {(2, 4): (0, 200, 100, 255)},
        }
        self.base = self.blank()
        for key, _ in LAYERS:
            layer = self.blank()
            for point, rgba in self.changes.get(key, {}).items():
                layer.putpixel(point, rgba)
            layer.save(self.layers / f"{key}.png")
            self.base.alpha_composite(layer)

    def blank(self):
        return Image.new("RGBA", (self.size, self.size))

    def editor(self, ident="layered"):
        return FrameEditor(self.root, ident, self.size, 2, lambda _: self.blank(), lambda _: self.base.copy())

    def payload(self, editor, offset, pixels):
        return {"slot": 0, "revision": editor.read(0)["revision"], "offset": offset, "pixels": pixels}

    def test_layer_order_and_pixel_moves_with_head(self):
        editor = self.editor()
        layers_before = {path.name: path.read_bytes() for path in self.layers.glob("*.png")}
        state = editor.read(0)
        self.assertTrue(state["movable_head"])
        self.assertEqual([row["id"] for row in state["layers"]], [key for key, _ in LAYERS])
        blob = state["layers"][1]["png"].split(",", 1)[1]
        with Image.open(io.BytesIO(base64.b64decode(blob))) as image:
            self.assertEqual(image.getpixel((1, 2)), (255, 0, 0, 255))
        self.assertEqual(editor.render(0).tobytes(), self.base.tobytes())
        editor.save(0, self.payload(editor, [1, 0], {"cap_a": [[1, 1, 32, 64, 128, 255]]}))
        # A new instance reads the same edit. Both cap planes move, with their z order intact.
        edited = self.editor().render(0)
        self.assertEqual(edited.getpixel((2, 1)), (32, 64, 128, 255))
        self.assertEqual(edited.getpixel((5, 1)), (100, 0, 0, 255))
        self.assertEqual(edited.getpixel((2, 2)), (255, 255, 255, 255))
        self.assertEqual(edited.getpixel((2, 3)), (200, 0, 200, 255))
        self.assertEqual(edited.getpixel((2, 4)), (0, 200, 100, 255))
        self.assertEqual(edited.getpixel((1, 1)), (0, 0, 0, 0))
        self.assertEqual(layers_before, {path.name: path.read_bytes() for path in self.layers.glob("*.png")})

    def test_flat_pixels_preserve_alpha_and_can_be_reset(self):
        editor = self.editor("plain")
        self.assertFalse(editor.read(0)["movable_head"])
        self.assertIsNone(editor.version([0, 1]))
        stamp = editor.stamp()
        state = editor.save(0, self.payload(editor, [0, 0], {"picture": [[1, 2, 7, 8, 9, 100]]}))
        self.assertEqual(editor.render(0).getpixel((1, 2)), (7, 8, 9, 100))
        self.assertIsNotNone(editor.version([0]))
        self.assertIsNone(editor.version([1]))
        self.assertNotEqual(stamp, editor.stamp())
        with self.assertRaises(FrameEditConflict):
            editor.save(0, {"slot": 0, "revision": "stale", "offset": [0, 0], "pixels": {}})
        with self.assertRaises(ValueError):
            editor.save(0, self.payload(editor, [-1, 0], {}))
        editor.save(0, {"slot": 0, "revision": state["revision"], "offset": [0, 0], "pixels": {}})
        self.assertIsNone(editor.version([0]))
        self.assertEqual(editor.render(0).tobytes(), self.base.tobytes())

    def test_negative_offset_clipping_and_invalid_payload_leave_no_edit(self):
        editor = self.editor()
        with self.assertRaises(ValueError):
            editor.save(0, self.payload(editor, [-2, 0], {}))
        with self.assertRaises(ValueError):
            editor.save(0, self.payload(editor, [1, 0], {"cap_a": [[7, 4, 0, 0, 0, 255]]}))
        with self.assertRaises(ValueError):
            editor.save(0, self.payload(editor, [0, 0], {"cap_a": [[-1, 0, 0, 0, 0, 255]]}))
        self.assertIsNone(editor.version([0]))
        editor.save(0, self.payload(editor, [-1, 0], {}))
        self.assertEqual(editor.render(0).getpixel((0, 3)), (200, 0, 200, 255))

    def test_parallel_writers_preserve_the_first_save(self):
        editor = self.editor()
        payload = self.payload(editor, [0, 0], {"coat_a": [[0, 0, 8, 15, 22, 255]]})

        def save():
            try:
                editor.save(0, payload)
                return True
            except FrameEditConflict:
                return False

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(lambda _: save(), range(2))), [False, True])
        self.assertEqual(editor.render(0).getpixel((0, 0)), (8, 15, 22, 255))


if __name__ == "__main__":
    unittest.main()
