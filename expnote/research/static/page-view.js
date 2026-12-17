// PageView: the lifecycle every routed page shares (load, render, destroy, dirty state).
//
//   PageView -> DocumentReaderPage (doc-page.js) -> EditableDocPage | VersionedDocPage -> ...
//   PageView -> RunsPage (runs/page.js) -> run, benchmark and list pages
//
// A routed page resolves to `{ node, title, page }`; research.js mounts `node`, asks
// `page.isDirty()` before leaving it, and calls `page.destroy()` when it is replaced.
import { renderMath } from "/research/math.js";
import { refitTables } from "/research/table.js";
import { h } from "/research/ui.js";

export class PageView {
  // `node` defaults to a bare page div; subclasses name their own class.
  constructor(ctx, opts = {}) {
    this.ctx = ctx;
    this.opts = opts;
    this.node = opts.node || h("div", { class: this.constructor.nodeClass || "page" });
    this.generation = 0;
    this.destroyed = false;
    this.env = null;
    this.titleText = "";
    this.mathReady = null;
    this._mathWatch = null;
  }
  // ---- hooks ------------------------------------------------------------------
  // Fetch this page's data (an envelope payload).
  async fetch(cacheMode) { // eslint-disable-line no-unused-vars
    throw new Error(`${this.constructor.name}.fetch: subclass must implement fetch()`);
  }
  // Build `env` into `this.node` (the previous tree stays until the new one is ready).
  async render(env, token) { // eslint-disable-line no-unused-vars
    throw new Error(`${this.constructor.name}.render: subclass must implement render()`);
  }
  titleOf(env) { return env?.title || env?.doc?.title || ""; }
  // A form or draft the user has not saved; navigation asks before dropping it.
  isDirty() { return false; }
  // The page is showing an edit form (background refreshes must not replace it).
  isEditing() { return false; }
  // The theme changed (palette from theme-runtime.readThemePalette()).
  onThemeChange(palette) { return palette; } // eslint-disable-line no-unused-vars
  // Runs once when the page is torn down.
  onDestroy() { return null; }
  // ---- math ------------------------------------------------------------------------
  // The one math guarantee every page inherits: after each render (cards placed, panels
  // mounted) and after in-place updates, formulas anywhere under the page root are
  // typeset. renderMath is idempotent (data-math-done), so overlapping passes are safe.
  typesetMath(root = this.node) {
    const pass = renderMath(root);
    this.mathReady = pass;
    // Drawn formulas change the width of the table cells that hold them.
    Promise.resolve(pass).then(() => refitTables(root), () => {});
    return pass;
  }
  // Watch the page's own tree: a node added later that carries unrendered math (a card
  // swapped in, a list refilled) schedules one coalesced pass. KaTeX's own output adds
  // no `.math` spans, so finished formulas never retrigger it.
  watchMath() {
    if (this._mathWatch || typeof MutationObserver !== "function" || !this.node) return;
    let queued = false;
    const carriesMath = (node) => node?.nodeType === 1
      && (String(node.getAttribute?.("class") || "").split(/\s+/).includes("math")
        || Boolean(node.querySelector?.(".math[data-display]")));
    try {
      const observer = new MutationObserver((records = []) => {
        if (queued || this.destroyed) return;
        if (!records.some((record) => [...(record.addedNodes || [])].some(carriesMath))) return;
        queued = true;
        const run = () => { queued = false; if (!this.destroyed) this.typesetMath(); };
        if (typeof requestAnimationFrame === "function") requestAnimationFrame(run);
        else setTimeout(run, 0);
      });
      observer.observe(this.node, { childList: true, subtree: true });
      this._mathWatch = observer;
    } catch {
      this._mathWatch = null;
    }
  }
  // ---- lifecycle ----------------------------------------------------------------
  notify(msg, opts2) {
    const fn = this.opts.onToast || this.ctx?.onToast;
    if (typeof fn === "function") fn(msg, opts2);
    this.lastToast = msg;
  }
  async load({ cacheMode = "miss" } = {}) {
    if (this.destroyed) return null;
    const token = ++this.generation;
    // No teardown before the fetch: if it fails (or a newer load wins), the mounted
    // render and its bookkeeping stay exactly as they were.
    const env = await this.fetch(cacheMode);
    if (token !== this.generation || this.destroyed) return null; // stale load: discard
    this.env = env;
    this.titleText = this.titleOf(env);
    await this.render(env, token);
    this.afterRender(token);
    return env;
  }
  reload() { return this.load({ cacheMode: "bypass" }); }
  // Render data the caller already holds (a save's response): same pipeline, no request.
  async renderFrom(env) {
    if (this.destroyed) return null;
    const token = ++this.generation;
    this.env = env;
    this.titleText = this.titleOf(env);
    await this.render(env, token);
    this.afterRender(token);
    return env;
  }
  // Shared tail of every render: typeset the whole page and keep watching it.
  afterRender(token) {
    if (this.destroyed || token !== this.generation) return;
    this.watchMath();
    this.typesetMath();
  }
  async start() {
    await this.load();
    return { node: this.node, title: this.titleText, page: this };
  }
  destroy() {
    if (this.destroyed) return;
    this.destroyed = true;
    this.generation++;
    try { this._mathWatch?.disconnect?.(); } catch { /* headless */ }
    this._mathWatch = null;
    this.onDestroy();
  }
  unmount() { this.destroy(); }
}
