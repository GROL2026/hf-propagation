"""VOACAP active prediction for a region: NVIS city-pair reliability, net planner and coverage maps.

"Active" means VOACAP is re-run every hour and adjusted to what the region's ionosonde measured
(or, when no ionosonde near the region has a fresh reading, the NOAA GloTEC backup - see glotec.py),
instead of using VOACAP's monthly-average ionosphere:
  * the starting sunspot number comes from today's 10.7 cm solar flux, and
  * for every hour, VOACAP's foF2 is multiplied (FPROB card) so its predicted MUF matches the
    ionosonde's 3-day median for that hour, worked out for a 400 km and a 3000 km path and blended
    by path length; the latest reading nudges the next few hours.

Needs voacapl (the Linux port of VOACAP) - see .github/workflows/report.yml. Without it, run() returns
None and the page says the prediction is unavailable. Standard library only.
"""
import math
import os
import shutil
import statistics
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta, timezone
from zoneinfo import ZoneInfo

import physics as P
import sources as S

# Regions with the active prediction page, and their net times (local hours).
# A region without "nets" gets the page without net cards.
ENABLED = {
    1: {},
    2: {},
    3: {},
    4: {},
    5: {"nets": ("America/New_York", [8, 20])},
    6: {},
    7: {},
    8: {},
    9: {},
    10: {},
}

ITSHFBC = os.path.expanduser("~/itshfbc")
ANT = "default/nvis25ft.voa"
ANT_HEIGHTS = {15: 4.57, 25: 7.62, 40: 12.19}     # "My station" antenna heights (ft -> m); 25 ft is the standard station
ANT_TEMPLATE = """NVIS dipole {ft}ft:Half-wave horizontal dipole at {m:.1f} m ({ft} ft), resonant at each frequency
 8     8 parameters
  0.00  [ 1] Max Gain dBi..:
  23    [ 2] Antenna Type..:
  13    [ 3] Dielectric....:
.00500  [ 4] Conductivity..:
 5.000  [ 5] Operating Freq:
  -.50  [ 6] Antenna Length:
{m:6.2f}  [ 7] Antenna Height:
   0.0  [ 8] Gain ab dipole:
"""


def ant_name(ft):
    return f"default/nvis{ft}ft.voa"


# Scorecard: WSPR band code -> (label, VOACAP frequency used for it)
SCORE_BANDS = [(1, "160 m", 2.0), (3, "80 m", 3.5), (5, "60 m", 5.5), (7, "40 m", 7.0), (10, "30 m", 10.0), (14, "20 m", 14.0)]
WSPR_RSN = 20.0   # dB-Hz at our 100 W: a ~5 W WSPR signal decoded at -28 dB in 2.5 kHz
FREQS = [2.0, 2.5, 3.0, 3.5, 4.0, 4.5, 5.0, 5.5, 6.0, 6.5, 7.0, 7.5, 8.0, 9.0, 10.0, 11.0, 12.0, 14.0, 16.0]
MAP_FREQS = [3.5, 5.0, 7.0]
POWER_KW = 0.1          # 100 W; the page rescales SNR for other powers
NOISE = 145.0           # residential man-made noise, -145 dBW/Hz at 3 MHz
GRID_STEP = 0.75        # coverage-map grid (degrees)


def voacapl():
    for p in (os.environ.get("VOACAPL"), shutil.which("voacapl"), os.path.expanduser("~/voacapl/bin/voacapl"),
              "/opt/voacapl/bin/voacapl"):
        if p and os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    return None


def ready():
    exe = voacapl()
    if not exe or not os.path.isdir(os.path.join(ITSHFBC, "antennas", "default")):
        return None
    for ft, m in ANT_HEIGHTS.items():
        path = os.path.join(ITSHFBC, "antennas", ant_name(ft))
        text = ANT_TEMPLATE.format(ft=ft, m=m)
        if not os.path.exists(path) or open(path).read() != text:
            with open(path, "w") as f:
                f.write(text)
    return exe


# ------------------------------------------------------------------ VOACAP input / output

def _ll(lat, lon):
    return f"{abs(lat):5.2f}{'N' if lat >= 0 else 'S'}   {abs(lon):6.2f}{'W' if lon < 0 else 'E'}"


def deck(tx, rx, month, year, freqs, hours, ssn, f2, rsn=48.0, tx_ant=ANT):
    """voacapx.dat for one circuit: one EXECUTE per UT hour, each with its own foF2 factor (FPROB).
    VOACAP cards are fixed-width Fortran fields, so the spacing below matters."""
    fl = "".join(f"{f:5.2f}" for f in freqs) + " 0.00" * (11 - len(freqs))
    out = ["LINEMAX     999       number of lines-per-page", "COEFFS    CCIR",
           f"MONTH      {year}{month:5.2f}",
           f"LABEL     {tx[0][:20]:<20}{rx[0][:20]}",
           f"CIRCUIT   {_ll(tx[1], tx[2])}    {_ll(rx[1], rx[2])}  S     0",
           f"SYSTEM     1.00{NOISE:4.0f}. 0.10  90.{rsn:5.1f} 3.00 0.10",
           f"ANTENNA       1    1    2   30     0.000[{tx_ant:<21}]  0.0 {POWER_KW:9.4f}",
           f"ANTENNA       2    2    2   30     0.000[{ANT:<21}]  0.0    0.0000",
           f"FREQUENCY  {fl}", "METHOD       30    0"]
    for h in hours:
        vh = h if h else 24
        out += [f"FPROB      1.00 1.00{f2.get(h, 1.0):5.2f} 0.00", f"TIME       {vh:4d} {vh:4d}    1    1",
                f"SUNSPOT   {max(0.0, ssn):4.0f}.", "EXECUTE"]
    out.append("QUIT")
    return "\n".join(out) + "\n"


def run_deck(exe, text):
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "voacapx.dat"), "w") as f:
            f.write(text)
        subprocess.run([exe, f"--run-dir={d}", ITSHFBC], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=60, check=False)
        try:
            out = open(os.path.join(d, "voacapx.out")).read()
        except OSError:
            return []
    return parse(out)


def parse(text):
    """voacapx.out -> [{hour, muf, freqs, rows{name: [values per frequency]}}]."""
    blocks, lines, i = [], text.splitlines(), 0
    while i < len(lines):
        l = lines[i]
        if l.rstrip().endswith("FREQ") and len(l.split()) > 3:
            nums = l.split()[:-1]
            try:
                hour, muf = float(nums[0]), float(nums[1])
                freqs = [float(x) for x in nums[2:]]
            except ValueError:
                i += 1
                continue
            n = len([f for f in freqs if f > 0])
            b = {"hour": int(round(hour)) % 24, "muf": muf, "freqs": freqs[:n], "rows": {}}
            j = i + 1
            while j < len(lines) and lines[j].strip():
                row = lines[j].rstrip()
                name = row[66:].strip() if len(row) > 66 else ""
                if name:
                    b["rows"][name] = row[:66].split()[1:1 + n]
                j += 1
            blocks.append(b)
            i = j
        else:
            i += 1
    return blocks


def _pct(x):
    try:
        return round(100 * float(x))
    except (TypeError, ValueError):
        return 0


def _num(x):
    try:
        return round(float(x))
    except (TypeError, ValueError):
        return None


# ------------------------------------------------------------------ geometry and tuning

def dest(lat, lon, az, d_km):
    R = P.R_EARTH
    p1, l1, a, dr = math.radians(lat), math.radians(lon), math.radians(az), d_km / R
    p2 = math.asin(math.sin(p1) * math.cos(dr) + math.cos(p1) * math.sin(dr) * math.cos(a))
    l2 = l1 + math.atan2(math.sin(a) * math.sin(dr) * math.cos(p1), math.cos(dr) - math.sin(p1) * math.sin(p2))
    return math.degrees(p2), (math.degrees(l2) + 540) % 360 - 180


def km(a, b):
    return P.gc_distance(a[1], a[2], b[1], b[2])


def sfi_to_ssn(sfi):
    """Invert SFI = 63.7 + 0.728 R + 0.00089 R^2."""
    a, b, c = 0.00089, 0.728, 63.7 - sfi
    return max(0.0, (-b + math.sqrt(b * b - 4 * a * c)) / (2 * a))


def tune(exe, station, rows, ssn, now, month, year):
    """Per-UT-hour foF2 factors for 400 km and 3000 km paths, from the ionosonde's 3-day hourly medians."""
    fac = {D: {h: 1.0 for h in range(24)} for D in (400, 3000)}
    ok = [r for r in rows if r.get("foF2") and r.get("MUF(D)") and r["t"] <= now
          and (r.get("cs") is None or r["cs"] >= 50 or r["cs"] in (999, -1)) and not S.false_trace(r)]
    recent = [r for r in ok if now - r["t"] < timedelta(days=3)]
    last = [r for r in ok if now - r["t"] < timedelta(minutes=25)]
    if len(recent) < 100 or not ok or now - ok[-1]["t"] > timedelta(hours=2):
        return fac, None
    info = {"code": station["code"], "name": station["name"], "fof2": ok[-1]["foF2"], "muf3000": ok[-1]["MUF(D)"],
            "obs_time": ok[-1]["t"].isoformat(), "n": len(recent), "by_d": {},
            "backup": str(station["code"]).startswith("GT")}    # NOAA GloTEC (gen/glotec.py), not an ionosonde
    now_h = now.hour
    for D in (400, 3000):
        a, b = dest(station["lat"], station["lon"], 90, D / 2), dest(station["lat"], station["lon"], 270, D / 2)
        model = {bl["hour"]: bl["muf"] for bl in
                 run_deck(exe, deck(("W", *b), ("E", *a), month, year, [3.0], list(range(24)), ssn, {}))}
        if len(model) < 24:
            return {D_: {h: 1.0 for h in range(24)} for D_ in (400, 3000)}, None

        def o(r):
            return r["MUF(D)"] if D == 3000 else P.path_muf(r["foF2"], r["MUF(D)"], r.get("hmF2"), D)
        obs = {}
        for h in range(24):
            v = [o(r) for r in recent if r["t"].hour == h]
            if len(v) >= 3:
                obs[h] = statistics.median(v)
        raw = {h: obs[h] / model[h] for h in obs if model[h]}
        full = {}
        for h in range(24):
            if h in raw:
                full[h] = raw[h]
            else:
                near = [raw[x % 24] for k in range(1, 12) for x in (h - k, h + k) if x % 24 in raw][:2]
                full[h] = statistics.mean(near) if near else 1.0
        base = {h: min(1.6, max(0.4, (full[(h - 1) % 24] + 2 * full[h] + full[(h + 1) % 24]) / 4)) for h in range(24)}
        ratio = 1.0
        if last and model[now_h]:
            ratio = statistics.median(o(r) for r in last) / model[now_h] / base[now_h]
        for k in range(24):                      # today's departure from the 3-day pattern fades over ~4 h
            h = (now_h + k) % 24
            fac[D][h] = min(1.6, max(0.4, base[h] * ratio ** math.exp(-k / 4.0)))
        info["by_d"][str(D)] = {"obs": {str(h): round(v, 2) for h, v in obs.items()},
                                "model": {str(h): round(model[h], 2) for h in range(24)},
                                "tuned": {str(h): round(model[h] * fac[D][h], 2) for h in range(24)}}
    info["fof2_obs"] = {str(h): round(statistics.median([r["foF2"] for r in recent if r["t"].hour == h]), 2)
                        for h in range(24) if len([r for r in recent if r["t"].hour == h]) >= 3}
    return fac, info


def outlines(R, geojson_path):
    """Simplified state outlines around the region for the coverage map (PublicaMundi us-states.json)."""
    import json
    la0, la1, lo0, lo1 = R["boxes"][0]
    try:
        gj = json.load(open(geojson_path))
    except (OSError, ValueError):
        return []
    import regions as RG
    mine = {RG.STATE_NAMES[s] for s in R["states"]}
    out = []
    for f in gj.get("features", []):
        name = f["properties"].get("name")
        g = f.get("geometry") or {}
        polys = g.get("coordinates", []) if g.get("type") == "MultiPolygon" else [g.get("coordinates", [])]
        rings = []
        for p in polys:
            ring = p[0] if p else []
            if not any(lo0 - 3 <= x <= lo1 + 3 and la0 - 2 <= y <= la1 + 2 for x, y in ring):
                continue
            pts, last = [], None
            for x, y in ring:
                q = [round(x, 2), round(y, 2)]
                if last is None or abs(q[0] - last[0]) + abs(q[1] - last[1]) > 0.06:
                    pts.append(q)
                    last = q
            if len(pts) > 3:
                rings.append(pts)
        if rings:
            out.append({"n": name, "hl": name in mine, "rings": rings})
    return out


def _in_boxes(lat, lon, boxes):
    return any(b[0] <= lat <= b[1] and b[2] <= lon <= b[3] for b in boxes)


def _home(p, R):
    """An NVIS city of this region: in one of its states and on its mainland map (first box).
    Island and Alaska cities, and cities of other regions, become long-haul paths from the hub."""
    st = p[0].rsplit(", ", 1)[-1]
    return st in R["states"] and _in_boxes(p[1], p[2], R["boxes"][:1])


def net_hours(R, now):
    tzname, hrs = R.get("nets", ("America/New_York", []))
    loc = now.astimezone(ZoneInfo(tzname))
    out = []
    for hh in hrs:
        t = loc.replace(hour=hh, minute=0, second=0, microsecond=0)
        if t < loc:
            t += timedelta(days=1)
        out.append(t)
    return [t.astimezone(timezone.utc).hour for t in sorted(out)]   # soonest net first


# ------------------------------------------------------------------ the region run

def run(R, station, rows, sfi, haf, now):
    """Return the page payload (dict) or None when VOACAP is not installed."""
    exe = ready()
    if not exe or not sfi:
        return None
    month, year = now.month, now.year
    ssn = round(sfi_to_ssn(sfi))
    fac, info = tune(exe, station, rows, ssn, now, month, year)

    def f2_for(d_km):
        w = min(1.0, max(0.0, (math.log(max(d_km, 1)) - math.log(400)) / (math.log(3000) - math.log(400))))
        return {h: fac[400][h] ** (1 - w) * fac[3000][h] ** w for h in range(24)}

    hub = R["hub"]
    cities = [hub] + [p for p in R["paths"] if _home(p, R)]
    longs = [p for p in R["paths"] if not _home(p, R)]
    circuits = [(a, b, "region") for i, a in enumerate(cities) for b in cities[i + 1:]] + [(hub, b, "long") for b in longs]
    hours = list(range(24))

    def run_circuit(c):
        tx, rx, kind = c
        f2 = f2_for(km(tx, rx))
        res = {h: {"muf": None, "s": [], "l": [], "u": [], "m": []} for h in hours}
        for chunk in (FREQS[:11], FREQS[11:]):
            for bl in run_deck(exe, deck(tx, rx, month, year, chunk, hours, ssn, f2)):
                r = bl["rows"]
                res[bl["hour"]]["muf"] = bl["muf"]
                for k in range(len(bl["freqs"])):
                    res[bl["hour"]]["s"].append(_num(r["SNR"][k]))
                    res[bl["hour"]]["l"].append(_num(r["SNR LW"][k]))
                    res[bl["hour"]]["u"].append(_num(r["SNR UP"][k]))
                    res[bl["hour"]]["m"].append(_pct(r["MUFday"][k]))
        if any(len(res[h]["s"]) != len(FREQS) for h in hours):
            return None
        return {"tx": tx[0], "rx": rx[0], "kind": kind, "km": round(km(tx, rx)),
                "muf": [res[h]["muf"] for h in hours], "s": [res[h]["s"] for h in hours],
                "l": [res[h]["l"] for h in hours], "u": [res[h]["u"] for h in hours],
                "m": [res[h]["m"] for h in hours]}

    with ThreadPoolExecutor(8) as ex:
        circ = [c for c in ex.map(run_circuit, circuits) if c]
    if len(circ) < len(circuits) * 0.8:
        return None
    by_name = {(a[0], b[0]): (a, b) for a, b, _k in circuits}

    def height_delta(job):
        c, ft = job
        tx, rx = by_name[(c["tx"], c["rx"])]
        f2 = f2_for(c["km"])
        s = {h: [] for h in hours}
        for chunk in (FREQS[:11], FREQS[11:]):
            for bl in run_deck(exe, deck(tx, rx, month, year, chunk, hours, ssn, f2, tx_ant=ant_name(ft))):
                s[bl["hour"]] += [_num(x) for x in bl["rows"]["SNR"]]
        if any(len(s[h]) != len(FREQS) for h in hours):
            return None
        return [[(None if a is None or b is None else a - b) for a, b in zip(s[h], c["s"][h])] for h in hours]

    # "My station": the same paths with a 15 ft or 40 ft dipole at the transmitting end (SNR change vs 25 ft)
    for ft in (15, 40):
        with ThreadPoolExecutor(8) as ex:
            deltas = list(ex.map(height_delta, [(c, ft) for c in circ]))
        for c, d in zip(circ, deltas):
            c[f"d{ft}"] = d

    # Scorecard: this hour's chance each band is open on regional paths, active (tuned) and standard VOACAP
    now_h = now.hour
    sf = [f for _b, _l, f in SCORE_BANDS]
    fi = [FREQS.index(f) for f in sf]
    reg = [c for c in circ if c["kind"] == "region" and 100 <= c["km"] <= 1300]

    def std_now(c):
        tx, rx = by_name[(c["tx"], c["rx"])]
        bl = run_deck(exe, deck(tx, rx, month, year, sf, [now_h], ssn, {}))
        if not bl:
            return None
        r = bl[0]["rows"]
        return [(_num(r["SNR"][k]), _num(r["SNR LW"][k]), _num(r["SNR UP"][k]), _pct(r["MUFday"][k])) for k in range(len(sf))]

    with ThreadPoolExecutor(8) as ex:
        std = list(ex.map(std_now, reg))

    def frac_open(vals):
        ok = [v for v in vals if v is not None]
        return round(sum(1 for s_, l_, u_, m_ in ok if m_ >= 50 and rel(s_, l_, u_, WSPR_RSN) >= 0.5) / len(ok), 2) if ok else None
    score_now = {"hour": now.strftime("%Y-%m-%dT%H"), "bands": []}
    for k, (code, label, f) in enumerate(SCORE_BANDS):
        act = frac_open([(c["s"][now_h][fi[k]], c["l"][now_h][fi[k]], c["u"][now_h][fi[k]], c["m"][now_h][fi[k]]) for c in reg])
        stdv = frac_open([s_[k] if s_ else None for s_ in std])
        score_now["bands"].append({"code": code, "band": label, "active": act, "standard": stdv})

    nets = net_hours(R, now)
    map_hours = sorted({now.hour, *nets})
    la0, la1, lo0, lo1 = R["boxes"][0]
    lats = [round(la0 + GRID_STEP * i, 3) for i in range(int((la1 - la0) / GRID_STEP) + 1)]
    lons = [round(lo0 + GRID_STEP * j, 3) for j in range(int((lo1 - lo0) / GRID_STEP) + 1)]
    pts = [(la, lo) for la in lats for lo in lons]

    def run_map(job):
        tx, (la, lo) = job
        d = km(tx, ("", la, lo))
        if d < 30:
            return None
        out = {}
        for bl in run_deck(exe, deck(tx, ("P", la, lo), month, year, MAP_FREQS, map_hours, ssn, f2_for(d))):
            r = bl["rows"]
            out[str(bl["hour"])] = ([_num(x) for x in r["SNR"]] + [_num(x) for x in r["SNR LW"]] + [_num(x) for x in r["SNR UP"]]
                                    + [_pct(x) for x in r["MUFday"]])
        return out or None

    jobs = [(tx, p) for tx in cities for p in pts]
    with ThreadPoolExecutor(8) as ex:
        res = list(ex.map(run_map, jobs))
    maps = {}
    for (tx, _p), r in zip(jobs, res):
        maps.setdefault(tx[0], []).append(r)

    return {"generated": now.isoformat(), "region": R["id"], "tz": R["tz"], "month": month, "year": year, "sfi": sfi, "ssn": ssn, "haf": haf,
            "power_kw": POWER_KW, "freqs": FREQS, "mapF": MAP_FREQS, "mapH": map_hours, "netH": nets,
            "nowH": now.hour, "tune": info, "fac400": [round(fac[400][h], 3) for h in hours],
            "fac3000": [round(fac[3000][h], 3) for h in hours], "cities": [c[0] for c in cities],
            "ll": {c[0]: [c[1], c[2]] for c in cities + longs}, "circ": circ,
            "grid": {"lats": lats, "lons": lons}, "maps": maps, "heights": sorted(ANT_HEIGHTS), "scoreNow": score_now}


# ------------------------------------------------------------------ summary used on the region page

RSN = {"voice": 48.0, "data": 40.0}
RANGES = [(2, 3), (3, 4), (4, 5), (5, 6), (6, 7), (7, 8), (8, 10), (10, 12), (12, 16)]


def rel(s, lw, up, req):
    """VOACAP's reliability from median SNR and its lower/upper decile spreads (same as the page script)."""
    if s is None:
        return 0.0
    phi = lambda z: 0.5 * (1 + math.erf(z / math.sqrt(2)))  # noqa: E731
    if req <= s:
        return phi((s - req) / max(0.5, (lw or 0) / 1.28155))
    return 1 - phi((req - s) / max(0.5, (up or 0) / 1.28155))


def net_best(data, h, mode="voice", good=0.8):
    """Best range for one frequency serving the most in-region pairs at hour h: (range, count, freq, total)."""
    reg = [c for c in data["circ"] if c["kind"] == "region"]
    F = data["freqs"]
    # a frequency counts for a pair only at or below that path's MUF on most days (MUFday >= 50%):
    # VOACAP tends to be optimistic just above the MUF, and a net should not be planned there
    per_f = [sum(1 for c in reg if c["m"][h][i] >= 50 and rel(c["s"][h][i], c["l"][h][i], c["u"][h][i], RSN[mode]) >= good)
             for i in range(len(F))]
    best = None
    for lo, hi in RANGES:
        idx = [i for i, f in enumerate(F) if lo <= f < hi or (hi == 16 and f == 16)]
        if not idx:
            continue
        i = max(idx, key=lambda k: (per_f[k], -k))
        if best is None or per_f[i] > best[1]:
            best = ((lo, hi), per_f[i], F[i], len(reg))
    return best


def summary(data):
    if not data:
        return None
    now = net_best(data, data["nowH"])
    nets = [(h, net_best(data, h)) for h in data["netH"]]
    return {"now": now, "nets": nets, "tuned": bool(data.get("tune")),
            "dev": round((data["fac400"][data["nowH"]] - 1) * 100) if data.get("tune") else None}


# ------------------------------------------------------------------ scorecard (VOACAP vs WSPR), kept in data/nvis-score.json

def score_record(hist, region, score_now, wspr, keep_days=7):
    """Add this hour's prediction-vs-WSPR result for one region. A band is predicted open when at least half the
    region's 100-1300 km city pairs would carry a WSPR-level signal; it was heard open when WSPR logged 3+ spots from
    2+ stations on 100-1300 km paths touching the region, and heard closed when it logged none on those paths while
    the band was active on longer ones. Hours with too little WSPR activity to tell are skipped."""
    if not score_now or wspr is None:
        return hist
    rows = hist.setdefault("rows", {})
    out = []
    for b in score_now["bands"]:
        w = wspr.get(b["code"], {})
        spots = w.get("nvis", 0) + w.get("reg", 0)
        stations = w.get("nvis_tx", 0) + w.get("reg_tx", 0)
        if spots >= 3 and stations >= 2:
            heard = 1
        elif spots == 0 and w.get("long", 0) > 0:
            heard = 0
        else:
            heard = None
        pa = None if b["active"] is None else int(b["active"] >= 0.5)
        ps = None if b["standard"] is None else int(b["standard"] >= 0.5)
        out.append([pa, ps, heard])
    rows.setdefault(score_now["hour"], {})[str(region)] = out
    cutoff = sorted(rows)[-24 * keep_days:]
    hist["rows"] = {k: rows[k] for k in cutoff}
    return hist


def score_summary(hist, region):
    """Per band, over the stored hours for one region: when VOACAP said the band was open on regional paths,
    how often WSPR heard it open (active prediction, and standard VOACAP for comparison). Openings WSPR caught
    while VOACAP said closed are counted separately: WSPR decodes 28 dB below the noise, far weaker than any
    voice or data circuit needs."""
    keys = [k for k, v in sorted(hist.get("rows", {}).items()) if str(region) in v]
    rows = [hist["rows"][k][str(region)] for k in keys]
    bands = []
    tot = {"open": 0, "hit": 0, "open_std": 0, "hit_std": 0, "extra": 0}
    for k, (_code, label, _f) in enumerate(SCORE_BANDS):
        b = {"band": label, "checked": 0, "open": 0, "hit": 0, "open_std": 0, "hit_std": 0, "extra": 0}
        for r in rows:
            if k >= len(r):
                continue
            pa, ps, heard = r[k]
            if heard is None or pa is None:
                continue
            b["checked"] += 1
            if pa == 1:
                b["open"] += 1
                b["hit"] += heard
            elif heard == 1:
                b["extra"] += 1
            if ps == 1:
                b["open_std"] += 1
                b["hit_std"] += heard
        bands.append(b)
        for key in tot:
            tot[key] += b[key]
    return {"hours": len(rows), "since": keys[0] if keys else None, "bands": bands, **tot}


# ------------------------------------------------------------------ Region 5 channel pick (data/fido.txt)

FIDO_PATH = ("Cleveland, OH", "Minneapolis, MN")      # the circuit the pick is judged on: 100 W, 40 ft dipole
FIDO_AHEAD = 3                                          # hours judged, starting with the current UT hour
FIDO_MIN_REL = 80                                       # a channel must be open at least this % of days in every one of those hours


def _at(arr, freqs, f):
    for i in range(len(freqs) - 1):
        if freqs[i] <= f <= freqs[i + 1]:
            a, b = arr[i], arr[i + 1]
            if a is None or b is None:
                return None
            return a + (b - a) * (f - freqs[i]) / (freqs[i + 1] - freqs[i])
    return None


def fido_pick(nv, channels, now):
    """Best designator on the Cleveland-Minneapolis planner circuit (40 ft antenna) for the next FIDO_AHEAD hours.
    Channels open >= FIDO_MIN_REL% of days in every hour compete on mean SNR; if none qualify, the most reliable wins."""
    circ = next((c for c in (nv or {}).get("circ", []) if {c["tx"], c["rx"]} == set(FIDO_PATH)), None)
    if not circ or "d40" not in circ:
        return None
    freqs, h0 = nv["freqs"], now.astimezone(timezone.utc).hour
    scored = {}
    for d, khz in channels.items():
        rel, snr = [], []
        for h in ((h0 + i) % 24 for i in range(FIDO_AHEAD)):
            m, s, dl = _at(circ["m"][h], freqs, khz / 1000), _at(circ["s"][h], freqs, khz / 1000), _at(circ["d40"][h], freqs, khz / 1000)
            if m is None or s is None:
                return None
            rel.append(m)
            snr.append(s + (dl or 0))
        scored[d] = (min(rel), sum(snr) / len(snr))
    ok = [d for d, (r, _s) in scored.items() if r >= FIDO_MIN_REL]
    return max(ok, key=lambda d: scored[d][1]) if ok else max(scored, key=lambda d: scored[d][0])
