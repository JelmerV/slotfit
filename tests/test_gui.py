"""The page (SPEC §9) through NiceGUI's simulated user. — GUI."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from pathlib import Path

import pytest
from nicegui import ui
from nicegui.testing.user_simulation import user_simulation

from slotfit.cli import main
from slotfit.files import LocalFiles
from slotfit.gui.page import GuiConfig, page_root
from slotfit.gui.session import Session

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


async def until(condition: Callable[[], bool], timeout: float = 20.0) -> None:
    """Wait for background work (the pipeline runs in a worker thread)."""
    for _ in range(int(timeout / 0.05)):
        if condition():
            await asyncio.sleep(0.05)  # let the page refresh after the run
            return
        await asyncio.sleep(0.05)
    raise AssertionError("the page did not finish in time")


def config(folder: Path, sessions: list[Session]) -> GuiConfig:
    return GuiConfig(files=lambda: LocalFiles(folder), debounce=0, on_session=sessions.append)


def table_rows(user: object, marker: str) -> list[dict[str, str]]:
    elements = user.find(marker=marker).elements  # type: ignore[attr-defined]
    table = next(iter(elements))
    assert isinstance(table, ui.table)
    return list(table.rows)


async def test_the_box_sample_at_4_mm_reads_3_to_4_on_every_finger_edge(tmp_path: Path) -> None:
    sessions: list[Session] = []
    async with user_simulation(page_root(config(tmp_path, sessions))) as user:
        await user.open("/")
        user.find(marker="sample:box").click()
        s = sessions[0]
        await until(lambda: s.result is not None)
        user.find(marker="group:0:target").clear().type("4")
        await until(lambda: s.result is not None and s.result.groups[0].target == 4.0)
        rows = [r for r in table_rows(user, "features") if r["kind"] == "Finger edge"]
        assert rows and all(r["size"] == "3.00 → 4.00" for r in rows)


async def test_the_standard_flow_takes_five_interactions_and_writes_what_cli_fit_writes(tmp_path: Path) -> None:
    sessions: list[Session] = []
    gui_dir = tmp_path / "gui"
    gui_dir.mkdir()
    interactions = 0
    async with user_simulation(page_root(config(gui_dir, sessions))) as user:
        await user.open("/")
        user.find(marker="sample:box").click()  # 1: open the box sample
        interactions += 1
        s = sessions[0]
        await until(lambda: s.result is not None)
        user.find(marker="group:0:target").clear().type("4")  # 2: thickness 4
        interactions += 1
        await until(lambda: s.result is not None and s.result.groups[0].target == 4.0)
        process = user.find(marker="machine:process")  # 3: process router (one click on its radio button)
        process.target = "router"
        process.click()
        interactions += 1
        await until(lambda: s.result is not None and s.result.project.machine.process == "router")
        user.find(marker="export").click()  # 4: Export
        user.find(marker="export:confirm").click()  # 5: write
        interactions += 2
        await until(lambda: any(gui_dir.iterdir()))
    assert interactions <= 5
    sample = tmp_path / "box-3mm.svg"
    from importlib import resources

    sample.write_bytes(resources.files("slotfit.samples").joinpath("box-3mm.svg").read_bytes())
    cli_dir = tmp_path / "cli"
    assert main(["fit", str(sample), "--thickness", "4", "--process", "router", "-o", str(cli_dir)]) in (0, 1)
    gui_files = {p.name: p.read_bytes() for p in gui_dir.iterdir()}
    cli_files = {p.name: p.read_bytes() for p in cli_dir.iterdir()}
    assert sorted(gui_files) == sorted(cli_files)
    for name, data in cli_files.items():
        assert gui_files[name] == data, name


async def test_tagging_two_edges_adds_a_feature_to_the_list(tmp_path: Path) -> None:
    from slotfit.exporters import PRESETS, write
    from tests.test_project_files import plate

    design = tmp_path / "plate.dxf"
    design.write_bytes(write(plate(), "dxf", PRESETS["simple"]))
    sessions: list[Session] = []
    async with user_simulation(page_root(config(tmp_path, sessions))) as user:
        await user.open("/")
        user.find(marker="open").click()
        user.find(marker="open:path").type(str(design))
        user.find(marker="open:go").click()
        s = sessions[0]
        await until(lambda: s.result is not None)
        user.find(marker="design").clear().type("12")
        await until(lambda: s.result is not None and s.result.project.detect.design == 12)
        before = [r for r in table_rows(user, "features") if r["kind"] == "Notch"]
        assert before == []
        user.find(marker="view:tag").click()
        assert s.analysis is not None
        outer = s.analysis.drawing.parts[0].outer.segs
        bottom = next(k for k, seg in enumerate(outer) if seg.a[1] == 8.0 and seg.b[1] == 8.0)
        edge = next(k for k, seg in enumerate(outer) if seg.a == (0.0, 0.0) or seg.b == (40.0, 0.0))
        viewer = user.find(marker="viewer")
        viewer.trigger("select", f"edge:P1:0:{bottom}")
        viewer.trigger("select", f"edge:P1:0:{edge}")
        await user.should_see(marker="tag:notch")
        user.find(marker="tag:notch").click()
        await until(lambda: s.result is not None and any(f.kind == "notch" for f in s.result.features))
        rows = [r for r in table_rows(user, "features") if r["kind"] == "Notch"]
        assert len(rows) == 1 and rows[0]["id"].startswith("P1.notch")
        assert s.project.manual and s.project.manual[0].kind == "notch"


async def test_selecting_a_feature_opens_its_override_form(tmp_path: Path) -> None:
    sessions: list[Session] = []
    async with user_simulation(page_root(config(tmp_path, sessions))) as user:
        await user.open("/")
        user.find(marker="sample:box").click()
        s = sessions[0]
        await until(lambda: s.result is not None)
        assert s.result is not None
        fid = s.result.features[0].id
        user.find(marker="viewer").trigger("select", fid)
        await user.should_see(marker="feature:title")
        user.find(marker="feature:enabled").click()
        await until(lambda: any(o.enabled is False for o in s.project.features))
        assert s.project.features[0].key == s.result.features[0].key
        user.find(marker="feature:reset").click()
        await until(lambda: not s.project.features)


async def test_the_lists_and_the_report_show_every_repair_skip_link_and_problem_of_the_messy_files(
    tmp_path: Path,
) -> None:
    from slotfit.settings import FeatureOverride, dump_project
    from tests.fixtures.messy import messy_cases

    sessions: list[Session] = []
    async with user_simulation(page_root(config(tmp_path, sessions))) as user:
        await user.open("/")
        s = sessions[0]
        checked = {"repairs": 0, "skipped": 0, "links": 0, "problems": 0}
        for name, res, data, project in messy_cases():
            design = tmp_path / f"{name}.dxf"
            design.write_bytes(data)
            p = project.model_copy(deep=True)
            p.source.file = design.name
            first = res.features[0]  # switch one feature off so the case has skipped features and missing mates
            p.features = [FeatureOverride(key=first.key, enabled=False)]
            proj = tmp_path / f"{name}.slotfit.yaml"
            proj.write_text(dump_project(p))
            done = s.generation
            user.find(marker="open").click()
            user.find(marker="open:path").clear().type(str(proj))
            user.find(marker="open:go").click()
            target = design.name

            def opened(d: int = done, want: str = target) -> bool:
                return s.generation > d and s.result is not None and s.name == want

            await until(opened)
            r = s.result
            assert r is not None
            repairs = table_rows(user, "repairs")
            features = {row["id"]: row for row in table_rows(user, "features")}
            problems = [row["message"] for row in table_rows(user, "problems")]
            for rec in r.repairs:
                assert any(row["kind"] == rec.kind.replace("_", " ") for row in repairs), (name, rec.kind)
                checked["repairs"] += 1
            for f in r.features:
                after = r.after.get(f.id)
                if getattr(after, "status", "") in ("skipped", "rolled back") or not f.enabled:
                    assert features[f.id]["status"] in ("skipped", "rolled back", "off"), (name, f.id)
                    checked["skipped"] += 1
                if f.position is not None:
                    assert features[f.id]["position"].startswith(f.position.reference), (name, f.id)
                    checked["links"] += 1
            for prob in r.problems:
                assert prob.message in problems, (name, prob.message)
                checked["problems"] += 1
            report = s.export_files(design=False, compare=False, project=False)
            text = next(v for k, v in report.items() if k.endswith(".report.md")).decode("utf-8")
            for rec in r.repairs:
                assert rec.message in text, (name, rec.message)
            for f in r.features:
                if getattr(r.after.get(f.id), "status", "") in ("skipped", "rolled back"):
                    assert f.id in text.split("## Skipped features")[1], (name, f.id)
                if f.position is not None and f.position.on:
                    assert f"{f.position.reference} " in text and f.id in text
            for prob in r.problems:
                assert prob.message in text, (name, prob.message)
        assert all(n > 0 for n in checked.values()), checked


async def test_a_corner_clicked_in_tag_mode_takes_a_mode(tmp_path: Path) -> None:
    sessions: list[Session] = []
    async with user_simulation(page_root(config(tmp_path, sessions))) as user:
        await user.open("/")
        user.find(marker="sample:box").click()
        s = sessions[0]
        await until(lambda: s.result is not None)
        user.find(marker="view:tag").click()
        assert s.analysis is not None
        from slotfit.corners import concave_corners

        part = s.analysis.drawing.parts[0]
        k = concave_corners(part.outer)[0]
        user.find(marker="viewer").trigger("select", f"corner:{part.label}:0:{k}")
        await user.should_see(marker="corner:fillet")
        user.find(marker="corner:fillet").click()
        await until(lambda: bool(s.project.corners) and s.result is not None)
        assert s.project.corners[0].mode == "fillet"
