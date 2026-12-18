"""P0 audit after the second acceptance (55d81c9 repairs, 97ec72d part A): independent reproductions.

Each test names the acceptance item it reproduces. Synthetic fixtures (Base.project from test_dnfmodel_flow) stand only for
"frames and sheets the session produced": they test bookkeeping, cutting and placing, never art. The RealClient class reads
the local DNF client read-only and writes only into a temporary workspace; it is skipped on machines without a client.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dnfmodel import ROOT, Workspace  # noqa: E402,F401
from test_dnfmodel_flow import Base, figure  # noqa: E402

TWO = [[238, 330], [284, 330]]
GROUND = 380

# One distinct color per drawn figure, so every cut frame can be traced back to the figure it came from.
PALETTE = [(220, 40, 40), (40, 180, 40), (40, 60, 220), (220, 200, 30), (200, 40, 200), (30, 200, 200), (240, 130, 20),
           (120, 60, 20), (150, 150, 250), (20, 90, 60)]


def lying(height, width, color):
    return figure(height, width, color).rotate(90, expand=True)


def world_with(sprite, x, bottom):
    world = Image.new("RGBA", (500, 500))
    world.alpha_composite(sprite, (x, bottom - sprite.height))
    return world


def tint(image, color):
    """The same silhouette in one flat color."""
    alpha = image.getchannel("A")
    out = Image.new("RGBA", image.size, color + (255,))
    out.putalpha(alpha)
    return out


def dominant(path):
    """Mean color of the opaque pixels of a frame, or None for an empty frame."""
    arr = np.asarray(Image.open(path).convert("RGBA"))
    px = arr[arr[..., 3] >= 200][:, :3]
    if not len(px):
        return None
    return tuple(int(v) for v in px.mean(axis=0))


def nearest(color):
    return min(range(len(PALETTE)), key=lambda k: sum((a - b) ** 2 for a, b in zip(PALETTE[k], color)))


def bottom_of(path):
    box = Image.open(path).getchannel("A").point(lambda v: 255 if v >= 128 else 0).getbbox()
    return box[3] if box else None


class P0Base(Base):

    def patch_json(self, pid="flowchar"):
        path = self.work / "design" / pid / "patch.json"
        return path, json.loads(path.read_text("utf-8"))

    def set_review(self, review, pid="flowchar"):
        path, data = self.patch_json(pid)
        data["review_frames"] = review
        path.write_text(json.dumps(data, ensure_ascii=False), "utf-8")


# --------------------------------------------------------------------------- 1. grips: estimated vs checked, per hand

class EstimatedGrips(P0Base):
    """返修单 1/2：工具估计的两个握点，没人看过，不能在 status/导出里算作“没问题”。

    AGENTS.md 的直接绘制路径把帧直接写进 native_frames（不经过 sheet import）。复现：赤燕式双拳工程，12 帧小样的握点都是
    new_character 检测出来的两个点（grip_source=detected, estimated=true），帧直接写入，没人用 sheet check --grip-ok 确认任何一只手。
    """

    def test_directly_drawn_frames_with_estimated_two_grips_count_as_unverified(self):
        slots = list(range(4, 12))
        self.project(drawn=slots)
        review = {str(i): {"grip": [262, 330]} for i in range(20)}
        for s in slots:
            review[str(s)] = {"grip": TWO, "grip_source": "detected", "estimated": True}
        self.set_review(review)
        s = self.json_cli("status", "flowchar")
        self.assertEqual(sorted(s["grip_unverified"]), [k + 1 for k in slots],
                         "tool-estimated grips of drawn frames that nobody checked must be listed as unverified, hand by hand")

    def test_agent_checked_two_grips_on_directly_drawn_frames_still_need_each_hand(self):
        """A reference target says where the original holds; it does not say the drawing's fists are there."""
        slots = [4, 5]
        self.project(drawn=slots)
        review = {str(i): {"grip": [262, 330]} for i in range(20)}
        for s in slots:
            review[str(s)] = {"grip": TWO, "grip_source": "agent"}
        self.set_review(review)
        self.run_cli("sheet", "check", "flowchar", "--slots", "4", "--grip-ok", "--hand", "1", "--note", "前手看过")
        s = self.json_cli("status", "flowchar")
        self.assertIn(5, s["grip_unverified"], "hand 2 of frame 5 has not been looked at")


class GripReportStale(P0Base):
    """返修单 2：校验结果须绑定当前帧版本。grip-check 报告每行带 frame_sha；画面改动后 status 不能继续说“武器贴合：已完成”。"""

    def write_report(self, native, frames):
        rows = []
        for i in range(frames):
            sha = hashlib.sha1((native / f"{i:04d}.png").read_bytes()).hexdigest()[:16]
            rows.append(dict(frame=i + 1, slot=i, action="", origin="reference", points=[[262, 330]], equipment={}, frame_sha=sha))
        report = dict(project="flowchar", frames=frames, total=frames, comparisons=frames, anchors={"reference": frames},
                      flagged=[], manual=[], two_grips=[], missing=[], rows=rows, visual_review_required=True)
        for weapon in ("all", "equipment"):
            folder = self.work / "output" / "flowchar_v01" / "qa" / "grip" / weapon
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "report.json").write_text(json.dumps(report, ensure_ascii=False), "utf-8")

    def test_a_frame_changed_after_the_grip_check_reopens_weapon_fit(self):
        _, native = self.project(drawn=list(range(20)))
        self.write_report(native, 20)
        # The agent looked at every hold (frames placed straight into native_frames are "not checked" until then, D-2).
        self.run_cli("sheet", "check", "flowchar", "--slots", "0-19", "--grip-ok", "--note", "拳头包住握点")
        fit = lambda:next(m for m in self.json_cli("status", "flowchar")["modules"] if m["id"] == "weapon_fit")
        self.assertEqual(fit()["status"], "done", "precondition: a clean report of the current frames")
        world = Image.new("RGBA", (500, 500))
        world.alpha_composite(figure(140, 70, (10, 200, 10, 255)), (200, 240))  # a repair redraws frame 6
        world.save(native / "0005.png")
        self.assertNotEqual(fit()["status"], "done",
                            "the report checked other pixels for frame 6; weapon fit must be checked again")


# --------------------------------------------------------------------------- 3. sheet order: poses of different heights

class MixedPoseSheet(P0Base):
    """返修单 3：同一行混排站姿、倒地、蹲低和腾空，且帧号不连续。按 sheet plan 自己给的格子画（原创合成剪影，不用玩家图或原版素材），
    每张切出来的帧必须回到计划里那一格对应的帧号，腾空帧保持原版高度。"""

    SLOTS = [2, 5, 8, 12, 13, 14, 17, 19]

    def poses(self):
        ref = self.work / "materials" / "flowchar_source" / "reference_composite" / "frames"
        gray = (90, 90, 120, 255)
        kinds = {2: ("stand", None), 5: ("crouch", None), 8: ("air", 70), 12: ("lie", None), 13: ("air", 110),
                 14: ("stand", None), 17: ("lie", None), 19: ("crouch", None)}
        for slot, (kind, lift) in kinds.items():
            if kind == "stand":
                world = world_with(figure(120, 50, gray), 225, GROUND)
            elif kind == "crouch":
                world = world_with(figure(66, 56, gray), 222, GROUND)
            elif kind == "lie":
                world = world_with(lying(120, 50, gray), 190, GROUND)
            else:
                world = world_with(figure(110, 50, gray, lean=3), 225, GROUND - lift)
            world.save(ref / f"{slot:04d}.png")
        return kinds

    def draw_from_plan(self, batch, order=None):
        """Paint every planned cell with the original's silhouette in its own color (the 'image the session generated')."""
        record = json.loads((self.work / batch["folder"] / "batch.json").read_text("utf-8"))
        left, top, right, bottom = record["world_window"]
        zoom = record["zoom"]
        sheet = Image.new("RGBA", tuple(record["board"]), (128, 128, 128, 255))
        ref = self.work / "materials" / "flowchar_source" / "reference_composite" / "frames"
        colors = {}
        for k, cell in enumerate(record["cells"]):
            slot = cell["slot"] if order is None else order[k]
            crop = Image.open(ref / f"{slot:04d}.png").crop((left, top, right, bottom))
            crop = crop.resize((crop.width * zoom, crop.height * zoom), Image.Resampling.NEAREST)
            sheet.alpha_composite(tint(crop, PALETTE[k]), tuple(cell["cell"][:2]))
            colors[slot] = k
        path = self.base / f"{batch['batch']}.png"
        sheet.save(path)
        return path, colors

    def assert_mapping(self, colors, kinds):
        native = self.work / "output" / "flowchar_v01" / "native_frames"
        ref = self.work / "materials" / "flowchar_source" / "reference_composite" / "frames"
        for slot, k in colors.items():
            got = dominant(native / f"{slot:04d}.png")
            self.assertIsNotNone(got, f"frame {slot + 1} is empty")
            self.assertEqual(nearest(got), k, f"file {slot:04d} holds the figure drawn for another frame")
            orig, new = bottom_of(ref / f"{slot:04d}.png"), bottom_of(native / f"{slot:04d}.png")
            self.assertLessEqual(abs(orig - new), 6, f"file {slot:04d} ({kinds[slot][0]}): bottom {new}, original {orig}")

    def test_sheet_drawn_on_the_plan_maps_every_pose_to_its_frame(self):
        self.project()
        kinds = self.poses()
        plan = self.json_cli("sheet", "plan", "flowchar", "--slots", ",".join(map(str, self.SLOTS)), "--batch", "mix")
        self.assertEqual(sorted(plan["slots"]), self.SLOTS, "the plan may arrange the cells, but holds exactly these frames")
        image, colors = self.draw_from_plan(plan)
        r = self.json_cli("sheet", "import", "flowchar", str(image), "--batch", "mix")
        self.assertEqual(sorted(f["slot"] for f in r["frames"]), self.SLOTS)
        self.assert_mapping(colors, kinds)

    def test_explicit_order_of_scattered_frames_is_kept(self):
        """--order with frames out of sequence (like '25,26,27,28,48,29,30,31' in the acceptance)."""
        self.project()
        order = [17, 3, 9, 14]
        sheet = Image.new("RGBA", (1400, 520), (128, 128, 128, 255))
        for k, x in enumerate((40, 360, 700, 1020)):
            sheet.alpha_composite(figure(360, 140, PALETTE[k] + (255,)), (x, 500 - 364))
        path = self.base / "scatter.png"
        sheet.save(path)
        r = self.json_cli("sheet", "import", "flowchar", str(path), "--order", ",".join(map(str, order)))
        self.assertEqual([f["slot"] for f in r["frames"]], order)
        native = self.work / "output" / "flowchar_v01" / "native_frames"
        for k, slot in enumerate(order):
            self.assertEqual(nearest(dominant(native / f"{slot:04d}.png")), k, f"file {slot:04d}")
        self.assertEqual(sorted(p.name for p in native.glob("*.png")), [f"{s:04d}.png" for s in sorted(order)],
                         "no other file was written")


# --------------------------------------------------------------------------- 4. restore, freeze and go on

class FreezeAndRedraw(P0Base):
    """返修单 4 + 验收“只重画第 19 帧”：确认后的动作被冻结；玩家要求重画一帧时只动这一帧，其余帧逐字节不变，动作转待复核；
    快照回到确认时的画面后确认重新生效。全部在新进程（CLI 子进程）里完成。"""

    def sheet(self, name, color, count=4):
        im = Image.new("RGBA", (1400, 520))
        for x in (0, 300, 700, 980)[:count]:
            im.alpha_composite(figure(360, 140, color), (x + 40, 500 - 364))
        path = self.base / name
        im.save(path)
        return path

    def test_redraw_one_approved_frame_then_roll_back(self):
        _, native = self.project()
        self.run_cli("pilot", "flowchar", "set", "--clip", "叉腰待机", "--source", "agent")
        self.json_cli("sheet", "import", "flowchar", str(self.sheet("v1.png", (60, 90, 200, 255))), "--order", "4,5,6,7")
        self.run_cli("pilot", "flowchar", "approve", "--note", "小样可以")
        approved = self.json_cli("snapshot", "flowchar", "--label", "确认版")["name"]
        before = {p.name: p.read_bytes() for p in native.glob("*.png")}
        one = self.base / "one.png"
        im = Image.new("RGBA", (400, 520))
        im.alpha_composite(figure(360, 140, (200, 60, 60, 255)), (40, 500 - 364))
        im.save(one)
        refused = self.run_cli("sheet", "import", "flowchar", str(one), "--order", "6", ok=False)
        self.assertNotEqual(refused.returncode, 0, "an approved frame is protected")
        self.json_cli("sheet", "import", "flowchar", str(one), "--order", "6", "--replace-approved")
        after = {p.name: p.read_bytes() for p in native.glob("*.png")}
        self.assertEqual([n for n in before if before[n] != after.get(n)], ["0006.png"], "only the asked frame changed")
        s = self.json_cli("status", "flowchar")
        self.assertFalse(s["pilot"]["approved"], "the redrawn action waits for the player again")
        prod = json.loads((self.work / "design" / "flowchar" / "production.json").read_text("utf-8"))
        self.assertTrue(prod.get("approved_actions") or prod.get("reapproval"), "the history of the approval stays")
        self.run_cli("restore", "flowchar", approved)
        self.assertEqual({p.name: p.read_bytes() for p in native.glob("*.png")}, before)
        self.assertTrue(self.json_cli("status", "flowchar")["pilot"]["approved"],
                        "back on the approved pixels the approval counts again")
        # And the project goes on: another redraw after the rollback still works.
        self.json_cli("sheet", "import", "flowchar", str(one), "--order", "6", "--replace-approved")


# --------------------------------------------------------------------------- old projects

class OldProjects(P0Base):
    """旧工程兼容：design/projects.json 里只登记、没有设计目录的老项目（开发仓库的 fatfish 就是这样）。"""

    def registered_only(self):
        self.run_cli("workspace")
        registry = self.work / "design" / "projects.json"
        data = json.loads(registry.read_text("utf-8"))
        data["projects"].insert(0, dict(id="oldfish", name="女法师改大肥鱼（早期试验）", character="大肥鱼", **{"class": "女法师"},
                                        designs=[], npk=[]))
        registry.write_text(json.dumps(data, ensure_ascii=False), "utf-8")

    def test_every_read_only_command_answers_without_a_traceback(self):
        self.registered_only()
        for args in (["status", "oldfish"], ["resume", "oldfish"], ["pilot", "oldfish", "show"], ["issues", "oldfish"],
                     ["snapshots", "oldfish"], ["history", "oldfish"]):
            with self.subTest(args=args):
                r = self.run_cli(*args, ok=False)
                self.assertNotIn("Traceback", r.stderr + r.stdout, f"{args}: {r.stderr[-600:]}")

    def test_new_in_a_workspace_folder_that_does_not_exist_yet(self):
        """`dnfmodel --home <new folder> new ...` ran the child in a missing folder: exit 3 "目录名称无效"."""
        self.assertFalse(self.work.exists())
        r = self.run_cli("new", "freshid", "--role", "女格斗家", "--name", "新角色", ok=False)
        self.assertNotIn("目录名称无效", r.stdout + r.stderr)
        self.assertNotIn("directory name is invalid", (r.stdout + r.stderr).lower())
        self.assertTrue((self.work / "design" / "projects.json").is_file())

    def test_patch_without_a_command_prints_usage(self):
        """`dnfmodel patch <id>` / `patch.py --help` died with IndexError (seen from the unpacked 0.2.0 tarball)."""
        self.project()
        for args in (["patch", "flowchar"], ["patch", "flowchar", "--help"]):
            with self.subTest(args=args):
                r = self.run_cli(*args, ok=False)
                self.assertNotIn("Traceback", r.stderr)
                self.assertIn("grip-check", r.stdout + r.stderr)

    def test_finished_old_project_is_not_told_to_draw_the_pilot_again(self):
        """Doro / 小咕嘎 (174/174 frames, 9 NPKs, no visual bible): next said “完成角色设定（dnfmodel bible），再画小样”."""
        design, _ = self.project(drawn=list(range(20)))
        path, data = self.patch_json()
        data["character"] = dict(name="流程角色", identity="")
        path.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
        s = self.json_cli("status", "flowchar")
        self.assertNotIn("再画小样", s["next"], "all frames are drawn; the next step is not drawing the pilot")


# --------------------------------------------------------------------------- real client, read only

def _client():
    try:
        sys.path.insert(0, str(ROOT / "scripts"))
        from dnf_paths import resolve_game
        return resolve_game()
    except Exception:  # noqa: BLE001
        return None


CLIENT = _client()


@unittest.skipUnless(CLIENT and Path(str(CLIENT)).is_dir(), "no DNF client on this machine")
class RealClientTwoFists(Workspace):
    """返修单 1，真实客户端（只读）：新建女格斗家记下每个检测到的握点（一或两个），sheet plan 读到同样的点，
    Agent 登记的两点 [[236,324],[262,314]]（twogrips-patch.json 的写法）让 grip-check 跑完而不是 TypeError。
    画稿是把原版通道互换后的替身，只测数据链路，不代表画面。"""

    def setUp(self):
        super().setUp()
        self.env["DNF_IMAGEPACKS2"] = str(CLIENT)

    def test_new_plan_and_grip_check_read_two_fists(self):
        self.run_cli("new", "p0fist", "--role", "女格斗家", "--name", "双拳测试")
        data = json.loads((self.work / "design" / "p0fist" / "patch.json").read_text("utf-8"))
        idx = json.loads((self.work / "materials" / "p0fist_source" / "pilot" / "index.json").read_text("utf-8"))
        two = [s for s, v in data["review_frames"].items() if len(v.get("grip") or []) == 2 and isinstance(v["grip"][0], list)]
        self.assertGreater(len(two), 5, "more than the 5 single points of the acceptance run")
        for part in idx:
            for slot, hint in zip(part["slots"], part["grip_candidates"]):
                rec = data["review_frames"].get(str(slot), {})
                if hint:
                    self.assertEqual(rec.get("grip_source"), "detected")
                    self.assertTrue(rec.get("estimated"))
        plan = self.json_cli("sheet", "plan", "p0fist")
        cells = json.loads((self.work / plan["folder"] / "batch.json").read_text("utf-8"))["cells"]
        self.assertTrue(any(len(c["grips"]) == 2 for c in cells), "sheet plan reads both fists")
        self.json_cli("sheet", "targets", "p0fist", "--set", "0:236,324|262,314", "--slots", "0")
        ref = self.work / "materials" / "p0fist_source" / "reference_composite" / "frames"
        native = self.work / "output" / "p0fist_v01" / "native_frames"
        native.mkdir(parents=True, exist_ok=True)
        for slot in plan["slots"]:
            r, g, b, a = Image.open(ref / f"{slot:04d}.png").convert("RGBA").split()
            Image.merge("RGBA", (b, g, r, a)).save(native / f"{slot:04d}.png")
        run = self.run_cli("patch", "p0fist", "grip-check", ok=False)
        self.assertNotIn("Traceback", run.stderr)
        self.assertEqual(run.returncode, 0, run.stderr[-1500:])
        report = json.loads(next((self.work / "output" / "p0fist_v01" / "qa" / "grip").glob("*/report.json")).read_text("utf-8"))
        self.assertIn(1, report["two_grips"])
        row = next(r for r in report["rows"] if r["slot"] == 0)
        self.assertEqual(row["points"], [[236, 324], [262, 314]])
        self.assertEqual(row["origin"], "reference")


if __name__ == "__main__":
    unittest.main()
