"""Sun geometry, path MUF scaling and band-status rules. Standard library only."""
import math
from datetime import timedelta

R_EARTH = 6371.0

# name, centre frequency (MHz), WSPR band code
BANDS = [
    ("160 m", 1.90, 1), ("80 m", 3.60, 3), ("60 m", 5.35, 5), ("40 m", 7.15, 7),
    ("30 m", 10.12, 10), ("20 m", 14.15, 14), ("17 m", 18.10, 18), ("15 m", 21.20, 21),
    ("12 m", 24.90, 24), ("10 m", 28.50, 28), ("6 m", 50.10, 50),
]

# distance classes: key, label, representative ground distance (km), WSPR key
CLASSES = [
    ("nvis", "In-state / NVIS", "0–300 mi", 250, "nvis"),
    ("reg", "Regional", "300–800 mi", 900, "reg"),
    ("long", "Long haul", "800+ mi", 2500, "long"),
]

OPEN, MARGINAL, CLOSED = "open", "marginal", "closed"


def sun_elevation(dt, lat, lon):
    """Solar elevation in degrees (NOAA low-precision algorithm, ~0.1 deg)."""
    n = dt.timestamp() / 86400.0 + 2440587.5 - 2451545.0
    L = (280.460 + 0.9856474 * n) % 360
    g = math.radians((357.528 + 0.9856003 * n) % 360)
    lam = math.radians(L + 1.915 * math.sin(g) + 0.020 * math.sin(2 * g))
    eps = math.radians(23.439 - 0.0000004 * n)
    ra = math.atan2(math.cos(eps) * math.sin(lam), math.cos(lam))
    dec = math.asin(math.sin(eps) * math.sin(lam))
    gmst = (18.697374558 + 24.06570982441908 * n) % 24
    ha = math.radians(gmst * 15 + lon) - ra
    la = math.radians(lat)
    s = math.sin(la) * math.sin(dec) + math.cos(la) * math.cos(dec) * math.cos(ha)
    return math.degrees(math.asin(max(-1, min(1, s))))


def in_gray_line(lat, lon, dt):
    """True while the terminator is over the point: civil twilight (-6 deg) up to ~30 min after sunrise (+4 deg), and the mirror at dusk."""
    return -6.0 <= sun_elevation(dt, lat, lon) <= 4.0


def sun_events(lat, lon, start, hours=30):
    """Next sunrise/sunset (-0.833 deg) and civil dawn/dusk (-6 deg) after `start`."""
    out = {}
    prev = sun_elevation(start, lat, lon)
    t = start
    for _ in range(int(hours * 60)):
        t2 = t + timedelta(minutes=1)
        e = sun_elevation(t2, lat, lon)
        for thr, up, down in ((-0.833, "sunrise", "sunset"), (-6.0, "dawn", "dusk")):
            if prev < thr <= e and up not in out:
                out[up] = t2
            if prev >= thr > e and down not in out:
                out[down] = t2
        prev, t = e, t2
    return out


def gc_distance(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    c = math.sin(p1) * math.sin(p2) + math.cos(p1) * math.cos(p2) * math.cos(dl)
    return R_EARTH * math.acos(max(-1, min(1, c)))


def midpoint(lat1, lon1, lat2, lon2):
    p1, p2, l1 = math.radians(lat1), math.radians(lat2), math.radians(lon1)
    dl = math.radians(lon2 - lon1)
    bx = math.cos(p2) * math.cos(dl)
    by = math.cos(p2) * math.sin(dl)
    p3 = math.atan2(math.sin(p1) + math.sin(p2), math.sqrt((math.cos(p1) + bx) ** 2 + by ** 2))
    l3 = l1 + math.atan2(by, math.cos(p1) + bx)
    return math.degrees(p3), math.degrees(l3)


def secant(d_km, h_km):
    """Secant of the angle of incidence at the layer for a single hop of length d (curved Earth)."""
    h = max(150.0, h_km)
    theta_max = math.acos(R_EARTH / (R_EARTH + h))
    theta = min(d_km / (2 * R_EARTH), 0.95 * theta_max)
    delta = math.atan2(math.cos(theta) - R_EARTH / (R_EARTH + h), math.sin(theta))
    s = R_EARTH * math.cos(delta) / (R_EARTH + h)
    return 1.0 / math.sqrt(max(1e-6, 1 - s * s))


def path_muf(fof2, muf3000, hmf2, d_km):
    """Scale a measured foF2 / MUF(3000) to a path of length d.

    Uses the measured M(3000) factor and the geometric secant law, interpolated
    so MUF(0) = foF2 (vertical) and MUF(3000) = the measured value. Paths longer
    than one hop use the one-hop maximum (each hop sees the same layer).
    """
    if fof2 is None:
        return None
    h = hmf2 or 300.0
    m = (muf3000 / fof2) if muf3000 else 1490.0 / (h + 176.0)
    s_d, s_3 = secant(d_km, h), secant(3000, h)
    return fof2 * (1 + (m - 1) * (s_d - 1) / (s_3 - 1))


def band_status(f, muf, sun_el, haf=0.0, kp=0.0, cls="reg"):
    """Return (status, reason) for one band on one path class."""
    if muf is None:
        return None, "no ionosonde data"
    if f > muf:
        return CLOSED, "above MUF" if cls != "nvis" else "skips over in-state"
    if haf and f <= haf:
        return CLOSED, "absorbed (flare/proton)"
    if sun_el > -3 and f < 2.5:
        return CLOSED, "daytime absorption"
    status, why = OPEN, ""
    if haf and f <= 1.5 * haf:
        status, why = MARGINAL, "extra absorption"
    elif sun_el > 25 and f < 4.0 and cls != "nvis":
        status, why = MARGINAL, "midday absorption"
    elif sun_el > 35 and f < 4.0:
        status, why = MARGINAL, "weak at midday"
    elif f > 0.85 * muf:
        status, why = MARGINAL, "near MUF, spotty"
    if kp >= 5 and f > 0.7 * muf and status == OPEN:
        status, why = MARGINAL, "storm fading"
    return status, why
