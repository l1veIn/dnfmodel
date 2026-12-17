"""The workbench's plain player view over HTTP: button decisions, the scene kept with an issue, old issues, and the view
when the stage module is missing or broken.

Each test class starts the real workbench server (scripts/workbench/server.py, its Handler and routes) in its own process,
on a free port, in an isolated workspace with a synthetic project. Only the per-design frame worker is replaced by a fixed
listing of two actions, because it needs a DNF client and drawn reference frames; nothing here touches the game folder,
the user's workspace or a running workbench.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
import unittest
import urllib.error
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
WORKBENCH = ROOT / "scripts" / "workbench"
DESIGN_ID = "wbtest"

PROBE = textwrap.dedent(r'''
    import json, sys, types
    from http.server import ThreadingHTTPServer
    root, mode = sys.argv[1], sys.argv[2]
    sys.path[:0] = [root + "/scripts/workbench", root + "/scripts"]
    if mode == "nostage":
        sys.modules["dnfmodel.stage"] = None          # import fails, as in a runtime without stage.py
    elif mode == "brokenstage":
        fake = types.ModuleType("dnfmodel.stage")
        def summary(design, data=None):
            raise NameError("name '_half_written' is not defined")
        fake.summary = summary
        sys.modules["dnfmodel.stage"] = fake
    elif mode == "fakestage":
        fake = types.ModuleType("dnfmodel.stage")
        def summary(design, data=None):
            return dict(phase="phase1a", phase_text="第一步：小样（待机和跑步）", counts=dict(groups=2, drawn=2, machine=1, agent=0, player=0),
                        waiting=[dict(kind="approve_pilot", blocking=True, actions=["休闲待机", "奔跑"], text="小样画好了，请玩家确认。")],
                        repairs=dict(open=[], escalated=[dict(key="k", action="奔跑", frames=[6, 7], frames_text="6–7", attempts=2)]),
                        next="等玩家确认小样。", groups=[])
        fake.summary = summary
        sys.modules["dnfmodel.stage"] = fake
    import server
    LISTING = json.loads(sys.argv[3])
    server.units = lambda ident, refresh=False: json.loads(json.dumps(LISTING))   # the frame worker needs a DNF client
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    print(httpd.server_address[1], flush=True)
    httpd.serve_forever()
''')

OPTIONS = [dict(id="boxglove", label="拳套", layers=["bglove0000b", "bglove0000c"]),
           dict(id="tonfa", label="东方棍", layers=["tonfa0000b", "tonfa0000c"])]


def unit(name, frames, version):
    meta = [dict(i=f, delay_ms=100) for f in frames]
    return dict(id=name, label=name, group="", box=[200, 200, 300, 400], frames=frames, meta=meta, version=version,
                reference_version="ref", player="sprite", motion=dict(tier="core", label="常用动作", hint="", holds=[]),
                atlas=dict(cols=4, cw=100, ch=200, width=400, height=200))


LISTING = [dict(id="character", label="人物动作", kind="character", weapon="原版装备", weapon_options=OPTIONS,
                weapon_default="boxglove", preview_signature="sig", weapon_note="仅供比对",
                units=[unit("休闲待机", [0, 1, 2, 3], "pilot-aaa"), unit("奔跑", [4, 5, 6, 7], "pilot-bbb")])]

# The format the workbench wrote before scenes were kept (copied from an acceptance project): no context, no frames_sha.
OLD_ISSUES = [
    {"t": "2026-12-18 00:42:44", "op": "open", "by": "user", "note": "第 6 帧换成东方棍，前手比握柄高。", "asset": "character",
     "unit": "奔跑", "frames_version": "pilot-old", "frames": [5], "marks": [{"frame": 5, "x": 274, "y": 318, "r": 5}], "issue": 1},
    {"t": "2026-12-18 00:45:00", "op": "fixed", "by": "codex", "issue": 1, "note": "只重画第 6 帧。", "frames_version": "pilot-bbb"},
]


def make_workspace(work):
    from PIL import Image
    design = work / "design" / DESIGN_ID
    (design / "workbench").mkdir(parents=True)
    (work / "design" / "projects.json").write_text(json.dumps(dict(projects=[dict(
        id="wbproj", name="女格斗家改测试", designs=[DESIGN_ID], current=DESIGN_ID, npk=["A_wbtest"])]), ensure_ascii=False), "utf-8")
    (design / "patch.json").write_text(json.dumps(dict(title="测试 · 工作台", version=1, frames=8, out="wbtest_v01",
                                                       npk_stem="A_wbtest", materials="wbtest_source", equipment="equipment",
                                                       **{"class": "fighter"}), ensure_ascii=False), "utf-8")
    (design / "production.json").write_text(json.dumps(dict(schema=1, pilot=dict(actions=["休闲待机", "奔跑"],
                                                                                   slots=list(range(8)), source="agent")),
                                                       ensure_ascii=False), "utf-8")
    (design / "clips.json").write_text(json.dumps([dict(name="休闲待机", start=0, end=3), dict(name="奔跑", start=4, end=7)],
                                                  ensure_ascii=False), "utf-8")
    native = work / "output" / "wbtest_v01" / "native_frames"
    native.mkdir(parents=True)
    for k in range(8):
        Image.new("RGBA", (500, 500), (30 * k, 50, 50, 255)).save(native / f"{k:04d}.png")
    grip = work / "output" / "wbtest_v01" / "qa" / "grip" / "all"
    grip.mkdir(parents=True)
    (grip / "report.json").write_text(json.dumps(dict(frames=8, total=16, flagged=[{"frame": 5}], manual=[1, 2], missing=[])), "utf-8")
    return design, native


def sha16(path):
    return hashlib.sha1(Path(path).read_bytes()).hexdigest()[:16]


class ServerCase(unittest.TestCase):
    MODE = "normal"

    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="dnfmodel 工作台 玩家 ")
        cls.base = Path(cls.temp.name)
        cls.work = cls.base / "玩家 工作区"
        cls.design, cls.native = make_workspace(cls.work)
        cls.env = {k: v for k, v in os.environ.items() if k not in ("DNFMODEL_HOME", "PATCH_ID", "DNF_IMAGEPACKS2", "PYTHONPATH")}
        cls.env.update(DNFMODEL_HOME=str(cls.work), DNFMODEL_STATE=str(cls.base / "state"), PYTHONUTF8="1",
                       DNF_IMAGEPACKS2=str(cls.base / "没有游戏" / "ImagePacks2"))
        cls.write_before_start()
        probe = cls.base / "probe.py"
        probe.write_text(PROBE, "utf-8")
        cls.proc = subprocess.Popen([sys.executable, "-X", "utf8", str(probe), str(ROOT), cls.MODE, json.dumps(LISTING, ensure_ascii=False)],
                                    env=cls.env, cwd=cls.base, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
        line = cls.proc.stdout.readline().strip()
        if not line.isdigit():
            cls.proc.kill()
            raise RuntimeError("server did not start: " + line + cls.proc.stderr.read())
        cls.url = f"http://127.0.0.1:{line}"

    @classmethod
    def write_before_start(cls):
        pass

    @classmethod
    def tearDownClass(cls):
        cls.proc.kill()
        cls.proc.wait(10)
        cls.proc.stdout.close()
        cls.proc.stderr.close()
        cls.temp.cleanup()

    def get(self, path):
        with urllib.request.urlopen(self.url + path, timeout=60) as r:
            return r.status, r.read(), r.headers.get("Content-Type")

    def get_json(self, path):
        return json.loads(self.get(path)[1])

    def post(self, path, payload):
        request = urllib.request.Request(self.url + path, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                                         headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=60) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as error:
            with error:
                return error.code, json.loads(error.read())

    def cli(self, script, *args):
        r = subprocess.run([sys.executable, "-X", "utf8", str(WORKBENCH / script), *args], capture_output=True, text=True,
                           encoding="utf-8", env=self.env, cwd=self.base, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def log(self, name):
        path = self.design / "workbench" / name
        return [json.loads(line) for line in path.read_text("utf-8").splitlines() if line.strip()] if path.exists() else []


class DecisionTests(ServerCase):
    def test_1_page_and_scripts_are_served(self):
        _, page, _ = self.get("/review")
        self.assertIn(b"/static/simple.js", page)
        self.assertIn(b'id="modeSwitch"', page)
        status, script, kind = self.get("/static/simple.js")
        self.assertEqual(status, 200)
        self.assertIn("javascript", kind)

    def test_2_button_is_recorded_not_acted_on(self):
        before = sorted(p.name for p in self.native.iterdir())
        status, body = self.post(f"/api/p/{DESIGN_ID}/decision", dict(button="pilot_continue", note="都挺好",
                                                                     context=dict(mode="simple", weapon="boxglove", weapon_label="拳套")))
        self.assertEqual(status, 200, body)
        self.assertEqual(body["message"], "已记录你的决定，等待 Agent 读取。")
        d = body["decision"]
        self.assertEqual((d["button"], d["label"], d["stage"], d["project"], d["design"], d["by"]),
                         ("pilot_continue", "满意，继续全套", "pilot", "wbproj", DESIGN_ID, "user"))
        self.assertTrue(d["t"])
        # An approval is about pixels: every pilot frame's fingerprint, the same sha dnfmodel plan uses.
        self.assertEqual(d["frames_sha"], {str(k): sha16(self.native / f"{k:04d}.png") for k in range(8)})
        self.assertEqual(d["context"]["weapon_label"], "拳套")
        stored = [e for e in self.log("decisions.jsonl") if e["op"] == "decide"]
        self.assertEqual(stored[-1]["id"], d["id"])
        # Nothing was produced or approved by the button itself.
        self.assertEqual(sorted(p.name for p in self.native.iterdir()), before)
        self.assertNotIn("pilot_approved", json.loads((self.design / "production.json").read_text("utf-8")))
        pending = self.get_json(f"/api/p/{DESIGN_ID}/decisions")["decisions"]
        self.assertEqual([x["status"] for x in pending if x["id"] == d["id"]], ["pending"])
        overview = self.get_json(f"/api/p/{DESIGN_ID}/player")
        self.assertIn(d["id"], [x["id"] for x in overview["decisions"]["pending"]])

        # The agent's side: the issue list carries the waiting decisions; ack marks one as read.
        listing = self.cli("issues.py", DESIGN_ID, "list")
        self.assertIn("满意，继续全套", listing)
        self.assertIn("等待 Agent 读取", listing)
        text = self.cli("player.py", DESIGN_ID, "decisions")
        self.assertIn(f"决定 #{d['id']}", text)
        self.cli("player.py", DESIGN_ID, "ack", str(d["id"]), "已记录小样确认，开始画全套")
        after = self.get_json(f"/api/p/{DESIGN_ID}/decisions?all=1")["decisions"]
        done = next(x for x in after if x["id"] == d["id"])
        self.assertEqual(done["status"], "read")
        self.assertEqual(done["ack"]["note"], "已记录小样确认，开始画全套")
        self.assertNotIn(d["id"], [x["id"] for x in self.get_json(f"/api/p/{DESIGN_ID}/decisions")["decisions"]])

    def test_3_bad_buttons_write_nothing(self):
        count = len(self.log("decisions.jsonl"))
        for payload in (dict(button="start_production"), dict(button="pilot_continue", unit="不存在"),
                        dict(button="pilot_continue", unit="奔跑", asset="character", frame=0),
                        dict(button="pilot_restyle", note=123), dict(button="pilot_continue", context=dict(zoom="2")),
                        dict(button="full_export", issue_draft=dict(note="x"))):
            status, body = self.post(f"/api/p/{DESIGN_ID}/decision", payload)
            self.assertEqual(status, 400, (payload, body))
        self.assertEqual(len(self.log("decisions.jsonl")), count)

    def test_4_change_keeps_the_whole_scene(self):
        context = dict(mode="simple", stage="pilot", frame=5, k=1, weapon="tonfa", weapon_label="东方棍",
                       weapon_layers=["tonfa0000b", "tonfa0000c"], layers=dict(weapon=True, front=False), view="side",
                       zoom=2, fps=10, speed_text="参考节奏", backdrop="#56617a", playing=False, grip_focus=False)
        draft = dict(asset="character", unit="奔跑", frames=[5], note="这里露了",
                     marks=[dict(frame=5, x=274, y=318, r=10, w=24, h=16)])
        status, body = self.post(f"/api/p/{DESIGN_ID}/decision", dict(button="pilot_change", asset="character", unit="奔跑", frame=5,
                                                                     note="这里露了", issue_draft=draft, context=context))
        self.assertEqual(status, 200, body)
        number = body["issue"]["issue"]
        self.assertEqual(body["decision"]["issue"], number)
        opened = next(e for e in self.log("issues.jsonl") if e["op"] == "open" and e["issue"] == number)
        self.assertEqual(opened["context"], context)
        self.assertEqual(opened["frames_version"], "pilot-bbb")
        self.assertEqual(opened["frames_sha"], {"5": sha16(self.native / "0005.png")})
        self.assertEqual(opened["marks"], [dict(frame=5, x=274, y=318, r=10, w=24, h=16)])
        self.assertEqual((opened["unit"], opened["frames"], opened["note"]), ("奔跑", [5], "这里露了"))
        state = self.get_json(f"/api/p/{DESIGN_ID}/state")
        issue = next(i for i in state["issues"] if i["issue"] == number)
        self.assertEqual(issue["context"]["weapon"], "tonfa")
        # The reproduction link names project, action, frame, weapon, layers and view.
        link = self.get_json(f"/api/p/{DESIGN_ID}/player")
        listing = self.cli("issues.py", DESIGN_ID, "list")
        self.assertIn("装备 东方棍（tonfa0000b、tonfa0000c）", listing)
        self.assertIn("图层 装备层开，前景试验关", listing)
        repro = next(line for line in listing.splitlines() if f"issue={number}" in line).split("复现：", 1)[1]
        query = dict(urllib.parse.parse_qsl(repro.split("#", 1)[1]))
        self.assertEqual(query, dict(p=DESIGN_ID, a="character", u="奔跑", f="5", w="tonfa", wo="1", ft="0", view="side", fps="10",
                                     bd="#56617a", issue=str(number), mode="pro"))
        self.assertEqual(link["issues"]["open"], 1)

    def test_5_professional_view_issue_with_scene_and_without(self):
        status, body = self.post(f"/api/p/{DESIGN_ID}/event", dict(op="open", asset="character", unit="休闲待机", frames=[2],
                                                                  marks=[], note="只提一句",
                                                                  context=dict(mode="pro", frame=2, weapon="boxglove", view="overlay")))
        self.assertEqual(status, 200, body)
        self.assertEqual(body["event"]["context"]["view"], "overlay")
        self.assertIn("2", body["event"]["frames_sha"])
        # A page from before this change sends no context: still accepted, stored without one.
        status, body = self.post(f"/api/p/{DESIGN_ID}/event", dict(op="open", asset="character", unit="休闲待机", frames=[1], marks=[], note="旧页面"))
        self.assertEqual(status, 200, body)
        self.assertNotIn("context", body["event"])
        status, body = self.post(f"/api/p/{DESIGN_ID}/event", dict(op="open", asset="character", unit="休闲待机", frames=[1], note="x",
                                                                  context=dict(frame=7)))
        self.assertEqual(status, 400, "a context frame outside the action is refused")


class OldIssueTests(ServerCase):
    @classmethod
    def write_before_start(cls):
        path = cls.design / "workbench" / "issues.jsonl"
        path.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in OLD_ISSUES), "utf-8")
        repair = cls.design / "repair" / "1"
        (repair / "before").mkdir(parents=True)
        (repair / "after").mkdir()
        from PIL import Image
        Image.new("RGBA", (20, 20), (255, 0, 0, 255)).save(repair / "before" / "0005.png")
        Image.new("RGBA", (20, 20), (0, 255, 0, 255)).save(repair / "after" / "0005.png")
        (repair / "candidate.json").write_text(json.dumps(dict(issue=1, slots=[5], region=[260, 300, 290, 330], status="candidate")), "utf-8")

    def test_old_issue_is_still_read_and_reviewable(self):
        state = self.get_json(f"/api/p/{DESIGN_ID}/state")
        issue = state["issues"][0]
        self.assertEqual((issue["issue"], issue["status"], issue["frames"]), (1, "fixed", [5]))
        self.assertNotIn("context", issue)
        overview = self.get_json(f"/api/p/{DESIGN_ID}/player")
        self.assertEqual(overview["stage"], "repair", "a fixed issue waits for the player")
        fixed = overview["fixed_issues"][0]
        self.assertIsNone(fixed["context"])
        self.assertEqual(fixed["fixed_note"], "只重画第 6 帧。")
        self.assertIn("f=5", fixed["repro"])
        self.assertIn("issue=1", fixed["repro"])
        listing = self.cli("issues.py", DESIGN_ID, "list")
        self.assertIn("#1 [已修待复核]", listing)
        self.assertNotIn("现场：", listing, "no scene invented for an old issue")

    def test_repair_candidates_and_buttons(self):
        overview = self.get_json(f"/api/p/{DESIGN_ID}/player")
        repair = overview["repairs"][0]
        self.assertEqual((repair["id"], repair["issue"]), ("1", 1))
        self.assertEqual(repair["files"]["before"], ["1/before/0005.png"])
        self.assertEqual(repair["files"]["after"], ["1/after/0005.png"])
        self.assertEqual(repair["manifest"]["region"], [260, 300, 290, 330])
        status, png, kind = self.get(f"/api/p/{DESIGN_ID}/repair-file?path=" + urllib.parse.quote("1/before/0005.png"))
        self.assertEqual((status, kind), (200, "image/png"))
        self.assertTrue(png.startswith(b"\x89PNG"))
        for bad in ("../patch.json", "1/../../patch.json", "1/candidate.json"):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.get(f"/api/p/{DESIGN_ID}/repair-file?path=" + urllib.parse.quote(bad))
            self.assertEqual(caught.exception.code, 404)
            caught.exception.close()
        # "还是上一个好" only records; the issue stays fixed-awaiting-review for the agent to restore.
        status, body = self.post(f"/api/p/{DESIGN_ID}/decision", dict(button="repair_previous", issue=1, repair="1",
                                                                     asset="character", unit="奔跑", frame=5))
        self.assertEqual(status, 200, body)
        self.assertNotIn("issue_op", body["decision"])
        self.assertEqual(self.get_json(f"/api/p/{DESIGN_ID}/state")["issues"][0]["status"], "fixed")
        # "这次可以了" is the player's verdict on the issue as well as a decision.
        status, body = self.post(f"/api/p/{DESIGN_ID}/decision", dict(button="repair_accept", issue=1, repair="1"))
        self.assertEqual(status, 200, body)
        self.assertEqual(body["decision"]["issue_op"], "verify")
        self.assertEqual(body["state"]["issues"][0]["status"], "verified")
        status, body = self.post(f"/api/p/{DESIGN_ID}/decision", dict(button="repair_more", issue=1, note="手再往下一点"))
        self.assertEqual(body["decision"]["issue_op"], "reopen")
        self.assertEqual(body["state"]["issues"][0]["status"], "open")
        status, body = self.post(f"/api/p/{DESIGN_ID}/decision", dict(button="repair_accept", issue=99))
        self.assertEqual(status, 400)


class NoStageModuleTests(ServerCase):
    MODE = "nostage"

    def test_plain_view_degrades(self):
        status, body, _ = self.get(f"/api/p/{DESIGN_ID}/player")
        self.assertEqual(status, 200)
        overview = json.loads(body)
        stage = overview["checks"]["stage"]
        self.assertFalse(stage["available"])
        self.assertEqual(stage["message"], "检查状态暂不可用")
        self.assertEqual(overview["stage"], "pilot", "without the stage module the files decide: an unapproved pilot")
        self.assertEqual(overview["checks"]["motion"]["state"], "missing")
        grip = overview["checks"]["grip"]["reports"][0]
        self.assertEqual((grip["weapon"], grip["flagged"], grip["manual"]), ("all", 1, 2))
        status, body = self.post(f"/api/p/{DESIGN_ID}/decision", dict(button="pilot_restyle", note="更像水彩"))
        self.assertEqual(status, 200, body)


class BrokenStageModuleTests(ServerCase):
    MODE = "brokenstage"

    def test_a_failing_stage_module_degrades(self):
        stage = self.get_json(f"/api/p/{DESIGN_ID}/player")["checks"]["stage"]
        self.assertEqual((stage["available"], stage["message"]), (False, "检查状态暂不可用"))
        self.assertIn("NameError", stage["detail"])


class StageModuleTests(ServerCase):
    MODE = "fakestage"

    def test_stage_summary_is_shown(self):
        overview = self.get_json(f"/api/p/{DESIGN_ID}/player")
        stage = overview["checks"]["stage"]
        self.assertTrue(stage["available"])
        self.assertEqual((stage["phase"], stage["stage"]), ("phase1a", "第一步：小样（待机和跑步）"))
        self.assertEqual(stage["counts"]["groups"], 2)
        self.assertEqual(overview["stage"], "pilot")
        texts = [q["text"] for q in overview["questions"]]
        self.assertIn("小样画好了，请玩家确认。", texts)
        escalated = next(q for q in overview["questions"] if q.get("what") == "repair")
        self.assertEqual((escalated["unit"], escalated["frame"]), ("奔跑", 5), "stage repairs count frames from 1")


if __name__ == "__main__":
    unittest.main()
