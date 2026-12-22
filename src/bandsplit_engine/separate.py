"""Поділ на стеми моделями Demucs з реальним прогресом."""
from __future__ import annotations

import types
from typing import Callable

import numpy as np

from .i18n import tr

STEM_ORDER = ("vocals", "guitar", "bass", "piano", "drums", "other")

# Бас із «6 інструментів» помітно гірший (SDR 11.4), ніж у спеціалізованої моделі з набору
# htdemucs_ft (12.0): у ній менше бочки й гітари. Її окрема частина для баса — ≈ 80 МБ.
BASS_MODEL = "d12395a8"

MODELS = {
    "htdemucs_6s": "Усі інструменти: вокал, гітара, бас, клавішні, ударні, інше",
    "htdemucs_ft": "Вокал, бас, ударні, інше — найкраща якість (повільніше)",
    "htdemucs": "Вокал, бас, ударні, інше — швидко",
}


def light_plan(model_name: str, quality: str, device: str) -> dict:
    """Що запускати на процесорі. «Добра» якість на відеокарті — це 2–4 проходи моделі, на ноутбуці без
    відеокарти вони вдвічі-вчетверо довші, а різницю ледь чутно: тому один прохід із меншим перекриттям.
    «Максимальна» — свідомий вибір користувача, її не чіпаємо."""
    if device != "cpu" or quality == "max":
        return {"model_name": model_name, "overlap": 0.25}
    return {"model_name": "htdemucs" if model_name == "htdemucs_ft" else model_name, "overlap": 0.1, "refine_bass": False}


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
    refine_bass: bool = True,
    overlap: float = 0.25,
) -> tuple[dict[str, np.ndarray], str]:
    """audio: (2, n) float32 44.1 кГц. Повертає ({назва стему: (2, n)}, пристрій, на якому вийшло).

    cpu_fallback: якщо пам'яті відеокарти не вистачило (слабкі ноутбучні GPU на 2–4 ГБ),
    тихо доробити на процесорі замість помилки.
    """
    import torch
    from demucs import apply as demucs_apply
    from demucs.apply import BagOfModels, apply_model
    from demucs.pretrained import get_model

    if device == "cpu":
        torch.set_flush_denormal(True)  # майже тиша не сповільнює обчислення
    on_status(tr("Завантаження моделі…"))
    try:
        model = get_model(model_name)
    except Exception:  # швидку модель ще не завантажено, а інтернету немає — працюємо тією, що є
        if model_name != "htdemucs" or device != "cpu":
            raise
        model = get_model("htdemucs_ft")
    model.eval()
    bass_model = None
    if refine_bass and model_name == "htdemucs_6s":
        try:
            bass_model = get_model(BASS_MODEL)
            bass_model.eval()
        except Exception as exc:  # немає інтернету тощо — лишаємо бас з основної моделі
            on_status(tr("Покращений бас недоступний ({err}) — продовжую без нього", err=str(exc)[:120]))
    n_models = len(model.models) if isinstance(model, BagOfModels) else 1
    expected_passes = (n_models + (1 if bass_model is not None else 0)) * max(1, shifts)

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
        def run(dev: str, m=None):
            m = m or model
            if m is model:
                state["pass"] = 0
            with torch.inference_mode():
                return apply_model(
                    m, ((wav - mean) / std)[None], device=dev, shifts=shifts,
                    split=True, overlap=overlap, progress=True, num_workers=0,
                )[0]

        if device == "cpu" and wav.shape[1] > 44100 * 60:  # на коротких уривках замір не окупиться
            from .power import tune_threads

            piece = torch.randn(1, 2, 44100 * 3) * 0.1
            one = model.models[0] if isinstance(model, BagOfModels) else model

            def probe() -> None:
                with torch.inference_mode():
                    one(piece)

            tune_threads(probe)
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
        better_bass = None
        if bass_model is not None:
            on_status(tr("Уточнення баса…"))
            try:
                better_bass = run(device, bass_model)[bass_model.sources.index("bass")] * std + mean
            except (RuntimeError, MemoryError) as exc:
                if device == "cuda" and _is_oom(exc):
                    bass_model.cpu()
                    torch.cuda.empty_cache()
                    better_bass = run("cpu", bass_model)[bass_model.sources.index("bass")] * std + mean
                else:
                    raise
    finally:
        demucs_apply.tqdm = original_tqdm
        if device == "cuda":
            torch.cuda.empty_cache()

    stems = {name: out[i].cpu().numpy().astype(np.float32) for i, name in enumerate(model.sources)}
    if better_bass is not None and "bass" in stems:
        # різницю (просочування бочки й гітари, яке сиділо в басі) не переносимо в «Інше»:
        # інакше в пісні без «іншого» ця доріжка раптом стає чутною
        stems["bass"] = better_bass.cpu().numpy().astype(np.float32)
    # Спільне масштабування, щоб жоден стем не кліпував і баланс між ними зберігся.
    peak = max(float(np.abs(s).max()) for s in stems.values())
    if peak > 0.99:
        scale = 0.99 / peak
        stems = {k: v * scale for k, v in stems.items()}
    return dict(sorted(stems.items(), key=lambda kv: STEM_ORDER.index(kv[0]) if kv[0] in STEM_ORDER else 99)), device


def _is_oom(exc: BaseException) -> bool:
    text = str(exc).lower()
    return "out of memory" in text or "cublas_status_alloc_failed" in text or exc.__class__.__name__ == "OutOfMemoryError"
