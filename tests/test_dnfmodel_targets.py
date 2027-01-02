"""video build targets: the survey decides first whose file it is, and stills whose official file holds two pictures."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dnfmodel import ROOT  # noqa: E402
from test_dnfmodel_media import MediaWorkspace  # noqa: E402

sys.path.insert(0, str(ROOT / "scripts"))
from dnfmodel import extras, video  # noqa: E402

CUT = "sprite/character/{}/effect/cutin/{}.img"
STILL = "sprite/interface/skillcutscene/{}.img"


class Owners(unittest.TestCase):
    def test_every_surveyed_picture_and_buff_belongs_to_its_own_class_only(self):
        ids = [t["id"] for t in extras.tables()]
        n = 0
        for t in extras.tables():
            for v in t["转职"].values():
                for e in (v["一觉插画"], v["二觉演出"], v["三觉特写"], *v["其他切入图"].values()):
                    if e:
                        n += 1
                        self.assertEqual([i for i in ids if video._img_owner(e["IMG"].lower(), i)], [t["id"]], e["IMG"])
                for b in (v["Buff"], *v["Buff"]["另一套"]):
                    self.assertEqual(extras.buff_owner(b["文件"].rsplit("/", 1)[-1]), t["id"])
        self.assertGreater(n, 200)

    def test_files_that_do_not_follow_the_usual_names(self):
        for path, own, other in ((CUT.format("priest", "priest_redeemer_neo"), "priest_at", "priest"),
                                 (CUT.format("swordman", "neo_vagabond_cut_s"), "swordman_at", "swordman"),
                                 (CUT.format("mage", "creator_neo"), "creator", "mage"),
                                 (STILL.format("imperialknight_breaker"), "imperialknight", "knight")):
            self.assertIs(video._img_owner(path, own), True)
            self.assertIs(video._img_owner(path, other), False)

    def test_old_rules_still_judge_what_the_survey_does_not_have(self):
        self.assertIs(video._img_owner(CUT.format("fighter", "fighter_not_surveyed"), "fighter"), True)
        self.assertIs(video._img_owner(CUT.format("fighter", "atfighter_not_surveyed"), "fighter"), False)
        doll = next(g["IMG"] for g in extras.load("fighter")["转职"]["散打"]["变装小人"])
        self.assertIsNone(video._img_owner(doll.lower(), "fighter"), "dolls need per-frame positions: video build must not take them")

    def test_frame_of_the_shared_still(self):
        self.assertEqual([extras.picture_slot(STILL.format(n)) for n in ("gunblader_hitman", "gunblader_specialist", "gunblader_agent")], [0, 1, None])


class Build(MediaWorkspace):
    def project(self, cls, eq="equipment", name="女格斗家"):
        if not (self.work / "design" / "testchar").is_dir():
            self.fake_project()
        path = self.work / "design" / "testchar" / "patch.json"
        path.write_text(json.dumps(dict(json.loads(path.read_text("utf-8")), **{"class": cls}, equipment=eq)), "utf-8")
        registry = self.work / "design" / "projects.json"
        data = json.loads(registry.read_text("utf-8"))
        data["projects"][0]["class"] = name
        registry.write_text(json.dumps(data, ensure_ascii=False), "utf-8")

    def client(self, packs=(), buffs=()):
        """packs: [(NPK, IMG, [(colour, x, y, canvas)...])]"""
        from PIL import Image
        from dnf_resources import write_npk, write_v2
        root = self.fake_game()
        for npk, img, frames in packs:
            images = [Image.new("RGBA", (40, 30), c) for c, *_ in frames]
            meta = [dict(x=x, y=y, canvas_width=w, canvas_height=h) for _, x, y, (w, h) in frames]
            (root / "ImagePacks2" / npk).write_bytes(write_npk([(img, write_v2(images, meta, preserve_links=False))]))
        folder = root / "Video" / "Character" / "Cutscene_buf"
        folder.mkdir(parents=True)
        for name in buffs:
            (folder / name).write_bytes(b"BIK-not-real")
        return root

    def material(self, kind, *args):
        from PIL import Image, ImageDraw
        path = self.base / "素材.png"
        im = Image.new("RGB", (830, 678), (255, 0, 255))
        ImageDraw.Draw(im).rectangle((200, 100, 600, 560), fill=(40, 90, 200))
        im.save(path)
        self.json_cli("video", "import", "testchar", str(path), "--kind", kind)
        self.json_cli("video", "process", "testchar", f"{kind}_01", *args)

    def gunblader(self, img="gunblader_hitman", canvas=(415, 339)):
        self.project("gunblader", name="枪剑士")
        self.client([("sprite_interface_skillcutscene.NPK", STILL.format(img),
                      [((255, 0, 0, 255), 10, 20, canvas), ((0, 255, 0, 255), 30, 40, canvas)])])
        self.material("still")

    def frames(self, report):
        from dnf_resources import ImgArchive, read_npk
        path = self.work / report["package"]
        entry = read_npk(path)[0]
        archive = ImgArchive(path.read_bytes()[entry["offset"]:entry["offset"] + entry["length"]])
        return [archive.image(k).convert("RGBA") for k in range(archive.count)]

    def test_other_frame_keeps_the_clients_picture_in_place(self):
        self.gunblader()
        r = self.json_cli("video", "build", "testchar", "still_01", "--img-path", STILL.format("gunblader_hitman"))
        self.assertEqual((r["frames"], r["replaced_frame"], r["kept_official_frames"]), (2, 0, [1]))
        self.assertTrue(r["target_verified"] and r["readback_pixels_identical"])
        new, kept = self.frames(r)
        self.assertEqual((new.size, kept.size), ((415, 339), (415, 339)))
        self.assertEqual((kept.getbbox(), kept.getpixel((30, 40))), ((30, 40, 70, 70), (0, 255, 0, 255)))
        self.assertGreater(new.getpixel((200, 170))[2], 150)
        r = self.json_cli("video", "build", "testchar", "still_01", "--img-path", STILL.format("gunblader_hitman"), "--slot-frame", "1")
        self.assertEqual((r["replaced_frame"], self.frames(r)[0].getbbox()), (1, (10, 20, 50, 50)))

    def test_unusable_choices_are_refused_with_the_reason(self):
        self.gunblader(canvas=(100, 100))
        path = STILL.format("gunblader_hitman")
        for extra, word in ((("--slot-frame", "2"), "只有 2 帧"), ((), "100x100")):
            r = self.run_cli("video", "build", "testchar", "still_01", "--img-path", path, *extra, ok=False)
            self.assertEqual(r.returncode, 1)
            self.assertIn(word, r.stdout + r.stderr)
        self.assertFalse((self.work / "output" / "testchar_v01" / "video" / "still_01" / "build_report.json").exists())

    def test_unknown_two_picture_still_asks_which_frame(self):
        self.gunblader("gunblader_unknown")
        path = STILL.format("gunblader_unknown")
        r = self.run_cli("video", "build", "testchar", "still_01", "--img-path", path, ok=False)
        self.assertIn("--slot-frame", r.stdout + r.stderr)
        self.assertEqual(self.json_cli("video", "build", "testchar", "still_01", "--img-path", path, "--slot-frame", "0")["replaced_frame"], 0)

    def test_female_priest_cutin_builds_without_the_custom_flag(self):
        self.project("priest", "atequipment", "女圣职者")
        path = CUT.format("priest", "priest_redeemer_neo")
        self.client([("sprite_character_priest_effect_cutin.NPK", path, [((9, 9, 9, 255), 0, 0, (1067, 600))])])
        self.material("cutin", "--frames", "1")
        r = self.json_cli("video", "build", "testchar", "cutin_01", "--img-path", path)
        self.assertTrue(r["target_verified"])
        r = self.run_cli("video", "build", "testchar", "cutin_01", "--img-path", path, "--slot-frame", "0", ok=False)
        self.assertIn("只用于", r.stdout + r.stderr)

    def test_male_priest_may_not_take_it(self):
        self.project("priest", name="男圣职者")
        path = CUT.format("priest", "priest_redeemer_neo")
        self.client([("sprite_character_priest_effect_cutin.NPK", path, [((9, 9, 9, 255), 0, 0, (1067, 600))])])
        self.material("cutin", "--frames", "1")
        r = self.run_cli("video", "build", "testchar", "cutin_01", "--img-path", path, ok=False)
        self.assertIn("不是本工程职业", r.stdout + r.stderr)

    def test_buff_names(self):
        self.client(buffs=("17_imperial_F_buf_break.bk2", "13_ECT_darkknight_buf.bk2", "13_ECT_Creater_buf.bk2"))
        self.project("imperialknight", name="帝国骑士")
        self.in_process()
        self.assertEqual(video._check_buff("testchar", "17_imperial_f_buf_break.bk2", False)[:2], ("17_imperial_F_buf_break.bk2", True))
        self.project("demonicswordsman", name="黑暗武士")
        self.assertTrue(video._check_buff("testchar", "13_ECT_darkknight_buf.bk2", False)[1])
        with self.assertRaisesRegex(video.UserError, "creator"):
            video._check_buff("testchar", "13_ECT_Creater_buf.bk2", False)


if __name__ == "__main__":
    unittest.main()
