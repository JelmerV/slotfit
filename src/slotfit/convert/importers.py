"""Converter importers, registered through the ``slotfit.importers`` entry point (SPEC §4.1.6).

Each turns a file into SVG, PDF or DXF bytes with a program on this computer; the core then reads those bytes with
its own importer (``converts_to``). Under ``slotfit serve --public`` they are unavailable and never start a program.
"""

from __future__ import annotations

import shutil
from functools import lru_cache
from typing import Any

from slotfit.convert.programs import PROGRAMS, display, find, needs_xvfb, path_env, timeout
from slotfit.convert.sandbox import ConversionError, Plan, run, version

ONLINE = "not available online (converter formats need a program on your own computer)"


def _job(plan: Plan, data: bytes, progress: Any = None) -> bytes:
    return run(plan, data)


def _version_job(argv: tuple[str, ...], path: str, disp: str, progress: Any = None) -> str:
    return version(argv, path, disp)


@lru_cache(maxsize=16)
def program_version(path: str) -> str:
    """Asked once per process, in the worker pool."""
    from slotfit import workers

    try:
        text: str = workers.run(_version_job, (path, "--version"), path_env(), display())
    except Exception:
        return ""
    return text


class _Converter:
    key = ""
    label = ""
    suffixes: tuple[str, ...] = ()
    program = ""
    converts_to = ""
    failure_hint = ""

    def available(self, options: Any) -> tuple[bool, str]:
        if getattr(options, "public", False):
            return False, ONLINE
        path = find(self.program)
        if not path:
            return False, PROGRAMS[self.program].install
        if self.program == "inkscape" and needs_xvfb() and not shutil.which("xvfb-run"):
            return False, "xvfb-run (Xvfb), because Inkscape's import needs a display"
        return True, f"{path} ({program_version(path) or 'version unknown'})"

    def accepts(self, data: bytes) -> bool:
        return True

    def identity(self) -> str:
        path = find(self.program)
        return f"{self.program} {program_version(path)}" if path else self.program

    def argv(self, path: str) -> tuple[str, ...]:
        raise NotImplementedError

    def plan(self, name: str) -> Plan:
        path = find(self.program)
        if not path:
            raise ConversionError(f"{self.label} files need {PROGRAMS[self.program].install}")
        suffix = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
        return Plan(
            argv=self.argv(path),
            input_name="input" + suffix,
            output_name="output." + self.converts_to,
            timeout=timeout(),
            path_env=path_env(),
            display=display(),
            program=PROGRAMS[self.program].exe,
            extra_outputs=("input." + self.converts_to,),
        )

    def convert(self, data: bytes, name: str, options: Any) -> bytes:
        """Run the program in the worker pool; raises ConversionError with the program's message."""
        from slotfit import workers

        if getattr(options, "public", False):
            raise ConversionError(ONLINE)
        try:
            out: bytes = workers.run(_job, self.plan(name), data)
        except ConversionError as exc:
            hint = f"; {self.failure_hint}" if self.failure_hint else ""
            raise ConversionError(f"{exc}{hint}") from exc
        return out


class _Inkscape(_Converter):
    program = "inkscape"
    converts_to = "svg"

    def argv(self, path: str) -> tuple[str, ...]:
        cmd = (path, "--export-type=svg", "--export-plain-svg", "--export-filename={out}", "{in}")
        if needs_xvfb():
            return ("xvfb-run", "-a", *cmd)  # Inkscape's import needs a display
        return cmd


class CdrImporter(_Inkscape):
    key = "cdr"
    label = "CorelDRAW"
    suffixes = (".cdr",)


class WmfImporter(_Inkscape):
    key = "wmf"
    label = "WMF"
    suffixes = (".wmf",)


class EmfImporter(_Inkscape):
    key = "emf"
    label = "EMF"
    suffixes = (".emf",)


class _Ghostscript(_Converter):
    program = "ghostscript"
    converts_to = "pdf"

    def argv(self, path: str) -> tuple[str, ...]:
        return (path, "-q", "-dSAFER", "-dBATCH", "-dNOPAUSE", "-dEPSCrop", "-sDEVICE=pdfwrite", "-o", "{out}", "{in}")


class EpsImporter(_Ghostscript):
    key = "eps"
    label = "EPS"
    suffixes = (".eps",)


class PsImporter(_Ghostscript):
    key = "ps"
    label = "PostScript"
    suffixes = (".ps",)


class LegacyAiImporter(_Ghostscript):
    key = "ai_legacy"
    label = "Illustrator (not PDF-based)"
    suffixes = (".ai",)
    failure_hint = "save it as PDF-compatible .ai, PDF or SVG"

    def accepts(self, data: bytes) -> bool:
        return not data[:1024].lstrip().startswith(b"%PDF")


class DwgImporter(_Converter):
    key = "dwg"
    label = "DWG"
    suffixes = (".dwg",)
    program = "dwg2dxf"
    converts_to = "dxf"

    def argv(self, path: str) -> tuple[str, ...]:
        # LibreDWG's usage: dwg2dxf [-v[0-9]] [-y] [--as rNNNN] [-m|--minimal] [-b|--binary] [-o dxffile] dwgfile
        return (path, "-y", "-o", "{out}", "{in}")
