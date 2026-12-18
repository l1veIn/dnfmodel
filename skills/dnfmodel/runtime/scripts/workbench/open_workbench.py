"""Open the correct local workbench, reusing a server only for the same project and client, and only one that runs this
version of the code (a server left running from before an upgrade lacks the newer pages' endpoints)."""
from __future__ import annotations

import argparse
import functools
import hashlib
import json
import os
import socket
import subprocess
import sys
import time
import webbrowser
from contextlib import closing
from http.client import HTTPConnection, HTTPException
from pathlib import Path

SERVER = Path(__file__).resolve().with_name("server.py")
sys.path.insert(0, str(SERVER.parents[1]))
from dnfmodel_env import WORK as ROOT, TOOL, KIT_SCRIPTS, tool_version  # noqa: E402
HOST = "127.0.0.1"


def _preferred_port():
    """8800 unless DNF_WORKBENCH_PORT names another (tests use it so they never talk to a workbench the player has open)."""
    try:
        port = int(os.environ.get("DNF_WORKBENCH_PORT") or 8800)
    except ValueError:
        return 8800
    return port if 1024 <= port <= 65535 else 8800


PORT = _preferred_port()
LOG = ROOT / "output/workbench/server.log"

import dnf_paths  # noqa: E402


def instance_id():
    """Shared with server.py; no absolute paths need to be exposed over HTTP."""
    parts = (str(ROOT), str(TOOL), sys.executable, str(dnf_paths.GAME or ""))
    return hashlib.sha256("\0".join(map(os.path.normcase, parts)).encode()).hexdigest()


@functools.lru_cache(maxsize=None)
def build_id():
    """A fingerprint of the Python code a workbench server runs: scripts/, the dnfmodel commands, the workbench and the patch
    kit. Two installs with the same version number but different code (a re-released candidate, an edited checkout) differ.
    Pages under static/ are read from disk on every request and are left out. Cached: a server keeps the value it started with."""
    scripts = SERVER.parents[1]
    files = {*scripts.glob("*.py"), *(scripts / "dnfmodel").glob("*.py"), *(scripts / "workbench").glob("*.py"),
             *KIT_SCRIPTS.rglob("*.py")}
    digest = hashlib.sha256()
    for path in sorted(files):
        try:
            data = path.read_bytes().replace(b"\r\n", b"\n")
        except OSError:
            continue
        try:
            name = path.relative_to(TOOL).as_posix()
        except ValueError:
            name = path.name
        digest.update(name.encode() + b"\0" + data + b"\0")
    return digest.hexdigest()[:16]


def identity():
    """What a server of this code reports in /api/health and its stop file, besides app and instance."""
    return dict(version=tool_version(), build=build_id())


def probe(port):
    """The /api/health answer of a workbench of this workspace and client, whatever its version; None for anything else."""
    try:
        with closing(HTTPConnection(HOST, port, timeout=1)) as connection:
            connection.request("GET", "/api/health")
            response = connection.getresponse()
            if response.status != 200:
                return None
            data = json.loads(response.read(4096))
    except (OSError, HTTPException, ValueError):
        return None
    if not isinstance(data, dict) or data.get("app") != "dnf-workbench" or data.get("instance") != instance_id():
        return None
    return data


def current(health):
    """A server of this version and build. One from before servers reported them (no version field) is an old one."""
    mine = identity()
    return health.get("version") == mine["version"] and health.get("build") == mine["build"]


def ready(port):
    """A workbench of this workspace, client, version and build answers on the port: safe to reuse."""
    health = probe(port)
    return bool(health) and current(health)


def available_port():
    with socket.socket() as sock:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            sock.bind((HOST, PORT))
        except OSError:
            sock.bind((HOST, 0))
        return sock.getsockname()[1]


def _hint(suffix):
    return ROOT / ".local" / f"workbench-{instance_id()[:16]}.{suffix}"


def start_server(port):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("ab") as log:
        process = subprocess.Popen(
            [sys.executable, "-X", "utf8", str(SERVER), f"--port={port}"],
            cwd=ROOT,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if ready(port):
            return
        if process.poll() is not None:
            break
        time.sleep(0.2)
    if process.poll() is None:
        process.terminate()
    raise SystemExit(f"工作台启动失败，请检查 {LOG}")


def _manual_stop(port, health):
    pid = health.get("pid") if isinstance(health, dict) else None
    process = f"进程号 {pid} 的 python 进程" if isinstance(pid, int) else f"命令行含 workbench\\server.py --port={port} 的 python 进程"
    return (f"端口 {port} 上的工作台是旧版本启动的，不能用命令关闭。关掉启动它的终端窗口，或在任务管理器里结束{process}；"
            "之后再打开就是能关闭的新版本。")


def stop(port=None):
    """Stop the workbench of this workspace and client: the server writes .local/workbench-<id>.stop (pid, port, a random
    token) when it starts, and shuts itself down (its preview workers too) when the token is posted back. A server that
    does not answer /api/health with this instance is never touched, nor one the token was not written for: nothing is
    ever killed by process id. port: stop only the server on that port (a token recorded for another port is not used).
    dict(stopped, port, pid, reason)."""
    path = _hint("stop")
    try:
        info = json.loads(path.read_text("ascii"))
        pid, recorded, token = int(info["pid"]), int(info["port"]), str(info["token"])
    except (OSError, ValueError, KeyError, TypeError):
        recorded = None
    if recorded is None or (port is not None and recorded != port):
        if port is None:
            try:
                port = int(_hint("port").read_text("ascii"))
            except (OSError, ValueError):
                port = PORT
        health = probe(port)
        if health:
            return dict(stopped=False, port=port, pid=health.get("pid"), reason=_manual_stop(port, health))
        return dict(stopped=False, port=None, pid=None, reason="没有在运行的工作台。")
    port = recorded
    if not probe(port):
        path.unlink(missing_ok=True)
        return dict(stopped=False, port=None, pid=pid, reason="没有在运行的工作台（已清理上次的记录）。")
    try:
        with closing(HTTPConnection(HOST, port, timeout=10)) as connection:
            body = json.dumps(dict(token=token))
            connection.request("POST", "/api/shutdown", body, {"Content-Type": "application/json"})
            response = connection.getresponse()
            response.read()
            if response.status != 200:
                return dict(stopped=False, port=port, pid=pid, reason=f"工作台拒绝关闭（{response.status}）。")
    except (OSError, HTTPException) as exc:
        return dict(stopped=False, port=port, pid=pid, reason=f"联系工作台失败：{exc}")
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline and probe(port):
        time.sleep(0.2)
    if probe(port):
        return dict(stopped=False, port=port, pid=pid, reason=f"已请求关闭，但端口 {port} 上的工作台仍在回应。")
    return dict(stopped=True, port=port, pid=pid, reason=None)


def open_server():
    """Reuse the workbench of this workspace, client, version and build, or start one. dict(port, restarted, old_workbench):
    restarted: an older server of this workspace (left running across an upgrade) that proved it is ours with the workspace's
    stop token was shut down and replaced, dict(port, version). old_workbench: an older server that could not be stopped that
    way keeps running on its port and a new one was started elsewhere, dict(port, version, pid, how), how = what to tell the
    player to close it."""
    # Keep independent port hints when this copy switches between multiple clients.
    hint = _hint("port")
    try:
        previous = int(hint.read_text("ascii"))
    except (OSError, ValueError):
        previous = PORT
    candidates = [p for p in dict.fromkeys((previous, PORT)) if 1024 <= p <= 65535]
    result = dict(port=None, restarted=None, old_workbench=None)
    for port in candidates:
        if ready(port):
            result["port"] = port
            return result
    stale = next(((p, h) for p, h in ((p, probe(p)) for p in candidates) if h), None)
    if stale:
        port, health = stale
        old = dict(port=port, version=health.get("version") or "0.3.0 之前（没有报告版本）")
        r = stop(port)
        if r["stopped"]:
            result["restarted"] = old
        else:
            result["old_workbench"] = dict(old, pid=health.get("pid"), how=_manual_stop(port, health))
    port = available_port()
    hint.parent.mkdir(parents=True, exist_ok=True)
    start_server(port)
    hint.write_text(str(port), "ascii")
    result["port"] = port
    return result


def find_or_start():
    return open_server()["port"]


def notes(result):
    """Lines for the agent about an older workbench found on the way (empty when there was none)."""
    lines = []
    if result.get("restarted"):
        r = result["restarted"]
        lines.append(f"端口 {r['port']} 上有升级前打开的旧版工作台（{r['version']}），已经关掉，换成了这个版本。")
    if result.get("old_workbench"):
        o = result["old_workbench"]
        lines.append(f"注意：端口 {o['port']} 上还开着升级前打开的旧版工作台（{o['version']}），它缺少新版的页面功能，"
                     f"已在端口 {result['port']} 另开了新版，请只把新地址给玩家。旧的那个请玩家关掉：{o['how']}")
    return lines


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-open", "--no-browser", action="store_true", help="只输出网址")
    args = parser.parse_args()
    try:
        result = open_server()
    except OSError as exc:
        raise SystemExit(f"无法启动工作台，请检查目录写入权限和本机端口。{exc}")
    port = result["port"]
    for line in notes(result):
        print(line)
    url = f"http://{HOST}:{port}/"
    if not args.no_open and not webbrowser.open(url):
        print("请将下面的地址粘贴到浏览器中打开。")
    print(url)


if __name__ == "__main__":
    main()
