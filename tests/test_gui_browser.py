"""One test in a real browser (SPEC §13, optional browser group): hovering a feature shows its tooltip, clicking it
selects its row."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import pytest

playwright = pytest.importorskip("playwright.sync_api", reason="the browser dependency group is not installed")

pytestmark = pytest.mark.browser

CHROMIUM = os.environ.get("SLOTFIT_CHROMIUM", "/opt/pw-browsers/chromium")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture
def server(tmp_path: Path) -> Iterator[str]:
    port = free_port()
    proc = subprocess.Popen(
        [sys.executable, "-m", "slotfit", "gui", "--no-browser", "--port", str(port)],
        cwd=tmp_path,
        env={k: v for k, v in os.environ.items() if not k.startswith(("PYTEST", "NICEGUI"))},  # a real server
        stdout=(tmp_path / "server.log").open("wb"),
        stderr=subprocess.STDOUT,
    )
    url = f"http://127.0.0.1:{port}/"
    direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # localhost, never through a proxy
    try:
        for _ in range(300):
            try:
                with direct.open(url, timeout=1):
                    break
            except OSError:
                time.sleep(0.1)
        else:
            raise AssertionError("the GUI server did not start: " + (tmp_path / "server.log").read_text()[-2000:])
        yield url
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def launch(p: object) -> object:
    chromium = p.chromium  # type: ignore[attr-defined]
    try:
        return chromium.launch()
    except Exception:  # browsers installed for another Playwright version: use the system's Chromium
        return chromium.launch(executable_path=CHROMIUM)


def test_hover_shows_the_tooltip_and_click_selects_the_row(server: str, tmp_path: Path) -> None:
    with playwright.sync_playwright() as p:
        browser = launch(p)
        page = browser.new_page(viewport={"width": 1400, "height": 900})  # type: ignore[attr-defined]
        page.goto(server)
        page.get_by_role("button", name="Sample: box-3mm.svg").click()
        feature = page.locator('svg g.feature[data-id="P1.finger_edge.1"] path')
        feature.wait_for(state="attached", timeout=20000)
        x, y = page.evaluate(
            """() => {
                const path = document.querySelector('svg g.feature[data-id="P1.finger_edge.1"] path');
                const svg = path.ownerSVGElement;
                const pt = path.getPointAtLength(path.getTotalLength() * 0.37);
                const p = svg.createSVGPoint(); p.x = pt.x; p.y = pt.y;
                const s = p.matrixTransform(path.getScreenCTM());
                return [s.x, s.y];
            }"""
        )
        page.mouse.move(x, y)
        tip = page.locator(".slotfit-tip")
        tip.wait_for(state="visible", timeout=5000)
        assert tip.inner_text().startswith("Finger edge · 3.00 → 3.00 mm deep")
        page.mouse.click(x, y)
        row = page.locator("tr.selected", has_text="P1.finger_edge.1")
        row.wait_for(state="visible", timeout=5000)
        page.screenshot(path=str(tmp_path / "selected.png"))
        browser.close()  # type: ignore[attr-defined]
