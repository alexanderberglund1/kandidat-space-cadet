"""Build assets/planets/*.png: planets as seen from straight above their north pole.

Run only when the textures need changing (needs numpy and Pillow, the game doesn't):
    python tools/make_textures.py <folder with earth.jpg moon.jpg mars.jpg jupiter.jpg>

The maps are ordinary longitude/latitude maps, longitude 0 in the middle. The game
looks down on the plane of the planets, so a planet shows its northern half, and
its daily spin is simply a rotation of the picture. Longitude 0 points right,
east is counter-clockwise. Sources are listed in assets/README.md.
"""

import os
import sys

import numpy as np
from PIL import Image

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "planets")
SS = 2  # supersampling, for smooth edges


def grid(size, extent=1.0):
    n = size * SS
    c = (np.arange(n) + 0.5) / n * 2 - 1
    x, y = np.meshgrid(c * extent, -c * extent)
    r = np.hypot(x, y)
    lat = np.arccos(np.clip(r, 0, 1))
    return x, y, r, lat, np.arctan2(y, x)


def save(name, rgb, alpha, size):
    a = np.dstack([np.clip(rgb, 0, 255), np.clip(alpha, 0, 1) * 255]).astype(np.uint8)
    # Give the transparent outside the edge colour, so shrinking leaves no dark fringe.
    Image.fromarray(a, "RGBA").resize((size, size), Image.LANCZOS).save(os.path.join(OUT, name + ".png"), optimize=True)


def from_map(path, name, size=1024, gain=1.0, gamma=1.0, air=None):
    src = np.asarray(Image.open(path).convert("RGB"), dtype=float)
    h, w, _ = src.shape
    _, _, r, lat, lon = grid(size)
    u = (lon / (2 * np.pi) + 0.5) * w - 0.5
    v = np.clip((0.5 - lat / np.pi) * h - 0.5, 0, h - 1.001)
    u0, v0 = np.floor(u).astype(int), np.floor(v).astype(int)
    fu, fv = (u - u0)[..., None], (v - v0)[..., None]
    rgb = ((src[v0, u0 % w] * (1 - fu) + src[v0, (u0 + 1) % w] * fu) * (1 - fv)
           + (src[v0 + 1, u0 % w] * (1 - fu) + src[v0 + 1, (u0 + 1) % w] * fu) * fv)
    rgb = 255 * np.clip(rgb / 255 * gain, 0, 1) ** gamma
    if air is not None:  # haze thickens towards the edge, where we look through more atmosphere
        k = np.clip(r, 0, 1)[..., None] ** 7 * 0.6
        rgb = rgb * (1 - k) + np.array(air) * k
    save(name, rgb, r <= 1, size)


def noise(x, y, seed, octaves=5, base=3):
    rng = np.random.default_rng(seed)
    out = np.zeros_like(x)
    amp, total = 1.0, 0.0
    for o in range(octaves):
        n = base * 2 ** o
        g = rng.random((n + 2, n + 2))
        gx, gy = np.clip((x + 1) / 2, 0, 0.999) * n, np.clip((y + 1) / 2, 0, 0.999) * n
        i, j = gx.astype(int), gy.astype(int)
        fx, fy = gx - i, gy - j
        fx, fy = fx * fx * (3 - 2 * fx), fy * fy * (3 - 2 * fy)
        out += amp * ((g[j, i] * (1 - fx) + g[j, i + 1] * fx) * (1 - fy) + (g[j + 1, i] * (1 - fx) + g[j + 1, i + 1] * fx) * fy)
        total += amp
        amp *= 0.55
    return out / total


def drawn(name, stops, seed, size=512, bands=0.0, mottle=0.2, rings=False):
    """Planets without a good public map: their real colours, banded by latitude."""
    extent = 2.3 if rings else 1.0
    x, y, r, lat, _ = grid(size, extent)
    n = noise(x / extent, y / extent, seed)
    k = np.clip(np.degrees(lat) / 90 + bands * np.sin(lat * 38 + 2 * n) + mottle * (n - 0.5), 0, 1)
    pos = np.linspace(0, 1, len(stops))
    rgb = np.dstack([np.interp(k, pos, [s[c] for s in stops]) for c in range(3)])
    alpha = (r <= 1).astype(float)
    if rings:
        # Saturn's C, B and A rings with the Cassini Division, radii in Saturn radii.
        ring = np.interp(r, [1.23, 1.24, 1.52, 1.53, 1.94, 1.95, 2.02, 2.03, 2.26, 2.27],
                         [0, .18, .28, .85, .95, .08, .08, .62, .55, 0], left=0, right=0)
        ring *= 0.9 + 0.1 * np.sin(r * 150)
        mask = (r > 1)[..., None]
        rgb = np.where(mask, np.array([214, 196, 160.0]), rgb)
        alpha = np.where(r > 1, ring, alpha)
    save(name, rgb, alpha, size)


def shade(size=512):
    """Brightness to multiply with, for sunlight from the right. The day/night line is straight from above.

    White outside the disc, so rings and edges are left alone.
    """
    x, _, r, _, _ = grid(size, 1.06)
    light = np.clip((x + 0.14) / 0.5, 0, 1)
    light = light * light * (3 - 2 * light)
    grey = np.where(r <= 1.05, 255 * (0.20 + 0.80 * light), 255)
    save("shade", np.dstack([grey] * 3), np.ones_like(x), size)


def glow(size=512):
    x, y, r, _, _ = grid(size)
    save("glow", np.full(x.shape + (3,), (255, 205, 110.0)), np.clip(1 - r, 0, 1) ** 2.6 * 0.75, size)


if __name__ == "__main__":
    src = sys.argv[1]
    os.makedirs(OUT, exist_ok=True)
    from_map(os.path.join(src, "earth.jpg"), "earth", gain=1.25, gamma=0.85, air=(120, 175, 255))
    from_map(os.path.join(src, "moon.jpg"), "moon", gain=1.15)
    from_map(os.path.join(src, "mars.jpg"), "mars", gain=1.1, air=(225, 170, 130))
    from_map(os.path.join(src, "jupiter.jpg"), "jupiter", gain=1.1)
    drawn("mercury", [(112, 106, 102), (150, 143, 138), (172, 165, 158)], 3, mottle=1.6)
    drawn("venus", [(214, 184, 130), (236, 214, 168), (226, 196, 140)], 4, mottle=0.7)
    drawn("saturn", [(208, 178, 120), (232, 208, 156), (196, 172, 124)], 5, size=1024, bands=0.12, mottle=0.1, rings=True)
    drawn("uranus", [(178, 222, 228), (198, 234, 238), (160, 212, 222)], 6, bands=0.02)
    drawn("neptune", [(74, 112, 206), (92, 136, 226), (64, 98, 190)], 7, bands=0.06)
    drawn("pluto", [(150, 120, 98), (204, 184, 160), (232, 220, 202)], 8, mottle=1.4)
    shade()
    glow()
    for f in sorted(os.listdir(OUT)):
        print(f, os.path.getsize(os.path.join(OUT, f)) // 1024, "KB")
