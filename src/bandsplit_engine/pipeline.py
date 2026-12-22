"""Повна обробка пісні: декодування → поділ → аналіз → ноти → таби → REAPER → project.json."""
from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np

from . import analysis, audio, separate
from .notes import GM_PROGRAMS, Note, write_midi
from .i18n import N_, tr
from .protocol import emit, log

SCHEMA = 1

STEM_TITLES = {
    "vocals": N_("Вокал"), "guitar": N_("Гітара"), "bass": N_("Бас"), "piano": N_("Клавішні"),
    "drums": N_("Ударні"), "other": N_("Інше"), "music": N_("Музика (мінус)"), "mix": N_("Трек"),
    "click": N_("Метроном"), "original": N_("Оригінал"),
}
STEM_COLORS = {
    "vocals": "#ff5c8a", "guitar": "#ff8a3d", "bass": "#3dd6a3", "piano": "#b48cff",
    "drums": "#ffc531", "other": "#5aa9ff", "music": "#4fc3d9", "mix": "#8fb3ff", "click": "#9aa3b5", "original": "#e6e8ef",
}
MELODIC = ("bass", "guitar", "piano", "vocals")

# Вага кожного етапу в загальному прогресі (приблизно пропорційно часу на GPU)
WEIGHTS = {
    "decode": 3, "separate": 55, "save": 6, "analysis": 8,
    "chords": 3, "drums_midi": 4, "melody_midi": 18, "tabs": 1, "reaper": 1, "finish": 1,
}
TITLES = {
    "decode": N_("Читання файлу"), "separate": N_("Поділ на інструменти"), "save": N_("Збереження доріжок"),
    "analysis": N_("Темп і тональність"), "chords": N_("Акорди"), "drums_midi": N_("Ноти ударних"), "melody_midi": N_("Ноти мелодій"),
    "tabs": N_("Таби"), "reaper": N_("Проєкт REAPER"), "finish": N_("Завершення"),
}


class Progress:
    def __init__(self, stages: list[str]) -> None:
        self.stages = stages
        total = sum(WEIGHTS[s] for s in stages)
        self.offsets, acc = {}, 0.0
        for s in stages:
            self.offsets[s] = acc / total * 100
            acc += WEIGHTS[s]
        self.total = total
        self.current: str | None = None
        self.started: dict[str, float] = {}
        self.timings: dict[str, float] = {}
        self._last_emit = 0.0

    def start(self, stage: str, detail: str = "") -> None:
        if self.current:
            self.timings[self.current] = round(time.monotonic() - self.started[self.current], 2)
        self.current = stage
        self.started[stage] = time.monotonic()
        emit("stage", stage=stage, title=tr(TITLES[stage]), index=self.stages.index(stage), stages=self.stages,
             detail=detail, overall=round(self.offsets[stage], 2))

    def update(self, pct: float, detail: str | None = None, force: bool = False) -> None:
        now = time.monotonic()
        if not force and now - self._last_emit < 0.2:
            return
        self._last_emit = now
        stage = self.current
        overall = self.offsets[stage] + WEIGHTS[stage] / self.total * 100 * pct / 100
        elapsed = now - self.started[stage]
        eta = elapsed / pct * (100 - pct) if pct > 3 else None
        emit("progress", stage=stage, pct=round(pct, 1), overall=round(overall, 2),
             eta=None if eta is None else round(eta), detail=detail)

    def finish(self) -> None:
        if self.current:
            self.timings[self.current] = round(time.monotonic() - self.started[self.current], 2)


def _title(stem: str) -> str:
    return tr(STEM_TITLES.get(stem, stem))


def run_job(job: dict) -> None:
    src = Path(job["input"])
    song_dir = Path(job["song_dir"])
    feats = job.get("features", {})
    model_name = job.get("model", "htdemucs_6s")
    single = job.get("split") == "1"  # без поділу: лише аналіз, файл — сам оригінал
    if single:
        feats = {**feats, "drums_midi": False, "melody_midi": False, "tabs": False}

    stages = ["decode", "save"] if single else ["decode", "separate", "save"]
    if feats.get("analysis", True):
        stages.append("analysis")
        if feats.get("chords", True):
            stages.append("chords")
    if feats.get("drums_midi", True):
        stages.append("drums_midi")
    if feats.get("melody_midi", True):
        stages.append("melody_midi")
    if feats.get("tabs", True) and (feats.get("melody_midi", True) or feats.get("drums_midi", True)):
        stages.append("tabs")
    if feats.get("reaper", True):
        stages.append("reaper")
    stages.append("finish")
    device = "cpu" if single else separate.pick_device(job.get("device", "auto"))
    plan = separate.light_plan(model_name, job.get("quality", "good"), device)
    plan.setdefault("refine_bass", bool(job.get("refine_bass", True)))
    model_name = plan.pop("model_name")
    if device == "cuda":
        WEIGHTS.update(separate=25, save=7, analysis=15, melody_midi=35)
    prog = Progress(stages)

    # 1. Декодування
    prog.start("decode", src.name)
    mix = audio.decode(src)
    sr = audio.SAMPLE_RATE
    duration = mix.shape[1] / sr
    song_dir.mkdir(parents=True, exist_ok=True)
    log(f"Тривалість: {duration:.1f} с")

    # 2. Поділ
    if single:
        stems = {"mix": mix}
    else:
        prog.start("separate", tr("Поділ на відеокарті…") if device == "cuda" else tr("Поділ на процесорі…"))
        stems, device = separate.separate(
            mix, model_name, device,
            on_progress=lambda p: prog.update(p),
            on_status=lambda s: emit("progress", stage="separate", pct=0, overall=prog.offsets["separate"], detail=s),
            shifts=int(job.get("shifts", 1)),
            cpu_fallback=job.get("device", "auto") == "auto",
            **plan,
        )
    if job.get("two_stems"):  # «Голос і музика»: усе, крім вокалу, — одна доріжка-мінусовка
        music = sum(v for k, v in stems.items() if k != "vocals")
        stems = {"vocals": stems["vocals"], "music": music.astype(np.float32)}

    # 3. Збереження (+ які інструменти справді звучать у пісні)
    prog.start("save")
    present = analysis.presence(stems, mix, sr)
    absent = [_title(n) for n, v in present.items() if not v["present"]]
    if absent:
        log("Інструментів, схоже, немає в треку (сховано): " + ", ".join(absent))
    peaks: dict[str, list[float]] = {}
    stem_entries = []
    for i, (name, data) in enumerate(stems.items()):
        rel = "original.flac" if single else f"stems/{name}.wav"  # без поділу доріжка — сам оригінал
        if not single:
            audio.write_wav(song_dir / rel, data, sr)
        peaks[name] = audio.peaks(data)
        stem_entries.append({
            "id": name, "title": _title(name), "color": STEM_COLORS.get(name, "#cccccc"),
            "file": rel, "level": round(_rms(data), 5), **present[name],
        })
        prog.update((i + 1) / (len(stems) + 1) * 100)
    audio.write_wav(song_dir / "original.flac", mix, sr)  # для порівняння «оригінал / розбір»
    peaks["original"] = audio.peaks(mix)

    project: dict = {
        "app": "bandsplit", "schema": SCHEMA, "title": job.get("title") or src.stem,
        "source_name": src.name, "created": time.strftime("%Y-%m-%d %H:%M"),
        "model": model_name, "device": device,
        "split": {"stems": job.get("split") or ("6" if model_name == "htdemucs_6s" else "4"),
                  "quality": job.get("quality") or ("fast" if model_name == "htdemucs" else "good"),
                  "shifts": int(job.get("shifts", 1))}, "duration": round(duration, 3), "sample_rate": sr,
        "original": "original.flac", "stems": stem_entries, "click": None,
        "bpm": None, "beats": [], "key": None, "midi": [], "tabs": [], "reaper": None, "chords": [],
        "artist": job.get("artist") or "", "track": job.get("track") or "",
    }

    # 4. Аналіз
    bpm, beats = 0.0, []
    mix22, low = None, {}  # моно 22 кГц: потрібне і для темпу, і для тональності, і для акордів — рахуємо раз
    if "analysis" in stages:
        prog.start("analysis")
        mix22 = analysis.to_mono(mix, sr)
        low = {k: analysis.to_mono(v, sr) for k, v in stems.items() if present[k]["present"] and not single}
        prog.update(30, force=True)
        info = analysis.rhythm(mix22, low.get("drums"), device)
        bpm, beats = info["bpm"], info["beats"]
        prog.update(60, force=True)
        tonal = [v for k, v in low.items() if k != "drums"]
        project["key"] = analysis.estimate_key(sum(tonal) if tonal else mix22)
        analysis.store_rhythm(project, info)
        if beats:
            click = analysis.click_track(beats, mix.shape[1], sr, info["meter"], info["downbeat"])
            audio.write_wav(song_dir / "click.flac", click, sr)  # FLAC: тиша стискається майже в нуль
            peaks["click"] = audio.peaks(click)
            project["click"] = "click.flac"
        log(f"Темп ≈ {bpm} BPM, тональність: {(project['key'] or {}).get('key_name')}")

    # 4б. Акорди (з гармонічних доріжок, що звучать)
    if "chords" in stages:
        prog.start("chords")
        from . import chords

        harm = [v for k, v in low.items() if k not in ("vocals", "drums")]
        if harm or single:
            project["chords"] = chords.detect(sum(harm) if harm else mix22, low.get("bass"), analysis.ANALYSIS_SR, beats, duration,
                                              project["key"], mix22 if harm else None, analysis.bar_of(project))
            log(f"Акордів: {len(project['chords'])}")

    midi_notes: dict[str, list[Note]] = {}

    # 5. Ноти ударних
    if "drums_midi" in stages and "drums" in stems and present["drums"]["present"]:
        prog.start("drums_midi")
        from . import drums

        notes = drums.transcribe(stems["drums"], sr)
        if notes:
            midi_notes["drums"] = notes
            write_midi(song_dir / "midi/drums.mid", notes, bpm, "Drums", is_drum=True)
            project["midi"].append({"stem": "drums", "file": "midi/drums.mid", "notes": len(notes)})

    # 6. Ноти мелодійних партій
    if "melody_midi" in stages:
        prog.start("melody_midi")
        from . import melody

        # Доріжки інструментів, яких у пісні немає, дають лише «ноти» з просочування — пропускаємо
        targets = [s for s in MELODIC if s in stems and present[s]["present"]]
        for i, name in enumerate(targets):
            prog.update(i / max(1, len(targets)) * 100, detail=_title(name), force=True)
            notes = melody.transcribe(name, song_dir / f"stems/{name}.wav")
            if not notes:
                continue
            midi_notes[name] = notes
            rel = f"midi/{name}.mid"
            write_midi(song_dir / rel, notes, bpm, name.capitalize(), program=GM_PROGRAMS.get(name, 0))
            project["midi"].append({"stem": name, "file": rel, "notes": len(notes)})
        prog.update(100, force=True)

    # 7. Таби
    if "tabs" in stages:
        prog.start("tabs")
        from . import chords, tabs

        tab_bpm = bpm or 120.0
        for name, tunings, mono in (("bass", tabs.BASS_TUNINGS, True), ("guitar", tabs.GUITAR_TUNINGS, False)):
            if name not in midi_notes:
                continue
            text = tabs.render(midi_notes[name], tab_bpm, beats, tunings, f"{project['title']} — {_title(name)}", mono,
                               project.get("chords"), chords.uses_flats(project.get("key")), analysis.bar_of(project))
            rel = f"tabs/{name}.txt"
            (song_dir / "tabs").mkdir(exist_ok=True)
            (song_dir / rel).write_text(text, encoding="utf-8-sig")
            project["tabs"].append({"stem": name, "file": rel})
            project["tabs_version"] = tabs.VERSION
        if "drums" in midi_notes:
            (song_dir / "tabs").mkdir(exist_ok=True)
            (song_dir / "tabs/drums.txt").write_text(
                tabs.render_drums(midi_notes["drums"], tab_bpm, beats, f"{project['title']} — {_title('drums')}",
                                  analysis.bar_of(project)),
                encoding="utf-8-sig")
            project["tabs"].append({"stem": "drums", "file": "tabs/drums.txt"})

    # 8. REAPER
    if "reaper" in stages:
        prog.start("reaper")
        from . import reaper

        audio_tracks = [reaper.AudioTrack(e["title"], e["file"].replace("/", "\\"), e["color"])
                        for e in stem_entries if e["present"]]
        if project["click"]:
            audio_tracks.append(reaper.AudioTrack(_title("click"), "click.flac", STEM_COLORS["click"], muted=True))
        if not single:
            audio_tracks.append(reaper.AudioTrack(_title("original"), "original.flac", STEM_COLORS["original"], muted=True))
        midi_tracks = [
            reaper.MidiTrack(f"{_title(k)} (MIDI)", v, STEM_COLORS[k], is_drum=(k == "drums"))
            for k, v in midi_notes.items()
        ]
        rpp_name = _safe_name(project["title"]) + ".rpp"
        (song_dir / rpp_name).write_text(
            reaper.build_project(project["title"], bpm, duration, audio_tracks, midi_tracks,
                                 analysis.bar_of(project)[0]), encoding="utf-8"
        )
        project["reaper"] = rpp_name

    # 9. Завершення
    prog.start("finish")
    prog.finish()
    project["timings"] = prog.timings
    (song_dir / "peaks.json").write_text(json.dumps(peaks), encoding="utf-8")
    (song_dir / "project.json").write_text(json.dumps(project, ensure_ascii=False, indent=1), encoding="utf-8")
    emit("done", song_dir=str(song_dir), timings=prog.timings)


def _rms(data: np.ndarray) -> float:
    return float(np.sqrt(np.mean(data ** 2)))


def _safe_name(name: str) -> str:
    bad = '<>:"/\\|?*'
    cleaned = "".join("_" if c in bad or ord(c) < 32 else c for c in name).strip(" .")
    return cleaned[:80] or "project"
