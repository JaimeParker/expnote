// RunsPage: a PageView whose body is drawn inside the Runs frame (sidebar + toolbar).
// Subclasses implement `fetch()` and `paint(env, main)`.
import { PageView } from "/research/page-view.js";
import { t } from "/research/i18n-research.js";
import { clear, errorBox } from "/research/ui.js";
import { api, esc, localizedError } from "/research/runs/api.js";
import { runsFrame } from "/research/runs/layout.js";
import { tr } from "/research/runs/template-api.js";

export class RunsPage extends PageView {
  static nodeClass = "page runs-page";

  constructor(ctx, opts = {}) {
    super(ctx, opts);
    this.ws = ctx?.ws || null;
    this.frame = null;
  }

  // Request through the page's abort signal and (for a linked workspace) its key.
  get(path, options = {}) {
    return api(path, { signal: this.ctx?.signal, ws: this.ws, ...options });
  }

  // The frame's search/status inputs read these (`?q=&status=` of the list routes).
  frameParams() { return this.ctx?.params; }

  async render(env, token) {
    const frame = runsFrame({ params: this.frameParams(), signal: this.ctx?.signal });
    this.frame = frame;
    clear(this.node).append(frame.node);
    try {
      await this.paint(env, frame.main, token);
    } catch (error) {
      if (error?.name === "AbortError") throw error;
      // By message only: errorBox would word an error with a code from the research catalog.
      clear(frame.main).append(errorBox({ message: localizedError(error) }));
    }
  }

  async paint(env, main, token) { // eslint-disable-line no-unused-vars
    throw new Error(`${this.constructor.name}.paint: subclass must implement paint()`);
  }

  // A linked workspace is read-only: say so above the record.
  readonlyNotice(env) {
    if (!env?.readonly) return "";
    return `<p class="muted readonly-note" data-i18n="runs.workspace.readonly">${esc(t("runs.workspace.readonly", { name: env.workspace_key || "" }))}</p>`;
  }

  // The topic names a template this server cannot resolve: the record is shown with the
  // default and says why (`template_error` of contract 7.2).
  templateNotice(env) {
    const error = env?.template_error;
    if (!error) return "";
    return `<p class="muted template-note">${esc(tr("runs.tpl.templateFallback", { id: error.requested || "" }))}</p>`;
  }
}
