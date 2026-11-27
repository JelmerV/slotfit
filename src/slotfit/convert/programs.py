"""The converter programs (SPEC §4.1.6), found on PATH or at their host-setting variables (§11.5)."""

from __future__ import annotations

import glob
import os
import re
import shutil
import sys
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


# Windows: Ghostscript's command-line program has another name, and neither installer puts its program on PATH, so
# their usual places under Program Files are looked at too
WINDOWS_NAMES = {"ghostscript": ("gswin64c", "gswin32c")}
WINDOWS_PLACES = {"inkscape": ("Inkscape/bin/inkscape.com",), "ghostscript": ("gs/gs*/bin/gswin64c.exe",)}


def find(key: str, platform: str = sys.platform) -> str:
    """The program's path, or '' when it is not on this computer."""
    prog = PROGRAMS[key]
    explicit = os.environ.get(prog.env_var, "").strip()
    if explicit:
        return explicit if os.path.isfile(explicit) and os.access(explicit, os.X_OK) else ""
    found = shutil.which(prog.exe) or ""
    return found or (_find_on_windows(key) if platform == "win32" else "")


def _version_order(path: str) -> list[tuple[int, str]]:
    return [(int(t), "") if t.isdigit() else (-1, t) for t in re.split(r"(\d+)", path)]  # gs10.05 after gs9.56


def _find_on_windows(key: str) -> str:
    for name in WINDOWS_NAMES.get(key, ()):
        if found := shutil.which(name):
            return found
    roots = dict.fromkeys(os.environ.get(var, "") for var in ("ProgramFiles", "ProgramFiles(x86)"))
    for root in filter(None, roots):
        for pattern in WINDOWS_PLACES.get(key, ()):
            hits = sorted(glob.glob(os.path.join(root, pattern)), key=_version_order)
            if hits:
                return os.path.normpath(hits[-1])  # the newest installed version
    return ""


def timeout() -> float:
    try:
        return max(1.0, float(os.environ.get(TIMEOUT_VAR, "60")))
    except ValueError:
        return 60.0


def display() -> str:
    return os.environ.get("DISPLAY", "")


def needs_xvfb(platform: str = sys.platform) -> bool:
    """Inkscape's import needs a display: Windows and macOS always have one, an X11 system only with DISPLAY set."""
    return platform not in ("win32", "darwin") and not display()


def path_env() -> str:
    return os.environ.get("PATH", os.defpath)
