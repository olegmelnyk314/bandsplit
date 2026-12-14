"""Головне вікно StemDeck (pywebview + вбудований у Windows WebView2)."""
from __future__ import annotations

import logging

from . import __version__, logsetup, paths
from .api import Api
from .server import MediaServer
from .settings import Settings

log = logging.getLogger(__name__)


def main() -> None:
    import webview
    from webview.dom import DOMEventHandler

    log_path = logsetup.setup()
    log.info("StemDeck %s, лог: %s", __version__, log_path)

    settings = Settings()
    server = MediaServer(paths.ui_dir(), lambda: settings.library)
    server.start()
    api = Api(settings, server.base)

    window = webview.create_window(
        "StemDeck",
        f"{server.base}/ui/index.html",
        js_api=api,
        width=1360,
        height=880,
        min_size=(1060, 680),
        background_color="#0c0e13",
        text_select=False,
    )
    api._attach(window)

    def on_drop(event: dict) -> None:
        files = [f.get("pywebviewFullPath") for f in event.get("dataTransfer", {}).get("files", [])]
        files = [f for f in files if f]
        if files:
            api._dropped(files)

    def on_start() -> None:
        window.dom.document.events.drop += DOMEventHandler(on_drop, prevent_default=True, stop_propagation=True)

    def on_closing() -> None:
        api._shutdown()

    window.events.closing += on_closing
    webview.start(
        on_start,
        private_mode=False,
        storage_path=str(paths.home() / "webview"),
        debug=bool(__import__("os").environ.get("STEMDECK_DEBUG")),
    )
    server.stop()
