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
<tr><td><a href="/api/v1/index.json"><code>/api/v1/index.json</code></a></td><td>Catalog: every endpoint, the build time and <code>next_build_expected</code>, the regions (with <code>nvis_available</code>) and ionosondes, which sources failed, the <code>freshness</code> block, and the links to the JSON Schemas (<code>schemas</code>).</td></tr>
<tr><td><a href="/api/v1/latest.json"><code>/api/v1/latest.json</code></a></td><td>The small summary (about 5 KB): national space weather and one row per region.</td></tr>
<tr><td><a href="/api/v1/national.json"><code>/api/v1/national.json</code></a></td><td>The whole country: space weather, NOAA alerts, 3-day and 27-day outlooks, weather alert counts, every ionosonde, the 10 region summaries, the AI day's summary with its structured reading, and the <code>freshness</code> block (every source's age).</td></tr>
<tr><td><code>/api/v1/regions/N.json</code> (N = 1 to 10)</td><td>Everything on region N's page: band tables now and for the next 9 hours, path outlook, ionosphere with 72-hour series, WSPR spots and 24-hour activity, weather, gray line, scorecard, the AI analysis (text, structured reading and inputs), freshness, and the VOACAP best net range now.</td></tr>
<tr><td><code>/api/v1/regions/N/nvis_summary.json</code></td><td>The VOACAP prediction for region N, digested (about 120 KB, 10 KB compressed): for every city pair and UTC hour, the MUF and the best frequency for voice and for data with its reliability; the best net frequency range for each hour; the model settings; the VOACAP-vs-WSPR scorecard. Start here.</td></tr>
<tr><td><code>/api/v1/regions/N/nvis.json</code></td><td>The full VOACAP prediction (about 650 KB, 130 KB compressed): every planner frequency with SNR and its spread, MUF-day percentages, antenna-height deltas and coverage maps. Its fields are those the NVIS page uses.</td></tr>
<tr><td><a href="/api/v1/fido.json"><code>/api/v1/fido.json</code></a></td><td>Region 5 channel picks, newest first: one designator (never a frequency) per Region 5 AI refresh, chosen by the VOACAP planner on the Cleveland to Minneapolis circuit. The latest 24 are also in <code>regions/5.json</code> under <code>channel_pick</code>.</td></tr>
<tr><td><code>/api/v1/schema/NAME.schema.json</code></td><td>A JSON Schema for each file (<code>index</code>, <code>latest</code>, <code>national</code>, <code>region</code>, <code>nvis_summary</code>, <code>ionosondes</code>, <code>reference</code>, <code>fido</code>), inferred from the published files every build. They never forbid extra keys.</td></tr>
<tr><td><a href="/api/v1/ionosondes.json"><code>/api/v1/ionosondes.json</code></a></td><td>The latest reading at every ionosonde, with age and quality.</td></tr>
<tr><td><code>/api/v1/ionosondes/CODE.json</code></td><td>One ionosonde's last 7 days, every scaled value (CODE as listed in the catalog, for example <code>AL945</code>). A row with <code>"rejected": "false_trace"</code> is interference the autoscaler took for an echo (<code>fmin</code> above 5 MHz and over 1.5 × the IRI model's foF2); it is kept here as reported, but nothing else on the site uses it, and your app should skip it too.</td></tr>
<tr><td><a href="/api/v1/reference.json"><code>/api/v1/reference.json</code></a></td><td>What the fields mean: bands, distance classes, every ionosonde term with its explanation, regions with their states and cities, and the sources.</td></tr>
</table>
<p>Files update every build: every 10 minutes (:00, :10, :20 and so on, Eastern). A build starts fetching on the ten-minute mark and publishes 3 to 4 minutes later.
<code>index.json</code> gives <code>next_build_expected</code>. A region file is 90 to 140 KB, 15 to 25 KB compressed; <code>national.json</code> about 75 KB, 15 KB compressed. Each ionosonde series is up to 450 KB, about 85 KB compressed.</p>

<h2>How fresh the data is</h2>
<p>Each source is read as often as it changes and no more, so the sources are not overloaded and the site is not throttled:
NOAA's one-minute space-weather data, alerts, D-RAP, aurora, GloTEC and NWS alerts every build; ionosondes every build, asking GIRO only for readings newer than the ones already held
(the whole 7 days are re-read every 6 hours); WSPR every build, paced under WSPR.live's limit (the 24-hour activity map every 30 minutes);
slow products (daily indices, 3-day and 27-day outlooks, flare probabilities, the WWV message, HAMQSL, SPC outlooks) only when they can have changed.</p>
<p>Every file says how old its data is. <code>national.json</code> and <code>index.json</code> carry a <code>freshness</code> block:
when each source was fetched and whether it came from the network or from the copy kept between builds (<code>served_from</code>),
the observation time and age of the key measurements (solar wind, 1-minute Kp, X-ray, protons, flux, GloTEC), and every ionosonde's latest reading with its age.
Each region file has its own <code>freshness</code> block for its ionosphere source and WSPR.</p>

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
<li>Ignore keys you do not know. The fixed-value lists in the AI <code>structured</code> block may gain values within version 1; treat a value you do not know as unknown.</li>
<li>Two kinds of content are passed through and their inner keys follow their sources, not this promise: the <code>hamqsl</code> and <code>wwv</code> blocks, and the NOAA <code>message</code> text. The wording of the <code>analyst</code> text changes each time it is rewritten; its keys do not.</li>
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
<tr><td><code>scorecard</code>, <code>rating_history</code></td><td>How the update from about 3 hours ago did against WSPR, and the rating and foF2 of recent updates (one kept per half hour).</td></tr>
<tr><td><code>analyst</code></td><td>Written by Claude from the same numbers. May be null. Unofficial. See "AI analysis" below.</td></tr>
<tr><td><code>freshness</code></td><td>Reading time, age, fetch state and fetch mode of the region's ionosphere source; when WSPR was read; the aurora forecast time.</td></tr>
<tr><td><code>voacap</code></td><td>The VOACAP best net range now (voice and data) and the station it is tuned to, with links to the summary and full files. Added after the VOACAP step; absent in a build where VOACAP did not run.</td></tr>
<tr><td><code>channel_pick</code></td><td>Region 5 only: the latest channel designator and the last 24 picks (see <code>fido.json</code>).</td></tr>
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
<tr><td><code>analyst</code></td><td>The day's summary text with a line ready to read on a net, plus the same metadata and <code>structured</code> block as a region (national version: <code>overall</code>, <code>confidence</code>, <code>trend_24h</code>, <code>best_regions</code>, <code>weakest_regions</code>, <code>risks</code>). May be null.</td></tr>
<tr><td><code>freshness</code></td><td>Every source with its fetch time and <code>served_from</code>; observation times of the key measurements; every ionosonde's latest reading, age, fetch state and fetch mode.</td></tr>
</table>

<h2>AI analysis</h2>
<p>The <code>analyst</code> block in each region file holds Claude's reading of that region's numbers, as prose and as data:</p>
<table>
<tr><th>Field</th><th>Meaning</th></tr>
<tr><td><code>summary</code>, <code>changes</code>, <code>watch</code>, <code>sources</code>, <code>report_card</code>, <code>alert</code></td><td>The text shown on the page (<code>alert</code> is empty unless NOAA has a watch, warning or alert in effect).</td></tr>
<tr><td><code>structured</code></td><td>The same reading in fixed values: <code>overall</code> (Good, Fair, Poor), <code>confidence</code> (high, medium, low), <code>trend_12h</code> (improving, steady, worsening, mixed),
<code>recommended_bands</code> and <code>usable_bands</code> for <code>nvis</code>, <code>regional</code>, <code>long</code> (band names as in <code>reference.json</code>), <code>source_agreement</code> (agree, partial, disagree, unknown),
<code>trusted_source</code> (ionosonde, glotec_backup, model, wspr, unknown), <code>risks</code> (each with <code>type</code>, <code>severity</code>, <code>when</code>, <code>detail</code>) and <code>key_numbers_cited</code>.
Every value is checked against these lists when it is written; anything else is stored as null.</td></tr>
<tr><td><code>written</code>, <code>age_minutes</code>, <code>next_scheduled_refresh</code></td><td>When it was written, how old it is now, and when the next scheduled refresh is due.</td></tr>
<tr><td><code>refresh_reason</code></td><td><code>scheduled</code> (every 3 hours), <code>gray_line</code> (every 10 minutes while the gray line is over the region's headquarters), <code>conditions_changed: …</code> (early, at most every 30 minutes, with what changed), <code>first</code> or <code>format_update</code>.</td></tr>
<tr><td><code>refresh_policy</code></td><td>The schedule and the list of sharp changes that trigger an early refresh.</td></tr>
<tr><td><code>model</code>, <code>format_version</code></td><td>The Claude model that wrote it, and the version of the requested format.</td></tr>
<tr><td><code>facts</code></td><td>Exactly what Claude was given: the numbers behind the text. Use it to check the text or to write your own.</td></tr>
<tr><td><code>conditions_at_writing</code></td><td>Rating, best bands, alerts, Kp, foF2 and data source when it was written, used to decide on an early refresh.</td></tr>
</table>
<p>The AI text describes the build in which it was written; the numbers elsewhere in the file are always from this build. Compare <code>conditions_at_writing</code> with the current values to see whether it still applies.</p>

<h2>Rules for an app that reads it</h2>
<ul>
<li>Poll no more often than every 5 minutes; every 10 matches the build. GitHub Pages lets caches keep a copy for up to 10 minutes, so for the newest data send <code>Cache-Control: no-cache</code> with <code>If-None-Match</code> (the ETag): an unchanged file then costs almost nothing. Polling just after <code>next_build_expected</code> plus 4 minutes gets each build as soon as it is out.</li>
<li>Fetch only what you need. A region file is far smaller than the whole country; the ionosonde series are for charts and analysis, not for polling.</li>
<li>Treat a file more than 30 minutes old as stale, and show its age (<code>generated</code>). For individual readings use the <code>freshness</code> blocks.</li>
<li>Keep the last good copy and use it, with its age, when the site is unreachable.</li>
<li>Send a User-Agent that names your app.</li>
<li>Read the JSON, not the HTML pages. Page layout changes without notice.</li>
</ul>

<h2>Examples</h2>
<pre>curl -s https://hf.fairclouds.com/api/v1/regions/5.json | jq '.best_now'
curl -s https://hf.fairclouds.com/api/v1/national.json | jq '.space.geomagnetic.kp_now'
curl -s https://hf.fairclouds.com/api/v1/regions/5.json | jq '.analyst.structured, .analyst.written, .analyst.refresh_reason'
curl -s https://hf.fairclouds.com/api/v1/national.json | jq '.freshness.ionosondes'

# newest copy, cheaply: revalidate with the ETag from your last response
curl -s -H 'Cache-Control: no-cache' -H 'If-None-Match: "ETAG-FROM-LAST-TIME"' -D - \
     https://hf.fairclouds.com/api/v1/regions/5.json -o r5.json   # 304 = unchanged</pre>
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
<li><b>VOACAP</b> predictions (the <code>nvis</code> files) are computed with VOACAP (NTIA/ITS) through voacapl, tuned to the region's ionosonde.</li>
<li>The <code>analyst</code> text and <code>structured</code> reading are written by Claude (Anthropic) from the numbers above. They are a reading aid, not an official forecast.</li>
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


def _hour_iso(gen, h_utc):
    """The next time (from the build) that the UTC hour is h_utc, as ISO."""
    from datetime import datetime, timedelta
    t = datetime.fromisoformat(gen.replace("Z", "+00:00")).replace(minute=0, second=0, microsecond=0)
    return (t + timedelta(hours=(h_utc - t.hour) % 24)).strftime("%Y-%m-%dT%H:%M:%SZ")


def nvis_summary(doc):
    """A compact, documented digest of the VOACAP file: for each circuit and UTC hour, the MUF and the best
    frequency for voice and for data with its reliability; the best net frequency range by hour; the scorecard."""
    import voacap as V
    F, gen = doc["freqs"], doc["generated"]

    def best(c, h, mode):
        cand = [(V.rel(c["s"][h][i], c["l"][h][i], c["u"][h][i], V.RSN[mode]), -i, F[i]) for i in range(len(F))
                if c["m"][h][i] is not None and c["m"][h][i] >= 50]
        if not cand:
            return None, 0.0
        r, _i, f = max(cand)
        return f, round(r, 2)

    circuits = []
    for c in doc.get("circ", []):
        hours = []
        for h in range(24):
            fv, rv = best(c, h, "voice")
            fd, rd = best(c, h, "data")
            hours.append({"hour_utc": h, "time": _hour_iso(gen, h), "muf_mhz": c["muf"][h],
                          "voice": {"best_mhz": fv, "reliability": rv}, "data": {"best_mhz": fd, "reliability": rd}})
        circuits.append({"tx": c["tx"], "rx": c["rx"], "kind": c["kind"], "km": c["km"], "hours": hours})

    def nb(h, mode):
        b = V.net_best(doc, h, mode)
        if not b:
            return None
        (lo, hi), n, f, tot = b
        return {"range_mhz": [lo, hi], "freq_mhz": f, "pairs_served": n, "pairs_total": tot}

    return {"schema": 1, "generated": gen, "region": doc.get("region"),
            "model": {"engine": "VOACAP (voacapl)", "power_w": round(doc.get("power_kw", 0.1) * 1000), "antenna": "NVIS half-wave dipole, 25 ft",
                      "noise": "residential man-made, -145 dBW/Hz at 3 MHz", "required_snr_db_hz": V.RSN, "sfi": doc.get("sfi"),
                      "ssn": doc.get("ssn"), "month": doc.get("month"), "absorption_haf_mhz": doc.get("haf")},
            "tuned_to": ({k: doc["tune"].get(k) for k in ("code", "name", "fof2", "muf3000", "obs_time")} if doc.get("tune") else None),
            "tuning_factor_now_pct": (round((doc["fac400"][doc["nowH"]] - 1) * 100) if doc.get("tune") else None),
            "now_hour_utc": doc.get("nowH"),
            "net_best_by_hour": [{"hour_utc": h, "time": _hour_iso(gen, h), "voice": nb(h, "voice"), "data": nb(h, "data")} for h in range(24)],
            "net_hours_utc": doc.get("netH"),
            "circuits": circuits,
            "scorecard_now": doc.get("scoreNow"), "scorecard_7d": doc.get("score"),
            "notes": {"reliability": "Share of days in the month the path works at that SNR (VOACAP), 0 to 1.",
                      "best_mhz": "The planner frequency with the highest reliability among those at or below the path's MUF on at least half the days.",
                      "net_best": "The frequency range (MHz) whose best frequency serves the most in-region city pairs at 80 % reliability.",
                      "full_data": "Every frequency, SNR spread and coverage map: nvis.json alongside this file."}}


def fido_log(site):
    """data/fido.txt (Region 5 channel picks, newest first) as data: [{time, designator}]. Designators only."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    out = []
    path = os.path.join(site, "fido.txt")
    if not os.path.exists(path):
        return out
    for line in open(path):
        p = line.split()
        if len(p) < 4:
            continue
        try:
            t = datetime.strptime(f"{p[0]} {p[1]}", "%Y-%m-%d %H:%M").replace(tzinfo=ZoneInfo("America/New_York"))
            out.append({"time": t.astimezone(ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%SZ"), "local": f"{p[0]} {p[1]} {p[2]}", "designator": p[3]})
        except ValueError:
            continue
    return out


def finish(site=None):
    """After gen/nvis_build.py: copy each region's VOACAP file to /api/v1/regions/N/nvis.json, write its compact
    summary (nvis_summary.json), add a voacap block to regions/N.json, publish the Region 5 channel picks, and mark
    all of it in index.json."""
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
            try:
                summ = nvis_summary(doc)
                with open(os.path.join(base, "regions", str(n), "nvis_summary.json"), "w") as f:
                    json.dump(summ, f, separators=(",", ":"))
                rp = os.path.join(base, "regions", f"{n}.json")
                if os.path.exists(rp):
                    rd = _load(rp)
                    nowh = next((x for x in summ["net_best_by_hour"] if x["hour_utc"] == summ["now_hour_utc"]), None)
                    rd["voacap"] = {"generated": summ["generated"], "tuned_to": summ["tuned_to"], "now": nowh,
                                    "summary_url": f"/api/v1/regions/{n}/nvis_summary.json", "full_url": f"/api/v1/regions/{n}/nvis.json"}
                    with open(rp, "w") as f:
                        json.dump(rd, f, separators=(",", ":"), ensure_ascii=False)
            except Exception as e:  # noqa: BLE001
                print(f"VOACAP summary for region {n} not written: {type(e).__name__}: {e}")
        picks = fido_log(site)
        if picks:
            fido = {"schema": 1, "region": 5, "channels": ["M139", "M094", "M165", "M117", "M116"],
                    "method": "Best designator for the next 3 hours on the VOACAP planner circuit Cleveland, OH to Minneapolis, MN "
                              "(100 W, 40 ft dipole), chosen at each Region 5 AI analysis refresh. Designators only.",
                    "latest": picks[0], "picks": picks, "text_log": "/fido.txt"}
            with open(os.path.join(base, "fido.json"), "w") as f:
                json.dump(fido, f, indent=1)
            rp = os.path.join(base, "regions", "5.json")
            if os.path.exists(rp):
                rd = _load(rp)
                rd["channel_pick"] = {"latest": picks[0], "recent": picks[:24], "method": fido["method"], "log_url": "/api/v1/fido.json"}
                with open(rp, "w") as f:
                    json.dump(rd, f, separators=(",", ":"), ensure_ascii=False)
        ip = os.path.join(base, "index.json")
        if os.path.exists(ip):
            idx = _load(ip)
            for r in idx.get("regions", []):
                r["nvis_available"] = r.get("id") in have
                if r.get("id") in have:
                    r["nvis_summary_url"] = f"/api/v1/regions/{r['id']}/nvis_summary.json"
            if picks:
                idx.setdefault("extras", {})["region5_channel_picks"] = "/api/v1/fido.json"
            try:
                import schema_gen
                idx["schemas"] = schema_gen.write(base)
            except Exception as e:  # noqa: BLE001
                print(f"schemas not written: {type(e).__name__}: {e}")
            with open(ip, "w") as f:
                json.dump(idx, f, indent=1, ensure_ascii=False)
        print(f"Data contract: VOACAP files and summaries for regions {have or 'none'}; channel picks: {len(picks)}")
    except Exception as e:  # noqa: BLE001
        print(f"Data contract (VOACAP files) not published this run: {type(e).__name__}: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
