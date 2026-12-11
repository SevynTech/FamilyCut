"""Draw familycut.ico: a strip of film cut in two, on an orange tile (ProfMute's is blue, SubSync's teal). Only needed if you want to change the icon.

Usage (from the project folder):  uv run python launcher\\make_icon.py
"""
import struct
from pathlib import Path

import numpy as np

SIZES = (256, 128, 64, 48, 32, 24, 16)
ORANGE, WHITE, DARK = (234, 88, 12), (255, 255, 255), (124, 45, 18)


def draw(n):
    """The icon as an n x n RGBA array, drawn 4x too large and averaged down for smooth edges."""
    big = n * 4
    y, x = (np.mgrid[0:big, 0:big] + 0.5) / big
    r, inset = 0.2, 0.04                                           # rounded tile
    cx, cy = np.clip(x, inset + r, 1 - inset - r), np.clip(y, inset + r, 1 - inset - r)
    tile = np.hypot(x - cx, y - cy) <= r
    strip = (x >= 0.16) & (x <= 0.84) & (np.abs(y - 0.5) <= 0.22)  # the film strip
    holes = (np.abs(y - 0.5) >= 0.15) & (np.abs(y - 0.5) <= 0.19) & ((x * 10) % 1 < 0.45) & (x >= 0.2) & (x <= 0.8)
    gap = np.abs((x - 0.5) + (y - 0.5) * 0.45) <= 0.045            # the cut, slanted
    rgba = np.zeros((big, big, 4))
    rgba[tile] = (*ORANGE, 255)
    rgba[tile & strip & ~gap] = (*WHITE, 255)
    rgba[tile & strip & holes & ~gap] = (*DARK, 255)
    rgba[..., :3] *= rgba[..., 3:] / 255
    small = rgba.reshape(n, 4, n, 4, 4).mean(axis=(1, 3))
    alpha = small[..., 3:]
    small[..., :3] = np.divide(small[..., :3] * 255, alpha, out=np.zeros_like(small[..., :3]), where=alpha > 0)
    return np.clip(small.round(), 0, 255).astype(np.uint8)


def dib(rgba):
    """One icon image in the classic (uncompressed) format every Windows tool accepts."""
    n = rgba.shape[0]
    pixels = rgba[::-1, :, [2, 1, 0, 3]].tobytes()
    mask = bytes(((n + 31) // 32) * 4 * n)
    return struct.pack("<IiiHHIIiiII", 40, n, n * 2, 1, 32, 0, len(pixels) + len(mask), 0, 0, 0, 0) + pixels + mask


def main():
    images = [dib(draw(n)) for n in SIZES]
    out = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    for n, data in zip(SIZES, images):
        out += struct.pack("<BBBBHHII", n % 256, n % 256, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    path = Path(__file__).resolve().parent.parent / "familycut.ico"
    path.write_bytes(out + b"".join(images))
    print(path)


if __name__ == "__main__":
    main()
