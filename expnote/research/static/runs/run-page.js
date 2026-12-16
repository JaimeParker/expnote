// One run: its record, the W&B and TensorBoard live panels, the comparison dialog and the
// SQLite edit form. A linked (read-only) workspace's run shows the record only.
import { t } from "/research/i18n-research.js";
import { h, prose } from "/research/ui.js";
import { AppError, enc, esc, localizedError, patchJson, reasonMessage } from "/research/runs/api.js";
import { colorForRun, ensurePlotly, metricLayout, metricPlotOptions, metricTrace, purgeStalePlots, renderPlot } from "/research/runs/charts.js";
import { docTable, emptyKey, hero, idForRun, paint, refreshIcons, statusBadge } from "/research/runs/layout.js";
import { RunsPage } from "/research/runs/page.js";

const T = (key, params) => esc(t(key, params));
const hasWandbUrl = (meta) => Boolean(meta && meta.wandb_url);
const hasTensorboardDir = (meta) => Boolean(meta && meta.tensorboard_dir);
const cachedLabel = (cached) => t(cached ? "runs.chart.cachedLower" : "runs.chart.liveLower");
const wandbStatusText = (data) => t("runs.wandb.status", { path: data.run_path, count: data.groups.length, samples: data.samples, source: cachedLabel(data.cached) });
const tensorboardStatusText = (data) => t("runs.tensorboard.status", { dir: data.source, count: data.groups.length, state: cachedLabel(data.cached) });

function metadataValue(key, value) {
  if (key === "wandb_url" && value) {
    const href = esc(String(value));
    return `<a href="${href}" target="_blank" rel="noreferrer">${href}</a>`;
  }
  return esc(typeof value === "string" ? value : JSON.stringify(value));
}

function metadata(meta) {
  const entries = Object.entries(meta || {});
  if (!entries.length) return `<span class="muted">${T("runs.run.noMetadata")}</span>`;
  return `<ul class="metadata-list">${entries.map(([k, v]) => `<li><code>${esc(k)}</code>: ${metadataValue(k, v)}</li>`).join("")}</ul>`;
}

function escapeRegExp(value) {
  return String(value).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function groupComparisonMetrics(metrics) {
  const byGroup = new Map();
  metrics.forEach((metric, index) => {
    if (!byGroup.has(metric.group)) byGroup.set(metric.group, []);
    byGroup.get(metric.group).push({ ...metric, index });
  });
  return Array.from(byGroup.keys()).sort().map((name) => ({ name, items: byGroup.get(name) }));
}

function comparisonMetrics(runs, mode) {
  const counts = new Map();
  const groups = new Map();
  runs.forEach((run) => {
    const names = new Set();
    (run.groups || []).forEach((group) => (group.charts || []).forEach((chart) => {
      names.add(chart.metric);
      groups.set(chart.metric, group.name);
    }));
    names.forEach((name) => counts.set(name, (counts.get(name) || 0) + 1));
  });
  return Array.from(counts.keys()).filter((name) => mode === "union" || counts.get(name) === runs.length).sort().map((name) => ({ name, group: groups.get(name) || "metrics" }));
}

function findRunChart(run, metricName) {
  for (const group of run.groups || []) for (const chart of group.charts || []) if (chart.metric === metricName) return chart;
  return null;
}

function compareMessages(data) {
  const pill = (item, extra) => `<span class="pill${extra}" data-reason="${esc(item.reason || "")}" data-reason-msg="${esc(item.message || "")}" data-run-id="${esc(item.run_id || "")}">${esc(item.run_id)}: ${esc(reasonMessage(item.reason, item.message || ""))}</span>`;
  const skipped = (data.skipped || []).map((item) => pill(item, "")).join("");
  const errors = (data.errors || []).map((item) => pill(item, " error")).join("");
  return skipped || errors ? `<p class="compare-summary">${skipped}${errors}</p>` : "";
}

export class RunRecordPage extends RunsPage {
  constructor(ctx) {
    super(ctx);
    this._editing = false;
    this._conflict = false;
    this._saving = false;
    this.wandb = { data: null, compareRuns: [], compareData: null, compareMode: "intersection" };
    this.tb = { data: null };
    this.modal = null;
  }

  titleOf(env) { return env?.id || ""; }
  isEditing() { return this._editing; }
  isDirty() {
    if (!this._editing || !this.form) return false;
    const r = this.env || {};
    return ["purpose", "relation", "result", "analysis"].some((name) => (this.form[name].value || "") !== (r[name] || ""));
  }

  fetch() { return this.get(`/api/runs/${enc(this.ctx.arg)}`); }

  onDestroy() { this.closeCompareModal(); }

  async paint(r, main) {
    this.form = null;
    if (this._editing && !r.readonly) return this.paintEdit(r, main);
    return this.paintView(r, main);
  }

  // ---- read view -------------------------------------------------------------

  async paintView(r, main) {
    const live = !r.readonly;
    const panels = live ? `${this.wandbPanel(r)}${this.tensorboardPanel(r)}` : "";
    const edit = live
      ? `<div class="record-actions"><button class="top-button" type="button" data-action="edit"><i data-lucide="edit-3"></i><span data-i18n="runs.actions.edit">${T("runs.actions.edit")}</span></button><span class="edit-status" id="runEditStatus"></span></div>`
      : "";
    const section = (key, body) => `<section class="markdown"><h2 data-i18n="${key}">${T(key)}</h2>${body}</section>`;
    paint(main, `${hero(`<code>${esc(r.id)}</code>`, `${statusBadge(r.status)} ${esc(r.moc_title)} / ${esc(r.topic_title)}`)}${this.readonlyNotice(r)}${edit}<div class="run-sections">${section("runs.run.purpose", `<p data-math-text>${r.purpose_html || esc(r.purpose || t("runs.common.tbd"))}</p>`)}${section("runs.run.relation", `<p data-math-text>${r.relation_html || esc(r.relation || t("runs.common.tbd"))}</p>`)}${section("runs.run.result", `<p data-math-text>${r.result_html || esc(r.result || t("runs.common.tbd"))}</p>`)}${section("runs.run.metadata", metadata(r.metadata))}${panels}<section class="markdown" data-slot="analysis"><h2 data-i18n="runs.run.analysis">${T("runs.run.analysis")}</h2></section></div><h2 data-i18n="runs.run.relatedDocs">${T("runs.run.relatedDocs")}</h2>${docTable(r.docs || [], r.readonly ? r.workspace_key : null)}`);
    // The analysis is Markdown: the shared reader pass gives it KaTeX, Mermaid and the
    // image viewer, like every other document.
    const slot = main.querySelector('[data-slot="analysis"]');
    if (r.analysis_html) slot.append(prose(r.analysis_html, "runs-prose"));
    else slot.insertAdjacentHTML("beforeend", `<p class="muted" data-i18n="runs.run.noAnalysis">${T("runs.run.noAnalysis")}</p>`);
    main.querySelector('[data-action="edit"]')?.addEventListener("click", () => this.beginEdit());
    if (live) this.wirePanels(r, main);
  }

  // ---- W&B / TensorBoard -------------------------------------------------------

  wandbPanel(r) {
    if (!hasWandbUrl(r.metadata)) return "";
    return `<section class="markdown" id="wandb-panel"><h2 data-i18n="runs.wandb.heading">${T("runs.wandb.heading")}</h2><div class="wandb-actions"><button id="wandbFetch" class="wandb-button" type="button"><i data-lucide="line-chart"></i><span data-i18n="runs.wandb.fetch">${T("runs.wandb.fetch")}</span></button><button id="wandbCompare" class="top-button" type="button" hidden disabled><span data-i18n="runs.wandb.compare">${T("runs.wandb.compare")}</span></button><span id="wandbCacheBadge" class="badge cache-badge" hidden></span><span id="wandbStatus" class="wandb-status">${T("runs.wandb.hint")}</span></div><div id="wandbCharts"></div><div id="wandbCompareResults"></div></section>`;
  }

  tensorboardPanel(r) {
    if (!hasTensorboardDir(r.metadata)) return "";
    return `<section class="markdown" id="tensorboard-panel"><h2 data-i18n="runs.tensorboard.heading">${T("runs.tensorboard.heading")}</h2><div class="wandb-actions"><button id="tensorboardFetch" class="wandb-button" type="button"><i data-lucide="line-chart"></i><span data-i18n="runs.tensorboard.fetch">${T("runs.tensorboard.fetch")}</span></button><span id="tensorboardCacheBadge" class="badge cache-badge" hidden></span><span id="tensorboardStatus" class="wandb-status">${T("runs.tensorboard.hint")}</span></div><div id="tensorboardCharts"></div></section>`;
  }

  $(id) { return this.node.querySelector(`#${id}`); }

  wirePanels(r, main) {
    this.$("wandbFetch")?.addEventListener("click", () => this.loadWandb(r.id));
    this.$("wandbCompare")?.addEventListener("click", () => this.openCompareModal());
    this.$("tensorboardFetch")?.addEventListener("click", () => this.loadTensorboard(r.id));
    // A language switch or edit-save re-renders: bring back what was fetched.
    if (this.wandb.data) this.reviveWandb();
    else this.loadCachedWandb(r);
    if (this.tb.data) this.reviveTensorboard();
    else this.loadCachedTensorboard(r);
    refreshIcons(main);
  }

  setCacheBadge(id, cached) {
    const el = this.$(id);
    if (!el) return;
    el.hidden = false;
    el.dataset.cached = cached ? "true" : "false";
    el.textContent = t(cached ? "runs.chart.cached" : "runs.chart.live");
    el.className = `badge cache-badge ${cached ? "cache-badge-cached" : "cache-badge-live"}`;
  }

  updateCompareButton() {
    const button = this.$("wandbCompare");
    if (!button) return;
    const visible = Boolean(this.wandb.data);
    button.hidden = !visible;
    button.disabled = !visible;
  }

  renderSplitCharts(target, groups, prefix) {
    target.innerHTML = groups.map((group, gi) => `<div class="wandb-group"><h3>${esc(group.name)}</h3><div class="wandb-chart-grid">${(group.charts || []).map((chart, ci) => `<div class="wandb-chart-card"><div class="wandb-chart-title">${esc(chart.metric)}</div><div class="wandb-chart" id="${prefix}-chart-split-${gi}-${ci}"></div></div>`).join("")}</div></div>`).join("");
    groups.forEach((group, gi) => (group.charts || []).forEach((chart, ci) => {
      renderPlot(`${prefix}-chart-split-${gi}-${ci}`, [metricTrace(chart)], metricLayout("", false, `${prefix}-split-${gi}-${ci}`), metricPlotOptions());
    }));
  }

  renderWandbCharts(data) {
    const target = this.$("wandbCharts");
    if (!target) return;
    if (!(data.groups || []).length) { target.innerHTML = emptyKey("runs.wandb.noMetrics"); return; }
    this.renderSplitCharts(target, data.groups, "wandb");
  }

  renderTensorboardCharts(data) {
    const target = this.$("tensorboardCharts");
    if (!target) return;
    if (!(data.groups || []).length) { target.innerHTML = emptyKey("runs.tensorboard.noMetrics"); return; }
    this.renderSplitCharts(target, data.groups, "tensorboard");
  }

  reviveWandb() {
    this.updateCompareButton();
    this.setCacheBadge("wandbCacheBadge", Boolean(this.wandb.data.cached));
    const status = this.$("wandbStatus");
    status.dataset.dynamic = "wandb";
    status.textContent = wandbStatusText(this.wandb.data);
    if (this.wandb.compareData) this.renderComparison(); else this.renderWandbCharts(this.wandb.data);
  }

  reviveTensorboard() {
    this.setCacheBadge("tensorboardCacheBadge", Boolean(this.tb.data.cached));
    const status = this.$("tensorboardStatus");
    status.dataset.dynamic = "tensorboard";
    status.textContent = tensorboardStatusText(this.tb.data);
    this.renderTensorboardCharts(this.tb.data);
  }

  async loadCachedWandb(r) {
    if (!hasWandbUrl(r.metadata)) return;
    try {
      const data = await this.get(`/api/runs/${enc(r.id)}/wandb?cached_only=true`);
      if (!data.available || this.destroyed || !this.$("wandbStatus")) return;
      this.wandb.data = data;
      this.updateCompareButton();
      this.setCacheBadge("wandbCacheBadge", true);
      const status = this.$("wandbStatus");
      status.dataset.dynamic = "wandb";
      status.textContent = wandbStatusText({ ...data, cached: true });
      this.renderWandbCharts(data);
    } catch { /* no local cache yet: the manual fetch button stays as it is */ }
  }

  async loadCachedTensorboard(r) {
    if (!hasTensorboardDir(r.metadata)) return;
    try {
      const data = await this.get(`/api/runs/${enc(r.id)}/tensorboard?cached_only=true`);
      if (!data.available || this.destroyed || !this.$("tensorboardStatus")) return;
      this.tb.data = data;
      this.setCacheBadge("tensorboardCacheBadge", true);
      const status = this.$("tensorboardStatus");
      status.dataset.dynamic = "tensorboard";
      status.textContent = tensorboardStatusText({ ...data, cached: true });
      this.renderTensorboardCharts(data);
    } catch { /* no local cache yet */ }
  }

  async loadWandb(runId) {
    const button = this.$("wandbFetch");
    const status = this.$("wandbStatus");
    const target = this.$("wandbCharts");
    if (!button || !status || !target) return;
    try { await ensurePlotly(); } catch {
      status.innerHTML = `<span class="error">${T("runs.chart.plotlyUnavailable")}</span>`;
      return;
    }
    button.disabled = true;
    delete status.dataset.dynamic;
    this.wandb.data = null;
    this.wandb.compareData = null;
    this.updateCompareButton();
    this.$("wandbCacheBadge").hidden = true;
    status.textContent = t("runs.wandb.fetching");
    target.innerHTML = "";
    this.$("wandbCompareResults").innerHTML = "";
    try {
      const data = await this.get(`/api/runs/${enc(runId)}/wandb?refresh=true`);
      if (this.destroyed || !document.contains(target)) return;
      if (!data.available) { status.innerHTML = `<span class="error">${esc(reasonMessage(data.reason, data.message))}</span>`; return; }
      this.wandb.data = data;
      this.renderWandbCharts(data);
      this.updateCompareButton();
      this.setCacheBadge("wandbCacheBadge", Boolean(data.cached));
      status.dataset.dynamic = "wandb";
      status.textContent = wandbStatusText(data);
    } catch (err) {
      status.innerHTML = `<span class="error">${esc(localizedError(err))}</span>`;
    } finally {
      button.disabled = false;
    }
  }

  async loadTensorboard(runId) {
    const button = this.$("tensorboardFetch");
    const status = this.$("tensorboardStatus");
    const target = this.$("tensorboardCharts");
    if (!button || !status || !target) return;
    try { await ensurePlotly(); } catch {
      status.innerHTML = `<span class="error">${T("runs.chart.plotlyUnavailable")}</span>`;
      return;
    }
    button.disabled = true;
    delete status.dataset.dynamic;
    this.tb.data = null;
    this.$("tensorboardCacheBadge").hidden = true;
    status.textContent = t("runs.tensorboard.reading");
    target.innerHTML = "";
    try {
      const data = await this.get(`/api/runs/${enc(runId)}/tensorboard?samples=0&refresh=true`);
      if (this.destroyed || !document.contains(target)) return;
      if (!data.available) { status.innerHTML = `<span class="error">${esc(reasonMessage(data.reason, data.message))}</span>`; return; }
      this.tb.data = data;
      this.renderTensorboardCharts(data);
      this.setCacheBadge("tensorboardCacheBadge", Boolean(data.cached));
      status.dataset.dynamic = "tensorboard";
      status.textContent = tensorboardStatusText(data);
    } catch (err) {
      status.innerHTML = `<span class="error">${esc(localizedError(err))}</span>`;
    } finally {
      button.disabled = false;
    }
  }

  // ---- comparison --------------------------------------------------------------

  relationRecommendedRunIds(run) {
    const text = String(run.relation || "");
    const ids = new Set();
    for (const candidate of this.wandb.compareRuns) {
      const id = String(candidate.id || "");
      if (!id || id === run.id) continue;
      if (text.includes(`[[${id}]]`) || new RegExp(`(^|[^A-Za-z0-9_-])${escapeRegExp(id)}([^A-Za-z0-9_-]|$)`).test(text)) ids.add(id);
    }
    return ids;
  }

  closeCompareModal() {
    this.modal?.remove();
    this.modal = null;
  }

  async openCompareModal() {
    const run = this.env;
    if (!(run && this.wandb.data)) return;
    this.wandb.compareRuns = await this.get(`/api/runs?moc_id=${enc(run.moc_id)}`);
    if (this.destroyed) return;
    const recommended = this.relationRecommendedRunIds(run);
    const rows = this.wandb.compareRuns.map((row) => {
      const id = idForRun(row);
      const checked = id === run.id ? "checked" : "";
      const current = id === run.id ? `<span class="pill" data-i18n="runs.compare.current">${T("runs.compare.current")}</span>` : "";
      const star = recommended.has(id) ? `<span class="star" title="${T("runs.compare.recommendedTitle")}">*</span>` : "";
      const purpose = row.purpose ? esc(row.purpose) : `<span data-i18n="runs.common.noPurpose">${T("runs.common.noPurpose")}</span>`;
      return `<label class="compare-row"><input type="checkbox" value="${esc(id)}" ${checked}><div class="compare-run"><code>${esc(id)}</code>${current}${star}</div><div class="compare-purpose">${purpose}</div></label>`;
    }).join("");
    this.closeCompareModal();
    const backdrop = h("div", { class: "runs-modal-backdrop", id: "wandbCompareModal" });
    backdrop.innerHTML = `<div class="modal" role="dialog" aria-modal="true"><div class="modal-header"><div class="modal-title"><h3 data-i18n="runs.wandb.compare">${T("runs.wandb.compare")}</h3><button class="top-button" type="button" data-action="close"><span data-i18n="runs.common.close">${T("runs.common.close")}</span></button></div></div><div class="modal-body">${rows || emptyKey("runs.compare.noRuns")}</div><div class="modal-footer"><p class="subtle" data-i18n="runs.chart.compareFootnote">${T("runs.chart.compareFootnote")}</p><div class="wandb-actions"><button class="wandb-button" type="button" data-action="show"><span data-i18n="runs.compare.show">${T("runs.compare.show")}</span></button></div></div></div>`;
    backdrop.querySelector('[data-action="close"]').addEventListener("click", () => this.closeCompareModal());
    backdrop.querySelector('[data-action="show"]').addEventListener("click", () => this.loadComparison());
    document.body.append(backdrop);
    this.modal = backdrop;
  }

  async loadComparison() {
    const modal = this.modal;
    if (!modal) return;
    const selected = Array.from(modal.querySelectorAll('input[type="checkbox"]')).filter((input) => input.checked).map((input) => input.value);
    this.closeCompareModal();
    const target = this.$("wandbCompareResults");
    if (!target) return;
    if (!selected.length) { target.innerHTML = `<div class="compare-panel">${emptyKey("runs.compare.noSelected")}</div>`; return; }
    target.innerHTML = `<div class="compare-panel"><p class="compare-summary">${T("runs.compare.fetching")}</p></div>`;
    this.$("wandbCharts").innerHTML = "";
    const data = await this.get(`/api/wandb/compare?${selected.map((id) => `run_id=${enc(id)}`).join("&")}`);
    if (this.destroyed || !document.contains(target)) return;
    this.wandb.compareData = data;
    this.wandb.compareMode = "intersection";
    this.renderComparison();
  }

  closeComparison() {
    this.wandb.compareData = null;
    this.$("wandbCompareResults").innerHTML = "";
    if (this.wandb.data) this.renderWandbCharts(this.wandb.data);
    this.updateCompareButton();
  }

  toggleCompareMode() {
    if (!this.wandb.compareData) return;
    this.wandb.compareMode = this.wandb.compareMode === "intersection" ? "union" : "intersection";
    this.renderComparison();
  }

  renderComparison() {
    const target = this.$("wandbCompareResults");
    if (!target) return;
    const data = this.wandb.compareData || { runs: [], skipped: [], errors: [] };
    const runs = data.runs || [];
    if (!runs.length) { target.innerHTML = `<div class="compare-panel">${emptyKey("runs.compare.noUsable")}${compareMessages(data)}</div>`; return; }
    const mode = this.wandb.compareMode;
    const metrics = comparisonMetrics(runs, mode);
    const groups = groupComparisonMetrics(metrics);
    const toggleLabel = t(mode === "intersection" ? "runs.compare.showAll" : "runs.compare.showCommon");
    const summary = t("runs.compare.summary", { runCount: runs.length, metricCount: metrics.length, modeLabel: t(mode === "intersection" ? "runs.compare.modeCommon" : "runs.compare.modeTotal") });
    const body = groups.map((group) => `<div class="wandb-group"><h3>${esc(group.name)}</h3><div class="wandb-chart-grid">${group.items.map((metric) => `<div class="wandb-chart-card"><div class="wandb-chart-title">${esc(metric.name)}</div><div class="wandb-chart" id="wandb-compare-chart-${metric.index}"></div></div>`).join("")}</div></div>`).join("") || emptyKey("runs.compare.noMetricsMatch");
    target.innerHTML = `<div class="compare-panel"><div class="wandb-actions"><button class="top-button" type="button" data-action="close-comparison"><span>${T("runs.compare.closeComparison")}</span></button><button class="top-button" type="button" data-action="toggle-mode"><span>${esc(toggleLabel)}</span></button><span class="compare-summary" id="wandbCompareSummary">${esc(summary)}</span></div>${compareMessages(data)}${body}</div>`;
    target.querySelector('[data-action="close-comparison"]').addEventListener("click", () => this.closeComparison());
    target.querySelector('[data-action="toggle-mode"]').addEventListener("click", () => this.toggleCompareMode());
    metrics.forEach((metric, index) => {
      const traces = runs.flatMap((run) => {
        const chart = findRunChart(run, metric.name);
        if (!chart) return [];
        const trace = metricTrace(chart);
        trace.name = run.id;
        trace.line = { color: colorForRun(run.id), width: 2 };
        return [trace];
      });
      renderPlot(`wandb-compare-chart-${index}`, traces, metricLayout("", true, `wandb-compare-${index}`), metricPlotOptions());
    });
    purgeStalePlots();
  }

  // ---- edit ----------------------------------------------------------------------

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

  async paintEdit(r, main) {
    const field = (name, key, rows) => `<div class="edit-field"><label for="run-${name}" data-i18n="${key}">${T(key)}</label><textarea id="run-${name}" name="${name}" rows="${rows}">${esc(r[name] || "")}</textarea></div>`;
    paint(main, `${hero(`<code>${esc(r.id)}</code>`, `${statusBadge(r.status)} ${esc(r.moc_title)} / ${esc(r.topic_title)}`)}<form class="edit-form"><input type="hidden" name="expected_updated_at" value="${esc(r.updated_at || "")}"><div class="conflict-banner" hidden><span data-i18n="runs.error.recordChanged">${T("runs.error.recordChanged")}</span><span class="record-actions"><button class="top-button" type="button" data-action="copy-draft"><span data-i18n="runs.conflict.copyDraft">${T("runs.conflict.copyDraft")}</span></button><button class="top-button" type="button" data-action="open-latest"><span data-i18n="runs.conflict.openLatest">${T("runs.conflict.openLatest")}</span></button></span></div>${field("purpose", "runs.run.purpose", 4)}${field("relation", "runs.run.relation", 4)}${field("result", "runs.run.result", 3)}${field("analysis", "runs.run.analysis", 12)}<div class="record-actions"><button class="wandb-button" type="submit"><i data-lucide="save"></i><span data-i18n="runs.actions.save">${T("runs.actions.save")}</span></button><button class="top-button" type="button" data-action="cancel"><i data-lucide="x"></i><span data-i18n="runs.actions.cancel">${T("runs.actions.cancel")}</span></button><span class="edit-status" id="runEditStatus"></span></div></form>`);
    const form = main.querySelector("form");
    this.form = Object.fromEntries(["expected_updated_at", "purpose", "relation", "result", "analysis"].map((name) => [name, form.querySelector(`[name="${name}"]`)]));
    this.formNode = form;
    form.addEventListener("submit", (event) => { event.preventDefault(); this.save(); });
    form.querySelector('[data-action="cancel"]').addEventListener("click", () => this.cancelEdit());
    form.querySelector('[data-action="copy-draft"]').addEventListener("click", () => this.copyDraft());
    form.querySelector('[data-action="open-latest"]').addEventListener("click", () => window.open(window.location.href, "_blank", "noopener"));
    if (this._conflict) form.querySelector(".conflict-banner").hidden = false;
    if (this._saving) this.setSaving(true); // re-rendered while a save is in flight
  }

  draftText() {
    return ["purpose", "relation", "result", "analysis"].map((name) => `## ${name}\n${this.form[name].value}`).join("\n\n");
  }

  async copyDraft() {
    try { await navigator.clipboard.writeText(this.draftText()); } catch { /* the draft stays in the form */ }
  }

  // While the PATCH is in flight the fields are locked (what is typed then would be lost
  // when the form is replaced on success) and Save cannot be pressed again.
  setSaving(on) {
    this._saving = on;
    for (const name of ["purpose", "relation", "result", "analysis"]) {
      if (this.form?.[name]) this.form[name].disabled = on;
    }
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
      const payload = {
        expected_updated_at: form.expected_updated_at.value,
        purpose: form.purpose.value,
        relation: form.relation.value,
        result: form.result.value,
        analysis: form.analysis.value,
      };
      const data = await patchJson(`/api/runs/${enc(this.env.id)}`, payload);
      // Saved: leave edit mode first, then draw the response through the normal render.
      this._editing = false;
      this._conflict = false;
      this.wandb = { data: null, compareRuns: [], compareData: null, compareMode: "intersection" };
      this.tb = { data: null };
      await this.renderFrom(data);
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
