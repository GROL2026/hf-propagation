# HF Conditions — Great Lakes / FEMA Region 5

Live at **https://hf.fairclouds.com**

An HF propagation report, refreshed every hour, for operators in Michigan, Ohio, Indiana, Illinois, Wisconsin and Minnesota. Built automatically by GitHub Actions and served by GitHub Pages.

## What it shows

- **Overall verdict** plus warnings that appear only when they apply: storm, building storm (solar wind Bz), flare blackout, radiation storm, aurora, sporadic-E, severe weather, ionosonde outage.
- **Right now** tiles (Kp, Bz, solar wind, X-ray, NOAA scales, WSPR activity), refreshed live in the browser every 5 minutes.
- **Best bands now** for in-state NVIS, regional and long-haul paths, predicted from the Alpena ionosonde and checked against WSPR spots heard in the last hour.
- **Next 12 hours** band table, **path outlook** from Chicago (FEMA R5 HQ), space weather, NOAA alerts in plain English, 3-day and 27-day outlooks.
- **Ionosphere**: foF2, MUF(3000), hmF2, foEs, TEC, 72-hour chart, live KC2G MUF map.
- **On the air**: 24-hour WSPR heatmap by band.
- **Weather**: SPC thunderstorm outlook and NWS alerts by state.
- Gray line times, Kp and solar flux trends, and a scorecard of the last forecast against what WSPR heard.

## How it runs

`.github/workflows/report.yml` runs `gen/build.py` at 7 minutes past every hour (GitHub may start it late when busy). The script builds once per hour; the 7 AM and 7 PM ET updates are also saved to the archive. A manual run (Actions → HF report → Run workflow) always builds.

`gen/build.py` writes `index.html`, `data/latest.json`, `data/history.json` and `archive/` (7 AM and 7 PM reports, 60 days kept). Standard-library Python only; no packages to install.

| File | Purpose |
|---|---|
| `gen/sources.py` | Fetches NOAA SWPC, GIRO, KC2G, WSPR.live, NWS and SPC data. A failed source never stops the report. |
| `gen/physics.py` | Sun position, path MUF scaling, band rules. |
| `gen/charts.py` | SVG charts. |
| `gen/build.py` | Analysis and HTML. |
| `assets/` | Stylesheet and the live-update script. |

Run locally: `python3 gen/build.py --force`

## Data sources

NOAA Space Weather Prediction Center · Lowell GIRO Data Center (DIDBase, CC-BY-NC-SA 4.0 — thanks to the ionosonde operators) · KC2G · WSPR.live / WSPRnet · NOAA Storm Prediction Center · National Weather Service.

Band and path guidance is derived from these measurements; it is not itself a measurement.
