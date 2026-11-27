"""Host settings (SPEC §11.5): what belongs to the computer or the deployment, never to a design.

Read from environment variables and the command line only; a project file cannot set them (the project model forbids
unknown keys), so a downloaded project can never choose a program to run.
"""

from __future__ import annotations

import os
from collections.abc import Mapping

from pydantic import BaseModel, ConfigDict, Field

MB = 1024 * 1024


class HostSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    inkscape: str = Field("", description="Inkscape program, '' = find on PATH (SLOTFIT_INKSCAPE)")
    ghostscript: str = Field("", description="Ghostscript program, '' = find on PATH (SLOTFIT_GHOSTSCRIPT)")
    dwg2dxf: str = Field("", description="LibreDWG dwg2dxf program, '' = find on PATH (SLOTFIT_DWG2DXF)")
    convert_timeout: float = Field(60.0, gt=0, description="Time limit of one conversion [s] (SLOTFIT_CONVERT_TIMEOUT)")
    public: bool = False
    host: str = "127.0.0.1"
    port: int = Field(8080, ge=1, le=65535)
    max_upload: float = Field(10.0, gt=0, description="Largest upload online [MB]")
    session_ttl: float = Field(3600.0, gt=0, description="A session's files and results are deleted after this [s]")
    max_jobs: int = Field(4, ge=1, description="Pipeline runs at once; more wait in a queue")
    job_timeout: float = Field(10.0, gt=0, description="Longest step online [s]")
    max_segments: int = Field(100_000, ge=1, description="Largest design online [segments]")

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None, **options: object) -> HostSettings:
        """Environment variables, then the command-line ``options`` over them."""
        e = os.environ if env is None else env
        data: dict[str, object] = {
            "inkscape": e.get("SLOTFIT_INKSCAPE", ""),
            "ghostscript": e.get("SLOTFIT_GHOSTSCRIPT", ""),
            "dwg2dxf": e.get("SLOTFIT_DWG2DXF", ""),
        }
        if e.get("SLOTFIT_CONVERT_TIMEOUT"):
            data["convert_timeout"] = e["SLOTFIT_CONVERT_TIMEOUT"]
        data.update({k: v for k, v in options.items() if v is not None})
        return cls.model_validate(data)

    @property
    def max_upload_bytes(self) -> int:
        return int(self.max_upload * MB)
