// Refresh the current page when a tab becomes visible again, without ever
// discarding what the user is in the middle of.
export const REVISIT_MIN_INTERVAL_MS = 5000;

const FIELDS = "input, textarea, select";
const ACTIVE_REVIEW = ".confirm-panel, .confirm-slot > *, .review-layout[data-open]";
// Work that can live outside the page `scope` (the main content element): an open
// native dialog (batch publish, image viewer, ...), the annotation composer anchored
// to the body, a write still in flight (aria-busy), and the open Settings panel.
// Language switching is presentation-only (bound via bind()), so it never needs
// this guard and never discards a draft, dry-run panel, or typed reason.
const OUTSIDE_WORK = {
  dialog: "dialog[open]",
  composer: ".annotation-composer",
  pending: "[aria-busy='true']",
  settingsPanel: "#settingsPanel",
};

function isDirty(field) {
  const tag = String(field.tagName || "").toUpperCase();
  if (tag === "SELECT") return Array.from(field.options || []).some((o) => o.selected !== o.defaultSelected);
  const type = String(field.type || "").toLowerCase();
  if (type === "checkbox" || type === "radio") return field.checked !== field.defaultChecked;
  return (field.value || "") !== (field.defaultValue || "");
}

function safeQuery(root, selector) {
  try {
    return root && typeof root.querySelector === "function" ? root.querySelector(selector) : null;
  } catch {
    return null;
  }
}

function safeQueryAll(root, selector) {
  try {
    return typeof root?.querySelectorAll === "function" ? Array.from(root.querySelectorAll(selector) || []) : [];
  } catch {
    return [];
  }
}

function anyDirty(root) {
  return safeQueryAll(root, FIELDS).some(isDirty);
}

function composerVisible(el) {
  if (!el) return false;
  if (typeof el.hidden === "boolean") return !el.hidden;
  if (typeof el.hasAttribute === "function" && el.hasAttribute("hidden")) return false;
  return !(el.offsetWidth === 0 && el.offsetHeight === 0);
}

function settingsOpen(el) {
  if (!el) return false;
  if (typeof el.hidden === "boolean") return !el.hidden;
  if (typeof el.hasAttribute === "function") return !el.hasAttribute("hidden");
  return true;
}

function selectionText(doc) {
  try {
    const view = doc?.defaultView || globalThis;
    const sel = (typeof view?.getSelection === "function" && view.getSelection()) || doc?.getSelection?.() || null;
    return sel ? String(sel.toString() || "") : "";
  } catch {
    return "";
  }
}

// `settings: false` leaves the Settings panel out: it sits outside `scope`, so
// re-rendering `scope` (the language live-switch) cannot touch its drafts.
export function hasWorkInProgress(scope, doc, { settings: withSettings = true } = {}) {
  if (!scope) return false;
  const root = doc || scope.ownerDocument || globalThis.document;
  if (safeQuery(scope, ACTIVE_REVIEW)) return true;
  if (anyDirty(scope)) return true;
  if (root && root !== scope) {
    if (safeQuery(root, OUTSIDE_WORK.dialog)) return true;
    if (composerVisible(safeQuery(root, OUTSIDE_WORK.composer))) return true;
    if (safeQuery(root, OUTSIDE_WORK.pending)) return true;
    const settings = withSettings ? safeQuery(root, OUTSIDE_WORK.settingsPanel) : null;
    if (settingsOpen(settings)) return true;
    if (settings && anyDirty(settings)) return true;
  }
  if (selectionText(root).trim()) return true;
  return false;
}

// Returns the visibilitychange handler. `scope` is the page content element (not the top bar's search box).
// `invalidate` (optional) runs only when a refresh is actually triggered, just before
// `refresh`, so cached responses from before the tab was hidden cannot be served stale.
export function createRevisitRefresh({ doc, scope, refresh, now = () => Date.now(), invalidate }) {
  let last = -Infinity;
  return function onVisibilityChange() {
    if (doc.visibilityState !== "visible") return false;
    if (now() - last < REVISIT_MIN_INTERVAL_MS) return false;
    if (hasWorkInProgress(scope, doc)) return false;
    last = now();
    if (typeof invalidate === "function") invalidate();
    refresh();
    return true;
  };
}
