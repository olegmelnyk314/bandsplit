"""Мелодичні партії → ноти через Spotify basic-pitch (ONNX, працює на CPU)."""
from __future__ import annotations

from pathlib import Path

from .notes import Note, make_monophonic

# Діапазони частот і налаштування для кожного стему
PROFILES = {
    "bass": dict(minimum_frequency=35.0, maximum_frequency=420.0, onset_threshold=0.5, frame_threshold=0.3, mono=True),
    "vocals": dict(minimum_frequency=75.0, maximum_frequency=1100.0, onset_threshold=0.55, frame_threshold=0.35, mono=True),
    "guitar": dict(minimum_frequency=75.0, maximum_frequency=1400.0, onset_threshold=0.5, frame_threshold=0.3, mono=False),
    "piano": dict(minimum_frequency=27.0, maximum_frequency=4200.0, onset_threshold=0.5, frame_threshold=0.3, mono=False),
    "other": dict(minimum_frequency=60.0, maximum_frequency=2000.0, onset_threshold=0.55, frame_threshold=0.35, mono=False),
}

_model = None


def _get_model():
    global _model
    if _model is None:
        import logging

        # basic-pitch при імпорті попереджає про відсутні TensorFlow/CoreML/TFLite — нам вони не потрібні
        logging.disable(logging.WARNING)
        try:
            from basic_pitch import ICASSP_2022_MODEL_PATH
            from basic_pitch.inference import Model
        finally:
            logging.disable(logging.NOTSET)
        _model = Model(ICASSP_2022_MODEL_PATH)
    return _model


def transcribe(stem: str, wav_path: Path) -> list[Note]:
    model = _get_model()
    from basic_pitch.inference import predict

    prof = dict(PROFILES.get(stem, PROFILES["other"]))
    mono = prof.pop("mono")
    _, _, events = predict(
        str(wav_path),
        model,
        minimum_note_length=90.0,
        multiple_pitch_bends=False,
        melodia_trick=True,
        **prof,
    )
    notes = [
        Note(round(float(s), 4), round(float(e), 4), int(p), int(max(1, min(127, round(a * 127)))))
        for s, e, p, a, *_ in events
    ]
    notes.sort(key=lambda n: (n.start, n.pitch))
    return make_monophonic(notes) if mono else notes
