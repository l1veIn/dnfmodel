"""Synthetic rigs by default. Set DNF_TEST_CLIENT=1 for the additional read-only pixel audit."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import character_catalog as catalog
from dnf_resources import ImgArchive, read_npk, write_npk, write_v2


def image(frames, *, empty=False):
    size = (1, 1) if empty else (2, 3)
    pixels = Image.new("RGBA", size, (100, 100, 100, 255))
    return write_v2([pixels] * frames, [dict(x=3, y=2, canvas_width=10, canvas_height=10)]
                    + [dict(link=0)] * (frames - 1))


class CharacterCatalogTests(unittest.TestCase):
    def setUp(self):
        self.game = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="职业 目录 ")))

    def write_pack(self, role, group, entries):
        cls, eq = role
        folder = f"sprite/character/{cls}/{eq}/{group}/"
        path = self.game / f"sprite_character_{cls}_{eq}_{group.replace('/', '_')}.NPK"
        path.write_bytes(write_npk([(folder + name + ".img", body) for name, body in entries]))
        return path

    def test_uses_untagged_full_length_layers_in_display_order(self):
        role = "swordman", "atequipment"
        self.write_pack(role, "avatar/skin", [("sg_body0001", image(4)), ("sg_body0000", image(4)), ("sg_body1234", image(2))])
        self.write_pack(role, "weapon/katana", [
            ("(tn)sg_katana0000a", image(4)), ("(18)sg_katana0000b", image(4)),
            ("sg_katana0000a", image(4)), ("sg_katana0000b", image(4)),
            ("sg_katana0000x", image(4)), ("sg_katana0000x1", image(4)),
            ("sg_katana0000c", image(3)), ("sg_katana0000d", image(4, empty=True)),
            ("sg_katana0100a", image(4)), ("sg_club0000b", image(4)),
        ])
        with patch.object(catalog, "require_game", return_value=self.game):
            result = catalog.resolve_character("鬼剑士（女）")
        self.assertEqual(result["body"], "skin/sg_body0000")
        self.assertEqual(result["frames"], 4)
        self.assertEqual(result["id"], "swordman_at")
        self.assertEqual(result["weapon_layers"], ["sg_katana0000b", "sg_katana0000a"])
        for alias in ["女鬼剑", "剑帝", "FSlayer", "swordman_at", "swordman/atequipment"]:
            self.assertEqual(result, catalog.resolve_character(alias, self.game))
        with self.assertRaisesRegex(ValueError, "职业"):
            catalog.resolve_character("鬼剑士", self.game)

    def test_legacy_unprefixed_weapon_and_explicit_choice(self):
        role = "gunner", "equipment"
        self.write_pack(role, "avatar/skin", [("gn_body0000", image(2))])
        self.write_pack(role, "weapon/rev", [("rev0000b", image(2)), ("rev0000c", image(2))])
        self.write_pack(role, "weapon/hcan", [("hcan0200b", image(2)), ("hcan0000c", image(1))])
        self.write_pack(role, "weapon/auto", [("(tn)auto0000b", image(2))])
        self.write_pack(role, "weapon/musket", [("musket0000b", image(1))])
        result = catalog.resolve_character("男枪", self.game)
        self.assertEqual(result["weapon"], "rev")
        self.assertEqual(set(result["weapons"]), {"rev", "hcan"})
        self.assertEqual(result["prefix"], "gn")
        self.assertEqual(result["weapon_layers"], ["rev0000b", "rev0000c"])
        self.assertEqual(result["equipment_layers"]["hcan"], ["hcan0200b"])
        self.assertEqual(catalog.resolve_character("男枪手", self.game, "手炮")["weapon_layers"], ["hcan0200b"])
        with self.assertRaisesRegex(ValueError, "auto"):
            catalog.resolve_character("男枪", self.game, "auto")

    def test_numbered_layers_and_mismatched_pack_stems(self):
        role = "demoniclancer", "equipment"
        self.write_pack(role, "avatar/skin", [("dl_body0000", image(4))])
        self.write_pack(role, "weapon/pike", [
            ("dl_javelin0000b", image(4)), ("dl_pike0000b1", image(4)),
            ("dl_pike0000b2", image(4)), ("dl_pike0000e", image(4)),
        ])
        result = catalog.resolve_character("魔枪士", self.game)
        self.assertEqual(result["weapon"], "pike")
        self.assertEqual(result["weapon_layers"], ["dl_pike0000b1", "dl_pike0000b2", "dl_pike0000e"])

    def test_multiple_rigs_distinct_and_broken_ones_reported(self):
        for eq, prefix, count in [("equipment", "ft", 4), ("atequipment", "fm", 3)]:
            self.write_pack(("fighter", eq), "avatar/skin", [(prefix + "_body0000", image(count))])
            self.write_pack(("fighter", eq), "weapon/boxglove", [("bglove0000a", image(count))])
        self.write_pack(("mage", "equipment"), "avatar/skin", [
            ("mg_body0000", image(2)), ("mg_body0001", image(4)), ("mg_body0002", image(4)),
        ])
        self.write_pack(("mage", "atequipment"), "avatar/skin", [("mm_body0000", image(4))])
        errors = []
        result = catalog.list_characters(self.game, errors=errors)
        self.assertEqual({(row["name"], row["frames"]) for row in result}, {("男格斗家", 3), ("女格斗家", 4)})
        self.assertEqual(len(errors), 2)
        self.assertTrue(any("主骨架" in message for message in errors))
        self.assertTrue(any("装备" in message for message in errors))


@unittest.skipUnless(os.environ.get("DNF_TEST_CLIENT") == "1", "optional installed-client audit")
class InstalledClientTests(unittest.TestCase):
    def test_every_available_layer_decodes_for_the_whole_rig(self):
        game = catalog.require_game()
        skipped = []
        roles = catalog.list_characters(game, errors=skipped)
        self.assertFalse(skipped)
        self.assertTrue(roles)
        frame_total = layer_total = 0
        for role in roles:
            base = f"sprite_character_{role['cls']}_{role['eq']}"
            root = f"sprite/character/{role['cls']}/{role['eq']}/"
            groups = {"avatar/skin": [role["body"].split("/")[1]]}
            groups.update({f"weapon/{kind}": names for kind, names in role["equipment_layers"].items()})
            for group, names in groups.items():
                file = game / f"{base}_{group.replace('/', '_')}.NPK"
                index = {r["path"]: r for r in read_npk(file)}
                with file.open("rb") as stream:
                    for name in names:
                        with self.subTest(role=role["id"], group=group, layer=name):
                            self.assertTrue(name.isidentifier())
                            row = index[f"{root}{group}/{name}.img"]
                            stream.seek(row["offset"])
                            img = ImgArchive(stream.read(row["length"]))
                            self.assertGreaterEqual(img.count, role["frames"])
                            visible = 0
                            for i in range(role["frames"]):
                                if img.image(i).getbbox():
                                    visible += 1
                                frame_total += 1
                            self.assertGreater(visible, 0)
                            layer_total += 1
        options = sum(len(role["weapons"]) for role in roles)
        print(f"{len(roles)} rigs, {options} equipment options, {layer_total} layers, {frame_total} frame reads")


if __name__ == "__main__":
    unittest.main()
