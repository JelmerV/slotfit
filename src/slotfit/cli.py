"""The command line (SPEC §2.1). Thin: parsing and printing only; the work is done by ``pipeline``."""

from __future__ import annotations

import argparse
import io
import sys
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

from pydantic import ValidationError

from slotfit import __version__

EXIT_OK = 0
EXIT_ERRORS = 1
EXIT_USAGE = 2
FORMAT_ORDER = ("dxf", "svg", "pdf", "lightburn", "step", "cdr", "wmf", "emf", "eps", "ps", "ai_legacy", "dwg")  # SPEC §4.1
TEMPLATE_NAMES = ("finger_box", "tray", "egg_crate", "tab_box")


class UsageError(Exception):
    """Bad usage, unreadable input or invalid settings (exit code 2)."""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="slotfit", description="Re-fit flat-pack designs to the sheet you have.")
    parser.add_argument("--version", action="version", version=f"slotfit {__version__}")
    sub = parser.add_subparsers(dest="command")

    p = sub.add_parser("gui", help="open the page in the browser (the default command)")
    p.add_argument("file", nargs="?", default="", help="a design or a .slotfit.yaml to open")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--no-browser", action="store_true", help="do not open a browser window")

    p = sub.add_parser("serve", help="the online mode (needs --public)")
    p.add_argument("--public", action="store_true", help="required: serve visitors over the network")
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--max-upload", type=float, default=10.0, help="[MB]")
    p.add_argument("--session-ttl", type=float, default=3600.0, help="[s]")
    p.add_argument("--max-jobs", type=int, default=4)
    p.add_argument("--job-timeout", type=float, default=10.0, help="[s]")

    sub.add_parser("formats", help="list the file formats and how each is read on this computer")

    p = sub.add_parser("inspect", help="print the repairs, parts, thickness estimate and features of a design")
    p.add_argument("file")
    p.add_argument("--project")
    p.add_argument("--quality", choices=["precise", "normal", "rough", "hand_drawn"])
    p.add_argument("--page", type=int)
    p.add_argument("-o", "--output", default=".")

    p = sub.add_parser("fit", help="re-fit a design and write it with its report, comparison and project file")
    p.add_argument("file")
    p.add_argument("--project")
    p.add_argument("--quality", choices=["precise", "normal", "rough", "hand_drawn"])
    p.add_argument("--page", type=int)
    p.add_argument("--thickness", type=float, help="target of every group [mm]")
    p.add_argument("--group", action="append", default=[], metavar="NAME=T", help="target of one group [mm] (repeatable)")
    p.add_argument("--design", type=float, help="skip detection: one group at this design thickness [mm]")
    p.add_argument("--fit", help="press | snug | slip | loose | a custom clearance [mm]")
    p.add_argument("--anchor", choices=["outside", "inside"])
    p.add_argument("--process", choices=["laser", "router", "none"])
    p.add_argument("--tool", type=float)
    p.add_argument("--corners", choices=["auto", "dogbone", "tbone", "none"])
    p.add_argument("--allowance", type=float)
    p.add_argument("--kerf", type=float)
    p.add_argument("--format", choices=["same", "dxf", "svg"])
    p.add_argument("--per-part", action="store_true")
    p.add_argument("--layers", choices=["cam", "simple"])
    p.add_argument("--force", action="store_true", help="exit 0 even when the result has errors")
    p.add_argument("-o", "--output", required=True)

    p = sub.add_parser("new", help="make a design from a template")
    p.add_argument("template", choices=TEMPLATE_NAMES)
    p.add_argument("--size", help="L×W×H, e.g. 200x150x100 [mm]")
    p.add_argument("--thickness", type=float)
    p.add_argument("--inside", action="store_true", help="the sizes are inside sizes")
    p.add_argument("--set", action="append", default=[], metavar="KEY=VALUE", help="any template field (repeatable)")
    p.add_argument("--format", choices=["svg", "dxf"])
    p.add_argument("-o", "--output", required=True)

    p = sub.add_parser("coupon", help="write a test coupon: a comb of slot widths, a test strip, router mortises")
    p.add_argument("--thickness", type=float, required=True, help="sheet thickness [mm]")
    p.add_argument("--process", choices=["laser", "router", "none"])
    p.add_argument("--tool", type=float)
    p.add_argument("--corners", choices=["auto", "dogbone", "tbone", "none"])
    p.add_argument("--material", choices=["wood", "acrylic", "metal", "other"])
    p.add_argument("--format", choices=["svg", "dxf"])
    p.add_argument("-o", "--output", required=True)
    return parser


def _out(text: str) -> None:
    sys.stdout.write(text + "\n")


def _tolerant_streams() -> None:
    """A console or pipe whose code page lacks a character (Windows' cp1252 has no "→") shows "?" for it, not a crash."""
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="replace")


def _settings_error(where: str, exc: ValidationError) -> UsageError:
    from slotfit.forms.storage import validation_message

    return UsageError(validation_message(where, exc))


def load_project(path: str | None) -> object:
    from slotfit.forms.storage import SettingsError
    from slotfit.settings import Project, load_project

    if not path:
        return Project()
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise UsageError(f"{path}: cannot read the project file ({exc.strerror})") from exc
    try:
        return load_project(text, path)
    except SettingsError as exc:
        raise UsageError(str(exc)) from exc


def read_input(path: str) -> bytes:
    try:
        return Path(path).read_bytes()
    except OSError as exc:
        raise UsageError(f"{path}: cannot read the file ({exc.strerror})") from exc


def cmd_formats(args: argparse.Namespace) -> int:
    from slotfit.importers import IMPORTERS, ImportOptions

    options = ImportOptions(public=bool(getattr(args, "public", False)))
    rows = []
    for key, imp in IMPORTERS.items():
        ok, how = imp.available(options)
        status = how if ok else (f"unavailable: {how}" if "online" in how else f"unavailable: install {how}")
        rows.append((imp.label, " ".join(imp.suffixes), status, key))
    order = {k: i for i, k in enumerate(FORMAT_ORDER)}
    rows.sort(key=lambda r: (order.get(r[3], len(order)), r[3]))
    width = max(len(r[0]) for r in rows) + 2
    swidth = max(len(r[1]) for r in rows) + 2
    for label, suffixes, status, _ in rows:
        _out(f"{label:<{width}}{suffixes:<{swidth}}{status}")
    return EXIT_OK


def _analysis_options(project: object, args: argparse.Namespace) -> object:
    from slotfit.settings import Project

    assert isinstance(project, Project)
    data = project.model_dump(by_alias=False)
    if getattr(args, "quality", None):
        data["tolerances"]["quality"] = args.quality
    if getattr(args, "page", None) is not None:
        data["import_"]["page"] = args.page
    if getattr(args, "design", None) is not None:
        data["detect"]["design"] = args.design
    try:
        return Project.model_validate(data)
    except ValidationError as exc:
        raise _settings_error("command line", exc) from exc


def summary_lines(a: object) -> list[str]:
    from slotfit.pipeline import Analysis

    assert isinstance(a, Analysis)
    enabled = sum(f.enabled for f in a.features)
    lines = [f"{a.name}: {len(a.drawing.parts)} parts, {len(a.features)} features ({enabled} enabled)"]
    if a.repairs:
        lines.append("  repairs: " + "; ".join(r.message for r in a.repairs))
    for g in a.groups:
        gap = f", slots {g.design_gap:.2f} mm" if abs(g.design_gap - g.design) > 1e-9 else ""
        lines.append(f"  {g.name}: design {g.design:.2f} mm{gap}")
    lines += [f"  {s}" for s in a.summary]
    if a.features:
        kinds = Counter(f.kind for f in a.features)
        lines.append("  features: " + ", ".join(f"{k} {n}" for k, n in sorted(kinds.items())))
    lines += [f"  offer: {o.message}" for o in a.offers]
    lines += [f"  {p.severity}: {p.message}" for p in a.problems]
    lines += [f"  warning: {w}" for w in a.warnings]
    return lines


def cmd_inspect(args: argparse.Namespace) -> int:
    from slotfit.importers import ImportFailure
    from slotfit.pipeline import analyse
    from slotfit.render import RenderOptions, render
    from slotfit.report import analysis_report

    project = _analysis_options(load_project(args.project), args)
    data = read_input(args.file)
    try:
        a = analyse(data, Path(args.file).name, project)  # type: ignore[arg-type]
    except ImportFailure as exc:
        raise UsageError(str(exc)) from exc
    for line in summary_lines(a):
        _out(line)
    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    stem = Path(args.file).stem
    report_svg = render(a.drawing, a.features, a.problems, RenderOptions())
    (out / f"{stem}.report.md").write_text(analysis_report(a), encoding="utf-8", newline="\n")  # the same bytes on Windows
    (out / f"{stem}.report.svg").write_text(report_svg, encoding="utf-8", newline="\n")
    return EXIT_OK


def _fit_value(text: str) -> tuple[str, float]:
    if text in ("press", "snug", "slip", "loose"):
        return text, 0.0
    try:
        return "custom", float(text)
    except ValueError:
        raise UsageError(f"--fit: expected press, snug, slip, loose or a clearance in mm, got {text!r}") from None


def fit_project(project: object, args: argparse.Namespace, groups: list[object]) -> object:
    """The project for a fit: the project file, then the command-line options (which override it)."""
    from slotfit.settings import Group, Project

    assert isinstance(project, Project)
    data = project.model_dump(by_alias=False)
    m = data["machine"]
    if args.process:
        m["process"] = args.process
    if args.tool is not None:
        m["tool_diameter"] = args.tool
    if args.corners:
        m["corners"] = args.corners
    if args.allowance is not None:
        m["corner_allowance"] = args.allowance
    if args.kerf is not None:
        m["kerf"] = args.kerf
    e = data["export"]
    if args.format:
        e["format"] = args.format
    if args.per_part:
        e["one_file_per_part"] = True
    if args.layers:
        e["layers"] = args.layers
    targets: dict[str, float] = {}
    for spec in args.group:
        if "=" not in spec:
            raise UsageError(f"--group: expected NAME=T, got {spec!r}")
        name, value = spec.rsplit("=", 1)
        try:
            targets[name.strip()] = float(value)
        except ValueError:
            raise UsageError(f"--group {name}: {value!r} is not a thickness") from None
    names = [g.name for g in groups if isinstance(g, Group)]
    for name in targets:
        if name not in names:
            known = ", ".join(names) or "none"
            raise UsageError(f"--group: unknown group {name!r}; known: {known}")
    existing = {g["name"]: g for g in data["groups"]}
    out_groups = []
    for g in groups:
        assert isinstance(g, Group)
        gd = dict(existing.get(g.name, {"name": g.name}))
        gd["name"] = g.name
        if args.thickness is not None:
            gd["target"] = args.thickness
        if g.name in targets:
            gd["target"] = targets[g.name]
        if args.fit:
            fit, clearance = _fit_value(args.fit)
            gd["fit"] = fit
            if fit == "custom":
                gd["clearance"] = clearance
        if args.anchor:
            gd["depth_anchor"] = "keep_inside" if args.anchor == "inside" else "keep_outside"
            gd["anchor_asked"] = True
        out_groups.append(gd)
    data["groups"] = out_groups + [g for n, g in existing.items() if n not in names]
    try:
        return Project.model_validate(data)
    except ValidationError as exc:
        raise _settings_error("command line", exc) from exc


def cmd_fit(args: argparse.Namespace) -> int:
    import hashlib

    from slotfit.importers import ImportFailure
    from slotfit.pipeline import analyse, apply, export

    project = _analysis_options(load_project(args.project), args)
    src = Path(args.file)
    data = read_input(args.file)
    try:
        a = analyse(data, src.name, project)  # type: ignore[arg-type]
    except ImportFailure as exc:
        raise UsageError(str(exc)) from exc
    fitted = fit_project(project, args, list(a.groups))
    from slotfit.settings import Project

    assert isinstance(fitted, Project)
    fitted.source.file = src.name
    fitted.source.sha256 = hashlib.sha256(data).hexdigest()
    result = apply(a, fitted)
    files = export(result, src.stem)
    out = Path(args.output)
    for name in files:
        target = (out / name).resolve()
        if target == src.resolve():
            raise UsageError(f"{name}: the output would overwrite the input file")
    for name, blob in files.items():
        path = out / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(blob)
    for line in summary_lines(a)[:1]:
        _out(line)
    for g in result.groups:
        _out(f"  {g.name}: {g.design:.2f} → {g.target_or_design():.2f} mm")
    for p in result.problems:
        _out(f"  {p.severity}: {p.message}")
    _out("  wrote " + ", ".join(sorted(files)))
    if result.errors and not args.force:
        _out("  the result has errors: files were written and marked; use --force to exit 0")
        return EXIT_ERRORS
    return EXIT_OK


def cmd_new(args: argparse.Namespace) -> int:
    from slotfit.exporters import resolve_preset, write
    from slotfit.pipeline import analyse_template, apply
    from slotfit.settings import Project

    project = Project()
    project.source.template = args.template
    base = getattr(project.templates, args.template).model_dump(by_alias=False)
    if args.size:
        base["size"] = args.size
    if args.thickness is not None:
        base["thickness"] = args.thickness
    if args.inside:
        if "sizes" not in base:
            raise UsageError(f"--inside: {args.template} has no inside sizes")
        base["sizes"] = "inside"
    for spec in args.set:
        if "=" not in spec:
            raise UsageError(f"--set: expected KEY=VALUE, got {spec!r}")
        key, value = spec.split("=", 1)
        if key.strip() not in base:
            known = ", ".join(sorted(base))
            raise UsageError(f"--set: unknown {args.template} field {key.strip()!r}; known: {known}")
        base[key.strip()] = value.strip()
    try:
        settings = type(getattr(project.templates, args.template)).model_validate(base)
    except ValidationError as exc:
        raise _settings_error(args.template, exc) from exc
    setattr(project.templates, args.template, settings)
    out = Path(args.output)
    fmt = args.format or (out.suffix.lower().lstrip(".") if out.suffix.lower() in (".svg", ".dxf") else "svg")
    result = apply(analyse_template(project), project)
    data = write(result.drawing, fmt, resolve_preset(project.export, project.machine.process))
    if out.parent and not out.parent.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    _out(f"{args.template}: {len(result.drawing.parts)} parts, {len(result.features)} features; wrote {out}")
    return EXIT_OK


def cmd_coupon(args: argparse.Namespace) -> int:
    from slotfit.coupon import coupon
    from slotfit.exporters import resolve_preset, write
    from slotfit.settings import ExportSettings, Machine

    if args.thickness <= 0:
        raise UsageError("--thickness: must be greater than 0")
    m: dict[str, object] = {}
    for key, value in (("process", args.process), ("tool_diameter", args.tool), ("corners", args.corners)):
        if value is not None:
            m[key] = value
    if args.material:
        m["material"] = args.material
    try:
        machine = Machine.model_validate(m)
    except ValidationError as exc:
        raise _settings_error("machine", exc) from exc
    out = Path(args.output)
    fmt = args.format or (out.suffix.lower().lstrip(".") if out.suffix.lower() in (".svg", ".dxf") else "svg")
    drawing, problems = coupon(args.thickness, machine)
    data = write(drawing, fmt, resolve_preset(ExportSettings(), machine.process))
    if out.parent and not out.parent.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    for problem in problems:
        _out(f"{problem.severity}: {problem.message}")
    _out(f"coupon for {args.thickness:g} mm ({machine.process}): {len(drawing.parts)} parts; wrote {out}")
    return EXIT_OK


def cmd_gui(args: argparse.Namespace) -> int:
    from slotfit.gui import run_gui

    if args.file and not Path(args.file).is_file():
        raise UsageError(f"{args.file}: no such file")
    run_gui(args.file, port=args.port, show=not args.no_browser)
    return EXIT_OK


def cmd_serve(args: argparse.Namespace) -> int:
    from slotfit.gui.server import run_server
    from slotfit.host import HostSettings

    if not args.public:
        raise UsageError("serve: --public is required (the online mode serves visitors; for yourself run `slotfit`)")
    try:
        host = HostSettings.from_env(
            public=True,
            host=args.host,
            port=args.port,
            max_upload=args.max_upload,
            session_ttl=args.session_ttl,
            max_jobs=args.max_jobs,
            job_timeout=args.job_timeout,
        )
    except ValidationError as exc:
        raise _settings_error("serve", exc) from exc
    run_server(host)
    return EXIT_OK


COMMANDS = ("gui", "serve", "formats", "inspect", "fit", "new", "coupon")


def main(argv: Sequence[str] | None = None) -> int:
    _tolerant_streams()
    parser = build_parser()
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or (argv[0] not in COMMANDS and argv[0] not in ("-h", "--help", "--version")):
        argv = ["gui", *argv]  # `slotfit`, `slotfit FILE` and `slotfit --no-browser …` open the page
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:  # argparse exits 2 on bad usage, 0 on --help/--version
        return int(exc.code or 0)
    commands = {
        "gui": cmd_gui,
        "serve": cmd_serve,
        "formats": cmd_formats,
        "inspect": cmd_inspect,
        "fit": cmd_fit,
        "new": cmd_new,
        "coupon": cmd_coupon,
    }
    try:
        if args.command in commands:
            return commands[args.command](args)
        parser.print_help()
        return EXIT_OK
    except UsageError as exc:
        sys.stderr.write(f"slotfit: {exc}\n")
        return EXIT_USAGE
