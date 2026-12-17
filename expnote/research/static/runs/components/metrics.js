// Built-in "metrics" component (contract 9.5): the W&B and TensorBoard live panels of the run
// page, moved here unchanged in behaviour. `needs: ["live"]`: they fetch through the current
// workspace, so a linked (read-only) workspace never mounts them. The element ids of today's
// page are kept (wandbFetch, wandbStatus, wandbCharts, tensorboardFetch, ...); the hosting
// <section> carries `wandb-panel` / `tensorboard-panel` through the section's `dom_id`.
import { colorForRun, ensurePlotly, metricLayout, metricPlotOptions, metricTrace, purgeStalePlots, renderPlot } from "/research/runs/charts.js";
import { reasonMessage } from "/research/runs/api.js";
import { idForRun, refreshIcons } from "/research/runs/layout.js";

const enc = encodeURIComponent;

const SOURCES = {
  wandb: {
    prefix: "wandb",
    hint: "runs.wandb.hint",
    fetching: "runs.wandb.fetching",
    noMetrics: "runs.wandb.noMetrics",
    status: (c, d) => c.t("runs.wandb.status", { path: d.run_path, count: d.groups.length, samples: d.samples, source: c.t(d.cached ? "runs.chart.cachedLower" : "runs.chart.liveLower") }),
    path: (id, q) => `/api/runs/${enc(id)}/wandb?${q}`,
    fresh: "refresh=true",
  },
  tensorboard: {
    prefix: "tensorboard",
    hint: "runs.tensorboard.hint",
    fetching: "runs.tensorboard.reading",
    noMetrics: "runs.tensorboard.noMetrics",
    status: (c, d) => c.t("runs.tensorboard.status", { dir: d.source, count: d.groups.length, state: c.t(d.cached ? "runs.chart.cachedLower" : "runs.chart.liveLower") }),
    path: (id, q) => `/api/runs/${enc(id)}/tensorboard?${q}`,
    fresh: "samples=0&refresh=true",
  },
};

const escapeRegExp = (value) => String(value).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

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

const findRunChart = (run, metricName) => {
  for (const group of run.groups || []) for (const chart of group.charts || []) if (chart.metric === metricName) return chart;
  return null;
};

function mountPanel(el, ctx, source) {
  const S = SOURCES[source];
  const isWandb = source === "wandb";
  let c = ctx;
  let dead = false;
  let data = null;
  let compareRuns = [];
  let compareData = null;
  let compareMode = "intersection";
  let modal = null;
  const h = (...args) => c.helpers.h(...args);
  const message = (error) => (error && error.message) || String(error);
  const fail = (text) => { delete status.dataset.dynamic; status.replaceChildren(h("span", { class: "error" }, text)); };

  const fetchLabel = h("span", { "data-i18n": `runs.${source}.fetch` }, c.t(`runs.${source}.fetch`));
  const compareLabel = h("span", { "data-i18n": "runs.wandb.compare" }, c.t("runs.wandb.compare"));
  const fetchButton = h("button", { id: `${S.prefix}Fetch`, class: "wandb-button", type: "button" }, h("i", { "data-lucide": "line-chart" }), fetchLabel);
  const compareButton = isWandb ? h("button", { id: "wandbCompare", class: "top-button", type: "button", hidden: true, disabled: true }, compareLabel) : null;
  const badge = h("span", { id: `${S.prefix}CacheBadge`, class: "badge cache-badge", hidden: true });
  const status = h("span", { id: `${S.prefix}Status`, class: "wandb-status" }, c.t(S.hint));
  const charts = h("div", { id: `${S.prefix}Charts` });
  const compareResults = isWandb ? h("div", { id: "wandbCompareResults" }) : null;
  el.replaceChildren(...[h("div", { class: "wandb-actions" }, fetchButton, compareButton, badge, status), charts, compareResults].filter(Boolean));
  refreshIcons(el);

  const setBadge = (cached) => {
    badge.hidden = false;
    badge.dataset.cached = cached ? "true" : "false";
    badge.textContent = c.t(cached ? "runs.chart.cached" : "runs.chart.live");
    badge.setAttribute("class", `badge cache-badge ${cached ? "cache-badge-cached" : "cache-badge-live"}`);
  };
  const updateCompareButton = () => {
    if (!compareButton) return;
    compareButton.hidden = !data;
    compareButton.disabled = !data;
  };
  const emptyNote = (key) => h("div", { class: "empty", "data-i18n": key }, c.t(key));
  const setStatus = (d) => {
    status.dataset.dynamic = source;
    status.textContent = S.status(c, d);
  };

  function renderSplit(d) {
    charts.replaceChildren();
    if (!(d.groups || []).length) { charts.append(emptyNote(S.noMetrics)); return; }
    charts.append(...d.groups.map((group, gi) => h("div", { class: "wandb-group" }, h("h3", null, group.name),
      h("div", { class: "wandb-chart-grid" }, ...(group.charts || []).map((chart, ci) => h("div", { class: "wandb-chart-card" },
        h("div", { class: "wandb-chart-title" }, chart.metric),
        h("div", { class: "wandb-chart", id: `${S.prefix}-chart-split-${gi}-${ci}` })))))));
    d.groups.forEach((group, gi) => (group.charts || []).forEach((chart, ci) => {
      renderPlot(`${S.prefix}-chart-split-${gi}-${ci}`, [metricTrace(chart)], metricLayout("", false, `${S.prefix}-split-${gi}-${ci}`), metricPlotOptions());
    }));
  }

  const revive = () => {
    if (!data) return;
    updateCompareButton();
    setBadge(Boolean(data.cached));
    setStatus(data);
    if (isWandb && compareData) renderComparison(); else renderSplit(data);
  };

  async function loadCached() {
    try {
      const body = await c.api.get(S.path(c.run.id, "cached_only=true"));
      if (!body.available || dead) return;
      data = body;
      updateCompareButton();
      setBadge(true);
      setStatus({ ...body, cached: true });
      renderSplit(body);
    } catch { /* no local cache yet: the manual fetch button stays as it is */ }
  }

  async function load() {
    try { await ensurePlotly(); } catch { fail(c.t("runs.chart.plotlyUnavailable")); return; }
    fetchButton.disabled = true;
    delete status.dataset.dynamic;
    data = null;
    compareData = null;
    updateCompareButton();
    badge.hidden = true;
    status.textContent = c.t(S.fetching);
    charts.replaceChildren();
    compareResults?.replaceChildren();
    try {
      const body = await c.api.get(S.path(c.run.id, S.fresh));
      if (dead || !charts.isConnected) return;
      if (!body.available) { fail(reasonMessage(body.reason, body.message)); return; }
      data = body;
      renderSplit(body);
      updateCompareButton();
      setBadge(Boolean(body.cached));
      setStatus(body);
    } catch (error) {
      if (error?.name !== "AbortError") fail(message(error));
    } finally {
      fetchButton.disabled = false;
    }
  }

  // ---- comparison (W&B only) -----------------------------------------------------------

  const closeModal = () => { modal?.remove(); modal = null; };

  function recommended(run) {
    const text = String(run.relation || "");
    const ids = new Set();
    for (const candidate of compareRuns) {
      const id = String(candidate.id || "");
      if (!id || id === run.id) continue;
      if (text.includes(`[[${id}]]`) || new RegExp(`(^|[^A-Za-z0-9_-])${escapeRegExp(id)}([^A-Za-z0-9_-]|$)`).test(text)) ids.add(id);
    }
    return ids;
  }

  async function openCompare() {
    const run = c.run;
    if (!(run && data)) return;
    compareRuns = await c.api.get(`/api/runs?collection_id=${enc(run.collection_id)}`);
    if (dead) return;
    const picks = recommended(run);
    const rows = compareRuns.map((row) => {
      const id = idForRun(row);
      return h("label", { class: "compare-row" },
        h("input", { type: "checkbox", value: id, checked: id === run.id ? true : null }),
        h("div", { class: "compare-run" }, h("code", null, id),
          id === run.id ? h("span", { class: "pill", "data-i18n": "runs.compare.current" }, c.t("runs.compare.current")) : null,
          picks.has(id) ? h("span", { class: "star", title: c.t("runs.compare.recommendedTitle") }, "*") : null),
        h("div", { class: "compare-purpose" }, row.purpose ? row.purpose : h("span", { "data-i18n": "runs.common.noPurpose" }, c.t("runs.common.noPurpose"))));
    });
    closeModal();
    const closeBtn = h("button", { class: "top-button", type: "button", "data-action": "close" }, h("span", { "data-i18n": "runs.common.close" }, c.t("runs.common.close")));
    const showBtn = h("button", { class: "wandb-button", type: "button", "data-action": "show" }, h("span", { "data-i18n": "runs.compare.show" }, c.t("runs.compare.show")));
    const backdrop = h("div", { class: "runs-modal-backdrop", id: "wandbCompareModal" },
      h("div", { class: "modal", role: "dialog", "aria-modal": "true" },
        h("div", { class: "modal-header" }, h("div", { class: "modal-title" }, h("h3", { "data-i18n": "runs.wandb.compare" }, c.t("runs.wandb.compare")), closeBtn)),
        h("div", { class: "modal-body" }, ...(rows.length ? rows : [emptyNote("runs.compare.noRuns")])),
        h("div", { class: "modal-footer" }, h("p", { class: "subtle", "data-i18n": "runs.chart.compareFootnote" }, c.t("runs.chart.compareFootnote")), h("div", { class: "wandb-actions" }, showBtn))));
    closeBtn.addEventListener("click", closeModal);
    showBtn.addEventListener("click", () => { loadComparison(backdrop); });
    document.body.append(backdrop);
    modal = backdrop;
  }

  async function loadComparison(box) {
    if (!modal || box !== modal) return;
    const selected = Array.from(box.querySelectorAll('input[type="checkbox"]')).filter((input) => input.checked).map((input) => input.value);
    closeModal();
    if (!selected.length) { compareResults.replaceChildren(h("div", { class: "compare-panel" }, emptyNote("runs.compare.noSelected"))); return; }
    compareResults.replaceChildren(h("div", { class: "compare-panel" }, h("p", { class: "compare-summary" }, c.t("runs.compare.fetching"))));
    charts.replaceChildren();
    const body = await c.api.get(`/api/wandb/compare?${selected.map((id) => `run_id=${enc(id)}`).join("&")}`);
    if (dead || !compareResults.isConnected) return;
    compareData = body;
    compareMode = "intersection";
    renderComparison();
  }

  function closeComparison() {
    compareData = null;
    compareResults.replaceChildren();
    if (data) renderSplit(data);
    updateCompareButton();
  }

  function messages(body) {
    const pill = (item, extra) => h("span", { class: `pill${extra}`, "data-reason": item.reason || "", "data-reason-msg": item.message || "", "data-run-id": item.run_id || "" },
      `${item.run_id}: ${reasonMessage(item.reason, item.message || "")}`);
    const skipped = (body.skipped || []).map((item) => pill(item, ""));
    const errors = (body.errors || []).map((item) => pill(item, " error"));
    return skipped.length || errors.length ? h("p", { class: "compare-summary" }, ...skipped, ...errors) : null;
  }

  function renderComparison() {
    const body = compareData || { runs: [], skipped: [], errors: [] };
    const runs = body.runs || [];
    if (!runs.length) { compareResults.replaceChildren(h("div", { class: "compare-panel" }, emptyNote("runs.compare.noUsable"), messages(body))); return; }
    const metrics = comparisonMetrics(runs, compareMode);
    const groups = groupComparisonMetrics(metrics);
    const toggleLabel = c.t(compareMode === "intersection" ? "runs.compare.showAll" : "runs.compare.showCommon");
    const summary = c.t("runs.compare.summary", { runCount: runs.length, metricCount: metrics.length, modeLabel: c.t(compareMode === "intersection" ? "runs.compare.modeCommon" : "runs.compare.modeTotal") });
    const closeBtn = h("button", { class: "top-button", type: "button", "data-action": "close-comparison" }, h("span", null, c.t("runs.compare.closeComparison")));
    const toggleBtn = h("button", { class: "top-button", type: "button", "data-action": "toggle-mode" }, h("span", null, toggleLabel));
    closeBtn.addEventListener("click", closeComparison);
    toggleBtn.addEventListener("click", () => { compareMode = compareMode === "intersection" ? "union" : "intersection"; renderComparison(); });
    const sections = groups.map((group) => h("div", { class: "wandb-group" }, h("h3", null, group.name),
      h("div", { class: "wandb-chart-grid" }, ...group.items.map((metric) => h("div", { class: "wandb-chart-card" },
        h("div", { class: "wandb-chart-title" }, metric.name), h("div", { class: "wandb-chart", id: `wandb-compare-chart-${metric.index}` }))))));
    compareResults.replaceChildren(h("div", { class: "compare-panel" },
      h("div", { class: "wandb-actions" }, closeBtn, toggleBtn, h("span", { class: "compare-summary", id: "wandbCompareSummary" }, summary)),
      messages(body), ...(sections.length ? sections : [emptyNote("runs.compare.noMetricsMatch")])));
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

  fetchButton.addEventListener("click", () => { load(); });
  compareButton?.addEventListener("click", () => { openCompare(); });
  loadCached();

  return {
    // After a save or a language switch: same fetched data, redrawn in the new language.
    update(next) {
      c = next;
      fetchLabel.textContent = c.t(`runs.${source}.fetch`);
      compareLabel.textContent = c.t("runs.wandb.compare");
      if (data) revive(); else status.textContent = c.t(S.hint);
    },
    destroy() { dead = true; closeModal(); },
  };
}

export default {
  id: "metrics",
  version: 1,
  accepts: { source: { type: "enum", values: ["wandb", "tensorboard"], required: true } },
  needs: ["live"],
  render(el, ctx) {
    const source = ctx.options.source === "tensorboard" ? "tensorboard" : "wandb";
    return mountPanel(el, ctx, source);
  },
};
