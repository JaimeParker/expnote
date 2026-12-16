// Small DOM toolkit for the research GUI: element builder, status words, plan tags, panels, states.
// Text always goes through text nodes; only server-sanitised Markdown uses innerHTML.
// Layout is positioned by classes and SVG attributes only (the CSP forbids inline styles).

import { bind, formatError, getLang, has, t, tEnum } from "/research/i18n-research.js";
import { mathNodes, renderMath } from "/research/math.js";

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

export function imageUrl(projectId, name) {
  return `/api/research/projects/${enc(projectId)}/image/${enc(name)}`;
}

// ---- per-viewer conveniences (never required for correctness) --------------------------

export const store = {
  get(key, fallback = null) {
    try {
      const raw = window.localStorage.getItem(`expnote.research.${key}`);
      return raw === null || raw === undefined ? fallback : JSON.parse(raw);
    } catch {
      return fallback;
    }
  },
  set(key, value) {
    try {
      window.localStorage.setItem(`expnote.research.${key}`, JSON.stringify(value));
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

// Scroll-spy: the index marks the section the reader is in, the last one whose top has passed
// a reading line under the sticky bars; at the very bottom, the last one in view. Above the
// first section nothing is marked. Measured on scroll and resize (one frame at a time), so the
// line holds on any viewport; `disconnect` removes the listeners.
export function followSections(nav, entries) {
  if (typeof window === "undefined" || typeof window.addEventListener !== "function" || typeof window.requestAnimationFrame !== "function") return null;
  const items = nav.querySelectorAll ? [...nav.querySelectorAll(".sec-index-item:not(.sec-index-sub)")] : [];
  let frame = 0;
  const top = (el) => el.getBoundingClientRect().top;
  const mark = () => {
    frame = 0;
    if (!nav.isConnected) {
      stop();
      return;
    }
    const view = window.innerHeight || 0;
    const line = 72 + Math.min(view * 0.25, 200);
    let current = null;
    for (const e of entries) if (top(e.el) <= line) current = e;
    const root = document.documentElement;
    if (root && view + window.scrollY >= root.scrollHeight - 2) {
      const seen = entries.filter((e) => top(e.el) < view);
      if (seen.length) current = seen[seen.length - 1];
    }
    for (const b of items) {
      if (current && b.getAttribute("data-section") === current.key) b.setAttribute("aria-current", "true");
      else b.removeAttribute("aria-current");
    }
  };
  const later = () => {
    if (!frame) frame = window.requestAnimationFrame(mark);
  };
  function stop() {
    window.removeEventListener("scroll", later);
    window.removeEventListener("resize", later);
    if (frame) window.cancelAnimationFrame?.(frame);
    frame = 0;
  }
  window.addEventListener("scroll", later, { passive: true });
  window.addEventListener("resize", later, { passive: true });
  later();
  return { disconnect: stop };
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

// A collapsible block. `foldKey` remembers the open/closed choice for this viewer.
export function section(title, body, options = {}) {
  const { count, id, open = true, tone, aside, foldKey } = options;
  const remembered = foldKey ? store.get(`fold.${foldKey}`, null) : null;
  const isOpen = remembered === null ? open : remembered;
  const head = h(
    "summary",
    { class: "fold-head" },
    h("h2", null, title),
    count !== undefined && count !== null ? h("span", { class: "count", "data-tone": tone || "muted" }, String(count)) : null,
    aside || null,
  );
  const details = h("details", { class: "fold", id: id || null, open: isOpen ? true : null }, head, h("div", { class: "fold-body" }, body));
  if (foldKey) details.addEventListener("toggle", () => store.set(`fold.${foldKey}`, details.hasAttribute("open")));
  return details;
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

export function pageHead({ crumbs = [], title, chips = [], meta = [], actions }) {
  const crumbLabel = (c) => {
    const key = c.labelKey || (c.label && typeof c.label === "object" && c.label.key ? c.label.key : null);
    const params = c.labelParams || (c.label && c.label.params) || undefined;
    if (key) {
      const span = h("span", null, t(key, params));
      bind(span, "text", (api) => api.t(key, params));
      return span;
    }
    if (typeof c.label === "function") {
      const span = h("span", null, c.label({ getLang, t }));
      bind(span, "text", (api) => c.label(api));
      return span;
    }
    return c.label;
  };
  let crumbsNav = null;
  if (crumbs.length) {
    crumbsNav = h(
      "nav",
      { class: "crumbs" },
      crumbs.map((c, i) => [i ? h("span", { class: "sep", "aria-hidden": "true" }, "/") : null, c.href ? link(c.href, crumbLabel(c)) : h("span", null, crumbLabel(c))]),
    );
    bind(crumbsNav, "aria-label", (api) => api.t("common.nav.breadcrumb"));
  }
  return h(
    "div",
    { class: "page-head" },
    crumbsNav,
    h("div", { class: "title-row" }, h("h1", null, title), h("div", { class: "chips" }, chips)),
    meta.length ? h("div", { class: "meta-line" }, meta.filter(Boolean)) : null,
    h("div", { class: "actions", "data-slot": "page-actions" }, actions || null),
  );
}

export function kv(pairs) {
  return h(
    "dl",
    { class: "kv" },
    pairs.filter(([, v]) => v !== null && v !== undefined && v !== "").map(([k, v]) => [h("dt", null, k), h("dd", null, v)]),
  );
}

export function table(headers, rows, options = {}) {
  const { empty = null, className = "" } = options;
  if (!rows.length) return emptyState(empty === null || empty === undefined ? t("common.empty.default") : empty);
  return h(
    "div",
    { class: "table-wrap" },
    h(
      "table",
      { class: className },
      h("thead", null, h("tr", null, headers.map((t) => h("th", { scope: "col" }, t)))),
      h("tbody", null, rows.map((cells) => h("tr", null, cells.map((c) => h("td", null, c))))),
    ),
  );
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

const NUMERIC_CELL = /^[+\-−]?(?:\d+(?:,\d{3})*(?:\.\d+)?|\.\d+)(?:e[+-]?\d+)?%?$/i;
const SHORT_TOKEN = /^[a-z0-9_.:/()+-]{1,24}$/i;
const MISSING_VALUE = /^(?:[—–-]|n\/a)$/i;

// ---- column sizing: a per-column character budget from the cell text -------------------
// Budgets are in `ch`. Text columns follow their typical (75th percentile) cell and lean
// a little toward the longest, capped so long cells wrap instead of widening the table;
// numeric/compact columns fit their widest cell. Markup never counts (textContent), CJK
// counts double. Nothing here hides text: cells wrap, and the wrapper scrolls as a last
// resort.
export const TABLE_BUDGET = { textMin: 6, textMax: 40, fitMin: 3, fitMax: 18, cellCap: 120, padEm: 1.4 };
const WIDE_CHAR = /[\u1100-\u115f\u2e80-\ua4cf\uac00-\ud7a3\uf900-\ufaff\ufe30-\ufe6f\uff00-\uff60\uffe0-\uffe6\u{20000}-\u{3fffd}]/u;

export function textUnits(text) {
  let units = 0;
  for (const char of String(text ?? "")) units += WIDE_CHAR.test(char) ? 2 : 1;
  return units;
}

// columns: [{ kind: "text"|"compact"|"numeric", header, cells: [text] }] -> [{ ch, fit }]
export function columnBudgets(columns) {
  const { textMin, textMax, fitMin, fitMax, cellCap } = TABLE_BUDGET;
  const clamp = (value, low, high) => Math.min(high, Math.max(low, value));
  return columns.map(({ kind, header, cells }) => {
    const lengths = cells.map((cell) => Math.min(cellCap, textUnits(String(cell ?? "").replace(/\s+/g, " ").trim())))
      .sort((a, b) => a - b);
    const widest = lengths.length ? lengths[lengths.length - 1] : 0;
    const word = Math.max(0, ...String(header ?? "").split(/\s+/).map(textUnits));
    if (kind !== "text") return { ch: clamp(Math.max(widest, word) + 1, fitMin, fitMax), fit: true };
    const typical = lengths.length ? lengths[Math.ceil(0.75 * (lengths.length - 1))] : 0;
    const budget = Math.round(typical + 0.25 * (widest - typical));
    return { ch: clamp(budget, Math.max(textMin, Math.min(word, 12)), textMax), fit: false };
  });
}

const CONTROL_TAGS = new Set(["TEXTAREA", "INPUT", "SELECT"]);

// Apply the budgets with CSSOM (never a style attribute, so the strict CSP holds): a
// width hint on every <col>, and the table's preferred width on its wrapper.
function sizeColumns(grid, scroll, budgets) {
  const { padEm } = TABLE_BUDGET;
  const colgroup = h("colgroup");
  for (const { ch } of budgets) {
    const col = h("col");
    col.style.setProperty("width", `calc(${ch}ch + ${padEm}em)`);
    colgroup.append(col);
  }
  grid.insertBefore(colgroup, grid.firstChild);
  const total = budgets.reduce((sum, { ch }) => sum + ch, 0);
  scroll.style.setProperty("--tbl-pref", `calc(${total}ch + ${(budgets.length * padEm).toFixed(1)}em)`);
  scroll.setAttribute("data-sized", "1");
}

export function readingTable(grid, title = "Table", heading) {
  const effectiveHeading = heading !== undefined ? heading : title && title !== "Table" ? title : "";
  const groups = Array.from(grid.children);
  const head = groups.find((group) => group.tagName === "THEAD")?.children[0];
  const rows = groups.filter((group) => group.tagName === "TBODY")
    .flatMap((group) => Array.from(group.children));
  const columns = [];
  let sizable = Boolean(head) && !groups.some((group) => group.tagName === "COLGROUP");
  for (const [index, header] of Array.from(head?.children || []).entries()) {
    const cells = rows.map((row) => row.children[index]).filter(Boolean);
    const values = cells.map((cell) => cell.textContent.trim())
      .filter((value) => value && !MISSING_VALUE.test(value));
    let kind = "text";
    if (!cells.some((cell) => cell.children[0]?.tagName === "TEXTAREA") && values.length) {
      if (values.every((value) => NUMERIC_CELL.test(value))) kind = "numeric";
      else if (values.every((value) => SHORT_TOKEN.test(value))) kind = "compact";
    }
    header.setAttribute("scope", "col");
    for (const cell of [header, ...cells]) cell.setAttribute("data-column", kind);
    if ([header, ...cells].some((cell) => Number(cell.colSpan) > 1 || Array.from(cell.children).some((child) => CONTROL_TAGS.has(child.tagName)))) sizable = false;
    columns.push({ kind, header: header.textContent, cells: cells.map((cell) => cell.textContent) });
  }
  const scroll = h("div", { class: "reading-table", tabindex: "0", role: "region", "aria-label": title });
  bind(scroll, "aria-label", (api) => effectiveHeading ? api.t("common.table.regionHeading", { heading: effectiveHeading }) : api.t("common.table.region"));
  grid.replaceWith(scroll);
  scroll.append(grid);
  if (sizable && columns.length) sizeColumns(grid, scroll, columnBudgets(columns));
  return scroll;
}

// Images the server itself serves (research attachments, Runs doc assets, and any
// prefix the static demo registers) get the figure wrapper and the enlarge viewer.
// The one definition ui.js and image-viewer.js share.
const LOCAL_IMAGE_PATTERNS = [/^\/api\/research\//, /^\/api\/docs\/[^/?#]+\/assets\//];
export function isTrustedLocalImage(src) {
  if (typeof src !== "string" || !src) return false;
  if (LOCAL_IMAGE_PATTERNS.some((pattern) => pattern.test(src))) return true;
  const extra = globalThis.__EXPNOTE_LOCAL_IMAGE_PREFIXES__;
  return Array.isArray(extra) && extra.some((prefix) => typeof prefix === "string" && prefix && src.startsWith(prefix));
}

function formatFigure(image) {
  const src = image.getAttribute("src");
  if (!isTrustedLocalImage(src)) return;
  let media = image.closest("a");
  if (!media) {
    const name = (image.alt || "image").split("/").pop();
    media = h("a", { href: src, class: "image-trigger", target: "_blank", rel: "noopener", "aria-label": `Enlarge ${name}` });
    bind(media, "aria-label", (api) => api.t("common.image.enlarge", { name }));
    image.replaceWith(media);
    media.append(image);
  }
  const paragraph = media.parentElement;
  if (paragraph?.tagName !== "P" || paragraph.firstElementChild !== media) return;
  const captionNodes = Array.from(paragraph.childNodes)
    .filter((node) => node !== media && (node.nodeType === 1 || node.textContent.trim()));
  if (captionNodes.length > 1 || (captionNodes.length === 1 && captionNodes[0].tagName !== "EM")) return;
  const figure = h("figure");
  paragraph.replaceWith(figure);
  figure.append(media);
  const caption = captionNodes[0] || image.title;
  if (caption) figure.append(h("figcaption", null, caption));
}

// `mermaid: false` leaves ```mermaid fences as code: documents whose DOM is anchored by
// annotations keep their authored structure.
export function prose(html, className = "", { mermaid = true } = {}) {
  const box = h("div", { class: `prose ${className}`.trim() });
  box.innerHTML = html || "";
  if (mermaid && box.querySelector?.("code")) {
    import("/research/mermaid-view.js")
      .then((view) => { if (view.mermaidFences(box).length) view.mountMarkdownMermaid(box); })
      .catch(() => {});
  }
  let heading = "";
  for (const block of box.querySelectorAll?.("h1, h2, h3, h4, h5, h6, table") || []) {
    if (block.tagName === "TABLE") readingTable(block, heading ? `Table · ${heading}` : "Table", heading);
    else heading = block.textContent.trim();
  }
  for (const image of box.querySelectorAll?.("img") || []) formatFigure(image);
  // Exposed so a reload can await the (sliced) math pass before swapping
  // the new tree in; renderMath never rejects, so this always settles.
  box._mathReady = renderMath(box);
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

// Copies `text`. `fallback` is the node to select when the clipboard API refuses; `word` shows a visible label.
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
  const settle = (done, failed) => {
    const shown = done ? "__copied__" : failed ? "__ctrlc__" : word;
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
    try {
      await navigator.clipboard.writeText(text);
      settle(true, false);
    } catch {
      /* clipboard unavailable: select the text instead so Ctrl+C works */
      settle(false, Boolean(fallback && selectContents(fallback)));
    }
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
