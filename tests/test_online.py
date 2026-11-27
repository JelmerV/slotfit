"""The online mode (SPEC §10, §11.5): limits, isolation, session TTL, step timeout, /health. — Online."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from importlib import resources
from pathlib import Path

import pytest
from nicegui.testing.user import User
from nicegui.testing.user_simulation import user_simulation

from slotfit.cli import main
from slotfit.files import SessionFiles
from slotfit.gui.page import SESSION_ENDED, GuiConfig, Page, page_root
from slotfit.gui.server import public_config, register_routes
from slotfit.gui.session import Session
from slotfit.host import MB, HostSettings

pytestmark = pytest.mark.anyio

BOX = resources.files("slotfit.samples").joinpath("box-3mm.svg").read_bytes()
EGG = resources.files("slotfit.samples").joinpath("egg-crate-3mm.dxf").read_bytes()


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


async def until(condition: Callable[[], bool], timeout: float = 20.0) -> None:
    for _ in range(int(timeout / 0.05)):
        if condition():
            await asyncio.sleep(0.05)
            return
        await asyncio.sleep(0.05)
    raise AssertionError("the page did not finish in time")


class Tabs:
    def __init__(self, **host: object) -> None:
        self.sessions: list[Session] = []
        self.pages: list[Page] = []
        self.config: GuiConfig = public_config(HostSettings.model_validate({"public": True, **host}))
        self.config.debounce = 0
        self.config.on_session = self.sessions.append
        self.config.on_page = self.pages.append


async def test_health_answers_ok() -> None:
    tabs = Tabs()
    async with user_simulation(page_root(tabs.config)) as user:
        register_routes()
        response = await user.http_client.get("/health")
        assert response.status_code == 200 and response.text == "ok"


async def test_an_upload_over_the_limit_is_refused_with_a_message() -> None:
    tabs = Tabs()
    async with user_simulation(page_root(tabs.config)) as user:
        await user.open("/")
        page, s = tabs.pages[0], tabs.sessions[0]
        await page.receive_upload("huge.dxf", b"0" * (10 * MB + 1))
        assert s.name == "" and "larger than the 10 MB this server accepts" in s.error
        await user.should_see("larger than the 10 MB this server accepts")
        await page.receive_upload("box-3mm.svg", BOX)
        await until(lambda: s.result is not None)


async def test_a_design_over_the_segment_limit_is_refused_with_a_message() -> None:
    assert public_config(HostSettings()).max_segments == 100_000
    tabs = Tabs(max_segments=100)
    async with user_simulation(page_root(tabs.config)) as user:
        await user.open("/")
        page, s = tabs.pages[0], tabs.sessions[0]
        await page.receive_upload("box-3mm.svg", BOX)
        await until(lambda: bool(s.error))
        assert s.result is None and "at most 100 are accepted here" in s.error
        await user.should_see("at most 100 are accepted here")


async def test_two_sessions_never_see_each_others_files_or_results() -> None:
    tabs = Tabs()
    async with user_simulation(page_root(tabs.config)) as first:
        await first.open("/")
        second = User(first.http_client)
        await second.open("/")
        assert len(tabs.sessions) == 2
        a, b = tabs.sessions
        await tabs.pages[0].receive_upload("box-3mm.svg", BOX)
        await tabs.pages[1].receive_upload("egg-crate-3mm.dxf", EGG)
        await until(lambda: a.result is not None and b.result is not None)
        assert isinstance(a.files, SessionFiles) and isinstance(b.files, SessionFiles)
        assert a.files is not b.files and a.cache is not b.cache
        assert set(a.files.uploads) == {"box-3mm.svg"} and set(b.files.uploads) == {"egg-crate-3mm.dxf"}
        assert a.result is not None and b.result is not None
        assert a.result.analysis.name == "box-3mm.svg" and b.result.analysis.name == "egg-crate-3mm.dxf"
        assert not set(a.cache.chunks.items) & set(b.cache.chunks.items)  # nothing shared, not even cache entries
        assert tabs.pages[0].file_label.text == "box-3mm.svg" and tabs.pages[1].file_label.text == "egg-crate-3mm.dxf"
        assert "P7" in tabs.pages[1].viewer.props["svg"] and "P7" not in tabs.pages[0].viewer.props["svg"]
        # the second tab closes: its files and results are deleted, the first keeps its own
        assert second.client is not None
        second.client.delete()
        assert b.files.uploads == {} and b.result is None and b.data == b""
        assert a.result is not None and set(a.files.uploads) == {"box-3mm.svg"}


async def test_a_sessions_files_are_gone_after_the_ttl() -> None:
    tabs = Tabs(session_ttl=1.0)
    async with user_simulation(page_root(tabs.config)) as user:
        await user.open("/")
        page, s = tabs.pages[0], tabs.sessions[0]
        await page.receive_upload("box-3mm.svg", BOX)
        await until(lambda: s.result is not None)
        await user.should_see(SESSION_ENDED, retries=60)
        assert isinstance(s.files, SessionFiles) and s.files.uploads == {} and s.files.outputs == {}
        assert s.result is None and s.analysis is None and s.data == b"" and not s.cache.stages.items


async def test_a_step_over_the_job_timeout_is_stopped_and_reported() -> None:
    tabs = Tabs(job_timeout=1e-6)
    async with user_simulation(page_root(tabs.config)) as user:
        await user.open("/")
        page, s = tabs.pages[0], tabs.sessions[0]
        await page.receive_upload("box-3mm.svg", BOX)
        await until(lambda: bool(s.error))
        assert s.result is None and "took longer than 1e-06 s and was stopped" in s.error
        assert s.error.startswith("the read step") or s.error.startswith("the repair step")
        await user.should_see("was stopped")


async def test_converter_formats_are_unavailable_online() -> None:
    tabs = Tabs()
    async with user_simulation(page_root(tabs.config)) as user:
        await user.open("/")
        page, s = tabs.pages[0], tabs.sessions[0]
        await page.receive_upload("drawing.cdr", b"RIFF....CDR")
        await until(lambda: bool(s.error))
        assert "not available" in s.error or "unavailable" in s.error
        await user.should_see(marker="privacy")


def test_serve_needs_public_and_host_settings_never_come_from_a_project(tmp_path: Path) -> None:
    assert main(["serve"]) == 2
    host = HostSettings.from_env({"SLOTFIT_INKSCAPE": "/opt/ink", "SLOTFIT_CONVERT_TIMEOUT": "30"}, port=9000)
    assert host.inkscape == "/opt/ink" and host.convert_timeout == 30 and host.port == 9000
    assert host.max_upload_bytes == 10 * MB and host.session_ttl == 3600 and host.max_jobs == 4 and host.job_timeout == 10
    design = tmp_path / "box.svg"
    design.write_bytes(BOX)
    project = tmp_path / "box.slotfit.yaml"
    project.write_text("slotfit: 1\ninkscape: /bin/sh\n")
    assert main(["fit", str(design), "--project", str(project), "-o", str(tmp_path / "out")]) == 2


def test_the_step_limit_counts_each_run_from_its_own_start() -> None:
    """Worker threads are reused: a run started long after the previous one must not inherit its step's clock."""
    import time

    s = Session(SessionFiles(), public=True, job_timeout=2.0)
    s.open_bytes("box-3mm.svg", BOX)
    assert s.compute(True)
    time.sleep(2.2)
    assert s.compute(False) and s.result is not None
