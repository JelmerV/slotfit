"""The `Files` interface (SPEC §10): every file the GUI reads or writes goes through it. The core never touches the
filesystem; locally the files live next to the design, online they are uploads and downloads held in the session."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from slotfit.forms.storage import write_atomic


class Files(Protocol):
    @property
    def local(self) -> bool: ...

    def read(self, name: str) -> bytes:
        """The bytes of a file (a path locally; an uploaded file's name online)."""
        ...

    def write(self, name: str, data: bytes) -> str:
        """Store an output; returns where it went (a path locally; online the name, offered for download)."""
        ...

    def sibling(self, name: str) -> bytes | None:
        """A file next to the opened design (its `<stem>.slotfit.yaml`), if there is one."""
        ...


@dataclass
class LocalFiles:
    """Files on this computer: Open reads a path, outputs are written into ``folder`` (the design's folder)."""

    folder: Path = field(default_factory=Path.cwd)
    local: bool = True

    def read(self, name: str) -> bytes:
        path = Path(name)
        if not path.is_absolute():
            path = self.folder / path
        return path.read_bytes()

    def write(self, name: str, data: bytes) -> str:
        path = self.folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(path, data)
        return str(path)

    def sibling(self, name: str) -> bytes | None:
        path = self.folder / name
        return path.read_bytes() if path.is_file() else None

    def open_path(self, path: str) -> tuple[str, bytes]:
        """Read a design by path; later outputs go next to it."""
        p = Path(path).expanduser().resolve()
        data = p.read_bytes()
        self.folder = p.parent
        return p.name, data


@dataclass
class SessionFiles:
    """Uploads and downloads held in one session's memory (online, and for uploads locally); gone with the session."""

    uploads: dict[str, bytes] = field(default_factory=dict)
    outputs: dict[str, bytes] = field(default_factory=dict)
    local: bool = False

    def read(self, name: str) -> bytes:
        return self.uploads[name]

    def write(self, name: str, data: bytes) -> str:
        self.outputs[name] = data
        return name

    def sibling(self, name: str) -> bytes | None:
        return self.uploads.get(name)

    def clear(self) -> None:
        self.uploads.clear()
        self.outputs.clear()
