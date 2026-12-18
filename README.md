# HF Conditions — United States by FEMA region

Live at **https://hf.fairclouds.com**

An HF propagation report, refreshed every 10 minutes, for all 10 FEMA regions. Everything it shows, including the AI analysis, is also published as versioned JSON for other apps at **https://hf.fairclouds.com/api/v1/**. The front page is a national overview (map colored by the best regional band, one card per region); each region has its own page at `/r1/` … `/r10/`. Built automatically by GitHub Actions and served by GitHub Pages.

## What it shows

- **Overall verdict** plus warnings that appear only when they apply: storm, building storm (solar wind Bz), flare blackout, radiation storm, aurora, sporadic-E, severe weather, ionosonde outage.
- **Right now** tiles (Kp, Bz, solar wind, X-ray, NOAA scales, WSPR activity), refreshed live in the browser every 5 minutes.
- **Best bands now** for in-state NVIS, regional and long-haul paths, predicted from the region's closest working ionosonde and checked against WSPR spots heard in the last hour. When no ionosonde near the region has a reading in the last 2 hours, the **backup** is NOAA SWPC GloTEC, a GPS-derived ionosphere estimate (see below). Only after that does it fall back to a distant ionosonde, shifted to local solar time and flagged approximate.
- **Next 12 hours** band table, **path outlook** from the region's FEMA HQ city, space weather, NOAA alerts in plain English, 3-day and 27-day outlooks.
- **Ionosphere**: foF2, MUF(3000), hmF2, foEs, TEC, 72-hour chart, live KC2G MUF map.
- **On the air**: 24-hour WSPR heatmap by band.
- **Weather**: SPC thunderstorm outlook and NWS alerts by state.
- Gray line times, Kp and solar flux trends, and a scorecard of the last forecast against what WSPR heard.
- **VOACAP active prediction (all regions, `/rN/nvis/`)**: a MARS NVIS planner. VOACAP is re-run every build for every pair of the region's cities (25 ft NVIS dipole, 100 W, voice and data) and tuned to the region's ionosonde, or to the GloTEC backup, with a net planner for the region's scheduled nets, a path explorer and coverage maps. A summary card sits on each region page. Net times are set in `ENABLED` at the top of `gen/voacap.py`.

## Backup ionosphere data (NOAA GloTEC)

GIRO, which carries the ionosonde readings, sometimes stops publishing for hours, and several US ionosondes no longer report in real time. KC2G's maps and GIRO's GAMBIT nowcast are built from the same GIRO feed, so they go stale at the same time, and GAMBIT's numbers are not public in real time. The backup is therefore **NOAA SWPC GloTEC**, which is independent of GIRO. GloTEC is built from GPS signals received on the ground and by satellites, updated every 10 minutes, and includes the F2 peak density and height. `gen/glotec.py` samples it at each region's center (pseudo-stations `GT1`–`GT10` in `gen/regions.py`) and keeps 80 hours in `data/glotec.json`, so the 3-day hourly patterns work for the backup too. Against the ionosondes (Nov–Dec 2026), foF2 agreed within 0.35–0.55 MHz on average. That is better than a distant, time-shifted ionosonde (0.75 MHz), but GloTEC can read high at night. Pages say plainly when the backup is in use.

## How it runs

Every 10 minutes a cron-job.org job calls GitHub's "run workflow" API for `.github/workflows/report.yml`, which runs `gen/build.py` and then `gen/nvis_build.py`. The workflow's own cron (:04, :14, … :54) is a backup; those runs build only when the last build is 8 minutes old or more. Each build writes `_site/`, which the workflow publishes straight to GitHub Pages; only the files in `data/` are committed back. The scorecard history still records one update per half hour. A manual run (Actions → HF report → Run workflow) always builds.

**Polite fetching (`gen/sources.py`).** Each source is asked only as often as it changes. Slow products have a time-to-live (`TTL` in `sources.py`) and are re-asked with conditional requests (ETag / Last-Modified); ionosondes are fetched incrementally (only readings newer than the last one held, with a 2-hour overlap; the whole 7 days every 6 hours); the WSPR 24-hour map every 30 minutes; WSPR queries stay paced under WSPR.live's 20-per-minute limit. The copies live in `.state/`, which the workflow keeps between runs in the Actions cache (losing it only means the next run reads everything again).

**AI analysis (`gen/analyst.py`).** Every 3 hours per region and nationally; every 10 minutes for a region while the gray line is over its HQ; and early (at most every 30 minutes) when conditions change sharply. Each answer has prose plus a validated `structured` block, and the API publishes it with the facts it was written from.

Standard-library Python only; no packages to install. The one outside program is **voacapl** (the Linux port of VOACAP), which the workflow builds from source (pinned commit, cached) in its "Install VOACAP" step. The prediction runs as its own workflow step after the main build. If either step fails, the rest of the report still builds and the NVIS page says the prediction is unavailable this hour.

| File | Purpose |
|---|---|
| `gen/sources.py` | Fetches NOAA SWPC, GIRO, KC2G, WSPR.live, NWS and SPC data. A failed source never stops the report. |
| `gen/glotec.py` | Backup ionosphere data from NOAA GloTEC when the region's ionosondes have no fresh reading. |
| `gen/physics.py` | Sun position, path MUF scaling, band rules. |
| `gen/charts.py` | SVG charts. |
| `gen/regions.py` | The 10 regions: states, time zone, HQ, ionosondes, paths, WSPR boxes. |
| `gen/make_map.py` | Rebuilds `gen/fema-map.svg` (only needed if regions change). |
| `gen/build.py` | Analysis and HTML for the overview and each region. |
| `gen/voacap.py` | VOACAP active prediction: runs voacapl, tunes it to the ionosonde, computes city pairs and coverage maps. |
| `gen/nvis_build.py` | Runs after `build.py`: writes `/rN/nvis/` (page + `data.json`) and adds the summary card to the region page. |
| `gen/api_export.py`, `gen/contract.py` | The `/api/v1/` data files and the contract page that documents them. |
| `gen/schema_gen.py` | JSON Schemas for the `/api/v1/` files, inferred each build. |
| `gen/nvis.html` | Page body for the NVIS planner (drawn by `assets/nvis.js`). |
| `gen/about.html` | The "How this report is made" section (edit freely). |
| `assets/` | Stylesheet, the live-update script, `nvis.js` and `nvis.css` (NVIS planner). |

Run locally: `python3 gen/build.py --force` (add `--regions 5` to build just one region).

## Architecture & Support Guide

[`docs/hf-fairclouds-guide.pdf`](docs/hf-fairclouds-guide.pdf) (also at https://hf.fairclouds.com/guide.pdf): system diagrams, health check, troubleshooting and procedures. Its source is `docs/guide.html`; the **Docs PDF** workflow rebuilds the PDF whenever that file changes.

## Data sources

NOAA Space Weather Prediction Center · Lowell GIRO Data Center (DIDBase, CC-BY-NC-SA 4.0 — thanks to the ionosonde operators) · KC2G · WSPR.live / WSPRnet · NOAA Storm Prediction Center · National Weather Service.

Band and path guidance is derived from these measurements; it is not itself a measurement.
