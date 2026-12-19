"""A probe with fuel, and the burns it makes. SI units.

Thrust follows the rocket equation: a burn loses mass at a constant rate, so
acceleration grows as fuel runs out. The speed change over any interval is
exact, dv = ve * ln(m1 / m2), so a burn always delivers precisely the delta-v
its fuel is worth, whatever the step size.
"""

import copy
import math

import pygame

from bodies import Body

G0 = 9.80665  # m/s^2, standard gravity (defines specific impulse)


class Burn:
    """A constant-thrust burn in a fixed direction, centred on a planned moment."""

    def __init__(self, t_node, dvx, dvy, m0, ve, mdot):
        self.dv = math.hypot(dvx, dvy)
        self.ux = dvx / self.dv if self.dv else 0.0
        self.uy = dvy / self.dv if self.dv else 0.0
        self.m0, self.ve, self.mdot = m0, ve, mdot
        self.fuel = m0 * (1.0 - math.exp(-self.dv / ve))
        self.duration = self.fuel / mdot
        # Half of the delta-v is delivered before the planned moment, half after.
        self.t_start = t_node - m0 * (1.0 - math.exp(-0.5 * self.dv / ve)) / mdot
        self.t_end = self.t_start + self.duration

    def mass_at(self, t):
        return self.m0 - self.mdot * min(max(t - self.t_start, 0.0), self.duration)

    def active(self, t):
        return self.t_start <= t < self.t_end

    def impulse(self, t1, t2):
        """Speed gained between t1 and t2."""
        return self.ve * math.log(self.mass_at(t1) / self.mass_at(t2))

    def limit_step(self, t, dt):
        """Shorten a step so it never straddles the start or end of the burn."""
        if t < self.t_start - 1e-6:
            return min(dt, self.t_start - t)
        if t < self.t_end - 1e-6:
            return min(dt, self.t_end - t, max(self.duration / 16.0, 1e-3))
        return dt


class Probe(Body):
    """Size and engine are in the range of real upper stages (compare Fregat: 20 kN, Isp 333 s)."""

    kind = "Spacecraft"

    def __init__(self, pos, vel, dry_mass=500.0, fuel=2000.0, thrust=20e3, isp=320.0, name="Probe"):
        super().__init__(pos, vel, dry_mass + fuel, radius=2.0, color=(240, 240, 250), name=name, min_px=6)
        self.dry_mass = dry_mass
        self.fuel_capacity = fuel
        self.thrust = thrust
        self.ve = isp * G0
        self.mdot = thrust / self.ve
        self.burns = []           # ordered burns, the next one first
        self.burning = False
        self.heading = pygame.Vector2(1, 0)

    @property
    def burn(self):
        """The burn under way, or the next one."""
        return self.burns[0] if self.burns else None

    def with_mass(self, mass):
        """A copy for planning, as the probe is when it weighs this much."""
        out = copy.copy(self)
        out.mass, out.burns = mass, []
        return out

    @property
    def fuel(self):
        return max(0.0, self.mass - self.dry_mass)

    @property
    def delta_v(self):
        return self.ve * math.log(self.mass / self.dry_mass)

    def make_burn(self, t_node, dvx, dvy):
        return Burn(t_node, dvx, dvy, self.mass, self.ve, self.mdot)

    def sync(self, t):
        """Update mass from the burns. Called by the simulation after it advances."""
        self.burning = False
        while self.burns:
            burn = self.burns[0]
            self.mass = burn.mass_at(t)
            if t < burn.t_end - 1e-6:
                self.burning = burn.active(t)
                return
            del self.burns[0]

    def record_trail(self, t, interval):
        """Nothing to do: Flight records the trail from the exact path."""

    def draw(self, screen, camera_offset, zoom, draw_trail=True, primary=None, **_):
        if draw_trail:
            color, self.color = self.color, (105, 116, 128)
            self._draw_trail(screen, camera_offset, zoom)
            self.color = color

        p = (self.pos - camera_offset) * zoom
        w, h = screen.get_size()
        if not (-40 < p.x < w + 40 and -40 < p.y < h + 40):
            return
        if primary is not None and (self.pos - primary.pos).length() * zoom < 25:
            # Zoomed far out: a dot, so it doesn't hide the planet it circles.
            pygame.draw.circle(screen, (214, 170, 80), p, 3)
            return
        d = self.heading
        n = pygame.Vector2(-d.y, d.x)

        def at(forward, side):
            return p + d * forward + n * side

        if self.burning:
            flick = 5 * math.sin(pygame.time.get_ticks() * 0.05)
            pygame.draw.polygon(screen, (255, 140, 50), [at(-9, 4), at(-27 - flick, 0), at(-9, -4)])
            pygame.draw.polygon(screen, (255, 235, 190), [at(-9, 2), at(-17 - flick / 2, 0), at(-9, -2)])
        for side in (-1, 1):  # solar panels
            pygame.draw.polygon(screen, (45, 85, 165), [at(3, 5 * side), at(3, 17 * side), at(-3, 17 * side), at(-3, 5 * side)])
            pygame.draw.line(screen, (130, 165, 225), at(0, 5 * side), at(0, 17 * side))
            pygame.draw.line(screen, (130, 165, 225), at(3, 11 * side), at(-3, 11 * side))
        pygame.draw.polygon(screen, (150, 155, 165), [at(-6, 2), at(-10, 4), at(-10, -4), at(-6, -2)])   # engine bell
        pygame.draw.polygon(screen, (214, 170, 80), [at(6, 5), at(-6, 5), at(-6, -5), at(6, -5)])       # gold foil
        pygame.draw.polygon(screen, (235, 235, 240), [at(6, 4), at(11, 0), at(6, -4)])
