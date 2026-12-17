"""Repairing one frame at the right level, and checking what a change touched (scripts/dnfmodel/repair.py).

No game client: the synthetic project of test_dnfmodel_flow (figures written where `dnfmodel new` puts the real reference
frames). Body regions then come from height bands of the original outline and the hands from the grip records; the test
images stand only for "a picture an image model returned" and test the compositing, the checks and the bookkeeping, never
art quality. The real case (赤燕 frame 19) is run separately on a copy of the acceptance workspace.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys
import unittest

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dnfmodel_flow import Base  # noqa: E402

PID = "flowchar"
SLOT = 9          # file 0009.png, workbench frame 10, action 跑步 (8-11)
GRIP = (262, 330)


def sha(path):
    return hashlib.sha1(Path(path).read_bytes()).hexdigest()


class Repair(Base):

    def setUp(self):
        super().setUp()
        self.design, self.native = self.project(drawn=list(range(0, 12)))
        self.frame = self.native / f"{SLOT:04d}.png"

    # ------------------------------------------------------------ helpers

    def prepare(self, *extra):
        return self.json_cli("repair", "prepare", PID, "--frame", str(SLOT + 1), *extra)

    def job_dir(self, job):
        return self.work / "design" / PID / "repair" / job

    def recoloured(self, name, colour=(40, 90, 230, 255), head=None):
        """A whole-frame 'generated' picture: the current figure in another colour, optionally with another head colour."""
        arr = np.asarray(Image.open(self.frame).convert("RGBA")).copy()
        vis = arr[..., 3] >= 128
        arr[vis] = colour
        if head is not None:
            ys = np.nonzero(vis.any(1))[0]
            top = ys.min()
            band = np.zeros_like(vis)
            band[top:top + 18] = True
            arr[vis & band] = head
        path = self.base / name
        Image.fromarray(arr, "RGBA").save(path)
        return path

    def moved(self, name, dx=0, dy=3):
        """A 'generated' picture in the frame's own colours whose figure sits a little elsewhere: the hand area differs in
        shape, not in palette."""
        arr = np.asarray(Image.open(self.frame).convert("RGBA"))
        path = self.base / name
        Image.fromarray(np.roll(np.roll(arr, dy, 0), dx, 1), "RGBA").save(path)
        return path

    # ------------------------------------------------------------ level 2: only the mask changes

    def test_palette_change_inside_the_mask_is_still_flagged(self):
        job = self.prepare("--part", "手")
        r = self.json_cli("repair", "apply", PID, job["job"], "--candidate", str(self.recoloured("blue.png")))
        self.assertEqual(r["impact"]["scope"]["outside"], 0)
        self.assertTrue(any("配色" in w for w in r["warnings"]), r["warnings"])
        self.assertNotEqual(r["motion"]["state"], "no_data", r["motion"])  # the motion rules measured the candidate itself

    def test_local_candidate_changes_only_the_mask(self):
        job = self.prepare("--part", "手")
        self.assertEqual(job["level"], 2)
        folder = self.job_dir(job["job"])
        for name in ("original.png", "context.png", "context_marked.png", "mask.png", "mask_context.png", "protect.png",
                     "reference_original.png", "regions.png", "prompt.md"):
            self.assertTrue((folder / name).is_file(), name)
        prompt = (folder / "prompt.md").read_text("utf-8")
        self.assertIn("只修改", prompt)
        self.assertIn("Every pixel outside the white area must stay exactly as it is", prompt)
        mask = np.asarray(Image.open(folder / "mask.png")) > 0
        self.assertTrue(mask[GRIP[1], GRIP[0]], "the hand mask is centred on the grip")
        self.assertLess(mask.sum(), 0.2 * 500 * 500)
        before = np.asarray(Image.open(self.frame).convert("RGBA"))
        # The model returned a whole figure in other colours (as image models do): only the mask may come back.
        r = self.json_cli("repair", "apply", PID, job["job"], "--candidate", str(self.recoloured("whole.png")))
        result = np.asarray(Image.open(self.job_dir(job["job"]) / "candidates" / r["candidate"] / "result.png").convert("RGBA"))
        self.assertTrue(np.array_equal(result[~mask], before[~mask]), "pixels outside the mask must be the frame's own")
        inside = mask & (before[..., 3] >= 128)
        self.assertTrue((result[inside] != before[inside]).any(), "the hand area took the candidate")
        self.assertEqual(r["impact"]["scope"]["outside"], 0)
        self.assertFalse([w for w in r["warnings"] if "范围外" in w])
        report = json.loads((self.job_dir(job["job"]) / "candidates" / r["candidate"] / "report.json").read_text("utf-8"))
        self.assertEqual(report["outside_mask_changed"], 0)
        self.assertEqual(report["regions_source"], "outline")  # no client: says the regions are an outline estimate
        self.assertTrue((self.work / r["board"]).is_file())
        self.assertEqual(sha(self.frame), sha(folder / "original.png"), "a candidate never writes the frame")

    def test_context_sized_candidate_goes_back_into_its_crop(self):
        job = self.prepare("--part", "手")
        folder = self.job_dir(job["job"])
        context = np.asarray(Image.open(folder / "context.png").convert("RGB")).copy()
        edit = np.asarray(Image.open(folder / "mask_context.png")) > 0
        figure = np.abs(context.astype(int) - 128).max(2) > 10
        context[edit & figure] = (250, 220, 40)          # the model repainted the hand, on the grey background
        context[~edit & figure] = (20, 200, 20)          # ... and (wrongly) everything else too
        path = self.base / "context_edit.png"
        Image.fromarray(context, "RGB").save(path)
        r = self.json_cli("repair", "apply", PID, job["job"], "--candidate", str(path))
        self.assertEqual(r["impact"]["scope"]["outside"], 0)
        mask = np.asarray(Image.open(folder / "mask.png")) > 0
        before = np.asarray(Image.open(self.frame).convert("RGBA"))
        result = np.asarray(Image.open(folder / "candidates" / r["candidate"] / "result.png").convert("RGBA"))
        self.assertTrue(np.array_equal(result[~mask], before[~mask]))
        y, x = GRIP[1], GRIP[0]
        self.assertGreater(int(result[y, x, 0]), 200, "the repainted colour came back at the hand")

    # ------------------------------------------------------------ level 3: whole frame, out-of-scope changes are flagged

    def test_whole_candidate_that_changes_the_head_is_flagged(self):
        job = self.prepare("--part", "手")
        # Same colour everywhere except a new head (the hair of the 赤燕 case): a redraw meant for the hand.
        arr = np.asarray(Image.open(self.frame).convert("RGBA")).copy()
        vis = arr[..., 3] >= 128
        top = np.nonzero(vis.any(1))[0].min()
        arr[top:top + 18][vis[top:top + 18]] = (250, 240, 60, 255)
        yy, xx = np.mgrid[0:500, 0:500]
        hand = ((xx - GRIP[0]) ** 2 + (yy - GRIP[1]) ** 2 <= 36) & vis
        arr[hand] = (10, 10, 10, 255)
        path = self.base / "redraw.png"
        Image.fromarray(arr, "RGBA").save(path)
        r = self.json_cli("repair", "apply", PID, job["job"], "--candidate", str(path), "--whole")
        self.assertEqual(r["level"], 3)
        out = [w for w in r["warnings"] if "范围外" in w]
        self.assertTrue(out, r["warnings"])
        self.assertIn("头", out[0])
        self.assertIn("头", "".join(r["impact"]["scope"]["outside_regions"]))
        self.assertIn("state", r["motion"])  # the motion rules ran (or said why they could not): never silently skipped
        refused = self.run_cli("repair", "adopt", PID, job["job"], r["candidate"], ok=False)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("告警", refused.stderr)
        self.assertEqual(sha(self.frame), sha(self.job_dir(job["job"]) / "original.png"))
        ok = self.json_cli("repair", "adopt", PID, job["job"], r["candidate"], "--accept-warnings", "测试：看过拼图，头部变化是故意的")
        self.assertEqual(ok["adopted"], r["candidate"])

    # ------------------------------------------------------------ approved actions are protected

    def test_approved_action_needs_explicit_permission_and_undo_restores_it(self):
        self.run_cli("pilot", PID, "set", "--clip", "待机", "--clip", "跑步")
        self.run_cli("pilot", PID, "approve")
        job = self.prepare("--part", "手")
        self.assertTrue(job["protection"]["protected"])
        r = self.json_cli("repair", "apply", PID, job["job"], "--candidate", str(self.moved("c.png")))
        self.assertEqual(r["warnings"], [])
        refused = self.run_cli("repair", "adopt", PID, job["job"], r["candidate"], ok=False)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("已经由玩家确认", refused.stderr)
        no_reason = self.run_cli("repair", "adopt", PID, job["job"], r["candidate"], "--allow-approved", ok=False)
        self.assertIn("--reason", no_reason.stderr)
        self.assertEqual(sha(self.frame), sha(self.job_dir(job["job"]) / "original.png"))
        done = self.json_cli("repair", "adopt", PID, job["job"], r["candidate"], "--allow-approved", "--reason", "玩家：只改第 10 帧的手")
        self.assertEqual(done["reapproval"], ["跑步"])
        production = json.loads((self.design / "production.json").read_text("utf-8"))
        self.assertIn("跑步", production.get("reapproval", {}))
        self.assertNotIn("跑步", production.get("approved_actions", {}))
        back = self.json_cli("repair", "undo", PID, job["job"])
        self.assertTrue(back["same_as_before"])
        self.assertEqual(sha(self.frame), sha(self.job_dir(job["job"]) / "original.png"))
        production = json.loads((self.design / "production.json").read_text("utf-8"))
        self.assertIn("跑步", production.get("approved_actions", {}))
        self.assertNotIn("跑步", production.get("reapproval") or {})
        self.assertTrue(back["approval"]["protected"], "the approved drawing is back, so it is protected again")

    # ------------------------------------------------------------ adopt / undo / rollback

    def test_adopt_then_undo_and_rollback_restore_the_pixels(self):
        original = sha(self.frame)
        job = self.prepare("--part", "手")
        r = self.json_cli("repair", "apply", PID, job["job"], "--candidate", str(self.moved("c.png")))
        done = self.json_cli("repair", "adopt", PID, job["job"], r["candidate"])
        self.assertTrue((self.work / "backups" / PID / done["snapshot"] / "manifest.json").is_file(), "snapshot before writing")
        self.assertEqual(sha(self.frame), sha(self.job_dir(job["job"]) / "candidates" / r["candidate"] / "result.png"))
        self.assertTrue(self.json_cli("repair", "undo", PID, job["job"])["same_as_before"])
        self.assertEqual(sha(self.frame), original)
        self.assertNotEqual(self.run_cli("repair", "undo", PID, job["job"], ok=False).returncode, 0)  # nothing left to undo
        # Adopt again, then something else changes the frame: undo refuses to throw that away silently.
        r2 = self.json_cli("repair", "apply", PID, job["job"], "--candidate", str(self.moved("d.png", 2, -3)))
        self.json_cli("repair", "adopt", PID, job["job"], r2["candidate"])
        Image.new("RGBA", (500, 500), (1, 2, 3, 255)).save(self.frame)
        self.assertNotEqual(self.run_cli("repair", "undo", PID, job["job"], ok=False).returncode, 0)
        rb = self.json_cli("repair", "rollback", PID, job["job"], "--force")
        self.assertTrue(rb["same_as_prepared"])
        self.assertEqual(sha(self.frame), original)
        kept = list((self.job_dir(job["job"]) / "adoptions").glob("*_replaced.png"))
        self.assertTrue(kept, "the overwritten picture is kept, not lost")

    def test_adopt_refuses_a_candidate_made_for_an_older_frame(self):
        job = self.prepare("--part", "手")
        r = self.json_cli("repair", "apply", PID, job["job"], "--candidate", str(self.recoloured("c.png")))
        Image.new("RGBA", (500, 500)).save(self.frame)
        refused = self.run_cli("repair", "adopt", PID, job["job"], r["candidate"], ok=False)
        self.assertIn("又改过", refused.stderr)

    # ------------------------------------------------------------ compare

    def test_two_candidates_are_compared_on_one_board(self):
        job = self.prepare("--part", "手")
        a = self.json_cli("repair", "apply", PID, job["job"], "--candidate", str(self.recoloured("a.png")))
        b = self.json_cli("repair", "apply", PID, job["job"], "--candidate", str(self.recoloured("b.png", head=(250, 240, 60, 255))),
                          "--whole")
        c = self.json_cli("repair", "compare", PID, job["job"])
        self.assertEqual([x["id"] for x in c["candidates"]], [a["candidate"], b["candidate"]])
        self.assertTrue((self.work / c["board"]).is_file())
        by = {x["id"]: x for x in c["candidates"]}
        self.assertEqual(by[a["candidate"]]["outside"], 0)
        self.assertGreater(by[b["candidate"]]["outside"], 0)
        listed = self.json_cli("repair", "list", PID)
        self.assertEqual(listed["jobs"][0]["candidates"], [a["candidate"], b["candidate"]])

    # ------------------------------------------------------------ level 1

    def test_shift_moves_without_changing_the_shape(self):
        r = self.json_cli("repair", "shift", PID, "--frame", str(SLOT + 1), "--dx", "3", "--dy", "-2")
        self.assertEqual(r["level"], 1)
        self.assertTrue(r["shift"]["shape_kept"])
        before = np.asarray(Image.open(self.frame).convert("RGBA"))
        result = np.asarray(Image.open(self.job_dir(r["job"]) / "candidates" / r["candidate"] / "result.png").convert("RGBA"))
        self.assertTrue(np.array_equal(np.roll(np.roll(before, -2, 0), 3, 1), result))
        self.assertEqual(r["shift"]["foot_vs_original_after"] - r["shift"]["foot_vs_original_before"], -2)
        self.assertTrue(r["grips"]["hands"], "the grip distance is reported")
        auto = self.json_cli("repair", "shift", PID, "--frame", str(SLOT + 1), "--auto")
        self.assertEqual(auto["shift"]["foot_vs_original_after"], 0)
        too_big = self.run_cli("repair", "shift", PID, "--frame", str(SLOT + 1), "--scale", "1.3", ok=False)
        self.assertIn("重画", too_big.stderr)

    # ------------------------------------------------------------ impact of any change

    def test_impact_against_a_snapshot_finds_every_changed_frame(self):
        snap = self.json_cli("snapshot", PID, "--label", "改之前")
        # "Only frame 10's hand" was asked; frame 10 was redrawn whole and frame 4 changed too.
        Image.open(self.recoloured("redraw.png", (200, 60, 60, 255), head=(250, 240, 60, 255))).save(self.frame)
        arr = np.asarray(Image.open(self.native / "0003.png").convert("RGBA")).copy()
        arr[arr[..., 3] >= 128] = (30, 30, 200, 255)
        Image.fromarray(arr, "RGBA").save(self.native / "0003.png")
        r = self.json_cli("repair", "impact", PID, "--snapshot", snap["name"], "--frame", str(SLOT + 1), "--part", "手")
        self.assertEqual(r["changed"], [4, SLOT + 1])
        self.assertEqual(r["unexpected"], [4])
        self.assertEqual(r["unchanged"], 10)
        frame = next(f for f in r["frames"] if f["frame"] == SLOT + 1)
        self.assertGreater(frame["impact"]["scope"]["outside"], 0)
        self.assertTrue(any("头" in w and "范围外" in w for w in frame["warnings"]), frame["warnings"])
        self.assertTrue(any("不在要改的范围" in w for w in r["warnings"]))
        self.assertTrue((self.work / r["board"]).is_file())

    def test_impact_names_approved_actions(self):
        self.run_cli("pilot", PID, "set", "--clip", "跑步")
        self.run_cli("pilot", PID, "approve")
        snap = self.json_cli("snapshot", PID, "--label", "确认后")
        Image.open(self.recoloured("x.png")).save(self.frame)
        r = self.json_cli("repair", "impact", PID, "--snapshot", snap["name"])
        self.assertEqual(r["approved_actions_affected"], ["跑步"])

    def test_part_without_a_place_asks_for_a_region_not_the_player(self):
        r = self.run_cli("repair", "prepare", PID, "--frame", str(SLOT + 1), "--part", "飘带", ok=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("--region", r.stderr)
        self.assertIn("Agent", r.stderr)
        ok = self.prepare("--region", "250,318,24,24")
        self.assertEqual(ok["scope_box"], [250, 318, 274, 342])


if __name__ == "__main__":
    unittest.main()
