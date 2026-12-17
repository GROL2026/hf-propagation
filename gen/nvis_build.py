#!/usr/bin/env python3
"""Second step of the hourly build: the VOACAP active prediction (MARS NVIS planner).

Runs after gen/build.py in .github/workflows/report.yml, and only when build.py produced a site this hour.
For each region in voacap.ENABLED it writes _site/rN/nvis/index.html and data.json, and adds a summary
card to _site/rN/index.html (just under the "HF in Region N" heading). If VOACAP is missing or fails,
the NVIS page says the prediction is unavailable and the rest of the site is untouched.

    python gen/nvis_build.py              # after gen/build.py
    python gen/nvis_build.py --site DIR   # site folder (default <repo>/_site)
    python gen/nvis_build.py --data DIR   # where nvis-score.json is kept (default <repo>/data, committed by the workflow)
"""
import argparse
import json
import os
import shutil
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from html import escape
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(__file__))
import build as B  # noqa: E402  (page header, ionosonde helpers)
import sources as S  # noqa: E402
import physics as P  # noqa: E402
import regions as RG  # noqa: E402
import make_map  # noqa: E402
import voacap as V  # noqa: E402
import analyst as AN  # noqa: E402
import glotec as G  # noqa: E402

HERE = os.path.dirname(__file__)
ET = ZoneInfo("America/New_York")
NVIS_BODY = open(os.path.join(HERE, "nvis.html")).read()
CSS = '<link rel="stylesheet" href="/assets/nvis.css">'


_GIRO = {}


def giro_rows(code):
    """Last ~3 days only (all the tuning uses), fetched once per station per run to go easy on GIRO."""
    if code not in _GIRO:
        _GIRO[code] = S.giro(code, 80, f"GIRO {code} (80 h)") or []
    return _GIRO[code]


def handoff_for(R):
    """The ionosphere gen/build.py chose for this region this run, so the main page and the NVIS planner always agree."""
    try:
        h = json.load(open("/tmp/hf-iono-handoff.json")).get(str(R["id"]))
        if not h or not h["rows"]:
            return None
        rows = []
        for r in h["rows"]:
            r = dict(r)
            r["t"] = datetime.fromisoformat(r["t"])
            rows.append(r)
        return h["station"], rows
    except Exception as e:  # noqa: BLE001
        print(f"Region {R['id']}: no ionosphere handoff ({type(e).__name__}); fetching again")
        return None


def station_for(R, now):
    shared = handoff_for(R)
    if shared:
        return shared
    """First ionosonde in the region's list with a fresh reading (same rule as the region page).
    GTn entries are the NOAA GloTEC backup at the region's centre (glotec.py)."""
    for code in R["iono"]:
        rows = giro_rows(code)
        if any(B.good(r) and now - r["t"] < timedelta(hours=2) for r in rows):
            break
    else:
        code = R["iono"][0]
        rows = giro_rows(code)
    name, lat, lon = RG.IONOSONDES[code]
    return {"code": code, "name": name, "lat": lat, "lon": lon}, rows


def states_geojson():
    path = "/tmp/us-states.json"          # gen/build.py usually downloaded it already for the FEMA map
    if not os.path.exists(path):
        try:
            req = urllib.request.Request(make_map.GEOJSON_URL, headers={"User-Agent": S.UA})
            with urllib.request.urlopen(req, timeout=60) as r, open(path, "wb") as f:
                f.write(r.read())
        except Exception as e:  # noqa: BLE001  the map just has no outlines
            print("state outlines unavailable:", e)
    return path


def rng(b):
    return f"{b[0][0]}–{b[0][1]} MHz" if b and b[1] else "no single range"


def card(n, nv):
    head = (CSS + '<section class="card nvcard"><h2>MARS NVIS planner <span class="vbadge">VOACAP active prediction</span></h2>')
    if not nv:
        return head + ('<p class="muted">The VOACAP prediction could not be computed this hour. It normally updates every 30 minutes; '
                       f'see <a href="/r{n}/nvis/">the NVIS planner</a>.</p></section>')
    vs = V.summary(nv)
    parts = [f'<div class="best"><div class="bl">Right now</div><div class="bv">{rng(vs["now"])}</div>'
             f'<div class="ts">{vs["now"][1]} of {vs["now"][3]} city pairs at 80%+ reliability (voice, 100 W)</div></div>']
    gen = datetime.fromisoformat(nv["generated"]).replace(minute=0, second=0)
    for h, b in vs["nets"]:
        when = gen + timedelta(hours=(h - nv["nowH"]) % 24)
        parts.append(f'<div class="best"><div class="bl">{when.astimezone(ET):%-I %p} ET net</div><div class="bv">{rng(b)}</div>'
                     f'<div class="ts">{b[1]} of {b[3]} pairs at 80%+ (best at {b[2]:g} MHz)</div></div>')
    dev = vs["dev"]
    if vs["tuned"]:
        src = ("the NOAA GloTEC backup (no fresh ionosonde reading)" if nv["tune"].get("backup")
               else f'the {escape(nv["tune"]["name"])} ionosonde')
        tuned = (f'Tuned to {src}: the ionosphere is running '
                 + (f"{abs(dev)}% {'below' if dev < 0 else 'above'}" if abs(dev) >= 5 else "close to")
                 + " VOACAP's normal for this hour.")
    else:
        tuned = "Not tuned this hour (no fresh ionosonde or backup reading), so this is plain VOACAP."
    return (head + f'<div class="best3">{"".join(parts)}</div><p class="note">{tuned} Re-run every 30 minutes for '
            f'{len(nv["cities"])} Region {n} cities with a 25 ft NVIS dipole. A prediction, not a measurement. '
            f'<a href="/r{n}/nvis/"><b>Open the NVIS planner</b></a> for every city pair, the net planner, a path explorer '
            'and coverage maps.</p></section>')


def page(R, nv, now, slot_id):
    n = R["id"]
    B.set_tz(R["tz"])
    nt = (datetime.now(B.ET) + timedelta(hours=1)).replace(minute=0)
    head = B.page_head(f"VOACAP Active Prediction · Region {n} NVIS · HF Conditions",
                       f"VOACAP active prediction (updated every 30 minutes) for MARS NVIS paths in FEMA Region {n}, tuned to the live ionosonde.",
                       f'data-report-id="{slot_id}" data-region="{n}" data-tz="{R["tz"]}" data-tzl="{B.TZL}"',
                       f"FEMA Region {n} · NVIS planner",
                       f"VOACAP active prediction · {now.astimezone(B.ET):%a %b %-d, %-I:%M %p} {B.TZL} · next ~{nt:%-I %p}", n)
    head = head.replace('<link rel="stylesheet" href="/assets/site.css">', '<link rel="stylesheet" href="/assets/site.css">\n' + CSS)
    body = NVIS_BODY.replace("{{N}}", str(n)).replace("{{NICK}}", escape(R["nick"]))
    if "nets" not in V.ENABLED.get(n, {}):
        body = body.replace('<div class="netcards" id="netcards"></div>',
                            '<p class="note">Net times for this region are not set yet, so there are no net cards. The 24-hour '
                            'chart below still shows which ranges serve the most city pairs each hour.</p>'
                            '<div class="netcards" id="netcards"></div>')
        body = body.replace(" Dashed columns are the region's scheduled nets.", "")
    o = [head, body]
    if not nv:
        o.append('<script>document.getElementById("nv-app").innerHTML = "<section class=\\"card\\"><h2>Prediction unavailable '
                 'this hour</h2><p>VOACAP could not be run in this update. It is normally re-run every 30 minutes; check back after '
                 'the next update.</p></section>";</script>')
    tn = nv.get("tune") if nv else None
    if tn and tn.get("backup"):
        credit = "NOAA SWPC GloTEC (backup ionosphere, GPS-derived) · Lowell GIRO Data Center (region's ionosondes, CC-BY-NC-SA 4.0)"
    else:
        credit = f"Lowell GIRO Data Center ({escape(tn['name']) if tn else 'region' + chr(39) + 's'} ionosonde, CC-BY-NC-SA 4.0) · NOAA SWPC GloTEC (backup)"
    o.append(f"""</main>
<footer class="wrap foot"><img class="mars-mark" src="/assets/mars-logo.png" alt="MARS emblem" width="40" height="40" loading="lazy">VOACAP active prediction, recomputed every 30 minutes · <a href="/r{n}/">Region {n} HF conditions</a> · maintained by Wayne Harris · <a href="https://github.com/GROL2026/hf-propagation">source</a>{' · <a href="data.json">data (JSON)</a>' if nv else ''}<br>
Data: {credit} · NOAA SWPC solar flux and D-RAP · VOACAP via voacapl (J. Watson's Linux port of the NTIA/ITS model) · state outlines: PublicaMundi.</footer>
<script src="/assets/live.js" defer></script>
{'<script src="/assets/nvis.js" defer></script>' if nv else ''}
</body></html>""")
    return "".join(o)


def log_fido_if_refreshed(nv, now):
    """Each time Region 5's AI analysis has been refreshed, log the planner's best channel (designator only) at the top of data/fido.txt."""
    try:
        slot = (B.load_json(AN.CACHE, {}).get("5") or {}).get("slot")
        st = B.load_json(AN.FIDO_STATE, {})
        if not slot or slot == st.get("slot"):
            return
        pick = V.fido_pick(nv, AN.FIDO_CHANNELS, now)
        if not pick:
            print("fido pick unavailable (planner circuit missing); will retry next build")
            return
        AN.log_fido(pick, slot)
        json.dump({"slot": slot}, open(AN.FIDO_STATE, "w"))
        print(f"fido.txt: {pick}")
    except Exception as e:  # noqa: BLE001
        print(f"fido log failed: {type(e).__name__}: {e}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", default=os.path.join(B.ROOT, "_site"))
    ap.add_argument("--data", default=os.path.join(B.ROOT, "data"))
    args = ap.parse_args()
    score_path = os.path.join(args.data, "nvis-score.json")
    hist = B.load_json(score_path, {})
    if not os.path.exists(os.path.join(args.site, "index.html")):
        print("No site built this hour; nothing to do.")
        return 0
    try:                                    # the versioned /api/v1 copy of latest.json; never stops the prediction
        import contract
        contract.main(args.site)
    except Exception as e:  # noqa: BLE001
        print(f"data contract failed: {type(e).__name__}: {e}")
    now = datetime.now(timezone.utc).replace(microsecond=0)
    latest = B.load_json(os.path.join(args.site, "data", "latest.json"), {})
    slot_id = latest.get("slot_id", "")
    G.update()          # keep the GloTEC backup history current every hour, even when the ionosondes are fine
    sfi = S.solar_flux().get("sfi")
    grid = S.drap_grid()
    for R in RG.REGIONS:
        n = R["id"]
        if n not in V.ENABLED:
            continue
        cfg = dict(R, **V.ENABLED[n])
        nv = None
        try:
            station, rows = station_for(R, now)
            sun_el = P.sun_elevation(now, *R["center"])
            haf = S.drap(grid, R["boxes"])["haf"] if sun_el > -5 else 0.0
            nv = V.run(cfg, station, rows, sfi, haf, now)
            if nv:
                nv["states"] = V.outlines(R, states_geojson())
                wspr = S.wspr_recent(RG.box_sql(R["boxes"]), 1, f" R{n} NVIS scorecard")
                V.score_record(hist, n, nv.get("scoreNow"), wspr)
                nv["score"] = V.score_summary(hist, n)
        except Exception as e:  # noqa: BLE001
            print(f"Region {n} VOACAP failed: {type(e).__name__}: {e}")
            nv = None
        if n == 5 and nv:
            log_fido_if_refreshed(nv, now)
        d = os.path.join(args.site, f"r{n}", "nvis")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "index.html"), "w") as f:
            f.write(page(R, nv, now, slot_id))
        if nv:
            with open(os.path.join(d, "data.json"), "w") as f:
                json.dump(nv, f, separators=(",", ":"))
        rp = os.path.join(args.site, f"r{n}", "index.html")
        marker = f'<h2 class="sect">HF in Region {n}</h2>'
        if os.path.exists(rp):
            html = open(rp).read()
            if marker in html:
                with open(rp, "w") as f:
                    f.write(html.replace(marker, marker + card(n, nv), 1))
            else:
                print(f"Region {n} page has no '{marker}' heading; summary card not added.")
        print(f"Region {n} VOACAP active prediction: {'ok' if nv else 'unavailable'}"
              + (f", tuned to {nv['tune']['code']}" if nv and nv.get("tune") else ", not tuned" if nv else ""))
    if os.path.exists(AN.FIDO_FILE):
        shutil.copy(AN.FIDO_FILE, os.path.join(args.site, "fido.txt"))
    try:                                    # the VOACAP files under /api/v1/regions/N/nvis.json
        import contract
        contract.finish(args.site)
    except Exception as e:  # noqa: BLE001
        print(f"data contract (VOACAP files) failed: {type(e).__name__}: {e}")
    if hist.get("rows"):
        os.makedirs(args.data, exist_ok=True)
        with open(score_path, "w") as f:
            json.dump(hist, f, separators=(",", ":"))
    print("Unavailable sources:", [k for k, _ in S.ERRORS] or "none")
    return 0


if __name__ == "__main__":
    sys.exit(main())
