"""Поділ на стеми моделями Demucs з реальним прогресом."""
from __future__ import annotations

import types
from typing import Callable

import numpy as np

from .i18n import tr

STEM_ORDER = ("vocals", "guitar", "bass", "piano", "drums", "other")

MODELS = {
    "htdemucs_6s": "6 інструментів: вокал, гітара, бас, клавішні, ударні, інше",
    "htdemucs_ft": "4 стеми, найкраща якість (повільніше)",
    "htdemucs": "4 стеми, швидко",
}


def pick_device(requested: str) -> str:
    import torch

    if requested == "cpu":
        return "cpu"
    if torch.cuda.is_available():
        return "cuda"
    if requested == "cuda":
        raise RuntimeError(tr("Відеокарта NVIDIA (CUDA) недоступна — оберіть «Процесор» у налаштуваннях."))
    return "cpu"


def separate(
    audio: np.ndarray,
    model_name: str,
    device: str,
    on_progress: Callable[[float], None],
    on_status: Callable[[str], None],
    shifts: int = 1,
    cpu_fallback: bool = False,
) -> tuple[dict[str, np.ndarray], str]:
    """audio: (2, n) float32 44.1 кГц. Повертає ({назва стему: (2, n)}, пристрій, на якому вийшло).

    cpu_fallback: якщо пам'яті відеокарти не вистачило (слабкі ноутбучні GPU на 2–4 ГБ),
    тихо доробити на процесорі замість помилки.
    """
    import torch
    from demucs import apply as demucs_apply
    from demucs.apply import BagOfModels, apply_model
    from demucs.pretrained import get_model

    on_status(tr("Завантаження моделі…"))
    model = get_model(model_name)
    model.eval()
    n_models = len(model.models) if isinstance(model, BagOfModels) else 1
    expected_passes = n_models * max(1, shifts)

    # Demucs звітує прогрес через tqdm — підміняємо його своєю обгорткою.
    state = {"pass": 0}

    def fake_tqdm(iterable, **kwargs):
        items = list(iterable)
        total = len(items) or 1
        current = state["pass"]
        state["pass"] += 1
        for i, item in enumerate(items):
            yield item
            frac = (current + (i + 1) / total) / expected_passes
            on_progress(min(100.0, frac * 100))

    original_tqdm = demucs_apply.tqdm
    demucs_apply.tqdm = types.SimpleNamespace(tqdm=fake_tqdm)
    try:
        on_status(tr("Поділ на відеокарті…") if device == "cuda" else tr("Поділ на процесорі…"))
        wav = torch.from_numpy(audio)
        ref = wav.mean(0)
        mean, std = ref.mean(), ref.std() + 1e-8
        def run(dev: str):
            state["pass"] = 0
            with torch.no_grad():
                return apply_model(
                    model, ((wav - mean) / std)[None], device=dev, shifts=shifts,
                    split=True, overlap=0.25, progress=True, num_workers=0,
                )[0]

        try:
            out = run(device)
        except (RuntimeError, MemoryError) as exc:
            if not (device == "cuda" and cpu_fallback and _is_oom(exc)):
                raise
            model.cpu()
            torch.cuda.empty_cache()
            device = "cpu"
            on_status(tr("Пам'яті відеокарти замало — продовжую на процесорі (повільніше)…"))
            out = run("cpu")
        out = out * std + mean
    finally:
        demucs_apply.tqdm = original_tqdm
        if device == "cuda":
            torch.cuda.empty_cache()

    stems = {name: out[i].cpu().numpy().astype(np.float32) for i, name in enumerate(model.sources)}
    # Спільне масштабування, щоб жоден стем не кліпував і баланс між ними зберігся.
    peak = max(float(np.abs(s).max()) for s in stems.values())
    if peak > 0.99:
        scale = 0.99 / peak
        stems = {k: v * scale for k, v in stems.items()}
    return dict(sorted(stems.items(), key=lambda kv: STEM_ORDER.index(kv[0]) if kv[0] in STEM_ORDER else 99)), device


def _is_oom(exc: BaseException) -> bool:
    text = str(exc).lower()
    return "out of memory" in text or "cublas_status_alloc_failed" in text or exc.__class__.__name__ == "OutOfMemoryError"
