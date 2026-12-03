# HF Conditions — United States by FEMA region

Live at **https://hf.fairclouds.com**

An HF propagation report, refreshed every hour, for all 10 FEMA regions. The front page is a national overview (map colored by the best regional band, one card per region); each region has its own page at `/r1/` … `/r10/`. Built automatically by GitHub Actions and served by GitHub Pages.

## What it shows

- **Overall verdict** plus warnings that appear only when they apply: storm, building storm (solar wind Bz), flare blackout, radiation storm, aurora, sporadic-E, severe weather, ionosonde outage.
- **Right now** tiles (Kp, Bz, solar wind, X-ray, NOAA scales, WSPR activity), refreshed live in the browser every 5 minutes.
- **Best bands now** for in-state NVIS, regional and long-haul paths, predicted from the region's closest working ionosonde (shifted to local solar time and flagged approximate when it is far away) and checked against WSPR spots heard in the last hour.
- **Next 12 hours** band table, **path outlook** from the region's FEMA HQ city, space weather, NOAA alerts in plain English, 3-day and 27-day outlooks.
- **Ionosphere**: foF2, MUF(3000), hmF2, foEs, TEC, 72-hour chart, live KC2G MUF map.
- **On the air**: 24-hour WSPR heatmap by band.
- **Weather**: SPC thunderstorm outlook and NWS alerts by state.
- Gray line times, Kp and solar flux trends, and a scorecard of the last forecast against what WSPR heard.
- **VOACAP active prediction (Region 5, `/r5/nvis/`)**: a MARS NVIS planner. VOACAP is re-run every hour for every pair of Region 5 cities (25 ft NVIS dipole, 100 W, voice and data) and tuned to the Alpena ionosonde, with a net planner for the 0800/2000 Eastern C2 nets, a path explorer and coverage maps. A summary card sits on the Region 5 page. Enable it for another region in `ENABLED` at the top of `gen/voacap.py` (with its net times).

## How it runs

Every hour at :05 ET, a cron-job.org job calls GitHub's "run workflow" API for `.github/workflows/report.yml`, which runs `gen/build.py`. The workflow's own cron (:07, :22, :37, :52) is a backup; the build skips if the hour is already done. The script builds once per hour into `_site/`, and the workflow publishes that folder straight to GitHub Pages; only `data/latest.json` and `data/history.json` (the scorecard's 3-day memory) are committed back. A manual run (Actions → HF report → Run workflow) always builds.

Standard-library Python only; no packages to install. The one outside program is **voacapl** (the Linux port of VOACAP), which the workflow builds from source (pinned commit, cached) in its "Install VOACAP" step. The prediction runs as its own workflow step after the main build. If either step fails, the rest of the report still builds and the NVIS page says the prediction is unavailable this hour.

| File | Purpose |
|---|---|
| `gen/sources.py` | Fetches NOAA SWPC, GIRO, KC2G, WSPR.live, NWS and SPC data. A failed source never stops the report. |
| `gen/physics.py` | Sun position, path MUF scaling, band rules. |
| `gen/charts.py` | SVG charts. |
| `gen/regions.py` | The 10 regions: states, time zone, HQ, ionosondes, paths, WSPR boxes. |
| `gen/make_map.py` | Rebuilds `gen/fema-map.svg` (only needed if regions change). |
| `gen/build.py` | Analysis and HTML for the overview and each region. |
| `gen/voacap.py` | VOACAP active prediction: runs voacapl, tunes it to the ionosonde, computes city pairs and coverage maps. |
| `gen/nvis_build.py` | Runs after `build.py`: writes `/rN/nvis/` (page + `data.json`) and adds the summary card to the region page. |
| `gen/nvis.html` | Page body for the NVIS planner (drawn by `assets/nvis.js`). |
| `gen/about.html` | The "How this report is made" section (edit freely). |
| `assets/` | Stylesheet, the live-update script, `nvis.js` and `nvis.css` (NVIS planner). |

Run locally: `python3 gen/build.py --force` (add `--regions 5` to build just one region).

## Architecture & Support Guide

[`docs/hf-fairclouds-guide.pdf`](docs/hf-fairclouds-guide.pdf) (also at https://hf.fairclouds.com/guide.pdf): system diagrams, health check, troubleshooting and procedures. Its source is `docs/guide.html`; the **Docs PDF** workflow rebuilds the PDF whenever that file changes.

## Data sources

NOAA Space Weather Prediction Center · Lowell GIRO Data Center (DIDBase, CC-BY-NC-SA 4.0 — thanks to the ionosonde operators) · KC2G · WSPR.live / WSPRnet · NOAA Storm Prediction Center · National Weather Service.

Band and path guidance is derived from these measurements; it is not itself a measurement.
