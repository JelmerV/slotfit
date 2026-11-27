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
CHUNK_SIZE = 8192  # part chunks kept (SPEC §12.4)


class SessionCache:
    """What one session (a CLI run or a browser tab) keeps: STEP records and conversions (the last 8 of each), the
    output of each analysis stage (SPEC §12.1 stage cache) and the part chunks (§12.4). Online, nothing is shared
    between sessions."""

    def __init__(self) -> None:
        self.step = LRU()
        self.conversions = LRU()
        self.stages = LRU(STAGE_SIZE * 3)
        self.chunks = LRU(CHUNK_SIZE)

    def clear(self) -> None:
        self.step.clear()
        self.conversions.clear()
        self.stages.clear()
        self.chunks.clear()


DEFAULT = SessionCache()
