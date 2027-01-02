"""Synthetic fixtures only. No client, game sprites or video toolkit needed."""
import struct
import sys
import unittest
import zlib
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from dnf_resources import IMG_MAGIC, write_v2
from dnfmodel.common import UserError
from dnfmodel.fx_color import parse_mapping, read_img, recolor


def atlas(codec, first, second, packed=True):
    # Single 4 x 4 block using each of the four indices once per row.
    block = struct.pack("<HHI", first, second, 0xe4e4e4e4)
    if codec != b"DXT1":
        block = bytes(range(8)) + block
    dds = b"DDS " + struct.pack("<7I", 124, 0x81007, 4, 4, len(block), 0, 0)
    dds += bytes(44) + struct.pack("<II4s", 32, 4, codec) + bytes(40) + block
    data = zlib.compress(dds) if packed else dds
    table = struct.pack("<7i", 0, 18, 0, len(data), len(dds), 4, 4)
    frame = struct.pack("<16i", 18, 7, 4, 4, 0, -3, 6, 7, 8, 0, 0, 0, 0, 4, 4, 0)
    link = struct.pack("<2i", 17, 0)
    body = table + frame + link + data
    return IMG_MAGIC + struct.pack("<QIIiii", 72, 5, 2, 1, len(body) + 44, 0) + body


def inline(kind, raw, palette=b"", version=5):
    packed = zlib.compress(raw)
    body = struct.pack("<9i", kind, 6, 2, 1, len(packed), 3, 4, 7, 8) + packed
    if version != 2:
        body = struct.pack("<i", len(palette) // 4) + palette + body
    if version == 5:
        body = struct.pack("<2i", 0, len(body) + 40) + body
    if version == 6:
        body = struct.pack("<i", 1) + body
    return IMG_MAGIC + struct.pack("<QII", 36, version, 1) + body


class FxColor(unittest.TestCase):
    def test_mapping(self):
        self.assertEqual(parse_mapping(" 蓝 > 金，350-10>120*0.6 "), [(230, 20, 42, 1), (0, 10, 120, .6)])
        for rule in ("", "红", "蓝>橙>", "全部>400", "红>nan", "0-0>紫", "5>蓝*inf", "红>金*-2"):
            with self.subTest(rule=rule), self.assertRaises(UserError):
                parse_mapping(rule)

    def test_dxt_and_link_geometry(self):
        for codec in (b"DXT1", b"DXT3", b"DXT5"):
            for colors in ((0x07e0, 0xf800), (0xf800, 0x07e0)):
                with self.subTest(codec=codec, colors=colors):
                    data = atlas(codec, *colors, packed=codec != b"DXT3")
                    before = read_img(data)
                    self.assertEqual(data, recolor(data, "蓝>金"))
                    after = read_img(recolor(data, "绿>红"))
                    self.assertEqual(before.frames, after.frames)
                    original, updated = before.image(0), after.image(1)
                    self.assertNotEqual(original.tobytes(), updated.tobytes())
                    self.assertEqual(original.getchannel("A").tobytes(), updated.getchannel("A").tobytes())
                    if codec == b"DXT1":
                        # Mapping the green endpoint to luma-matched red reverses the sort order.
                        self.assertEqual(updated.getpixel((3, 0))[3], 0 if colors[0] < colors[1] else 255)
                    else:
                        self.assertEqual(before.dds(before.textures[0])[:136], after.dds(after.textures[0])[:136])

    def test_same_opaque_endpoints_do_not_create_transparency(self):
        data = atlas(b"DXT1", 0xf801, 0xf800)
        after = read_img(recolor(data, "全部>红"))
        self.assertEqual(after.image(0).getchannel("A").getextrema(), (255, 255))
        self.assertEqual(after.dds(after.textures[0])[-4:], bytes(4))

    def test_indexed_and_inline_colors(self):
        colors = bytes((255, 0, 0, 95, 255, 0, 0, 0))
        for version in (4, 5, 6):
            with self.subTest(version=version):
                data = inline(14, bytes((0, 1)), colors, version)
                after = read_img(recolor(data, "红>蓝"))
                self.assertEqual(version, after.version)
                self.assertEqual(after.image(0).getchannel("A").tobytes(), bytes((95, 0)))
                self.assertGreater(after.image(0).getpixel((0, 0))[2], 225)
                self.assertEqual(after.image(0).getpixel((1, 0)), (255, 0, 0, 0))
        for kind, raw in ((14, struct.pack("<2H", 0xfc00, 0x7c00)), (15, struct.pack("<2H", 0x8f00, 0x0f00)),
                          (16, bytes((0, 0, 255, 99, 0, 0, 255, 0)))):
            with self.subTest(kind=kind):
                data = inline(kind, raw)
                self.assertEqual(data, recolor(data, "紫>金"))
                x, y = read_img(data).image(0), read_img(recolor(data, "红>蓝")).image(0)
                self.assertNotEqual(x.tobytes(), y.tobytes())
                self.assertEqual(x.getchannel("A").tobytes(), y.getchannel("A").tobytes())

    def test_v2_grey_and_no_match_are_byte_identical(self):
        img = Image.new("RGBA", (3, 1))
        img.putdata([(98, 100, 99, 255), (255, 0, 0, 90), (255, 0, 0, 0)])
        data = write_v2([img], [dict(x=7, y=0, canvas_width=10, canvas_height=10)])
        self.assertEqual(recolor(data, "蓝>金"), data)
        after = read_img(recolor(data, "全部>紫"))
        self.assertEqual(after.version, 2)
        self.assertEqual(after.image(0).getpixel((0, 0)), img.getpixel((0, 0)))
        self.assertEqual(after.image(0).getpixel((2, 0)), img.getpixel((2, 0)))
        self.assertNotEqual(after.image(0).getpixel((1, 0)), img.getpixel((1, 0)))

    def test_malformed_input_is_not_converted(self):
        good = atlas(b"DXT1", 0, 1)
        for data in (b"", good[:-1], atlas(b"BC7 ", 0, 1), inline(16, b"short"), good[:-4] + bytes(4),
                     inline(14, b"\x00\xff", bytes(4)), inline(13, bytes(4))):
            with self.assertRaises(UserError):
                recolor(data, "紫>金")


if __name__ == "__main__":
    unittest.main()
