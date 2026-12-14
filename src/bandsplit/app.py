"""Головне вікно BandSplit (pywebview + вбудований у Windows WebView2)."""
from __future__ import annotations

import logging
import sys
import time

from . import __version__, i18n, logsetup, paths, selfinstall
from .api import Api
from .server import MediaServer
from .settings import Settings

log = logging.getLogger(__name__)


def main() -> None:
    import webview
    from webview.dom import DOMEventHandler

    log_path = logsetup.setup()
    log.info("BandSplit %s, лог: %s", __version__, log_path)

    settings = Settings()
    i18n.set_lang(settings.lang)
    if selfinstall.frozen():
        selfinstall.cleanup_old()
        if selfinstall.handoff_on_start():  # до м'ютекса: цей процес одразу завершується
            log.info("Запуск передано встановленій копії: %s", selfinstall.installed_exe())
            return
    # після оновлення стара копія ще кілька секунд закривається — чекаємо її, а не виходимо
    if not _single_instance(wait=15 if "--updated" in sys.argv else 0):
        log.info("BandSplit уже запущено — показую наявне вікно")
        return
    if not selfinstall.frozen():
        _set_app_id()  # у режимі розробки інакше в панелі задач буде значок python.exe
    server = MediaServer(paths.ui_dir(), lambda: settings.library)
    server.start()
    api = Api(settings, server.base)

    window = webview.create_window(
        "BandSplit",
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

    def on_closing():
        if api.busy() and not _ask(i18n.tr("Ще йде обробка. Закрити BandSplit? Недороблена пісня не збережеться.")):
            return False  # pywebview скасовує закриття
        api._shutdown()
        return True

    window.events.closing += on_closing
    icon = paths.ui_dir() / "favicon.ico"
    webview.start(
        on_start,
        icon=str(icon) if icon.is_file() else None,
        private_mode=False,
        storage_path=str(paths.home() / "webview"),
        debug=bool(__import__("os").environ.get("BANDSPLIT_DEBUG")),
    )
    server.stop()


_MUTEX = None


def _single_instance(wait: float = 0) -> bool:
    """Один BandSplit на користувача. Exe стартує кілька секунд, і люди клацають ярлик удруге —
    два вікна означали б дві черги й два Demucs одночасно (майже гарантована нестача пам'яті)."""
    global _MUTEX
    try:
        import ctypes

        k32, u32 = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.windll.user32
        k32.CreateMutexW.restype = ctypes.c_void_p
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        deadline = time.monotonic() + wait
        while True:
            _MUTEX = k32.CreateMutexW(None, False, "Local\\BandSplit.SingleInstance")
            if ctypes.get_last_error() != 183:  # ERROR_ALREADY_EXISTS
                return True
            if time.monotonic() >= deadline:
                break
            k32.CloseHandle(_MUTEX)
            _MUTEX = None
            time.sleep(0.5)
        hwnd = u32.FindWindowW(None, "BandSplit")
        if hwnd:
            u32.ShowWindow(hwnd, 9)  # SW_RESTORE
            u32.SetForegroundWindow(hwnd)
        return False
    except (AttributeError, OSError):
        return True


def _ask(text: str) -> bool:
    try:
        import ctypes

        # MB_YESNO | MB_ICONWARNING | MB_TOPMOST
        return ctypes.windll.user32.MessageBoxW(None, text, "BandSplit", 0x4 | 0x30 | 0x40000) == 6
    except (AttributeError, OSError):
        return True


def _set_app_id() -> None:
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("BandSplit.App")
    except (AttributeError, OSError):
        pass
