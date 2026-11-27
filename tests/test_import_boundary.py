"""Import boundary (SPEC §13): who may import subprocess, slotfit.convert, OCP and NiceGUI."""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src" / "slotfit"


def module_name(path: Path) -> str:
    rel = path.relative_to(SRC.parent).with_suffix("")
    parts = list(rel.parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(), str(path))
    name = module_name(path)
    package = name if path.name == "__init__.py" else name.rsplit(".", 1)[0]
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package.split(".")
                base = base[: len(base) - (node.level - 1)]
                mod = ".".join(base + ([node.module] if node.module else []))
            else:
                mod = node.module or ""
            out.add(mod)
            out.update(f"{mod}.{a.name}" for a in node.names)
    return out


MODULES = {module_name(p): imports(p) for p in sorted(SRC.rglob("*.py"))}


def users(prefix: str) -> set[str]:
    return {m for m, imps in MODULES.items() if any(i == prefix or i.startswith(prefix + ".") for i in imps)}


def test_only_convert_imports_subprocess() -> None:
    assert set(users("subprocess")) <= {m for m in MODULES if m.startswith("slotfit.convert")}
    assert users("subprocess")  # the sandbox does


def test_convert_is_reached_only_through_its_entry_point() -> None:
    outside = {m for m in users("slotfit.convert") if not m.startswith("slotfit.convert")}
    assert outside == set()
    text = (SRC.parent.parent / "pyproject.toml").read_text()
    assert '[project.entry-points."slotfit.importers"]' in text and "slotfit.convert.importers:" in text


def test_convert_imports_no_geometry_module_and_no_nicegui() -> None:
    for m, imps in MODULES.items():
        if not m.startswith("slotfit.convert"):
            continue
        own = {i for i in imps if i.startswith("slotfit.") and not i.startswith(("slotfit.convert", "slotfit.workers"))}
        assert own == set(), (m, own)
        assert not any(i.startswith("nicegui") for i in imps), m


def test_only_the_topology_pass_imports_ocp() -> None:
    assert users("OCP") == {"slotfit.importers.steptopo"}


def test_only_gui_and_forms_import_nicegui() -> None:
    assert all(m.startswith(("slotfit.gui", "slotfit.forms")) for m in users("nicegui")), users("nicegui")
