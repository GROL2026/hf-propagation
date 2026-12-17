"""Publishes the versioned data contract: the /api/v1/ page, latest.json, and the VOACAP file under /api/v1/.

/api/v1/latest.json is /data/latest.json with "schema": 1 added. The other files under /api/v1/ (national.json,
regions/N.json, ionosondes, reference.json, index.json) are written by gen/api_export.py, called from gen/build.py.
Within version 1 fields are only ever added, never renamed, retyped or removed; a breaking change is published under
/api/v2/ and v1 keeps being published alongside it for a notice period announced on the contract page.
/data/latest.json is left exactly as it was.

main(site) runs from gen/api_export.py (and again from gen/nvis_build.py); finish(site) runs at the end of
gen/nvis_build.py and copies each region's VOACAP file into /api/v1/regions/N/nvis.json. Or run alone as:
    python gen/contract.py _site
Standard library only. A failure here must never stop the site, so every problem is printed and the run ends 0.
"""
import json
import os
import sys

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>HF Conditions data contract, version 1</title>
<style>
body{font:16px/1.5 system-ui,sans-serif;max-width:56rem;margin:2rem auto;padding:0 1rem;color:#1b1f23}
h1{font-size:1.6rem}h2{font-size:1.2rem;margin-top:2rem}h3{font-size:1rem;margin-top:1.4rem}
table{border-collapse:collapse;width:100%;margin:.5rem 0}th,td{border:1px solid #c8ccd0;padding:.35rem .5rem;text-align:left;vertical-align:top}
th{background:#f1f3f5}code{background:#f1f3f5;padding:0 .2rem}pre{background:#f1f3f5;padding:.7rem;overflow:auto}
</style></head><body>
<h1>HF Conditions data contract, version 1</h1>
<p>Machine-readable HF propagation conditions for the United States and the 10 FEMA regions, from <a href="/">hf.fairclouds.com</a>.
Everything the pages show is available as data. No key and no sign-in are needed, and any website may read it.
This is an unofficial personal project, not an official Army MARS product.</p>
<p>Start at <a href="/api/v1/index.json"><code>/api/v1/index.json</code></a>: it lists every file and when it was built.</p>

<h2>Files</h2>
<table>
<tr><th>File</th><th>What it holds</th></tr>
<tr><td><a href="/api/v1/index.json"><code>/api/v1/index.json</code></a></td><td>Catalog: every endpoint, the build time, the regions and ionosondes, and which sources failed.</td></tr>
<tr><td><a href="/api/v1/latest.json"><code>/api/v1/latest.json</code></a></td><td>The small summary (about 5 KB): national space weather and one row per region.</td></tr>
<tr><td><a href="/api/v1/national.json"><code>/api/v1/national.json</code></a></td><td>The whole country: space weather, NOAA alerts, 3-day and 27-day outlooks, weather alert counts, every ionosonde, the 10 region summaries, and the day's summary text.</td></tr>
<tr><td><code>/api/v1/regions/N.json</code> (N = 1 to 10)</td><td>Everything on region N's page: band tables now and for the next 9 hours, path outlook, ionosphere with 72-hour series, WSPR spots and 24-hour activity, weather, gray line, scorecard, and the analyst text.</td></tr>
<tr><td><code>/api/v1/regions/N/nvis.json</code></td><td>The VOACAP prediction for region N (when it ran this build). Its fields are those the NVIS page uses; it is not yet documented field by field.</td></tr>
<tr><td><a href="/api/v1/ionosondes.json"><code>/api/v1/ionosondes.json</code></a></td><td>The latest reading at every ionosonde, with age and quality.</td></tr>
<tr><td><code>/api/v1/ionosondes/CODE.json</code></td><td>One ionosonde's last 7 days, every scaled value (CODE as listed in the catalog, for example <code>AL945</code>).</td></tr>
<tr><td><a href="/api/v1/reference.json"><code>/api/v1/reference.json</code></a></td><td>What the fields mean: bands, distance classes, every ionosonde term with its explanation, regions with their states and cities, and the sources.</td></tr>
</table>
<p>Files update every build: every 30 minutes (:00 and :30 Eastern), plus quarter-hour builds while the gray line is over a region's headquarters.
A region file is 75 to 135 KB, about 20 KB compressed. Each ionosonde series is up to 450 KB, about 85 KB compressed.</p>

<h2>Conventions</h2>
<ul>
<li>Times are UTC, ISO 8601, ending in <code>Z</code>. (<code>latest.json</code> keeps its original <code>+00:00</code> form.)</li>
<li>A series is a list of <code>[time, value]</code> pairs, oldest first.</li>
<li>Frequencies are in MHz, heights and distances in km (miles where the name says <code>mi</code>). Bands are named as on the pages: <code>"160 m"</code> to <code>"6 m"</code>.</li>
<li>Path classes are <code>nvis</code> (in-state, about 0 to 300 mi), <code>regional</code> (300 to 800 mi) and <code>long</code> (800 mi and up). WSPR spots use 100 to 500 km, 500 to 1,300 km and over 1,300 km.</li>
<li>Band status is <code>open</code>, <code>marginal</code> or <code>closed</code>. The best band on a path is the highest open band at or below 85% of the path MUF.</li>
<li>A missing reading is <code>null</code>, never zero. Any value may be null unless this page says otherwise.</li>
</ul>

<h2>Stability promise</h2>
<ul>
<li><code>schema</code> is <code>1</code> in every file. Within version 1, fields are only added. None is renamed, changes type or is removed.</li>
<li>A breaking change is published at <code>/api/v2/</code>. Version 1 keeps being published alongside it, and the notice period is announced on this page.</li>
<li>Ignore keys you do not know.</li>
<li>Two kinds of content are passed through and their inner keys follow their sources, not this promise: the <code>hamqsl</code> and <code>wwv</code> blocks, and the NOAA <code>message</code> text. The wording of the <code>analyst</code> text changes every build; its keys do not.</li>
<li><code>/data/latest.json</code> and <code>/rN/nvis/data.json</code> have no stability promise. Use the files above.</li>
</ul>

<h2><code>latest.json</code> fields</h2>
<table>
<tr><th>Field</th><th>Meaning</th></tr>
<tr><td><code>schema</code>, <code>generated</code>, <code>slot_id</code></td><td>Contract version; when the build ran; the hour of the build in Eastern time (it changes once an hour).</td></tr>
<tr><td><code>space_weather</code></td><td>Good, Fair or Poor.</td></tr>
<tr><td><code>sfi</code>, <code>kp_now</code>, <code>kp_max24</code></td><td>Solar flux index, planetary Kp now, and its 24-hour maximum.</td></tr>
<tr><td><code>scales</code></td><td>NOAA scales <code>R</code>, <code>S</code>, <code>G</code> (0 to 5) and the percent chances <code>r12_prob</code>, <code>r3_prob</code>, <code>s1_prob</code>.</td></tr>
<tr><td><code>regions</code></td><td>One object per region: <code>id</code>, <code>nick</code>, <code>hub</code>, <code>states</code>, <code>rating</code> (Good, Fair, Poor) and <code>reasons</code>, <code>best</code> (<code>nvis</code>, <code>regional</code>, <code>long</code>), <code>step</code> (colour step 0 to 6), <code>day</code> ("Daytime", "Twilight" or "Night"), <code>foF2</code>, <code>MUF3000</code>, <code>ionosonde</code>, the quality flags <code>approx</code>, <code>stale</code>, <code>backup</code>, <code>banners</code>, and <code>score</code> (percent of recent forecasts WSPR confirmed).</td></tr>
<tr><td><code>sources_unavailable</code></td><td>Sources that failed in this build. A region whose own source is listed may carry cached or backup data.</td></tr>
</table>
<p>The quality flags travel with the values: <code>approx</code> means the ionosonde is far from the region or its readings were shifted in time, <code>stale</code> means the reading is old, and <code>backup</code> means modelled GPS-based data with no ionosonde. Show them next to any band you display.</p>

<h2><code>regions/N.json</code> fields</h2>
<table>
<tr><th>Field</th><th>Meaning</th></tr>
<tr><td><code>region</code></td><td>Id, name, time zone, headquarters, centre, states (code and name) and the WSPR search boxes.</td></tr>
<tr><td><code>rating</code>, <code>reasons</code>, <code>banners</code>, <code>phase</code>, <code>summary</code></td><td>Overall word, why it is not Good, warnings (each with <code>scope</code> "national" or "region"), day, twilight or night, and the one-paragraph summary as plain text.</td></tr>
<tr><td><code>best_now</code></td><td>Best band, other usable bands and path MUF for <code>nvis</code>, <code>regional</code> and <code>long</code>.</td></tr>
<tr><td><code>now</code></td><td>Every band for each class: status, the model's own status, the reason, and WSPR spots in the last hour.</td></tr>
<tr><td><code>forecast_12h</code></td><td>The "now" window and three 3-hour windows: expected foF2, MUF(3000), hmF2, Kp, best bands and status of every band. Guidance, not measurement.</td></tr>
<tr><td><code>paths</code></td><td>The best band from the headquarters to each major city, in each window, with the city's position and distance.</td></tr>
<tr><td><code>ionosphere</code></td><td>The station and its distance, quality flags, the latest value of every scaled characteristic, the typical value for this hour and the difference from it, the 72-hour series, and MUF at each ground distance (measured, or estimated when no measurement exists).</td></tr>
<tr><td><code>absorption</code>, <code>aurora</code></td><td>D-RAP absorption in the region and the highest aurora probability.</td></tr>
<tr><td><code>wspr</code></td><td>Spots and distinct stations by band and class for the last 60 and 30 minutes, and the 24-hour hourly counts behind the heat map.</td></tr>
<tr><td><code>weather</code></td><td>Thunderstorm risk today and tomorrow by state, NWS alerts by state, and the alert list for the region.</td></tr>
<tr><td><code>daylight</code></td><td>Sunrise, sunset and gray-line windows for the region's cities, and the next gray line at headquarters.</td></tr>
<tr><td><code>scorecard</code>, <code>rating_history</code></td><td>How the update from about 3 hours ago did against WSPR, and the rating and foF2 of recent builds.</td></tr>
<tr><td><code>analyst</code></td><td>Plain-language text written by Claude from the same numbers, with the time it was written. May be null. Unofficial.</td></tr>
<tr><td><code>links</code>, <code>classes</code>, <code>sources</code></td><td>Where to find the page and related files, what the classes mean, and the sources behind this file.</td></tr>
</table>

<h2><code>national.json</code> fields</h2>
<table>
<tr><th>Field</th><th>Meaning</th></tr>
<tr><td><code>rating</code>, <code>reasons</code>, <code>banners</code></td><td>The national space-weather word and its warnings.</td></tr>
<tr><td><code>space</code></td><td>Solar flux and its 30-day series, sunspots, Kp (now, 24-hour maximum, 12-hour forecast, 7-day series), Ap, solar wind and Bz series, X-ray class, flares and series, protons, electrons, NOAA scales and chances, flare probabilities, aurora edge and hemispheric power, the WWV message, and the HAMQSL conditions.</td></tr>
<tr><td><code>alerts</code></td><td>NOAA SWPC alerts, watches and warnings in effect, with the full message and a plain-language meaning.</td></tr>
<tr><td><code>outlook_3day</code>, <code>outlook_27day</code></td><td>NOAA's 3-day outlook (Kp, radio-blackout and radiation-storm chances) and the 27-day outlook of flux, Ap and Kp.</td></tr>
<tr><td><code>weather</code></td><td>Count of NWS alerts by state and event.</td></tr>
<tr><td><code>ionosondes</code></td><td>Every station with its latest reading, age and quality. The full 7 days are in <code>/api/v1/ionosondes/CODE.json</code>.</td></tr>
<tr><td><code>regions</code></td><td>The 10 region summaries as in <code>latest.json</code>, each with the URL of its file.</td></tr>
<tr><td><code>analyst</code></td><td>The day's summary text with a line ready to read on a net. May be null.</td></tr>
</table>

<h2>Rules for an app that reads it</h2>
<ul>
<li>Poll no more often than every 5 minutes. Every 10 is plenty. Use <code>If-None-Match</code> with the ETag so an unchanged file costs almost nothing.</li>
<li>Fetch only what you need. A region file is far smaller than the whole country; the ionosonde series are for charts and analysis, not for polling.</li>
<li>Treat data more than 60 minutes old as stale, and show its age (<code>generated</code>).</li>
<li>Keep the last good copy and use it, with its age, when the site is unreachable.</li>
<li>Send a User-Agent that names your app.</li>
<li>Read the JSON, not the HTML pages. Page layout changes without notice.</li>
</ul>

<h2>Examples</h2>
<pre>curl -s https://hf.fairclouds.com/api/v1/regions/5.json | jq '.best_now'
curl -s https://hf.fairclouds.com/api/v1/national.json | jq '.space.geomagnetic.kp_now'</pre>
<pre>const r = await fetch("https://hf.fairclouds.com/api/v1/regions/5.json");
const d = await r.json();
console.log(d.rating, d.best_now.regional.band, "built", d.generated);</pre>
<pre>import requests
d = requests.get("https://hf.fairclouds.com/api/v1/regions/5.json",
                 headers={"User-Agent": "my-app/1.0"}, timeout=20).json()
print(d["rating"], d["best_now"]["long"]["band"])</pre>

<h2>Credits and terms</h2>
<ul>
<li><b>Ionosonde data</b> (the <code>ionosphere</code> blocks, <code>ionosondes</code> files) come from the Lowell GIRO Data Center and the ionosonde operators, under CC BY-NC-SA 4.0: attribution, non-commercial, share-alike. An app that republishes them must carry the same terms.</li>
<li><b>Space weather, alerts, outlooks, D-RAP, aurora and GloTEC</b> are from NOAA's Space Weather Prediction Center, and <b>weather</b> from the National Weather Service and Storm Prediction Center: U.S. Government data.</li>
<li><b>Spot counts</b> are from WSPR.live (WSPRnet data); see wspr.live for its terms. The <code>hamqsl</code> block is from N0NBH's HAMQSL.com; see hamqsl.com for its terms.</li>
<li>The <code>analyst</code> text is written by Claude from the numbers above. It is a reading aid, not an official forecast.</li>
<li>Predictions are guidance. Do not use them for safety-critical decisions.</li>
</ul>
</body></html>
"""


def _load(path):
    with open(path) as f:
        return json.load(f)


def main(site=None):
    site = site or (sys.argv[1] if len(sys.argv) > 1 else "_site")
    src = os.path.join(site, "data", "latest.json")
    try:
        latest = _load(src)
        if not isinstance(latest, dict) or "regions" not in latest:
            raise ValueError("latest.json has no regions")
        out = os.path.join(site, "api", "v1")
        os.makedirs(out, exist_ok=True)
        with open(os.path.join(out, "latest.json"), "w") as f:
            json.dump({"schema": 1, **latest}, f, indent=1)
        with open(os.path.join(out, "index.html"), "w") as f:
            f.write(PAGE)
        print(f"Published {out}/latest.json and index.html")
    except Exception as e:  # noqa: BLE001
        print(f"Data contract not published this run: {type(e).__name__}: {e}")
    return 0


def finish(site=None):
    """After gen/nvis_build.py: copy each region's VOACAP file to /api/v1/regions/N/nvis.json and mark it in index.json."""
    site = site or (sys.argv[1] if len(sys.argv) > 1 else "_site")
    base = os.path.join(site, "api", "v1")
    have = []
    try:
        for n in range(1, 11):
            src = os.path.join(site, f"r{n}", "nvis", "data.json")
            if not os.path.exists(src):
                continue
            doc = _load(src)
            if not isinstance(doc, dict):
                continue
            dst = os.path.join(base, "regions", str(n), "nvis.json")
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst, "w") as f:
                json.dump({"schema": 1, **doc}, f, separators=(",", ":"))
            have.append(n)
        ip = os.path.join(base, "index.json")
        if os.path.exists(ip):
            idx = _load(ip)
            for r in idx.get("regions", []):
                r["nvis_available"] = r.get("id") in have
            with open(ip, "w") as f:
                json.dump(idx, f, indent=1, ensure_ascii=False)
        print(f"Data contract: VOACAP files for regions {have or 'none'} copied to /api/v1/regions/N/nvis.json")
    except Exception as e:  # noqa: BLE001
        print(f"Data contract (VOACAP files) not published this run: {type(e).__name__}: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
