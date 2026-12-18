"""Regressions for the install acceptance run (output/night-2026-12-18/agents/install.md), one class per defect, each
written to fail before its fix.

D1: a workbench started by an older version, still running after the upgrade, was reused by the new `workbench` and
    `workbench --verify` (same workspace, tool folder, Python and game, so the same instance id), although it lacks the new
    endpoints (/api/p/<id>/player, /decision). The "old" servers here are small in-process HTTP servers that answer exactly
    what 0.2.0 (no stop token, no version) and the first 0.3.0 candidate (stop token, no version) answered; they stand in for
    the real old runtimes, which are not in this repository. Every server binds a free port; the test workspace's preferred
    port is a free port too (DNF_WORKBENCH_PORT), so nothing here talks to a workbench on 8800.
D2: after `new`, `brief start` refused (ID taken) and `brief set` refused (no brief yet), so the player's "先做两组，满意后做全套"
    could not be recorded.
"""
from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dnfmodel import ROOT, Workspace  # noqa: E402

SCRIPTS = ROOT / "scripts"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def get_json(url, timeout=10):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.loads(r.read())


class OldServer:
    """A workbench as an older dnfmodel left it running: /api/health without version or build, no /player or /decision.
    token: the 0.3.0-candidate kind that wrote .local/workbench-<id>.stop and stops when that token is posted back."""

    def __init__(self, instance, token=None):
        self.instance, self.token, self.requests = instance, token, []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def _json(self, data, status=200):
                body = json.dumps(data).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                outer.requests.append(("GET", self.path))
                if self.path == "/api/health":
                    return self._json(dict(app="dnf-workbench", instance=outer.instance))
                if self.path.split("?")[0].endswith("/state"):
                    return self._json(dict(assets=[dict(id="character", units=[dict(id="待机", version="1")])]))
                if "/frame?" in self.path:
                    body = b"\x00" * 400
                    self.send_response(200)
                    self.send_header("Content-Type", "image/webp")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    return self.wfile.write(body)
                return self._json(dict(error="not found"), 404)

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                payload = json.loads(self.rfile.read(length) or b"{}")
                outer.requests.append(("POST", self.path, payload))
                if self.path == "/api/shutdown" and outer.token and payload.get("token") == outer.token:
                    self._json(dict(stopping=True))
                    return threading.Thread(target=outer.server.shutdown, daemon=True).start()
                return self._json(dict(error="not found" if self.path != "/api/shutdown" else "bad token"),
                                  404 if self.path != "/api/shutdown" else 403)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def alive(self):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/api/health", timeout=3):
                return True
        except OSError:
            return False

    def close(self):
        if self.thread.is_alive():
            self.server.shutdown()
        self.server.server_close()

    def posts(self, path):
        return [r for r in self.requests if r[0] == "POST" and r[1] == path]


class StaleWorkbench(Workspace):

    def setUp(self):
        super().setUp()
        self.env["DNF_WORKBENCH_PORT"] = str(free_port())  # never the player's 8800
        self.run_cli("workspace")
        self.addCleanup(lambda: self.run_cli("workbench", "--stop", ok=False))

    def launcher(self, expr):
        code = ("import sys, json; sys.path[:0] = [sys.argv[1], sys.argv[1] + '/workbench']; import open_workbench as o; "
                f"print(json.dumps({expr}))")
        r = subprocess.run([sys.executable, "-X", "utf8", "-c", code, str(SCRIPTS)], capture_output=True, text=True,
                           encoding="utf-8", env=self.env, cwd=self.base, timeout=120, check=True)
        return json.loads(r.stdout.strip().splitlines()[-1])

    def old_server(self, token=None, stop_port=None):
        info = self.launcher("dict(id=o.instance_id(), port=str(o._hint('port')), stop=str(o._hint('stop')))")
        old = OldServer(info["id"], token)
        self.addCleanup(old.close)
        Path(info["port"]).parent.mkdir(parents=True, exist_ok=True)
        Path(info["port"]).write_text(str(old.port), "ascii")  # the hint the old version left: reuse me
        if token:
            Path(info["stop"]).write_text(json.dumps(dict(pid=os.getpid(), port=stop_port or old.port, token=token)), "ascii")
        return old

    @staticmethod
    def port_of(url):
        return int(url.rstrip("/").rsplit(":", 1)[1])

    def test_old_server_without_stop_token_is_left_alone_and_a_new_one_is_started(self):
        old = self.old_server()
        r = self.json_cli("workbench", "--no-browser")
        port = self.port_of(r["url"])
        self.assertNotEqual(port, old.port, "the old version's server must not be reused")
        health = get_json(f"http://127.0.0.1:{port}/api/health")
        current = self.launcher("dict(version=o.tool_version(), build=o.build_id())")
        self.assertEqual((health.get("version"), health.get("build")), (current["version"], current["build"]))
        # Not ours to stop (no token in this workspace proves it): untouched, and the agent is told plainly.
        self.assertTrue(old.alive())
        self.assertEqual(old.posts("/api/shutdown"), [])
        stale = r.get("old_workbench")
        self.assertIsNotNone(stale, r)
        self.assertEqual(stale["port"], old.port)
        self.assertIn(f"--port={old.port}", stale["how"])
        text = self.run_cli("workbench", "--no-browser").stdout
        self.assertEqual(self.port_of(text.split("工作台：", 1)[1].split()[0]), port, "the new server is reused")

    def test_old_server_that_wrote_this_workspaces_token_is_restarted(self):
        old = self.old_server(token="f" * 32)
        r = self.json_cli("workbench", "--no-browser")
        port = self.port_of(r["url"])
        self.assertNotEqual(port, old.port)
        self.assertEqual([p[2] for p in old.posts("/api/shutdown")], [dict(token="f" * 32)])
        self.assertFalse(old.alive())
        self.assertEqual(r.get("restarted", {}).get("port"), old.port, r)
        self.assertIsNone(r.get("old_workbench"))
        stop = self.launcher("json.loads(o._hint('stop').read_text('ascii'))")
        current = self.launcher("dict(version=o.tool_version(), build=o.build_id())")
        self.assertEqual((stop["port"], stop.get("version"), stop.get("build")), (port, current["version"], current["build"]))
        self.assertTrue(self.json_cli("workbench", "--stop")["stopped"])

    def test_token_for_another_port_does_not_stop_the_old_server(self):
        old = self.old_server(token="e" * 32, stop_port=free_port())
        r = self.json_cli("workbench", "--no-browser")
        self.assertNotEqual(self.port_of(r["url"]), old.port)
        self.assertTrue(old.alive())
        self.assertEqual(old.posts("/api/shutdown"), [])
        self.assertEqual(r["old_workbench"]["port"], old.port)

    def test_server_of_this_build_is_reused(self):
        first = self.port_of(self.json_cli("workbench", "--no-browser")["url"])
        again = self.json_cli("workbench", "--no-browser")
        self.assertEqual(self.port_of(again["url"]), first)
        self.assertIsNone(again.get("restarted"))
        self.assertIsNone(again.get("old_workbench"))

    def test_verify_checks_the_player_view(self):
        """--verify against a server without /api/p/<id>/player says so, instead of ready."""
        sys.path.insert(0, str(SCRIPTS))
        from dnfmodel import cli
        old = OldServer("x")
        self.addCleanup(old.close)
        v = cli._verify_review(old.port, "chiyan")
        self.assertTrue(v["armed_frame_ok"])
        self.assertFalse(v["ready"])
        self.assertIn("简洁视图", v["reason"])


class BriefAfterNew(Workspace):
    """D2: `new` first (as AGENTS.md and "直接开始" do), then the interview."""

    def setUp(self):
        super().setUp()
        self.fake_project("chiyan3")  # the registry row and patch.json `new` leaves, character 测试角色, class 女格斗家

    def test_brief_start_attaches_a_brief_to_the_project(self):
        r = self.run_cli("brief", "start", "chiyan3", "--class", "女格斗家")
        self.assertIn("chiyan3", r.stdout)
        self.run_cli("brief", "set", "chiyan3", "scope.preset=quick", "scope.after_pilot=full", "--source", "user")
        self.run_cli("brief", "note", "chiyan3", "小样先做，满意后再铺全套")
        shown = self.json_cli("brief", "show", "chiyan3")
        self.assertEqual(shown["answers"]["scope.after_pilot"]["raw"], "full")
        self.assertEqual(shown["answers"]["scope.after_pilot"]["source"], "user")
        self.assertEqual(shown["answers"]["character.name"]["raw"], "测试角色", "taken from the project, not asked again")
        brief = json.loads((self.work / "design" / "chiyan3" / "brief.json").read_text("utf-8"))
        self.assertEqual(brief["notes"][0]["text"], "小样先做，满意后再铺全套")
        # still one project, still built (not turned back into an interview entry)
        rows = [p for p in json.loads((self.work / "design" / "projects.json").read_text("utf-8"))["projects"] if p["id"] == "chiyan3"]
        self.assertEqual(len(rows), 1)
        self.assertNotEqual(rows[0].get("stage"), "interview")
        self.assertEqual(rows[0]["name"], "女格斗家改测试角色")
        # the decision reaches resume (the acceptance run saw after "ask", after_by "unknown" here)
        resume = self.json_cli("resume", "chiyan3")
        self.assertEqual((resume["pilot"]["after"], resume["pilot"]["after_by"]), ("full", "player"))
        self.assertEqual(resume["decisions"]["notes"][0]["text"], "小样先做，满意后再铺全套")

    def test_brief_start_without_arguments_works_too(self):
        self.run_cli("brief", "start", "chiyan3")
        self.assertEqual(self.json_cli("brief", "show", "chiyan3")["answers"]["target.class"]["raw"], "女格斗家")

    def test_a_different_character_on_a_taken_id_is_still_refused(self):
        r = self.run_cli("brief", "start", "chiyan3", "--name", "纲手", ok=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("已被工程", r.stdout + r.stderr)
        r = self.run_cli("brief", "start", "chiyan3", "--class", "女鬼剑士", ok=False)
        self.assertEqual(r.returncode, 1)
        self.assertFalse((self.work / "design" / "chiyan3" / "brief.json").exists())

    def test_starting_again_keeps_what_the_player_said(self):
        self.run_cli("brief", "start", "chiyan3")
        self.run_cli("brief", "set", "chiyan3", "scope.after_pilot=full", "--source", "user")
        self.run_cli("brief", "start", "chiyan3", "--name", "测试角色")
        self.assertEqual(self.json_cli("brief", "show", "chiyan3")["answers"]["scope.after_pilot"]["raw"], "full")

    def test_set_note_defaults_right_after_new_just_work(self):
        """Recording run M1: SKILL.md goes new → brief set/note/defaults; on a project `new` built, these attach the brief
        themselves (no interview text the agent could read out to the player)."""
        r = self.run_cli("brief", "set", "chiyan3", "scope.after_pilot=full", "--source", "user")
        self.assertNotIn("参考图吗", r.stdout)
        self.run_cli("brief", "note", "chiyan3", "小样先做，满意后再铺全套")
        self.run_cli("brief", "defaults", "chiyan3")
        shown = self.json_cli("brief", "show", "chiyan3")
        self.assertEqual(shown["answers"]["scope.after_pilot"]["raw"], "full")
        self.assertEqual(shown["answers"]["character.name"]["raw"], "测试角色", "taken from the project")
        rows = [p for p in json.loads((self.work / "design" / "projects.json").read_text("utf-8"))["projects"] if p["id"] == "chiyan3"]
        self.assertEqual(len(rows), 1)
        self.assertNotEqual(rows[0].get("stage"), "interview")

    def test_set_on_an_id_nobody_built_still_points_to_brief_start(self):
        r = self.run_cli("brief", "set", "nobody9", "scope.after_pilot=full", ok=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("brief start nobody9", r.stdout + r.stderr)

if __name__ == "__main__":
    unittest.main()
