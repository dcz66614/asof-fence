#!/usr/bin/env python3
"""UI screenshots (T009/T010) via headless Chromium + Playwright.

Starts the Streamlit app on 127.0.0.1:8501, opens each preset with
``?preset=AF-X&autorun=1``, waits for the audit to render, and saves three
screenshots per preset (overview / timeline / dependency graph) under
``artifacts/demo/<preset>/``. Exit 0 iff all 18 screenshots exist and are
non-empty. Uses the separate screenshot-venv (not a product dependency).
"""

from __future__ import annotations

import subprocess
import time
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
OUT_ROOT = REPO_ROOT / "artifacts" / "demo"
PRESETS = ["AF-A", "AF-B", "AF-C", "AF-D", "AF-E", "AF-F"]


def wait_for_server(url: str, timeout: float = 90.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=5) as resp:
                if resp.status == 200:
                    return True
        except OSError:
            time.sleep(2)
    return False


def main() -> int:
    from playwright.sync_api import sync_playwright

    env = {"PATH": "/home/hatch/.local/bin:/usr/bin:/bin", "HOME": "/home/hatch"}
    # Streamlit lives in the project venv, NOT in the screenshot venv.
    project_python = REPO_ROOT / ".venv" / "bin" / "python"
    proc = subprocess.Popen(
        [
            str(project_python),
            "-m",
            "streamlit",
            "run",
            str(REPO_ROOT / "src" / "asoffence" / "ui" / "app.py"),
            "--server.address",
            "127.0.0.1",
            "--server.port",
            "8501",
            "--server.headless",
            "true",
        ],
        cwd=REPO_ROOT,
        env={**env, "PYTHONPATH": str(REPO_ROOT / "src")},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    try:
        if not wait_for_server("http://127.0.0.1:8501/"):
            print("screenshots: streamlit did not come up")
            return 1
        made = 0
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1400, "height": 1000})
            for preset in PRESETS:
                page.goto(
                    f"http://127.0.0.1:8501/?preset={preset}&autorun=1",
                    wait_until="networkidle",
                    timeout=60000,
                )
                # Wait for the audit verdict to render.
                page.wait_for_selector("text=Overall", timeout=60000)
                page.wait_for_timeout(2500)  # let Plotly finish drawing
                out_dir = OUT_ROOT / preset
                out_dir.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(out_dir / "ui_overview.png"))
                made += 1
                for tab, name in [("Timeline", "ui_timeline"), ("Dependency graph", "ui_graph")]:
                    page.get_by_role("tab", name=tab).click()
                    page.wait_for_timeout(2000)
                    page.screenshot(path=str(out_dir / f"{name}.png"))
                    made += 1
                print(f"screenshots: {preset} done (3 shots)")
            browser.close()
        # Verify all files exist and are non-empty.
        missing = []
        for preset in PRESETS:
            for name in ["ui_overview.png", "ui_timeline.png", "ui_graph.png"]:
                path = OUT_ROOT / preset / name
                if not path.exists() or path.stat().st_size == 0:
                    missing.append(str(path))
        if missing:
            print(f"screenshots: MISSING {missing}")
            return 1
        print(f"screenshots: PASS ({made} screenshots, 6 presets x 3)")
        return 0
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


if __name__ == "__main__":
    raise SystemExit(main())
