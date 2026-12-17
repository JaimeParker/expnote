// The Runs home (`#/collections`), cockpit style like the Methodology page and the project Overview:
// a primary display (title, one summary line and three gauges), a row of status lights (one per
// run status, each leading to the runs with that status), then the collections, the benchmarks
// and a column chart of the new runs per week. Read-only apart from clearing the W&B cache.
// Measured values (bar heights, segment weights) go through the CSSOM: the CSP has no `style=`.
import { bind, t } from "/research/i18n-research.js";
import { annunciator, clear, gauge, h, pageHead, pfd, withStyle } from "/research/ui.js";
import { pickTemplate, statusesOf } from "/research/runs/template-api.js";
import { benchmarkTable, formatBytes, go, hashFor, collectionTable, paint, statusLabel, statusTone } from "/research/runs/layout.js";

const DAY = 86400000;
const SPARK_WEEKS = 12;
// Week ticks under the column chart: about this many, thinned from the left of the latest week.
const MAX_TICKS = 10;

// A span whose text follows the current language live.
const lab = (key, params) => {
  const node = h("span", null, t(key, params));
  bind(node, "text", (api) => api.t(key, params));
  return node;
};

// ---- weeks ---------------------------------------------------------------------------------

const iso = (ms) => new Date(ms).toISOString().slice(0, 10);

// The Monday (UTC ms) a `%Y-%W` key stands for. SQLite's `%W` starts weeks on Monday and calls
// the days before the year's first Monday week 00, so week 00 is the Monday before January 1:
// the same calendar week as the last week of the year before.
function mondayOf(key) {
  const match = /^(\d{4})-(\d{2})$/.exec(String(key || ""));
  if (!match) return null;
  const jan1 = Date.UTC(Number(match[1]), 0, 1);
  const weekday = (new Date(jan1).getUTCDay() + 6) % 7; // Monday = 0
  const firstMonday = jan1 + ((7 - weekday) % 7) * DAY;
  return firstMonday + (Number(match[2]) - 1) * 7 * DAY;
}

// The Monday (UTC ms) of the week a moment falls in.
function mondayOfDay(ms) {
  const day = Math.floor(ms / DAY) * DAY;
  return day - ((new Date(day).getUTCDay() + 6) % 7) * DAY;
}

// `by_week` ([{week: "2026-44", count}], only the weeks that have runs) as every calendar week
// from the first to the last one, a week without runs counting zero: `[{week: "2026-10-26", count}]`
// (the Monday). The two halves of a week that a new year splits are one week here.
export function weekSeries(byWeek, until = null) {
  const counts = new Map();
  for (const entry of byWeek || []) {
    const monday = mondayOf(entry && entry.week);
    if (monday !== null) counts.set(monday, (counts.get(monday) || 0) + (Number(entry.count) || 0));
  }
  if (!counts.size) return [];
  const first = Math.min(...counts.keys());
  // `until` (ms) carries the series on to the week that holds it: quiet weeks up to now are zeros.
  const now = until === null ? null : mondayOfDay(until);
  const last = Math.max(...counts.keys(), now ?? -Infinity);
  const series = [];
  for (let at = first; at <= last; at += 7 * DAY) series.push({ week: iso(at), count: counts.get(at) || 0 });
  return series;
}

// At least `min` weeks, zeros in front: one busy week is one narrow column, not a wall.
export function padWeeks(series, min) {
  if (!series.length || series.length >= min) return series;
  const first = Date.parse(`${series[0].week}T00:00:00Z`);
  const lead = [];
  for (let i = min - series.length; i > 0; i -= 1) lead.push({ week: iso(first - i * 7 * DAY), count: 0 });
  return [...lead, ...series];
}

// A bar's height as a share of the tallest one (CSSOM `--h`); an empty week is a hairline.
const bar = (cls, count, top) => withStyle(h("i", { class: count ? cls : `${cls} is-zero` }), "--h", (count / top).toFixed(3));

// The last weeks as a few small bars, for under a gauge value.
function sparkline(series) {
  const weeks = series.slice(-SPARK_WEEKS);
  const top = Math.max(1, ...weeks.map((w) => w.count));
  const counts = weeks.map((w) => w.count).join(", ");
  const node = h("div", { class: "runs-spark", role: "img" }, weeks.map((w) => h("span", { class: "runs-spark-col" }, bar("runs-spark-bar", w.count, top))));
  bind(node, "aria-label", (api) => api.t("runs.home.sparkAria", { weeks: weeks.length, counts }));
  return node;
}

// One column per week across the full width, ticks every few weeks, the count in a tooltip.
function weekChart(series) {
  const top = Math.max(1, ...series.map((w) => w.count));
  const peak = Math.max(...series.map((w) => w.count));
  const total = series.reduce((n, w) => n + w.count, 0);
  const step = Math.max(1, Math.ceil(series.length / MAX_TICKS));
  const columns = series.map((w, i) => {
    const label = (series.length - 1 - i) % step === 0 ? h("span", { class: "runs-week-tick num", "data-minor": ((series.length - 1 - i) / step) % 2 ? "" : null }, w.week.slice(5)) : null;
    const col = h("span", { class: "runs-week-col" }, bar("runs-week-bar", w.count, top), label);
    bind(col, "title", (api) => api.t("runs.home.weekTitle", { week: w.week, count: w.count }));
    return col;
  });
  const params = { from: series[0].week, to: series[series.length - 1].week, total, weeks: series.length, peak };
  const node = h("div", { class: "runs-weeks", role: "img" },
    h("span", { class: "runs-weeks-peak num" }, lab("runs.home.peak", { count: peak })),
    h("div", { class: "runs-weeks-plot" }, columns));
  bind(node, "aria-label", (api) => api.t("runs.home.weeksAria", params));
  return node;
}

// ---- parts of the page -------------------------------------------------------------------------

// A section: the title, a hairline, the count at the far right; then the body.
function section(cls, titleKey, count, body) {
  return h("section", { class: `runs-section ${cls}` },
    h("header", { class: "runs-section-head" }, h("h2", null, lab(titleKey)), count === "" ? null : h("span", { class: "count num" }, String(count))),
    body);
}

// A table drawn from an HTML fragment (the shared table fragments), through the shared pass.
function htmlBody(html) {
  const box = h("div", { class: "runs-section-body" });
  paint(box, html);
  return box;
}

// "54 runs in 6 topics across 4 collections · 2 benchmarks": each count with its own plural.
function summaryLine(counts) {
  const text = (api) => api.t("runs.home.subtitle", {
    runs: api.t("runs.home.nRuns", { count: counts.runs }),
    topics: api.t("runs.home.nTopics", { count: counts.topics }),
    collections: api.t("runs.home.nCollections", { count: counts.collections }),
    benchmarks: api.t("runs.home.nBenchmarks", { count: counts.benchmarks }),
  });
  const node = h("span", { class: "runs-summary" }, text({ t }));
  bind(node, "text", text);
  return node;
}

const link = (hash, key) => h("a", { href: hash }, lab(key));

// The statuses a template declares, for a status that more than one template can own: the
// template with most of the runs in that status decides (the counts come from `/api/stats`).
// Null (the legacy look) when the server sends no per-template counts or the template declares none.
function declaredFor(status, runStats, templates) {
  let best = null;
  for (const row of runStats.by_template_status || []) if (row.status === status && (!best || row.count > best.count)) best = row;
  return best && templates ? statusesOf(pickTemplate(templates, best.template_id).template) : null;
}

// The tone a status light takes: a neutral status is a dark light.
const lightTone = (tone) => (tone === "neutral" ? "off" : tone);

// `data`: `{collections, cache, runStats, benchmarks, templates, clearCache}`; `templates` is the
// payload of `/api/run-templates`. Returns the node of the whole page.
export function homeView({ collections, cache, runStats, benchmarks, templates, clearCache }) {
  const byStatus = (runStats.by_status || []).map((s) => {
    const declared = declaredFor(s.status, runStats, templates);
    return { ...s, declared, tone: lightTone(statusTone(s.status, declared)) };
  });
  const totalRuns = byStatus.reduce((n, s) => n + (Number(s.count) || 0), 0);
  const series = padWeeks(weekSeries(runStats.by_week, Date.now()), SPARK_WEEKS);
  const latest = series.length ? series[series.length - 1] : null;
  const topics = runStats.topics ?? collections.reduce((n, m) => n + (Number(m.topic_count) || 0), 0);

  // ---- the primary display ----
  const clearButton = h("button", { class: "cache-clear", type: "button", "data-action": "clear-cache" }, lab("runs.home.clearCache"));
  const cacheGauge = gauge({ label: lab("runs.home.wandbCache"), value: formatBytes(cache.bytes), className: "runs-gauge-cache", note: clearButton });
  clearButton.addEventListener("click", async () => {
    clearButton.setAttribute("disabled", "");
    try {
      const next = await clearCache();
      cacheGauge.querySelector(".gauge-value").textContent = formatBytes(next.bytes);
    } finally {
      clearButton.removeAttribute("disabled");
    }
  });
  const instruments = [
    gauge({
      label: lab("runs.home.gaugeRuns"), value: totalRuns, className: "runs-gauge-runs",
      segments: byStatus.map((s) => ({ key: s.status, tone: s.tone, weight: Number(s.count) || 0 })),
    }),
    gauge({
      label: lab("runs.home.gaugeNew", { week: latest ? latest.week.slice(5) : "—" }), value: latest ? latest.count : 0, className: "runs-gauge-new",
      note: series.length ? sparkline(series) : null,
    }),
    cacheGauge,
  ];
  const head = pfd(pageHead({
    crumbs: [{ labelKey: "runs.home.eyebrow" }],
    title: lab("runs.home.title"),
    meta: [
      summaryLine({ runs: totalRuns, topics, collections: collections.length, benchmarks: benchmarks.length }),
      h("span", { class: "runs-head-links" }, link(hashFor(null, "runs"), "runs.nav.allRuns"), link(hashFor(null, "docs"), "runs.nav.allDocs"), link(hashFor(null, "benchmarks"), "runs.nav.allBenchmarks")),
    ],
  }), instruments, { className: "runs-head" });

  // ---- one light per run status ----
  const lights = byStatus.length
    ? annunciator(byStatus.map((s) => ({
      key: s.status || "unknown",
      label: (() => {
        const node = h("span", null, statusLabel(s.status, s.declared));
        bind(node, "text", () => statusLabel(s.status, s.declared));
        return node;
      })(),
      count: s.count, tone: s.tone,
      onSelect: s.status ? () => go(`${hashFor(null, "runs")}?status=${encodeURIComponent(s.status)}`) : null,
    })), { className: "runs-lights" })
    : null;
  if (lights) {
      bind(lights, "aria-label", (api) => api.t("runs.home.lightsAria"));
  }

  const node = h("div", { class: "cockpit-page runs-home" }, head, lights,
    section("runs-collections", "runs.home.collections", collections.length, htmlBody(collectionTable(collections))),
    benchmarks.length ? section("runs-benchmarks", "runs.home.benchmarks", benchmarks.length, htmlBody(benchmarkTable(benchmarks))) : null,
    section("runs-activity", "runs.home.newRunsPerWeek", "",
      series.length ? weekChart(series) : h("div", { class: "empty" }, lab("runs.home.noActivity"))));
  return node;
}

export function paintHome(main, data) {
  clear(main).append(homeView(data));
}
