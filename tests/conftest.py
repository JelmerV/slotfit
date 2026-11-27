"""Environment-dependent tests skip only when their program or extra is missing (SPEC §13)."""

from __future__ import annotations

import importlib.util
import os
import shutil

import pytest


def _missing(marker: str) -> str:
    if marker == "needs_inkscape":
        if not (os.environ.get("SLOTFIT_INKSCAPE") or shutil.which("inkscape")):
            return "Inkscape is not installed"
        if not os.environ.get("DISPLAY") and not shutil.which("xvfb-run"):
            return "xvfb-run (Xvfb) is not installed and there is no display"
        return ""
    if marker == "needs_ghostscript":
        return "" if (os.environ.get("SLOTFIT_GHOSTSCRIPT") or shutil.which("gs")) else "Ghostscript is not installed"
    if marker == "needs_dwg2dxf":
        return "" if (os.environ.get("SLOTFIT_DWG2DXF") or shutil.which("dwg2dxf")) else "LibreDWG's dwg2dxf is not installed"
    if marker == "needs_step":
        return "" if importlib.util.find_spec("OCP") is not None else "the step extra (cadquery-ocp) is not installed"
    return ""


def pytest_runtest_setup(item: pytest.Item) -> None:
    for marker in ("needs_inkscape", "needs_ghostscript", "needs_dwg2dxf", "needs_step"):
        if item.get_closest_marker(marker) is not None:
            reason = _missing(marker)
            if reason:
                pytest.skip(f"{marker}: {reason}")


@pytest.fixture(scope="session", autouse=True)
def _stop_workers() -> object:
    yield None
    from slotfit import workers

    workers.shutdown()
