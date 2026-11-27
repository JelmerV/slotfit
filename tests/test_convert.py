"""External converters (SPEC §4.1.6). — Converters: stand-in programs, the sandbox, the cache, and real programs."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
import yaml

from slotfit.cache import SessionCache
from slotfit.convert.programs import needs_xvfb
from slotfit.convert.sandbox import OS_KEEP
from slotfit.importers import IMPORTERS, ImportFailure, ImportOptions, find_importer, read_file
from slotfit.repair import repair
from slotfit.settings import Project, Size, TabBoxSettings
from slotfit.templates import TEMPLATES
from slotfit.templates.build import TemplateResult
from tests.fixtures import standin
from tests.fixtures.writers import pdf_bytes
from tests.helpers import assert_same_geometry, drawing_segments

SVG_OUT = (
    b'<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" '
    b'width="100mm" height="50mm" viewBox="0 0 100 50"><g inkscape:groupmode="layer" inkscape:label="Layer A">'
    b'<rect x="10" y="10" width="30" height="20" stroke="#ff0000" fill="none"/></g></svg>'
)
DXF_OUT_TEXT = (
    "0\nSECTION\n2\nHEADER\n9\n$INSUNITS\n70\n4\n0\nENDSEC\n"
    "0\nSECTION\n2\nENTITIES\n0\nLINE\n8\n0\n10\n0\n20\n0\n11\n10\n21\n0\n0\nENDSEC\n0\nEOF\n"
)
ALLOWED_ENV = {"PATH", "LC_ALL", "HOME", "TMPDIR", "TMP", "TEMP", "DISPLAY", *OS_KEEP}
SHELL_ENV = {"PWD", "SHLVL", "_"} | ({"PROMPT"} if sys.platform == "win32" else set())  # what a shell adds itself


@pytest.fixture
def bin_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "bin"
    folder.mkdir()
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("SECRET_TOKEN", "do-not-leak")
    monkeypatch.setenv("DISPLAY", ":99")
    for var in ("ProgramFiles", "ProgramFiles(x86)"):  # where a converter could be found on Windows: empty here
        monkeypatch.setenv(var, str(tmp_path / "no-programs"))
    for var in ("SLOTFIT_INKSCAPE", "SLOTFIT_GHOSTSCRIPT", "SLOTFIT_DWG2DXF", "SLOTFIT_CONVERT_TIMEOUT"):
        monkeypatch.delenv(var, raising=False)
    return folder


def test_inkscape_arguments_clean_environment_and_folder(bin_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    prog = standin.install(bin_dir, "inkscape", SVG_OUT)
    monkeypatch.setenv("SLOTFIT_INKSCAPE", str(prog))
    raw = read_file(b"fake corel bytes", "design.cdr", ImportOptions(cache=SessionCache()))
    assert raw.format == "cdr"
    assert {r.layer for r in raw.segments} == {"Layer A"}  # layer names survive as groups
    (call,) = standin.calls(bin_dir)
    tmp = call["cwd"]
    assert call["argv"] == [
        "--export-type=svg",
        "--export-plain-svg",
        "--export-filename=" + os.path.join(tmp, "output.svg"),
        os.path.join(tmp, "input.cdr"),
    ]
    env = call["env"]
    assert {k for k in env if not k.startswith("=")} - SHELL_ENV <= ALLOWED_ENV  # "=C:" is Windows' cwd of drive C
    assert "SECRET_TOKEN" not in env
    assert env["HOME"] == tmp and env["TMPDIR"] == tmp and env["DISPLAY"] == ":99"
    assert env["LC_ALL"] == "C.UTF-8"
    assert not Path(tmp).exists()  # the folder is deleted afterwards


def test_xvfb_run_wraps_inkscape_without_a_display(bin_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    prog = standin.install(bin_dir, "inkscape", SVG_OUT)
    standin.install_xvfb(bin_dir)
    monkeypatch.setenv("SLOTFIT_INKSCAPE", str(prog))
    monkeypatch.delenv("DISPLAY")
    read_file(b"wmf bytes", "clip.wmf", ImportOptions(cache=SessionCache()))
    rows = standin.calls(bin_dir)
    if not needs_xvfb():  # Windows and macOS always have a display: Inkscape runs as it is
        assert [r["prog"] for r in rows] == ["inkscape"]
        return
    assert [r["prog"] for r in rows] == ["xvfb-run", "inkscape"]
    assert rows[0]["argv"][:2] == ["-a", str(prog)]
    assert "DISPLAY" not in rows[1]["env"]


def test_missing_xvfb_run_is_reported_like_a_missing_program(bin_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    prog = standin.install(bin_dir, "inkscape", SVG_OUT)
    monkeypatch.setenv("SLOTFIT_INKSCAPE", str(prog))
    monkeypatch.delenv("DISPLAY")
    monkeypatch.setenv("PATH", str(bin_dir))
    if not needs_xvfb():  # Windows and macOS always have a display
        assert find_importer("clip.emf", b"", ImportOptions()).key == "emf"
        return
    with pytest.raises(ImportFailure, match="xvfb-run"):
        find_importer("clip.emf", b"", ImportOptions())


def test_ghostscript_arguments_and_pdf_result(bin_dir: Path) -> None:
    res = TEMPLATES.get("egg_crate").generate(TEMPLATES.get("egg_crate").Settings())
    standin.install(bin_dir, "gs", pdf_bytes(res.drawing))
    raw = read_file(b"%!PS-Adobe-3.0 EPSF-3.0", "art.eps", ImportOptions(cache=SessionCache()))
    assert raw.format == "eps" and raw.segments
    (call,) = standin.calls(bin_dir)
    tmp = call["cwd"]
    assert call["argv"] == [
        "-q",
        "-dSAFER",
        "-dBATCH",
        "-dNOPAUSE",
        "-dEPSCrop",
        "-sDEVICE=pdfwrite",
        "-o",
        os.path.join(tmp, "output.pdf"),
        os.path.join(tmp, "input.eps"),
    ]


def test_dwg2dxf_arguments(bin_dir: Path) -> None:
    standin.install(bin_dir, "dwg2dxf", DXF_OUT_TEXT.encode())
    raw = read_file(b"AC1027 dwg", "plan.dwg", ImportOptions(cache=SessionCache()))
    assert raw.format == "dwg" and len(raw.segments) == 1
    (call,) = standin.calls(bin_dir)
    tmp = call["cwd"]
    assert call["argv"] == ["-y", "-o", os.path.join(tmp, "output.dxf"), os.path.join(tmp, "input.dwg")]


def test_failure_shows_the_last_4kb_of_the_error_output(bin_dir: Path) -> None:
    standin.install(bin_dir, "gs", b"", mode="fail")
    with pytest.raises(ImportFailure) as exc:
        read_file(b"%!PS", "art.ps", ImportOptions(cache=SessionCache()))
    text = str(exc.value)
    assert text.startswith("art.ps: gs failed (exit code 3)")
    assert "TAIL of the error output" in text and "HEAD" not in text


def test_old_illustrator_failure_says_how_to_save_it(bin_dir: Path) -> None:
    standin.install(bin_dir, "gs", b"", mode="fail")
    with pytest.raises(ImportFailure, match=r"save it as PDF-compatible \.ai, PDF or SVG"):
        read_file(b"%!PS-Adobe-2.0 old illustrator", "logo.ai", ImportOptions(cache=SessionCache()))


def test_timeout_ends_the_whole_process_tree(bin_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    standin.install(bin_dir, "gs", b"", mode="sleep")
    monkeypatch.setenv("SLOTFIT_CONVERT_TIMEOUT", "2")
    start = time.monotonic()
    with pytest.raises(ImportFailure, match="took longer than 2 s"):
        read_file(b"%!PS", "slow.eps", ImportOptions(cache=SessionCache()))
    assert time.monotonic() - start < 30
    pid = int((bin_dir / "child.pid").read_text())
    for _ in range(50):
        if not standin.alive(pid):
            break
        time.sleep(0.1)
    assert not standin.alive(pid), "a child of the program was left behind"
    (call,) = standin.calls(bin_dir)
    assert not Path(call["cwd"]).exists()


def test_conversions_are_cached_per_session(bin_dir: Path) -> None:
    standin.install(bin_dir, "inkscape", SVG_OUT)
    session = SessionCache()
    read_file(b"same bytes", "a.emf", ImportOptions(cache=session))
    read_file(b"same bytes", "renamed.emf", ImportOptions(cache=session))
    assert len(standin.calls(bin_dir)) == 1
    read_file(b"other bytes", "b.emf", ImportOptions(cache=session))
    assert len(standin.calls(bin_dir)) == 2


def test_converter_formats_are_unavailable_online_and_never_run(bin_dir: Path) -> None:
    standin.install(bin_dir, "inkscape", SVG_OUT)
    standin.install(bin_dir / "gs-dir", "gs", b"")
    online = ImportOptions(public=True)
    for name in ("a.cdr", "a.wmf", "a.emf", "a.eps", "a.ps", "a.dwg"):
        with pytest.raises(ImportFailure, match="not available online"):
            read_file(b"x", name, online)
    assert standin.calls(bin_dir, include_version=True) == []
    for key, imp in IMPORTERS.items():
        if getattr(imp, "converts_to", ""):
            ok, how = imp.available(online)
            assert not ok and "online" in how, key


def test_missing_program_says_what_to_install(bin_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", str(bin_dir))
    with pytest.raises(ImportFailure, match="Ghostscript"):
        find_importer("a.eps", b"", ImportOptions())
    with pytest.raises(ImportFailure, match="dwg2dxf"):
        find_importer("a.dwg", b"", ImportOptions())


def test_program_paths_are_host_settings_only(bin_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from slotfit.forms.storage import SettingsError
    from slotfit.settings import load_project

    with pytest.raises(SettingsError):
        load_project("slotfit: 1\ninkscape: /tmp/evil\n", "p.slotfit.yaml")
    monkeypatch.setenv("SLOTFIT_INKSCAPE", str(bin_dir / "does-not-exist"))
    monkeypatch.setenv("PATH", str(bin_dir))
    with pytest.raises(ImportFailure, match="Inkscape"):
        find_importer("a.cdr", b"", ImportOptions())


def test_on_windows_the_programs_are_also_found_by_their_windows_names_and_install_places(
    bin_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from slotfit.convert.programs import find

    files, files86 = tmp_path / "Program Files", tmp_path / "Program Files (x86)"
    for exe in ("gs/gs9.56.1/bin/gswin64c.exe", "gs/gs10.05.0/bin/gswin64c.exe", "Inkscape/bin/inkscape.com"):
        (files / exe).parent.mkdir(parents=True, exist_ok=True)
        (files / exe).write_bytes(b"")
    monkeypatch.setenv("ProgramFiles", str(files))
    monkeypatch.setenv("ProgramFiles(x86)", str(files86))
    monkeypatch.setenv("PATH", str(bin_dir))
    assert find("ghostscript", platform="win32") == str(files / "gs/gs10.05.0/bin/gswin64c.exe")  # the newest
    assert find("inkscape", platform="win32") == str(files / "Inkscape/bin/inkscape.com")
    assert find("dwg2dxf", platform="win32") == ""
    assert find("ghostscript", platform="linux") == "" and find("inkscape", platform="linux") == ""
    standin.install(bin_dir, "gswin64c", b"")
    assert Path(find("ghostscript", platform="win32")).parent == bin_dir  # on PATH first
    monkeypatch.setenv("SLOTFIT_GHOSTSCRIPT", str(bin_dir / "does-not-exist"))
    assert find("ghostscript", platform="win32") == ""  # the host setting wins, even when it is wrong


def test_only_an_x11_system_without_a_display_needs_xvfb(monkeypatch: pytest.MonkeyPatch) -> None:
    from slotfit.convert.programs import needs_xvfb

    monkeypatch.delenv("DISPLAY", raising=False)
    assert needs_xvfb("linux") and not needs_xvfb("win32") and not needs_xvfb("darwin")
    monkeypatch.setenv("DISPLAY", ":0")
    assert not needs_xvfb("linux")


# --------------------------------------------------------------------------------------------------------------------
# The real programs


def converter_template() -> TemplateResult:
    # less than 690 mm wide: WMF keeps 16-bit coordinates at 1200 dpi
    return TEMPLATES.get("tab_box").generate(
        TabBoxSettings(size=Size.of("120x80x50"), thickness=3.0, fastening="M3", tabs_per_edge=2, finger_count=5)
    )


def exported(tmp_path: Path, fmt: str) -> tuple[object, bytes]:
    from slotfit.exporters import PRESETS, write

    res = converter_template()
    src = tmp_path / "template.svg"
    src.write_bytes(write(res.drawing, "svg", PRESETS["simple"]))
    out = tmp_path / f"template.{fmt}"
    subprocess.run(
        ["inkscape", str(src), f"--export-type={fmt}", f"--export-filename={out}"], check=True, capture_output=True, timeout=120
    )
    return res, out.read_bytes()


def assert_imports_as(res: object, data: bytes, name: str, tol: float) -> None:
    raw = read_file(data, name, ImportOptions(cache=SessionCache()))
    out = repair(raw, Project())
    clean = res.drawing  # type: ignore[attr-defined]
    assert len(out.drawing.parts) == len(clean.parts)
    got = drawing_segments(out.drawing)
    x0 = min(min(s.a[0], s.b[0]) for s in got)
    y0 = min(min(s.a[1], s.b[1]) for s in got)
    assert_same_geometry(drawing_segments(clean), [s.translated((-x0, -y0)) for s in got], tol)


EXPORT_TOLERANCE = {"eps": 0.05, "wmf": 0.05, "emf": 0.05}  # the export resolution of each format (DECISIONS.md)


@pytest.mark.needs_inkscape
@pytest.mark.needs_ghostscript
def test_real_eps_through_ghostscript(tmp_path: Path) -> None:
    res, data = exported(tmp_path, "eps")
    assert_imports_as(res, data, "template.eps", EXPORT_TOLERANCE["eps"])


@pytest.mark.needs_inkscape
@pytest.mark.parametrize("fmt", ["wmf", "emf"])
def test_real_wmf_and_emf_through_inkscape(tmp_path: Path, fmt: str) -> None:
    res, data = exported(tmp_path, fmt)
    assert_imports_as(res, data, f"template.{fmt}", EXPORT_TOLERANCE[fmt])


EXTERNAL = Path(__file__).parent / "fixtures" / "external"


def test_external_cdr_and_dwg_files_meet_their_expectations() -> None:
    """Real CorelDRAW and DWG files cannot be generated with open tools: any placed in tests/fixtures/external/ with
    an expectation file ``<name>.expect.yaml`` (parts, design thickness) are run here, like the corpus."""
    for path in sorted(EXTERNAL.glob("*")):
        if path.suffix.lower() not in (".cdr", ".dwg"):
            continue
        expect = yaml.safe_load(path.with_name(path.name + ".expect.yaml").read_text())
        imp = find_importer(path.name, path.read_bytes(), ImportOptions())
        ok, _how = imp.available(ImportOptions())
        if not ok:
            continue  # the program is not installed here: nothing to check on this computer
        out = repair(read_file(path.read_bytes(), path.name, ImportOptions()), Project())
        assert len(out.drawing.parts) == expect["parts"], path.name
