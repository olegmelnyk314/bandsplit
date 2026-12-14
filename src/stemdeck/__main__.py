"""Запуск StemDeck.

    python -m stemdeck            → вікно програми
    python -m stemdeck --setup    → встановити компоненти в консолі (додатково: --cpu)
    python -m stemdeck --status   → стан компонентів
    python -m stemdeck --serve    → режим розробки: без вікна, інтерфейс у браузері за надрукованою адресою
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
    from .app import main as app_main

    app_main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
