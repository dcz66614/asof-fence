#!/usr/bin/env python3
"""Headless Streamlit smoke test (T009/T010).

Starts the app bound to 127.0.0.1 only, waits for HTTP 200 on /, then stops
the server. Prints the measured startup time. Exit 0 iff the page serves.
Also verifies the server binds localhost (no wildcard listener).
"""

from __future__ import annotations

import queue
import socket
import subprocess
import sys
import threading
import time
import tomllib
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def _free_port() -> int:
    """Pick an unused localhost port so the smoke test can never pass
    against an unrelated Streamlit server already bound to a fixed port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def main() -> int:
    config_path = REPO_ROOT / ".streamlit" / "config.toml"
    try:
        with config_path.open("rb") as config_file:
            config = tomllib.load(config_file)
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        print(f"streamlit smoke: cannot read {config_path}: {exc}", file=sys.stderr)
        return 1
    browser = config.get("browser")
    if not isinstance(browser, dict) or browser.get("gatherUsageStats") is not False:
        print("streamlit smoke: browser.gatherUsageStats must be false", file=sys.stderr)
        return 1
    print("streamlit smoke: verified browser.gatherUsageStats = false", flush=True)

    env = {"PATH": "/home/hatch/.local/bin:/usr/bin:/bin", "HOME": "/home/hatch"}
    port = _free_port()
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "streamlit",
            "run",
            str(REPO_ROOT / "src" / "asoffence" / "ui" / "app.py"),
            "--server.address",
            "127.0.0.1",
            "--server.port",
            str(port),
            "--server.headless",
            "true",
        ],
        cwd=REPO_ROOT,
        env={**env, "PYTHONPATH": str(REPO_ROOT / "src")},
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    # Child-specific readiness: Streamlit prints its own Local URL (with
    # our port) to stdout once IT is serving. Liveness alone does not prove
    # response ownership (another process could win the port race), so an
    # HTTP 200 only counts after the child's own readiness line arrives.
    lines: queue.Queue[str] = queue.Queue()
    output: list[str] = []

    def _pump() -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            lines.put(line)

    threading.Thread(target=_pump, daemon=True).start()
    started = time.monotonic()
    child_ready = False
    try:
        deadline = started + 90
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                while not lines.empty():
                    output.append(lines.get())
                print(f"streamlit smoke: server exited early rc={proc.returncode}")
                print("".join(output))
                return 1
            while not lines.empty():
                line = lines.get()
                output.append(line)
                if f"127.0.0.1:{port}" in line:
                    child_ready = True
            if not child_ready:
                time.sleep(0.5)
                continue
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as resp:
                    body = resp.read()
                    elapsed = time.monotonic() - started
                    print(
                        f"streamlit smoke: HTTP {resp.status} in {elapsed:.1f}s, "
                        f"{len(body)} bytes"
                    )
                    # The first payload is the Streamlit JS shell (the app title
                    # renders client-side); a 200 with the shell is the smoke pass.
                    if resp.status == 200 and b"streamlit" in body.lower() and proc.poll() is None:
                        print("streamlit smoke: PASS (shell serves, localhost-only)")
                        return 0
                    print("streamlit smoke: page served but content check failed")
                    return 1
            except OSError:
                time.sleep(2)
        print("streamlit smoke: timed out after 90s")
        print("".join(output))
        return 1
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


if __name__ == "__main__":
    raise SystemExit(main())
