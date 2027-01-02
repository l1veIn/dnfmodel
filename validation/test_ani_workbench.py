"""ANI transport checks with tiny synthetic archives; never accesses the game."""
from __future__ import annotations

import io
import hashlib
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import struct
import sys
import tempfile
import unittest
import zlib
from unittest.mock import patch

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts/workbench"))
import ani
from dnf_resources import IMG_MAGIC, write_npk, write_v2

EFFECT = "sprite/character/gunner/effect/test.img"
BODY = "sprite/character/gunner/atequipment/avatar/skin/gg_body0000.img"
TEMPLATE = "Character/Gunner/atequipment/avatar/skin/gg_body%04d.img"
COAT = "sprite/character/gunner/atequipment/avatar/coat/gg_coat0000a.img"
WEAPON = "sprite/character/gunner/atequipment/weapon/rev/gg_rev0000b.img"
ICON = "sprite/interface/skillicon/gunner.img"
EXTRA_IMG = "sprite/monster/mage/dragon.img"


def payload(color, x=-4, y=9):
    image = Image.new("RGBA", (2, 3), color)
    return write_v2([image, image], [dict(x=x, y=y, canvas_width=500, canvas_height=500), {"link": 0}])


class AniWorkbenchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="ani-workbench-test-")
        self.folder = Path(self.temp.name)
        self.game, self.data = self.folder / "game", self.folder / "data"
        self.game.mkdir()
        (self.data / "animations").mkdir(parents=True)
        config = self.folder / "design/claude_gunner/patch.json"
        config.parent.mkdir(parents=True)
        config.write_text(json.dumps(dict(npK_stem="unused", npk_stem="A_Claude_FGunner", **{
            "class": "gunner", "equipment": "atequipment", "body": "skin/gg_body0000", "weapon": {"kind": "rev"}})), "utf-8")
        self.official = self.game / "sprite_assets.NPK"
        self.patched = self.game / "A_Claude_FGunner_v10.NPK"
        self.official.write_bytes(write_npk([(EFFECT, payload((255, 0, 0, 128))),
                                            (BODY, payload((255, 0, 0, 255), 10, 20)),
                                            (COAT, payload((0, 255, 0, 128), 10, 20)),
                                            (WEAPON, payload((0, 0, 255, 255), 10, 20)),
                                            (ICON, payload((40, 80, 120, 128))),
                                            (EXTRA_IMG, payload((20, 30, 40, 255)))]))
        self.patched.write_bytes(write_npk([(EFFECT, payload((0, 0, 255, 128))),
                                           (BODY, payload((0, 0, 255, 255), 10, 20))]))
        self.kb = self.folder / "kb.sqlite"
        with closing(sqlite3.connect(self.kb)) as con, con:
            con.executescript("create table npk(id integer,name text); create table img(npk integer,path text,version integer,frames integer);")
            con.execute("insert into npk values(1,?)", (self.official.name,))
            con.executemany("insert into img values(1,?,2,2)", [(p,) for p in (EFFECT, BODY, COAT, WEAPON, ICON, EXTRA_IMG)])
        entries = [dict(id="main", role="gunner_at", name="Slide 噴火器", path="character/atgunner/slide.ani", category="character", images=[EFFECT, TEMPLATE]),
                   dict(id="effect", role="gunner_at", name="Laser", path="character/atgunner/laser.ani", category="effect", images=[COAT]),
                   dict(id="dragon", role="swordman_at", name="Other role", category="character", images=[EFFECT])]
        catalog = dict(schemaVersion=1, entries=entries, sources=[dict(id="old", referenceOnly=True)],
                       skills=[dict(id="skill", role="gunner_at", skillId=7, sourceId="old", name="噴火器", encoding="Tw",
                                    status="registered-state", animationIds=["main"], bindingEvidence=[{"registry": "true.lst"}],
                                    evidence=["original-registry-evidence"])],
                       scenes=[dict(id="layers", role="gunner_at", parentAnimationId="main", mode="layer-events")])
        (self.data / "catalog.json").write_text(json.dumps(catalog), "utf-8")
        self.overlay = self.folder / "skills.json"
        overlay = dict(schemaVersion=2, sourceId="old", roles=[dict(id="gunner_at", name="女槍手", growtypeNames={"0": "槍炮師"}, jobs=[dict(id=3, name="槍炮師")])],
                       skills=[dict(id="skill", role="gunner_at", skillId=7, sourceId="old", kind="active", growtypes=[0, 1],
                                    icon=dict(imagePath=ICON, imageIndex=1, sourceEvidence=["skill icon tag"]),
                                    composition=dict(kind="state-actions", tracks=[dict(animationId="main", startMs=None, x=None, y=0)], completeness="partial"),
                                    presentationOptions=[dict(id="option", kind="state-actions")], performanceStatus="partial", summons=[],
                                    description="增加槍械傷害", requiredLevel=15,
                                    animationIds=["rogue"], status="fully-bound", evidence=["overlay-evidence"])])
        self.overlay.write_text(json.dumps(overlay), "utf-8")
        self.animation_data = dict(id="main", role="gunner_at", rotationUnit="radians", loop=True,
                                   loopStart=1, loopEnd=1, frames=[dict(imagePath=TEMPLATE, imageIndex=1, x=-8, y=6, delayMs=73, rotation=.2)],
                                   layerEvents=[dict(type="add", frame=0, animationId="effect", uniqueName="laser")])
        (self.data / "animations/main.json").write_text(json.dumps(self.animation_data), "utf-8")
        self.patches = [patch.object(ani, "ROOT", self.folder), patch.object(ani, "GAME", self.game),
                        patch.object(ani, "DATA", self.data), patch.object(ani, "KB", self.kb),
                        patch.object(ani, "OVERLAY", self.overlay)]
        for p in self.patches:
            p.start()
        ani.reset()

    def tearDown(self):
        ani.reset()
        for p in reversed(self.patches):
            p.stop()
        self.temp.cleanup()

    def test_catalog_filter_pagination_and_metadata(self):
        result = ani.catalog("gunner_at", category="effect", limit=1)
        self.assertEqual([r["id"] for r in result["items"]], ["effect"])
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["entries"], result["items"])
        self.assertEqual(result["skills"][0]["animationIds"], ["main"])
        self.assertEqual(ani.catalog("gunner_at", q="slide")["total"], 1)
        self.assertEqual(ani.catalog("gunner_at", offset=2)["items"], [])
        brief = ani.catalog("gunner_at", include_metadata=False)
        self.assertNotIn("skills", brief)
        self.assertNotIn("scenes", brief)
        self.assertEqual(brief["total"], 2)

    def test_animation_preserves_ani_transforms_and_als_events(self):
        self.assertEqual(ani.animation("main"), self.animation_data)
        with self.assertRaises(ValueError):
            ani.animation("../main")

    def test_exact_crop_coordinates_links_and_partial_alpha(self):
        meta = ani.frame(EFFECT, 1, role="gunner_at")
        self.assertTrue(meta["ok"])
        self.assertEqual((meta["x"], meta["y"], meta["width"], meta["height"]), (-4, 9, 2, 3))
        self.assertEqual(meta["resolvedIndex"], 0)
        image = Image.open(io.BytesIO(ani.image(EFFECT, 1))).convert("RGBA")
        self.assertEqual(image.size, (2, 3))
        self.assertEqual(image.getpixel((0, 0)), (255, 0, 0, 128))

    def test_project_payload_and_explicit_official_fallback(self):
        project = ani.frame(EFFECT, 0, "claude", "gunner_at")
        self.assertTrue(project["patched"])
        self.assertEqual(project["effectiveSource"], "claude")
        self.assertEqual(Image.open(io.BytesIO(ani.image(EFFECT, 0, "claude"))).getpixel((0, 0)), (0, 0, 255, 128))
        fallback = ani.frame(COAT, 0, "patched", "gunner_at")
        self.assertTrue(fallback["ok"] and fallback["fallback"])
        self.assertFalse(fallback["patched"])
        self.assertEqual(fallback["effectiveSource"], "official")

    def test_template_avatar_fixed_world_alpha_and_z_order(self):
        layers = (dict(path=WEAPON, z=-1, palette=0, slot="weapon"),
                  dict(path=BODY, z=0, palette=0, slot="skin"),
                  dict(path=COAT, z=10, palette=0, slot="coat"))
        with patch.object(ani, "_outfit_layers", return_value=layers):
            meta = ani.frame(TEMPLATE, 0, "official", "gunner_at")
            self.assertTrue(meta["ok"])
            self.assertEqual(meta["resolvedPath"], BODY)
            self.assertEqual((meta["x"], meta["y"], meta["width"], meta["height"]), (0, 0, 500, 500))
            self.assertEqual(meta["visibleBounds"], (10, 20, 12, 23))
            self.assertIn("weapon_layer_order_unverified", [r["code"] for r in meta["diagnostics"]])
            world = Image.open(io.BytesIO(ani.image(TEMPLATE, 0))).convert("RGBA")
            self.assertEqual(world.getpixel((10, 20)), (127, 128, 0, 255))
            self.assertEqual(world.getpixel((0, 0)), (0, 0, 0, 0))

    def test_allowlist_role_and_frame_bounds(self):
        for path in ("../../secret.img", "C:/secret.img", "character/gunner/effect/not-referenced.img", BODY.replace("0000", "0001")):
            with self.subTest(path=path), self.assertRaises(ValueError):
                ani.frame(path, 0)
        with self.assertRaises(ValueError):
            ani.frame(EFFECT, -1)
        with self.assertRaises(ValueError):
            ani.frame(EFFECT, True)
        with self.assertRaises(ValueError):
            ani.frame(EFFECT, 0, "dragon", "gunner_at")
        self.assertFalse(ani.frame(EFFECT, 2)["ok"])
        with self.assertRaises(ValueError):
            ani.image(EFFECT, 2)

    def test_geometry_uses_headers_without_png_or_reader_decode(self):
        with patch.object(ani, "_reader", side_effect=AssertionError("pixel reader must not run")), patch.object(ani, "_png", side_effect=AssertionError("PNG must not run")):
            result = ani.geometry(EFFECT)
            self.assertTrue(result["ok"])
            self.assertEqual(result["count"], 2)
            self.assertEqual(result["frames"][0], result["frames"][1])
            self.assertEqual((result["frames"][1]["x"], result["frames"][1]["y"]), (-4, 9))
            layers = (dict(path=BODY, z=0, palette=0, slot="skin"), dict(path=COAT, z=10, palette=0, slot="coat"))
            with patch.object(ani, "_outfit_layers", return_value=layers):
                avatar = ani.geometry(TEMPLATE, weapon="none")
                self.assertTrue(avatar["ok"])
                self.assertEqual(avatar["frames"][0]["contentBounds"], (10, 20, 12, 23))
                self.assertEqual((avatar["frames"][0]["x"], avatar["frames"][0]["y"]), (0, 0))

    def test_byte_and_count_lru_limits(self):
        cache = ani._Bounded(2, 5)
        cache.put("a", "A", 2)
        cache.put("b", "B", 2)
        self.assertEqual(cache.get("a"), "A")
        cache.put("c", "C", 3)
        self.assertIsNone(cache.get("b"))
        self.assertEqual(cache.bytes, 5)
        cache.put("oversize", "not retained", 6)
        self.assertIsNone(cache.get("oversize"))

    def test_v5_header_geometry_and_corrupt_pixels_are_separate(self):
        # An inline V5 frame with intentionally invalid zlib data. Metadata is
        # still inspectable, while the image endpoint reports the decode error.
        raw = (IMG_MAGIC + struct.pack("<QII", 44, 5, 2) + struct.pack("<3i", 0, 0, 0)
               + struct.pack("<9i", 16, 6, 2, 3, 1, -5, 7, 100, 200)
               + struct.pack("<2i", 17, 0) + b"x")
        package = self.game / "sprite_v5.NPK"
        package.write_bytes(write_npk([(EFFECT, raw)]))
        with closing(sqlite3.connect(self.kb)) as con, con:
            con.execute("delete from img where path=?", (EFFECT,))
            con.execute("insert into npk values(2,?)", (package.name,))
            con.execute("insert into img values(2,?,5,2)", (EFFECT,))
        ani.reset()
        result = ani.geometry(EFFECT)
        self.assertTrue(result["ok"])
        self.assertEqual((result["frames"][1]["x"], result["frames"][1]["y"], result["frames"][1]["width"]), (-5, 7, 2))
        frame = ani.frame(EFFECT, 0)
        self.assertFalse(frame["ok"])
        self.assertIn("error", frame["diagnostics"][0]["message"].lower())

    def test_optional_simplified_search_preserves_source_names(self):
        if ani._converter is not None:
            result = ani.catalog("gunner_at", q="喷火器")
            self.assertEqual(result["total"], 1)
            self.assertEqual(result["skills"][0]["name"], "喷火器")
            self.assertEqual(result["skills"][0]["originalName"], "噴火器")
            self.assertEqual(result["skills"][0]["encoding"], "Tw")
            self.assertEqual(ani._catalog_data()[0]["skills"][0]["name"], "噴火器")
        with patch.object(ani, "_converter", None):
            ani._simplified.cache_clear()
            result = ani.catalog("gunner_at", q="噴火器")
            self.assertEqual(result["total"], 1)
            self.assertEqual(result["skills"][0]["name"], "噴火器")

    def test_skill_overlay_preserves_binding_identity_and_unknown_parameters(self):
        result = ani.presentation("skill", "gunner_at")
        self.assertEqual(result["kind"], "active")
        self.assertEqual(result["growtypes"], [0, 1])
        self.assertEqual(result["animationIds"], ["main"])
        self.assertEqual(result["status"], "registered-state")
        self.assertEqual(result["sourceId"], "old")
        self.assertEqual(result["bindingEvidence"], [{"registry": "true.lst"}])
        self.assertEqual(result["evidence"], ["original-registry-evidence"])
        self.assertEqual(result["presentationEvidence"], ["overlay-evidence"])
        self.assertIsNone(result["composition"]["tracks"][0]["startMs"])
        self.assertIsNone(result["composition"]["tracks"][0]["x"])
        self.assertEqual(result["presentationOptions"][0]["id"], "option")
        self.assertEqual(ani.catalog("gunner_at")["presentationRoles"][0]["id"], "gunner_at")
        self.assertNotIn("kind", ani._catalog_data()[0]["skills"][0])
        json.dumps(result)

    def test_skill_icon_uses_only_allowlisted_skill_official_crop(self):
        # The icon IMG itself is deliberately absent from the ANI frame allowlist.
        with self.assertRaises(ValueError):
            ani.frame(ICON, 0)
        result = ani.presentation("skill")
        self.assertTrue(result["icon"]["available"])
        self.assertEqual(result["icon"]["source"], "official")
        self.assertIn("skill=skill", result["iconUrl"])
        image = Image.open(io.BytesIO(ani.icon("skill"))).convert("RGBA")
        self.assertEqual(image.size, (2, 3))
        self.assertEqual(image.getpixel((0, 0)), (40, 80, 120, 128))
        for skill, role in (("../../secret", "gunner_at"), (ICON, "gunner_at"), ("skill", "mage")):
            with self.subTest(skill=skill, role=role), self.assertRaises(ValueError):
                ani.icon(skill, role)

    def test_skill_overlay_identity_and_bad_icon_are_explicit(self):
        data = json.loads(self.overlay.read_text("utf-8"))
        data["skills"][0]["sourceId"] = "a-different-source"
        self.overlay.write_text(json.dumps(data), "utf-8")
        result = ani.presentation("skill")
        self.assertFalse(result["presentationReady"])
        self.assertEqual(result["kind"], "unknown")
        self.assertFalse(result["icon"]["available"])
        self.assertEqual(result["presentationIssues"][0]["code"], "overlay_identity_mismatch")
        data["skills"][0]["sourceId"] = "old"
        data["skills"][0]["icon"]["imageIndex"] = 9999
        self.overlay.write_text(json.dumps(data), "utf-8")
        result = ani.presentation("skill")
        self.assertTrue(result["presentationReady"])
        self.assertFalse(result["icon"]["available"])
        with self.assertRaises(ValueError):
            ani.icon("skill")

    def test_skill_icon_decodes_v5_raw_bgra_atlas_and_clears_expansion(self):
        picture = Image.new("RGBA", (2, 3), (17, 55, 99, 128))
        raw_pixels = picture.tobytes("raw", "BGRA")
        compressed = zlib.compress(raw_pixels)
        # One raw ARGB8888 atlas, one rectangle frame and one linked icon.
        raw = (IMG_MAGIC + struct.pack("<QII", 72, 5, 2) + struct.pack("<3i", 1, 0, 0)
               + struct.pack("<7i", 5, 16, 0, len(compressed), len(raw_pixels), 2, 3)
               + struct.pack("<9i", 16, 7, 2, 3, 0, -1, 6, 28, 28)
               + struct.pack("<7i", 0, 0, 0, 0, 2, 3, 0)
               + struct.pack("<2i", 17, 0) + compressed)
        package = self.game / "sprite_icon_v5.NPK"
        package.write_bytes(write_npk([(ICON, raw)]))
        with closing(sqlite3.connect(self.kb)) as con, con:
            con.execute("delete from img where path=?", (ICON,))
            con.execute("insert into npk values(3,?)", (package.name,))
            con.execute("insert into img values(3,?,5,2)", (ICON,))
        ani.reset()
        result = Image.open(io.BytesIO(ani.icon("skill"))).convert("RGBA")
        self.assertEqual(result.tobytes(), picture.tobytes())
        meta = ani.presentation("skill")["icon"]
        self.assertEqual((meta["width"], meta["height"], meta["x"], meta["y"]), (2, 3, -1, 6))
        self.assertEqual(ani._reader(package, ICON)._cache, {})

    def test_presentation_role_and_description_display_keeps_originals(self):
        metadata = ani.catalog("gunner_at")
        role = metadata["presentationRoles"][0]
        self.assertEqual(role["originalName"], "女槍手")
        self.assertEqual(role["jobs"][0]["originalName"], "槍炮師")
        self.assertEqual(role["originalGrowtypeNames"], {"0": "槍炮師"})
        skill = ani.presentation("skill")
        self.assertEqual(skill["originalDescription"], "增加槍械傷害")
        self.assertEqual(skill["requiredLevel"], 15)
        if ani._converter is not None:
            self.assertEqual(role["name"], "女枪手")
            self.assertEqual(role["jobs"][0]["name"], "枪炮师")
            self.assertEqual(role["growtypeNames"], {"0": "枪炮师"})
            self.assertEqual(skill["description"], "增加枪械伤害")
        raw = json.loads(self.overlay.read_text("utf-8"))
        self.assertEqual(raw["roles"][0]["name"], "女槍手")

    def test_previewable_requires_active_timed_composition_despite_legacy_links(self):
        overlay = json.loads(self.overlay.read_text("utf-8"))
        row = overlay["skills"][0]
        valid = dict(animationId="main", startMs=0, endMs=100, x=0, y=0, z=0)
        cases = [
            ("timed active", "active", [valid], True),
            ("draw-only correction", "active", None, False),
            ("passive with old links", "passive", [valid], False),
            ("unknown start", "active", [dict(valid, startMs=None)], False),
            ("nonfinite end", "active", [dict(valid, endMs=float("inf"))], False),
            ("unknown coordinate", "active", [dict(valid, x=None)], False),
            ("missing coordinate", "active", [{k: v for k, v in valid.items() if k != "z"}], False),
            ("negative start", "active", [dict(valid, startMs=-1)], False),
            ("zero duration", "active", [dict(valid, endMs=0)], False),
            ("too long", "active", [dict(valid, endMs=600001)], False),
            ("other role", "active", [dict(valid, animationId="dragon")], False),
            ("unregistered ANI", "active", [dict(valid, animationId="missing")], False),
            ("malformed ANI id", "active", [dict(valid, animationId=[])], False),
            ("valid track survives invalid sibling", "active", [dict(valid, x=None), valid], True),
        ]
        for name, kind, tracks, expected in cases:
            with self.subTest(name=name):
                row["kind"] = kind
                row["composition"] = dict(tracks=tracks, durationMs=100) if tracks is not None else None
                self.overlay.write_text(json.dumps(overlay), "utf-8")
                ani.reset()
                result = ani.presentation("skill")
                self.assertEqual(result["previewable"], expected)
                self.assertEqual(result["animationIds"], ["main"])
                self.assertEqual(ani.catalog("gunner_at")["skills"][0]["previewable"], expected)

    def test_presentation_names_are_display_only_and_keep_evidence_and_paths(self):
        overlay = json.loads(self.overlay.read_text("utf-8"))
        row = overlay["skills"][0]
        evidence = [{"name": "槍械來源", "path": "槍手/Original.ani"}]
        row["composition"]["name"] = "槍手演出"
        row["composition"]["sourceEvidence"] = evidence
        row["presentationOptions"] = [dict(id="unchanged-option", name="噴火器起手", path="槍手/Original.ani", evidence=evidence)]
        row["summons"] = [dict(id="unchanged-summon", name="槍械召喚物", ownerPath="槍手/Original.mob", sourceEvidence=evidence)]
        original_bytes = json.dumps(overlay).encode()
        self.overlay.write_bytes(original_bytes)
        result = ani.presentation("skill")
        for key, expected in (("composition", "槍手演出"), ("presentationOptions", "噴火器起手"), ("summons", "槍械召喚物")):
            value = result[key][0] if isinstance(result[key], list) else result[key]
            self.assertEqual(value["originalName"], expected)
            if ani._converter is not None:
                self.assertEqual(value["name"], ani._converter.convert(expected))
        self.assertEqual(result["composition"]["sourceEvidence"], evidence)
        self.assertEqual(result["presentationOptions"][0]["path"], "槍手/Original.ani")
        self.assertEqual(result["presentationOptions"][0]["id"], "unchanged-option")
        self.assertEqual(result["summons"][0]["ownerPath"], "槍手/Original.mob")
        self.assertEqual(result["summons"][0]["sourceEvidence"], evidence)
        self.assertEqual(self.overlay.read_bytes(), original_bytes)

    def extra_fixture(self):
        path = "monster/mage/animation/stay.ani"
        id = "ani_" + hashlib.sha256(("old|gunner_at|" + path).encode()).hexdigest()[:24]
        entry = dict(id=id, role="gunner_at", sourceId="old", path=path, name="Extra summon", category="summon", images=[EXTRA_IMG])
        animation = dict(id=id, role="gunner_at", sourceId="old", path=path,
                         frames=[dict(imagePath=EXTRA_IMG, imageIndex=0, delayMs=100, x=0, y=0)])
        folder = self.overlay.parent / "animations"
        folder.mkdir(exist_ok=True)
        file = folder / (id + ".json")
        file.write_text(json.dumps(animation), "utf-8")
        overlay = json.loads(self.overlay.read_text("utf-8"))
        overlay["extraAnimations"] = [entry]
        self.overlay.write_text(json.dumps(overlay), "utf-8")
        return entry, animation, file

    def test_extra_animation_extends_only_actual_role_image_references(self):
        original = (self.data / "catalog.json").read_bytes()
        self.assertEqual(ani.catalog("gunner_at")["total"], 2)
        entry, animation, file = self.extra_fixture()
        metadata = ani.catalog("gunner_at", category="summon")
        self.assertEqual([row["id"] for row in metadata["items"]], [entry["id"]])
        self.assertEqual(metadata["extraAnimationIssues"], [])
        self.assertEqual(ani.animation(entry["id"]), animation)
        result = ani.frame(EXTRA_IMG, 0)
        self.assertTrue(result["ok"])
        self.assertEqual(Image.open(io.BytesIO(ani.image(EXTRA_IMG, 0))).getpixel((0, 0)), (20, 30, 40, 255))
        with self.assertRaises(ValueError):
            ani.frame(EXTRA_IMG, 0, role="mage")
        self.assertEqual((self.data / "catalog.json").read_bytes(), original)

    def test_extra_animation_missing_or_mismatched_data_is_quarantined(self):
        entry, animation, file = self.extra_fixture()
        animation["sourceId"] = "wrong-source"
        file.write_text(json.dumps(animation), "utf-8")
        metadata = ani.catalog("gunner_at", category="summon")
        self.assertEqual(metadata["items"], [])
        self.assertIn("identity", metadata["extraAnimationIssues"][0]["message"])
        with self.assertRaises(ValueError):
            ani.animation(entry["id"])
        with self.assertRaises(ValueError):
            ani.frame(EXTRA_IMG, 0)
        file.unlink()
        metadata = ani.catalog("gunner_at", category="summon")
        self.assertIn("missing", metadata["extraAnimationIssues"][0]["message"])

    def test_extra_animation_cannot_declare_unreferenced_or_unsafe_image(self):
        entry, animation, file = self.extra_fixture()
        animation["frames"][0]["imagePath"] = EFFECT
        file.write_text(json.dumps(animation), "utf-8")
        metadata = ani.catalog("gunner_at", category="summon")
        self.assertEqual(metadata["items"], [])
        self.assertIn("frame references", metadata["extraAnimationIssues"][0]["message"])
        with self.assertRaises(ValueError):
            ani.frame(EXTRA_IMG, 0)

    def test_v03_additional_source_is_isolated_and_historical_hash_is_preserved(self):
        entry, animation, file = self.extra_fixture()
        overlay = json.loads(self.overlay.read_text("utf-8"))
        overlay.update(schemaVersion=3, sources=[dict(id="other-version", sha256="a" * 64, pvfVersion=42),
                                                dict(id="old", sha256="b" * 64)])
        second_id = "ani_" + hashlib.sha256(("other-version|gunner_at|" + entry["path"]).encode()).hexdigest()[:24]
        overlay["extraAnimations"].append(dict(entry, id=second_id, sourceId="other-version"))
        second = dict(animation, id=second_id, sourceId="other-version")
        second["frames"] = [dict(animation["frames"][0], imageIndex=1)]
        (file.parent / (second_id + ".json")).write_text(json.dumps(second), "utf-8")
        self.overlay.write_text(json.dumps(overlay), "utf-8")
        data = ani.catalog("gunner_at", category="summon")
        self.assertEqual({row["id"] for row in data["items"]}, {entry["id"], second_id})
        self.assertEqual(ani.animation(entry["id"])["frames"][0]["imageIndex"], 0)
        self.assertEqual(ani.animation(second_id)["frames"][0]["imageIndex"], 1)
        self.assertEqual(next(s for s in data["sources"] if s["id"] == "old"), dict(id="old", referenceOnly=True))
        self.assertEqual(ani.presentation("skill")["schemaVersion"], 3)

    def trace_fixture(self, frames, **track_options):
        raw = dict(self.animation_data, loopStart=None, loopEnd=None, frames=frames)
        (self.data / "animations/main.json").write_text(json.dumps(raw), "utf-8")
        overlay = json.loads(self.overlay.read_text("utf-8"))
        overlay["skills"][0]["composition"] = dict(id="selected", tracks=[dict(
            id="body", role="actor", animationId="main", startMs=10, endMs=110, x=0, y=0, z=0, **track_options)])
        self.overlay.write_text(json.dumps(overlay), "utf-8")
        return raw

    def test_trace_keeps_repeated_img_and_zero_delay_steps_with_both_index_conventions(self):
        self.trace_fixture([dict(imagePath=TEMPLATE, imageIndex=1, delayMs=0),
                            dict(imagePath=TEMPLATE, imageIndex=1, delayMs=20),
                            dict(imagePath=TEMPLATE, imageIndex=0, delayMs=30)])
        result = ani.trace("skill", presentation="selected")
        self.assertEqual([r["aniFrameIndex0"] for r in result["entries"]], [0, 1, 2])
        self.assertEqual([r["globalTimeMs"] for r in result["entries"]], [10, 10, 30])
        self.assertEqual([r["imgIndex0"] for r in result["entries"]], [1, 1, 0])
        self.assertEqual([r["imgIndex1"] for r in result["entries"]], [2, 2, 1])
        self.assertEqual(len({r["key"] for r in result["entries"]}), 3)
        with self.assertRaises(ValueError):
            ani.trace("skill", presentation="other-skill-scenario")
        with self.assertRaises(ValueError):
            ani.trace("skill", role="mage")

    def test_trace_missing_delay_remains_unknown_and_does_not_invent_time(self):
        self.trace_fixture([dict(imagePath=TEMPLATE, imageIndex=1, delayMs=None),
                            dict(imagePath=None, imageIndex=None, delayMs=0),
                            dict(imagePath=TEMPLATE, imageIndex=0, delayMs=30)])
        result = ani.trace("skill")
        self.assertIsNone(result["entries"][0]["rawDelayMs"])
        self.assertTrue(result["entries"][0]["delayMissing"])
        self.assertEqual([r["globalTimeMs"] for r in result["entries"]], [10, 10, 10])
        self.assertFalse(result["entries"][2]["sourceTimeKnown"])
        self.assertIsNone(result["entries"][1]["imgIndex1"])
        self.assertEqual(result["issues"][0]["code"], "trace_missing_delay_preview_zero")

    def test_trace_loop_range_uses_each_occurrence_and_selected_window(self):
        raw = self.trace_fixture([dict(imagePath=TEMPLATE, imageIndex=i, delayMs=20) for i in range(3)], loop=True)
        raw.update(loopStart=1, loopEnd=1)
        (self.data / "animations/main.json").write_text(json.dumps(raw), "utf-8")
        entries = ani.trace("skill")["entries"]
        self.assertEqual([r["aniFrameIndex0"] for r in entries], [0, 1, 1, 1, 1])
        self.assertEqual([r["globalTimeMs"] for r in entries], [10, 30, 50, 70, 90])
        self.assertEqual([r["cycle"] for r in entries], [0, 0, 1, 2, 3])

    def test_trace_window_coordinates_and_instantaneous_steps_match_player(self):
        self.trace_fixture([dict(imagePath=TEMPLATE, imageIndex=0, delayMs=100),
                            dict(imagePath=TEMPLATE, imageIndex=1, delayMs=0)])
        self.assertEqual([r["aniFrameIndex0"] for r in ani.trace("skill")["entries"]], [0])
        overlay = json.loads(self.overlay.read_text("utf-8"))
        track = overlay["skills"][0]["composition"]["tracks"][0]
        track["x"] = None
        self.overlay.write_text(json.dumps(overlay), "utf-8")
        result = ani.trace("skill")
        self.assertEqual(result["entries"], [])
        self.assertEqual(result["issues"][0]["code"], "trace_coordinate_unresolved")
        track.update(x=0, endMs=10)
        self.overlay.write_text(json.dumps(overlay), "utf-8")
        raw = dict(self.animation_data, frames=[dict(imagePath=TEMPLATE, imageIndex=1, delayMs=0)] * 2)
        (self.data / "animations/main.json").write_text(json.dumps(raw), "utf-8")
        result = ani.trace("skill")
        self.assertEqual([r["globalTimeMs"] for r in result["entries"]], [10, 10])
        self.assertEqual([r["aniFrameIndex0"] for r in result["entries"]], [0, 1])
        self.assertEqual(result["issues"][0]["code"], "trace_instantaneous_manual_only")

    def workspace_fixture(self, color=(240, 40, 80, 255), position=(20, 30)):
        config = self.folder / "design/claude_gunner/patch.json"
        data = json.loads(config.read_text("utf-8"))
        data.update(out="draft", frames=2)
        config.write_text(json.dumps(data), "utf-8")
        folder = self.folder / "output/draft/native_frames"
        folder.mkdir(parents=True, exist_ok=True)
        file = folder / "0001.png"
        image = Image.new("RGBA", (500, 500))
        image.putpixel(position, color)
        image.save(file)
        return file

    def test_live_workspace_full_canvas_replaces_old_clothes_but_not_official_or_installed(self):
        layers = (dict(path=BODY, z=0, palette=0, slot="skin"), dict(path=COAT, z=10, palette=0, slot="coat"))
        with patch.object(ani, "_outfit_layers", return_value=layers):
            official = ani.image(TEMPLATE, 1, "official", weapon="none")
            installed = ani.image(TEMPLATE, 1, "installed", weapon="none")
            file = self.workspace_fixture()
            live = Image.open(io.BytesIO(ani.image(TEMPLATE, 1, "claude", weapon="none"))).convert("RGBA")
            self.assertEqual(live.size, (500, 500))
            self.assertEqual(live.getpixel((20, 30)), (240, 40, 80, 255))
            self.assertEqual(live.getpixel((10, 20)), (0, 0, 0, 0))
            meta = ani.frame(TEMPLATE, 1, "claude", weapon="none")
            self.assertEqual(meta["origin"], "workspace")
            self.assertEqual(meta["workspacePath"], str(file.resolve()))
            self.assertEqual((meta["x"], meta["y"]), (0, 0))
            self.assertEqual(ani.image(TEMPLATE, 1, "official", weapon="none"), official)
            self.assertEqual(ani.image(TEMPLATE, 1, "installed", weapon="none"), installed)
            self.assertEqual(ani.image(TEMPLATE, 1, "patched", weapon="none"), ani.image(TEMPLATE, 1, "claude", weapon="none"))
            (file.parent / "0000.png").write_bytes(file.read_bytes())
            geometry = ani.geometry(TEMPLATE, "claude", weapon="none")
            self.assertEqual([layer.get("origin") for layer in geometry["layers"]], ["workspace"])

    def test_workspace_weapon_z_order_and_geometry_use_native_alpha_without_old_crop_offset(self):
        self.workspace_fixture((255, 0, 0, 128), (10, 20))
        skin = dict(path=BODY, z=0, palette=0, slot="skin")
        coat = dict(path=COAT, z=10, palette=0, slot="coat")
        behind = dict(path=WEAPON, z=-1, palette=0, slot="weapon")
        with patch.object(ani, "_outfit_layers", return_value=(behind, skin, coat)):
            world = Image.open(io.BytesIO(ani.image(TEMPLATE, 1, "claude"))).convert("RGBA")
            self.assertEqual(world.getpixel((10, 20)), (128, 0, 127, 255))
            geo = ani.geometry(TEMPLATE, "claude")
            self.assertEqual(geo["frames"][1]["visibleBounds"], (10, 20, 12, 23))
            self.assertEqual(geo["frames"][1]["origin"], "workspace")
        ani.reset()
        with patch.object(ani, "_outfit_layers", return_value=(skin, coat, dict(behind, z=20))):
            world = Image.open(io.BytesIO(ani.image(TEMPLATE, 1, "claude"))).convert("RGBA")
            self.assertEqual(world.getpixel((10, 20)), (0, 0, 255, 255))

    def test_workspace_edits_in_same_second_invalidate_revision_png_url_pixels_and_geometry(self):
        file = self.workspace_fixture()
        first_ns = 1700000000000000000
        os.utime(file, ns=(first_ns, first_ns))
        layers = (dict(path=BODY, z=0, palette=0, slot="skin"),)
        with patch.object(ani, "_outfit_layers", return_value=layers):
            before = ani.revision(source="claude")["revision"]
            old_frame = ani.frame(TEMPLATE, 1, "claude", weapon="none")
            self.assertEqual(ani.geometry(TEMPLATE, "claude", weapon="none")["frames"][1]["visibleBounds"], (20, 30, 21, 31))
            self.workspace_fixture((20, 200, 60, 255), (40, 50))
            os.utime(file, ns=(first_ns + 100000, first_ns + 100000))
            self.assertEqual(file.stat().st_mtime_ns // 1000000000, first_ns // 1000000000)
            self.assertNotEqual(ani.revision(source="claude")["revision"], before)
            new_frame = ani.frame(TEMPLATE, 1, "claude", weapon="none")
            self.assertNotEqual(old_frame["imageUrl"], new_frame["imageUrl"])
            world = Image.open(io.BytesIO(ani.image(TEMPLATE, 1, "claude", weapon="none"))).convert("RGBA")
            self.assertEqual(world.getpixel((40, 50)), (20, 200, 60, 255))
            self.assertEqual(world.getpixel((20, 30)), (0, 0, 0, 0))
            self.assertEqual(ani.geometry(TEMPLATE, "claude", weapon="none")["frames"][1]["visibleBounds"], (40, 50, 41, 51))

    def test_empty_native_is_current_frame_and_missing_or_invalid_native_falls_back_explicitly(self):
        file = self.workspace_fixture()
        Image.new("RGBA", (500, 500)).save(file)
        layers = (dict(path=BODY, z=0, palette=0, slot="skin"),)
        with patch.object(ani, "_outfit_layers", return_value=layers):
            empty = ani.frame(TEMPLATE, 1, "claude", weapon="none")
            self.assertTrue(empty["empty"])
            self.assertEqual(empty["origin"], "workspace")
            file.write_bytes(b"not a PNG")
            broken = ani.frame(TEMPLATE, 1, "claude", weapon="none")
            self.assertTrue(broken["ok"])
            self.assertEqual(broken["origin"], "npk")
            self.assertIn("workspace_frame_unavailable", [d["code"] for d in broken["diagnostics"]])
            file.unlink()
            self.assertEqual(ani.frame(TEMPLATE, 1, "claude", weapon="none")["origin"], "npk")

    def test_workspace_revision_rejects_other_roles_and_unsafe_output(self):
        self.workspace_fixture()
        with self.assertRaises(ValueError):
            ani.revision("mage", "claude")
        config = self.folder / "design/claude_gunner/patch.json"
        data = json.loads(config.read_text("utf-8"));data["out"] = "../outside"
        config.write_text(json.dumps(data), "utf-8")
        with self.assertRaises(ValueError):
            ani.revision(source="claude")

    def test_original_visual_revision_stays_stable_for_png_edits_but_tracks_default_configuration(self):
        file = self.workspace_fixture()
        before = ani.revision(source="claude")
        stamp = file.stat().st_mtime_ns + 1000000
        os.utime(file, ns=(stamp, stamp))
        changed = ani.revision(source="claude")
        self.assertNotEqual(before["revision"], changed["revision"])
        self.assertEqual(before["officialRevision"], changed["officialRevision"])
        config = self.folder / "design/claude_gunner/patch.json"
        data = json.loads(config.read_text("utf-8"));data["weapon"]["kind"] = "musket"
        config.write_text(json.dumps(data), "utf-8")
        self.assertNotEqual(changed["officialRevision"], ani.revision(source="claude")["officialRevision"])


if __name__ == "__main__":
    unittest.main()
