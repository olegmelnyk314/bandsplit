"""Читання будь-якого аудіо/відео через ffmpeg і запис результатів."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import numpy as np

from .i18n import tr

SAMPLE_RATE = 44100

_NO_WINDOW = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}


def ffmpeg_exe() -> str:
    import imageio_ffmpeg

    return imageio_ffmpeg.get_ffmpeg_exe()


def decode(path: Path, sr: int = SAMPLE_RATE) -> np.ndarray:
    """Повертає float32 масив (2, n) — стерео, частота sr. Моно дублюється в обидва канали."""
    cmd = [
        ffmpeg_exe(), "-nostdin", "-hide_banner", "-v", "error",
        "-i", str(path), "-map", "0:a:0", "-vn",
        "-f", "f32le", "-acodec", "pcm_f32le", "-ac", "2", "-ar", str(sr), "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, **_NO_WINDOW)
    if proc.returncode != 0 or not proc.stdout:
        err = proc.stderr.decode("utf-8", "replace").strip().splitlines()
        reason = err[-1] if err else tr("невідома помилка")
        raise RuntimeError(tr("Не вдалося прочитати аудіо з файлу «{name}»: {reason}", name=path.name, reason=reason))
    data = np.frombuffer(proc.stdout, dtype=np.float32)
    data = data[: len(data) // 2 * 2].reshape(-1, 2).T.copy()
    if data.shape[1] < sr:  # коротше секунди — це майже напевно не пісня
        raise RuntimeError(tr("Файл занадто короткий (менше 1 секунди)."))
    return data


def write_wav(path: Path, audio: np.ndarray, sr: int = SAMPLE_RATE, subtype: str = "PCM_16") -> None:
    import soundfile as sf

    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(path), np.clip(audio.T, -1.0, 1.0), sr, subtype=subtype)


def read_wav(path: Path) -> tuple[np.ndarray, int]:
    import soundfile as sf

    data, sr = sf.read(str(path), dtype="float32", always_2d=True)
    return data.T, sr


def encode(src_wav: Path, dest: Path, bitrate: str = "320k") -> None:
    """Конвертує wav у mp3/flac/ogg/m4a за розширенням dest."""
    ext = dest.suffix.lower()
    codec = {
        ".mp3": ["-c:a", "libmp3lame", "-b:a", bitrate],
        ".flac": ["-c:a", "flac"],
        ".ogg": ["-c:a", "libvorbis", "-q:a", "6"],
        ".m4a": ["-c:a", "aac", "-b:a", "256k"],
        ".wav": ["-c:a", "pcm_s16le"],
    }.get(ext)
    if codec is None:
        raise ValueError(tr("Непідтримуваний формат: {ext}", ext=ext))
    cmd = [ffmpeg_exe(), "-nostdin", "-hide_banner", "-v", "error", "-y", "-i", str(src_wav), *codec, str(dest)]
    proc = subprocess.run(cmd, capture_output=True, **_NO_WINDOW)
    if proc.returncode != 0:
        raise RuntimeError(tr("Помилка кодування: ") + proc.stderr.decode("utf-8", "replace").strip()[-300:])


def stretch(src_wav: Path, dest: Path, sr: int, rate: float, semitones: int) -> None:
    """Темп (rate: 0.4..1.5, без зміни тону) і тон (±12 півтонів, без зміни темпу) — фільтрами ffmpeg."""
    f = 2.0 ** (semitones / 12.0)
    filters = []
    if semitones:
        filters += [f"asetrate={sr * f:.3f}", f"aresample={sr}"]
    tempo = rate / f  # asetrate змінює й швидкість — компенсуємо в atempo
    while tempo < 0.5:  # один atempo приймає 0.5..100
        filters.append("atempo=0.5")
        tempo /= 0.5
    if abs(tempo - 1.0) > 1e-4:
        filters.append(f"atempo={tempo:.6f}")
    cmd = [ffmpeg_exe(), "-nostdin", "-hide_banner", "-v", "error", "-y", "-i", str(src_wav),
           "-af", ",".join(filters) or "anull", "-c:a", "pcm_s16le", str(dest)]
    proc = subprocess.run(cmd, capture_output=True, **_NO_WINDOW)
    if proc.returncode != 0:
        raise RuntimeError(tr("Помилка зміни темпу / тону: ") + proc.stderr.decode("utf-8", "replace").strip()[-300:])


def peaks(audio: np.ndarray, buckets: int = 1800) -> list[float]:
    """Огинаюча для відображення хвилі: максимум |сигналу| у кожному з buckets відрізків."""
    mono = np.abs(audio).max(axis=0)
    n = len(mono)
    if n == 0:
        return [0.0] * buckets
    edges = np.linspace(0, n, buckets + 1, dtype=np.int64)
    out = np.maximum.reduceat(mono, edges[:-1].clip(max=n - 1))
    return [round(float(v), 3) for v in out]
