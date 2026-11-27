"""A session's in-memory caches (SPEC §4.1.5, §4.1.6): STEP body records and converted files. Never on disk."""

from __future__ import annotations

from collections import OrderedDict
from typing import Any

CACHE_SIZE = 8  # files per cache


class LRU:
    def __init__(self, size: int = CACHE_SIZE) -> None:
        self.size = size
        self.items: OrderedDict[str, Any] = OrderedDict()

    def get(self, key: str) -> Any:
        if key in self.items:
            self.items.move_to_end(key)
            return self.items[key]
        return None

    def put(self, key: str, value: Any) -> None:
        self.items[key] = value
        self.items.move_to_end(key)
        while len(self.items) > self.size:
            self.items.popitem(last=False)

    def clear(self) -> None:
        self.items.clear()


STAGE_SIZE = 4  # outputs kept per pipeline stage


class SessionCache:
    """What one session (a CLI run or a browser tab) keeps: STEP records and conversions (the last 8 of each), and the
    output of each analysis stage (SPEC §12.1 stage cache)."""

    def __init__(self) -> None:
        self.step = LRU()
        self.conversions = LRU()
        self.stages = LRU(STAGE_SIZE * 3)

    def clear(self) -> None:
        self.step.clear()
        self.conversions.clear()
        self.stages.clear()


DEFAULT = SessionCache()
