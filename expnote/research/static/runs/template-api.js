// Client for GET /api/run-templates (contract 7.1), plus the small shared vocabulary of the
// template layer: labels (3.1), the built-in `ml-rl` fallback (3.4) and the default id.
//
// The API is optional. An older server (404/405/501), a demo export without the route, or a
// failed request all resolve to the built-in `ml-rl` payload, so every page keeps working;
// a request that was aborted is the only error that propagates.
import { getLang, t } from "/research/i18n-research.js";
import { api } from "/research/runs/api.js";

export const DEFAULT_TEMPLATE_ID = "ml-rl";

// ---- labels (3.1) ------------------------------------------------------------------

// A Label is a literal, "@catalog.key", ["English", "中文"] or {en, zh, mixed}.
export function resolveLabel(label, lang = getLang(), translate = t) {
  if (label === null || label === undefined) return "";
  if (typeof label === "string") return label.startsWith("@") ? translate(label.slice(1)) : label;
  if (Array.isArray(label)) {
    const picked = lang === "zh" ? (label[1] ?? label[0]) : label[0];
    return picked === undefined || picked === null ? "" : String(picked);
  }
  if (typeof label === "object") {
    let picked = label[lang];
    if (picked === undefined && lang === "mixed") picked = label.mixed ?? label.en;
    else if (picked === undefined) picked = label.en;
    if (picked === undefined) picked = Object.values(label)[0];
    return picked === undefined || picked === null ? "" : String(picked);
  }
  return String(label);
}

// The English text of the `runs.tpl.*` chrome keys (contract 10). The catalogs (lane E) win;
// this only keeps the template pages readable on a build whose catalogs predate them.
const CHROME_EN = {
  "runs.tpl.unavailable": 'Component "{id}" is not available.',
  "runs.tpl.unavailableVersion": 'Component "{id}" needs version {v}.',
  "runs.tpl.componentError": 'Component "{id}" failed: {message}',
  "runs.tpl.templateFallback": 'Template "{id}" was not found; showing the default.',
  "runs.tpl.rowLabel": "Rows",
  "runs.tpl.colLabel": "Columns",
};

// `translate` is `t` or a ctx's `ctx.t`. A key the catalog does not have comes back as itself.
export function tr(key, params, translate = t) {
  const text = translate(key, params);
  if (text !== key || !(key in CHROME_EN)) return text;
  return CHROME_EN[key].replace(/\{(\w+)\}/g, (match, name) => (params && params[name] !== undefined && params[name] !== null ? String(params[name]) : match));
}

// ---- the built-in ml-rl template (3.4, as resolved by the server) --------------------

export const ML_RL = Object.freeze({
  kind: "expnote-run-template",
  schema_version: 1,
  id: "ml-rl",
  version: 1,
  label: ["ML / RL training", "ML / RL 训练"],
  namespace: null,
  validation: "off",
  statuses: null,
  fields: [
    { key: "algo", type: "scalar", label: "algo" },
    { key: "env_id", type: "scalar", label: "env_id" },
    { key: "seed", type: "scalar", label: "seed" },
    { key: "total_steps", type: "scalar", label: "total_steps" },
    { key: "wandb_url", type: "scalar", label: "wandb_url" },
    { key: "tensorboard_dir", type: "scalar", label: "tensorboard_dir" },
  ],
  list: {
    columns: [
      { id: "run", source: "id", label: "@runs.table.run", col: "id", render: "run-link" },
      { id: "status", source: "status", label: "@runs.table.status", col: "fit", render: "status" },
      { id: "purpose", source: "purpose", label: "@runs.table.purpose", col: "text", render: "math-text" },
      { id: "relation", source: "relation", label: "@runs.table.relation", col: "text", render: "math-text" },
      { id: "result", source: "result", label: "@runs.table.result", col: "text", render: "math-text" },
    ],
  },
  sections: [
    { id: "purpose", component: "text", title: "@runs.run.purpose", options: { field: "purpose" }, editable: true, edit: { rows: 4 } },
    { id: "relation", component: "text", title: "@runs.run.relation", options: { field: "relation" }, editable: true, edit: { rows: 4 } },
    { id: "result", component: "text", title: "@runs.run.result", options: { field: "result" }, editable: true, edit: { rows: 3 } },
    { id: "metadata", component: "metadata", title: "@runs.run.metadata", options: {} },
    { id: "wandb", component: "metrics", title: "@runs.wandb.heading", dom_id: "wandb-panel", when: { present: "wandb_url" }, options: { source: "wandb" } },
    { id: "tensorboard", component: "metrics", title: "@runs.tensorboard.heading", dom_id: "tensorboard-panel", when: { present: "tensorboard_dir" }, options: { source: "tensorboard" } },
    { id: "analysis", component: "markdown", title: "@runs.run.analysis", options: { field: "analysis" }, editable: true, edit: { rows: 12 } },
    { id: "docs", component: "docs", title: "@runs.run.relatedDocs", region: "after", options: {} },
  ],
  benchmark: null,
});

function fallbackPayload() {
  return {
    schema_version: 1,
    default: DEFAULT_TEMPLATE_ID,
    templates: [{
      id: DEFAULT_TEMPLATE_ID, version: 1, label: ML_RL.label, description: null, abstract: false, preset: null,
      source: "builtin", shadows: null, extends: null, topics: 0, problems: [], resolved: ML_RL,
    }],
    field_types: [],
    errors: [],
    fallback: true,
  };
}

// ---- the request ---------------------------------------------------------------------

const TTL_MS = 30_000;
const cache = new Map(); // workspace key -> { at, promise }
const wsKey = (ws) => (ws && ws !== "current" ? ws : "current");

// A server that has no such route answers 404 (older build) or 405/501 (a static demo).
const ABSENT = new Set([404, 405, 501]);

const usable = (data) => Boolean(data && Array.isArray(data.templates));

async function fetchTemplates({ ws, signal }) {
  try {
    const data = await api("/api/run-templates", { ws, signal });
    if (usable(data)) return { payload: data, keep: true };
    return { payload: fallbackPayload(), keep: true };
  } catch (error) {
    if (error?.name === "AbortError" || signal?.aborted) throw error;
    // Absent route: remember it. Any other failure: use the default now, ask again next time.
    return { payload: fallbackPayload(), keep: ABSENT.has(error?.status) };
  }
}

// The templates of a workspace, cached for 30 s per workspace. Never rejects except on abort.
// `force` skips the cache (a run named a template the cached list did not know).
export function loadTemplates({ ws = null, signal, force = false } = {}) {
  const key = wsKey(ws);
  const hit = cache.get(key);
  if (!force && hit && Date.now() - hit.at < TTL_MS) return hit.promise;
  const entry = { at: Date.now(), promise: null };
  entry.promise = fetchTemplates({ ws, signal }).then(({ payload, keep }) => {
    if (!keep && cache.get(key) === entry) cache.delete(key);
    return payload;
  }, (error) => {
    if (cache.get(key) === entry) cache.delete(key);
    throw error;
  });
  cache.set(key, entry);
  return entry.promise;
}

export function forgetTemplates(ws) {
  if (ws === undefined) cache.clear();
  else cache.delete(wsKey(ws));
}

// ---- lookup --------------------------------------------------------------------------

export const templateIdOf = (row) => (row && row.template_id) || DEFAULT_TEMPLATE_ID;

// The resolved template for `id`. An id the payload cannot resolve (or an abstract one) is
// answered with the default and `fallback: true`, with the requested id kept for the notice.
export function pickTemplate(payload, id) {
  const templates = (payload && payload.templates) || [];
  const wanted = id || (payload && payload.default) || DEFAULT_TEMPLATE_ID;
  const entry = templates.find((e) => e.id === wanted && e.resolved && !e.abstract);
  if (entry) return { template: entry.resolved, id: wanted, fallback: false, requested: wanted };
  const base = templates.find((e) => e.id === DEFAULT_TEMPLATE_ID && e.resolved);
  return { template: base ? base.resolved : ML_RL, id: DEFAULT_TEMPLATE_ID, fallback: true, requested: wanted };
}

// The resolved templates the rows of a list use, keyed by id, or `null` when every row is
// plain ml-rl (then no request is made at all and the list is exactly today's).
export async function templatesForRows(rows, { ws = null, signal } = {}) {
  const ids = new Set((rows || []).map(templateIdOf));
  if (!ids.size || (ids.size === 1 && ids.has(DEFAULT_TEMPLATE_ID))) return null;
  const payload = await loadTemplates({ ws, signal });
  const byId = new Map();
  for (const id of ids) byId.set(id, pickTemplate(payload, id).template);
  return { byId, payload };
}

// The template-declared statuses with `tone` (D8), as the list `[{id, label?, tone?}]` or null.
export const statusesOf = (template) => (template && Array.isArray(template.statuses) ? template.statuses : null);
