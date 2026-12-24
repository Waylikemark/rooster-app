/* Look and language of Home Assistant.

   Rooster runs in a frame inside Home Assistant, on the same address. So it can read the
   colors of the chosen theme, dark mode, the font and the language from the page around
   it. Outside Home Assistant nothing happens here: app.css has its own colors and follows
   the device. This file loads before the page is drawn, to avoid a flash. */
(function () {
  "use strict";
  var root = document.documentElement;
  var outer = null;
  try {
    if (window.parent !== window && window.parent.document.querySelector("home-assistant")) outer = window.parent;
  } catch (error) { /* another address: not Home Assistant */ }
  if (!outer) return;
  root.dataset.ha = "";

  // Ours on the left, those of Home Assistant on the right; the first one that exists counts.
  var COLORS = {
    "--bg": ["--primary-background-color"],
    "--card": ["--ha-card-background", "--card-background-color"],
    "--text": ["--primary-text-color"],
    "--muted": ["--secondary-text-color"],
    "--line": ["--divider-color"],
    "--primary": ["--primary-color"],
    "--on-primary": ["--text-primary-color"],
    "--radius": ["--ha-card-border-radius"]
  };

  function look() {
    var style = outer.getComputedStyle(outer.document.documentElement);
    Object.keys(COLORS).forEach(function (name) {
      var value = "";
      COLORS[name].some(function (theirs) { return (value = style.getPropertyValue(theirs).trim()); });
      if (value) root.style.setProperty(name, value);
      else root.style.removeProperty(name);
    });
    root.dataset.theme = dark(style.getPropertyValue("--primary-background-color").trim()) ? "dark" : "light";
    room(style);
  }

  function dark(background) {
    var hass = outer.document.querySelector("home-assistant").hass;
    if (hass && hass.themes && typeof hass.themes.darkMode === "boolean") return hass.themes.darkMode;
    var hex = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(background);
    if (!hex) return window.matchMedia("(prefers-color-scheme: dark)").matches;
    var digits = hex[1].length === 3 ? hex[1].replace(/./g, "$&$&") : hex[1];
    var number = parseInt(digits, 16);
    return (number >> 16) * 0.299 + ((number >> 8) & 255) * 0.587 + (number & 255) * 0.114 < 128;
  }

  // Recent versions of Home Assistant keep the frame clear of the home indicator of a
  // phone, older ones do not. Only keep free what is still missing.
  function room(style) {
    var needed = parseFloat(style.getPropertyValue("--safe-area-inset-bottom")) || 0;
    var frame = window.frameElement && window.frameElement.getBoundingClientRect();
    var free = frame ? outer.innerHeight - frame.bottom : 0;
    root.style.setProperty("--safe-bottom", Math.max(0, needed - Math.max(0, free)) + "px");
  }

  function language() {
    var theirs = (outer.document.documentElement.lang || "").slice(0, 2).toLowerCase();
    if (!theirs) return;
    var wanted = theirs === "nl" ? "nl" : "en";
    if (root.lang === wanted) return;
    var cookie = "rooster_lang=" + wanted;
    if (document.cookie.split("; ").indexOf(cookie) >= 0) return; // already asked: never reload twice
    document.cookie = cookie + "; path=" + (root.dataset.base || "/") + "; max-age=31536000; samesite=lax";
    if (document.cookie.split("; ").indexOf(cookie) >= 0) window.location.reload();
  }

  function font() {
    var css = [[400, "Regular"], [500, "Medium"], [700, "Bold"]].map(function (weight) {
      return "@font-face{font-family:Roboto;font-weight:" + weight[0] + ";font-display:fallback;" +
        "src:url(/static/fonts/roboto/Roboto-" + weight[1] + ".woff2) format('woff2')}";
    }).join("");
    var style = document.createElement("style");
    style.textContent = css;
    document.head.appendChild(style);
  }

  try {
    font();
    look();
    language();
    // Another theme, or dark mode at sunset, while the app is open.
    var observer = new outer.MutationObserver(look);
    observer.observe(outer.document.documentElement, { attributes: true, attributeFilter: ["style", "class"] });
    window.addEventListener("pagehide", function () { observer.disconnect(); });
    window.addEventListener("pageshow", function (event) { if (event.persisted) window.location.reload(); });
    window.addEventListener("resize", look);
  } catch (error) { /* without the look of Home Assistant the app still works */ }
})();
