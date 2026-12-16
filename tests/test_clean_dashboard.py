"""Home screen regression tests. All project records and images are temporary fixtures."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path[:0] = [str(SCRIPTS / "workbench"), str(SCRIPTS)]
import progress
import server


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="工作台 ")))
        design = self.root / "design"
        design.mkdir()
        for key, value in dict(ROOT=self.root, DESIGN=design, OUTPUT=self.root / "output", GAME=None,
                               REGISTRY=design / "projects.json", DOCS=self.root / "docs").items():
            self.enterContext(patch.object(progress, key, value))
        self.enterContext(patch.object(progress.issues, "DESIGN", design))
        self.enterContext(patch.object(progress.buff, "DESIGN", design))
        self.enterContext(patch.object(progress.addons, "REGISTRY", design / "workbench_addons.json"))
        self.enterContext(patch.object(server.dnf_paths, "GAME", None))
        self.enterContext(patch.object(server.dnf_paths, "GAME_ERROR", None))
        self.rows = []
        specs = json.loads(progress.EXAMPLES.read_text("utf-8"))
        for ident, spec in specs.items():
            row = dict(id=ident, name=f"示例 {ident}", character=ident, designs=spec["designs"],
                       current=spec["current"], npk=spec["npk"], archived=not spec["current"])
            row["class"] = "示例职业"
            self.rows.append(row)
            for item in spec["designs"]:
                folder = design / item
                folder.mkdir()
                config = {"version": 1, "materials": item + "_source", "out": item + "_v01",
                          "npk_stem": spec["npk"][0], "class": "mage", "equipment": "equipment", "frames": 2}
                (folder / "patch.json").write_text(json.dumps(config), "utf-8")
        self.save()

    def save(self):
        progress.REGISTRY.write_text(json.dumps({"projects": self.rows}), "utf-8")

    def test_only_supplied_configuration_shows_starter_and_never_starts_workers(self):
        self.assertTrue(self.rows)
        saved = progress.REGISTRY.read_bytes()
        with patch.object(server, "units") as spawn:
            server.warm()
            spawn.assert_not_called()
        with patch.object(progress, "summary", side_effect=AssertionError("unavailable example was loaded")):
            result = server.dashboard()
        self.assertEqual(result["projects"], [])
        self.assertEqual([x["id"] for x in result["examples"]], [r["id"] for r in self.rows])
        self.assertEqual(progress.project(self.rows[0]["id"]), self.rows[0])
        self.assertEqual(progress.REGISTRY.read_bytes(), saved)

    def test_fresh_registration_is_visible_immediately_before_artwork(self):
        self.assertEqual(server.dashboard()["projects"], [])
        self.rows.insert(0, {"id": "my_first", "name": "第一个项目", "class": "女法师", "character": "练习",
                             "designs": ["my_first"], "current": "my_first", "npk": ["A_First"]})
        self.save()
        result = server.dashboard()
        self.assertEqual([p["id"] for p in result["projects"]], ["my_first"])
        self.assertEqual(len(result["examples"]), len(self.rows) - 1)
        with patch.object(server, "units") as spawn:
            server.warm()
            spawn.assert_called_once_with("my_first")

    def test_restored_local_materials_are_detected_on_refresh(self):
        active = [row for row in self.rows if row["current"]]
        self.assertGreaterEqual(len(active), 3)
        folders = [
            self.root / "materials" / (active[0]["designs"][0] + "_source") / "reference_composite/frames",
            progress.OUTPUT / (active[1]["current"] + "_v01") / "native_frames",
            progress.DESIGN / active[2]["current"],
        ]
        for index, folder in enumerate(folders):
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "0000.png").touch()
            result = server.dashboard()
            self.assertEqual([p["id"] for p in result["projects"]], [p["id"] for p in active[:index + 1]])

    def test_existing_package_and_changed_registration_are_not_folded(self):
        archived = next(p for p in self.rows if p["archived"])
        progress.OUTPUT.mkdir()
        (progress.OUTPUT / (archived["npk"][0] + "_v01.NPK")).touch()
        changed = next(p for p in self.rows if p["current"])
        changed["current"] = "new_design"
        changed["designs"].append(changed["current"])
        self.save()
        visible, _ = progress.dashboard_projects()
        self.assertEqual({row["id"] for row in visible}, {archived["id"], changed["id"]})

    def test_empty_registry_and_missing_optional_index(self):
        with patch.object(progress, "EXAMPLES", self.root / "absent.json"):
            self.assertEqual(progress.dashboard_projects(), (self.rows, []))
        self.rows.clear()
        self.save()
        self.assertEqual(progress.dashboard_projects(), ([], []))


if __name__ == "__main__":
    unittest.main()
