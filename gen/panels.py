"""Page panels shared by the overview and the region pages: the space-weather hero (live sun image,
gauges and the full HAMQSL-style set of numbers), N0NBH band/VHF conditions, the Sun and
Earth's-field sections. build.py sets ET/TZL for the page being drawn."""
import math
from datetime import timedelta
from html import escape
from zoneinfo import ZoneInfo

import charts as C

ET = ZoneInfo("America/New_York")
TZL = "ET"

SDO = "https://sdo.gsfc.nasa.gov/assets/img/latest/latest_512_{}.jpg"
SUN_VIEWS = [("0304", "304 Å", "chromosphere — the classic orange sun; bright = active regions"),
             ("0193", "193 Å", "corona — dark patches are coronal holes (fast solar wind sources)"),
             ("0171", "171 Å", "quiet corona and magnetic loops"),
             ("HMIIC", "Sunspots", "visible light — the sunspots behind the sunspot number")]


def _t(t, fmt="%-I:%M %p"):
    return t.astimezone(ET).strftime(fmt) if t else "—"


def _cls(f):
    for letter, base in (("X", 1e-4), ("M", 1e-5), ("C", 1e-6), ("B", 1e-7), ("A", 1e-8)):
        if f >= base:
            return f"{letter}{f / base:.1f}"
    return "A0.0"


def _num(v, f="{:.0f}", dash="—"):
    try:
        return f.format(float(v))
    except (TypeError, ValueError):
        return dash


# ------------------------------------------------------------------ gauges

def gauge(gid, value, vmin, vmax, zones, label, unit, text):
    """Semicircle gauge. zones: [(upto, cls)] in value order. The needle is turned by live.js too."""
    cx, cy, r = 60, 58, 46

    def ang(v):
        v = max(vmin, min(vmax, v))
        return math.pi * (1 - (v - vmin) / (vmax - vmin))

    def pt(a, rr=r):
        return cx + rr * math.cos(a), cy - rr * math.sin(a)
    o = [f'<svg class="gauge" viewBox="0 0 120 96" role="img" aria-label="{escape(label)} {escape(text)}">',
         f'<path class="g-track" d="M{cx - r},{cy} A{r},{r} 0 0 1 {cx + r},{cy}"/>']
    lo = vmin
    for upto, cls in zones:
        a0, a1 = ang(lo), ang(upto)
        x0, y0 = pt(a0)
        x1, y1 = pt(a1)
        o.append(f'<path class="g-zone {cls}" d="M{x0:.1f},{y0:.1f} A{r},{r} 0 0 1 {x1:.1f},{y1:.1f}"/>')
        lo = upto
    a = 180 - math.degrees(ang(value if value is not None else vmin))
    o.append(f'<g class="g-needle" id="{gid}-n" data-min="{vmin}" data-max="{vmax}" transform="rotate({a:.1f} {cx} {cy})"'
             f'{" style=opacity:.25" if value is None else ""}><line x1="{cx}" y1="{cy}" x2="{cx - r + 6}" y2="{cy}"/><circle cx="{cx}" cy="{cy}" r="4"/></g>')
    o.append(f'<text class="g-val" x="{cx}" y="{cy + 22}" text-anchor="middle" id="{gid}-v">{escape(text)}</text>'
             f'<text class="g-unit" x="{cx}" y="{cy + 33}" text-anchor="middle">{escape(unit)}</text></svg>')
    return f'<div class="gwrap"><div class="glabel">{escape(label)}</div>{"".join(o)}</div>'


def gauges(sh):
    sf, sw, kpn = sh["sf"], sh["sw"], sh["kpn"]
    sfi = sf.get("sfi")
    bz, spd = sw.get("bz"), sw.get("speed")
    return "".join([
        gauge("g-sfi", sfi, 60, 250, [(80, "z-crit"), (100, "z-warn"), (250, "z-good")], "Solar flux", "SFI", _num(sfi)),
        gauge("g-kp", kpn, 0, 9, [(4, "z-good"), (5, "z-warn"), (9, "z-crit")], "Kp index", "planetary", f"{kpn:.1f}"),
        gauge("g-sw", spd, 250, 900, [(500, "z-good"), (650, "z-warn"), (900, "z-crit")], "Solar wind", "km/s", _num(spd)),
        gauge("g-bz", bz, -20, 20, [(-10, "z-crit"), (-5, "z-warn"), (20, "z-good")], "Bz", "nT · south is bad", _num(bz, "{:+.1f}")),
    ])


# ------------------------------------------------------------- derived words

def geomag_word(k):
    if k is None:
        return "—"
    return ("Very quiet" if k < 2 else "Quiet" if k < 3 else "Unsettled" if k < 4 else "Active" if k < 5
            else "Minor storm" if k < 6 else "Major storm" if k < 7 else "Severe storm")


def signal_noise(k):
    """Rough added band noise from geomagnetic activity (the HAMQSL table)."""
    if k is None:
        return "—"
    return ("S0–S1" if k < 2 else "S1–S2" if k < 3 else "S2–S3" if k < 4 else "S3–S4" if k < 5
            else "S4–S6" if k < 6 else "S6–S9" if k < 7 else "S9+")


def flare_txt(xr):
    fl = xr.get("flares_24h", [])
    return f"{sum(1 for _t, c in fl if c[0] == 'M')} · {sum(1 for _t, c in fl if c[0] == 'X')}"


def chips(sh, extra=(), extra_first=False):
    """Every number the HAMQSL panel shows, plus a few more, as compact chips."""
    sf, si, xr, pr, el, hp, hq, ww, sw = (sh[k] for k in ("sf", "si", "xr", "pr", "el", "hp", "hq", "ww", "sw"))
    k = ww.get("k", sh["kpn"])
    ssn = si.get("ssn") if si.get("ssn") is not None else hq.get("sunspots")
    edge = sh.get("aurora_edge")
    rows = [
        ("Sunspot number", _num(ssn), si.get("ssn_date", "")),
        ("A-index", _num(ww.get("a", si.get("ap"))), "planetary, WWV"),
        ("K-index", _num(k, "{:.1f}"), f"WWV {ww.get('k_time', '')} UTC" if ww.get("k_time") else "planetary"),
        ("X-ray", xr.get("xray_class", "—"), "GOES 0.1–0.8 nm", "t-xr2"),
        ("304 Å", _num(hq.get("heliumline"), "{:.1f}"), "EUV, via HAMQSL"),
        ("Protons", _num(pr.get("p10"), "{:.1f}"), "≥10 MeV pfu"),
        ("Electrons", _num(el.get("e2")), "≥2 MeV pfu"),
        ("Aurora power", _num(hp.get("north")), "GW (north)"),
        ("Aurora reach", f"{edge:.0f}°N" if edge else _num(hq.get("latdegree"), "{:.0f}°"), "lowest lat (N. Am.)"),
        ("Geomag field", geomag_word(k), "from K"),
        ("Signal noise", signal_noise(k), "from geomag field"),
        ("Bt / Bz", f"{_num(sw.get('bt'), '{:.1f}')} / {_num(sw.get('bz'), '{:+.1f}')}", "nT, IMF"),
        ("Density", _num(sw.get("density"), "{:.1f}"), "solar wind p/cm³"),
        ("SFI 90-day", _num(sf.get("sfi_90")), "mean"),
        ("Flares (24 h)", flare_txt(xr), "M · X class"),
        ("M-flare chance", f"{sh['fp']['M'][0]}%" if sh.get("fp", {}).get("M") else "—", "today, NOAA"),
        ("Polar cap", (sh.get("fp", {}).get("pca") or "—").title(), "absorption (PCA)"),
        ("Kp next 12 h", _num(sh.get("kp12")), "NOAA forecast max"),
    ]
    rows = list(extra) + rows if extra_first else rows + list(extra)
    o = []
    for r in rows:
        lab, val, sub = r[:3]
        vid = f' id="{r[3]}"' if len(r) > 3 else ""
        o.append(f'<div class="chip"><div class="cl">{escape(lab)}</div><div class="cv"{vid}>{escape(str(val))}</div><div class="cs">{escape(sub)}</div></div>')
    return '<div class="chips">' + "".join(o) + "</div>"


def hero(sh, kicker, word, title_html, sub_html, extra_chips=(), compact=False, extra_first=False):
    views = "".join(f'<button type="button" data-src="{SDO.format(code)}" data-note="{escape(note)}"{" class=on" if i == 0 else ""}>{escape(lab)}</button>'
                    for i, (code, lab, note) in enumerate(SUN_VIEWS))
    return f'''<section class="hero{' compact' if compact else ''}">
<div class="hero-sun"><div class="sunbox"><img id="sunimg" src="{SDO.format(SUN_VIEWS[0][0])}" alt="Latest image of the Sun from NASA's Solar Dynamics Observatory" width="512" height="512"></div>
<div class="suntabs" role="group" aria-label="Sun image wavelength">{views}</div>
<div class="sunnote" id="sunnote">{escape(SUN_VIEWS[0][2])}</div><div class="suncred">NASA / SDO · updates about every 15 min</div></div>
<div class="hero-main">
<div class="kicker">{kicker}</div>
<div class="hv v-{word.lower()}"><span class="hword">{word}</span><span class="htitle">{title_html}</span></div>
<p class="hsub">{sub_html}</p>
<div class="gauges">{gauges(sh)}</div>
{chips(sh, extra_chips, extra_first)}
</div></section>'''


# ------------------------------------------------------- N0NBH / HAMQSL panel

def _cond_cls(v):
    v = (v or "").lower()
    return "c-good" if "good" in v else "c-fair" if "fair" in v else "c-poor" if "poor" in v else "c-closed" if "closed" in v else "c-na"


VHF_NAMES = {("vhf-aurora", "northern_hemi"): "Aurora (VHF), northern hemisphere",
             ("E-Skip", "north_america"): "Sporadic-E, North America 2 m",
             ("E-Skip", "europe"): "Sporadic-E, Europe 2 m",
             ("E-Skip", "europe_4m"): "Sporadic-E, Europe 4 m",
             ("E-Skip", "europe_6m"): "Sporadic-E, Europe 6 m"}


def hamqsl_panel(sh, sun_is_up_note=""):
    hq = sh["hq"]
    if not hq.get("bands"):
        return '<section class="card"><h2>HF band conditions</h2><p class="muted">HAMQSL data unavailable this run.</p></section>'
    rows = "".join(f'<tr><th>{escape(b)}</th><td class="{_cond_cls(v.get("day"))}">{escape(v.get("day", "—"))}</td>'
                   f'<td class="{_cond_cls(v.get("night"))}">{escape(v.get("night", "—"))}</td></tr>'
                   for b, v in hq["bands"].items())
    vhf = "".join(f'<li><span>{escape(VHF_NAMES.get((n, loc), n + " " + loc))}</span><b class="{_cond_cls(v)}">{escape(v)}</b></li>'
                  for n, loc, v in hq.get("vhf", []))
    k = sh["ww"].get("k", sh["kpn"])
    return f'''<section class="card hq"><h2>Band conditions at a glance <span class="muted small">N0NBH method, worldwide · updated {escape(hq.get("updated") or "")}</span></h2>
<div class="hq-grid"><div><table class="cond"><thead><tr><th>HF bands</th><th>☀ Day</th><th>☾ Night</th></tr></thead><tbody>{rows}</tbody></table>
<p class="note">A quick, worldwide rating from solar flux and K-index (the familiar HAMQSL panel). Geomagnetic field <b>{escape(geomag_word(k))}</b>, added noise <b>{escape(signal_noise(k))}</b>. {sun_is_up_note}</p></div>
<div><h3>VHF conditions</h3><ul class="vhf">{vhf}</ul>
<p class="note">Data and band calculations courtesy <a href="https://www.hamqsl.com/solar.html">HAMQSL.com</a> (Paul L Herrman, N0NBH).</p></div></div></section>'''


# --------------------------------------------------------------- the Sun

def xray_chart(series, t0, t1, w=520, h=200):
    pts = [(t, f) for t, f in series if t and f and f > 0]
    if not pts:
        return '<p class="muted">No data available.</p>'
    pad_l, pad_r, pad_t, pad_b = 12, 30, 10, 24
    lo, hi = -8.5, -3.0
    X = lambda t: pad_l + (w - pad_l - pad_r) * (t - t0).total_seconds() / ((t1 - t0).total_seconds() or 1)
    Y = lambda f: pad_t + (h - pad_t - pad_b) * (1 - (max(lo, min(hi, math.log10(f))) - lo) / (hi - lo))
    o = [f'<svg class="chart" viewBox="0 0 {w} {h}" role="img" aria-label="GOES X-ray flux, last 24 hours, log scale">']
    for e, cls in ((-8, "A"), (-7, "B"), (-6, "C"), (-5, "M"), (-4, "X")):
        y0, y1 = Y(10 ** (e + 1)), Y(10 ** e)
        o.append(f'<rect class="xb xb-{cls}" x="{pad_l}" y="{y0:.1f}" width="{w - pad_l - pad_r}" height="{y1 - y0:.1f}"/>'
                 f'<text class="tick" x="{w - pad_r + 8}" y="{(y0 + y1) / 2 + 4:.1f}">{cls}</text>')
    d = t0.astimezone(ET).replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    while d < t1:
        if d.hour % 6 == 0 and X(d) < w - pad_r - 28:
            x = X(d)
            o.append(f'<line class="grid" x1="{x:.1f}" x2="{x:.1f}" y1="{pad_t}" y2="{h - pad_b}"/>'
                     f'<text class="tick" x="{x + 3:.1f}" y="{h - 7}">{d.strftime("%-I %p") if d.hour else d.strftime("%a")}</text>')
        d += timedelta(hours=1)
    path = " ".join(f"{'M' if i == 0 else 'L'}{X(t):.1f},{Y(f):.1f}" for i, (t, f) in enumerate(pts))
    o.append(f'<path d="{path}" fill="none" stroke="var(--s2)" stroke-width="2" stroke-linejoin="round"/>')
    for t, f in pts[::6]:
        o.append(f'<circle class="hit" cx="{X(t):.1f}" cy="{Y(f):.1f}" r="5"><title>{_cls(f)} · {_t(t, "%a %-I:%M %p")} {TZL}</title></circle>')
    o.append(f'<line class="axis" x1="{pad_l}" x2="{w - pad_r}" y1="{h - pad_b}" y2="{h - pad_b}"/></svg>')
    return "".join(o)


def sun_section(sh, now):
    xr, fp = sh["xr"], sh["fp"]
    fl24 = xr.get("flares_24h", [])
    counts = {}
    for _t0, c_ in fl24:
        counts[c_[0]] = counts.get(c_[0], 0) + 1
    big = max(fl24, key=lambda f: "ABCMX".index(f[1][0]) * 10 + float(f[1][1:] or 0)) if fl24 else None
    flares = (", ".join(f"{v}×{k}" for k, v in sorted(counts.items())) + f" · largest <b>{escape(big[1])}</b> at {_t(big[0], '%a %-I:%M %p')} {TZL}") if big else "none"
    prob = ""
    if fp:
        days = [(now + timedelta(days=i)).astimezone(ET).strftime("%a") for i in range(3)]
        cells = lambda k: "".join(f"<td class=num>{v if v is not None else '—'}%</td>" for v in fp.get(k, []))
        prob = (f'<table class="mini prob"><thead><tr><th>Chance of</th>' + "".join(f"<th class=num>{d}</th>" for d in days) + '</tr></thead><tbody>'
                f'<tr><th>C-class flare</th>{cells("C")}</tr><tr><th>M-class flare</th>{cells("M")}</tr>'
                f'<tr><th>X-class flare</th>{cells("X")}</tr><tr><th>Proton event</th>{cells("P")}</tr></tbody></table>')
    t0 = now - timedelta(hours=24)
    return f'''<section class="card"><h2>The Sun <span class="muted small">flares, radio blackouts and what's coming</span></h2>
<div class="grid2 inner"><div>
<h3>X-ray flux, last 24 hours <span class="muted small">M and X flares black out daytime HF</span></h3>{xray_chart(sh["xrs"], t0, now)}
<p class="note">Flares in the last 24 h: {flares}. Each letter is 10× the one below it.</p>
<h3>Flare and proton odds <span class="muted small">NOAA SWPC</span></h3>{prob or '<p class="muted">Unavailable.</p>'}
</div><div>
<h3>Coronagraph <span class="muted small">SOHO LASCO C3 · CMEs leave as bright clouds</span></h3>
<figure class="imgfig"><img class="live-img" src="https://soho.nascom.nasa.gov/data/realtime/c3/512/latest.jpg" alt="Latest SOHO LASCO C3 coronagraph image" loading="lazy" width="512" height="512"><figcaption>The Sun is hidden behind the disk (white circle). A halo CME aimed at Earth can bring a storm in 1–3 days. ESA/NASA SOHO.</figcaption></figure>
</div></div></section>'''


def field_section(sh, now):
    sw, hp, pr, el = sh["sw"], sh["hp"], sh["pr"], sh["el"]
    t0 = now - timedelta(hours=24)
    spd = C.line_chart([("Speed", "--s1", sw.get("speed_series", []))], t0, now, hlines=[(500, "fast")],
                       unit=" km/s", title="Solar wind speed, last 24 hours", h=170, day_ticks=True) if sw.get("speed_series") else '<p class="muted">No data.</p>'
    bzc = C.line_chart([("Bz", "--s2", sw.get("bz_series", []))], t0, now, hlines=[(0, "0"), (-10, "storm driver")],
                       unit=" nT", title="Solar wind Bz, last 24 hours", h=170, day_ticks=True) if sw.get("bz_series") else '<p class="muted">No data.</p>'
    edge = sh.get("aurora_edge")
    return f'''<section class="card"><h2>Earth's magnetic field <span class="muted small">storms, aurora and absorption</span></h2>
<div class="grid2 inner"><div>
<h3>Solar wind speed <span class="muted small">DSCOVR/ACE at L1, ~1 h upstream</span></h3>{spd}
<h3>Bz (north–south field) <span class="muted small">long stretches below −10 nT drive storms</span></h3>{bzc}
<h3>Planetary Kp, last 7 days <span class="muted small">5+ is a storm</span></h3>{C.kp_bars(sh["kp3"], now - timedelta(days=7), now)}
<div class="legend"><span class="bar sw"></span>quiet–unsettled<span class="bar-active sw"></span>active (4)<span class="bar-storm sw"></span>storm (5+)</div>
</div><div>
<h3>Aurora oval <span class="muted small">NOAA OVATION, 30-minute forecast</span></h3>
<figure class="imgfig"><img class="live-img" src="https://services.swpc.noaa.gov/images/animations/ovation/north/latest.jpg" alt="NOAA OVATION aurora forecast for the northern hemisphere" loading="lazy" width="512" height="512"></figure>
<div class="minis"><div><span class="muted small">Hemispheric power</span><b>{_num(hp.get("north"))} GW</b></div>
<div><span class="muted small">Reaches down to</span><b>{f"{edge:.0f}°N" if edge else "—"}</b></div>
<div><span class="muted small">Protons ≥10 MeV</span><b>{_num(pr.get("p10"), "{:.1f}")} pfu</b></div>
<div><span class="muted small">Electrons ≥2 MeV</span><b>{_num(el.get("e2"))} pfu</b></div></div>
<p class="note">Aurora absorbs and distorts HF on paths that cross the oval; 20+ GW means it is spreading south. Proton events (10+ pfu) black out polar and Alaskan paths.</p>
</div></div></section>'''


def wwv_card(sh):
    ww = sh["ww"]
    if not ww.get("text"):
        return ""
    return (f'<div class="wwv"><span class="wwv-tag">WWV / WWVH</span><span>{escape(ww["text"])}</span>'
            f'<span class="muted small">issued {_t(ww.get("issued"), "%-I:%M %p")} {TZL} · broadcast at :18 (WWV) and :45 (WWVH)</span></div>')
