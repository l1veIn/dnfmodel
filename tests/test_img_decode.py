"""Synthetic IMG decoding cases. Never load an external runtime during tests."""
import ctypes
import io
from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import patch
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import dnf_paths
import dnf_resources as img


TABLE = bytes([0, 0, 0, 0, 91, 47, 211, 255])
INDICES = bytes([0, 1, 1, 0])


def v4(payload, table=TABLE, width=2, height=2):
    """One indexed sprite plus a linked frame."""
    header = struct.pack("<9i", 14, 6, width, height, len(payload), 0, 0, 500, 500)
    index = header + struct.pack("<ii", 17, 0)
    return img.IMG_MAGIC + struct.pack("<QIII", len(index), 4, 2, len(table) // 4) + table + index + payload


class ImageDecodeTests(unittest.TestCase):
    def test_previous_zlib_and_small_literal_block_do_not_load_runtime(self):
        with patch.object(img, "_oodle_decoder") as loader:
            for payload in (zlib.compress(INDICES), b"\xcc\x0c" + INDICES):
                archive = img.ImgArchive(v4(payload))
                self.assertEqual(archive.image(1).tobytes(), TABLE + TABLE[4:] + TABLE[:4])
            loader.assert_not_called()

    def test_kraken_indices_are_decoded_before_palette_lookup(self):
        def decode(data, size, target, expected, safe, *args):
            self.assertEqual((data, size, expected, safe), (b"\x8c\x0cxyz", 5, 4, 1))
            target.raw = INDICES
            return expected

        with patch.object(img, "_oodle_decoder", return_value=decode):
            archive = img.ImgArchive(v4(b"\x8c\x0cxyz"))
            self.assertEqual(archive.image(0).getpixel((0, 1)), (91, 47, 211, 255))

    def test_short_write_is_rejected(self):
        with patch.object(img, "_oodle_decoder") as loader:
            loader.return_value.return_value = 3
            with self.assertRaisesRegex(ValueError, "Oodle"):
                img.ImgArchive(v4(b"\x8c\x0cxyz")).image(0)

    def test_unknown_compressed_content_does_not_fall_back_to_native_code(self):
        with patch.object(img, "_oodle_decoder") as loader:
            with self.assertRaises(zlib.error):
                img.ImgArchive(v4(b"not compressed")).image(0)
            loader.assert_not_called()

    def test_zero_palette_only_for_empty_layers(self):
        self.assertIsNone(img.ImgArchive(v4(b"", b"", 1, 1)).image(1).getbbox())
        with self.assertRaisesRegex(ValueError, "palette"):
            img.ImgArchive(v4(b"", b""))

    def test_dll_fingerprint_mismatch_never_loads_code(self):
        img._oodle_decoder.cache_clear()
        self.addCleanup(img._oodle_decoder.cache_clear)
        folder = Path("Client/ImagePacks2")
        with (patch.object(sys, "platform", "win32"),
              patch.object(dnf_paths, "require_game", return_value=folder),
              patch.object(Path, "open", autospec=True, return_value=io.BytesIO(b"unknown runtime")) as opened,
              patch.object(ctypes, "WinDLL", create=True) as loader):
            with self.assertRaisesRegex(RuntimeError, "未经核实"):
                img._oodle_decoder()
            opened.assert_called_once_with(folder.parent / "oo2core_9_win64.dll", "rb")
            loader.assert_not_called()


if __name__ == "__main__":
    unittest.main()
