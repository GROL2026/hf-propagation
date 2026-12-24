"""Machine-readable export of what the pages show, published under /api/v1/ (schema 1).

    index.json                    catalog: every endpoint, when it was built, which sources failed
    national.json                 space weather, NOAA alerts, outlooks, ionosondes, the 10 region summaries
    regions/N.json                everything on region N's page, as data
    ionosondes.json               latest reading at every ionosonde
    ionosondes/CODE.json          that station's last 7 days, every scaled value
    reference.json                bands, distance classes, ionosonde terms, regions: what the fields mean
    regions/N/nvis.json           VOACAP prediction (copied in by contract.py after gen/nvis_build.py runs)
    latest.json                   the small summary (gen/contract.py)

gen/build.py calls capture_region() and capture_national() with the numbers it has just computed for the pages, then
write() after the site folder exists, so the pages and the data cannot disagree. Every hook is wrapped by the caller:
a failure here prints a line and never stops the site. Standard library only.
"""
import html as _html
import json
import math
import os
import re
from datetime import date, datetime, timedelta, timezone

import physics as P
import regions as RG
import sources as S

SCHEMA = 1
REGION_DOCS = {}          # region id -> dict
NATIONAL = {}             # filled by capture_national
STATIONS = {}             # ionosonde code -> {"summary": {...}, "series": [...]}
BAND_NAME = {code: name for name, _f, code in P.BANDS}
CLASS_KEYS = [c[0] for c in P.CLASSES]            # the build's own keys: nvis, reg, long
CK = {"nvis": "nvis", "reg": "regional", "long": "long"}   # the names published (same as latest.json "best")

SOURCES = {
    "noaa_swpc": "NOAA Space Weather Prediction Center (space weather, alerts, outlooks, D-RAP, aurora, GloTEC). U.S. Government data.",
    "giro": "Lowell GIRO Data Center and the ionosonde operators (ionosonde readings). CC BY-NC-SA 4.0: attribution, non-commercial, share-alike.",
    "wspr": "WSPR.live (WSPRnet spots). See wspr.live for its terms.",
    "nws_spc": "National Weather Service alerts and NOAA Storm Prediction Center outlooks. U.S. Government data.",
    "hamqsl": "N0NBH HAMQSL.com solar data (the hamqsl block only). See hamqsl.com for its terms.",
    "analyst": "Plain-language text written by Claude from the same numbers (the analyst block). Unofficial.",
}


def clean(o):
    """Make anything JSON-safe: times as UTC ISO strings, tuples as lists, no NaN."""
    if isinstance(o, dict):
        return {str(k): clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    if isinstance(o, set):
        return [clean(v) for v in sorted(o, key=str)]
    if isinstance(o, datetime):
        t = o.astimezone(timezone.utc) if o.tzinfo else o.replace(tzinfo=timezone.utc)
        return t.strftime("%Y-%m-%dT%H:%M:%SZ")
    if isinstance(o, date):
        return o.isoformat()
    if isinstance(o, float):
        return float("%.6g" % o) if math.isfinite(o) else None     # 6 significant digits: keeps X-ray flux (1e-6) intact
    if o is None or isinstance(o, (bool, int, str)):
        return o
    return str(o)


def _txt(s):
    return re.sub(r"\s+", " ", _html.unescape(re.sub(r"<[^>]+>", "", s or ""))).strip()


def _num(r, keys=None):
    """A reading row as plain numbers: no times, no Nones."""
    skip = {"t", "t_obs", "cs"}
    return {k: v for k, v in r.items() if k not in skip and v is not None and (keys is None or k in keys)}


def _obs_time(r):
    return r.get("t_obs", r.get("t"))


def _best(best_bands, col):
    pick, others = best_bands(col)
    return {"band": pick, "also": others, "path_muf_mhz": col.get("muf")}


def _cell(c):
    if c in ("—", "none", None):
        return {"text": c, "best": None, "also": []}
    m = re.match(r"^(.*?)(?: \((.*)\))?$", c)
    return {"text": c, "best": m.group(1), "also": [x.strip() for x in (m.group(2) or "").split(",") if x.strip()]}


def _class_meta():
    return {CK[c[0]]: {"label": c[1], "range": c[2], "typical_ground_km": c[3]} for c in P.CLASSES}


def _iso(s):
    try:
        return datetime.fromisoformat(s)
    except (TypeError, ValueError):
        return s


# ------------------------------------------------------------------ one region

def _muf_by_distance(iono, now, G):
    """The MUF at each ground distance: measured (GIRO's D row) when there is one, else estimated from foF2, MUF(3000), hmF2."""
    good, tod_median, MUFD_KM = G["good"], G["tod_median"], G["MUFD_KM"]
    lt, rows = iono["latest"] or {}, iono["rows"]
    d1 = now - timedelta(hours=24)
    if not any(lt.get(f"MUF{d}") for d in MUFD_KM):
        lt = next((r for r in reversed(rows) if good(r) and r["t"] <= now and now - r["t"] < timedelta(hours=12)
                   and any(r.get(f"MUF{d}") for d in MUFD_KM)), {})
    if lt:
        out = []
        for d in MUFD_KM:
            k = f"MUF{d}"
            v = lt.get(k)
            vals = [r[k] for r in rows if r.get(k) is not None and d1 <= r["t"] <= now and good(r)]
            ok = [n for n, f, _c in P.BANDS if v and f <= 0.85 * v]
            out.append({"km": d, "mi": round(d / 1.609), "muf_mhz": v, "min_24h": min(vals) if vals else None,
                        "max_24h": max(vals) if vals else None, "typical_now": tod_median(rows, now, k),
                        "best_band": ok[-1] if ok else None})
        return {"kind": "measured", "reading_time": _obs_time(lt), "rows": out}
    cur = iono["latest"] or iono.get("last_any") or {}
    if not cur.get("foF2"):
        return None
    out = []
    for d in MUFD_KM:
        v = P.path_muf(cur["foF2"], cur.get("MUF(D)"), cur.get("hmF2"), d)
        ok = [n for n, f, _c in P.BANDS if v and f <= 0.85 * v]
        out.append({"km": d, "mi": round(d / 1.609), "muf_mhz": v, "best_band": ok[-1] if ok else None})
    return {"kind": "estimated", "reading_time": _obs_time(cur), "rows": out}


def _ai_meta(AN, rid, fast=False):
    """When and why the AI text was written, by which model, from which facts, and when it is next due."""
    try:
        m = AN.meta(rid, fast=bool(fast))
    except Exception:  # noqa: BLE001
        return None
    if not m:
        return None
    m["age_minutes"] = None
    try:
        m["age_minutes"] = int((datetime.now(timezone.utc) - datetime.fromisoformat(m["written"].replace("Z", "+00:00"))).total_seconds() // 60)
    except (TypeError, ValueError):
        pass
    m["unofficial"] = True
    return m


def _age(now, t):
    if not isinstance(t, datetime):
        return None
    return max(0.0, round((now - t).total_seconds() / 60, 1))


def freshness(now, sh):
    """How old every piece of data is: when each source was fetched (and whether from our polite cache), and the
    observation time of the key measurements. Ages are minutes at build time."""
    sources = []
    for label in sorted(S.FETCHED):
        t = S.FETCHED[label]
        sources.append({"source": label, "fetched": t, "age_minutes": _age(now, t),
                        "served_from": {"ttl": "cache (source changes slowly)", "not_modified": "cache (source unchanged)",
                                        "stale_after_error": "cache (source failed this build)"}.get(S.FROM_CACHE.get(label), "network"),
                        "refetch_every_minutes": round(S.TTL[label] / 60) if label in S.TTL else None})
    sw, kpd, xr, pr, sf = sh.get("sw") or {}, sh.get("kpd") or {}, sh.get("xr") or {}, sh.get("pr") or {}, sh.get("sf") or {}
    obs = {"solar_wind_magnetic_field": sw.get("mag_time"), "solar_wind_plasma": sw.get("wind_time"),
           "kp_estimated_1min": kpd.get("kp_now_time"), "xray": xr.get("xray_time"), "protons": pr.get("p10_time"),
           "solar_flux": sf.get("sfi_time")}
    try:
        import glotec
        keys = sorted((glotec._HIST or {}).get("rows", {}))
        obs["glotec_backup"] = datetime.fromisoformat(keys[-1] + ":00+00:00") if keys else None
    except Exception:  # noqa: BLE001
        obs["glotec_backup"] = None
    iono = {}
    for code in STATIONS:
        sm = STATIONS[code]["summary"]
        iono[code] = {"reading_time": sm.get("reading_time"), "age_minutes": sm.get("age_minutes"),
                      "fetch_state": S.GIRO_STATE.get(code), "fetch_mode": S.GIRO_FETCH.get(code)}
    return {"build_started": now, "observations": {k: {"time": v, "age_minutes": _age(now, v)} for k, v in obs.items()},
            "ionosondes": iono, "sources": sources,
            "note": "Build time is when fetching began; pages and files publish 3 to 4 minutes later. Sources with "
                    "refetch_every_minutes are asked only that often because they change slowly; all others are asked every build."}


def _region_freshness(now, iono, st, L):
    lt = iono.get("latest") or {}
    t = _obs_time(lt) if lt else None
    return {"build_started": now,
            "ionosphere": {"source": "glotec_backup" if iono["backup"] else "ionosonde", "station": st["code"],
                           "reading_time": t, "age_minutes": _age(now, t),
                           "fetch_state": S.GIRO_STATE.get(st["code"]), "fetch_mode": S.GIRO_FETCH.get(st["code"])},
            "wspr_fetched": S.FETCHED.get(f"WSPR.live spots R{L['n']} (last 60 min)"),
            "aurora_forecast_time": (L.get("au") or {}).get("aurora_time"),
            "national": "/api/v1/national.json (freshness block: every source and observation time)"}


def capture_region(R, sh, L, G):
    """R: the region; sh: shared data; L: build_region's locals(); G: build.py's globals()."""
    n, now, slot_id = R["id"], L["now"], L["slot_id"]
    best_bands, good, tod_median = G["best_bands"], G["good"], G["tod_median"]
    iono, lt, cur = L["iono"], (L["iono"]["latest"] or {}), L["cur"]
    hub = R["hub"]
    st = iono["station"]

    # ---- band tables: now, and the next three 3-hour windows
    def classes(table):
        return {CK[ck]: {"path_muf_mhz": table[ck]["muf"],
                     "bands": [{"band": name, "mhz": f, "wspr_code": code, "status": table[ck]["bands"][code]["status"],
                                "model_status": table[ck]["bands"][code]["pred"], "why": table[ck]["bands"][code]["why"],
                                "wspr_spots_1h": table[ck]["bands"][code]["heard"]} for name, f, code in P.BANDS]}
                for ck in CLASS_KEYS}
    windows = []
    for w in L["windows"]:
        is_now = w["label"] == "Now"
        iv = cur if is_now else w.get("iv", {})
        t0 = w["t0"]
        windows.append({
            "label": w["label"], "is_now": is_now, "starts": t0, "ends": None if is_now else t0 + timedelta(hours=3),
            "sky": None if is_now else w["sub"].split(",")[0], "kp_forecast": w.get("kp"),
            "ionosphere": {"foF2": iv.get("foF2"), "MUF3000": iv.get("MUF(D)"), "hmF2": iv.get("hmF2")},
            "best": {CK[ck]: _best(best_bands, w["table"][ck]) for ck in CLASS_KEYS},
            "status": {CK[ck]: {name: w["table"][ck]["bands"][code]["status"] for name, f, code in P.BANDS} for ck in CLASS_KEYS}})

    paths = []
    for p, (name, lat, lon) in zip(L["paths"], R["paths"]):
        paths.append({"name": name, "lat": lat, "lon": lon, "miles": p["mi"], "km": round(p["mi"] * 1.609),
                      "by_window": [dict(_cell(c), window=w["label"]) for c, w in zip(p["cells"], L["windows"])]})

    # ---- ionosphere
    rows = iono["rows"]
    t72 = now - timedelta(hours=72)
    keys = ("foF2", "MUF(D)", "hmF2", "fmin", "fxI", "foE", "foEs", "TEC", "M(D)")
    series = [dict({"t": _obs_time(r)}, **_num(r, keys)) for r in rows if good(r) and t72 <= r["t"] <= now]
    typical = {k: tod_median(rows, now, k) for k in ("foF2", "MUF(D)", "hmF2", "fmin") if lt.get(k) is not None}
    vs = {k: (round((lt[k] - typical[k]) / typical[k] * 100, 1) if typical.get(k) else None) for k in typical}
    cs = lt.get("cs")
    ionosphere = {
        "source": "glotec_backup" if iono["backup"] else "ionosonde",
        "station": {"code": st["code"], "name": st["name"], "lat": st["lat"], "lon": st["lon"],
                    "model": S.GIRO_META.get(st["code"], {}).get("model"),
                    "distance_mi": round(iono["dist_km"] / 1.609), "primary_for_region": iono["primary"]},
        "approximate": iono["approx"], "stale": iono["stale"], "shifted_to_local_solar_time": iono["shifted"],
        "shift_hours": round(iono["shift_h"], 2) if iono["shifted"] else 0,
        "reading_time": _obs_time(lt) if lt else None, "confidence_pct": cs if (cs is not None and cs >= 0 and cs != 999) else None,
        "manual_scaling": cs == 999,
        "latest": _num(lt), "typical_now": typical, "vs_typical_pct": vs,
        "foF2_range_last_hour": list(iono["hour_range"]) if iono["hour_range"] else None,
        "series_72h": series,
        "series_note": "t is the observation time at the station; values are not shifted. Full 7-day data with every value: see station_url.",
        "muf_by_distance": _muf_by_distance(iono, now, G),
        "station_url": f"/api/v1/ionosondes/{st['code']}.json" if not iono["backup"] else None}

    # ---- WSPR
    def wspr_block(o):
        if o is None:
            return None
        return [{"band": BAND_NAME.get(b), "wspr_code": b,
                 "spots": {CK[ck]: v.get(ck, 0) for ck in CLASS_KEYS},
                 "stations": {CK[ck]: v.get(ck + "_tx", 0) for ck in CLASS_KEYS}} for b, v in sorted(o.items())]
    hourly = L["hourly"]
    wspr = {"available": L["obs"] is not None,
            "classes_km": {"nvis": "100-500", "regional": "500-1300", "long": "1300+"},
            "band_note": "band is null for WSPR.live band codes outside the 160 m to 6 m list (wspr_code is as WSPR.live reports it).",
            "last_60_min": wspr_block(L["obs"]), "last_30_min": wspr_block(L["obs30"]),
            "hourly_24h": ([{"hour": t, "band": BAND_NAME.get(b), "wspr_code": b,
                             "spots_100_1300_km": a, "spots_over_1300_km": c} for t, b, a, c in hourly]
                           if hourly is not None else None),
            "total_spots_1h": sum(sum(v.get(k, 0) for k in ("nvis", "reg", "long")) for v in (L["obs"] or {}).values()) if L["obs"] is not None else None}

    # ---- weather
    wx = L["wx"]
    by_state = []
    for s_ in R["states"]:
        ev = {}
        for a_ in (wx or []):
            if s_ in a_["states"]:
                ev[a_["event"]] = ev.get(a_["event"], 0) + 1
        by_state.append({"state": s_, "name": RG.STATE_NAMES.get(s_, s_), "spc_covered": bool(R["wx"].get(s_)), "spc_today": L["spc1"].get(s_),
                         "spc_tomorrow": L["spc2"].get(s_), "nws_alerts": ev if wx is not None else None})
    weather = {"spc_available": sh["spc1"] is not None, "nws_available": wx is not None, "by_state": by_state,
               "nws_alerts": [a_ for a_ in (wx or []) if set(a_["states"]) & set(R["states"])],
               "spc_scale": ["TSTM", "MRGL", "SLGT", "ENH", "MDT", "HIGH"],
               "spc_note": "spc_today and spc_tomorrow are null when the state is covered and has no risk category, or when spc_covered is false (outside the lower 48)."}

    # ---- daylight and gray line
    daylight = []
    for name, lat, lon in R["sun"]:
        ev = P.sun_events(lat, lon, now)
        r, s_ = ev.get("sunrise"), ev.get("sunset")
        daylight.append({"name": name, "lat": lat, "lon": lon, "next_sunrise": r, "next_sunset": s_,
                         "gray_line_dawn": [ev.get("dawn"), r + timedelta(minutes=30) if r else None],
                         "gray_line_dusk": [s_ - timedelta(minutes=30) if s_ else None, ev.get("dusk")]})
    hev = P.sun_events(hub[1], hub[2], now)
    nxt = min([(t, w) for w, t in (("sunrise", hev.get("sunrise")), ("sunset", hev.get("sunset"))) if t] or [(None, None)])

    # ---- scorecard
    score, sh_ = L["score"], L["score_hist"]
    scorecard = {"last_update": ({"agreed": score["hit"], "of": score["tot"], "pct": round(100 * score["hit"] / max(1, score["tot"])),
                                  "window": [_iso(x) for x in score["window"]]} if score else None),
                 "recent": ({"pct": sh_[0], "updates_scored": sh_[1]} if sh_ else None),
                 "rule": "A call is right when a band predicted open or marginal had at least 3 WSPR spots at that distance, or a band predicted closed had fewer."}

    ai = L.get("ai")
    AN = G["AN"]
    analyst = ({**ai, "written": AN.written_iso(n) or None, **(_ai_meta(AN, n, L.get("ai_fast")) or {})} if ai else None)
    bans = L["bans"]
    nat_b = set(map(tuple, sh["space_banners"]))
    doc = {
        "schema": SCHEMA, "generated": now, "slot_id": slot_id,
        "region": {"id": n, "name": f"FEMA Region {n}", "nick": R["nick"], "timezone": R["tz"],
                   "hub": {"name": hub[0], "lat": hub[1], "lon": hub[2]}, "center": {"lat": R["center"][0], "lon": R["center"][1]},
                   "states": [{"code": s_, "name": RG.STATE_NAMES.get(s_, s_)} for s_ in R["states"]],
                   "wspr_boxes": [{"lat_min": b[0], "lat_max": b[1], "lon_min": b[2], "lon_max": b[3]} for b in R["boxes"]]},
        "rating": L["word"], "reasons": L["reasons"],
        "banners": [{"severity": b[0], "headline": b[1], "text": b[2], "scope": "national" if tuple(b) in nat_b else "region"} for b in bans],
        "phase": L["day"], "sun_elevation_deg": round(L["sun_el"], 1),
        "summary": _txt(L["summary"]),
        "best_now": {CK[ck]: _best(best_bands, L["now_table"][ck]) for ck in CLASS_KEYS},
        "now": classes(L["now_table"]),
        "forecast_12h": windows,
        "paths": {"from": {"name": hub[0], "lat": hub[1], "lon": hub[2]}, "to": paths},
        "ionosphere": ionosphere,
        "absorption": {"haf_mhz": L["haf"], "drap_highest_in_region_mhz": L["dr"]["haf"], "xray_message": L["dr"].get("xray_msg"),
                       "note": "haf_mhz is zero at night; drap_highest is the raw D-RAP value."},
        "aurora": {"max_probability_pct": L["au"].get("aurora_max"), "forecast_time": L["au"].get("aurora_time")},
        "wspr": wspr, "weather": weather,
        "daylight": {"locations": daylight, "next_gray_line_at_hub": {"event": nxt[1], "time": nxt[0]}},
        "scorecard": scorecard,
        "rating_history": [{"time": _iso(r.get("time")), "rating": r.get("rating"), "foF2": r.get("fof2")} for r in L["reps"]],
        "analyst": analyst,
        "freshness": _region_freshness(now, iono, st, L),
        "links": {"page": f"/r{n}/", "nvis_page": f"/r{n}/nvis/", "nvis_json": f"/api/v1/regions/{n}/nvis.json",
                  "nvis_summary_json": f"/api/v1/regions/{n}/nvis_summary.json",
                  "national": "/api/v1/national.json", "reference": "/api/v1/reference.json"},
        "classes": _class_meta(),
        "sources": ["noaa_swpc", "giro" if not iono["backup"] else "noaa_swpc", "wspr", "nws_spc"] + (["analyst"] if analyst else [])}
    doc["sources"] = sorted(set(doc["sources"]))
    REGION_DOCS[n] = doc


# ------------------------------------------------------------------- national

def capture_national(sh, summaries, L, G):
    """sh: shared data; summaries: the region summaries; L: build_overview's locals(); G: build.py's globals()."""
    now, slot_id = L["now"], L["slot_id"]
    sf, si, kpd, xr, pr, sc, sw = sh["sf"], sh["si"], sh["kpd"], sh["xr"], sh["pr"], sh["sc"], sh["sw"]
    f3 = sh["f3"]
    AN = G["AN"]

    d3 = []
    for i, d in enumerate(f3.get("days", [])):
        c = sh["days3"][i] if i < len(sh["days3"]) else {}
        kps = [v for (dd, _h), v in f3["kp_blocks"].items() if dd == d.isoformat()]
        d3.append({"date": d, "label": c.get("label"), "rating": c.get("word"), "kp_max": max(kps) if kps else None,
                   "r1_r2_pct": f3["r12"][i] if i < len(f3.get("r12", [])) else None,
                   "r3_plus_pct": f3["r3"][i] if i < len(f3.get("r3", [])) else None,
                   "s1_plus_pct": f3["s1"][i] if i < len(f3.get("s1", [])) else None})
    wx = sh["wx"]
    wx_by_state = {}
    for a_ in (wx or []):
        for s_ in a_["states"]:
            wx_by_state.setdefault(s_, {})
            wx_by_state[s_][a_["event"]] = wx_by_state[s_].get(a_["event"], 0) + 1
    alerts = [{"time": a["time"], "kind": a["kind"], "headline": a["head"], "valid_to": a["valid_to"],
               "meaning": G["alert_meaning"](a["head"]) or None, "message": a["msg"].strip()} for a in sh["al"]]

    primary = {}
    for R in RG.REGIONS:
        primary.setdefault(R["iono"][0], []).append(R["id"])
    stations = {}
    for code, (name, lat, lon) in RG.IONOSONDES.items():
        if code.startswith("GT"):
            continue
        allrows = G["_GIRO"].get(code) or []
        rr = [r for r in allrows if r.get("foF2") is not None and r["t"] <= now and not S.false_trace(r)]
        r = rr[-1] if rr else None
        age = int((now - r["t"]).total_seconds() // 60) if r else None
        cs = r.get("cs") if r else None
        summ = {"code": code, "name": name, "lat": lat, "lon": lon, "model": S.GIRO_META.get(code, {}).get("model"),
                "primary_for_regions": primary.get(code, []), "fetch_state": S.GIRO_STATE.get(code),
                "reading_time": r["t"] if r else None, "age_minutes": age, "stale": r is None or age > 120,
                "confidence_pct": cs if (cs is not None and cs >= 0 and cs != 999) else None, "manual_scaling": cs == 999,
                "latest": _num(r) if r else None, "series_url": f"/api/v1/ionosondes/{code}.json",
                "ionogram_url": f"https://lgdc.uml.edu/ionoweb/latest?&ursiCode={code}"}
        stations[code] = {"summary": summ,
                          "series": [dict({"t": r2["t"], "cs": r2.get("cs")}, **_num(r2), **({"rejected": "false_trace"} if S.false_trace(r2) else {}))
                                     for r2 in allrows if r2.get("t")]}
    STATIONS.clear()
    STATIONS.update(stations)

    nat = L.get("nat")
    kp3 = sh["kp3"]
    NATIONAL.clear()
    NATIONAL.update({
        "schema": SCHEMA, "generated": now, "slot_id": slot_id,
        "rating": L["word"], "reasons": sh["space"][1],
        "banners": [{"severity": b[0], "headline": b[1], "text": b[2]} for b in sh["space_banners"]],
        "space": {
            "solar_flux": {"sfi": sf.get("sfi"), "time": sf.get("sfi_time"), "reading": sf.get("sfi_sched"),
                           "mean_90_day": sf.get("sfi_90"), "trend": sh["sfi_trend"] or None, "series_30d": sf.get("sfi_30")},
            "sunspots": {"number": si.get("ssn"), "date": si.get("ssn_date")},
            "geomagnetic": {"kp_now": sh["kpn"], "kp_now_time": kpd.get("kp_now_time"), "kp_max_24h": sh["kpmax24"],
                            "kp_forecast_max_12h": sh["kp12"], "kp_3h_series": [[t, k] for t, k in kp3],
                            "ap": si.get("ap"), "ap_date": si.get("ap_date"), "ap_history": si.get("ap_hist")},
            "solar_wind": {k: sw.get(k) for k in ("speed", "density", "bz", "bt", "bz_min3h", "bz_south_min", "speed_max3h",
                                                  "mag_time", "wind_time", "bz_series", "speed_series")},
            "xray": {"class": xr.get("xray_class"), "flux": xr.get("xray_flux"), "time": xr.get("xray_time"),
                     "flares_24h": [{"time": t, "class": c} for t, c in xr.get("flares_24h", [])],
                     "flares_7d": [{"time": t, "class": c} for t, c in xr.get("flares_7d", [])], "series_24h": sh["xrs"]},
            "protons": {"p10_pfu": pr.get("p10"), "p10_max_24h": pr.get("p10_max24"), "time": pr.get("p10_time")},
            "electrons": {"e2_flux": sh["el"].get("e2"), "e2_max_24h": sh["el"].get("e2_max24"), "series": sh["el"].get("series")},
            "noaa_scales": {"R": sc.get("R"), "S": sc.get("S"), "G": sc.get("G"), "r1_r2_prob_today_pct": sc.get("r12_prob"),
                            "r3_plus_prob_today_pct": sc.get("r3_prob"), "s1_prob_today_pct": sc.get("s1_prob")},
            "flare_probabilities": sh["fp"],
            "aurora": {"southern_edge_lat_na_10pct": sh["aurora_edge"], "hemispheric_power_gw": sh["hp"]},
            "wwv": sh["ww"], "hamqsl": sh["hq"]},
        "alerts": alerts,
        "outlook_3day": {"issued": f3.get("issued"), "rationale": f3.get("geo_rationale"), "days": d3,
                         "kp_3h_blocks": [{"date": d, "start_hour_utc": h, "kp": v} for (d, h), v in sorted(f3.get("kp_blocks", {}).items())]},
        "outlook_27day": [{"date": d, "flux": fl, "ap": ap, "kp_max": k} for d, fl, ap, k in sh["o27"]],
        "weather": {"nws_available": wx is not None, "total_alerts": len(wx) if wx is not None else None, "by_state": wx_by_state},
        "ionosondes": [v["summary"] for v in stations.values()],
        "regions": [dict(s_, url=f"/api/v1/regions/{s_['id']}.json", page=f"/r{s_['id']}/") for s_ in summaries],
        "analyst": ({**nat, "written": AN.written_iso("nat") or None, **(_ai_meta(AN, "nat") or {})} if nat else None),
        "freshness": freshness(now, sh),
        "sources_unavailable": [k for k, _ in S.ERRORS],
        "sources": sorted(SOURCES)})


# ------------------------------------------------------------------ reference

def reference(G):
    groups = []
    for gname, items in G["ION_GROUPS"]:
        chars = []
        for key, label, unit, nd, why in items:
            ex = G["EXPLAIN"].get(key)
            chars.append({"key": key, "label": label, "unit": unit or None, "decimals": nd, "summary": why,
                          **({"what_it_is": ex[0], "how_to_read": ex[1], "why_it_matters": ex[2]} if ex else {})})
        groups.append({"group": gname, "characteristics": chars})
    return {
        "schema": SCHEMA,
        "bands": [{"band": n, "centre_mhz": f, "wspr_code": c} for n, f, c in P.BANDS],
        "distance_classes": [dict(key=CK[k], label=lab, range=rng, typical_ground_km=km) for k, lab, rng, km, w in P.CLASSES],
        "wspr_classes_km": {"nvis": "100-500", "regional": "500-1300", "long": "1300+"},
        "status_values": {"open": "the band should work on that kind of path", "marginal": "may work, weak or unreliable", "closed": "should not work"},
        "ratings": {"Good": "quiet space weather", "Fair": "unsettled or a minor disturbance", "Poor": "a storm or a strong disturbance"},
        "noaa_scales": {"R": "radio blackouts 0-5", "S": "solar radiation storms 0-5", "G": "geomagnetic storms 0-5"},
        "usable_margin": "The best band on a path is the highest open band at or below 85% of the path MUF.",
        "ionosonde_characteristics": groups,
        "ionosonde_muf_distances_km": list(G["MUFD_KM"]),
        "regions": [{"id": R["id"], "nick": R["nick"], "timezone": R["tz"], "hub": {"name": R["hub"][0], "lat": R["hub"][1], "lon": R["hub"][2]},
                     "center": {"lat": R["center"][0], "lon": R["center"][1]}, "states": R["states"],
                     "ionosondes_in_order": R["iono"], "path_cities": [{"name": p[0], "lat": p[1], "lon": p[2]} for p in R["paths"]]}
                    for R in RG.REGIONS],
        "ionosondes": [{"code": c, "name": v[0], "lat": v[1], "lon": v[2]} for c, v in RG.IONOSONDES.items() if not c.startswith("GT")],
        "sources": SOURCES}


def _endpoints():
    ep = [
        ("/api/v1/index.json", "This catalog."),
        ("/api/v1/latest.json", "Small summary: national space weather and one row per region."),
        ("/api/v1/national.json", "Everything national: space weather, NOAA alerts, 3-day and 27-day outlooks, weather, ionosondes, region summaries."),
        ("/api/v1/regions/{id}.json", "Everything on one region's page, as data (id 1 to 10)."),
        ("/api/v1/regions/{id}/nvis.json", "VOACAP active prediction for one region (when it ran this build)."),
        ("/api/v1/ionosondes.json", "Latest reading at every ionosonde."),
        ("/api/v1/ionosondes/{code}.json", "One ionosonde's last 7 days, every scaled value."),
        ("/api/v1/reference.json", "What the fields mean: bands, distance classes, ionosonde terms, regions, sources."),
        ("/api/v1/regions/{id}/nvis_summary.json", "Compact VOACAP digest: per circuit and UTC hour, MUF and best voice/data frequency with reliability; best net range by hour."),
        ("/api/v1/fido.json", "Region 5 channel picks (designators only), newest first, one per Region 5 AI refresh."),
        ("/api/v1/schema/{name}.schema.json", "JSON Schema for each file (index, latest, national, region, nvis_summary, ionosondes, reference, fido).")]
    return [{"path": p, "description": d} for p, d in ep]


# ---------------------------------------------------------------------- write

def _next_build(gen):
    try:
        t = datetime.fromisoformat(gen)
        t = t.replace(second=0) - timedelta(minutes=t.minute % 10) + timedelta(minutes=10)
        return t
    except (TypeError, ValueError):
        return None


def _dump(path, doc, indent=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(clean(doc), f, separators=None if indent else (",", ":"), indent=indent, ensure_ascii=False)


def write(site, latest, G):
    """Write every file under <site>/api/v1/, then the contract page and latest.json (gen/contract.py)."""
    base = os.path.join(site, "api", "v1")
    gen, slot = latest.get("generated"), latest.get("slot_id")
    written = []
    if NATIONAL:
        _dump(os.path.join(base, "national.json"), NATIONAL)
        written.append("national.json")
        _dump(os.path.join(base, "ionosondes.json"), {"schema": SCHEMA, "generated": gen, "slot_id": slot,
                                                         "stations": [v["summary"] for v in STATIONS.values()]})
        for code, v in STATIONS.items():
            _dump(os.path.join(base, "ionosondes", f"{code}.json"),
                  {"schema": SCHEMA, "generated": gen, "slot_id": slot, "station": v["summary"], "series_7d": v["series"],
                   "series_note": "t is the observation time at the station. cs is the autoscaling confidence (percent, 999 = manual, null = unknown)."})
        written.append("ionosondes")
    for n, doc in sorted(REGION_DOCS.items()):
        _dump(os.path.join(base, "regions", f"{n}.json"), doc)
    if REGION_DOCS:
        written.append(f"{len(REGION_DOCS)} regions")
    _dump(os.path.join(base, "reference.json"), reference(G), indent=1)
    index = {"schema": SCHEMA, "generated": gen, "slot_id": slot,
             "updates": "every 10 minutes (:00, :10, :20 ... Eastern); files publish 3 to 4 minutes after the build starts",
             "next_build_expected": _next_build(gen),
             "poll_no_more_often_than": "every 5 minutes; send If-None-Match (ETag) or Cache-Control: no-cache, because GitHub Pages lets caches keep a copy up to 10 minutes",
             "freshness": NATIONAL.get("freshness"),
             "endpoints": _endpoints(),
             "regions": [{"id": n, "nick": d["region"]["nick"], "url": f"/api/v1/regions/{n}.json", "nvis_url": f"/api/v1/regions/{n}/nvis.json",
                          "page": f"/r{n}/"} for n, d in sorted(REGION_DOCS.items())],
             "ionosondes": [{"code": c, "name": v["summary"]["name"], "url": f"/api/v1/ionosondes/{c}.json"} for c, v in STATIONS.items()],
             "sources": SOURCES, "sources_unavailable": latest.get("sources_unavailable", []),
             "contract": "/api/v1/"}
    _dump(os.path.join(base, "index.json"), index, indent=1)
    try:
        import contract
        contract.main(site)
        import schema_gen
        index["schemas"] = schema_gen.write(base)
        _dump(os.path.join(base, "index.json"), index, indent=1)
    except Exception as e:  # noqa: BLE001
        print(f"data contract failed: {type(e).__name__}: {e}")
    print(f"API export: {', '.join(written)} under /api/v1/")
