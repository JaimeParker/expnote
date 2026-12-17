// Helpers shared by the built-in components (not a component itself). Everything here builds
// DOM nodes through `ctx.helpers.h` and text nodes: nothing is assembled as an HTML string,
// so a stored value can never become markup (strict CSP, no inline style or handler).
//
// Numbers, booleans and success-rate intervals come from `field-types.js`, the one formatter
// (the twin of Python `run_templates/fields.py`); this file only lays them out.
import { formatNumber, numberOf, ratioInfo, ratioText as plainRatioText, pct, wilson } from "/research/runs/field-types.js";

export { wilson };

export const present = (value) => {
  if (value === undefined || value === null || value === "") return false;
  if (Array.isArray(value)) return value.length > 0;
  if (typeof value === "object") return Object.keys(value).length > 0;
  return true;
};

export const inferType = (value) => {
  if (typeof value === "string") return "text";
  if (typeof value === "number") return "float";
  if (typeof value === "boolean") return "bool";
  if (Array.isArray(value)) return value.length && value.every((v) => v && typeof v === "object" && !Array.isArray(v)) ? "table" : "list";
  if (value && typeof value === "object") return "kv";
  return "json";
};

// ---- links ---------------------------------------------------------------------

const hasScheme = (url, schemes) => {
  const text = String(url || "").trim();
  return schemes.some((scheme) => text.toLowerCase().startsWith(`${scheme}:`) && text.length > scheme.length + 1);
};
export const isHttpUrl = (url) => hasScheme(url, ["http", "https"]) && /^https?:\/\/\S+$/i.test(String(url).trim());
// Viewer deep links may also be foxglove:// ; nothing else (never javascript: or data:).
export const isViewerUrl = (url) => isHttpUrl(url) || /^foxglove:\/\/\S+$/i.test(String(url || "").trim());

export function link(ctx, href, text, { schemes = "http", className = "" } = {}) {
  const ok = schemes === "viewer" ? isViewerUrl(href) : isHttpUrl(href);
  if (!ok) return ctx.helpers.h("span", { class: className || null }, text);
  return ctx.helpers.h("a", { href: String(href).trim(), target: "_blank", rel: "noreferrer noopener", class: className || null }, text);
}

// ---- labels ----------------------------------------------------------------------

export const labelOf = (ctx, def, key) => {
  if (def && def.label !== undefined && def.label !== null) return ctx.label(def.label);
  return key ?? def?.key ?? "";
};

// ---- success rate: Wilson score interval (contract 4.1) ------------------------------------

// The pieces of the one-line text "14/20 = 70.0% (Wilson 95% CI 48.1–85.5%)"; null for a value
// that is not a valid {k, n} (it is shown as JSON then, like the Python formatter does).
export function ratioParts(ctx, value) {
  const info = ratioInfo(value);
  if (!info) return null;
  const { head, ci } = info;
  if (!ci) return { head, main: head, ci: "", noCi: info.noCi ? ctx.t("runs.field.ratio.noCi") : "" };
  const label = ctx.t("runs.field.ratio.ci", { method: "Wilson", level: Math.round(ci.level * 100) });
  return { head, main: `${head} = ${pct(ci.p)}%`, ci: `(${label} ${pct(ci.lo)}–${pct(ci.hi)}%)` };
}

export const ratioText = (ctx, value) => {
  const parts = ratioParts(ctx, value);
  if (!parts) return plainRatioText(value);
  return [parts.main, parts.ci || parts.noCi].filter(Boolean).join(" ");
};

// ---- bytes ---------------------------------------------------------------------------

export function formatBytes(bytes) {
  const value = Number(bytes || 0);
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  if (value < 1024 * 1024 * 1024) return `${(value / 1024 / 1024).toFixed(1)} MB`;
  return `${(value / 1024 / 1024 / 1024).toFixed(1)} GB`;
}

export const baseName = (uri) => String(uri || "").replace(/[?#].*$/, "").replace(/\/+$/, "").split("/").pop() || String(uri || "");

// ---- one value, by field type (contract 4) -------------------------------------------------

const OUTCOME_TONE = { success: "ok", partial: "warn", failure: "bad", aborted_safety: "bad", invalid_infra: "off" };
export const outcomeTone = (value) => OUTCOME_TONE[String(value)] || "";

export function enumLabel(ctx, def, value) {
  for (const entry of def?.values || []) {
    if (entry && typeof entry === "object" && entry.id === value) return ctx.label(entry.label ?? entry.id);
  }
  return String(value);
}

const isPlain = (value) => value && typeof value === "object" && !Array.isArray(value);

function columnsOf(def, rows) {
  if (Array.isArray(def?.columns) && def.columns.length) return def.columns;
  const keys = [];
  for (const row of rows.slice(0, 20)) if (isPlain(row)) for (const key of Object.keys(row)) if (!keys.includes(key)) keys.push(key);
  return keys.map((key) => ({ key, type: inferType(rows.find((r) => isPlain(r) && r[key] !== undefined)?.[key]) }));
}

export function renderValue(ctx, def, value, depth = 0) {
  const h = ctx.helpers.h;
  const type = def?.type || inferType(value);
  const unit = (node) => (def?.unit ? [node, h("span", { class: "kv-unit" }, ` ${def.unit}`)] : [node]);
  switch (type) {
    case "int":
    case "float": {
      const n = numberOf(value);
      return h("span", { class: "kv-num" }, ...unit(n === null ? String(value) : formatNumber(n)));
    }
    case "bool":
      return h("span", { class: "kv-bool", "data-value": value ? "true" : "false" }, ctx.t(value ? "runs.field.bool.yes" : "runs.field.bool.no"));
    case "enum":
      return h("span", { class: "kv-chip", "data-tone": outcomeTone(value) || null }, enumLabel(ctx, def, value));
    case "url":
      return link(ctx, value, String(value), { className: "kv-link" });
    case "path":
      return h("code", { class: "kv-path" }, String(value));
    case "longtext":
      return h("p", { class: "kv-longtext" }, String(value));
    case "qty": {
      if (!isPlain(value) || value.value === undefined || value.value === null) return renderValue(ctx, { type: "json" }, value, depth);
      const n = numberOf(value.value);
      const text = n === null ? String(value.value) : formatNumber(n);
      return h("span", { class: "kv-qty" }, value.unit ? `${text} ${value.unit}` : text);
    }
    case "ratio": {
      const parts = ratioParts(ctx, value);
      if (!parts) return renderValue(ctx, { type: "json" }, value, depth);
      return h("span", { class: "kv-ratio" },
        h("span", { class: "ratio-main" }, parts.main),
        parts.ci ? " " : null, parts.ci ? h("span", { class: "ratio-ci" }, parts.ci) : null,
        parts.noCi ? " " : null, parts.noCi ? h("span", { class: "ratio-ci muted" }, parts.noCi) : null);
    }
    case "list": {
      if (!Array.isArray(value)) return renderValue(ctx, { type: "json" }, value, depth);
      return h("span", { class: "kv-list-inline" }, ...value.map((item) => h("span", { class: "kv-chip" }, renderValue(ctx, { type: def?.item || inferType(item) }, item, depth + 1))));
    }
    case "kv": {
      if (!isPlain(value)) return renderValue(ctx, { type: "json" }, value, depth);
      const known = Array.isArray(def?.columns) ? def.columns : [];
      const rows = [];
      for (const col of known) if (present(value[col.key])) rows.push([col, value[col.key]]);
      for (const key of Object.keys(value)) if (!known.some((c) => c.key === key) && present(value[key])) rows.push([{ key, type: inferType(value[key]) }, value[key]]);
      if (!rows.length) return h("span", { class: "muted" }, ctx.t("runs.cmp.empty"));
      return h("dl", { class: "kv-nested" }, ...rows.map(([col, v]) => h("div", { class: "kv-row" },
        h("dt", null, labelOf(ctx, col, col.key)),
        h("dd", null, renderValue(ctx, col, v, depth + 1)))));
    }
    case "table": {
      if (!Array.isArray(value)) return renderValue(ctx, { type: "json" }, value, depth);
      const rows = value.filter(isPlain);
      if (!rows.length) return h("span", { class: "muted" }, ctx.t("runs.cmp.table.empty"));
      const cols = columnsOf(def, rows);
      const grid = h("table", { "data-table": "kv-table" },
        h("thead", null, h("tr", null, ...cols.map((c) => h("th", { "data-col": ["int", "float", "qty", "ratio", "bool", "enum"].includes(c.type) ? "fit" : "text" }, labelOf(ctx, c, c.key))))),
        h("tbody", null, ...rows.map((row) => h("tr", null, ...cols.map((c) => h("td", { "data-cell": c.key }, present(row[c.key]) ? renderValue(ctx, c, row[c.key], depth + 1) : ""))))));
      return tryFit(ctx, grid, labelOf(ctx, def, def?.key));
    }
    case "ref-rig": {
      if (!isPlain(value) || !value.id) return renderValue(ctx, { type: "json" }, value, depth);
      return h("span", { class: "kv-rig" }, ctx.t("runs.cmp.rig.revision", { id: value.id, rev: value.rev ?? "" }));
    }
    case "ref-run": {
      const id = String(value ?? "").replace(/^\[\[|\]\]$/g, "").trim();
      if (!id) return h("span", null, "");
      const prefix = ctx.ws && ctx.ws !== "current" ? `w/${encodeURIComponent(ctx.ws)}/` : "";
      return h("a", { class: "kv-link", href: `#/${prefix}run/${encodeURIComponent(id)}` }, h("code", null, id));
    }
    case "scalar":
    case "text":
    case "date":
      return h("span", { class: "kv-text" }, typeof value === "string" ? value : String(value));
    default: {
      let text;
      try { text = JSON.stringify(value, null, 2); } catch { text = String(value); }
      return h("pre", { class: "kv-json" }, h("code", null, text === undefined ? "" : text));
    }
  }
}

// `fitTable` wraps a table in the shared scroll/size region (table.js). Detached is fine: it
// sizes from the cell text, not from layout.
export function tryFit(ctx, grid, title, options = {}) {
  const fit = ctx.helpers.fitTable;
  if (typeof fit !== "function") return grid;
  try { return fit(grid, { title: title || undefined, layout: "fill", frame: true, ...options }) || grid; } catch { return grid; }
}

// `<dl class="kv-list">` of [def, value] pairs.
export function definitionList(ctx, pairs, className = "kv-list") {
  const h = ctx.helpers.h;
  return h("dl", { class: className }, ...pairs.map(([def, value]) => {
    const type = def?.type || inferType(value);
    const wide = ["table", "kv", "longtext", "json"].includes(type);
    return h("div", { class: wide ? "kv-row kv-wide" : "kv-row" },
      h("dt", null, labelOf(ctx, def, def?.key), def?.help ? h("span", { class: "kv-help", title: ctx.label(def.help) }, " ?") : null),
      h("dd", null, renderValue(ctx, def, value)));
  }));
}

export const emptyNote = (ctx, key) => ctx.helpers.h("p", { class: "muted component-empty" }, ctx.t(key));

// A URL of the same origin that carries `ws` already: the page requests it with ctx.api, which
// adds `ws` itself, so cut it out first.
export function apiPath(url) {
  const [path, query = ""] = String(url).split("?");
  const params = query.split("&").filter((part) => part && !part.startsWith("ws="));
  return params.length ? `${path}?${params.join("&")}` : path;
}

export function artifactsOf(ctx, kinds) {
  const all = Array.isArray(ctx.run?.artifacts) ? ctx.run.artifacts.filter((a) => a && !a.deleted_at) : [];
  if (!Array.isArray(kinds) || !kinds.length) return all;
  return all.filter((a) => kinds.includes(a.kind));
}
