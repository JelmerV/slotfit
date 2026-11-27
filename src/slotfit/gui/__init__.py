"""The GUI (SPEC §9): one NiceGUI page per browser tab. Only this package and ``forms`` import NiceGUI."""

from __future__ import annotations

from slotfit.gui.page import GuiConfig, Page, page_root


def run_gui(
    file: str = "",
    *,
    host: str = "127.0.0.1",
    port: int = 8080,
    show: bool = True,
    config: GuiConfig | None = None,
) -> None:
    """Serve the page (local: on this computer, opening the browser)."""
    from nicegui import ui

    from slotfit import workers

    cfg = config or GuiConfig(open_path=file)
    workers.configure(1)
    ui.run(
        page_root(cfg), host=host, port=port, show=show, reload=False, title="slotfit", favicon="✂", show_welcome_message=False
    )


__all__ = ["GuiConfig", "Page", "page_root", "run_gui"]
