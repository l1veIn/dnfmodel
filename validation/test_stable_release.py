"""Stable labels and live worker refresh using isolated tiny NPKs.

Fixtures remain under output/validation for review; no files are deleted and
the real game, project registry and production packages are never touched.
"""
from __future__ import annotations

from contextlib import ExitStack
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.parse import urlencode
from urllib.request import urlopen

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts/workbench"))
import progress
import render
import worker
from dnf_resources import write_npk, write_v2

EFFECT = "sprite/character/gunner/effect/stable_test.img"
MONSTER = "sprite/monster/stable_test/old_only.img"
WEAPON = "sprite/character/gunner/atequipment/weapon/rev/new_only.img"


class CharacterStub:
    """Keep character identity/refresh behavior without loading real art."""
    id, label, kind, weapon = "character", "Test character", "character", None

    def __init__(self, ident):
        self.ident = ident
        self._units = None

    @staticmethod
    def available(ident):
        return True

    def invalidate_units(self):
        self._units = None

    def units(self):
        self._units = {"test": {"id": "test", "version": 1}}
        return list(self._units.values())


def payload(color):
    image = Image.new("RGBA", (3, 3), color)
    return write_v2([image], [dict(x=10, y=20, canvas_width=500, canvas_height=500)])


class StableReleaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        validation = (ROOT / "output/validation").resolve()
        cls.fixture_root = Path(tempfile.mkdtemp(prefix="stable-release-tests-", dir=validation)).resolve()
        assert cls.fixture_root.is_relative_to(validation) and cls.fixture_root != validation

    def setUp(self):
        self.folder = self.fixture_root / self._testMethodName
        self.output = self.folder / "output"
        self.game = self.folder / "fixture_game"
        self.design = self.folder / "design"
        self.output.mkdir(parents=True)
        self.game.mkdir()
        (self.design / "test_character").mkdir(parents=True)
        self.old = self.output / "test_v01/A_StableTest_v01.NPK"
        self.new = self.output / "test_v14/A_StableTest_v14.NPK"
        self.old.parent.mkdir()
        self.old.write_bytes(write_npk([(EFFECT, payload((255, 0, 0, 255))),
                                        (MONSTER, payload((20, 30, 40, 255)))]))
        os.utime(self.old, (1_700_000_000, 1_700_000_000))
        self.p = dict(id="test", name="Test", **{"class": "Test class"}, character="Test lady",
                      designs=["test_character"], current="test_character", npk=["A_StableTest"], costs=[],
                      stable_release=dict(version="1.0", development_version=14,
                                          package=self.new.relative_to(self.folder).as_posix(), sha256="fixture"))
        registry = self.design / "projects.json"
        registry.write_text(json.dumps(dict(projects=[self.p])), "utf-8")
        (self.design / "test_character/patch.json").write_text(
            json.dumps(dict(npk_stem="A_StableTest", version=1)), "utf-8")
        self.stack = ExitStack()
        for name, value in [("ROOT", self.folder), ("OUTPUT", self.output), ("DESIGN", self.design),
                            ("DOCS", self.folder / "docs"), ("GAME", self.game), ("REGISTRY", registry)]:
            self.stack.enter_context(patch.object(progress, name, value))
        self.stack.enter_context(patch.object(worker, "ROOT", self.folder))
        self.stack.enter_context(patch.object(worker, "Character", CharacterStub))
        self.stack.enter_context(patch.object(render, "KB", self.folder / "missing_kb.sqlite"))
        self.stack.enter_context(patch.object(render, "CACHE", self.folder / "cache"))
        render.reset()

    def tearDown(self):
        render.reset()
        self.stack.close()

    def publish_new(self):
        self.new.parent.mkdir()
        self.new.write_bytes(write_npk([(EFFECT, payload((0, 255, 0, 255))),
                                        (WEAPON, payload((0, 0, 255, 255)))]))
        os.utime(self.new, (1_700_000_010, 1_700_000_010))

    def test_stable_label_matches_exact_relative_package_and_keeps_legacy_fields(self):
        self.publish_new()
        before = progress.versions({k: v for k, v in self.p.items() if k != "stable_release"})
        rows = progress.versions(self.p)
        self.assertEqual(len(rows), 2)
        stable = next(row for row in rows if row["name"] == self.new.name)
        self.assertEqual(stable["label"], "稳定版 1.0")
        self.assertEqual(stable["stable_version"], "1.0")
        self.assertEqual(stable["development_version"], 14)
        self.assertEqual({k: v for k, v in stable.items() if k not in {"label", "stable_version", "development_version"}},
                         {k: v for k, v in before[0].items() if k != "label"})
        self.assertNotIn("stable_version", rows[1])
        decoy = {**self.p, "stable_release": {**self.p["stable_release"],
                                              "package": "output/wrong_directory/" + self.new.name}}
        self.assertFalse(any("stable_version" in row for row in progress.versions(decoy)))
        absolute = {**self.p, "stable_release": {**self.p["stable_release"], "package": str(self.new)}}
        self.assertFalse(any("stable_version" in row for row in progress.versions(absolute)))

    def test_summary_exposes_stable_release(self):
        self.publish_new()
        with patch.object(progress, "stages", return_value=[]), patch.object(progress, "cost", return_value={"usd": 0}), \
                patch.object(progress, "review_counts", return_value={}), patch.object(progress, "cover", return_value=None), \
                patch.object(progress, "coverage", return_value=None), patch.object(progress.buff, "count", return_value=0), \
                patch.object(progress.addons, "for_project", return_value=[]):
            summary = progress.summary(self.p)
        self.assertEqual(summary["stable_release"], self.p["stable_release"])
        self.assertEqual(summary["newest"]["label"], "稳定版 1.0")

    def test_http_refresh_rebinds_latest_package_and_preserves_character(self):
        project = worker.Project("test_character")
        character, previous_effect = project.assets["character"], project.assets["effect"]
        previous_listing = project.listing()
        old_image = Image.open(io.BytesIO(previous_effect.frame(EFFECT, "new", 0, False))).convert("RGBA")
        self.assertEqual(old_image.getpixel((6, 6)), (255, 0, 0, 255))
        self.assertIn("monster", project.assets)
        self.assertTrue(render.load_img.cache_info().currsize)
        self.publish_new()
        # Simulate a retired package that can no longer be opened, without
        # deleting a file. Refresh/frame requests must use the new NPK alone.
        def reject_old_reads(original_open):
            def open_current(file, *args, **kwargs):
                if isinstance(file, (str, Path)) and Path(file).resolve() == self.old.resolve():
                    raise FileNotFoundError("Retired fixture package is unavailable")
                return original_open(file, *args, **kwargs)
            return open_current
        self.stack.enter_context(patch("builtins.open", reject_old_reads(open)))
        self.stack.enter_context(patch("io.open", reject_old_reads(io.open)))
        server = worker.ThreadingHTTPServer(("127.0.0.1", 0), worker.make_handler(project))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_port}"
        try:
            with patch.object(render, "reset", wraps=render.reset) as reset:
                with urlopen(base + "/units?refresh=1") as response:
                    listing = json.load(response)
                reset.assert_called_once_with()
            self.assertIs(project.assets["character"], character)
            self.assertIsNot(project.assets["effect"], previous_effect)
            self.assertEqual(project.assets["effect"].npk, str(self.new))
            self.assertIsNot(project.listing(), previous_listing)
            self.assertNotIn("monster", project.assets)
            self.assertIn("weapon", project.assets)
            self.assertEqual({entry["id"] for entry in listing}, {"character", "weapon", "effect"})
            query = urlencode(dict(asset="effect", unit=EFFECT, side="new", k=0, weapon=0))
            with urlopen(base + "/frame?" + query) as response:
                new_image = Image.open(io.BytesIO(response.read())).convert("RGBA")
            self.assertEqual(new_image.getpixel((6, 6)), (0, 255, 0, 255))
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main(verbosity=2)
