"""Flying a probe: the path you are shown is the path you fly.

There is a single calculated trajectory. The preview draws it, and time simply
moves the probe along it, so planned burns end up exactly where the plan said,
at any speed. The planets come from the same N-body gravity (predict.Ephemeris).
"""

import math
import time

from physics import Simulation, _accelerations
from predict import Ephemeris, propagate, run
from units import G, HOUR


class Flight(Simulation):
    """Drop-in replacement for Simulation in scenes with a probe."""

    def __init__(self, planets, probe, t0, target=None, horizon=0.0):
        super().__init__(list(planets) + [probe])
        self.t = t0
        self.probe = probe
        self.planets = list(planets)
        self.eph = Ephemeris(planets, t0)
        self.target = target          # index into planets
        self.horizon = horizon
        self.crashed_into = None
        self._extending = None
        self.path = None
        self.recalculate()

    def state(self):
        p = self.probe
        return (self.t, p.pos.x, p.pos.y, p.vel.x, p.vel.y)

    def recalculate(self, at_least=None):
        """New path from here without any burns, at least until the time given."""
        self._extending = None
        self.path = run(propagate(self.eph, self.state(), None, self.target,
                                  horizon=self.horizon, at_least=at_least))

    def order_burns(self, burns, path):
        """Fly planned burns: coast to the first one, then follow the plan's path."""
        self._extending = None
        self.probe.burns = list(burns)
        self.path = self.path.joined(path, path.times[0])

    def cancel_burns(self, at_least=None):
        """Drop all burns, and stop the engine if it is running."""
        burn = self.probe.burn
        self.probe.burns = []
        self.probe.burning = False
        if burn is None or burn.t_start <= self.t:
            self.recalculate(at_least)
            return
        # The coast up to the burn stays exactly as it was: worked out again from here it would
        # differ a little, which grows to many km at another planet.
        self._extending = None
        path = self.path.until(burn.t_start)
        self.path = run(propagate(self.eph, path.end, None, self.target,
                                  horizon=self.horizon, path=path, at_least=at_least))

    def _extend(self, until, deadline):
        """Work out more of the path. Keeps some in hand so the drawn orbit stays whole."""
        path = self.path
        while path.impact is None and path.times[-1] < until:
            if self._extending is None:
                self._extending = propagate(self.eph, path.end, None, self.target, horizon=self.horizon, path=path)
            try:
                next(self._extending)
            except StopIteration:
                self._extending = None
            if time.perf_counter() > deadline:
                return

    def look_ahead(self):
        """Work a little on the path ahead. True when it covers at least a whole orbit.

        At high speed the probe can nearly catch up with the end of the known path.
        """
        until = self.t + 0.6 * self.path.span
        self._extend(until, time.perf_counter() + 0.003)
        return self.path.impact is not None or self.path.times[-1] >= until

    def advance(self, real_dt, warp):
        if self.crashed_into is not None or real_dt <= 0:
            self._move_planets_only(real_dt * warp)
            return
        deadline = time.perf_counter() + self.cpu_budget_s
        want = self.t + real_dt * warp
        self._extend(want, deadline)
        new = min(want, self.path.times[-1])

        self.cpu_limited = new < want and self.path.impact is None
        self.achieved_warp = (new - self.t) / real_dt
        t_before, self.t = self.t, new

        self._record_trail(t_before, new)
        s = self.path.state_at(new)
        self.probe.pos.update(s[1], s[2])
        self.probe.vel.update(s[3], s[4])
        self.last_dt = self.path.step_at(new)
        self._thrusting = any(b.t_start < new and b.t_end > t_before for b in self.probe.burns)
        self.probe.sync(new)
        self._place_planets()

        if self.path.impact is not None and new >= self.path.times[-1]:
            self.crashed_into = self.planets[self.path.impact]
            self.bodies = [b for b in self.bodies if b is not self.probe]
        self.path.forget_before(new)
        self.eph.forget_before(min(new, self.path.times[0]) - HOUR)

    def _record_trail(self, t0, t1):
        """Add every bend of the path just flown, so the trail is smooth at any time speed."""
        p = self.probe
        if p.trail_ref not in self.planets:
            return
        i = self.planets.index(p.trail_ref)
        for s in self.path.states[self.path.index(t0):]:
            if s[0] > t1:
                break
            if s[0] < t0:
                continue
            x, y, _, _ = self.path.eph.state(i, s[0])
            dx, dy = s[1] - x, s[2] - y
            # 150 points per turn at the current distance.
            gap = 2 * math.pi * math.sqrt(math.hypot(dx, dy) ** 3 / self.path.eph.gms[i]) / 150
            if p._trail_t is None or s[0] - p._trail_t >= gap:
                p.trail.append((dx, dy))
                p._trail_t = s[0]

    def _move_planets_only(self, dt):
        self.t += max(0.0, dt)
        self._place_planets()
        self.eph.forget_before(self.t - HOUR)

    def _place_planets(self):
        for i, b in enumerate(self.planets):
            x, y, vx, vy = self.eph.state(i, self.t)
            b.pos.update(x, y)
            b.vel.update(vx, vy)
        bs = self.bodies
        ax, ay, _, _ = _accelerations([b.pos.x for b in bs], [b.pos.y for b in bs],
                                      [G * b.mass for b in bs], [b.radius for b in bs])
        for i, b in enumerate(bs):
            b.acc.update(ax[i], ay[i])
            b.last_acc.update(ax[i], ay[i])
        if self.probe.burning:
            self.probe.last_acc += self.probe.heading * (self.probe.thrust / self.probe.mass)
