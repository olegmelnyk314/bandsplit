"""Дві маленькі нейромережі для аналізу пісні (ваги лежать поруч, у weights/, інтернет не потрібен).

* BeatNet — долі й перші долі такту: Beat This! (small0), Foscarin, Schlüter, Widmer, ISMIR 2024.
  https://github.com/CPJKU/beat_this, ліцензія MIT.
* ChordNet — акорди (170 класів, із септакордами): BTC, Park et al., ISMIR 2019.
  https://github.com/jayg996/BTC-ISMIR19, ліцензія MIT.

Тут лише пряме обчислення (без навчання) на чистому PyTorch: зайві пакети авторських репозиторіїв
(einops, rotary-embedding-torch, soxr) не потрібні. Імена шарів збігаються з оригінальними вагами.
Ваги перетворено на float16 (tools/convert_weights.py) — на результат це не впливає, а файли вдвічі менші.
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
from torch import nn

WEIGHTS = Path(__file__).with_name("weights")
SR = 22050


def _load(name: str) -> dict[str, np.ndarray]:
    with np.load(WEIGHTS / f"{name}.npz") as z:
        return {k: z[k] for k in z.files}


# ================================================================ долі (Beat This!) ---
BEAT_FPS = 50
_HOP, _CHUNK, _BORDER = 441, 1500, 6


class _RMSNorm(nn.Module):
    def __init__(self, size: int) -> None:
        super().__init__()
        self.scale = size ** 0.5
        self.gamma = nn.Parameter(torch.ones(size))

    def forward(self, x):
        return F.normalize(x, dim=-1) * self.scale * self.gamma


def _rotate(x: torch.Tensor, freqs: torch.Tensor) -> torch.Tensor:
    """Ротаційне позиційне кодування (RoPE) останньої осі; позиції — передостання вісь."""
    ang = torch.arange(x.shape[-2], device=x.device, dtype=torch.float32)[:, None] * freqs[None]
    ang = ang.repeat_interleave(2, dim=-1)
    a, b = x[..., ::2], x[..., 1::2]
    return x * ang.cos() + torch.stack((-b, a), dim=-1).flatten(-2) * ang.sin()


class _Attention(nn.Module):
    def __init__(self, dim: int, heads: int, dim_head: int) -> None:
        super().__init__()
        self.heads, inner = heads, heads * dim_head
        self.register_buffer("freqs", 1.0 / (10000 ** (torch.arange(0, dim_head, 2).float() / dim_head)), persistent=False)
        self.norm = _RMSNorm(dim)
        self.to_qkv = nn.Linear(dim, inner * 3, bias=False)
        self.to_gates = nn.Linear(dim, heads)
        self.to_out = nn.Sequential(nn.Linear(inner, dim, bias=False))

    def forward(self, x):
        x = self.norm(x)
        b, n, _ = x.shape
        q, k, v = self.to_qkv(x).view(b, n, 3, self.heads, -1).permute(2, 0, 3, 1, 4)
        out = F.scaled_dot_product_attention(_rotate(q, self.freqs), _rotate(k, self.freqs), v)
        out = out * self.to_gates(x).permute(0, 2, 1)[..., None].sigmoid()
        return self.to_out(out.transpose(1, 2).reshape(b, n, -1))


class _FeedForward(nn.Module):
    def __init__(self, dim: int) -> None:
        super().__init__()
        self.net = nn.Sequential(_RMSNorm(dim), nn.Linear(dim, dim * 4), nn.GELU(), nn.Identity(), nn.Linear(dim * 4, dim))

    def forward(self, x):
        return self.net(x)


class _Partial(nn.Module):
    """Увага спершу вздовж частот, потім уздовж часу."""

    def __init__(self, dim: int, dim_head: int) -> None:
        super().__init__()
        self.attnF, self.ffF = _Attention(dim, dim // dim_head, dim_head), _FeedForward(dim)
        self.attnT, self.ffT = _Attention(dim, dim // dim_head, dim_head), _FeedForward(dim)

    def forward(self, x):
        b, c, f, t = x.shape
        x = x.permute(0, 3, 2, 1).reshape(b * t, f, c)
        x = x + self.attnF(x)
        x = x + self.ffF(x)
        x = x.view(b, t, f, c).transpose(1, 2).reshape(b * f, t, c)
        x = x + self.attnT(x)
        x = x + self.ffT(x)
        return x.view(b, f, t, c).permute(0, 3, 1, 2)


class _Block(nn.Module):
    def __init__(self, dim: int, dim_head: int) -> None:
        super().__init__()
        self.partial = _Partial(dim, dim_head)
        self.conv2d = nn.Conv2d(dim, dim * 2, (2, 3), (2, 1), (0, 1), bias=False)
        self.norm = nn.BatchNorm2d(dim * 2)

    def forward(self, x):
        return F.gelu(self.norm(self.conv2d(self.partial(x))))


class BeatNet(nn.Module):
    def __init__(self, dim: int = 128, layers: int = 6, dim_head: int = 32) -> None:
        super().__init__()
        self.frontend = nn.ModuleDict({
            "stem": nn.ModuleDict({"bn1d": nn.BatchNorm1d(128), "conv2d": nn.Conv2d(1, 32, (4, 3), (4, 1), (0, 1), bias=False),
                                   "bn2d": nn.BatchNorm2d(32)}),
            "blocks": nn.ModuleList(_Block(32 * 2 ** i, dim_head) for i in range(3)),
            "linear": nn.Linear(256 * 4, dim),
        })
        self.transformer_blocks = nn.ModuleDict({
            "layers": nn.ModuleList(nn.ModuleList([_Attention(dim, dim // dim_head, dim_head), _FeedForward(dim)]) for _ in range(layers)),
            "norm": _RMSNorm(dim)})
        self.task_heads = nn.ModuleDict({"beat_downbeat_lin": nn.Linear(dim, 2)})

    def forward(self, spec):  # (b, час, 128) → (b, час), (b, час): логіти доль і перших доль
        stem = self.frontend["stem"]
        x = stem["bn1d"](spec.transpose(1, 2))[:, None]
        x = F.gelu(stem["bn2d"](stem["conv2d"](x)))
        for block in self.frontend["blocks"]:
            x = block(x)
        x = self.frontend["linear"](x.permute(0, 3, 1, 2).flatten(2))
        for attn, ff in self.transformer_blocks["layers"]:
            x = x + attn(x)
            x = x + ff(x)
        beat, down = self.task_heads["beat_downbeat_lin"](self.transformer_blocks["norm"](x)).unbind(-1)
        return beat + down, down


def beat_logits(mono: np.ndarray, sr: int = SR, device: str = "cpu") -> tuple[np.ndarray, np.ndarray]:
    """Логіти «тут доля» / «тут перша доля» з кроком 1/50 с. mono — весь мікс, 22050 Гц."""
    import torchaudio

    assert sr == SR
    net = BeatNet()
    net.load_state_dict({k: torch.from_numpy(v.astype(np.float32)) for k, v in _load("beats").items()}, strict=False)
    net.eval().to(device)
    mel = torchaudio.transforms.MelSpectrogram(sample_rate=SR, n_fft=1024, hop_length=_HOP, f_min=30, f_max=11000,
                                               n_mels=128, mel_scale="slaney", normalized="frame_length", power=1).to(device)
    with torch.inference_mode():
        spec = torch.log1p(1000 * mel(torch.from_numpy(np.ascontiguousarray(mono, dtype=np.float32)).to(device)).T)
        n = len(spec)
        beat, down = (torch.full((n,), -1000.0) for _ in range(2))
        starts = list(range(-_BORDER, n - _BORDER, _CHUNK - 2 * _BORDER))
        if n > _CHUNK - 2 * _BORDER:
            starts[-1] = n - (_CHUNK - _BORDER)
        for s in reversed(starts):  # спільні кадри лишаються за ранішим шматком
            part = spec[max(s, 0): min(s + _CHUNK, n)]
            part = F.pad(part, (0, 0, max(0, -s), max(0, min(_BORDER, s + _CHUNK - n))))
            b, d = net(part[None])
            b, d = b[0, _BORDER:-_BORDER].float().cpu(), d[0, _BORDER:-_BORDER].float().cpu()
            beat[s + _BORDER: s + _BORDER + len(b)] = b
            down[s + _BORDER: s + _BORDER + len(d)] = d
    return beat.numpy(), down.numpy()


# ================================================================ акорди (BTC) ---
CHORD_HOP = 2048
CHORD_FRAME = 10.0 / 108  # с: так модель нарізала 10-секундні шматки під час навчання
CHORD_STEPS = 108
QUALITIES = ("min", "maj", "dim", "aug", "min6", "maj6", "min7", "minmaj7", "maj7", "7", "dim7", "hdim7", "sus2", "sus4")


class _LayerNorm(nn.Module):
    def __init__(self, n: int) -> None:
        super().__init__()
        self.gamma, self.beta = nn.Parameter(torch.ones(n)), nn.Parameter(torch.zeros(n))

    def forward(self, x):
        return self.gamma * (x - x.mean(-1, keepdim=True)) / (x.std(-1, keepdim=True) + 1e-6) + self.beta


class _Conv(nn.Module):
    def __init__(self, a: int, b: int) -> None:
        super().__init__()
        self.conv = nn.Conv1d(a, b, 3, padding=1)

    def forward(self, x):
        return self.conv(x.transpose(1, 2)).transpose(1, 2)


class _ChordAttention(nn.Module):
    def __init__(self, dim: int, heads: int) -> None:
        super().__init__()
        self.heads = heads
        self.query_linear, self.key_linear, self.value_linear, self.output_linear = (nn.Linear(dim, dim, bias=False) for _ in range(4))

    def forward(self, x, mask):
        b, n, d = x.shape
        q, k, v = (lin(x).view(b, n, self.heads, d // self.heads).transpose(1, 2)
                   for lin in (self.query_linear, self.key_linear, self.value_linear))
        out = F.scaled_dot_product_attention(q, k, v, attn_mask=mask)
        return self.output_linear(out.transpose(1, 2).reshape(b, n, d))


class _ChordBlock(nn.Module):
    def __init__(self, dim: int, heads: int) -> None:
        super().__init__()
        self.multi_head_attention = _ChordAttention(dim, heads)
        self.positionwise_convolution = nn.ModuleDict({"layers": nn.ModuleList([_Conv(dim, dim), _Conv(dim, dim)])})
        self.layer_norm_mha, self.layer_norm_ffn = _LayerNorm(dim), _LayerNorm(dim)

    def forward(self, x, mask):
        x = x + self.multi_head_attention(self.layer_norm_mha(x), mask)
        y = self.layer_norm_ffn(x)
        for conv in self.positionwise_convolution["layers"]:
            y = F.relu(conv(y))  # ReLU і після останнього шару — так навчено оригінал
        return x + y


class _BiBlock(nn.Module):
    def __init__(self, dim: int, heads: int) -> None:
        super().__init__()
        self.attn_block, self.backward_attn_block = _ChordBlock(dim, heads), _ChordBlock(dim, heads)
        self.linear = nn.Linear(dim * 2, dim)

    def forward(self, x, past, future):
        return self.linear(torch.cat((self.attn_block(x, past), self.backward_attn_block(x, future)), dim=2))


class ChordNet(nn.Module):
    def __init__(self, dim: int = 128, heads: int = 4, layers: int = 8, classes: int = 170) -> None:
        super().__init__()
        self.self_attn_layers = nn.ModuleDict({
            "embedding_proj": nn.Linear(144, dim, bias=False),
            "self_attn_layers": nn.ModuleList(_BiBlock(dim, heads) for _ in range(layers)),
            "layer_norm": _LayerNorm(dim)})
        self.output_layer = nn.ModuleDict({"output_projection": nn.Linear(dim, classes)})
        half = dim // 2
        ang = torch.arange(CHORD_STEPS).float()[:, None] * torch.exp(-math.log(1e4) / (half - 1) * torch.arange(half).float())
        self.register_buffer("timing", torch.cat((ang.sin(), ang.cos()), dim=1), persistent=False)
        self.register_buffer("past", torch.ones(CHORD_STEPS, CHORD_STEPS, dtype=torch.bool).tril(), persistent=False)

    def forward(self, x):
        net = self.self_attn_layers
        x = net["embedding_proj"](x) + self.timing
        for block in net["self_attn_layers"]:
            x = block(x, self.past, self.past.T)
        return self.output_layer["output_projection"](net["layer_norm"](x))


def chord_log_probs(mono: np.ndarray, sr: int = SR, device: str = "cpu") -> tuple[np.ndarray, np.ndarray]:
    """(час кадрів, лог-імовірності [кадри × 170]); клас = корінь·14 + QUALITIES, 168 — «інше», 169 — без акорду."""
    import librosa

    assert sr == SR
    weights = _load("chords")
    mean, std = float(weights.pop("_mean")), float(weights.pop("_std"))
    net = ChordNet()
    net.load_state_dict({k: torch.from_numpy(v.astype(np.float32)) for k, v in weights.items()})
    net.eval().to(device)
    mono = np.asarray(mono, dtype=np.float32)
    mid = len(mono) // 2  # стрій визначаємо за хвилиною із середини: пісня могла бути записана не рівно на 440 Гц
    tuning = float(librosa.estimate_tuning(y=mono[max(0, mid - 30 * SR): mid + 30 * SR], sr=SR, bins_per_octave=12))
    spec = np.abs(librosa.cqt(mono, sr=SR, n_bins=144, bins_per_octave=24, hop_length=CHORD_HOP, tuning=tuning * 2))
    feat = ((np.log(spec + 1e-6) - mean) / std).T.astype(np.float32)
    n, step = len(feat), CHORD_STEPS // 2
    # вікна по 10 с з половинним перекриттям: на краях вікна модель бачить контекст лише з одного боку,
    # тому середину кожного вікна враховуємо сильніше
    starts = list(range(0, max(1, n - CHORD_STEPS + step), step))
    padded = np.pad(feat, ((0, max(0, starts[-1] + CHORD_STEPS - n)), (0, 0)), constant_values=(np.log(1e-6) - mean) / std)
    batch = torch.from_numpy(np.stack([padded[s:s + CHORD_STEPS] for s in starts]))
    window = np.hanning(CHORD_STEPS + 2)[1:-1] + 0.05
    total, weight = np.zeros((len(padded), 170)), np.zeros(len(padded))
    with torch.inference_mode():
        for i in range(0, len(starts), 16):
            out = net(batch[i:i + 16].to(device)).float().log_softmax(-1).cpu().numpy()
            for s, o in zip(starts[i:i + 16], out):
                total[s:s + CHORD_STEPS] += o * window[:, None]
                weight[s:s + CHORD_STEPS] += window
    return np.arange(n) * CHORD_HOP / SR, (total[:n] / weight[:n, None])
