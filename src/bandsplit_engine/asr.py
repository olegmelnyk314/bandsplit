"""Розпізнавання слів пісні з доріжки вокалу (OpenAI Whisper, локально).

* Модель завантажується один раз, коли людина вперше натисне «Розпізнати слова»:
  англійська — small.en (≈ 460 МБ), інші мови — small (≈ 460 МБ).
* Розпізнаємо чистий вокал (після поділу), а місця без голосу глушимо: на тиші й програшах
  Whisper любить «вигадувати» фрази на кшталт «Thank you for watching».
* Для кожного слова є час — акорди стають точно над тим словом, на якому змінюються.
"""
from __future__ import annotations

import hashlib
import os
import re
import urllib.request
from pathlib import Path

import numpy as np

from .i18n import tr
from .protocol import emit, log

MODELS = {"en": "small.en", "multi": "small"}
SR = 16000
MAX_WORDS = 9  # довші фрази ріжемо на рядки
GAP = 0.7  # пауза між словами (с), після якої — новий рядок


def models_dir() -> Path:
    base = os.environ.get("TORCH_HOME")
    root = Path(base).parent / "whisper" if base else Path.home() / ".cache" / "whisper"
    root.mkdir(parents=True, exist_ok=True)
    return root


def ensure_model(name: str, on_progress=None) -> Path:
    """Завантажує модель (з перевіркою SHA-256 з адреси файлу), якщо її ще немає."""
    import whisper

    url = whisper._MODELS[name]
    expected = url.split("/")[-2]
    dest = models_dir() / os.path.basename(url)
    if dest.is_file() and _sha256(dest) == expected:
        return dest
    part = dest.with_suffix(".part")
    req = urllib.request.Request(url, headers={"User-Agent": "BandSplit"})
    with urllib.request.urlopen(req, timeout=60) as resp, open(part, "wb") as out:
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = resp.read(1 << 20)
            if not chunk:
                break
            out.write(chunk)
            done += len(chunk)
            if on_progress and total:
                on_progress(done / total * 100, done, total)
    if _sha256(part) != expected:
        part.unlink(missing_ok=True)
        raise RuntimeError(tr("Модель розпізнавання завантажилась пошкодженою — спробуйте ще раз."))
    part.replace(dest)
    return dest


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _gate(vocals16: np.ndarray, act: np.ndarray, frame: float) -> np.ndarray:
    """Глушить місця без голосу (з запасом 0.4 с і плавними краями)."""
    if not len(act):
        return vocals16
    pad = int(0.4 / frame)
    a = np.convolve(act, np.ones(2 * pad + 1), mode="same") > 0
    mask = np.repeat(a.astype(np.float32), int(SR * frame))
    mask = np.convolve(mask, np.ones(800) / 800, mode="same")  # 50 мс згладжування
    n = min(len(mask), len(vocals16))
    out = np.zeros_like(vocals16)
    out[:n] = vocals16[:n] * mask[:n]
    return out


def transcribe(vocals: np.ndarray, sr: int, act: np.ndarray, frame: float, lang: str,
               on_progress=None) -> list[dict]:
    """Повертає слова: [[початок, кінець, слово], ...] (рядки з них робить to_lines)."""
    import librosa
    import torch
    import importlib

    import whisper

    # не «import whisper.transcribe as wt»: так повертається функція transcribe, а не модуль
    wt = importlib.import_module("whisper.transcribe")

    name = MODELS["en" if lang == "en" else "multi"]
    path = ensure_model(name, lambda p, d, t: on_progress and on_progress("download", p))
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = whisper.load_model(str(path), device=device)

    mono = vocals.mean(axis=0) if vocals.ndim == 2 else vocals
    audio = librosa.resample(mono.astype(np.float32), orig_sr=sr, target_sr=SR)
    audio = _gate(audio, act, frame)
    peak = float(np.abs(audio).max())
    if peak > 0:
        audio = audio / peak * 0.9

    # прогрес Whisper іде через tqdm — підміняємо своїм лічильником
    class Bar:
        def __init__(self, total=None, **kw):
            self.total, self.n = total or 1, 0

        def update(self, k):
            self.n += k
            if on_progress:
                on_progress("transcribe", min(100.0, self.n / self.total * 100))

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    orig = wt.tqdm.tqdm
    wt.tqdm.tqdm = Bar
    try:
        result = model.transcribe(
            audio, language="en" if lang == "en" else (None if lang in ("", "auto", "multi") else lang),
            task="transcribe", word_timestamps=True, condition_on_previous_text=False,
            fp16=device == "cuda", verbose=False, temperature=(0.0, 0.2, 0.4, 0.6),
            no_speech_threshold=0.6, hallucination_silence_threshold=2.0,
        )
    finally:
        wt.tqdm.tqdm = orig
        del model
        if device == "cuda":
            torch.cuda.empty_cache()
    words = []
    for seg in result.get("segments", []):
        for w in seg.get("words") or []:
            text = (w.get("word") or "").strip()
            if text:
                words.append((float(w["start"]), float(w["end"]), text))
    log(f"Whisper ({name}, {device}): {len(words)} слів, мова {result.get('language')}")
    return [list(w) for w in _drop_unvoiced(words, act, frame)]


def _drop_unvoiced(words: list[tuple], act: np.ndarray, frame: float) -> list[tuple]:
    """Слова там, де в доріжці вокалу голосу немає, — вигадані: прибираємо."""
    if not len(act):
        return words
    out = []
    for a, b, w in words:
        i, j = int(a / frame), max(int(a / frame) + 1, int(b / frame))
        lo, hi = max(0, i - 4), min(len(act), j + 4)
        if hi > lo and float(act[lo:hi].mean()) >= 0.2:
            out.append((a, b, w))
    return out


_I_FORMS = {"I", "I'm", "I'll", "I've", "I'd", "Я"}


def _phrases(words: list) -> list[list]:
    """Межі фраз: пауза, слово з великої літери (Whisper пише ними початок фрази), крапка."""
    out: list[list] = []
    for w in words:
        if out:
            line = out[-1]
            gap, prev = w[0] - line[-1][1], line[-1][2]
            starts = w[2][:1].isupper() and w[2].strip(",.!?") not in _I_FORMS
            if not (gap > GAP or (starts and len(line) >= 2) or (re.search(r"[.!?]$", prev) and len(line) >= 2)):
                line.append(w)
                continue
        out.append([w])
    return out


def _split_long(line: list) -> list[list]:
    """Задовгий рядок ділимо в найкращому місці: після коми або на найдовшій паузі."""
    if len(line) <= MAX_WORDS:
        return [line]
    best, score = len(line) // 2, -1.0
    for i in range(3, len(line) - 2):
        sc = (line[i][0] - line[i - 1][1]) + (0.5 if re.search(r"[,;:]$", line[i - 1][2]) else 0) \
            - abs(i - len(line) / 2) * 0.03
        if sc > score:
            best, score = i, sc
    return _split_long(line[:best]) + _split_long(line[best:])


def _merge_short(lines: list[list]) -> list[list]:
    """Обривки на 1–2 слова («you know») доклеюємо до сусіднього рядка, якщо пауза коротка."""
    out: list[list] = []
    for ln in lines:
        if out and len(ln) <= 2 and len(out[-1]) + len(ln) <= MAX_WORDS + 1 and ln[0][0] - out[-1][-1][1] < 0.5:
            out[-1] = out[-1] + ln
        elif out and len(out[-1]) <= 2 and len(out[-1]) + len(ln) <= MAX_WORDS + 1 and ln[0][0] - out[-1][-1][1] < 0.5:
            out[-1] = out[-1] + ln
        else:
            out.append(ln)
    return out


def to_lines(words: list) -> list[dict]:
    """Слова → рядки: [{"t", "e", "text", "words": [[початок, кінець, позиція в рядку], ...]}]."""
    lines = _merge_short([part for ph in _phrases([tuple(w) for w in words]) for part in _split_long(ph)])
    out = []
    for ln in lines:
        text, marks = "", []
        for a, b, w in ln:
            if text:
                text += " "
            marks.append([round(a, 2), round(b, 2), len(text)])
            text += w
        out.append({"t": round(ln[0][0], 2), "e": round(ln[-1][1], 2), "text": text, "words": marks})
    return out


_to_lines = to_lines
