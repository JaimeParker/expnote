/* Read-only demo shim: loaded before both real UIs (research and runs).
   Serves API responses from ../snapshot.json (next to demo-shim.js),
   implements search/filtering client-side, blocks writes with a 403
   plus a toast, rewrites media URLs to local files, and syncs theme /
   navigation with the documentation host when embedded (?embed=1). */
(function () {
  "use strict";
  if (window.__expnoteDemoShim) return;
  window.__expnoteDemoShim = true;
  window.__EXPNOTE_DEMO__ = true;

  var origFetch = window.fetch.bind(window);
  var pathNow = window.location.pathname || "";
  var app = /\/runs(\/|$)/.test(pathNow) ? "runs" : "research";
  var BASE = "/api/research/projects/ppo";
  var params0 = new URLSearchParams(window.location.search);
  var embedded = params0.get("embed") === "1";
  function validLang(v) { return (v === "en" || v === "zh" || v === "mixed") ? v : null; }
  function currentLang() {
    try {
      if (globalThis.ExpnoteI18n && typeof globalThis.ExpnoteI18n.getLang === "function") {
        return validLang(globalThis.ExpnoteI18n.getLang()) || validLang(params0.get("lang")) || "mixed";
      }
    } catch (e) { /* fall through */ }
    return validLang(params0.get("lang")) || "mixed";
  }
  function demoT(key, fallback) {
    try {
      if (globalThis.ExpnoteI18n && typeof globalThis.ExpnoteI18n.t === "function") {
        var v = globalThis.ExpnoteI18n.t(key);
        if (v && v !== key) return v;
      }
    } catch (e) { /* fall through */ }
    return fallback;
  }
  function postLang() {
    if (window.parent && window.parent !== window) {
      window.parent.postMessage(
        { type: "expnote-demo:langchange", app: app, lang: currentLang(), hash: window.location.hash }, "*");
    }
  }
  var i18nHooked = false;
  function hookI18n() {
    if (i18nHooked) return;
    try {
      if (globalThis.ExpnoteI18n && typeof globalThis.ExpnoteI18n.onLangChange === "function") {
        globalThis.ExpnoteI18n.onLangChange(function () { postLang(); });
        i18nHooked = true;
      }
    } catch (e) { /* retry on later ticks */ }
  }
  window.addEventListener("expnote:langchange", postLang);

  var RUNS_DARK_CSS = [
    'html[data-expnote-demo-theme="dark"]{color-scheme:dark;--ink:#e4e9ee;--muted:#a3adb8;--subtle:#7d8898;--line:rgba(255,255,255,.14);--line-strong:rgba(255,255,255,.22);--panel:rgba(34,40,50,.82);--panel-strong:rgba(34,40,50,.96);--accent:#8fb4f8;--accent-soft:#14243f;}',
    'html[data-expnote-demo-theme="dark"] body{background:linear-gradient(135deg,#151a21,#1b2029 55%,#17211f);}',
    'html[data-expnote-demo-theme="dark"] aside{background:rgba(27,32,41,.72);}',
    'html[data-expnote-demo-theme="dark"] .hero{background:linear-gradient(135deg,rgba(34,40,50,.95),rgba(27,32,41,.85));}',
    'html[data-expnote-demo-theme="dark"] input,html[data-expnote-demo-theme="dark"] select,html[data-expnote-demo-theme="dark"] textarea{background:rgba(34,40,50,.9);color:var(--ink);}',
    'html[data-expnote-demo-theme="dark"] .nav-item,html[data-expnote-demo-theme="dark"] .top-button{color:#cbd5e1;}',
  ].join("\n");
  var EMBED_CSS = [
    'html[data-expnote-embed="1"]{scrollbar-width:thin;}',
    'html[data-expnote-embed="1"] body{min-height:0;}',
    "#expnote-demo-toast{position:fixed;left:50%;bottom:18px;transform:translate(-50%,8px);z-index:9999;max-width:min(92vw,34rem);padding:.55rem 1rem;border-radius:999px;background:#16202a;color:#f2f6f9;font:500 13px/1.45 system-ui,sans-serif;box-shadow:0 10px 28px rgba(15,23,32,.28);opacity:0;pointer-events:none;transition:opacity .18s ease,transform .18s ease;text-align:center;}",
    "#expnote-demo-toast.is-visible{opacity:1;transform:translate(-50%,0);}",
  ].join("\n");

  var themeStyle = null;
  var forcedTheme = null;
  var applyingTheme = false;
  function ensureStyle(id, css) {
    var el = document.getElementById(id);
    if (!el) {
      el = document.createElement("style");
      el.id = id;
      (document.head || document.documentElement).appendChild(el);
    }
    if (el.textContent !== css) el.textContent = css;
    return el;
  }
  function applyTheme(theme) {
    var t = theme === "dark" ? "dark" : "light";
    forcedTheme = t;
    var root = document.documentElement;
    applyingTheme = true;
    root.setAttribute("data-expnote-demo-theme", t);
    if (app === "research") root.setAttribute("data-theme", t);
    else root.style.colorScheme = t;
    applyingTheme = false;
    if (app === "runs") {
      themeStyle = ensureStyle("expnote-demo-runs-theme", t === "dark" ? RUNS_DARK_CSS : "");
    }
  }
  if (embedded) {
    document.documentElement.setAttribute("data-expnote-embed", "1");
    ensureStyle("expnote-demo-embed-css", EMBED_CSS);
  } else {
    ensureStyle("expnote-demo-embed-css", EMBED_CSS);
  }
  if (app === "research" && typeof MutationObserver === "function") {
    new MutationObserver(function () {
      if (forcedTheme && !applyingTheme &&
          document.documentElement.getAttribute("data-theme") !== forcedTheme) {
        applyTheme(forcedTheme);
      }
    }).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  }
  if (params0.get("theme") === "dark" || params0.get("theme") === "light") {
    applyTheme(params0.get("theme"));
  }
  window.addEventListener("message", function (event) {
    var d = event.data;
    if (!d || typeof d !== "object") return;
    if (d.type === "expnote-demo:theme") applyTheme(d.theme);
    else if (d.type === "expnote-demo:navigate" && d.app === app && typeof d.hash === "string") {
      if (window.location.hash !== d.hash) window.location.hash = d.hash;
    }
  });
  window.addEventListener("hashchange", function () {
    if (window.parent && window.parent !== window) {
      window.parent.postMessage(
        { type: "expnote-demo:navigate", app: app, hash: window.location.hash, lang: currentLang() }, "*");
    }
  });
  function postReady() {
    hookI18n();
    if (window.parent && window.parent !== window) {
      window.parent.postMessage(
        { type: "expnote-demo:ready", app: app, hash: window.location.hash, lang: currentLang() }, "*");
    }
  }

  var scriptEl = document.currentScript;
  var snapshotUrl = scriptEl && scriptEl.src
    ? new URL("snapshot.json", scriptEl.src)
    : new URL("../snapshot.json", window.location.href);
  var routes = null;
  var byPath = new Map();
  var snapPromise = null;
  var layoutSettings = null;
  function loadSnapshot() {
    if (!snapPromise) {
      snapPromise = origFetch(snapshotUrl.toString())
        .then(function (r) { return r.json(); })
        .then(function (data) {
          routes = (data && data.routes) || {};
          Object.keys(routes).forEach(function (key) {
            var p = key.split("?")[0];
            if (!byPath.has(p)) byPath.set(p, []);
            byPath.get(p).push(key);
          });
          return data;
        })
        .catch(function () { routes = {}; return {}; });
    }
    return snapPromise;
  }
  function keyOf(u, path) {
    var entries = Array.prototype.slice.call(u.searchParams.entries())
      .sort(function (a, b) { return a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : a[1] < b[1] ? -1 : a[1] > b[1] ? 1 : 0; });
    var qs = new URLSearchParams(entries).toString();
    return qs ? path + "?" + qs : path;
  }
  function matchBody(u, path) {
    if (!routes) return null;
    var exact = routes[keyOf(u, path)];
    if (exact) return exact.body;
    var candidates = byPath.get(path) || [];
    var best = null;
    var bestScore = -Infinity;
    candidates.forEach(function (key) {
      var cand = new URLSearchParams(key.split("?")[1] || "");
      var score = 0;
      var subset = true;
      cand.forEach(function (value, name) {
        if (u.searchParams.get(name) === value) score += 2;
        else { subset = false; score -= 3; }
      });
      var candExact = routes[key];
      var size = Array.prototype.slice.call(cand.entries()).length;
      if (subset) score += 5;
      score -= size * 0.01;
      if (score > bestScore) { bestScore = score; best = candExact ? candExact.body : null; }
    });
    return best;
  }
  function jsonResponse(status, obj) {
    return new Response(JSON.stringify(obj), {
      status: status,
      headers: { "Content-Type": "application/json" },
    });
  }
  function clone(obj) { return JSON.parse(JSON.stringify(obj)); }

  var toastEl = null;
  var toastTimer = null;
  function toast(message) {
    if (!document.body) {
      document.addEventListener("DOMContentLoaded", function () { toast(message); }, { once: true });
      return;
    }
    if (!toastEl) {
      toastEl = document.createElement("div");
      toastEl.id = "expnote-demo-toast";
      toastEl.setAttribute("role", "status");
      document.body.appendChild(toastEl);
    }
    toastEl.textContent = message;
    toastEl.classList.add("is-visible");
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { toastEl.classList.remove("is-visible"); }, 4500);
  }

  function stripHtml(html) {
    if (!html) return "";
    var div = document.createElement("div");
    div.innerHTML = String(html);
    return div.textContent || "";
  }
  function termsOf(q) {
    return String(q || "").toLowerCase().split(/\s+/).filter(Boolean);
  }
  function excerptAround(text, terms) {
    var lower = text.toLowerCase();
    for (var i = 0; i < terms.length; i++) {
      var at = lower.indexOf(terms[i]);
      if (at >= 0) {
        var start = Math.max(0, at - 60);
        var end = Math.min(text.length, at + terms[i].length + 120);
        return (start > 0 ? "..." : "") + text.slice(start, end) + (end < text.length ? "..." : "");
      }
    }
    return text.slice(0, 180);
  }

  var corpus = null;
  function buildCorpus() {
    if (corpus || !routes) return corpus || [];
    corpus = [];
    Object.keys(routes).forEach(function (key) {
      var path = key.split("?")[0];
      var body = routes[key].body;
      var data = body && body.data;
      if (!data) return;
      if (path.indexOf(BASE + "/note/") === 0 && data.note) {
        var n = data.note;
        corpus.push({
          stem: n.stem, path: n.path || "", type: n.type || "",
          entityId: n.entityId || "", status: n.status || "",
          text: stripHtml(data.html || "") + " " + (n.title || ""),
        });
      }
    });
    function addList(routePath, kind, toItem) {
      var entry = routes[routePath];
      if (!entry || !entry.body || !entry.body.data) return;
      var items = entry.body.data[kind] || [];
      items.forEach(function (item) { corpus.push(toItem(item)); });
    }
    addList(BASE + "/plans", "plans", function (p) {
      return { stem: p.id, path: p.path || "", type: "plan", entityId: p.id,
        status: p.status || "", href: "#/p/ppo/plan/" + encodeURIComponent(p.id),
        text: String(p.title || "") };
    });
    addList(BASE + "/decisions", "decisions", function (d) {
      return { stem: d.id, path: d.path || "", type: "decision", entityId: d.id,
        status: d.status || "", href: "#/p/ppo/decision/" + encodeURIComponent(d.id),
        text: String(d.title || "") };
    });
    addList(BASE + "/ev", "ev", function (e) {
      return { stem: e.stem, path: e.path || "", type: "evidence", entityId: e.plan || "",
        status: e.status || "", href: "#/p/ppo/ev/" + encodeURIComponent(e.stem),
        text: String(e.stem || "") };
    });
    return corpus;
  }

  function researchSearch(u) {
    var q = u.searchParams.get("q") || "";
    var type = (u.searchParams.get("type") || "").toLowerCase();
    var plan = (u.searchParams.get("plan") || "").toLowerCase();
    var status = (u.searchParams.get("status") || "").toLowerCase();
    var terms = termsOf(q);
    var hits = [];
    if (terms.length) {
      buildCorpus().forEach(function (item) {
        var hay = [item.stem, item.path, item.type, item.entityId, item.status, item.text]
          .join(" ").toLowerCase();
        if (!terms.every(function (t) { return hay.indexOf(t) >= 0; })) return;
        if (type && item.type.toLowerCase() !== type) return;
        if (status && item.status.toLowerCase() !== status) return;
        if (plan && [item.stem, item.path, item.entityId].join(" ").toLowerCase().indexOf(plan) < 0) return;
        var score = 0;
        terms.forEach(function (t) {
          if (item.stem.toLowerCase().indexOf(t) >= 0) score += 5;
          if (String(item.entityId).toLowerCase().indexOf(t) >= 0) score += 5;
          if (item.text.toLowerCase().indexOf(t) >= 0) score += 1;
        });
        var hit = {
          stem: item.stem, path: item.path, type: item.type,
          entityId: item.entityId || undefined, status: item.status || undefined,
          text: excerptAround(item.text, terms), line: 1,
        };
        if (item.href) hit.href = item.href;
        hits.push({ score: score, hit: hit });
      });
    }
    hits.sort(function (a, b) {
      return b.score - a.score || a.hit.stem.localeCompare(b.hit.stem);
    });
    var out = hits.map(function (entry) { return entry.hit; });
    return {
      ok: true, schemaVersion: 1, command: "search",
      data: { matchMode: "substring", hits: out },
      warnings: [],
      meta: { total: out.length, nextCursor: null, project: "ppo" },
    };
  }

  function discussionFind(u, path) {
    var m = path.match(/^\/api\/research\/projects\/ppo\/discussions\/topics\/([^/]+)\/find$/);
    if (!m) return null;
    var terms = termsOf(u.searchParams.get("q") || "");
    var docs = [];
    Object.keys(routes || {}).forEach(function (key) {
      if (key.split("?")[0].indexOf(BASE + "/discussions/docs/") !== 0) return;
      if (key.indexOf("?") >= 0) return;
      var data = routes[key].body && routes[key].body.data;
      if (!data || !data.doc_id) return;
      docs.push({
        docId: data.doc_id, fileKey: data.file_key || "",
        versionSeq: data.current_version_seq || data.versionSeq || 1,
        text: stripHtml(data.html || data.text || ""),
      });
    });
    var mapEntry = matchBody(new URL(BASE + "/discussions/topics/" + m[1], "http://x"), BASE + "/discussions/topics/" + decodeURIComponent(m[1]));
    var fileKeys = {};
    if (mapEntry && mapEntry.data && mapEntry.data.docs) {
      mapEntry.data.docs.forEach(function (d) { fileKeys[d.doc_id] = d.file_key || ""; });
    }
    var hits = [];
    docs.forEach(function (doc) {
      var hay = doc.text.toLowerCase();
      if (!terms.length || !terms.every(function (t) { return hay.indexOf(t) >= 0; })) return;
      hits.push({
        type: "report-section",
        excerpt: excerptAround(doc.text, terms),
        path: doc.fileKey || fileKeys[doc.docId] || "",
        docId: doc.docId, versionSeq: doc.versionSeq, sectionPath: [],
      });
    });
    return {
      ok: true, schemaVersion: 1, command: "discussion find",
      data: { hits: hits }, warnings: [], meta: { project: "ppo" },
    };
  }

  function filterRuns(u) {
    var baseList = matchBody(new URL("/api/runs", "http://x"), "/api/runs") || [];
    var q = (u.searchParams.get("q") || "").toLowerCase();
    return baseList.filter(function (run) {
      if (u.searchParams.get("moc_id") && run.moc_id !== u.searchParams.get("moc_id")) return false;
      if (u.searchParams.get("topic_id") && run.topic_id !== u.searchParams.get("topic_id")) return false;
      if (u.searchParams.get("status") && run.status !== u.searchParams.get("status")) return false;
      if (q && JSON.stringify(run).toLowerCase().indexOf(q) < 0) return false;
      return true;
    });
  }
  function filterDocs(u) {
    var baseList = matchBody(new URL("/api/docs", "http://x"), "/api/docs") || [];
    var q = (u.searchParams.get("q") || "").toLowerCase();
    return baseList.filter(function (doc) {
      if (u.searchParams.get("moc_id") && doc.moc_id !== u.searchParams.get("moc_id")) return false;
      if (q && JSON.stringify(doc).toLowerCase().indexOf(q) < 0) return false;
      return true;
    });
  }

  function requestInfo(input, init) {
    var url = "";
    var method = "GET";
    if (typeof input === "string") url = input;
    else if (input instanceof URL) url = input.toString();
    else if (input && typeof input.url === "string") { url = input.url; method = input.method || "GET"; }
    if (init && init.method) method = String(init.method).toUpperCase();
    return { url: url, method: String(method).toUpperCase(), init: init || null, input: input };
  }
  async function requestBodyText(info) {
    if (info.init && typeof info.init.body === "string") return info.init.body;
    if (info.input && typeof info.input.clone === "function") {
      try { return await info.input.clone().text(); } catch (e) { return ""; }
    }
    return "";
  }

  window.fetch = async function (input, init) {
    var info = requestInfo(input, init);
    var u;
    try { u = new URL(info.url, window.location.href); } catch (e) { return origFetch(input, init); }
    var path;
    try { path = decodeURIComponent(u.pathname); } catch (e) { path = u.pathname; }
    if (path.indexOf("/api/") !== 0) return origFetch(input, init);
    var method = info.method;
    if (method !== "GET" && method !== "HEAD") {
      if (path === "/api/research/layout" && method === "POST") {
        await loadSnapshot();
        var draft = {};
        try { draft = JSON.parse(await requestBodyText(info) || "{}"); } catch (e) { draft = {}; }
        var layoutBody = clone(matchBody(new URL("/api/research/layout", "http://x"), "/api/research/layout") ||
          { ok: true, data: { defaults: {}, settings: {} } });
        var current = layoutSettings || layoutBody.data.settings || {};
        layoutSettings = Object.assign({}, current, draft);
        if (draft.theme === "dark" || draft.theme === "light") forcedTheme = draft.theme;
        else if (draft.theme === "system") forcedTheme = null;
        layoutBody.data = layoutBody.data || {};
        layoutBody.data.settings = clone(layoutSettings);
        layoutBody.ok = true;
        return jsonResponse(200, layoutBody);
      }
      await loadSnapshot();
      toast(demoT("demo.readonly.toast", "Read-only demo preview \u2014 run `expnote web --demo` locally for full editing."));
      if (path.indexOf("/api/research/") === 0) {
        return jsonResponse(403, {
          ok: false,
          error: {
            code: "READ_ONLY_DEMO",
            message: demoT("demo.readonly.message", "This online demo is read-only."),
            remediation: demoT("demo.readonly.remediation", "Run `expnote web --demo` locally for full editing."),
          },
        });
      }
      return jsonResponse(403, { detail: demoT("demo.readonly.toast", "Read-only demo: run `expnote web --demo` locally for full editing.") });
    }
    await loadSnapshot();
    if (path === "/api/research/layout" && method === "GET" && layoutSettings) {
      var body0 = clone(matchBody(u, path) || { ok: true, data: { defaults: {}, settings: {} } });
      body0.data = body0.data || {};
      body0.data.settings = clone(layoutSettings);
      return jsonResponse(200, body0);
    }
    var found = null;
    if (path === BASE + "/search") found = researchSearch(u);
    else if (path.indexOf("/discussions/topics/") > 0 && /\/find$/.test(path)) found = discussionFind(u, path);
    else if (path === "/api/runs") found = filterRuns(u);
    else if (path === "/api/docs") found = filterDocs(u);
    if (found !== null) return jsonResponse(200, found);
    var body = matchBody(u, path);
    if (body !== null && body !== undefined) return jsonResponse(200, body);
    if (path.indexOf("/api/research/") === 0) {
      return jsonResponse(404, {
        ok: false,
        error: { code: "NOT_FOUND", message: demoT("demo.notFound.message", "Not part of the demo snapshot."), remediation: demoT("demo.notFound.remediation", "Run `expnote web --demo` locally to browse live routes.") },
      });
    }
    return jsonResponse(404, { detail: demoT("demo.notFound.message", "Not part of the demo snapshot.") });
  };

  var RESEARCH_IMG = /^\/api\/research\/projects\/[^\/]+\/(?:image|attachment)\/(.+)$/;
  var DOC_ASSET = /^\/api\/docs\/([^\/]+)\/assets\/(.+)$/;
  function rewriteUrl(value) {
    if (typeof value !== "string") return value;
    var m = value.match(RESEARCH_IMG);
    if (m) {
      var name = m[1];
      try { name = decodeURIComponent(name); } catch (e) { /* keep raw */ }
      name = name.split("/").pop();
      return (app === "runs" ? "../research/media/" : "./media/") + name;
    }
    m = value.match(DOC_ASSET);
    if (m) return "../assets/docs/" + m[1] + "/" + m[2];
    return value;
  }
  try {
    var htmlDesc = Object.getOwnPropertyDescriptor(Element.prototype, "innerHTML");
    if (htmlDesc && typeof htmlDesc.set === "function") {
      Object.defineProperty(Element.prototype, "innerHTML", {
        configurable: true,
        enumerable: htmlDesc.enumerable,
        get: htmlDesc.get,
        set: function (value) {
          if (typeof value === "string" && value.indexOf("/api/") >= 0) {
            value = value
              .replace(/\/api\/research\/projects\/[^/\s"']+\/(?:image|attachment)\/([^\s"'?#]+)/g,
                function (_m, name) {
                  var base2 = name.split("/").pop();
                  return (app === "runs" ? "../research/media/" : "./media/") + base2;
                })
              .replace(/\/api\/docs\/([^/\s"']+)\/assets\/([^\s"'?#]+)/g, "../assets/docs/$1/$2");
          }
          return htmlDesc.set.call(this, value);
        },
      });
    }
  } catch (e) { /* innerHTML patch is best-effort; MutationObserver covers it */ }
  if (typeof Element !== "undefined" && Element.prototype.setAttribute) {
    var origSet = Element.prototype.setAttribute;
    Element.prototype.setAttribute = function (name, value) {
      if ((name === "src" || name === "href") && typeof value === "string") {
        value = rewriteUrl(value);
      }
      return origSet.call(this, name, value);
    };
  }
  function patchProperty(proto, prop) {
    if (!proto) return;
    var desc = Object.getOwnPropertyDescriptor(proto, prop);
    if (!desc || typeof desc.set !== "function") return;
    Object.defineProperty(proto, prop, {
      configurable: true,
      enumerable: desc.enumerable,
      get: desc.get,
      set: function (value) { return desc.set.call(this, rewriteUrl(String(value))); },
    });
  }
  try { patchProperty(window.HTMLImageElement && HTMLImageElement.prototype, "src"); } catch (e) { /* noop */ }
  try { patchProperty(window.HTMLAnchorElement && HTMLAnchorElement.prototype, "href"); } catch (e) { /* noop */ }

  function rewriteNode(node) {
    if (!node || node.nodeType !== 1) return;
    var nodes = [];
    if (node.tagName === "IMG" || node.tagName === "A") nodes.push(node);
    if (node.querySelectorAll) {
      node.querySelectorAll("img[src], a[href]").forEach(function (el) { nodes.push(el); });
    }
    nodes.forEach(function (el) {
      if (el.tagName === "A") preserveEmbedParams(el);
      ["src", "href"].forEach(function (attr) {
        var current = el.getAttribute(attr);
        if (current) {
          var next = rewriteUrl(current);
          if (next !== current && typeof Element !== "undefined") {
            Element.prototype.setAttribute.call(el, attr, next);
          }
        }
      });
    });
  }
  if (typeof MutationObserver === "function") {
    var mo = new MutationObserver(function (mutations) {
      mutations.forEach(function (mutation) {
        if (mutation.type === "attributes") rewriteNode(mutation.target);
        (mutation.addedNodes || []).forEach(function (n) { rewriteNode(n); });
      });
    });
    mo.observe(document.documentElement, {
      childList: true, subtree: true, attributes: true, attributeFilter: ["src", "href"],
    });
  }
  function preserveEmbedParams(link) {
    if (!link) return;
    var href = link.getAttribute("href");
    if (!href || href.indexOf("../") !== 0) return;
    try {
      var target = new URL(href, window.location.href);
      if (embedded) target.searchParams.set("embed", "1");
      if (forcedTheme) target.searchParams.set("theme", forcedTheme);
      var lang = currentLang();
      if (lang && target.pathname.indexOf("/api/") < 0) target.searchParams.set("lang", lang);
      link.setAttribute("href", target.toString());
    } catch (e) { /* keep original href */ }
  }
  document.addEventListener("DOMContentLoaded", function () {
    hookI18n();
    [0, 300, 1000, 2500].forEach(function (ms) { setTimeout(hookI18n, ms); });
    rewriteNode(document.body || document.documentElement);
    document.querySelectorAll('a[href^="../runs/"], a[href^="../research/"]').forEach(preserveEmbedParams);
  });

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", postReady, { once: true });
  } else {
    postReady();
  }
  window.addEventListener("load", postReady);
})();
