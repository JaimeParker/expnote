// Runs routes: hash route kind -> page factory. research.js loads this module on demand,
// so a Research-only session never downloads it.
//
//   #/mocs            MOC overview (also `#/` when the shell was opened at `/`)
//   #/moc/<id>        one MOC            #/topic/<id>  runs of a topic
//   #/runs  #/docs  #/benchmarks         lists (?q=, ?status=)
//   #/run/<id>  #/doc/<id>  #/benchmark/<id>
//   #/w/<ws>/run/<id>  #/w/<ws>/doc/<id>   a linked workspace's record, read-only
import { SqliteDocPage } from "/research/runs/doc-page.js";
import { BenchmarkPage } from "/research/runs/benchmark-page.js";
import { BenchmarksListPage, DocsListPage, MocOverviewPage, MocPage, RunsListPage, TopicPage } from "/research/runs/list-pages.js";
import { RunRecordPage } from "/research/runs/run-page.js";

export { RUNS_KINDS } from "/research/bootstrap.js";

const PAGES = {
  mocs: MocOverviewPage,
  moc: MocPage,
  topic: TopicPage,
  runs: RunsListPage,
  run: RunRecordPage,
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

export async function runsPage(ctx) {
  const route = runsRoute(ctx.parts);
  const Page = route && PAGES[route.kind];
  if (!Page) throw new Error("There is no such Runs page.");
  const page = new Page({ ...ctx, ws: route.ws, arg: route.arg });
  const view = await page.start();
  return { dispose: () => page.destroy(), ...view };
}
