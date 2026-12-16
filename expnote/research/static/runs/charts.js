// Plotly for Runs: lazy loading, a registry of mounted plots, theme-aware layouts and
// the `{{chart:id}}` doc charts. Generated charts (W&B, TensorBoard, series) follow the
// theme fully; a plotly.json a user script produced only gets the theme as a template
// fallback, so colours the script chose explicitly are kept.
import { getLang, t } from "/research/i18n-research.js";
import { onThemeChange, readThemePalette } from "/research/theme-runtime.js";
import { api, enc, esc, localizedError, reasonMessage } from "/research/runs/api.js";

const PLOTLY_SRC = "/assets/plotly.min.js";
const PLOTLY_LOCALE_SRC = "/assets/plotly-locale-zh-cn.js";
const plotRegistry = new Map();
let plotlyLoadPromise = null;
let plotlyLocalePromise = null;

const plotLocale = () => (getLang() === "zh" ? "zh-CN" : "en");

function loadScriptOnce(src) {
  return new Promise((resolve, reject) => {
    const el = document.createElement("script");
    el.src = src;
    el.async = true;
    el.onload = () => resolve();
    el.onerror = () => reject(new Error(`failed to load ${src}`));
    document.head.appendChild(el);
  });
}

export async function ensurePlotlyLocale() {
  if (!window.Plotly) return false;
  try {
    if (window.ExpnotePlotlyZhCn) {
      if (typeof window.Plotly.register === "function") window.Plotly.register(window.ExpnotePlotlyZhCn);
    } else if (getLang() === "zh") {
      if (!plotlyLocalePromise) plotlyLocalePromise = loadScriptOnce(PLOTLY_LOCALE_SRC).catch((err) => { plotlyLocalePromise = null; throw err; });
      await plotlyLocalePromise;
      if (window.ExpnotePlotlyZhCn && typeof window.Plotly.register === "function") window.Plotly.register(window.ExpnotePlotlyZhCn);
    }
  } catch { /* the locale is optional: plots fall back to English labels */ }
  return true;
}

export async function ensurePlotly() {
  if (!window.Plotly) {
    if (!plotlyLoadPromise) {
      plotlyLoadPromise = loadScriptOnce(PLOTLY_SRC)
        .then(() => { if (!window.Plotly) throw new Error("plotly unavailable"); })
        .catch((err) => { plotlyLoadPromise = null; throw err; });
    }
    await plotlyLoadPromise;
  }
  await ensurePlotlyLocale();
  return window.Plotly;
}

export function purgeStalePlots() {
  plotRegistry.forEach((rec, id) => { if (!document.getElementById(id)) plotRegistry.delete(id); });
}

// ---- theme -----------------------------------------------------------------

// The default look (cockpit, light, no tokens) keeps the exact original colours.
const DEFAULT_PAPER = "#fff";
const DEFAULT_GRID = "rgba(31,41,55,0.10)";
const RUN_COLORS = ["#2f5bd8", "#0f9f8f", "#b54708", "#b42318", "#7c3aed", "#0284c7", "#16a34a", "#db2777", "#ca8a04", "#475569"];

function colorway(palette) {
  const lanes = Array.isArray(palette.lanes) ? palette.lanes.filter(Boolean) : [];
  const base = [palette.accent, ...lanes, palette.amber, palette.red, palette.green, palette.violet].filter(Boolean);
  return base.length ? base : RUN_COLORS;
}

// A Plotly layout fragment carrying the theme: surfaces, text, grid lines, colour cycle.
export function themeLayout(palette = readThemePalette()) {
  if (!palette || palette.isDefault || !palette.bg) return null;
  const surface = palette.panel || palette.bg;
  const axis = { gridcolor: palette.rule, zerolinecolor: palette.rule, linecolor: palette.rule };
  return {
    paper_bgcolor: surface,
    plot_bgcolor: surface,
    font: { color: palette.ink, family: palette.fontBody || undefined },
    colorway: colorway(palette),
    xaxis: { ...axis },
    yaxis: { ...axis },
    legend: { font: { color: palette.ink } },
  };
}

function mergeDeep(base, extra) {
  const out = { ...(base || {}) };
  for (const [key, value] of Object.entries(extra || {})) {
    out[key] = value && typeof value === "object" && !Array.isArray(value) && out[key] && typeof out[key] === "object" && !Array.isArray(out[key])
      ? mergeDeep(out[key], value)
      : value;
  }
  return out;
}

// The layout actually drawn for a registry entry under the current theme.
export function layoutFor(rec, palette = readThemePalette()) {
  const theme = themeLayout(palette);
  if (!theme) return rec.layout;
  if (rec.mode === "user") {
    // template.layout sits under every explicit value of the user's own layout.
    // A named Plotly template string (e.g. "plotly_white") was chosen explicitly.
    const own = rec.layout || {};
    if (typeof own.template === "string") return own;
    const ownTemplate = own.template && typeof own.template === "object" && !Array.isArray(own.template) ? own.template : {};
    const template = { ...ownTemplate, layout: mergeDeep(theme, (ownTemplate.layout && typeof ownTemplate.layout === "object") ? ownTemplate.layout : {}) };
    return { ...own, template };
  }
  return mergeDeep(rec.layout, theme);
}

export function colorForRun(runId, palette = readThemePalette()) {
  let hash = 0;
  for (const char of String(runId)) hash = ((hash << 5) - hash + char.charCodeAt(0)) | 0;
  const colors = themeLayout(palette) ? colorway(palette) : RUN_COLORS;
  return colors[Math.abs(hash) % colors.length];
}

// ---- plots -----------------------------------------------------------------

export async function renderPlot(id, data, layout, config, { mode = "metric" } = {}) {
  let lib = null;
  try { lib = await ensurePlotly(); } catch { return false; }
  if (!lib || !document.getElementById(id)) return false;
  purgeStalePlots();
  const safeLayout = Object.assign({}, layout || {}, { uirevision: id });
  const safeConfig = Object.assign({ responsive: true, displaylogo: false }, config || {}, { locale: plotLocale() });
  const rec = { data: data || [], layout: safeLayout, config: safeConfig, mode };
  plotRegistry.set(id, rec);
  try { await window.Plotly.newPlot(id, rec.data, layoutFor(rec), safeConfig); } catch { return false; }
  return true;
}

export async function refreshPlots() {
  purgeStalePlots();
  if (!plotRegistry.size) return;
  try {
    if (!window.Plotly) await ensurePlotly(); else await ensurePlotlyLocale();
  } catch { return; }
  if (!window.Plotly || typeof window.Plotly.react !== "function") return;
  purgeStalePlots();
  const palette = readThemePalette();
  plotRegistry.forEach((rec, id) => {
    if (!document.getElementById(id)) return;
    try { window.Plotly.react(id, rec.data, layoutFor(rec, palette), { ...rec.config, locale: plotLocale() }); } catch { /* a plot that cannot redraw stays as it was */ }
  });
}

// One subscription for the module: a theme change restyles every mounted plot in place.
const THEME_DEBOUNCE_MS = 150;
let themeSubscription = null;
let themeTimer = null;
export function followTheme() {
  if (!themeSubscription) {
    themeSubscription = onThemeChange(() => {
      if (themeTimer !== null) clearTimeout(themeTimer);
      themeTimer = setTimeout(() => {
        themeTimer = null;
        refreshPlots();
      }, THEME_DEBOUNCE_MS);
    });
  }
  return themeSubscription;
}
followTheme();

export function metricTrace(chart) {
  return {
    x: chart.x || [],
    y: chart.y || [],
    mode: "lines",
    type: "scatter",
    name: chart.metric,
    hovertemplate: "%{x}<br>%{y}<extra>%{fullData.name}</extra>",
  };
}

export function metricLayout(title, showLegend, uirevision) {
  return {
    uirevision: uirevision || "runs-metrics",
    margin: { l: 54, r: 18, t: 12, b: 42 },
    title: title ? { text: title, font: { size: 13 } } : undefined,
    xaxis: { title: "_step", gridcolor: DEFAULT_GRID, zeroline: false },
    yaxis: { gridcolor: DEFAULT_GRID, zeroline: false },
    showlegend: showLegend,
    legend: { orientation: "h", y: -0.22 },
    paper_bgcolor: DEFAULT_PAPER,
    plot_bgcolor: DEFAULT_PAPER,
  };
}

export function metricPlotOptions() {
  return { responsive: true, displaylogo: false, locale: plotLocale() };
}

// ---- doc charts (`{{chart:id}}`) --------------------------------------------

function docChartMeta(data) {
  if (data.original_points === undefined) return "";
  return `<p class="muted" data-points-returned="${esc(data.returned_points)}" data-points-total="${esc(data.original_points)}">${esc(t("runs.chart.pointsShown", { returned: data.returned_points, total: data.original_points }))}</p>`;
}

export async function renderDocChartPayload(docId, chart, data, ws) {
  const chartId = chart.dataset.chartId;
  const title = esc(data.title || chartId);
  // A linked workspace is read-only: its charts are never re-rendered from here.
  const linked = Boolean(ws) && ws !== "current";
  const refresh = data.type === "python" && !linked
    ? `<button class="top-button" type="button" data-action="refresh-chart"><span data-i18n="runs.chart.refresh">${esc(t("runs.chart.refresh"))}</span></button>`
    : "";
  chart.innerHTML = `<div class="doc-chart-header"><div class="doc-chart-title">${title}</div><div>${refresh}</div></div><div class="doc-chart-body"></div>`;
  const button = chart.querySelector('[data-action="refresh-chart"]');
  if (button) button.addEventListener("click", () => renderDocChart(docId, chart, true, ws));
  const body = chart.querySelector(".doc-chart-body");
  if (!data.available) {
    const details = data.details ? `\n${data.details}` : "";
    body.innerHTML = `<div class="doc-chart-error">${esc(reasonMessage(data.reason, data.message))}${esc(details)}</div>`;
    return;
  }
  if (data.plotly) {
    const lib = await ensurePlotly().catch(() => null);
    if (!document.contains(body)) return;
    if (lib) {
      const targetId = `doc-chart-${chartId.replace(/[^A-Za-z0-9_-]/g, "-")}-${Math.random().toString(16).slice(2)}`;
      body.innerHTML = `<div class="doc-chart-plot" id="${targetId}"></div>${docChartMeta(data)}`;
      const layout = Object.assign({}, data.plotly.layout || {});
      const config = Object.assign({ responsive: true, displaylogo: false }, data.plotly.config || {});
      // The user's own plotly.json: the theme only fills what the script left unset.
      renderPlot(targetId, data.plotly.data || [], layout, config, { mode: "user" });
      return;
    }
    // Plotly failed to load: fall through to the static PNG when present.
  }
  if (data.png_url) {
    const plotlyError = data.plotly_error ? `<p class="doc-chart-error">${esc(reasonMessage(data.plotly_error.reason, data.plotly_error.message))}</p>` : "";
    body.innerHTML = `${plotlyError}<img class="doc-chart-image" src="${esc(data.png_url)}" alt="${title}">${docChartMeta(data)}`;
    return;
  }
  body.innerHTML = `<div class="doc-chart-error">${esc(t("runs.chart.noOutput"))}</div>`;
}

export async function renderDocChart(docId, chart, refresh, ws) {
  const chartId = chart.dataset.chartId;
  const body = chart.querySelector(".doc-chart-body") || chart;
  body.innerHTML = `<span class="muted">${esc(t("runs.chart.loading"))}</span>`;
  try {
    const path = `/api/docs/${enc(docId)}/charts/${enc(chartId)}${refresh ? "/refresh" : ""}`;
    const data = await api(path, { method: refresh ? "POST" : "GET", ws });
    if (!document.contains(chart)) return;
    await renderDocChartPayload(docId, chart, data, ws);
  } catch (err) {
    body.innerHTML = `<div class="doc-chart-error">${esc(localizedError(err))}</div>`;
  }
}

// Mount every `.doc-chart[data-chart-id]` under `root`.
export async function loadDocCharts(root, docId, ws) {
  const charts = Array.from(root.querySelectorAll(".doc-chart[data-chart-id]"));
  await Promise.all(charts.map((chart) => renderDocChart(docId, chart, false, ws)));
}
