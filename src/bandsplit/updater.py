"""Оновлення через GitHub Releases: перевірка, завантаження з перевіркою SHA-256, заміна exe.

Звертаємось лише до api.github.com / github.com, без жодних даних користувача.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import time
import urllib.request
from pathlib import Path
from typing import Callable

from . import __version__, paths, selfinstall
from .i18n import tr

log = logging.getLogger(__name__)

REPO = selfinstall.REPO
# BANDSPLIT_UPDATE_URL — лише для тестів (локальний «реліз»)
LATEST_URL = os.environ.get("BANDSPLIT_UPDATE_URL") or f"https://api.github.com/repos/{REPO}/releases/latest"
ASSET_NAME = "BandSplit.exe"
CHECK_EVERY = 6 * 3600
UA = f"BandSplit/{__version__} (+https://github.com/{REPO})"


def _get_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _notes(body: str) -> str:
    """Текст «що нового» без службового розділу про підпис коду (його вимагає SignPath)."""
    body = body.split("### Code signing policy")[0].rstrip()
    if body.endswith("---"):
        body = body[:-3]
    return body.strip()[:3000]


def parse_release(data: dict) -> dict | None:
    """З відповіді GitHub — опис оновлення, якщо є exe-файл."""
    asset = next((a for a in data.get("assets", []) if a.get("name") == ASSET_NAME), None)
    if not asset or data.get("draft") or data.get("prerelease"):
        return None
    digest = asset.get("digest") or ""
    return {
        "version": str(data.get("tag_name", "")).lstrip("vV"),
        # службовий розділ про підпис (вимога SignPath, .github/release-footer.md) у «Що нового?» не показуємо
        "notes": _notes(data.get("body") or ""),
        "page": data.get("html_url") or f"https://github.com/{REPO}/releases",
        "url": asset.get("browser_download_url"),
        "size": int(asset.get("size") or 0),
        "sha256": digest.split(":", 1)[1].lower() if digest.startswith("sha256:") else "",
    }


def is_newer(latest: str, current: str = __version__) -> bool:
    return selfinstall.parse_version(latest) > selfinstall.parse_version(current)


class Updater:
    def __init__(self, emit: Callable[[dict], None], enabled: Callable[[], bool]) -> None:
        self.emit = emit
        self.enabled = enabled
        self.state: dict = {"status": "idle", "current": __version__, "can_apply": selfinstall.frozen()}
        self._lock = threading.Lock()
        self._last_check = 0.0
        self._file: Path | None = None
        threading.Thread(target=self._loop, name="updater", daemon=True).start()

    def _set(self, **kw) -> None:
        self.state.update(kw)
        self.emit({"type": "update"})

    def _loop(self) -> None:
        time.sleep(4)  # не заважаємо запуску
        while True:
            if self.enabled() and time.time() - self._last_check > CHECK_EVERY and self.state["status"] in ("idle", "none", "error"):
                self.check()
            time.sleep(600)

    def check(self) -> dict:
        with self._lock:
            self._last_check = time.time()
            self._set(status="checking", error=None)
            try:
                info = parse_release(_get_json(LATEST_URL))
            except Exception as exc:  # noqa: BLE001 — офлайн, ліміт GitHub тощо: тихо
                log.info("Перевірка оновлень не вдалася: %s", exc)
                self._set(status="error", error=tr("Не вдалося перевірити оновлення (немає інтернету?)"))
                return self.state
            if info and is_newer(info["version"]):
                log.info("Доступна версія %s", info["version"])
                self._set(status="available", **info)
            else:
                self._set(status="none", checked=time.strftime("%H:%M"))
            return self.state

    def download(self) -> None:
        if self.state.get("status") not in ("available", "error") or not self.state.get("url"):
            return
        threading.Thread(target=self._download, name="update-download", daemon=True).start()

    def _download(self) -> None:
        st = self.state
        folder = paths.home() / "updates"
        folder.mkdir(parents=True, exist_ok=True)
        dest = folder / f"BandSplit-{st['version']}.exe"
        part = dest.with_suffix(".part")
        self._set(status="downloading", progress=0.0, error=None)
        try:
            req = urllib.request.Request(st["url"], headers={"User-Agent": UA})
            sha = hashlib.sha256()
            with urllib.request.urlopen(req, timeout=60) as resp, open(part, "wb") as out:
                total = int(resp.headers.get("Content-Length") or st.get("size") or 0)
                done, last = 0, 0.0
                while chunk := resp.read(256 * 1024):
                    out.write(chunk)
                    sha.update(chunk)
                    done += len(chunk)
                    if total and time.monotonic() - last > 0.25:
                        last = time.monotonic()
                        self._set(progress=round(done / total * 100, 1))
            if st.get("sha256") and sha.hexdigest() != st["sha256"]:
                part.unlink(missing_ok=True)
                raise RuntimeError(tr("Завантажений файл пошкоджений — спробуйте ще раз."))
            os.replace(part, dest)
            self._file = dest
            self._set(status="ready", progress=100.0)
        except Exception as exc:  # noqa: BLE001
            log.exception("Завантаження оновлення")
            part.unlink(missing_ok=True)
            self._set(status="error", error=str(exc) if isinstance(exc, RuntimeError) else tr("Не вдалося завантажити оновлення. Перевірте інтернет і спробуйте ще раз."))

    def apply(self) -> Path:
        """Ставить завантажений exe на місце поточного і запускає його. Після цього процес треба закрити."""
        if not selfinstall.frozen():
            raise RuntimeError(tr("Оновлення встановлюється лише у зібраній програмі (BandSplit.exe)."))
        if self.state.get("status") != "ready" or not self._file or not self._file.is_file():
            raise RuntimeError(tr("Оновлення ще не завантажено."))
        target = selfinstall.installed_exe() if selfinstall.is_installed() else selfinstall.current_exe()
        selfinstall.place_exe(self._file, target)
        if selfinstall.is_installed():
            selfinstall.register(target, self.state["version"])
        log.info("Оновлено до %s: %s", self.state["version"], target)
        selfinstall.launch(target, "--updated")
        try:
            self._file.unlink()
        except OSError:
            pass
        return target
