// Live tiles for hf.fairclouds.com: refresh space-weather and WSPR values every 5 minutes
// between hourly updates. Every source here sends CORS headers.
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

  function swpc() {
    j(SWPC + "/json/planetary_k_index_1m.json").then(function (d) {
      var k = Math.max.apply(null, d.slice(-60).map(function (r) { return Number(r.estimated_kp) || 0; }));
      set("t-kp", k.toFixed(1));
      set("t-kp-s", k < 3 ? "quiet" : k < 4 ? "unsettled" : k < 5 ? "active" : "storm");
    }).catch(function () {});
    j(SWPC + "/products/summary/solar-wind-mag-field.json").then(function (d) {
      var r = Array.isArray(d) ? d[0] : d, bz = Number(r.bz_gsm);
      set("t-bz", (bz > 0 ? "+" : "") + bz.toFixed(1) + " nT");
      set("t-bz-s", bz <= -10 ? "south — storm driver" : bz < 0 ? "slightly south" : "north — calm");
    }).catch(function () {});
    j(SWPC + "/products/summary/solar-wind-speed.json").then(function (d) {
      var r = Array.isArray(d) ? d[0] : d, v = Number(r.proton_speed);
      set("t-sw", v.toFixed(0) + " km/s");
      set("t-sw-s", v >= 500 ? "fast stream / CME" : "normal");
    }).catch(function () {});
    j(SWPC + "/json/goes/primary/xrays-6-hour.json").then(function (d) {
      var L = d.filter(function (r) { return r.energy === "0.1-0.8nm" && r.flux; });
      var c = cls(L[L.length - 1].flux);
      set("t-xr", c);
      set("t-xr-s", "AB".indexOf(c[0]) >= 0 ? "background" : "MX".indexOf(c[0]) >= 0 ? "flaring" : "low");
    }).catch(function () {});
    j(SWPC + "/products/noaa-scales.json").then(function (d) {
      var n = d["0"];
      set("t-sc", "R" + (n.R.Scale || 0) + " S" + (n.S.Scale || 0) + " G" + (n.G.Scale || 0));
    }).catch(function () {});
    set("live-age", "live · updated " + hhmm(new Date()) + " " + TZL);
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
      if (d.slot_id && d.slot_id !== document.body.getAttribute("data-report-id")) $("newer").hidden = false;
    }).catch(function () {});
  }

  function map() {
    var img = $("kc2g");
    if (img) img.src = img.src.split("?")[0] + "?t=" + Date.now();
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

  function tick() { swpc(); wspr(); newer(); }
  remember();
  tick();
  setInterval(tick, 5 * 60 * 1000);
  setInterval(map, 15 * 60 * 1000);
  document.addEventListener("visibilitychange", function () { if (!document.hidden) tick(); });
})();
