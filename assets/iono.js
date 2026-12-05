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
