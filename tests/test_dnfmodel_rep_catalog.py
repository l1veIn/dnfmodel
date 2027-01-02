"""No client, network or optional image libraries needed."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from dnfmodel import control, rep_catalog as catalog  # noqa: E402
from dnfmodel.common import UserError  # noqa: E402


class RepCatalogue(unittest.TestCase):
    def setUp(self):
        base = tempfile.TemporaryDirectory()
        self.addCleanup(base.cleanup)
        self.root = Path(base.name) / "测试客户端" / "Replay" / "SkillReplay"

    def add(self, name, contents=b"fake"):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(contents)

    def test_all_roles_have_distinct_directories_including_shared_bodies(self):
        self.assertEqual(set(catalog.FOLDERS), set(control.catalog()) | set(control.SHARED))
        self.assertEqual(len(set(catalog.FOLDERS.values())), 18)
        for folder in catalog.FOLDERS.values():
            self.add(f"{folder}/BackStep.rep")
        for role, folder in (("女法师", "Mage"), ("缔造者", "CreatorMage"),
                             ("男鬼剑", "Swordman"), ("黑暗武士", "DSSwordman")):
            self.assertEqual(catalog.resolve(self.root, role, "BackStep")["path"], folder + "/BackStep.rep")

    def test_localized_preference_is_per_role_and_version(self):
        for path in ("Mage/BlackHole_VP2_CN.rep", "Mage/BlackHole.rep", "Mage/BlackHole_VP2.rep",
                     "Mage/BlackHole_VP1.rep", "ATMage/BlackHole_VP2.rep"):
            self.add(path)
        rows = catalog.entries(self.root, "女法师")
        self.assertEqual([(r["variant"], r["cn"]) for r in rows], [("base", False), ("vp1", False), ("vp2", True)])
        self.assertEqual(catalog.resolve(self.root, "女法师", "湮灭黑洞", "VP2")["path"], "Mage/BlackHole_VP2_CN.rep")
        self.assertEqual(catalog.resolve(self.root, "男法师", "blackhole", "vp2")["path"], "ATMage/BlackHole_VP2.rep")
        self.assertEqual(catalog.resolve(self.root, "女法师", "BlackHole.rep")["variant"], "base")
        with self.assertRaises(UserError):
            catalog.resolve(self.root, "男法师", "湮灭黑洞", "vp2")

    def test_keep_nonvariant_suffixes_and_flag_placeholders(self):
        self.add("atgunner/FastShoot.rep", b" ")
        self.add("atgunner/A_7_VP1_CN.REP")
        self.add("atgunner/PT-15.rep")
        self.add("atgunner/PT-15.rep.bak")
        self.add("atgunner/folder/PT-15_CN.rep")
        rows = catalog.entries(self.root, "女枪手")
        self.assertEqual([r["stem"] for r in rows], ["A_7", "FastShoot", "PT-15"])
        self.assertEqual(rows[0]["path"], "atgunner/A_7_VP1_CN.REP")
        self.assertTrue(rows[1]["placeholder"])
        self.assertNotIn("title", rows[2])
        self.assertFalse(rows[2]["cn"])

    def test_no_fuzzy_paths_or_other_variants(self):
        self.add("Swordman/DrawSword.rep")
        self.add("DSSwordman/DrawSwordEx_VP1.rep")
        for key, variant in [("DrawSwordEx", "base"), ("DrawSword", "base"), ("DrawSword", "vp1"),
                             ("DrawSwordEx", "other"), ("DrawSwordEx_VP1.rep", "base"),
                             ("../Swordman/DrawSword.rep", "base"), ("", "vp1")]:
            with self.subTest(key=key, variant=variant), self.assertRaises(UserError):
                catalog.resolve(self.root, "黑暗武士", key, variant)
        with self.assertRaises(UserError):
            catalog.entries(self.root, "../Swordman")
        with self.assertRaises(UserError):
            catalog.entries(self.root, "女鬼剑")
        with self.assertRaises(UserError):
            catalog.entries(self.root / "不存在", "男鬼剑")


if __name__ == "__main__":
    unittest.main()
