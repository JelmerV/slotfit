"""Run a converter program sandboxed: a fresh temporary folder, a fixed argument list and no shell, a clean
environment, CPU and file-size limits, a timeout that ends the whole process tree, and the folder always deleted."""

from __future__ import annotations

import contextlib
import os
import shutil
import signal
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field

FILE_SIZE_LIMIT = 100 * 1024 * 1024  # [bytes] RLIMIT_FSIZE for the program
ERROR_TAIL = 4096  # [bytes] of the program's error output shown on failure
DEFAULT_TIMEOUT = 60.0  # [s] SLOTFIT_CONVERT_TIMEOUT
OS_KEEP = ("SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT")  # what Windows needs to start a program


class ConversionError(RuntimeError):
    """The program failed, timed out or wrote nothing."""


@dataclass(frozen=True)
class Plan:
    """Everything a conversion needs, resolved in the main process (the worker's environment is a snapshot)."""

    argv: tuple[str, ...]  # with {in} and {out} placeholders for the file names
    input_name: str
    output_name: str
    timeout: float
    path_env: str
    display: str = ""
    program: str = ""
    extra_outputs: tuple[str, ...] = field(default=())


def clean_env(tmp: str, path_env: str, display: str) -> dict[str, str]:
    env = {"PATH": path_env, "LC_ALL": "C.UTF-8", "HOME": tmp, "TMPDIR": tmp, "TMP": tmp, "TEMP": tmp}
    if display:
        env["DISPLAY"] = display
    for key in OS_KEEP:
        if key in os.environ:
            env[key] = os.environ[key]
    return env


def _limits(timeout: float) -> None:  # pragma: no cover - runs in the child before exec
    if sys.platform == "win32":  # never used there: Windows has no preexec_fn
        return
    import resource

    cpu = max(1, int(timeout + 0.999))
    resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
    resource.setrlimit(resource.RLIMIT_FSIZE, (FILE_SIZE_LIMIT, FILE_SIZE_LIMIT))


def _kill_group(proc: subprocess.Popen[bytes]) -> None:
    if sys.platform == "win32":  # pragma: no cover
        # the whole tree, as a process group does elsewhere; the open process handle keeps the id from being reused
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, check=False)
        with contextlib.suppress(OSError):
            proc.kill()
        return
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(proc.pid, signal.SIGKILL)


def run(plan: Plan, data: bytes) -> bytes:
    """Run the plan on ``data`` and return the output file's bytes."""
    tmp = tempfile.mkdtemp(prefix="slotfit-convert-")
    try:
        src = os.path.join(tmp, plan.input_name)
        out = os.path.join(tmp, plan.output_name)
        with open(src, "wb") as fh:
            fh.write(data)
        argv = [a.replace("{in}", src).replace("{out}", out).replace("{dir}", tmp) for a in plan.argv]
        kwargs: dict[str, object] = {}
        if sys.platform != "win32":
            kwargs["start_new_session"] = True  # its own process group, so the whole tree can be ended
            kwargs["preexec_fn"] = lambda: _limits(plan.timeout)
        proc = subprocess.Popen(
            argv,
            cwd=tmp,
            env=clean_env(tmp, plan.path_env, plan.display),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            **kwargs,  # type: ignore[call-overload]
        )
        try:
            _, err = proc.communicate(timeout=plan.timeout)
        except subprocess.TimeoutExpired:
            _kill_group(proc)
            proc.communicate()
            raise ConversionError(f"{plan.program} took longer than {plan.timeout:g} s and was stopped") from None
        finally:
            _kill_group(proc)  # nothing it started may linger (xvfb-run's Xvfb, say)
        tail = err[-ERROR_TAIL:].decode("utf-8", "replace").strip()
        if proc.returncode != 0:
            raise ConversionError(f"{plan.program} failed (exit code {proc.returncode}): {tail}")
        candidates = [out] + [os.path.join(tmp, name) for name in plan.extra_outputs]
        found = next((c for c in candidates if os.path.exists(c) and os.path.getsize(c) > 0), None)
        if found is None:
            raise ConversionError(f"{plan.program} wrote no output: {tail}")
        with open(found, "rb") as fh:
            return fh.read()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def version(argv: tuple[str, ...], path_env: str, display: str, timeout: float = 20.0) -> str:
    """The first line of ``program --version`` (asked once per process by the caller)."""
    tmp = tempfile.mkdtemp(prefix="slotfit-version-")
    try:
        proc = subprocess.run(
            list(argv),
            cwd=tmp,
            env=clean_env(tmp, path_env, display),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=timeout,
            check=False,
            start_new_session=sys.platform != "win32",
        )
        text = (proc.stdout or proc.stderr).decode("utf-8", "replace").strip().splitlines()
        return text[0].strip() if text else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
