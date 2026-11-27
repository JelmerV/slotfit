"""Stand-in converter programs (SPEC §13 Converters): scripts on PATH that write a known file and record what they
were given. Their behaviour comes from ``behaviour.json`` next to them, since the sandbox passes no environment. On
Windows a stand-in is a ``.cmd`` launcher that starts Python on the script, which lives in a folder off PATH."""

from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path
from typing import Any

SCRIPT = r"""#!PYTHON
import json, os, subprocess, sys, time
here = HERE
with open(os.path.join(here, "behaviour.json")) as fh:
    cfg = json.load(fh)
args = sys.argv[1:]
with open(os.path.join(here, "log.jsonl"), "a") as fh:
    row = {"prog": PROG, "argv": args, "env": dict(os.environ), "cwd": os.getcwd()}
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
here = HERE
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
    path = _program(folder, name, SCRIPT)
    (folder / "output.bin").write_bytes(output)
    (folder / "behaviour.json").write_text(json.dumps({"mode": mode}))
    return path


def install_xvfb(folder: Path) -> Path:
    return _program(folder, "xvfb-run", XVFB)


def _program(folder: Path, name: str, script: str) -> Path:
    body = script.replace("HERE", repr(str(folder))).replace("PROG", repr(name))
    if sys.platform == "win32":
        scripts = folder / "_scripts"
        scripts.mkdir(exist_ok=True)
        (scripts / f"{name}.py").write_text(body.split("\n", 1)[1], encoding="utf-8")
        path = folder / f"{name}.cmd"
        path.write_text(f'@"{sys.executable}" "%~dp0_scripts\\{name}.py" %*\n', encoding="utf-8")
        return path
    path = folder / name
    path.write_text(body.replace("#!PYTHON", "#!" + sys.executable, 1))
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def calls(folder: Path, include_version: bool = False) -> list[dict[str, Any]]:
    log = folder / "log.jsonl"
    if not log.exists():
        return []
    rows = [json.loads(line) for line in log.read_text().splitlines() if line.strip()]
    return [r for r in rows if include_version or r["argv"] != ["--version"]]


def alive(pid: int) -> bool:
    if sys.platform == "win32":  # os.kill(pid, 0) would end the process there
        import ctypes

        kernel = ctypes.windll.kernel32
        handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        code = ctypes.c_ulong()
        ok = kernel.GetExitCodeProcess(handle, ctypes.byref(code))
        kernel.CloseHandle(handle)
        return bool(ok) and code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:  # a zombie that nobody reaped yet is not running
        with open(f"/proc/{pid}/stat") as fh:
            return fh.read().split()[2] != "Z"
    except OSError:
        return False
