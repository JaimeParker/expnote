// Notion-like Markdown tables: per-column character budgets from the cell text,
// applied CSP-safely (el.style.setProperty on <col> and the wrapper), never hiding text.
// usage: RESEARCH_STATIC=<static dir> node --import ./register.mjs reading_table.mjs
import assert from 'node:assert/strict';
import {installDom} from './dom_shim.mjs';
const dom = installDom();
const {h, readingTable, textUnits, columnBudgets, TABLE_BUDGET} = await import('/research/ui.js');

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
  assert.match(wrapper.getAttribute('class'), /reading-table/);
  assert.equal(wrapper.getAttribute('data-sized'), '1');
  const cols = grid.byTag('col');
  assert.equal(cols.length, headers.length, 'one <col> per column');
  assert.equal(grid.children[0].tagName, 'COLGROUP', 'colgroup comes first');
  const widths = cols.map(c => c.style.getPropertyValue('width'));
  assert.ok(widths.every(w => /^calc\(\d+(\.\d+)?ch \+ /.test(w)), `ch-based col widths: ${widths}`);
  const chOf = w => parseFloat(w.slice(5));
  assert.ok(widths.every(w => chOf(w) <= textMax), 'no column exceeds the maximum');
  assert.ok(chOf(widths[6]) >= 25, 'prose column is wide');
  assert.ok(chOf(widths[0]) < chOf(widths[6]), 'id column narrower than prose column');
  assert.match(wrapper.style.getPropertyValue('--tbl-pref'), /^calc\(/, 'preferred width on the wrapper');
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
  const pref = wrapper.style.getPropertyValue('--tbl-pref');
  assert.ok(parseFloat(pref.slice(5)) < 30, `small table stays small (${pref})`);
  console.log('small table passed');
}
console.log('ok');
process.exit(0);
