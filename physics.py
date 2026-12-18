"""N-body gravity in SI units with a kick-drift-kick leapfrog integrator.

Design notes
------------
* No softening. Gravity is exact Newtonian 1/r^2; close encounters are
  handled by collisions (bodies merge when their surfaces touch).
* Leapfrog is symplectic: energy error stays bounded and oscillates instead
  of drifting, which is what makes long orbital runs trustworthy.
* Step size is max_dt / 2^k, the largest such value that resolves the
  shortest pairwise dynamical time sqrt(r^3 / G(m1+m2)) with factor `eta`.
  It depends only on the state and the warp level, never on frame timing,
  so a run is reproducible.
* Time warp runs more steps per frame. It never stretches a step. If the
  CPU cannot keep up, the sim runs slower than requested and reports it,
  instead of silently losing accuracy.
"""

import math
import time

from units import G, DAY

NOMINAL_FRAME = 1.0 / 60.0


def _accelerations(xs, ys, gms, rs):
    """Gravitational accelerations, shortest dynamical time, and first touching pair."""
    n = len(xs)
    ax = [0.0] * n
    ay = [0.0] * n
    tmin = math.inf
    hit = None

    for i in range(n):
        xi = xs[i]
        yi = ys[i]
        gmi = gms[i]
        ri = rs[i]
        axi = 0.0
        ayi = 0.0
        for j in range(i + 1, n):
            dx = xs[j] - xi
            dy = ys[j] - yi
            r2 = dx * dx + dy * dy
            if r2 <= 0.0:
                if hit is None:
                    hit = (i, j)
                continue
            r = math.sqrt(r2)
            if hit is None and r < ri + rs[j]:
                hit = (i, j)

            inv_r3 = 1.0 / (r2 * r)
            gmj = gms[j]
            axi += gmj * dx * inv_r3
            ayi += gmj * dy * inv_r3
            ax[j] -= gmi * dx * inv_r3
            ay[j] -= gmi * dy * inv_r3

            mu = gmi + gmj
            if mu > 0.0:
                t = math.sqrt(r2 * r / mu)
                if t < tmin:
                    tmin = t
        ax[i] += axi
        ay[i] += ayi

    return ax, ay, tmin, hit


class Simulation:
    def __init__(self, bodies, max_dt=DAY, eta=0.01, cpu_budget_s=0.008, on_collision=None):
        self.bodies = list(bodies)
        self.t = 0.0
        self.max_dt = float(max_dt)
        self.eta = eta
        self.cpu_budget_s = cpu_budget_s
        self.on_collision = on_collision  # f(bodies, i, j) -> new body list

        self.last_dt = 0.0
        self.achieved_warp = 0.0
        self.cpu_limited = False
        self.steps = 0

        self._owed = 0.0
        self._acc = None
        self._tmin = math.inf
        self._E0 = None
        self._thrusting = False

    # -- state changes -------------------------------------------------
    def set_bodies(self, bodies):
        self.bodies = list(bodies)
        self.invalidate()

    def add_body(self, body):
        self.bodies.append(body)
        self.invalidate()

    def invalidate(self):
        """Call after any change the integrator didn't make (added body, edited velocity...)."""
        self._acc = None
        self._E0 = None

    def reset_clock(self):
        self.t = 0.0
        self._owed = 0.0

    # -- stepping -------------------------------------------------------
    def choose_dt(self, warp):
        limit = min(self.eta * self._tmin, max(warp, 1e-9) * NOMINAL_FRAME)
        dt = self.max_dt
        floor = self.max_dt / 2 ** 40
        while dt > limit and dt > floor:
            dt *= 0.5
        return dt

    def _extract(self):
        bs = self.bodies
        xs = [b.pos.x for b in bs]
        ys = [b.pos.y for b in bs]
        vxs = [b.vel.x for b in bs]
        vys = [b.vel.y for b in bs]
        gms = [G * b.mass for b in bs]
        rs = [b.radius for b in bs]
        uxs = [b.user_acc.x for b in bs]
        uys = [b.user_acc.y for b in bs]
        return xs, ys, vxs, vys, gms, rs, uxs, uys

    def _burns(self):
        """(index, burn) for every spacecraft with a burn scheduled or running."""
        return [(i, b.burn) for i, b in enumerate(self.bodies) if b.burn is not None]

    def _write_back(self, xs, ys, vxs, vys, ax, ay, uxs, uys):
        for i, b in enumerate(self.bodies):
            b.pos.update(xs[i], ys[i])
            b.vel.update(vxs[i], vys[i])
            b.acc.update(ax[i], ay[i])
            b.last_acc.update(ax[i] + uxs[i], ay[i] + uys[i])

    def advance(self, real_dt, warp):
        """Advance by real_dt * warp seconds of sim time (or less, if CPU-limited)."""
        if not self.bodies:
            self.achieved_warp = 0.0
            return

        start = time.perf_counter()
        self._owed += max(0.0, real_dt) * warp
        advanced = 0.0
        self.cpu_limited = False

        xs, ys, vxs, vys, gms, rs, uxs, uys = self._extract()
        self._thrusting = any(uxs) or any(uys)
        if self._thrusting:
            self._E0 = None

        if self._acc is None:
            ax, ay, self._tmin, hit = _accelerations(xs, ys, gms, rs)
            self._acc = (ax, ay)
        ax, ay = self._acc

        n = len(xs)
        t_begin = self.t
        burns = self._burns()
        while True:
            dt = self.choose_dt(warp)
            for _, burn in burns:
                dt = burn.limit_step(self.t, dt)
            if self._owed < dt:
                break

            h = 0.5 * dt
            for i in range(n):
                vxs[i] += h * (ax[i] + uxs[i])
                vys[i] += h * (ay[i] + uys[i])
            for i, burn in burns:
                k = burn.impulse(self.t, self.t + h)
                vxs[i] += k * burn.ux
                vys[i] += k * burn.uy
            for i in range(n):
                xs[i] += dt * vxs[i]
                ys[i] += dt * vys[i]

            ax, ay, self._tmin, hit = _accelerations(xs, ys, gms, rs)

            for i in range(n):
                vxs[i] += h * (ax[i] + uxs[i])
                vys[i] += h * (ay[i] + uys[i])
            for i, burn in burns:
                k = burn.impulse(self.t + h, self.t + dt)
                vxs[i] += k * burn.ux
                vys[i] += k * burn.uy

            self._owed -= dt
            advanced += dt
            self.t += dt
            self.steps += 1
            self.last_dt = dt

            if hit is not None and self.on_collision is not None:
                self._write_back(xs, ys, vxs, vys, ax, ay, uxs, uys)
                self.bodies = self.on_collision(self.bodies, hit[0], hit[1])
                self._E0 = None
                xs, ys, vxs, vys, gms, rs, uxs, uys = self._extract()
                n = len(xs)
                burns = self._burns()
                ax, ay, self._tmin, hit = _accelerations(xs, ys, gms, rs)

            if time.perf_counter() - start > self.cpu_budget_s:
                self.cpu_limited = self._owed >= self.choose_dt(warp)
                if self.cpu_limited:
                    self._owed = 0.0  # don't build up a debt we can never pay
                break

        self._acc = (ax, ay)
        self._write_back(xs, ys, vxs, vys, ax, ay, uxs, uys)
        for i, burn in burns:
            if burn.t_start < self.t and burn.t_end > t_begin:
                self._thrusting = True
                self._E0 = None
            self.bodies[i].sync(self.t)
        self.achieved_warp = advanced / real_dt if real_dt > 0 else 0.0

    # -- diagnostics ----------------------------------------------------
    def total_energy(self):
        bs = self.bodies
        ke = sum(0.5 * b.mass * b.vel.length_squared() for b in bs)
        pe = 0.0
        for i in range(len(bs)):
            for j in range(i + 1, len(bs)):
                r = (bs[j].pos - bs[i].pos).length()
                if r > 0:
                    pe -= G * bs[i].mass * bs[j].mass / r
        return ke + pe

    def energy_drift(self):
        """Relative change in total energy since the last baseline, or None if not meaningful.

        The baseline resets whenever something outside gravity changes the
        system (new body, merge, edited velocity, thrusters), because energy
        is only conserved while gravity acts alone.
        """
        if self._thrusting or len(self.bodies) < 2:
            self._E0 = None
            return None
        E = self.total_energy()
        if self._E0 is None:
            self._E0 = E
            return 0.0
        if self._E0 == 0:
            return None
        return (E - self._E0) / abs(self._E0)
