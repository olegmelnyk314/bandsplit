"""Доробити вже розібрану пісню: ноти (MIDI), таби, проєкт REAPER — без повторного поділу.

job: {"song_dir": "...", "what": ["drums_midi", "melody_midi", "tabs", "reaper"]}
Таби потребують нот бас/гітари: якщо їх ще немає, спершу пишемо ноти мелодій.
"""
from __future__ import annotations

import json
from pathlib import Path

from . import audio
from .notes import GM_PROGRAMS, Note, read_midi, write_midi
from .protocol import emit, log

ORDER = ("drums_midi", "melody_midi", "tabs", "reaper")


def run_extras(job: dict) -> None:
    from .analysis import bar_of
    from .pipeline import MELODIC, STEM_COLORS, _safe_name, _title
    from .sheet import _save_project, rebuild_tabs

    song_dir = Path(job["song_dir"])
    project = json.loads((song_dir / "project.json").read_text(encoding="utf-8"))
    what = [w for w in ORDER if w in set(job.get("what") or [])]
    stems = {s["id"]: s for s in project.get("stems", []) if s.get("present") is not False}
    if "tabs" in what:  # таби пишуться з нот: яких нот ще немає — спершу їх
        have = {m.get("stem") for m in project.get("midi", []) if (song_dir / m.get("file", "")).is_file()}
        if "melody_midi" not in what and not ({"bass", "guitar"} & have) and ({"bass", "guitar"} & set(stems)):
            what.insert(what.index("tabs"), "melody_midi")
        if "drums_midi" not in what and "drums" not in have and "drums" in stems:
            what.insert(0, "drums_midi")
    bpm = float(project.get("bpm") or 120.0)
    project.setdefault("midi", [])
    total = len(what)

    def step(i: int, pct: float, detail: str = "") -> None:
        emit("progress", stage=what[i], pct=round((i + pct / 100) / max(1, total) * 100, 1), detail=detail)

    def put_midi(stem: str, notes: list[Note], rel: str) -> None:
        project["midi"] = [m for m in project["midi"] if m.get("stem") != stem]
        project["midi"].append({"stem": stem, "file": rel, "notes": len(notes)})

    for i, kind in enumerate(what):
        step(i, 0)
        if kind == "drums_midi" and "drums" in stems:
            from . import drums

            data, sr = audio.read_wav(song_dir / stems["drums"]["file"])
            notes = drums.transcribe(data, sr)
            if notes:
                write_midi(song_dir / "midi/drums.mid", notes, bpm, "Drums", is_drum=True)
                put_midi("drums", notes, "midi/drums.mid")
                log(f"Ноти ударних: {len(notes)}")
        elif kind == "melody_midi":
            from . import melody

            targets = [s for s in MELODIC if s in stems]
            for k, name in enumerate(targets):
                step(i, k / max(1, len(targets)) * 100, _title(name))
                notes = melody.transcribe(name, song_dir / stems[name]["file"])
                if notes:
                    rel = f"midi/{name}.mid"
                    write_midi(song_dir / rel, notes, bpm, name.capitalize(), program=GM_PROGRAMS.get(name, 0))
                    put_midi(name, notes, rel)
        elif kind == "tabs":
            rebuild_tabs(song_dir, project)
        elif kind == "reaper":
            from . import reaper

            audio_tracks = [reaper.AudioTrack(_title(sid), s["file"].replace("/", "\\"),
                                              s.get("color") or STEM_COLORS.get(sid, "#cccccc"))
                            for sid, s in stems.items()]
            if project.get("click"):
                audio_tracks.append(reaper.AudioTrack(_title("click"), project["click"], STEM_COLORS["click"], muted=True))
            if project.get("original") and not any(s.get("file") == project["original"] for s in stems.values()):
                audio_tracks.append(reaper.AudioTrack(_title("original"), project["original"], STEM_COLORS["original"], muted=True))
            midi_tracks = []
            for m in project.get("midi", []):
                path = song_dir / m.get("file", "")
                if path.is_file():
                    stem = m.get("stem", "")
                    midi_tracks.append(reaper.MidiTrack(f"{_title(stem)} (MIDI)", read_midi(path),
                                                        STEM_COLORS.get(stem, "#cccccc"), is_drum=(stem == "drums")))
            rpp_name = _safe_name(project.get("title") or "BandSplit") + ".rpp"
            (song_dir / rpp_name).write_text(
                reaper.build_project(project.get("title") or "", project.get("bpm") or 0,
                                     float(project.get("duration") or 0), audio_tracks, midi_tracks,
                                     bar_of(project)[0]), encoding="utf-8")
            project["reaper"] = rpp_name
            log(f"Проєкт REAPER: {rpp_name}")
        step(i, 100)
    _save_project(song_dir, project)
    emit("done", song_dir=str(song_dir), made=what)
