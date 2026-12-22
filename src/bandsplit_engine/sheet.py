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
from .i18n import tr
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
    from . import analysis

    y = analysis.to_mono(harmonic, sr)
    parts = {s.get("id") for s in project.get("stems", [])}
    mix = None
    if parts != {"mix"} and (song_dir / project.get("original", "-")).is_file():  # мережі потрібен повний мікс
        mix = analysis.to_mono(audio.read_wav(song_dir / project["original"])[0], sr)
    return chords.detect(y, None if bass is None else analysis.to_mono(bass, sr), analysis.ANALYSIS_SR, project.get("beats") or [],
                         float(project.get("duration") or len(harmonic) / sr), project.get("key"), mix, analysis.bar_of(project))


def _write_click(song_dir: Path, project: dict, length: int, sr: int) -> None:
    from . import analysis

    if project.get("beats"):
        meter, first = analysis.bar_of(project)
        audio.write_wav(song_dir / "click.flac", analysis.click_track(project["beats"], length, sr, meter, first), sr)
        project["click"] = "click.flac"


def recompute_rhythm(song_dir: Path, project: dict) -> None:
    """Темп, долі, такт і тональність наново — для пісень, розібраних старішою версією."""
    from . import analysis

    data, sr = audio.read_wav(song_dir / project["original"])
    mix = analysis.to_mono(data, sr)
    drums = _stem(song_dir, project, "drums") if any(
        s.get("id") == "drums" and s.get("present") is not False for s in project.get("stems", [])) else None
    info = analysis.rhythm(mix, None if drums is None else analysis.to_mono(drums, sr))
    if not info["beats"]:
        return
    analysis.store_rhythm(project, info)
    _forget_bar(project)  # номер першої долі рахувався від старих долей
    tonal = [analysis.to_mono(x, sr) for x in (_stem(song_dir, project, s["id"]) for s in project.get("stems", [])
                                               if s.get("id") not in ("drums", "mix") and s.get("present") is not False) if x is not None]
    project["key"] = analysis.estimate_key(sum(t[: min(map(len, tonal))] for t in tonal) if tonal else mix)
    _write_click(song_dir, project, data.shape[1], sr)
    log(f"Темп ≈ {info['bpm']} BPM, {info['meter']}/4, тональність: {project['key'].get('key')}")


def scale_tempo(song_dir: Path, project: dict, factor: float) -> None:
    """×2 або ÷2: програма почула темп удвічі повільнішим чи швидшим, ніж рахує музикант."""
    from . import analysis

    beats = [float(b) for b in project.get("beats") or []]
    if len(beats) < 8:
        return
    meter, first = analysis.bar_of(project)
    if factor >= 1:
        mids = [(a + b) / 2 for a, b in zip(beats, beats[1:])]
        beats = [x for pair in zip(beats, mids) for x in pair] + beats[-1:]
        first = first * 2
    else:
        beats = beats[first % 2::2]
        first = first // 2
    project["beats"] = [round(b, 4) for b in beats]
    project["bpm"] = round(float(project.get("bpm") or 0) * (2 if factor >= 1 else 0.5), 2)
    project["meter"], project["downbeat"] = meter, first % meter
    _forget_bar(project)
    data, sr = audio.read_wav(song_dir / project["original"])
    _write_click(song_dir, project, data.shape[1], sr)


def _forget_bar(project: dict) -> None:
    prefs = project.get("prefs")
    if isinstance(prefs, dict):
        prefs["meter"] = prefs["downbeat"] = None
        prefs["bpm"] = 0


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


def _bar(beats: list[float]) -> float:
    return (float(np.median(np.diff(beats))) * 4) if len(beats) > 8 else 2.0


def _instrumental(out: list[dict], chord_list: list[list], a: float, b: float, bar: float) -> None:
    """Програш між рядками тексту — рядок лише з акордами (по 8 у рядку)."""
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
    for k in range(0, len(marks), 8):
        part = marks[k:k + 8]
        base = part[0]["pos"]
        out.append({"t": part[0]["t"], "e": round(min(b, (marks[k + 8]["t"] if k + 8 < len(marks) else b)), 2),
                    "text": "", "inst": True, "chords": [{**m, "pos": m["pos"] - base} for m in part]})


def _place_words(text: str, words: list[list], chord_list: list[list], carry: str | None) -> list[dict]:
    """Акорди над словами за точним часом кожного слова (з розпізнавання)."""
    t0, t1 = words[0][0], words[-1][1]
    marks: list[dict] = []
    for a, _, name in chord_list:
        if not (t0 - 0.25 <= a < t1 - 0.15):
            continue
        # слово, яке звучить (або щойно почалося) в момент зміни акорду
        idx = max((i for i, w in enumerate(words) if w[0] <= a + 0.15), default=0)
        wpos = words[idx][2]
        if marks and marks[-1]["pos"] >= wpos:
            wpos = marks[-1]["pos"] + len(marks[-1]["c"]) + 1
            if wpos > len(text):
                continue
        marks.append({"pos": wpos, "c": name, "t": round(a, 2)})
    if carry and (not marks or marks[0]["pos"] > 0):
        marks.insert(0, {"pos": 0, "c": carry, "t": round(t0, 2)})
    return marks


def build_words(lines: list[dict], chord_list: list[list], beats: list[float], duration: float) -> list[dict]:
    """Як build(), але для рядків із розпізнавання, де відомий час кожного слова."""
    bar = _bar(beats)
    out: list[dict] = []
    prev_end = 0.0
    for ln in lines:
        if not ln.get("words"):
            continue
        _instrumental(out, chord_list, prev_end, ln["t"], bar)
        out.append({"t": ln["t"], "e": ln["e"], "text": ln["text"],
                    "chords": _place_words(ln["text"], ln["words"], chord_list, chord_at(chord_list, ln["t"] + 0.05))})
        prev_end = ln["e"]
    _instrumental(out, chord_list, prev_end, duration, bar)
    return out


def build(lines: list[tuple[float, str]], chord_list: list[list], act: np.ndarray, beats: list[float],
          duration: float, offset: float) -> list[dict]:
    """Рядки листа: {"t", "e", "text", "chords": [{"pos","c","t"}]} + інструментальні рядки лише з акордами."""
    shifted = [(t + offset, txt) for t, txt in lines if 0 <= t + offset < duration]
    bar = _bar(beats)
    out: list[dict] = []

    def instrumental(a: float, b: float) -> None:
        _instrumental(out, chord_list, a, b, bar)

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
    if job.get("tempo_scale"):
        emit("progress", stage="analysis", pct=10)
        scale_tempo(song_dir, project, float(job["tempo_scale"]))
    elif job.get("rhythm"):
        emit("progress", stage="analysis", pct=5)
        recompute_rhythm(song_dir, project)
    fresh = job.get("recompute") or not project.get("chords")
    if fresh:
        emit("progress", stage="chords", pct=10)
        project["chords"] = compute_chords(song_dir, project)
        log(f"Акордів: {len(project['chords'])}")
    if fresh or job.get("tabs"):
        rebuild_tabs(song_dir, project)
    lyr = job.get("lyrics")
    if job.get("asr"):
        _sheet_from_asr(song_dir, project, job, duration)
    elif lyr and (lyr.get("synced") or lyr.get("plain")):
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
    _save_project(song_dir, project)
    emit("done", chords=len(project["chords"]), sheet=project.get("sheet"))


def rebuild_tabs(song_dir: Path, project: dict) -> None:
    """Перебудовує таби з уже готових MIDI (новий алгоритм, акорди зверху) — без повторного розбору."""
    from . import tabs
    from .analysis import bar_of
    from .notes import read_midi
    from .pipeline import _title

    beats = project.get("beats") or []
    bpm = float(project.get("bpm") or 120.0)
    made = []
    for name, tunings, mono in (("bass", tabs.BASS_TUNINGS, True), ("guitar", tabs.GUITAR_TUNINGS, False)):
        entry = next((m for m in project.get("midi", []) if m.get("stem") == name), None)
        if not entry or not (song_dir / entry["file"]).is_file():
            continue
        notes = read_midi(song_dir / entry["file"])
        text = tabs.render(notes, bpm, beats, tunings, f"{project.get('title', '')} — {_title(name)}", mono,
                           project.get("chords"), chords.uses_flats(project.get("key")), bar_of(project))
        rel = f"tabs/{name}.txt"
        (song_dir / "tabs").mkdir(exist_ok=True)
        (song_dir / rel).write_text(text, encoding="utf-8-sig")
        made.append({"stem": name, "file": rel})
    entry = next((m for m in project.get("midi", []) if m.get("stem") == "drums"), None)
    if entry and (song_dir / entry["file"]).is_file():
        (song_dir / "tabs").mkdir(exist_ok=True)
        (song_dir / "tabs/drums.txt").write_text(
            tabs.render_drums(read_midi(song_dir / entry["file"]), bpm, beats, f"{project.get('title', '')} — {_title('drums')}",
                              bar_of(project)),
            encoding="utf-8-sig")
        made.append({"stem": "drums", "file": "tabs/drums.txt"})
    if made:
        project["tabs"] = made
        project["tabs_version"] = tabs.VERSION
        log(f"Таби оновлено: {', '.join(m['stem'] for m in made)}")


def _save_project(song_dir: Path, project: dict) -> None:
    tmp = song_dir / "project.json.tmp"
    tmp.write_text(json.dumps(project, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(song_dir / "project.json")


def _isolate_vocals(song_dir: Path, project: dict) -> tuple[np.ndarray, int]:
    """Голос із повного треку (для пісень без поділу). Whisper на чистому вокалі помиляється
    набагато менше, ніж на міксі; якщо поділ не вдався — розпізнаємо прямо з міксу."""
    import time

    src = song_dir / project.get("original", "")
    if not src.is_file():
        raise RuntimeError(tr("У цій пісні немає доріжки вокалу — нема з чого розпізнавати слова."))
    data, sr = audio.read_wav(src)
    if data.shape[0] == 1:
        data = np.concatenate([data, data])
    last = [0.0]

    def progress(pct: float) -> None:
        now = time.monotonic()
        if now - last[0] >= 0.3:
            last[0] = now
            emit("progress", stage="asr_vocals", pct=round(pct, 1))

    try:
        from . import separate

        emit("progress", stage="asr_vocals", pct=0)
        stems, _ = separate.separate(
            np.ascontiguousarray(data[:2], dtype=np.float32), "htdemucs_6s", separate.pick_device("auto"),
            on_progress=progress, on_status=lambda s: None, cpu_fallback=True, refine_bass=False,
            overlap=0.1,  # для розпізнавання слів цього досить, а на процесорі помітно швидше
        )
        return _mono(stems["vocals"]), sr
    except Exception as exc:  # noqa: BLE001 — немає моделі / пам'яті: краще з міксу, ніж нічого
        log(f"Голос не виділено ({exc}) — розпізнаю з повного треку")
        return _mono(data), sr


def _sheet_from_asr(song_dir: Path, project: dict, job: dict, duration: float) -> None:
    """Слова розпізнаються з доріжки вокалу (Whisper); результат кешується в words.json."""
    from . import asr

    lang = "en" if job["asr"] == "en" else "multi"
    cache = song_dir / "words.json"
    words = None
    if cache.is_file() and not job.get("reasr"):
        try:
            data = json.loads(cache.read_text(encoding="utf-8"))
            words = data["words"] if data.get("lang") == lang else None
        except (OSError, ValueError, KeyError):
            words = None
    if words is None:
        st = next((s for s in project.get("stems", []) if s.get("id") == "vocals"), None)
        if st and (song_dir / st["file"]).is_file():
            data, sr = audio.read_wav(song_dir / st["file"])
            vocals = _mono(data)
            act = vocal_activity(song_dir, project)
        else:  # пісню відкрито «без поділу» — голос виділяємо зараз, лише для розпізнавання
            vocals, sr = _isolate_vocals(song_dir, project)
            act = np.zeros(0)

        def progress(stage: str, pct: float) -> None:
            if stage == "download":
                emit("progress", stage="asr_model", pct=round(pct, 1))
            else:
                emit("progress", stage="asr", pct=round(pct, 1))

        words = asr.transcribe(vocals, sr, act, FRAME, lang, progress)
        cache.write_text(json.dumps({"lang": lang, "words": words}, ensure_ascii=False), encoding="utf-8")
    lines = asr.to_lines(words)
    if not lines:
        raise RuntimeError(tr("Слів не розпізнано — схоже, у пісні немає співу або він дуже тихий."))
    sheet = {"source": {"asr": lang}, "offset": 0.0, "quality": None, "synced": True,
             "lines": build_words(lines, project["chords"], project.get("beats") or [], duration)}
    (song_dir / "sheet.json").write_text(json.dumps(sheet, ensure_ascii=False, indent=1), encoding="utf-8")
    (song_dir / "lyrics_chords.txt").write_text(
        to_text(project.get("title") or "song", sheet["lines"], chords.uses_flats(project.get("key"))), encoding="utf-8-sig")
    project["sheet"] = "sheet.json"
    log(f"Розпізнано рядків: {len(lines)}")
