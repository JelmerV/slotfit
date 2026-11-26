"""Importers (SPEC §4.1): picked by suffix (and for ``.ai`` by content); extendable through ``slotfit.importers``."""

from __future__ import annotations

from pathlib import PurePath

from slotfit.importers.base import UNIT_MM, Importer, ImportFailure, ImportOptions, RawDrawing, RawSegment
from slotfit.registry import Registry

RASTER_SUFFIXES = (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".tif", ".tiff", ".webp")
MESH_SUFFIXES = (".stl", ".3mf", ".obj")

IMPORTERS: Registry[Importer] = Registry("importer", "slotfit.importers")


def _register_builtins() -> None:
    from slotfit.importers.dxf import DxfImporter
    from slotfit.importers.svg import SvgImporter

    builtins: list[Importer] = [DxfImporter(), SvgImporter()]
    for imp in builtins:
        IMPORTERS.add(imp.key, imp)


_register_builtins()


def suffix_of(name: str) -> str:
    return PurePath(name).suffix.lower()


def find_importer(name: str, data: bytes, options: ImportOptions) -> Importer:
    """The importer for a file, or ImportFailure saying why there is none or what to install."""
    suffix = suffix_of(name)
    if suffix in RASTER_SUFFIXES:
        raise ImportFailure(f"{name}: raster images cannot be re-fitted: trace it to vectors first")
    if suffix in MESH_SUFFIXES:
        raise ImportFailure(f"{name}: mesh formats (STL, 3MF, OBJ) are not supported yet; export the flat parts as DXF")
    candidates = [imp for _, imp in IMPORTERS.items() if suffix in imp.suffixes]
    if not candidates:
        known = ", ".join(sorted({s for _, imp in IMPORTERS.items() for s in imp.suffixes}))
        raise ImportFailure(f"{name}: unknown file type {suffix or '(none)'!r}; known: {known}")
    for imp in candidates:
        if imp.accepts(data):
            ok, how = imp.available(options)
            if not ok:
                raise ImportFailure(f"{name}: {imp.label} files need {how}")
            return imp
    raise ImportFailure(f"{name}: no importer accepts this {suffix} file")


def read_file(data: bytes, name: str, options: ImportOptions) -> RawDrawing:
    return find_importer(name, data, options).read(data, name, options)


def apply_units(raw: RawDrawing, units: str, scale: float) -> RawDrawing:
    """Re-interpret the file's units (SPEC §4.1.7): scale by value(units) / value(unit it was read in)."""
    if units == "auto":
        return raw
    read_in = raw.units if raw.units in UNIT_MM else "mm"
    k = scale if units == "scale" else UNIT_MM[units] / UNIT_MM[read_in]
    out = raw.scaled(k)
    out.units = units if units in UNIT_MM else read_in
    return out


__all__ = [
    "IMPORTERS",
    "ImportFailure",
    "ImportOptions",
    "Importer",
    "RawDrawing",
    "RawSegment",
    "apply_units",
    "find_importer",
    "read_file",
]
