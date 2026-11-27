"""The process pool (SPEC §10): the STEP topology pass and the converters run here, never in the GUI's process.

The CLI uses a pool of one worker. A crashed worker (an OpenCASCADE segfault, say) breaks only the pool, which is
replaced on the next use; cancelling ends the worker processes.
"""

from __future__ import annotations

import contextvars
import multiprocessing
import queue
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future, ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from typing import Any

POLL_S = 0.05  # [s] how often progress messages are forwarded while waiting

_lock = threading.Lock()
_pool: ProcessPoolExecutor | None = None
_size = 1
_manager: Any = None


class WorkerCrashed(RuntimeError):
    """The worker process ended unexpectedly."""


class Cancelled(RuntimeError):
    """The job was cancelled."""


# Set by a caller (the GUI's worker thread) for everything it runs: a job started without its own cancel event or
# progress callback uses these, and the pipeline checks the event at every stage and chunk boundary.
CANCEL: contextvars.ContextVar[threading.Event | None] = contextvars.ContextVar("slotfit_cancel", default=None)
PROGRESS: contextvars.ContextVar[Callable[[str], None] | None] = contextvars.ContextVar("slotfit_progress", default=None)


JOB_TIMEOUT: contextvars.ContextVar[float] = contextvars.ContextVar("slotfit_job_timeout", default=0.0)
_STAGE: contextvars.ContextVar[tuple[str, float] | None] = contextvars.ContextVar("slotfit_stage", default=None)


class JobTimeout(Cancelled):
    """A step took longer than the online server's --job-timeout and was stopped at its next boundary."""


def check_cancel() -> None:
    """Raise Cancelled when the current run was cancelled, JobTimeout when its step ran over (a stage or chunk
    boundary)."""
    event = CANCEL.get()
    if event is not None and event.is_set():
        raise Cancelled("cancelled")
    limit = JOB_TIMEOUT.get()
    current = _STAGE.get()
    if limit > 0 and current is not None and time.monotonic() - current[1] > limit:
        raise JobTimeout(f"the {current[0]} step took longer than {limit:g} s and was stopped")


def begin_run() -> None:
    """A new run in this thread: no step is under way (worker threads are reused, and so is their context)."""
    _STAGE.set(None)


def stage(name: str) -> None:
    """A new step begins (after checking the one before it)."""
    check_cancel()
    _STAGE.set((name, time.monotonic()))


def configure(max_workers: int) -> None:
    """Set the pool size (the online server uses --max-jobs); takes effect for the next pool."""
    global _size
    _size = max(1, max_workers)


def _get_pool() -> ProcessPoolExecutor:
    global _pool
    with _lock:
        if _pool is None:
            _pool = ProcessPoolExecutor(max_workers=_size, mp_context=multiprocessing.get_context("spawn"))
        return _pool


def shutdown(cancel: bool = True) -> None:
    """End the pool and its processes (used to cancel running jobs)."""
    global _pool
    with _lock:
        pool, _pool = _pool, None
    if pool is not None:
        for proc in list(getattr(pool, "_processes", {}).values()):
            proc.terminate()
        pool.shutdown(wait=False, cancel_futures=cancel)


def _progress_queue() -> Any:
    global _manager
    with _lock:
        if _manager is None:
            _manager = multiprocessing.get_context("spawn").Manager()
        return _manager.Queue()


def run(
    fn: Callable[..., Any],
    *args: Any,
    progress: Callable[[str], None] | None = None,
    cancel: threading.Event | None = None,
    timeout: float | None = None,
) -> Any:
    """Run ``fn(*args, progress_queue)`` in the pool; forward progress strings; raise WorkerCrashed or Cancelled."""
    progress = progress if progress is not None else PROGRESS.get()
    cancel = cancel if cancel is not None else CANCEL.get()
    online_limit = JOB_TIMEOUT.get()
    if online_limit > 0:  # online, a job in the pool is a step too: it is ended when it runs over
        timeout = online_limit if timeout is None else min(timeout, online_limit)
    q = _progress_queue() if progress is not None else None
    try:
        future: Future[Any] = _get_pool().submit(fn, *args, q)
    except BrokenProcessPool:
        shutdown()
        future = _get_pool().submit(fn, *args, q)
    waited = 0.0
    while True:
        try:
            result = future.result(timeout=POLL_S)
            if q is not None and progress is not None:
                _drain(q, progress)
            return result
        except BrokenProcessPool as exc:
            shutdown()
            raise WorkerCrashed(str(exc) or "the worker process ended unexpectedly") from exc
        except TimeoutError:
            waited += POLL_S
            if q is not None and progress is not None:
                _drain(q, progress)
            if cancel is not None and cancel.is_set():
                shutdown()
                raise Cancelled("cancelled") from None
            if timeout is not None and waited >= timeout:
                shutdown()
                if online_limit > 0:
                    raise JobTimeout(f"the job took longer than {timeout:g} s and was stopped") from None
                raise TimeoutError(f"the job took longer than {timeout:g} s") from None


def _drain(q: Any, progress: Callable[[str], None]) -> None:
    while True:
        try:
            progress(q.get_nowait())
        except queue.Empty:
            return
        except (EOFError, OSError):
            return
