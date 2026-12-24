"""Data collection for the hf.fairclouds.com report.

Every fetcher returns plain Python data and never raises: on failure it returns
None and records the problem in ERRORS, so one dead source never stops a report.
Standard library only.
"""
import hashlib
import json
import os
import tempfile
import threading
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

UA = "hf.fairclouds.com HF propagation report (+https://hf.fairclouds.com)"
ERRORS = []      # [(source, message)]
FETCHED = {}     # source label -> UTC fetch time


def _get(url, timeout=45, tries=2):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(2 + 3 * i)
    raise last


# ------------------------------------------------------------ polite fetching
# Each source is asked no more often than it changes. A source with a TTL is answered from the on-disk copy until the
# TTL runs out; after that the request is conditional (If-None-Match / If-Modified-Since), so an unchanged file costs
# the source almost nothing. The copies live in STATE_DIR (.state/, kept between builds by the workflow's cache).
# A source with a TTL that fails is answered from its copy while that copy is younger than STALE_FACTOR x TTL.
ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
STATE_DIR = os.environ.get("HF_STATE", os.path.join(ROOT_DIR, ".state"))
HTTP_CACHE = os.path.join(STATE_DIR, "http")
STALE_FACTOR = 4
TTL = {                                         # seconds; anything not listed is asked every build
    "SWPC 10.7 cm flux": 3600,                  # three readings a day
    "SWPC 30-day flux": 6 * 3600,
    "SWPC daily solar indices": 3 * 3600,
    "SWPC daily geomagnetic indices": 3 * 3600,
    "SWPC planetary Kp (3-hour)": 20 * 60,      # new value every 3 h (the 1-minute Kp covers the meantime)
    "SWPC X-ray flares (7 day)": 5 * 60,
    "SWPC 3-day forecast": 3600,                # issued twice a day
    "SWPC 27-day outlook": 12 * 3600,           # weekly
    "SWPC flare probabilities": 3600,           # daily
    "SWPC WWV geophysical alert": 30 * 60,      # every 3 h
    "HAMQSL (N0NBH) solar data": 3600,          # N0NBH updates about hourly
    "SPC day 1 convective outlook": 30 * 60,    # a few issues a day
    "SPC day 2 convective outlook": 60 * 60,
    "KC2G station list": 15 * 60,               # volunteer-run; built from the same GIRO feed we read directly
}
FROM_CACHE = {}  # source label -> "ttl" (copy still fresh), "not_modified" (304) or "stale_after_error"
_CACHE_LOCK = threading.Lock()


def _http(url, headers, timeout, tries):
    """(status, body, response headers); a 304 is returned, not raised."""
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, **headers})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, r.read().decode("utf-8", "replace"), dict(r.headers)
        except urllib.error.HTTPError as e:
            if e.code == 304:
                return 304, None, dict(e.headers)
            last = e
            if 400 <= e.code < 500 and e.code not in (408, 429):
                break
        except Exception as e:  # noqa: BLE001
            last = e
        time.sleep(2 + 3 * i)
    raise last


def _cache_paths(url):
    h = hashlib.sha1(url.encode()).hexdigest()
    return os.path.join(HTTP_CACHE, h + ".body"), os.path.join(HTTP_CACHE, h + ".meta.json")


def _cache_read(url):
    bp, mp = _cache_paths(url)
    try:
        meta = json.load(open(mp))
        return open(bp, encoding="utf-8").read(), meta
    except (OSError, ValueError):
        return None, None


def _cache_write(url, body, meta):
    bp, mp = _cache_paths(url)
    try:
        with _CACHE_LOCK:
            os.makedirs(HTTP_CACHE, exist_ok=True)
            if body is not None:
                with open(bp + ".tmp", "w", encoding="utf-8") as f:
                    f.write(body)
                os.replace(bp + ".tmp", bp)
            with open(mp, "w") as f:
                json.dump(meta, f)
    except OSError:
        pass


def fetch(label, url, kind="json", ttl=None, timeout=45, tries=2):
    ttl = TTL.get(label, 0) if ttl is None else ttl
    now = time.time()
    body, meta = _cache_read(url) if ttl else (None, None)
    try:
        if body is not None and now - meta.get("fetched", 0) < ttl:
            FETCHED[label] = datetime.fromtimestamp(meta["fetched"], timezone.utc)
            FROM_CACHE[label] = "ttl"
        else:
            cond = {}
            if body is not None:
                if meta.get("etag"):
                    cond["If-None-Match"] = meta["etag"]
                if meta.get("last_modified"):
                    cond["If-Modified-Since"] = meta["last_modified"]
            status, txt, hdr = _http(url, cond, timeout, tries)
            if status == 304 and body is not None:
                meta["fetched"] = now
                _cache_write(url, None, meta)
                FROM_CACHE[label] = "not_modified"
            else:
                body = txt
                if ttl:
                    _cache_write(url, body, {"fetched": now, "etag": hdr.get("ETag") or hdr.get("Etag"),
                                             "last_modified": hdr.get("Last-Modified")})
                FROM_CACHE.pop(label, None)
            FETCHED[label] = datetime.fromtimestamp(now, timezone.utc)
        return json.loads(body) if kind == "json" else body
    except Exception as e:  # noqa: BLE001
        if ttl and body is not None and now - meta.get("fetched", 0) < STALE_FACTOR * ttl:
            try:
                FETCHED[label] = datetime.fromtimestamp(meta["fetched"], timezone.utc)
                FROM_CACHE[label] = "stale_after_error"
                print(f"{label}: {type(e).__name__}; using the copy from {FETCHED[label]:%H:%M}Z")
                return json.loads(body) if kind == "json" else body
            except ValueError:
                pass
        ERRORS.append((label, f"{type(e).__name__}: {e}"[:200]))
        return None


def ptime(s):
    """Parse the many SWPC/GIRO time formats to aware UTC datetimes."""
    if s is None:
        return None
    s = str(s).strip().replace("Z", "").replace(" ", "T")
    for fmt in ("%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return None


SWPC = "https://services.swpc.noaa.gov"

# ----------------------------------------------------------------- space weather

def solar_flux():
    d = fetch("SWPC 10.7 cm flux", f"{SWPC}/json/f107_cm_flux.json")
    out = {}
    if d:
        rows = sorted((r for r in d if r.get("flux")), key=lambda r: r["time_tag"])
        if rows:
            last = rows[-1]
            out["sfi"] = round(float(last["flux"]))
            out["sfi_time"] = ptime(last["time_tag"])
            out["sfi_sched"] = last.get("reporting_schedule")
            means = [r for r in rows if r.get("ninety_day_mean")]
            if means:
                out["sfi_90"] = round(float(means[-1]["ninety_day_mean"]))
    d30 = fetch("SWPC 30-day flux", f"{SWPC}/products/10cm-flux-30-day.json")
    if d30:
        out["sfi_30"] = [(ptime(r["time_tag"]), float(r["flux"])) for r in d30
                         if isinstance(r, dict) and r.get("flux") is not None]
    return out


def solar_indices():
    t = fetch("SWPC daily solar indices", f"{SWPC}/text/daily-solar-indices.txt", "text")
    out = {}
    if t:
        rows = [l.split() for l in t.splitlines() if re.match(r"^\d{4} \d\d \d\d", l)]
        if rows:
            r = rows[-1]
            out["ssn"] = int(r[4]) if r[4].lstrip("-").isdigit() else None
            out["ssn_date"] = f"{r[0]}-{r[1]}-{r[2]}"
    t = fetch("SWPC daily geomagnetic indices", f"{SWPC}/text/daily-geomagnetic-indices.txt", "text")
    if t:
        rows = [l for l in t.splitlines() if re.match(r"^\d{4} \d\d \d\d", l)]
        hist = []
        for l in rows:
            toks = l.split()
            fl = [i for i, x in enumerate(toks) if "." in x]
            if fl:
                try:
                    hist.append((f"{toks[0]}-{toks[1]}-{toks[2]}", int(toks[fl[0] - 1])))
                except ValueError:
                    pass
        if hist:
            out["ap_hist"] = hist
            good = [h for h in hist if h[1] >= 0]
            if good:
                out["ap"], out["ap_date"] = good[-1][1], good[-1][0]
    return out


def kp():
    out = {}
    d = fetch("SWPC planetary Kp (3-hour)", f"{SWPC}/products/noaa-planetary-k-index.json")
    if d:
        rows = []
        if d and isinstance(d[0], list):           # old header-row format
            hdr = d[0]
            d = [dict(zip(hdr, r)) for r in d[1:]]
        for r in d:
            t = ptime(r.get("time_tag"))
            k = r.get("Kp", r.get("kp_index"))
            try:
                rows.append((t, float(k)))
            except (TypeError, ValueError):
                pass
        out["kp3"] = rows
    d = fetch("SWPC planetary Kp (1-minute)", f"{SWPC}/json/planetary_k_index_1m.json")
    if d:
        # the 1-minute estimate restarts near 0 at each 3-hour block; use the max of the last 60 min
        last = d[-60:]
        out["kp_now"] = max(float(r.get("estimated_kp", r.get("kp_index", 0)) or 0) for r in last)
        out["kp_now_time"] = ptime(d[-1]["time_tag"])
    return out


def xray():
    out = {}
    d = fetch("SWPC GOES X-ray flux", f"{SWPC}/json/goes/primary/xrays-6-hour.json")
    if d:
        long = [r for r in d if r.get("energy") == "0.1-0.8nm" and r.get("flux")]
        if long:
            out["xray_flux"] = float(long[-1]["flux"])
            out["xray_time"] = ptime(long[-1]["time_tag"])
            out["xray_class"] = flux_class(out["xray_flux"])
    d = fetch("SWPC X-ray flares (7 day)", f"{SWPC}/json/goes/primary/xray-flares-7-day.json")
    if d is not None:
        now = datetime.now(timezone.utc)
        fl = []
        for r in d:
            t = ptime(r.get("max_time") or r.get("begin_time"))
            c = r.get("max_class")
            if t and c:
                fl.append((t, c))
        out["flares_7d"] = fl
        out["flares_24h"] = [f for f in fl if now - f[0] < timedelta(hours=24)]
    return out


def flux_class(f):
    for letter, base in (("X", 1e-4), ("M", 1e-5), ("C", 1e-6), ("B", 1e-7), ("A", 1e-8)):
        if f >= base:
            return f"{letter}{f / base:.1f}"
    return "A0.0"


def class_rank(c):
    try:
        return "ABCMX".index(c[0]) * 10 + float(c[1:])
    except (ValueError, IndexError):
        return 0


def protons():
    d = fetch("SWPC GOES protons", f"{SWPC}/json/goes/primary/integral-protons-1-day.json")
    out = {}
    if d:
        p10 = [r for r in d if r.get("energy") == ">=10 MeV" and r.get("flux") is not None]
        if p10:
            out["p10"] = float(p10[-1]["flux"])
            out["p10_max24"] = max(float(r["flux"]) for r in p10)
            out["p10_time"] = ptime(p10[-1]["time_tag"])
    return out


def scales():
    d = fetch("SWPC NOAA scales", f"{SWPC}/products/noaa-scales.json")
    out = {}
    if d:
        now = d.get("0", {})
        out["R"] = int(now.get("R", {}).get("Scale") or 0)
        out["S"] = int(now.get("S", {}).get("Scale") or 0)
        out["G"] = int(now.get("G", {}).get("Scale") or 0)
        today = d.get("1", {})
        out["r12_prob"] = _int(today.get("R", {}).get("MinorProb"))
        out["r3_prob"] = _int(today.get("R", {}).get("MajorProb"))
        out["s1_prob"] = _int(today.get("S", {}).get("Prob"))
    return out


def _int(x):
    try:
        return int(x)
    except (TypeError, ValueError):
        return None


def solar_wind():
    out = {}
    m = fetch("SWPC solar wind magnetometer", f"{SWPC}/json/rtsw/rtsw_mag_1m.json", timeout=90)
    w = fetch("SWPC solar wind plasma", f"{SWPC}/json/rtsw/rtsw_wind_1m.json", timeout=90)
    now = datetime.now(timezone.utc)
    if m:
        rows = [(ptime(r["time_tag"]), r.get("bz_gsm"), r.get("bt")) for r in m
                if r.get("active") and r.get("bz_gsm") is not None]
        rows = [r for r in rows if r[0] and now - r[0] < timedelta(hours=24)]
        rows.sort()
        if rows:
            out["bz"], out["bt"], out["mag_time"] = rows[-1][1], rows[-1][2], rows[-1][0]
            last3 = [r[1] for r in rows if now - r[0] < timedelta(hours=3)]
            out["bz_min3h"] = min(last3) if last3 else None
            # minutes of Bz <= -10 nT in the last 3 hours: the storm driver
            out["bz_south_min"] = sum(1 for b in last3 if b <= -10)
            out["bz_series"] = [(r[0], r[1]) for r in rows[::5]]
    if w:
        rows = [(ptime(r["time_tag"]), r.get("proton_speed"), r.get("proton_density")) for r in w
                if r.get("active") and r.get("proton_speed")]
        rows = [r for r in rows if r[0] and now - r[0] < timedelta(hours=24)]
        rows.sort()
        if rows:
            out["speed"], out["density"], out["wind_time"] = rows[-1][1], rows[-1][2], rows[-1][0]
            out["speed_max3h"] = max(r[1] for r in rows if now - r[0] < timedelta(hours=3))
            out["speed_series"] = [(r[0], r[1]) for r in rows[::5]]
    return out


def drap_grid():
    """D-RAP table: highest frequency (MHz) with 1 dB D-region absorption, per lat/lon cell."""
    t = fetch("SWPC D-RAP", f"{SWPC}/text/drap_global_frequencies.txt", "text")
    out = {"cells": []}
    if not t:
        return out
    lons = None
    for line in t.splitlines():
        if line.startswith("#"):
            m = re.match(r"#\s+X-RAY Message\s*:\s*(.*)", line)
            if m:
                out["xray_msg"] = m.group(1).strip()
            m = re.match(r"#\s+Proton Message\s*:\s*(.*)", line)
            if m:
                out["proton_msg"] = m.group(1).strip()
            continue
        if "|" not in line and line.strip() and lons is None and re.match(r"^\s+-?\d", line):
            lons = [float(x) for x in line.split()]
            continue
        if "|" in line and lons:
            lat_s, vals = line.split("|", 1)
            try:
                lat = float(lat_s)
            except ValueError:
                continue
            for lon, v in zip(lons, vals.split()):
                out["cells"].append((lat, lon, float(v)))
    return out


def in_boxes(lat, lon, boxes, pad=0.0):
    return any(b[0] - pad <= lat <= b[1] + pad and b[2] - pad <= lon <= b[3] + pad for b in boxes)


def drap(grid, boxes):
    """Highest absorbed frequency over a region (grid is 2 deg lat x 4 deg lon, so pad the boxes)."""
    vals = [v for la, lo, v in grid.get("cells", []) if in_boxes(la, lo, boxes, pad=2.0)]
    return {"haf": round(max(vals), 1) if vals else 0.0, "xray_msg": grid.get("xray_msg", "")}


def aurora_grid():
    d = fetch("SWPC OVATION aurora", f"{SWPC}/json/ovation_aurora_latest.json", timeout=90)
    if not d:
        return {"coords": []}
    return {"coords": d.get("coordinates", []), "time": ptime(d.get("Forecast Time"))}


def aurora(grid, boxes):
    best = 0
    for lon, lat, p in grid.get("coords", []):
        lon = lon - 360 if lon > 180 else lon
        if p > best and in_boxes(lat, lon, boxes):
            best = p
    return {"aurora_max": best, "aurora_time": grid.get("time")}


def forecast_3day():
    t = fetch("SWPC 3-day forecast", f"{SWPC}/text/3-day-forecast.txt", "text")
    if not t:
        return {}
    out = {"issued": None, "days": [], "kp_blocks": {}, "r12": [], "r3": [], "s1": []}
    m = re.search(r":Issued:\s*(\d{4} \w{3} \d{1,2} \d{4}) UTC", t)
    if m:
        out["issued"] = datetime.strptime(m.group(1), "%Y %b %d %H%M").replace(tzinfo=timezone.utc)
    year = out["issued"].year if out["issued"] else datetime.now(timezone.utc).year
    lines = t.splitlines()
    for i, l in enumerate(lines):
        if l.startswith("NOAA Kp index breakdown"):
            hdr = lines[i + 2].split()               # e.g. Nov 29 Nov 30 Dec 01
            days = []
            for j in range(0, len(hdr), 2):
                d = datetime.strptime(f"{year} {hdr[j]} {hdr[j + 1]}", "%Y %b %d").date()
                if out["issued"] and d < out["issued"].date() - timedelta(days=200):
                    d = d.replace(year=year + 1)
                days.append(d)
            out["days"] = days
            for k in range(i + 3, i + 11):
                toks = lines[k].split()
                if not toks or "UT" not in toks[0]:
                    continue
                h0 = int(toks[0][:2])
                for d, v in zip(days, toks[1:]):
                    try:
                        out["kp_blocks"][(d.isoformat(), h0)] = float(v)
                    except ValueError:
                        pass
        if l.startswith("R1-R2"):
            out["r12"] = [_int(x.rstrip("%")) for x in l.split()[1:]]
        if l.startswith("R3 or greater"):
            out["r3"] = [_int(x.rstrip("%")) for x in l.split()[3:]]
        if l.startswith("S1 or greater"):
            out["s1"] = [_int(x.rstrip("%")) for x in l.split()[3:]]
    m = re.search(r"Rationale: (.*?)\n\n", t, re.S)
    out["geo_rationale"] = " ".join(m.group(1).split()) if m else ""
    return out


def outlook_27():
    t = fetch("SWPC 27-day outlook", f"{SWPC}/text/27-day-outlook.txt", "text")
    rows = []
    if t:
        for l in t.splitlines():
            m = re.match(r"^(\d{4} \w{3} \d\d)\s+(\d+)\s+(\d+)\s+(\d+)", l)
            if m:
                d = datetime.strptime(m.group(1), "%Y %b %d").date()
                rows.append((d, int(m.group(2)), int(m.group(3)), int(m.group(4))))
    return rows


def alerts():
    d = fetch("SWPC alerts", f"{SWPC}/products/alerts.json")
    out = []
    if not d:
        return out
    now = datetime.now(timezone.utc)
    for r in d:
        msg = r.get("message", "").replace("\r", "")
        t = ptime(r.get("issue_datetime"))
        if not t:
            continue
        head = ""
        for line in msg.split("\n"):
            if re.match(r"^(ALERT|WARNING|WATCH|SUMMARY|EXTENDED WARNING|CANCEL)", line):
                head = line.strip()
                break
        if not head:
            continue
        valid_to = None
        m = re.search(r"Valid To: (\d{4} \w{3} \d{1,2} \d{4}) UTC", msg)
        if m:
            valid_to = datetime.strptime(m.group(1), "%Y %b %d %H%M").replace(tzinfo=timezone.utc)
        m = re.search(r"Now Valid Until: (\d{4} \w{3} \d{1,2} \d{4}) UTC", msg)
        if m:
            valid_to = datetime.strptime(m.group(1), "%Y %b %d %H%M").replace(tzinfo=timezone.utc)
        kind = head.split(":")[0]
        # what is still relevant right now
        if kind in ("WARNING", "EXTENDED WARNING") and valid_to and valid_to < now:
            continue
        if kind in ("ALERT", "SUMMARY") and now - t > timedelta(hours=12):
            continue
        if kind == "WATCH" and now - t > timedelta(hours=72):
            continue
        if kind == "CANCEL" or now - t > timedelta(hours=72):
            continue
        out.append({"time": t, "kind": kind.title(), "head": head.split(":", 1)[1].strip(),
                    "valid_to": valid_to, "msg": msg})
    out.sort(key=lambda a: a["time"], reverse=True)
    return out


# -------------------------------------------------------------------- ionosphere

GIRO = "https://lgdc.uml.edu/fastchar/getbest"
CHARS = ["foF2", "MUF(D)", "hmF2", "foE", "foEs", "TEC",
         "foF1", "fmin", "fxI", "M(D)", "hmF1", "hmE", "yF2", "yE", "B0", "B1", "foEp", "foF1p",
         "h`F2", "h`F", "h`E", "h`Es", "yF1", "fbEs", "fminF", "fminE", "fminEs", "FF", "FE", "QF", "QE", "foF2p"]
MUF_DISTS = (100, 200, 400, 600, 800, 1000, 1500, 3000)     # km: the D row at the foot of a GIRO ionogram
GIRO_META = {}
GIRO_STATE = {}            # ursi -> "ok" | "cached_series" (GIRO unreachable, readings held from earlier builds reused)
                           #        | "cached" (unreachable, only the last good reading) | "empty"
_GIRO_LAST = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "giro_last.json")
_GIRO_LOCK = threading.Lock()


def _last_load():
    try:
        return json.load(open(_GIRO_LAST))
    except Exception:
        return {}


def _last_save(ursi, row):
    with _GIRO_LOCK:
        d = _last_load()
        d[ursi] = {**{k: v for k, v in row.items() if k != "t" and v is not None}, "t": row["t"].isoformat()}
        try:
            json.dump(d, open(_GIRO_LAST, "w"), indent=0, sort_keys=True)
        except Exception:
            pass


def _last_row(ursi):
    e = _last_load().get(ursi)
    if not e:
        return None
    r = {n: None for n in CHARS}
    r.update(e)
    try:
        r["t"] = datetime.fromisoformat(e["t"])
    except ValueError:
        return None
    r.setdefault("cs", None)
    return r                                               # station code -> {"model": "DPS-4D"}
GETMUF = "https://lgdc.uml.edu/fastchar/getmuf"


GIRO_FULL_EVERY = timedelta(hours=6)      # re-read the whole window this often (catches late re-scaling and gaps)
GIRO_OVERLAP = timedelta(hours=2)         # in between, ask only from this long before the newest reading we hold
GIRO_KEEP = timedelta(days=7)
GIRO_FETCH = {}                           # ursi -> "full" | "incremental" (what this build asked GIRO for)


FALSE_FMIN = 5.0         # MHz
FALSE_FMIN_RATIO = 1.5


def false_trace(r):
    """True when the autoscaler took interference for an F-layer echo, whatever confidence it gave itself.

    A real trace starts near the bottom of the sounder's sweep (2 MHz at Alpena). When the night F2 layer fades below
    that, the software can lock onto a broadcast band instead: on Dec 24 2026 at 11:45Z Alpena reported fmin 15.15 and
    foF2 15.53 MHz at 45 % confidence, when foF2 was really about 2.1. So a reading is refused when its lowest echo is
    both above 5 MHz and more than 1.5 x the foF2 the IRI model expects. The two tests together keep real high-fmin
    readings: daytime flare absorption lifts fmin while the model's foF2 is high too. Manual scalings (cs 999) are kept.
    """
    if not r or r.get("cs") == 999:
        return False
    fmin, model = r.get("fmin"), r.get("foF2p")
    return bool(fmin and model and fmin > FALSE_FMIN and fmin > FALSE_FMIN_RATIO * model)


def _giro_cache_path(ursi):
    return os.path.join(STATE_DIR, "giro", f"{ursi}.json")


def _giro_cache_load(ursi):
    try:
        d = json.load(open(_giro_cache_path(ursi)))
        rows = []
        for r in d.get("rows", []):
            t = datetime.fromisoformat(r["t"])
            rows.append({**{n: None for n in CHARS}, "cs": None, **r, "t": t})
        return {"full": datetime.fromisoformat(d["full"]), "model": d.get("model"), "rows": rows}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _giro_cache_save(ursi, full, rows):
    path = _giro_cache_path(ursi)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        out = {"full": full.isoformat(), "model": GIRO_META.get(ursi, {}).get("model"),
               "rows": [{k: (v.isoformat() if k == "t" else v) for k, v in r.items() if v is not None} for r in rows]}
        with open(path + ".tmp", "w") as f:
            json.dump(out, f, separators=(",", ":"))
        os.replace(path + ".tmp", path)
    except OSError:
        pass


def _giro_parse(ursi, t):
    for l in t.splitlines():
        if l.startswith("# Instrument:") and "Model: [" in l:
            GIRO_META.setdefault(ursi, {})["model"] = l.split("Model: [", 1)[1].split("]")[0]
    rows = []
    names = None
    for l in t.splitlines():
        if l.startswith("# Time"):                 # header: Time CS name QD name QD ...
            toks_h = [x for x in l[1:].split()[2:] if x != "QD"]
            # GIRO clips long names in the header ("minEs" for "fminEs"): match them back to what was asked for
            names = [x if x in CHARS else next((c for c in CHARS if c.endswith(x)), x) for x in toks_h]
            continue
        if not l or l.startswith("#"):
            continue
        toks = l.split()
        cols = names or CHARS
        if len(toks) < 2 + 2 * len(cols):
            continue
        tt = ptime(toks[0])
        cs = _int(toks[1])
        vals = {n: None for n in CHARS}
        for i, name in enumerate(cols):
            try:
                vals[name] = float(toks[2 + 2 * i])
            except ValueError:
                vals[name] = None
        rows.append({"t": tt, "cs": cs, **vals})
    return rows


def giro(ursi, hours, label=None):
    """The station's readings over the last `hours` hours.

    The 7 days are kept in .state/giro/ between builds. Every GIRO_FULL_EVERY the whole window is read again; in
    between only the last couple of hours are asked for and merged in, so a 10-minute build costs GIRO a few rows
    per station instead of a week of them.
    """
    if str(ursi).startswith("GT"):       # backup pseudo-station: NOAA GloTEC at a region's centre (gen/glotec.py)
        import glotec
        return glotec.rows(ursi, hours)
    now = datetime.now(timezone.utc)
    want_from = now - timedelta(hours=hours)
    cache = _giro_cache_load(ursi)
    if cache and cache.get("model"):
        GIRO_META.setdefault(ursi, {}).setdefault("model", cache["model"])
    newest = max((r["t"] for r in cache["rows"]), default=None) if cache else None
    full = cache is None or newest is None or now - cache["full"] >= GIRO_FULL_EVERY
    start = want_from if full else max(want_from, newest - GIRO_OVERLAP)
    GIRO_FETCH[ursi] = "full" if full else "incremental"
    q = {"ursiCode": ursi, "charName": ",".join(CHARS), "DMUF": "3000",
         "fromDate": start.strftime("%Y/%m/%d %H:%M:%S"), "toDate": now.strftime("%Y/%m/%d %H:%M:%S")}
    t = fetch(label or f"GIRO {ursi}", GIRO + "?" + urllib.parse.urlencode(q), "text", timeout=90)
    if t is None:
        if cache and cache["rows"]:      # GIRO unreachable: the readings we already hold are still good
            GIRO_STATE[ursi] = "cached_series"
            return [r for r in cache["rows"] if r["t"] >= want_from] or None
        last = _last_row(ursi)             # nothing held: reuse the last good reading, flagged by GIRO_STATE
        GIRO_STATE[ursi] = "cached" if last else "empty"
        return [last] if last else None
    fresh = _giro_parse(ursi, t)
    _merge_muf(ursi, fresh, now, (now - start).total_seconds() / 3600, label)
    if full or not cache:
        rows = fresh
        full_at = now
    else:
        by_t = {r["t"]: r for r in cache["rows"]}
        for r in fresh:
            old = by_t.get(r["t"])
            # a value GIRO left out this time (e.g. a MUF-by-distance answer cut short) keeps what we had
            by_t[r["t"]] = {**old, **{k: v for k, v in r.items() if v is not None}} if old else r
        rows = sorted(by_t.values(), key=lambda r: r["t"])
        full_at = cache["full"]
    rows = [r for r in rows if r["t"] >= now - max(GIRO_KEEP, timedelta(hours=hours))]
    _giro_cache_save(ursi, full_at, rows)
    rows = [r for r in rows if r["t"] >= want_from]
    GIRO_STATE[ursi] = "ok" if rows else "empty"
    if rows:
        _last_save(ursi, rows[-1])
    return rows


def _merge_muf(ursi, rows, now, hours, label):
    """Measured MUF at 100-3000 km (GIRO's own D row) from the getmuf service, added as r["MUF<km>"].

    GIRO sometimes answers a busy moment with nothing usable, so an answer that adds no value is asked for again.
    """
    q = {"ursiCode": ursi, "distances": ",".join(str(d) for d in MUF_DISTS),
         "fromDate": (now - timedelta(hours=min(hours, 96))).strftime("%Y.%m.%dT%H:%M:%S"), "toDate": now.strftime("%Y.%m.%dT%H:%M:%S")}
    lab = f"{label or 'GIRO ' + ursi} MUF by distance"
    by_t = {r["t"]: r for r in rows}
    for attempt in range(4):
        t = fetch(lab, GETMUF + "?" + urllib.parse.urlencode(q), "text", timeout=90)
        merged = 0
        for l in (t or "").splitlines():
            toks = l.split()
            if not l or l.startswith("#") or len(toks) < 2 + len(MUF_DISTS):
                continue
            r = by_t.get(ptime(toks[0]))
            if r is None:
                continue
            for d, v in zip(MUF_DISTS, toks[2:]):
                try:
                    x = float(v)
                except ValueError:
                    x = 0.0
                r[f"MUF{d}"] = x if x > 0 else None          # 0.0 marks a failed scaling
                merged += x > 0
        if not rows or "No measurement data" in (t or ""):
            return
        newest = max((r["t"] for r in rows if r.get("MUF3000") is not None), default=None)
        if merged and newest and newest >= max(r["t"] for r in rows) - timedelta(minutes=20):
            return                       # complete: the service answered up to the newest ionogram
        time.sleep(4 * (attempt + 1))    # empty or cut short (GIRO truncates answers under load): ask again


def kc2g_stations():
    d = fetch("KC2G station list", "https://prop.kc2g.com/api/stations.json")
    return d or []


# ------------------------------------------------------------------- observations

# WSPR.live is volunteer-run and publishes a limit of 20 requests a minute. Requests START at least WSPR_GAP
# seconds apart (4 s = 15 a minute, 25% under the limit; a slow answer counts toward the gap), a failed request is
# followed by a full gap, and an answer is kept on disk for WSPR_TTL seconds so that a second step of the same
# workflow run (gen/nvis_build.py) can reuse it instead of asking again.
WSPR_GAP = float(os.environ.get("HF_WSPR_GAP", "4"))
WSPR_TTL = 600
WSPR_HOURLY_TTL = 1800       # the 24-hour activity map changes slowly: asked at most every 30 minutes
WSPR_CACHE = os.environ.get("HF_WSPR_CACHE", os.path.join(tempfile.gettempdir(), "hf-wspr-cache"))
WSPR_RETRY_PAUSE = float(os.environ.get("HF_WSPR_RETRY_PAUSE", "15"))
_WSPR_RETRIES = [int(os.environ.get("HF_WSPR_RETRIES", "3"))]      # retries left in this run
_WSPR_LOCK = threading.Lock()
_wspr_last = [0.0]      # monotonic time of the last request sent


def wspr(sql, label, ttl=None, persist=False):
    """persist=True keeps the answer in STATE_DIR between builds (for slow-changing queries such as the 24-hour map)."""
    ttl = WSPR_TTL if ttl is None else ttl
    key = os.path.join(os.path.join(STATE_DIR, "wspr") if persist else WSPR_CACHE, hashlib.sha1(sql.encode()).hexdigest() + ".json")
    try:
        age = time.time() - os.path.getmtime(key)
        if age < ttl:
            with open(key) as f:
                rows = json.load(f)
            FETCHED[label] = datetime.fromtimestamp(os.path.getmtime(key), timezone.utc)
            if persist:
                FROM_CACHE[label] = "ttl"
            return rows
    except (OSError, ValueError):
        pass
    url = "https://db1.wspr.live/?" + urllib.parse.urlencode({"query": sql + " FORMAT JSONCompact"})
    with _WSPR_LOCK:
        wait = WSPR_GAP - (time.monotonic() - _wspr_last[0])
        if wait > 0:
            time.sleep(wait)
        _wspr_last[0] = time.monotonic()                  # the gap is counted from when the request is sent
        d = fetch(label, url, timeout=60)
        if d is None and _WSPR_RETRIES[0] > 0 and not any(k == label and "Error 400" in m for k, m in ERRORS):
            # one more try after a pause, for a passing refusal or timeout. A bad query (400) is never retried, at
            # most WSPR_RETRIES queries are retried in a run, and once a retry fails the rest of the run stops
            # retrying (the service is down, so waiting only slows the build).
            _WSPR_RETRIES[0] -= 1
            ERRORS[:] = [e for e in ERRORS if e[0] != label]
            time.sleep(WSPR_RETRY_PAUSE)
            _wspr_last[0] = time.monotonic()
            d = fetch(label, url, timeout=60)
            if d is None:
                _WSPR_RETRIES[0] = 0
        if d is None:
            _wspr_last[0] = time.monotonic()              # failed (and retried): wait a full gap before the next
    rows = d.get("data", []) if d else None
    if rows is not None:
        try:
            os.makedirs(os.path.dirname(key), exist_ok=True)
            with open(key, "w") as f:
                json.dump(rows, f)
        except OSError:
            pass
    return rows


# distance classes for spots: under 100 km is mostly ground wave, so it is left out
CLS_SQL = {"nvis": "distance>=100 AND distance<500", "reg": "distance>=500 AND distance<1300",
           "long": "distance>=1300"}


def wspr_recent(region_sql, hours=1, label=""):
    if hours in (1, 0.5) and _PAIR_OK[0]:
        pair = _recent_pair(region_sql, label)       # one query answers both windows; the second call is a cache hit
        if pair is None:
            return None
        if pair is not False:
            return pair[0] if hours == 1 else pair[1]
    return _recent_single(region_sql, hours, label)


def _recent_single(region_sql, hours=1, label=""):
    parts = ", ".join(f"countIf({c}), uniqExactIf(tx_sign, {c})" for c in CLS_SQL.values())
    sql = (f"SELECT band, {parts} FROM wspr.rx WHERE time > now() - INTERVAL {int(hours * 60)} MINUTE "
           f"AND {region_sql} GROUP BY band")
    rows = wspr(sql, f"WSPR.live spots{label} (last {int(hours * 60)} min)")
    if rows is None:
        return None
    out = {}
    for r in rows:
        d = {}
        for i, k in enumerate(CLS_SQL):
            d[k] = int(r[1 + 2 * i])
            d[k + "_tx"] = int(r[2 + 2 * i])
        out[int(r[0])] = d
    return out


_PAIR_OK = [True]


def _recent_pair(region_sql, label=""):
    """(last 60 min, last 30 min) from ONE query, the same answers as asking for each window separately.
    None = the query failed; False = the server rejected the combined form (use the single-window query)."""
    h = "time > now() - INTERVAL 30 MINUTE"
    p60 = ", ".join(f"countIf({c}), uniqExactIf(tx_sign, {c})" for c in CLS_SQL.values())
    p30 = ", ".join(f"countIf({c} AND {h}), uniqExactIf(tx_sign, {c} AND {h})" for c in CLS_SQL.values())
    sql = (f"SELECT band, {p60}, {p30}, countIf({h}) FROM wspr.rx WHERE time > now() - INTERVAL 60 MINUTE "
           f"AND {region_sql} GROUP BY band")
    rows = wspr(sql, f"WSPR.live spots{label} (last 60 min)")
    if rows is not None:
        FETCHED[f"WSPR.live spots{label} (last 30 min)"] = FETCHED.get(f"WSPR.live spots{label} (last 60 min)")
        n = 2 * len(CLS_SQL)
        o60, o30 = {}, {}
        for r in rows:
            for out, off in ((o60, 1), (o30, 1 + n)):
                d = {}
                for i, k in enumerate(CLS_SQL):
                    d[k] = int(r[off + 2 * i])
                    d[k + "_tx"] = int(r[off + 1 + 2 * i])
                if out is o60 or int(r[1 + 2 * n]) > 0:    # a band is in the 30-minute answer only if it had a spot then
                    out[int(r[0])] = d
        return o60, o30
    # A rejected query (HTTP 400: the server did not accept the combined form): stop trying it in this run and
    # let the caller ask the old way. Any other failure (timeout, throttling) is not retried with more queries.
    lab = f"WSPR.live spots{label} (last 60 min)"
    if not any(k == lab and "Error 400" in m for k, m in ERRORS):
        return None
    ERRORS[:] = [e for e in ERRORS if e[0] != lab]
    _PAIR_OK[0] = False
    return False


def wspr_window(region_sql, t0, t1, label=""):
    parts = ", ".join(f"countIf({c})" for c in CLS_SQL.values())
    sql = (f"SELECT band, {parts} FROM wspr.rx WHERE time >= '{t0:%Y-%m-%d %H:%M:%S}' "
           f"AND time < '{t1:%Y-%m-%d %H:%M:%S}' AND {region_sql} GROUP BY band")
    rows = wspr(sql, f"WSPR.live scorecard window{label}")
    if rows is None:
        return None
    return {int(r[0]): {"nvis": int(r[1]), "reg": int(r[2]), "long": int(r[3])} for r in rows}


def wspr_hourly(region_sql, hours=24, label=""):
    sql = (f"SELECT toStartOfHour(time) h, band, countIf(distance>=100 AND distance<1300), countIf(distance>=1300) "
           f"FROM wspr.rx WHERE time > now() - INTERVAL {hours} HOUR AND {region_sql} "
           f"GROUP BY h, band ORDER BY h")
    rows = wspr(sql, f"WSPR.live hourly activity{label}", ttl=WSPR_HOURLY_TTL, persist=True)
    if rows is None:
        return None
    return [(ptime(r[0]), int(r[1]), int(r[2]), int(r[3])) for r in rows]


# ---------------------------------------------------------------- weather (NWS/SPC)

def nws_alerts(states):
    d = fetch("NWS active alerts", "https://api.weather.gov/alerts/active?area=" + ",".join(states))
    if d is None:
        return None
    out = []
    for f in d.get("features", []):
        p = f.get("properties", {})
        ugc = p.get("geocode", {}).get("UGC", [])
        sts = sorted({u[:2] for u in ugc if u[:2] in states})
        out.append({"event": p.get("event"), "severity": p.get("severity"), "states": sts,
                    "ends": ptime((p.get("ends") or p.get("expires") or "")[:19]),
                    "headline": p.get("headline")})
    return out


def spc_outlook(day):
    return fetch(f"SPC day {day} convective outlook",
                 f"https://www.spc.noaa.gov/products/outlook/day{day}otlk_cat.lyr.geojson")


def point_in_poly(lon, lat, ring):
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi + 1e-12) + xi:
            inside = not inside
        j = i
    return inside


def spc_category(geo, lat, lon):
    """Highest SPC categorical risk covering a point (TSTM < MRGL < SLGT < ENH < MDT < HIGH)."""
    order = ["TSTM", "MRGL", "SLGT", "ENH", "MDT", "HIGH"]
    best = None
    if not geo:
        return None
    for f in geo.get("features", []):
        lab = f.get("properties", {}).get("LABEL")
        if lab not in order:
            continue
        g = f.get("geometry") or {}
        polys = g.get("coordinates", [])
        if g.get("type") == "Polygon":
            polys = [polys]
        for poly in polys:
            if poly and point_in_poly(lon, lat, poly[0]):
                if best is None or order.index(lab) > order.index(best):
                    best = lab
    return best


# ------------------------------------------------------------ added for the full solar panel

def hamqsl():
    """N0NBH / HAMQSL.com solar XML: their calculated HF/VHF conditions plus 304 A, aurora, etc."""
    t = fetch("HAMQSL (N0NBH) solar data", "https://www.hamqsl.com/solarxml.php", "text")
    out = {"bands": {}, "vhf": []}
    if not t:
        return out

    def tag(name):
        m = re.search(rf"<{name}>(.*?)</{name}>", t, re.S)
        return m.group(1).strip() if m else None
    for k in ("updated", "solarflux", "aindex", "kindex", "kindexnt", "xray", "sunspots", "heliumline",
              "protonflux", "electonflux", "aurora", "normalization", "latdegree", "solarwind",
              "magneticfield", "geomagfield", "signalnoise", "fof2", "muffactor", "muf"):
        out[k] = tag(k)
    for m in re.finditer(r'<band name="([^"]+)" time="(day|night)">([^<]*)</band>', t):
        out["bands"].setdefault(m.group(1), {})[m.group(2)] = m.group(3).strip()
    for m in re.finditer(r'<phenomenon name="([^"]+)" location="([^"]+)">([^<]*)</phenomenon>', t):
        out["vhf"].append((m.group(1), m.group(2), m.group(3).strip()))
    return out


def electrons():
    d = fetch("SWPC GOES electrons", f"{SWPC}/json/goes/primary/integral-electrons-1-day.json")
    out = {}
    if d:
        e2 = [r for r in d if r.get("energy") == ">=2 MeV" and r.get("flux") is not None]
        if e2:
            out["e2"] = float(e2[-1]["flux"])
            out["e2_max24"] = max(float(r["flux"]) for r in e2)
            out["series"] = [(ptime(r["time_tag"]), float(r["flux"])) for r in e2[::3]]
    return out


def hemi_power():
    t = fetch("SWPC aurora hemispheric power", f"{SWPC}/text/aurora-nowcast-hemi-power.txt", "text")
    rows = []
    if t:
        for l in t.splitlines():
            p = l.split()
            if len(p) >= 4 and p[0][:2] == "20":
                try:
                    rows.append((ptime(p[0].replace("_", "T")), int(p[2]), int(p[3])))
                except ValueError:
                    pass
    return {"north": rows[-1][1], "south": rows[-1][2], "time": rows[-1][0]} if rows else {}


def flare_probs():
    d = fetch("SWPC flare probabilities", f"{SWPC}/json/solar_probabilities.json")
    if not d:
        return {}
    r = max(d, key=lambda x: x.get("date", ""))
    return {"date": r.get("date", "")[:10],
            "C": [r.get(f"c_class_{i}_day") for i in (1, 2, 3)],
            "M": [r.get(f"m_class_{i}_day") for i in (1, 2, 3)],
            "X": [r.get(f"x_class_{i}_day") for i in (1, 2, 3)],
            "P": [r.get(f"10mev_protons_{i}_day") for i in (1, 2, 3)],
            "pca": r.get("polar_cap_absorption")}


def xray_series():
    d = fetch("SWPC GOES X-ray flux (24 h)", f"{SWPC}/json/goes/primary/xrays-1-day.json")
    if not d:
        return []
    long = [r for r in d if r.get("energy") == "0.1-0.8nm" and r.get("flux")]
    return [(ptime(r["time_tag"]), float(r["flux"])) for r in long[::4]]


def aurora_edge(grid, lon0=-130, lon1=-60, pmin=10):
    """Lowest latitude over North America where OVATION aurora probability reaches pmin %."""
    lats = [lat for lon, lat, p in grid.get("coords", [])
            if p >= pmin and 0 < lat < 90 and lon0 <= (lon - 360 if lon > 180 else lon) <= lon1]
    return min(lats) if lats else None


def wwv():
    """The WWV/WWVH Geophysical Alert Message (the numbers hams hear at :18 and :45 past the hour)."""
    t = fetch("SWPC WWV geophysical alert", f"{SWPC}/text/wwv.txt", "text")
    out = {}
    if not t:
        return out
    m = re.search(r":Issued:\s*(\d{4} \w{3} \d{1,2} \d{4}) UTC", t)
    if m:
        out["issued"] = datetime.strptime(m.group(1), "%Y %b %d %H%M").replace(tzinfo=timezone.utc)
    m = re.search(r"Solar flux (\d+) and estimated planetary A-index (\d+)", t)
    if m:
        out["sfi"], out["a"] = int(m.group(1)), int(m.group(2))
    m = re.search(r"planetary K-index at (\d{4}) UTC on [^.]* was (\d+(?:\.\d+)?)", t)
    if m:
        out["k_time"], out["k"] = m.group(1), float(m.group(2))
    body = [l.strip() for l in t.splitlines() if l.strip() and not l.startswith((":", "#"))]
    out["text"] = " ".join(body[1:]) if len(body) > 1 else ""
    return out
