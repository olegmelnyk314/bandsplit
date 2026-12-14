"""Генерує assets/bandsplit.ico і bandsplit.png без сторонніх бібліотек.

Дизайн: темна плитка з тонкою градієнтною рамкою, усередині — «еквалайзер» із капсул
у кольорах доріжок програми (вокал, гітара, бас, клавішні, ударні). Для дрібних розмірів
(≤ 24 px) — спрощений варіант із трьома товстішими смугами без рамки.
"""
from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

VIOLET, PINK = (139, 108, 255), (255, 92, 138)
BG_TOP, BG_BOTTOM = (38, 41, 62), (14, 16, 24)
STEMS = [(255, 92, 138), (255, 138, 61), (61, 214, 163), (180, 140, 255), (255, 197, 49)]

FULL = [  # (центр x, висота, колір) у частках розміру
    (0.255, 0.30, STEMS[0]), (0.3775, 0.52, STEMS[1]), (0.50, 0.40, STEMS[2]),
    (0.6225, 0.60, STEMS[3]), (0.745, 0.44, STEMS[4]),
]
FULL_W = 0.088
SMALL = [(0.29, 0.42, STEMS[0]), (0.50, 0.66, STEMS[2]), (0.71, 0.50, STEMS[4])]
SMALL_W = 0.16


def mix(a, b, t):
    t = max(0.0, min(1.0, t))
    return tuple(a[i] + (b[i] - a[i]) * t for i in range(3))


def over(dst, src, alpha):
    return tuple(dst[i] * (1 - alpha) + src[i] * alpha for i in range(3))


def coverage(sdf: float, px: float) -> float:
    """sdf < 0 — усередині; м'який край шириною в один піксель."""
    return max(0.0, min(1.0, 0.5 - sdf / px))


def rounded_box_sdf(u, v, half, r):
    dx = abs(u - 0.5) - (half - r)
    dy = abs(v - 0.5) - (half - r)
    outside = math.hypot(max(dx, 0), max(dy, 0))
    return outside + min(max(dx, dy), 0) - r


def capsule_sdf(u, v, cx, h, w):
    y1, y2 = 0.5 - h / 2 + w / 2, 0.5 + h / 2 - w / 2
    ny = min(max(v, y1), y2)
    return math.hypot(u - cx, v - ny) - w / 2


def shade(u: float, v: float, size: int) -> tuple[float, float, float, float]:
    px = 1.0 / size
    small = size <= 24
    tile = rounded_box_sdf(u, v, 0.5 - px * 0.5, 0.225)
    a = coverage(tile, px)
    if a <= 0:
        return (0, 0, 0, 0)
    color = mix(BG_TOP, BG_BOTTOM, v)
    # м'яке світіння за смугами
    glow = math.exp(-((u - 0.5) ** 2 + (v - 0.55) ** 2) / 0.08)
    color = over(color, mix(VIOLET, PINK, u), 0.16 * glow)
    if not small:
        ring_w = max(0.03, 1.6 * px)
        ring = abs(tile + ring_w / 2) - ring_w / 2
        color = over(color, mix(VIOLET, PINK, (u + v) / 2), coverage(ring, px) * 0.95)
    bars, w = (SMALL, SMALL_W) if small else (FULL, FULL_W)
    for cx, h, c in bars:
        cov = coverage(capsule_sdf(u, v, cx, h, w), px)
        if cov > 0:
            # легкий вертикальний градієнт на смузі
            top = mix(c, (255, 255, 255), 0.25)
            color = over(color, mix(top, c, (v - 0.25) * 1.6), cov)
    return (*color, a)


def png(size: int) -> bytes:
    ss = 4
    rows = []
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            acc = [0.0, 0.0, 0.0, 0.0]
            for sy in range(ss):
                for sx in range(ss):
                    r, g, b, a = shade((x + (sx + 0.5) / ss) / size, (y + (sy + 0.5) / ss) / size, size)
                    acc[0] += r * a
                    acc[1] += g * a
                    acc[2] += b * a
                    acc[3] += a
            alpha = acc[3] / (ss * ss)
            rgb = [min(255, round(acc[i] / acc[3])) for i in range(3)] if acc[3] > 0 else [0, 0, 0]
            row += bytes((*rgb, round(alpha * 255)))
        rows.append(bytes(row))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b""))


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
    images = {s: png(s) for s in sizes}
    header = struct.pack("<HHH", 0, 1, len(sizes))
    offset = 6 + 16 * len(sizes)
    entries = b""
    for s in sizes:
        img = images[s]
        entries += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(img), offset)
        offset += len(img)
    blob = header + entries + b"".join(images[s] for s in sizes)
    for out in (root / "assets" / "bandsplit.ico", root / "src" / "bandsplit" / "ui" / "favicon.ico"):
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(blob)
    (root / "assets" / "bandsplit.png").write_bytes(png(512))
    (root / "src" / "bandsplit" / "ui" / "logo.png").write_bytes(images[128])
    print("ok")


if __name__ == "__main__":
    main()
