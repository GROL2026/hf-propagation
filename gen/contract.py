"""Publishes the versioned data contract: _site/api/v1/latest.json and _site/api/v1/index.html.

/api/v1/latest.json is /data/latest.json with "schema": 1 added. Within version 1 fields are only ever added,
never renamed, retyped or removed; a breaking change is published under /api/v2/ and v1 keeps being published
alongside it for a notice period announced on the contract page. /data/latest.json is left exactly as it was.

Called from gen/nvis_build.py right after the "no site" check (the workflow file cannot be changed from here), or
run alone as: python gen/contract.py _site
Standard library only. A failure here must never stop the site, so every problem is printed and the run ends 0.
"""
import json
import os
import sys

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>HF Conditions data contract, version 1</title>
<style>
body{font:16px/1.5 system-ui,sans-serif;max-width:52rem;margin:2rem auto;padding:0 1rem;color:#1b1f23}
h1{font-size:1.6rem}h2{font-size:1.2rem;margin-top:2rem}
table{border-collapse:collapse;width:100%;margin:.5rem 0}th,td{border:1px solid #c8ccd0;padding:.35rem .5rem;text-align:left;vertical-align:top}
th{background:#f1f3f5}code{background:#f1f3f5;padding:0 .2rem}pre{background:#f1f3f5;padding:.7rem;overflow:auto}
</style></head><body>
<h1>HF Conditions data contract, version 1</h1>
<p>Machine-readable HF propagation conditions for the 10 FEMA regions, from <a href="/">hf.fairclouds.com</a>.
No key and no sign-in are needed, and any website may read it. This is an unofficial personal project, not an official Army MARS product.</p>

<h2>Endpoint</h2>
<p><a href="/api/v1/latest.json"><code>https://hf.fairclouds.com/api/v1/latest.json</code></a>
updates every build (every 30 minutes, and in the quarter-hour gray-line windows). It is about 5 KB, about 1 KB compressed.</p>

<h2>Stability promise</h2>
<ul>
<li><code>schema</code> is <code>1</code>. Within version 1, fields are only added. None is renamed, changes type or is removed.</li>
<li>A breaking change is published at <code>/api/v2/</code>. Version 1 keeps being published alongside it, and the notice period is announced on this page.</li>
<li>Ignore keys you do not know, and tolerate a missing optional field. A value marked "may be null" can be null.</li>
<li><code>/data/latest.json</code> carries the same data without a schema number and has no stability promise. Use <code>/api/v1/latest.json</code>.</li>
</ul>

<h2>Top-level fields</h2>
<table>
<tr><th>Field</th><th>Meaning</th></tr>
<tr><td><code>schema</code></td><td>Contract version, the number 1.</td></tr>
<tr><td><code>generated</code></td><td>When this build ran, ISO 8601 with a UTC offset. Use it to judge freshness.</td></tr>
<tr><td><code>slot_id</code></td><td>The hour of the build in Eastern time. It changes once an hour, so it cannot show a half-hour build.</td></tr>
<tr><td><code>space_weather</code></td><td>Overall word for space-weather conditions: Good, Fair or Poor.</td></tr>
<tr><td><code>sfi</code></td><td>Solar flux index (10.7 cm). May be null.</td></tr>
<tr><td><code>kp_now</code>, <code>kp_max24</code></td><td>Planetary Kp now and its 24-hour maximum.</td></tr>
<tr><td><code>scales</code></td><td>NOAA scales <code>R</code>, <code>S</code>, <code>G</code> (0 to 5) and the percent chances <code>r12_prob</code>, <code>r3_prob</code>, <code>s1_prob</code>. Chances may be null.</td></tr>
<tr><td><code>regions</code></td><td>One object per region, below.</td></tr>
<tr><td><code>sources_unavailable</code></td><td>Names of data sources that failed in this build. A region whose own source is listed here may carry cached or backup data.</td></tr>
</table>

<h2>Region fields</h2>
<table>
<tr><th>Field</th><th>Meaning</th></tr>
<tr><td><code>id</code>, <code>nick</code>, <code>hub</code>, <code>states</code></td><td>Region number 1 to 10, its short name, its headquarters city and its state codes.</td></tr>
<tr><td><code>rating</code></td><td>Good, Fair or Poor, with <code>reasons</code> (a list of short strings) saying why it is not Good.</td></tr>
<tr><td><code>best</code></td><td>Best band now for each path: <code>nvis</code> (in-state), <code>regional</code> and <code>long</code>, for example "80 m". May be null.</td></tr>
<tr><td><code>step</code></td><td>Colour step 0 to 6 of the regional best band (higher band, higher number).</td></tr>
<tr><td><code>day</code></td><td>"Day" or "Night" at the region's centre.</td></tr>
<tr><td><code>foF2</code>, <code>MUF3000</code></td><td>Latest critical frequency and 3000 km MUF in MHz. May be null.</td></tr>
<tr><td><code>ionosonde</code></td><td>Name of the data source for the ionosphere values.</td></tr>
<tr><td><code>approx</code>, <code>stale</code>, <code>backup</code></td><td>Quality flags. <code>approx</code>: the station is far from the region or shifted in time. <code>stale</code>: the reading is old. <code>backup</code>: modelled GPS-based data, no ionosonde. Show them next to any band you display.</td></tr>
<tr><td><code>banners</code></td><td>Warnings that apply to this region, as short text.</td></tr>
<tr><td><code>score</code></td><td>Percent of recent forecasts that the WSPR spots confirmed. May be null when fewer than two updates have been scored.</td></tr>
</table>

<h2>Rules for an app that reads it</h2>
<ul>
<li>Poll no more often than every 5 minutes. Every 10 is plenty. Use <code>If-None-Match</code> with the ETag so an unchanged file costs almost nothing.</li>
<li>Treat data more than 60 minutes old as stale, and show its age.</li>
<li>Keep the last good copy and use it, with its age, when the site is unreachable.</li>
<li>Send a User-Agent that names your app.</li>
<li>Read the JSON, not the HTML pages. Page layout changes without notice.</li>
</ul>

<h2>Other files</h2>
<p>These exist but have no version number yet and may change: <code>/rN/nvis/data.json</code> (the VOACAP prediction for region N) and <code>/fido.txt</code> (one line per analysis refresh, newest first).</p>

<h2>Credits</h2>
<p>Ionosonde data come from the Global Ionospheric Radio Observatory (GIRO) under CC BY-NC-SA 4.0: attribution, non-commercial, share-alike. An app that republishes them must carry the same terms.
Space-weather data are from NOAA SWPC, and spot counts are from WSPR.live.</p>
</body></html>
"""


def main(site=None):
    site = site or (sys.argv[1] if len(sys.argv) > 1 else "_site")
    src = os.path.join(site, "data", "latest.json")
    try:
        with open(src) as f:
            latest = json.load(f)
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


if __name__ == "__main__":
    sys.exit(main())
