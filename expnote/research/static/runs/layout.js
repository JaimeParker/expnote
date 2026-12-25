// Runs layout: the sidebar (workspace links + SQL collections), the toolbar (search, status),
// hash links and the HTML fragments the Runs pages share. No inline handlers: links and
// buttons carry `data-nav="<hash>"` and one delegated listener per frame follows them.
import { bind, getLang, t } from "/research/i18n-research.js";
import { nav } from "/research/nav.js";
import { mathifyText } from "/research/math.js";
import { enhanceTables } from "/research/table.js";
import { clear, h, pageHead } from "/research/ui.js";
import { api, enc, esc } from "/research/runs/api.js";
import { getFieldType } from "/research/runs/field-types.js";
import { ML_RL, resolveLabel, statusesOf, templateIdOf } from "/research/runs/template-api.js";

const SVG_NS = "http://www.w3.org/2000/svg";

// Inline icon bodies (no icon font or CDN script).
export const LOCAL_ICONS = {
  "layout-dashboard": '<rect width="7" height="9" x="3" y="3" rx="1"/><rect width="7" height="5" x="14" y="3" rx="1"/><rect width="7" height="9" x="14" y="12" rx="1"/><rect width="7" height="5" x="3" y="16" rx="1"/>',
  activity: '<path d="M22 12h-4l-3 9L9 3l-3 9H2"/>',
  "file-text": '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/><path d="M10 9H8"/><path d="M16 13H8"/><path d="M16 17H8"/>',
  table: '<path d="M12 3v18"/><rect width="18" height="18" x="3" y="3" rx="2"/><path d="M3 9h18"/><path d="M3 15h18"/>',
  "arrow-left": '<path d="m12 19-7-7 7-7"/><path d="M19 12H5"/>',
  library: '<path d="m16 6 4 14"/><path d="M12 6v14"/><path d="M8 8v12"/><path d="M4 4v16"/>',
  "list-filter": '<path d="M3 4h18l-7 8v6l-4 2v-8Z"/>',
  "book-open": '<path d="M12 7v14"/><path d="M3 18a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h5a4 4 0 0 1 4 4 4 4 0 0 1 4-4h5a1 1 0 0 1 1 1v13a1 1 0 0 1-1 1h-6a3 3 0 0 0-3 3 3 3 0 0 0-3-3Z"/>',
  "line-chart": '<path d="M3 3v16a2 2 0 0 0 2 2h16"/><path d="m19 9-5 5-4-4-3 3"/>',
  "edit-3": '<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z"/>',
  save: '<path d="M15.2 3a2 2 0 0 1 1.4.6l3.8 3.8a2 2 0 0 1 .6 1.4V19a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z"/><path d="M17 21v-7a1 1 0 0 0-1-1H8a1 1 0 0 0-1 1v7"/><path d="M7 3v4a1 1 0 0 0 1 1h7"/>',
  x: '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
  database: '<ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M3 5v14a9 3 0 0 0 18 0V5"/><path d="M3 12a9 3 0 0 0 18 0"/>',
};

// Replace every `<i data-lucide="name">` under `root` with its inline SVG.
export function refreshIcons(root) {
  for (const el of root.querySelectorAll?.("i[data-lucide]") || []) {
    const body = LOCAL_ICONS[el.getAttribute("data-lucide")];
    if (!body) continue;
    const svg = document.createElementNS(SVG_NS, "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("fill", "none");
    svg.setAttribute("stroke", "currentColor");
    svg.setAttribute("stroke-width", "2");
    svg.setAttribute("stroke-linecap", "round");
    svg.setAttribute("stroke-linejoin", "round");
    svg.setAttribute("class", "expnote-icon");
    svg.setAttribute("aria-hidden", "true");
    svg.innerHTML = body;
    el.replaceWith(svg);
  }
}

// ---- hashes ----------------------------------------------------------------

// `#/run/<id>`, or `#/w/<workspace>/run/<id>` for a linked workspace.
export function hashFor(ws, ...parts) {
  const prefix = ws && ws !== "current" ? `w/${enc(ws)}/` : "";
  return `#/${prefix}${parts.map((part) => enc(part)).join("/")}`;
}

// Same hash: render again (no hashchange fires); otherwise move there.
export function go(hash) {
  if (window.location.hash === hash) {
    nav.refresh?.();
    return;
  }
  window.location.hash = hash;
}

// One delegated listener turns `[data-nav]` clicks into navigation.
export function wireNavigation(root) {
  root.addEventListener("click", (event) => {
    const target = event.target?.closest?.("[data-nav]");
    if (!target || !root.contains(target)) return;
    event.preventDefault();
    go(target.getAttribute("data-nav"));
  });
}

// ---- fragments ---------------------------------------------------------------

export const emptyKey = (key) => `<div class="empty" data-i18n="${key}">${esc(t(key))}</div>`;

// The nodes of HTML whose text the caller has escaped.
function nodesOf(html) {
  const holder = h("div");
  holder.innerHTML = html;
  return [...holder.childNodes];
}

// The head of a Runs page. `title`, `subtitle` and `stats` are HTML the caller has escaped.
export function hero(title, subtitle, stats = "") {
  return pageHead({ className: "hero", title: nodesOf(title), meta: [h("span", null, nodesOf(subtitle))], after: nodesOf(stats) });
}

// A template may declare its statuses with a tone (D8): `[{id, label?, tone?}]`. A status the
// template does not list (free text is always valid) keeps the legacy look.
const TONES = new Set(["neutral", "info", "ok", "warn", "bad"]);

// The legacy look of the three built-in statuses (the `.status-*` rules of runs.css).
const LEGACY_TONES = { running: "warn", finished: "ok", failed: "bad" };

const declaredStatus = (statuses, raw) => (Array.isArray(statuses) ? statuses.find((s) => s && s.id === raw) : null) || null;

// The words for a status: the template's label, else the shared `enum.run.*` word, else the status itself.
export function statusLabel(status, statuses = null) {
  const raw = String(status || "unknown");
  const declared = declaredStatus(statuses, raw);
  if (declared && declared.label !== undefined && declared.label !== null) return resolveLabel(declared.label);
  const key = `enum.run.${raw}`;
  return t(key) === key ? raw : t(key);
}

// The tone of a status in the badge vocabulary (neutral | info | ok | warn | bad): what the
// template declares, else the legacy look of the built-in statuses, else neutral.
export function statusTone(status, statuses = null) {
  const raw = String(status || "unknown");
  const declared = declaredStatus(statuses, raw);
  if (declared && TONES.has(declared.tone)) return declared.tone;
  return LEGACY_TONES[raw.toLowerCase()] || "neutral";
}

export function statusBadge(status, statuses = null) {
  const raw = String(status || "unknown");
  const declared = declaredStatus(statuses, raw);
  const tone = declared && TONES.has(declared.tone) ? ` data-tone="${declared.tone}"` : "";
  return `<span class="badge status-${esc(raw.toLowerCase())}" data-run-status="${esc(raw)}"${tone}>${esc(statusLabel(raw, statuses))}</span>`;
}

export function formatBytes(bytes) {
  const value = Number(bytes || 0);
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${(value / 1024 / 1024).toFixed(1)} MB`;
}

export const idForRun = (row) => row.id || row.run_id;

// `col` hints the column kind to the table component: "id" and "fit" hug their content,
// "text" shares the remaining width.
const th = (key, col = "") => `<th${col ? ` data-col="${col}"` : ""} data-i18n="${key}">${esc(t(key))}</th>`;
const navButton = (hash, inner, title = "") => `<button class="link-button"${title ? ` title="${esc(title)}"` : ""} data-nav="${esc(hash)}">${inner}</button>`;

// ---- run lists: the columns come from the template (3.1 ColumnDef) ---------------------------

const COL_HINTS = new Set(["id", "fit", "num", "text"]);

// The default list (the ml-rl columns, from the one built-in ml-rl template): what a template
// without `list.columns`, and a list that mixes templates, shows.
const DEFAULT_COLUMNS = ML_RL.list.columns;

// What a list row holds for a ColumnDef `source`.
function sourceValue(row, source) {
  if (source.startsWith("metadata:")) return (row.metadata || {})[source.slice("metadata:".length)];
  if (source === "id") return idForRun(row);
  if (source === "topic") return row.topic_title;
  return row[source];
}

const headerOf = (column) => {
  const label = column.label;
  const hint = COL_HINTS.has(column.col) ? ` data-col="${column.col}"` : "";
  if (typeof label === "string" && label.startsWith("@")) return `<th${hint} data-i18n="${esc(label.slice(1))}">${esc(resolveLabel(label))}</th>`;
  return `<th${hint}>${esc(resolveLabel(label))}</th>`;
};

// One cell. `render`: run-link | status | math-text | text | a field type id.
function cellOf(row, column, ws, statuses) {
  const cellAttr = `data-cell="${esc(column.id)}"`;
  const value = sourceValue(row, column.source);
  switch (column.render) {
    case "run-link": return `<td ${cellAttr}>${navButton(hashFor(ws, "run", idForRun(row)), `<code>${esc(idForRun(row))}</code>`, idForRun(row))}</td>`;
    case "status": return `<td ${cellAttr}>${statusBadge(value, statuses)}</td>`;
    case "math-text": return `<td ${cellAttr} data-math-text>${row[`${column.source}_html`] || esc(value)}</td>`;
    case "text": case undefined: case null: {
      const plain = value !== null && typeof value === "object" ? getFieldType("json").format(value) : value;
      return `<td ${cellAttr}>${esc(plain ?? "")}</td>`;
    }
    default: {
      if (value === undefined || value === null || value === "") return `<td ${cellAttr}></td>`;
      const def = { key: column.source.replace(/^metadata:/, ""), type: column.render, ...(column.def || {}) };
      return `<td ${cellAttr}>${esc(getFieldType(column.render).format(value, def, getLang()))}</td>`;
    }
  }
}

// `view` = `{ byId }` from templatesForRows (resolved templates by id), or null for a list of
// plain ml-rl runs. Rows of one template use its `list.columns`; a list that mixes templates
// uses the default columns, with each row's status shown in its own template's statuses.
export function topicRunTable(rows, ws, view = null) {
  if (!rows.length) return emptyKey("runs.table.noRuns");
  const ids = new Set(rows.map(templateIdOf));
  const template = (ids.size === 1 && view?.byId?.get([...ids][0])) || null;
  const hidden = new Set((template && template.hide) || []);
  const declared = template && template.list && template.list.columns;
  const columns = (declared && declared.length ? declared : DEFAULT_COLUMNS).filter((c) => !hidden.has(c.source));
  const statusesFor = (row) => statusesOf(view?.byId?.get(templateIdOf(row)));
  const body = rows.map((r) => `<tr>${columns.map((c) => cellOf(r, c, ws, statusesFor(r))).join("")}</tr>`).join("");
  return `<table data-table="topic-runs"><thead><tr>${columns.map(headerOf).join("")}</tr></thead><tbody>${body}</tbody></table>`;
}

export function docRunTable(rows, ws) {
  if (!rows.length) return emptyKey("runs.table.noRelatedRuns");
  const showRole = rows.some((r) => String(r.role || "").trim());
  const showNote = rows.some((r) => String(r.note || "").trim());
  const headers = [th("runs.table.run", "id"), showRole ? th("runs.table.role", "text") : "", showNote ? th("runs.table.note", "text") : "", th("runs.table.status", "fit"), th("runs.table.purpose", "text"), th("runs.table.result", "text")].join("");
  const body = rows.map((r) => `<tr><td data-cell="run">${navButton(hashFor(ws, "run", r.run_id), `<code>${esc(r.run_id)}</code>`, r.run_id)}</td>${showRole ? `<td data-cell="role" data-math-text>${r.role_html || esc(r.role || "")}</td>` : ""}${showNote ? `<td data-cell="note" data-math-text>${r.note_html || esc(r.note || "")}</td>` : ""}<td data-cell="status">${statusBadge(r.status)}</td><td data-cell="purpose" data-math-text>${r.purpose_html || esc(r.purpose)}</td><td data-cell="result" data-math-text>${r.result_html || esc(r.result)}</td></tr>`).join("");
  return `<table data-table="doc-runs"><thead><tr>${headers}</tr></thead><tbody>${body}</tbody></table>`;
}

export function docTable(rows, ws) {
  if (!rows.length) return emptyKey("runs.table.noDocs");
  const body = rows.map((d) => `<tr><td data-cell="doc">${navButton(hashFor(ws, "doc", d.id), `<code>${esc(d.id)}</code>`)}<br>${esc(d.title)}</td><td data-cell="collection">${esc(d.collection_title || "")}</td><td data-cell="updated">${esc(d.updated_at || "")}</td></tr>`).join("");
  return `<table data-table="docs"><thead><tr>${th("runs.table.doc", "text")}${th("runs.table.collection", "text")}${th("runs.table.updated", "fit")}</tr></thead><tbody>${body}</tbody></table>`;
}

// A long summary shows its first two lines; the whole text is the cell's tooltip.
const clamped = (text) => (text ? `<span class="clamp-2" title="${esc(text)}">${esc(text)}</span>` : "");

export function benchmarkTable(rows) {
  if (!rows.length) return emptyKey("runs.benchmarks.empty");
  const body = rows.map((b) => `<tr><td data-cell="title">${navButton(hashFor(null, "benchmark", b.id), esc(b.title || b.id))}</td><td data-cell="id"><code>${esc(b.id)}</code></td><td data-cell="summary">${clamped(b.summary)}</td><td data-cell="updated">${esc(String(b.updated_at || "").slice(0, 10))}</td></tr>`).join("");
  return `<table data-table="benchmarks"><thead><tr>${th("runs.table.benchmark", "text")}${th("runs.table.id", "id")}${th("runs.table.summary", "text")}${th("runs.table.updated", "fit")}</tr></thead><tbody>${body}</tbody></table>`;
}

// The collections of the Runs home: one row each, with how much each holds. `/api/collections`
// sends the counts and the last activity; a server without them leaves those cells empty.
export function collectionTable(rows) {
  if (!rows.length) return emptyKey("runs.nav.noCollections");
  const count = (value) => (value === undefined || value === null ? "" : String(value));
  const body = rows.map((m) => `<tr><td data-cell="title">${navButton(hashFor(null, "collection", m.id), esc(m.title))}</td><td data-cell="id"><code>${esc(m.id)}</code></td><td data-cell="summary">${m.summary ? esc(m.summary) : `<span class="muted" data-i18n="runs.common.noSummary">${esc(t("runs.common.noSummary"))}</span>`}</td><td data-cell="topics">${count(m.topic_count)}</td><td data-cell="runs">${count(m.run_count)}</td><td data-cell="updated">${esc(String(m.last_activity_at || m.updated_at || "").slice(0, 10))}</td></tr>`).join("");
  return `<table data-table="collections"><thead><tr>${th("runs.table.collection", "text")}${th("runs.table.id", "id")}${th("runs.table.summary", "text")}${th("runs.table.topics", "num")}${th("runs.table.runs", "num")}${th("runs.table.lastActivity", "fit")}</tr></thead><tbody>${body}</tbody></table>`;
}

// ---- Collection list (the sidebar) -------------------------------------------------------

let collectionsPromise = null;
let collectionsAt = 0;
const COLLECTIONS_TTL_MS = 30_000;

export function ensureCollections(signal) {
  if (!collectionsPromise || Date.now() - collectionsAt > COLLECTIONS_TTL_MS) {
    collectionsAt = Date.now();
    collectionsPromise = api("/api/collections", { signal }).catch((error) => { collectionsPromise = null; throw error; });
  }
  return collectionsPromise;
}

export function forgetCollections() { collectionsPromise = null; }

// ---- frame -----------------------------------------------------------------

const routeOf = (hash) => {
  const clean = String(hash || "#/").split("?")[0];
  return clean === "#/" || clean === "" ? "#/collections" : clean;
};

function sideNavItem(route, icon, key) {
  return `<button class="nav-item" data-route="${route}" data-nav="${route}"><i data-lucide="${icon}"></i><span class="nav-text" data-i18n="${key}">${esc(t(key))}</span></button>`;
}

function toolButton(route, icon, key) {
  return `<button class="top-button" data-route="${route}" data-nav="${route}"><i data-lucide="${icon}"></i><span data-i18n="${key}">${esc(t(key))}</span></button>`;
}

function collectionNavHtml(collections) {
  if (!collections.length) return `<div class="empty" data-i18n="runs.nav.noCollections">${esc(t("runs.nav.noCollections"))}</div>`;
  return collections.map((m) => `<button class="nav-item" data-route="${hashFor(null, "collection", m.id)}" data-nav="${hashFor(null, "collection", m.id)}"><i data-lucide="database"></i><span class="nav-text">${esc(m.title)}<code>${esc(m.id)}</code></span></button>`).join("");
}

export function markActive(root, hash = window.location.hash) {
  const current = routeOf(hash);
  for (const el of root.querySelectorAll("[data-route]")) {
    const on = el.getAttribute("data-route") === current;
    el.classList.toggle?.("active", on);
    if (el.classList.toggle === undefined) el.setAttribute("class", `${String(el.getAttribute("class") || "").replace(/\s*\bactive\b/g, "")}${on ? " active" : ""}`);
  }
}

// Statuses a template declares can be filtered too: add the ones the select does not have yet.
export function addStatusOptions(select, statuses) {
  if (!select) return;
  const have = new Set(Array.from(select.querySelectorAll("option")).map((o) => o.getAttribute("value")));
  for (const entry of statuses || []) {
    if (!entry || !entry.id || have.has(entry.id)) continue;
    have.add(entry.id);
    const text = entry.label !== undefined && entry.label !== null ? resolveLabel(entry.label) : entry.id;
    select.append(h("option", { value: entry.id }, text));
  }
}

// The shell of every Runs page: `{ node, main }`. `params` seeds the search/status inputs;
// changing them navigates to the matching list, so the URL always says what is shown.
export function runsFrame({ params, signal } = {}) {
  const node = h("div", { class: "runs-view" });
  const side = h("aside", { class: "runs-side", "aria-label": t("runs.nav.workspace") });
  bind(side, "aria-label", (api) => api.t("runs.nav.workspace"));
  side.innerHTML = `<p class="label" data-i18n="runs.nav.workspace">${esc(t("runs.nav.workspace"))}</p>${sideNavItem("#/collections", "layout-dashboard", "runs.nav.overview")}${sideNavItem("#/runs", "activity", "runs.nav.allRuns")}${sideNavItem("#/docs", "file-text", "runs.nav.allDocs")}${sideNavItem("#/benchmarks", "table", "runs.nav.allBenchmarks")}<p class="label" data-i18n="runs.nav.collections">${esc(t("runs.nav.collections"))}</p><div class="collection-nav"></div>`;
  const toolbar = h("div", { class: "toolbar" });
  toolbar.innerHTML = `<div class="toolbar-group"><button class="top-button" type="button" data-action="back"><i data-lucide="arrow-left"></i><span data-i18n="runs.toolbar.back">${esc(t("runs.toolbar.back"))}</span></button></div><div class="toolbar-group">${toolButton("#/collections", "library", "runs.toolbar.collections")}${toolButton("#/runs", "list-filter", "runs.toolbar.runs")}${toolButton("#/docs", "book-open", "runs.toolbar.docs")}${toolButton("#/benchmarks", "table", "runs.toolbar.benchmarks")}</div>`;
  const search = h("input", { type: "search", class: "runs-search", placeholder: t("runs.search.placeholder"), "aria-label": t("runs.search.placeholder") });
  bind(search, "placeholder", (api) => api.t("runs.search.placeholder"));
  const status = h("select", { class: "runs-status", "aria-label": t("runs.status.any") });
  for (const value of ["", "running", "finished", "failed"]) {
    const option = h("option", { value }, value ? t(`runs.status.${value}`) : t("runs.status.any"));
    status.append(option);
  }
  search.value = params?.get?.("q") || "";
  // Free-text statuses are valid: a `?status=` the list does not know keeps its own option.
  const wanted = params?.get?.("status") || "";
  if (wanted) addStatusOptions(status, [{ id: wanted }]);
  status.value = wanted;
  toolbar.append(search, status);
  const main = h("div", { class: "runs-body", id: "view" });
  node.append(side, h("div", { class: "runs-main" }, toolbar, main));
  wireNavigation(node);
  toolbar.querySelector('[data-action="back"]').addEventListener("click", () => window.history.back());
  // Filtering is navigation: a list route with the query, so back/forward and reload agree.
  const filter = () => {
    const route = routeOf(window.location.hash);
    if (route === "#/benchmarks" || route.startsWith("#/benchmark/")) return;
    const query = new URLSearchParams();
    if (search.value) query.set("q", search.value);
    const docs = route === "#/docs";
    if (!docs && status.value) query.set("status", status.value);
    const text = query.toString();
    go(`${docs ? "#/docs" : "#/runs"}${text ? `?${text}` : ""}`);
  };
  search.addEventListener("change", filter);
  status.addEventListener("change", filter);
  refreshIcons(node);
  markActive(node);
  ensureCollections(signal).then((collections) => {
    const box = side.querySelector(".collection-nav");
    if (!box) return;
    box.innerHTML = collectionNavHtml(collections);
    refreshIcons(box);
    markActive(node);
  }).catch(() => {
    const box = side.querySelector(".collection-nav");
    if (box) box.innerHTML = collectionNavHtml([]);
  });
  return { node, main, side, toolbar, status };
}

// Every Runs table is a framed list: one component sizes the columns from the cell text.
export const enhanceRunsTables = (target) => enhanceTables(target, { layout: "fill", frame: true });

// Draws `html` in `target`, under `head` (a `hero()`) when the page has one.
export function paint(target, html, head = null) {
  target.innerHTML = html;
  if (head) target.insertBefore(head, target.firstChild);
  mathifyText(target);
  enhanceRunsTables(target);
  refreshIcons(target);
}

export { clear };
