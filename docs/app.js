/* TAPING website. No dependencies. The only network request is an optional
   read of GitHub's public release API (to show the newest version and hash);
   if it fails, the values written in the HTML stay. */
(function () {
  "use strict";

  var reduceMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  /* ---------- the few strings the script writes itself (page language = <html lang>) ---------- */
  var STRINGS = {
    en: {
      copy: "Copy", copied: "Copied", manual: "Press Ctrl+C",
      answered: function (n, total, recovered) {
        return "answered " + n + " of " + total + (recovered === null ? "" : " · " + recovered + " recovered");
      }
    },
    tr: {
      copy: "Kopyala", copied: "Kopyalandı", manual: "Ctrl+C'ye bas",
      answered: function (n, total, recovered) {
        return n + " / " + total + " cevap verdi" + (recovered === null ? "" : " · " + recovered + " tanesi tekrar denemede");
      }
    }
  };
  var T = STRINGS[(document.documentElement.lang || "en").slice(0, 2)] || STRINGS.en;

  /* ---------- sticky header: a thin line appears once the page scrolls ---------- */
  var topbar = document.querySelector(".topbar");
  if (topbar) {
    var onScroll = function () { topbar.classList.toggle("stuck", window.scrollY > 4); };
    window.addEventListener("scroll", onScroll, { passive: true });
    onScroll();
  }

  /* ---------- theme toggle ---------- */
  var themeButton = document.getElementById("theme");
  if (themeButton) {
    themeButton.addEventListener("click", function () {
      var root = document.documentElement;
      var current = root.dataset.theme ||
        (window.matchMedia && window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark");
      var next = current === "light" ? "dark" : "light";
      root.dataset.theme = next;
      try { localStorage.setItem("taping-theme", next); } catch (e) {}
      var meta = document.querySelector('meta[name="theme-color"]');
      if (meta) meta.setAttribute("content", next === "light" ? "#f5efe3" : "#15110e");
    });
  }

  /* ---------- copy buttons ---------- */
  function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) return navigator.clipboard.writeText(text);
    return new Promise(function (resolve, reject) {
      var area = document.createElement("textarea");
      area.value = text; area.setAttribute("readonly", ""); area.style.position = "fixed"; area.style.opacity = "0";
      document.body.appendChild(area); area.select();
      try { document.execCommand("copy") ? resolve() : reject(); } catch (e) { reject(e); } finally { document.body.removeChild(area); }
    });
  }
  Array.prototype.forEach.call(document.querySelectorAll(".copy"), function (button) {
    button.addEventListener("click", function () {
      copyText(button.getAttribute("data-copy")).then(function () {
        button.textContent = T.copied; button.classList.add("done");
      }, function () {
        button.textContent = T.manual;
      }).then(function () {
        setTimeout(function () { button.textContent = T.copy; button.classList.remove("done"); }, 1800);
      });
    });
  });

  /* ---------- scroll reveal ---------- */
  var revealed = document.querySelectorAll(".reveal");
  if ("IntersectionObserver" in window && !reduceMotion) {
    var observer = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        // Also reveal sections the visitor jumped past (anchor link, End key), so nothing stays invisible.
        if (entry.isIntersecting || entry.boundingClientRect.top < 0) { entry.target.classList.add("in"); observer.unobserve(entry.target); }
      });
    }, { rootMargin: "0px 0px -8% 0px", threshold: 0.05 });
    Array.prototype.forEach.call(revealed, function (el) { observer.observe(el); });
  } else {
    Array.prototype.forEach.call(revealed, function (el) { el.classList.add("in"); });
  }

  /* ---------- the subnet map ----------
     A /24 scan drawn in four passes, like taping does it. Purely illustrative:
     the hosts are generated from a fixed seed, nothing is measured. */
  var grid = document.getElementById("grid");
  if (grid) {
    var COLS = 16, TOTAL = COLS * COLS; // cells 0 and 255 are the network/broadcast address
    var passLabel = document.getElementById("m-pass");
    var countLabel = document.getElementById("m-count");

    function mulberry32(seed) {
      return function () {
        seed |= 0; seed = (seed + 0x6D2B79F5) | 0;
        var t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
        t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
        return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
      };
    }

    // Decide who answers when. Rows have different densities so it looks like a real subnet.
    var rand = mulberry32(2026);
    var plan = [];      // per cell: null (void), or the pass (1-4) in which it answers, 0 = never
    var rowDensity = [];
    for (var r = 0; r < COLS; r++) { var x = rand(); rowDensity.push(x < 0.28 ? 0.05 : 0.2 + x * 0.75); }
    for (var i = 0; i < TOTAL; i++) {
      if (i === 0 || i === TOTAL - 1) { plan.push(null); continue; }
      var alive = rand() < rowDensity[Math.floor(i / COLS)];
      if (!alive) { plan.push(0); continue; }
      var roll = rand();
      plan.push(roll < 0.84 ? 1 : roll < 0.93 ? 2 : roll < 0.98 ? 3 : 4);
    }
    plan[1] = 1; plan[TOTAL - 2] = 1; // gateways usually answer at both ends

    var cells = [];
    for (var c = 0; c < TOTAL; c++) {
      var cell = document.createElement("span");
      cell.className = "cell" + (plan[c] === null ? " void" : "");
      grid.appendChild(cell);
      cells.push(cell);
    }
    var hostCount = TOTAL - 2;

    function setState(index, state) {
      var el = cells[index];
      el.classList.remove("is-probe", "is-up", "is-rec", "is-down");
      if (state) el.classList.add(state);
    }
    function answeredBy(pass) {
      var n = 0;
      for (var k = 0; k < TOTAL; k++) if (plan[k] !== null && plan[k] > 0 && plan[k] <= pass) n++;
      return n;
    }
    function silentAfter(pass) {
      var list = [];
      for (var k = 0; k < TOTAL; k++) if (plan[k] !== null && (plan[k] === 0 || plan[k] > pass)) list.push(k);
      return list;
    }

    function showFinal() {
      for (var k = 0; k < TOTAL; k++) {
        if (plan[k] === null) continue;
        setState(k, plan[k] === 0 ? "is-down" : plan[k] === 1 ? "is-up" : "is-rec");
      }
      passLabel.textContent = "4";
      var total = answeredBy(4);
      countLabel.textContent = T.answered(total, hostCount, total - answeredBy(1));
    }

    var timers = [];
    function at(ms, fn) { timers.push(setTimeout(fn, ms)); }
    function clearTimers() { timers.forEach(clearTimeout); timers = []; }

    function runPass(pass, start) {
      var silent = silentAfter(pass - 1);
      at(start, function () {
        passLabel.textContent = String(pass);
        silent.forEach(function (k) { setState(k, "is-probe"); });
      });
      at(start + 1000, function () {
        silent.forEach(function (k, n) {
          if (plan[k] === pass) {
            timers.push(setTimeout(function () { setState(k, pass === 1 ? "is-up" : "is-rec"); }, Math.min(n * 6, 500)));
          } else if (pass === 4) {
            timers.push(setTimeout(function () { setState(k, "is-down"); }, Math.min(n * 6, 700)));
          } else {
            setState(k, "is-probe");
          }
        });
        var total = answeredBy(pass);
        countLabel.textContent = T.answered(total, hostCount, pass > 1 ? total - answeredBy(1) : null);
      });
    }

    function play() {
      clearTimers();
      for (var k = 0; k < TOTAL; k++) setState(k, null);
      passLabel.textContent = "1";
      countLabel.textContent = T.answered(0, hostCount, null);
      runPass(1, 600);
      runPass(2, 2400);
      runPass(3, 4200);
      runPass(4, 6000);
      at(11500, play);
    }

    if (reduceMotion) {
      showFinal();
    } else {
      play();
      document.addEventListener("visibilitychange", function () {
        if (document.hidden) clearTimers(); else play();
      });
    }
  }

  /* ---------- newest release (optional) ---------- */
  if (window.fetch) {
    fetch("https://api.github.com/repos/HilaliAhmer/taping/releases/latest", { headers: { Accept: "application/vnd.github+json" } })
      .then(function (response) { return response.ok ? response.json() : Promise.reject(); })
      .then(function (release) {
        if (!release || !release.tag_name || release.draft || release.prerelease) return;
        var version = release.tag_name;
        var link = document.getElementById("ver");
        if (link) { link.textContent = version; link.href = release.html_url; }
        var zip = (release.assets || []).filter(function (a) { return a.name === "taping-windows-x64.zip"; })[0];
        var digest = zip && zip.digest && /^sha256:[0-9a-f]{64}$/.test(zip.digest) ? zip.digest.slice(7) : null;
        var label = document.getElementById("hash-ver"), sha = document.getElementById("sha");
        if (digest && sha) { sha.textContent = digest; if (label) label.textContent = "(" + version + ")"; }
      })
      .catch(function () { /* keep the static values */ });
  }
})();
