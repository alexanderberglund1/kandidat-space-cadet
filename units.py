"""Physical constants and formatting helpers.

The simulation runs in SI units throughout: metres, seconds, kilograms.
Everything here is about presenting those numbers to a human.
"""

G = 6.67430e-11          # m^3 kg^-1 s^-2 (CODATA 2018)
AU = 1.495978707e11      # m (IAU 2012, exact)

MINUTE = 60.0
HOUR = 3600.0
DAY = 86400.0
YEAR = 365.25 * DAY      # Julian year

M_SUN = 1.98847e30       # kg
R_SUN = 6.957e8          # m
M_EARTH = 5.9722e24      # kg
R_EARTH = 6.371e6        # m


def _num(x, digits=3, trim=False):
    """Format with a sensible number of significant digits and no exponent for normal ranges."""
    ax = abs(x)
    if ax == 0:
        return "0"
    if ax >= 1e6 or ax < 1e-2:
        return f"{x:.{digits - 1}e}"
    if ax >= 10 ** digits:
        return f"{x:,.0f}".replace(",", " ")
    return f"{x:.{digits}g}" if trim else f"{x:#.{digits}g}".rstrip(".")


def fmt_distance(m, trim=False):
    """trim=True drops padding zeros, for round values like scale bars."""
    if m is None:
        return "N/A"
    am = abs(m)
    if am >= 0.01 * AU:
        return f"{_num(m / AU, 4, trim)} AU"
    if am >= 1e3:
        return f"{_num(m / 1e3, 3, trim)} km"
    return f"{_num(m, 3, trim)} m"


def fmt_speed(v):
    if v is None:
        return "N/A"
    if abs(v) >= 1e3:
        return f"{_num(v / 1e3)} km/s"
    return f"{_num(v)} m/s"


def fmt_kmh(v):
    """Everyday units, to compare with a car or a plane."""
    return f"{float(f'{v * 3.6:.3g}'):,.0f} km/h".replace(",", " ")


def fmt_accel(a):
    if a is None:
        return "N/A"
    return f"{_num(a)} m/s²"


def fmt_time(s):
    """Duration, choosing the most readable unit."""
    if s is None:
        return "N/A"
    a = abs(s)
    if a >= YEAR:
        return f"{_num(s / YEAR)} yr"
    if a >= DAY:
        return f"{_num(s / DAY)} d"
    if a >= HOUR:
        return f"{_num(s / HOUR)} h"
    if a >= MINUTE:
        return f"{_num(s / MINUTE)} min"
    return f"{_num(s)} s"


_SI_PREFIXES = [
    (1e24, "Y"), (1e21, "Z"), (1e18, "E"), (1e15, "P"), (1e12, "T"),
    (1e9, "G"), (1e6, "M"), (1e3, "k"),
]


def fmt_si(x, unit):
    """Value with an SI prefix, falling back to scientific notation beyond yotta."""
    if x is None:
        return "N/A"
    ax = abs(x)
    if ax >= 1e27:
        return f"{x:.3e} {unit}"
    for scale, prefix in _SI_PREFIXES:
        if ax >= scale:
            return f"{x / scale:.3f} {prefix}{unit}"
    return f"{x:.3f} {unit}"


def fmt_warp(w):
    if w >= 1e4:
        return f"{w:.0e}".replace("e+0", "e").replace("e+", "e")
    return f"{w:g}"


# -- plain-language versions, for the default (non-detailed) UI ---------------

def fmt_duration_words(s):
    if s is None:
        return "—"
    a = abs(s)
    for size, one, many in ((YEAR, "year", "years"), (DAY, "day", "days"), (HOUR, "hour", "hours"),
                            (MINUTE, "minute", "minutes"), (1.0, "second", "seconds")):
        if a >= size or size == 1.0:
            v = s / size
            num = _num(v, 3, trim=True)
            return f"{num} {one if num == '1' else many}"


def the(body):
    return f"the {body.name}" if body.name in ("Sun", "Moon") else body.name


def km(m):
    """Distances people compare with each other, always in km."""
    k = m / 1e3
    if k >= 1e6:
        return f"{k / 1e6:.1f} million km"
    return f"{k:,.0f} km".replace(",", " ")


def fmt_distance_words(m):
    if m is None:
        return "—"
    if abs(m) >= 0.01 * AU:
        mkm = m / 1e9
        mkm_txt = f"{_num(mkm, 3, trim=True)} million km" if mkm < 1000 else f"{_num(mkm / 1000, 3, trim=True)} billion km"
        return f"{_num(m / AU, 3, trim=True)} AU  ({mkm_txt})"
    return fmt_distance(m, trim=True)


def fmt_mass_words(kg):
    if kg >= 0.01 * M_SUN:
        return f"{_num(kg / M_SUN, 3, trim=True)} × the Sun"
    if kg >= 1e-4 * M_EARTH:
        return f"{_num(kg / M_EARTH, 3, trim=True)} × Earth"
    if kg < 1e6:
        return f"{kg:,.0f} kg".replace(",", " ")
    return f"{kg:.3g} kg"


def describe_eccentricity(e):
    if e < 0.02:
        return "Nearly circular"
    if e < 0.1:
        return "Slightly oval"
    if e < 0.4:
        return "Oval"
    if e < 0.8:
        return "Very stretched"
    if e < 1.0:
        return "Extremely stretched"
    return "Open path (not a loop)"
