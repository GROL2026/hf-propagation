// Live tiles for hf.fairclouds.com: refresh space-weather and WSPR values every 10 minutes, while the tab
// is visible, between site updates. Every source here sends CORS headers.
(function () {
  "use strict";
  var SWPC = "https://services.swpc.noaa.gov";
  var BANDS = [["160 m", 1], ["80 m", 3], ["60 m", 5], ["40 m", 7], ["30 m", 10], ["20 m", 14], ["17 m", 18], ["15 m", 21], ["12 m", 24], ["10 m", 28], ["6 m", 50]];
  var B = document.body;
  var REGION = B.getAttribute("data-box");
  var TZ = B.getAttribute("data-tz") || "America/New_York", TZL = B.getAttribute("data-tzl") || "ET";
  var RN = Number(B.getAttribute("data-region") || 0);
  function $(id) { return document.getElementById(id); }
  function set(id, v) { var e = $(id); if (e && v != null) e.textContent = v; }
  function j(url) { return fetch(url, { cache: "no-store" }).then(function (r) { if (!r.ok) throw r.status; return r.json(); }); }
  function cls(f) {
    var L = [["X", 1e-4], ["M", 1e-5], ["C", 1e-6], ["B", 1e-7], ["A", 1e-8]];
    for (var i = 0; i < L.length; i++) if (f >= L[i][1]) return L[i][0] + (f / L[i][1]).toFixed(1);
    return "A0.0";
  }
  function hhmm(d) { return d.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit", timeZone: TZ }); }

  // turn a hero gauge's needle (see gen/panels.py gauge())
  function gauge(id, v, text) {
    var n = $(id + "-n");
    if (!n || isNaN(v)) return;
    var lo = Number(n.getAttribute("data-min")), hi = Number(n.getAttribute("data-max"));
    var f = Math.max(0, Math.min(1, (v - lo) / (hi - lo)));
    n.setAttribute("transform", "rotate(" + (180 * f).toFixed(1) + " 60 58)");
    n.style.opacity = "";
    set(id + "-v", text);
  }

  function swpc() {
    j(SWPC + "/json/planetary_k_index_1m.json").then(function (d) {
      var k = Math.max.apply(null, d.slice(-60).map(function (r) { return Number(r.estimated_kp) || 0; }));
      gauge("g-kp", k, k.toFixed(1));
      set("t-kp", k.toFixed(1));
      set("t-kp-s", k < 3 ? "quiet" : k < 4 ? "unsettled" : k < 5 ? "active" : "storm");
    }).catch(function () {});
    j(SWPC + "/products/summary/solar-wind-mag-field.json").then(function (d) {
      var r = Array.isArray(d) ? d[0] : d, bz = Number(r.bz_gsm);
      gauge("g-bz", bz, (bz > 0 ? "+" : "") + bz.toFixed(1));
      set("t-bz", (bz > 0 ? "+" : "") + bz.toFixed(1) + " nT");
      set("t-bz-s", bz <= -10 ? "south — storm driver" : bz < 0 ? "slightly south" : "north — calm");
    }).catch(function () {});
    j(SWPC + "/products/summary/solar-wind-speed.json").then(function (d) {
      var r = Array.isArray(d) ? d[0] : d, v = Number(r.proton_speed);
      gauge("g-sw", v, v.toFixed(0));
      set("t-sw", v.toFixed(0) + " km/s");
      set("t-sw-s", v >= 500 ? "fast stream / CME" : "normal");
    }).catch(function () {});
    j(SWPC + "/json/goes/primary/xrays-6-hour.json").then(function (d) {
      var L = d.filter(function (r) { return r.energy === "0.1-0.8nm" && r.flux; });
      var c = cls(L[L.length - 1].flux);
      set("t-xr", c); set("t-xr2", c);
      set("t-xr-s", "AB".indexOf(c[0]) >= 0 ? "background" : "MX".indexOf(c[0]) >= 0 ? "flaring" : "low");
    }).catch(function () {});
    j(SWPC + "/products/noaa-scales.json").then(function (d) {
      var n = d["0"];
      set("t-sc", "R" + (n.R.Scale || 0) + " S" + (n.S.Scale || 0) + " G" + (n.G.Scale || 0));
    }).catch(function () {});
    set("live-age", "gauges live · checked " + hhmm(new Date()) + " " + TZL);
  }

  function wspr() {
    if (!REGION || !$("wspr-bars")) return;
    var q = "SELECT band, count() FROM wspr.rx WHERE time > now() - INTERVAL 30 MINUTE AND distance >= 100 AND " + REGION + " GROUP BY band FORMAT JSONCompact";
    j("https://db1.wspr.live/?query=" + encodeURIComponent(q)).then(function (d) {
      var m = {}, mx = 1;
      d.data.forEach(function (r) { m[r[0]] = Number(r[1]); });
      BANDS.forEach(function (b) { mx = Math.max(mx, m[b[1]] || 0); });
      var h = BANDS.map(function (b) {
        var n = m[b[1]] || 0;
        return '<div class="wb"><span class="wl">' + b[0] + '</span><span class="wbar"><i style="width:' + Math.round(100 * n / mx) + '%"></i></span><span class="wn">' + n + "</span></div>";
      }).join("");
      $("wspr-bars").innerHTML = h;
      set("w-age", "· " + hhmm(new Date()) + " " + TZL);
    }).catch(function () {});
  }

  function newer() {
    j("/data/latest.json").then(function (d) {
      var g = document.body.getAttribute("data-generated");
      if (g ? (d.generated && d.generated !== g) : (d.slot_id && d.slot_id !== document.body.getAttribute("data-report-id"))) $("newer").hidden = false;
    }).catch(function () {});
  }

  // refresh the live images (KC2G MUF map, SDO sun, coronagraph, aurora oval)
  function map() {
    var imgs = document.querySelectorAll("#kc2g, #sunimg, img.live-img");
    for (var i = 0; i < imgs.length; i++) imgs[i].src = imgs[i].src.split("?")[0] + "?t=" + Date.now();
  }

  // sun image wavelength buttons
  function suntabs() {
    var bs = document.querySelectorAll(".suntabs button"), img = $("sunimg");
    for (var i = 0; i < bs.length; i++) bs[i].onclick = function () {
      for (var k = 0; k < bs.length; k++) bs[k].className = "";
      this.className = "on";
      img.src = this.getAttribute("data-src");
      set("sunnote", this.getAttribute("data-note"));
    };
  }

  // live day/night veil on the FEMA map: same Albers projections as gen/make_map.py
  function sunEl(t, lat, lon) {
    var R = Math.PI / 180, n = t / 86400000 + 2440587.5 - 2451545.0;
    var L = (280.460 + 0.9856474 * n) % 360, g = ((357.528 + 0.9856003 * n) % 360) * R;
    var lam = (L + 1.915 * Math.sin(g) + 0.020 * Math.sin(2 * g)) * R, eps = (23.439 - 0.0000004 * n) * R;
    var ra = Math.atan2(Math.cos(eps) * Math.sin(lam), Math.cos(lam)), dec = Math.asin(Math.sin(eps) * Math.sin(lam));
    var gmst = (18.697374558 + 24.06570982441908 * n) % 24, ha = (gmst * 15 + lon) * R - ra, la = lat * R;
    return Math.asin(Math.sin(la) * Math.sin(dec) + Math.cos(la) * Math.cos(dec) * Math.cos(ha)) / R;
  }
  function albers(p) {
    var R = Math.PI / 180, lon0 = p[0], n = (Math.sin(p[2] * R) + Math.sin(p[3] * R)) / 2;
    var c = Math.pow(Math.cos(p[2] * R), 2) + 2 * n * Math.sin(p[2] * R), rho0 = Math.sqrt(c - 2 * n * Math.sin(p[1] * R)) / n;
    return function (lon, lat) {
      var th = n * (lon - lon0) * R, rho = Math.sqrt(Math.max(0, c - 2 * n * Math.sin(lat * R))) / n;
      return [p[5] + rho * Math.sin(th) * p[4], p[6] - (rho0 - rho * Math.cos(th)) * p[4]];
    };
  }
  function night() {
    var svg = document.querySelector(".usmap[data-proj]");
    if (!svg) return;
    var P = JSON.parse(svg.getAttribute("data-proj")), now = Date.now(), dk = [], tw = [];
    Object.keys(P).forEach(function (k) {
      var p = P[k], f = albers(p), lo0 = p[7], lo1 = p[8], la0 = p[9], la1 = p[10], st = p[11], dl = st / 2;
      for (var lon = lo0; lon < lo1; lon += st) {
        // night (sun below -6 deg) gets the dark veil; civil twilight (-6 to 0 deg) a lighter one
        [[function (e) { return e < -6; }, dk], [function (e) { return e >= -6 && e < -0.833; }, tw]].forEach(function (b) {
          var run = null;
          for (var lat = la0; lat <= la1 + 1e-9; lat += dl) {
            var inside = b[0](sunEl(now, lat + dl / 2, lon + st / 2)), last = lat + dl > la1;
            if (inside && run === null) run = lat;
            if (run !== null && (!inside || last)) {
              var top = inside ? lat + dl : lat, a = f(lon, run), bb = f(lon + st, run), cc = f(lon + st, top), d = f(lon, top);
              b[1].push("M" + a[0].toFixed(1) + "," + a[1].toFixed(1) + "L" + bb[0].toFixed(1) + "," + bb[1].toFixed(1) +
                        "L" + cc[0].toFixed(1) + "," + cc[1].toFixed(1) + "L" + d[0].toFixed(1) + "," + d[1].toFixed(1) + "Z");
              run = null;
            }
          }
        });
      }
    });
    var g = svg.querySelector(".night");
    g.querySelector(".dark").setAttribute("d", dk.join(""));
    g.querySelector(".twi").setAttribute("d", tw.join(""));
  }

  // Remember the region a visitor last opened; the overview offers a shortcut back to it.
  function remember() {
    var nick = { 1: "New England", 2: "NY, NJ & Caribbean", 3: "Mid-Atlantic", 4: "Southeast", 5: "Great Lakes",
      6: "South Central", 7: "Heartland", 8: "Rocky Mountains & Plains", 9: "Pacific Southwest", 10: "Pacific NW & Alaska" };
    try {
      if (RN) { localStorage.setItem("hf-region", String(RN)); return; }
      var r = Number(localStorage.getItem("hf-region"));
      var el = $("myregion");
      if (r >= 1 && r <= 10 && el) {
        el.innerHTML = '<a href="/r' + r + '/">Your region: ' + r + " · " + nick[r] + ' →</a> <button type="button" aria-label="Forget my region">×</button>';
        el.hidden = false;
        el.querySelector("button").onclick = function () { try { localStorage.removeItem("hf-region"); } catch (e) {} el.hidden = true; };
      }
    } catch (e) {}
  }

  // First visit only: a one-time welcome screen (assets/welcome.js). Visitors who already opened a region page
  // count as returning. Add ?welcome to any page address to show it again.
  function welcome() {
    try {
      var force = /[?&]welcome\b/.test(location.search);
      if (!force && (localStorage.getItem("hf-welcome") || localStorage.getItem("hf-region"))) return;
      var s = document.createElement("script");
      s.src = "/assets/welcome.js";
      document.head.appendChild(s);
    } catch (e) { /* no storage: skip rather than show it on every visit */ }
  }

  // Polling runs only while the tab is visible, every 10 minutes plus or minus 30 s of random offset so that
  // open tabs do not fire together. A hidden tab makes no requests; when it becomes visible again it refreshes
  // once (after a short random delay) if its data is older than the interval.
  var EVERY = 10 * 60 * 1000, MAPEVERY = 15 * 60 * 1000, lastTick = Date.now(), lastMap = Date.now(), timer = null;
  function tick() { lastTick = Date.now(); swpc(); wspr(); newer(); }
  function refreshMap() { lastMap = Date.now(); map(); }
  function schedule(ms) { clearTimeout(timer); timer = setTimeout(run, ms); }
  function run() {
    if (document.hidden) { timer = null; return; }
    tick();
    schedule(EVERY + (Math.random() - 0.5) * 60 * 1000);
  }
  welcome();
  remember();
  suntabs();
  try { night(); setInterval(function () { if (!document.hidden) night(); }, 60 * 1000); } catch (e) {}
  tick();
  if (!document.hidden) schedule(EVERY + (Math.random() - 0.5) * 60 * 1000);
  setInterval(function () { if (!document.hidden) refreshMap(); }, MAPEVERY);
  document.addEventListener("visibilitychange", function () {
    if (document.hidden) { clearTimeout(timer); timer = null; return; }
    try { night(); } catch (e) {}
    if (Date.now() - lastMap >= MAPEVERY) refreshMap();
    var age = Date.now() - lastTick;
    schedule(age >= EVERY ? Math.random() * 3000 : EVERY - age);
  });
})();
