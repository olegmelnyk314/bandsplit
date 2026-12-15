"""Запуск BandSplit.

    python -m bandsplit            → вікно програми
    python -m bandsplit --setup    → встановити компоненти в консолі (додатково: --cpu)
    python -m bandsplit --status   → стан компонентів
    python -m bandsplit --serve    → режим розробки: без вікна, інтерфейс у браузері за надрукованою адресою
    BandSplit.exe --uninstall      → видалення (викликається з «Програми та компоненти»)
    BandSplit.exe --uninstall --yes --wait-pid N → те саме з кнопки в налаштуваннях: без питання,
                                     спершу чекаємо, поки закриється вікно програми (процес N)
"""
from __future__ import annotations

import json
import sys


def _console_setup(force_cpu: bool) -> int:
    from . import logsetup, runtime

    logsetup.setup()
    last = {"step": None}

    def emit(ev: dict) -> None:
        if ev.get("step") != last["step"]:
            last["step"] = ev.get("step")
            print(f"\n=== Крок {ev['step']}/{ev['total']}: {ev['label']}", flush=True)
        if ev.get("line"):
            print("   " + ev["line"], flush=True)

    inst = runtime.Installer(emit, force_cpu=force_cpu)
    print(f"Відеокарта: {inst.gpu.name or 'немає NVIDIA'} → збірка torch: {inst.gpu.title}")
    try:
        info = inst.run()
    except KeyboardInterrupt:
        inst.cancel()
        print("\nСкасовано.")
        return 130
    except Exception as exc:  # noqa: BLE001
        print(f"\nПОМИЛКА: {exc}")
        return 1
    print("\nГотово:", json.dumps(info, ensure_ascii=False, indent=2))
    return 0


def _serve() -> int:
    import time

    from . import logsetup, paths
    from .api import Api
    from .server import MediaServer
    from .settings import Settings

    logsetup.setup()
    settings = Settings()
    from . import i18n

    i18n.set_lang(settings.lang)
    server = MediaServer(paths.ui_dir(), lambda: settings.library)
    server.start()
    api = Api(settings, server.base)
    server.dev_api = api
    print(f"{server.base}/ui/index.html", flush=True)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        api._shutdown()
    return 0


def _message(text: str, title: str = "BandSplit", ask: bool = False) -> bool:
    try:
        import ctypes

        flags = 0x40 | (0x04 if ask else 0x00)  # MB_ICONINFORMATION | MB_YESNO
        return ctypes.windll.user32.MessageBoxW(None, text, title, flags) in (1, 6)
    except (AttributeError, OSError):
        print(text)
        return not ask


def _wait_pid(pid: int, timeout: float = 60.0) -> None:
    """Дочекатися завершення процесу (вікна програми), щоб його файли вже не були зайняті."""
    try:
        import ctypes

        k32 = ctypes.windll.kernel32
        handle = k32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if handle:
            k32.WaitForSingleObject(handle, int(timeout * 1000))
            k32.CloseHandle(handle)
    except (AttributeError, OSError):
        pass
    import time

    time.sleep(1.5)  # WebView2 закриває свої процеси трохи пізніше


def _uninstall(args: list[str]) -> int:
    from . import i18n, logsetup, selfinstall
    from .i18n import tr
    from .settings import Settings

    logsetup.setup()
    settings = Settings()
    i18n.set_lang(settings.lang)
    if "--wait-pid" in args:
        try:
            _wait_pid(int(args[args.index("--wait-pid") + 1]))
        except (IndexError, ValueError):
            pass
    if "--yes" not in args and not _message(tr("Видалити BandSplit і завантажені компоненти?\n\nРозібрані пісні залишаться в папці:\n{path}", path=str(settings.library)), ask=True):
        return 1
    selfinstall.uninstall()
    _message(tr("BandSplit видалено. Дякуємо, що користувались!"))
    return 0


def main() -> int:
    args = sys.argv[1:]
    if "--setup" in args:
        return _console_setup("--cpu" in args)
    if "--status" in args:
        from . import runtime

        print(json.dumps(runtime.status(), ensure_ascii=False, indent=2))
        return 0
    if "--serve" in args:
        return _serve()
    if "--uninstall" in args:
        return _uninstall(args)
    from .app import main as app_main

    app_main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
