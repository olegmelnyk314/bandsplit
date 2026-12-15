"""Точка входу для PyInstaller (у зібраному exe немає пакета-«батька» для python -m)."""
import os
import sys

if sys.stdout is None:  # віконний exe: print() не повинен падати (наприклад, з --setup)
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")



def _relaunch_if_stale_bundle() -> None:
    """Старі версії (до 0.3.4) при оновленні запускали нову копію з «чужим» середовищем, і вона
    брала файли з тимчасової папки старої (а та її видаляє) — порожнє вікно або помилка.
    Бачимо, що розпаковані файли не від цієї збірки, — перезапускаємось начисто."""
    mei = getattr(sys, "_MEIPASS", None)
    if not mei or os.environ.get("BANDSPLIT_RELAUNCHED"):
        return
    from bandsplit import __version__

    try:
        with open(os.path.join(mei, "bandsplit_build.txt"), encoding="utf-8") as f:
            stamp = f.read().strip()
    except OSError:
        stamp = ""
    if stamp == __version__:
        return
    import subprocess

    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("_PYI", "_MEI"))}
    env.update(PYINSTALLER_RESET_ENVIRONMENT="1", BANDSPLIT_RELAUNCHED="1")
    env["PATH"] = os.pathsep.join(p for p in env.get("PATH", "").split(os.pathsep) if not p.startswith(mei))
    try:
        subprocess.Popen([sys.executable, *sys.argv[1:]], env=env, close_fds=True,
                         cwd=os.path.dirname(sys.executable), creationflags=0x00000008 | 0x00000200)
    except OSError:
        return  # не вдалося — пробуємо працювати як є
    os._exit(0)


_relaunch_if_stale_bundle()
from bandsplit.__main__ import main  # noqa: E402

sys.exit(main())
