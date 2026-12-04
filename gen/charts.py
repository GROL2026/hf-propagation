"""Small hand-rolled SVG charts (no dependencies). Colors come from CSS variables
defined in assets/site.css so light and dark mode are each selected, not flipped."""
import math
from html import escape
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")   # set per region by build.py
TZL = "ET"


def _fmt_t(t):
    return t.astimezone(ET).strftime("%a %-I %p").replace(" 12 AM", " midnight")


def line_chart(series, t0, t1, ymin=None, ymax=None, hlines=(), unit="", w=520, h=240,
               title="", day_ticks=True, gap_s=4500, tick_every=1):
    """series: [(label, css_var, [(datetime, value)])]"""
    pad_l, pad_r, pad_t, pad_b = 34, 78, 12, 26
    vals = [v for _, _, pts in series for _, v in pts if v is not None]
    if not vals:
        return '<p class="muted">No data available.</p>'
    lo = min(vals + [hl[0] for hl in hlines]) if ymin is None else ymin
    hi = max(vals + [hl[0] for hl in hlines]) if ymax is None else ymax
    raw = (hi - lo) / 5 or 1                      # a "nice" grid step: 1, 2 or 5 x 10^k
    mag = 10 ** math.floor(math.log10(raw))
    nice = next(m * mag for m in (1, 2, 5, 10) if m * mag >= raw)
    hi = math.ceil(hi / nice) * nice if ymax is None else hi
    lo = math.floor(lo / nice) * nice if ymin is None else lo
    span_t = (t1 - t0).total_seconds() or 1
    X = lambda t: pad_l + (w - pad_l - pad_r) * (t - t0).total_seconds() / span_t
    Y = lambda v: pad_t + (h - pad_t - pad_b) * (1 - (v - lo) / ((hi - lo) or 1))
    o = [f'<svg class="chart" viewBox="0 0 {w} {h}" role="img" aria-label="{escape(title)}">']
    step = nice
    v = lo
    while v <= hi + 1e-9:
        o.append(f'<line class="grid" x1="{pad_l}" x2="{w - pad_r}" y1="{Y(v):.1f}" y2="{Y(v):.1f}"/>'
                 f'<text class="tick" x="{pad_l - 6}" y="{Y(v) + 4:.1f}" text-anchor="end">{v:g}</text>')
        v += step
    if day_ticks:  # midnight ET ticks
        from datetime import timedelta
        d = t0.astimezone(ET).replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
        n = 0
        while d < t1:
            if n % tick_every == 0:
                x = X(d)
                lab = d.strftime("%a") if tick_every == 1 else d.strftime("%b %-d")
                o.append(f'<line class="grid" x1="{x:.1f}" x2="{x:.1f}" y1="{pad_t}" y2="{h - pad_b}"/>'
                         f'<text class="tick" x="{x + 3:.1f}" y="{h - 8}">{lab}</text>')
            d += timedelta(days=1)
            n += 1
    for val, lab in hlines:
        if lo <= val <= hi:
            o.append(f'<line class="ref" x1="{pad_l}" x2="{w - pad_r}" y1="{Y(val):.1f}" y2="{Y(val):.1f}"/>'
                     f'<text class="reflab" x="{pad_l + 4}" y="{Y(val) - 3:.1f}">{escape(lab)}</text>')
    o.append(f'<line class="axis" x1="{pad_l}" x2="{w - pad_r}" y1="{h - pad_b}" y2="{h - pad_b}"/>')
    labels = []
    for lab, var, pts in series:
        pts = sorted(p for p in pts if p[1] is not None)
        if not pts:
            continue
        segs, cur = [], []
        for i, (t, v) in enumerate(pts):          # break the line across data gaps > 75 min
            if cur and (t - pts[i - 1][0]).total_seconds() > gap_s:
                segs.append(cur)
                cur = []
            cur.append((X(t), Y(v)))
        segs.append(cur)
        for s in segs:
            d = " ".join(f"{'M' if i == 0 else 'L'}{x:.1f},{y:.1f}" for i, (x, y) in enumerate(s))
            o.append(f'<path d="{d}" fill="none" stroke="var({var})" stroke-width="2" '
                     f'stroke-linejoin="round" stroke-linecap="round"/>')
        ly = Y(pts[-1][1])
        labels.append([ly + 4, lab])
        for t, v in pts[:: max(1, len(pts) // 120)]:
            o.append(f'<circle class="hit" cx="{X(t):.1f}" cy="{Y(v):.1f}" r="6"><title>{escape(lab)} '
                     f'{v:.1f}{unit} · {_fmt_t(t)} {TZL}</title></circle>')
    labels.sort()
    for i in range(1, len(labels)):
        labels[i][0] = max(labels[i][0], labels[i - 1][0] + 14)
    for y, lab in labels:
        o.append(f'<text class="dlabel" x="{w - pad_r + 6}" y="{y:.1f}">{escape(lab)}</text>')
    o.append("</svg>")
    return "".join(o)


def kp_bars(kp3, t0, t1, w=520, h=180):
    pad_l, pad_r, pad_t, pad_b = 30, 10, 10, 26
    rows = [(t, k) for t, k in kp3 if t and t >= t0]
    if not rows:
        return '<p class="muted">No data available.</p>'
    span = (t1 - t0).total_seconds()
    X = lambda t: pad_l + (w - pad_l - pad_r) * (t - t0).total_seconds() / span
    Y = lambda v: pad_t + (h - pad_t - pad_b) * (1 - v / 9)
    bw = max(2.0, (w - pad_l - pad_r) * 10800 / span - 2)
    o = [f'<svg class="chart" viewBox="0 0 {w} {h}" role="img" aria-label="Planetary Kp, 3-hour values">']
    for v in (0, 3, 5, 9):
        o.append(f'<line class="grid" x1="{pad_l}" x2="{w - pad_r}" y1="{Y(v):.1f}" y2="{Y(v):.1f}"/>'
                 f'<text class="tick" x="{pad_l - 6}" y="{Y(v) + 4:.1f}" text-anchor="end">{v}</text>')
    o.append(f'<line class="ref" x1="{pad_l}" x2="{w - pad_r}" y1="{Y(5):.1f}" y2="{Y(5):.1f}"/>')
    from datetime import timedelta
    d = t0.astimezone(ET).replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    while d < t1:
        o.append(f'<text class="tick" x="{X(d) + 3:.1f}" y="{h - 8}">{d.strftime("%a")}</text>')
        d += timedelta(days=1)
    for t, k in rows:
        cls = "bar-storm" if k >= 5 else ("bar-active" if k >= 4 else "bar")
        y = Y(max(k, 0.15))
        o.append(f'<rect class="{cls}" x="{X(t) + 1:.1f}" y="{y:.1f}" width="{bw:.1f}" '
                 f'height="{h - pad_b - y:.1f}" rx="2"><title>Kp {k:.2f} · {_fmt_t(t)} {TZL}</title></rect>')
    o.append(f'<line class="axis" x1="{pad_l}" x2="{w - pad_r}" y1="{h - pad_b}" y2="{h - pad_b}"/></svg>')
    return "".join(o)


def heatmap(hourly, bands, hours, w=520):
    """hourly: [(t, band, near, far)]; one row per band, one column per hour; cell = all spots."""
    cell_h, pad_l, pad_t, pad_b = 20, 46, 6, 26
    h = pad_t + cell_h * len(bands) + pad_b
    cols = len(hours)
    cw = (w - pad_l - 8) / cols
    counts = {}
    for t, b, n1, n2 in hourly:
        counts[(t, b)] = n1 + n2
    mx = max(counts.values() or [1])
    o = [f'<svg class="chart" viewBox="0 0 {w} {h}" role="img" aria-label="WSPR spots per hour by band">']
    for r, (name, _f, code) in enumerate(bands):
        y = pad_t + r * cell_h
        o.append(f'<text class="tick" x="{pad_l - 6}" y="{y + 13}" text-anchor="end">{name}</text>')
        for c, t in enumerate(hours):
            n = counts.get((t, code), 0)
            step = 0 if n == 0 else min(6, 1 + int(5 * math.log10(n) / math.log10(max(mx, 10))))
            o.append(f'<rect class="hm{step}" x="{pad_l + c * cw + 1:.1f}" y="{y + 1}" width="{cw - 2:.1f}" '
                     f'height="{cell_h - 2}" rx="2"><title>{name} · {_fmt_t(t)} {TZL} · {n} spots</title></rect>')
    for c, t in enumerate(hours):
        lt = t.astimezone(ET)
        if lt.hour % 6 == 0:
            lab = lt.strftime("%-I %p") if lt.hour else lt.strftime("%a")
            o.append(f'<text class="tick" x="{pad_l + c * cw:.1f}" y="{h - 8}">{lab}</text>')
    o.append("</svg>")
    return "".join(o)


def dist_chart(series, hlines=(), w=520, h=240, dmax=3000):
    """MUF against ground distance. series: [(label, css_var, dash, [(km, MHz)])]."""
    pad_l, pad_r, pad_t, pad_b = 34, 78, 12, 40
    vals = [v for _l, _c, _d, pts in series for _x, v in pts if v is not None]
    if not vals:
        return '<p class="muted">No data available.</p>'
    hi = max(vals + [hl[0] for hl in hlines if hl[0] <= 1.15 * max(vals)])
    nice = next(m for m in (1, 2, 5, 10, 20) if hi / m <= 6)
    hi = math.ceil(hi / nice) * nice
    X = lambda d: pad_l + (w - pad_l - pad_r) * d / dmax
    Y = lambda v: pad_t + (h - pad_t - pad_b) * (1 - v / hi)
    o = [f'<svg class="chart" viewBox="0 0 {w} {h}" role="img" aria-label="MUF against distance">']
    v = 0
    while v <= hi + 1e-9:
        o.append(f'<line class="grid" x1="{pad_l}" x2="{w - pad_r}" y1="{Y(v):.1f}" y2="{Y(v):.1f}"/>'
                 f'<text class="tick" x="{pad_l - 6}" y="{Y(v) + 4:.1f}" text-anchor="end">{v:g}</text>')
        v += nice
    for d in (0, 500, 1000, 1500, 2000, 2500, 3000):
        o.append(f'<line class="grid" x1="{X(d):.1f}" x2="{X(d):.1f}" y1="{pad_t}" y2="{h - pad_b}"/>'
                 f'<text class="tick" x="{X(d):.1f}" y="{h - 24}" text-anchor="middle">{d:,}</text>')
    o.append(f'<text class="tick" x="{pad_l + (w - pad_l - pad_r) / 2:.1f}" y="{h - 4}" text-anchor="middle">ground distance, km</text>')
    for val, lab in hlines:
        if val <= hi:
            o.append(f'<line class="ref" x1="{pad_l}" x2="{w - pad_r}" y1="{Y(val):.1f}" y2="{Y(val):.1f}"/>'
                     f'<text class="reflab" x="{pad_l + 4}" y="{Y(val) - 3:.1f}">{escape(lab)}</text>')
    o.append(f'<line class="axis" x1="{pad_l}" x2="{w - pad_r}" y1="{h - pad_b}" y2="{h - pad_b}"/>')
    labels = []
    for lab, var, dash, pts in series:
        pts = [(d, v) for d, v in pts if v is not None]
        if not pts:
            continue
        d_ = " ".join(f"{'M' if i == 0 else 'L'}{X(x):.1f},{Y(y):.1f}" for i, (x, y) in enumerate(pts))
        o.append(f'<path d="{d_}" fill="none" stroke="var({var})" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"'
                 + (f' stroke-dasharray="{dash}"' if dash else "") + '/>')
        for x, y in pts:
            o.append(f'<circle class="hit" cx="{X(x):.1f}" cy="{Y(y):.1f}" r="6"><title>{escape(lab)} {y:.1f} MHz at {x:,} km</title></circle>')
        labels.append([Y(pts[-1][1]) + 4, lab])
    labels.sort()
    for i in range(1, len(labels)):
        labels[i][0] = max(labels[i][0], labels[i - 1][0] + 14)
    for y, lab in labels:
        o.append(f'<text class="dlabel" x="{w - pad_r + 6}" y="{y:.1f}">{escape(lab)}</text>')
    o.append("</svg>")
    return "".join(o)
