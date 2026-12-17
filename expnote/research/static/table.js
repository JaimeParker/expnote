// One table component for the whole Web UI (Research and Runs).
//
//   fitTable(table, opts)     wrap one <table>, size its columns from the cell text, make it a region
//   enhanceTables(root, opts) fitTable for every table under `root` that is not wrapped yet
//   refitTable(wrapper)       measure again (after KaTeX renders, after a language change)
//
// Layouts (the wrapper's data-layout, styled in research.css under `.xt`):
//   prose   markdown / evidence tables inside a document: centred, at most --table-max wide
//   fill    list tables (Runs lists, ui.table()): the container's full width, framed or not; fit columns
//           hug their content and the text columns share all the surplus in proportion to their budgets
//   manual  a table that owns its widths (the benchmark matrix): wrapper and a11y only
//
// Sizing never reads layout: every number comes from the cell text, so it works on a detached
// tree and is applied with CSSOM (`el.style.setProperty`) only, never a style attribute (CSP).
// The same <table>/<th>/<td> elements stay in place with their attributes and no text node is
// added, so text-offset annotation anchors keep working.
import { bind, onLangChange } from "/research/i18n-research.js";
import { tokenizeMath } from "/research/math.js";

const NUMERIC_CELL = /^[+\-−]?(?:\d+(?:,\d{3})*(?:\.\d+)?|\.\d+)(?:e[+-]?\d+)?%?$/i;
const SHORT_TOKEN = /^[a-z0-9_.:/()+-]{1,24}$/i;
const DATE_CELL = /^\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?$/;
const MISSING_VALUE = /^(?:[—–-]|n\/a)$/i;

// Budgets are in `ch` of the table's own font. Text columns follow their typical (75th
// percentile) cell and lean a little toward the longest, capped so long cells wrap instead of
// widening the table; fit columns (ids, status, dates, numbers) hug their widest cell.
// A text column whose widest cell is at most `labelMax` units is a label: it never wraps, so its
// budget is that widest cell. `proseTotal` caps the whole prose table's content width
// (~--table-max); `maxRows` is where a prose table starts to scroll.
export const TABLE_BUDGET = {
  textMin: 6, textMax: 40, fitMin: 3, fitMax: 26, cellCap: 120, padEm: 1.4, wordCap: 12,
  proseTotal: 110, labelMax: 14, maxRows: 15, codeScale: 1.1, mathScale: 0.6, objectUnits: 6, badgeUnits: 4, controlUnits: 10,
};

const WIDE_CHAR = /[\u1100-\u115f\u2e80-\ua4cf\uac00-\ud7a3\uf900-\ufaff\ufe30-\ufe6f\uff00-\uff60\uffe0-\uffe6\u{20000}-\u{3fffd}]/u;
const CONTROL_TAGS = new Set(["TEXTAREA", "INPUT", "SELECT"]);
const OBJECT_TAGS = new Set(["IMG", "SVG", "CANVAS", "VIDEO"]);
const CODE_TAGS = new Set(["CODE", "KBD", "SAMP", "TT"]);
const BLOCK_TAGS = new Set(["P", "DIV", "LI", "UL", "OL", "BLOCKQUOTE", "PRE", "TR"]);
const SKIP_TAGS = new Set(["SCRIPT", "STYLE"]);
const COLUMN_KIND = { id: "compact", fit: "compact", num: "numeric", text: "text" };

export function textUnits(text) {
  let units = 0;
  for (const char of String(text ?? "")) units += WIDE_CHAR.test(char) ? 2 : 1;
  return units;
}

const classes = (node) => ` ${String(node.getAttribute?.("class") || "")} `.replace(/\s+/g, " ");
const hasClass = (node, name) => classes(node).includes(` ${name} `);

// ---- cell probe: how wide a cell wants to be -------------------------------------------
// Width in units (CJK = 2) of the widest line, the longest unbreakable word and the visible
// text. `<br>` and block children start a new line, `<code>` is wider, a formula counts as
// one word of ~0.6 x its TeX source (before KaTeX) or of its glyphs (after), and KaTeX's
// hidden MathML twin never counts.
export function probeCell(cell) {
  const st = { line: 0, widest: 0, word: 0, longest: 0, space: false, text: [] };
  const endWord = () => { st.longest = Math.max(st.longest, st.word); st.word = 0; };
  const newLine = () => { endWord(); st.widest = Math.max(st.widest, st.line); st.line = 0; st.space = false; };
  const atom = (units) => {
    if (st.space && st.line > 0) st.line += 1;
    st.space = false;
    st.line += units;
    st.word += units;
  };
  const addText = (str, scale) => {
    st.text.push(str);
    for (const char of str) {
      if (/\s/.test(char)) { endWord(); st.space = true; continue; }
      if (WIDE_CHAR.test(char)) { endWord(); atom(2 * scale); endWord(); } else atom(scale);
    }
  };
  const walk = (node, scale) => {
    if (node.nodeType === 3) {
      const data = String(node.data ?? "");
      if (!data.includes("$")) { addText(data, scale); return; }
      for (const token of tokenizeMath(data)) {
        if (token.tex === undefined) addText(token.text, scale);
        else { st.text.push(token.text); atom(Math.ceil(token.tex.length * TABLE_BUDGET.mathScale)); }
      }
      return;
    }
    if (node.nodeType !== 1) return;
    const tag = String(node.tagName || "").toUpperCase();
    if (SKIP_TAGS.has(tag) || hasClass(node, "katex-mathml")) return;
    if (tag === "BR") { st.text.push(" "); newLine(); return; }
    if (OBJECT_TAGS.has(tag)) { atom(TABLE_BUDGET.objectUnits); return; }
    if (CONTROL_TAGS.has(tag)) { atom(TABLE_BUDGET.controlUnits); return; }
    const block = BLOCK_TAGS.has(tag);
    if (block) newLine();
    const next = CODE_TAGS.has(tag) ? scale * TABLE_BUDGET.codeScale : scale;
    for (const child of node.childNodes || []) walk(child, next);
    if (hasClass(node, "badge")) atom(TABLE_BUDGET.badgeUnits);
    if (block) newLine();
  };
  for (const child of cell.childNodes || []) walk(child, 1);
  newLine();
  return { widest: Math.ceil(st.widest), longest: Math.ceil(st.longest), text: st.text.join("").replace(/\s+/g, " ").trim() };
}

const probeText = (value) => {
  const text = String(value ?? "").replace(/\s+/g, " ").trim();
  let longest = 0;
  for (const word of text.split(" ")) longest = Math.max(longest, textUnits(word));
  return { widest: textUnits(text), longest, text };
};

// ---- column budgets ----------------------------------------------------------------------
// columns: [{ kind: "text"|"compact"|"numeric", header, cells }] where header and each cell is
// either a string or a probeCell() result -> [{ ch, min, fit }]
export function columnBudgets(columns) {
  const { textMin, textMax, fitMin, fitMax, cellCap, wordCap } = TABLE_BUDGET;
  const clamp = (value, low, high) => Math.min(high, Math.max(low, value));
  const asProbe = (value) => (value && typeof value === "object" ? value : probeText(value));
  return columns.map(({ kind, header, cells }) => {
    const probes = cells.map(asProbe);
    const lengths = probes.map((probe) => Math.min(cellCap, probe.widest)).sort((a, b) => a - b);
    const widest = lengths.length ? lengths[lengths.length - 1] : 0;
    const headerProbe = asProbe(header);
    const word = Math.max(0, ...headerProbe.text.split(" ").map(textUnits));
    if (kind !== "text") {
      const ch = clamp(Math.max(widest, word) + 2, fitMin, fitMax);
      return { ch, min: ch, fit: true };
    }
    if (widest <= TABLE_BUDGET.labelMax) {
      const ch = clamp(Math.max(widest, Math.min(word, TABLE_BUDGET.labelMax)), textMin, TABLE_BUDGET.labelMax);
      return { ch, min: ch, fit: false };
    }
    const typical = lengths.length ? lengths[Math.ceil(0.75 * (lengths.length - 1))] : 0;
    const budget = Math.round(typical + 0.25 * (widest - typical));
    const longest = Math.max(0, ...probes.map((probe) => probe.longest));
    const min = clamp(Math.max(longest, Math.min(word, wordCap)), textMin, wordCap);
    const ch = clamp(budget, Math.max(textMin, Math.min(word, wordCap)), textMax);
    return { ch: Math.max(ch, min), min, fit: false };
  });
}

// Fit the budgets into `maxCh` of content: fit columns keep their width and the text columns
// share what is left in proportion to their budgets (water-filling: a column that would drop
// below its minimum stays at it and the others share the rest). The minimums are never broken,
// so the total can stay above `maxCh` when they alone do not fit (then the wrapper scrolls).
export function capBudgets(budgets, maxCh) {
  const total = budgets.reduce((sum, budget) => sum + budget.ch, 0);
  if (!(total > maxCh)) return budgets.map((budget) => ({ ...budget }));
  const out = budgets.map((budget) => ({ ...budget }));
  let free = out.filter((budget) => !budget.fit);
  let room = maxCh - out.filter((budget) => budget.fit).reduce((sum, budget) => sum + budget.ch, 0);
  for (let guard = 0; guard <= out.length && free.length; guard++) {
    const weight = free.reduce((sum, budget) => sum + budget.ch, 0);
    const scale = Math.max(0, room) / weight;
    const pinned = free.filter((budget) => budget.ch * scale < budget.min);
    if (!pinned.length) {
      for (const budget of free) budget.ch = Math.round(budget.ch * scale * 10) / 10;
      break;
    }
    for (const budget of pinned) { room -= budget.min; budget.ch = budget.min; }
    free = free.filter((budget) => !pinned.includes(budget));
  }
  return out;
}

// What a layout does with the raw budgets: a list keeps them (the wrapper is as wide as its
// container and the text columns grow from their budgets), prose is capped.
export function layoutBudgets(budgets, layout, maxCh) {
  if (layout === "fill") return budgets.map((budget) => ({ ...budget }));
  return capBudgets(budgets, maxCh ?? TABLE_BUDGET.proseTotal);
}

// ---- the component -----------------------------------------------------------------------
function structure(grid) {
  const groups = Array.from(grid.children);
  const head = groups.find((group) => group.tagName === "THEAD")?.children[0];
  const rows = groups.filter((group) => group.tagName === "TBODY").flatMap((group) => Array.from(group.children));
  if (!rows.length) rows.push(...groups.filter((group) => group.tagName === "TR" && group.parentNode === grid && group !== head));
  return { groups, head, rows };
}

function classify(header, cells, probes) {
  const override = COLUMN_KIND[header.getAttribute?.("data-col")];
  if (override) return override;
  const values = probes.map((probe) => probe.text).filter((value) => value && !MISSING_VALUE.test(value));
  if (cells.some((cell) => cell.children[0]?.tagName === "TEXTAREA") || !values.length) return "text";
  if (values.every((value) => NUMERIC_CELL.test(value))) return "numeric";
  if (values.every((value) => SHORT_TOKEN.test(value) || DATE_CELL.test(value))) return "compact";
  return "text";
}

function applyWidths(wrapper, grid, budgets, layout) {
  const { padEm } = TABLE_BUDGET;
  const colgroup = Array.from(grid.children).find((child) => child.tagName === "COLGROUP");
  const cols = colgroup ? Array.from(colgroup.children) : [];
  if (!colgroup || cols.length !== budgets.length) {
    colgroup?.remove();
    const fresh = document.createElement("colgroup");
    for (let i = 0; i < budgets.length; i++) fresh.append(document.createElement("col"));
    grid.insertBefore(fresh, grid.firstChild);
    return applyWidths(wrapper, grid, budgets, layout);
  }
  const head = structure(grid).head;
  // A list stretches over its container: fit columns keep their own width and the text columns
  // take the rest as percentages of their budgets, so the surplus goes to them alone.
  const textTotal = budgets.reduce((total, budget) => total + (budget.fit ? 0 : budget.ch), 0);
  const stretch = layout === "fill" && textTotal > 0;
  budgets.forEach(({ ch, min, fit }, index) => {
    const width = stretch && !fit ? `${Math.round((ch / textTotal) * 1000) / 10}%` : `calc(${ch}ch + ${padEm}em)`;
    cols[index].style.setProperty("width", width);
    // A fit column's nowrap text is its own minimum (and a bold header's `ch` is wider than the
    // wrapper's): only text columns carry an explicit one.
    if (!fit) head?.children[index]?.style.setProperty("min-inline-size", `calc(${min}ch + ${padEm}em)`);
  });
  const sum = (key, pick) => budgets.reduce((total, budget) => total + (pick(budget) ? budget[key] : 0), 0);
  const pad = (budgets.length * padEm).toFixed(1);
  const pref = Math.round(sum("ch", () => true) * 10) / 10;
  const min = Math.round(sum("min", () => true) * 10) / 10;
  wrapper.style.setProperty("--xt-pref", `calc(${pref}ch + ${pad}em)`);
  wrapper.style.setProperty("--xt-min", `calc(${min}ch + ${pad}em)`);
  wrapper.setAttribute("data-sized", "1");
  if (layout === "fill" && !stretch) wrapper.setAttribute("data-hug", "1");
}

// Measure the table and write widths. `first` classifies the columns and tags the cells;
// a refit keeps the kinds already on the header cells (the cell text may be KaTeX output now).
function sizeTable(wrapper, grid, state, first) {
  const { layout, maxCh } = state;
  const { groups, head, rows } = structure(grid);
  const columns = [];
  let sizable = first ? Boolean(head) && !groups.some((group) => group.tagName === "COLGROUP") : state.sized;
  for (const [index, header] of Array.from(head?.children || []).entries()) {
    const cells = rows.map((row) => row.children[index]).filter(Boolean);
    const probes = cells.map(probeCell);
    let kind = header.getAttribute("data-column");
    if (first || !kind) {
      kind = classify(header, cells, probes);
      header.setAttribute("scope", "col");
      for (const cell of [header, ...cells]) cell.setAttribute("data-column", kind);
    }
    if (first && [header, ...cells].some((cell) => Number(cell.colSpan) > 1 || Array.from(cell.children).some((child) => CONTROL_TAGS.has(child.tagName)))) sizable = false;
    columns.push({ kind, header: probeCell(header), cells: probes });
  }
  if (first) {
    state.sized = sizable;
    if (layout === "prose" && rows.length > TABLE_BUDGET.maxRows) wrapper.setAttribute("data-tall", "1");
  }
  if (sizable && columns.length) applyWidths(wrapper, grid, layoutBudgets(columnBudgets(columns), layout, maxCh), layout);
}

const mathDone = (wrapper) => Array.from(wrapper.querySelectorAll(".math"))
  .filter((node) => node.getAttribute("data-math-done") === "1").length;

export function fitTable(grid, options = {}) {
  const { title = "Table", heading, layout: wanted, frame = false } = options;
  const layout = grid.getAttribute?.("data-xt") || wanted || "prose";
  const existing = grid.parentNode && hasClass(grid.parentNode, "xt") ? grid.parentNode : null;
  if (existing) { refitTable(existing); return existing; }
  const effectiveHeading = heading !== undefined ? heading : title && title !== "Table" ? title : "";
  const wrapper = document.createElement("div");
  wrapper.setAttribute("class", "xt");
  wrapper.setAttribute("data-layout", layout);
  if (frame) wrapper.setAttribute("data-frame", "1");
  wrapper.setAttribute("tabindex", "0");
  wrapper.setAttribute("role", "region");
  wrapper.setAttribute("aria-label", title);
  bind(wrapper, "aria-label", (api) => (effectiveHeading ? api.t("common.table.regionHeading", { heading: effectiveHeading }) : api.t("common.table.region")));
  grid.replaceWith(wrapper);
  wrapper.append(grid);
  wrapper._xt = { layout, maxCh: options.maxCh, sized: false, math: 0 };
  if (layout !== "manual") sizeTable(wrapper, grid, wrapper._xt, true);
  wrapper._xt.math = mathDone(wrapper);
  watchLanguage();
  return wrapper;
}

// Alias kept for the markdown callers: a prose table.
export function readingTable(grid, title = "Table", heading) {
  return fitTable(grid, { title, heading, layout: "prose" });
}

export function refitTable(wrapper, { force = true } = {}) {
  const state = wrapper?._xt;
  if (!state || state.layout === "manual") return wrapper;
  const grid = wrapper.querySelector("table");
  if (!grid) return wrapper;
  const done = mathDone(wrapper);
  if (!force && done === state.math) return wrapper;
  state.math = done;
  sizeTable(wrapper, grid, state, false);
  return wrapper;
}

// After a math pass or a language change: only the wrappers under `root` whose formulas
// changed (or all of them, forced) are measured again.
export function refitTables(root, { force = false } = {}) {
  for (const wrapper of Array.from(root?.querySelectorAll?.(".xt") || [])) refitTable(wrapper, { force });
}

export function enhanceTables(root, options = {}) {
  const wrappers = [];
  let heading = "";
  for (const node of root?.querySelectorAll?.("h1, h2, h3, h4, h5, h6, table") || []) {
    if (node.tagName !== "TABLE") { heading = node.textContent.trim(); continue; }
    if (node.parentNode && hasClass(node.parentNode, "xt")) continue;
    wrappers.push(fitTable(node, { ...options, title: heading ? `Table · ${heading}` : "Table", heading }));
  }
  return wrappers;
}

let watching = false;
function watchLanguage() {
  if (watching || typeof onLangChange !== "function") return;
  watching = true;
  onLangChange(() => {
    // Headers translate after the event: measure on the next turn.
    const run = () => refitTables(globalThis.document?.body, { force: true });
    if (typeof globalThis.requestAnimationFrame === "function") globalThis.requestAnimationFrame(run);
    else setTimeout(run, 0);
  });
}
