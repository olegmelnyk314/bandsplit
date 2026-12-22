"""Командний рядок рушія. Запускається хостом у середовищі з torch:

    python -m bandsplit_engine check                 → JSON з версіями та наявністю GPU
    python -m bandsplit_engine run  <job.json>       → повна обробка пісні, події у stdout
    python -m bandsplit_engine mix  <mix.json>       → зведення вибраних стемів у файл
    python -m bandsplit_engine fetch <модель>        → завантажити модель поділу наперед
    python -m bandsplit_engine sheet <sheet.json>    → акорди пісні й лист «текст + акорди»
"""
from __future__ import annotations

import json
import sys
import traceback

from .protocol import emit


def _stage(name: str) -> None:
    """Етап перевірки — у stderr, щоб хост показав, що саме зараз вантажиться (і де застрягло)."""
    print(f"@@stage {name}", file=sys.stderr, flush=True)


def _check() -> int:
    import importlib.metadata as md

    info: dict = {"python": sys.version.split()[0]}
    _stage("numba")
    # до torch: torch сам підкладає свої DLL Visual C++, а аналіз темпу й акордів працює й без нього
    import numba.core.typeconv._typeconv  # noqa: F401
    _stage("torch")
    import torch

    info["torch"] = torch.__version__
    info["cuda"] = bool(torch.cuda.is_available())
    info["gpu_name"] = torch.cuda.get_device_name(0) if info["cuda"] else None
    for pkg in ("demucs", "librosa", "basic-pitch", "soundfile", "imageio-ffmpeg"):
        info[pkg] = md.version(pkg)
    _stage("ffmpeg")
    import imageio_ffmpeg

    info["ffmpeg"] = imageio_ffmpeg.get_ffmpeg_exe()
    _stage("basic-pitch")
    import basic_pitch.inference  # noqa: F401 — перевіряємо, що модель нот імпортується
    _stage("demucs")
    import demucs.pretrained  # noqa: F401
    _stage("done")

    print(json.dumps(info))
    return 0


def _fetch(name: str) -> int:
    from demucs.pretrained import get_model

    get_model(name)
    if name == "htdemucs_6s":
        from .separate import BASS_MODEL

        get_model(BASS_MODEL)
    print(json.dumps({"ok": True, "model": name}))
    return 0


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    cmd, *rest = argv
    if cmd in ("run", "sheet", "extras", "mix"):
        from .power import prepare_process

        prepare_process()
    try:
        if cmd == "check":
            return _check()
        if cmd == "fetch":
            return _fetch(rest[0] if rest else "htdemucs_6s")
        if cmd == "run":
            from .pipeline import run_job

            job = json.loads(open(rest[0], encoding="utf-8").read())
            run_job(job)
            return 0
        if cmd == "sheet":
            from .sheet import run_sheet

            job = json.loads(open(rest[0], encoding="utf-8").read())
            run_sheet(job)
            return 0
        if cmd == "extras":
            from .extras import run_extras

            job = json.loads(open(rest[0], encoding="utf-8").read())
            run_extras(job)
            return 0
        if cmd == "mix":
            from .mixdown import run_mix

            job = json.loads(open(rest[0], encoding="utf-8").read())
            run_mix(job)
            return 0
    except KeyboardInterrupt:
        return 130
    except Exception as exc:  # noqa: BLE001 — віддати хосту зрозумілу помилку
        emit("error", message=str(exc) or exc.__class__.__name__, trace=traceback.format_exc())
        return 1
    print(f"Невідома команда: {cmd}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
