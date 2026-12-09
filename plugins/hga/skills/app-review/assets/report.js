(function () {
  "use strict";
  // Filters, the dimension cards and the copy buttons. Everything the page shows is already in the HTML;
  // this script only hides, shows and copies. It loads nothing.
  var labels = JSON.parse(document.body.getAttribute("data-labels") || "{}");
  var selects = Array.prototype.slice.call(document.querySelectorAll("select[data-filter]"));
  var findings = Array.prototype.slice.call(document.querySelectorAll(".finding"));
  var cards = Array.prototype.slice.call(document.querySelectorAll(".dim"));
  var shown = document.getElementById("shown");
  var empty = document.getElementById("empty");

  function apply() {
    var wanted = {};
    selects.forEach(function (s) { wanted[s.getAttribute("data-filter")] = s.value; });
    var n = 0;
    findings.forEach(function (f) {
      var ok = Object.keys(wanted).every(function (k) {
        return !wanted[k] || f.getAttribute("data-" + k) === wanted[k];
      });
      f.hidden = !ok;
      if (ok) { n += 1; }
    });
    shown.textContent = (labels.shown || "{n} / {m}").replace("{n}", n).replace("{m}", findings.length);
    empty.hidden = n !== 0;
    cards.forEach(function (c) {
      c.classList.toggle("active", c.getAttribute("data-dimension") === wanted.dimension);
    });
  }

  selects.forEach(function (s) { s.addEventListener("change", apply); });
  cards.forEach(function (c) {
    c.addEventListener("click", function () {
      var sel = document.getElementById("f-dimension");
      var dim = c.getAttribute("data-dimension");
      sel.value = sel.value === dim ? "" : dim;
      apply();
      sel.scrollIntoView({ block: "nearest" });
    });
  });

  function selectText(el) {
    var range = document.createRange();
    range.selectNodeContents(el);
    var sel = window.getSelection();
    sel.removeAllRanges();
    sel.addRange(range);
  }

  function done(btn, text) {
    btn.textContent = text;
    setTimeout(function () { btn.textContent = labels.copy || btn.textContent; }, 1500);
  }

  document.querySelectorAll("button.copy").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var el = document.getElementById(btn.getAttribute("data-target"));
      var text = el.textContent;
      function fallback() {
        selectText(el);
        var ok = false;
        try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
        done(btn, ok ? labels.copied : labels.copy_failed);
      }
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(function () { done(btn, labels.copied); }, fallback);
      } else {
        fallback();
      }
    });
  });

  apply();
})();
