#!/usr/bin/env python3
"""Draws gen/fema-map.svg (U.S. states grouped into FEMA regions).

build.py runs this automatically when the SVG is missing (it is not committed). By hand:

    curl -o /tmp/us-states.json https://raw.githubusercontent.com/PublicaMundi/MappingAPI/master/data/geojson/us-states.json
    python3 gen/make_map.py /tmp/us-states.json

Albers equal-area projection; Alaska, Hawaii and Puerto Rico are drawn as insets.
Each region is a link (<a class="reg {{R5}}" href="r5/">) whose {{Rn}} placeholder
build.py replaces with the region's verdict class.
"""
GEOJSON_URL = "https://raw.githubusercontent.com/PublicaMundi/MappingAPI/master/data/geojson/us-states.json"
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from regions import REGIONS, STATE_NAMES  # noqa: E402

NAME_TO_CODE = {v: k for k, v in STATE_NAMES.items()}
STATE_REGION = {s: r["id"] for r in REGIONS for s in r["states"]}


def albers(lon0, lat0, p1, p2):
    r = math.radians
    n = (math.sin(r(p1)) + math.sin(r(p2))) / 2
    c = math.cos(r(p1)) ** 2 + 2 * n * math.sin(r(p1))
    rho0 = math.sqrt(c - 2 * n * math.sin(r(lat0))) / n

    def f(lon, lat):
        th = n * r(lon - lon0)
        rho = math.sqrt(max(0.0, c - 2 * n * math.sin(r(lat)))) / n
        return rho * math.sin(th), -(rho0 - rho * math.cos(th))
    return f


MAIN = albers(-96, 37.5, 29.5, 45.5)
AK = albers(-154, 50, 55, 65)
HI = albers(-157, 3, 8, 18)
PR = albers(-66, 18, 8, 18)
S = 1000.0          # pixels per radian-ish unit for the lower 48
OX, OY = 480, 300   # where (lon -96, lat 37.5) lands

INSETS = {  # projection, scale, top-left corner of the inset on the map (offset set in main)
    "AK": [AK, S * 0.33, (40, 445)],
    "HI": [HI, S * 0.9, (235, 505)],
    "PR": [PR, S * 1.6, (770, 510)],
}


def project(code, lon, lat):
    if code in INSETS:
        proj, sc, (ox, oy) = INSETS[code][:3]
        if code == "AK" and lon > 0:
            lon -= 360
        x, y = proj(lon, lat)
        return ox + x * sc, oy + y * sc
    x, y = MAIN(lon, lat)
    return OX + x * S, OY + y * S


def rings(geom):
    if geom["type"] == "Polygon":
        return geom["coordinates"]
    return [ring for poly in geom["coordinates"] for ring in poly]


def path_d(code, geom, min_px=2.2, min_ring_px=3.0):
    out = []
    for ring in rings(geom):
        pts = [project(code, lon, lat) for lon, lat in ring]
        xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
        if max(xs) - min(xs) < min_ring_px and max(ys) - min(ys) < min_ring_px:
            continue  # drop specks
        keep = [pts[0]]
        for p in pts[1:]:
            if math.hypot(p[0] - keep[-1][0], p[1] - keep[-1][1]) >= min_px:
                keep.append(p)
        if len(keep) < 3:
            continue
        out.append("M" + "L".join(f"{x:.0f},{y:.0f}" for x, y in keep) + "Z")
    return "".join(out)


LABELS = {1: (44.6, -69.6), 2: (42.9, -75.6), 3: (39.3, -78.6), 4: (33.0, -84.6), 5: (43.6, -88.6),
          6: (32.3, -99.5), 7: (40.0, -96.6), 8: (43.6, -106.8), 9: (37.2, -118.8), 10: (44.2, -119.8)}


def main(src, dst):
    feats = json.load(open(src))["features"]
    # place each inset so its bounding box starts at the requested corner
    for f in feats:
        code = NAME_TO_CODE.get(f["properties"]["name"])
        if code in INSETS:
            tx, ty = INSETS[code][2]
            INSETS[code][2] = (0, 0)
            pts = [project(code, lon, lat) for ring in rings(f["geometry"]) for lon, lat in ring]
            INSETS[code][2] = (tx - min(p[0] for p in pts), ty - min(p[1] for p in pts))
    by_region = {r["id"]: [] for r in REGIONS}
    borders = []
    for f in feats:
        code = NAME_TO_CODE.get(f["properties"]["name"])
        if not code or code not in STATE_REGION:
            continue
        d = path_d(code, f["geometry"])
        by_region[STATE_REGION[code]].append(d)
        borders.append(d)
    # projection parameters, so assets/live.js can draw the live day/night shading on the map
    proj = {"L48": [-96, 37.5, 29.5, 45.5, S, OX, OY, -127, -65, 24, 50, 0.5]}
    for code, (lon0, lat0, p1, p2), box in (("AK", (-154, 50, 55, 65), (-180, -129, 51, 72, 1.0)),
                                             ("HI", (-157, 3, 8, 18), (-161, -154, 18.5, 22.5, 0.2)),
                                             ("PR", (-66, 18, 8, 18), (-68, -64.4, 17.6, 18.8, 0.1))):
        sc, (ox, oy) = INSETS[code][1], INSETS[code][2]
        proj[code] = [lon0, lat0, p1, p2, round(sc, 3), round(ox, 2), round(oy, 2), *box]
    o = ['<svg class="usmap" viewBox="20 45 920 505" role="img" aria-label="Map of the 10 FEMA regions, colored by current HF conditions"'
         f" data-proj='{json.dumps(proj, separators=(',', ':'))}'>",
         '<defs><clipPath id="land">' + "".join(f'<use href="#rp{r["id"]}"/>' for r in REGIONS) + '</clipPath></defs>']
    for r in REGIONS:
        n = r["id"]
        o.append(f'<a class="reg {{{{R{n}}}}}" href="r{n}/" aria-label="Region {n}, {r["nick"]}">'
                 f'<title>Region {n} · {r["nick"]}</title><path id="rp{n}" d="{"".join(by_region[n])}"/></a>')
    o.append('<g class="night" clip-path="url(#land)" aria-hidden="true"><path class="twi"/><path class="dark"/></g>')
    o.append(f'<path class="borders" d="{"".join(borders)}"/>')
    for n, (lat, lon) in LABELS.items():
        x, y = project("XX", lon, lat)
        o.append(f'<a href="r{n}/" class="lab"><circle cx="{x:.0f}" cy="{y:.0f}" r="15"/>'
                 f'<text x="{x:.0f}" y="{y + 5:.0f}" text-anchor="middle">{n}</text></a>')
    o.append('<text class="inset" x="120" y="545">Alaska (10)</text><text class="inset" x="315" y="535">Hawaii (9)</text>'
             '<text class="inset" x="730" y="545">Puerto Rico (2)</text></svg>')
    svg = "".join(o)
    open(dst, "w").write(svg)
    print(f"wrote {dst}: {len(svg) / 1024:.0f} KB")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else os.path.join(os.path.dirname(__file__), "fema-map.svg"))
