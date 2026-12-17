// A SQLite document (Runs "Docs"): the shared reader (outline, KaTeX, Mermaid, images)
// plus in-place editing, `{{chart:id}}` charts and the runs frame around it.
import { EditableDocPage } from "/research/editable-doc-page.js";
import { t } from "/research/i18n-research.js";
import { mathifyText } from "/research/math.js";
import { h } from "/research/ui.js";
import { api, enc, esc, localizedError, patchJson } from "/research/runs/api.js";
import { loadDocCharts } from "/research/runs/charts.js";
import { docRunTable, enhanceRunsTables, hero, refreshIcons, runsFrame, wireNavigation } from "/research/runs/layout.js";

const T = (key, params) => esc(t(key, params));

function fragment(html) {
  const node = h("div", { class: "runs-fragment" });
  node.innerHTML = html;
  mathifyText(node);
  refreshIcons(node);
  return node;
}

export class SqliteDocPage extends EditableDocPage {
  constructor(ctx) {
    super(ctx, { pageClass: "runs-doc" });
    this.ws = ctx?.ws || null;
    this.frame = null;
  }

  titleOf(env) { return env?.title || env?.id || ""; }
  outlineStoreKey() { return "doc.outlineHidden.runs"; }

  async fetch() {
    return api(`/api/docs/${enc(this.ctx.arg)}`, { signal: this.ctx?.signal, ws: this.ws });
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
  header(env) {
    const edit = this.canEdit(env)
      ? `<div class="record-actions"><button class="top-button" type="button" data-action="edit"><i data-lucide="edit-3"></i><span data-i18n="runs.actions.edit">${T("runs.actions.edit")}</span></button><span class="edit-status" id="docEditStatus"></span></div>`
      : "";
    const notice = env.readonly ? `<p class="muted readonly-note" data-i18n="runs.workspace.readonly">${T("runs.workspace.readonly", { name: env.workspace_key || "" })}</p>` : "";
    const node = fragment(`${hero(esc(env.title), `<code>${esc(env.id)}</code> ${esc(env.collection_title || "")}`)}${notice}${edit}`);
    node.querySelector('[data-action="edit"]')?.addEventListener("click", () => this.beginEdit());
    return node;
  }

  // Related runs sit between the header and the body, as they always did.
  placeCards(env, content) {
    const wrap = h("div", { class: "doc-related" });
    wrap.innerHTML = `<h2 data-i18n="runs.doc.relatedRuns">${T("runs.doc.relatedRuns")}</h2>${docRunTable(env.runs || [], env.readonly ? env.workspace_key : null)}`;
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
  save(payload) { return patchJson(`/api/docs/${enc(this.env.id)}`, payload); }
  errorText(error) { return localizedError(error); }

  // The reader's node is mounted inside the frame; research.js mounts the frame.
  async start() {
    await this.load();
    this.readerHost.append(this.node);
    return { node: this.frame.node, title: this.titleText, page: this, dispose: () => this.destroy() };
  }
}
