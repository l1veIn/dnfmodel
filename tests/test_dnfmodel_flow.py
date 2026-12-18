"""The player's flow across sessions: one pilot record for status/resume/workbench, the pilot gate before the full set,
interview decisions that survive a new session, and turning a generated action sheet into frames.

No game client is needed: the project's original reference frames are synthetic figures written where `dnfmodel new` puts
the real ones. The sheet test images are synthetic too and stand only for "an image the session generated"; they test the
cutting, cleaning and placing, never art quality.
"""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import unittest

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dnfmodel import ROOT, Workspace  # noqa: E402

CLIPS = [("待机", 0, 3), ("叉腰待机", 4, 7), ("跑步", 8, 11), ("走路", 12, 19)]


def figure(height, width, color, lean=0):
    """A simple standing figure: head, body and two legs, feet at the bottom row."""
    im = Image.new("RGBA", (width + 20, height + 4))
    d = ImageDraw.Draw(im)
    cx = width // 2 + 10
    head = height // 7
    d.ellipse((cx - head + lean, 0, cx + head + lean, 2 * head), fill=color)
    d.rectangle((cx - width // 3 + lean // 2, 2 * head, cx + width // 3 + lean // 2, int(height * 0.6)), fill=color)
    d.rectangle((cx - width // 3, int(height * 0.6), cx - 2, height - 1), fill=color)
    d.rectangle((cx + 2, int(height * 0.6), cx + width // 3, height - 1), fill=color)
    return im


class Base(Workspace):

    def project(self, pid="flowchar", frames=20, drawn=()):
        self.run_cli("workspace")
        design = self.work / "design" / pid
        design.mkdir(parents=True, exist_ok=True)
        review = {str(i): {"grip": [262, 330]} for i in range(frames)}
        (design / "patch.json").write_text(json.dumps(dict(
            out=f"{pid}_v01", frames=frames, materials=f"{pid}_source", npk_stem=f"A_{pid}", version=1, **{"class": "fighter"},
            equipment="equipment", partial_review=True, review_frames=review,
            character=dict(name="流程角色", identity="短发女剑士，红色上衣")), ensure_ascii=False), "utf-8")
        (design / "clips.json").write_text(json.dumps(dict(clips=[dict(name=n, action=n, start=s, end=e) for n, s, e in CLIPS]),
                                                      ensure_ascii=False), "utf-8")
        ref = self.work / "materials" / f"{pid}_source" / "reference_composite" / "frames"
        ref.mkdir(parents=True)
        for k in range(frames):
            world = Image.new("RGBA", (500, 500))
            world.alpha_composite(figure(120, 50, (90, 90, 120, 255), lean=k % 4), (225, 380 - 120))
            world.save(ref / f"{k:04d}.png")
        native = self.work / "output" / f"{pid}_v01" / "native_frames"
        native.mkdir(parents=True)
        for k in drawn:
            world = Image.new("RGBA", (500, 500))
            world.alpha_composite(figure(118, 46, (200, 60, 60, 255)), (227, 262))
            world.save(native / f"{k:04d}.png")
        registry = self.work / "design" / "projects.json"
        data = json.loads(registry.read_text("utf-8"))
        entry = dict(id=pid, name="女格斗家改流程角色", character="流程角色", **{"class": "女格斗家"}, designs=[pid], current=pid,
                     npk=[f"A_{pid}"])
        old = next((p for p in data["projects"] if p["id"] == pid), None)
        if old:  # the interview registered it first, as `dnfmodel new` finds it
            old.pop("stage", None)
            old.update(entry)
        else:
            data["projects"].insert(0, entry)
        registry.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
        return design, native


class Flow(Base):

    # ------------------------------------------------------------ one pilot record

    def test_pilot_follows_what_was_drawn_and_what_was_chosen(self):
        self.project(drawn=list(range(4, 12)))  # 叉腰待机 + 跑步, not the plain 待机
        s = self.json_cli("status", "flowchar")
        self.assertEqual(s["pilot"]["actions"], ["叉腰待机", "跑步"])
        self.assertEqual((s["frames"]["pilot_drawn"], s["frames"]["pilot"]), (8, 8))
        pilot = next(m for m in s["modules"] if m["id"] == "pilot")
        self.assertEqual(pilot["status"], "done")
        self.assertEqual(s["frames"]["actions_complete"], 2)
        self.assertIn("确认", s["next"])  # pilot finished: ask the player to look, do not draw it again
        # An explicit choice wins and is the same record everywhere.
        self.run_cli("pilot", "flowchar", "set", "--clip", "待机", "--clip", "跑步", "--source", "agent")
        s = self.json_cli("status", "flowchar")
        self.assertEqual((s["frames"]["pilot_drawn"], s["frames"]["pilot"]), (4, 8))
        self.assertIn("画小样", s["next"])
        r = self.json_cli("resume", "flowchar")
        self.assertEqual(r["pilot"]["actions"], ["待机", "跑步"])
        self.assertTrue(r["pilot"]["recorded"])

    def test_workbench_dashboard_reads_the_same_pilot(self):
        self.project(drawn=list(range(4, 12)))
        data = json.loads((self.work / "design" / "flowchar" / "patch.json").read_text("utf-8"))
        data["partial_review"] = True
        (self.work / "design" / "flowchar" / "patch.json").write_text(json.dumps(data, ensure_ascii=False), "utf-8")
        code = ("import json, sys; sys.path.insert(0, sys.argv[1]); import progress; "
                "print(json.dumps(next(r for r in progress.stages('flowchar', []) if r['name'] == '常用动作小样'), ensure_ascii=False))")
        stage = lambda: json.loads(subprocess.run([sys.executable, "-X", "utf8", "-c", code, str(ROOT / "scripts" / "workbench")],
                                                  capture_output=True, text=True, encoding="utf-8", env=self.env, check=True).stdout)
        self.assertEqual(stage()["detail"], "小样 8/8 帧（叉腰待机、跑步），等玩家确认")
        self.run_cli("pilot", "flowchar", "approve")
        row = stage()
        self.assertEqual((row["status"], row["detail"]), ("done", "小样 8/8 帧（叉腰待机、跑步），玩家已确认"))

    def test_pilot_only_does_not_promise_an_export(self):
        self.run_cli("brief", "start", "flowchar", "--name", "流程角色", "--class", "女格斗家")
        self.project(drawn=list(range(4, 12)))
        self.run_cli("brief", "set", "flowchar", "scope.preset=quick", "scope.after_pilot=stop")
        self.run_cli("pilot", "flowchar", "set", "--clip", "叉腰待机", "--clip", "跑步")
        self.run_cli("pilot", "flowchar", "approve")
        s = self.json_cli("status", "flowchar")
        self.assertIn("只要小样", s["next"])
        self.assertIn("导出会被拒绝", s["next"])
        text = self.run_cli("status", "flowchar").stdout
        self.assertNotIn("下一步：下一步", text)

    def test_reference_image_comes_back_with_resume(self):
        design, _ = self.project()
        data = json.loads((design / "patch.json").read_text("utf-8"))
        data["character"]["reference_image"] = "design/flowchar/front.png"
        (design / "patch.json").write_text(json.dumps(data, ensure_ascii=False), "utf-8")
        Image.new("RGBA", (10, 10)).save(design / "front.png")
        r = self.json_cli("resume", "flowchar")
        self.assertEqual(r["references"], ["design/flowchar/front.png"])
        self.assertIn("参考图：design/flowchar/front.png", self.run_cli("resume", "flowchar").stdout)

    def test_approving_an_unfinished_pilot_is_refused(self):
        self.project(drawn=[4, 5])
        r = self.run_cli("pilot", "flowchar", "approve", ok=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("小样还缺", r.stderr)

    # ------------------------------------------------------------ the pilot gate and the player's conditions

    def test_pilot_then_full_is_kept_apart_from_pilot_only(self):
        self.run_cli("workspace")
        self.run_cli("brief", "start", "flowchar", "--name", "流程角色", "--class", "女格斗家")
        self.project(drawn=list(range(4, 12)))
        self.run_cli("brief", "set", "flowchar", "scope.preset=quick", "scope.after_pilot=full", "budget.paid=none",
                     "style.preset=dnf_pixel", "refs.kind=upload")
        self.run_cli("brief", "note", "flowchar", "先看两组，满意后做全套，不用额外收费服务")
        s = self.json_cli("status", "flowchar")
        by = {m["id"]: m for m in s["modules"]}
        self.assertEqual(by["full_motion"]["status"], "waiting")  # planned, not "skipped" and not started
        self.assertEqual(by["npk_export"]["status"], "waiting")
        self.assertEqual(s["pilot"]["after"], "full")
        # A new session (new process) sees the conditions, the source and the verbatim words.
        r = self.json_cli("resume", "流程角色")
        d = r["decisions"]
        self.assertEqual(d["after_pilot"]["value"], "full")
        self.assertEqual(d["paid"], dict(value="none", label="不用付费服务（推荐）", source="user"))
        self.assertEqual(d["target_class"]["source"], "user")
        self.assertIn("先看两组，满意后做全套，不用额外收费服务", [n["text"] for n in d["notes"]])
        # The player approves: the full set starts by itself because that was the condition.
        self.run_cli("pilot", "flowchar", "approve", "--note", "小样可以")
        s = self.json_cli("status", "flowchar")
        by = {m["id"]: m for m in s["modules"]}
        self.assertIn(by["full_motion"]["status"], ("todo", "in_progress"))  # no longer waiting
        self.assertIn("全部角色动作", s["next"])
        # "Only the pilot" stays different: nothing after the pilot is planned.
        self.run_cli("brief", "set", "flowchar", "scope.after_pilot=stop")
        s = self.json_cli("status", "flowchar")
        self.assertEqual({m["id"]: m for m in s["modules"]}["full_motion"]["status"], "skipped")

    def test_class_from_brief_start_reaches_the_project_list(self):
        self.run_cli("workspace")
        self.run_cli("brief", "start", "tsunade", "--name", "纲手", "--class", "女格斗家")
        rows = self.json_cli("projects")
        row = next(r for r in rows if r["id"] == "tsunade")
        self.assertEqual(row["cls"], "女格斗家")
        # An agent's later value never replaces what the player said.
        code = ("import sys; sys.argv=['x']; from dnfmodel import brief; "
                "brief.set_answers('tsunade', {'target.class': '女格斗家'}, 'agent', keep_user=True); "
                "print(brief.load('tsunade')['answers']['target.class']['source'])")
        import subprocess
        out = subprocess.run([sys.executable, "-X", "utf8", "-c", code], capture_output=True, text=True, encoding="utf-8",
                             env=dict(self.env, PYTHONPATH=str(Path(__file__).resolve().parents[1] / "scripts")), cwd=self.base)
        self.assertEqual(out.stdout.strip(), "user", out.stderr)

    def test_estimate_and_docs_agree_on_pilot_time(self):
        self.run_cli("workspace")
        self.run_cli("brief", "start", "flowchar", "--name", "流程角色", "--class", "女格斗家")
        self.project(drawn=[])
        self.run_cli("brief", "defaults", "flowchar")
        r = self.json_cli("estimate", "flowchar")
        if r["hours"]:  # needs the class's frame count, known from the table without a client
            lo, hi = r["hours"]
            self.assertGreaterEqual(lo, 0.3)
            self.assertLessEqual(hi, 1.5)

    def test_fixed_issue_points_to_the_frames_to_recheck(self):
        design, _ = self.project(drawn=list(range(4, 12)))
        log = design / "workbench" / "issues.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in [
            dict(op="open", issue=1, asset="character", unit="叉腰待机", frames=[5], marks=[], note="刀柄没握住", t="2026-12-17T21:00:00", by="user"),
            dict(op="fixed", issue=1, note="重画待机", t="2026-12-17T21:10:00", by="claude")]) + "\n", "utf-8")
        s = self.json_cli("resume", "flowchar")
        self.assertIn("#1 叉腰待机 第 6 帧", s["next"])
        self.assertEqual(s["review_issue_details"][0]["frames"], [6])


class Sheet(Base):
    """A generated sheet -> frames. Synthetic images stand in for the session's drawing."""

    def sheet(self, path, heights=(360, 360, 360, 360), cols=(0, 300, 700, 980), noise=True, fringe=True, background=None, touch=False):
        width = 1400
        im = Image.new("RGBA", (width, 520), background + (255,) if background else (0, 0, 0, 0))
        feet = []
        for k, (h, x) in enumerate(zip(heights, cols)):
            fig = figure(h, 140, (60, 90, 200, 255))
            if fringe and not background:
                halo = Image.new("RGBA", fig.size)
                halo.paste((255, 20, 40, 110), mask=fig.getchannel("A").point(lambda a: 255 if a else 0))
                big = Image.new("RGBA", (fig.width + 4, fig.height + 4))
                big.alpha_composite(halo, (0, 2))
                big.alpha_composite(halo, (4, 2))
                big.alpha_composite(fig, (2, 2))
                fig = big
            ox = x + (40 if not touch else 0)
            oy = 500 - fig.height
            im.alpha_composite(fig, (ox, oy))
            feet.append(oy + fig.height)
        if noise and not background:
            arr = np.array(im)
            rng = np.random.default_rng(1)
            empty = arr[..., 3] == 0
            speck = rng.random(empty.shape) < 0.02
            arr[empty & speck] = (255, 255, 255, 6)
            im = Image.fromarray(arr)
        im.save(path)
        return path

    def test_import_cleans_cuts_scales_and_grounds(self):
        _, native = self.project()
        self.run_cli("pilot", "flowchar", "set", "--clip", "叉腰待机", "--source", "agent")
        plan = self.json_cli("sheet", "plan", "flowchar")
        self.assertEqual(plan["slots"], [4, 5, 6, 7])
        for key in ("pose", "pose_plain", "key", "prompt"):
            self.assertTrue((self.work / plan[key]).is_file(), key)
        prompt = (self.work / plan["prompt"]).read_text("utf-8")
        self.assertIn("短发女剑士", prompt)
        self.assertIn("magenta dot", prompt)
        image = self.sheet(self.base / "生成 的表.png")
        r = self.json_cli("sheet", "import", "flowchar", str(image), "--batch", plan["batch"])
        self.assertEqual([f["slot"] for f in r["frames"]], [4, 5, 6, 7])
        self.assertGreater(r["sheet"]["noise_pixels_dropped"], 1000)
        self.assertGreater(r["sheet"]["fringe_pixels_dropped"], 100)
        for f in r["frames"]:
            self.assertLessEqual(abs(f["foot_delta"]), 1, f)
            self.assertAlmostEqual(f["height_vs_original"], 1.0, delta=0.05)
        for slot in (4, 5, 6, 7):
            a = np.asarray(Image.open(native / f"{slot:04d}.png").getchannel("A"))
            self.assertEqual(int(((a > 0) & (a < 255)).sum()), 0, "hard alpha, no faint noise")
            rgb = np.asarray(Image.open(native / f"{slot:04d}.png").convert("RGB"))[a > 0]
            self.assertLess(int(((rgb[:, 0] > 240) & (rgb[:, 1] < 40)).sum()), 5, "the red halo is gone")
        self.assertTrue(r["snapshot_before"])
        self.assertTrue((self.work / r["source_copy"]).is_file())
        self.assertTrue((self.work / r["check"]).is_file())
        c = self.json_cli("sheet", "check", "flowchar")
        # Measurements are clean; the only thing left is the hold, which nobody has looked at yet.
        self.assertEqual(c["grip_unverified"], c["flagged"])
        self.assertTrue(all(f["flags"] == ["握点没核对：导入时没给拳头位置，看检查图右侧的握点放大"] for f in c["frames"]))

    def test_later_batches_get_the_approved_frames_as_anchor(self):
        self.project(drawn=list(range(4, 12)))
        self.run_cli("pilot", "flowchar", "set", "--clip", "叉腰待机", "--clip", "跑步")
        self.assertIsNone(self.json_cli("sheet", "plan", "flowchar")["anchor"])
        self.run_cli("pilot", "flowchar", "approve")
        r = self.json_cli("sheet", "plan", "flowchar", "--clip", "走路", "--batch", "walk")
        self.assertEqual(r["slots"], list(range(12, 20)))
        self.assertTrue((self.work / r["anchor"]).is_file())
        self.assertIn("Image 3", (self.work / r["prompt"]).read_text("utf-8"))
        self.assertEqual(self.json_cli("pilot", "flowchar")["actions"], ["叉腰待机", "跑步"], "a later batch is not the pilot")

    def test_flat_background_and_reading_order(self):
        self.project()
        image = self.sheet(self.base / "gray.png", background=(128, 128, 128), noise=False, fringe=False)
        r = self.json_cli("sheet", "import", "flowchar", str(image), "--order", "8,9,10,11", "--batch", "run1")
        self.assertEqual(r["sheet"]["background"], "#808080")
        self.assertEqual([f["slot"] for f in r["frames"]], [8, 9, 10, 11])

    def test_odd_frame_height_is_flagged_not_forced(self):
        self.project()
        image = self.sheet(self.base / "odd.png", heights=(360, 360, 250, 360))
        r = self.json_cli("sheet", "import", "flowchar", str(image), "--order", "4,5,6,7", "--dry-run")
        self.assertEqual(r["flagged"], [7])
        self.assertFalse((self.work / "output" / "flowchar_v01" / "native_frames" / "0004.png").exists(), "dry run writes nothing")

    def test_wrong_count_explains_and_writes_nothing(self):
        self.project()
        image = self.sheet(self.base / "three.png", heights=(360, 360, 360), cols=(0, 400, 900))
        r = self.run_cli("sheet", "import", "flowchar", str(image), "--order", "4,5,6,7", ok=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("找到 3 个人物", r.stderr)
        self.assertTrue((self.work / "design" / "flowchar" / "sheets" / "pilot" / "segments.png").is_file())

    def test_approved_actions_are_protected(self):
        self.project(drawn=list(range(4, 12)))
        self.run_cli("pilot", "flowchar", "set", "--clip", "叉腰待机", "--clip", "跑步")
        self.run_cli("pilot", "flowchar", "approve")
        image = self.sheet(self.base / "redo.png")
        r = self.run_cli("sheet", "import", "flowchar", str(image), "--order", "4,5,6,7", ok=False)
        self.assertIn("已经由玩家确认", r.stderr)
        before = (self.work / "output" / "flowchar_v01" / "native_frames" / "0004.png").read_bytes()
        r = self.json_cli("sheet", "import", "flowchar", str(image), "--order", "4,5,6,7", "--replace-approved")
        self.assertNotEqual(before, (self.work / "output" / "flowchar_v01" / "native_frames" / "0004.png").read_bytes())
        # The approval was for the old drawing: the player looks again before anything else.
        self.assertEqual(r["reapproval_needed"], ["叉腰待机"])
        s = self.json_cli("status", "flowchar")
        self.assertIn("再看一遍", s["next"])
        self.assertIn("approve-action --clip 叉腰待机", s["next"])
        self.run_cli("pilot", "flowchar", "approve-action", "--clip", "叉腰待机")
        self.assertNotIn("再看一遍", self.json_cli("status", "flowchar")["next"])
        self.run_cli("sheet", "import", "flowchar", str(image), "--order", "4,5,6,7", ok=False)  # protected again

    def test_restore_brings_frames_back_but_keeps_sheets_and_approvals(self):
        _, native = self.project()
        first = self.sheet(self.base / "第一版.png")
        self.run_cli("sheet", "import", "flowchar", str(first), "--order", "4,5,6,7")
        snap = self.json_cli("snapshot", "flowchar", "--label", "满意版")["name"]
        kept = (native / "0004.png").read_bytes()
        self.run_cli("pilot", "flowchar", "set", "--clip", "叉腰待机")
        self.run_cli("pilot", "flowchar", "approve")
        second = self.sheet(self.base / "第二版.png", heights=(330, 330, 330, 330))
        self.run_cli("sheet", "import", "flowchar", str(second), "--order", "4,5,6,7", "--replace-approved")
        self.assertNotEqual(kept, (native / "0004.png").read_bytes())
        self.run_cli("restore", "flowchar", snap)
        self.assertEqual(kept, (native / "0004.png").read_bytes())
        sources = list((self.work / "design" / "flowchar" / "sheets" / "pilot" / "sources").glob("*.png"))
        self.assertEqual(len(sources), 2, "both generated sheets are kept")
        self.assertTrue(self.json_cli("pilot", "flowchar")["approved"], "the player's approval is a record, not part of the picture")

    def test_grip_anchor_puts_the_fist_on_the_grip(self):
        self.project()
        image = self.sheet(self.base / "grip.png", noise=False, fringe=False)
        # The agent looked at the sheet: the fist of the first figure is at (x, y) in image pixels.
        anchors = {"4": {"hand": [100, 330]}}
        r = self.json_cli("sheet", "import", "flowchar", str(image), "--order", "4,5,6,7", "--anchors", json.dumps(anchors), "--dry-run")
        f = r["frames"][0]
        self.assertEqual(f["align"], "grip")
        scale = f["scale"]
        x0, y0 = f["sheet_box"][:2]
        self.assertAlmostEqual(f["offset"][0] + (100 - x0) * scale, 262, delta=1)
        self.assertAlmostEqual(f["offset"][1] + (330 - y0) * scale, 330, delta=1)

    def test_frames_imported_without_a_fist_stay_unchecked_until_someone_looks(self):
        """grip-check cannot tell a fist from a scarf over the handle; silence must not read as 'held'."""
        self.project()
        self.run_cli("pilot", "flowchar", "set", "--clip", "叉腰待机")
        image = self.sheet(self.base / "grip.png", noise=False, fringe=False)
        r = self.json_cli("sheet", "import", "flowchar", str(image), "--order", "4,5,6,7", "--anchors", "4:100,330")
        self.assertEqual(r["grip_unverified"], [6, 7, 8], "frame 5 had a fist position; the others were only fitted")
        bad = self.run_cli("sheet", "import", "flowchar", str(image), "--order", "4,5,6,7", "--anchors", "4:100", "--dry-run", ok=False)
        self.assertIn("简写", bad.stderr)
        self.assertNotIn("Traceback", bad.stderr)
        s = self.json_cli("status", "flowchar")
        self.assertEqual(s["grip_unverified"], [6, 7, 8])
        self.assertIn("握持还没人核对", s["next"])
        self.assertIn("6、7、8", s["next"])
        weapon = next(m for m in s["modules"] if m["id"] == "weapon_fit")
        self.assertEqual(weapon["status"], "check")
        self.assertIn("握点没核对 3 帧", weapon["detail"])
        self.assertIn("握持没人核对：3 帧", self.run_cli("status", "flowchar").stdout, "shown even when the module is not chosen")
        c = self.json_cli("sheet", "check", "flowchar")
        self.assertEqual(c["grip_unverified"], [6, 7, 8])
        refused = self.run_cli("sheet", "check", "flowchar", "--slots", "5-7", "--grip-ok", ok=False)
        self.assertIn("看到了什么", refused.stderr)
        self.json_cli("sheet", "check", "flowchar", "--slots", "5-7", "--grip-ok", "--note", "检查图里三帧拳头都包住刀柄")
        s = self.json_cli("status", "flowchar")
        self.assertEqual(s["grip_unverified"], [])
        self.assertIn("确认", s["next"])
        self.assertNotIn("握持还没人核对", s["next"])
        # A new import replaces what was confirmed about the old drawing: frame 5 is placed differently now (no fist
        # position), so it is unchecked again; frames 6-8 come out byte for byte the same and keep the look (review2 #15).
        self.run_cli("sheet", "import", "flowchar", str(image), "--order", "4,5,6,7")
        self.assertEqual(self.json_cli("status", "flowchar")["grip_unverified"], [5])

    def test_check_flags_faint_noise_that_inflates_height(self):
        _, native = self.project(drawn=[4])
        arr = np.array(Image.open(native / "0004.png"))
        arr[40:60, 240:260] = (255, 255, 255, 5)  # matting dust far above the head
        Image.fromarray(arr).save(native / "0004.png")
        c = self.json_cli("sheet", "check", "flowchar")
        self.assertEqual(c["flagged"], [5])
        self.assertIn("会把轮廓高度量大", c["frames"][0]["flags"][0])


ACCEPT = Path(__file__).resolve().parents[1] / "output" / "accept-7c58f8c-2058"


@unittest.skipUnless((ACCEPT / "pilot.png").is_file(), "acceptance sheets are not part of the repository")
class RealSheet(Base):
    """The acceptance run's real generated sheet (松本乱菊 idle + run) through the generic importer."""

    def test_real_pilot_sheet(self):
        self.project(frames=246)
        clips = [("待机", 0, 8), ("叉腰待机", 9, 12), ("跑步", 151, 158)]
        (self.work / "design" / "flowchar" / "clips.json").write_text(
            json.dumps(dict(clips=[dict(name=n, action=n, start=s, end=e) for n, s, e in clips]), ensure_ascii=False), "utf-8")
        r = self.json_cli("sheet", "import", "flowchar", str(ACCEPT / "pilot.png"),
                          "--order", "9,10,11,12,151,152,153,154,155,156,157,158", "--dry-run")
        self.assertEqual(len(r["frames"]), 12)
        self.assertGreater(r["sheet"]["noise_pixels_dropped"], 50000)
