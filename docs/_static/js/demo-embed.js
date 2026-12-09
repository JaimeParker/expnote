/* Docs host for the live demo stages (.expnote-demo-stage).
   Resolves the demo-app base from data-base (relative to the current
   page, so any URL depth works), wires the quick-jump pills, syncs the
   PyData theme into the iframe, and keeps the fullscreen link pointed
   at the view currently shown inside the iframe. */
(function () {
  "use strict";

  function currentTheme() {
    var t = document.documentElement.getAttribute("data-theme");
    return t === "dark" ? "dark" : "light";
  }
  function resolveBase(stage) {
    var declared = stage.getAttribute("data-base");
    if (declared) {
      try { return new URL(declared.replace(/\/?$/, "/"), document.baseURI); } catch (e) { /* fall through */ }
    }
    var script = document.querySelector('script[src*="demo-embed.js"]');
    if (script && script.src) return new URL("../demo-app/", script.src);
    return new URL("_static/demo-app/", document.baseURI);
  }
  function appUrl(base, appName, hash, embed) {
    var url = new URL(appName + "/index.html", base);
    if (embed) {
      url.searchParams.set("embed", "1");
      url.searchParams.set("theme", currentTheme());
    }
    if (hash) url.hash = hash;
    return url.toString();
  }

  function initStage(stage) {
    var iframe = stage.querySelector("iframe");
    var openLink = stage.querySelector(".expnote-demo-open");
    var pills = Array.prototype.slice.call(stage.querySelectorAll("[data-app][data-hash]"));
    if (!iframe) return;
    var base = resolveBase(stage);
    var height = stage.getAttribute("data-height");
    if (height) iframe.style.height = height + "px";
    var currentApp = stage.getAttribute("data-initial-app") || "research";
    var currentHash = stage.getAttribute("data-initial-hash") || "#/p/ppo";
    if (pills.length) {
      var first = pills[0];
      currentApp = first.getAttribute("data-app") || currentApp;
      currentHash = first.getAttribute("data-hash") || currentHash;
    }

    function markActive() {
      pills.forEach(function (pill) {
        var active = pill.getAttribute("data-app") === currentApp &&
          pill.getAttribute("data-hash") === currentHash;
        pill.classList.toggle("is-active", active);
        if (active) pill.setAttribute("aria-pressed", "true");
        else pill.removeAttribute("aria-pressed");
      });
    }
    function refreshOpenLink() {
      if (openLink) openLink.href = appUrl(base, currentApp, currentHash, false);
    }
    function sendTheme() {
      try {
        iframe.contentWindow.postMessage(
          { type: "expnote-demo:theme", theme: currentTheme() }, "*");
      } catch (e) { /* iframe not ready yet; load event resends */ }
    }
    function goTo(appName, hash) {
      currentApp = appName;
      currentHash = hash;
      markActive();
      refreshOpenLink();
      if (iframe.getAttribute("data-app") === appName && iframe.contentWindow) {
        iframe.contentWindow.postMessage(
          { type: "expnote-demo:navigate", app: appName, hash: hash }, "*");
        try {
          if (iframe.contentWindow.location.hash !== hash) {
            iframe.contentWindow.location.hash = hash;
          }
        } catch (e) { /* cross-origin during a switch; src path below covers it */ }
      } else {
        iframe.setAttribute("data-app", appName);
        iframe.src = appUrl(base, appName, hash, true);
      }
    }

    pills.forEach(function (pill) {
      pill.addEventListener("click", function () {
        goTo(pill.getAttribute("data-app"), pill.getAttribute("data-hash") || "#/");
      });
    });
    iframe.addEventListener("load", function () {
      iframe.setAttribute("data-app", currentApp);
      sendTheme();
    });
    stage.__expnoteDemo = {
      onMessage: function (data) {
        if (!data || typeof data !== "object") return;
        if (data.type === "expnote-demo:ready") {
          if (data.app) currentApp = data.app;
          if (typeof data.hash === "string" && data.hash) currentHash = data.hash;
          iframe.setAttribute("data-app", currentApp);
          markActive();
          refreshOpenLink();
          sendTheme();
        } else if (data.type === "expnote-demo:navigate") {
          if (data.app) currentApp = data.app;
          if (typeof data.hash === "string") currentHash = data.hash;
          markActive();
          refreshOpenLink();
        }
      },
      onThemeChanged: sendTheme,
    };

    iframe.setAttribute("data-app", currentApp);
    iframe.setAttribute("loading", iframe.getAttribute("loading") || "lazy");
    iframe.src = appUrl(base, currentApp, currentHash, true);
    markActive();
    refreshOpenLink();
  }

  var stages = [];
  function init() {
    stages = Array.prototype.slice.call(document.querySelectorAll(".expnote-demo-stage"));
    stages.forEach(initStage);
    if (typeof MutationObserver === "function") {
      new MutationObserver(function () {
        stages.forEach(function (stage) {
          if (stage.__expnoteDemo) stage.__expnoteDemo.onThemeChanged();
        });
      }).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    }
  }
  window.addEventListener("message", function (event) {
    var data = event.data;
    if (!data || typeof data !== "object") return;
    if (typeof data.type !== "string" || data.type.indexOf("expnote-demo:") !== 0) return;
    stages.forEach(function (stage) {
      var frame = stage.querySelector("iframe");
      if (stage.__expnoteDemo && (!frame || frame.contentWindow === event.source)) {
        stage.__expnoteDemo.onMessage(data);
      }
    });
  });
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init, { once: true });
  } else {
    init();
  }
})();
