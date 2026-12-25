// Template-driven run page (contract 9.4). The page resolves the run's template, builds the
// hero, then gives every section whose `when` holds a host (`<section class="markdown">` +
// `<h2>` + `<div class="section-body">`) and mounts its registered component into it. It owns
// the edit form (sections with `editable`), the dirty guard and the 409 banner,
// for every run template including `ml-rl`; components never write data in Phase 1.
//
// Layers: static helpers (ui.js, table.js, ...) -> RunComponent/registry -> concrete components.
// This file only wires them to a run; it knows no component by name.
import { bind, getLang, t } from "/research/i18n-research.js";
import { copyMessage, copyText, h, prose } from "/research/ui.js";
import { enhanceTables, fitTable, refitTable } from "/research/table.js";
import { mathifyText, renderMath } from "/research/math.js";
import { createDiagramCanvas, openDiagramDialog } from "/research/diagram-canvas.js";
import { onThemeChange, readThemePalette } from "/research/theme-runtime.js";
import { AppError, enc, esc, localizedError, patchJson, withWorkspace } from "/research/runs/api.js";
import { renderPlot } from "/research/runs/charts.js";
import { hero, paint, refreshIcons, statusBadge } from "/research/runs/layout.js";
import { RunsPage } from "/research/runs/page.js";
import * as registry from "/research/runs/registry.js";
import { getFieldType } from "/research/runs/field-types.js";
import { DEFAULT_TEMPLATE_ID, loadTemplates, pickTemplate, resolveLabel, statusesOf } from "/research/runs/template-api.js";

const BASE_FIELDS = new Set(["id", "purpose", "relation", "result", "analysis", "status", "collection_title", "topic_title"]);
const TEXT_FIELDS = new Set(["purpose", "relation", "result", "analysis"]); // what PATCH accepts today
const DOM_ID = /^[A-Za-z][\w-]*$/;

// ---- predicates (3.1 `when`) ---------------------------------------------------------------

const present = (value) => {
  if (value === undefined || value === null || value === "") return false;
  if (Array.isArray(value)) return value.length > 0;
  if (typeof value === "object") return Object.keys(value).length > 0;
  return true;
};
const same = (a, b) => (a !== null && typeof a === "object") || (b !== null && typeof b === "object") ? JSON.stringify(a) === JSON.stringify(b) : String(a) === String(b);

// `value(key)` is the base field or flat metadata value. A predicate this build cannot read
// shows its section: a visible section is easier to notice than a silently hidden one.
export function holds(predicate, value) {
  if (!predicate || typeof predicate !== "object") return true;
  if ("present" in predicate) return present(value(predicate.present));
  if ("absent" in predicate) return !present(value(predicate.absent));
  if ("equals" in predicate) return Array.isArray(predicate.equals) && same(value(predicate.equals[0]), predicate.equals[1]);
  if ("any" in predicate) return Array.isArray(predicate.any) && predicate.any.some((p) => holds(p, value));
  if ("all" in predicate) return Array.isArray(predicate.all) && predicate.all.every((p) => holds(p, value));
  return true;
}

export const valueOf = (run, key) => (BASE_FIELDS.has(key) ? run[key] : (run.metadata || {})[key]);

// ---- sections ----------------------------------------------------------------------------------

// The base field a section shows (`options.field`), or the base field its component stands for.
const baseFieldOf = (section) => (section.options && section.options.field) || (section.component === "metadata" ? "metadata" : null);

// A hidden base field (`hide`) removes the sections that show it.
const hiddenByTemplate = (template, section) => {
  const field = baseFieldOf(section);
  return Boolean(field && (template.hide || []).includes(field));
};

const titleOf = (template, section) => {
  const field = baseFieldOf(section);
  if (field && template.labels && template.labels[field] !== undefined) return template.labels[field];
  return section.title === undefined ? null : section.title;
};

function titleNode(label) {
  if (typeof label === "string" && label.startsWith("@")) {
    const key = label.slice(1);
    return h("h2", { "data-i18n": key }, t(key));
  }
  return bind(h("h2", null), "text", (api) => resolveLabel(label, api.getLang(), api.t));
}

// The ctx of 9.2 members that need the run and template. Frozen; the page builds a fresh one
// for each render (and `update(ctx)` hands a fresh one to a mounted component).
function openImage(image) {
  if (image && typeof image.dispatchEvent === "function" && typeof MouseEvent === "function") {
    image.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true }));
  }
}

const HELPERS = Object.freeze({
  esc, h, prose, copyText, copyMessage, enhanceTables, fitTable, refitTable, openImage,
  createDiagramCanvas, openDiagramDialog,
  // `$...$` in server-rendered text (`data-math-text`) becomes math spans first, then KaTeX.
  typesetMath: (root) => { mathifyText(root); return renderMath(root); },
  renderPlot, statusBadge,
});

export class TemplatePage extends RunsPage {
  constructor(ctx) {
    super(ctx);
    this._prefetched = ctx?.prefetched || null;
    this._editing = false;
    this._conflict = false;
    this._saving = false;
    this.mounted = [];
    this.pick = null;
    this.form = null;
  }

  titleOf(env) { return env?.id || ""; }
  isEditing() { return this._editing; }

  isDirty() {
    if (!this._editing || !this.form) return false;
    const r = this.env || {};
    return Object.keys(this.fields || {}).some((name) => (this.form[name].value || "") !== (r[name] || ""));
  }

  fetch() {
    const first = this._prefetched;
    if (first) { this._prefetched = null; return first; }
    return this.get(`/api/runs/${enc(this.ctx.arg)}`);
  }

  onDestroy() { this.teardown(); }

  teardown() {
    for (const { handle } of this.mounted.splice(0)) handle.destroy();
  }

  refitAll() {
    for (const { handle } of this.mounted) handle.refit();
  }

  // ---- template + ctx --------------------------------------------------------------------

  // The run's resolved template. One that the cached list does not know is asked for again
  // once (a template file may have been added since); a template that stays unknown renders
  // as the default, with a notice.
  async resolveTemplate(run) {
    const opts = { ws: this.ws, signal: this.ctx?.signal };
    let pick = pickTemplate(await loadTemplates(opts), run.template_id);
    if (pick.fallback && run.template_id && run.template_id !== DEFAULT_TEMPLATE_ID) {
      pick = pickTemplate(await loadTemplates({ ...opts, force: true }), run.template_id);
    }
    return pick;
  }

  makeCtx(run, template) {
    const lang = getLang();
    const fieldDef = (key) => (template.fields || []).find((f) => f.key === key) || null;
    const ws = this.ws && this.ws !== "current" ? this.ws : null;
    return Object.freeze({
      run, template, ws, readonly: Boolean(run.readonly || ws),
      value: (key) => valueOf(run, key),
      fieldDef,
      t, lang,
      label: (label) => resolveLabel(label, lang),
      format: (keyOrDef, value) => {
        const def = typeof keyOrDef === "string" ? fieldDef(keyOrDef) || { key: keyOrDef, type: "json" } : keyOrDef || { type: "json" };
        const v = value === undefined && typeof keyOrDef === "string" ? valueOf(run, keyOrDef) : value;
        return getFieldType(def.type).format(v, def, lang);
      },
      api: { get: (path, options = {}) => this.get(path, options), url: (path) => withWorkspace(path, ws) },
      signal: this.ctx?.signal,
      helpers: HELPERS,
      theme: { palette: () => readThemePalette(), onChange: (callback) => onThemeChange(callback) },
    });
  }

  // The sections to draw, in template order: `when` holds, not hidden, and (for a component
  // that needs the live workspace) the workspace is writable.
  visibleSections(template, ctx) {
    return (template.sections || []).filter((section) => !hiddenByTemplate(template, section)
      && holds(section.when, ctx.value) && !registry.isHidden(section, ctx));
  }

  // ---- paint ---------------------------------------------------------------------------------

  async paint(r, main, token) {
    this.form = null;
    this.teardown();
    this.pick = await this.resolveTemplate(r);
    if (this.destroyed || token !== this.generation) return;
    if (this._editing && !r.readonly) return this.paintEdit(r, main);
    return this.paintView(r, main, token);
  }

  heroHtml(r, template) {
    const status = (template.hide || []).includes("status") ? "" : `${statusBadge(r.status, statusesOf(template))} `;
    return hero(`<code>${esc(r.id)}</code>`, `${status}${esc(r.collection_title)} / ${esc(r.topic_title)}`);
  }

  // `template_error` from the server, or an id this client could not resolve.
  noticeHtml(r) {
    const { fallback, requested } = this.pick;
    const error = r.template_error || (fallback && requested && requested !== DEFAULT_TEMPLATE_ID ? { requested } : null);
    return error ? this.templateNotice({ template_error: error }) : "";
  }

  async paintView(r, main, token) {
    const template = this.pick.template;
    const ctx = this.makeCtx(r, template);
    const sections = this.visibleSections(template, ctx);
    const editable = !ctx.readonly && sections.some((s) => s.editable && TEXT_FIELDS.has(baseFieldOf(s)));
    const edit = editable
      ? `<div class="record-actions"><button class="top-button" type="button" data-action="edit"><i data-lucide="edit-3"></i><span data-i18n="runs.actions.edit">${esc(t("runs.actions.edit"))}</span></button><span class="edit-status" id="runEditStatus"></span></div>`
      : "";
    paint(main, `${this.heroHtml(r, template)}${this.readonlyNotice(r)}${this.noticeHtml(r)}${edit}`);
    const body = h("div", { class: "run-sections" });
    main.append(body);
    const hosts = sections.map((section) => this.host(section, template, body, main));
    main.querySelector('[data-action="edit"]')?.addEventListener("click", () => this.beginEdit());
    main.addEventListener?.("expnote:refit", () => this.refitAll());
    main.addEventListener?.("expnote:changed", () => this.reload());
    // One failing component renders its own error card (registry.mount); the others go on.
    const handles = await Promise.all(hosts.map(({ section, el }) => registry.mount(section, el, ctx)));
    if (this.destroyed || token !== this.generation) {
      for (const handle of handles) handle.destroy();
      return;
    }
    this.mounted = hosts.map((host, index) => ({ section: host.section, el: host.el, handle: handles[index] }));
    refreshIcons(main);
  }

  // The DOM a section lives in. `region: "main"` is a `<section class="markdown">` inside
  // `.run-sections`; `region: "after"` is a heading and body directly after it.
  host(section, template, body, main) {
    const el = h("div", { class: "section-body", "data-section": section.id });
    const label = titleOf(template, section);
    const title = label === null || label === undefined ? null : titleNode(label);
    if (section.region === "after") {
      if (title) main.append(title);
      main.append(el);
      return { section, el };
    }
    // `data-slot` is the hook the record page always had on its Analysis section.
    const wrap = h("section", { class: "markdown", id: DOM_ID.test(section.dom_id || "") ? section.dom_id : null, "data-slot": DOM_ID.test(section.id || "") ? section.id : null });
    if (title) wrap.append(title);
    wrap.append(el);
    body.append(wrap);
    return { section, el };
  }

  // ---- edit ----------------------------------------------------------------------------------

  beginEdit() {
    this._editing = true;
    this._conflict = false;
    this.render(this.env, this.generation);
  }

  async cancelEdit() {
    if (this.isDirty() && !window.confirm(t("common.dirty.leave"))) return;
    this._editing = false;
    await this.render(this.env, this.generation);
  }

  // The editable sections: `editable` base text fields, in section order, with `edit.rows`.
  editFields(template) {
    const fields = {};
    for (const section of template.sections || []) {
      const name = baseFieldOf(section);
      if (!section.editable || !TEXT_FIELDS.has(name) || hiddenByTemplate(template, section) || fields[name]) continue;
      fields[name] = { rows: (section.edit && section.edit.rows) || 4, label: titleOf(template, section) ?? `@runs.run.${name}` };
    }
    return fields;
  }

  async paintEdit(r, main) {
    const template = this.pick.template;
    this.fields = this.editFields(template);
    paint(main, this.heroHtml(r, template));
    const form = h("form", { class: "edit-form" });
    const stamp = h("input", { type: "hidden", name: "expected_updated_at", value: r.updated_at || "" });
    stamp.value = r.updated_at || "";
    form.append(stamp);
    form.append(this.conflictBanner());
    for (const [name, spec] of Object.entries(this.fields)) {
      const label = h("label", { for: `run-${name}` });
      if (typeof spec.label === "string" && spec.label.startsWith("@")) {
        label.setAttribute("data-i18n", spec.label.slice(1));
        label.textContent = t(spec.label.slice(1));
      } else {
        bind(label, "text", (api) => resolveLabel(spec.label, api.getLang(), api.t));
      }
      const area = h("textarea", { id: `run-${name}`, name, rows: spec.rows });
      area.value = r[name] || "";
      form.append(h("div", { class: "edit-field" }, label, area));
    }
    const actions = h("div", { class: "record-actions" });
    actions.innerHTML = `<button class="wandb-button" type="submit"><i data-lucide="save"></i><span data-i18n="runs.actions.save">${esc(t("runs.actions.save"))}</span></button><button class="top-button" type="button" data-action="cancel"><i data-lucide="x"></i><span data-i18n="runs.actions.cancel">${esc(t("runs.actions.cancel"))}</span></button><span class="edit-status" id="runEditStatus"></span>`;
    form.append(actions);
    main.append(form);
    this.formNode = form;
    this.form = Object.fromEntries(["expected_updated_at", ...Object.keys(this.fields)].map((name) => [name, form.querySelector(`[name="${name}"]`)]));
    form.addEventListener("submit", (event) => { event.preventDefault(); this.save(); });
    form.querySelector('[data-action="cancel"]').addEventListener("click", () => this.cancelEdit());
    const copy = form.querySelector('[data-action="copy-draft"]');
    copy.addEventListener("click", () => this.copyDraft(copy.querySelector("span")));
    form.querySelector('[data-action="open-latest"]').addEventListener("click", () => window.open(window.location.href, "_blank", "noopener"));
    if (this._conflict) form.querySelector(".conflict-banner").hidden = false;
    refreshIcons(form);
    if (this._saving) this.setSaving(true); // re-rendered while a save is in flight
  }

  conflictBanner() {
    const banner = h("div", { class: "conflict-banner", hidden: true });
    banner.innerHTML = `<span data-i18n="runs.error.recordChanged">${esc(t("runs.error.recordChanged"))}</span><span class="record-actions"><button class="top-button" type="button" data-action="copy-draft"><span data-i18n="runs.conflict.copyDraft">${esc(t("runs.conflict.copyDraft"))}</span></button><button class="top-button" type="button" data-action="open-latest"><span data-i18n="runs.conflict.openLatest">${esc(t("runs.conflict.openLatest"))}</span></button></span>`;
    return banner;
  }

  draftText() {
    return Object.keys(this.fields).map((name) => `## ${name}\n${this.form[name].value}`).join("\n\n");
  }

  // The button's label says whether the draft was copied; it stays in the form either way.
  async copyDraft(label) {
    label.textContent = copyMessage(await copyText(this.draftText()));
  }

  // While the PATCH is in flight the fields are locked and Save cannot be pressed again.
  setSaving(on) {
    this._saving = on;
    for (const name of Object.keys(this.fields || {})) if (this.form?.[name]) this.form[name].disabled = on;
    const button = this.formNode?.querySelector('[type="submit"]');
    if (button) button.disabled = on;
  }

  async save() {
    if (this._saving) return;
    const status = this.node.querySelector("#runEditStatus");
    this.setSaving(true);
    status.className = "edit-status";
    status.dataset.saving = "true";
    status.textContent = t("runs.actions.saving");
    const form = this.form;
    try {
      const payload = { expected_updated_at: form.expected_updated_at.value };
      for (const name of Object.keys(this.fields)) payload[name] = form[name].value;
      const data = await patchJson(`/api/runs/${enc(this.env.id)}`, payload);
      // Saved: leave edit mode first, then draw the response through the normal render. The
      // response keeps the template the run already had if it does not name one.
      this._editing = false;
      this._conflict = false;
      await this.renderFrom({ ...data, template_id: data.template_id ?? this.env.template_id });
    } catch (err) {
      this.setSaving(false);
      status.className = "edit-status error";
      delete status.dataset.saving;
      // A conflict never replaces the form: the draft stays exactly as typed.
      if (err instanceof AppError && err.isConflict) {
        this._conflict = true;
        this.formNode.querySelector(".conflict-banner").hidden = false;
      }
      status.textContent = localizedError(err);
    } finally {
      this._saving = false;
    }
  }
}
