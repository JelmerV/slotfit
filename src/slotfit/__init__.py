"""slotfit: re-fit downloaded flat-pack designs to the sheet you actually have."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("slotfit")
except PackageNotFoundError:  # pragma: no cover - running from a source tree without metadata
    __version__ = "0.0.0"

__all__ = ["__version__"]
