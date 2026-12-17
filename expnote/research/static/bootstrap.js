// What this server can show, read once from the shell: `<meta name="expnote-bootstrap">`
// (the server injects it per request) or, failing that, the legacy Research-only defaults,
// so the static demo and the headless test shim keep behaving as before.
//
//   hasWorkspace   an expnote workspace is attached: the Runs views are available
//   hasResearch    research projects are mounted
//   entryContext   "root" (opened at `/`) or "research" (opened at `/research/`)
//
// `#/` means: the Runs collections overview when the shell was opened at `/` and a workspace is
// attached (or there is no Research at all); otherwise the Research project index.

export const RUNS_KINDS = new Set(["collections", "collection", "topic", "runs", "run", "docs", "doc", "benchmarks", "benchmark", "w"]);

const LEGACY = { hasWorkspace: false, hasResearch: true, entryContext: "research", defaultWorkspace: null, linkedWorkspaces: [], declared: false };

export function readBootstrap(doc = typeof document !== "undefined" ? document : null) {
  let meta = null;
  try { meta = doc && typeof doc.querySelector === "function" ? doc.querySelector('meta[name="expnote-bootstrap"]') : null; } catch { meta = null; }
  const raw = meta && meta.getAttribute ? meta.getAttribute("content") : "";
  if (!raw) return { ...LEGACY };
  try {
    const data = JSON.parse(raw);
    return {
      hasWorkspace: Boolean(data.hasWorkspace),
      hasResearch: data.hasResearch !== false,
      entryContext: data.entryContext === "root" ? "root" : "research",
      defaultWorkspace: data.defaultWorkspace || null,
      linkedWorkspaces: Array.isArray(data.linkedWorkspaces) ? data.linkedWorkspaces : [],
      declared: true,
    };
  } catch {
    return { ...LEGACY };
  }
}

// Does a bare `#/` open the Runs collections overview?
export function rootIsRuns(boot) {
  if (!boot.hasWorkspace) return false;
  return !boot.hasResearch || boot.entryContext === "root";
}
