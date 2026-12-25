// A benchmark: its task x algo matrix with resizable column widths (splitter.js
// handles: drag, touch or the arrow keys).
//
// Widths live in a constructed stylesheet (adoptedStyleSheets), never in `style`
// attributes, so the strict CSP holds; the sheet keys each table by a page-local
// `data-bm-key`. The widths are stored per benchmark ({task, algo}) in the view store.
import { enc, esc } from "/research/runs/api.js";
import { emptyKey, hashFor, hero, paint } from "/research/runs/layout.js";
import { RunsPage } from "/research/runs/page.js";
import { DEFAULT_TEMPLATE_ID, loadTemplates, pickTemplate, resolveLabel, tr } from "/research/runs/template-api.js";
import { splitter } from "/research/splitter.js";
import { store } from "/research/ui.js";

const DEFAULT_WIDTH = { task: 220, algo: 120 };
const MIN_WIDTH = { task: 100, algo: 60 };
let tableCounter = 0;

const widthsKey = (benchmarkId) => `benchmark.colWidths.${benchmarkId}`;
// Where builds before the view store kept them; read once.
const oldWidthsKey = (benchmarkId) => `expnote:benchmarkColWidths:${benchmarkId}`;

export function loadWidths(benchmarkId) {
  const saved = store.get(widthsKey(benchmarkId), null, { was: oldWidthsKey(benchmarkId) });
  return { task: saved?.task || null, algo: saved?.algo || {} };
}

function saveWidths(benchmarkId, widths) {
  store.set(widthsKey(benchmarkId), widths);
}

const breakable = (text) => esc(text).replace(/([_-])/g, "$1<wbr>");

// The stylesheet text for one table: a width per <col>, and the sum on the table.
export function widthRules(key, algos, widths) {
  const task = widths.task || DEFAULT_WIDTH.task;
  const sizes = [task, ...algos.map((a) => widths.algo[a.id] || DEFAULT_WIDTH.algo)];
  const base = `table[data-bm-key="${key}"]`;
  const cols = sizes.map((size, index) => `${base} col[data-col-idx="${index}"] { width: ${size}px; }`);
  return [`${base} { width: ${sizes.reduce((sum, size) => sum + size, 0)}px; }`, ...cols].join("\n");
}

export class BenchmarkPage extends RunsPage {
  constructor(ctx) {
    super(ctx);
    this.key = `bm${++tableCounter}`;
    this.sheet = null;
    this.resizers = [];
  }

  titleOf(env) { return env?.title || ""; }

  async fetch() {
    const b = await this.get(`/api/benchmarks/${enc(this.ctx.arg)}`);
    this.corner = await this.cornerFor(b);
    return b;
  }

  // The matrix corner names the axes (D9): the template's labels, or "Rows" / "Columns" when a
  // template gives none. Plain ml-rl benchmarks (no `template_id`) keep today's empty corner.
  async cornerFor(b) {
    const id = b.template_id;
    if (!id || id === DEFAULT_TEMPLATE_ID) return null;
    const payload = await loadTemplates({ ws: this.ws, signal: this.ctx?.signal });
    const labels = pickTemplate(payload, id).template.benchmark || {};
    return {
      row: labels.row_label ? resolveLabel(labels.row_label) : tr("runs.tpl.rowLabel"),
      col: labels.col_label ? resolveLabel(labels.col_label) : tr("runs.tpl.colLabel"),
    };
  }

  onDestroy() {
    this.dropSheet();
    this.endDrags();
  }

  dropSheet() {
    if (this.sheet && document.adoptedStyleSheets) {
      document.adoptedStyleSheets = document.adoptedStyleSheets.filter((sheet) => sheet !== this.sheet);
    }
    this.sheet = null;
  }

  async paint(b, main) {
    this.dropSheet();
    this.endDrags();
    paint(main, `${hero(esc(b.title), `<code>${esc(b.id)}</code>`)}${this.matrix(b)}`);
    const table = main.querySelector("table[data-bm-key]");
    if (!table) return;
    this.table = table;
    this.widths = loadWidths(b.id);
    this.algos = b.algos || [];
    this.applyWidths();
    this.resizers = Array.from(table.querySelectorAll(".col-resizer"), (handle) => this.columnResizer(handle, b.id));
  }

  matrix(b) {
    const tasks = b.tasks || [];
    const algos = b.algos || [];
    if (!tasks.length || !algos.length) return emptyKey("runs.benchmark.noTasksAlgos");
    const cellMap = {};
    (b.cells || []).forEach((c) => { cellMap[`${c.task_id}::${c.algo_id}`] = c; });
    const cols = `<colgroup><col class="col-task" data-col-idx="0">${algos.map((a, i) => `<col class="col-algo" data-col-idx="${i + 1}" data-algo-id="${esc(a.id)}">`).join("")}</colgroup>`;
    const corner = this.corner ? `<span class="bm-corner"><span class="bm-corner-col">${esc(this.corner.col)}</span><span class="bm-corner-row">${esc(this.corner.row)}</span></span>` : "";
    const resizer = `class="col-resizer" aria-label="${esc(tr("runs.benchmark.resizeColumn"))}" data-i18n-attr="aria-label:runs.benchmark.resizeColumn"`;
    const header = `<th class="resizable-th">${corner}<span ${resizer} data-col="task"></span></th>${algos.map((a) => `<th class="resizable-th" title="${esc(a.title)}">${esc(a.title)}<span ${resizer} data-col="algo" data-algo-id="${esc(a.id)}"></span></th>`).join("")}`;
    const rows = tasks.map((task) => {
      const cells = algos.map((a) => {
        const c = cellMap[`${task.id}::${a.id}`];
        if (!c) return '<td data-cell="matrix"><span class="muted">—</span></td>';
        return `<td data-cell="matrix"><button class="link-button" title="${esc(c.run_id)}" data-nav="${esc(hashFor(null, "run", c.run_id))}"><code>${esc(c.run_id)}</code></button></td>`;
      }).join("");
      return `<tr><th data-cell="task" title="${esc(task.title)}">${breakable(task.title)}</th>${cells}</tr>`;
    }).join("");
    return `<table data-table="benchmark-matrix" data-xt="manual" data-bm-key="${this.key}" data-benchmark-id="${esc(b.id)}">${cols}<thead><tr>${header}</tr></thead><tbody>${rows}</tbody></table>`;
  }

  applyWidths() {
    if (typeof CSSStyleSheet !== "function" || !document.adoptedStyleSheets) return;
    const text = widthRules(this.key, this.algos, this.widths);
    if (!this.sheet) {
      this.sheet = new CSSStyleSheet();
      document.adoptedStyleSheets = [...document.adoptedStyleSheets, this.sheet];
    }
    this.sheet.replaceSync(text);
  }

  // One column's handle. The width is stored once a drag or a key is over.
  columnResizer(handle, benchmarkId) {
    const col = handle.getAttribute("data-col");
    const algoId = handle.getAttribute("data-algo-id");
    const resizer = splitter(handle, {
      value: () => (col === "task" ? this.widths.task : this.widths.algo[algoId]) || DEFAULT_WIDTH[col],
      set: (next) => {
        const width = Math.max(MIN_WIDTH[col], Math.round(next));
        if (col === "task") this.widths.task = width; else this.widths.algo[algoId] = width;
        this.applyWidths();
      },
      min: MIN_WIDTH[col], step: 16, shiftStep: 48,
      save: () => saveWidths(benchmarkId, this.widths),
    });
    resizer.sync();
    return resizer;
  }

  endDrags() {
    for (const resizer of this.resizers) resizer.end();
  }
}
