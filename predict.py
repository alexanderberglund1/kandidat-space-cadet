"""Where will the probe go? Numerical trajectory prediction and burn search.

The prediction uses the same physics as the simulation: gravity from every
body, and the real finite burn. The one shortcut is that the probe does not
pull on the planets (it is about 10^21 times lighter than Earth), so the
planets' future is worked out once (Ephemeris) and reused for every attempt.

Long calculations are generators: they `yield` regularly so the scene can
spread them over several frames.
"""

import bisect
import math

import pygame

from orbits import elements, find_primaries
from physics import _accelerations
from units import G, HOUR, DAY

EPH_STEP = HOUR          # resolves the Moon's orbit with about 650 steps
MAX_STEP = 8 * HOUR
ETA = 0.01               # same resolution as the simulation
YIELD_EVERY = 40


class Ephemeris:
    """Future positions of the massive bodies, extended on demand."""

    def __init__(self, bodies, t0):
        self.bodies = list(bodies)
        self.t0 = t0
        self.gms = [G * b.mass for b in bodies]
        self.radii = [b.radius for b in bodies]
        primary = find_primaries(self.bodies)
        self.soi = []
        for b in self.bodies:
            p = primary[b]
            self.soi.append(math.inf if p is None else (b.pos - p.pos).length() * (b.mass / p.mass) ** 0.4)
        self._s = ([b.pos.x for b in bodies], [b.pos.y for b in bodies],
                   [b.vel.x for b in bodies], [b.vel.y for b in bodies])
        self._a = _accelerations(self._s[0], self._s[1], self.gms, self.radii)[:2]
        self.segs = []
        self.dropped = 0        # old steps thrown away to save memory

    def _extend(self):
        x0, y0, vx0, vy0 = self._s
        ax, ay = self._a
        h = EPH_STEP
        n = range(len(x0))
        vx = [vx0[i] + 0.5 * h * ax[i] for i in n]
        vy = [vy0[i] + 0.5 * h * ay[i] for i in n]
        x = [x0[i] + h * vx[i] for i in n]
        y = [y0[i] + h * vy[i] for i in n]
        ax, ay, _, _ = _accelerations(x, y, self.gms, self.radii)
        vx = [vx[i] + 0.5 * h * ax[i] for i in n]
        vy = [vy[i] + 0.5 * h * ay[i] for i in n]

        # Cubic through both end positions and velocities.
        seg = []
        for i in n:
            sx = (x[i] - x0[i]) / h
            sy = (y[i] - y0[i]) / h
            seg.append((x0[i], vx0[i], (3 * sx - 2 * vx0[i] - vx[i]) / h, (vx0[i] + vx[i] - 2 * sx) / (h * h),
                        y0[i], vy0[i], (3 * sy - 2 * vy0[i] - vy[i]) / h, (vy0[i] + vy[i] - 2 * sy) / (h * h)))
        self.segs.append(seg)
        self._s = (x, y, vx, vy)
        self._a = (ax, ay)

    def _seg(self, t):
        k = max(self.dropped, int((t - self.t0) / EPH_STEP))
        while k - self.dropped >= len(self.segs):
            self._extend()
        return self.segs[k - self.dropped], t - self.t0 - k * EPH_STEP

    def forget_before(self, t):
        n = int((t - self.t0) / EPH_STEP) - self.dropped
        if n > 200:
            n = min(n, len(self.segs))
            del self.segs[:n]
            self.dropped += n

    def state(self, i, t):
        seg, u = self._seg(t)
        a, b, c, d, e, f, g, h = seg[i]
        return (a + u * (b + u * (c + u * d)), e + u * (f + u * (g + u * h)),
                b + u * (2 * c + 3 * u * d), f + u * (2 * g + 3 * u * h))

    def pull(self, t, x, y):
        """Gravity on a light probe: ax, ay, shortest dynamical time, index of a body it has hit."""
        seg, u = self._seg(t)
        ax = ay = 0.0
        best = math.inf
        hit = None
        for i, (a, b, c, d, e, f, g, h) in enumerate(seg):
            dx = a + u * (b + u * (c + u * d)) - x
            dy = e + u * (f + u * (g + u * h)) - y
            r2 = dx * dx + dy * dy
            r = math.sqrt(r2)
            if r < self.radii[i]:
                hit = i
            w = self.gms[i] / (r2 * r)
            ax += w * dx
            ay += w * dy
            if w > 0 and 1.0 / w < best:
                best = 1.0 / w
        return ax, ay, math.sqrt(best), hit

    def primary(self, t, x, y):
        """Index of the body whose sphere of influence contains this point."""
        best = None
        for i in range(len(self.bodies)):
            px, py, _, _ = self.state(i, t)
            if math.hypot(px - x, py - y) < self.soi[i] and (best is None or self.soi[i] < self.soi[best]):
                best = i
        return best

    def relative(self, s, i):
        px, py, pvx, pvy = self.state(i, s[0])
        return pygame.Vector2(s[1] - px, s[2] - py), pygame.Vector2(s[3] - pvx, s[4] - pvy)

    def elements(self, s, i):
        return elements(*self.relative(s, i), self.gms[i])


class Path:
    """A predicted trajectory: states (t, x, y, vx, vy) plus what happens along it."""

    def __init__(self, eph, target=None):
        self.eph = eph
        self.target = target       # index of the body we want to know the distance to
        self.states = []
        self.times = []
        self.dists = []            # distance to the target at each state
        self.impact = None         # index of the body it hits
        self.span = 0.0            # how far ahead it looks
        self._rel = {}
        self._closest = {}         # body: (end of the path then, answer)

    def add(self, s):
        self.states.append(s)
        self.times.append(s[0])
        if self.target is not None:
            px, py, _, _ = self.eph.state(self.target, s[0])
            self.dists.append(math.hypot(s[1] - px, s[2] - py))

    def index(self, t):
        return min(max(bisect.bisect_right(self.times, t) - 1, 0), max(len(self.times) - 2, 0))

    def step_at(self, t):
        k = self.index(t)
        return self.times[k + 1] - self.times[k] if len(self.times) > 1 else 0.0

    def from_time(self, t):
        """The same path, starting at time t."""
        out = Path(self.eph, self.target)
        out.impact, out.span = self.impact, self.span
        out.add(self.state_at(t))
        for s in self.states[self.index(t) + 1:]:
            if s[0] > t + 1e-6:
                out.add(s)
        return out

    def until(self, t):
        """The same path, cut off at time t so it can be continued another way."""
        out = Path(self.eph, self.target)
        for s in self.states:
            if s[0] > t + 1e-6:
                break
            out.add(s)
        return out

    def joined(self, other, t):
        """This path until time t, then the other one."""
        out = Path(self.eph, self.target)
        out.impact, out.span = other.impact, other.span
        for s in self.states:
            if s[0] < t - 1e-6:
                out.add(s)
        for s in other.states:
            out.add(s)
        return out

    def forget_before(self, t):
        n = self.index(t) - 1
        if n > 300:
            del self.states[:n], self.times[:n], self.dists[:n]
            for pts in self._rel.values():
                del pts[:n]

    def distances(self, i):
        """Distance to body i at each state."""
        return self.dists if i == self.target else [math.hypot(x, y) for x, y in self.relative_points(i)]

    def closest(self, now=None, i=None):
        """(distance from the centre, time) of the closest point to the target, or body i, after `now`."""
        i = self.target if i is None else i
        if i is None:
            return None
        now = self.times[0] if now is None else now
        c = self._closest.get(i)
        if c is not None and c[0] == self.times[-1] and c[1][1] > now:
            return c[1]
        dists = self.distances(i)
        k0 = self.index(now)
        k = min(range(k0, len(dists)), key=dists.__getitem__)
        s, best = self.states[k], dists[k]
        when = s[0]
        rel, vel = self.eph.relative(s, i)
        if vel.length_squared() > 0 and k0 < k < len(dists) - 1:
            # Between two steps: fly straight for a moment to find the closest point.
            u = -rel.dot(vel) / vel.length_squared()
            u = max(self.times[k - 1] - when, min(self.times[k + 1] - when, u))
            best, when = (rel + vel * u).length(), when + u
            if dists[k] < self.eph.soi[i]:
                best = self.eph.elements(s, i)["rp"]
        elif self.impact == i and k == len(dists) - 1:
            best = self.eph.elements(s, i)["rp"]
        self._closest[i] = (self.times[-1], (best, when))
        return best, when

    def arrival(self, now, i=None):
        """Time when it next enters the sphere of influence of the target, or body i, or None."""
        i = self.target if i is None else i
        if i is None:
            return None
        soi, dists = self.eph.soi[i], self.distances(i)
        k0 = self.index(now)
        if dists[k0] < soi:
            return None
        return next((self.times[k] for k in range(k0, len(dists)) if dists[k] < soi), None)

    def captured_at(self, now):
        """When a path that ends in orbit around the target first passes closest to it, else None."""
        i = self.target
        if i is None or self.impact is not None or self.eph.primary(*self.end[:3]) != i:
            return None
        el = self.eph.elements(self.end, i)
        if el["ra"] is None or el["ra"] > self.eph.soi[i]:
            return None
        d = self.dists
        return next((self.times[k] for k in range(self.index(now), len(d) - 1)
                     if d[k] < self.eph.soi[i] and d[k] <= d[k + 1]), None)

    @property
    def end(self):
        return self.states[-1]

    def state_at(self, t):
        ts = self.times
        t = min(max(t, ts[0]), ts[-1])
        k = min(max(bisect.bisect_right(ts, t) - 1, 0), len(ts) - 2)
        if k < 0:
            return self.states[0]
        t0, x0, y0, vx0, vy0 = self.states[k]
        t1, x1, y1, vx1, vy1 = self.states[k + 1]
        h, u = t1 - t0, t - t0
        out = [t]
        vel = []
        for p0, p1, v0, v1 in ((x0, x1, vx0, vx1), (y0, y1, vy0, vy1)):
            s = (p1 - p0) / h
            c = (3 * s - 2 * v0 - v1) / h
            d = (v0 + v1 - 2 * s) / (h * h)
            out.append(p0 + u * (v0 + u * (c + u * d)))
            vel.append(v0 + u * (2 * c + 3 * u * d))
        return tuple(out + vel)

    def relative_points(self, i):
        """Points as seen from body i, cached."""
        pts = self._rel.setdefault(i, [])
        for t, x, y, _, _ in self.states[len(pts):]:
            px, py, _, _ = self.eph.state(i, t)
            pts.append((x - px, y - py))
        return pts


def propagate(eph, state, burn=None, target=None, t_end=None, horizon=30 * DAY, path=None,
              at_least=None):
    """Generator returning a Path. With no t_end, shows whole orbits, or `horizon` if it escapes.

    `at_least` is a time it must reach even if that takes several orbits.
    Give `path` to continue an existing one from its end.
    """
    if path is None:
        path = Path(eph, target)
        path.add(state)
    t, x, y, vx, vy = state
    ax, ay, tmin, hit = eph.pull(t, x, y)
    n = 0

    while True:
        if t_end is None and (burn is None or t >= burn.t_end - 1e-6):
            p = eph.primary(t, x, y)
            el = eph.elements((t, x, y, vx, vy), p)
            span = horizon
            if el["period"] and el["ra"] < eph.soi[p]:
                span = min(horizon, el["period"] * (2.1 if el["period"] < DAY else 1.02))
            t_end = t + span if at_least is None else max(t + span, at_least)
            path.span = span
        if t_end is not None and t >= t_end - 1e-6:
            break

        limit = ETA * tmin
        dt = MAX_STEP
        while dt > limit:
            dt *= 0.5
        if t_end is not None:
            dt = min(dt, t_end - t)
        if burn is not None:
            dt = burn.limit_step(t, dt)

        h = 0.5 * dt
        vx += h * ax
        vy += h * ay
        if burn is not None:
            k = burn.impulse(t, t + h)
            vx += k * burn.ux
            vy += k * burn.uy
        x += dt * vx
        y += dt * vy
        ax, ay, tmin, hit = eph.pull(t + dt, x, y)
        vx += h * ax
        vy += h * ay
        if burn is not None:
            k = burn.impulse(t + h, t + dt)
            vx += k * burn.ux
            vy += k * burn.uy
        t += dt
        path.add((t, x, y, vx, vy))
        if hit is not None:
            path.impact = hit
            break
        n += 1
        if n % YIELD_EVERY == 0:
            yield

    return path


def run(gen):
    """Run a generator to the end and return its result."""
    while True:
        try:
            next(gen)
        except StopIteration as stop:
            return stop.value


# -- planning -----------------------------------------------------------------

class Node:
    """A planned burn: when, how much along the direction of travel, how much away from the primary."""

    def __init__(self, t, forward=0.0, outward=0.0):
        self.t = t
        self.forward = forward
        self.outward = outward

    @property
    def dv(self):
        return math.hypot(self.forward, self.outward)


def node_axes(path, t):
    """(state, primary index, forward unit vector, outward unit vector) at time t on a path."""
    s = path.state_at(t)
    p = path.eph.primary(*s[:3])
    rel, vel = path.eph.relative(s, p)
    fwd = vel.normalize() if vel.length_squared() else pygame.Vector2(1, 0)
    out = pygame.Vector2(-fwd.y, fwd.x)
    if out.dot(rel) < 0:
        out = -out
    return s, p, fwd, out


def node_burn(probe, path, node):
    _, _, fwd, out = node_axes(path, node.t)
    dv = fwd * node.forward + out * node.outward
    return probe.make_burn(node.t, dv.x, dv.y)


def predict_node(probe, path, node, **kw):
    """Generator returning the Path flown if this burn is made."""
    burn = node_burn(probe, path, node)
    if burn.fuel >= probe.fuel:
        return None  # more than the tank holds
    return (yield from propagate(path.eph, path.state_at(burn.t_start), burn, **kw))


def minimise(f, x0, steps, good, max_eval=90):
    """Nelder-Mead over two variables. f is a generator function; stops once f <= good."""
    pts = [tuple(x0), (x0[0] + steps[0], x0[1]), (x0[0], x0[1] + steps[1])]
    simplex = []
    for p in pts:
        simplex.append(((yield from f(p)), p))
    n = 3
    while n < max_eval:
        simplex.sort(key=lambda v: v[0])
        (fa, a), (fb, b), (fc, c) = simplex
        if fa <= good:
            break
        m = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)

        def along(k):
            return (m[0] + k * (c[0] - m[0]), m[1] + k * (c[1] - m[1]))

        r = along(-1.0)
        fr = yield from f(r)
        n += 1
        if fr < fa:
            e = along(-2.0)
            fe = yield from f(e)
            n += 1
            simplex[2] = (fe, e) if fe < fr else (fr, r)
        elif fr < fb:
            simplex[2] = (fr, r)
        else:
            k = along(-0.5 if fr < fc else 0.5)
            fk = yield from f(k)
            n += 1
            if fk < min(fr, fc):
                simplex[2] = (fk, k)
            else:
                for j in (1, 2):
                    p = simplex[j][1]
                    p = ((a[0] + p[0]) / 2, (a[1] + p[1]) / 2)
                    simplex[j] = ((yield from f(p)), p)
                n += 2
    simplex.sort(key=lambda v: v[0])
    return simplex[0]


def _miss(trial, aim, dv):
    # Burns we can't afford score terribly, and worse the bigger they are, so the search turns back.
    return 1e15 * (1.0 + dv) if trial is None else abs(trial.closest()[0] - aim)


def _angle_diff(a, b):
    return abs((a - b + math.pi) % (2 * math.pi) - math.pi)


def suggest_transfer(probe, path, target, aim, tolerance):
    """Burn that leaves a parking orbit and passes `aim` metres from the target's centre."""
    eph = path.eph
    now = path.times[0]
    s0 = path.states[0]
    home = eph.primary(*s0[:3])
    el = eph.elements(s0, home)
    mu, r = eph.gms[home], el["r"]
    sense = 1.0 if el["h"] > 0 else -1.0
    tx, ty, _, _ = eph.state(target, now)
    hx, hy, hvx, hvy = eph.state(home, now)

    local = math.hypot(tx - hx, ty - hy) < eph.soi[home]
    if local:
        # The target orbits the same body (the Moon): half an ellipse out to it.
        far = math.hypot(tx - hx, ty - hy)
        a = 0.5 * (r + far)
        travel = math.pi * math.sqrt(a ** 3 / mu)
        speed = math.sqrt(mu * (2 / r - 1 / a))
        ax, ay, _, _ = eph.state(target, now + travel)
        bx, by, _, _ = eph.state(home, now + travel)
        want = math.atan2(ay - by, ax - bx) + math.pi
    else:
        # Another planet: half an ellipse around the Sun, reached by escaping along our own path.
        sun = eph.soi.index(math.inf)
        sx, sy, svx, svy = eph.state(sun, now)
        r1, r2 = math.hypot(hx - sx, hy - sy), math.hypot(tx - sx, ty - sy)
        for _ in range(3):
            a = 0.5 * (r1 + r2)
            travel = math.pi * math.sqrt(a ** 3 / eph.gms[sun])
            for k in range(int(travel / DAY)):
                eph.state(sun, now + k * DAY)  # extend a little at a time
                yield
            px, py, _, _ = eph.state(target, now + travel)
            qx, qy, _, _ = eph.state(sun, now + travel)
            r2 = math.hypot(px - qx, py - qy)
            yield
        v_home = math.hypot(hvx - svx, hvy - svy)
        v_inf = abs(math.sqrt(eph.gms[sun] * (2 / r1 - 1 / a)) - v_home)
        speed = math.sqrt(v_inf ** 2 + 2 * mu / r)
        ecc = 1 + r * v_inf ** 2 / mu
        want = math.atan2(hvy - svy, hvx - svx) - sense * math.acos(-1 / ecc)
        if r2 < r1:
            want += math.pi

    dv = speed - el["v"]
    # Leave room for the first half of the burn, and for the search to move it earlier.
    earliest = now + 0.6 * probe.make_burn(0, dv, 0).duration + 0.06 * (el["period"] or 0)
    best = None
    for s in path.states:
        if s[0] < earliest or s[0] > earliest + (el["period"] or 0):
            continue
        rel, _ = eph.relative(s, home)
        d = _angle_diff(math.atan2(rel.y, rel.x), want)
        if best is None or d < best[0]:
            best = (d, s[0])
    if best is None:
        return None

    def miss(p):
        node = Node(p[0], p[1])
        if node_burn(probe, path, node).t_start < now + 5:
            return 1e15 * (1.0 + abs(now - p[0]))  # can't burn in the past
        trial = yield from predict_node(probe, path, node, target=target, t_end=p[0] + 1.3 * travel)
        return _miss(trial, aim, p[1])

    f, p = yield from minimise(miss, (best[1], dv), (0.02 * el["period"], 0.01 * dv), tolerance)
    return Node(p[0], p[1]), f


def suggest_correction(probe, path, target, aim, tolerance, lead, horizon):
    """Small burn soon that bends the current path to pass `aim` metres from the target's centre."""
    t = path.times[0] + lead

    def miss(p):
        trial = yield from predict_node(probe, path, Node(t, *p), target=target, t_end=t + horizon)
        return _miss(trial, aim, math.hypot(*p))

    f, p = yield from minimise(miss, (0.0, 0.0), (5.0, 5.0), tolerance)
    return Node(t, *p), f
