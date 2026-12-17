// The one table component: per-column character budgets from the cell text, applied
// CSP-safely (el.style.setProperty on <col>, the header cells and the wrapper), never hiding text.
// usage: RESEARCH_STATIC=<static dir> node --import ./register.mjs reading_table.mjs
import assert from 'node:assert/strict';
import {installDom} from './dom_shim.mjs';
const dom = installDom();
const {h, readingTable, textUnits, columnBudgets, TABLE_BUDGET} = await import('/research/ui.js');
const {fitTable, enhanceTables, refitTable, refitTables, probeCell, capBudgets, layoutBudgets} = await import('/research/table.js');
const ui = await import('/research/ui.js');
assert.equal(ui.fitTable, fitTable, 'ui.js re-exports the component');
assert.equal(ui.enhanceTables, enhanceTables);

// ---- text units: markup is ignored upstream (textContent), CJK counts double -----
assert.equal(textUnits('abc'), 3);
assert.equal(textUnits('中文ab'), 6, 'CJK counts 2 each');
assert.equal(textUnits('ＡＢ'), 4, 'fullwidth forms count 2 each');
assert.equal(textUnits(''), 0);
assert.equal(textUnits(null), 0);

const {textMin, textMax, fitMin, fitMax} = TABLE_BUDGET;
const col = (kind, header, cells) => ({kind, header, cells});

// ---- budgets: clamp, outliers, fit-content columns ------------------------------
{
  const [short, long, huge] = columnBudgets([
    col('text', 'Note', ['ok', 'fine']),
    col('text', 'Why', ['x'.repeat(30), 'y'.repeat(32), 'z'.repeat(28)]),
    col('text', 'Body', ['q'.repeat(760), 'short', 'q'.repeat(300)]),
  ]);
  assert.equal(short.ch, textMin, 'a short text column gets the minimum');
  assert.ok(long.ch >= 28 && long.ch <= textMax, `medium column follows its text (${long.ch})`);
  assert.equal(huge.ch, textMax, 'a long column is capped, so it wraps instead of growing');
  const [outlier] = columnBudgets([col('text', 'Mixed', ['a', 'b', 'c', 'd', 'e'.repeat(700)])]);
  assert.ok(outlier.ch < textMax, `one outlier cell does not set the whole column (${outlier.ch})`);
}
{
  const [num, tok] = columnBudgets([
    col('numeric', 'Return', ['200.50', '1,000,000.25']),
    col('compact', 'Hash', ['abc123', 'deadbeef']),
  ]);
  assert.ok(num.ch >= 12 && num.ch <= fitMax, `numeric fits its widest cell (${num.ch})`);
  assert.ok(tok.ch >= 8 && tok.ch <= fitMax);
  assert.equal(num.fit, true);
  const [header] = columnBudgets([col('numeric', 'Configuration', ['1', '2'])]);
  assert.ok(header.ch >= 'Configuration'.length, 'a fit column never narrower than its longest header word');
  const [wide] = columnBudgets([col('numeric', 'n', ['1'.repeat(40)])]);
  assert.equal(wide.ch, fitMax, 'fit columns are capped too');
  const [cjk] = columnBudgets([col('text', '标题', ['中文'.repeat(8), '中文'.repeat(9)])]);
  assert.ok(cjk.ch >= 30, `CJK text counts double (${cjk.ch})`);
}

// ---- short label columns never wrap (widest cell <= labelMax units) ---------------------
{
  const [label, longer, header] = columnBudgets([
    col('text', 'Item', ['Ensemble 大小', 'Critic 结构', '悲观项']),
    col('text', 'Item', ['x'.repeat(TABLE_BUDGET.labelMax + 1), 'short', 'short', 'short', 'short', 'short']),
    col('text', 'Configuration', ['a', 'b']),
  ]);
  assert.equal(label.ch, textUnits('Ensemble 大小'), 'budget is the widest cell');
  assert.equal(label.min, label.ch, 'and it is also the minimum, so it never wraps');
  assert.ok(label.ch <= TABLE_BUDGET.labelMax);
  assert.ok(longer.ch < TABLE_BUDGET.labelMax + 1 && longer.min <= longer.ch, `a longer column keeps the p75 rule (${longer.ch})`);
  assert.ok(header.ch >= 'Configuration'.length, 'header words still count');
}

// ---- readingTable: structure, widths, CSP-safe application ----------------------
const build = (headers, rows) => h('table', null,
  h('thead', null, h('tr', null, headers.map(x => h('th', null, x)))),
  h('tbody', null, rows.map(r => h('tr', null, r.map(c => h('td', null, c))))));
const walkAttrs = (node, visit) => { if (node.nodeType !== 1) return; visit(node); node.childNodes.forEach(c => walkAttrs(c, visit)); };
{
  const headers = ['Run', 'Method', 'Seed', 'Steps', 'Return', 'Std', 'Notes', 'Config path', 'Hash', 'Commit', 'Comment'];
  const long = 'Longer explanatory sentence that should wrap. '.repeat(4);
  const rows = [0, 1, 2, 3].map(i => [`R-${i}`, `PPO-clip variant ${i}`, String(i), String(100000 * (i + 1)), `${200.5 + i}`, `${1.25 * i}`,
    i % 2 ? 'short' : long, `configs/exp/dir/run_${i}.yaml`, `deadbeef${i}`, `abc12${i}`, `${'A'.repeat(166)} words`]);
  const grid = build(headers, rows);
  const wrapper = readingTable(grid, 'Table · Wide', 'Wide');
  dom.body.append(wrapper);
  assert.equal(wrapper.getAttribute('class'), 'xt');
  assert.equal(wrapper.getAttribute('data-layout'), 'prose');
  assert.equal(wrapper.getAttribute('role'), 'region');
  assert.equal(wrapper.getAttribute('tabindex'), '0');
  assert.equal(wrapper.getAttribute('data-sized'), '1');
  const cols = grid.byTag('col');
  assert.equal(cols.length, headers.length, 'one <col> per column');
  assert.equal(grid.children[0].tagName, 'COLGROUP', 'colgroup comes first');
  const widths = cols.map(c => c.style.getPropertyValue('width'));
  assert.ok(widths.every(w => /^calc\(\d+(\.\d+)?ch \+ /.test(w)), `ch-based col widths: ${widths}`);
  const chOf = w => parseFloat(w.slice(5));
  assert.ok(widths.every(w => chOf(w) <= textMax), 'no column exceeds the maximum');
  assert.ok(chOf(widths[6]) >= 12, 'prose column stays wide enough to read (the total is capped, so it is below its raw budget)');
  assert.ok(chOf(widths[0]) < chOf(widths[6]), 'id column narrower than prose column');
  assert.match(wrapper.style.getPropertyValue('--xt-pref'), /^calc\(/, 'preferred width on the wrapper');
  assert.match(wrapper.style.getPropertyValue('--xt-min'), /^calc\(/, 'minimum width on the wrapper');
  assert.equal(wrapper.style.getPropertyValue('--tbl-pref'), '', 'the old token is gone');
  walkAttrs(wrapper, el => assert.equal(el.getAttribute('style'), null, 'no style attributes (strict CSP)'));
  assert.equal(grid.byTag('td')[10].textContent.includes('A'.repeat(166)), true, 'authored text untouched');
  // classification stays as before
  const heads = grid.byTag('th');
  assert.equal(heads[2].getAttribute('data-column'), 'numeric');
  assert.equal(heads[6].getAttribute('data-column'), 'text');
  console.log('wide table sized');
}
{
  // a table with editable controls is not resized
  const grid = build(['A', 'B'], [['x', 'y']]);
  grid.byTag('td')[0].append(h('textarea', null, 'edit'));
  const wrapper = readingTable(grid, 'Labels');
  assert.equal(wrapper.getAttribute('data-sized'), null);
  assert.equal(grid.byTag('col').length, 0);
  // a table without a header row is left alone
  const bare = readingTable(h('table', null, h('tbody', null, h('tr', null, h('td', null, 'x')))), 'Bare');
  assert.equal(bare.getAttribute('data-sized'), null);
  console.log('unsized cases passed');
}
{
  // a small table keeps a small preferred width
  const grid = build(['A', 'B'], [['1', 'two'], ['3', 'four']]);
  const wrapper = readingTable(grid, 'Small');
  const pref = wrapper.style.getPropertyValue('--xt-pref');
  assert.ok(parseFloat(pref.slice(5)) < 30, `small table stays small (${pref})`);
  console.log('small table passed');
}


// ---- probeCell: CJK, TeX, <br>, code, KaTeX twin -------------------------------------
const cell = (...kids) => h('td', null, ...kids);
{
  assert.equal(probeCell(cell('abc')).widest, 3);
  assert.equal(probeCell(cell('中文ab')).widest, 6, 'CJK counts double');
  assert.equal(probeCell(cell('中文abcd')).longest, 4, 'CJK breaks anywhere: a glyph is its own word, "abcd" is the longest run');
  assert.equal(probeCell(cell('中文中文')).longest, 2);
  // TeX is ~0.6 x its source, never its raw width
  const tex = probeCell(cell('$-d/2$'));
  assert.equal(tex.widest, Math.ceil('-d/2'.length * TABLE_BUDGET.mathScale));
  assert.ok(tex.widest < '$-d/2$'.length);
  assert.equal(probeCell(cell('rate ', h('span', {class: 'math'}, '$\\alpha_{t}$'))).widest, 4 + 1 + Math.ceil('\\alpha_{t}'.length * 0.6));
  // <br> splits lines: the widest line counts, not the sum
  const br = probeCell(cell(h('code', null, 'DOC-1'), h('br'), 'a long title here'));
  assert.equal(br.widest, 'a long title here'.length);
  assert.equal(probeCell(cell('aaaa', h('br'), 'bb', h('br'), 'cccccc')).widest, 6);
  // code is wider than prose
  assert.equal(probeCell(cell(h('code', null, 'x'.repeat(10)))).widest, Math.ceil(10 * TABLE_BUDGET.codeScale));
  // KaTeX renders a hidden MathML twin next to the glyphs: only the glyphs count
  const katex = h('span', {class: 'katex'}, h('span', {class: 'katex-mathml'}, 'x'.repeat(40)), h('span', {class: 'katex-html'}, 'xy'));
  assert.equal(probeCell(cell(katex)).widest, 2);
  assert.equal(probeCell(cell(katex)).text, 'xy');
  // badges, images and controls get a fixed width
  assert.equal(probeCell(cell(h('span', {class: 'badge'}, 'done'))).widest, 4 + TABLE_BUDGET.badgeUnits);
  assert.equal(probeCell(cell(h('img'))).widest, TABLE_BUDGET.objectUnits);
  assert.equal(probeCell(cell()).widest, 0);
  console.log('probe passed');
}

// ---- water-filling cap ---------------------------------------------------------------
{
  const b = (ch, min, fit = false) => ({ch, min, fit});
  const same = capBudgets([b(10, 10, true), b(30, 6)], 100);
  assert.deepEqual(same.map(x => x.ch), [10, 30], 'under the cap nothing changes');
  const capped = capBudgets([b(10, 10, true), b(40, 6), b(40, 6), b(20, 6)], 70);
  assert.equal(capped[0].ch, 10, 'fit columns keep their width');
  const textSum = capped[1].ch + capped[2].ch + capped[3].ch;
  assert.ok(Math.abs(textSum - 60) < 0.5, `text columns share the rest (${textSum})`);
  assert.ok(capped[1].ch > capped[3].ch && capped[1].ch === capped[2].ch, 'in proportion to their budgets');
  // a column that would fall below its minimum stays at it; the others share the rest
  const floored = capBudgets([b(40, 6), b(40, 6), b(8, 8)], 40);
  assert.equal(floored[2].ch, 8, 'floored at its minimum');
  assert.ok(Math.abs(floored[0].ch + floored[1].ch - 32) < 0.5);
  // minimums are never broken, even when they alone exceed the cap
  const tight = capBudgets([b(10, 10, true), b(40, 12), b(40, 12)], 20);
  assert.deepEqual(tight.map(x => x.ch), [10, 12, 12]);
  assert.equal(capBudgets([b(40, 6)], 100)[0].min, 6);
  console.log('cap passed');
}

// ---- layouts: prose is capped, fill gets room -----------------------------------------
{
  const texts = Array.from({length: 5}, (_, i) => `Column ${i}`);
  const rows = [0, 1, 2].map(r => texts.map((_, c) => `row ${r} column ${c} says ${'word '.repeat(7)}`));
  const total = el => Number(/^calc\(([\d.]+)ch/.exec(el.style.getPropertyValue('--xt-pref'))[1]);
  const prose = fitTable(build(texts, rows), {layout: 'prose'});
  const fill = fitTable(build(texts, rows), {layout: 'fill'});
  assert.ok(total(prose) <= TABLE_BUDGET.proseTotal + 0.6, `prose total is capped (${total(prose)})`);
  assert.ok(total(fill) > total(prose), `a list keeps its text budgets, uncapped (${total(fill)})`);
  assert.equal(fill.getAttribute('data-layout'), 'fill');
  // a list spans its container: text columns share it as percentages of their budgets, fit columns keep a width
  const mixed = fitTable(build(['Id', 'Short', 'Long note'], [
    ['R-1', 'some short text', 'a sentence of some words, a little longer than the other one'],
    ['R-2', 'more short text', 'another sentence of words that is somewhat shorter, but still long']]), {layout: 'fill'});
  const widths = mixed.byTag('col').map(c => c.style.getPropertyValue('width'));
  assert.match(widths[0], /^calc\(/, 'a fit column hugs its content');
  const pct = widths.slice(1).map(w => Number(/^([\d.]+)%$/.exec(w)?.[1]));
  assert.ok(pct.every(Number.isFinite), `text columns take percentages (${widths})`);
  assert.ok(Math.abs(pct[0] + pct[1] - 100) < 0.2, 'that sum to the whole surplus');
  assert.ok(pct[1] > pct[0], 'in proportion to their budgets');
  const onlyFit = fitTable(build(['A', 'B'], [['1', '2'], ['3', '4']]), {layout: 'fill'});
  assert.equal(onlyFit.getAttribute('data-hug'), '1', 'no text column: the list hugs its content');
  assert.equal(mixed.getAttribute('data-hug'), null);
  const manual = fitTable(build(['A', 'B'], [['1', '2']]), {layout: 'manual'});
  assert.equal(manual.getAttribute('data-layout'), 'manual');
  assert.equal(manual.getAttribute('data-sized'), null, 'a manual table keeps its own widths');
  assert.equal(manual.byTag('col').length, 0);
  // the table's own data-xt wins over the option, and `frame` is only a flag on the wrapper
  const own = h('table', {'data-xt': 'manual'}, h('thead', null, h('tr', null, h('th', null, 'A'))), h('tbody', null, h('tr', null, h('td', null, 'x'))));
  assert.equal(fitTable(own, {layout: 'fill', frame: true}).getAttribute('data-layout'), 'manual');
  assert.equal(fitTable(build(['A'], [['x']]), {layout: 'fill', frame: true}).getAttribute('data-frame'), '1');
  assert.equal(prose.getAttribute('data-frame'), null);
  console.log('layouts passed');
}

// ---- height: only a long prose table scrolls vertically ---------------------------------
{
  const many = Array.from({length: TABLE_BUDGET.maxRows + 1}, (_, i) => [`r${i}`, 'x']);
  assert.equal(fitTable(build(['A', 'B'], many), {layout: 'prose'}).getAttribute('data-tall'), '1');
  assert.equal(fitTable(build(['A', 'B'], many.slice(0, TABLE_BUDGET.maxRows)), {layout: 'prose'}).getAttribute('data-tall'), null);
  assert.equal(fitTable(build(['A', 'B'], many), {layout: 'fill'}).getAttribute('data-tall'), null, 'lists never scroll inside');
  console.log('height passed');
}

// ---- data-col overrides and --xt-min ---------------------------------------------------
{
  const grid = build(['Name', 'Count', 'Note'], [['alpha', '1', 'a sentence of words'], ['beta', '2', 'another sentence of words']]);
  const heads = grid.byTag('th');
  heads[1].setAttribute('data-col', 'text');   // numbers, but declared text
  heads[0].setAttribute('data-col', 'id');     // text, but declared an id
  heads[2].setAttribute('data-col', 'num');
  fitTable(grid, {layout: 'prose'});
  assert.equal(heads[0].getAttribute('data-column'), 'compact');
  assert.equal(heads[1].getAttribute('data-column'), 'text');
  assert.equal(heads[2].getAttribute('data-column'), 'numeric');
  console.log('data-col passed');
}
{
  const grid = build(['Item', 'Value', 'When', 'Why'], [
    ['alpha', '12.5', '2026-05-10', 'a fairly long explanation that has to wrap somewhere'],
    ['beta', '7', '2026-05-11T10:20:30+00:00', 'unbreakablewordthatislong and then some text']]);
  const wrapper = fitTable(grid, {layout: 'prose'});
  const minOf = el => Number(/^calc\(([\d.]+)ch/.exec(el.style.getPropertyValue('--xt-min'))[1]);
  const prefOf = el => Number(/^calc\(([\d.]+)ch/.exec(el.style.getPropertyValue('--xt-pref'))[1]);
  assert.ok(minOf(wrapper) > 0 && minOf(wrapper) < prefOf(wrapper), 'min is below pref and comes from the columns');
  const heads = grid.byTag('th');
  assert.equal(heads[2].getAttribute('data-column'), 'compact', 'timestamps are fit columns');
  assert.equal(heads[2].style.getPropertyValue('min-inline-size'), '', 'a fit column needs no explicit minimum');
  assert.match(heads[3].style.getPropertyValue('min-inline-size'), /^calc\(\d+(\.\d+)?ch \+ 1.4em\)$/, 'text columns carry their own minimum');
  const word = Number(/^calc\(([\d.]+)ch/.exec(heads[3].style.getPropertyValue('min-inline-size'))[1]);
  assert.ok(word <= TABLE_BUDGET.wordCap && word >= TABLE_BUDGET.textMin, `minimum is a capped word (${word})`);
  console.log('min passed');
}

// ---- the bad case: a 5-column CJK / English comparison -----------------------------------
{
  const grid = build(['项目', 'EDAC', 'Cal-QL', 'RLPD（没有 offline 阶段）', '我们'], [
    ['Critic 结构', '3×256，无 LayerNorm', '3×256，LayerNorm', '2×256', '2×256，LayerNorm'],
    ['集成大小', '10', '2', '2（取最小）', '2'],
    ['保守项', '$-d/2$', 'CQL(ρ)', '无', '有（待确认）'],
    ['数据', 'Gym 3M；Adroit 200K', 'Gym 1M', 'Adroit 200K', '只谈过风险（RSK-0004），数据集还没有核对'],
  ]);
  const wrapper = fitTable(grid, {layout: 'prose'});
  const widths = grid.byTag('col').map(c => Number(/^calc\(([\d.]+)ch/.exec(c.style.getPropertyValue('width'))[1]));
  const sum = widths.reduce((a, b) => a + b, 0);
  assert.ok(sum <= TABLE_BUDGET.proseTotal + 0.6, `the table asks for a bounded width (${sum}ch)`);
  assert.ok(widths[4] > widths[1], `the longest-text column is the widest (${widths})`);
  assert.ok(widths.every(w => w >= TABLE_BUDGET.textMin));
  // the same elements, attributes and text: nothing cloned, no text node added
  assert.equal(grid.byTag('td').length, 20);
  assert.equal(grid.byTag('td')[11].textContent, '$-d/2$');
  assert.equal(grid.byTag('td')[11].childNodes.length, 1);
  assert.equal(wrapper.byTag('table')[0], grid, 'the same <table> element sits in the wrapper');
  console.log('bad case passed');
}

// ---- refit: same kinds, new measurements (after KaTeX / a language change) -----------------
{
  const grid = build(['Name', 'Note'], [['a', 'short']]);
  const wrapper = fitTable(grid, {layout: 'fill'});
  const before = grid.byTag('col')[1].style.getPropertyValue('width');
  grid.byTag('td')[1].textContent = 'a much longer note than before, long enough to widen the column';
  refitTable(wrapper);
  const after = grid.byTag('col')[1].style.getPropertyValue('width');
  assert.notEqual(before, after, 'the column is measured again');
  assert.equal(grid.byTag('col').length, 2, 'the colgroup is reused, not duplicated');
  grid.byTag('th')[0].textContent = 'Nom de la colonne très long';
  refitTable(wrapper);
  assert.equal(grid.byTag('th')[0].getAttribute('data-column'), 'compact', 'kinds survive a refit');
  // a math pass that finished changes the count of drawn formulas: refitTables(force=false) notices
  dom.body.append(wrapper);
  const math = h('span', {class: 'math', 'data-math-done': '1'}, 'x');
  grid.byTag('td')[0].append(math);
  const colBefore = grid.byTag('col')[0].style.getPropertyValue('width');
  grid.byTag('td')[0].textContent = 'plenty of words in here to move the width of the first column';
  grid.byTag('td')[0].append(math);
  refitTables(dom.body);
  assert.notEqual(grid.byTag('col')[0].style.getPropertyValue('width'), colBefore);
  console.log('refit passed');
}

// ---- enhanceTables: wraps what is not wrapped, once; the heading names the region ----------
{
  const root = h('div');
  const heading = h('h2', null, 'Related runs');
  const one = build(['A'], [['1']]);
  const two = build(['B'], [['2']]);
  root.append(heading, one, two);
  root.querySelectorAll = () => [heading, one, two];
  const first = enhanceTables(root, {layout: 'fill', frame: true});
  assert.equal(first.length, 2);
  assert.equal(first[0].getAttribute('data-frame'), '1');
  assert.equal(first[0].getAttribute('data-layout'), 'fill');
  assert.equal(first[0].getAttribute('aria-label'), 'Table · Related runs');
  assert.equal(one.parentNode, first[0]);
  assert.equal(enhanceTables(root, {layout: 'fill'}).length, 0, 'a second pass finds nothing to wrap');
  assert.equal(root.children.filter(c => c.getAttribute('class') === 'xt').length, 2);
  console.log('enhance passed');
}
console.log('ok');
process.exit(0);
