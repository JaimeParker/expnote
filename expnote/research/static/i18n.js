/* Shared zero-bundler i18n runtime for expnote Web UI (/ and /research/).
 * Must remain a valid classic script (no top-level export syntax) with zero
 * DOM, storage, or fetch side effects at load time.
 */
(function () {
  "use strict";

  if (globalThis.ExpnoteI18n && globalThis.ExpnoteI18n.__version === 1) {
    return;
  }

  const STORAGE_KEY = "expnote.lang";
  const VALID_LANGS = new Set(["en", "zh", "mixed"]);
  const LANGUAGES = Object.freeze([
    Object.freeze({ id: "en", label: "English", htmlLang: "en" }),
    Object.freeze({ id: "zh", label: "简体中文", htmlLang: "zh-CN" }),
    Object.freeze({ id: "mixed", label: "中英混杂 · Mixed", htmlLang: "en" }),
  ]);
  const HTML_LANG = { en: "en", zh: "zh-CN", mixed: "en" };

  const DOMAIN_PREFIXES = Object.freeze({
    common: Object.freeze(["common.", "enum.", "error.", "demo."]),
    core: Object.freeze(["core."]),
    methodology: Object.freeze(["meth."]),
    discussions: Object.freeze(["disc.", "ann."]),
    runs: Object.freeze(["runs."]),
  });

  const ALLOWED_BIND_TARGETS = new Set([
    "text",
    "placeholder",
    "title",
    "aria-label",
    "value",
  ]);
  const ALLOWED_DOM_ATTRS = new Set([
    "title",
    "aria-label",
    "placeholder",
    "alt",
    "aria-description",
  ]);

  const catalogs = { en: Object.create(null), zh: Object.create(null), mixed: Object.create(null) };
  const registered = new Set();
  const domainKeys = {
    common: { en: Object.create(null), zh: Object.create(null), mixed: Object.create(null) },
    core: { en: Object.create(null), zh: Object.create(null), mixed: Object.create(null) },
    methodology: { en: Object.create(null), zh: Object.create(null), mixed: Object.create(null) },
    discussions: { en: Object.create(null), zh: Object.create(null), mixed: Object.create(null) },
    runs: { en: Object.create(null), zh: Object.create(null), mixed: Object.create(null) },
  };

  let currentLang = "mixed";
  let useStorageOpt = true;
  let syncUrlOpt = true;
  let pinnedByUrl = false;
  let initialized = false;
  let windowBound = null;

  const listeners = new Set();
  const bindings = [];
  const pluralRulesCache = Object.create(null);

  function normalizeLang(value) {
    if (typeof value !== "string") return null;
    const trimmed = value.trim().toLowerCase();
    return VALID_LANGS.has(trimmed) ? trimmed : null;
  }

  function hasKeyPrefix(domain, key) {
    const prefixes = DOMAIN_PREFIXES[domain];
    if (!prefixes) return false;
    for (let i = 0; i < prefixes.length; i += 1) {
      if (key.startsWith(prefixes[i])) return true;
    }
    return false;
  }

  function validateEntry(key, value) {
    if (typeof value === "string") return;
    if (value && typeof value === "object" && !Array.isArray(value)) {
      if (typeof value.other !== "string") {
        throw new Error(`ExpnoteI18n: plural entry "${key}" must provide string "other"`);
      }
      for (const k of Object.keys(value)) {
        if (typeof value[k] !== "string") {
          throw new Error(`ExpnoteI18n: plural entry "${key}.${k}" must be a string`);
        }
      }
      return;
    }
    throw new Error(`ExpnoteI18n: entry "${key}" must be a string or plural record`);
  }

  function register(domain, locale, entries) {
    if (!Object.prototype.hasOwnProperty.call(DOMAIN_PREFIXES, domain)) {
      throw new Error(`ExpnoteI18n: unknown domain "${domain}"`);
    }
    const loc = normalizeLang(locale);
    if (!loc) {
      throw new Error(`ExpnoteI18n: unknown locale "${locale}"`);
    }
    const token = `${domain}:${loc}`;
    if (registered.has(token)) {
      throw new Error(`ExpnoteI18n: duplicate registration for ${token}`);
    }
    if (!entries || typeof entries !== "object" || Array.isArray(entries)) {
      throw new Error(`ExpnoteI18n: entries for ${token} must be a plain object`);
    }
    const keys = Object.keys(entries);
    for (let i = 0; i < keys.length; i += 1) {
      const key = keys[i];
      if (!hasKeyPrefix(domain, key)) {
        throw new Error(
          `ExpnoteI18n: key "${key}" is outside allowed prefixes for domain "${domain}"`
        );
      }
      validateEntry(key, entries[key]);
    }
    registered.add(token);
    const target = catalogs[loc];
    const domainTarget = domainKeys[domain][loc];
    for (let i = 0; i < keys.length; i += 1) {
      const key = keys[i];
      target[key] = entries[key];
      domainTarget[key] = entries[key];
    }
  }

  function readUrlLang() {
    try {
      const search = globalThis.window?.location?.search ?? globalThis.location?.search ?? "";
      if (!search) return null;
      const params = new URLSearchParams(search);
      return normalizeLang(params.get("lang"));
    } catch {
      return null;
    }
  }

  function readStorageLang() {
    if (!useStorageOpt) return null;
    try {
      const storage = globalThis.window?.localStorage ?? globalThis.localStorage;
      if (!storage || typeof storage.getItem !== "function") return null;
      return normalizeLang(storage.getItem(STORAGE_KEY));
    } catch {
      return null;
    }
  }

  function writeStorageLang(lang) {
    if (!useStorageOpt) return;
    try {
      const storage = globalThis.window?.localStorage ?? globalThis.localStorage;
      if (!storage || typeof storage.setItem !== "function") return;
      storage.setItem(STORAGE_KEY, lang);
    } catch {
      /* ignore restricted storage */
    }
  }

  function writeUrlLang(lang) {
    if (!syncUrlOpt) return;
    try {
      const win = globalThis.window;
      if (!win || !win.history || typeof win.history.replaceState !== "function") return;
      const loc = win.location;
      if (!loc) return;
      const pathname = typeof loc.pathname === "string" ? loc.pathname : "";
      const hash = typeof loc.hash === "string" ? loc.hash : "";
      const params = new URLSearchParams(typeof loc.search === "string" ? loc.search : "");
      params.set("lang", lang);
      const qs = params.toString();
      const nextUrl = `${pathname}${qs ? `?${qs}` : ""}${hash}`;
      win.history.replaceState(win.history.state ?? null, "", nextUrl);
    } catch {
      /* ignore restricted history */
    }
  }

  function syncDocumentLang(lang) {
    try {
      const doc = globalThis.document;
      const el = doc?.documentElement;
      if (!el) return;
      const htmlLang = HTML_LANG[lang] || "en";
      if (typeof el.setAttribute === "function") {
        el.setAttribute("lang", htmlLang);
        el.setAttribute("data-lang", lang);
      }
      if ("lang" in el) {
        try {
          el.lang = htmlLang;
        } catch {
          /* readonly in shim */
        }
      }
      if (el.dataset) {
        el.dataset.lang = lang;
      }
      const selector = typeof doc.getElementById === "function" ? doc.getElementById("langSwitch") : null;
      if (selector && selector.value !== lang) {
        selector.value = lang;
      }
    } catch {
      /* ignore missing DOM */
    }
  }

  function getPluralRule(lang) {
    const htmlLang = HTML_LANG[lang] || "en";
    if (!pluralRulesCache[htmlLang]) {
      try {
        pluralRulesCache[htmlLang] =
          typeof Intl !== "undefined" && typeof Intl.PluralRules === "function"
            ? new Intl.PluralRules(htmlLang)
            : null;
      } catch {
        pluralRulesCache[htmlLang] = null;
      }
    }
    return pluralRulesCache[htmlLang];
  }

  function resolveRawEntry(key, lang) {
    if (lang === "mixed") {
      if (Object.prototype.hasOwnProperty.call(catalogs.mixed, key)) {
        return catalogs.mixed[key];
      }
      if (Object.prototype.hasOwnProperty.call(catalogs.en, key)) {
        return catalogs.en[key];
      }
      return undefined;
    }
    const table = catalogs[lang];
    if (table && Object.prototype.hasOwnProperty.call(table, key)) {
      return table[key];
    }
    if (Object.prototype.hasOwnProperty.call(catalogs.en, key)) {
      return catalogs.en[key];
    }
    return undefined;
  }

  function selectTemplate(entry, params, lang) {
    if (typeof entry === "string") return entry;
    const count = Number(params && params.count !== undefined ? params.count : 0);
    const pr = getPluralRule(lang);
    const cat = pr ? pr.select(Number.isFinite(count) ? count : 0) : count === 1 ? "one" : "other";
    if (Object.prototype.hasOwnProperty.call(entry, cat)) return entry[cat];
    if (Object.prototype.hasOwnProperty.call(entry, "other")) return entry.other;
    const first = Object.keys(entry)[0];
    return first ? entry[first] : "";
  }

  function has(key, opts) {
    const lang = normalizeLang(opts?.lang) || currentLang;
    if (lang === "mixed") {
      return (
        Object.prototype.hasOwnProperty.call(catalogs.mixed, key) ||
        Object.prototype.hasOwnProperty.call(catalogs.en, key)
      );
    }
    const table = catalogs[lang];
    return Boolean(table && Object.prototype.hasOwnProperty.call(table, key));
  }

  function t(key, params, opts) {
    const lang = normalizeLang(opts?.lang) || currentLang;
    const entry = resolveRawEntry(key, lang);
    if (entry === undefined) return String(key);
    const tpl = selectTemplate(entry, params, lang);
    if (!params || typeof params !== "object") return tpl;
    return tpl.replace(/\{([A-Za-z0-9_.-]+)\}/g, (match, name) => {
      if (!Object.prototype.hasOwnProperty.call(params, name)) return match;
      const val = params[name];
      return val === undefined || val === null ? "" : String(val);
    });
  }

  function tEnum(domain, value, opts) {
    if (value === undefined || value === null || value === "") return "";
    const raw = String(value);
    const key = `enum.${domain}.${raw}`;
    if (has(key, opts) || has(key, { lang: "en" })) {
      return t(key, undefined, opts);
    }
    return raw;
  }

  function parts(key, params, opts) {
    const lang = normalizeLang(opts?.lang) || currentLang;
    const entry = resolveRawEntry(key, lang);
    const tpl = entry === undefined ? String(key) : selectTemplate(entry, params, lang);
    const out = [];
    const re = /\{([A-Za-z0-9_.-]+)\}/g;
    let last = 0;
    let m;
    while ((m = re.exec(tpl)) !== null) {
      if (m.index > last) out.push(tpl.slice(last, m.index));
      const name = m[1];
      if (params && Object.prototype.hasOwnProperty.call(params, name)) {
        const val = params[name];
        if (val !== undefined && val !== null) out.push(val);
      } else {
        out.push(m[0]);
      }
      last = m.index + m[0].length;
    }
    if (last < tpl.length) out.push(tpl.slice(last));
    return out;
  }

  function isConnectedNode(node) {
    if (!node) return false;
    if (typeof node.isConnected === "boolean") return node.isConnected;
    const doc = globalThis.document;
    if (!doc) return true;
    const body = doc.body;
    const root = doc.documentElement;
    if (root && typeof root.contains === "function" && root.contains(node)) return true;
    if (body && typeof body.contains === "function" && body.contains(node)) return true;
    // In shims where top-level elements are not mounted under body, check parent chain.
    let cur = node;
    while (cur && cur.parent) cur = cur.parent;
    return cur === root || cur === body || cur === node;
  }

  function isWithinRoot(node, root) {
    if (!root || root === globalThis.document) return true;
    if (node === root) return true;
    if (typeof root.contains === "function") return root.contains(node);
    return true;
  }

  function writeNodeTarget(node, target, value) {
    const text = value === undefined || value === null ? "" : String(value);
    if (target === "text") {
      node.textContent = text;
    } else if (target === "value") {
      node.value = text;
    } else {
      if (typeof node.setAttribute === "function") {
        node.setAttribute(target, text);
      }
      if (target === "placeholder" || target === "title") {
        try {
          node[target] = text;
        } catch {
          /* ignore */
        }
      }
    }
  }

  function bind(node, target, read) {
    if (!node) return node;
    if (!ALLOWED_BIND_TARGETS.has(target)) {
      throw new Error(`ExpnoteI18n: unsupported bind target "${target}"`);
    }
    if (typeof read !== "function") {
      throw new Error("ExpnoteI18n: bind requires a reader function");
    }
    const rec = { node, target, read };
    bindings.push(rec);
    writeNodeTarget(node, target, read(api));
    return node;
  }

  function applyElementAttrs(el) {
    if (!el || typeof el.getAttribute !== "function") return;
    const textKey = el.getAttribute("data-i18n");
    if (textKey) {
      el.textContent = t(textKey);
    }
    const phKey = el.getAttribute("data-i18n-ph");
    if (phKey) {
      writeNodeTarget(el, "placeholder", t(phKey));
    }
    const attrSpec = el.getAttribute("data-i18n-attr");
    if (attrSpec) {
      const pairs = attrSpec.split(",");
      for (let i = 0; i < pairs.length; i += 1) {
        const piece = pairs[i].trim();
        if (!piece) continue;
        const colon = piece.indexOf(":");
        if (colon <= 0) continue;
        const attr = piece.slice(0, colon).trim();
        const key = piece.slice(colon + 1).trim();
        if (key && ALLOWED_DOM_ATTRS.has(attr)) {
          writeNodeTarget(el, attr, t(key));
        }
      }
    }
  }

  function collectElements(root) {
    const seen = new Set();
    const list = [];
    if (!root) return list;
    const isDoc = root === globalThis.document;
    const start = isDoc ? root.documentElement || root.body : root;
    if (!start) return list;
    if (typeof start.getAttribute === "function") {
      seen.add(start);
      list.push(start);
    }
    if (typeof start.querySelectorAll === "function") {
      const selectors = ["[data-i18n]", "[data-i18n-ph]", "[data-i18n-attr]"];
      for (let s = 0; s < selectors.length; s += 1) {
        let found = [];
        try {
          found = start.querySelectorAll(selectors[s]) || [];
        } catch {
          found = [];
        }
        for (let i = 0; i < found.length; i += 1) {
          if (!seen.has(found[i])) {
            seen.add(found[i]);
            list.push(found[i]);
          }
        }
      }
    } else if (typeof start.query === "function") {
      const found = start.query(
        (e) =>
          typeof e.getAttribute === "function" &&
          (e.getAttribute("data-i18n") ||
            e.getAttribute("data-i18n-ph") ||
            e.getAttribute("data-i18n-attr"))
      );
      for (let i = 0; i < found.length; i += 1) {
        if (!seen.has(found[i])) {
          seen.add(found[i]);
          list.push(found[i]);
        }
      }
    }
    return list;
  }

  function applyDom(root) {
    const targetRoot = root || globalThis.document || null;
    if (targetRoot) {
      const elements = collectElements(targetRoot);
      for (let i = 0; i < elements.length; i += 1) {
        applyElementAttrs(elements[i]);
      }
    }
    const isDocUpdate = !root || root === globalThis.document;
    for (let i = bindings.length - 1; i >= 0; i -= 1) {
      const rec = bindings[i];
      if (isDocUpdate && !isConnectedNode(rec.node)) {
        bindings.splice(i, 1);
        continue;
      }
      if (isWithinRoot(rec.node, targetRoot)) {
        writeNodeTarget(rec.node, rec.target, rec.read(api));
      }
    }
  }

  function emitChange(detail) {
    for (const fn of Array.from(listeners)) {
      try {
        fn(detail);
      } catch {
        /* keep other listeners running */
      }
    }
  }

  function setLang(locale, opts = {}) {
    const next = normalizeLang(locale);
    if (!next) return currentLang;
    const source = opts.source || "user";
    const updateUrl = opts.updateUrl !== undefined ? Boolean(opts.updateUrl) : source === "user";
    const persist = opts.persist !== undefined ? Boolean(opts.persist) : source === "user";
    const previous = currentLang;
    currentLang = next;
    if (source === "user") {
      pinnedByUrl = false;
    }
    if (persist) {
      writeStorageLang(next);
    }
    if (updateUrl) {
      writeUrlLang(next);
    }
    syncDocumentLang(next);
    applyDom(globalThis.document || null);
    if (next !== previous || opts.force) {
      emitChange({ lang: next, previous, source });
    }
    return currentLang;
  }

  function onLangChange(fn) {
    if (typeof fn !== "function") return () => {};
    listeners.add(fn);
    return () => {
      listeners.delete(fn);
    };
  }

  function handleStorageEvent(event) {
    if (!useStorageOpt || pinnedByUrl) return;
    if (event && event.key && event.key !== STORAGE_KEY) return;
    const next = normalizeLang(event ? event.newValue : readStorageLang());
    if (!next || next === currentLang) return;
    setLang(next, { source: "storage", updateUrl: false, persist: false });
  }

  function handlePopState() {
    const urlLang = readUrlLang();
    if (urlLang) {
      pinnedByUrl = true;
      if (urlLang !== currentLang) {
        setLang(urlLang, { source: "history", updateUrl: false, persist: false });
      }
      return;
    }
    pinnedByUrl = false;
    const fallback = readStorageLang() || "mixed";
    if (fallback !== currentLang) {
      setLang(fallback, { source: "history", updateUrl: false, persist: false });
    }
  }

  function init(opts = {}) {
    useStorageOpt = opts.useStorage !== undefined ? Boolean(opts.useStorage) : true;
    syncUrlOpt = opts.syncUrl !== undefined ? Boolean(opts.syncUrl) : true;
    const defaultLang = normalizeLang(opts.defaultLang) || "mixed";
    const urlLang = readUrlLang();
    if (urlLang) {
      pinnedByUrl = true;
      currentLang = urlLang;
    } else {
      pinnedByUrl = false;
      currentLang = readStorageLang() || defaultLang;
    }
    initialized = true;
    syncDocumentLang(currentLang);
    const win = globalThis.window;
    if (win && typeof win.addEventListener === "function" && windowBound !== win) {
      windowBound = win;
      win.addEventListener("storage", handleStorageEvent);
      win.addEventListener("popstate", handlePopState);
    }
    return currentLang;
  }

  function getLang() {
    return currentLang;
  }

  function formatUiText(obj, field, fallback, opts) {
    const lang = normalizeLang(opts?.lang) || currentLang;
    const rawFallback =
      fallback !== undefined
        ? fallback
        : obj && typeof obj[field] === "string"
        ? obj[field]
        : "";
    if (lang === "mixed") return rawFallback;
    const uiSpec = obj && obj.ui && obj.ui[field];
    if (uiSpec && typeof uiSpec.key === "string" && has(uiSpec.key, { lang })) {
      return t(uiSpec.key, uiSpec.params || {}, { lang });
    }
    return rawFallback;
  }

  function formatError(errOrEnvelope, opts) {
    const lang = normalizeLang(opts?.lang) || currentLang;
    const err =
      errOrEnvelope && errOrEnvelope.error && typeof errOrEnvelope.error === "object"
        ? errOrEnvelope.error
        : errOrEnvelope || {};
    const rawMessage = typeof err.message === "string" ? err.message : String(err || "");
    const rawRem = typeof err.remediation === "string" ? err.remediation : "";
    if (lang === "mixed") {
      return { message: rawMessage, remediation: rawRem };
    }
    let message = formatUiText(err, "message", rawMessage, { lang });
    if (message === rawMessage && typeof err.code === "string") {
      const codeKey = `error.${err.code}`;
      if (has(codeKey, { lang })) {
        message = t(codeKey, err.details || {}, { lang });
      }
    }
    let remediation = formatUiText(err, "remediation", rawRem, { lang });
    if (remediation === rawRem && typeof err.code === "string") {
      const remKey = `error.${err.code}.remediation`;
      if (has(remKey, { lang })) {
        remediation = t(remKey, err.details || {}, { lang });
      }
    }
    return { message, remediation };
  }

  function withLangHref(href, langOverride) {
    const lang = normalizeLang(langOverride) || (pinnedByUrl ? currentLang : readUrlLang());
    if (!lang || !href) return href;
    const hashIdx = href.indexOf("#");
    const base = hashIdx >= 0 ? href.slice(0, hashIdx) : href;
    const hash = hashIdx >= 0 ? href.slice(hashIdx) : "";
    const qIdx = base.indexOf("?");
    const path = qIdx >= 0 ? base.slice(0, qIdx) : base;
    const params = new URLSearchParams(qIdx >= 0 ? base.slice(qIdx + 1) : "");
    params.set("lang", lang);
    return `${path}?${params.toString()}${hash}`;
  }

  function _inspect() {
    return {
      initialized,
      currentLang,
      pinnedByUrl,
      domains: Object.keys(DOMAIN_PREFIXES),
      prefixes: DOMAIN_PREFIXES,
      locales: LANGUAGES.map((l) => l.id),
      registered: Array.from(registered),
      catalogs,
      domainKeys,
      bindingCount: bindings.length,
    };
  }

  const api = {
    __version: 1,
    STORAGE_KEY,
    LANGUAGES,
    register,
    init,
    getLang,
    setLang,
    onLangChange,
    has,
    t,
    tEnum,
    parts,
    bind,
    applyDom,
    formatUiText,
    formatError,
    withLangHref,
    _inspect,
  };

  globalThis.ExpnoteI18n = api;
})();
