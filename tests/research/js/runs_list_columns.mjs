// Run templates, lane C: template-driven run lists (ColumnDef: source / label / col / render),
// template-declared statuses with tones and the free-text fallback, the status filter, and the
// benchmark matrix corner labels (docs/design/run-templates.md 3.1, D8, D9). The ml-rl list is
// pinned to the exact markup it had before templates. Invented data only.
// usage: RESEARCH_STATIC=<static dir> node --import ./register.mjs runs_list_columns.mjs
import assert from 'node:assert/strict';
import {Element_, Text_, installDom} from './dom_shim.mjs';

installDom();
Object.defineProperty(Element_.prototype, 'parentElement', {configurable: true, get() { return this.parentNode; }});
Object.defineProperty(Text_.prototype, 'parentElement', {configurable: true, get() { return this.parentNode; }});
function matchesPart(el, part) {
  if (part.startsWith('.')) return (el.getAttribute('class') || '').split(/\s+/).includes(part.slice(1));
  if (part.startsWith('#')) return el.getAttribute('id') === part.slice(1);
  if (part.startsWith('[')) { const inner = part.slice(1, -1), eq = inner.indexOf('='); return eq === -1 ? el.hasAttribute(inner) : el.getAttribute(inner.slice(0, eq)) === inner.slice(eq + 1).replace(/^"|"$/g, ''); }
  const bracket = part.indexOf('[');
  if (bracket > 0) return el.tagName.toLowerCase() === part.slice(0, bracket) && matchesPart(el, part.slice(bracket));
  return el.tagName.toLowerCase() === part.toLowerCase();
}
Element_.prototype.matches = function (selector) { return selector.split(',').some((p) => matchesPart(this, p.trim())); };
Element_.prototype.closest = function (selector) { for (let n = this; n; n = n.parentElement) if (n.matches?.(selector)) return n; return null; };
Element_.prototype.querySelectorAll = function (selector) { return this.query((el) => selector.split(',').some((p) => matchesPart(el, p.trim()))); };
Object.defineProperty(Element_.prototype, 'classList', {configurable: true, get() {
  const el = this;
  const read = () => (el.getAttribute('class') || '').split(/\s+/).filter(Boolean);
  const write = (list) => el.setAttribute('class', list.join(' '));
  return {contains: (n) => read().includes(n), add: (n) => write([...new Set([...read(), n])]), remove: (n) => write(read().filter((x) => x !== n)), toggle: (n, on) => write(on ? [...new Set([...read(), n])] : read().filter((x) => x !== n))};
}});
Object.defineProperty(Element_.prototype, 'innerHTML', {configurable: true, set(html) { this.replaceChildren(); const stack = [this]; for (const part of String(html).match(/<[^>]+>|[^<]+/g) || []) { const parent = stack.at(-1); if (part.startsWith('</')) stack.pop(); else if (part.startsWith('<')) { const [, tag] = part.match(/^<(\w+)/); const el = document.createElement(tag); for (const [, name, value] of part.matchAll(/([\w-]+)="([^"]*)"/g)) el.setAttribute(name, value); parent.append(el); if (!/\/>$/.test(part)) stack.push(el); } else parent.append(document.createTextNode(part)); } }, get() { return this.raw ?? ''; }});
globalThis.MutationObserver = class { observe() {} disconnect() {} };
globalThis.IntersectionObserver = class { observe() {} disconnect() {} };
globalThis.getComputedStyle = () => ({display: 'block', visibility: 'visible', overflow: 'visible'});
globalThis.innerWidth = 1200; globalThis.innerHeight = 800;
document.compatMode = 'CSS1Compat';

const i18n = await import('/research/i18n-research.js');
i18n.setLang('en');
const layout = await import('/research/runs/layout.js');
const api = await import('/research/runs/template-api.js');
const {TopicPage, RunsListPage} = await import('/research/runs/list-pages.js');
const {BenchmarkPage} = await import('/research/runs/benchmark-page.js');
const {h} = await import('/research/ui.js');

const settle = async (n = 8) => { for (let i = 0; i < n; i++) await new Promise((r) => setTimeout(r, 0)); };
const text = (el) => el.childNodes.map((c) => (c.nodeType === 3 ? c.data : text(c))).join('');
const attrs = (html, attr) => [...html.matchAll(new RegExp(`${attr}="([^"]*)"`, 'g'))].map((m) => m[1]);

// ---- a stubbed server ------------------------------------------------------------------------------------
const calls = [];
let routes = {'/api/collections': []};
const reply = (status, body) => ({ok: status < 400, status, text: async () => JSON.stringify(body), json: async () => body});
globalThis.fetch = async (url) => {
  const path = String(url);
  calls.push(path);
  const key = path in routes ? path : path.split('?')[0];
  return key in routes ? reply(200, routes[key]) : reply(404, {detail: 'Not found'});
};
const reset = (next = {}) => { calls.length = 0; routes = {'/api/collections': [], ...next}; api.forgetTemplates(); };
const asked = (prefix) => calls.filter((c) => c.startsWith(prefix)).length;

const LAB = {
  kind: 'expnote-run-template', schema_version: 1, id: 'lab-x', version: 1, label: ['Lab X', '实验 X'], namespace: 'lab',
  hide: [],
  statuses: [{id: 'planned', label: ['planned', '计划中'], tone: 'neutral'}, {id: 'finished', label: '@enum.run.finished', tone: 'ok'}, {id: 'aborted', tone: 'warn'}, {id: 'odd', label: 'Odd', tone: 'rainbow'}],
  fields: [{key: 'lab.success', type: 'ratio'}, {key: 'lab.operator', type: 'text'}],
  list: {columns: [
    {id: 'run', source: 'id', label: '@runs.table.run', col: 'id', render: 'run-link'},
    {id: 'status', source: 'status', label: '@runs.table.status', col: 'fit', render: 'status'},
    {id: 'operator', source: 'metadata:lab.operator', label: ['Operator', '操作员'], col: 'text', render: 'text'},
    {id: 'success', source: 'metadata:lab.success', label: ['Success', '成功率'], col: 'num', render: 'ratio'},
    {id: 'when', source: 'updated_at', label: 'Updated', render: 'text'},
    {id: 'result', source: 'result', label: '@runs.table.result', col: 'text', render: 'math-text'},
  ]},
  sections: [], benchmark: {row_label: ['Task', '任务'], col_label: ['Controller / policy', '控制器 / 策略']},
};
const entry = (resolved) => ({id: resolved.id, version: 1, label: resolved.label, description: null, abstract: false, preset: null, source: 'project', shadows: null, extends: null, topics: 1, problems: [], resolved});
const NO_BENCH = {...LAB, id: 'lab-nb', benchmark: null, hide: ['relation', 'result']};
const PAYLOAD = {schema_version: 1, default: 'ml-rl', templates: [entry({...api.ML_RL}), entry(LAB), entry(NO_BENCH)], field_types: [], errors: []};

const row = (id, extra = {}) => ({id, status: 'finished', purpose: 'P', purpose_html: '<em>P</em>', relation: 'R', result: 'ok', result_html: 'ok', updated_at: '2026-01-02', topic_title: 'T', metadata: {}, ...extra});

// ---- ml-rl: the exact markup of the list before templates --------------------------------------------------------------
{
  const html = layout.topicRunTable([row('mock-run-1', {purpose_html: undefined, result_html: undefined})], null);
  const nav = '<button class="link-button" title="mock-run-1" data-nav="#/run/mock-run-1"><code>mock-run-1</code></button>';
  const expected = '<table data-table="topic-runs"><thead><tr>'
    + '<th data-col="id" data-i18n="runs.table.run">Run</th><th data-col="fit" data-i18n="runs.table.status">Status</th>'
    + '<th data-col="text" data-i18n="runs.table.purpose">Purpose</th><th data-col="text" data-i18n="runs.table.relation">Relation</th>'
    + '<th data-col="text" data-i18n="runs.table.result">Result</th></tr></thead><tbody><tr>'
    + `<td data-cell="run">${nav}</td><td data-cell="status"><span class="badge status-finished" data-run-status="finished">finished</span></td>`
    + '<td data-cell="purpose" data-math-text>P</td><td data-cell="relation" data-math-text>R</td><td data-cell="result" data-math-text>ok</td></tr></tbody></table>';
  assert.equal(html, expected);
  assert.equal(layout.topicRunTable([], null), '<div class="empty" data-i18n="runs.table.noRuns">No runs to display.</div>');
  // server html wins over escaped text; a linked workspace prefixes the hash; text is escaped
  const rich = layout.topicRunTable([row('x<y', {purpose: '<b>', purpose_html: '<i>m</i>', relation: '<b>r</b>', relation_html: ''})], 'w0123456789');
  assert.ok(rich.includes('<td data-cell="purpose" data-math-text><i>m</i></td>'));
  assert.ok(rich.includes('<td data-cell="relation" data-math-text>&lt;b&gt;r&lt;/b&gt;</td>'));
  assert.ok(rich.includes('data-nav="#/w/w0123456789/run/x%3Cy"'));
  // plain ml-rl rows with a `view` that names only ml-rl are the same table
  const view = {byId: new Map([['ml-rl', api.ML_RL]])};
  assert.equal(layout.topicRunTable([row('a')], null, view), layout.topicRunTable([row('a')], null));
  assert.equal(layout.topicRunTable([row('a', {template_id: 'ml-rl'})], null, view), layout.topicRunTable([row('a')], null));
}

// ---- status badge: tones and labels from the template (D8), free text stays valid -------------------------------------------
{
  const sb = layout.statusBadge;
  const legacy = '<span class="badge status-running" data-run-status="running">running</span>';
  assert.equal(sb('running'), legacy);
  assert.equal(sb('running', null), legacy);
  assert.equal(sb('running', LAB.statuses), legacy, 'a status the template does not list keeps the legacy look');
  assert.equal(sb('Hw-Trial', LAB.statuses), '<span class="badge status-hw-trial" data-run-status="Hw-Trial">Hw-Trial</span>', 'free text is still valid');
  assert.equal(sb('planned', LAB.statuses), '<span class="badge status-planned" data-run-status="planned" data-tone="neutral">planned</span>');
  assert.equal(sb('finished', LAB.statuses), '<span class="badge status-finished" data-run-status="finished" data-tone="ok">finished</span>', '@enum.run.finished resolves through the catalog');
  assert.equal(sb('aborted', LAB.statuses), '<span class="badge status-aborted" data-run-status="aborted" data-tone="warn">aborted</span>', 'a declared status without a label shows its id');
  assert.equal(sb('odd', LAB.statuses), '<span class="badge status-odd" data-run-status="odd">Odd</span>', 'an unknown tone is dropped, the label kept');
  assert.match(sb('planned', [{id: 'planned', label: '<b>x</b>', tone: 'bad"'}]), /^<span class="badge status-planned" data-run-status="planned">&lt;b&gt;x&lt;\/b&gt;<\/span>$/, 'label escaped, a hostile tone dropped');
  i18n.setLang('zh');
  assert.match(sb('planned', LAB.statuses), />计划中<\/span>$/);
  i18n.setLang('en');
  assert.match(layout.statusBadge(''), /data-run-status="unknown"/);
}

// ---- template columns (3.1 ColumnDef) ---------------------------------------------------------------------------------------
{
  const view = {byId: new Map([['lab-x', LAB], ['ml-rl', api.ML_RL]])};
  const rows = [
    row('lab-1', {template_id: 'lab-x', status: 'planned', metadata: {'lab.operator': 'ann <o>', 'lab.success': {k: 14, n: 20}}}),
    row('lab-2', {template_id: 'lab-x', status: 'weird', metadata: {}}),
  ];
  const html = layout.topicRunTable(rows, null, view);
  assert.deepEqual(attrs(html, 'data-cell').slice(0, 6), ['run', 'status', 'operator', 'success', 'when', 'result']);
  assert.deepEqual([...html.matchAll(/<th([^>]*)>([^<]*)<\/th>/g)].map((m) => [m[1].trim(), m[2]]), [
    ['data-col="id" data-i18n="runs.table.run"', 'Run'], ['data-col="fit" data-i18n="runs.table.status"', 'Status'],
    ['data-col="text"', 'Operator'], ['data-col="num"', 'Success'], ['', 'Updated'], ['data-col="text" data-i18n="runs.table.result"', 'Result'],
  ], 'inline labels are text, @keys are data-i18n; `col` hints kept, a missing one omitted');
  assert.ok(html.startsWith('<table data-table="topic-runs">'));
  assert.ok(html.includes('<td data-cell="operator">ann &lt;o&gt;</td>'), 'metadata values are escaped');
  assert.ok(html.includes('<td data-cell="success">14/20 = 70.0% (Wilson 95% CI 48.1–85.5%)</td>'), 'render: a field type id uses its format');
  assert.ok(html.includes('<td data-cell="when">2026-01-02</td>'));
  assert.ok(html.includes('<span class="badge status-planned" data-run-status="planned" data-tone="neutral">planned</span>'));
  assert.ok(html.includes('<span class="badge status-weird" data-run-status="weird">weird</span>'));
  assert.ok(html.includes('<td data-cell="operator"></td><td data-cell="success"></td>'), 'a run without the field has an empty cell');
  assert.ok(html.includes('<td data-cell="result" data-math-text>ok</td>'));
  i18n.setLang('zh');
  assert.match(layout.topicRunTable(rows, null, view), /<th data-col="text">操作员<\/th><th data-col="num">成功率<\/th>/);
  i18n.setLang('en');

  // `hide` removes the base-field columns of a template
  const hidden = {byId: new Map([['lab-nb', {...NO_BENCH, list: LAB.list}]])};
  const cut = layout.topicRunTable([row('lab-3', {template_id: 'lab-nb'})], null, hidden);
  assert.ok(!cut.includes('data-cell="result"'));
  assert.ok(cut.includes('data-cell="operator"'));

  // an object under `text` is shown as JSON, never "[object Object]"
  const objs = {byId: new Map([['lab-x', {...LAB, list: {columns: [{id: 'm', source: 'metadata:lab.success', label: 'M', render: 'text'}]}}]])};
  assert.ok(layout.topicRunTable([row('o', {template_id: 'lab-x', metadata: {'lab.success': {n: 2, k: 1}}})], null, objs).includes('{&quot;k&quot;: 1, &quot;n&quot;: 2}'));

  // a list that mixes templates uses the default columns; each row's badge uses its own statuses
  const mixed = layout.topicRunTable([row('a'), ...rows], null, view);
  assert.deepEqual(attrs(mixed, 'data-cell').slice(0, 5), ['run', 'status', 'purpose', 'relation', 'result']);
  assert.ok(mixed.includes('data-run-status="planned" data-tone="neutral"'));
  assert.ok(mixed.includes('<span class="badge status-finished" data-run-status="finished">finished</span>'), 'the ml-rl row keeps the legacy badge');
}

// ---- the status filter ------------------------------------------------------------------------------------------------------------
{
  const select = h('select', {class: 'runs-status'});
  for (const v of ['', 'running']) select.append(h('option', {value: v}, v));
  layout.addStatusOptions(select, [{id: 'running'}, {id: 'planned', label: ['planned', '计划中']}, {id: 'planned'}, {id: 'aborted'}, null, {}]);
  assert.deepEqual(select.byTag('option').map((o) => o.getAttribute('value')), ['', 'running', 'planned', 'aborted'], 'no duplicates, no junk');
  assert.equal(text(select.byTag('option')[2]), 'planned');
  assert.doesNotThrow(() => layout.addStatusOptions(null, [{id: 'x'}]));
  const frame = layout.runsFrame({params: new URLSearchParams('status=hw-trial&q=abc')});
  const options = frame.status.byTag('option').map((o) => o.getAttribute('value'));
  assert.deepEqual(options, ['', 'running', 'finished', 'failed', 'hw-trial'], 'a free-text ?status= keeps its own option');
  assert.equal(frame.status.value, 'hw-trial');
  const plain = layout.runsFrame({params: new URLSearchParams('status=failed')});
  assert.deepEqual(plain.status.byTag('option').map((o) => o.getAttribute('value')), ['', 'running', 'finished', 'failed']);
  assert.equal(layout.runsFrame({}).status.byTag('option').length, 4);
}

// ---- the list pages ---------------------------------------------------------------------------------------------------------------------
{
  const open = async (Page, arg, rows, extra = {}) => {
    reset({'/api/run-templates': PAYLOAD, '/api/topics/t1/runs': rows, '/api/runs': rows, ...extra});
    const page = new Page({arg, ws: null, signal: new AbortController().signal, params: new URLSearchParams()});
    await page.start();
    await settle();
    return page;
  };
  // plain ml-rl rows: no template request, exactly today's table
  let page = await open(TopicPage, 't1', [row('a'), row('b', {template_id: 'ml-rl'})]);
  assert.equal(asked('/api/run-templates'), 0);
  assert.deepEqual(page.node.byTag('th').map((th) => th.getAttribute('data-col')), ['id', 'fit', 'text', 'text', 'text']);
  page.destroy();
  // a template topic: its columns, its statuses in the filter
  page = await open(TopicPage, 't1', [row('lab-1', {template_id: 'lab-x', status: 'planned', metadata: {'lab.operator': 'ann'}})]);
  assert.equal(asked('/api/run-templates'), 1);
  assert.deepEqual(page.node.byTag('th').map((th) => text(th)), ['Run', 'Status', 'Operator', 'Success', 'Updated', 'Result']);
  assert.ok(page.node.byTag('td').some((td) => td.getAttribute('data-cell') === 'operator' && text(td) === 'ann'));
  const filter = page.frame.status.byTag('option').map((o) => o.getAttribute('value'));
  assert.deepEqual(filter, ['', 'running', 'finished', 'failed', 'planned', 'aborted', 'odd']);
  page.destroy();
  // the all-runs list with mixed templates falls back to the default columns
  page = await open(RunsListPage, '', [row('a'), row('lab-1', {template_id: 'lab-x', status: 'planned'})]);
  assert.deepEqual(page.node.byTag('th').map((th) => th.getAttribute('data-col')), ['id', 'fit', 'text', 'text', 'text']);
  assert.equal(page.node.byClass('badge').filter((b) => b.getAttribute('data-tone') === 'neutral').length, 1);
  page.destroy();
  // an older server without the route: the rows still list, with the default template
  reset({'/api/topics/t1/runs': [row('lab-1', {template_id: 'lab-x'})]});
  page = new TopicPage({arg: 't1', ws: null, signal: new AbortController().signal, params: new URLSearchParams()});
  await page.start();
  assert.deepEqual(page.node.byTag('th').map((th) => th.getAttribute('data-col')), ['id', 'fit', 'text', 'text', 'text']);
  page.destroy();
}

// ---- benchmark matrix labels (D9) ----------------------------------------------------------------------------------------------------------
{
  const bench = (extra = {}) => ({id: 'bm1', title: 'Bench', tasks: [{id: 't1', title: 'task_one'}], algos: [{id: 'a1', title: 'algo-a'}], cells: [{task_id: 't1', algo_id: 'a1', run_id: 'r1'}], ...extra});
  const open = async (b, ws = null) => {
    reset({'/api/run-templates': PAYLOAD, '/api/benchmarks/bm1': b});
    const page = new BenchmarkPage({arg: 'bm1', ws, signal: new AbortController().signal, params: new URLSearchParams()});
    await page.start();
    await settle();
    return page;
  };
  let page = await open(bench());
  assert.equal(page.node.byClass('bm-corner').length, 0, 'ml-rl: the corner stays empty');
  assert.equal(asked('/api/run-templates'), 0, 'and no template is asked for');
  page.destroy();
  page = await open(bench({template_id: 'ml-rl'}));
  assert.equal(page.node.byClass('bm-corner').length, 0);
  page.destroy();
  page = await open(bench({template_id: 'lab-x'}));
  const corner = page.node.byClass('bm-corner')[0];
  assert.equal(text(corner.byClass('bm-corner-col')[0]), 'Controller / policy');
  assert.equal(text(corner.byClass('bm-corner-row')[0]), 'Task');
  assert.equal(corner.parentNode.byClass('col-resizer').length, 1, 'the resize handle stays in the corner cell');
  assert.equal(page.node.byTag('th').filter((th) => th.getAttribute('title') === 'algo-a').length, 1, 'algo headers unchanged');
  page.destroy();
  i18n.setLang('zh');
  page = await open(bench({template_id: 'lab-x'}));
  assert.equal(text(page.node.byClass('bm-corner-row')[0]), '任务');
  page.destroy();
  i18n.setLang('en');
  // a template without labels: "Rows" / "Columns"
  page = await open(bench({template_id: 'lab-nb'}));
  assert.equal(text(page.node.byClass('bm-corner-col')[0]), 'Columns');
  assert.equal(text(page.node.byClass('bm-corner-row')[0]), 'Rows');
  page.destroy();
  // an unknown template resolves to the default's: a corner with the generic labels
  page = await open(bench({template_id: 'gone'}));
  assert.equal(text(page.node.byClass('bm-corner-row')[0]), 'Rows');
  page.destroy();
  // the corner text is escaped
  reset({'/api/run-templates': {...PAYLOAD, templates: [entry({...LAB, benchmark: {row_label: '<i>r</i>', col_label: 'c&d'}})]}, '/api/benchmarks/bm1': bench({template_id: 'lab-x'})});
  page = new BenchmarkPage({arg: 'bm1', ws: null, signal: new AbortController().signal, params: new URLSearchParams()});
  await page.start();
  assert.equal(page.node.byClass('bm-corner-row').length, 1);
  assert.ok(!page.node.query((e) => e.tagName === 'I').length);
  page.destroy();
}

console.log('ok');
