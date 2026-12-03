"""Backup ionosphere data: NOAA SWPC GloTEC, used when a region's ionosondes have no fresh reading.

GloTEC is NOAA's GPS-derived ionosphere nowcast. It is published every 10 minutes on a 2.5 x 5 degree grid
and includes the F2-peak density (NmF2) and height (hmF2), so it does not depend on GIRO, where the
ionosonde readings come from.
  * foF2 = sqrt(NmF2 / 1.24e10)
  * GloTEC's hmF2 runs about 40 km above the Alpena ionosonde's, so it is lowered 40 km here.
  * MUF(3000) = foF2 x M(3000), with M(3000) from GloTEC's hmF2 lowered 15 km (Shimazaki: hmF2 = 1490 / M - 176;
    the 15 km is fitted so MUF(3000) matches Alpena's on average, within about 1.5 MHz).

Checked against the ionosondes in Nov-Dec 2026: foF2 was within 0.35 MHz (Alpena) and 0.46 MHz (Millstone Hill)
on average. At Idaho it was within 0.55 MHz, against 0.75 MHz for the time-shifted Alpena readings the site used
before. It reads higher than the ionosondes on some nights.

Each run samples new files at every region's centre (pseudo-station codes GT1..GT10) and keeps 80 hours
in data/glotec.json, so the site's 3-day hourly patterns work for the backup too. Standard library only.
"""
import json
import math
import os
from datetime import datetime, timedelta, timezone

import regions as RG
import sources as S

BASE = "https://services.swpc.noaa.gov"
INDEX = BASE + "/products/glotec/geojson_2d_urt.json"
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
PATH = os.path.join(ROOT, "data", "glotec.json")
KEEP_H = 80          # hours of history kept (the site uses 3 days)
MAX_FILES = 8        # files fetched per run (about 2.5 MB each); normally 2-3 are new, more on the first run
HM_OFFSET = 40.0     # km subtracted from GloTEC's hmF2 to match the ionosondes' hmF2
M_OFFSET = 15.0      # km subtracted from GloTEC's hmF2 before working out M(3000)
NAME = "NOAA GloTEC (GPS)"


def code(region_id):
    return f"GT{region_id}"


def points():
    return {code(R["id"]): R["center"] for R in RG.REGIONS}


def _t(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def _key(t):
    return t.strftime("%Y-%m-%dT%H:%M")


def sample(features, lat, lon):
    """Bilinear interpolation of NmF2, hmF2 and TEC on the GloTEC grid (cell centres at -88.75+2.5i, -177.5+5j)."""
    g = {}
    for f in features:
        lo, la = f["geometry"]["coordinates"][:2]
        g[(round(la, 2), round(lo, 2))] = f["properties"]
    la0 = math.floor((lat + 88.75) / 2.5) * 2.5 - 88.75
    lo0 = math.floor((lon + 177.5) / 5) * 5 - 177.5
    acc = {"NmF2": 0.0, "hmF2": 0.0, "tec": 0.0, "quality_flag": 0.0}   # quality_flag: F-region observations used (0-5)
    w = 0.0
    for la, wa in ((la0, 1 - (lat - la0) / 2.5), (la0 + 2.5, (lat - la0) / 2.5)):
        for lo, wo in ((lo0, 1 - (lon - lo0) / 5), (lo0 + 5, (lon - lo0) / 5)):
            lo_w = (lo + 180) % 360 - 180
            p = g.get((round(la, 2), round(lo_w, 2)))
            if p and p.get("NmF2") and p.get("hmF2"):
                for k in acc:
                    acc[k] += wa * wo * (p.get(k) or 0)
                w += wa * wo
    if w < 0.5:
        return None
    nm, hm, tec, q = (acc[k] / w for k in ("NmF2", "hmF2", "tec", "quality_flag"))
    return [round(math.sqrt(nm / 1.24e10), 3), round(hm, 1), round(tec, 1), round(q, 1)]   # foF2, GloTEC hmF2, TEC, obs


def _load():
    try:
        with open(PATH) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"rows": {}}


def _save(hist):
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    with open(PATH, "w") as f:
        json.dump(hist, f, separators=(",", ":"), sort_keys=True)


_HIST = None


def update(max_files=MAX_FILES, now=None):
    """Fetch the newest GloTEC file and fill gaps in the 30-minute history (newest first), once per run."""
    global _HIST
    if _HIST is not None:
        return _HIST
    hist = _load()
    _HIST = hist
    now = now or datetime.now(timezone.utc)
    pre = {}
    idx = S.fetch("NOAA GloTEC (backup ionosphere)", INDEX) or []
    files = {_t(e["time_tag"]): e["url"] for e in idx if e.get("time_tag") and e.get("url")}
    if not files:
        # the index is briefly empty while NOAA rewrites it; the file names follow a fixed pattern
        t0 = now.replace(second=0, microsecond=0) - timedelta(minutes=(now.minute - 5) % 10)
        for k in range(KEEP_H * 6):
            t = t0 - timedelta(minutes=10 * k)
            files[t] = f"/products/glotec/geojson_2d_urt/glotec_icao_{t:%Y%m%dT%H%M%S}Z.geojson"
        newest = None
        for t in sorted(files, reverse=True)[:4]:          # the newest file may not be posted yet
            try:
                pre[t] = S._get(BASE + files[t], timeout=60, tries=1)
                newest = t
                break
            except Exception:  # noqa: BLE001
                continue
        if newest is None:
            return hist
    else:
        newest = max(files)
    cutoff = now - timedelta(hours=KEEP_H)
    want = [newest] + sorted((t for t in files if t >= cutoff and t.minute in (15, 45) and t != newest), reverse=True)
    rows = hist.setdefault("rows", {})
    if len(rows) < 120:          # first run, or a long gap: fill the whole history now (about 160 files, ~1 minute)
        max_files = max(max_files, 200)
    pts = points()
    got = 0
    for t in want:
        if _key(t) in rows or got >= max_files:
            continue
        try:
            feats = json.loads(pre.get(t) or S._get(BASE + files[t], timeout=60))["features"]
        except Exception as e:  # noqa: BLE001
            if t == newest:
                S.ERRORS.append(("NOAA GloTEC latest file", f"{type(e).__name__}: {e}"[:200]))
            continue
        got += 1
        rows[_key(t)] = {c: sample(feats, la, lo) for c, (la, lo) in pts.items()}
    # keep the 30-minute grid plus the last 2 hours at full resolution
    keep = {}
    for k, v in rows.items():
        t = _t(k + ":00+00:00")
        if t >= cutoff and (t.minute in (15, 45) or now - t < timedelta(hours=2)):
            keep[k] = v
    hist["rows"] = keep
    hist["source"] = INDEX
    _save(hist)
    return hist


def rows(c, hours):
    """GIRO-style rows for pseudo-station `c` (GT1..GT10) over the last `hours` hours."""
    hist = update()
    now = datetime.now(timezone.utc)
    out = []
    for k in sorted(hist.get("rows", {})):
        v = hist["rows"][k].get(c)
        t = _t(k + ":00+00:00")
        if not v or now - t > timedelta(hours=hours):
            continue
        fof2, hm, tec = v[:3]
        m3000 = 1490.0 / (min(520.0, max(200.0, hm - M_OFFSET)) + 176.0)
        out.append({"t": t, "cs": None, "foF2": fof2, "MUF(D)": round(fof2 * m3000, 3),
                    "hmF2": round(min(500.0, max(200.0, hm - HM_OFFSET)), 1),
                    "foE": None, "foEs": None, "TEC": tec, "obs": v[3] if len(v) > 3 else None, "src": "glotec"})
    return out


def is_backup(c):
    return str(c).startswith("GT")


if __name__ == "__main__":       # bootstrap or refresh the history by hand: python gen/glotec.py [max_files]
    import sys
    h = update(max_files=int(sys.argv[1]) if len(sys.argv) > 1 else MAX_FILES)
    print(len(h["rows"]), "times kept;", "errors:", S.ERRORS or "none")
