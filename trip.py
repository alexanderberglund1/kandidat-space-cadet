"""The trip in words: what happens along a path, and when. No drawing in here."""

from collections import namedtuple

from units import fmt_duration_words, km, the

# kind: burn, leave, half, enter, goal or warn. num: burn number in the current plan, else None.
Event = namedtuple("Event", "t kind title note num", defaults=(None,))

FLYBY = 5e8  # m, close enough to count as flying past


def _leaves(path, i, t0, t1):
    """When the path crosses out of body i's sphere of influence between t0 and t1, or None."""
    def outside(k):
        rel, _ = path.eph.relative(path.states[k], i)
        return rel.length() > path.eph.soi[i]

    lo, hi = path.index(t0), path.index(t1)
    if outside(lo) or not outside(hi):
        return None
    while hi - lo > 1:
        mid = (lo + hi) // 2
        lo, hi = (lo, mid) if outside(mid) else (mid, hi)
    return path.times[hi]


def trip_events(path, burns, nodes, home, stopping, now, past=()):
    """Everything that happens from `now` on, after the events in `past`, in time order.

    `home` is the index of the body the trip starts from. Returns only `past` if there is no trip yet.
    """
    eph, i = path.eph, path.target
    past = [e._replace(num=None) for e in past if e.t <= now and e.kind not in ("goal", "warn")]
    if i is None:
        return past
    name = the(eph.bodies[i])
    caught = path.captured_at(now)
    dist, meet = path.closest(now)
    if caught is not None:
        meet = caught
    reached = dist < (eph.soi[i] if stopping else FLYBY)
    if not burns and not past and not reached:
        return past

    out = []
    for k, (b, n) in enumerate(zip(burns, nodes)):
        there = eph.primary(*path.state_at(b.t_start)[:3]) == i
        if there:
            title = "brake into orbit" if n.forward < 0 else f"change your orbit at {name}"
        elif k == 0 and not any(e.kind == "burn" for e in past):
            title = f"set course for {name}" if reached else "leave your orbit"
        else:
            title = "adjust your course"
        sideways = abs(n.outward) > abs(n.forward)
        how = "push sideways" if sideways else "speed up" if n.forward >= 0 else "slow down"
        out.append(Event(b.t_start, "burn", title, f"{how} by {n.dv:,.0f} m/s".replace(",", " "), k + 1))

    t = _leaves(path, home, now, meet)
    if t is not None:
        out.append(Event(t, "leave", f"Leave {the(eph.bodies[home])}'s gravity", "the Sun steers you now"))
    if reached:
        burned = [e.t for e in past + out if e.kind == "burn"]
        if burned:
            out.append(Event((min(burned) + meet) / 2, "half", "Halfway in time", "engine off, nothing to do"))
        t = path.arrival(now)
        if t is not None and t < meet:
            out.append(Event(t, "enter", f"Enter {name}'s gravity", "it pulls you in from here"))

    if path.impact is not None:
        out.append(Event(path.times[-1], "warn", f"Crash into {the(eph.bodies[path.impact])}", "change the plan"))
    elif not reached:
        out.append(Event(meet, "warn", f"Miss {name} by {km(dist)}", "press Suggest to fix it"))
    elif not stopping:
        out.append(Event(meet, "goal", f"Fly past {name}", f"{km(max(0.0, dist - eph.radii[i]))} up, no braking"))
    elif caught is not None:
        el = eph.elements(path.end, i)
        r = eph.radii[i]
        when = max([meet, now] + [b.t_end for b in burns])
        out.append(Event(when, "goal", f"In orbit around {name}", f"{km(el['rp'] - r)} to {km(el['ra'] - r)} up"))
    else:
        out.append(Event(meet, "warn", f"Fly straight past {name}", "no braking planned yet"))

    # Keep only what is still ahead, and don't repeat what has already happened.
    had = {e.kind for e in past} - {"burn"}
    out = [e for e in out if e.kind not in had and (e.t > now or e.kind in ("burn", "goal", "warn"))]
    return past + sorted(out, key=lambda e: e.t)


def share(events, t):
    """How far into the trip time t is, 0 to 1. The trip starts at its first event and ends at its last."""
    t0, t1 = events[0].t, events[-1].t
    return min(1.0, max(0.0, (t - t0) / (t1 - t0))) if t1 > t0 else 0.0


def when(event, now):
    return "done" if event.t <= now else f"in {fmt_duration_words(event.t - now)}"
