"""Registries: dicts filled by the package itself and by entry points (SPEC §12.3)."""

from __future__ import annotations

from collections.abc import Iterator
from importlib.metadata import entry_points
from typing import Any


class RegistryError(ValueError):
    """An unknown key, or a plugin that failed to load."""


class Registry[T]:
    """Built-in plugins plus those of an entry-point group; a plugin that fails to load is an error naming it."""

    def __init__(self, what: str, group: str) -> None:
        self.what = what
        self.group = group
        self._items: dict[str, T] = {}
        self._loaded = False

    def add(self, key: str, item: T) -> T:
        self._items[key] = item
        return item

    def _load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        for ep in sorted(entry_points(group=self.group), key=lambda e: e.name):
            try:
                obj: Any = ep.load()
            except Exception as exc:
                raise RegistryError(f"{self.what} plugin {ep.name!r} ({ep.value}) failed to load: {exc}") from exc
            item = obj() if isinstance(obj, type) else obj
            self._items[getattr(item, "key", ep.name)] = item

    def get(self, key: str) -> T:
        self._load()
        try:
            return self._items[key]
        except KeyError:
            known = ", ".join(sorted(self._items))
            raise RegistryError(f"unknown {self.what} {key!r}; known: {known}") from None

    def keys(self) -> list[str]:
        self._load()
        return list(self._items)

    def items(self) -> list[tuple[str, T]]:
        self._load()
        return list(self._items.items())

    def __iter__(self) -> Iterator[str]:
        self._load()
        return iter(list(self._items))

    def __contains__(self, key: str) -> bool:
        self._load()
        return key in self._items
