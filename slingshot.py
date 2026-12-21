"""Finding a way to one planet by swinging past another. No drawing in here.

First a rough plan: Lambert's problem (which orbit joins two places in a given time?)
is solved for many arrival dates. A pass only turns the probe's velocity as seen from
the planet, it can't change that speed, so the dates that work are those where the
speed going in equals the speed going out. Then the burn is tuned by flying it with
full gravity (predict.propagate) until it passes where the rough plan said.

Everything here is a generator, like the searches in predict.py.
"""

import math

from predict import Node, _angle_diff, node_burn, predict_node
from units import DAY

SAFE_PASS = 3.0       # planet radii from the centre: closer than this is not planned
FUEL_SHARE = 0.92     # how much of the tank's delta-v the first burn may use, the rest is for corrections


def lambert(r1, r2, tof, mu, sense):
    """Velocities at both ends of the orbit from r1 to r2 in time tof, less than one turn.

    `sense` is the sign of the angular momentum. Universal variables, solved by bisection.
    """
    y1, y2 = r1[1] * sense, r2[1] * sense  # mirror so that we always go counter-clockwise
    a, b = math.hypot(*r1), math.hypot(*r2)
    turn = (math.atan2(y2, r2[0]) - math.atan2(y1, r1[0])) % (2 * math.pi)
    k = math.sin(turn) * math.sqrt(a * b / (1 - math.cos(turn)))
    lo, hi = -100.0, 4 * math.pi ** 2 - 1e-6
    y = None
    for _ in range(50):
        z = 0.5 * (lo + hi)
        if z > 1e-6:
            s = math.sqrt(z)
            c2, c3 = (1 - math.cos(s)) / z, (s - math.sin(s)) / s ** 3
        elif z < -1e-6:
            s = math.sqrt(-z)
            c2, c3 = (math.cosh(s) - 1) / -z, (math.sinh(s) - s) / s ** 3
        else:
            c2, c3 = 0.5, 1 / 6
        y = a + b + k * (z * c3 - 1) / math.sqrt(c2)
        if y <= 0 or (math.sqrt(y / c2) ** 3 * c3 + k * math.sqrt(y)) / math.sqrt(mu) < tof:
            lo = z
        else:
            hi = z
    if y <= 0:
        return None
    f, g, gd = 1 - y / a, k * math.sqrt(y / mu), 1 - y / b
    return (((r2[0] - f * r1[0]) / g, (y2 - f * y1) / g * sense),
            ((gd * r2[0] - r1[0]) / g, (gd * y2 - y1) / g * sense))


def _from_sun(eph, i, t):
    sun = eph.soi.index(math.inf)
    a, b = eph.state(i, t), eph.state(sun, t)
    return tuple(p - q for p, q in zip(a, b))


def _sense(eph, i, t):
    x, y, vx, vy = _from_sun(eph, i, t)
    return math.copysign(1.0, x * vy - y * vx)


def _look_ahead(eph, t0, t1):
    """Work out where the planets will be, a little at a time."""
    for k in range(int((t1 - t0) / DAY) + 2):
        eph.state(0, t0 + k * DAY)
        yield


def _ways_on(eph, via, target, t, u_in, days):
    """Generator: [(time at the target, distance of the pass, side)] for leaving `via` at time t.

    `u_in` is the arriving velocity as seen from `via`. The side is the sign of the angular momentum.
    """
    mu_sun = eph.gms[eph.soi.index(math.inf)]
    here = _from_sun(eph, via, t)
    sense = _sense(eph, via, t)
    u = math.hypot(*u_in)
    found, last = [], None
    for n, d in enumerate(days):
        there = _from_sun(eph, target, t + d * DAY)
        way = lambert(here[:2], there[:2], d * DAY, mu_sun, sense)
        if n % 5 == 0:
            yield
        if way is None:
            last = None
            continue
        out = (way[0][0] - here[2], way[0][1] - here[3])
        extra = math.hypot(*out) - u
        if last is not None and last[1] * extra <= 0:
            # The speeds match somewhere between these two dates.
            w = last[1] / (last[1] - extra) if last[1] != extra else 0.0
            ox, oy = (p + w * (q - p) for p, q in zip(last[2], out))
            turn = math.atan2(u_in[0] * oy - u_in[1] * ox, u_in[0] * ox + u_in[1] * oy)
            half = abs(math.sin(0.5 * turn))
            if half > 1e-3:
                found.append((t + (last[0] + w * (d - last[0])) * DAY,
                              eph.gms[via] / u ** 2 * (1 / half - 1), math.copysign(1.0, turn)))
        last = (d, extra, out)
    return found


def _offset(mu, u, rp):
    """How far to the side to aim (impact parameter) to pass at distance rp: gravity pulls the path in."""
    return math.sqrt(rp * rp + 2 * mu * rp / u ** 2)


def _pass(path, i):
    """(sideways aim with sign, speed far away, time) of the closest approach to body i."""
    _, t = path.closest(i=i)
    rel, vel = path.eph.relative(path.states[path.index(t)], i)
    # The incoming speed, before the body's own pull added to it.
    u = math.sqrt(max(1.0, vel.length_squared() - 2 * path.eph.gms[i] / rel.length()))
    return (rel.x * vel.y - rel.y * vel.x) / u, u, t


def _solve(f, x, h, limit, good, rounds=14):
    """Newton's method for two variables and one or two misses. Returns (size of the miss, x).

    With a single miss there are many answers, and it takes the smallest change.
    f is a generator function returning a list of misses, or None if x can't be flown.
    """
    r = yield from f(x)
    if r is None:
        return math.inf, x
    size = math.hypot(*r)
    for _ in range(rounds):
        if size <= good:
            break
        cols = []
        for j in (0, 1):
            y = list(x)
            y[j] += h[j]
            q = yield from f(y)
            if q is None:
                return size, x
            cols.append([(b - a) for a, b in zip(r, q)])  # per step of size h
        if len(r) == 1:
            g = cols[0][0], cols[1][0]
            n = g[0] ** 2 + g[1] ** 2
            if n == 0:
                break
            step = [-r[0] * c / n for c in g]
        else:
            (a, c), (b, d) = cols
            det = a * d - b * c
            if det == 0:
                break
            step = [(-r[0] * d + r[1] * b) / det, (-r[1] * a + r[0] * c) / det]
        step = [s * k for s, k in zip(step, h)]
        k = min([1.0] + [m / abs(s) for s, m in zip(step, limit) if s])
        for _ in range(8):
            y = [p + k * s for p, s in zip(x, step)]
            q = yield from f(y)
            if q is not None and math.hypot(*q) < size:
                x, r, size = y, q, math.hypot(*q)
                break
            k *= 0.4
        else:
            break
    return size, x


def suggest_departure(probe, path, via, target):
    """Burn that leaves a parking orbit for `via`, timed so that its pull can send us on to `target`.

    Of all ways the tank can pay for, takes the fastest. Returns (Node, miss in metres) or None.
    """
    eph = path.eph
    now, s0 = path.times[0], path.states[0]
    home = eph.primary(*s0[:3])
    sun = eph.soi.index(math.inf)
    el = eph.elements(s0, home)
    mu, r = eph.gms[home], el["r"]
    here = _from_sun(eph, home, now)
    sense = _sense(eph, home, now)

    def half_way_round(i):
        a = 0.5 * (math.hypot(*here[:2]) + math.hypot(*_from_sun(eph, i, now)[:2]))
        return math.pi * math.sqrt(a ** 3 / eph.gms[sun]) / DAY

    first, second = half_way_round(via), half_way_round(target)
    yield from _look_ahead(eph, now, now + (first + 0.6 * second) * DAY)

    best = None
    for n in range(40):
        t1 = now + first * (0.4 + 0.6 * n / 39) * DAY
        there = _from_sun(eph, via, t1)
        way = lambert(here[:2], there[:2], t1 - now, eph.gms[sun], sense)
        if way is None:
            continue
        out = (way[0][0] - here[2], way[0][1] - here[3])
        dv = math.sqrt(math.hypot(*out) ** 2 + 2 * mu / r) - el["v"]
        if dv > FUEL_SHARE * probe.delta_v:
            continue
        u_in = (way[1][0] - there[2], way[1][1] - there[3])
        ways = yield from _ways_on(eph, via, target, t1, u_in, [0.6 * second * (k + 5) / 45 for k in range(41)])
        for t2, rp, side in ways:
            if rp > SAFE_PASS * eph.radii[via] and (best is None or t2 < best[0]):
                best = (t2, t1, dv, out, side * _offset(eph.gms[via], math.hypot(*u_in), rp))
    if best is None:
        return None
    _, t1, dv, out, aim = best

    # Where in the parking orbit to burn so that we leave in that direction.
    v_inf = math.hypot(*out)
    turn = math.copysign(math.acos(-1 / (1 + r * v_inf ** 2 / mu)), el["h"])
    want = math.atan2(out[1], out[0]) - turn
    earliest = now + 0.6 * probe.make_burn(0, dv, 0).duration + 0.06 * el["period"]
    spots = [s for s in path.states if earliest <= s[0] <= earliest + el["period"]]
    if not spots:
        return None

    def off(s):
        rel, _ = eph.relative(s, home)
        return _angle_diff(math.atan2(rel.y, rel.x), want)

    def miss(x):
        node = Node(x[0], x[1])
        if node_burn(probe, path, node).t_start < now + 5:
            return None
        trial = yield from predict_node(probe, path, node, target=via, t_end=t1 + 0.15 * (t1 - now))
        if trial is None or trial.impact not in (None, via):
            return None
        b, u, t = _pass(trial, via)
        return [b - aim, u * (t - t1)]

    size, x = yield from _solve(miss, [min(spots, key=off)[0], dv], (0.1, 0.1), (60.0, 150.0), 2e7)
    return Node(*x), size


def suggest_swing(probe, path, via, target, rp_target, lead):
    """Small burn after `lead` seconds that moves the pass of `via` so that it throws us to `target`.

    Returns (Node, how far off the wanted pass of the target in metres) or None.
    """
    eph = path.eph
    now = path.times[0]
    _, u, t1 = _pass(path, via)
    sun = eph.soi.index(math.inf)
    far = math.hypot(*_from_sun(eph, via, t1)[:2]) + math.hypot(*_from_sun(eph, target, t1)[:2])
    longest = 0.6 * math.pi * math.sqrt((0.5 * far) ** 3 / eph.gms[sun]) / DAY
    yield from _look_ahead(eph, t1, t1 + longest * DAY)

    # The velocity coming in, as seen from the planet, before it has bent us much.
    enter = path.arrival(now, via)
    _, vel = eph.relative(path.state_at(now if enter is None else enter), via)
    u_in = vel.normalize() * u
    ways = yield from _ways_on(eph, via, target, t1, u_in, [longest * (k + 5) / 65 for k in range(61)])
    ways = [w for w in ways if w[1] > SAFE_PASS * eph.radii[via]]
    if not ways:
        return None
    t2, rp, side = min(ways)
    aim = side * _offset(eph.gms[via], u, rp)
    t = now + lead

    def swing(x):
        trial = yield from predict_node(probe, path, Node(t, *x), target=via, t_end=t1 + 0.1 * (t1 - now))
        return None if trial is None else [_pass(trial, via)[0] - aim]

    size, x = yield from _solve(swing, [0.0, 0.0], (0.1, 0.1), (100.0, 100.0), 1e7)
    if size == math.inf:
        return None
    return (yield from _aim_at(probe, path, target, rp_target, t, x, t2 + 0.2 * (t2 - t1)))


def suggest_aim(probe, path, target, rp_target, lead):
    """Small burn after `lead` seconds that passes rp_target metres from the target's centre."""
    _, t2 = path.closest()
    now = path.times[0]
    return (yield from _aim_at(probe, path, target, rp_target, now + lead, [0.0, 0.0],
                               t2 + max(5 * DAY, 0.2 * (t2 - now))))


def _aim_at(probe, path, target, rp_target, t, x, t_end):
    eph = path.eph
    side = []

    def miss(x):
        trial = yield from predict_node(probe, path, Node(t, *x), target=target, t_end=t_end)
        if trial is None or trial.impact not in (None, target):
            return None
        b, u, _ = _pass(trial, target)
        if not side:
            side.append(math.copysign(1.0, b))  # pass on the side we are already on
        return [b - side[0] * _offset(eph.gms[target], u, rp_target)]

    size, x = yield from _solve(miss, x, (0.01, 0.01), (50.0, 50.0), 2e7)
    return Node(t, *x), size
