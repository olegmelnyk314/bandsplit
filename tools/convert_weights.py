"""Перетворює оригінальні ваги Beat This! і BTC на компактні .npz (float16) для src/bandsplit_engine/weights.

python tools/convert_weights.py small0.ckpt btc_model_large_voca.pt
Файли: https://github.com/CPJKU/beat_this (small0) і https://github.com/jayg996/BTC-ISMIR19 (test/), обидва — MIT.
"""
import hashlib
import sys
from pathlib import Path

import numpy as np
import torch

SHA256 = {
    "beats": "6074be2c4d490c5f6101fcc374a1ec72ae93456e23bb6019783b849f5dc7d47b",
    "chords": "1673d23f8f9a55ae7f9e8b80a51da616debb22675b8d8b67ea6ce0ef37b0ab51",
}
OUT = Path(__file__).resolve().parent.parent / "src" / "bandsplit_engine" / "weights"


def f16(v) -> np.ndarray:
    a = np.asarray(v, dtype=np.float32)
    # статистику нормалізації лишаємо у float32: у float16 великі / дуже малі значення губляться
    return a if a.ndim < 2 else a.astype(np.float16)


def main(beats: str, chords: str) -> None:
    for name, path in (("beats", beats), ("chords", chords)):
        if hashlib.sha256(Path(path).read_bytes()).hexdigest() != SHA256[name]:
            raise SystemExit(f"{path}: інший файл, sha256 не збігається")
    OUT.mkdir(exist_ok=True)
    sd = torch.load(beats, map_location="cpu", weights_only=True)["state_dict"]
    keep = {k.removeprefix("model."): f16(v) for k, v in sd.items() if "rotary_embed" not in k and "num_batches" not in k}
    np.savez_compressed(OUT / "beats.npz", **keep)
    import numpy.core.multiarray as ma

    ok = [(ma.scalar, "numpy.core.multiarray.scalar"), np.dtype, type(np.dtype("f8")), type(np.dtype("f4"))]
    with torch.serialization.safe_globals(ok):  # weights_only: код із чужого файлу не виконується
        d = torch.load(chords, map_location="cpu", weights_only=True)
    # output_layer.lstm лишився в оригінальному файлі, але в обчисленні участі не бере
    keep = {k: f16(v) for k, v in d["model"].items() if ".lstm." not in k}
    np.savez_compressed(OUT / "chords.npz", _mean=np.float64(d["mean"]), _std=np.float64(d["std"]), **keep)


if __name__ == "__main__":
    main(*sys.argv[1:3])
