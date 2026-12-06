// VOACAP active prediction page (/r<n>/nvis/): draws everything from ./data.json, written by gen/voacap.py each hour.
(function () {
  "use strict";
  var D, STATES = [];
  var RSN = { voice: 48, data: 40 };
  var RANGES = [[2, 3], [3, 4], [4, 5], [5, 6], [6, 7], [7, 8], [8, 10], [10, 12], [12, 16]];
  var GOOD = 0.8;
  var MON = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"];
  var mode = "voice", watts = 100, feet = 25, home = "", fromCity = "All", mapTx, mapF = 1, mapH;
  var F, NF, HRS, RI, regionC, genHour, etOff;
  var TZ = "America/New_York", TZN = "Eastern", TZA = "ET";   // replaced by the region's own zone in start()
  var etFmt, etFmtL;
  function $(id) { return document.getElementById(id); }
  function esc(s) { return String(s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  function short(s) { return String(s).split(",")[0]; }
  function hDate(h) { return new Date(genHour.getTime() + ((h - D.nowH + 24) % 24) * 3600e3); }
  function etLabel(h) { return etFmt.format(hDate(h)).replace(" ", "").toLowerCase(); }
  function zLabel(h) { return String(h).padStart(2, "0") + "Z"; }
  function monthName() { return new Date(D.generated).toLocaleString("en-US", { month: "long", timeZone: TZ }); }
  function erf(x) { var t = 1 / (1 + 0.3275911 * Math.abs(x)); var y = 1 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * Math.exp(-x * x); return x >= 0 ? y : -y; }
  function Phi(z) { return 0.5 * (1 + erf(z / Math.SQRT2)); }
  // VOACAP's reliability: chance the SNR meets the requirement, from its median and decile spreads
  function rel(s, lw, up, adj) {
    if (s == null) return 0;
    var snr = s + 10 * Math.log10(watts / 100) + (adj || 0), req = RSN[mode];
    if (req <= snr) return Phi((snr - req) / Math.max(0.5, (lw || 0) / 1.28155));
    return 1 - Phi((req - snr) / Math.max(0.5, (up || 0) / 1.28155));
  }
  // My station's antenna height changes the SNR on its own paths (or on every path when no location is set)
  function hAdj(c, h, i) {
    if (feet === 25 || !c["d" + feet] || (home && c.tx !== home && c.rx !== home)) return 0;
    var d = c["d" + feet][h]; return d && d[i] != null ? d[i] : 0;
  }
  function relC(c, h, i) { return rel(c.s[h][i], c.l[h][i], c.u[h][i], hAdj(c, h, i)); }
  // usable for planning: at or below the path's MUF on most days (VOACAP is optimistic just above the MUF)
  function relU(c, h, i) { return c.m[h][i] >= 50 ? relC(c, h, i) : 0; }
  function rc(r) { return r >= .95 ? 6 : r >= .85 ? 5 : r >= .7 ? 4 : r >= .5 ? 3 : r >= .3 ? 2 : r >= .1 ? 1 : 0; }
  function pct(r) { return Math.round(r * 100); }
  function fmtF(f) { return f % 1 ? f.toFixed(1) : f.toFixed(0); }
  function rLabel(r) { return r[0] + "–" + r[1]; }
  function best(c, h) { var bi = 0, br = -1; for (var i = 0; i < NF; i++) { var r = relU(c, h, i); if (r > br + 1e-9) { br = r; bi = i; } } return [bi, br]; }
  // best single frequency per range for a set of paths: {n: paths served at 80%+, fi: frequency index}
  function scoreSet(set, h) {
    var perF = F.map(function (f, i) { return set.reduce(function (n, c) { return n + (relU(c, h, i) >= GOOD ? 1 : 0); }, 0); });
    return RI.map(function (idx) { var bi = idx[0]; idx.forEach(function (i) { if (perF[i] > perF[bi]) bi = i; }); return { n: perF[bi], fi: bi }; });
  }
  function netScore(h) { return scoreSet(regionC, h); }
  function homeC() { return home ? regionC.filter(function (c) { return c.tx === home || c.rx === home; }) : []; }
  function topRange(sc) { var bi = 0; sc.forEach(function (s, i) { if (s.n > sc[bi].n) bi = i; }); return bi; }
  function other(c) { return c.tx === home ? c.rx : c.tx; }
  function keys() {
    var steps = [[0, "<10%"], [1, "10–30"], [2, "30–50"], [3, "50–70"], [4, "70–85"], [5, "85–95"], [6, "95%+"]];
    var html = "Reliability " + steps.map(function (s) { return '<span class="k rc' + s[0] + '">' + s[1] + "</span>"; }).join("");
    document.querySelectorAll("[data-key]").forEach(function (e) { e.innerHTML = html; });
  }
  // where the tuning data came from: an ionosonde, or the NOAA GloTEC backup (GPS-derived) when none had a fresh reading
  function srcName(t) { return t.backup ? "NOAA GloTEC backup" : short(t.name) + " ionosonde"; }
  function stationTxt() { return (mode === "voice" ? "voice" : "data") + ", " + (watts >= 1000 ? "1 kW" : watts + " W") + ", " + feet + " ft dipole"; }

  // ---------------------------------------------------------------- My station (remembered in this browser)
  function storeKey() { return "nvis-station-r" + D.region; }
  function loadStation() {
    try {
      var s = JSON.parse(localStorage.getItem(storeKey()) || "{}");
      if (s.home && D.cities.indexOf(s.home) >= 0) home = s.home;
      if ([15, 25, 40].indexOf(s.feet) >= 0) feet = s.feet;
      if ([20, 100, 400, 1000].indexOf(s.watts) >= 0) watts = s.watts;
      if (s.mode === "voice" || s.mode === "data") mode = s.mode;
    } catch (e) { /* storage unavailable: defaults */ }
  }
  function saveStation() {
    try { localStorage.setItem(storeKey(), JSON.stringify({ home: home, feet: feet, watts: watts, mode: mode })); } catch (e) { /* ignore */ }
  }
  function stationControls() {
    $("home").innerHTML = '<option value="">Region-wide (no home city)</option>' +
      D.cities.map(function (c) { return "<option" + (c === home ? " selected" : "") + ' value="' + esc(c) + '">Near ' + esc(c) + "</option>"; }).join("");
    $("home").onchange = function () {
      home = $("home").value; fromCity = home || "All"; mapTx = home || D.cities[0];
      saveStation(); pathOpts(); mapControls(); all();
    };
    [["height", feet, function (v) { feet = +v; }], ["power", watts, function (v) { watts = +v; }], ["mode", mode, function (v) { mode = v; }]].forEach(function (x) {
      var btns = document.querySelectorAll("#" + x[0] + " button");
      btns.forEach(function (b) {
        b.classList.toggle("on", b.dataset.v === String(x[1]));
        b.onclick = function () { btns.forEach(function (o) { o.classList.toggle("on", o === b); }); x[2](b.dataset.v); saveStation(); all(); };
      });
    });
  }

  // ---------------------------------------------------------------- summary
  function status() {
    var t = D.tune, now = D.nowH, dev = Math.round((D.fac400[now] - 1) * 100);
    var ns = netScore(now), bi = topRange(ns), hc = homeC();
    var devTxt = t ? (Math.abs(dev) < 5 ? "close to VOACAP's normal for this hour" :
      "<b>" + Math.abs(dev) + "% " + (dev < 0 ? "below" : "above") + "</b> VOACAP's normal for " + monthName() + " at this hour") : "";
    var first = t ? "The ionosphere over the region is running " + devTxt + "." + (t.backup ? " No ionosonde near the region has a fresh reading, so this hour is tuned to the NOAA GloTEC backup (GPS-derived)." : "")
      : "Not tuned this hour (no fresh ionosonde or backup reading), so the numbers are plain VOACAP.";
    var second;
    if (home && hc.length) {
      var hs = scoreSet(hc, now), hb = topRange(hs);
      second = " From " + esc(short(home)) + " right now, <b>" + rLabel(RANGES[hb]) + " MHz</b> reaches " + hs[hb].n + " of " + hc.length + " region cities at 80% or better (" + stationTxt() + ").";
    } else {
      second = " Right now <b>" + rLabel(RANGES[bi]) + " MHz</b> serves " + ns[bi].n + " of " + regionC.length + " city pairs at 80% or better (" + stationTxt() + ").";
    }
    $("lead").innerHTML = first + second;
    var bestTile;
    if (home && hc.length) { var hs2 = scoreSet(hc, now), hb2 = topRange(hs2); bestTile = ["Best from " + esc(short(home)), rLabel(RANGES[hb2]), "MHz", hs2[hb2].n + "/" + hc.length + " cities ≥80%"]; }
    else bestTile = ["Best range now", rLabel(RANGES[bi]), "MHz", ns[bi].n + "/" + regionC.length + " pairs ≥80%"];
    var tiles = [
      [(t ? (t.backup ? "GloTEC backup" : esc(short(t.name))) : "Ionosonde") + " foF2", t ? t.fof2.toFixed(2) : "—", "MHz", t ? (t.backup ? "GPS-derived " : "measured ") + etFmtL.format(new Date(t.obs_time)) : "no fresh reading"],
      ["MUF(3000)", t ? t.muf3000.toFixed(1) : "—", "MHz", "3000 km path"],
      ["Ionosphere vs normal", t ? (dev > 0 ? "+" : "") + dev : "—", t ? "%" : "", t ? "tuning applied now" : "not tuned"],
      bestTile,
      ["Model sunspot no.", D.ssn, "", "from today's SFI " + Math.round(D.sfi)],
      ["Flare absorption", D.haf > 0 ? D.haf.toFixed(1) : "None", D.haf > 0 ? "MHz" : "", D.haf > 0 ? "lowest frequencies absorbed" : "NOAA D-RAP, this region"]
    ];
    $("tiles").innerHTML = tiles.map(function (x) { return '<div class="tile"><div class="tl">' + x[0] + '</div><div class="tv">' + x[1] + ' <span class="u">' + x[2] + '</span></div><div class="ts">' + x[3] + "</div></div>"; }).join("");
    $("modenote").textContent = (mode === "voice"
      ? "Voice: 48 dB-Hz required SNR, about 13 dB in a 3 kHz channel (readable SSB)."
      : "Data: 40 dB-Hz required SNR, about 5 dB in a 3 kHz channel (robust low-speed HF data; faster data needs more).") +
      (feet !== 25 ? " Antenna height applies to " + (home ? "paths from " + short(home) : "one end of every path") + "; the other end is a standard 25 ft dipole." : "");
  }

  // ---------------------------------------------------------------- right now
  function matrix() {
    var h = D.nowH;
    $("from").innerHTML = '<span class="muted small" style="align-self:center;margin-right:4px">Paths from</span>' +
      ["All"].concat(D.cities).map(function (c) { return '<button class="' + (c === fromCity ? "on" : "") + '" data-c="' + esc(c) + '">' + esc(c === "All" ? "All" : short(c)) + (c === home ? " ★" : "") + "</button>"; }).join("");
    document.querySelectorAll("#from button").forEach(function (b) { b.onclick = function () { fromCity = b.dataset.c; matrix(); }; });
    var sel = D.circ.filter(function (c) { return fromCity === "All" || c.tx === fromCity || c.rx === fromCity; });
    var html = '<thead><tr><th>Path</th><th class="num">km</th>' + RANGES.map(function (r) { return '<th class="num">' + rLabel(r) + "</th>"; }).join("") + '<th>Best now</th><th class="num">MUF</th></tr></thead><tbody>';
    ["region", "long"].forEach(function (kind) {
      var rows = sel.filter(function (c) { return c.kind === kind; });
      if (!rows.length) return;
      html += '<tr class="grp"><th colspan="' + (RANGES.length + 4) + '">' + (kind === "region" ? "Within the region" : "Long haul from " + esc(short(D.cities[0]))) + "</th></tr>";
      rows.forEach(function (c) {
        var vals = RI.map(function (idx) { return Math.max.apply(null, idx.map(function (i) { return relU(c, h, i); })); });
        var raw = RI.map(function (idx) { return Math.max.apply(null, idx.map(function (i) { return relC(c, h, i); })); });
        var top = vals.indexOf(Math.max.apply(null, vals)), b = best(c, h);
        var ab = fromCity !== "All" && c.rx === fromCity ? [c.rx, c.tx] : [c.tx, c.rx];
        html += "<tr><th>" + esc(short(ab[0])) + " ↔ " + esc(short(ab[1])) + '</th><td class="km num">' + c.km + "</td>" +
          vals.map(function (v, i) {
            if (v < .1 && raw[i] >= .1) return '<td class="v am" title="' + rLabel(RANGES[i]) + " MHz is above this path's MUF: VOACAP says " + pct(raw[i]) + '%, but treat it as unreliable">' + pct(raw[i]) + "</td>";
            return '<td class="v rc' + rc(v) + (i === top && v >= .1 ? " best" : "") + '" title="' + rLabel(RANGES[i]) + " MHz: " + pct(v) + '%">' + pct(v) + "</td>";
          }).join("") +
          '<td class="bf">' + (b[1] >= .1 ? fmtF(F[b[0]]) + " MHz · " + pct(b[1]) + "%" : '<span class="muted">no path</span>') + '</td><td class="num">' + (c.muf[h] != null ? c.muf[h].toFixed(1) : "—") + "</td></tr>";
      });
    });
    $("matrix").innerHTML = html + "</tbody>";
  }

  // ---------------------------------------------------------------- net planner
  function nets() {
    $("win-title").textContent = "Next 24 hours: how many of the " + regionC.length + " city pairs one frequency serves at 80% or better";
    var hc = homeC();
    $("netcards").innerHTML = D.netH.map(function (h) {
      var ns = netScore(h).map(function (s, i) { return { n: s.n, fi: s.fi, i: i }; }).sort(function (a, b) { return b.n - a.n || a.i - b.i; });
      var top = ns[0];
      var weak = regionC.map(function (c) { return { c: c, r: relU(c, h, top.fi) }; }).sort(function (a, b) { return a.r - b.r; }).slice(0, 2);
      var mine = "";
      if (home && hc.length) {
        var reach = hc.filter(function (c) { return relU(c, h, top.fi) >= GOOD; }).length;
        mine = '<div class="mine">From ' + esc(short(home)) + ": " + reach + " of " + hc.length + " cities at 80%+ on " + fmtF(F[top.fi]) + " MHz</div>";
      }
      return '<div class="netcard"><div class="nt">Net · ' + etFmtL.format(hDate(h)) + " · " + zLabel(h) + "</div>" +
        '<div class="nb">' + (top.n ? rLabel(RANGES[top.i]) + " MHz" : "No single range") + "</div>" +
        "<div>" + top.n + " of " + regionC.length + " pairs at 80%+ (best at " + fmtF(F[top.fi]) + " MHz)</div>" + mine +
        "<ol>" + ns.slice(1, 3).filter(function (s) { return s.n > 0; }).map(function (s) { return "<li>" + rLabel(RANGES[s.i]) + " MHz · " + s.n + " pairs</li>"; }).join("") + "</ol>" +
        '<div class="weak">Weakest at ' + fmtF(F[top.fi]) + " MHz: " + weak.map(function (w) { return esc(short(w.c.tx)) + "–" + esc(short(w.c.rx)) + " " + pct(w.r) + "%"; }).join(", ") + "</div></div>";
    }).join("");
    var cw = 30, ch = 22, L = 64, T = 8, nR = RANGES.length, W = L + cw * 24 + 6, H = T + ch * nR + 34;
    var s = '<svg class="hmap" viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="Region net window, next 24 hours">';
    HRS.forEach(function (h, k) {
      var sc = netScore(h);
      RANGES.forEach(function (r, ri) {
        var row = nR - 1 - ri, c = rc(sc[ri].n / regionC.length);
        s += '<rect class="cell f-rc' + c + '" x="' + (L + k * cw) + '" y="' + (T + row * ch) + '" width="' + cw + '" height="' + ch + '"><title>' + etFmtL.format(hDate(h)) + ": " + rLabel(r) + " MHz serves " + sc[ri].n + " of " + regionC.length + " pairs (best " + fmtF(F[sc[ri].fi]) + " MHz)</title></rect>";
        if (sc[ri].n) s += '<text class="num' + (c >= 4 ? " inv" : "") + '" x="' + (L + k * cw + cw / 2) + '" y="' + (T + row * ch + 15) + '">' + sc[ri].n + "</text>";
      });
      if (k % 3 === 0) s += '<text x="' + (L + k * cw + cw / 2) + '" y="' + (T + ch * nR + 14) + '" text-anchor="middle">' + (k === 0 ? "now" : etLabel(h)) + "</text>";
      if (D.netH.indexOf(h) >= 0) s += '<rect class="netcol" x="' + (L + k * cw + 1) + '" y="' + T + '" width="' + (cw - 2) + '" height="' + (ch * nR) + '"/>';
    });
    s += '<rect class="nowcol" x="' + (L + 1) + '" y="' + T + '" width="' + (cw - 2) + '" height="' + (ch * nR) + '"/>';
    RANGES.forEach(function (r, ri) { s += '<text x="' + (L - 6) + '" y="' + (T + (nR - 1 - ri) * ch + 15) + '" text-anchor="end">' + rLabel(r) + " MHz</text>"; });
    $("window").innerHTML = s + '<text x="' + L + '" y="' + (H - 2) + '">' + TZN + " time →</text></svg>";
  }

  // ---------------------------------------------------------------- path explorer
  function pathOpts() {
    var sel = $("path"), first = 0;
    if (home) D.circ.some(function (c, i) { if (c.tx === home || c.rx === home) { first = i; return true; } return false; });
    sel.innerHTML = D.circ.map(function (c, i) { return '<option value="' + i + '"' + (i === first ? " selected" : "") + ">" + esc(short(c.tx)) + " ↔ " + esc(short(c.rx)) + " · " + c.km + " km" + (c.kind === "long" ? " (long haul)" : "") + "</option>"; }).join("");
    sel.onchange = pathView;
  }
  function pathView() {
    var c = D.circ[+$("path").value || 0];
    var cw = 30, ch = 11, L = 44, T = 18, W = L + cw * 24 + 6, H = T + ch * NF + 34, pts = [];
    var s = '<svg class="hmap" viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="Reliability by hour and frequency">';
    HRS.forEach(function (h, k) {
      for (var i = 0; i < NF; i++) {
        var row = NF - 1 - i, r = relC(c, h, i);
        var snr3 = c.s[h][i] == null ? null : c.s[h][i] + 10 * Math.log10(watts / 100) + hAdj(c, h, i) - 34.8;
        s += '<rect class="cell f-rc' + rc(r) + '" x="' + (L + k * cw) + '" y="' + (T + row * ch) + '" width="' + cw + '" height="' + ch + '"><title>' + etFmtL.format(hDate(h)) + " · " + fmtF(F[i]) + " MHz · " + pct(r) + "%" + (snr3 != null ? " · SNR " + Math.round(snr3) + " dB in 3 kHz" : "") + "</title></rect>";
      }
      var m = c.muf[h], y;
      if (m == null) return;
      if (m <= F[0]) y = T + (NF - 0.5) * ch; else if (m >= F[NF - 1]) y = T + 0.5 * ch;
      else { var j = 0; while (F[j + 1] < m) j++; y = T + (NF - 1 - (j + (m - F[j]) / (F[j + 1] - F[j]))) * ch + ch / 2; }
      pts.push((L + k * cw + cw / 2) + "," + y.toFixed(1));
      if (k % 3 === 0) s += '<text x="' + (L + k * cw + cw / 2) + '" y="' + (T + ch * NF + 14) + '" text-anchor="middle">' + (k === 0 ? "now" : etLabel(h)) + "</text>";
      if (D.netH.indexOf(h) >= 0) s += '<rect class="netcol" x="' + (L + k * cw + 1) + '" y="' + T + '" width="' + (cw - 2) + '" height="' + (ch * NF) + '"/>';
    });
    s += '<rect class="nowcol" x="' + (L + 1) + '" y="' + T + '" width="' + (cw - 2) + '" height="' + (ch * NF) + '"/>';
    s += '<polyline class="muf" points="' + pts.join(" ") + '"/>';
    for (var i = 0; i < NF; i++) if (F[i] % 1 === 0) s += '<text x="' + (L - 6) + '" y="' + (T + (NF - 1 - i) * ch + 9) + '" text-anchor="end">' + F[i] + "</text>";
    $("pathmap").innerHTML = s + '<text x="' + (L - 6) + '" y="10" text-anchor="end">MHz</text><text x="' + L + '" y="' + (H - 2) + '">' + TZN + " time →</text></svg>";
    var cols = HRS.filter(function (h, k) { return k % 2 === 0; }), bests = cols.map(function (h) { return best(c, h); });
    var t = "<thead><tr><th></th>" + cols.map(function (h, j) { return "<th>" + (j === 0 ? "now" : etLabel(h)) + "</th>"; }).join("") + "</tr></thead><tbody>";
    t += "<tr><th>Best MHz</th>" + bests.map(function (b) { return "<td>" + (b[1] >= .1 ? fmtF(F[b[0]]) : "—") + "</td>"; }).join("") + "</tr>";
    t += "<tr><th>Reliability</th>" + bests.map(function (b) { return '<td class="rc' + rc(b[1]) + '">' + pct(b[1]) + "%</td>"; }).join("") + "</tr>";
    t += "<tr><th>80%+ range</th>" + cols.map(function (h) { var ok = F.filter(function (f, i) { return relU(c, h, i) >= GOOD; }); return "<td>" + (ok.length ? fmtF(Math.min.apply(null, ok)) + "–" + fmtF(Math.max.apply(null, ok)) : "—") + "</td>"; }).join("") + "</tr>";
    t += "<tr><th>Path MUF</th>" + cols.map(function (h) { return "<td>" + (c.muf[h] != null ? c.muf[h].toFixed(1) : "—") + "</td>"; }).join("") + "</tr></tbody>";
    $("besttab").innerHTML = t;
  }

  // ---------------------------------------------------------------- coverage map
  function mapControls() {
    var tx = $("maptx");
    tx.innerHTML = D.cities.map(function (c) { return "<option" + (c === mapTx ? " selected" : "") + ">" + esc(c) + "</option>"; }).join("");
    tx.onchange = function () { mapTx = tx.value; mapView(); };
    $("mapf").innerHTML = D.mapF.map(function (f, i) { return '<button data-i="' + i + '" class="' + (i === mapF ? "on" : "") + '">' + f + " MHz</button>"; }).join("");
    document.querySelectorAll("#mapf button").forEach(function (b) { b.onclick = function () { mapF = +b.dataset.i; mapControls(); mapView(); }; });
    var hs = [D.nowH].concat(D.netH.filter(function (h) { return h !== D.nowH; }));
    $("maph").innerHTML = hs.map(function (h) { return '<button data-h="' + h + '" class="' + (h === mapH ? "on" : "") + '">' + (h === D.nowH ? "Now" : etLabel(h) + " net") + "</button>"; }).join("");
    document.querySelectorAll("#maph button").forEach(function (b) { b.onclick = function () { mapH = +b.dataset.h; mapControls(); mapView(); }; });
  }
  function mapView() {
    var g = D.grid, st = .75 / 2;
    var lon0 = g.lons[0] - st, lon1 = g.lons[g.lons.length - 1] + st, lat0 = g.lats[0] - st, lat1 = g.lats[g.lats.length - 1] + st;
    var kx = Math.cos((lat0 + lat1) / 2 * Math.PI / 180), S = 40;
    function X(lo) { return (lo - lon0) * kx * S; }
    function Y(la) { return (lat1 - la) * S; }
    var W = X(lon1), H = Y(lat0), nf = D.mapF.length, hk = String(mapH), pts = D.maps[mapTx] || [], n = 0;
    var s = '<svg class="covmap" viewBox="0 0 ' + W.toFixed(0) + " " + H.toFixed(0) + '" role="img" aria-label="Coverage map"><defs><clipPath id="cp"><rect width="' + W + '" height="' + H + '"/></clipPath></defs><g clip-path="url(#cp)">';
    g.lats.forEach(function (la) {
      g.lons.forEach(function (lo) {
        var p = pts[n++];
        if (!p || !p[hk]) return;
        var a = p[hk], r = a[3 * nf + mapF] >= 50 ? rel(a[mapF], a[nf + mapF], a[2 * nf + mapF]) : 0;
        s += '<rect class="gc f-rc' + rc(r) + '" x="' + X(lo - st).toFixed(1) + '" y="' + Y(la + st).toFixed(1) + '" width="' + (2 * st * kx * S + .6).toFixed(1) + '" height="' + (2 * st * S + .6).toFixed(1) + '"><title>' + la.toFixed(2) + "N " + (-lo).toFixed(2) + "W: " + pct(r) + "%</title></rect>";
      });
    });
    STATES.forEach(function (sh) {
      sh.rings.forEach(function (ring) {
        s += '<path class="st' + (sh.hl ? " hl" : "") + '" d="M' + ring.map(function (p) { return X(p[0]).toFixed(1) + " " + Y(p[1]).toFixed(1); }).join("L") + 'Z"/>';
      });
    });
    s += "</g>";
    D.cities.forEach(function (c) {
      var ll = D.ll[c], isTx = c === mapTx;
      s += '<g class="cty' + (isTx ? " tx" : "") + '"><circle cx="' + X(ll[1]).toFixed(1) + '" cy="' + Y(ll[0]).toFixed(1) + '" r="' + (isTx ? 7 : 4) + '"/><text x="' + (X(ll[1]) + 8).toFixed(1) + '" y="' + (Y(ll[0]) - 6).toFixed(1) + '">' + esc(short(c)) + "</text></g>";
    });
    $("covmap").innerHTML = s + "</svg>";
  }

  // ---------------------------------------------------------------- how well it works
  function scorecard() {
    var sc = D.score, el = $("scoretab");
    if (!sc || !sc.hours || sc.bands.every(function (b) { return !b.checked; })) {
      $("score-lead").textContent = "Collecting results. Each hour's prediction is checked against WSPR, and the first scores appear after a few hours.";
      el.innerHTML = ""; return;
    }
    var since = sc.since ? new Date(sc.since + ":00:00Z") : null;
    var p = function (a, b) { return b ? Math.round(100 * a / b) + "%" : "—"; };
    $("score-lead").innerHTML = "Over the last " + sc.hours + " hour" + (sc.hours === 1 ? "" : "s") + (since ? " (since " + etFmtL.format(since) + ")" : "") +
      ", when the planner said a band was open on regional paths, it was heard open <b>" + p(sc.hit, sc.open) + "</b> of the time" +
      (D.tune ? " (standard VOACAP: " + p(sc.hit_std, sc.open_std) + ")." : ".");
    el.innerHTML = '<thead><tr><th>Band</th><th class="num">Hours checked</th><th class="num">Said open</th><th class="num">Heard open when said open</th><th class="num">Standard VOACAP</th><th class="num">WSPR-only openings</th></tr></thead><tbody>' +
      sc.bands.map(function (b) {
        return "<tr><th>" + b.band + '</th><td class="num">' + b.checked + '</td><td class="num">' + b.open + '</td><td class="num"><b>' + p(b.hit, b.open) + '</b></td><td class="num">' + p(b.hit_std, b.open_std) + '</td><td class="num">' + b.extra + "</td></tr>";
      }).join("") + "</tbody>";
  }
  function tuneChart() {
    var t = D.tune, el = $("tunechart");
    if (!t || !t.by_d || !t.by_d["400"]) { el.innerHTML = '<p class="muted">No fresh ionosonde or backup data this hour, so the page shows plain VOACAP.</p>'; $("tunenote").textContent = ""; return; }
    if (t.backup) $("tune-title").textContent = "Tuning check: 400 km MUF from the GloTEC backup";
    var b = t.by_d["400"], W = 640, Hh = 230, L = 36, R = 10, T = 10, B = 28;
    function etH(h) { return (h + etOff + 24) % 24; }
    var vals = [].concat(Object.values(b.obs), Object.values(b.model), Object.values(b.tuned));
    var ymax = Math.ceil(Math.max.apply(null, vals) / 2) * 2;
    function x(e) { return L + e * (W - L - R) / 23; }
    function y(v) { return T + (Hh - T - B) * (1 - v / ymax); }
    var s = '<svg class="chart" viewBox="0 0 ' + W + " " + Hh + '" role="img" aria-label="Tuning check">';
    for (var v = 0; v <= ymax; v += 2) s += '<line class="grid" x1="' + L + '" x2="' + (W - R) + '" y1="' + y(v) + '" y2="' + y(v) + '"/><text class="tick" x="' + (L - 6) + '" y="' + (y(v) + 4) + '" text-anchor="end">' + v + "</text>";
    for (var e = 0; e < 24; e += 3) s += '<text class="tick" x="' + x(e) + '" y="' + (Hh - 8) + '" text-anchor="middle">' + (e === 0 ? "12a" : e < 12 ? e + "a" : e === 12 ? "12p" : (e - 12) + "p") + "</text>";
    function line(obj) { return Object.keys(obj).map(function (h) { return [etH(+h), obj[h]]; }).sort(function (p, q) { return p[0] - q[0]; }).map(function (p) { return x(p[0]).toFixed(1) + "," + y(p[1]).toFixed(1); }).join(" "); }
    s += '<polyline class="line-mod" points="' + line(b.model) + '"/><polyline class="line-tun" points="' + line(b.tuned) + '"/>';
    Object.keys(b.obs).forEach(function (h) { s += '<circle class="line-obs" cx="' + x(etH(+h)).toFixed(1) + '" cy="' + y(b.obs[h]).toFixed(1) + '" r="3.5"><title>' + etH(+h) + ":00 " + TZA + " measured " + b.obs[h] + " MHz</title></circle>"; });
    el.innerHTML = s + '<text class="tick" x="' + L + '" y="' + T + '">MHz</text></svg>';
    var keysO = Object.keys(b.obs);
    function m(f) { return (keysO.reduce(function (p, h) { return p + Math.abs(f[h] - b.obs[h]); }, 0) / keysO.length).toFixed(1); }
    var night = t.fof2_obs ? Math.min.apply(null, Object.values(t.fof2_obs)) : null;
    $("tunenote").textContent = "Over the last 3 days, standard VOACAP missed the " + srcName(t) + " by " + m(b.model) +
      " MHz on average; the active prediction misses by " + m(b.tuned) + " MHz." +
      (night ? " The lowest hourly foF2 was about " + night.toFixed(1) + " MHz, which is why the lowest frequencies matter most late at night." : "");
  }

  // ---------------------------------------------------------------- net brief (plain text for a message)
  function dtg(d) {
    var p2 = function (x) { return String(x).padStart(2, "0"); };
    return p2(d.getUTCDate()) + p2(d.getUTCHours()) + p2(d.getUTCMinutes()) + "Z " + MON[d.getUTCMonth()] + " " + String(d.getUTCFullYear()).slice(2);
  }
  function upr(s) { return String(s).toUpperCase(); }
  function briefText() {
    var t = D.tune, now = D.nowH, dev = Math.round((D.fac400[now] - 1) * 100), L = [];
    var ns = netScore(now), bi = topRange(ns), hc = homeC();
    L.push("REGION " + D.region + " HF CONDITIONS " + dtg(new Date(D.generated)));
    L.push("VOACAP ACTIVE PREDICTION. PREDICTION, NOT MEASUREMENT.");
    if (t) L.push("TUNED TO " + (t.backup ? "NOAA GLOTEC BACKUP, NO IONOSONDE READING" : upr(t.name.replace(",", "")) + " IONOSONDE") + ". FOF2 " + t.fof2.toFixed(1) + " MHZ AT " + dtg(new Date(t.obs_time)).slice(2, 7) + ". IONOSPHERE " + Math.abs(dev) + " PCT " + (dev < 0 ? "BELOW" : "ABOVE") + " NORMAL.");
    else L.push("NOT TUNED THIS HOUR, NO FRESH IONOSONDE READING.");
    L.push("STATION ASSUMED: " + upr(stationTxt()) + ".");
    L.push("NOW: " + rLabel(RANGES[bi]).replace("–", "-") + " MHZ BEST, " + ns[bi].n + " OF " + regionC.length + " CITY PAIRS AT 80 PCT OR BETTER.");
    if (home && hc.length) { var hs = scoreSet(hc, now), hb = topRange(hs); L.push("FROM " + upr(short(home)) + ": " + rLabel(RANGES[hb]).replace("–", "-") + " MHZ, " + hs[hb].n + " OF " + hc.length + " CITIES."); }
    D.netH.forEach(function (h) {
      var sc = netScore(h).map(function (s, i) { return { n: s.n, fi: s.fi, i: i }; }).sort(function (a, b) { return b.n - a.n || a.i - b.i; })[0];
      var weak = regionC.map(function (c) { return { c: c, r: relU(c, h, sc.fi) }; }).sort(function (a, b) { return a.r - b.r; })[0];
      L.push("NET " + zLabel(h) + ": " + rLabel(RANGES[sc.i]).replace("–", "-") + " MHZ, " + sc.n + " OF " + regionC.length + " PAIRS. WEAKEST " + upr(short(weak.c.tx)) + "-" + upr(short(weak.c.rx)) + " " + pct(weak.r) + " PCT.");
    });
    var outlook = [3, 6, 9, 12].map(function (k) { var h = (now + k) % 24, s = netScore(h), b = topRange(s); return zLabel(h) + " " + rLabel(RANGES[b]).replace("–", "-"); });
    L.push("NEXT 12 HRS BEST MHZ: " + outlook.join(", ") + ".");
    L.push("ABSORPTION: " + (D.haf > 0 ? "LOWEST " + D.haf.toFixed(1) + " MHZ ABSORBED (NOAA D-RAP)." : "NONE (NOAA D-RAP)."));
    L.push("SFI " + Math.round(D.sfi) + ". SOURCE HF.FAIRCLOUDS.COM/R" + D.region + "/NVIS");
    return L.join("\n");
  }
  function briefWire() {
    $("brief-open").onclick = function () { $("brief-text").textContent = briefText(); $("brief").hidden = false; $("brief-status").textContent = ""; $("brief-copy").focus(); };
    $("brief-close").onclick = function () { $("brief").hidden = true; $("brief-open").focus(); };
    $("brief-copy").onclick = function () {
      var txt = $("brief-text").textContent;
      var done = function () { $("brief-status").textContent = "Copied."; };
      var fallback = function () {
        var r = document.createRange(); r.selectNodeContents($("brief-text"));
        var s = window.getSelection(); s.removeAllRanges(); s.addRange(r);
        $("brief-status").textContent = "Selected. Press Ctrl+C (or Cmd+C) to copy.";
      };
      try { navigator.clipboard.writeText(txt).then(done, fallback); } catch (e) { fallback(); }
    };
  }

  function assumptions() {
    var t = D.tune;
    var items = [
      "<b>What \"active\" means:</b> VOACAP is re-run every 30 minutes. Each run starts from a sunspot number of " + D.ssn + ", converted from today's 10.7 cm solar flux (" + Math.round(D.sfi) + "). VOACAP's foF2 is then multiplied hour by hour so its predicted MUF matches what " + (t ? (t.backup ? "the NOAA GloTEC backup" : "the " + esc(t.name) + " ionosonde") : "the region's ionosonde") + " measured: 3-day medians for each hour, worked out separately for 400 km and 3000 km paths and blended by path length. The newest reading also nudges the next few hours.",
      "<b>Station:</b> half-wave horizontal dipole, resonant on each frequency, over average ground, 100 W, normally 25 ft (7.6 m) high at both ends. In My station, power shifts every signal-to-noise ratio by the same number of dB, and a 15 ft or 40 ft antenna is computed by VOACAP for your end of each path (the other end stays 25 ft). The coverage map always uses 25 ft.",
      "<b>Noise:</b> residential man-made noise (−145 dBW/Hz at 3 MHz) plus VOACAP's atmospheric and galactic noise. A quiet rural station will do better than shown, and a noisy one worse.",
      "<b>Reliability:</b> VOACAP's chance the signal-to-noise ratio meets the requirement on a given day, from its median and day-to-day spread. Voice needs 48 dB-Hz; data needs 40 dB-Hz.",
      "<b>Above the MUF:</b> VOACAP still gives some reliability to frequencies just above a path's MUF, and tends to be optimistic there. The planner, the best-frequency picks and the coverage map count a frequency only when it is at or below that path's MUF on most days. Striped cells in the table show VOACAP's raw number for those.",
      "<b>Scorecard:</b> a band counts as predicted open when at least half the region's 100–1300 km city pairs would carry a signal at WSPR level (about 20 dB-Hz at 100 W, equivalent to a 5 W WSPR beacon decoded at −28 dB). Results for the last 7 days are kept with the site's data.",
      "<b>Backup:</b> when no ionosonde near the region has a reading in the last 2 hours, the tuning uses NOAA GloTEC instead: a GPS-derived estimate of the ionosphere, updated every 10 minutes and independent of the ionosonde network. It usually agrees with ionosondes within about 0.5 MHz on foF2, and can read high at night.",
      "<b>Not modeled:</b> ground wave (paths under about 30–50 km), sporadic E, local noise sources, and storms or flare absorption that start after the last ionosonde reading. NOAA's absorption reading is shown at the top.",
      "<b>Public page:</b> frequencies appear only as MHz ranges and 0.5 MHz steps. No MARS channel frequencies are shown. My station settings stay in your browser and are never sent anywhere.",
      "<b>Model:</b> VOACAP method 30 with CCIR coefficients, run with voacapl (the Linux port) in the site build. This hour's run: " + etFmtL.format(new Date(D.generated)) + " " + TZA + "."
    ];
    $("assume").innerHTML = items.map(function (i) { return "<li>" + i + "</li>"; }).join("");
  }

  function all() { status(); matrix(); nets(); pathView(); mapView(); if (!$("brief").hidden) $("brief-text").textContent = briefText(); }

  function start(data) {
    D = data; STATES = D.states || [];
    TZ = D.tz || TZ;
    TZN = { "America/New_York": "Eastern", "America/Chicago": "Central", "America/Denver": "Mountain",
      "America/Phoenix": "Mountain", "America/Los_Angeles": "Pacific", "America/Anchorage": "Alaska" }[TZ] || "Local";
    etFmt = new Intl.DateTimeFormat("en-US", { timeZone: TZ, hour: "numeric" });
    etFmtL = new Intl.DateTimeFormat("en-US", { timeZone: TZ, weekday: "short", hour: "numeric", minute: "2-digit" });
    var zp = new Intl.DateTimeFormat("en-US", { timeZone: TZ, timeZoneName: "short" }).formatToParts(new Date(D.generated)).filter(function (p) { return p.type === "timeZoneName"; })[0];
    TZA = zp ? zp.value : TZN;
    F = D.freqs; NF = F.length;
    HRS = []; for (var k = 0; k < 24; k++) HRS.push((D.nowH + k) % 24);
    RI = RANGES.map(function (r) { var o = []; F.forEach(function (f, i) { if (f >= r[0] && (f < r[1] || (r[1] === 16 && f === 16))) o.push(i); }); return o; });
    regionC = D.circ.filter(function (c) { return c.kind === "region"; });
    genHour = new Date(D.generated); genHour.setUTCMinutes(0, 0, 0);
    var hh = +new Intl.DateTimeFormat("en-US", { timeZone: TZ, hour: "numeric", hourCycle: "h23" }).format(genHour);
    etOff = (hh - genHour.getUTCHours() + 24) % 24;
    if (!D.heights) document.getElementById("height").parentNode.style.display = "none";
    loadStation();
    fromCity = home || "All"; mapTx = home || D.cities[0]; mapH = D.nowH;
    $("nv-fresh").textContent = "re-run every 30 minutes · this run " + etFmtL.format(new Date(D.generated)) + " " + TZA;
    stationControls(); briefWire();
    keys(); pathOpts(); mapControls(); tuneChart(); scorecard(); assumptions(); all();
  }

  fetch("data.json", { cache: "no-cache" }).then(function (r) { if (!r.ok) throw r.status; return r.json(); }).then(start).catch(function () {
    $("nv-app").innerHTML = '<section class="card"><h2>Prediction unavailable</h2><p>The prediction data could not be loaded. Try reloading the page.</p></section>';
  });
})();
