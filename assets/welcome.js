// One-time welcome screen for hf.fairclouds.com. Loaded by assets/live.js on a visitor's first visit only
// (or when the page address has ?welcome). Self-contained: builds its own markup and styles.
(function () {
  "use strict";
  if (document.getElementById("hfw")) return;
  var RN = Number(document.body.getAttribute("data-region") || 0);
  var NICK = { 1: "New England", 2: "NY, NJ & Caribbean", 3: "Mid-Atlantic", 4: "Southeast", 5: "Great Lakes",
    6: "South Central", 7: "Heartland", 8: "Rocky Mtns & Plains", 9: "Pacific Southwest", 10: "Pacific NW & Alaska" };
  try { localStorage.setItem("hf-welcome", new Date().toISOString()); } catch (e) { /* shown anyway */ }

  function esc(s) { return String(s).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }
  function ic(path, cls) { return '<span class="hfw-ic ' + (cls || "") + '"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + path + "</svg></span>"; }

  // a live line from the page behind, when it has one (region and overview pages)
  var live = "";
  var hw = document.querySelector(".hword");
  if (hw && hw.parentElement) {
    var word = hw.textContent.trim();
    var rest = hw.parentElement.textContent.replace(word, "").replace(/\s+/g, " ").trim();
    var tone = /good|excellent/i.test(word) ? "g" : /fair|mixed/i.test(word) ? "a" : "r";
    live = '<div class="hfw-live"><i class="' + tone + '"></i><span>Right now' + (RN ? " in Region " + RN : " across the U.S.") +
      ': <b class="' + tone + '">' + esc(word) + "</b>" + (rest ? " · " + esc(rest) : "") + "</span></div>";
  }

  var regions = "";
  for (var n = 1; n <= 10; n++) regions += '<a href="/r' + n + '/"' + (n === RN ? ' class="on" aria-current="page"' : "") + ' title="' + NICK[n] + '"><b>' + n + "</b><span>" + NICK[n] + "</span></a>";

  var css = `
#hfw { position: fixed; inset: 0; z-index: 9999; display: grid; place-items: center; padding: 16px;
  background: rgba(4,7,14,.72); -webkit-backdrop-filter: blur(6px); backdrop-filter: blur(6px); animation: hfw-fade .35s ease both;
  font: 15px/1.45 system-ui, -apple-system, "Segoe UI", Inter, Roboto, sans-serif; color: #e8eefb; }
#hfw * { box-sizing: border-box; }
.hfw-card { position: relative; width: min(940px, 100%); max-height: calc(100vh - 32px); max-height: calc(100dvh - 32px); overflow: auto; border-radius: 20px;
  border: 1px solid rgba(255,255,255,.12); box-shadow: 0 30px 80px rgba(0,0,0,.6); animation: hfw-rise .45s cubic-bezier(.2,.8,.2,1) both;
  background: radial-gradient(circle at 88% 10%, rgba(244,114,48,.45) 0, rgba(244,114,48,.12) 220px, rgba(244,114,48,0) 420px),
              radial-gradient(circle at 0% 100%, rgba(37,125,224,.32), rgba(37,125,224,0) 420px),
              linear-gradient(160deg, #0d1630 0%, #070b16 60%, #05070e 100%); }
.hfw-waves { position: absolute; right: -180px; top: -200px; width: 640px; height: 640px; opacity: .2; pointer-events: none; }
.hfw-in { position: relative; padding: 26px 30px 22px; }
.hfw-top { display: flex; align-items: center; gap: 9px; font-weight: 700; color: #fff; }
.hfw-top .dot { width: 10px; height: 10px; border-radius: 50%; background: #257de0; box-shadow: 0 0 0 3px rgba(37,125,224,.25); }
.hfw-top .sub { font-weight: 500; color: #9fb0cf; }
.hfw-x { margin-left: auto; width: 34px; height: 34px; border-radius: 10px; border: 1px solid rgba(255,255,255,.16); background: rgba(255,255,255,.06);
  color: #dfe7f7; font-size: 20px; line-height: 1; cursor: pointer; }
.hfw-x:hover { background: rgba(255,255,255,.12); }
.hfw-kick { margin-top: 16px; display: inline-flex; align-items: center; gap: 8px; font-size: 11px; font-weight: 800; letter-spacing: .16em; text-transform: uppercase;
  color: #ffd2b8; background: rgba(244,114,48,.14); border: 1px solid rgba(244,114,48,.4); padding: 4px 11px; border-radius: 999px; }
.hfw-kick i, .hfw-live i { width: 7px; height: 7px; border-radius: 50%; background: #39d353; box-shadow: 0 0 8px #39d353; animation: hfw-pulse 2s infinite; }
.hfw-h { margin: 12px 0 0; font-size: clamp(30px, 5.2vw, 48px); line-height: 1.02; font-weight: 800; letter-spacing: -.025em; color: #fff; max-width: 15em; }
.hfw-h em { font-style: normal; color: #ff8a4c; }
.hfw-lede { margin: 12px 0 0; max-width: 40em; color: #c9d4ea; font-size: 16px; }
.hfw-lede b { color: #fff; font-weight: 600; }
.hfw-live { margin-top: 14px; display: inline-flex; align-items: flex-start; gap: 9px; padding: 8px 12px; border-radius: 12px; background: rgba(255,255,255,.06);
  border: 1px solid rgba(255,255,255,.12); font-size: 14px; color: #dbe4f5; max-width: 100%; }
.hfw-live i { margin-top: 6px; flex: none; } .hfw-live i.a { background: #fbb315; box-shadow: 0 0 8px #fbb315; } .hfw-live i.r { background: #ff5a5a; box-shadow: 0 0 8px #ff5a5a; }
.hfw-live b.g { color: #5be07a; } .hfw-live b.a { color: #ffc94d; } .hfw-live b.r { color: #ff7a7a; }
.hfw-feat { margin-top: 20px; display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; }
.hfw-f { padding: 12px 12px 13px; border-radius: 14px; background: rgba(255,255,255,.05); border: 1px solid rgba(255,255,255,.1); }
.hfw-f b { display: block; margin-top: 8px; color: #fff; font-size: 15px; line-height: 1.25; }
.hfw-f p { margin: 4px 0 0; font-size: 13px; line-height: 1.4; color: #b8c5de; }
.hfw-f .tag { display: inline-block; margin-left: 4px; font-size: 10px; font-weight: 800; letter-spacing: .06em; color: #fff; background: #f47230; padding: 1px 6px; border-radius: 5px; vertical-align: 2px; }
.hfw-ic { width: 30px; height: 30px; border-radius: 9px; display: grid; place-items: center; background: rgba(37,125,224,.2); color: #7fb2ff; }
.hfw-ic svg { width: 17px; height: 17px; } .hfw-ic.o { background: rgba(244,114,48,.2); color: #ff9a5c; } .hfw-ic.g { background: rgba(57,211,83,.16); color: #5be07a; }
.hfw-steps { margin-top: 16px; display: flex; flex-wrap: wrap; align-items: center; gap: 6px 8px; font-size: 13px; color: #b8c5de; }
.hfw-steps .lbl { font-size: 11px; font-weight: 800; letter-spacing: .14em; text-transform: uppercase; color: #9fb0cf; margin-right: 4px; }
.hfw-steps span b { color: #fff; } .hfw-steps .arr { color: #ff9a5c; font-weight: 800; }
.hfw-reg { margin-top: 18px; padding-top: 16px; border-top: 1px solid rgba(255,255,255,.1); }
.hfw-reg .lbl { font-size: 11px; font-weight: 800; letter-spacing: .14em; text-transform: uppercase; color: #9fb0cf; }
.hfw-chips { margin-top: 8px; display: grid; grid-template-columns: repeat(5, 1fr); gap: 6px; }
.hfw-chips a { display: flex; align-items: center; gap: 8px; padding: 7px 9px; border-radius: 10px; text-decoration: none; color: #dfe7f7; font-size: 12.5px; line-height: 1.2;
  background: rgba(255,255,255,.05); border: 1px solid rgba(255,255,255,.12); }
.hfw-chips a b { flex: none; width: 24px; height: 24px; border-radius: 50%; display: grid; place-items: center; background: #fff; color: #0d1630; font-size: 12px; }
.hfw-chips a:hover, .hfw-chips a:focus-visible { border-color: #7fb2ff; background: rgba(37,125,224,.18); outline: none; }
.hfw-chips a.on { border-color: #ff9a5c; background: rgba(244,114,48,.16); } .hfw-chips a.on b { background: #ff8a4c; color: #fff; }
.hfw-act { margin-top: 18px; display: flex; flex-wrap: wrap; align-items: center; gap: 10px 16px; }
.hfw-go { appearance: none; border: 0; cursor: pointer; font: inherit; font-weight: 800; font-size: 16px; color: #fff; background: #f47230; padding: 11px 22px; border-radius: 12px;
  box-shadow: 0 8px 20px rgba(244,114,48,.35); }
.hfw-go:hover { filter: brightness(1.07); } .hfw-go:focus-visible, .hfw-x:focus-visible, .hfw-nv:focus-visible { outline: 2px solid #7fb2ff; outline-offset: 3px; }
.hfw-nv { color: #9dc8f7; font-weight: 700; text-decoration: none; } .hfw-nv:hover { text-decoration: underline; }
.hfw-fine { margin: 14px 0 0; font-size: 12px; color: #8293b4; } .hfw-fine b { color: #c5d2ea; font-weight: 600; }
@keyframes hfw-fade { from { opacity: 0; } } @keyframes hfw-rise { from { opacity: 0; transform: translateY(18px) scale(.985); } }
@keyframes hfw-pulse { 50% { opacity: .45; } }
@media (max-width: 820px) { .hfw-feat { grid-template-columns: 1fr 1fr; } .hfw-chips { grid-template-columns: repeat(2, 1fr); } }
@media (max-width: 520px) { .hfw-in { padding: 18px 16px 0; } .hfw-lede { font-size: 15px; } .hfw-live { font-size: 13px; }
  .hfw-feat { margin-top: 14px; gap: 6px; } .hfw-f { display: flex; align-items: center; gap: 9px; padding: 8px 10px; }
  .hfw-f p { display: none; } .hfw-f b { margin-top: 0; font-size: 13.5px; } .hfw-ic { width: 26px; height: 26px; flex: none; }
  .hfw-steps, .hfw-top .sub, .hfw-nv { display: none; } .hfw-chips a { padding: 6px 8px; font-size: 12px; }
  .hfw-act { position: sticky; bottom: 0; z-index: 2; margin: 14px -16px 0; padding: 14px 16px 16px; background: linear-gradient(to top, #070b16 72%, rgba(7,11,22,0)); }
  .hfw-go { width: 100%; } .hfw-fine { margin: 0 0 16px; } }
@media (prefers-reduced-motion: reduce) { #hfw, .hfw-card, .hfw-kick i, .hfw-live i { animation: none; } }
`;

  var html =
    '<div class="hfw-card" role="dialog" aria-modal="true" aria-labelledby="hfw-h">' +
    '<svg class="hfw-waves" viewBox="0 0 600 600" fill="none" stroke="#ffb27f" stroke-width="1.2" aria-hidden="true"><circle cx="300" cy="300" r="70"/><circle cx="300" cy="300" r="120"/><circle cx="300" cy="300" r="175"/><circle cx="300" cy="300" r="232"/><circle cx="300" cy="300" r="292"/></svg>' +
    '<div class="hfw-in">' +
    '<div class="hfw-top"><span class="dot"></span>HF Conditions <span class="sub">· all 10 FEMA regions</span><button class="hfw-x" type="button" aria-label="Close">×</button></div>' +
    '<div class="hfw-kick"><i></i>Live · Free · Updated every 30 minutes</div>' +
    '<h2 class="hfw-h" id="hfw-h">Know which band will work <em>before you key up.</em></h2>' +
    '<p class="hfw-lede">Live space weather, ionosphere readings and <b>tens of thousands of real on-air signals</b>, turned into plain-English band calls for your region, plus a <b>VOACAP net planner built for MARS</b>.</p>' +
    live +
    '<div class="hfw-feat">' +
      '<div class="hfw-f">' + ic('<path d="M4 18V9M10 18V5M16 18v-6M22 18H2"/>') + "<b>Your region, right now</b><p>Best band for in-state NVIS, regional and long haul, plus a 12-hour outlook.</p></div>" +
      '<div class="hfw-f">' + ic('<path d="M4 12.5l5 5L20 6.5"/>', "g") + "<b>Proven on the air</b><p>Every call is checked against live WSPR signals heard in the last hour.</p></div>" +
      '<div class="hfw-f">' + ic('<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="3"/>', "o") + '<b>NVIS planner<span class="tag">VOACAP</span></b><p>Re-tuned every 30 minutes. Net planner, My station and a copy-ready net brief.</p></div>' +
      '<div class="hfw-f">' + ic('<path d="M12 3l9.5 17h-19z"/><path d="M12 10v4M12 17.2v.3"/>', "o") + "<b>Plain-English alerts</b><p>Storms, flares, aurora and severe weather, only when they matter.</p></div>" +
    "</div>" +
    '<div class="hfw-steps"><span class="lbl">Every 30 min</span><span><b>Measure</b> ionosondes, NOAA &amp; GPS</span><span class="arr">›</span><span><b>Model</b> with VOACAP</span><span class="arr">›</span><span><b>Verify</b> against WSPR</span><span class="arr">›</span><span><b>Decide</b> with clear band picks</span></div>' +
    '<div class="hfw-reg"><div class="lbl">Jump to your FEMA region</div><div class="hfw-chips">' + regions + "</div></div>" +
    '<div class="hfw-act"><button class="hfw-go" type="button">' + (RN ? "Show me Region " + RN + " conditions" : "Start exploring") + "</button>" +
      '<a class="hfw-nv" href="/r' + (RN || 5) + '/nvis/">Open the ' + (RN ? "Region " + RN + " " : "") + "NVIS planner →</a></div>" +
    '<p class="hfw-fine"><b>Public-safe:</b> MHz ranges only, never MARS channel frequencies. You will see this welcome once; add <b>?welcome</b> to any page address to see it again.</p>' +
    "</div></div>";

  var st = document.createElement("style"); st.textContent = css; document.head.appendChild(st);
  var root = document.createElement("div"); root.id = "hfw"; root.innerHTML = html; document.body.appendChild(root);
  var html0 = document.documentElement.style.overflow;
  document.documentElement.style.overflow = "hidden";
  var before = document.activeElement;
  var card = root.querySelector(".hfw-card"), go = root.querySelector(".hfw-go");

  function close() {
    root.remove(); st.remove();
    document.documentElement.style.overflow = html0;
    document.removeEventListener("keydown", key);
    if (before && before.focus) try { before.focus(); } catch (e) { /* ignore */ }
    if (/[?&]welcome\b/.test(location.search) && history.replaceState) {
      history.replaceState(null, "", location.pathname + location.search.replace(/([?&])welcome(=[^&]*)?&?/, "$1").replace(/[?&]$/, "") + location.hash);
    }
  }
  function key(e) {
    if (e.key === "Escape") { close(); return; }
    if (e.key !== "Tab") return;
    var f = card.querySelectorAll("a[href], button");
    var first = f[0], last = f[f.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  }
  root.querySelector(".hfw-x").onclick = close;
  go.onclick = close;
  root.addEventListener("click", function (e) { if (e.target === root) close(); });
  document.addEventListener("keydown", key);
  setTimeout(function () { try { go.focus({ preventScroll: true }); } catch (e) { go.focus(); } }, 60);
})();
