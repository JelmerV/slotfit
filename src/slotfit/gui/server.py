"""The online mode (SPEC §10): `slotfit serve --public`. The same page, with uploads and downloads only, limits, a
session TTL, no converter programs, nothing shared between visitors, and a /health endpoint."""

from __future__ import annotations

from slotfit.files import SessionFiles
from slotfit.gui.page import GuiConfig
from slotfit.host import HostSettings


def register_routes() -> None:
    """`/health` answers `ok` (registered once on the app)."""
    from fastapi.responses import PlainTextResponse
    from nicegui import app

    if any(getattr(r, "path", "") == "/health" for r in app.routes):
        return

    @app.get("/health", response_class=PlainTextResponse)
    def health() -> str:
        return "ok"


def public_config(host: HostSettings) -> GuiConfig:
    return GuiConfig(
        files=SessionFiles,
        public=True,
        max_segments=host.max_segments,
        max_upload=host.max_upload_bytes,
        session_ttl=host.session_ttl,
        job_timeout=host.job_timeout,
        max_jobs=host.max_jobs,
    )


def run_server(host: HostSettings) -> None:
    from nicegui import ui

    from slotfit import workers
    from slotfit.gui.page import page_root

    workers.configure(host.max_jobs)
    register_routes()
    ui.run(
        page_root(public_config(host)),
        host=host.host,
        port=host.port,
        show=False,
        reload=False,
        title="slotfit",
        favicon="✂",
        show_welcome_message=False,
    )
