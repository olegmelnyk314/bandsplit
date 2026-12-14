"""Генерує assets/stemdeck.ico (градієнтний квадрат зі «стемами») без сторонніх бібліотек."""
from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

C1, C2, C3 = (139, 108, 255), (194, 92, 255), (255, 92, 138)
BARS = [(3, 9, 6), (8, 5, 14), (13, 7, 10), (18, 10, 4)]  # x, y, h у сітці 24×24, ширина 3


def lerp(a, b, t):
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


def pixel(x: float, y: float, size: int) -> tuple[int, int, int, int]:
    u, v = x / size, y / size
    # закруглений квадрат
    r = 0.22
    dx = max(abs(u - 0.5) - (0.5 - r), 0)
    dy = max(abs(v - 0.5) - (0.5 - r), 0)
    dist = math.hypot(dx, dy) - r
    aa = 1.5 / size
    alpha = max(0.0, min(1.0, 0.5 - dist / aa))
    if alpha <= 0:
        return (0, 0, 0, 0)
    t = (u + v) / 2
    color = lerp(C1, C2, t * 2) if t < 0.5 else lerp(C2, C3, (t - 0.5) * 2)
    gx, gy = u * 24, v * 24
    for bx, by, bh in BARS:
        cx = bx + 1.5
        if bx <= gx <= bx + 3 and by <= gy <= by + bh:
            top, bottom = by + 1.5, by + bh - 1.5
            ny = min(max(gy, top), bottom)
            if math.hypot(gx - cx, gy - ny) <= 1.5:
                color = (255, 255, 255)
    return (*color, round(alpha * 255))


def png(size: int) -> bytes:
    rows = []
    ss = 3  # суперсемплінг
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            acc = [0, 0, 0, 0]
            for sy in range(ss):
                for sx in range(ss):
                    p = pixel(x + (sx + 0.5) / ss, y + (sy + 0.5) / ss, size)
                    for i in range(4):
                        acc[i] += p[i]
            row += bytes(v // (ss * ss) for v in acc)
        rows.append(bytes(row))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b""))


def main() -> None:
    sizes = [16, 24, 32, 48, 64, 128, 256]
    images = [png(s) for s in sizes]
    header = struct.pack("<HHH", 0, 1, len(sizes))
    offset = 6 + 16 * len(sizes)
    entries = b""
    for s, img in zip(sizes, images):
        entries += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(img), offset)
        offset += len(img)
    out = Path(__file__).resolve().parents[1] / "assets" / "stemdeck.ico"
    out.parent.mkdir(exist_ok=True)
    out.write_bytes(header + entries + b"".join(images))
    (out.parent / "stemdeck.png").write_bytes(images[-1])
    print(out)


if __name__ == "__main__":
    main()
