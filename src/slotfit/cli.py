"""The command line (SPEC §2.1). Thin: parsing and printing only; the work is done by ``pipeline``."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from slotfit import __version__

EXIT_OK = 0
EXIT_ERRORS = 1
EXIT_USAGE = 2
FORMAT_ORDER = ("dxf", "svg", "pdf", "lightburn", "step", "cdr", "wmf", "emf", "eps", "ps", "ai_legacy", "dwg")  # SPEC §4.1


class UsageError(Exception):
    """Bad usage, unreadable input or invalid settings (exit code 2)."""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="slotfit", description="Re-fit flat-pack designs to the sheet you have.")
    parser.add_argument("--version", action="version", version=f"slotfit {__version__}")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("formats", help="list the file formats and how each is read on this computer")
    return parser


def cmd_formats(args: argparse.Namespace) -> int:
    from slotfit.importers import IMPORTERS, ImportOptions

    options = ImportOptions(public=bool(getattr(args, "public", False)))
    rows = []
    for key, imp in IMPORTERS.items():
        ok, how = imp.available(options)
        status = how if ok else f"unavailable: install {how}" if "online" not in how else f"unavailable: {how}"
        rows.append((imp.label, " ".join(imp.suffixes), status, key))
    order = {k: i for i, k in enumerate(FORMAT_ORDER)}
    rows.sort(key=lambda r: (order.get(r[3], len(order)), r[3]))
    width = max(len(r[0]) for r in rows) + 2
    swidth = max(len(r[1]) for r in rows) + 2
    for label, suffixes, status, _ in rows:
        sys.stdout.write(f"{label:<{width}}{suffixes:<{swidth}}{status}\n")
    return EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:  # argparse exits 2 on bad usage, 0 on --help/--version
        return int(exc.code or 0)
    try:
        if args.command == "formats":
            return cmd_formats(args)
        parser.print_help()
        return EXIT_OK
    except UsageError as exc:
        sys.stderr.write(f"slotfit: {exc}\n")
        return EXIT_USAGE
