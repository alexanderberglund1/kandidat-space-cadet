"""The real Solar System, starting at the J2000 epoch (2000-01-01 12:00 TT).

Planet orbits come from JPL's "Keplerian Elements for Approximate Positions
of the Major Planets" (Standish), table 1, valid 1800-2050. The simulation
is 2D, so inclinations are dropped and every orbit lies in the ecliptic.
From there on it is pure N-body gravity: every body pulls on every other.
"""

import math
from datetime import datetime, timedelta

import pygame

from bodies import Body
from orbits import circular_speed
from scenes.space_scene import SpaceScene
from units import G, AU, HOUR, M_SUN, R_SUN

J2000 = datetime(2000, 1, 1, 12, 0, 0)

# name, a [AU], e, mean longitude L [deg], longitude of perihelion [deg], mass [kg], radius [m], colour, min px
PLANETS = [
    ("Mercury", 0.38709927, 0.20563593, 252.25032350, 77.45779628, 3.3011e23, 2.4397e6, (180, 190, 210), 3),
    ("Venus", 0.72333566, 0.00677672, 181.97909950, 131.60246718, 4.8675e24, 6.0518e6, (230, 210, 170), 4),
    ("Earth", 1.00000261, 0.01671123, 100.46457166, 102.93768193, 5.9722e24, 6.371e6, (130, 175, 255), 4),
    ("Mars", 1.52371034, 0.09339410, -4.55343205, -23.94362959, 6.4171e23, 3.3895e6, (255, 170, 130), 3),
    ("Jupiter", 5.20288700, 0.04838624, 34.39644051, 14.72847983, 1.89813e27, 6.9911e7, (210, 190, 150), 7),
    ("Saturn", 9.53667594, 0.05386179, 49.95424423, 92.59887831, 5.6834e26, 5.8232e7, (235, 215, 160), 6),
    ("Uranus", 19.18916464, 0.04725744, 313.23810451, 170.95427630, 8.6810e25, 2.5362e7, (175, 225, 235), 5),
    ("Neptune", 30.06992276, 0.00859048, -55.12002969, 44.96476227, 1.02413e26, 2.4622e7, (130, 165, 255), 5),
    ("Pluto", 39.48211675, 0.24882730, 238.92903833, 224.06891629, 1.303e22, 1.1883e6, (210, 210, 210), 2),
]

# How the elements change per century, from the same table: a [AU], e, L [deg], perihelion [deg]
RATES = {
    "Mercury": (0.00000037, 0.00001906, 149472.67411175, 0.16047689),
    "Venus": (0.00000390, -0.00004107, 58517.81538729, 0.00268329),
    "Earth": (0.00000562, -0.00004392, 35999.37244981, 0.32327364),
    "Mars": (0.00001847, 0.00007882, 19140.30268499, 0.44441088),
    "Jupiter": (-0.00011607, -0.00013253, 3034.74612775, 0.21252668),
    "Saturn": (-0.00125060, -0.00050991, 1222.49362201, -0.41897216),
    "Uranus": (-0.00196176, -0.00004397, 428.48202785, 0.40805281),
    "Neptune": (0.00026291, 0.00005105, 218.45945325, -0.32241464),
    "Pluto": (-0.00031596, 0.00005170, 145.20780515, -0.04062942),
}

MOON_MASS = 7.342e22
MOON_RADIUS = 1.7374e6
MOON_DISTANCE = 3.844e8  # mean Earth-Moon distance, m


def kepler_state(a, e, mean_lon_deg, peri_lon_deg, mu):
    """Position and velocity (relative to the focus) from 2D Keplerian elements."""
    M = math.radians(mean_lon_deg - peri_lon_deg)
    E = M
    for _ in range(50):
        E -= (E - e * math.sin(E) - M) / (1 - e * math.cos(E))

    # Perifocal frame, then rotate by the longitude of perihelion.
    x = a * (math.cos(E) - e)
    y = a * math.sqrt(1 - e * e) * math.sin(E)
    n = math.sqrt(mu / a ** 3)
    denom = 1 - e * math.cos(E)
    vx = -a * n * math.sin(E) / denom
    vy = a * n * math.sqrt(1 - e * e) * math.cos(E) / denom

    w = math.radians(peri_lon_deg)
    cw, sw = math.cos(w), math.sin(w)
    pos = pygame.Vector2(x * cw - y * sw, x * sw + y * cw)
    vel = pygame.Vector2(vx * cw - vy * sw, vx * sw + vy * cw)
    return pos, vel


def create_solar_system(day=0.0):
    """The planets where they really were, `day` days after J2000 (negative is before)."""
    century = day / 36525.0
    sun = Body((0, 0), (0, 0), mass=M_SUN, radius=R_SUN, color=(250, 220, 120), is_star=True, name="Sun", min_px=10)
    bodies = [sun]

    for name, a, e, L, peri, mass, radius, color, min_px in PLANETS:
        da, de, dL, dperi = RATES[name]
        a, e, L, peri = a + da * century, e + de * century, L + dL * century, peri + dperi * century
        mu = G * (M_SUN + mass)
        pos, vel = kepler_state(a * AU, e, L, peri, mu)
        # Screen y points down; flip so orbits run counter-clockwise as seen from ecliptic north.
        pos.y, vel.y = -pos.y, -vel.y

        if name != "Earth":
            bodies.append(Body(pos, vel, mass, radius, color, name=name, min_px=min_px))
            if name == "Pluto":
                bodies[-1].kind = "Dwarf planet"
            continue

        # JPL's "Earth" elements describe the Earth-Moon barycentre. Split it.
        # The Moon gets a circular orbit at its mean distance; its starting phase is arbitrary.
        mu_em = G * (mass + MOON_MASS)
        v_rel = circular_speed(mu_em, MOON_DISTANCE)
        r_rel = pygame.Vector2(MOON_DISTANCE, 0)
        v_rel_vec = pygame.Vector2(0, -v_rel)
        f_moon = MOON_MASS / (mass + MOON_MASS)
        f_earth = mass / (mass + MOON_MASS)
        bodies.append(Body(pos - r_rel * f_moon, vel - v_rel_vec * f_moon, mass, radius, color, name=name, min_px=min_px))
        bodies.append(Body(pos + r_rel * f_earth, vel + v_rel_vec * f_earth, MOON_MASS, MOON_RADIUS,
                           (200, 200, 200), name="Moon", min_px=2))

    for b in bodies[1:]:
        b.art = b.name.lower()

    # Put the system's centre of mass at rest, so the whole thing doesn't drift off screen.
    total_m = sum(b.mass for b in bodies)
    p = sum((b.vel * b.mass for b in bodies), pygame.Vector2(0, 0))
    for b in bodies:
        b.vel -= p / total_m
    return bodies


class DemoScene(SpaceScene):
    title = "Solar System"
    subtitle = "Real planets, starting 1 January 2000"
    mode = "demo"
    # The Moon's orbit sets the step size; cap at a few hours so warp stays smooth.
    max_dt = 8 * HOUR

    def __init__(self, fonts, size):
        super().__init__(fonts, size, seed=2024)
        self.load(create_solar_system(), view_radius=2.0 * AU)

    def date_text(self):
        try:
            d = J2000 + timedelta(seconds=self.sim.t)
            return f"{d.day} {d.strftime('%b %Y')}  ·  {d.strftime('%H:%M')}"
        except OverflowError:
            return super().date_text()

    def draw(self, screen):
        self.draw_world(screen)
        self.draw_overlays(screen)
