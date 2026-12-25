// A SQLite document (Runs "Docs"): the shared reader (outline, KaTeX, Mermaid, images),
// annotations kept in the workspace's own `annotations.sqlite` sidecar, in-place editing,
// `{{chart:id}}` charts and the runs frame around it.
//
//   AnnotatableDocPage -> DocumentsApiPage = withEditing(AnnotatableDocPage) -> SqliteDocPage
//
// What the page offers follows `capabilities.annotate` / `capabilities.edit` (the user's
// Documents switches, and a linked workspace is read-only).
import { DocumentsApiPage } from "/research/editable-doc-page.js";
import { t } from "/research/i18n-research.js";
import { mathifyText } from "/research/math.js";
import { h } from "/research/ui.js";
import { api, enc, esc, localizedError, patchJson } from "/research/runs/api.js";
import { loadDocCharts } from "/research/runs/charts.js";
import { docRunTable, enhanceRunsTables, hashFor, hero, refreshIcons, runsFrame, wireNavigation } from "/research/runs/layout.js";

const T = (key, params) => esc(t(key, params));

// ---- links and backlinks (schema 8 `doc_links`) ------------------------------------------------
// A clickable workspace item; the click is the delegated `[data-nav]` handler of `wireNavigation`.
const navLink = (hash, inner, title = "") => `<button class="link-button"${title ? ` title="${esc(title)}"` : ""} data-nav="${esc(hash)}">${inner}</button>`;
// A linked (read-only) workspace opens only its runs and docs; its benchmarks and collections have no route.
const hasRoute = (ws, kind) => !ws || kind === "run" || kind === "doc";
const atLine = (line) => `<span class="muted doc-link-line">${T("runs.doc.links.line", { line: Number(line) || 1 })}</span>`;
const sectionOf = (section) => (section ? ` <span class="muted">› ${esc(section)}</span>` : "");

function outgoingItem(link, ws) {
  const written = esc(link.label || link.target_raw || link.raw || "");
  const where = `${sectionOf(link.section)} ${atLine(link.line_no)}`;
  if (link.resolution === "ambiguous") {
    const options = (link.candidates || []).map((c) => {
      const kind = c.kind || "doc";
      const inner = `<code>${esc(c.id)}</code> ${esc(c.title || "")}`;
      return hasRoute(ws, kind) ? navLink(hashFor(ws, kind, c.id), inner) : `<span class="wl">${inner}</span>`;
    }).join(" ");
    const note = t("runs.doc.links.ambiguous", { count: (link.candidates || []).length });
    return `<li data-resolution="ambiguous"><span class="wl ambiguous" title="${esc(note)}">${written}</span>${where}<span class="muted">${esc(note)}</span>${options ? `<span class="doc-link-candidates">${options}</span>` : ""}</li>`;
  }
  // A thing of the research project (a plan, a decision, a document): the server names its page.
  if (link.target_id && /^\/(?!\/)/.test(link.href || "")) {
    const name = esc(link.label || link.target_title || link.target_id);
    const how = link.resolution === "title" ? `<span class="muted">${T("runs.doc.links.byTitle")}</span>` : "";
    return `<li data-resolution="${esc(link.resolution)}"><a class="wl typed ${esc(link.target_kind || "")}" data-ref="${esc(link.target_id)}" href="${esc(link.href)}">${name}</a> <code>${esc(link.target_id)}</code>${sectionOf(link.section)} ${atLine(link.line_no)}${how}</li>`;
  }
  if (link.target_kind && link.target_id && hasRoute(ws, link.target_kind)) {
    const name = esc(link.label || link.target_title || link.target_id);
    const how = link.resolution === "title" ? `<span class="muted">${T("runs.doc.links.byTitle")}</span>` : "";
    return `<li data-resolution="${esc(link.resolution)}">${navLink(hashFor(ws, link.target_kind, link.target_id), name)} <code>${esc(link.target_id)}</code>${sectionOf(link.section)} ${atLine(link.line_no)}${how}</li>`;
  }
  if (link.target_kind && link.target_id) {
    return `<li data-resolution="${esc(link.resolution)}"><span class="wl">${esc(link.label || link.target_title || link.target_id)}</span> <code>${esc(link.target_id)}</code>${where}</li>`;
  }
  return `<li data-resolution="missing"><span class="wl missing" title="${T("runs.doc.links.missing")}">${written}</span>${where}<span class="muted">${T("runs.doc.links.missing")}</span></li>`;
}

function incomingItem(link, ws) {
  return `<li>${navLink(hashFor(ws, "doc", link.src_doc_id), esc(link.title || link.src_doc_id))} <code>${esc(link.src_doc_id)}</code>${sectionOf(link.section)} ${atLine(link.line_no)}</li>`;
}

// "Links / Referenced by": where this document links to and which live documents link here. Nothing
// is drawn when there are neither.
export function docLinksCard(env) {
  const links = Array.isArray(env?.links) ? env.links : [];
  const back = Array.isArray(env?.backlinks) ? env.backlinks : [];
  if (!links.length && !back.length) return "";
  const ws = env.readonly ? env.workspace_key : null;
  const group = (key, count, items) => (count ? `<div class="doc-links-group" data-links="${key}"><h3>${T(`runs.doc.links.${key}`)} <span class="muted">(${count})</span></h3><ul>${items}</ul></div>` : "");
  return `<section class="doc-links card"><h2 data-i18n="runs.doc.links.title">${T("runs.doc.links.title")}</h2>${group("outgoing", links.length, links.map((l) => outgoingItem(l, ws)).join(""))}${group("incoming", back.length, back.map((l) => incomingItem(l, ws)).join(""))}</section>`;
}

// What a save that changed the title did to the links of other documents (the server's `link_updates`).
export function linkUpdatesNote(updates, tr = t) {
  if (!updates) return "";
  const parts = [];
  if (updates.links) parts.push(tr("runs.doc.linksUpdated", { count: updates.links, documents: tr("runs.doc.nDocuments", { count: updates.documents }) }));
  const open = (updates.unresolved || []).length;
  if (open) parts.push(tr("runs.doc.linksUnresolved", { count: open }));
  return parts.join(" ");
}

function fragment(html, head) {
  const node = h("div", { class: "runs-fragment" });
  node.innerHTML = html;
  node.insertBefore(head, node.firstChild);
  mathifyText(node);
  refreshIcons(node);
  return node;
}

export class SqliteDocPage extends DocumentsApiPage {
  // Read without its workspace sidecar the payload has no capabilities: still editable.
  static editWithoutSwitch = true;
  static docKind = "runs";
  // Resizable columns beside the Runs sidebar (runs.css .runs-doc): the outline
  // from 1081px, the annotations beside the document from 1400px (under it below).
  static readerResize = {
    storeKey: "runs.readerWidths",
    outlineMinViewport: 1081,
    sideMinViewport: 1400,
    defaults: { outline: 200, annotations: 340 },
    min: { outline: 160, annotations: 280, main: 420 },
    max: { outline: 360, annotations: 560 },
    sideLabelKey: "core.doc.resizeAnnotations",
  };
  constructor(ctx) {
    super(ctx, { pageClass: "runs-doc" });
    this.ws = ctx?.ws || null;
    this.frame = null;
  }

  titleOf(env) { return env?.title || env?.id || ""; }

  async fetch() {
    const version = this.ctx?.params?.get?.("v");
    const query = version ? `?version=${enc(version)}` : "";
    return api(`/api/docs/${enc(this.ctx.arg)}${query}`, { signal: this.ctx?.signal, ws: this.ws });
  }

  // ---- annotations: the workspace sidecar, through the research envelope routes ----------
  workspaceKey(env) { return this.ws || env?.workspace_key || "current"; }
  documentsPath(env) { return `/workspaces/${enc(this.workspaceKey(env))}/documents/runs_doc/${enc(this.ctx.arg)}`; }
  diffCacheKey(env) { return `runs_doc/${this.workspaceKey(env)}/${this.ctx.arg}`; }
  followupWriteBase() { return this.writeBase(); }
  hrefForVersion(seq) {
    let base = "";
    try { base = String(globalThis.location?.hash || "").split("?")[0]; } catch { base = ""; }
    if (!base.startsWith("#")) base = `#/doc/${enc(this.ctx.arg)}`;
    const query = new URLSearchParams();
    if (this.ws) query.set("ws", this.ws);
    if (seq !== "current") query.set("v", String(seq));
    const text = query.toString();
    return text ? `${base}?${text}` : base;
  }

  htmlOf(env) {
    if (env?.body_html && env.body_html.trim()) return env.body_html;
    return `<p class="muted" data-i18n="runs.doc.noBody">${T("runs.doc.noBody")}</p>`;
  }

  // The reader draws into `this.node`; the frame (sidebar + toolbar) wraps it.
  async render(env, token) {
    if (!this.frame) {
      this.frame = runsFrame({ params: this.ctx?.params, signal: this.ctx?.signal });
      this.frame.main.append(this.readerHost = h("div", { class: "runs-doc" }));
      wireNavigation(this.frame.node);
    }
    return super.render(env, token);
  }

  // ---- header and related runs ---------------------------------------------------------
  // The Edit button sits in the record header, as on a run record (DocumentsApiPage.canEdit).
  editPlace() { return "header"; }

  header(env) {
    const edit = this.canEdit(env)
      ? `<div class="record-actions"><button class="top-button" type="button" data-action="edit"><i data-lucide="edit-3"></i><span data-i18n="runs.actions.edit">${T("runs.actions.edit")}</span></button><span class="edit-status" id="docEditStatus"></span></div>`
      : "";
    const notice = env.readonly ? `<p class="muted readonly-note" data-i18n="runs.workspace.readonly">${T("runs.workspace.readonly", { name: env.workspace_key || "" })}</p>` : "";
    const node = fragment(`${notice}${edit}`, hero(esc(env.title), `<code>${esc(env.id)}</code> ${esc(env.collection_title || "")}`));
    node.querySelector('[data-action="edit"]')?.addEventListener("click", () => this.beginEdit());
    return node;
  }

  // Related runs sit between the header and the body, as they always did.
  placeCards(env, content) {
    const wrap = h("div", { class: "doc-related" });
    wrap.innerHTML = `<h2 data-i18n="runs.doc.relatedRuns">${T("runs.doc.relatedRuns")}</h2>${docRunTable(env.runs || [], env.readonly ? env.workspace_key : null)}${docLinksCard(env)}`;
    mathifyText(wrap);
    enhanceRunsTables(wrap);
    wireNavigation(wrap);
    return wrap;
  }

  async afterMount(env, content) {
    // A doc opened as `#/doc/<id>` that the server found in a linked workspace carries
    // that workspace's key; its charts (and assets) live there.
    const ws = this.ws || env.workspace_key || null;
    const mountCharts = () => {
      if (this.destroyed || !content.isConnected) return;
      loadDocCharts(content, env.id, ws);
    };
    if (content.isConnected) mountCharts();
    else if (typeof requestAnimationFrame === "function") requestAnimationFrame(mountCharts);
    else setTimeout(mountCharts, 0);
    refreshIcons(this.node);
  }

  // ---- editing ----------------------------------------------------------------------------
  editFields() {
    return [
      { name: "title", labelKey: "runs.doc.titleLabel", kind: "input", className: "edit-title" },
      { name: "body", labelKey: "runs.doc.body", kind: "textarea", rows: 18 },
    ];
  }
  save(payload) { return patchJson(`/api/docs/${enc(this.env.id)}`, payload, { ws: this.workspaceKey(this.env) }); }
  // A new title also rewrites the links that named the old one in other documents: say so beside Edit.
  async finishSave(saved) {
    await super.finishSave(saved);
    const note = linkUpdatesNote(saved?.link_updates);
    const status = note && this.node?.querySelector?.("#docEditStatus");
    if (status) status.textContent = note;
  }
  errorText(error) { return localizedError(error); }

  // The reader's node is mounted inside the frame; research.js mounts the frame.
  async start() {
    await this.load();
    this.readerHost.append(this.node);
    return { node: this.frame.node, title: this.titleText, page: this, dispose: () => this.destroy() };
  }
}
