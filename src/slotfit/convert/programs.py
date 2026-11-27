"""The converter programs (SPEC §4.1.6), found on PATH or at their host-setting variables (§11.5)."""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass

TIMEOUT_VAR = "SLOTFIT_CONVERT_TIMEOUT"


@dataclass(frozen=True)
class Program:
    key: str
    exe: str
    env_var: str
    install: str


PROGRAMS: dict[str, Program] = {
    "inkscape": Program("inkscape", "inkscape", "SLOTFIT_INKSCAPE", "Inkscape ≥ 1.0 (and Xvfb's xvfb-run without a display)"),
    "ghostscript": Program("ghostscript", "gs", "SLOTFIT_GHOSTSCRIPT", "Ghostscript (gs)"),
    "dwg2dxf": Program("dwg2dxf", "dwg2dxf", "SLOTFIT_DWG2DXF", "LibreDWG's dwg2dxf"),
}


def find(key: str) -> str:
    """The program's path, or '' when it is not on this computer."""
    prog = PROGRAMS[key]
    explicit = os.environ.get(prog.env_var, "").strip()
    if explicit:
        return explicit if os.path.isfile(explicit) and os.access(explicit, os.X_OK) else ""
    return shutil.which(prog.exe) or ""


def timeout() -> float:
    try:
        return max(1.0, float(os.environ.get(TIMEOUT_VAR, "60")))
    except ValueError:
        return 60.0


def display() -> str:
    return os.environ.get("DISPLAY", "")


def path_env() -> str:
    return os.environ.get("PATH", os.defpath)
