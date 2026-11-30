#!/usr/bin/env python3
"""Build the hf.fairclouds.com HF conditions report.

Run twice a day by .github/workflows/report.yml (about 7 AM and 7 PM ET).
    python gen/build.py            # scheduled: only runs in the 7 AM / 7 PM windows, once per slot
    python gen/build.py --force    # always build (manual runs)

Writes: index.html, data/latest.json, data/history.json, archive/<date>-<am|pm>.html, archive/index.html
"""
import argparse
import json
import os
import statistics
import sys
from datetime import datetime, timedelta, timezone
from html import escape
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(__file__))
import sources as S  # noqa: E402
import physics as P  # noqa: E402
import charts as C  # noqa: E402

ET = ZoneInfo("America/New_York")
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SITE = "https://hf.fairclouds.com"
ARCHIVE_DAYS = 60

REF = {"code": "AL945", "name": "Alpena, MI", "lat": 45.07, "lon": -83.56}
FALLBACK_IONOSONDES = [("MHJ45", "Millstone Hill, MA", 42.6, -71.5),
                       ("IF843", "Idaho National Lab, ID", 43.8, -112.7),
                       ("AU930", "Austin, TX", 30.4, -97.7),
                       ("EG931", "Eglin AFB, FL", 30.5, -86.5)]
CENTER = (42.5, -87.5)            # Region 5 centroid-ish, for sun/time-of-day
HUB = ("Chicago, IL", 41.88, -87.63)   # FEMA Region 5 headquarters
PATHS = [("Detroit, MI", 42.33, -83.05), ("Columbus, OH", 39.96, -83.00),
         ("Indianapolis, IN", 39.77, -86.16), ("Madison, WI", 43.07, -89.40),
         ("Minneapolis, MN", 44.98, -93.27), ("Duluth, MN", 46.79, -92.10),
         ("Washington, DC", 38.90, -77.04), ("Atlanta, GA", 33.75, -84.39),
         ("Denver, CO", 39.74, -104.99)]
SUN_CITIES = [("Duluth, MN", 46.79, -92.10), ("Minneapolis, MN", 44.98, -93.27),
              ("Alpena, MI", 45.06, -83.43), ("Chicago, IL", 41.88, -87.63),
              ("Cleveland, OH", 41.50, -81.69), ("Evansville, IN", 37.97, -87.57)]
WX_CITIES = {"MN": [("Minneapolis", 44.98, -93.27), ("Duluth", 46.79, -92.10), ("Rochester", 44.02, -92.47)],
             "WI": [("Milwaukee", 43.04, -87.91), ("Madison", 43.07, -89.40), ("Green Bay", 44.51, -88.01), ("Eau Claire", 44.81, -91.50)],
             "MI": [("Detroit", 42.33, -83.05), ("Grand Rapids", 42.96, -85.67), ("Lansing", 42.73, -84.56), ("Marquette", 46.54, -87.40), ("Alpena", 45.06, -83.43)],
             "IL": [("Chicago", 41.88, -87.63), ("Springfield", 39.80, -89.65), ("Peoria", 40.69, -89.59), ("Carbondale", 37.73, -89.22)],
             "IN": [("Indianapolis", 39.77, -86.16), ("Fort Wayne", 41.08, -85.14), ("Evansville", 37.97, -87.57)],
             "OH": [("Columbus", 39.96, -83.00), ("Cleveland", 41.50, -81.69), ("Cincinnati", 39.10, -84.51), ("Toledo", 41.65, -83.54)]}
STATE_NAMES = {"MN": "Minnesota", "WI": "Wisconsin", "MI": "Michigan", "IL": "Illinois", "IN": "Indiana", "OH": "Ohio"}
SCORE_BANDS = [3, 7, 10, 14, 18, 21, 28]
HEARD_MIN = 3   # WSPR spots in the window for a band/class to count as "heard"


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


def slot_for(now_et):
    mins = now_et.hour * 60 + now_et.minute
    if 6 * 60 + 40 <= mins < 10 * 60:
        return "am"
    if 18 * 60 + 40 <= mins < 22 * 60:
        return "pm"
    return None


# ------------------------------------------------------------------ ionosphere

def good(r):
    return r and r.get("foF2") and (r.get("cs") is None or r["cs"] >= 40 or r["cs"] == 999 or r["cs"] == -1)


def ionosphere(now):
    rows = S.giro(REF["code"], 24 * 7, f"GIRO {REF['code']} (7 days)") or []
    station = dict(REF)
    fresh = [r for r in rows if good(r) and now - r["t"] < timedelta(hours=2)]
    used_fallback = False
    if not fresh:
        for code, name, lat, lon in FALLBACK_IONOSONDES:
            fr = S.giro(code, 3, f"GIRO {code} (fallback)") or []
            fr = [r for r in fr if good(r) and now - r["t"] < timedelta(hours=2)]
            if fr:
                fresh = fr
                station = {"code": code, "name": name, "lat": lat, "lon": lon}
                used_fallback = True
                break
    latest = fresh[-1] if fresh else None
    last_any = [r for r in rows if r.get("foF2")]
    hour = [r for r in (rows if not used_fallback else fresh) if good(r) and now - r["t"] < timedelta(hours=1)]
    return {"rows": rows, "latest": latest, "station": station, "fallback": used_fallback,
            "last_any": last_any[-1] if last_any else None,
            "hour_range": (min(r["foF2"] for r in hour), max(r["foF2"] for r in hour)) if hour else None,
            "dist_km": P.gc_distance(REF["lat"], REF["lon"], station["lat"], station["lon"])}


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
    """Statuses for every band x class. observed: WSPR counts by band code."""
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


def best_bands(col):
    """Best band = highest OPEN band at or below 0.85 x MUF; plus the other open bands."""
    opens = [(name, f, code) for name, f, code in P.BANDS if col["bands"][code]["status"] == P.OPEN]
    if not opens:
        return None, []
    pick = None
    for name, f, code in opens:
        if col["muf"] and f <= 0.85 * col["muf"]:
            pick = name
    pick = pick or opens[0][0]
    pf = dict((n, f) for n, f, _c in P.BANDS)[pick]
    lower = [o[0] for o in opens if o[1] < pf][-2:][::-1]   # the next bands down are the fallbacks
    return pick, lower


def rating(sc, kpn, kpmax24, sfi, alerts_):
    score = 0
    reasons = []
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
    word = "Good" if score == 0 else "Fair" if score <= 2 else "Poor"
    return word, reasons


def banners(now, sw, sc, kpd, xr, pr, dr, au, iono, obs, wx_alerts, spc1, haf_now):
    """Conditional warnings; only the ones that apply right now are returned."""
    b = []
    kpn = kpd.get("kp_now") or 0
    if kpn >= 5 or sc.get("G", 0) >= 1:
        g = max(sc.get("G", 0), int(kpn) - 4)
        b.append(("critical", "Geomagnetic storm", f"Kp {kpn:.1f} (G{g}). Expect fading, flutter and lower MUFs, worst at night and on northern paths. Move down a band; NVIS on 80/60 m holds up best."))
    elif sw.get("bz_south_min", 0) >= 30 and (sw.get("speed") or 0) >= 450:
        b.append(("serious", "Storm may be building", f"The solar wind's magnetic field has pointed south (Bz to {sw.get('bz_min3h', 0):.0f} nT) for {sw['bz_south_min']} of the last 180 minutes at {sw['speed']:.0f} km/s. That couples energy into Earth's field; a Kp rise within 1–3 hours is likely."))
    elif kpn >= 4:
        b.append(("warning", "Unsettled magnetic field", f"Kp {kpn:.1f}. Some extra noise and fading in the northern part of the region; regional HF should still work."))
    if sc.get("R", 0) >= 1 or haf_now >= 5:
        b.append(("critical" if sc.get("R", 0) >= 2 else "serious", "Flare radio blackout",
                  f"X-ray flux is {xr.get('xray_class', '?')} (R{sc.get('R', 0)}). On the sunlit side, frequencies up to about {haf_now:.0f} MHz are absorbed. Daytime HF can fade out for 15–60 minutes; move UP in frequency, not down."))
    if sc.get("S", 0) >= 1 or (pr.get("p10") or 0) >= 10:
        b.append(("serious", "Solar radiation storm", f"≥10 MeV protons at {pr.get('p10', 0):.0f} pfu (S{sc.get('S', 0)}). Polar-cap absorption affects paths that cross northern Canada and the Arctic; Region 5 in-region paths are mostly unaffected."))
    if (au.get("aurora_max") or 0) >= 30:
        b.append(("warning", "Aurora over the northern tier", f"OVATION shows up to {au['aurora_max']}% aurora probability over northern MN/WI/MI. Expect auroral absorption and flutter on north-south paths; occasional VHF aurora scatter."))
    # sporadic E: sustained high foEs on the ionosonde, or several stations heard on 6 m beyond ground wave
    es_vals = [r["foEs"] for r in iono.get("rows", [])[-6:] if r.get("foEs") and (r.get("cs") or 0) >= 40]
    es_med = statistics.median(es_vals) if len(es_vals) >= 3 else 0
    six = (obs or {}).get(50, {})
    six_n, six_tx = six.get("reg", 0) + six.get("long", 0), six.get("reg_tx", 0) + six.get("long_tx", 0)
    if es_med >= 7 or (six_n >= 10 and six_tx >= 3):
        b.append(("info", "Sporadic-E likely", (f"foEs about {es_med:.1f} MHz at {iono['station']['name']}" if es_med else "Sporadic-E")
                  + (f"; {six_n} 6 m spots from {six_tx} stations at Es distances in the last hour" if six_n else "")
                  + ". Short, strong openings on 10 m and 6 m (500–1,300 mi) are possible."))
    if wx_alerts:
        storm = [a for a in wx_alerts if any(k in (a["event"] or "") for k in ("Tornado", "Severe Thunderstorm"))]
        winter = [a for a in wx_alerts if any(k in (a["event"] or "") for k in ("Ice Storm", "Blizzard", "Winter Storm Warning", "High Wind Warning"))]
        if storm:
            st = sorted({s for a in storm for s in a["states"]})
            b.append(("serious", "Severe weather in Region 5", f"{len(storm)} active tornado / severe thunderstorm product(s) in {', '.join(st)}. Lightning noise (QRN) on 160–40 m; disconnect antennas when storms are close. Possible emergency-communications activity."))
        if winter:
            st = sorted({s for a in winter for s in a["states"]})
            b.append(("warning", "Winter or wind hazards", f"{len(winter)} ice / blizzard / winter-storm / high-wind warning(s) in {', '.join(st)}. Ice and wind loading on antennas; power outages are possible — check backup power."))
    if spc1 and any(v in ("SLGT", "ENH", "MDT", "HIGH") for v in spc1.values()):
        st = [k for k, v in spc1.items() if v in ("SLGT", "ENH", "MDT", "HIGH")]
        b.append(("warning", "Severe storms possible today", f"SPC Day 1 outlook has a slight-or-higher severe risk in {', '.join(st)}. Plan for QRN on the low bands this afternoon/evening."))
    if not iono.get("latest"):
        la = iono.get("last_any")
        b.append(("info", "No fresh ionosonde reading", f"No usable reading in the last 2 hours from Alpena or the backup ionosondes (last: {etd(la['t']) if la else 'unknown'}). Band guidance below uses the 3-day typical values for this hour."))
    elif iono["fallback"]:
        b.append(("info", "Using a backup ionosonde", f"Alpena has no fresh reading; using {iono['station']['name']} ({iono['dist_km']:.0f} km away). Expect larger error."))
    return b


ALERT_MEANING = [
    ("K-index of 7", "Strong storm (Kp 7): HF badly disrupted across the region, especially at night; lower bands and NVIS only."),
    ("K-index of 6", "Moderate storm (Kp 6): heavy fading and absorption on northern and long paths; drop a band or two."),
    ("K-index of 5", "Minor storm (Kp 5): northern MI/WI/MN paths show absorption, flutter and lower MUF first; expect spotty contacts."),
    ("K-index of 4", "Unsettled to active (Kp 4): some extra noise and fading in the north; most regional HF still works."),
    ("Geomagnetic Storm Category", "A storm watch: a CME or fast solar-wind stream is expected. Plan for degraded night-time HF on the dates listed."),
    ("Sudden Impulse", "A solar-wind shock hit Earth's field. Often the start of a storm — watch Kp over the next few hours."),
    ("X-ray Flux exceeded M5", "Strong flare: daytime HF blackout likely for up to an hour on the sunlit side."),
    ("X-ray Flux", "Flare: brief daytime fade-out of the lower HF bands is possible."),
    ("Proton", "Energetic protons: polar-cap absorption on paths crossing the Arctic; in-region paths mostly unaffected."),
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


# ------------------------------------------------------------------- scorecard

def scorecard(history, now):
    """Score the previous report's 'next 3 hours' calls against what WSPR heard."""
    reps = history.get("reports", [])
    if not reps:
        return None
    prev = reps[-1]
    if "score" in prev or "preds" not in prev:
        return prev.get("score")
    t0 = datetime.fromisoformat(prev["time"])
    t1 = t0 + timedelta(hours=3)
    if t1 > now:
        return None
    obs = S.wspr_window(t0, t1)
    if obs is None:
        return None
    hit = tot = 0
    for ckey, *_rest, wkey in P.CLASSES:
        for code in SCORE_BANDS:
            pred = prev["preds"].get(ckey, {}).get(str(code))
            if pred is None:
                continue
            heard = obs.get(code, {}).get(wkey, 0) >= HEARD_MIN
            said = pred in (P.OPEN, P.MARGINAL)
            tot += 1
            hit += (heard == said)
    prev["score"] = {"hit": hit, "tot": tot, "window": [t0.isoformat(), t1.isoformat()]}
    return prev["score"]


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


def render(ctx, root=""):
    c = ctx
    now = c["now"]
    out = []
    a = out.append
    a(f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>HF Conditions · Region 5 · {escape(c['title_time'])}</title>
<meta name="description" content="Twice-daily HF propagation, space weather and on-air observations for the Great Lakes / FEMA Region 5 (MI, OH, IN, IL, WI, MN).">
<link rel="stylesheet" href="{root}assets/site.css">
<link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16'><circle cx='8' cy='8' r='6' fill='%23257de0'/></svg>">
</head><body data-report-id="{c['report_id']}" data-root="{root}">
<header class="top"><div class="wrap">
<div class="brand"><span class="dot"></span>HF Conditions <span class="muted">· Great Lakes / FEMA Region 5</span></div>
<div class="stamp">{escape(c['slot_name'])} report · {escape(c['title_time'])} ET · next ~{escape(c['next_time'])} <a href="{root}archive/">archive</a></div>
</div></header>
<main class="wrap">
<div id="newer" class="newer" hidden>A newer report is available. <a href="{root}./">Reload</a></div>
""")
    # ---- verdict
    word, reasons = c["rating"]
    a(f"""<section class="verdict v-{word.lower()}">
<div class="vword"><span class="vlabel">Overall</span>{word}</div>
<div class="vtext"><p class="lead">{c['summary']}</p>
<p class="muted small">{escape('; '.join(reasons).capitalize() + '.' if reasons else 'Quiet sun-Earth conditions.')}</p></div></section>""")
    for sev, head, text in c["banners"]:
        a(f'<div class="alert a-{sev}"><strong>{escape(head)}.</strong> {escape(text)}</div>')

    # ---- live tiles
    l = c["live0"]
    a(f"""<section class="card"><h2>Right now <span class="live-dot"></span><span class="muted small" id="live-age">report values · live updates every 5 min</span></h2>
<div class="tiles">
<div class="tile"><div class="tl">Kp (planetary)</div><div class="tv" id="t-kp">{l['kp']}</div><div class="ts" id="t-kp-s">{l['kp_s']}</div></div>
<div class="tile"><div class="tl">Solar wind Bz</div><div class="tv" id="t-bz">{l['bz']}</div><div class="ts" id="t-bz-s">{l['bz_s']}</div></div>
<div class="tile"><div class="tl">Solar wind speed</div><div class="tv" id="t-sw">{l['sw']}</div><div class="ts" id="t-sw-s">{l['sw_s']}</div></div>
<div class="tile"><div class="tl">X-ray (flares)</div><div class="tv" id="t-xr">{l['xr']}</div><div class="ts" id="t-xr-s">{l['xr_s']}</div></div>
<div class="tile"><div class="tl">NOAA scales</div><div class="tv" id="t-sc">{l['sc']}</div><div class="ts">radio blackout / radiation / geomagnetic</div></div>
<div class="tile"><div class="tl">foF2 · {escape(c['iono']['station']['name'])}</div><div class="tv">{l['fof2']}</div><div class="ts">{l['fof2_s']}</div></div>
</div>
<div class="wsprlive"><div class="tl">WSPR activity touching Region 5, last 30 min <span class="muted" id="w-age"></span></div><div id="wspr-bars" class="wbars">{l['wspr_html']}</div></div>
</section>""")

    # ---- best bands now
    bt = c["now_table"]
    a('<section class="card"><h2>Best bands now</h2><div class="best3">')
    for ckey, lab, rng, dist, _w in P.CLASSES:
        pick, others = best_bands(bt[ckey])
        muf = bt[ckey]["muf"]
        a(f'<div class="best"><div class="bl">{lab} <span class="muted">{rng}</span></div>'
          f'<div class="bv">{pick or "No band open"}</div>'
          f'<div class="ts">{("also " + ", ".join(others)) if others else "&nbsp;"}</div>'
          f'<div class="ts">path MUF ≈ {muf:.1f} MHz</div></div>' if muf else
          f'<div class="best"><div class="bl">{lab}</div><div class="bv">—</div><div class="ts">no ionosonde data</div></div>')
    a('</div>')
    a('<div class="tablewrap"><table class="bands"><thead><tr><th>Band</th>')
    for _k, lab, rng, *_ in P.CLASSES:
        a(f'<th>{lab}<br><span class="muted small">{rng}</span></th>')
    a('</tr></thead><tbody>')
    for name, f, code in P.BANDS:
        a(f'<tr><th>{name}</th>' + "".join(status_cell(bt[k]["bands"][code]) for k, *_ in P.CLASSES) + '</tr>')
    a(f'''</tbody></table></div>
<p class="note">Predicted from the {escape(c['iono']['station']['name'])} ionosonde (foF2 {c['fof2_txt']}, MUF(3000) {c['muf_txt']}), sun angle, D-region absorption and Kp. The small number is <b>WSPR spots in the last hour</b> on paths touching Region 5 at that distance (ground wave under 60 mi excluded) — what is actually getting through. On regional and long paths, a band the model calls closed but heard from 6+ different stations is shown open. Treat in-state counts on 20 m and up with care: WSPR also picks up ground wave, scatter and high-altitude balloons. Few spots can simply mean few stations on that band (common on 160 m and 60 m).</p></section>''')

    # ---- next 12 hours
    a('<section class="card"><h2>Next 12 hours <span class="muted small">regional paths, 300–800 mi</span></h2><div class="tablewrap"><table class="bands"><thead><tr><th>Band</th>')
    for w in c["windows"]:
        a(f'<th>{escape(w["label"])}<br><span class="muted small">{escape(w["sub"])}</span></th>')
    a('</tr></thead><tbody>')
    for name, f, code in P.BANDS[:-1]:
        a(f'<tr><th>{name}</th>' + "".join(status_cell(w["table"]["reg"]["bands"][code], compact=True) for w in c["windows"]) + '</tr>')
    a('<tr class="sum"><th>Best NVIS</th>' + "".join(f'<td>{best_bands(w["table"]["nvis"])[0] or "—"}</td>' for w in c["windows"]) + '</tr>')
    a('<tr class="sum"><th>Best long haul</th>' + "".join(f'<td>{best_bands(w["table"]["long"])[0] or "—"}</td>' for w in c["windows"]) + '</tr>')
    a('</tbody></table></div><p class="note">Later windows blend the current reading with the median of the last 3 days at the same hour, then apply forecast Kp and sun angle. Guidance, not measurement.</p></section>')

    # ---- paths from Chicago
    a(f'<section class="card"><h2>Path outlook from {HUB[0]} <span class="muted small">FEMA Region 5 HQ</span></h2><div class="tablewrap"><table class="paths"><thead><tr><th>To</th><th>Distance</th>')
    for w in [{"label": "Now"}] + c["windows"][1:]:
        a(f'<th>{escape(w["label"])}</th>')
    a('</tr></thead><tbody>')
    for p in c["paths"]:
        a(f'<tr><th>{escape(p["name"])}</th><td class="num">{p["mi"]:,} mi</td>' + "".join(f'<td>{escape(x)}</td>' for x in p["cells"]) + '</tr>')
    a('</tbody></table></div><p class="note">Best band first, then other usable bands. Short paths (under ~300 mi) need a band below foF2 (NVIS); longer paths can use up to about 85% of the path MUF.</p></section>')

    # ---- space weather
    a('<section class="grid2"><div class="card"><h2>Space weather</h2><table class="kv">')
    for k, v in c["sw_rows"]:
        a(f'<tr><th>{k}</th><td>{v}</td></tr>')
    a('</table></div><div class="card"><h2>NOAA alerts in effect</h2>')
    if c["alerts"]:
        a('<ul class="alerts">')
        for al in c["alerts"][:8]:
            mean = alert_meaning(al["head"])
            vt = f' · valid to {etd(al["valid_to"])}' if al["valid_to"] else ""
            a(f'<li><b>{escape(al["kind"])}:</b> {escape(al["head"])} <span class="muted small">({etd(al["time"])} ET{vt})</span>' + (f'<br><span class="mean">{escape(mean)}</span>' if mean else "") + '</li>')
        a('</ul>')
    else:
        a('<p class="muted">No SWPC alerts, warnings or watches in effect.</p>')
    a('</div></section>')

    # ---- forecasts
    a('<section class="grid2"><div class="card"><h2>3-day outlook</h2><div class="days">')
    for d in c["days3"]:
        a(f'<div class="day d-{d["word"].lower()}"><div class="dd">{d["label"]}</div><div class="dw">{d["word"]}</div>'
          f'<div class="ts">Kp max {d["kp"]}<br>R1–R2 {d["r12"]} · R3+ {d["r3"]}<br>S1+ {d["s1"]}</div></div>')
    a(f'</div><p class="note">{escape(c["geo_rationale"])}</p></div>')
    a('<div class="card"><h2>27-day outlook <span class="muted small">storm dates repeat with the sun\'s rotation</span></h2><div class="tablewrap"><table class="mini"><thead><tr><th>Date</th><th>Flux</th><th>Ap</th><th>Kp max</th></tr></thead><tbody>')
    for d, flux, ap, kpm in c["o27"]:
        cls = ' class="hot"' if kpm >= 5 else (' class="warm"' if kpm >= 4 else "")
        a(f'<tr{cls}><td>{d:%a %b %-d}</td><td class="num">{flux}</td><td class="num">{ap}</td><td class="num">{kpm}{" ⚠" if kpm >= 5 else ""}</td></tr>')
    a('</tbody></table></div></div></section>')

    # ---- ionosphere
    io = c["iono"]
    lt = io["latest"] or {}
    a(f'<section class="card"><h2>Ionosphere (measured) <span class="muted small">{escape(io["station"]["name"])} ionosonde · GIRO</span></h2><div class="tiles">')
    for lab, key, unit in (("foF2", "foF2", " MHz"), ("MUF(3000)", "MUF(D)", " MHz"), ("hmF2", "hmF2", " km"), ("foE", "foE", " MHz"), ("foEs", "foEs", " MHz"), ("TEC", "TEC", " TECU")):
        v = lt.get(key)
        a(f'<div class="tile"><div class="tl">{lab}</div><div class="tv">{(f"{v:.1f}" if isinstance(v, float) else "—")}<span class="u">{unit if v else ""}</span></div></div>')
    cs = lt.get("cs")
    conf = "manual scaling" if cs == 999 else (f"{cs}% ({'good' if cs >= 70 else 'fair' if cs >= 40 else 'low'})" if cs is not None and cs >= 0 else "unknown")
    hr = io["hour_range"]
    a(f'</div><p class="note">Reading {etd(lt.get("t"))} ET ({ago(lt.get("t"), now)}), autoscaling confidence {conf}.'
      + (f' In the last hour foF2 ranged {hr[0]:.1f}–{hr[1]:.1f} MHz.' if hr else "") + ' foE / foF1 read “—” at night (no E or F1 layer).</p>')
    a(c["chart_iono"])
    a('<p class="note">foF2 sets the highest NVIS band; MUF(3000) is the limit for a ~1,900 mi hop. Dotted lines mark the 80 m, 40 m and 20 m bands.</p>')
    a(f'''<figure class="map"><img id="kc2g" src="https://prop.kc2g.com/renders/current/mufd-normal-now.svg" alt="Map of current MUF(3000) over North America and the world from KC2G" loading="lazy">
<figcaption>Live MUF(3000) map from <a href="https://prop.kc2g.com/">KC2G</a> (ionosondes + IRI model), refreshed every 15 min.</figcaption></figure></section>''')

    # ---- observed
    a(f'<section class="card"><h2>On the air: what WSPR heard <span class="muted small">last 24 h, paths touching Region 5</span></h2>{c["chart_wspr"]}'
      f'<div class="legend"><span class="hm1 sw"></span>few<span class="hm3 sw"></span><span class="hm5 sw"></span>many spots per hour</div>'
      f'<p class="note">Each cell is one hour on one band. WSPR beacons run 24/7 at low power, so this shows when each band actually opened and closed. Source: <a href="https://wspr.live/">WSPR.live</a> (WSPRnet data).</p></section>')

    # ---- weather
    a('<section class="card"><h2>Weather that affects radio</h2><div class="tablewrap"><table class="wx"><thead><tr><th>State</th><th>Thunderstorm risk today (SPC)</th><th>Tomorrow</th><th>Active NWS alerts</th></tr></thead><tbody>')
    for stt in S.R5_STATES:
        a(f'<tr><th>{STATE_NAMES[stt]}</th><td>{c["spc_txt"](c["spc1"].get(stt))}</td><td>{c["spc_txt"](c["spc2"].get(stt))}</td><td>{c["wx_by_state"].get(stt) or "<span class=muted>none</span>"}</td></tr>')
    a('</tbody></table></div><p class="note">Thunderstorms within ~200 mi raise the noise floor (QRN) on 160–40 m. Ice, high wind and severe storms threaten antennas and power, and often mean emergency-communications traffic. Sources: NOAA SPC convective outlook, NWS alerts.</p></section>')

    # ---- sun / gray line
    a('<section class="card"><h2>Daylight and gray line <span class="muted small">ET</span></h2><div class="tablewrap"><table class="mini"><thead><tr><th>Location</th><th>Next sunrise</th><th>Next sunset</th><th>Gray line (dawn)</th><th>Gray line (dusk)</th></tr></thead><tbody>')
    for s in c["sun"]:
        a(f'<tr><th>{escape(s["name"])}</th><td>{s["rise"]}</td><td>{s["set"]}</td><td>{s["gl_dawn"]}</td><td>{s["gl_dusk"]}</td></tr>')
    a('</tbody></table></div><p class="note">Gray line = civil twilight to ~30 min after sunrise, and ~30 min before sunset to civil dusk. Low bands (160/80/40 m) often reach unusually far along it.</p></section>')

    # ---- trends
    a(f'''<section class="card"><h2>Trends</h2>
<h3>Planetary Kp, last 7 days <span class="muted small">5+ is a storm</span></h3>{c["chart_kp"]}
<div class="legend"><span class="bar sw"></span>quiet–unsettled<span class="bar-active sw"></span>active (4)<span class="bar-storm sw"></span>storm (5+)</div>
<h3>Solar flux (SFI), last 30 days <span class="muted small">{escape(c["sfi_trend"])}</span></h3>{c["chart_sfi"]}
<p class="note">Higher flux supports 15 m and up. Under 90 is low; over 150 is high.</p></section>''')

    # ---- scorecard
    sc = c["score"]
    sc_hist = c["score_hist"]
    a('<section class="card"><h2>How did the last report do?</h2>')
    if sc:
        t0 = datetime.fromisoformat(sc["window"][0])
        a(f'<p>Last report\'s “next 3 hours” calls for {len(SCORE_BANDS)} bands × 3 distances, checked against WSPR from {etd(t0)} ET: <b>{sc["hit"]} of {sc["tot"]} agreed ({100 * sc["hit"] // max(1, sc["tot"])}%)</b>.')
        if sc_hist:
            a(f' Over the last {sc_hist[1]} reports: <b>{sc_hist[0]}%</b>.')
        a('</p><p class="note">A call counts as right when a band predicted open/marginal had at least 3 WSPR spots at that distance, or a band predicted closed had fewer.</p>')
    else:
        a('<p class="muted">The scorecard starts with the next report.</p>')
    a('</section>')

    # ---- glossary
    a(GLOSSARY)
    srcs = ", ".join(f"{escape(k)} ({et(v)})" for k, v in sorted(c["fetched"].items()))
    errs = "".join(f"<li>{escape(k)}: unavailable this run</li>" for k, _ in c["errors"])
    a(f'''<section class="card sources"><h2>Sources</h2>
<p>NOAA Space Weather Prediction Center (services.swpc.noaa.gov); Lowell GIRO Data Center DIDBase (lgdc.uml.edu), data CC-BY-NC-SA 4.0 with thanks to the ionosonde operators; KC2G (prop.kc2g.com); WSPR.live / WSPRnet; NOAA Storm Prediction Center; National Weather Service (api.weather.gov). Sun times computed with the NOAA solar position algorithm. Band and path guidance is derived from these measurements, not measured.</p>
<p class="muted small">Fetched this run (ET): {srcs}</p>{f'<ul class="muted small">{errs}</ul>' if errs else ''}
</section></main>
<footer class="wrap foot">Built automatically twice a day for amateur and MARS operators in the Great Lakes region · maintained by Wayne Harris · <a href="https://github.com/GROL2026/hf-propagation">source</a> · <a href="{root}archive/">past reports</a> · <a href="{root}data/latest.json">data (JSON)</a></footer>
<script src="{root}assets/live.js" defer></script>
</body></html>''')
    return "".join(out)


GLOSSARY = '''<section class="card"><details><summary><h2>What these numbers mean</h2></summary><div class="gloss">
<p><b>SFI (10.7 cm solar flux)</b> — overall solar activity. Under 90 low, 90–150 moderate, over 150 high. Higher SFI opens 15, 12 and 10 m more often.</p>
<p><b>Kp (0–9)</b> — disturbance of Earth's magnetic field over 3 hours. 0–2 quiet, 3–4 unsettled/active, 5+ storm (G1 and up). The upper Midwest feels storms early.</p>
<p><b>Bz</b> — north/south direction of the solar wind's magnetic field. Strongly south (−10 nT or lower) for an hour or more drives storms; it is the 30–60 minute early warning.</p>
<p><b>Solar wind speed</b> — 300–400 km/s is normal; 500+ means a fast stream or CME and a likely Kp rise.</p>
<p><b>X-ray class (A, B, C, M, X)</b> — flare brightness, each step ×10. M and X flares black out daytime HF from the bottom up.</p>
<p><b>D-RAP</b> — NOAA's estimate of the highest frequency suffering 1 dB of D-layer absorption. Bands below it are absorbed.</p>
<p><b>NOAA R / S / G</b> — radio blackout, solar radiation storm, geomagnetic storm, each 1 (minor) to 5 (extreme).</p>
<p><b>foF2</b> — highest frequency that reflects straight down from the F2 layer. A band works for in-state NVIS only if it is below foF2.</p>
<p><b>MUF(3000)</b> — highest usable frequency for a ~1,900 mi single hop. Path MUF is lower for shorter paths.</p>
<p><b>hmF2</b> — height of the F2 peak. Higher layer, longer single hop.</p>
<p><b>foEs</b> — sporadic-E. Values above ~7 MHz can open 10 m and 6 m for 500–1,300 mi.</p>
<p><b>TEC</b> — total electrons overhead. More electrons, higher usable frequencies.</p>
<p><b>Confidence score</b> — how sure the ionosonde's autoscaling is: 70%+ good, 40–69% fair, under 40% treat with caution.</p>
<p><b>WSPR</b> — automated low-power beacons that report who hears whom. A spot count is direct proof a band was open on that path.</p>
<p><b>Rules of thumb</b> — MUF(3000) above ~14 MHz: 20 m open for long paths; above ~21 MHz: 15 m too. foF2 below 3.5 MHz at night: 80 m NVIS fails, use 160 m. Kp 5+: drop a band. Sudden daytime fade with no storm: check for an M/X flare; it usually recovers within an hour.</p>
</div></details></section>'''


# ------------------------------------------------------------------------ main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--out", default=ROOT)
    args = ap.parse_args()
    now = datetime.now(timezone.utc).replace(microsecond=0)
    now_et = now.astimezone(ET)
    slot = slot_for(now_et)
    latest_path = os.path.join(args.out, "data", "latest.json")
    prev_latest = load_json(latest_path, {})
    if not args.force:
        if slot is None:
            print(f"{now_et:%H:%M} ET is outside the report windows; nothing to do.")
            return 0
        if prev_latest.get("slot_id") == f"{now_et:%Y-%m-%d}-{slot}":
            print("This slot's report already exists; nothing to do.")
            return 0
    slot = slot or ("am" if now_et.hour < 12 else "pm")
    slot_id = f"{now_et:%Y-%m-%d}-{slot}"

    # ---- collect
    sf = S.solar_flux(); si = S.solar_indices(); kpd = S.kp(); xr = S.xray(); pr = S.protons()
    sc = S.scales(); sw = S.solar_wind(); dr = S.drap(); au = S.aurora()
    f3 = S.forecast_3day(); o27 = S.outlook_27(); al = S.alerts()
    iono = ionosphere(now)
    obs = S.wspr_recent(1)
    hourly = S.wspr_hourly(24)
    wx = S.nws_alerts()
    spc1g, spc2g = S.spc_outlook(1), S.spc_outlook(2)

    history = load_json(os.path.join(args.out, "data", "history.json"), {"reports": []})
    score = scorecard(history, now)

    # ---- analysis: now
    sun_el = P.sun_elevation(now, *CENTER)
    haf = dr.get("haf", 0.0) if sun_el > -5 else 0.0
    kpn = kpd.get("kp_now") or 0
    cur = iono["latest"] or forecast_iono(iono, now, now)
    now_table = band_table(cur, sun_el, haf, kpn, obs)

    # ---- next 12 h windows (3 h each)
    windows = [{"label": "Now", "sub": f"{et(now)}", "table": now_table, "t0": now}]
    start = now
    for i in range(4):
        t0 = start + timedelta(hours=3 * i)
        t1 = t0 + timedelta(hours=3)
        mid = t0 + timedelta(minutes=90)
        if i == 0:
            continue
        iv = forecast_iono(iono, mid, now)
        kpf = kp_forecast_max(f3, t0, t1)
        el = P.sun_elevation(mid, *CENTER)
        tb = band_table(iv, el, 0.0, kpf or kpn)
        dark = "dark" if el < -6 else ("twilight" if el < 3 else "day")
        windows.append({"label": f"{et(t0, '%-I %p')}–{et(t1, '%-I %p')}", "sub": f"{dark}" + (f", Kp {kpf:.0f}" if kpf is not None else ""),
                        "table": tb, "t0": t0, "iv": iv, "kp": kpf})

    # ---- paths from the hub
    paths = []
    for name, lat, lon in PATHS:
        d = P.gc_distance(HUB[1], HUB[2], lat, lon)
        mlat, mlon = P.midpoint(HUB[1], HUB[2], lat, lon)
        cells = []
        for w in windows:
            iv = cur if w["label"] == "Now" else w["iv"]
            el = P.sun_elevation(w["t0"] + timedelta(minutes=90 if w["label"] != "Now" else 0), mlat, mlon)
            pm = P.path_muf(iv.get("foF2"), iv.get("MUF(D)"), iv.get("hmF2"), d)
            if pm is None:
                cells.append("—"); continue
            k = kpn if w["label"] == "Now" else (w.get("kp") or kpn)
            ok = [(bn, f) for bn, f, code in P.BANDS[:-1]
                  if P.band_status(f, pm, el, haf if w["label"] == "Now" else 0, k, "nvis" if d < 500 else "reg")[0] == P.OPEN]
            if not ok:
                cells.append("none"); continue
            best = [bn for bn, f in ok if f <= 0.85 * pm]
            b0 = best[-1] if best else ok[0][0]
            rest = [bn for bn, f in ok if bn != b0][-2:]
            cells.append(b0 + (f" ({', '.join(rest)})" if rest else ""))
        paths.append({"name": name, "mi": round(d / 1.609), "cells": cells})

    # ---- rating & summary
    kp3 = kpd.get("kp3", [])
    kpmax24 = max([k for t, k in kp3 if t and now - t < timedelta(hours=24)] or [0])
    word, reasons = rating(sc, kpn, kpmax24, sf.get("sfi"), al)
    nb, _ = best_bands(now_table["nvis"])
    rb, _ = best_bands(now_table["reg"])
    lb, lo = best_bands(now_table["long"])
    day = "Daytime" if sun_el > 3 else ("Twilight" if sun_el > -6 else "Night")
    summary = (f"{day} in Region 5. Best bands now: <b>{nb or 'none'}</b> in-state, <b>{rb or 'none'}</b> regional, "
               f"<b>{lb or 'none'}</b> long haul. SFI {sf.get('sfi', '—')}, Kp {kpn:.1f}"
               + (f", foF2 {cur['foF2']:.1f} MHz" if cur.get("foF2") else "") + ".")
    kp12 = kp_forecast_max(f3, now, now + timedelta(hours=12))
    if kp12 is not None:
        summary += f" Forecast Kp max next 12 h: {kp12:.0f}" + (" — storm expected." if kp12 >= 5 else ".")

    # ---- weather
    spc1, spc2 = {}, {}
    order = ["TSTM", "MRGL", "SLGT", "ENH", "MDT", "HIGH"]
    for stt, cities in WX_CITIES.items():
        for geo, dst in ((spc1g, spc1), (spc2g, spc2)):
            best = None
            for _n, la, lo_ in cities:
                cat = S.spc_category(geo, la, lo_)
                if cat and (best is None or order.index(cat) > order.index(best)):
                    best = cat
            dst[stt] = best
    names = {None: '<span class="muted">none</span>', "TSTM": "general thunder", "MRGL": "marginal severe",
             "SLGT": "<b>slight severe</b>", "ENH": "<b>enhanced severe</b>", "MDT": "<b>MODERATE severe</b>", "HIGH": "<b>HIGH severe</b>"}
    spc_txt = (lambda v: names.get(v, v)) if (spc1g is not None) else (lambda v: '<span class="muted">unavailable</span>')
    wx_by_state = {}
    if wx is not None:
        for stt in S.R5_STATES:
            ev = {}
            for a_ in wx:
                if stt in a_["states"]:
                    ev[a_["event"]] = ev.get(a_["event"], 0) + 1
            wx_by_state[stt] = ", ".join(f"{escape(k)}{' ×' + str(v) if v > 1 else ''}" for k, v in sorted(ev.items(), key=lambda x: -x[1])[:5])
    else:
        wx_by_state = {s: '<span class="muted">unavailable</span>' for s in S.R5_STATES}

    bans = banners(now, sw, sc, kpd, xr, pr, dr, au, iono, obs, wx or [], spc1, haf)

    # ---- sun table
    sun = []
    for name, lat, lon in SUN_CITIES:
        ev = P.sun_events(lat, lon, now)
        r, s_ = ev.get("sunrise"), ev.get("sunset")
        sun.append({"name": name, "rise": et(r), "set": et(s_),
                    "gl_dawn": f"{et(ev.get('dawn'))}–{et(r + timedelta(minutes=30)) if r else '—'}",
                    "gl_dusk": f"{et(s_ - timedelta(minutes=30)) if s_ else '—'}–{et(ev.get('dusk'))}"})

    # ---- space weather table rows
    fl24 = xr.get("flares_24h", [])
    big = max(fl24, key=lambda f: S.class_rank(f[1])) if fl24 else None
    counts = {}
    for _t, c_ in fl24:
        counts[c_[0]] = counts.get(c_[0], 0) + 1
    def fmt(v, f="{:.1f}"):
        return "—" if v is None else f.format(v)
    sw_rows = [
        ("Solar flux (SFI)", f"<b>{sf.get('sfi', '—')}</b> sfu" + (f" · 90-day mean {sf['sfi_90']}" if sf.get("sfi_90") else "") + (f" <span class='muted small'>({sf.get('sfi_sched', '').lower()} reading, {etd(sf.get('sfi_time'))} ET)</span>" if sf.get("sfi_time") else "")),
        ("Sunspot number", f"{si.get('ssn', '—')} <span class='muted small'>({si.get('ssn_date', '')})</span>"),
        ("Kp now / 24 h max", f"<b>{kpn:.2f}</b> / {kpmax24:.2f}"),
        ("Ap (daily)", f"{si.get('ap', '—')} <span class='muted small'>({si.get('ap_date', '')})</span>"),
        ("Solar wind", f"{fmt(sw.get('speed'), '{:.0f}')} km/s, density {fmt(sw.get('density'))} p/cm³, Bz {fmt(sw.get('bz'))} nT (3-h min {fmt(sw.get('bz_min3h'))})"),
        ("X-ray now", f"{xr.get('xray_class', '—')} <span class='muted small'>({et(xr.get('xray_time'))} ET)</span>"),
        ("Flares, last 24 h", (", ".join(f"{v} {k}" for k, v in sorted(counts.items())) + f" · largest {big[1]} at {etd(big[0])} ET") if big else "none"),
        ("D-RAP absorption", f"up to {dr.get('haf', 0):.1f} MHz over Region 5" + (f" <span class='muted small'>({escape(dr.get('xray_msg', ''))})</span>" if dr.get("xray_msg") else "")),
        ("Protons ≥10 MeV", f"{fmt(pr.get('p10'), '{:.2f}')} pfu (24 h max {fmt(pr.get('p10_max24'), '{:.2f}')}; S1 at 10)"),
        ("Aurora, northern tier", f"{au.get('aurora_max', '—')}% max probability (OVATION)"),
        ("NOAA scales now", f"R{sc.get('R', 0)} / S{sc.get('S', 0)} / G{sc.get('G', 0)}" + (f" · today R1–R2 {sc['r12_prob']}%, S1 {sc.get('s1_prob')}%" if sc.get("r12_prob") is not None else "")),
    ]

    # ---- 3-day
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
    today = now_et.date()
    o27v = [r for r in o27 if r[0] >= today][:14]

    # ---- charts
    rows = iono["rows"] if not iono["fallback"] else (iono["rows"] or [])
    t72 = now - timedelta(hours=72)
    gr = [r for r in rows if good(r) and r["t"] >= t72]
    chart_iono = C.line_chart([("foF2", "--s1", [(r["t"], r["foF2"]) for r in gr]),
                               ("MUF(3000)", "--s2", [(r["t"], r.get("MUF(D)")) for r in gr])],
                              t72, now, ymin=0, hlines=[(3.6, "80 m"), (7.15, "40 m"), (14.15, "20 m")],
                              unit=" MHz", title="foF2 and MUF(3000), last 72 hours")
    t7 = now - timedelta(days=7)
    chart_kp = C.kp_bars(kp3, t7, now)
    s30 = sf.get("sfi_30", [])
    chart_sfi = C.line_chart([("SFI", "--s1", s30)], now - timedelta(days=30), now, hlines=[(90, "low")],
                             title="Solar flux, last 30 days", gap_s=3 * 86400, tick_every=7) if s30 else '<p class="muted">No data.</p>'
    sfi_trend = ""
    if len(s30) >= 8:
        a7 = statistics.mean(v for _t, v in s30[-4:]); b7 = statistics.mean(v for _t, v in s30[-8:-4])
        sfi_trend = "rising" if a7 > b7 * 1.05 else "falling" if a7 < b7 * 0.95 else "steady"
    hrs = [(now - timedelta(hours=h)).replace(minute=0, second=0) for h in range(23, -1, -1)]
    chart_wspr = C.heatmap(hourly, P.BANDS, hrs) if hourly is not None else '<p class="muted">WSPR data unavailable this run.</p>'

    # ---- live tile initial values
    def wspr_html(o):
        if not o:
            return '<span class="muted">unavailable</span>'
        mx = max(sum(v[k] for k in ("nvis", "reg", "long")) for v in o.values()) or 1
        h = []
        for name, f, code in P.BANDS:
            n = sum(o.get(code, {}).get(k, 0) for k in ("nvis", "reg", "long"))
            h.append(f'<div class="wb"><span class="wl">{name}</span><span class="wbar"><i style="width:{100 * n / mx:.0f}%"></i></span><span class="wn">{n}</span></div>')
        return "".join(h)
    lt = iono["latest"] or {}
    live0 = {"kp": f"{kpn:.1f}", "kp_s": "quiet" if kpn < 3 else "unsettled" if kpn < 4 else "active" if kpn < 5 else "storm",
             "bz": f"{sw['bz']:+.1f} nT" if sw.get("bz") is not None else "—",
             "bz_s": ("south — storm driver" if (sw.get("bz") or 0) <= -10 else "slightly south" if (sw.get("bz") or 0) < 0 else "north — calm") if sw.get("bz") is not None else "",
             "sw": f"{sw['speed']:.0f} km/s" if sw.get("speed") else "—",
             "sw_s": ("fast stream / CME" if (sw.get("speed") or 0) >= 500 else "normal") if sw.get("speed") else "",
             "xr": xr.get("xray_class", "—"), "xr_s": "background" if xr.get("xray_class", "A")[0] in "AB" else "flaring" if xr.get("xray_class", "A")[0] in "MX" else "low",
             "sc": f"R{sc.get('R', 0)} S{sc.get('S', 0)} G{sc.get('G', 0)}",
             "fof2": f"{lt['foF2']:.1f} MHz" if lt.get("foF2") else "—",
             "fof2_s": f"MUF(3000) {lt['MUF(D)']:.1f} · {ago(lt.get('t'), now)}" if lt.get("MUF(D)") else "",
             "wspr_html": wspr_html(S.wspr_recent(0.5) if obs is not None else None)}

    # ---- scorecard history
    reps = history.get("reports", [])
    scored = [r["score"] for r in reps[-14:] if r.get("score")]
    score_hist = (round(100 * sum(s["hit"] for s in scored) / max(1, sum(s["tot"] for s in scored))), len(scored)) if len(scored) >= 2 else None

    next_t = (now_et + timedelta(hours=12)).replace(hour=7 if slot == "pm" else 19, minute=0)
    ctx = {"now": now, "report_id": slot_id, "slot_name": "Morning" if slot == "am" else "Evening",
           "title_time": now_et.strftime("%a %b %-d, %Y %-I:%M %p"), "next_time": next_t.strftime("%a %-I %p"),
           "rating": (word, reasons), "summary": summary, "banners": bans, "live0": live0,
           "now_table": now_table, "windows": windows, "paths": paths, "iono": iono,
           "fof2_txt": f"{cur['foF2']:.1f} MHz" if cur.get("foF2") else "—",
           "muf_txt": f"{cur['MUF(D)']:.1f} MHz" if cur.get("MUF(D)") else "—",
           "sw": sw, "sw_rows": sw_rows, "alerts": al, "days3": days3, "geo_rationale": f3.get("geo_rationale", ""),
           "o27": o27v, "chart_iono": chart_iono, "chart_kp": chart_kp, "chart_sfi": chart_sfi, "sfi_trend": sfi_trend,
           "chart_wspr": chart_wspr, "spc1": spc1, "spc2": spc2, "spc_txt": spc_txt, "wx_by_state": wx_by_state,
           "sun": sun, "score": score, "score_hist": score_hist, "fetched": S.FETCHED, "errors": S.ERRORS}

    # ---- write
    os.makedirs(os.path.join(args.out, "data"), exist_ok=True)
    os.makedirs(os.path.join(args.out, "archive"), exist_ok=True)
    with open(os.path.join(args.out, "index.html"), "w") as f:
        f.write(render(ctx, ""))
    with open(os.path.join(args.out, "archive", f"{slot_id}.html"), "w") as f:
        f.write(render(ctx, "../").replace('<div id="newer" class="newer" hidden>', '<div class="newer">This is an archived report. <a href="../">See the latest</a>.</div><div hidden>'))

    preds = {k: {str(code): now_table[k]["bands"][code]["status"] for _n, _f, code in P.BANDS} for k, *_ in P.CLASSES}
    reps.append({"id": slot_id, "time": now.isoformat(), "rating": word, "sfi": sf.get("sfi"), "kp_max24": kpmax24,
                 "fof2": cur.get("foF2"), "preds": preds})
    history["reports"] = reps[-120:]
    with open(os.path.join(args.out, "data", "history.json"), "w") as f:
        json.dump(history, f, indent=1)
    latest = {"slot_id": slot_id, "generated": now.isoformat(), "rating": word, "reasons": reasons,
              "sfi": sf.get("sfi"), "kp_now": kpn, "kp_max24": kpmax24, "scales": sc,
              "ionosonde": {"station": iono["station"]["name"], "time": lt.get("t").isoformat() if lt.get("t") else None,
                            "foF2": lt.get("foF2"), "MUF3000": lt.get("MUF(D)"), "hmF2": lt.get("hmF2"), "foEs": lt.get("foEs")},
              "best_now": {"nvis": nb, "regional": rb, "long": lb}, "banners": [b[1] for b in bans],
              "sources_unavailable": [k for k, _ in S.ERRORS]}
    with open(latest_path, "w") as f:
        json.dump(latest, f, indent=1)

    # ---- archive index + pruning
    adir = os.path.join(args.out, "archive")
    cutoff = (now_et - timedelta(days=ARCHIVE_DAYS)).strftime("%Y-%m-%d")
    files = sorted((x for x in os.listdir(adir) if x.endswith(".html") and x != "index.html"), reverse=True)
    for x in files:
        if x[:10] < cutoff:
            os.remove(os.path.join(adir, x))
    files = [x for x in files if x[:10] >= cutoff]
    by_id = {r["id"]: r for r in reps}
    items = "".join(
        f'<li><a href="{x}">{datetime.strptime(x[:10], "%Y-%m-%d"):%a %b %-d} · {"morning" if x[11:13] == "am" else "evening"}</a>'
        f' <span class="muted small">{escape(by_id.get(x[:-5], {}).get("rating", ""))}</span></li>' for x in files)
    with open(os.path.join(adir, "index.html"), "w") as f:
        f.write(f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Past reports · HF Conditions</title><link rel="stylesheet" href="../assets/site.css"></head><body>
<header class="top"><div class="wrap"><div class="brand"><span class="dot"></span>HF Conditions <span class="muted">· past reports</span></div><div class="stamp"><a href="../">latest report</a></div></div></header>
<main class="wrap"><section class="card"><h2>Past reports <span class="muted small">last {ARCHIVE_DAYS} days</span></h2><ul class="archive">{items}</ul></section></main></body></html>''')

    print(f"Built {slot_id}. Rating {word}. Unavailable: {[k for k, _ in S.ERRORS] or 'none'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
