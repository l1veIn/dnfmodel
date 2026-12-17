"""Regression tests for the first developer review (output/night-2026-12-18/agents/review1-dev.md), one test per finding.

All fixtures are synthetic (tests/test_dnfmodel_flow.Base): figures written where `dnfmodel new` puts the original
reference frames, "drawings" that are recoloured figures, grip reports in kit/grip_check.py's format written by the test,
and no game client or paid service anywhere. They test the bookkeeping the review found wrong, never art quality.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import textwrap
import time
import unittest

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dnfmodel import ROOT  # noqa: E402
from test_dnfmodel_flow import Base, figure  # noqa: E402

SCRIPTS = ROOT / "scripts"
PID = "flowchar"
PHASE_FINAL = "全部画完并自查过，等玩家看全套"


def sha16(path):
    return hashlib.sha1(Path(path).read_bytes()).hexdigest()[:16]


class Review1(Base):

    # ------------------------------------------------------------ helpers

    def py(self, code, ok=True):
        """Run Python in the test workspace (environment set before dnfmodel_env is imported); returns the last JSON line."""
        head = "import sys, json\nsys.path[:0] = [sys.argv[1], sys.argv[1] + '/workbench']\n"
        r = subprocess.run([sys.executable, "-X", "utf8", "-c", head + textwrap.dedent(code), str(SCRIPTS)], capture_output=True,
                           text=True, encoding="utf-8", env=self.env, cwd=self.base, timeout=600)
        if not ok:
            return r
        if r.returncode:
            self.fail(f"python -> {r.returncode}\n{r.stdout}\n{r.stderr}")
        lines = [line for line in r.stdout.strip().splitlines() if line.strip()]
        return json.loads(lines[-1]) if lines else None

    def recolour(self, native, slots, colour, shift=0):
        """Another drawing of the same pose: the frame's figure in another colour (shift moves a stripe to vary pixels)."""
        for s in slots:
            im = Image.open(native / f"{s:04d}.png").convert("RGBA")
            alpha = im.getchannel("A")
            new = Image.new("RGBA", im.size, colour + (255,))
            new.putalpha(alpha)
            if shift:
                ImageDraw.Draw(new).rectangle((240 + shift, 300, 244 + shift, 304), fill=(colour[0], 255 - colour[1], 30, 255))
                new.putalpha(alpha)
            new.save(native / f"{s:04d}.png")

    def report(self, design):
        return json.loads((design / "motion" / "report.json").read_text("utf-8"))

    # ------------------------------------------------------------ 1. no clips.json

    def test_01_no_action_groups_is_never_called_checked(self):
        design, native = self.project(frames=6, drawn=range(6))
        (design / "clips.json").unlink()
        s = self.json_cli("stage", PID)
        self.assertNotIn(s["phase"], ("final", "done"))
        self.assertTrue(s.get("no_clips"))
        self.assertTrue(any("没有动作分段" in g for g in s["gaps"]), s["gaps"])
        self.assertIn("没有动作分段", s["next"])
        self.assertNotIn("final_review", [w["kind"] for w in s["waiting"]])
        text = self.run_cli("stage", PID).stdout
        self.assertNotIn(PHASE_FINAL, text)
        self.assertIn("阶段：没有动作分段，无法检查", text)
        status = self.json_cli("status", PID)
        self.assertIn("没有动作分段", status["next"])
        self.assertNotIn(PHASE_FINAL, self.run_cli("status", PID).stdout)
        manifest = self.py("""
            from dnfmodel import export, common
            print(json.dumps(export.stage_manifest('flowchar', common.patch_data('flowchar')), ensure_ascii=False))
        """)
        self.assertTrue(manifest["no_clips"])
        self.assertNotIn(manifest["phase"], ("final", "done"))
        self.assertTrue(any("没有动作分段" in n for n in manifest["notes"]))

    # ------------------------------------------------------------ 2. workbench pixel edits

    def test_02_workbench_pixel_edits_are_part_of_the_frame_fingerprint(self):
        self.project(drawn=range(20))
        self.run_cli("motion", PID, "--json")
        self.run_cli("pilot", PID, "approve-action", "--clip", "走路")
        out = self.py("""
            from PIL import Image
            from dnfmodel import plan, motion, common
            from workbench.frame_edit import FrameEditor
            import player
            native = common.out_dir('flowchar') / 'native_frames'
            def grab():
                return dict(sha=plan.frame_sha('flowchar', None, 14), player=player.frame_sha('flowchar', 14),
                            motion=motion.current_state('flowchar')['走路'], approval=plan.approval_states('flowchar')['走路'])
            before = grab()
            load = lambda s: Image.open(native / f'{s:04d}.png').convert('RGBA')
            ed = FrameEditor(common.env.WORK, 'flowchar', 500, 20, load, load)
            st = ed.read(14)
            dots = [[x, y, 0, 255, 0, 255] for x in range(230, 270) for y in range(280, 320)]
            ed.save(14, dict(slot=14, offset=[0, 0], pixels={'picture': dots}, revision=st['revision']))
            after = grab()
            print(json.dumps(dict(before=before, after=after), ensure_ascii=False))
        """)
        before, after = out["before"], out["after"]
        self.assertEqual(before["sha"], before["player"])
        self.assertNotEqual(before["motion"], "stale")
        self.assertEqual(before["approval"], "current")
        self.assertNotEqual(after["sha"], before["sha"], "the edit changes what is exported, so the fingerprint changes")
        self.assertEqual(after["player"], after["sha"], "one fingerprint for every consumer")
        self.assertEqual(after["motion"], "stale")
        self.assertEqual(after["approval"], "changed")

    # ------------------------------------------------------------ 3. partial motion run

    def _old_rules(self, design):
        path = design / "motion" / "report.json"
        rep = json.loads(path.read_text("utf-8"))
        rep["rules_version"] = "old-rules"
        for g in rep["groups"]:
            if "rules_version" in g:
                g["rules_version"] = "old-rules"
        path.write_text(json.dumps(rep, ensure_ascii=False), "utf-8")

    def test_03_partial_motion_run_keeps_other_groups_stale(self):
        design, _ = self.project(drawn=range(20))
        self.run_cli("motion", PID, "--json")
        self._old_rules(design)
        state = lambda: self.py("from dnfmodel import motion; print(json.dumps(motion.current_state('flowchar'), ensure_ascii=False))")  # noqa: E731
        self.assertEqual(set(state().values()), {"stale"})
        self.run_cli("motion", PID, "--clip", "走路", "--json")
        now = state()
        self.assertEqual({k: v for k, v in now.items() if k != "走路"}, {"待机": "stale", "叉腰待机": "stale", "跑步": "stale"})
        self.assertNotEqual(now["走路"], "stale")
        rep = self.report(design)
        every = [f for g in rep["groups"] for f in g.get("findings", [])] + (rep.get("identity") or {}).get("findings", [])
        self.assertEqual(rep["open"], sum(f["status"] == "open" for f in every), "open counts every group of the merged report")
        self.assertEqual(set(rep["summary"]["stale"]), {"待机", "叉腰待机", "跑步"})
        self.assertFalse(set(rep["summary"]["passed"]) & {"待机", "叉腰待机", "跑步"})

    # ------------------------------------------------------------ 4. export after a restore

    def test_04_export_reruns_the_grip_check_when_pixels_differ_from_the_report(self):
        design, native = self.project(drawn=range(20))
        snap = self.json_cli("snapshot", PID)["name"]
        time.sleep(1.1)
        im = Image.open(native / "0000.png")
        ImageDraw.Draw(im).rectangle((240, 300, 260, 320), fill=(0, 255, 0, 255))
        im.save(native / "0000.png")
        time.sleep(1.1)
        rep = self.work / "output" / f"{PID}_v01" / "qa" / "grip" / "all" / "report.json"
        rep.parent.mkdir(parents=True, exist_ok=True)
        rows = [dict(slot=s, frame=s + 1, frame_sha=sha16(native / f"{s:04d}.png"), equipment={}) for s in range(20)]
        rep.write_text(json.dumps(dict(rows=rows, flagged=[], manual=[], missing=[], frames=20, total=20)), "utf-8")
        time.sleep(1.1)
        self.run_cli("restore", PID, snap, "--json")
        self.assertGreater(rep.stat().st_mtime, (native / "0000.png").stat().st_mtime, "the restored frame keeps its old time")
        out = self.py("""
            from dnfmodel import export, common
            calls = []
            def fake(design, *args, check=True):
                calls.append(list(args))
            export.run_kit = fake
            data = common.patch_data('flowchar')
            npk = common.out_dir('flowchar', data) / f"{data['npk_stem']}_v01.NPK"
            npk.write_bytes(b'not a real npk')
            (npk.parent / 'validation.json').write_text(json.dumps(dict(sha256=common.sha256(npk))), 'utf-8')  # as a build leaves it
            stale = export.grip_report_stale('flowchar', data)
            r = export.export('flowchar', skip_build=True, allow_old=True)  # a package not built by export (review3 M4)
            print(json.dumps(dict(calls=calls, stale=stale), ensure_ascii=False))
        """)
        self.assertEqual(out["stale"], [1])
        self.assertIn(["grip-check", "--weapon=all"], out["calls"])

    # ------------------------------------------------------------ 5. workbench view of the motion check

    def test_05_workbench_motion_view_uses_the_cli_state(self):
        design, _ = self.project(drawn=range(20))
        self.run_cli("motion", PID, "--json")
        self._old_rules(design)
        out = self.py("""
            import player
            from dnfmodel import motion
            view = player.motion_checks('flowchar', player.patch_data('flowchar'))
            print(json.dumps(dict(view=view, cli=motion.current_state('flowchar')), ensure_ascii=False))
        """)
        view, cli = out["view"], out["cli"]
        self.assertEqual(view["passed"], [])
        self.assertEqual(view["flagged"], [])
        self.assertEqual(sorted(view["stale"]), sorted(a for a, v in cli.items() if v == "stale"))

    # ------------------------------------------------------------ 6. workbench buttons

    def test_06_a_refused_decision_changes_nothing_and_a_retry_opens_one_issue(self):
        self.project(drawn=range(20))
        out = self.py("""
            import issues, server, player
            LISTING = [dict(id='character', kind='character', units=[dict(id='待机', frames=[0, 1, 2, 3], version='v1')])]
            server.units = lambda ident, refresh=False: json.loads(json.dumps(LISTING))
            issues.append('flowchar', dict(op='open', by='user', issue=1, asset='character', unit='待机', frames=[1], marks=[], note='手不对'))
            issues.append('flowchar', dict(op='fixed', by='claude', issue=1, note='改了'))
            issues.append('flowchar', dict(op='open', by='user', issue=2, asset='character', unit='待机', frames=[2], marks=[], note='脚不对'))
            issues.append('flowchar', dict(op='fixed', by='claude', issue=2, note='改了'))
            errors = []
            for payload in (dict(button='repair_accept', issue=1, note='好' * (issues.NOTE_LIMIT + 1)),
                            dict(button='repair_more', issue=2, repair='bad id with spaces'),
                            dict(button='pilot_change', candidate='x' * 500,
                                 issue_draft=dict(asset='character', unit='待机', frames=[1], note='这里露了'))):
                try:
                    server.post_decision('flowchar', payload)
                except ValueError as exc:
                    errors.append(str(exc))
            after = {i['issue']: i['status'] for i in issues.replay('flowchar')['issues']}
            decided = len(player.decisions('flowchar'))
            draft = dict(asset='character', unit='待机', frames=[1], note='这里露了')
            first = server.post_decision('flowchar', dict(button='pilot_change', key='k-1', issue_draft=draft))
            again = server.post_decision('flowchar', dict(button='pilot_change', key='k-1', issue_draft=draft))
            other = dict(draft, note='脚也露了')
            same = server.post_decision('flowchar', dict(button='pilot_change', issue_draft=other))
            same2 = server.post_decision('flowchar', dict(button='pilot_change', issue_draft=other))
            print(json.dumps(dict(errors=errors, after=after, decided=decided,
                                  issues=[i['issue'] for i in issues.replay('flowchar')['issues']],
                                  first=first['issue']['issue'], again=again['issue']['issue'],
                                  same=same['issue']['issue'], same2=same2['issue']['issue'],
                                  decisions=len(player.decisions('flowchar'))), ensure_ascii=False))
        """)
        self.assertEqual(len(out["errors"]), 3, out)
        self.assertEqual(out["after"], {"1": "fixed", "2": "fixed"})
        self.assertEqual(out["decided"], 0)
        self.assertEqual(out["first"], out["again"], "a retry with the same key returns the first issue")
        self.assertEqual(out["same"], out["same2"], "the same draft sent twice right away is one issue")
        self.assertEqual(out["issues"], [1, 2, 3, 4])
        self.assertEqual(out["decisions"], 2)

    # ------------------------------------------------------------ 7. parallel writers

    def test_07_parallel_records_are_all_kept(self):
        design, _ = self.project(drawn=range(20))
        env = dict(self.env)
        procs = [subprocess.Popen([sys.executable, "-X", "utf8", str(ROOT / "scripts" / "dnfmodel_cli.py"), "motion", PID, "--points",
                                   f"{s}:head=250,{280 + s}"], env=env, cwd=self.base, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.PIPE)
                 for s in range(12, 20)]
        procs += [subprocess.Popen([sys.executable, "-X", "utf8", str(ROOT / "scripts" / "dnfmodel_cli.py"), "stage", PID, "--agent-ok",
                                    name, "--note", "看过整组"], env=env, cwd=self.base, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.PIPE)
                  for name in ("待机", "叉腰待机", "跑步", "走路")]
        results = [p.communicate(timeout=300) for p in procs]  # waits and closes the pipes
        codes = [p.returncode for p in procs]
        self.assertEqual(codes, [0] * len(procs), [err.decode("utf-8", "replace")[-300:] for _, err in results])
        points = json.loads((design / "motion" / "points.json").read_text("utf-8"))
        self.assertEqual(sorted(points, key=int), [str(s) for s in range(12, 20)])
        stage = json.loads((design / "stage.json").read_text("utf-8"))
        self.assertEqual(sorted(stage["agent"]), sorted(["待机", "叉腰待机", "跑步", "走路"]))

    # ------------------------------------------------------------ 8. one way to acknowledge a decision

    def test_08_decision_hints_name_the_dnfmodel_command(self):
        self.project(drawn=range(20))
        out = self.py("""
            import player
            from dnfmodel import status
            rows = [dict(id=3, status='pending', t='t', label='满意，继续全套', note='', agent_hint='x')]
            print(json.dumps(dict(text=player.as_text(rows),
                                  nxt=status.next_step([], dict(open=[], fixed=[]), [], {'frames': 1}, {}, 'flowchar', {},
                                                       [dict(id=3, label='满意，继续全套')])), ensure_ascii=False))
        """)
        for text in (out["text"], out["nxt"]):
            self.assertIn("dnfmodel decisions", text)
            self.assertIn("--ack", text)
            self.assertNotIn("scripts/workbench", text)

    # ------------------------------------------------------------ 9. sheet plan --next

    def test_09_sheet_plan_next_draws_only_the_missing_frames_of_the_batch(self):
        self.project(drawn=range(16))
        s = self.json_cli("stage", PID)
        batch = s["next_batches"][0]
        self.assertEqual((batch["actions"], batch["slots"]), (["走路"], [16, 17, 18, 19]))
        r = self.json_cli("sheet", "plan", PID, "--next")
        self.assertEqual(sorted(r["slots"]), [16, 17, 18, 19])
        self.assertEqual(r["actions"], ["走路"])

    # ------------------------------------------------------------ 10. paid budget

    def test_10_paid_cap_counts_failed_and_retried_calls(self):
        self.project()
        out = self.py("""
            from dnfmodel import secrets, common
            design = common.env.DESIGN / 'flowchar'
            common.write_json(design / 'brief.json', dict(answers={'budget.paid': dict(value='cap'), 'budget.cap_usd': dict(value=1.0)}))
            secrets.record_cost('flowchar', 'audio', 'elevenlabs', False, 0.2, 'test', attempts=3)
            spent = secrets.paid_policy('flowchar')['spent_usd']
            refused = None
            try:
                secrets.require_paid_ok('flowchar', 'flowchar', 'elevenlabs', True, 0.5)
            except common.UserError as exc:
                refused = str(exc)
            secrets.require_paid_ok('flowchar', 'flowchar', 'elevenlabs', True, 0.15)
            tries = []
            def call(timeout):
                tries.append(timeout)
                raise secrets.ServiceError('timeout', retryable=True)
            try:
                secrets.with_retries(call, 'ElevenLabs', dict(retries=5, timeout=1.0, backoff=0.0), sleep=lambda s: None)
            except secrets.ServiceError as exc:
                last = str(exc)
            print(json.dumps(dict(spent=spent, refused=refused, tries=len(tries), last=last), ensure_ascii=False))
        """)
        self.assertAlmostEqual(out["spent"], 0.6, msg="a failed call that may have been billed counts once per attempt")
        self.assertIn("上限", out["refused"] or "")
        self.assertEqual(out["tries"], 2, "0.6 spent of 1.0: two more 0.15 attempts fit, a third would not")
        self.assertIn("上限", out["last"])

    # ------------------------------------------------------------ 11. automatic repair attempts

    def test_11_repair_candidates_count_as_attempts_and_names_are_normalised(self):
        design, native = self.project(drawn=range(12))
        job = self.json_cli("repair", "prepare", PID, "--frame", "10", "--part", "手")
        frame = native / "0009.png"
        pics = []
        for k, colour in enumerate(((40, 90, 230), (30, 200, 90), (220, 220, 40))):
            path = self.base / f"候选 {k}.png"
            self.recolour_to(frame, path, colour)
            pics.append(path)
        self.json_cli("repair", "apply", PID, job["job"], "--candidate", str(pics[0]))
        self.json_cli("repair", "apply", PID, job["job"], "--candidate", str(pics[1]))
        third = self.run_cli("repair", "apply", PID, job["job"], "--candidate", str(pics[2]), ok=False)
        self.assertNotEqual(third.returncode, 0)
        self.assertIn("不再自动重试", third.stderr)
        s = self.json_cli("stage", PID)
        esc = [r for r in s["repairs"]["escalated"] if r["action"] == "跑步"]
        self.assertEqual(len(esc), 1)
        self.assertEqual(esc[0]["attempts"], 2)
        # --check names: 握持 and grip are the same place.
        self.draw_walk(native)
        a = self.json_cli("stage", PID, "--attempt", "走路", "--frames", "13", "--check", "握持", "--score", "0.5")
        b = self.json_cli("stage", PID, "--attempt", "走路", "--frames", "13", "--check", "grip", "--score", "0.6")
        self.assertEqual((a["key"], b["attempts"]), (b["key"], 2))
        # Candidates of two places never share a folder.
        x = self.json_cli("stage", PID, "--attempt", "走路", "--frames", "14", "--check", "x+y", "--score", "1", "--candidate", str(pics[0]))
        y = self.json_cli("stage", PID, "--attempt", "走路", "--frames", "14", "--check", "x*y", "--score", "1", "--candidate", str(pics[1]))
        self.assertNotEqual(x["best"]["candidate"], y["best"]["candidate"])
        self.assertEqual(sha16(self.work / x["best"]["candidate"]), sha16(pics[0]))
        self.assertEqual(sha16(self.work / y["best"]["candidate"]), sha16(pics[1]))

    def recolour_to(self, frame, path, colour):
        im = Image.open(frame).convert("RGBA")
        new = Image.new("RGBA", im.size, colour + (255,))
        new.putalpha(im.getchannel("A"))
        new.save(path)

    def draw_walk(self, native):
        for k in range(12, 20):
            world = Image.new("RGBA", (500, 500))
            world.alpha_composite(figure(118, 46, (200, 60, 60, 255)), (227, 262))
            world.save(native / f"{k:04d}.png")

    # ------------------------------------------------------------ 12. hidden hands

    def test_12_hidden_hands_are_listed_apart_not_passed(self):
        self.project(drawn=range(20))
        self.run_cli("sheet", "check", PID, "--slots", "12-19", "--grip-ok", "--hidden", "--note", "袖子挡住了拳头")
        s = self.json_cli("stage", PID)
        walk = next(g for g in s["groups"] if g["action"] == "走路")
        self.assertEqual(walk["grip_hidden"], list(range(13, 21)))
        self.assertNotEqual(walk["machine"]["state"], "pass")
        self.assertEqual(s["grip_hidden"], [dict(action="走路", frames=list(range(13, 21)))])
        status = self.json_cli("status", PID)
        self.assertEqual(status["grip_hidden"], list(range(13, 21)))
        self.assertIn("被挡住", self.run_cli("status", PID).stdout)
        st = self.py("from dnfmodel import plan; print(json.dumps(plan.grip_state('flowchar', None, 12)))")
        self.assertEqual(st["state"], "hidden")
        manifest = self.py("""
            from dnfmodel import export, common
            print(json.dumps(export.stage_manifest('flowchar', common.patch_data('flowchar')), ensure_ascii=False))
        """)
        self.assertEqual(manifest["grip_hidden"], list(range(13, 21)))

    # ------------------------------------------------------------ 13. issue scene with many weapon layers

    def test_13_many_weapon_layers_are_kept_up_to_the_preview_limit(self):
        self.project()
        out = self.py("""
            import issues
            twelve = issues.clean_context(dict(weapon_layers=[f'w{k:04d}' for k in range(12)]))
            twenty = issues.clean_context(dict(weapon='tonfa', weapon_layers=[f'w{k:04d}' for k in range(20)]))
            print(json.dumps(dict(twelve=twelve, twenty=twenty, text=issues.context_text(dict(context=twenty))), ensure_ascii=False))
        """)
        self.assertEqual(len(out["twelve"]["weapon_layers"]), 12)
        self.assertEqual(len(out["twenty"]["weapon_layers"]), 16)
        self.assertEqual(out["twenty"]["weapon_layers_total"], 20)
        self.assertIn("另有 4 层", out["text"])

    # ------------------------------------------------------------ 14. finding ids

    def test_14_finding_ids_do_not_depend_on_list_positions(self):
        design, native = self.project(drawn=range(20))
        self.run_cli("motion", PID, "--json")
        rep = self.report(design)
        found = [f for g in rep["groups"] for f in g.get("findings", [])]
        self.assertTrue(found, "the fixture has findings")
        for f in found:
            base = f"{f['action']}:{f['check']}:{'-'.join(map(str, f['frames']))}"
            self.assertTrue(f["id"] == base or f["id"].startswith(base + ":h"), f["id"])
        self.assertEqual(len({f["id"] for f in found}), len(found))
        # A review written with the old id (position appended) still counts after the next run.
        f = found[0]
        group = next(g for g in rep["groups"] if any(x["id"] == f["id"] for x in g.get("findings", [])))
        old = f"{f['action']}:{f['check']}:{'-'.join(map(str, f['frames']))}:0"
        (design / "motion" / "reviews.json").write_text(json.dumps({old: dict(verdict="ok", note="旧记录", t="t",
                                                                                frames_sha=group["frames_sha"])},
                                                                         ensure_ascii=False), "utf-8")
        self.run_cli("motion", PID, "--json")
        again = next(x for g in self.report(design)["groups"] for x in g.get("findings", []) if x["id"] == f["id"])
        self.assertEqual(again["status"], "agent_ok")
        self.assertIn(f["id"], json.loads((design / "motion" / "reviews.json").read_text("utf-8")))

    # ------------------------------------------------------------ 15. identity reviews bound to measured pixels

    def test_15_identity_review_is_bound_to_the_measured_pixels(self):
        design, native = self.project(drawn=range(20))
        self.run_cli("pilot", PID, "set", "--clip", "待机", "--clip", "跑步")
        self.run_cli("pilot", PID, "approve")
        self.recolour(native, range(12, 20), (40, 90, 230))
        self.run_cli("motion", PID, "--json")
        rep = self.report(design)
        ident = [f for f in rep["identity"]["findings"] if f["action"] == "走路"]
        self.assertTrue(ident, rep["identity"])
        fid = ident[0]["id"]
        self.recolour(native, [15], (40, 90, 230), shift=6)  # redrawn after the measurement, before the next run
        self.run_cli("motion", PID, "--review", fid, "--verdict", "ok", "--note", "看了脸部拼图，是姿势挡住")
        stored = json.loads((design / "motion" / "reviews.json").read_text("utf-8"))[fid]
        self.assertEqual(stored["frames_sha"], ident[0]["frames_sha"], "the review names the pixels the finding measured")
        self.run_cli("motion", PID, "--json")
        again = [f for f in self.report(design)["identity"]["findings"] if f["id"] == fid]
        self.assertTrue(again)
        self.assertEqual(again[0]["status"], "open", "the redrawn frame was never looked at")

    # ------------------------------------------------------------ 16. "exported the latest version"

    def test_16_exported_means_the_same_pixels_not_a_newer_time(self):
        design, native = self.project(drawn=range(20))
        out = self.py("""
            import os, time
            from dnfmodel import stage, common
            from PIL import Image
            data = common.patch_data('flowchar')
            have = stage.plans.drawn('flowchar', data)
            common.append_jsonl(common.env.DESIGN / 'flowchar' / 'exports.jsonl',
                                dict(op='export', npk='x.NPK', frames_digest=stage.frames_digest('flowchar', data)))
            first = stage._exported_since('flowchar', data, have)
            path = common.out_dir('flowchar', data) / 'native_frames' / '0003.png'
            old = path.stat().st_mtime
            im = Image.open(path).convert('RGBA'); im.putpixel((250, 300), (0, 0, 255, 255)); im.save(path)
            os.utime(path, (old - 3600, old - 3600))  # a restore keeps the snapshot's file time
            second = stage._exported_since('flowchar', data, have)
            print(json.dumps(dict(first=first, second=second)))
        """)
        self.assertEqual((out["first"], out["second"]), (True, False))

    # ------------------------------------------------------------ 17. adopt is not lost when interrupted

    def test_17_an_interrupted_adoption_can_still_be_undone(self):
        design, native = self.project(drawn=range(12))
        job = self.json_cli("repair", "prepare", PID, "--frame", "10", "--part", "手")
        pic = self.base / "候选.png"
        self.recolour_to(native / "0009.png", pic, (40, 90, 230))
        before = sha16(native / "0009.png")
        r = self.json_cli("repair", "apply", PID, job["job"], "--candidate", str(pic))
        out = self.py(f"""
            from dnfmodel import repair, motion
            def boom(*a, **k):
                raise KeyboardInterrupt
            motion.analyse = boom
            try:
                repair.adopt('flowchar', {job['job']!r}, {r['candidate']!r}, accept_warnings='看过拼图，可以')
            except KeyboardInterrupt:
                pass
            print(json.dumps(dict(ok=True)))
        """)
        self.assertTrue(out["ok"])
        self.assertNotEqual(sha16(native / "0009.png"), before)
        undo = self.json_cli("repair", "undo", PID, job["job"])
        self.assertTrue(undo["same_as_before"])
        self.assertEqual(sha16(native / "0009.png"), before)

    # ------------------------------------------------------------ 18. decisions --ack with an unknown number

    def test_18_unknown_decision_number_is_a_plain_message(self):
        self.project()
        r = self.run_cli("decisions", PID, "--ack", "99", "--note", "做完了", ok=False)
        self.assertEqual(r.returncode, 1)
        self.assertNotIn("Traceback", r.stderr)
        self.assertIn("99", r.stderr)

    # ------------------------------------------------------------ 19. command modules are tracked files

    def test_19_every_registered_command_module_is_tracked(self):
        sys.path.insert(0, str(SCRIPTS))
        from dnfmodel import cli
        try:
            tracked = subprocess.run(["git", "ls-files", "scripts/dnfmodel"], cwd=ROOT, capture_output=True, text=True,
                                     encoding="utf-8", timeout=60)
        except (OSError, subprocess.SubprocessError):
            self.skipTest("git is not available")
        if tracked.returncode:
            self.skipTest("not a git checkout")
        names = set(tracked.stdout.split())
        for name in cli.COMMAND_MODULES:
            path = SCRIPTS / "dnfmodel" / f"{name}.py"
            if path.is_file():
                self.assertIn(f"scripts/dnfmodel/{name}.py", names, f"{name}.py would be registered and shipped untracked")

    # ------------------------------------------------------------ minor items

    def test_minor_motion_text_without_a_sample_has_no_empty_frame_list(self):
        self.project(drawn=range(20))
        text = (self.work / "design" / PID / "motion")
        self.run_cli("motion", PID, "--json")
        md = (text / "report.md").read_text("utf-8")
        self.assertNotIn("（第  帧）", md)


if __name__ == "__main__":
    unittest.main()
