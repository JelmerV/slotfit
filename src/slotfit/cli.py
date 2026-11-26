"""The command line (SPEC §2.1). Thin: parsing and printing only; the work is done by ``pipeline``."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from slotfit import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="slotfit", description="Re-fit flat-pack designs to the sheet you have.")
    parser.add_argument("--version", action="version", version=f"slotfit {__version__}")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    parser.parse_args(argv)
    sys.stdout.write("slotfit\n")
    return 0
