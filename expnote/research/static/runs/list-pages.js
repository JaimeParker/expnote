// Runs list-style pages: the Runs home (the collections overview, see home.js), one
// collection, one topic, and the run, doc and benchmark lists.
import { t } from "/research/i18n-research.js";
import { enc, esc } from "/research/runs/api.js";
import { benchmarkTable, addStatusOptions, docTable, emptyKey, ensureMocs, hashFor, hero, paint, topicRunTable } from "/research/runs/layout.js";
import { paintHome } from "/research/runs/home.js";
import { RunsPage } from "/research/runs/page.js";
import { loadTemplates, statusesOf, templatesForRows } from "/research/runs/template-api.js";

const T = (key, params) => esc(t(key, params));
const span = (key) => `<span data-i18n="${key}">${T(key)}</span>`;
const stat = (key, value) => `<div class="stat"><span class="muted" data-i18n="${key}">${T(key)}</span><strong>${value}</strong></div>`;

const cardButton = (hash, title, id, summary) => `<button class="card card-button" data-nav="${esc(hash)}"><h3>${esc(title)}</h3>${id ? `<code>${esc(id)}</code>` : ""}<p class="muted">${esc(summary || t("runs.common.noSummary"))}</p></button>`;

export class MocOverviewPage extends RunsPage {
  titleOf() { return t("runs.nav.mocOverview"); }
  async fetch() {
    const [mocs, cache, runStats, benchmarks, templates] = await Promise.all([
      ensureMocs(this.ctx?.signal),
      this.get("/api/wandb/cache"),
      this.get("/api/stats"),
      this.get("/api/benchmarks"),
      loadTemplates({ ws: this.ws, signal: this.ctx?.signal }),
    ]);
    return { mocs, cache, runStats, benchmarks, templates };
  }
  async paint(env, main) {
    paintHome(main, { ...env, clearCache: () => this.get("/api/wandb/cache", { method: "DELETE" }) });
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
