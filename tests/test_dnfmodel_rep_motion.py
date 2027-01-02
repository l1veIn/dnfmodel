"""Synthetic replay runs. No client, renderer, model or network needed."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from dnfmodel import control  # noqa: E402
from dnfmodel.common import UserError  # noqa: E402
from dnfmodel.rep_motion import build_plans, suggest_indices  # noqa: E402


def trace(ids, ms=None, *, start=0, block=0):
    rows = []
    for index, frame in enumerate(ids):
        end = start + (ms[index] if ms else 80)
        rows.append(dict(frame=frame, start_ms=start, end_ms=end, block=block, ordinal=index))
        start = end
    return rows


class ReplayGuides(unittest.TestCase):
    def test_clock_all_roles_and_lengths(self):
        for role in list(control.catalog()) + list(control.SHARED):
            source = trace([i % 7 for i in range(23)])
            plans = build_plans(role, source)
            self.assertEqual([r for p in plans for r in p["runs"]], source)
            self.assertEqual([p["name"][:2] for p in plans], ["01", "02", "03"])
            self.assertEqual(json.loads(json.dumps(plans)), plans)
            self.assertEqual(plans[0]["body"], control.SHARED.get(role, role))
            for p in plans:
                self.assertEqual((p["fps"], p["T"], p["tokens"], p["first"]), (24, 124, 37, 2))
                self.assertEqual(p["n"], len(p["frames"]))
                self.assertLessEqual(p["n"], 10)
                self.assertTrue(all(v > 0 and v % 8 == 0 for v in p["window"]))
                self.assertEqual(sum(p["holds"]), 31)
                self.assertGreaterEqual(p["hold"], 3)
                self.assertEqual([i for i, _, _ in p["spans"][2:]], p["frames"])
                self.assertEqual(p["spans"][0][1:], [0, 9])
                self.assertEqual(p["spans"][1][1:], [9, 18])
                self.assertEqual(p["spans"][-1][-1], 124)
                self.assertTrue(all(a[2] == b[1] for a, b in zip(p["spans"], p["spans"][1:])))
                self.assertTrue(all(b - a >= 9 for _, a, b in p["spans"]))
                self.assertTrue(all(x["block"] == p["block"] for x in p["runs"]))

    def test_cuts_and_preroll_are_local(self):
        ids = list(range(30, 42))
        rows = trace(ids, [50]*3 + [600] + [50]*8)
        a, b = build_plans("女枪手", rows)
        self.assertEqual(a["frames"], ids[:4])
        self.assertEqual(b["spans"][1][0], 33)
        self.assertEqual(b["spans"][2][0], 34)
        self.assertEqual(a["end_ms"], b["start_ms"])
        # An idle exit is another natural break, even without a longer pose.
        rows = trace([30, 31, 32, 33, 0, 34, 35, 36, 37, 38, 39, 40])
        a, b = build_plans("女枪手", rows)
        self.assertEqual((a["n"], b["n"]), (5, 7))
        self.assertEqual(b["spans"][1][0], 0)
        # Changing blocks and missing intervals reset the lead-in.
        rows = trace([12]) + trace([14], start=80, block=2) + trace([16], start=300, block=2)
        plans = build_plans("女枪手", rows)
        self.assertEqual([p["spans"][1][0] for p in plans], [12, 14, 16])
        self.assertTrue(all(p["static"] and p["flags"] and p["reference_only"] for p in plans))

    def test_repeats_zero_time_and_long_stops(self):
        ms = [0, 50, 125, 4000, 35]
        rows = trace([30, 31, 31, 32, 30], ms)
        p, = build_plans("女鬼剑", rows)
        self.assertEqual([r["end_ms"] - r["start_ms"] for r in p["runs"]], ms)
        self.assertEqual(p["frames"], [30, 31, 31, 32, 30])
        durations = [b-a for _, a, b in p["spans"][2:]]
        self.assertGreaterEqual(min(durations), 9)
        self.assertGreater(durations[2], durations[1])
        self.assertGreater(durations[3], durations[2])
        self.assertTrue(p["long_hold_capped"])
        self.assertFalse(p["static"])
        self.assertTrue(p["flags"])
        self.assertEqual(p["runs"], rows)

    def test_conservative_depth_and_role_annotations(self):
        ids = control.query("弓箭手", "走路")["frames"]
        self.assertTrue(build_plans("弓箭手", trace(ids))[0]["tint"])
        for frames in [ids[:-1], ids[::-1], ids[1:] + ids[:1]]:
            p, = build_plans("弓箭手", trace(frames))
            self.assertFalse(p["tint"])
            self.assertFalse(p["loop"])
        self.assertTrue(build_plans("女法师", trace([14, 15]))[0]["idle_only"])
        self.assertTrue(build_plans("女法师", trace([47, 54]))[0]["reference_only"])
        self.assertTrue(build_plans("女枪手", trace(control.query("女枪手", "16")["frames"]))[0]["pic2"])

    def test_validation(self):
        self.assertEqual(build_plans("男鬼剑", []), [])
        for rows in [trace([-1]), trace([179]), trace([True]), trace([33], [-1]),
                     trace([5]) + trace([8]), [{}], [None]]:
            with self.assertRaises(UserError):
                build_plans("男鬼剑", rows)
        with self.assertRaises(UserError):
            build_plans(None, [])

    def test_many_short_blocks_do_not_reuse_names(self):
        plans = build_plans("弓箭手", [trace([5], start=80 * i, block=i)[0] for i in range(101)])
        self.assertEqual(len(set(p["name"] for p in plans)), 101)
        self.assertEqual(plans[99]["index"], 100)
        self.assertEqual(plans[99]["name"][:2], "01")

    def test_suggested_coverage_preserves_source_plans(self):
        self.assertEqual(suggest_indices([], []), [])
        for role, ids, expected in [
            ("女法师", [16, 17, 14, 15, 56, 57, 58, 59, 60, 61] + [14, 15, 16, 17] * 7 + [14, 15], [1]),
            ("女枪手", [14, 15, 92, 14, 15, 16, 17] + list(range(68, 76))*3 + [14, 18, 19], [1]),
            ("女枪手", list(range(68, 76))*3, []),
            ("女鬼剑", list(range(40, 70)), [1, 2, 3]),
            ("女鬼剑", list(range(40, 50))*3, [1]),
            ("女鬼剑", [44], []),
        ]:
            rows = trace(ids)
            plans = build_plans(role, rows)
            before = json.dumps(plans)
            self.assertEqual(suggest_indices(plans, rows), expected)
            self.assertEqual(json.dumps(plans), before)
            self.assertEqual([r for p in plans for r in p["runs"]], rows)
            if role == "女法师":
                self.assertFalse(plans[0]["reference_only"])

    def test_inferred_stance_requires_slow_return_to_opening(self):
        # 50..53 are arbitrary unknown poses. A lone new tail pose must be kept
        # unless it is part of the slow repeating stance also seen at the start.
        ids = [50, 51] + list(range(30, 38)) + [50, 51, 52, 53] * 2 + [50, 51]
        for speed, expected in [(150, [1]), (60, [1, 2])]:
            rows = trace(ids, [speed] * len(ids))
            self.assertEqual(suggest_indices(build_plans("女鬼剑", rows), rows), expected)
        # An unseen interval invalidates that inference.
        rows = trace(ids, [150] * len(ids))
        for row in rows[10:]:
            row["block"] = 1
        self.assertEqual(suggest_indices(build_plans("女鬼剑", rows), rows), [1, 2])
