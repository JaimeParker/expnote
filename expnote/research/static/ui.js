// Small DOM toolkit for the research GUI: element builder, status words, plan tags, panels, states.
// Text always goes through text nodes; only server-sanitised Markdown uses innerHTML.
// Layout is positioned by classes and SVG attributes only (the CSP forbids inline styles).

import { bind, formatError, getLang, has, t, tEnum } from "/research/i18n-research.js";
import { mathNodes, renderMath } from "/research/math.js";
import { enhanceTables, fitTable, refitTables } from "/research/table.js";

// The element whose `onclick` handler is running, for the code that handler calls: an act
// finds there the button that was pressed (`pressedButton`).
let pressed = null;
export const pressedButton = () => pressed;

export function h(tag, props, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "onclick" && typeof value === "function") {
      el.addEventListener("click", (event) => {
        pressed = el;
        try {
          return value(event);
        } finally {
          pressed = null;
        }
      });
    } else if (key.startsWith("on") && typeof value === "function") {
      el.addEventListener(key.slice(2), value);
    } else if (key === "class") {
      el.setAttribute("class", value);
    } else {
      el.setAttribute(key, value === true ? "" : String(value));
    }
  }
  append(el, children);
  return el;
}

// The card a button belongs to: its nearest <article>, else its nearest list item, row or section.
function cardOf(button) {
  let near = null;
  for (let el = button.parentElement || button.parent; el; el = el.parentElement || el.parent) {
    if (el.tagName === "ARTICLE") return el;
    if (!near && ["LI", "TR", "SECTION"].includes(el.tagName)) near = el;
  }
  return near;
}

// While a click's request is pending: the pressed button shows it (`is-pending`, `aria-busy`) and
// every button of its card is disabled. Returns the function that undoes it. Without a button
// (an act not started by a click) nothing changes.
export function holdCard(button) {
  if (!button || button.tagName !== "BUTTON") return () => {};
  const card = cardOf(button);
  const buttons = [...(card && card.querySelectorAll ? card.querySelectorAll("button") : []), button]
    .filter((b, i, all) => all.indexOf(b) === i && !b.hasAttribute("disabled"));
  for (const b of buttons) b.setAttribute("disabled", "");
  const classes = (button.getAttribute("class") || "").split(/\s+/).filter(Boolean);
  button.setAttribute("class", [...classes, "is-pending"].join(" "));
  button.setAttribute("aria-busy", "true");
  return () => {
    for (const b of buttons) b.removeAttribute("disabled");
    button.setAttribute("class", classes.join(" "));
    button.removeAttribute("aria-busy");
  };
}

export function append(el, children) {
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false) continue;
    el.append(typeof child === "object" ? child : document.createTextNode(String(child)));
  }
  return el;
}

const SVG_NS = "http://www.w3.org/2000/svg";

// SVG element builder: positions come from attributes (x, y, cx, width), never from inline styling.
export function s(tag, props, ...children) {
  const el = document.createElementNS(SVG_NS, tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (value === null || value === undefined || value === false) continue;
    el.setAttribute(key, String(value));
  }
  append(el, children);
  return el;
}

export function clear(el) {
  while (el.firstChild) el.removeChild(el.firstChild);
  return el;
}

// ---- icons (stroke paths, 24px grid) ------------------------------------------------

const ICONS = {
  search: '<circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3"/>',
  home: '<path d="M3 11l9-8 9 8"/><path d="M5 10v10h14V10"/>',
  doc: '<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4"/>',
  list: '<path d="M8 6h13M8 12h13M8 18h13"/><circle cx="4" cy="6" r="1"/><circle cx="4" cy="12" r="1"/><circle cx="4" cy="18" r="1"/>',
  check: '<path d="M5 12l5 5L20 7"/>',
  cross: '<path d="M6 6l12 12M18 6L6 18"/>',
  alert: '<path d="M12 3L2 21h20z"/><path d="M12 10v5M12 18v.5"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  branch: '<circle cx="6" cy="5" r="2"/><circle cx="6" cy="19" r="2"/><circle cx="18" cy="9" r="2"/><path d="M6 7v10M18 11c0 4-6 3-12 6"/>',
  external: '<path d="M14 4h6v6M20 4l-9 9M18 14v6H4V6h6"/>',
  copy: '<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V5a2 2 0 012-2h8"/>',
  chevron: '<path d="M9 6l6 6-6 6"/>',
  gate: '<rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 018 0v3"/>',
  image: '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="10" r="2"/><path d="M21 17l-5-5-9 8"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21c0-4 4-6 8-6s8 2 8 6"/>',
  bot: '<rect x="4" y="8" width="16" height="11" rx="3"/><path d="M12 4v4M9 13v2M15 13v2"/>',
  pulse: '<path d="M3 12h4l3-8 4 16 3-8h4"/>',
  close: '<path d="M6 6l12 12M18 6L6 18"/>',
  help: '<circle cx="12" cy="12" r="9"/><path d="M9.5 9.5a2.5 2.5 0 115 0c0 1.8-2.5 2-2.5 4M12 17v.5"/>',
  grid: '<rect x="4" y="4" width="7" height="7"/><rect x="13" y="4" width="7" height="7"/><rect x="4" y="13" width="7" height="7"/><rect x="13" y="13" width="7" height="7"/>',
  refresh: '<path d="M20 11a8 8 0 10-2 6"/><path d="M20 4v7h-7"/>',
  locate: '<circle cx="12" cy="12" r="7"/><circle cx="12" cy="12" r="1.5"/><path d="M12 2v4M12 18v4M2 12h4M18 12h4"/>',
  pencil: '<path d="M17 3a2.8 2.8 0 114 4L7.5 20.5 2 22l1.5-5.5z"/>',
  trash: '<path d="M3 6h18M8 6V4h8v2M6 6l1 14a2 2 0 002 2h6a2 2 0 002-2l1-14M10 11v6M14 11v6"/>',
  send: '<path d="M22 2L11 13"/><path d="M22 2l-7 20-4-9-9-4z"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
  bot: '<rect x="4" y="8" width="16" height="12" rx="3"/><path d="M12 4v4M9 13h.01M15 13h.01"/>',
  reply: '<path d="M21 11.5a8.5 8.5 0 0 1-8.5 8.5c-1.4 0-2.8-.3-4-1L3 20l1.1-5.3A8.5 8.5 0 1 1 21 11.5z"/>',
  more: '<circle cx="5" cy="12" r="1.6" fill="currentColor" stroke="none"/><circle cx="12" cy="12" r="1.6" fill="currentColor" stroke="none"/><circle cx="19" cy="12" r="1.6" fill="currentColor" stroke="none"/>',
};

export function icon(name, label) {
  const span = h("span", { class: "icon", "aria-hidden": label ? null : "true", role: label ? "img" : null, "aria-label": label || null });
  span.innerHTML = `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" focusable="false">${ICONS[name] || ""}</svg>`;
  return span;
}

// ---- routes -------------------------------------------------------------------------

const enc = encodeURIComponent;
export const route = {
  methodology: p => `#/p/${enc(p)}/methodology`,
  methodologyBlueprint: p => `#/p/${enc(p)}/methodology/blueprint`,
  methodologyMap: p => `#/p/${enc(p)}/methodology/map`,
  methodologyTopic: (p, topic) => `#/p/${enc(p)}/methodology/topic/${enc(topic)}`,
  methodologyDoc: (p, doc, query) => `#/p/${enc(p)}/methodology/doc/${enc(doc)}${qs(query)}`,
  methodologySource: (p, ref) => `#/p/${enc(p)}/methodology/source/${enc(ref)}`,
  methodologyRecord: (p, id) => `#/p/${enc(p)}/m/${enc(id)}`,
  home: () => "#/",
  project: (p, query) => `#/p/${enc(p)}${qs(query)}`,
  plans: (p, query) => `#/p/${enc(p)}/plans${qs(query)}`,
  plan: (p, id) => `#/p/${enc(p)}/plan/${enc(id)}`,
  decisions: (p, query) => `#/p/${enc(p)}/decisions${qs(query)}`,
  engineeringDecisions: (p, query) => `#/p/${enc(p)}/engineering-decisions${qs(query)}`,
  decision: (p, id) => `#/p/${enc(p)}/decision/${enc(id)}`,
  evList: (p, query) => `#/p/${enc(p)}/ev${qs(query)}`,
  ev: (p, stem) => `#/p/${enc(p)}/ev/${enc(stem)}`,
  todos: (p, query) => `#/p/${enc(p)}/todos${qs(query)}`,
  todo: (p, id) => `#/p/${enc(p)}/todo/${enc(id)}`,
  search: (p, query) => `#/p/${enc(p)}/search${qs(query)}`,
  note: (p, stem) => `#/p/${enc(p)}/note/${enc(stem)}`,
  health: (p) => `#/p/${enc(p)}/health`,
};

// What names an evidence page in its address and its links: the plan-owned id, or
// the file stem of a page that has none (a page kept as a file).
export const evRef = (e) => e?.id || e?.stem;
// What stands for a page's location: a stored plan page is shown by its id.
export const shownPath = (item) => item?.pathLabel || item?.path;

export function qs(query) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query || {})) {
    if (value !== null && value !== undefined && value !== "") params.set(key, value);
  }
  const text = params.toString();
  return text ? `?${text}` : "";
}

// The hash href of a document's own page, by document kind (the frontend
// twin of the server's doc_page_target): a discussion doc opens its
// methodology doc page, a plan its plan page, evidence its ev page and a
// result/analysis note its note page. `doc` may be a discussion_docs row
// ({doc_id, doc_kind, slug, note_uid, file_key}), an annotation row carrying
// {docKind, pageTarget}, or a target object ({docKind, ident, docId}). A
// server-provided `pageTarget.href` wins; unknown kinds fall back to the
// methodology doc page by doc id. `version`/`ann` become `?v=`/`?ann=`
// (ann may be a scoped address; qs percent-encodes it).
export function documentHref(project, doc, { version, ann } = {}) {
  const target = doc?.pageTarget || null;
  const query = { v: version ?? target?.versionSeq, ann: ann ?? target?.ann };
  if (target?.href) {
    const baseHref = String(target.href).split("?")[0];
    return baseHref + qs(query);
  }
  const kind = doc?.docKind || doc?.doc_kind || target?.docKind;
  const stemOf = (value) => {
    const text = String(value || "");
    const name = text.split(/[\\/]/).filter(Boolean).at(-1) || "";
    return name.replace(/\.[^.]+$/, "");
  };
  const slug = doc?.slug || stemOf(doc?.file_key || doc?.fileKey || doc?.path);
  const docId = doc?.doc_id || doc?.docId || target?.docId;
  if (kind === "plan") return route.plan(project, doc?.note_uid || doc?.noteUid || target?.ident || slug || docId) + qs(query);
  if (kind === "evidence") return route.ev(project, target?.ident || slug || docId) + qs(query);
  if (kind === "result" || kind === "analysis") return route.note(project, target?.ident || slug || docId) + qs(query);
  return route.methodologyDoc(project, docId, query);
}

// The id a reader sees: a supplement stored as DOC-0057-S17 reads DOC-0057/S17.
export const docLabel = (id) => String(id ?? "").replace(/^DOC-\d+(?:-S\d+)+$/, (s) => s.replaceAll("-S", "/S"));

export function imageUrl(projectId, name) {
  return `/api/research/projects/${enc(projectId)}/image/${enc(name)}`;
}

// ---- per-viewer conveniences (never required for correctness) --------------------------

// Every view convenience the research UI keeps in the browser is stored here, as
// `expnote.research.<area>.<name>` (Settings › About › Reset view state clears them).
// `was` names the full key an older build used: its value is read once and moved here.
const storeKey = (key) => `expnote.research.${key}`;
export const store = {
  keyOf: storeKey,
  get(key, fallback = null, { was = null } = {}) {
    try {
      const storage = window.localStorage;
      let raw = storage.getItem(storeKey(key));
      if ((raw === null || raw === undefined) && was) {
        raw = storage.getItem(was);
        if (raw !== null && raw !== undefined) {
          storage.setItem(storeKey(key), raw);
          storage.removeItem(was);
        }
      }
      return raw === null || raw === undefined ? fallback : JSON.parse(raw);
    } catch {
      return fallback;
    }
  },
  set(key, value) {
    try {
      window.localStorage.setItem(storeKey(key), JSON.stringify(value));
    } catch {
      /* private window or blocked storage: the page works without it */
    }
  },
};

// ---- shared mutation finishing --------------------------------------------------------
// A successful (non-dry-run) write invalidates the project's cached data when the
// shell provides ctx.invalidateProject; a dry run changes nothing on the server, so
// it must not invalidate, and annotation drafts stay drafts (the helper only ever
// follows the write the caller already made — it never sends anything itself).
export async function invalidateProject(ctx) {
  try {
    if (typeof ctx?.invalidateProject === "function") await ctx.invalidateProject(ctx.project);
  } catch {
    /* invalidation is best-effort cache hygiene, never a write failure */
  }
}

export async function mutate(ctx, path, body) {
  const result = await ctx.post(path, body);
  if (body?.dryRun !== true) await invalidateProject(ctx);
  return result;
}

// Master-detail needs room for a preview pane; below this width rows navigate to full pages.
export function isMaster() {
  return typeof window.matchMedia === "function" ? window.matchMedia("(min-width: 1100px)").matches : true;
}

// ---- tones: one colour per meaning, shared by every status vocabulary ------------------

const TONES = {
  plan: { draft: "muted", "awaiting-approval": "warn", approved: "info", running: "info", "read-out": "violet", confirmed: "ok", closed: "ok", superseded: "muted", withdrawn: "muted" },
  decision: { proposed: "warn", confirmed: "ok", superseded: "muted", rejected: "bad" },
  exec: { draft: "muted", frozen: "info", running: "info", done: "ok", aborted: "bad" },
  ev: { draft: "muted", rendered: "warn", labelled: "ok", "label-na": "muted" },
  res: { draft: "muted", "first-read": "warn", confirmed: "ok", superseded: "muted", withdrawn: "muted" },
  label: { filled: "ok", partial: "warn", empty: "bad", missing: "muted", na: "muted" },
  run: { finished: "ok", completed: "ok", done: "ok", running: "info", failed: "bad", error: "bad", killed: "bad" },
  doctor: { ok: "ok", info: "info", warn: "warn", fail: "bad" },
  level: { FAIL: "bad", WARN: "warn", INFO: "info" },
  severity: { action: "bad", warn: "warn", info: "info" },
  deviation: { open: "warn", closed: "ok" },
  owner: { user: "violet", agent: "info" },
  gate: { ok: "ok", blocked: "bad" },
};

export function toneOf(kind, value) {
  return (TONES[kind] && TONES[kind][value]) || "muted";
}

// A small bordered tag. Use it only when the tag carries information the row does not already show.
export function chip(text, tone = "muted", extra = {}) {
  if (text === null || text === undefined || text === "") return null;
  return h("span", { class: "chip", "data-tone": tone, ...extra }, String(text));
}

// A status as a coloured dot plus the word itself.
export function statusWord(tone, text, extra = {}) {
  return h("span", { class: "status", "data-tone": tone, ...extra }, String(text));
}

// Status lights, after a cockpit's annunciator panel. A light's colour carries the state:
// `bad` (red) a warning, `warn` (amber) something waiting for the user, `info` an advisory
// that needs no act yet, `ok` (green) settled, `off` nothing to report (the dark cockpit:
// a light is lit only when it has something to say).
export const LED_TONES = ["bad", "warn", "info", "ok", "off"];

export function led(tone = "off", extra = {}) {
  return h("span", { class: "led", "data-tone": LED_TONES.includes(tone) ? tone : "off", "aria-hidden": "true", ...extra });
}

// A light's state in words, for a reader who does not see the colour.
function toneWord(tone) {
  const span = h("span", { class: "sr-only", "data-tone-word": tone }, ` ${t(`common.light.${tone}`)} `);
  bind(span, "text", (api) => ` ${api.t(`common.light.${tone}`)} `);
  return span;
}

// A row of annunciator cells: a light, a caption and a count each. `cells` are
// `{key, label, count, tone, onSelect}`; `label` is text or a node (a live i18n span); a cell
// with `onSelect` is a button that takes the reader to what it counts.
export function annunciator(cells, { className = "" } = {}) {
  return h(
    "div",
    { class: `annunciator ${className}`.trim(), role: "group" },
    cells.filter(Boolean).map((c) =>
      h(
        c.onSelect ? "button" : "div",
        { class: "ann-cell", type: c.onSelect ? "button" : null, "data-tone": LED_TONES.includes(c.tone) ? c.tone : "off", "data-key": c.key || null, onclick: c.onSelect || null },
        led(c.tone),
        h("span", { class: "ann-label" }, c.label),
        toneWord(LED_TONES.includes(c.tone) ? c.tone : "off"),
        h("span", { class: "ann-count num" }, String(c.count ?? 0)),
      ),
    ),
  );
}

// ---- cockpit page parts -------------------------------------------------------------------------
// A primary display (the page head with its instruments), instruments, and a numbered section
// index beside one reading column that follows the reader. Used by the Methodology page, a
// methodology topic and the project Overview.

// A measured value goes through the CSSOM: the CSP refuses `style` attributes.
export const withStyle = (el, prop, value) => {
  el.style?.setProperty?.(prop, value);
  return el;
};

// One instrument: a caption, a value (with `of`, "value/of"), and optionally a ring (`share`
// 0..1), a segment bar (`segments`: [{weight, lane | tone, key}]) and a note under it.
export function gauge({ label, value, of, share, segments, note, className = "" }) {
  const shown = h("div", { class: "gauge-value num" }, String(value ?? 0), of !== undefined && of !== null ? h("small", null, `/${of}`) : null);
  const ring = share !== undefined && share !== null
    ? withStyle(h("span", { class: "ring", role: "img", "aria-label": of !== undefined && of !== null ? `${value}/${of}` : String(value) }), "--share", Math.max(0, Math.min(1, Number(share) || 0)).toFixed(3))
    : null;
  const bar = Array.isArray(segments) && segments.some((s) => s.weight > 0)
    ? h("div", { class: "segments", "aria-hidden": "true" }, segments.filter((s) => s.weight > 0).map((s) =>
        withStyle(h("i", { "data-key": s.key ?? null, "data-lane": s.lane ?? null, "data-tone": s.tone ?? null }), "flex-grow", String(s.weight))))
    : null;
  return h(
    "div",
    { class: `gauge ${className}`.trim() },
    h("div", { class: "gauge-label" }, label),
    ring ? h("div", { class: "gauge-row" }, ring, shown) : shown,
    bar,
    note ? h("div", { class: "gauge-note" }, note) : null,
  );
}

// The primary display: the page head on the left, the instruments on the right.
export function pfd(head, instruments = [], { className = "" } = {}) {
  const list = instruments.filter(Boolean);
  return h("section", { class: `pfd ${className}`.trim() }, head, list.length ? h("div", { class: "instruments" }, list) : null);
}

// Bring a part of the page into view; a closed fold opens. Hash links would change the route,
// so the page scrolls itself. Focus moves there too, so the next Tab goes on from what the
// reader asked for.
export function jumpTo(target, block = "start") {
  if (!target) return;
  if (target.tagName === "DETAILS") target.setAttribute("open", "");
  const still = typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches;
  target.scrollIntoView?.({ behavior: still ? "auto" : "smooth", block });
  const summary = target.tagName === "DETAILS" ? (target.children ? [...target.children] : []).find((c) => c.tagName === "SUMMARY") : null;
  const focus = summary || target;
  if (!summary && !focus.hasAttribute?.("tabindex")) focus.setAttribute("tabindex", "-1");
  focus.focus?.({ preventScroll: true });
}

// Scroll-spy: of `entries` ([{el, ...}] in reading order), the one the reader is in -- the last
// whose top has passed a reading line under the sticky bars; at the very bottom, the last one
// in view; above the first, none. `onCurrent(entry | null)` runs when that changes. Measured on
// scroll (the page's or an inner pane's, such as an open figure review) and resize, one frame at
// a time, so the line holds on any viewport. It stops by itself once `root` leaves the page;
// `disconnect()` stops it. Null without a window to measure in.
export function scrollSpy(entries, onCurrent, root) {
  if (typeof window === "undefined" || typeof window.addEventListener !== "function" || typeof window.requestAnimationFrame !== "function") return null;
  const listen = { capture: true, passive: true };
  let frame = 0, stopped = false, shown;
  const top = (el) => el.getBoundingClientRect().top;
  const mark = () => {
    frame = 0;
    if (stopped) return;
    if (root && !root.isConnected) {
      stop();
      return;
    }
    const view = window.innerHeight || 0;
    const line = 72 + Math.min(view * 0.25, 200);
    let current = null;
    for (const e of entries) if (top(e.el) <= line) current = e;
    const page = document.documentElement;
    if (page && view + window.scrollY >= page.scrollHeight - 2) {
      const seen = entries.filter((e) => top(e.el) < view);
      if (seen.length) current = seen[seen.length - 1];
    }
    if (current !== shown) onCurrent((shown = current));
  };
  const later = () => {
    if (!stopped && !frame) frame = window.requestAnimationFrame(mark);
  };
  function stop() {
    stopped = true;
    window.removeEventListener?.("scroll", later, listen);
    window.removeEventListener?.("resize", later, listen);
    if (frame) window.cancelAnimationFrame?.(frame);
    frame = 0;
  }
  window.addEventListener("scroll", later, listen);
  window.addEventListener("resize", later, listen);
  later();
  return { disconnect: stop };
}

// The section index marks the section the reader is in (scrollSpy).
export function followSections(nav, entries) {
  const items = nav.querySelectorAll ? [...nav.querySelectorAll(".sec-index-item:not(.sec-index-sub)")] : [];
  return scrollSpy(entries, (current) => {
    for (const b of items) {
      if (current && b.getAttribute("data-section") === current.key) b.setAttribute("aria-current", "true");
      else b.removeAttribute("aria-current");
    }
  }, nav);
}

// Mark a part of the page as a section the index can reach.
export function asSection(el, key) {
  if (!el) return null;
  el.setAttribute("id", `sec-${key}`);
  el.setAttribute("data-section", key);
  return el;
}

// A numbered, sticky section index beside one reading column. `entries`: [{key, el, label,
// count, subs: [{key, label, count, lane, el}]}] in reading order (`el` already in `main`);
// `ariaKey` names the index for a screen reader (live i18n). Returns {node, nav, follow()}:
// call `follow()` once the node is on the page; it returns the scroll-spy (or null).
export function sectionShell(entries, main, { ariaKey }) {
  const present = entries.filter((e) => e.el);
  const item = (e, i) =>
    h(
      "button",
      { type: "button", class: "sec-index-item", "data-section": e.key, onclick: () => jumpTo(e.el) },
      h("span", { class: "sec-index-no num", "aria-hidden": "true" }, String(i + 1).padStart(2, "0")),
      h("span", { class: "sec-index-label" }, e.label),
      h("span", { class: "sec-index-count num" }, e.count === undefined || e.count === null ? "" : String(e.count)),
    );
  const sub = (s) =>
    h(
      "button",
      { type: "button", class: "sec-index-item sec-index-sub", "data-sub": s.key, onclick: () => jumpTo(s.el) },
      h("i", { class: "sec-swatch", "aria-hidden": "true", "data-lane": s.lane ?? null }),
      h("span", { class: "sec-index-label" }, s.label),
      h("span", { class: "sec-index-count num" }, s.count === undefined || s.count === null ? "" : String(s.count)),
    );
  const nav = h("nav", { class: "sec-index", "aria-label": ariaKey ? t(ariaKey) : null }, present.map((e, i) => [item(e, i), (e.subs || []).filter((s) => s.el).map(sub)]));
  if (ariaKey) bind(nav, "aria-label", (api) => api.t(ariaKey));
  const node = h("div", { class: "sec-shell" }, nav, h("div", { class: "sec-main" }, main));
  return { node, nav, follow: () => followSections(nav, present) };
}

export function statusChip(kind, value, display) {
  if (value === null || value === undefined || value === "") {
    const none = statusWord("muted", t("common.none"));
    bind(none, "text", (api) => api.t("common.none"));
    return none;
  }
  const labelFor = (lang) => {
    // `display` may be a plain object or a reactive resolver `(lang) => object`
    // (detail.js labels()) evaluated here on every language switch, so EV label
    // chips never freeze the language that was current at render time.
    const resolved = typeof display === "function" ? display(lang) : display;
    if (typeof resolved === "string" && resolved !== "") return resolved;
    // zh/mixed prefer a project-supplied display word (e.g. label_cn names);
    // en ignores it and uses the English enum catalog, falling back to raw.
    if (lang !== "en" && resolved && typeof resolved[value] === "string" && resolved[value] !== "") {
      return resolved[value];
    }
    return tEnum(kind, value, { lang });
  };
  const el = statusWord(toneOf(kind, value), labelFor(getLang()), {});
  bind(el, "text", (api) => {
    const label = labelFor(api.getLang());
    // The raw value stays available as the title whenever the word differs.
    if (label === value) el.removeAttribute("title");
    else el.setAttribute("title", value);
    return label;
  });
  return el;
}

// ---- plan lanes: a stable colour per plan, used wherever a plan id appears ---------------------

export const LANE_COUNT = 8;
const laneOrder = new Map();

export function setLaneOrder(planIds) {
  laneOrder.clear();
  planIds.forEach((id, i) => laneOrder.set(id, i % LANE_COUNT));
}

export function laneOf(planId) {
  if (laneOrder.has(planId)) return laneOrder.get(planId);
  let sum = 0;
  for (const ch of String(planId)) sum = (sum * 31 + ch.charCodeAt(0)) % 997;
  return sum % LANE_COUNT;
}

export function planTag(project, planId, { href = route.plan(project, planId) } = {}) {
  return h("a", { class: "plan-tag", href, "data-lane": laneOf(planId), title: planId }, h("span", { class: "tick", "aria-hidden": "true" }), planId);
}

// The same tag without a link, for use inside buttons.
export function planSwatch(planId) {
  return h("span", { class: "plan-tag", "data-lane": laneOf(planId) }, h("span", { class: "tick", "aria-hidden": "true" }), planId);
}

export function planTags(project, ids) {
  return (ids || []).map((id) => planTag(project, id));
}

// ---- layout pieces ----------------------------------------------------------------------

export function link(href, ...children) {
  return h("a", { href }, ...children);
}

// A label with its value; replaces "A · B · C" strings.
export function pair(label, ...value) {
  return h("span", { class: "pair" }, h("span", { class: "k" }, label), " ", h("b", { class: "v" }, ...value));
}

// A <details> keeps this viewer's open/closed choice under `fold.${key}` (Settings ›
// Reset view state clears it). `open` is its state before any choice; `force` opens it
// now without that counting as a choice (a filter showing this group). `was`: the full
// localStorage key an earlier build kept the same choice under (moved on first read).
export function rememberOpen(details, key, { open = true, force = false, was = null } = {}) {
  const storeKey = `fold.${key}`;
  const remembered = store.get(storeKey, null, { was });
  let shown = force || (remembered === null ? open : remembered === true);
  if (shown) details.setAttribute("open", "");
  else details.removeAttribute("open");
  // The browser fires toggle for the state set here too: only a change from it is a choice.
  details.addEventListener("toggle", () => {
    const now = details.hasAttribute("open");
    if (now === shown) return;
    shown = now;
    store.set(storeKey, now);
  });
  return details;
}

// A collapsible block. `foldKey` remembers the open/closed choice for this viewer.
export function section(title, body, options = {}) {
  const { count, id, open = true, tone, aside, foldKey, className = "" } = options;
  const head = h(
    "summary",
    { class: "fold-head" },
    h("h2", null, title),
    count !== undefined && count !== null ? h("span", { class: "count", "data-tone": tone || "muted" }, String(count)) : null,
    aside || null,
  );
  const details = h("details", { class: `fold ${className}`.trim(), id: id || null, open: open ? true : null }, head, h("div", { class: "fold-body" }, body));
  return foldKey ? rememberOpen(details, foldKey, { open }) : details;
}

// A section whose whole content fits beside its title: one value, or the words for "nothing
// here". It has nothing to unfold.
export function factRow(title, value, { id } = {}) {
  return h("div", { class: "fold fold-fact", id: id || null }, h("h2", null, title), h("div", { class: "fold-value" }, value));
}

// What a document page puts under its text: `section()` and `factRow()` rows in one card, as
// wide as the text column. Null when there are none.
export function docFoot(rows) {
  const shown = [rows].flat(2).filter(Boolean);
  return shown.length ? h("footer", { class: "doc-foot" }, shown) : null;
}

// The files kept with a page (`attachments.listing`): name, role, size, link.
// Null when the page has none.
export function attachmentsSection(items) {
  if (!items?.length) return null;
  const size = (n) => (n >= 1048576 ? `${(n / 1048576).toFixed(1)} MB` : n >= 1024 ? `${Math.round(n / 1024)} KB` : `${n} B`);
  return section(liveLabel("core.attachments.title"), h("ul", { class: "related attachments" }, items.map((item) =>
    h("li", null,
      item.available ? h("a", { href: item.href, target: "_blank", rel: "noopener" }, item.name) : item.name,
      h("span", { class: "muted small" }, " ", liveLabel(`core.attachments.role.${item.role}`), ` · ${size(item.size)}`),
      item.available ? null : h("span", { class: "muted small" }, " · ", liveLabel("core.attachments.missing"))))),
    { count: items.length, open: false, id: "attachments" });
}

// A titled block that does not fold.
export function panel(title, body, { count, tone, className = "", aside } = {}) {
  return h(
    "section",
    { class: `panel ${className}`.trim() },
    h("header", { class: "panel-head" }, h("h2", null, title), count !== undefined && count !== null ? h("span", { class: "count", "data-tone": tone || "muted" }, String(count)) : null, aside || null),
    h("div", { class: "panel-body" }, body),
  );
}

// The trail above a page's title. An item is `{href?, labelKey, labelParams?}` for translated
// words, or `{href?, label}` (words, or `(api) => words`). Null when the trail is empty.
export function crumbs(list) {
  if (!list.length) return null;
  const words = (c) => {
    const key = c.labelKey || (c.label && typeof c.label === "object" && c.label.key ? c.label.key : null);
    const params = c.labelParams || (c.label && c.label.params) || undefined;
    if (key) return liveLabel(key, params);
    if (typeof c.label === "function") {
      const span = h("span", null, c.label({ getLang, t }));
      bind(span, "text", (api) => c.label(api));
      return span;
    }
    return c.label;
  };
  const nav = h(
    "nav",
    { class: "crumbs" },
    list.map((c, i) => [i ? h("span", { class: "sep", "aria-hidden": "true" }, "/") : null, c.href ? link(c.href, words(c)) : h("span", null, words(c))]),
  );
  bind(nav, "aria-label", (api) => api.t("common.nav.breadcrumb"));
  return nav;
}

// A page's head: crumbs, the title with its chips, a meta line and the actions. `lead` sits
// above the meta line, `after` below it; `className` and `titleProps` are a page's own look.
export function pageHead({ crumbs: trail = [], className, title, titleProps, lead, chips = [], meta = [], after, actions }) {
  return h(
    "div",
    { class: className ? `page-head ${className}` : "page-head" },
    crumbs(trail),
    h("div", { class: "title-row" }, h("h1", titleProps || null, title), h("div", { class: "chips" }, chips)),
    lead || null,
    meta.length ? h("div", { class: "meta-line" }, meta.filter(Boolean)) : null,
    after || null,
    h("div", { class: "actions", "data-slot": "page-actions" }, actions || null),
  );
}

// ---- choice controls -------------------------------------------------------------------

// ---- words that follow the language ----------------------------------------------------

// Words that follow the language without a re-render. `key` is an i18n key, or a function that
// returns the words; `params` may be a function, read again at every language change.
function liveWords(key, params) {
  return () => (typeof key === "function" ? key() : t(key, typeof params === "function" ? params() : params));
}

// Keeps an element's text in the current language. Returns the element.
export function bindText(el, key, params) {
  bind(el, "text", liveWords(key, params));
  return el;
}

// A span of words in the current language (also for button and tab content that carries an
// icon or a count).
export function liveLabel(key, params, props) {
  return bindText(h("span", props || null), key, params);
}

// A chip whose word follows the language. Null when the words are empty, as `chip`.
export function liveChip(key, tone, params, attrs) {
  const read = liveWords(key, params);
  const c = chip(read(), tone, attrs);
  if (c) bind(c, "text", read);
  return c;
}

// One choice among pressed buttons. An item is `{key, label?, title?, content?, ...attributes}`:
// `label()` and `title()` are live words (i18n), else `content` is the button's children.
// `value` is the choice shown (null: none); a click is kept under `storeKey`, which the caller
// reads back, since it also draws from it. `onSelect(key)` runs first: `false` leaves the
// selection as it is. `set(key)` shows a choice made elsewhere. `label()` on the group names it
// for a screen reader.
export function segmented(items, { label, value, storeKey, className = "segmented", itemClass, onSelect } = {}) {
  const buttons = new Map();
  const set = (chosen) => {
    for (const [key, button] of buttons) button.setAttribute("aria-pressed", String(key === chosen));
  };
  const node = h("div", { class: className, role: "group" }, items.map(({ key, label: words, title, content, ...attributes }) => {
    const button = h("button", {
      type: "button",
      class: itemClass,
      ...attributes,
      onclick: () => {
        if (onSelect?.(key) === false) return;
        set(key);
        if (storeKey) store.set(storeKey, key);
      },
    }, content);
    if (words) bind(button, "text", words);
    if (title) bind(button, "title", title);
    buttons.set(key, button);
    return button;
  }));
  if (label) bind(node, "aria-label", label);
  set(value);
  return { node, set };
}

// Panel tabs: a strip of tabs over one panel. An item is `{key, content, render()}`; `render`
// draws the panel when its tab is chosen. The tab stored under `storeKey` opens, `fallback`
// before any choice. Left/Right/Home/End move along the strip and take focus with them;
// `select(key)` and `step(delta)` leave focus where it is. `onSelect(key, index)` follows every
// choice, the first one included.
let tabPanels = 0;

export function tabs(items, { label, storeKey, fallback, onSelect } = {}) {
  const panelId = `tabpanel-${++tabPanels}`;
  const panel = h("div", { role: "tabpanel", id: panelId });
  const indexOf = (key) => items.findIndex((item) => item.key === key);
  let index = 0;
  const buttons = items.map(({ key, content }, i) =>
    h("button", { type: "button", class: "tab", role: "tab", id: `tab-${key}`, "aria-controls": panelId, onclick: () => activate(i) }, content));
  function activate(i) {
    index = (i + items.length) % items.length;
    const { key, render } = items[index];
    store.set(storeKey, key);
    buttons.forEach((button, j) => {
      button.setAttribute("aria-selected", String(j === index));
      button.setAttribute("tabindex", j === index ? "0" : "-1");
    });
    panel.setAttribute("aria-labelledby", `tab-${key}`);
    append(clear(panel), [render()]);
    onSelect?.(key, index);
  }
  const moves = { ArrowLeft: () => index - 1, ArrowRight: () => index + 1, Home: () => 0, End: () => items.length - 1 };
  const onkeydown = (event) => {
    // With a modifier the key is the browser's (Alt+Left is Back).
    if (!moves[event.key] || event.altKey || event.ctrlKey || event.metaKey) return;
    event.preventDefault();
    activate(moves[event.key]());
    buttons[index].focus();
  };
  const strip = h("div", { class: "tab-strip", role: "tablist", onkeydown }, buttons);
  if (label) bind(strip, "aria-label", label);
  activate(Math.max(0, indexOf(store.get(storeKey, fallback))));
  return {
    strip,
    panel,
    get index() { return index; },
    select: (key) => activate(indexOf(key)),
    step: (delta) => activate(index + delta),
    button: (key) => buttons[indexOf(key)],
  };
}

export function kv(pairs) {
  return h(
    "dl",
    { class: "kv" },
    pairs.filter(([, v]) => v !== null && v !== undefined && v !== "").map(([k, v]) => [h("dt", null, k), h("dd", null, v)]),
  );
}

// A list table: columns hug their content, text columns take the rest. `cols` hints the
// kind of each column ("id" | "fit" | "num" | "text", or null to detect it from the cells).
export function table(headers, rows, options = {}) {
  const { empty = null, className = "", cols = [], frame = false } = options;
  if (!rows.length) return emptyState(empty === null || empty === undefined ? t("common.empty.default") : empty);
  const grid = h(
    "table",
    { class: className },
    h("thead", null, h("tr", null, headers.map((text, index) => h("th", { scope: "col", "data-col": cols[index] || null }, text)))),
    h("tbody", null, rows.map((cells) => h("tr", null, cells.map((c) => h("td", null, c))))),
  );
  return fitTable(grid, { layout: "fill", frame });
}

export function emptyState(text, hint) {
  return h("div", { class: "empty" }, h("p", null, text), hint ? h("p", { class: "muted small" }, hint) : null);
}

// A dashed box for a section with nothing in it (the topic page's ledger sections).
export function emptyBox(text) {
  return h("div", { class: "empty-box" }, text);
}

export function skeleton(lines = 4) {
  const rows = [];
  for (let i = 0; i < lines; i++) rows.push(h("div", { class: "skeleton-line", "data-w": String((i * 37) % 4) }));
  const el = h("div", { class: "skeleton", role: "status" }, rows);
  bind(el, "aria-label", (api) => api.t("common.loading"));
  return el;
}

export function errorBox(error, retry) {
  const err = error || {};
  const formatted = (api) => formatError(err, { lang: api.getLang() });
  const codeEl = h("strong", null, err.code || t("common.title.error"));
  if (!err.code) bind(codeEl, "text", (api) => api.t("common.title.error"));
  const messageEl = h("p", null, formatted({ getLang }).message || "");
  bind(messageEl, "text", (api) => formatted(api).message || api.t("common.error.generic"));
  const hasRemediation = Boolean(err.remediation) || (err.code ? has(`error.${err.code}.remediation`, { lang: "en" }) : false);
  let detail = null;
  if (hasRemediation) {
    const tryEl = h("span", null, t("common.error.tryPrefix"));
    bind(tryEl, "text", (api) => api.t("common.error.tryPrefix"));
    const remEl = h("code", null, formatted({ getLang }).remediation || "");
    bind(remEl, "text", (api) => formatted(api).remediation);
    detail = h("p", { class: "remediation" }, tryEl, remEl);
  }
  let retryButton = null;
  if (retry) {
    const retryLabel = h("span", null, t("common.actions.retry"));
    bind(retryLabel, "text", (api) => api.t("common.actions.retry"));
    retryButton = h("button", { type: "button", class: "btn", onclick: retry }, icon("refresh"), retryLabel);
  }
  return h(
    "div",
    { class: "error-box", role: "alert" },
    h("div", { class: "error-title" }, icon("alert"), codeEl),
    messageEl,
    detail,
    retryButton,
  );
}

export { TABLE_BUDGET, columnBudgets, enhanceTables, fitTable, readingTable, refitTable, refitTables, textUnits } from "/research/table.js";

// Images the server itself serves (research attachments, Runs doc assets, and any
// prefix the static demo registers) get the figure wrapper and the enlarge viewer.
// The one definition ui.js and image-viewer.js share.
const LOCAL_IMAGE_PATTERNS = [/^\/api\/research\//, /^\/api\/docs\/[^/?#]+\/assets\//, /^\/api\/runs\/[^/?#]+\/artifacts\/[^/?#]+\/file/];
export function isTrustedLocalImage(src) {
  if (typeof src !== "string" || !src) return false;
  if (LOCAL_IMAGE_PATTERNS.some((pattern) => pattern.test(src))) return true;
  const extra = globalThis.__EXPNOTE_LOCAL_IMAGE_PREFIXES__;
  return Array.isArray(extra) && extra.some((prefix) => typeof prefix === "string" && prefix && src.startsWith(prefix));
}

// Wraps a local image in the link that enlarges it. Returns the link, or null for an image
// the server does not serve.
function imageTrigger(image) {
  const src = image.getAttribute("src");
  if (!isTrustedLocalImage(src)) return null;
  const link = image.closest("a");
  if (link) return link;
  const name = (image.alt || "image").split("/").pop();
  const media = h("a", { href: src, class: "image-trigger", target: "_blank", rel: "noopener", "aria-label": `Enlarge ${name}` });
  bind(media, "aria-label", (api) => api.t("common.image.enlarge", { name }));
  image.replaceWith(media);
  media.append(image);
  return media;
}

const isBlank = (node) => node.nodeType === 3 && !node.textContent.trim();
const isBreak = (node) => node.nodeType === 1 && node.tagName === "BR";
const isDisplayMath = (node) => node.nodeType === 1 && node.getAttribute("data-display") === "1";
// A line that starts like this is a list or a table, not a caption.
const BLOCK_LINE = /^\s*(?:[-+*]\s|\d+[.)]\s|\|)/;

// Whether the nodes after an image, up to the next image or the end, are its caption: the
// text on the line right under it, or one *emphasised* sentence on the same line.
function isCaption(nodes) {
  const words = nodes.filter((node) => !isBlank(node) && !isBreak(node));
  if (!words.length || isDisplayMath(words[0])) return false;
  if (words.length === 1 && words[0].tagName === "EM") return true;
  const first = nodes[0];
  const underneath = isBreak(first) || (first.nodeType === 3 && /^[ \t]*\n/.test(first.textContent));
  return underneath && !(words[0].nodeType === 3 && BLOCK_LINE.test(words[0].textContent));
}

// A paragraph of images, each with or without a caption, becomes one figure per image. A
// paragraph with other text stays as written. Every text node is kept, in order, and the
// block's attributes move along (`figure-block`): annotations count in that text
// (`readDocumentText`), as the server does over the same HTML.
function drawFigures(paragraph, triggers) {
  const parts = [];
  for (const node of Array.from(paragraph.childNodes)) {
    const captioned = node.nodeType === 1 && node.getAttribute("class") === "embed-figure";
    const media = captioned ? node.children[0] : node;
    if (triggers.has(media)) parts.push({ media, own: captioned ? Array.from(node.childNodes).slice(1) : [], after: [] });
    else if (parts.length) parts.at(-1).after.push(node);
    else if (!isBlank(node)) return;
  }
  if (!parts.length || !parts.every(({ after }) => after.every((node) => isBlank(node) || isBreak(node)) || isCaption(after))) return;
  const figures = parts.map(({ media, own, after }) => {
    const figure = h("figure", null, media);
    const start = after.findIndex((node) => !isBlank(node) && !isBreak(node));
    const text = start < 0 ? [] : after.slice(start);
    const gap = start < 0 ? after : after.slice(0, start);
    // The line break between the image and its caption stays in the text, but takes no room.
    const spacer = gap.length ? h("span", { class: "figure-gap" }, gap) : null;
    const title = media.querySelector("img")?.getAttribute("title");
    if (own.length || text.length) figure.append(h("figcaption", null, own, spacer, text));
    else {
      if (spacer) figure.append(spacer);
      if (title) figure.append(h("figcaption", { "data-annotate-skip": "" }, title));
    }
    return figure;
  });
  const block = figures.length === 1 ? figures[0] : h("div", null, figures);
  for (const name of paragraph.getAttributeNames()) block.setAttribute(name, paragraph.getAttribute(name));
  block.setAttribute("class", `${paragraph.getAttribute("class") || ""} figure-block`.trim());
  paragraph.replaceWith(block);
}

function formatFigures(box) {
  const triggers = new Set();
  const paragraphs = new Set();
  for (const image of box.querySelectorAll?.("img") || []) {
    const media = imageTrigger(image);
    if (!media) continue;
    triggers.add(media);
    const parent = media.parentElement;
    const paragraph = parent?.getAttribute("class") === "embed-figure" ? parent.parentElement : parent;
    if (paragraph?.tagName === "P") paragraphs.add(paragraph);
  }
  for (const paragraph of paragraphs) drawFigures(paragraph, triggers);
}

// `mermaid: false` leaves ```mermaid fences as plain code (no diagram card).
// `math: false` leaves the formulas untypeset (their data-tex is the text).
export function prose(html, className = "", { mermaid = true, math = true } = {}) {
  const box = h("div", { class: `prose ${className}`.trim() });
  box.innerHTML = html || "";
  if (mermaid && box.querySelector?.("code")) {
    import("/research/mermaid-view.js")
      .then((view) => { if (view.mermaidFences(box).length) view.mountMarkdownMermaid(box); })
      .catch(() => {});
  }
  const tables = enhanceTables(box, { layout: "prose" });
  formatFigures(box);
  // Exposed so a reload can await the (sliced) math pass before swapping
  // the new tree in; renderMath never rejects, so this always settles.
  box._mathReady = math ? renderMath(box) : Promise.resolve();
  // Formulas change the width of their cells: measure the tables again once they are drawn.
  if (tables.length) Promise.resolve(box._mathReady).then(() => refitTables(box), () => {});
  return box;
}

export function mdBlock(html, rawText, className = "") {
  if (html == null) return h("p", { class: `discussion-verbatim ${className}`.trim() }, mathNodes(rawText));
  return prose(html, `discuss-md ${className}`);
}

export function mdInline(html, rawText) {
  if (html == null) return h("span", null, mathNodes(rawText));
  const span = h("span");
  span.innerHTML = html;
  span._mathReady = renderMath(span);
  return span;
}

// Select a node's text so Ctrl+C works when the clipboard API is unavailable.
function selectContents(node) {
  try {
    if (node.tagName === "TEXTAREA" || node.tagName === "INPUT") { node.select(); return true; }
    const selection = window.getSelection ? window.getSelection() : null;
    if (!selection || !document.createRange) return false;
    const range = document.createRange();
    range.selectNodeContents(node);
    selection.removeAllRanges();
    selection.addRange(range);
    return true;
  } catch {
    return false;
  }
}

// Copies `text` to the clipboard and resolves how it went: "copied"; "selected" when the
// clipboard API is unavailable or refuses and `fallback`'s text is selected for Ctrl+C;
// else "failed". The caller says which, in copyMessage(outcome)'s words or its own.
export async function copyText(text, { fallback = null } = {}) {
  try {
    await navigator.clipboard.writeText(String(text));
    return "copied";
  } catch {
    return fallback && selectContents(fallback) ? "selected" : "failed";
  }
}
const COPY_OUTCOME_KEYS = { copied: "common.actions.copied", selected: "common.copy.pressCtrlC", failed: "common.copy.failed" };
export const copyMessage = (outcome) => t(COPY_OUTCOME_KEYS[outcome]);

// A copy icon button for `text`. `fallback` is the node to select when the clipboard API refuses; `word` shows a visible label.
const COPY_LABEL_KEYS = { Copy: "common.actions.copy", "Copy command": "common.copy.command" };

export function copyButton(text, label = "Copy", { fallback = null, word = null } = {}) {
  const labelKey = COPY_LABEL_KEYS[label] || null;
  const wordKey = word && COPY_LABEL_KEYS[word] ? COPY_LABEL_KEYS[word] : null;
  let captionState = word;
  const captionText = (api) => {
    if (captionState === "__copied__") return api.t("common.actions.copied");
    if (captionState === "__ctrlc__") return api.t("common.copy.pressCtrlC");
    if (wordKey && captionState === word) return api.t(wordKey);
    return captionState || "";
  };
  const caption = word ? h("span", { class: "copy-word" }, wordKey ? t(wordKey) : word) : null;
  if (caption) bind(caption, "text", (api) => captionText(api));
  const button = h("button", { type: "button", class: "btn small ghost" }, icon("copy"), caption);
  if (labelKey) {
    bind(button, "title", (api) => api.t(labelKey));
    bind(button, "aria-label", (api) => api.t(labelKey));
  } else {
    button.setAttribute("title", label);
    button.setAttribute("aria-label", label);
  }
  const settle = (done, selected) => {
    const shown = done ? "__copied__" : selected ? "__ctrlc__" : word;
    captionState = shown;
    if (caption) caption.textContent = captionText({ t, getLang });
    if (done) button.setAttribute("data-done", "true");
    setTimeout(() => {
      button.removeAttribute("data-done");
      captionState = word;
      if (caption) caption.textContent = captionText({ t, getLang });
    }, done ? 1200 : 4000);
  };
  button.addEventListener("click", async () => {
    const outcome = await copyText(text, { fallback });
    settle(outcome === "copied", outcome === "selected");
  });
  return button;
}

export function commandBlock(text) {
  const code = h("code", null, text);
  return h("div", { class: "command" }, code, copyButton(text, "Copy command", { fallback: code, word: "Copy" }));
}

// ---- small formatters ---------------------------------------------------------------------

export const short = (sha) => (sha ? sha.slice(0, 8) : "");
// `plural` only appends the English plural marker; localized call sites use
// complete catalog templates instead of passing bare English words here.
export const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

// "2026-10-21" -> "Oct 21" (en/mixed) or the localized month/day form; anything else is returned untouched.
export function dayLabel(iso) {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || "");
  if (!m) return iso || "";
  if (getLang() === "zh") return t("common.date.day", { month: t(`common.date.month.${Number(m[2])}`), day: String(Number(m[3])) });
  return `${MONTHS[Number(m[2]) - 1]} ${Number(m[3])}`;
}

export function monthLabel(iso) {
  const m = /^(\d{4})-(\d{2})/.exec(iso || "");
  if (!m) return t("common.date.undated");
  if (getLang() === "zh") return t("common.date.monthYear", { month: t(`common.date.month.${Number(m[2])}`), year: m[1] });
  return `${MONTHS[Number(m[2]) - 1]} ${m[1]}`;
}

export function relTime(iso) {
  if (!iso) return "";
  const then = new Date(iso);
  if (Number.isNaN(then.getTime())) return iso;
  const seconds = Math.round((Date.now() - then.getTime()) / 1000);
  const steps = [[60, "common.date.secondsAgo"], [3600, "common.date.minutesAgo"], [86400, "common.date.hoursAgo"], [Infinity, "common.date.daysAgo"]];
  const divisors = [1, 60, 3600, 86400];
  for (let i = 0; i < steps.length; i++) {
    if (Math.abs(seconds) < steps[i][0]) {
      const value = Math.max(0, Math.round(seconds / divisors[i]));
      if (seconds < 5) return t("common.date.justNow");
      return getLang() === "zh" ? t(steps[i][1], { value }) : `${value}${["s", "m", "h", "d"][i]} ago`;
    }
  }
  return iso;
}

export function highlight(text, terms) {
  const clean = terms.map((t) => t.trim()).filter(Boolean);
  if (!clean.length) return [text];
  const escaped = clean.map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  const pattern = new RegExp(`(${escaped.join("|")})`, "gi");
  return text.split(pattern).map((part, i) => (i % 2 ? h("mark", null, part) : part));
}
