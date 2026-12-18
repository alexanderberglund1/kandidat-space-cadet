"""Two-body orbital analysis: which body orbits which, and the Kepler orbit it follows.

The N-body simulation is the truth; this module gives the osculating
(instantaneous) two-body orbit about each body's primary. That is the
standard way to read an N-body state: the orbit a body *would* follow if
everything except its primary vanished right now.
"""

import math

from units import G


def find_primaries(bodies):
    """Map each body to the body it orbits (None for the most massive one).

    Uses nested spheres of influence (Laplace): r_SOI = d * (m / M)^(2/5).
    A body's primary is the smallest SOI that contains it, so the Moon
    belongs to Earth, and Earth to the Sun.
    """
    if not bodies:
        return {}

    order = sorted(bodies, key=lambda b: b.mass, reverse=True)
    primary = {order[0]: None}
    soi = {order[0]: math.inf}

    for k in range(1, len(order)):
        b = order[k]
        best = None
        best_soi = math.inf
        best_d = 0.0
        for c in order[:k]:
            d = (b.pos - c.pos).length()
            if d < soi[c] and (best is None or soi[c] < best_soi):
                best, best_soi, best_d = c, soi[c], d
        if best is None:
            best = order[0]
            best_d = (b.pos - best.pos).length()
        primary[b] = best
        ratio = b.mass / best.mass if best.mass > 0 else 0.0
        soi[b] = best_d * ratio ** 0.4 if ratio < 1.0 else 0.0

    return primary


def soi_radii(primaries):
    """Radius of every body's sphere of influence (infinite for the central body)."""
    return {b: math.inf if p is None else (b.pos - p.pos).length() * (b.mass / p.mass) ** 0.4
            for b, p in primaries.items()}


def primary_for_point(pos, mass, bodies):
    """Primary that a new body of `mass` placed at `pos` would have."""
    class _Probe:
        pass

    probe = _Probe()
    probe.pos = pos
    probe.mass = mass
    return find_primaries(list(bodies) + [probe]).get(probe)


def elements(rel_pos, rel_vel, mu):
    """Osculating 2D Keplerian elements from relative state and mu = G(M+m)."""
    rx, ry = rel_pos.x, rel_pos.y
    vx, vy = rel_vel.x, rel_vel.y
    r = math.hypot(rx, ry)
    if r <= 0.0 or mu <= 0.0:
        return None

    v2 = vx * vx + vy * vy
    eps = 0.5 * v2 - mu / r
    h = rx * vy - ry * vx
    rv = rx * vx + ry * vy

    ex = ((v2 - mu / r) * rx - rv * vx) / mu
    ey = ((v2 - mu / r) * ry - rv * vy) / mu
    e = math.hypot(ex, ey)

    p = h * h / mu
    rp = p / (1.0 + e)

    a = ra = period = None
    if eps < 0.0:
        a = -mu / (2.0 * eps)
        ra = a * (1.0 + e)
        period = 2.0 * math.pi * math.sqrt(a ** 3 / mu)

    return {
        "mu": mu, "eps": eps, "e": e, "a": a, "rp": rp, "ra": ra,
        "period": period, "p": p, "h": h, "ex": ex, "ey": ey,
        "r": r, "rv": rv, "v": math.sqrt(v2),
        "arg_pe": math.atan2(ey, ex) if e > 1e-10 else math.atan2(ry, rx),
    }


def body_elements(body, primary):
    if primary is None:
        return None
    mu = G * (primary.mass + body.mass)
    return elements(body.pos - primary.pos, body.vel - primary.vel, mu)


def circular_speed(mu, r):
    return math.sqrt(mu / r) if r > 0 and mu > 0 else 0.0


def classify(el, primary_radius):
    """'BOUND', 'ESCAPE' or 'IMPACT' for a set of elements."""
    if el is None:
        return "UNKNOWN"
    falls_in = el["rp"] < primary_radius
    if falls_in and (el["eps"] < 0 or el["rv"] < 0):
        return "IMPACT"
    return "BOUND" if el["eps"] < 0 else "ESCAPE"


def conic_points(el, center, n=240, r_max=None):
    """World-space points along the Kepler orbit, centred on the primary's position."""
    if el is None or el["p"] <= 0:
        return []

    p, e, w = el["p"], el["e"], el["arg_pe"]

    if e < 1.0:
        lo, hi = -math.pi, math.pi
    else:
        nu_inf = math.acos(-1.0 / e)
        lim = nu_inf * 0.999
        if r_max is not None and r_max > el["rp"]:
            c = (p / r_max - 1.0) / e
            lim = min(lim, math.acos(max(-1.0, min(1.0, c))))
        lo, hi = -lim, lim

    pts = []
    cx, cy = center.x, center.y
    for k in range(n + 1):
        nu = lo + (hi - lo) * k / n
        denom = 1.0 + e * math.cos(nu)
        if denom <= 1e-12:
            continue
        r = p / denom
        ang = w + nu
        pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
    return pts
