"""Stand-in converter programs (SPEC §13 Converters): scripts on PATH that write a known file and record what they
were given. Their behaviour comes from ``behaviour.json`` next to them, since the sandbox passes no environment."""

from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path
from typing import Any

SCRIPT = r"""#!PYTHON
import json, os, subprocess, sys, time
here = os.path.dirname(os.path.abspath(sys.argv[0]))
with open(os.path.join(here, "behaviour.json")) as fh:
    cfg = json.load(fh)
args = sys.argv[1:]
with open(os.path.join(here, "log.jsonl"), "a") as fh:
    row = {"prog": os.path.basename(sys.argv[0]), "argv": args, "env": dict(os.environ), "cwd": os.getcwd()}
    fh.write(json.dumps(row) + "\n")
if args == ["--version"]:
    print("Stand-in 1.0")
    sys.exit(0)
mode = cfg.get("mode", "ok")
if mode == "fail":
    sys.stderr.write("HEAD" + "x" * 5000 + "TAIL of the error output")
    sys.exit(3)
if mode == "sleep":
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    with open(os.path.join(here, "child.pid"), "w") as fh:
        fh.write(str(child.pid))
    time.sleep(120)
out = None
for i, a in enumerate(args):
    if a.startswith("--export-filename="):
        out = a.split("=", 1)[1]
    if a == "-o" and i + 1 < len(args):
        out = args[i + 1]
with open(os.path.join(here, "output.bin"), "rb") as src, open(out, "wb") as dst:
    dst.write(src.read())
"""

XVFB = r"""#!PYTHON
import json, os, sys
here = os.path.dirname(os.path.abspath(sys.argv[0]))
with open(os.path.join(here, "log.jsonl"), "a") as fh:
    fh.write(json.dumps({"prog": "xvfb-run", "argv": sys.argv[1:], "env": dict(os.environ), "cwd": os.getcwd()}) + "\n")
args = sys.argv[1:]
if args and args[0] == "-a":
    args = args[1:]
os.execv(args[0], args)
"""


def install(folder: Path, name: str, output: bytes, mode: str = "ok") -> Path:
    """Write a stand-in program ``name`` into ``folder``; returns its path."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(SCRIPT.replace("PYTHON", sys.executable))
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    (folder / "output.bin").write_bytes(output)
    (folder / "behaviour.json").write_text(json.dumps({"mode": mode}))
    return path


def install_xvfb(folder: Path) -> Path:
    path = folder / "xvfb-run"
    path.write_text(XVFB.replace("PYTHON", sys.executable))
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def calls(folder: Path, include_version: bool = False) -> list[dict[str, Any]]:
    log = folder / "log.jsonl"
    if not log.exists():
        return []
    rows = [json.loads(line) for line in log.read_text().splitlines() if line.strip()]
    return [r for r in rows if include_version or r["argv"] != ["--version"]]


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:  # a zombie that nobody reaped yet is not running
        with open(f"/proc/{pid}/stat") as fh:
            return fh.read().split()[2] != "Z"
    except OSError:
        return False
