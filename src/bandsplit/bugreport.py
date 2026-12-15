"""Звіт про помилку / ідея → нове issue на GitHub (відкривається в браузері з готовим текстом).

Особисті шляхи (ім'я користувача, назва комп'ютера) замінюються на заглушки. Користувач
бачить увесь текст до надсилання і сам натискає «Submit» на GitHub.
"""
from __future__ import annotations

import os
import platform
import re
import urllib.parse
from pathlib import Path

from . import __version__, paths, selfinstall
from .i18n import tr

ISSUES_NEW = f"https://github.com/{selfinstall.REPO}/issues/new"
MAX_URL = 3500  # довші посилання GitHub відкриває як «Whoops, something went wrong» (ліміт запиту разом із cookie)
KINDS = {"bug": "bug", "idea": "enhancement"}


def sanitize(text: str) -> str:
    home = str(Path.home())
    user = os.environ.get("USERNAME") or Path.home().name
    pc = os.environ.get("COMPUTERNAME") or platform.node()
    out = text.replace(home, "~").replace(home.replace("\\", "/"), "~")
    for word, repl in ((user, "<user>"), (pc, "<pc>")):
        if word and len(word) > 2:
            out = re.sub(re.escape(word), repl, out, flags=re.IGNORECASE)
    out = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "<email>", out)
    return out


def log_tail(lines: int = 60) -> str:
    path = paths.logs_dir() / "bandsplit.log"
    try:
        data = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    return "\n".join(data[-lines:])


def system_info(runtime_status: dict | None, lang: str) -> list[str]:
    info = (runtime_status or {}).get("info") or {}
    gpu = (runtime_status or {}).get("gpu") or {}
    return [
        f"BandSplit {__version__} ({'exe' if selfinstall.frozen() else 'dev'})",
        f"Windows: {platform.platform()}",
        f"GPU: {gpu.get('name') or '-'} / torch {info.get('torch', '-')} / cuda {info.get('cuda', '-')}",
        f"lang: {lang}",
    ]


def build(kind: str, title: str, description: str, include_tech: bool, context: str,
          runtime_status: dict | None, lang: str) -> dict:
    kind = kind if kind in KINDS else "bug"
    title = (title or "").strip() or (tr("Помилка") if kind == "bug" else tr("Ідея"))
    parts = [f"### {tr('Опис')}", (description or "").strip() or "-"]
    if context:
        parts += ["", f"### {tr('Повідомлення про помилку')}", "```", context.strip()[:1500], "```"]
    tech = ""
    if include_tech:
        parts += ["", f"### {tr('Система')}", *[f"- {x}" for x in system_info(runtime_status, lang)]]
        tech = log_tail()
    body = sanitize("\n".join(parts))
    log_block = ""
    if tech:
        log_text = sanitize(tech)
        # обрізаємо журнал з початку, поки посилання не влізе в ліміт
        while log_text:
            log_block = f"\n\n<details><summary>{tr('Журнал (останні рядки)')}</summary>\n\n```\n{log_text}\n```\n</details>"
            if len(_url(kind, title, body + log_block)) <= MAX_URL:
                break
            log_text = "\n".join(log_text.splitlines()[5:])
        else:
            log_block = ""
    # повний звіт (з довшим журналом) — для буфера обміну; у посилання йде скорочений
    complete = body + (f"\n\n<details><summary>{tr('Журнал (останні рядки)')}</summary>\n\n```\n{sanitize(tech)}\n```\n</details>" if tech else "")
    full = body + log_block
    note = "\n\n> " + tr("Повний текст звіту скопійовано в буфер обміну — вставте його сюди (Ctrl+V), якщо чогось бракує.")
    truncated = full != complete
    url = _url(kind, title, full + (note if truncated else ""))
    if len(url) > MAX_URL:  # дуже довгий опис
        cut = full[: max(300, len(full) - (len(url) - MAX_URL) // 3)]
        url = _url(kind, title, cut + note)
        while len(url) > MAX_URL and len(cut) > 300:
            cut = cut[: int(len(cut) * 0.85)]
            url = _url(kind, title, cut + note)
        truncated = True
    return {"title": title, "body": complete, "url": url, "truncated": truncated}


def _url(kind: str, title: str, body: str) -> str:
    query = urllib.parse.urlencode({"title": title, "body": body, "labels": KINDS.get(kind, "bug")})
    return f"{ISSUES_NEW}?{query}"
