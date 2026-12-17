// Runs list-style pages: the MOC overview, one MOC, one topic, and the run, doc and
// benchmark lists.
import { t } from "/research/i18n-research.js";
import { enc, esc } from "/research/runs/api.js";
import { addStatusOptions, ensureMocs, benchmarkTable, docTable, emptyKey, formatBytes, hashFor, hero, paint, topicRunTable } from "/research/runs/layout.js";
import { RunsPage } from "/research/runs/page.js";
import { statusesOf, templatesForRows } from "/research/runs/template-api.js";

const T = (key, params) => esc(t(key, params));
const span = (key) => `<span data-i18n="${key}">${T(key)}</span>`;
const stat = (key, value) => `<div class="stat"><span class="muted" data-i18n="${key}">${T(key)}</span><strong>${value}</strong></div>`;

function weeklyRunBars(byWeek) {
  if (!byWeek || !byWeek.length) return "";
  const maxCount = Math.max(...byWeek.map((w) => w.count));
  const rows = byWeek.map((w) => `<div class="stat-bar"><span>${esc(w.week)}</span><span class="stat-bar-track"><span class="stat-bar-fill" data-pct="${maxCount ? Math.round((w.count / maxCount) * 100) : 0}"></span></span><span>${w.count}</span></div>`).join("");
  return `<h2 data-i18n="runs.home.newRunsPerWeek">${T("runs.home.newRunsPerWeek")}</h2><div class="stat-bars">${rows}</div>`;
}

// Widths come from data-pct through the CSSOM: no inline style attribute under the CSP.
function applyBarWidths(root) {
  for (const fill of root.querySelectorAll(".stat-bar-fill[data-pct]")) fill.style.setProperty("width", `${fill.getAttribute("data-pct")}%`);
}

const cardButton = (hash, title, id, summary) => `<button class="card card-button" data-nav="${esc(hash)}"><h3>${esc(title)}</h3>${id ? `<code>${esc(id)}</code>` : ""}<p class="muted">${esc(summary || t("runs.common.noSummary"))}</p></button>`;

export class MocOverviewPage extends RunsPage {
  titleOf() { return t("runs.nav.mocOverview"); }
  async fetch() {
    const [mocs, cache, runStats, benchmarks] = await Promise.all([
      ensureMocs(this.ctx?.signal),
      this.get("/api/wandb/cache"),
      this.get("/api/stats"),
      this.get("/api/benchmarks"),
    ]);
    return { mocs, cache, runStats, benchmarks };
  }
  async paint({ mocs, cache, runStats, benchmarks }, main) {
    const statusStats = runStats.by_status.map((s) => `<div class="stat"><span class="muted">${esc(s.status || t("runs.common.unknown"))}</span><strong>${s.count}</strong></div>`).join("");
    const stats = `<div class="stats">${stat("runs.home.mocs", mocs.length)}${stat("runs.home.benchmarks", benchmarks.length)}${statusStats}<div class="stat"><span class="muted" data-i18n="runs.home.wandbCache">${T("runs.home.wandbCache")}</span><strong class="wandb-cache-size">${formatBytes(cache.bytes)}</strong><button class="top-button" type="button" data-action="clear-cache"><span data-i18n="runs.home.clearCache">${T("runs.home.clearCache")}</span></button></div></div>`;
    const benchmarksSection = benchmarks.length
      ? `<h2 data-i18n="runs.home.benchmarks">${T("runs.home.benchmarks")}</h2><div class="grid">${benchmarks.map((b) => cardButton(hashFor(null, "benchmark", b.id), b.title, b.id, b.summary)).join("")}</div>`
      : "";
    paint(main, `${hero(span("runs.home.title"), span("runs.home.subtitle"), stats)}${weeklyRunBars(runStats.by_week)}<h2 data-i18n="runs.home.mocs">${T("runs.home.mocs")}</h2><div class="grid">${mocs.map((m) => cardButton(hashFor(null, "moc", m.id), m.title, m.id, m.summary)).join("")}</div>${benchmarksSection}`);
    applyBarWidths(main);
    main.querySelector('[data-action="clear-cache"]')?.addEventListener("click", async () => {
      const next = await this.get("/api/wandb/cache", { method: "DELETE" });
      const target = main.querySelector(".wandb-cache-size");
      if (target) target.textContent = formatBytes(next.bytes);
    });
  }
}

export class MocPage extends RunsPage {
  titleOf(env) { return env?.title || ""; }
  async fetch() {
    await ensureMocs(this.ctx?.signal);
    return this.get(`/api/mocs/${enc(this.ctx.arg)}`);
  }
  async paint(moc, main) {
    const stats = `<div class="stats">${stat("runs.moc.topics", moc.topics.length)}${stat("runs.moc.docs", moc.docs.length)}</div>`;
    const topics = moc.topics.map((topic) => cardButton(hashFor(null, "topic", topic.id), topic.title, "", topic.summary)).join("") || emptyKey("runs.moc.noTopics");
    paint(main, `${hero(esc(moc.title), `<code>${esc(moc.id)}</code> ${esc(moc.summary || "")}`, stats)}<h2 data-i18n="runs.moc.topics">${T("runs.moc.topics")}</h2><div class="grid grid-stack">${topics}</div><h2 data-i18n="runs.moc.docs">${T("runs.moc.docs")}</h2>${docTable(moc.docs, null)}`);
  }
}

// The templates the rows use (null for a list of plain ml-rl runs: no extra request), and the
// statuses they declare added to the toolbar's filter.
async function runListView(page, runs) {
  const view = await templatesForRows(runs, { ws: page.ws, signal: page.ctx?.signal });
  if (view) for (const template of view.byId.values()) addStatusOptions(page.frame?.status, statusesOf(template));
  return view;
}

export class TopicPage extends RunsPage {
  titleOf(env) { return env?.[0]?.topic_title || t("runs.topic.titleDefault"); }
  async fetch() {
    await ensureMocs(this.ctx?.signal);
    return this.get(`/api/topics/${enc(this.ctx.arg)}/runs`);
  }
  async paint(runs, main) {
    const view = await runListView(this, runs);
    const title = runs[0] ? esc(runs[0].topic_title) : T("runs.topic.titleDefault");
    const subtitle = runs[0] ? `${esc(runs[0].moc_title)} / <code>${esc(runs[0].moc_id)}</code>` : span("runs.topic.noRunsYet");
    paint(main, `${hero(title, subtitle, `<div class="stats">${stat("runs.topic.runs", runs.length)}</div>`)}<h2 data-i18n="runs.topic.runs">${T("runs.topic.runs")}</h2>${topicRunTable(runs, null, view)}`);
  }
}

function listQuery(params, names) {
  const query = new URLSearchParams();
  for (const name of names) if (params?.get?.(name)) query.set(name, params.get(name));
  return query.toString();
}

export class RunsListPage extends RunsPage {
  titleOf() { return t("runs.list.title"); }
  async fetch() {
    await ensureMocs(this.ctx?.signal);
    return this.get(`/api/runs?${listQuery(this.ctx?.params, ["q", "status"])}`);
  }
  async paint(runs, main) {
    const view = await runListView(this, runs);
    paint(main, `${hero(span("runs.list.title"), span("runs.list.subtitle"), `<div class="stats">${stat("runs.list.rows", runs.length)}</div>`)}${topicRunTable(runs, null, view)}`);
  }
}

export class DocsListPage extends RunsPage {
  titleOf() { return t("runs.docs.title"); }
  async fetch() {
    await ensureMocs(this.ctx?.signal);
    return this.get(`/api/docs?${listQuery(this.ctx?.params, ["q"])}`);
  }
  async paint(docs, main) {
    paint(main, `${hero(span("runs.docs.title"), span("runs.docs.subtitle"), `<div class="stats">${stat("runs.docs.count", docs.length)}</div>`)}${docTable(docs, null)}`);
  }
}

export class BenchmarksListPage extends RunsPage {
  titleOf() { return t("runs.benchmarks.title"); }
  async fetch() { return this.get("/api/benchmarks"); }
  async paint(benchmarks, main) {
    paint(main, `${hero(span("runs.benchmarks.title"), span("runs.benchmarks.subtitle"), `<div class="stats">${stat("runs.home.benchmarks", benchmarks.length)}</div>`)}${benchmarkTable(benchmarks)}`);
  }
}
