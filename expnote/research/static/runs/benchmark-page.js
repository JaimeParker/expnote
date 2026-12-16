// A benchmark: its task x algo matrix with draggable column widths.
//
// Widths live in a constructed stylesheet (adoptedStyleSheets), never in `style`
// attributes, so the strict CSP holds; the sheet keys each table by a page-local
// `data-bm-key`, and the persisted widths keep their old localStorage shape.
import { enc, esc } from "/research/runs/api.js";
import { emptyKey, hashFor, hero, paint } from "/research/runs/layout.js";
import { RunsPage } from "/research/runs/page.js";

const DEFAULT_WIDTH = { task: 220, algo: 120 };
const MIN_WIDTH = { task: 100, algo: 60 };
let tableCounter = 0;

const storageKey = (benchmarkId) => `expnote:benchmarkColWidths:${benchmarkId}`;

export function loadWidths(benchmarkId) {
  try {
    const raw = window.localStorage.getItem(storageKey(benchmarkId));
    if (!raw) return { task: null, algo: {} };
    const parsed = JSON.parse(raw);
    return { task: parsed.task || null, algo: parsed.algo || {} };
  } catch {
    return { task: null, algo: {} };
  }
}

function saveWidths(benchmarkId, widths) {
  try { window.localStorage.setItem(storageKey(benchmarkId), JSON.stringify(widths)); } catch { /* storage unavailable: the width just won't persist */ }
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
    this.drag = null;
  }

  titleOf(env) { return env?.title || ""; }
  fetch() { return this.get(`/api/benchmarks/${enc(this.ctx.arg)}`); }

  onDestroy() {
    this.dropSheet();
    this.endDrag();
  }

  dropSheet() {
    if (this.sheet && document.adoptedStyleSheets) {
      document.adoptedStyleSheets = document.adoptedStyleSheets.filter((sheet) => sheet !== this.sheet);
    }
    this.sheet = null;
  }

  async paint(b, main) {
    this.dropSheet();
    paint(main, `${hero(esc(b.title), `<code>${esc(b.id)}</code>`)}${this.matrix(b)}`);
    const table = main.querySelector("table[data-bm-key]");
    if (!table) return;
    this.table = table;
    this.widths = loadWidths(b.id);
    this.algos = b.algos || [];
    this.applyWidths();
    table.querySelectorAll(".col-resizer").forEach((handle) => handle.addEventListener("mousedown", (event) => this.startDrag(event, b.id, handle)));
  }

  matrix(b) {
    const tasks = b.tasks || [];
    const algos = b.algos || [];
    if (!tasks.length || !algos.length) return emptyKey("runs.benchmark.noTasksAlgos");
    const cellMap = {};
    (b.cells || []).forEach((c) => { cellMap[`${c.task_id}::${c.algo_id}`] = c; });
    const cols = `<colgroup><col class="col-task" data-col-idx="0">${algos.map((a, i) => `<col class="col-algo" data-col-idx="${i + 1}" data-algo-id="${esc(a.id)}">`).join("")}</colgroup>`;
    const header = `<th class="resizable-th"><span class="col-resizer" data-col="task"></span></th>${algos.map((a) => `<th class="resizable-th" title="${esc(a.title)}">${esc(a.title)}<span class="col-resizer" data-col="algo" data-algo-id="${esc(a.id)}"></span></th>`).join("")}`;
    const rows = tasks.map((task) => {
      const cells = algos.map((a) => {
        const c = cellMap[`${task.id}::${a.id}`];
        if (!c) return '<td data-cell="matrix"><span class="muted">—</span></td>';
        return `<td data-cell="matrix"><button class="link-button" title="${esc(c.run_id)}" data-nav="${esc(hashFor(null, "run", c.run_id))}"><code>${esc(c.run_id)}</code></button></td>`;
      }).join("");
      return `<tr><th data-cell="task" title="${esc(task.title)}">${breakable(task.title)}</th>${cells}</tr>`;
    }).join("");
    return `<div class="table-wrap"><table data-table="benchmark-matrix" data-bm-key="${this.key}" data-benchmark-id="${esc(b.id)}">${cols}<thead><tr>${header}</tr></thead><tbody>${rows}</tbody></table></div>`;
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

  startDrag(event, benchmarkId, handle) {
    event.preventDefault();
    const col = handle.dataset.col;
    const algoId = handle.dataset.algoId || null;
    const startX = event.clientX;
    const startWidth = col === "task" ? this.widths.task || DEFAULT_WIDTH.task : this.widths.algo[algoId] || DEFAULT_WIDTH.algo;
    handle.classList.add("active");
    const onMove = (move) => {
      const width = Math.max(MIN_WIDTH[col], Math.round(startWidth + (move.clientX - startX)));
      if (col === "task") this.widths.task = width; else this.widths.algo[algoId] = width;
      this.applyWidths();
    };
    const onUp = () => {
      this.endDrag();
      handle.classList.remove("active");
      saveWidths(benchmarkId, this.widths);
    };
    this.endDrag();
    this.drag = { onMove, onUp };
    document.addEventListener("mousemove", onMove);
    document.addEventListener("mouseup", onUp);
  }

  endDrag() {
    if (!this.drag) return;
    document.removeEventListener("mousemove", this.drag.onMove);
    document.removeEventListener("mouseup", this.drag.onUp);
    this.drag = null;
  }
}
