"""Where the review board finds the official original of an IMG (render.official_status / official_npk).

Regression: a new player workspace has no resource library (kb/kb.sqlite), and the review board then said "没找到官方原图"
for every 转职附加外观 item although the client has all of them (赤燕: 29 of 29). The lookup now reads the client's own NPKs.
The stub tests write small real NPKs into a temporary "client" folder; the last class reads the installed client and is
skipped without one.
"""
from __future__ import annotations

import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path[:0] = [str(SCRIPTS / "workbench"), str(SCRIPTS)]
import render  # noqa: E402
import server  # noqa: E402
import worker  # noqa: E402
from dnf_resources import write_npk, write_v2  # noqa: E402

try:
    from dnf_paths import resolve_game
    CLIENT = resolve_game()
except Exception:  # noqa: BLE001 - any failure means "no usable client here"
    CLIENT = None

GT = "sprite/character/fighter/equipment/growtype/"


def img(color=(200, 150, 40, 255), frames=2):
    """A small V2 IMG; a transparent colour gives the count-matched hidden overlay a patch ships."""
    pictures = [Image.new("RGBA", (6, 9), color) for _ in range(frames)]
    return write_v2(pictures, [dict(x=200 + k, y=300, canvas_width=0, canvas_height=0) for k in range(frames)])


class StubClient(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="客户端 桩 ")))
        self.game = self.base / "ImagePacks2"
        self.game.mkdir()
        self.write("sprite_character_fighter_equipment_growtype.NPK", [(GT + "belt.img", img()), (GT + "striker.img", img())])
        self.write("sprite_character_fighter_equipment_growtype_kaiser.NPK", [(GT + "kaiser/2ndabatar_striker_under.img", img())])
        # A package not named after its folder: found by the family scan.
        self.write("sprite_character_fighter_equipment_avatar_coat(tn).NPK",
                   [("sprite/character/fighter/equipment/avatar/coat/ft_coat0000a.img", img())])
        # A player's patch in the game folder holds the same kind of path but is not official.
        self.write("A_other_patch.NPK", [(GT + "modonly.img", img())])
        self.enterContext(patch.object(render, "GAME", self.game))
        self.enterContext(patch.object(render, "KB", self.base / "kb" / "kb.sqlite"))  # no resource library, as in a new workspace
        render.reset()
        self.addCleanup(render.reset)

    def write(self, name, entries):
        (self.game / name).write_bytes(write_npk(entries))

    def test_found_without_resource_library(self):
        status = render.official_status(GT + "belt.img")
        self.assertEqual(status["state"], "found")
        self.assertEqual(Path(status["npk"]).name, "sprite_character_fighter_equipment_growtype.NPK")
        self.assertEqual(Path(render.official_npk(GT + "kaiser/2ndabatar_striker_under.img")).name,
                         "sprite_character_fighter_equipment_growtype_kaiser.NPK")

    def test_family_scan_finds_package_not_named_after_folder(self):
        found = render.official_npk("sprite/character/fighter/equipment/avatar/coat/ft_coat0000a.img")
        self.assertEqual(Path(found).name, "sprite_character_fighter_equipment_avatar_coat(tn).NPK")

    def test_absent_is_reported_as_absent(self):
        self.assertEqual(render.official_status(GT + "no_such_item.img"), dict(state="absent", npk=None, errors={}))

    def test_patch_packages_are_not_official(self):
        self.assertEqual(render.official_status(GT + "modonly.img")["state"], "absent")

    def test_unreadable_package_is_not_called_absent(self):
        (self.game / "sprite_character_fighter_equipment_growtype_broken.NPK").write_bytes(b"not an npk at all")
        status = render.official_status(GT + "broken/item.img")
        self.assertEqual(status["state"], "unreadable")
        self.assertIn("sprite_character_fighter_equipment_growtype_broken.NPK", status["errors"])

    def test_no_client(self):
        with patch.object(render, "GAME", None):
            render.reset()
            self.assertEqual(render.official_status(GT + "belt.img")["state"], "no_client")

    def test_stale_library_falls_back_to_client(self):
        kb = self.base / "kb" / "kb.sqlite"
        kb.parent.mkdir()
        db = sqlite3.connect(kb)
        db.executescript("create table npk(id integer primary key, name text); create table img(path text, npk integer);"
                         "insert into npk values (1, 'sprite_character_fighter_equipment_growtype_old.NPK');")
        db.execute("insert into img values (?, 1)", (GT + "belt.img",))
        db.commit()
        db.close()
        render.reset()
        self.assertEqual(Path(render.official_npk(GT + "belt.img")).name, "sprite_character_fighter_equipment_growtype.NPK")

    def test_review_units_carry_the_official_package(self):
        """The 赤燕 symptom: growtype units listed, but every one without npk and with an 8x8 empty box."""
        built = self.base / "A_test_v01.NPK"
        hidden = img(color=(0, 0, 0, 0))
        built.write_bytes(write_npk([(GT + "belt.img", hidden), (GT + "no_such_item.img", hidden)]))
        asset = worker.ImgAsset("growtype", built, [GT + "belt.img", GT + "no_such_item.img"], {})
        units = {u["id"]: u for u in asset.units()}
        belt = units[GT + "belt.img"]
        self.assertEqual(belt["npk"], "sprite_character_fighter_equipment_growtype.NPK")
        self.assertTrue(belt["official"])
        self.assertNotEqual(tuple(belt["box"]), (0, 0, 8, 8), "the box must hold the original's pixels")
        self.assertIsNotNone(render.frame(render.official_npk(GT + "belt.img"), GT + "belt.img", 0, belt["box"]).getbbox())
        # The page's explanation of a miss.
        asset_row = dict(kind="img")
        self.assertIsNone(server.official_note(asset_row, belt))
        self.assertEqual(server.official_note(asset_row, units[GT + "no_such_item.img"])["state"], "absent")


@unittest.skipUnless(CLIENT, "no DNF client on this machine")
class InstalledClient(unittest.TestCase):
    """Every growtype IMG of the female fighter's growtype packages resolves without a resource library, and belt decodes."""

    def setUp(self):
        self.enterContext(patch.object(render, "GAME", Path(CLIENT)))
        self.enterContext(patch.object(render, "KB", Path(tempfile.gettempdir()) / "dnfmodel-no-kb" / "kb.sqlite"))
        render.reset()
        self.addCleanup(render.reset)

    def test_fighter_growtype_items_resolve(self):
        from dnf_resources import read_npk
        packages = sorted(Path(CLIENT).glob("sprite_character_fighter_equipment_growtype*.NPK"))
        if not packages:
            self.skipTest("this client has no female fighter growtype packages")
        paths = [(e["path"], p.name) for p in packages for e in read_npk(p) if e["path"].startswith(GT)]
        self.assertTrue(paths)
        for path, npk in paths:
            with self.subTest(path=path):
                self.assertEqual(Path(render.official_npk(path)).name, npk)
        belt = GT + "belt.img"
        if any(path == belt for path, _ in paths):
            box, count, _ = render.unit_box([render.official_npk(belt)], belt)
            self.assertGreater(count, 0)
            self.assertIsNotNone(render.frame(render.official_npk(belt), belt, 0, box).getbbox(), "belt frame 0 has pixels")


if __name__ == "__main__":
    unittest.main()
