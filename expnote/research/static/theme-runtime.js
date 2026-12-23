// Theme runtime: live preview, the Alt+Shift+T escape hatch and the palette bus.
//
// The server writes the saved theme as same-origin <link> sheets, so the strict CSP
// stays as it is. Everything here is CSSOM: previews are constructed stylesheets in
// document.adoptedStyleSheets (no inline style attribute), written into the same
// cascade layers the saved sheets use, so a preview behaves exactly like a save.

const LANES = 8;
const listeners = new Set();
let previewTokens = null;
let previewCustom = null;
let ownSheets = [];
let customEscaped = false;
let escapeHandler = null;
let lastFingerprint = "";
let pending = false;

const root = () => globalThis.document?.documentElement;
const sheetsSupported = () =>
  typeof globalThis.CSSStyleSheet === "function" && globalThis.document && "adoptedStyleSheets" in globalThis.document;

function link(id) {
  try { return globalThis.document?.getElementById?.(id) || null; } catch { return null; }
}

function setAdopted() {
  if (!sheetsSupported()) return;
  const next = [previewTokens, previewCustom].filter(Boolean);
  const others = [...document.adoptedStyleSheets].filter((sheet) => !ownSheets.includes(sheet));
  document.adoptedStyleSheets = [...others, ...next];
  ownSheets = next;
}

function makeSheet(text) {
  const sheet = new CSSStyleSheet();
  sheet.replaceSync(text);
  return sheet;
}

// Saved sheets stay in the document; while a preview exists they are switched off, since
// the preview is the complete draft (an override the user removed must stop applying).
function suspendSaved(on) {
  for (const id of ["expnoteTokensCss", "expnoteCustomCss"]) {
    const element = link(id);
    if (!element) continue;
    element.disabled = id === "expnoteCustomCss" && customEscaped ? true : on;
  }
}

export function tokensCss(tokens, { fontSizes = {} } = {}) {
  const block = (selector, values) =>
    Object.keys(values).length
      ? `${selector} {\n${Object.entries(values).map(([name, value]) => `  --${name}: ${value};`).join("\n")}\n}\n`
      : "";
  const parts = [block(":root", fontSizes), block(':root:not([data-theme="dark"])', tokens.light || {})];
  const dark = tokens.dark || {};
  parts.push(block(':root[data-theme="dark"]', dark));
  return parts.join("");
}

// Preview the draft: `preset` (attribute only), `tokens` ({light, dark}) and the custom CSS
// text (or null for "off"). Nothing is written to disk and nothing is inline.
export function previewTheme({ preset, tokens, customCss = null }) {
  const element = root();
  if (!element) return;
  if (preset) element.setAttribute("data-preset", preset);
  if (sheetsSupported()) {
    previewTokens = makeSheet(`@layer user-tokens {\n${tokensCss(tokens || {})}}`);
    previewCustom = customCss && customCss.trim() ? makeSheet(`@layer user-css {\n${customCss}\n}`) : null;
    suspendSaved(true);
    setAdopted();
  }
  notifyThemeChange();
}

export function clearPreview(savedPreset) {
  previewTokens = previewCustom = null;
  if (sheetsSupported()) setAdopted();
  suspendSaved(false);
  if (savedPreset) root()?.setAttribute("data-preset", savedPreset);
  notifyThemeChange();
}

export function hasPreview() {
  return Boolean(previewTokens || previewCustom);
}

// After a save the server's files changed: point the <link> sheets at the new version,
// create them when they did not exist (cockpit default has none) and only then drop
// the preview, so the page never flashes the old look.
export function applySaved({ preset, hasTokens, hasCustom, version }) {
  customEscaped = false;
  const head = globalThis.document?.head;
  if (!head) return Promise.resolve();
  const loads = [];
  const sync = (id, wanted, href) => {
    let element = link(id);
    if (!wanted) {
      element?.remove();
      return;
    }
    if (!element) {
      element = document.createElement("link");
      element.setAttribute("id", id);
      element.setAttribute("rel", "stylesheet");
      head.append(element);
    }
    element.disabled = false;
    loads.push(new Promise((resolve) => {
      element.addEventListener("load", resolve, { once: true });
      element.addEventListener("error", resolve, { once: true });
      setTimeout(resolve, 1500);
    }));
    element.setAttribute("href", href);
  };
  sync("expnoteTokensCss", hasTokens, `/api/research/theme.css?v=${version}`);
  sync("expnoteCustomCss", hasCustom, `/api/research/custom.css?v=${version}`);
  return Promise.all(loads).then(() => clearPreview(preset));
}

// The recovery path inside a running page: custom CSS off, previews gone.
export function disableCustomCss() {
  customEscaped = true;
  const element = link("expnoteCustomCss");
  if (element) element.disabled = true;
  previewTokens = previewCustom = null;
  if (sheetsSupported()) setAdopted();
  // An unsaved preview had switched the saved tokens off; custom CSS stays off.
  suspendSaved(false);
  notifyThemeChange();
}

export function setEscapeHandler(handler) {
  escapeHandler = handler;
}

export function installThemeRuntime() {
  const doc = globalThis.document;
  if (!doc || doc.__expnoteThemeRuntime) return;
  doc.__expnoteThemeRuntime = true;
  doc.addEventListener("keydown", (event) => {
    if (event.altKey && event.shiftKey && (event.code === "KeyT" || String(event.key).toLowerCase() === "t")) {
      event.preventDefault();
      disableCustomCss();
      escapeHandler?.();
    }
  });
  if (typeof MutationObserver === "function" && root()) {
    new MutationObserver(notifyThemeChange).observe(root(), {
      attributes: true,
      attributeFilter: ["data-theme", "data-preset", "data-theme-mode"],
    });
  }
  const reset = link("themeSafeReset");
  reset?.addEventListener("click", async () => {
    try {
      const token = doc.querySelector('meta[name="expnote-token"]')?.content || "";
      const response = await fetch("/api/research/theme/reset", { method: "POST", headers: { "X-Expnote-Token": token } });
      if (response.ok) globalThis.location.search = "";
    } catch {
      // The CLI path (`expnote theme reset`) remains.
    }
  });
}

// ---- palette -----------------------------------------------------------------------------

function computed(name, style) {
  return (style.getPropertyValue(name) || "").trim();
}

function resolveColor(value) {
  // A probe resolves `color-mix()` and `var()` to the final rgb() the browser draws.
  const doc = globalThis.document;
  if (!doc?.createElement || !doc.body) return value;
  try {
    const probe = doc.createElement("span");
    probe.hidden = true;
    probe.style.color = value;
    doc.body.append(probe);
    const resolved = globalThis.getComputedStyle(probe).color;
    probe.remove();
    return resolved || value;
  } catch {
    return value;
  }
}

function currentMode() {
  const theme = root()?.getAttribute?.("data-theme");
  if (theme === "dark" || theme === "light") return theme;
  // Only a page the server marked "system" follows the OS before the script sets data-theme.
  if (root()?.getAttribute?.("data-theme-mode") !== "system") return "light";
  return globalThis.matchMedia?.("(prefers-color-scheme: dark)")?.matches ? "dark" : "light";
}

// True when nothing but the built-in cockpit look is drawing: no preset, no saved tokens or
// custom CSS, no preview. Consumers keep their historical, byte-identical behaviour then.
export function isDefaultAppearance() {
  const preset = root()?.getAttribute?.("data-preset") || "cockpit";
  if (preset !== "cockpit" || hasPreview()) return false;
  for (const id of ["expnoteTokensCss", "expnoteCustomCss"]) {
    const element = link(id);
    if (element && !element.disabled) return false;
  }
  return true;
}

export function readThemePalette() {
  const element = root();
  const mode = currentMode();
  const preset = element?.getAttribute?.("data-preset") || "cockpit";
  const custom = !isDefaultAppearance();
  let style = null;
  try { style = globalThis.getComputedStyle?.(element); } catch { style = null; }
  if (!style || typeof style.getPropertyValue !== "function") {
    return { preset, mode, custom, isDefault: !custom && mode === "light", fingerprint: `${preset}|${mode}|${custom}` };
  }
  const color = (name) => resolveColor(computed(`--${name}`, style));
  const palette = {
    preset,
    mode,
    custom,
    bg: color("ground"),
    panel: color("panel"),
    rule: color("rule"),
    ink: color("ink"),
    muted: color("muted"),
    accent: color("accent"),
    tint: resolveColor(computed("--tint", style) || "var(--tint)"),
    amber: color("amber"),
    red: color("red"),
    green: color("green"),
    violet: color("violet"),
    lanes: Array.from({ length: LANES }, (_, index) => color(`lane-${index}`)),
    fontBody: computed("--font-body", style),
    fontMono: computed("--font-mono", style),
  };
  palette.isDefault = !custom && mode === "light";
  palette.fingerprint = [preset, mode, custom, palette.bg, palette.panel, palette.ink, palette.accent, palette.rule, ...palette.lanes].join("|");
  return palette;
}

export function onThemeChange(callback) {
  listeners.add(callback);
  return () => listeners.delete(callback);
}

// Coalesced to one animation frame: a preview, an attribute flip and a sheet load in the
// same tick produce one event, and only when the computed palette actually changed.
export function notifyThemeChange() {
  if (pending) return;
  pending = true;
  const run = () => {
    pending = false;
    if (!listeners.size) return;
    const palette = readThemePalette();
    if (palette.fingerprint === lastFingerprint) return;
    lastFingerprint = palette.fingerprint;
    for (const callback of [...listeners]) {
      try { callback(palette); } catch { /* a consumer must not break the others */ }
    }
  };
  if (typeof globalThis.requestAnimationFrame === "function") globalThis.requestAnimationFrame(run);
  else setTimeout(run, 0);
}
