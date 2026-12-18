"""Draws planets from pictures, lit by the Sun and turning at their real rate.

The game looks straight down on the plane of the planets, so we see each one from
above its north pole: the spin is a plain rotation and the day/night line is
straight. Axis tilt is left out, like orbital inclination.
"""

import math
import os
import sys

import pygame

from units import DAY

BASE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
FOLDER = os.path.join(BASE, "assets", "planets")

# Direction of longitude 0 at J2000 (degrees) and spin (degrees per day), from the IAU
# rotation models. Earth's is the Earth Rotation Angle, so noon is noon.
SPIN = {
    "earth": (280.46, 360.985612), "mars": (176.63, 350.891982), "jupiter": (284.95, 870.536),
    "saturn": (38.90, 810.793902), "uranus": (203.81, -501.160093), "neptune": (253.18, 536.312849),
    "mercury": (329.55, 6.138511), "venus": (160.20, -1.481369), "pluto": (302.70, 56.362523),
}
EXTENT = {"saturn": 2.3}    # picture width in planet radii, when it has rings
MAX_SPIN_PER_FRAME = 12.0   # degrees; faster than this would only flicker

_pictures = {}
_lit = {}       # art name -> (key, finished surface)
_angles = {}


def _picture(name, size):
    """The picture at 64, 128 ... 1024 px, or None if the file is missing."""
    key = (name, size)
    if key not in _pictures:
        if (name, 0) not in _pictures:
            try:
                img = pygame.image.load(os.path.join(FOLDER, name + ".png")).convert_alpha()
            except (pygame.error, FileNotFoundError):
                img = None
            _pictures[(name, 0)] = img
        full = _pictures[(name, 0)]
        _pictures[key] = None if full is None else pygame.transform.smoothscale(full, (size, size))
    return _pictures[key]


def _turn(surf, degrees, fill=(0, 0, 0, 0)):
    """Rotate about the centre, keeping the size."""
    size = surf.get_width()
    r = pygame.transform.rotozoom(surf, degrees, 1.0)
    off = (r.get_width() - size) // 2
    out = pygame.Surface((size, size), pygame.SRCALPHA)
    out.fill(fill)
    out.blit(r, (-off, -off))
    return out


def _spin_angle(body, t, facing):
    if facing is not None:  # tidally locked, like the Moon
        return facing
    w0, rate = SPIN.get(body.art, (0.0, 360.0))
    want = w0 + rate * t / DAY
    last = _angles.get(body.art)
    if last is not None:
        step = (want - last + 180) % 360 - 180
        turned = abs(rate * (t - _angles[body.art + "_t"]) / DAY)
        if turned > MAX_SPIN_PER_FRAME:
            want = last + math.copysign(min(abs(step), 1.0), rate)
    _angles[body.art] = want
    _angles[body.art + "_t"] = t
    return want


def draw_planet(screen, body, cx, cy, r, t, sun_angle, facing=None):
    """Draw body.art centred on (cx, cy) with radius r px. Angles in degrees, counter-clockwise.

    Returns False if there is no picture, so the caller can draw a plain disc.
    """
    extent = EXTENT.get(body.art, 1.0)
    half = r * extent
    size = 64
    while size < 2 * half and size < 1024:
        size *= 2
    pic = _picture(body.art, size)
    if pic is None:
        return False

    spin = round(_spin_angle(body, t, facing)) % 360
    light = round(sun_angle) % 360
    key = (size, spin, light)
    cached = _lit.get(body.art)
    if cached is None or cached[0] != key:
        img = _turn(pic, spin)
        disc = int(round(size / extent * 1.06))  # the shade picture has a small margin
        shade = _turn(pygame.transform.smoothscale(_picture("shade", 512), (disc, disc)), light, (255, 255, 255, 255))
        at = (size - disc) // 2
        img.blit(shade, (at, at), special_flags=pygame.BLEND_RGB_MULT)
        cached = _lit[body.art] = (key, img)
    img = cached[1]

    w, h = screen.get_size()
    if 2 * half <= 1400:
        d = max(2, int(round(2 * half)))
        screen.blit(pygame.transform.smoothscale(img, (d, d)), (round(cx - half), round(cy - half)))
        return True

    # Far larger than the screen: cut out and enlarge only the part we can see.
    per = 2 * half / size
    x0, y0 = cx - half, cy - half
    sx0, sy0 = max(0, int(-x0 / per) - 1), max(0, int(-y0 / per) - 1)
    sx1, sy1 = min(size, int((w - x0) / per) + 2), min(size, int((h - y0) / per) + 2)
    if sx1 > sx0 and sy1 > sy0:
        part = img.subsurface((sx0, sy0, sx1 - sx0, sy1 - sy0))
        part = pygame.transform.smoothscale(part, (int((sx1 - sx0) * per) + 1, int((sy1 - sy0) * per) + 1))
        screen.blit(part, (round(x0 + sx0 * per), round(y0 + sy0 * per)))
    return True


def draw_glow(screen, cx, cy, r):
    """Soft light around the Sun."""
    d = int(min(900, max(60, r * 6)))
    pic = _picture("glow", 512)
    if pic is not None and r < 400:
        key = ("glow", d)
        if _lit.get("glow", (None,))[0] != key:
            _lit["glow"] = (key, pygame.transform.smoothscale(pic, (d, d)))
        screen.blit(_lit["glow"][1], (round(cx - d / 2), round(cy - d / 2)))
