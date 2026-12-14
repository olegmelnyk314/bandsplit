"""Збирає ключі перекладу з коду й перевіряє словники ui/i18n/{ru,en}.json.

    python tools/i18n_keys.py           → список відсутніх і зайвих ключів
    python tools/i18n_keys.py --list    → усі ключі (JSON)
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
I18N = SRC / "bandsplit" / "ui" / "i18n"

_STR = r'"((?:[^"\\\n]|\\.)*)"' + "|" + r"'((?:[^'\\\n]|\\.)*)'"
CALL = re.compile(r"\b(?:t|tr|N_)\(\s*(?:" + _STR + r")")
ATTR = re.compile(r'data-t(?:-ph|-title)?="([^"]+)"')


def _unescape(s: str) -> str:
    return s.encode("utf-8").decode("unicode_escape").encode("latin-1").decode("utf-8") if "\\" in s else s


def collect() -> set[str]:
    keys: set[str] = set()
    for path in [*SRC.rglob("*.py"), *SRC.rglob("*.js"), *SRC.rglob("*.html")]:
        if "__pycache__" in path.parts:
            continue
        text = path.read_text(encoding="utf-8")
        for m in CALL.finditer(text):
            s = m.group(1) if m.group(1) is not None else m.group(2)
            keys.add(_unescape(s))
        if path.suffix == ".html":
            keys.update(ATTR.findall(text))
    # лише рядки з кирилицею — решта (Python, назви форматів) не перекладається
    return {k for k in keys if re.search(r"[А-Яа-яІіЇїЄєҐґ]", k)}


def check() -> dict[str, dict[str, list[str]]]:
    keys = collect()
    report = {}
    for lang in ("ru", "en"):
        try:
            table = json.loads((I18N / f"{lang}.json").read_text(encoding="utf-8"))
        except FileNotFoundError:
            table = {}
        missing = sorted(k for k in keys if not table.get(k))
        unused = sorted(k for k in table if k not in keys)
        bad = sorted(k for k, v in table.items() if k in keys and set(re.findall(r"\{\w+\}", k)) != set(re.findall(r"\{\w+\}", v)))
        report[lang] = {"missing": missing, "unused": unused, "placeholders": bad}
    return report


if __name__ == "__main__":
    if "--list" in sys.argv:
        print(json.dumps(sorted(collect()), ensure_ascii=False, indent=1))
    else:
        rep = check()
        print(json.dumps({k: {kk: len(vv) for kk, vv in v.items()} for k, v in rep.items()}, ensure_ascii=False))
        for lang, r in rep.items():
            for kind, items in r.items():
                for it in items:
                    print(f"{lang} {kind}: {it}")
