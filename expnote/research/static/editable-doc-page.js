// withEditing(Base): in-place editing for a reader page whose document is stored in SQLite.
// EditableDocPage = withEditing(DocumentReaderPage); the Runs and Overview document pages
// are withEditing(AnnotatableDocPage): the edit form replaces the reader and its annotator
// while it is open, and the saved record is drawn back through the same pipeline.
//
//   DocumentReaderPage -> EditableDocPage
//   AnnotatableDocPage -> withEditing(AnnotatableDocPage) -> SqliteDocPage / OverviewDocPage
//
// Reading goes through the shared reader pipeline (prose, KaTeX, Mermaid, outline, image
// viewer, staged swap). Editing is a form in the same node:
//   * entering the form sets `isEditing`, so a silent refresh never replaces it;
//   * a save that succeeds leaves edit mode FIRST (form torn down), then draws the PATCH
//     response through `renderFrom(env)`: no second request, no waiting on a form that
//     is about to disappear;
//   * a 409 (the record changed since it was loaded) never redraws: the draft stays as
//     typed, with a banner offering to copy it or open the latest version.
// Leaf hooks: `canEdit(env)`, `editFields(env)`, `header(env)`/`editHeader(env)`, `save(payload)`,
// and for records whose editable text is not part of the page payload `loadEditSource(env)`
// (the values the form starts from), `savePayload(env, fields)` and `finishSave(saved)`.
import { DocumentReaderPage } from "/research/doc-page.js";
import { bind, t } from "/research/i18n-research.js";
import { clear, h } from "/research/ui.js";

const fieldRows = { input: 1, textarea: 8 };

export const withEditing = (Base) => class EditingPage extends Base {
  constructor(ctx, opts = {}) {
    super(ctx, opts);
    this._editing = false;
    this._conflict = false;
    this._saving = false;
    this._ui = null;
    this._fields = {};
    this._baseline = {};
  }

  // ---- hooks -------------------------------------------------------------------
  // Fields of the edit form: [{ name, labelKey, kind: "input" | "textarea", rows, className }].
  editFields(env) { return []; } // eslint-disable-line no-unused-vars
  // Persist `payload` (it already carries `expected_updated_at`); resolve the fresh record.
  async save(payload) { // eslint-disable-line no-unused-vars
    throw new Error(`${this.constructor.name}.save: subclass must implement save()`);
  }
  // The record can be changed here (a linked, read-only workspace's cannot).
  canEdit(env) { return !env?.readonly; }
  // Nodes shown above the edit form / reader (the record header).
  editHeader(env) { return this.header(env); }
  // The values the form starts from (field name -> text). The default is the page payload;
  // a record whose body is not in it (an Overview document) fetches it here. Resolves an
  // object, and may carry the stamp `savePayload` needs.
  async loadEditSource(env) { return env; }
  // The request body for `save`: the form's fields plus the stamp that guards the write.
  savePayload(env, fields) { return { expected_updated_at: env.updated_at || "", ...fields }; }
  // After a successful save: leave the form, drawing the saved record. The default draws
  // the response (no second request); a record whose response is not a page payload reloads.
  finishSave(saved) { return this._leaveEdit(saved); }

  // ---- reader overrides ------------------------------------------------------------
  // The record's own stamp identifies its content for scroll restoration.
  contentVersionOf(env) {
    const stamp = env?.updated_at;
    if (stamp === undefined || stamp === null || stamp === "") return super.contentVersionOf?.(env) ?? null;
    return String(stamp);
  }
  // Bodies written from `#` use h1 for sections: fall back to h1/h2 when no h2 exists.
  outlineSelector(env, content) {
    return content?.querySelector?.("h2") ? "h2, h3" : "h1, h2";
  }

  // ---- state ------------------------------------------------------------------------
  isEditing() { return this._editing; }
  isDirty() {
    if (!this._editing) return false;
    return Object.entries(this._fields).some(([name, field]) => (field.value || "") !== (this._baseline[name] || ""));
  }

  async render(env, token) {
    if (this._editing && this.canEdit(env)) {
      // The form is already on the page: a late render never rebuilds it from the
      // values it started with (the draft would be lost).
      if (this._ui) return undefined;
      return this._renderEdit(env, token);
    }
    return super.render(env, token);
  }

  // ---- edit mode ------------------------------------------------------------------------
  // An annotation or a reply the reader has typed and not sent: entering the form tears
  // the reader down, so it is asked about first (and again after the async source load,
  // as more can be typed while it runs).
  _unsentDraft() {
    try { return Boolean(this.hasUnsentInput?.() || this._annotator?.hasUnsentInput?.()); } catch { return false; }
  }
  _confirmDiscardDraft() {
    return !this._unsentDraft() || window.confirm(t("common.dirty.leave"));
  }

  async beginEdit() {
    if (!this.canEdit(this.env) || this._editing || this._loadingEdit) return;
    if (!this._confirmDiscardDraft()) return;
    this._loadingEdit = true;
    // Fence the reader: a reload already in flight (a silent refresh, a save's reload)
    // now holds a stale token, so it can neither repaint the reader over the form nor
    // rebuild the form from values it read earlier.
    const fence = ++this.generation;
    let source;
    try {
      source = await this.loadEditSource(this.env);
    } catch (error) {
      this.notify(this.errorText(error));
      return;
    } finally {
      this._loadingEdit = false;
    }
    if (this.destroyed) return;
    if (!this._confirmDiscardDraft()) return;
    this._editSource = source || this.env;
    this._editing = true;
    this._conflict = false;
    this._scrollY = window.scrollY || 0;
    // A reload started while the source loaded is stale now as well.
    const token = fence === this.generation ? fence : ++this.generation;
    await this._renderEdit(this.env, token);
  }

  // Leave the form, discarding its draft (after the caller confirmed when it was dirty).
  async cancelEdit({ confirm = true } = {}) {
    if (confirm && this.isDirty() && !window.confirm(t("common.dirty.leave"))) return false;
    await this._leaveEdit(this.env);
    return true;
  }

  // Tear the form down, forget its state, then render `env` through the reader pipeline.
  async _leaveEdit(env, { reload = false } = {}) {
    this._editing = false;
    this._editSource = null;
    this._conflict = false;
    this._fields = {};
    this._baseline = {};
    this._ui = null;
    // The old tree is the form: the reader must treat this as a first paint, not as a
    // reload waiting for "unsent input" in textareas that no longer exist.
    this._cleanupObservers();
    clear(this.node);
    this._content = null;
    this._reader = null;
    const y = this._scrollY || 0;
    if (reload) await this.reload();
    else await this.renderFrom(env);
    if (y) window.scrollTo(0, y);
  }

  _field(def, env) {
    const value = String((this._editSource || env)?.[def.name] ?? "");
    const id = `edit-${def.name}`;
    const control = def.kind === "textarea"
      ? h("textarea", { id, name: def.name, rows: String(def.rows || fieldRows.textarea) })
      : h("input", { id, name: def.name, class: def.className || "" });
    control.value = value;
    const label = h("label", { for: id }, t(def.labelKey));
    bind(label, "text", (api) => api.t(def.labelKey));
    this._fields[def.name] = control;
    this._baseline[def.name] = value;
    return h("div", { class: "edit-field" }, label, control);
  }

  async _renderEdit(env, token) {
    if (token !== undefined && token !== this.generation) return;
    this._cleanupObservers();
    clear(this.node);
    this._fields = {};
    this._baseline = {};
    const banner = h("div", { class: "conflict-banner", role: "alert", hidden: !this._conflict });
    const message = h("span", null, t("runs.error.recordChanged"));
    bind(message, "text", (api) => api.t("runs.error.recordChanged"));
    const copy = h("button", { type: "button", class: "top-button", onclick: () => this._copyDraft() }, t("runs.conflict.copyDraft"));
    bind(copy, "text", (api) => api.t("runs.conflict.copyDraft"));
    const latest = h("button", { type: "button", class: "top-button", onclick: () => window.open(window.location.href, "_blank", "noopener") }, t("runs.conflict.openLatest"));
    bind(latest, "text", (api) => api.t("runs.conflict.openLatest"));
    banner.append(message, h("span", { class: "record-actions" }, copy, latest));
    const status = h("span", { class: "edit-status", role: "status" });
    const saveButton = h("button", { type: "submit", class: "wandb-button" }, t("runs.actions.save"));
    bind(saveButton, "text", (api) => api.t("runs.actions.save"));
    const cancelButton = h("button", { type: "button", class: "top-button", onclick: () => this.cancelEdit() }, t("runs.actions.cancel"));
    bind(cancelButton, "text", (api) => api.t("runs.actions.cancel"));
    const form = h(
      "form",
      { class: "edit-form" },
      banner,
      ...this.editFields(env).map((def) => this._field(def, env)),
      h("div", { class: "record-actions" }, saveButton, cancelButton, status),
    );
    this._ui = { status, banner, saveButton };
    this._setSaving(this._saving); // a re-render while a save is in flight stays locked
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      this._submit(env);
    });
    const head = this.editHeader(env);
    for (const node of Array.isArray(head) ? head : [head]) if (node) this.node.append(node);
    this.node.append(form);
  }

  _draftText() {
    return Object.entries(this._fields).map(([name, field]) => `## ${name}\n${field.value}`).join("\n\n");
  }
  async _copyDraft() {
    try { await navigator.clipboard.writeText(this._draftText()); } catch { /* the draft stays in the form */ }
  }

  // While the PATCH is in flight nothing can be typed (it would be lost when the form is
  // torn down on success) and Save cannot be pressed again.
  _setSaving(on) {
    this._saving = on;
    for (const field of Object.values(this._fields)) field.disabled = on;
    if (this._ui?.saveButton) this._ui.saveButton.disabled = on;
  }

  async _submit(env) {
    if (this._saving || !this._ui) return;
    this._setSaving(true);
    const { status } = this._ui;
    status.setAttribute("class", "edit-status");
    status.setAttribute("data-saving", "true");
    status.textContent = t("runs.actions.saving");
    const fields = {};
    for (const [name, field] of Object.entries(this._fields)) fields[name] = field.value;
    const payload = this.savePayload(this._editSource || env, fields);
    try {
      const saved = await this.save(payload);
      // Saved: the form goes first, then the response is drawn without another request.
      await this.finishSave(saved);
    } catch (error) {
      // The form may have been re-rendered meanwhile: report on the one on the page.
      const { status: live, banner } = this._ui || { status };
      this._setSaving(false);
      live.setAttribute("class", "edit-status error");
      live.removeAttribute("data-saving");
      if (error?.status === 409) {
        // A conflict never redraws: the draft stays exactly as typed.
        this._conflict = true;
        banner?.removeAttribute("hidden");
      }
      live.textContent = this.errorText(error);
    } finally {
      this._saving = false;
    }
  }

  errorText(error) { return String(error?.message || error); }
};

export const EditableDocPage = withEditing(DocumentReaderPage);
