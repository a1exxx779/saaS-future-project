#!/usr/bin/env python3
"""Draws the steam of the sign-in screen: src/assets/entrance/cloud-a.webp, cloud-b.webp and mist.webp.

Layers of smooth noise, bent by more noise, give how thick the steam is at every point; the light comes from above, so
it is darker underneath. The strip of mist repeats sideways without a seam.

Only needed to change the look, and not part of the build. It needs numpy and Pillow, which ZELQORA itself doesn't use:
  python frontend/scripts/draw-entrance-steam.py             # a few seconds
  python frontend/scripts/draw-entrance-steam.py <folder>    # somewhere else, to try something out

Another seed (at the end) gives another cloud.
"""
import sys
from pathlib import Path

import numpy as np
from PIL import Image

OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "src" / "assets" / "entrance"


def smooth(low, high, x):
    t = np.clip((x - low) / (high - low), 0, 1)
    return t * t * (3 - 2 * t)


def noise(rng, height, width, rows, columns):
    """Smooth noise that repeats in both directions."""
    grid = rng.random((rows, columns))
    y, x = np.arange(height) * rows / height, np.arange(width) * columns / width
    i, j = y.astype(int), x.astype(int)
    f, g = y - i, x - j
    f = (f**3 * (f * (f * 6 - 15) + 10))[:, None]
    g = (g**3 * (g * (g * 6 - 15) + 10))[None, :]
    below, right = (i + 1) % rows, (j + 1) % columns
    top = grid[np.ix_(i, j)] * (1 - g) + grid[np.ix_(i, right)] * g
    bottom = grid[np.ix_(below, j)] * (1 - g) + grid[np.ix_(below, right)] * g
    return top * (1 - f) + bottom * f


def layers(rng, height, width, rows, columns, billow=False):
    """Six layers of noise, each finer and weaker. `billow` folds them into the round edges of a cloud."""
    total, weight, strength = 0, 0, 1
    for _ in range(6):
        layer = noise(rng, height, width, rows, columns)
        total = total + strength * (np.abs(2 * layer - 1) if billow else layer)
        weight += strength
        strength *= 0.52
        rows, columns = rows * 2, columns * 2
    return total / weight


def bend(field, dy, dx):
    height, width = field.shape
    y, x = np.mgrid[0:height, 0:width]
    return field[(y + dy).astype(int) % height, (x + dx).astype(int) % width]


def save(name, density, size, quality, shadow):
    shade = np.exp(-np.cumsum(density, 0) / density.shape[0] * 3.2 * shadow)
    tone = 0.80 + 0.20 * shade
    colour = np.stack([tone * 238, tone * 246, tone * 252], -1) + (1 - shade[..., None]) * np.array([-26, -14, 0])
    alpha = 1 - np.exp(-density * 2.6)
    picture = Image.fromarray(np.dstack([np.clip(colour, 0, 255), alpha * 255]).astype("uint8"), "RGBA")
    file = OUT / f"{name}.webp"
    picture.resize(size, Image.LANCZOS).save(file, quality=quality, alpha_quality=70, method=6)
    print(f"{file.name}: {file.stat().st_size / 1024:.0f} kB")


def cloud(seed, name):
    rng, n = np.random.default_rng(seed), 768
    y, x = np.mgrid[-1 : 1 : n * 1j, -1 : 1 : n * 1j]
    dy, dx = (layers(rng, n, n, 3, 3) - 0.5) * 260, (layers(rng, n, n, 3, 3) - 0.5) * 260
    shape = bend(layers(rng, n, n, 3, 3), dy, dx)
    puffs = 1 - bend(layers(rng, n, n, 5, 5, billow=True), dy * 0.5, dx * 0.5)
    r = np.hypot(x, y * 1.08)
    body = 1.02 - r * 1.5 + (shape - 0.5) * 1.7 + (puffs - 0.62) * 0.95
    save(name, smooth(-0.05, 0.95, body) ** 1.25 * smooth(1, 0.72, r) * (0.55 + 0.75 * puffs), (512, 512), 62, 0.9)


def mist(seed, name):
    rng, height, width = np.random.default_rng(seed), 384, 1536
    down = np.linspace(0, 1, height)[:, None]
    dy, dx = (layers(rng, height, width, 2, 6) - 0.5) * 120, (layers(rng, height, width, 2, 6) - 0.5) * 200
    shape = bend(layers(rng, height, width, 2, 6), dy, dx)
    puffs = 1 - bend(layers(rng, height, width, 3, 10, billow=True), dy, dx)
    body = down * 1.25 + (shape - 0.5) * 1.5 + (puffs - 0.62) * 0.7 - 0.12
    save(name, smooth(0.05, 1.05, body) * smooth(0, 0.25, down) * (0.45 + 0.6 * puffs), (1024, 256), 58, 0.5)


OUT.mkdir(parents=True, exist_ok=True)
cloud(57, "cloud-a")
cloud(23, "cloud-b")
mist(7, "mist")
