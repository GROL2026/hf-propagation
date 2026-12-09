document.addEventListener("click", function (e) {
  var b = e.target.closest && e.target.closest("button.xb");
  if (!b) return;
  var row = b.closest("tr").nextElementSibling;
  if (!row || !row.classList.contains("xp")) return;
  var open = row.hidden;
  row.hidden = !open;
  b.setAttribute("aria-expanded", open ? "true" : "false");
  b.closest("tr").classList.toggle("on", open);
});

(function () {
  var mq = window.matchMedia("(max-width: 639px)");
  document.querySelectorAll("details.fd").forEach(function (d) { if (mq.matches) d.open = false; });
})();

// "Analysis written N min ago" for the Claude-written boxes; the page itself is static, so this keeps the age current.
(function () {
  "use strict";
  var els = document.querySelectorAll("time.aiage-t");
  if (!els.length) return;
  function ago(ms) {
    var m = Math.max(0, Math.round(ms / 60000));
    if (m < 2) return "just now";
    if (m < 90) return m + " minutes ago";
    var h = Math.round(m / 6) / 10;
    return h + " hours ago";
  }
  function tick() {
    els.forEach(function (e) {
      var t = Date.parse(e.getAttribute("datetime"));
      if (!isNaN(t)) {
        var d = new Date(t);
        e.textContent = ago(Date.now() - t) + " (" + d.toLocaleTimeString([], {hour: "numeric", minute: "2-digit"}) + ")";
        e.className = "aiage-t" + (Date.now() - t > 4 * 3600e3 ? " stale" : "");
      }
    });
  }
  tick();
  setInterval(tick, 30000);
})();
