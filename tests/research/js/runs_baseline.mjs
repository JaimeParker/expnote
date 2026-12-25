// Baseline of the Runs page (docs/design/run-templates.md section 11), re-based at the
// switch-over (13.2 step 3): the facts the Phase 0 baseline pinned on the old inline page,
// asserted on the DOM TemplatePage now draws for `ml-rl` (and untagged runs): section order,
// i18n keys, the W&B / TensorBoard panel ids and `data-slot` hooks, the four editable text
// fields, the run list columns with their `data-col` / `data-cell` hints, and the status
// badge markup. Invented data only; the server is a stubbed `fetch` with no
// /api/run-templates route (an older build), so the page runs on the built-in ml-rl template.
// usage: RESEARCH_STATIC=<static dir> node --import ./register.mjs runs_baseline.mjs
import assert from 'node:assert/strict';
import {Element_, Text_, installDom} from './dom_shim.mjs';

installDom();
// A mini selector engine and an HTML parser for `innerHTML`, enough for the Runs frame.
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
Element_.prototype.dispatchEvent = function (event) { this.dispatch(event.type, event); };
Object.defineProperty(Element_.prototype, 'innerHTML', {configurable: true, set(html) { this.replaceChildren(); const stack = [this]; for (const part of String(html).match(/<[^>]+>|[^<]+/g) || []) { const parent = stack.at(-1); if (part.startsWith('</')) stack.pop(); else if (part.startsWith('<')) { const [, tag] = part.match(/^<(\w+)/); const el = document.createElement(tag); for (const [, name, value] of part.matchAll(/([\w-]+)="([^"]*)"/g)) el.setAttribute(name, value); parent.append(el); if (!/\/>$/.test(part) && !['input'].includes(tag)) stack.push(el); } else parent.append(document.createTextNode(part)); } }, get() { return this.raw ?? ''; }});
globalThis.MutationObserver = class { observe() {} disconnect() {} };
globalThis.IntersectionObserver = class { observe() {} disconnect() {} };
globalThis.getComputedStyle = () => ({display: 'block', visibility: 'visible', overflow: 'visible'});
globalThis.innerWidth = 1200; globalThis.innerHeight = 800;
document.compatMode = 'CSS1Compat';

const {setLang} = await import('/research/i18n-research.js');
setLang('en');
const layout = await import('/research/runs/layout.js');
const {forgetTemplates} = await import('/research/runs/template-api.js');
const {runsPage} = await import('/research/runs/index.js'); // registers the built-in components

const settle = async (n = 8) => { for (let i = 0; i < n; i++) await new Promise((r) => setTimeout(r, 0)); };
const text = (el) => el.childNodes.map((c) => (c.nodeType === 3 ? c.data : text(c))).join('');
const keysOf = (html, attr) => [...html.matchAll(new RegExp(`${attr}="([^"]*)"`, 'g'))].map((m) => m[1]);
const byId = (root, id) => root.query((e) => e.getAttribute('id') === id)[0];
const bySlot = (root, slot) => root.query((e) => e.getAttribute('data-slot') === slot)[0];
const byAction = (root, action) => root.query((e) => e.getAttribute('data-action') === action)[0];
const position = (root, el) => root.query(() => true).indexOf(el);

// ---- a stubbed server: run records only; every other route answers 404 -------------------------------
let runs = {};
const reply = (status, body) => ({ok: status < 400, status, text: async () => JSON.stringify(body), json: async () => body});
globalThis.fetch = async (url) => {
  const path = String(url).split('?')[0];
  if (path === '/api/collections') return reply(200, []);
  if (path in runs) return reply(200, runs[path]);
  return reply(404, {detail: 'Not found'});
};

const run = {
  id: 'mock-run-1', status: 'finished', collection_title: 'Baseline', topic_title: 'MockTopic', updated_at: 'u1',
  purpose: 'Train', purpose_html: 'Train $x^2$', relation: 'After [[mock-run-0]]', relation_html: 'After mock-run-0',
  result: 'ok', result_html: 'ok', analysis: '', analysis_html: '', metadata: {seed: 1, algo: 'sac'}, docs: [],
};
// What the route hands the page: the run, and the page that draws it.
const open = async (record, ws = null) => {
  forgetTemplates();
  runs = {[`/api/runs/${record.id}`]: record};
  const parts = ws ? ['w', ws, 'run', record.id] : ['run', record.id];
  const view = await runsPage({parts, params: new URLSearchParams(), signal: new AbortController().signal});
  await settle();
  return view.page;
};

// ---- the read view: section order and i18n keys ---------------------------------------------------------
{
  const page = await open({...run, readonly: true, workspace_key: 'w0123456789'}, 'w0123456789');
  const node = page.node;
  const hero = node.byClass('hero')[0];
  // hero: the shared page head; id in <code>, status badge, "collection / topic"
  assert.equal(hero.getAttribute('class'), 'page-head hero');
  const title = hero.byTag('h1')[0];
  assert.equal(title.parentNode.getAttribute('class'), 'title-row');
  assert.equal(title.children[0].tagName, 'CODE');
  assert.equal(text(title.children[0]), 'mock-run-1');
  // the badge and the words are one item of the meta line, which lays its items apart
  assert.equal(hero.byClass('meta-line')[0].children.length, 1);
  const badge = hero.byClass('meta-line')[0].byClass('badge')[0];
  assert.equal(badge.getAttribute('class'), 'badge status-finished');
  assert.equal(badge.getAttribute('data-run-status'), 'finished');
  assert.match(text(hero), /Baseline \/ MockTopic/);
  // the sections, in this order, each `<section class="markdown">` with an <h2 data-i18n>; the
  // related docs heading follows `.run-sections`
  const heads = node.query((e) => e.tagName === 'H2' && (e.getAttribute('data-i18n') || '').startsWith('runs.run.'));
  assert.deepEqual(heads.map((e) => e.getAttribute('data-i18n')),
    ['runs.run.purpose', 'runs.run.relation', 'runs.run.result', 'runs.run.metadata', 'runs.run.analysis', 'runs.run.relatedDocs']);
  const sections = node.byClass('run-sections')[0];
  assert.equal(sections.tagName, 'DIV');
  assert.deepEqual(sections.children.map((e) => e.tagName), ['SECTION', 'SECTION', 'SECTION', 'SECTION', 'SECTION']);
  assert.ok(sections.children.every((e) => e.getAttribute('class') === 'markdown' && e.children[0].tagName === 'H2'));
  assert.deepEqual(sections.children.map((e) => e.children[0].getAttribute('data-i18n')),
    ['runs.run.purpose', 'runs.run.relation', 'runs.run.result', 'runs.run.metadata', 'runs.run.analysis']);
  assert.ok(position(node, heads.at(-1)) > position(node, sections), 'related docs come after .run-sections');
  assert.ok(!sections.contains(heads.at(-1)));
  // the three text sections carry the server-rendered text paragraph (`data-math-text`)
  const paragraphs = node.query((e) => e.tagName === 'P' && e.hasAttribute('data-math-text'));
  assert.deepEqual(paragraphs.map((p) => text(p).replace(/\$x\^2\$|x\^2/, 'M')), ['Train M', 'After mock-run-0', 'ok']);
  // `$...$` in the text sections is typeset like every Runs text cell (math spans, as `paint` made them)
  assert.ok(sections.children[0].byClass('math').length >= 1, 'math in the purpose text');
  // the analysis slot, and the "no analysis" note while it is empty
  const slot = bySlot(node, 'analysis');
  assert.equal(slot.tagName, 'SECTION');
  assert.equal(slot, sections.children[4]);
  assert.equal(slot.byClass('muted')[0].getAttribute('data-i18n'), 'runs.run.noAnalysis');
  // metadata: a list of `<code>key</code>: value`
  const list = node.byClass('metadata-list')[0];
  assert.equal(list.tagName, 'UL');
  assert.deepEqual(list.children.map(text), ['seed: 1', 'algo: sac']);
  assert.deepEqual(list.children.map((e) => text(e.children[0])), ['seed', 'algo']);
  // a read-only (linked) workspace run: no edit button, no live panels, and the read-only note
  assert.ok(!byAction(node, 'edit'));
  assert.ok(!byId(node, 'wandb-panel') && !byId(node, 'tensorboard-panel'));
  assert.equal(node.byClass('readonly-note').length, 1);
  page.destroy();
}

// ---- the editable view: edit action, and the panels only when metadata asks for them ------------------------
{
  const page = await open({...run, metadata: {wandb_url: 'https://wandb.example/e/p/r', tensorboard_dir: '/data/tb'}});
  const node = page.node;
  assert.ok(byAction(node, 'edit'), 'the edit action');
  assert.equal(byId(node, 'runEditStatus').getAttribute('class'), 'edit-status');
  const wandb = byId(node, 'wandb-panel');
  const board = byId(node, 'tensorboard-panel');
  assert.equal(wandb.tagName, 'SECTION');
  assert.equal(wandb.getAttribute('class'), 'markdown');
  assert.equal(wandb.children[0].getAttribute('data-i18n'), 'runs.wandb.heading');
  assert.equal(board.children[0].getAttribute('data-i18n'), 'runs.tensorboard.heading');
  const metadata = node.query((e) => e.getAttribute('data-i18n') === 'runs.run.metadata')[0];
  assert.ok(position(node, wandb) > position(node, metadata));
  assert.ok(position(node, board) > position(node, wandb));
  assert.ok(position(node, bySlot(node, 'analysis')) > position(node, board));
  for (const id of ['wandbFetch', 'wandbCompare', 'wandbCacheBadge', 'wandbStatus', 'wandbCharts', 'wandbCompareResults', 'tensorboardFetch', 'tensorboardCacheBadge', 'tensorboardStatus', 'tensorboardCharts']) {
    assert.ok(byId(node, id), id);
  }
  assert.ok(wandb.contains(byId(node, 'wandbFetch')) && board.contains(byId(node, 'tensorboardFetch')));
  // a panel holds its controls only: no stray text node (a `null` child once rendered as "null")
  for (const panel of [wandb, board]) assert.ok(panel.children[1].childNodes.every((n) => n.nodeType === 1), 'panel body has element children only');
  assert.equal(byId(node, 'wandbCompare').hasAttribute('hidden'), true, 'compare appears once data is fetched');
  // the metadata list shows the W&B URL as a link
  assert.equal(node.byClass('metadata-list')[0].byTag('a')[0].getAttribute('href'), 'https://wandb.example/e/p/r');
  page.destroy();
  const bare = await open({...run});
  assert.ok(!byId(bare.node, 'wandb-panel') && !byId(bare.node, 'tensorboard-panel'), 'no URL / dir: no panel');
  assert.ok(byAction(bare.node, 'edit'));
  bare.destroy();
  // a run the server does not tag is the same page
  const tagged = await open({...run, template_id: 'ml-rl'});
  assert.deepEqual(tagged.node.byClass('run-sections')[0].children.map((e) => e.getAttribute('data-slot')), ['purpose', 'relation', 'result', 'metadata', 'analysis']);
  tagged.destroy();
}

// ---- the edit form fields are the four text fields -----------------------------------------------------------------
{
  const page = await open({...run, purpose: 'a', relation: 'b', result: 'c', analysis: 'd'});
  page.beginEdit();
  await settle();
  const form = page.node.byTag('form')[0];
  assert.equal(form.getAttribute('class'), 'edit-form');
  assert.deepEqual(form.byTag('textarea').map((e) => e.getAttribute('name')), ['purpose', 'relation', 'result', 'analysis']);
  assert.deepEqual(form.byTag('textarea').map((e) => e.getAttribute('id')), ['run-purpose', 'run-relation', 'run-result', 'run-analysis']);
  assert.deepEqual(form.byTag('textarea').map((e) => e.getAttribute('rows')), ['4', '4', '3', '12']);
  assert.deepEqual(form.byTag('label').map((e) => e.getAttribute('data-i18n')), ['runs.run.purpose', 'runs.run.relation', 'runs.run.result', 'runs.run.analysis']);
  assert.equal(form.query((e) => e.getAttribute('name') === 'expected_updated_at')[0].value, 'u1');
  assert.ok(form.byClass('conflict-banner')[0].hasAttribute('hidden'), 'the 409 banner is hidden until a conflict');
  assert.ok(byAction(form, 'cancel') && byId(form, 'runEditStatus'));
  assert.equal(page.isDirty(), false);
  page.form.result.value = 'changed';
  assert.equal(page.isDirty(), true);
  page.form.result.value = 'c';
  assert.equal(page.isDirty(), false);
  // metadata and status are not editable in the Web UI today
  assert.equal(page.form.metadata, undefined);
  assert.equal(form.query((e) => ['metadata', 'status'].includes(e.getAttribute('name'))).length, 0);
  page.destroy();
}

// ---- run list: columns, order, data-col hints, cell hooks -------------------------------------
{
  const html = layout.topicRunTable([{id: 'mock-run-1', status: 'finished', purpose: 'P', relation: 'R', result: 'ok'}], null);
  assert.deepEqual(keysOf(html, 'data-i18n'), ['runs.table.run', 'runs.table.status', 'runs.table.purpose', 'runs.table.relation', 'runs.table.result']);
  assert.deepEqual([...html.matchAll(/<th data-col="(\w+)"/g)].map((m) => m[1]), ['id', 'fit', 'text', 'text', 'text']);
  assert.deepEqual(keysOf(html, 'data-cell'), ['run', 'status', 'purpose', 'relation', 'result']);
  assert.ok(html.startsWith('<table data-table="topic-runs">'));
  assert.ok(html.includes('data-nav="#/run/mock-run-1"'));
  // a linked workspace prefixes the hash
  assert.ok(layout.topicRunTable([{id: 'x', status: 'running'}], 'w0123456789').includes('data-nav="#/w/w0123456789/run/x"'));
  assert.ok(layout.topicRunTable([], null).includes('runs.table.noRuns'));
}
{
  const html = layout.docRunTable([{run_id: 'mock-run-1', status: 'finished', purpose: 'P', result: 'ok', role: 'evidence', note: 'n'}], null);
  assert.deepEqual(keysOf(html, 'data-cell'), ['run', 'role', 'note', 'status', 'purpose', 'result']);
  assert.ok(html.startsWith('<table data-table="doc-runs">'));
}

// ---- status badge: any text is allowed; the class and data hook are derived from it -----------
{
  assert.equal(layout.statusBadge('running'), '<span class="badge status-running" data-run-status="running">running</span>');
  assert.equal(layout.statusBadge('Hw-Trial'), '<span class="badge status-hw-trial" data-run-status="Hw-Trial">Hw-Trial</span>');
  assert.match(layout.statusBadge(''), /data-run-status="unknown"/);
}

console.log('ok');
