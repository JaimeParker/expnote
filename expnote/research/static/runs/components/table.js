// Built-in "table" component (contract 9.5, 6.2): a `table` field of the run, or the rows of a
// registered `.jsonl`/`.csv` artifact (`artifact_kind`). Columns sort on click, a filter box
// appears for longer tables, enum cells that name an outcome become tone chips, and `image` /
// `video` / media-path columns resolve against a directory artifact (`base_artifact`).
import { apiPath, artifactsOf, emptyNote, inferType, labelOf, present, renderValue, tryFit } from "/research/runs/components/shared.js";

const FILTER_FROM = 6; // rows; below this a filter box is noise
const PAGE = 500;
const IMAGE = /\.(png|jpe?g|webp|gif|svg)$/i;
const VIDEO = /\.(mp4|m4v|webm|mov|ogv)$/i;

const plain = (v) => v && typeof v === "object" && !Array.isArray(v);

function columnsFor(c, rows, def) {
  const given = c.options.columns;
  if (Array.isArray(given) && given.length) return given;
  if (Array.isArray(def?.columns) && def.columns.length) return def.columns;
  const keys = [];
  for (const row of rows.slice(0, 20)) if (plain(row)) for (const key of Object.keys(row)) if (!keys.includes(key)) keys.push(key);
  return keys.map((key) => ({ key, type: inferType(rows.find((r) => plain(r) && r[key] !== undefined)?.[key]) }));
}

function baseArtifact(c) {
  const want = c.options.base_artifact;
  if (!want) return null;
  const all = artifactsOf(c);
  return all.find((a) => a.id === want) || all.find((a) => a.kind === want) || null;
}

function mediaKind(col, value) {
  if (col.type === "image" || col.type === "video") return col.type;
  if (col.type === "path" && typeof value === "string") return IMAGE.test(value) ? "image" : VIDEO.test(value) ? "video" : null;
  return null;
}

// A cell that points at a file inside the directory artifact: `<run>/artifacts/<id>/file?path=`.
function mediaCell(c, kind, value, base) {
  const h = c.helpers.h;
  const name = String(value);
  if (!base) return h("code", { class: "kv-path" }, name);
  const prefix = `/api/runs/${encodeURIComponent(c.run.id)}/artifacts/${encodeURIComponent(base.id)}/file?path=${encodeURIComponent(name)}`;
  const src = c.ws && c.ws !== "current" ? `${prefix}&ws=${encodeURIComponent(c.ws)}` : prefix;
  if (kind === "image") return h("a", { class: "image-trigger", href: src, target: "_blank", rel: "noopener" }, h("img", { class: "table-thumb", src, alt: name, loading: "lazy" }));
  return h("a", { class: "table-media-link", href: src, target: "_blank", rel: "noopener" }, name);
}

function cell(c, col, value, base) {
  const h = c.helpers.h;
  if (!present(value)) return h("span", { class: "muted" }, "—");
  const kind = mediaKind(col, value);
  if (kind) return mediaCell(c, kind, value, base);
  return renderValue(c, col, value, 1);
}

const compare = (a, b) => {
  const missing = (v) => v === undefined || v === null || v === "";
  if (missing(a) || missing(b)) return missing(a) - missing(b);
  const na = typeof a === "number" ? a : Number.NaN;
  const nb = typeof b === "number" ? b : Number.NaN;
  if (!Number.isNaN(na) && !Number.isNaN(nb)) return na - nb;
  return String(a).localeCompare(String(b), undefined, { numeric: true });
};

export default {
  id: "table",
  version: 1,
  accepts: {
    field: { type: "string" },
    artifact_kind: { type: "string" },
    columns: { type: "object[]" },
    base_artifact: { type: "string" },
  },
  needs: [],
  render(el, ctx) {
    let current = ctx;
    let dead = false;
    let rows = [];
    let total = 0;
    let failure = null; // a catalog key
    let loadedFor = null; // artifact id the cached rows belong to
    let pending = false; // an artifact's rows are being fetched
    let fetchingId = null;
    const view = { sort: null, dir: 1, filter: "" };
    let entries = []; // [{ tr, row, text }]
    let tbody = null;
    let wrapper = null;

    const apply = () => {
      const needle = view.filter.trim().toLowerCase();
      let list = entries.slice();
      if (view.sort) list = list.sort((x, y) => view.dir * compare(x.row[view.sort], y.row[view.sort]));
      tbody.replaceChildren(...list.map((e) => e.tr));
      for (const e of entries) e.tr.hidden = Boolean(needle) && !e.text.includes(needle);
    };

    const draw = () => {
      const c = current;
      const h = c.helpers.h;
      if (pending) { el.replaceChildren(); return; }
      if (failure) { el.replaceChildren(emptyNote(c, failure)); return; }
      if (!rows.length) { el.replaceChildren(emptyNote(c, "runs.cmp.table.empty")); return; }
      const def = c.options.field ? c.fieldDef(c.options.field) : null;
      const cols = columnsFor(c, rows, def);
      const base = baseArtifact(c);
      const heads = cols.map((col) => {
        const button = h("button", { class: "xt-sort", type: "button", "data-key": col.key }, labelOf(c, col, col.key));
        const th = h("th", { "data-col": ["int", "float", "qty", "ratio", "bool", "enum"].includes(col.type) ? "fit" : "text", "aria-sort": view.sort === col.key ? (view.dir > 0 ? "ascending" : "descending") : "none" }, button);
        button.addEventListener("click", () => {
          view.dir = view.sort === col.key ? -view.dir : 1;
          view.sort = col.key;
          for (const other of el.querySelectorAll?.("th") || []) other.setAttribute("aria-sort", "none");
          th.setAttribute("aria-sort", view.dir > 0 ? "ascending" : "descending");
          apply();
        });
        return th;
      });
      entries = rows.filter(plain).map((row) => ({
        row,
        text: cols.map((col) => (present(row[col.key]) ? (typeof row[col.key] === "object" ? JSON.stringify(row[col.key]) : String(row[col.key])) : "")).join(" ").toLowerCase(),
        tr: h("tr", null, ...cols.map((col) => h("td", { "data-cell": col.key }, cell(c, col, row[col.key], base)))),
      }));
      tbody = h("tbody");
      const grid = h("table", { "data-table": "run-table" }, h("thead", null, h("tr", null, ...heads)), tbody);
      apply();
      wrapper = tryFit(c, grid, def ? labelOf(c, def, def.key) : c.section?.title ? c.label(c.section.title) : undefined);
      const parts = [];
      if (entries.length >= FILTER_FROM) {
        const input = h("input", { type: "search", class: "xt-filter", placeholder: c.t("runs.cmp.table.filter"), "aria-label": c.t("runs.cmp.table.filter") });
        input.value = view.filter;
        input.addEventListener("input", () => { view.filter = input.value; apply(); });
        parts.push(h("div", { class: "xt-tools" }, input));
      }
      parts.push(wrapper);
      if (total > rows.length) parts.push(h("p", { class: "muted xt-note" }, c.t("runs.cmp.table.truncated", { shown: rows.length, total })));
      el.replaceChildren(...parts);
    };

    const load = async (c) => {
      const kind = c.options.artifact_kind;
      const artifact = artifactsOf(c, [kind])[0];
      if (!artifact) { rows = []; failure = null; loadedFor = null; draw(); return; }
      if (loadedFor === artifact.id) { draw(); return; }
      if (pending && fetchingId === artifact.id) return;
      fetchingId = artifact.id;
      pending = true;
      draw();
      try {
        const path = `/api/runs/${encodeURIComponent(c.run.id)}/artifacts/${encodeURIComponent(artifact.id)}/rows?offset=0&limit=${PAGE}`;
        const body = await c.api.get(path);
        if (dead) return;
        rows = Array.isArray(body) ? body : body?.rows || [];
        total = Array.isArray(body) ? rows.length : Number(body?.total ?? rows.length);
        failure = null;
        loadedFor = artifact.id;
      } catch (error) {
        if (dead || error?.name === "AbortError") return;
        rows = [];
        failure = error?.status === 413 ? "runs.cmp.table.tooLarge" : "runs.cmp.media.missing";
      }
      pending = false;
      draw();
    };

    const start = (c) => {
      current = c;
      if (c.options.artifact_kind) { load(c); return; }
      const value = c.value(c.options.field);
      rows = Array.isArray(value) ? value : [];
      total = rows.length;
      failure = null;
      draw();
    };
    start(ctx);
    return {
      update: start,
      refit() { if (wrapper) current.helpers.refitTable?.(wrapper); },
      destroy() { dead = true; },
    };
  },
};
