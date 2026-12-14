"""Лист «текст + акорди»: акорди пісні + текст (з LRCLIB, з часом кожного рядка).

* Час рядків у базі — для студійної версії; у вашому файлі пісня може починатися раніше чи пізніше
  (інший реліз, тиша на початку). Тому зсув підбираємо самі: шукаємо, за якого зсуву початки рядків
  найкраще збігаються з моментами, коли в доріжці вокалу з'являється голос.
* Слова всередині рядка розкладаємо рівномірно (за кількістю літер) — для «приблизно над яким словом
  міняється акорд» цього досить.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np

from . import audio, chords
from .protocol import emit, log

FRAME = 0.05  # с, крок кривої «чи звучить голос»
_LRC = re.compile(r"\[(\d+):(\d+(?:[.:]\d+)?)\]")


def parse_lrc(text: str) -> list[tuple[float, str]]:
    """«[01:02.50] слова» → [(62.5, "слова")]; кілька міток в одному рядку — кілька рядків."""
    out = []
    for raw in (text or "").splitlines():
        stamps = _LRC.findall(raw)
        words = _LRC.sub("", raw).strip()
        for m, s in stamps:
            out.append((int(m) * 60 + float(s.replace(":", ".")), words))
    out.sort(key=lambda x: x[0])
    return out


def _mono(x: np.ndarray) -> np.ndarray:
    return x.mean(axis=0) if x.ndim == 2 else x


def _project(song_dir: Path) -> dict:
    return json.loads((song_dir / "project.json").read_text(encoding="utf-8"))


def _stem(song_dir: Path, project: dict, sid: str) -> np.ndarray | None:
    for st in project.get("stems", []):
        if st.get("id") == sid:
            p = song_dir / st["file"]
            if p.is_file():
                return _mono(audio.read_wav(p)[0])
    return None


def harmonic_parts(song_dir: Path, project: dict) -> tuple[np.ndarray, np.ndarray | None, int]:
    """Гармонічні доріжки, які справді звучать (без вокалу й ударних), і бас окремо."""
    total, bass, sr = None, None, audio.SAMPLE_RATE
    for st in project.get("stems", []):
        sid = st.get("id")
        if sid in ("vocals", "drums") or st.get("present") is False:
            continue
        data, sr = audio.read_wav(song_dir / st["file"])
        m = _mono(data)
        total = m if total is None else total[: len(m)] + m[: len(total)]
        if sid == "bass":
            bass = m
    if total is None:  # 4-доріжкова модель без «інше» тощо — беремо оригінал
        data, sr = audio.read_wav(song_dir / project["original"])
        total = _mono(data)
    return total, bass, sr


def compute_chords(song_dir: Path, project: dict) -> list[list]:
    harmonic, bass, sr = harmonic_parts(song_dir, project)
    return chords.detect(harmonic, bass, sr, project.get("beats") or [], float(project.get("duration") or len(harmonic) / sr),
                         project.get("key"))


def vocal_activity(song_dir: Path, project: dict) -> np.ndarray:
    """Крива 0/1 з кроком FRAME: де в доріжці вокалу є голос (відносно всього міксу)."""
    voc = _stem(song_dir, project, "vocals")
    if voc is None:
        return np.zeros(0)
    mix = _mono(audio.read_wav(song_dir / project["original"])[0])
    sr = audio.SAMPLE_RATE
    hop = int(sr * FRAME)
    n = min(len(voc), len(mix)) // hop

    def frames(x):
        return np.sqrt((x[: n * hop].reshape(n, hop).astype(np.float64) ** 2).mean(axis=1) + 1e-12)

    v, m = frames(voc), frames(mix)
    act = (20 * np.log10(v / m) > -14) & (20 * np.log10(v) > -45)
    # згладжування ~0.25 с
    k = np.ones(5) / 5
    return (np.convolve(act.astype(float), k, mode="same") > 0.5).astype(np.float32)


def best_offset(starts: list[float], act: np.ndarray, span: float = 20.0) -> tuple[float, float]:
    """Зсув (с), за якого рядки найкраще падають на початки фраз вокалу. Повертає (зсув, якість 0..1)."""
    if not len(act) or not starts:
        return 0.0, 0.0
    cs = np.concatenate([[0.0], np.cumsum(act)])

    def mean(a: np.ndarray, b: np.ndarray) -> np.ndarray:
        ia = np.clip((a / FRAME).astype(int), 0, len(act))
        ib = np.clip((b / FRAME).astype(int), 0, len(act))
        return (cs[ib] - cs[ia]) / np.maximum(1, ib - ia)

    s = np.array(starts)
    offsets = np.arange(-span, span + 1e-9, FRAME)
    scores = np.array([float(np.mean(mean(s + o, s + o + 1.5) - 0.5 * mean(s + o - 0.6, s + o))) for o in offsets])
    i = int(np.argmax(scores))
    zero = scores[len(offsets) // 2]
    off = float(offsets[i]) if scores[i] - zero > 0.03 else 0.0  # без явного виграшу не зсуваємо
    return round(off, 2), round(float(max(0.0, scores[i if off else len(offsets) // 2])), 3)


def _line_end(start: float, nxt: float, act: np.ndarray) -> float:
    """Кінець рядка: де після початку замовкає голос (але не далі за наступний рядок)."""
    if not len(act):
        return min(nxt, start + 5.0)
    i, last = int(start / FRAME), int(min(nxt, start + 12.0) / FRAME)
    end = i
    silent = 0
    for j in range(i, min(last, len(act))):
        if act[j] > 0:
            end, silent = j, 0
        else:
            silent += 1
            if silent * FRAME > 0.9 and (end - i) * FRAME > 0.8:
                break
    return max(start + 1.0, min(nxt, (end + 1) * FRAME))


def _place(text: str, t0: float, t1: float, chord_list: list[list], carry: str | None) -> list[dict]:
    """Акорди над словами рядка: позиція — початок слова, що звучить у момент зміни акорду."""
    words = [(m.start(), m.group()) for m in re.finditer(r"\S+", text)] or [(0, "")]
    total = max(1, len(text))
    marks: list[dict] = []
    for a, _, name in chord_list:
        if t0 - 0.25 <= a < t1 - 0.2:
            frac = max(0.0, (a - t0) / max(0.3, t1 - t0))
            pos = int(frac * total)
            wpos = max((w for w, _ in words if w <= pos), default=0)
            if marks and marks[-1]["pos"] >= wpos:
                wpos = marks[-1]["pos"] + len(marks[-1]["c"]) + 1
                if wpos > total:
                    continue
            marks.append({"pos": wpos, "c": name, "t": round(a, 2)})
    if carry and (not marks or marks[0]["pos"] > 0):
        marks.insert(0, {"pos": 0, "c": carry, "t": round(t0, 2)})
    return marks


def chord_at(chord_list: list[list], t: float) -> str | None:
    for a, b, name in chord_list:
        if a <= t < b:
            return name
    return None


def build(lines: list[tuple[float, str]], chord_list: list[list], act: np.ndarray, beats: list[float],
          duration: float, offset: float) -> list[dict]:
    """Рядки листа: {"t", "e", "text", "chords": [{"pos","c","t"}]} + інструментальні рядки лише з акордами."""
    shifted = [(t + offset, txt) for t, txt in lines if 0 <= t + offset < duration]
    bar = (float(np.median(np.diff(beats))) * 4) if len(beats) > 8 else 2.0
    out: list[dict] = []

    def instrumental(a: float, b: float) -> None:
        names = [c for c in chord_list if c[1] > a + 0.1 and c[0] < b - 0.1]
        if not names or b - a < bar * 1.5:
            return
        seq, marks, pos = [], [], 0
        for c in names:
            if seq and seq[-1] == c[2]:
                continue
            seq.append(c[2])
            marks.append({"pos": pos, "c": c[2], "t": round(max(a, c[0]), 2)})
            pos += len(c[2]) + 3
        for k in range(0, len(marks), 8):  # довгі програші — по 8 акордів у рядку
            part = marks[k:k + 8]
            base = part[0]["pos"]
            out.append({"t": part[0]["t"], "e": round(min(b, (marks[k + 8]["t"] if k + 8 < len(marks) else b)), 2),
                        "text": "", "inst": True, "chords": [{**m, "pos": m["pos"] - base} for m in part]})

    prev_end = 0.0
    for i, (t, txt) in enumerate(shifted):
        nxt = shifted[i + 1][0] if i + 1 < len(shifted) else duration
        instrumental(prev_end, t)
        if not txt:  # порожній рядок у LRC — пауза між куплетами
            prev_end = t
            continue
        e = _line_end(t, nxt, act)
        out.append({"t": round(t, 2), "e": round(e, 2), "text": txt,
                    "chords": _place(txt, t, e, chord_list, chord_at(chord_list, t + 0.05))})
        prev_end = e
    instrumental(prev_end, duration)
    return out


def to_text(title: str, lines: list[dict], flats: bool = False) -> str:
    """Звичайний текстовий вигляд: рядок акордів над рядком слів."""
    out = [title, ""]
    for ln in lines:
        row = ""
        for m in ln["chords"]:
            if len(row) < m["pos"]:
                row += " " * (m["pos"] - len(row))
            elif row:
                row += " "
            row += chords.spell(m["c"], flats)
        out.append(row.rstrip())
        if ln["text"]:
            out.append(ln["text"])
        out.append("") if ln.get("inst") else None
    return "\n".join(out).rstrip() + "\n"


def run_sheet(job: dict) -> None:
    """job: {song_dir, lyrics?: {synced, plain, artist, track, album, duration, id}, chords_only?: bool}"""
    song_dir = Path(job["song_dir"])
    project = _project(song_dir)
    duration = float(project.get("duration") or 0)
    if job.get("recompute") or not project.get("chords"):
        emit("progress", stage="chords", pct=10)
        project["chords"] = compute_chords(song_dir, project)
        log(f"Акордів: {len(project['chords'])}")
    lyr = job.get("lyrics")
    if lyr and (lyr.get("synced") or lyr.get("plain")):
        emit("progress", stage="lyrics", pct=60)
        lines = parse_lrc(lyr.get("synced") or "")
        act = vocal_activity(song_dir, project)
        if lines:
            offset, quality = (float(job["offset"]), None) if job.get("offset") is not None else best_offset([t for t, x in lines if x], act)
        else:  # лише текст без часу — без акордів над словами
            offset, quality = 0.0, None
        sheet = {
            "source": {k: lyr.get(k) for k in ("id", "artist", "track", "album", "duration")},
            "offset": offset, "quality": quality, "synced": bool(lines),
            "lines": build(lines, project["chords"], act, project.get("beats") or [], duration, offset) if lines
            else [{"t": None, "e": None, "text": x, "chords": []} for x in (lyr.get("plain") or "").splitlines()],
        }
        (song_dir / "sheet.json").write_text(json.dumps(sheet, ensure_ascii=False, indent=1), encoding="utf-8")
        name = (project.get("title") or "song")
        (song_dir / "lyrics_chords.txt").write_text(to_text(name, sheet["lines"], chords.uses_flats(project.get("key"))), encoding="utf-8-sig")
        project["sheet"] = "sheet.json"
        project["artist"] = lyr.get("artist") or project.get("artist", "")
        project["track"] = lyr.get("track") or project.get("track", "")
        log(f"Текст: {len(sheet['lines'])} рядків, зсув {offset:+.2f} с")
    tmp = song_dir / "project.json.tmp"
    tmp.write_text(json.dumps(project, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(song_dir / "project.json")
    emit("done", chords=len(project["chords"]), sheet=project.get("sheet"))
