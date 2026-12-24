#!/usr/bin/env python3
"""Build hf.fairclouds.com: a national overview plus one HF conditions page per FEMA region.

Run every 10 minutes by .github/workflows/report.yml, which publishes _site/ straight to GitHub Pages.
    python gen/build.py            # scheduled backup: builds only if the last build is MIN_GAP_MIN minutes old or more
    python gen/build.py --force    # always build (the cron-job.org trigger and manual runs)

Writes _site/index.html (overview), _site/r1/ ... _site/r10/, _site/data/latest.json and assets.
Keeps data/latest.json and data/history.json (each region's scorecard memory) in the repository.
Regions, cities and ionosondes are defined in gen/regions.py.
"""
import argparse
import json
import re
import os
import shutil
import statistics
import sys
from datetime import datetime, timedelta, timezone
from html import escape
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(__file__))
import sources as S  # noqa: E402
import physics as P  # noqa: E402
import charts as C  # noqa: E402
import regions as RG  # noqa: E402
import panels as PN  # noqa: E402
try:                                    # the JSON export under /api/v1; a problem there never stops the site
    import api_export as AX  # noqa: E402
except Exception as _e:  # noqa: BLE001
    AX = None
    print(f"api_export unavailable: {type(_e).__name__}: {_e}")

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
HERE = os.path.dirname(__file__)
HISTORY_KEEP = 144         # updates kept per region for the scorecard (3 days at two per hour)
HISTORY_EVERY_MIN = 25     # builds run every 10 minutes; the scorecard memory still takes one update per half hour
MIN_GAP_MIN = 8            # a scheduled (backup) run builds only when the last build is at least this old
SCORE_BANDS = [3, 7, 10, 14, 18, 21, 28]
HEARD_MIN = 3              # WSPR spots in a window for a band/distance to count as "heard"
TZ_LABEL = {"America/New_York": "ET", "America/Chicago": "CT", "America/Denver": "MT", "America/Los_Angeles": "PT"}
NATIONAL_SQL = RG.box_sql([b for r in RG.REGIONS for b in r["boxes"]])

ET = ZoneInfo("America/New_York")   # the page's display time zone; set per region
TZL = "ET"


def set_tz(name):
    global ET, TZL
    ET = ZoneInfo(name)
    TZL = TZ_LABEL.get(name, "local")
    C.ET, C.TZL = ET, TZL
    PN.ET, PN.TZL = ET, TZL


# ------------------------------------------------------------------- helpers

def et(t, fmt="%-I:%M %p"):
    return t.astimezone(ET).strftime(fmt) if t else "—"


def etd(t):
    return t.astimezone(ET).strftime("%b %-d, %-I:%M %p") if t else "—"


def ago(t, now):
    if not t:
        return "—"
    m = int((now - t).total_seconds() // 60)
    return f"{m} min ago" if m < 120 else f"{m // 60} h ago"


def load_json(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def good(r):
    """Usable: it has an foF2, the autoscaler was at least 40 % sure, and it is not a false trace (interference)."""
    return (r and r.get("foF2") and (r.get("cs") is None or r["cs"] >= 40 or r["cs"] == 999 or r["cs"] == -1)
            and not S.false_trace(r))


# ------------------------------------------------------------------ ionosphere

_GIRO = {}


def giro_rows(code):
    if code not in _GIRO:
        _GIRO[code] = S.giro(code, 24 * 7, f"GIRO {code} (7 days)") or []
    return _GIRO[code]


HANDOFF = {}                                    # region id -> station + raw rows, for gen/nvis_build.py (same ionosphere, one fetch)
HANDOFF_PATH = "/tmp/hf-iono-handoff.json"


def write_handoff():
    out = {}
    for rid, h in HANDOFF.items():
        out[str(rid)] = {"station": h["station"], "rows": [
            {k: (v.isoformat() if k == "t" else v) for k, v in r.items() if v is not None and k != "t_obs"} for r in h["rows"]]}
    try:
        json.dump(out, open(HANDOFF_PATH, "w"), separators=(",", ":"))
    except OSError as e:
        print("could not write ionosphere handoff:", e)


def ionosphere(R, now):
    """Pick the first ionosonde in the region's list with a fresh reading.

    If it sits more than ~30 min of local time east or west of the region, its readings are
    shifted to the region's local solar time (the ionosphere follows the sun), and flagged approximate.
    """
    clat, clon = R["center"]
    code, rows = None, []
    for c in R["iono"]:
        rr = giro_rows(c)
        if S.GIRO_STATE.get(c) == "cached":
            continue            # GIRO unreachable: one remembered reading can't tune the NVIS planner, so use the backup for both
        if any(good(r) and now - r["t"] < timedelta(hours=2) for r in rr):
            code, rows = c, rr
            break
    stale = code is None
    if stale:
        code = R["iono"][0]
        rows = giro_rows(code)
    name, slat, slon = RG.IONOSONDES[code]
    HANDOFF[R["id"]] = {"station": {"code": code, "name": name, "lat": slat, "lon": slon}, "rows": rows}
    dist = P.gc_distance(clat, clon, slat, slon)
    shift_h = (slon - clon) / 15.0
    shifted = abs(slon - clon) > 7.5
    if shifted:
        rows = [dict(r, t=r["t"] + timedelta(hours=shift_h), t_obs=r["t"]) for r in rows]
    fresh = [r for r in rows if good(r) and r["t"] <= now and now - r["t"] < timedelta(hours=2 + abs(shift_h))]
    latest = fresh[-1] if fresh else None
    hour = [r for r in rows if good(r) and r["t"] <= now and now - r["t"] < timedelta(hours=1)]
    last_any = [r for r in rows if r.get("foF2") and r["t"] <= now and not S.false_trace(r)]
    return {"rows": [r for r in rows if r["t"] <= now + timedelta(hours=6)], "latest": latest,
            "station": {"code": code, "name": name, "lat": slat, "lon": slon},
            "primary": code == R["iono"][0] and not stale, "stale": stale or latest is None,
            "shifted": shifted, "shift_h": shift_h, "dist_km": dist,
            "approx": shifted or dist > 1000, "backup": code.startswith("GT"),
            "src": "NOAA GloTEC (GPS-derived backup)" if code.startswith("GT") else f"the {name} ionosonde",
            "at": "from NOAA GloTEC (backup)" if code.startswith("GT") else f"at {name}",
            "last_any": last_any[-1] if last_any else None,
            "hour_range": (min(r["foF2"] for r in hour), max(r["foF2"] for r in hour)) if hour else None}


def tod_median(rows, when, key, days=3, window_min=40):
    """Median of `key` at the same UTC time of day over the previous `days` days."""
    vals = []
    for d in range(1, days + 1):
        c = when - timedelta(days=d)
        vals += [r[key] for r in rows if good(r) and r.get(key) and abs((r["t"] - c).total_seconds()) <= window_min * 60]
    return statistics.median(vals) if vals else None


def forecast_iono(iono, when, now):
    """Persistence blended with the 3-day time-of-day median; weight on 'now' fades over 6 h."""
    rows, cur = iono["rows"], iono["latest"]
    out = {}
    for key in ("foF2", "MUF(D)", "hmF2"):
        med_then = tod_median(rows, when, key)
        if cur and cur.get(key):
            med_now = tod_median(rows, now, key)
            ratio = cur[key] / med_now if med_now else 1.0
            w = max(0.0, 1 - (when - now).total_seconds() / (6 * 3600))
            out[key] = med_then * (ratio ** w) if med_then else cur[key]
        else:
            out[key] = med_then
    return out


# ------------------------------------------------------------------- analysis

def kp_forecast_max(f3, t0, t1):
    best = None
    for (d, h0), v in f3.get("kp_blocks", {}).items():
        bt = datetime.fromisoformat(d).replace(hour=h0, tzinfo=timezone.utc)
        if bt < t1 and bt + timedelta(hours=3) > t0:
            best = v if best is None else max(best, v)
    return best


def band_table(iono_vals, sun_el, haf, kp, observed=None):
    """Statuses for every band x distance class. observed: WSPR counts by band code."""
    fof2, muf, hm = iono_vals.get("foF2"), iono_vals.get("MUF(D)"), iono_vals.get("hmF2")
    out = {}
    for ckey, _lab, _rng, dist, wkey in P.CLASSES:
        pm = P.path_muf(fof2, muf, hm, dist)
        col = {"muf": pm, "bands": {}}
        for name, f, code in P.BANDS:
            st, why = P.band_status(f, pm, sun_el, haf, kp or 0, ckey)
            heard = observed.get(code, {}).get(wkey, 0) if observed is not None else None
            final = st
            ntx = observed.get(code, {}).get(wkey + "_tx", 0) if observed is not None else 0
            # Observation beats the model when many different stations get through. Not for in-state:
            # short WSPR spots include ground wave, scatter and high-altitude balloons (line of sight).
            if (observed is not None and ckey != "nvis" and st in (P.CLOSED, P.MARGINAL) and heard >= 10
                    and ntx >= 6 and why != "daytime absorption"):
                final, why = P.OPEN, f"heard from {ntx} stations (model: {st})"
            col["bands"][code] = {"pred": st, "status": final, "why": why, "heard": heard}
        out[ckey] = col
    return out


def next_gl(hub, now):
    """Next sunrise or sunset at the region HQ, whichever comes first (gray-line time)."""
    ev = P.sun_events(hub[1], hub[2], now)
    c = [(t, w) for w, t in (("sunrise", ev.get("sunrise")), ("sunset", ev.get("sunset"))) if t]
    if not c:
        return "—"
    t, w = min(c)
    return f"{et(t)} {'↑' if w == 'sunrise' else '↓'}"


def best_bands(col):
    """Best band = highest OPEN band at or below 0.85 x MUF; plus the next bands down as fallbacks."""
    opens = [(name, f, code) for name, f, code in P.BANDS if col["bands"][code]["status"] == P.OPEN]
    if not opens:
        return None, []
    pick = None
    for name, f, code in opens:
        if col["muf"] and f <= 0.85 * col["muf"]:
            pick = name
    pick = pick or opens[0][0]
    pf = dict((n, f) for n, f, _c in P.BANDS)[pick]
    lower = [o[0] for o in opens if o[1] < pf][-2:][::-1]
    return pick, lower


def band_step(name):
    """Map a band to a 1..6 color step for the overview map (higher band = darker)."""
    f = dict((n, f) for n, f, _c in P.BANDS).get(name)
    if f is None:
        return 0
    return 1 if f < 2.5 else 2 if f < 4.5 else 3 if f < 6 else 4 if f < 8 else 5 if f < 12 else 6


def space_score(sc, kpn, sfi):
    score, reasons = 0, []
    if (kpn or 0) >= 6 or sc.get("G", 0) >= 2:
        score += 3; reasons.append("strong geomagnetic storm")
    elif (kpn or 0) >= 5 or sc.get("G", 0) >= 1:
        score += 2; reasons.append("geomagnetic storm")
    elif (kpn or 0) >= 4:
        score += 1; reasons.append("unsettled magnetic field")
    if sc.get("R", 0) >= 2:
        score += 2; reasons.append("radio blackout")
    elif sc.get("R", 0) >= 1:
        score += 1; reasons.append("minor radio blackout")
    if sc.get("S", 0) >= 1:
        score += 1 + (sc["S"] >= 2); reasons.append("solar radiation storm")
    if sfi and sfi < 80:
        score += 1; reasons.append("very low solar flux")
    return score, reasons


def word_for(score):
    return "Good" if score == 0 else "Fair" if score <= 2 else "Poor"


def space_banners(sw, sc, kpn):
    """Warnings that apply everywhere (shown on the overview and every region page)."""
    b = []
    if kpn >= 5 or sc.get("G", 0) >= 1:
        g = max(sc.get("G", 0), int(kpn) - 4)
        b.append(("critical", "Geomagnetic storm", f"Kp {kpn:.1f} (G{g}). Expect fading, flutter and lower MUFs, worst at night and on northern paths. Move down a band; NVIS on 80/60 m holds up best."))
    elif sw.get("bz_south_min", 0) >= 30 and (sw.get("speed") or 0) >= 450:
        b.append(("serious", "Storm may be building", f"The solar wind's magnetic field has pointed south (Bz to {sw.get('bz_min3h', 0):.0f} nT) for {sw['bz_south_min']} of the last 180 minutes at {sw['speed']:.0f} km/s. That couples energy into Earth's field; a Kp rise within 1–3 hours is likely."))
    elif kpn >= 4:
        b.append(("warning", "Unsettled magnetic field", f"Kp {kpn:.1f}. Some extra noise and fading, mostly on northern paths; most HF still works."))
    return b


def region_banners(R, sc, xr, pr, haf, au, iono, obs, wx_alerts, spc1):
    """Warnings specific to one region; only the ones that apply right now are returned."""
    b = []
    if sc.get("R", 0) >= 1 or haf >= 5:
        b.append(("critical" if sc.get("R", 0) >= 2 else "serious", "Flare radio blackout",
                  f"X-ray flux is {xr.get('xray_class', '?')} (R{sc.get('R', 0)}). Where it is daytime in this region, frequencies up to about {haf:.0f} MHz are absorbed. Daytime HF can fade out for 15–60 minutes; move UP in frequency, not down."))
    if sc.get("S", 0) >= 1 or (pr.get("p10") or 0) >= 10:
        ak = "AK" in R["states"]
        b.append(("critical" if ak else "serious", "Solar radiation storm",
                  f"≥10 MeV protons at {pr.get('p10', 0):.0f} pfu (S{sc.get('S', 0)}). Polar-cap absorption blacks out paths across the Arctic"
                  + (" and much of Alaska; use the lowest workable band or wait it out." if ak else "; paths inside the region are mostly unaffected.")))
    if (au.get("aurora_max") or 0) >= 30:
        b.append(("warning", "Aurora in the region", f"OVATION shows up to {au['aurora_max']}% aurora probability over the northern part of the region. Expect auroral absorption and flutter on north-south paths; occasional VHF aurora scatter."))
    es_vals = [r["foEs"] for r in iono.get("rows", [])[-6:] if r.get("foEs") and (r.get("cs") or 0) >= 40 and not S.false_trace(r)]
    es_med = statistics.median(es_vals) if len(es_vals) >= 3 and not iono["approx"] else 0
    six = (obs or {}).get(50, {})
    six_n, six_tx = six.get("reg", 0) + six.get("long", 0), six.get("reg_tx", 0) + six.get("long_tx", 0)
    if es_med >= 7 or (six_n >= 10 and six_tx >= 3):
        b.append(("info", "Sporadic-E likely", (f"foEs about {es_med:.1f} MHz at {iono['station']['name']}" if es_med else "Sporadic-E")
                  + (f"; {six_n} 6 m spots from {six_tx} stations at Es distances in the last hour" if six_n else "")
                  + ". Short, strong openings on 10 m and 6 m (500–1,300 mi) are possible."))
    mine = [a for a in wx_alerts if set(a["states"]) & set(R["states"])]
    storm = [a for a in mine if any(k in (a["event"] or "") for k in ("Tornado", "Severe Thunderstorm", "Hurricane", "Tropical Storm"))]
    winter = [a for a in mine if any(k in (a["event"] or "") for k in ("Ice Storm", "Blizzard", "Winter Storm Warning", "High Wind Warning"))]
    if storm:
        st = sorted({s for a in storm for s in a["states"] if s in R["states"]})
        b.append(("serious", "Severe weather in the region", f"{len(storm)} active tornado / severe-thunderstorm / tropical product(s) in {', '.join(st)}. Lightning noise (QRN) on 160–40 m; disconnect antennas when storms are close. Possible emergency-communications activity."))
    if winter:
        st = sorted({s for a in winter for s in a["states"] if s in R["states"]})
        b.append(("warning", "Winter or wind hazards", f"{len(winter)} ice / blizzard / winter-storm / high-wind warning(s) in {', '.join(st)}. Ice and wind loading on antennas; power outages are possible — check backup power."))
    if spc1 and any(v in ("SLGT", "ENH", "MDT", "HIGH") for v in spc1.values()):
        st = [k for k, v in spc1.items() if v in ("SLGT", "ENH", "MDT", "HIGH")]
        b.append(("warning", "Severe storms possible today", f"SPC Day 1 outlook has a slight-or-higher severe risk in {', '.join(st)}. Plan for QRN on the low bands this afternoon/evening."))
    io = iono
    if io["stale"]:
        la = io.get("last_any")
        b.append(("info", "No fresh ionosphere reading", f"Neither this region's ionosondes nor the NOAA GloTEC backup has a usable reading in the last 2 hours (last: {etd(la['t']) if la else 'unknown'}). Band guidance uses the 3-day typical values for this hour."))
    elif io["approx"]:
        how = f", shifted {abs(io['shift_h']):.1f} h to this region's local solar time" if io["shifted"] else ""
        b.append(("info", "Approximate ionosphere", f"The nearest working ionosonde is {io['station']['name']}, about {io['dist_km'] / 1.609:,.0f} mi from the region's center{how}. Band calls here are approximate; the WSPR counts show what is really getting through."))
    elif io.get("backup"):
        b.append(("info", "Backup ionosphere data", "None of this region's ionosondes has a usable reading in the last 2 hours, so band guidance uses the backup: NOAA GloTEC, a GPS-derived ionosphere estimate updated every 10 minutes. It usually agrees with ionosondes within about 0.5 MHz on foF2, and can read high at night."))
    return b


ALERT_MEANING = [
    ("K-index of 7", "Strong storm (Kp 7): HF badly disrupted, especially at night; lower bands and NVIS only."),
    ("K-index of 6", "Moderate storm (Kp 6): heavy fading and absorption on northern and long paths; drop a band or two."),
    ("K-index of 5", "Minor storm (Kp 5): northern paths show absorption, flutter and lower MUF first; expect spotty contacts."),
    ("K-index of 4", "Unsettled to active (Kp 4): some extra noise and fading in the north; most HF still works."),
    ("Geomagnetic Storm Category", "A storm watch: a CME or fast solar-wind stream is expected. Plan for degraded night-time HF on the dates listed."),
    ("Sudden Impulse", "A solar-wind shock hit Earth's field. Often the start of a storm — watch Kp over the next few hours."),
    ("X-ray Flux exceeded M5", "Strong flare: daytime HF blackout likely for up to an hour on the sunlit side."),
    ("X-ray Flux", "Flare: brief daytime fade-out of the lower HF bands is possible."),
    ("Proton", "Energetic protons: polar-cap absorption on paths crossing the Arctic and in Alaska."),
    ("Electron", "High-energy electrons in orbit (a satellite issue). No direct effect on HF."),
    ("Type II Radio", "Radio burst from a likely CME launch. If Earth-directed, a storm could follow in 1–3 days."),
    ("Type IV Radio", "Radio burst tied to a CME/major flare. Watch for a storm watch to follow."),
    ("10cm Radio Burst", "Solar radio burst: brief noise; little HF effect by itself."),
]


def alert_meaning(head):
    for k, v in ALERT_MEANING:
        if k.lower() in head.lower():
            return v
    return ""


def scorecard(reps, region_sql, now, label):
    """Score the update from about 3 hours ago: its 'next 3 hours' calls against what WSPR heard."""
    due = [r for r in reps if "preds" in r and datetime.fromisoformat(r["time"]) + timedelta(hours=3) <= now]
    if not due:
        return None
    prev = due[-1]
    if "score" in prev:
        return prev["score"]
    t0 = datetime.fromisoformat(prev["time"])
    obs = S.wspr_window(region_sql, t0, t0 + timedelta(hours=3), label)
    if obs is None:
        return None
    hit = tot = 0
    for ckey, *_rest, wkey in P.CLASSES:
        for code in SCORE_BANDS:
            pred = prev["preds"].get(ckey, {}).get(str(code))
            if pred is None:
                continue
            heard = obs.get(code, {}).get(wkey, 0) >= HEARD_MIN
            tot += 1
            hit += (heard == (pred in (P.OPEN, P.MARGINAL)))
    prev["score"] = {"hit": hit, "tot": tot, "window": [t0.isoformat(), (t0 + timedelta(hours=3)).isoformat()]}
    return prev["score"]


# --------------------------------------------------------------- shared data

def collect_shared(now):
    sh = {"sf": S.solar_flux(), "si": S.solar_indices(), "kpd": S.kp(), "xr": S.xray(), "pr": S.protons(),
          "sc": S.scales(), "sw": S.solar_wind(), "f3": S.forecast_3day(), "o27": S.outlook_27(), "al": S.alerts(),
          "drap": S.drap_grid(), "aur": S.aurora_grid(), "wx": S.nws_alerts(RG.ALL_STATES),
          "spc1": S.spc_outlook(1), "spc2": S.spc_outlook(2),
          "hq": S.hamqsl(), "el": S.electrons(), "hp": S.hemi_power(), "fp": S.flare_probs(),
          "xrs": S.xray_series(), "ww": S.wwv()}
    sh["aurora_edge"] = S.aurora_edge(sh["aur"])
    kpd = sh["kpd"]
    sh["kpn"] = kpd.get("kp_now") or 0
    kp3 = kpd.get("kp3", [])
    sh["kp3"] = kp3
    sh["kpmax24"] = max([k for t, k in kp3 if t and now - t < timedelta(hours=24)] or [0])
    sh["kp12"] = kp_forecast_max(sh["f3"], now, now + timedelta(hours=12))
    sh["space"] = space_score(sh["sc"], sh["kpn"], sh["sf"].get("sfi"))
    sh["space_banners"] = space_banners(sh["sw"], sh["sc"], sh["kpn"])
    # 3-day outlook cards
    f3 = sh["f3"]
    days3 = []
    for i, d in enumerate(f3.get("days", [])):
        kps = [v for (dd, _h), v in f3["kp_blocks"].items() if dd == d.isoformat()]
        kpm = max(kps) if kps else None
        r12 = f3["r12"][i] if i < len(f3.get("r12", [])) else None
        r3 = f3["r3"][i] if i < len(f3.get("r3", [])) else None
        s1 = f3["s1"][i] if i < len(f3.get("s1", [])) else None
        w = "Good"
        if (kpm or 0) >= 6 or (r3 or 0) >= 20 or (s1 or 0) >= 30:
            w = "Poor"
        elif (kpm or 0) >= 4.67 or (r12 or 0) >= 30 or (s1 or 0) >= 10:
            w = "Fair"
        days3.append({"label": f"{d:%a %b %-d}", "word": w, "kp": f"{kpm:.0f}" if kpm is not None else "—",
                      "r12": f"{r12}%" if r12 is not None else "—", "r3": f"{r3}%" if r3 is not None else "—",
                      "s1": f"{s1}%" if s1 is not None else "—"})
    sh["days3"] = days3
    s30 = sh["sf"].get("sfi_30", [])
    sh["sfi_trend"] = ""
    if len(s30) >= 8:
        a7 = statistics.mean(v for _t, v in s30[-4:]); b7 = statistics.mean(v for _t, v in s30[-8:-4])
        sh["sfi_trend"] = "rising" if a7 > b7 * 1.05 else "falling" if a7 < b7 * 0.95 else "steady"
    return sh


def sw_rows(sh, haf_txt=None):
    sf, si, sw, xr, pr, sc = sh["sf"], sh["si"], sh["sw"], sh["xr"], sh["pr"], sh["sc"]
    fl24 = xr.get("flares_24h", [])
    big = max(fl24, key=lambda f: S.class_rank(f[1])) if fl24 else None
    counts = {}
    for _t, c_ in fl24:
        counts[c_[0]] = counts.get(c_[0], 0) + 1

    def fmt(v, f="{:.1f}"):
        return "—" if v is None else f.format(v)
    rows = [
        ("Solar flux (SFI)", f"<b>{sf.get('sfi', '—')}</b> sfu" + (f" · 90-day mean {sf['sfi_90']}" if sf.get("sfi_90") else "") + (f" <span class='muted small'>({sf.get('sfi_sched', '').lower()} reading, {etd(sf.get('sfi_time'))} {TZL})</span>" if sf.get("sfi_time") else "")),
        ("Sunspot number", f"{si.get('ssn', '—')} <span class='muted small'>({si.get('ssn_date', '')})</span>"),
        ("Kp now / 24 h max", f"<b>{sh['kpn']:.2f}</b> / {sh['kpmax24']:.2f}"),
        ("Ap (daily)", f"{si.get('ap', '—')} <span class='muted small'>({si.get('ap_date', '')})</span>"),
        ("Solar wind", f"{fmt(sw.get('speed'), '{:.0f}')} km/s, density {fmt(sw.get('density'))} p/cm³, Bz {fmt(sw.get('bz'))} nT (3-h min {fmt(sw.get('bz_min3h'))})"),
        ("X-ray now", f"{xr.get('xray_class', '—')} <span class='muted small'>({et(xr.get('xray_time'))} {TZL})</span>"),
        ("Flares, last 24 h", (", ".join(f"{v} {k}" for k, v in sorted(counts.items())) + f" · largest {big[1]} at {etd(big[0])} {TZL}") if big else "none"),
    ]
    if haf_txt:
        rows.append(("D-RAP absorption", haf_txt))
    rows += [
        ("Protons ≥10 MeV", f"{fmt(pr.get('p10'), '{:.2f}')} pfu (24 h max {fmt(pr.get('p10_max24'), '{:.2f}')}; S1 at 10)"),
        ("NOAA scales now", f"R{sc.get('R', 0)} / S{sc.get('S', 0)} / G{sc.get('G', 0)}" + (f" · today R1–R2 {sc['r12_prob']}%, S1 {sc.get('s1_prob')}%" if sc.get("r12_prob") is not None else "")),
    ]
    return rows


def live0(sh, iono, wspr_now, now):
    kpn, sw, xr, sc = sh["kpn"], sh["sw"], sh["xr"], sh["sc"]
    lt = (iono or {}).get("latest") or {}

    def wspr_html(o):
        if not o:
            return '<span class="muted">unavailable</span>'
        mx = max(sum(v[k] for k in ("nvis", "reg", "long")) for v in o.values()) or 1
        h = []
        for name, f, code in P.BANDS:
            n = sum(o.get(code, {}).get(k, 0) for k in ("nvis", "reg", "long"))
            h.append(f'<div class="wb"><span class="wl">{name}</span><span class="wbar"><i style="width:{100 * n / mx:.0f}%"></i></span><span class="wn">{n}</span></div>')
        return "".join(h)
    return {"kp": f"{kpn:.1f}", "kp_s": "quiet" if kpn < 3 else "unsettled" if kpn < 4 else "active" if kpn < 5 else "storm",
            "bz": f"{sw['bz']:+.1f} nT" if sw.get("bz") is not None else "—",
            "bz_s": ("south — storm driver" if (sw.get("bz") or 0) <= -10 else "slightly south" if (sw.get("bz") or 0) < 0 else "north — calm") if sw.get("bz") is not None else "",
            "sw": f"{sw['speed']:.0f} km/s" if sw.get("speed") else "—",
            "sw_s": ("fast stream / CME" if (sw.get("speed") or 0) >= 500 else "normal") if sw.get("speed") else "",
            "xr": xr.get("xray_class", "—"), "xr_s": "background" if xr.get("xray_class", "A")[0] in "AB" else "flaring" if xr.get("xray_class", "A")[0] in "MX" else "low",
            "sc": f"R{sc.get('R', 0)} S{sc.get('S', 0)} G{sc.get('G', 0)}",
            "fof2": f"{lt['foF2']:.1f} MHz" if lt.get("foF2") else "—",
            "fof2_s": (f"MUF(3000) {lt['MUF(D)']:.1f} · {ago(lt.get('t_obs', lt.get('t')), now)}" if lt.get("MUF(D)") else "") + (" · approx." if iono and iono["approx"] else ""),
            "wspr_html": wspr_html(wspr_now)}


# ----------------------------------------------------------------------- HTML

def status_cell(b, compact=False):
    st = b["status"]
    lab = {"open": "Open", "marginal": "Marginal", "closed": "Closed", None: "—"}[st]
    sym = {"open": "●", "marginal": "◐", "closed": "○", None: ""}[st]
    heard = b.get("heard")
    h = ""
    if heard is not None:
        h = f'<span class="heard" title="WSPR spots, last hour">{heard}</span>' if heard else '<span class="heard none" title="no WSPR spots, last hour">0</span>'
    why = "" if compact or not b.get("why") else f'<span class="why">{escape(b["why"])}</span>'
    return f'<td class="st {st or "na"}"><span class="sym" aria-hidden="true">{sym}</span> {lab}{h}{why}</td>'


def picker(active):
    items = [f'<a href="/"{" class=on" if active == 0 else ""}>All</a>']
    for r in RG.REGIONS:
        n = r["id"]
        items.append(f'<a href="/r{n}/" title="Region {n} · {escape(r["nick"])}"{" class=on" if active == n else ""}>{n}</a>')
    return '<nav class="picker" aria-label="Choose a FEMA region"><span class="muted small">Region</span>' + "".join(items) + "</nav>"


def page_head(title, desc, body_attrs, brand, stamp, active):
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(title)}</title>
<meta name="description" content="{escape(desc)}">
<link rel="stylesheet" href="/assets/site.css">
<link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16'><circle cx='8' cy='8' r='6' fill='%23257de0'/></svg>">
<script data-goatcounter="https://hffairclouds.goatcounter.com/count" async src="//gc.zgo.at/count.js"></script>
</head><body {body_attrs}>
<header class="top"><div class="wrap">
<div class="brand"><a href="/" class="home"><span class="dot"></span>HF Conditions</a> <span class="muted">· {brand}</span></div>
<div class="stamp">{stamp} <a href="#about">how it's made</a></div>
{picker(active)}
</div></header>
<main class="wrap">
<div id="newer" class="newer" hidden>A newer update is available. <a href="">Reload</a></div>
"""


def tiles_html(l, iono_name=None, wspr_label="the U.S."):
    fof2 = (f'<div class="tile"><div class="tl">foF2 · {escape(iono_name)}</div><div class="tv">{l["fof2"]}</div><div class="ts">{l["fof2_s"]}</div></div>'
            if iono_name else "")
    return f"""<section class="card"><h2>Right now <span class="live-dot"></span><span class="muted small" id="live-age">update values · live every 5 min</span></h2>
<div class="tiles">
<div class="tile"><div class="tl">Kp (planetary)</div><div class="tv" id="t-kp">{l['kp']}</div><div class="ts" id="t-kp-s">{l['kp_s']}</div></div>
<div class="tile"><div class="tl">Solar wind Bz</div><div class="tv" id="t-bz">{l['bz']}</div><div class="ts" id="t-bz-s">{l['bz_s']}</div></div>
<div class="tile"><div class="tl">Solar wind speed</div><div class="tv" id="t-sw">{l['sw']}</div><div class="ts" id="t-sw-s">{l['sw_s']}</div></div>
<div class="tile"><div class="tl">X-ray (flares)</div><div class="tv" id="t-xr">{l['xr']}</div><div class="ts" id="t-xr-s">{l['xr_s']}</div></div>
<div class="tile"><div class="tl">NOAA scales</div><div class="tv" id="t-sc">{l['sc']}</div><div class="ts">radio blackout / radiation / geomagnetic</div></div>
{fof2}</div>
<div class="wsprlive"><div class="tl">WSPR activity touching {wspr_label}, last 30 min <span class="muted" id="w-age"></span></div><div id="wspr-bars" class="wbars">{l['wspr_html']}</div></div>
</section>"""


def shared_sections(sh):
    """NOAA alerts and the 3-day / 27-day outlooks: the same for every page."""
    o = []
    a = o.append
    a('<h2 class="sect">Outlook</h2><section class="grid2"><div class="card"><h2>3-day outlook</h2><div class="days">')
    for d in sh["days3"]:
        a(f'<div class="day d-{d["word"].lower()}"><div class="dd">{d["label"]}</div><div class="dw">{d["word"]}</div>'
          f'<div class="ts">Kp max {d["kp"]}<br>R1–R2 {d["r12"]} · R3+ {d["r3"]}<br>S1+ {d["s1"]}</div></div>')
    a(f'</div><p class="note">{escape(sh["f3"].get("geo_rationale", ""))}</p></div><div class="card"><h2>NOAA alerts in effect</h2>')
    if sh["al"]:
        a('<ul class="alerts">')
        for al in sh["al"][:8]:
            mean = alert_meaning(al["head"])
            vt = f' · valid to {etd(al["valid_to"])}' if al["valid_to"] else ""
            a(f'<li><b>{escape(al["kind"])}:</b> {escape(al["head"])} <span class="muted small">({etd(al["time"])} {TZL}{vt})</span>' + (f'<br><span class="mean">{escape(mean)}</span>' if mean else "") + '</li>')
        a('</ul>')
    else:
        a('<p class="muted">No SWPC alerts, warnings or watches in effect.</p>')
    a('</div></section>')
    a('<section class="grid2"><div class="card"><h2>Solar flux, last 30 days <span class="muted small">' + escape(sh["sfi_trend"]) + '</span></h2>' + sfi_chart(sh) +
      '<p class="note">Higher flux supports 15 m and up. Under 90 is low; over 150 is high.</p></div>')
    a('<div class="card"><h2>27-day outlook <span class="muted small">storm dates repeat with the sun\'s rotation</span></h2><div class="tablewrap"><table class="mini"><thead><tr><th>Date</th><th>Flux</th><th>Ap</th><th>Kp max</th></tr></thead><tbody>')
    today = datetime.now(ET).date()
    for d, flux, ap, kpm in [r for r in sh["o27"] if r[0] >= today][:14]:
        cls = ' class="hot"' if kpm >= 5 else (' class="warm"' if kpm >= 4 else "")
        a(f'<tr{cls}><td>{d:%a %b %-d}</td><td class="num">{flux}</td><td class="num">{ap}</td><td class="num">{kpm}{" ⚠" if kpm >= 5 else ""}</td></tr>')
    a('</tbody></table></div></div></section>')
    return "".join(o)


def sfi_chart(sh):
    now = datetime.now(timezone.utc)
    s30 = sh["sf"].get("sfi_30", [])
    return C.line_chart([("SFI", "--s1", s30)], now - timedelta(days=30), now, hlines=[(90, "low")],
                        title="Solar flux, last 30 days", gap_s=3 * 86400, tick_every=7) if s30 else '<p class="muted">No data.</p>'


def trends_section(sh, now):
    s30 = sh["sf"].get("sfi_30", [])
    chart_kp = C.kp_bars(sh["kp3"], now - timedelta(days=7), now)
    chart_sfi = C.line_chart([("SFI", "--s1", s30)], now - timedelta(days=30), now, hlines=[(90, "low")],
                             title="Solar flux, last 30 days", gap_s=3 * 86400, tick_every=7) if s30 else '<p class="muted">No data.</p>'
    return f'''<section class="card"><h2>Trends</h2>
<h3>Planetary Kp, last 7 days <span class="muted small">5+ is a storm</span></h3>{chart_kp}
<div class="legend"><span class="bar sw"></span>quiet–unsettled<span class="bar-active sw"></span>active (4)<span class="bar-storm sw"></span>storm (5+)</div>
<h3>Solar flux (SFI), last 30 days <span class="muted small">{escape(sh["sfi_trend"])}</span></h3>{chart_sfi}
<p class="note">Higher flux supports 15 m and up. Under 90 is low; over 150 is high.</p></section>'''


def tail_sections(srcs, errs):
    about = ABOUT.replace("{{FETCHED}}", srcs).replace("{{ERRORS}}", f'<ul class="muted small">{errs}</ul>' if errs else "")
    return GLOSSARY + about + f'''</main>
<footer class="wrap foot"><img class="mars-mark" src="/assets/mars-logo.png" alt="MARS emblem" width="40" height="40" loading="lazy">Updated automatically every 10 minutes for amateur and MARS operators · maintained by Wayne Harris · <a href="https://github.com/GROL2026/hf-propagation">source</a> · <a href="/api/v1/">data API (JSON)</a><br><span class="muted">Unofficial personal project; not an official Army MARS product.</span></footer>
<script src="/assets/live.js" defer></script>
<script src="/assets/iono.js" defer></script>
</body></html>'''


def fetched_lists(fetched, errors):
    import re
    seen = {}
    for k, v in fetched.items():        # one entry per source, not one per region
        k = re.sub(r" (R\d+|U\.S\.)(?= |$)", "", k)
        seen[k] = max(seen.get(k, v), v)
    srcs = ", ".join(f"{escape(k)} ({et(v)} {TZL})" for k, v in sorted(seen.items()))
    first = {}
    for k, m in errors:
        first.setdefault(k, m)
    errs = "".join(f"<li>{escape(_err_text(k, m))}</li>" for k, m in first.items())
    return srcs, errs


def _err_text(label, msg):
    """One line per failed source. A GIRO miss is a failed request, not proof the station is down."""
    import re
    m = re.match(r"GIRO ([A-Z0-9]+)", label)
    if not m:
        return f"{label}: unavailable this run"
    why = "timed out" if "time" in msg.lower() else "failed"
    last = S._last_load().get(m.group(1), {}).get("t")
    when = ""
    if last:
        try:
            when = f" Latest saved reading: {datetime.fromisoformat(last):%H:%M} UTC."
        except ValueError:
            pass
    return f"{label}: GIRO request {why} this run; the station may be fine.{when}"


with open(os.path.join(HERE, "about.html")) as _f:
    ABOUT = _f.read()


def load_map():
    """The FEMA map SVG; drawn from public state outlines on first use (gen/make_map.py)."""
    path = os.path.join(HERE, "fema-map.svg")
    if not os.path.exists(path):
        try:
            import urllib.request
            import make_map
            src = os.path.join("/tmp", "us-states.json")
            req = urllib.request.Request(make_map.GEOJSON_URL, headers={"User-Agent": S.UA})
            with urllib.request.urlopen(req, timeout=60) as r, open(src, "wb") as f:
                f.write(r.read())
            make_map.main(src, path)
        except Exception as e:  # the overview still works without the map
            S.ERRORS.append(("State outlines for the map", str(e)))
            return '<p class="muted">Map unavailable this run.</p>'
    with open(path) as f:
        return f.read()


MAP_SVG = load_map()

GLOSSARY = '''<section class="card"><details><summary><h2>What these numbers mean</h2></summary><div class="gloss">
<p><b>SFI (10.7 cm solar flux)</b> — overall solar activity. Under 90 low, 90–150 moderate, over 150 high. Higher SFI opens 15, 12 and 10 m more often.</p>
<p><b>Kp (0–9)</b> — disturbance of Earth's magnetic field over 3 hours. 0–2 quiet, 3–4 unsettled/active, 5+ storm (G1 and up). Northern regions feel storms first.</p>
<p><b>Bz</b> — north/south direction of the solar wind's magnetic field. Strongly south (−10 nT or lower) for an hour or more drives storms; it is the 30–60 minute early warning.</p>
<p><b>Solar wind speed</b> — 300–400 km/s is normal; 500+ means a fast stream or CME and a likely Kp rise.</p>
<p><b>X-ray class (A, B, C, M, X)</b> — flare brightness, each step ×10. M and X flares black out daytime HF from the bottom up.</p>
<p><b>D-RAP</b> — NOAA's estimate of the highest frequency suffering 1 dB of D-layer absorption. Bands below it are absorbed.</p>
<p><b>NOAA R / S / G</b> — radio blackout, solar radiation storm, geomagnetic storm, each 1 (minor) to 5 (extreme).</p>
<p><b>foF2</b> — highest frequency that reflects straight down from the F2 layer. A band works for in-state NVIS only if it is below foF2.</p>
<p><b>MUF(3000)</b> — highest usable frequency for a ~1,900 mi single hop. Path MUF is lower for shorter paths.</p>
<p><b>hmF2</b> — height of the F2 peak. Higher layer, longer single hop.</p>
<p><b>fmin</b> — lowest frequency with an echo on the ionogram. It rises with D-layer absorption (daytime, flares, storms). If it is above 5 MHz and more than 1.5 times the foF2 the IRI model expects, the “echo” is interference and the site ignores that reading.</p>
<p><b>fxI</b> — top of the F trace, including the X-mode echo. Normally about 0.5–0.7 MHz above foF2.</p>
<p><b>M(3000)</b> — MUF(3000) ÷ foF2. Falls as the F2 layer rises.</p>
<p><b>h′F, h′F2, h′E, h′Es</b> — lowest virtual height of each trace: the echo-delay height, always at or above the true height.</p>
<p><b>FF, QF</b> — frequency and range spread of the F trace. Large values mean spread-F: a rough layer that smears and flutters signals.</p>
<p><b>MUF by distance</b> — the highest usable frequency for a single hop of 100–3,000 km, measured by the ionosonde. Pick a band at or below ~85% of it.</p>
<p><b>foF1, foE, hmE, yF2, B0, B1</b> — other layer values from the ionogram: F1 and E critical frequencies, E height, F2 half-thickness, and the IRI bottom-side thickness and shape.</p>
<p><b>foEs</b> — sporadic-E. Values above ~7 MHz can open 10 m and 6 m for 500–1,300 mi.</p>
<p><b>TEC</b> — total electrons overhead. More electrons, higher usable frequencies.</p>
<p><b>Confidence score</b> — how sure the ionosonde's autoscaling is: 70%+ good, 40–69% fair, under 40% treat with caution.</p>
<p><b>WSPR</b> — automated low-power beacons that report who hears whom. A spot count is direct proof a band was open on that path.</p>
<p><b>Rules of thumb</b> — MUF(3000) above ~14 MHz: 20 m open for long paths; above ~21 MHz: 15 m too. foF2 below 3.5 MHz at night: 80 m NVIS fails, use 160 m. Kp 5+: drop a band. Sudden daytime fade with no storm: check for an M/X flare; it usually recovers within an hour.</p>
</div></details></section>'''


# ----------------------------------------------------- full ionosonde readout

ION_GROUPS = [
    ("F2 layer · the main HF reflector", [
        ("foF2", "foF2", "MHz", 2, "Highest frequency reflected straight up. Sets the top NVIS band."),
        ("foF2p", "foF2 · IRI model", "MHz", 2, "What the IRI model expects for foF2 (no-storm option). Measured well above or below it means an enhanced or depressed ionosphere."),
        ("MUF(D)", "MUF(3000)", "MHz", 1, "Highest usable frequency for a ~1,900 mi single hop."),
        ("M(D)", "M(3000)", "", 2, "MUF(3000) ÷ foF2. Usually 3–3.5; it falls as the layer rises."),
        ("fxI", "fxI", "MHz", 2, "Top of the F trace. Normally about 0.5–0.7 MHz above foF2; a bigger gap suggests spread-F."),
        ("hmF2", "hmF2", "km", 0, "True height of the F2 peak. Higher layer, longer single hop."),
        ("h`F2", "h′F2", "km", 0, "Lowest virtual (echo-delay) height of the F2 trace."),
        ("h`F", "h′F", "km", 0, "Lowest virtual height of any F trace."),
        ("yF2", "yF2", "km", 0, "Half-thickness of the F2 layer (parabolic fit)."),
    ]),
    ("Spread-F and spread-E", [
        ("FF", "FF", "MHz", 2, "Frequency spread between the F2 and fxI traces. Large values mean spread-F: a rough, scattering layer."),
        ("QF", "QF", "km", 0, "Range spread of the F trace. Large values mean spread-F; signals arrive smeared and flutter."),
        ("FE", "FE", "MHz", 2, "Frequency spread beyond foE."),
        ("QE", "QE", "km", 0, "Range spread of the E trace."),
    ]),
    ("F1 layer · daytime only", [
        ("foF1", "foF1", "MHz", 2, "F1 critical frequency. Seen by day, mostly in summer."),
        ("foF1p", "foF1 · predicted", "MHz", 2, "Model value for this hour. Shown when no F1 trace is measured."),
        ("hmF1", "hmF1", "km", 0, "Height of the F1 peak."),
        ("yF1", "yF1", "km", 0, "Half-thickness of the F1 layer."),
    ]),
    ("E layer and sporadic-E", [
        ("foE", "foE", "MHz", 2, "E layer critical frequency. Daytime only; sets the lowest daytime skip."),
        ("foEp", "foE · predicted", "MHz", 2, "Model value for this hour. Shown when no E trace is measured."),
        ("hmE", "hmE", "km", 0, "Height of the E peak."),
        ("h`E", "h′E", "km", 0, "Lowest virtual height of the E trace."),
        ("yE", "yE", "km", 0, "Half-thickness of the E layer."),
        ("foEs", "foEs", "MHz", 2, "Sporadic-E. Above ~7 MHz it can open 10 m and 6 m for 500–1,300 mi."),
        ("fbEs", "fbEs", "MHz", 2, "Blanketing frequency of sporadic-E: below it Es hides the layers above."),
        ("h`Es", "h′Es", "km", 0, "Lowest virtual height of the sporadic-E trace."),
    ]),
    ("Absorption, profile and content", [
        ("fmin", "fmin", "MHz", 2, "Lowest frequency that returns an echo. Rises with D-layer absorption: by day, in flares and storms."),
        ("fminF", "fmin · F", "MHz", 2, "Lowest frequency of an F-layer echo."),
        ("fminE", "fmin · E", "MHz", 2, "Lowest frequency of an E-layer echo."),
        ("fminEs", "fmin · Es", "MHz", 2, "Lowest frequency of a sporadic-E echo."),
        ("B0", "B0", "km", 1, "Thickness of the bottom side of the F2 layer (IRI model input)."),
        ("B1", "B1", "", 2, "Shape of the bottom-side F2 profile (IRI model input)."),
        ("TEC", "TEC", "TECU", 1, "Electrons in a column overhead. More electrons, higher usable frequencies."),
    ]),
]

MUFD_KM = (100, 200, 400, 600, 800, 1000, 1500, 3000)


def _fmtv(v, nd):
    return "—" if v is None else (f"{v:,.{nd}f}" if nd else f"{v:,.0f}")


from explain import EXPLAIN
import analyst as AN


def _delta(v, typ):
    """Now vs the typical value for this hour: ('+43%', 'up') / ('-12%', 'down') / ('in line', 'flat')."""
    if v is None or typ is None or typ < 1:
        return "—", ""
    pct = (v - typ) / typ * 100
    if abs(pct) < 10:
        return "in line", "flat"
    return f"{pct:+.0f}%", "up" if pct > 0 else "down"


def ionosonde_table(iono, now):
    """Every scaled characteristic from the ionogram: headline tiles, then now / vs typical / 24 h range bar / meaning."""
    lt, rows = iono["latest"] or {}, iono["rows"]
    d1 = now - timedelta(hours=24)
    tiles = []
    for key, label, unit, nd in (("foF2", "foF2", "MHz", 2), ("MUF(D)", "MUF 3,000 km", "MHz", 1), ("hmF2", "hmF2", "km", 0), ("fmin", "fmin", "MHz", 2)):
        v = lt.get(key)
        if v is None:
            continue
        txt, cls = _delta(v, tod_median(rows, now, key))
        tiles.append(f'<div class="tile"><span class="tl">{label}</span><span class="tv"><b>{_fmtv(v, nd)}</b> <span class="u">{unit}</span></span><span class="dl {cls}">{txt} vs typical</span></div>')
    o = ['<div class="tiles">' + "".join(tiles) + '</div>' if tiles else '',
         '<div class="tablewrap"><table class="ionotab"><thead><tr><th>Parameter</th><th>Now</th><th>vs typical</th><th>Last 24 h</th><th>Typical now</th><th class="iw">What it tells you</th></tr></thead><tbody>']
    silent = []
    for gname, items in ION_GROUPS:
        body = []
        for key, label, unit, nd, why in items:
            v = lt.get(key)
            vals = [r[key] for r in rows if r.get(key) is not None and d1 <= r["t"] <= now and not S.false_trace(r)
                    and (key != "foF2" or good(r))]
            typ = tod_median(rows, now, key)
            if v is None:
                if vals or typ is not None:
                    silent.append(label)                  # reported earlier today, nothing right now
                continue
            txt, cls = _delta(v, typ)
            if len(vals) >= 2:
                lo, hi = min(vals), max(vals)
                pos = 50 if hi == lo else max(0, min(100, (v - lo) / (hi - lo) * 100))
                bar = (f'<span class="rb"><i style="left:{pos:.0f}%"></i></span>'
                       f'<span class="rt">{_fmtv(lo, nd)}–{_fmtv(hi, nd)}</span>')
            else:
                bar = "—"
            ex = EXPLAIN.get(key)
            nm = (f'<button type="button" class="xb" aria-expanded="false" title="{escape(why)}">{escape(label)}</button>' if ex else escape(label))
            body.append(f'<tr class="pr"><th>{nm}</th><td class="nw"><b>{_fmtv(v, nd)}</b> <span class="u">{unit}</span></td>'
                        f'<td class="dl {cls}">{txt}</td><td class="rg">{bar}</td><td class="nw">{_fmtv(typ, nd)}</td><td class="iw">{escape(why)}</td></tr>')
            if ex:
                body.append(f'<tr class="xp" hidden><td colspan="6"><dl><dt>What it is</dt><dd>{escape(ex[0])}</dd><dt>How to read it</dt><dd>{escape(ex[1])}</dd><dt>Why it matters on HF</dt><dd>{escape(ex[2])}</dd></dl></td></tr>')
        if body:
            o.append(f'<tr class="grp"><th colspan="6">{escape(gname)}</th></tr>' + "".join(body))
    o.append('</tbody></table></div>')
    if silent:
        o.append(f'<p class="note"><b>No trace right now:</b> {", ".join(escape(x) for x in silent)}. These appear only when the ionosonde can scale them (F1 and E by day, Es when sporadic-E is present).</p>')
    o.append('<p class="note">Tap or click any parameter name for a full explanation. The bar shows where the current value sits within the last 24 h range. “vs typical” compares with the median for this hour over 3 days; within 10% is shown as in line.</p>')
    return "".join(o)


def _mufd_model(iono):
    """No measured D row (backup data, or GIRO's MUF service has nothing recent): estimate from foF2, MUF(3000) and hmF2."""
    cur = iono["latest"] or iono.get("last_any") or {}
    if not cur.get("foF2"):
        return None
    pts, o = [], ['<div class="tablewrap"><table class="ionotab mufd"><thead><tr><th>Ground distance</th><th>MUF (estimate)</th><th>Best band*</th></tr></thead><tbody>']
    for d in MUFD_KM:
        v = P.path_muf(cur["foF2"], cur.get("MUF(D)"), cur.get("hmF2"), d)
        pts.append((d, v))
        ok = [n for n, f, _c in P.BANDS if v and f <= 0.85 * v]
        o.append(f'<tr><th>{d:,} km <span class="muted small">{round(d / 1.609):,} mi</span></th><td><b>{_fmtv(v, 1)}</b> <span class="u">MHz</span></td><td>{ok[-1] if ok else "none"}</td></tr>')
    o.append('</tbody></table></div>')
    bl = [(f, n) for n, f, _c in P.BANDS if n in ("80 m", "40 m", "20 m", "15 m")]
    chart = C.dist_chart([("estimate", "--s1", "", pts)], hlines=bl)
    return ("estimated", "".join(o) + chart + '<p class="note">An estimate, not an ionogram reading: this region has no recent multi-distance MUF from an ionosonde, so the values are scaled from foF2, MUF(3000) and layer height with the secant law. *Highest band at or below 85% of the MUF.</p>')


def mufd_section(iono, now):
    """Measured MUF at each ground distance (the D row at the foot of the GIRO ionogram): table and chart."""
    lt, rows = iono["latest"] or {}, iono["rows"]
    d1 = now - timedelta(hours=24)
    if not any(lt.get(f"MUF{d}") for d in MUFD_KM):      # GIRO's MUF service can run minutes to hours behind the newest ionogram
        lt = next((r for r in reversed(rows) if good(r) and r["t"] <= now and now - r["t"] < timedelta(hours=12)
                   and any(r.get(f"MUF{d}") for d in MUFD_KM)), {})
        if not lt:
            return _mufd_model(iono)
    t_src = lt.get("t_obs", lt.get("t"))
    behind = (now - t_src) > timedelta(minutes=45)
    o = ['<div class="tablewrap"><table class="ionotab mufd"><thead><tr><th>Ground distance</th><th>Now</th><th>Last 24 h</th><th>Typical now</th><th>Best band*</th></tr></thead><tbody>']
    now_pts, typ_pts = [], []
    for d in MUFD_KM:
        k = f"MUF{d}"
        v = lt.get(k)
        vals = [r[k] for r in rows if r.get(k) is not None and d1 <= r["t"] <= now and good(r)]
        typ = tod_median(rows, now, k)
        now_pts.append((d, v))
        typ_pts.append((d, typ))
        best = "—"
        if v:
            ok = [n for n, f, _c in P.BANDS if f <= 0.85 * v]
            best = ok[-1] if ok else "none"
        rng = f"{min(vals):.1f}–{max(vals):.1f}" if len(vals) >= 2 else "—"
        o.append(f'<tr><th>{d:,} km <span class="muted small">{round(d / 1.609):,} mi</span></th><td><b>{_fmtv(v, 1)}</b>{" <span class=u>MHz</span>" if v else ""}</td>'
                 f'<td>{rng}</td><td>{_fmtv(typ, 1)}</td><td>{best}</td></tr>')
    o.append('</tbody></table></div>')
    bl = [(f, n) for n, f, _c in P.BANDS if n in ("80 m", "40 m", "20 m", "15 m")]
    chart = C.dist_chart([("now", "--s1", "", now_pts), ("typical", "--s2", "5 4", typ_pts)], hlines=bl)
    stamp = (f'<p class="note"><b>Reading {etd(t_src)} {TZL} ({ago(t_src, now)}).</b>'
             + (' GIRO’s multi-distance MUF service is running behind the ionosonde right now; the 3,000 km value in the readout below is current.' if behind else '') + '</p>')
    return ("measured", stamp + "".join(o) + chart + ('<p class="note">Measured by the ionosonde: the maximum usable frequency for a single hop of each ground distance (GIRO’s “D” row). '
                                 '“Typical now” is the median at this hour over 3 days. *Highest band at or below 85% of the MUF, the usual working margin. Dotted lines mark band frequencies.</p>'))


def iono_links(code):
    return (f'<a href="https://lgdc.uml.edu/ionoweb/latest?&ursiCode={code}" rel="noopener">latest ionogram</a> · '
            f'<a href="https://giro.uml.edu/didbase/" rel="noopener">archive</a>')


def network_section(now, current=None, full=True):
    """Latest reading from every ionosonde the site uses (and Guam), side by side."""
    primary = {}
    for R in RG.REGIONS:
        primary.setdefault(R["iono"][0], []).append(R["id"])
    codes = [c for c in RG.IONOSONDES if not c.startswith("GT")]
    o = ['<div class="tablewrap"><table class="ionotab net"><thead><tr><th>Station</th><th>foF2</th><th>MUF 3000</th><th>hmF2</th><th>fmin</th><th>fxI</th><th>M</th><th>Conf.</th><th>Reading</th></tr></thead><tbody>']
    for code in codes:
        name, _la, _lo = RG.IONOSONDES[code]
        rr = [r for r in giro_rows(code) if r.get("foF2") is not None and r["t"] <= now and not S.false_trace(r)]
        r = rr[-1] if rr else None
        old = r is None or now - r["t"] > timedelta(hours=2)
        regs = primary.get(code)
        sub = (f' <span class="muted small">Region{"s" if len(regs) > 1 else ""} {", ".join(map(str, regs))}</span>' if regs and full else "")
        cs = r.get("cs") if r else None
        conf = "—" if cs is None or cs < 0 else ("manual" if cs == 999 else f"{cs}%")
        cls = ' class="cur"' if code == current else (' class="stale"' if old else "")
        if r is None:
            o.append(f'<tr{cls}><th>{escape(name)} <span class="muted small">{code}</span>{sub}</th><td colspan="7" class="muted">{"GIRO did not answer at this update (rate-limited); the station may be fine. Retrying next update." if S.GIRO_STATE.get(code) == "empty" and any(code in str(e[0]) for e in S.ERRORS) else "no reading in the last 7 days"}</td><td class="small">{iono_links(code)}</td></tr>')
            continue
        o.append(f'<tr{cls}><th>{escape(name)} <span class="muted small">{code}</span>{sub}</th>'
                 f'<td><b>{_fmtv(r.get("foF2"), 2)}</b></td><td>{_fmtv(r.get("MUF(D)"), 1)}</td><td>{_fmtv(r.get("hmF2"), 0)}</td>'
                 f'<td>{_fmtv(r.get("fmin"), 2)}</td><td>{_fmtv(r.get("fxI"), 2)}</td><td>{_fmtv(r.get("M(D)"), 2)}</td><td>{conf}</td>'
                 f'<td class="small">{ago(r["t"], now)}{" · stale" if old else ""}{"<br>GIRO unreachable now; last good reading" if S.GIRO_STATE.get(code) == "cached" else ("<br>GIRO unreachable now; readings from earlier updates" if S.GIRO_STATE.get(code) == "cached_series" else "")}<br>{iono_links(code)}</td></tr>')
    o.append('</tbody></table></div><p class="note">Frequencies in MHz, heights in km, M = MUF(3000) ÷ foF2. Faded rows have no reading in the last 2 hours. '
             'Values are the stations’ own autoscaled readings (confidence under 40% is treated with caution). '
             'Data: Lowell GIRO Data Center (CC-BY-NC-SA 4.0) and the ionosonde operators — Alpena (AL945), Millstone Hill (MHJ45), Eglin AFB (EG931), Austin (AU930), '
             'Idaho National Lab (IF843), Pt. Arguello (PA836), Gakona (GA762) and Guam (GU513).</p>')
    return "".join(o)


# --------------------------------------------------------------- one region

FOLD = {
    "Weather that affects radio": "thunderstorm risk and NWS alerts by state",
    "Daylight and gray line": "sunrise, sunset and gray-line times",
    "Path outlook from": "best band to each major city, next 9 hours",
    "On the air: what WSPR heard": "live spots by band, last 30 minutes and 24 hours",
    "Trends": "flux, Kp and score history",
    "How did the last update do?": "forecast scorecard against WSPR",
}


def fold(html):
    """Wrap the long reference cards in <details open>; assets/iono.js closes them on phones."""
    out, i = [], 0
    pat = re.compile(r'<section class="card"><h2>(.*?)</h2>')
    while True:
        m = pat.search(html, i)
        if not m:
            out.append(html[i:]); break
        title = re.sub(r"<[^>]+>", "", m.group(1))
        pv = next((v for k, v in FOLD.items() if title.startswith(k)), None)
        end = html.find("</section>", m.end())
        if pv is None or end < 0:
            out.append(html[i:m.end()]); i = m.end(); continue
        out.append(html[i:m.start()])
        out.append(f'<section class="card"><details class="fd" open><summary><h2>{m.group(1)}</h2><span class="pv">{pv}</span></summary>')
        out.append(html[m.end():end] + '</details>')
        i = end
    return "".join(out)


def ai_age(region_id):
    """Small line showing when the AI text was written; assets/iono.js keeps the 'x min ago' live."""
    iso = AN.written_iso(region_id)
    if not iso:
        return ''
    return f'<p class="aiage muted small">Analysis written <time class="aiage-t" datetime="{iso}">{iso[11:16]} UTC</time></p>'


def build_region(R, sh, hist, now, slot_id):
    n = R["id"]
    set_tz(R["tz"])
    sql = RG.box_sql(R["boxes"])
    lab = f" R{n}"
    iono = ionosphere(R, now)
    obs = S.wspr_recent(sql, 1, lab)
    obs30 = S.wspr_recent(sql, 0.5, lab) if obs is not None else None
    hourly = S.wspr_hourly(sql, 24, lab)
    reps = hist.setdefault(str(n), {"reports": []})["reports"]
    score = scorecard(reps, sql, now, lab)

    center = R["center"]
    sun_el = P.sun_elevation(now, *center)
    dr = S.drap(sh["drap"], R["boxes"])
    haf = dr["haf"] if sun_el > -5 else 0.0
    au = S.aurora(sh["aur"], R["boxes"])
    kpn, f3 = sh["kpn"], sh["f3"]
    cur = iono["latest"] or forecast_iono(iono, now, now)
    now_table = band_table(cur, sun_el, haf, kpn, obs)

    windows = [{"label": "Now", "sub": f"{et(now)}", "table": now_table, "t0": now}]
    for i in range(1, 4):
        t0 = now + timedelta(hours=3 * i)
        t1 = t0 + timedelta(hours=3)
        mid = t0 + timedelta(minutes=90)
        iv = forecast_iono(iono, mid, now)
        kpf = kp_forecast_max(f3, t0, t1)
        el = P.sun_elevation(mid, *center)
        dark = "dark" if el < -6 else ("twilight" if el < 3 else "day")
        windows.append({"label": f"{et(t0, '%-I %p')}–{et(t1, '%-I %p')}", "sub": dark + (f", Kp {kpf:.0f}" if kpf is not None else ""),
                        "table": band_table(iv, el, 0.0, kpf or kpn), "t0": t0, "iv": iv, "kp": kpf})

    hub = R["hub"]
    paths = []
    for name, lat, lon in R["paths"]:
        d = P.gc_distance(hub[1], hub[2], lat, lon)
        mlat, mlon = P.midpoint(hub[1], hub[2], lat, lon)
        cells = []
        for w in windows:
            now_w = w["label"] == "Now"
            iv = cur if now_w else w["iv"]
            el = P.sun_elevation(w["t0"] + timedelta(minutes=0 if now_w else 90), mlat, mlon)
            pm = P.path_muf(iv.get("foF2"), iv.get("MUF(D)"), iv.get("hmF2"), d)
            if pm is None:
                cells.append("—"); continue
            k = kpn if now_w else (w.get("kp") or kpn)
            ok = [(bn, f) for bn, f, code in P.BANDS[:-1]
                  if P.band_status(f, pm, el, haf if now_w else 0, k, "nvis" if d < 500 else "reg")[0] == P.OPEN]
            if not ok:
                cells.append("none"); continue
            best = [bn for bn, f in ok if f <= 0.85 * pm]
            b0 = best[-1] if best else ok[0][0]
            rest = [bn for bn, f in ok if bn != b0][-2:]
            cells.append(b0 + (f" ({', '.join(rest)})" if rest else ""))
        paths.append({"name": name, "mi": round(d / 1.609), "cells": cells})

    # weather
    order = ["TSTM", "MRGL", "SLGT", "ENH", "MDT", "HIGH"]
    spc1, spc2 = {}, {}
    for stt in R["states"]:
        for geo, dst in ((sh["spc1"], spc1), (sh["spc2"], spc2)):
            best = None
            for la, lo in R["wx"].get(stt, []):
                cat = S.spc_category(geo, la, lo)
                if cat and (best is None or order.index(cat) > order.index(best)):
                    best = cat
            dst[stt] = best
    wx = sh["wx"]
    wx_by_state = {}
    for stt in R["states"]:
        if wx is None:
            wx_by_state[stt] = '<span class="muted">unavailable</span>'
            continue
        ev = {}
        for a_ in wx:
            if stt in a_["states"]:
                ev[a_["event"]] = ev.get(a_["event"], 0) + 1
        wx_by_state[stt] = ", ".join(f"{escape(k)}{' ×' + str(v) if v > 1 else ''}" for k, v in sorted(ev.items(), key=lambda x: -x[1])[:5])

    bans = sh["space_banners"] + region_banners(R, sh["sc"], sh["xr"], sh["pr"], haf, au, iono, obs, wx or [], spc1)
    score_v, reasons = sh["space"]
    score_v = score_v + (1 if any(b[1] in ("Severe weather in the region", "Aurora in the region") for b in bans) else 0)
    reasons = list(reasons) + [b[1].lower() for b in bans if b[1] in ("Severe weather in the region", "Aurora in the region")]
    word = word_for(score_v)

    nb, _ = best_bands(now_table["nvis"])
    rb, _ = best_bands(now_table["reg"])
    lb, _ = best_bands(now_table["long"])
    day = "Daytime" if sun_el > 3 else ("Twilight" if sun_el > -6 else "Night")
    summary = (f"{day} in Region {n}. Best bands now: <b>{nb or 'none'}</b> in-state, <b>{rb or 'none'}</b> regional, "
               f"<b>{lb or 'none'}</b> long haul. SFI {sh['sf'].get('sfi', '—')}, Kp {kpn:.1f}"
               + (f", foF2 {cur['foF2']:.1f} MHz" if cur.get("foF2") else "") + ("" if not iono["approx"] else " (approx.)") + ".")
    if sh["kp12"] is not None:
        summary += f" Forecast Kp max next 12 h: {sh['kp12']:.0f}" + (" — storm expected." if sh["kp12"] >= 5 else ".")
    hero_sub = (f"{day} in Region {n}." + (f" foF2 {cur['foF2']:.1f} MHz {iono['at']}" + (" (approx.)" if iono["approx"] else "") + "." if cur.get("foF2") else "")
                + (f" Forecast Kp max next 12 h: {sh['kp12']:.0f}" + (" — storm expected." if sh["kp12"] >= 5 else ".") if sh["kp12"] is not None else ""))

    sun = []
    for name, lat, lon in R["sun"]:
        ev = P.sun_events(lat, lon, now)
        r, s_ = ev.get("sunrise"), ev.get("sunset")
        sun.append({"name": name, "rise": et(r), "set": et(s_),
                    "gl_dawn": f"{et(ev.get('dawn'))}–{et(r + timedelta(minutes=30)) if r else '—'}",
                    "gl_dusk": f"{et(s_ - timedelta(minutes=30)) if s_ else '—'}–{et(ev.get('dusk'))}"})

    t72 = now - timedelta(hours=72)
    gr = [r for r in iono["rows"] if good(r) and t72 <= r["t"] <= now]
    chart_iono = C.line_chart([("foF2", "--s1", [(r["t"], r["foF2"]) for r in gr]),
                               ("MUF(3000)", "--s2", [(r["t"], r.get("MUF(D)")) for r in gr])],
                              t72, now, ymin=0, hlines=[(3.6, "80 m"), (7.15, "40 m"), (14.15, "20 m")],
                              unit=" MHz", title="foF2 and MUF(3000), last 72 hours")
    chart_hm = C.line_chart([("hmF2", "--s1", [(r["t"], r.get("hmF2")) for r in gr])], t72, now, unit=" km",
                            title="hmF2, last 72 hours")
    chart_fmin = C.line_chart([("fxI", "--s2", [(r["t"], r.get("fxI")) for r in gr]),
                               ("fmin", "--s1", [(r["t"], r.get("fmin")) for r in gr])], t72, now, ymin=0, unit=" MHz",
                              title="fmin and fxI, last 72 hours")
    hrs = [(now - timedelta(hours=h)).replace(minute=0, second=0) for h in range(23, -1, -1)]
    chart_wspr = C.heatmap(hourly, P.BANDS, hrs) if hourly is not None else '<p class="muted">WSPR data unavailable this run.</p>'

    scored = [r["score"] for r in reps[-48:] if r.get("score")]
    score_hist = (round(100 * sum(s["hit"] for s in scored) / max(1, sum(s["tot"] for s in scored))), len(scored)) if len(scored) >= 2 else None

    region_chips = [("foF2 · " + ("GloTEC backup" if iono["backup"] else iono["station"]["name"].split(",")[0]), f"{cur['foF2']:.1f}" if cur.get("foF2") else "—",
                     "MHz" + (" · approx." if iono["approx"] else "")),
                    ("MUF(3000)", f"{cur['MUF(D)']:.1f}" if cur.get("MUF(D)") else "—", "MHz, ~1,900 mi hop"),
                    ("Absorption", f"{dr['haf']:.0f} MHz" if dr["haf"] >= 1 else "none", "D-RAP, highest affected"),
                    ("Aurora here", f"{au.get('aurora_max', 0)}%", "max probability in region"),
                    ("WSPR spots (1 h)", f"{sum(sum(v.get(k, 0) for k in ('nvis', 'reg', 'long')) for v in (obs or {}).values()):,}" if obs is not None else "—", "paths touching region"),
                    ("Next gray line", next_gl(hub, now), f"at {hub[0].split(',')[0]}")]
    lt = iono["latest"] or {}
    l = live0(sh, iono, obs30, now)

    # ---------------- HTML
    states_txt = ", ".join(R["states"])
    nt = (datetime.now(ET) + timedelta(hours=1)).replace(minute=0)
    o = [page_head(f"HF Conditions · Region {n} · {R['nick']}",
                   f"HF propagation, space weather and on-air observations, updated every 10 minutes, for FEMA Region {n} ({states_txt}).",
                   f'data-report-id="{slot_id}" data-generated="{now.isoformat()}" data-region="{n}" data-box="{escape(sql)}" data-tz="{R["tz"]}" data-tzl="{TZL}"',
                   f"FEMA Region {n} · {escape(R['nick'])}",
                   f"Updated {now.astimezone(ET):%a %b %-d, %-I:%M %p} {TZL} · every 10 min", n)]
    a = o.append
    title = (f"Best now: <b>{nb or 'none'}</b> in-state · <b>{rb or 'none'}</b> regional · <b>{lb or 'none'}</b> long haul")
    a(PN.hero(sh, f'<span class="live-dot"></span>FEMA Region {n} · {escape(R["nick"])} · {day.lower()} · <span id="live-age">live every 5 min</span>',
              word, title, hero_sub + f' <span class="hmuted">{escape("; ".join(reasons).capitalize() + "." if reasons else "Quiet sun-Earth conditions.")} '
              f'{escape(states_txt)} · HQ {escape(hub[0])}</span>', region_chips, extra_first=True))
    for sev, head, text in bans:
        a(f'<div class="alert a-{sev}"><strong>{escape(head)}.</strong> {escape(text)}</div>')
    a(PN.wwv_card(sh))
    a(f'<h2 class="sect">HF in Region {n}</h2>')

    bt = now_table
    ai_fast = False
    try:
        facts = {"region": f"FEMA Region {n} ({R['nick']})", "time_local": f"{et(now)} {TZL}", "daylight": "day" if sun_el > 3 else ("twilight" if sun_el > -6 else "night"),
                 "ionosphere": {"ionosonde_fetch_status": {"ok": "ok", "cached": "GIRO unreachable at this build; last good reading reused, so the station itself may be working", "cached_series": "GIRO unreachable at this build; readings fetched at earlier builds reused, so the station itself may be working", "empty": "GIRO returned nothing at this build; the station may be fine"}.get(S.GIRO_STATE.get(iono["station"]["code"]), "unknown"), "source": iono["station"]["name"] if not iono["backup"] else "NOAA GloTEC backup (modelled, no ionosonde)",
                                "foF2_MHz": cur.get("foF2"), "MUF3000_MHz": cur.get("MUF(D)"), "hmF2_km": cur.get("hmF2"), "fmin_MHz": cur.get("fmin")},
                 "space": {"kp_now": kpn, "sfi": sh["sf"].get("sfi"), "d_layer_absorption_haf_MHz": round(haf, 1)},
                 "forecast_next_12h": [{"window": w["label"], "foF2": (w["iv"].get("foF2") if w.get("iv") else None), "kp": w.get("kp")} for w in windows[1:]],
                 "last_forecast_scorecard": ({"agreed": score["hit"], "of": score["tot"]} if score else None),
                 "noaa_alerts_active": [str(x)[:200] for x in (sh.get("al") or [])[:3]],
                 "paths_best_band_by_window": [{"to": pa["name"], "miles": pa["mi"], "best_now_then_3h_steps": pa["cells"]} for pa in paths],
                 "overall_rating": word, "best_bands_now": {"nvis": nb, "regional": rb, "long": lb},
                 "wspr_spots_last_hour": ({k: sum(v.get(ck, 0) for v in obs.values()) for ck, k in (("nvis", "nvis_100_500_km"), ("reg", "regional_500_1300_km"), ("long", "long_over_1300_km"))}
                                          if obs is not None else "unavailable")}
        sig = {"rating": word, "best": {"nvis": nb, "regional": rb, "long": lb}, "alerts": sorted(str(x.get("head")) for x in (sh.get("al") or [])),
               "kp": kpn, "foF2": cur.get("foF2"), "backup": iono["backup"]}
        gl_now = P.in_gray_line(hub[1], hub[2], now)
        ai = AN.analyze(n, facts, int(now.timestamp() // 60), fast=gl_now, sig=sig)
        ai_fast = gl_now
    except Exception:
        ai = None
    if ai:
        a('<section class="card analyst"><h2>Analyst’s read <span class="muted small">written by Claude from this page’s data · updated every 3 hours, every 10 minutes while the gray line is over the region’s HQ, and early when conditions change sharply · check the tables for exact values</span></h2>'
          + (f'<p class="al"><b>⚠ Alert:</b> {escape(ai["alert"])}</p>' if ai.get("alert") else '')
          + f'<p>{escape(ai["summary"])}</p><p><b>Changing:</b> {escape(ai["changes"])}</p><p><b>Watch:</b> {escape(ai["watch"])}</p>'
          + (f'<p><b>Sources:</b> {escape(ai["sources"])}</p>' if ai.get("sources") else '')
          + (f'<p><b>Last forecast:</b> {escape(ai["report_card"])}</p>' if ai.get("report_card") else '') + ai_age(n) + '</section>')
    a('<section class="card"><h2>Best bands now</h2><div class="best3">')
    for ckey, labl, rng, dist, _w in P.CLASSES:
        pick, others = best_bands(bt[ckey])
        muf = bt[ckey]["muf"]
        a(f'<div class="best"><div class="bl">{labl} <span class="muted">{rng}</span></div><div class="bv">{pick or "No band open"}</div>'
          f'<div class="ts">{("also " + ", ".join(others)) if others else "&nbsp;"}</div><div class="ts">path MUF ≈ {muf:.1f} MHz</div></div>' if muf else
          f'<div class="best"><div class="bl">{labl}</div><div class="bv">—</div><div class="ts">no ionosonde data</div></div>')
    a('</div><div class="tablewrap"><table class="bands"><thead><tr><th>Band</th>')
    for _k, labl, rng, *_ in P.CLASSES:
        a(f'<th>{labl}<br><span class="muted small">{rng}</span></th>')
    a('</tr></thead><tbody>')
    for name, f, code in P.BANDS:
        a(f'<tr><th>{name}</th>' + "".join(status_cell(bt[k]["bands"][code]) for k, *_ in P.CLASSES) + '</tr>')
    approx_note = (f" <b>Approximate:</b> {escape(iono['station']['name'])} is about {iono['dist_km'] / 1.609:,.0f} mi from the region"
                   + (f" and its readings are shifted {abs(iono['shift_h']):.1f} h to local solar time" if iono["shifted"] else "") + "." if iono["approx"] else "")
    a(f'''</tbody></table></div>
<p class="note">Predicted from {escape(iono['src'])} (foF2 {f"{cur['foF2']:.1f} MHz" if cur.get('foF2') else '—'}, MUF(3000) {f"{cur['MUF(D)']:.1f} MHz" if cur.get('MUF(D)') else '—'}), sun angle, D-region absorption and Kp.{approx_note} The small number is <b>WSPR spots in the last hour</b> on paths touching the region at that distance (ground wave under 60 mi excluded) — what is actually getting through. On regional and long paths, a band the model calls closed but heard from 6+ different stations is shown open. Treat in-state counts on 20 m and up with care: WSPR also picks up ground wave, scatter and high-altitude balloons.</p></section>''')

    a('<section class="card"><h2>Next 12 hours <span class="muted small">regional paths, 300–800 mi</span></h2><div class="tablewrap"><table class="bands"><thead><tr><th>Band</th>')
    for w in windows:
        a(f'<th>{escape(w["label"])}<br><span class="muted small">{escape(w["sub"])}</span></th>')
    a('</tr></thead><tbody>')
    for name, f, code in P.BANDS[:-1]:
        a(f'<tr><th>{name}</th>' + "".join(status_cell(w["table"]["reg"]["bands"][code], compact=True) for w in windows) + '</tr>')
    a('<tr class="sum"><th>Best NVIS</th>' + "".join(f'<td>{best_bands(w["table"]["nvis"])[0] or "—"}</td>' for w in windows) + '</tr>')
    a('<tr class="sum"><th>Best long haul</th>' + "".join(f'<td>{best_bands(w["table"]["long"])[0] or "—"}</td>' for w in windows) + '</tr>')
    a('</tbody></table></div><p class="note">Later windows blend the current reading with the median of the last 3 days at the same hour, then apply forecast Kp and sun angle. Guidance, not measurement.</p></section>')

    a(f'<section class="card"><h2>Path outlook from {escape(hub[0])} <span class="muted small">FEMA Region {n} HQ</span></h2><div class="tablewrap"><table class="paths"><thead><tr><th>To</th><th>Distance</th>')
    for w in windows:
        a(f'<th>{escape(w["label"])}</th>')
    a('</tr></thead><tbody>')
    for p in paths:
        a(f'<tr><th>{escape(p["name"])}</th><td class="num">{p["mi"]:,} mi</td>' + "".join(f'<td>{escape(x)}</td>' for x in p["cells"]) + '</tr>')
    a('</tbody></table></div><p class="note">Best band first, then other usable bands. Short paths (under ~300 mi) need a band below foF2 (NVIS); longer paths can use up to about 85% of the path MUF.</p></section>')

    cs = lt.get("cs")
    conf = "manual scaling" if cs == 999 else (f"{cs}% ({'good' if cs >= 70 else 'fair' if cs >= 40 else 'low'})" if cs is not None and cs >= 0 else "unknown")
    hr = iono["hour_range"]
    if iono["backup"]:
        a('<section class="card"><h2>Ionosphere (GPS-derived) <span class="muted small">NOAA GloTEC · backup, no ionosonde reading</span></h2><div class="tiles">')
    else:
        a(f'<section class="card"><h2>Ionosphere (measured) <span class="muted small">{escape(iono["station"]["name"])} ionosonde · GIRO</span></h2><div class="tiles">')
    for labl, key, unit in (("foF2", "foF2", " MHz"), ("MUF(3000)", "MUF(D)", " MHz"), ("hmF2", "hmF2", " km"), ("foE", "foE", " MHz"), ("foEs", "foEs", " MHz"), ("TEC", "TEC", " TECU")):
        v = lt.get(key)
        a(f'<div class="tile"><div class="tl">{labl}</div><div class="tv">{(f"{v:.1f}" if isinstance(v, float) else "—")}<span class="u">{unit if v else ""}</span></div></div>')
    shift_txt = (f" Readings are shifted {abs(iono['shift_h']):.1f} h to Region {n}'s local solar time (the station is {iono['dist_km'] / 1.609:,.0f} mi away)." if iono["shifted"]
                 else (f" The station is {iono['dist_km'] / 1.609:,.0f} mi from the region's center." if iono["approx"] else ""))
    t_obs = lt.get("t_obs", lt.get("t"))
    if iono["backup"]:
        a(f'</div><p class="note">Estimate for {etd(t_obs)} {TZL} ({ago(t_obs, now)}) at the region\'s center, from NOAA SWPC\'s GloTEC: GPS signals '
          'from ground receivers and satellites, combined with the IRI model every 10 minutes. It is the backup when none of the '
          'region\'s ionosondes has a reading in the last 2 hours. foF2 comes from GloTEC\'s peak density and MUF(3000) from its peak height. '
          'foE and foEs are not available from GloTEC.</p>')
    else:
        a(f'</div><p class="note">Reading {etd(t_obs)} {TZL} ({ago(t_obs, now)}), autoscaling confidence {conf}.'
          + (f' In the last hour foF2 ranged {hr[0]:.1f}–{hr[1]:.1f} MHz.' if hr else "") + shift_txt + ' foE / foF1 read “—” at night.</p>')
    a(chart_iono)
    a('<p class="note">foF2 sets the highest NVIS band; MUF(3000) is the limit for a ~1,900 mi hop. Dotted lines mark the 80 m, 40 m and 20 m bands.</p>')
    mf = mufd_section(iono, now)
    if mf:
        kind, mhtml = mf
        a(f'<h3>MUF by distance <span class="muted small">'
          + (f'{escape(iono["station"]["name"])} · measured, 100–3,000 km' if kind == "measured" else 'estimated, 100–3,000 km') + '</span></h3>')
        a(mhtml)
    if not iono["backup"]:
        _fv = lt.get("foF2")
        _dt = _delta(_fv, tod_median(rows_ := iono["rows"], now, "foF2"))[0] if _fv is not None else ""
        a(f'<details class="fd" open><summary><h3>Full ionosonde readout <span class="muted small">{escape(iono["station"]["name"])} · every value from the ionogram</span></h3>'
          f'<span class="pv">{f"foF2 {_fv:.2f} MHz · {_dt} vs typical · tap for all values" if _fv is not None else "all scaled values, with explanations"}</span></summary>')
        mdl = S.GIRO_META.get(iono["station"]["code"], {}).get("model")
        a(f'<p class="note">{escape(iono["station"]["name"])} ({iono["station"]["code"]}) · ' + (f'{escape(mdl)} digisonde · ' if mdl else '')
          + f'{abs(iono["station"]["lat"]):.2f}°{"N" if iono["station"]["lat"] >= 0 else "S"} {abs(iono["station"]["lon"]):.2f}°{"E" if iono["station"]["lon"] >= 0 else "W"} · autoscaling confidence {conf}.</p>')
        a(ionosonde_table(iono, now))
        a(f'<p class="note">“—” means the ionosonde found no trace for that value (E and F1 vanish at night). “Typical now” is the median at this time of day over the last 3 days. '
          f'See the raw trace: {iono_links(iono["station"]["code"])}.</p>')
        a(chart_hm)
        a('<p class="note">hmF2: a higher F2 layer means longer single hops and a lower MUF(3000) ÷ foF2 ratio.</p>')
        a(chart_fmin)
        a('<p class="note">fmin: the lowest frequency that returns an echo. If it climbs toward 80 m or 40 m, those bands are being absorbed. fxI is the top of the F trace.</p>')
        a('</details>')
        a('<details class="fd" open><summary><h3>Other ionosondes right now</h3><span class="pv">reading age and foF2 at every station</span></summary>')
        a(network_section(now, current=iono["station"]["code"], full=False))
        a('</details>')
    a('''<figure class="map"><img id="kc2g" src="https://prop.kc2g.com/renders/current/mufd-normal-now.svg" alt="Map of current MUF(3000) over North America and the world from KC2G" loading="lazy">
<figcaption>Live MUF(3000) map from <a href="https://prop.kc2g.com/">KC2G</a> (ionosondes + IRI model), refreshed every 15 min.</figcaption></figure></section>''')

    a(f'<section class="card"><h2>On the air: what WSPR heard <span class="muted small">paths touching Region {n}</span></h2>'
      f'<h3>Last 30 minutes <span class="muted small" id="w-age"></span></h3><div id="wspr-bars" class="wbars">{l["wspr_html"]}</div>'
      f'<h3>Last 24 hours</h3>{chart_wspr}'
      f'<div class="legend"><span class="hm1 sw"></span>few<span class="hm3 sw"></span><span class="hm5 sw"></span>many spots per hour</div>'
      f'<p class="note">Each cell is one hour on one band. WSPR beacons run 24/7 at low power, so this shows when each band actually opened and closed. Source: <a href="https://wspr.live/">WSPR.live</a> (WSPRnet data).</p></section>')

    names = {None: '<span class="muted">none</span>', "TSTM": "general thunder", "MRGL": "marginal severe",
             "SLGT": "<b>slight severe</b>", "ENH": "<b>enhanced severe</b>", "MDT": "<b>MODERATE severe</b>", "HIGH": "<b>HIGH severe</b>"}

    def spc_txt(st, v):
        if sh["spc1"] is None:
            return '<span class="muted">unavailable</span>'
        if not R["wx"].get(st):
            return '<span class="muted">not covered</span>'
        return names.get(v, v)
    a('<section class="card"><h2>Weather that affects radio</h2><div class="tablewrap"><table class="wx"><thead><tr><th>State</th><th>Thunderstorm risk today (SPC)</th><th>Tomorrow</th><th>Active NWS alerts</th></tr></thead><tbody>')
    for stt in R["states"]:
        a(f'<tr><th>{RG.STATE_NAMES[stt]}</th><td>{spc_txt(stt, spc1.get(stt))}</td><td>{spc_txt(stt, spc2.get(stt))}</td><td>{wx_by_state.get(stt) or "<span class=muted>none</span>"}</td></tr>')
    a('</tbody></table></div><p class="note">Thunderstorms within ~200 mi raise the noise floor (QRN) on 160–40 m. Ice, high wind and severe storms threaten antennas and power, and often mean emergency-communications traffic. The SPC outlook covers the lower 48 only. Sources: NOAA SPC convective outlook, NWS alerts.</p></section>')

    a(f'<section class="card"><h2>Daylight and gray line <span class="muted small">{TZL}</span></h2><div class="tablewrap"><table class="mini"><thead><tr><th>Location</th><th>Next sunrise</th><th>Next sunset</th><th>Gray line (dawn)</th><th>Gray line (dusk)</th></tr></thead><tbody>')
    for s in sun:
        a(f'<tr><th>{escape(s["name"])}</th><td>{s["rise"]}</td><td>{s["set"]}</td><td>{s["gl_dawn"]}</td><td>{s["gl_dusk"]}</td></tr>')
    a('</tbody></table></div><p class="note">Gray line = civil twilight to ~30 min after sunrise, and ~30 min before sunset to civil dusk. Low bands (160/80/40 m) often reach unusually far along it.</p></section>')

    a('<section class="card"><h2>How did the last update do?</h2>')
    if score:
        t0 = datetime.fromisoformat(score["window"][0])
        a(f'<p>The {etd(t0)} {TZL} update\'s “next 3 hours” calls for {len(SCORE_BANDS)} bands × 3 distances, checked against what WSPR heard: <b>{score["hit"]} of {score["tot"]} agreed ({100 * score["hit"] // max(1, score["tot"])}%)</b>.')
        if score_hist:
            a(f' Over the last {score_hist[1]} scored updates: <b>{score_hist[0]}%</b>.')
        a('</p><p class="note">A call counts as right when a band predicted open/marginal had at least 3 WSPR spots at that distance, or a band predicted closed had fewer.</p>')
    else:
        a('<p class="muted">The scorecard starts once an update is 3 hours old.</p>')
    a('</section>')
    a('<h2 class="sect">Space weather</h2>')
    a(PN.hamqsl_panel(sh))
    a(PN.sun_section(sh, now))
    a(PN.field_section(sh, now))
    a(shared_sections(sh))
    srcs, errs = fetched_lists(S.FETCHED, S.ERRORS)
    a(tail_sections(srcs, errs))

    preds = {k: {str(code): now_table[k]["bands"][code]["status"] for _n, _f, code in P.BANDS} for k, *_ in P.CLASSES}
    last_t = datetime.fromisoformat(reps[-1]["time"]) if reps and reps[-1].get("time") else None
    if last_t is None or now - last_t >= timedelta(minutes=HISTORY_EVERY_MIN):
        reps.append({"id": slot_id, "time": now.isoformat(), "rating": word, "fof2": cur.get("foF2"), "preds": preds})
    hist[str(n)]["reports"] = reps[-HISTORY_KEEP:]
    summ = {"id": n, "nick": R["nick"], "hub": hub[0], "states": R["states"], "rating": word, "reasons": reasons,
            "best": {"nvis": nb, "regional": rb, "long": lb}, "step": band_step(rb),
            "ionosonde": iono["station"]["name"], "approx": iono["approx"], "stale": iono["stale"], "backup": iono["backup"],
            "foF2": lt.get("foF2"), "MUF3000": lt.get("MUF(D)"),
            "banners": [b[1] for b in bans if b not in sh["space_banners"]], "day": day,
            "score": score_hist[0] if score_hist else None}
    if AX:
        try:
            AX.capture_region(R, sh, locals(), globals())
        except Exception as e:  # noqa: BLE001
            print(f"API export, region {n}: {type(e).__name__}: {e}")
    return fold("".join(o)), summ


# ---------------------------------------------------------------- overview

def build_overview(sh, summaries, now, slot_id):
    set_tz("America/New_York")
    l = live0(sh, None, None, now)
    score_v, reasons = sh["space"]
    word = word_for(score_v)
    o = [page_head("HF Conditions · United States by FEMA region",
                   "HF propagation for all 10 FEMA regions, updated every 10 minutes: space weather, ionosonde-based band guidance and live WSPR observations.",
                   f'data-report-id="{slot_id}" data-generated="{now.isoformat()}" data-region="0" data-box="{escape(NATIONAL_SQL)}" data-tz="America/New_York" data-tzl="ET"',
                   "United States by FEMA region",
                   f"Updated {now.astimezone(ET):%a %b %-d, %-I:%M %p} ET · every 10 min", 0)]
    a = o.append
    a('<div id="myregion" class="myregion" hidden></div>')
    mufs = [s_["MUF3000"] for s_ in summaries if s_.get("MUF3000") and not s_["stale"]]
    def mode(key):
        vals = [s_["best"][key] for s_ in summaries if s_["best"][key]]
        return max(set(vals), key=vals.count) if vals else "—"
    storm = next((d for d, _f, _a, k in sh["o27"] if k >= 5 and d >= now.astimezone(ET).date()), None)
    xtra = [("MUF(3000)", f"{min(mufs):.0f}–{max(mufs):.0f}" if mufs else "—", "MHz, U.S. range"),
            ("NOAA scales", l["sc"], "R · S · G now", "t-sc"),
            ("Regions good", f"{sum(1 for s_ in summaries if s_['rating'] == 'Good')} of {len(summaries)}", "FEMA regions"),
            ("Typical in-state", mode("nvis"), "in most regions"),
            ("Typical long haul", mode("long"), "in most regions"),
            ("Next storm risk", f"{storm:%a %b %-d}" if storm else "none", "Kp 5+, 27-day outlook")]
    sub = (escape("; ".join(reasons).capitalize() + "." if reasons else "Quiet sun-Earth conditions.")
           + (f" Forecast Kp max next 12 h: {sh['kp12']:.0f}." if sh["kp12"] is not None else "")
           + " Pick your region on the map below for band-by-band guidance.")
    a(PN.hero(sh, '<span class="live-dot"></span>Space weather now · <span id="live-age">live every 5 min</span>', word,
              f"Solar flux <b>{sh['sf'].get('sfi', '—')}</b> · Kp <b>{sh['kpn']:.1f}</b> · X-ray <b>{escape(sh['xr'].get('xray_class', '—'))}</b>", sub, xtra))
    for sev, head, text in sh["space_banners"]:
        a(f'<div class="alert a-{sev}"><strong>{escape(head)}.</strong> {escape(text)}</div>')
    a(PN.wwv_card(sh))
    a('<h2 class="sect">HF across the U.S.</h2>')

    svg = MAP_SVG
    for s_ in summaries:
        svg = svg.replace("{{R%d}}" % s_["id"], f"b{s_['step']} v-{s_['rating'].lower()}")
        svg = svg.replace(f'href="r{s_["id"]}/"', f'href="/r{s_["id"]}/"')
    a('<div class="mapgrid">')
    a(f'''<section class="card"><h2>Best regional band right now <span class="muted small">300–800 mi paths · tap a region</span></h2>
<div class="mapwrap">{svg}</div>
<div class="legend"><span class="b1 sw"></span>160 m<span class="b2 sw"></span>80 m<span class="b3 sw"></span>60 m<span class="b4 sw"></span>40 m<span class="b5 sw"></span>30 m<span class="b6 sw"></span>20 m and up<span class="b0 sw"></span>none open<span class="li"><span class="sw nt"></span>night</span><span class="li"><span class="sw gl"></span>gray line (live)</span></div>
<p class="note">Shading follows the legend: the further right, the higher the bands that are open. The dark veil is night and the amber band is the gray line (civil twilight); both move live. The number is the FEMA region.</p></section>''')
    a(PN.hamqsl_panel(sh))
    a('</div>')

    a('<section class="cards">')
    for s_ in summaries:
        tags = "".join(f'<span class="tag">{escape(t)}</span>' for t in s_["banners"][:3])
        b = s_["best"]
        io = escape(s_["ionosonde"]) + (" · approx." if s_["approx"] else "") + (" · stale" if s_["stale"] else "")
        a(f'''<a class="rcard v-{s_["rating"].lower()}" href="/r{s_["id"]}/">
<div class="rc-top"><span class="rc-num">{s_["id"]}</span><span class="rc-name">{escape(s_["nick"])}<span class="muted small"> · {escape(", ".join(s_["states"]))}</span></span><span class="rc-word">{s_["rating"]}</span></div>
<div class="rc-bands"><div><span class="muted small">in-state</span><b>{b["nvis"] or "—"}</b></div><div><span class="muted small">regional</span><b>{b["regional"] or "—"}</b></div><div><span class="muted small">long haul</span><b>{b["long"] or "—"}</b></div></div>
<div class="muted small">{escape(s_["day"])} · {"backup" if s_.get("backup") else "ionosonde"} {io}{f" · scorecard {s_['score']}%" if s_["score"] is not None else ""}</div>{f'<div class="tags">{tags}</div>' if tags else ""}
</a>''')
    a('</section>')
    try:
        nf = {"time_local": f"{et(now)} {TZL}", "space": {"sfi": sh["sf"].get("sfi"), "kp_now": sh["kpn"], "kp_max_24h": sh.get("kp_max24")},
              "noaa_alerts_active": [str(x)[:200] for x in (sh.get("al") or [])[:3]],
              "regions": [{"region": x["id"], "name": x["nick"], "rating": x.get("rating"), "best_bands": x.get("best"), "backup_data": x.get("backup")} for x in summaries]}
        nsig = {"ratings": {str(x["id"]): x.get("rating") for x in summaries}, "alerts": sorted(str(x.get("head")) for x in (sh.get("al") or [])),
                "kp": sh["kpn"]}
        nat = AN.analyze_national(nf, int(now.timestamp() // 60), sig=nsig)
    except Exception:
        nat = None
    if nat:
        a('<section class="card analyst"><h2>Today’s summary <span class="muted small">written by Claude from this page’s data · updated every 3 hours, and early when conditions change sharply</span></h2>'
          f'<p><b>{escape(nat["headline"])}</b></p><p>{escape(nat["best"])}</p><p>{escape(nat["worst"])}</p><p><b>Next 24 hours:</b> {escape(nat["ahead"])}</p>'
          f'<p class="netnote"><b>For your net announcement:</b> “{escape(nat["net_note"])}”</p>' + ai_age("nat") + '</section>')
    a('<h2 class="sect">Ionosphere · every ionosonde</h2>')
    a('<section class="card"><h2>Measured now <span class="muted small">GIRO ionosondes serving the 10 regions</span></h2>')
    a(network_section(now))
    a('</section>')
    a('<h2 class="sect">Space weather</h2>')
    a(PN.sun_section(sh, now))
    a(PN.field_section(sh, now))
    a(shared_sections(sh))
    srcs, errs = fetched_lists(S.FETCHED, S.ERRORS)
    a(tail_sections(srcs, errs))
    if AX:
        try:
            AX.capture_national(sh, summaries, locals(), globals())
        except Exception as e:  # noqa: BLE001
            print(f"API export, national: {type(e).__name__}: {e}")
    return fold("".join(o))


# ------------------------------------------------------------------------ main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--out", default=ROOT, help="repository root (data/ lives here)")
    ap.add_argument("--site", default=None, help="folder to write the publishable site into (default <out>/_site)")
    ap.add_argument("--regions", default="", help="comma list of region numbers to build (default all)")
    args = ap.parse_args()
    site = args.site or os.path.join(args.out, "_site")
    now = datetime.now(timezone.utc).replace(microsecond=0)
    latest_path = os.path.join(args.out, "data", "latest.json")
    prev_latest = load_json(latest_path, {})
    slot_id = f"{now.astimezone(ZoneInfo('America/New_York')):%Y-%m-%d-%H}"
    if not args.force:
        try:
            last = datetime.fromisoformat(prev_latest.get("generated"))
        except (TypeError, ValueError):
            last = None
        if last and now - last < timedelta(minutes=MIN_GAP_MIN):
            print(f"Last build was {int((now - last).total_seconds() // 60)} min ago; nothing to do.")
            return 0

    hist_path = os.path.join(args.out, "data", "history.json")
    hist = load_json(hist_path, {})
    if "reports" in hist:                       # older single-region format: it was Region 5
        hist = {"5": {"reports": hist["reports"]}}
    hist = hist.get("regions", hist)

    sh = collect_shared(now)
    from concurrent.futures import ThreadPoolExecutor   # every ionosonde at once: GIRO answers slowly, one at a time adds minutes
    with ThreadPoolExecutor(max_workers=2) as ex:
        list(ex.map(giro_rows, [c for c in RG.IONOSONDES if not c.startswith("GT")]))
    want = {int(x) for x in args.regions.split(",") if x.strip()} or {r["id"] for r in RG.REGIONS}
    pages, summaries = {}, []
    for R in RG.REGIONS:
        if R["id"] not in want:
            continue
        html, summ = build_region(R, sh, hist, now, slot_id)
        pages[R["id"]] = html
        summaries.append(summ)
    write_handoff()
    overview = build_overview(sh, summaries, now, slot_id)

    os.makedirs(os.path.join(args.out, "data"), exist_ok=True)
    with open(hist_path, "w") as f:
        json.dump({"regions": hist}, f, separators=(",", ":"))
    latest = {"slot_id": slot_id, "generated": now.isoformat(), "space_weather": word_for(sh["space"][0]),
              "sfi": sh["sf"].get("sfi"), "kp_now": sh["kpn"], "kp_max24": sh["kpmax24"], "scales": sh["sc"],
              "regions": summaries, "sources_unavailable": [k for k, _ in S.ERRORS]}
    with open(latest_path, "w") as f:
        json.dump(latest, f, indent=1)

    if os.path.isdir(site):
        shutil.rmtree(site)
    os.makedirs(os.path.join(site, "data"))
    with open(os.path.join(site, "index.html"), "w") as f:
        f.write(overview)
    for n, html in pages.items():
        os.makedirs(os.path.join(site, f"r{n}"))
        with open(os.path.join(site, f"r{n}", "index.html"), "w") as f:
            f.write(html)
    shutil.copy(latest_path, os.path.join(site, "data", "latest.json"))
    if AX:
        try:
            AX.write(site, latest, globals())
        except Exception as e:  # noqa: BLE001
            print(f"API export: {type(e).__name__}: {e}")
    if os.path.exists(AN.FIDO_FILE):
        shutil.copy(AN.FIDO_FILE, os.path.join(site, "fido.txt"))
    shutil.copytree(os.path.join(ROOT, "assets"), os.path.join(site, "assets"))
    for extra in ("CNAME", ".nojekyll"):
        if os.path.exists(os.path.join(ROOT, extra)):
            shutil.copy(os.path.join(ROOT, extra), os.path.join(site, extra))

    print(f"Built {slot_id}: {len(pages)} regions + overview. Unavailable: {[k for k, _ in S.ERRORS] or 'none'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
