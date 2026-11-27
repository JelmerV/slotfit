"""Functions run in the worker pool by tests (they must be importable by the worker)."""

from __future__ import annotations

import os
from typing import Any


def crash(*_args: Any) -> None:
    os._exit(3)  # an OpenCASCADE segfault, as far as the pool can tell


def crashing_topology(data: bytes, suffix: str, tol: float, progress: Any) -> list[dict[str, Any]]:
    from slotfit import workers

    result: list[dict[str, Any]] = workers.run(crash, data)
    return result
