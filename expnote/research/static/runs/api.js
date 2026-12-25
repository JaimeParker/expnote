// Runs REST client: the /api/runs, /api/docs, /api/benchmarks, /api/collections endpoints.
// FastAPI answers errors as {"detail": ...}; every failure becomes an AppError whose
// message is already in the interface language (localizedDetail below).
import { getLang, has, t } from "/research/i18n-research.js";

const DETAIL_ERROR_KEYS = {
  "Collection not found": "runs.error.collectionNotFound",
  "Run not found": "runs.error.runNotFound",
  "Doc not found": "runs.error.docNotFound",
  "Benchmark not found": "runs.error.benchmarkNotFound",
  "Asset not found": "runs.error.assetNotFound",
  "asset not found": "runs.error.assetNotFoundLower",
  "Plotly is not installed": "runs.error.plotlyNotInstalled",
  "No editable fields provided": "runs.error.noEditableFields",
  "expected_updated_at is required": "runs.error.expectedUpdatedAtRequired",
  "Record changed since it was loaded. Refresh before saving.": "runs.error.recordChanged",
};
const REASON_ERROR_KEYS = {
  missing_wandb_url: "runs.error.reason.missingWandbUrl",
  missing_tensorboard_dir: "runs.error.reason.missingTensorboardDir",
  no_cache: "runs.error.reason.noCacheWandb",
  run_not_found: "runs.error.reason.runNotFound",
  wandb_not_installed: "runs.error.reason.wandbNotInstalled",
  tensorboard_not_installed: "runs.error.reason.tensorboardNotInstalled",
  invalid_url: "runs.error.reason.invalidUrl",
  wandb_api_error: "runs.error.reason.wandbApiError",
  path_not_found: "runs.error.reason.pathNotFound",
  tensorboard_read_error: "runs.error.reason.tensorboardReadError",
  invalid_plotly_json: "runs.error.reason.invalidPlotlyJson",
  invalid_manifest: "runs.error.reason.invalidManifest",
  unsupported_chart_type: "runs.error.reason.unsupportedChartType",
  chart_not_found: "runs.error.reason.chartNotFound",
  unsupported_source: "runs.error.reason.unsupportedSource",
  source_not_found: "runs.error.reason.sourceNotFound",
  missing_column: "runs.error.reason.missingColumn",
  numpy_not_installed: "runs.error.reason.numpyNotInstalled",
  missing_array: "runs.error.reason.missingArray",
  invalid_array: "runs.error.reason.invalidArray",
  missing_output: "runs.error.reason.missingOutput",
  script_not_found: "runs.error.reason.scriptNotFound",
  python_timeout: "runs.error.reason.pythonTimeout",
  python_failed: "runs.error.reason.pythonFailed",
  invalid_path: "runs.error.reason.invalidPath",
  non_numeric_value: "runs.error.reason.nonNumericValue",
  length_mismatch: "runs.error.reason.lengthMismatch",
};

const isMixed = () => getLang() === "mixed";

export function localizedDetail(raw) {
  const text = String(raw || "");
  if (isMixed()) return text;
  if (DETAIL_ERROR_KEYS[text]) return t(DETAIL_ERROR_KEYS[text]);
  const unsupported = text.match(/^Unsupported fields: ([\s\S]*)$/);
  if (unsupported) return t("runs.error.unsupportedFields", { fields: unsupported[1] });
  const editable = text.match(/^Editable fields must be strings: ([\s\S]*)$/);
  if (editable) return t("runs.error.editableFieldsMustBeStrings", { fields: editable[1] });
  return text;
}

export function reasonMessage(reason, message) {
  const raw = `${reason}: ${message}`;
  if (isMixed()) return raw;
  let key = REASON_ERROR_KEYS[reason];
  if (reason === "no_cache" && String(message || "").indexOf("TensorBoard") >= 0) key = "runs.error.reason.noCacheTensorboard";
  if (!key || !has(key)) return raw;
  return t(key, { reason, message });
}

export class AppError extends Error {
  constructor(detail, { status = 0, raw = "", extra = null } = {}) {
    super(localizedDetail(detail));
    this.name = "AppError";
    this.detail = detail;
    this.status = status;
    // The server's error code, when it names one (as ApiError and write errors carry it).
    this.code = extra?.code || null;
    this.rawMessage = raw;
    this.extra = extra;
  }
  get isConflict() { return this.status === 409; }
}

export function localizedError(error) {
  if (error instanceof AppError) return localizedDetail(error.detail);
  const raw = String((error && error.message) || error || "");
  try {
    const parsed = JSON.parse(raw);
    if (parsed && typeof parsed.detail === "string") return localizedDetail(parsed.detail);
  } catch { /* not a JSON body */ }
  return localizedDetail(raw);
}

function fromBody(text, status) {
  let detail = text;
  let extra = null;
  try {
    const parsed = JSON.parse(text);
    if (parsed && typeof parsed.detail === "string") detail = parsed.detail;
    if (parsed && typeof parsed === "object") extra = parsed;
  } catch { /* plain text body */ }
  return new AppError(detail, { status, raw: text, extra });
}

// The per-process write token the server templated into the shell. Runs writes carry it
// like Research writes do; the endpoints still answer without one (CLI/script clients).
function writeToken() {
  const meta = typeof document?.querySelector === "function" ? document.querySelector('meta[name="expnote-token"]') : null;
  return (meta && meta.getAttribute("content")) || "";
}

// `ws` names a linked (read-only) workspace; the current one is the default.
export function withWorkspace(path, ws) {
  if (!ws || ws === "current") return path;
  return `${path}${path.includes("?") ? "&" : "?"}ws=${encodeURIComponent(ws)}`;
}

export async function request(path, { method = "GET", body, signal, ws, headers = {} } = {}) {
  const init = { method, headers: { ...headers }, signal };
  if (body !== undefined) {
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(body);
  }
  if (method !== "GET") init.headers["X-Expnote-Token"] = writeToken();
  const response = await fetch(withWorkspace(path, ws), init);
  if (!response.ok) throw fromBody(await response.text(), response.status);
  return response.json();
}

export const api = (path, options = {}) => request(path, options);
export const patchJson = (path, payload, options = {}) => request(path, { ...options, method: "PATCH", body: payload });
export const enc = encodeURIComponent;

export function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
