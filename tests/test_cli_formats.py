"""`slotfit formats` (SPEC §2.1)."""

from __future__ import annotations

import pytest

from slotfit.cli import main


def test_formats_lists_every_format_and_how_it_is_read(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", "/nonexistent")
    monkeypatch.setenv("ProgramFiles", "/nonexistent")  # Windows' install places
    monkeypatch.setenv("ProgramFiles(x86)", "/nonexistent")
    for var in ("SLOTFIT_INKSCAPE", "SLOTFIT_GHOSTSCRIPT", "SLOTFIT_DWG2DXF"):
        monkeypatch.delenv(var, raising=False)
    assert main(["formats"]) == 0
    out = capsys.readouterr().out
    for suffix in (
        ".dxf",
        ".svg",
        ".svgz",
        ".pdf",
        ".ai",
        ".lbrn",
        ".lbrn2",
        ".step",
        ".stp",
        ".iges",
        ".igs",
        ".cdr",
        ".wmf",
        ".emf",
        ".eps",
        ".ps",
        ".dwg",
    ):
        assert suffix in out, suffix
    lines = {line.split()[0]: line for line in out.splitlines()}
    assert "built in" in lines["DXF"]
    assert "unavailable: install LibreDWG's dwg2dxf" in lines["DWG"]
    assert "unavailable: install Ghostscript" in lines["EPS"]
    assert "unavailable: install Inkscape" in lines["CorelDRAW"]


def test_formats_shows_program_paths_when_installed(
    capsys: pytest.CaptureFixture[str], tmp_path: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pathlib import Path

    from tests.fixtures import standin

    folder = Path(str(tmp_path)) / "bin"
    prog = standin.install(folder, "gs", b"")
    monkeypatch.setenv("SLOTFIT_GHOSTSCRIPT", str(prog))
    assert main(["formats"]) == 0
    out = capsys.readouterr().out
    eps = next(line for line in out.splitlines() if line.startswith("EPS"))
    assert str(prog) in eps and "Stand-in 1.0" in eps


def test_bad_usage_exits_2() -> None:
    assert main(["--no-such-option"]) == 2
