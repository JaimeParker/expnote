// Runs routes: hash route kind -> page factory. research.js loads this module on demand,
// so a Research-only session never downloads it.
//
//   #/collections       Collections overview (also `#/` when the shell was opened at `/`)
//   #/collection/<id>   one collection         #/topic/<id>  runs of a topic
//   #/runs  #/docs  #/benchmarks         lists (?q=, ?status=)
//   #/run/<id>  #/doc/<id>  #/benchmark/<id>
//   #/w/<ws>/run/<id>  #/w/<ws>/doc/<id>   a linked workspace's record, read-only
//
// A run opens in TemplatePage, whatever its template (ml-rl and untagged runs included).
import { SqliteDocPage } from "/research/runs/doc-page.js";
import { BenchmarkPage } from "/research/runs/benchmark-page.js";
import { BenchmarksListPage, DocsListPage, CollectionsOverviewPage, CollectionPage, RunsListPage, TopicPage } from "/research/runs/list-pages.js";
import { TemplatePage } from "/research/runs/template-page.js";
import { api, enc } from "/research/runs/api.js";
import { DEFAULT_TEMPLATE_ID, templateIdOf } from "/research/runs/template-api.js";
import { loadUserComponents } from "/research/runs/user-components.js";
// The built-in components register themselves (and load their stylesheet) on import.
import "/research/runs/components/index.js";

export { RUNS_KINDS } from "/research/bootstrap.js";

const PAGES = {
  collections: CollectionsOverviewPage,
  collection: CollectionPage,
  topic: TopicPage,
  runs: RunsListPage,
  run: TemplatePage,
  docs: DocsListPage,
  doc: SqliteDocPage,
  benchmarks: BenchmarksListPage,
  benchmark: BenchmarkPage,
};

// Split `w/<ws>/<kind>/<arg>` into the workspace key and the plain route.
export function runsRoute(parts) {
  let [kind, ...rest] = parts;
  let ws = null;
  if (kind === "w" && rest.length >= 2) {
    ws = rest[0];
    [kind, ...rest] = rest.slice(1);
  }
  if (!PAGES[kind]) return null;
  if (ws && kind !== "run" && kind !== "doc") return null; // only records open in a linked workspace
  return { kind, ws, arg: rest.join("/") };
}

// The run is fetched once here and handed to the page, which uses it as its first load. A
// template other than ml-rl may use opt-in user components; those load before the page draws.
async function runPage(route, ctx) {
  const run = await api(`/api/runs/${enc(route.arg)}`, { signal: ctx.signal, ws: route.ws });
  if (templateIdOf(run) !== DEFAULT_TEMPLATE_ID) await loadUserComponents();
  return { Page: TemplatePage, prefetched: run };
}

export async function runsPage(ctx) {
  const route = runsRoute(ctx.parts);
  let Page = route && PAGES[route.kind];
  if (!Page) throw new Error("There is no such Runs page.");
  let extra = {};
  if (route.kind === "run") ({ Page, ...extra } = await runPage(route, ctx));
  const page = new Page({ ...ctx, ws: route.ws, arg: route.arg, ...extra });
  const view = await page.start();
  return { dispose: () => page.destroy(), ...view };
}
