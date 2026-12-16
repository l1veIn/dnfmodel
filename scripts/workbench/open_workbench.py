"""Open the correct local workbench, reusing a server only for the same project and client."""
from __future__ import annotations

import argparse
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
ROOT = SERVER.parents[2]
HOST = "127.0.0.1"
PORT = 8800
LOG = ROOT / "output/workbench/server.log"

if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))
import dnf_paths  # noqa: E402


def instance_id():
    """Shared with server.py; no absolute paths need to be exposed over HTTP."""
    parts = (str(ROOT), sys.executable, str(dnf_paths.GAME or ""))
    return hashlib.sha256("\0".join(map(os.path.normcase, parts)).encode()).hexdigest()


def ready(port):
    try:
        with closing(HTTPConnection(HOST, port, timeout=1)) as connection:
            connection.request("GET", "/api/health")
            response = connection.getresponse()
            return response.status == 200 and json.loads(response.read(1024)) == {
                "app": "dnf-workbench", "instance": instance_id(),
            }
    except (OSError, HTTPException, ValueError):
        return False


def available_port():
    with socket.socket() as sock:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            sock.bind((HOST, PORT))
        except OSError:
            sock.bind((HOST, 0))
        return sock.getsockname()[1]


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


def find_or_start():
    # Keep independent port hints when this copy switches between multiple clients.
    hint = ROOT / ".local" / f"workbench-{instance_id()[:16]}.port"
    try:
        previous = int(hint.read_text("ascii"))
    except (OSError, ValueError):
        previous = PORT
    if 1024 <= previous <= 65535 and ready(previous):
        return previous
    if previous != PORT and ready(PORT):
        return PORT
    port = available_port()
    hint.parent.mkdir(parents=True, exist_ok=True)
    start_server(port)
    hint.write_text(str(port), "ascii")
    return port


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-open", "--no-browser", action="store_true", help="只输出网址")
    args = parser.parse_args()
    try:
        port = find_or_start()
    except OSError as exc:
        raise SystemExit(f"无法启动工作台，请检查目录写入权限和本机端口。{exc}")
    url = f"http://{HOST}:{port}/"
    if not args.no_open and not webbrowser.open(url):
        print("请将下面的地址粘贴到浏览器中打开。")
    print(url)


if __name__ == "__main__":
    main()
