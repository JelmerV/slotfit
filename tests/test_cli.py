"""The command line (SPEC §2.1). — CLI: inspect, fit, new; exit codes; output names; determinism."""

from __future__ import annotations

import io
import shutil
import sys
from pathlib import Path

import pytest

from slotfit.cli import main

SAMPLES = Path(__file__).resolve().parent.parent / "src" / "slotfit" / "samples"


@pytest.fixture
def box(tmp_path: Path) -> Path:
    src = tmp_path / "box-3mm.svg"
    shutil.copy(SAMPLES / "box-3mm.svg", src)
    return src


@pytest.fixture
def crate(tmp_path: Path) -> Path:
    src = tmp_path / "egg-crate-3mm.dxf"
    shutil.copy(SAMPLES / "egg-crate-3mm.dxf", src)
    return src


def files(folder: Path) -> dict[str, bytes]:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


def test_inspect_prints_and_writes_the_report(box: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "inspect"
    assert main(["inspect", str(box), "-o", str(out)]) == 0
    text = capsys.readouterr().out
    assert "box-3mm.svg: 6 parts, 24 features (24 enabled)" in text
    assert "3 duplicate lines removed" in text and "3 mm sheet: design 3.00 mm" in text
    assert sorted(files(out)) == ["box-3mm.report.md", "box-3mm.report.svg"]
    assert "| P1.finger_edge.1 | finger_edge |" in (out / "box-3mm.report.md").read_text()
    assert (out / "box-3mm.report.svg").read_text().startswith("<svg")


def test_inspect_options(box: Path, tmp_path: Path) -> None:
    assert main(["inspect", str(box), "--quality", "rough", "--page", "1", "-o", str(tmp_path / "x")]) == 0


def test_fit_output_names_and_contents(box: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    assert main(["fit", str(box), "--thickness", "4", "--process", "router", "--tool", "3", "-o", str(out)]) == 0
    assert sorted(files(out)) == ["box-3mm-4mm.compare.svg", "box-3mm-4mm.report.md", "box-3mm-4mm.svg", "box-3mm.slotfit.yaml"]
    project = (out / "box-3mm.slotfit.yaml").read_text()
    assert project.startswith("slotfit: 1\n") and "target: 4.0" in project and "process: router" in project
    assert "4.00" in (out / "box-3mm-4mm.report.md").read_text()


def test_fit_formats_layers_and_per_part(crate: Path, tmp_path: Path) -> None:
    out = tmp_path / "a"
    assert main(["fit", str(crate), "--thickness", "4.5", "-o", str(out)]) == 0
    assert "egg-crate-3mm-4.5mm.dxf" in files(out)  # same format as the input
    out = tmp_path / "b"
    assert main(["fit", str(crate), "--thickness", "4", "--format", "svg", "--layers", "cam", "-o", str(out)]) == 0
    svg = (out / "egg-crate-3mm-4mm.svg").read_text()
    assert 'inkscape:label="OUTLINE"' in svg
    out = tmp_path / "c"
    assert main(["fit", str(crate), "--thickness", "4", "--per-part", "-o", str(out)]) == 0
    parts = sorted(n for n in files(out) if n.startswith("egg-crate-3mm-4mm/"))
    assert parts == [f"egg-crate-3mm-4mm/P{i}.dxf" for i in range(1, 8)]


def test_fit_group_design_fit_and_anchor_options(crate: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "g"
    assert main(["fit", str(crate), "--group", "3 mm sheet=5", "--fit", "0.12", "--anchor", "inside", "-o", str(out)]) == 0
    project = (out / "egg-crate-3mm.slotfit.yaml").read_text()
    assert "target: 5.0" in project and "fit: 0.12" in project and "depth_anchor: keep_inside" in project
    assert (
        main(
            [
                "fit",
                str(crate),
                "--design",
                "3",
                "--thickness",
                "4",
                "--kerf",
                "0.15",
                "--corners",
                "none",
                "--allowance",
                "0.1",
                "-o",
                str(out),
            ]
        )
        == 0
    )


def test_fit_twice_gives_byte_identical_files(box: Path, tmp_path: Path) -> None:
    a, b = tmp_path / "1", tmp_path / "2"
    for out in (a, b):
        assert main(["fit", str(box), "--thickness", "4", "-o", str(out)]) == 0
    assert files(a) == files(b)


def test_a_console_without_the_characters_shows_them_as_question_marks(
    box: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="cp1252"))  # a Windows pipe: strict, no "→"
    assert main(["fit", str(box), "--thickness", "4", "-o", str(tmp_path / "out")]) == 0
    sys.stdout.flush()
    assert "3.00 ? 4.00 mm" in raw.getvalue().decode("cp1252")


def test_the_input_is_never_overwritten(box: Path, tmp_path: Path) -> None:
    before = box.read_bytes()
    out = tmp_path / "trap"
    out.mkdir()
    (out / "box-3mm-4mm.svg").symlink_to(box)  # an output path that is the input
    assert main(["fit", str(box), "--thickness", "4", "-o", str(out)]) == 2
    assert box.read_bytes() == before
    assert main(["fit", str(box), "--thickness", "4", "-o", str(box.parent)]) == 0
    assert box.read_bytes() == before


@pytest.mark.parametrize(
    "argv",
    [
        ["fit", "missing.svg", "-o", "x"],
        ["fit", "{box}", "--tool", "-1", "-o", "{out}"],
        ["fit", "{box}", "--group", "9 mm sheet=4", "-o", "{out}"],
        ["fit", "{box}", "--fit", "tight", "-o", "{out}"],
        ["fit", "{box}", "--project", "{bad}", "-o", "{out}"],
        ["fit", "{box}"],
        ["fit", "{junk}", "-o", "{out}"],
        ["inspect", "{png}"],
        ["new", "boat", "-o", "{out}/x.svg"],
        ["new", "finger_box", "--set", "fingers=3", "-o", "{out}/x.svg"],
        ["new", "egg_crate", "--inside", "-o", "{out}/x.svg"],
        ["new", "finger_box", "--size", "big", "-o", "{out}/x.svg"],
        ["frobnicate"],
    ],
)
def test_bad_usage_unreadable_input_and_invalid_settings_exit_2(argv: list[str], box: Path, tmp_path: Path) -> None:
    bad = tmp_path / "bad.slotfit.yaml"
    bad.write_text("machine: {process: router}\n")
    junk = tmp_path / "junk.xyz"
    junk.write_text("nothing")
    png = tmp_path / "photo.png"
    png.write_bytes(b"\x89PNG")
    args = [a.format(box=box, out=tmp_path / "out", bad=bad, junk=junk, png=png) for a in argv]
    assert main(args) == 2


def test_new_writes_a_template(tmp_path: Path) -> None:
    svg = tmp_path / "box.svg"
    assert main(["new", "finger_box", "--size", "200x150x100", "--thickness", "4", "-o", str(svg)]) == 0
    assert svg.read_text().startswith("<?xml")
    dxf = tmp_path / "tray.dxf"
    assert main(["new", "tray", "--inside", "--set", "rows=3", "--set", "columns=2", "-o", str(dxf)]) == 0
    assert b"LWPOLYLINE" in dxf.read_bytes()
    forced = tmp_path / "crate.dxf"
    assert main(["new", "egg_crate", "--format", "svg", "-o", str(forced)]) == 0
    assert forced.read_text().startswith("<?xml")
    again = tmp_path / "again.svg"
    assert main(["new", "finger_box", "--size", "200x150x100", "--thickness", "4", "-o", str(again)]) == 0
    assert again.read_bytes() == svg.read_bytes()
    assert main(["new", "tab_box", "--set", "fastening=M3", "--set", "labels=true", "-o", str(tmp_path / "t.svg")]) == 2


def test_version_and_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--version"]) == 0
    assert "slotfit" in capsys.readouterr().out
    assert main(["--help"]) == 0


def test_bare_slotfit_and_a_file_open_the_gui(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import slotfit.gui

    calls: list[tuple[str, int, bool]] = []
    monkeypatch.setattr(slotfit.gui, "run_gui", lambda file, port, show: calls.append((file, port, show)))
    assert main([]) == 0
    design = tmp_path / "box.svg"
    design.write_text("<svg/>")
    assert main([str(design), "--no-browser", "--port", "9000"]) == 0
    assert main(["gui", str(design)]) == 0
    assert main(["--no-browser", "--port", "9001"]) == 0
    assert calls == [("", 8080, True), (str(design), 9000, False), (str(design), 8080, True), ("", 9001, False)]
    assert main(["gui", str(tmp_path / "missing.svg")]) == 2
