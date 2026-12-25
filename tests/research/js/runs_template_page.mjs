// Run templates, lane C (docs/design/run-templates.md sections 7.1, 9.4): the template API
// client with its ml-rl fallback, labels, predicates, TemplatePage (sections, hosts, hide,
// labels, live components, error isolation, edit/409), and the route that picks the page.
// Invented data only; every request goes to a stubbed `fetch`.
// usage: RESEARCH_STATIC=<static dir> node --import ./register.mjs runs_template_page.mjs
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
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
const api = await import('/research/runs/template-api.js');
const registry = await import('/research/runs/registry.js');
const {TemplatePage, holds, valueOf} = await import('/research/runs/template-page.js');
const {runsPage} = await import('/research/runs/index.js'); // registers the built-in components

const settle = async (n = 8) => { for (let i = 0; i < n; i++) await new Promise((r) => setTimeout(r, 0)); };
const text = (el) => el.childNodes.map((c) => (c.nodeType === 3 ? c.data : text(c))).join('');
const bySection = (root, id) => root.query((e) => e.getAttribute('data-section') === id)[0];
const sectionIds = (root) => root.query((e) => e.hasAttribute('data-section')).map((e) => e.getAttribute('data-section'));

// ---- a stubbed server -------------------------------------------------------------------------------
const calls = [];
let routes = {};
const reply = (status, body) => ({ok: status < 400, status, text: async () => JSON.stringify(body), json: async () => body});
globalThis.fetch = async (url, init = {}) => {
  const path = String(url);
  calls.push({path, method: init.method || 'GET', body: init.body, signal: init.signal});
  const key = path in routes ? path : path.split('?')[0];
  if (!(key in routes)) return reply(404, {detail: 'Not found'});
  const value = typeof routes[key] === 'function' ? routes[key](path, init) : routes[key];
  if (value instanceof Error) throw value;
  return Array.isArray(value) && value.status ? reply(value.status, value.body) : reply(200, value);
};
const asStatus = (status, body = {detail: 'x'}) => Object.assign([], {status, body});
const count = (prefix) => calls.filter((c) => c.path.startsWith(prefix)).length;
const exact = (path) => calls.filter((c) => c.path === path).length;
const reset = (next = {}) => { calls.length = 0; routes = {'/api/collections': [], ...next}; api.forgetTemplates(); };

const doc = readFileSync(new URL('../../../docs/design/run-templates.md', import.meta.url), 'utf8');
const contract = Object.fromEntries([...doc.matchAll(/```json template=([\w-]+)\n([\s\S]*?)\n```/g)].map((m) => [m[1], JSON.parse(m[2])]));

// ---- labels (3.1) ---------------------------------------------------------------------------------------------
{
  const t = (key) => `<${key}>`;
  const r = (label, lang = 'en') => api.resolveLabel(label, lang, t);
  assert.equal(r('plain'), 'plain');
  assert.equal(r('@runs.run.purpose'), '<runs.run.purpose>');
  assert.equal(r(['English', '中文']), 'English');
  assert.equal(r(['English', '中文'], 'zh'), '中文');
  assert.equal(r(['English', '中文'], 'mixed'), 'English');
  assert.equal(r(['English'], 'zh'), 'English', 'a one-element shorthand falls back to [0]');
  assert.equal(r({en: 'E', zh: 'Z', mixed: 'M'}, 'mixed'), 'M');
  assert.equal(r({en: 'E', zh: 'Z'}, 'mixed'), 'E');
  assert.equal(r({en: 'E', zh: 'Z'}, 'zh'), 'Z');
  assert.equal(r({zh: 'Z'}, 'en'), 'Z', 'no en: the first value');
  assert.equal(r(null), '');
  assert.equal(r(undefined), '');
  assert.equal(r(7), '7');
  // the chrome keys fall back to English until the catalogs carry them
  assert.equal(api.tr('runs.tpl.unavailable', {id: 'x'}, (k) => k), 'Component "x" is not available.');
  assert.equal(api.tr('runs.tpl.rowLabel', undefined, (k) => k), 'Rows');
  assert.equal(api.tr('runs.tpl.unavailable', {id: 'x'}, () => 'catalog text'), 'catalog text');
  assert.equal(api.tr('runs.other.key', {}, (k) => k), 'runs.other.key');
}

// ---- the built-in ml-rl template is the contract's block -------------------------------------------------------------
{
  const {extends: _extends, ...expected} = contract['ml-rl'];
  assert.deepEqual(JSON.parse(JSON.stringify(api.ML_RL)), expected);
  assert.ok(Object.isFrozen(api.ML_RL));
  assert.equal(api.DEFAULT_TEMPLATE_ID, 'ml-rl');
  assert.equal(api.templateIdOf({}), 'ml-rl');
  assert.equal(api.templateIdOf({template_id: 'robotics-policy-eval'}), 'robotics-policy-eval');
  assert.equal(api.statusesOf(api.ML_RL), null);
}

// ---- GET /api/run-templates: cache, fallback, abort ------------------------------------------------------------------
const LAB = {
  kind: 'expnote-run-template', schema_version: 1, id: 'lab-x', version: 1, label: ['Lab X', '实验 X'], namespace: 'lab', validation: 'warn',
  labels: {purpose: ['Question', '研究问题']}, hide: ['relation'],
  statuses: [{id: 'planned', label: ['planned', '计划中'], tone: 'neutral'}, {id: 'finished', label: '@enum.run.finished', tone: 'ok'}],
  fields: [{key: 'lab.operator', type: 'text', label: ['Operator', '操作员']}, {key: 'lab.success', type: 'ratio', label: 'Success'}],
  list: {columns: []},
  sections: [
    {id: 'purpose', component: 'text', title: '@runs.run.purpose', options: {field: 'purpose'}, editable: true, edit: {rows: 4}},
    {id: 'relation', component: 'text', title: '@runs.run.relation', options: {field: 'relation'}, editable: true, edit: {rows: 4}},
    {id: 'result', component: 'text', title: null, options: {field: 'result'}, editable: true, edit: {rows: 3}},
    {id: 'kv', component: 'kv', title: ['Lab data', '实验数据'], dom_id: 'lab-panel', when: {present: 'lab.operator'}, options: {fields: ['lab.operator', 'lab.success']}},
    {id: 'ghost', component: 'kv', title: 'Ghost', when: {absent: 'lab.operator'}, options: {fields: ['lab.operator']}},
    {id: 'mystery', component: 'acme.unknown', title: 'Mystery'},
    {id: 'boom', component: 'tt-boom', title: 'Boom'},
    {id: 'live', component: 'metrics', title: '@runs.wandb.heading', options: {source: 'wandb'}},
    {id: 'metadata', component: 'metadata', title: '@runs.run.metadata', options: {only_prefixes: ['lab.']}},
    {id: 'analysis', component: 'markdown', title: '@runs.run.analysis', options: {field: 'analysis'}, editable: true, edit: {rows: 12}},
    {id: 'docs', component: 'docs', title: '@runs.run.relatedDocs', region: 'after', options: {}},
  ],
  benchmark: {row_label: ['Task', '任务'], col_label: ['Controller', '控制器']},
};
const entry = (resolved, extra = {}) => ({id: resolved.id, version: 1, label: resolved.label, description: null, abstract: false, preset: null, source: 'project', shadows: null, extends: null, topics: 1, problems: [], resolved, ...extra});
const PAYLOAD = {schema_version: 1, default: 'ml-rl', templates: [entry({...api.ML_RL}, {source: 'builtin', topics: 0}), entry(LAB), entry({...LAB, id: 'lab-abs'}, {abstract: true})], field_types: [], errors: []};

{
  // an older server (404): the built-in default, remembered
  reset();
  let payload = await api.loadTemplates();
  assert.equal(payload.fallback, true);
  assert.deepEqual(payload.templates.map((e) => e.id), ['ml-rl']);
  assert.equal(payload.templates[0].resolved, api.ML_RL);
  await api.loadTemplates();
  assert.equal(count('/api/run-templates'), 1, 'an absent route is asked once');
  await api.loadTemplates({force: true});
  assert.equal(count('/api/run-templates'), 2, 'force asks again');
  await api.loadTemplates({ws: 'w1'});
  assert.equal(calls.at(-1).path, '/api/run-templates?ws=w1', 'one cache per workspace');

  // a server error or a network failure: the default now, asked again next time
  reset({'/api/run-templates': asStatus(500)});
  payload = await api.loadTemplates();
  assert.equal(payload.fallback, true);
  await api.loadTemplates();
  assert.equal(count('/api/run-templates'), 2);
  reset({'/api/run-templates': new Error('network down')});
  assert.equal((await api.loadTemplates()).fallback, true);

  // a payload without `templates` is not usable
  reset({'/api/run-templates': {nonsense: true}});
  assert.equal((await api.loadTemplates()).fallback, true);

  // a good payload is used as it is, and cached
  reset({'/api/run-templates': PAYLOAD});
  payload = await api.loadTemplates();
  assert.equal(payload.fallback, undefined);
  assert.deepEqual(payload.templates.map((e) => e.id), ['ml-rl', 'lab-x', 'lab-abs']);
  await api.loadTemplates();
  assert.equal(count('/api/run-templates'), 1);

  // an abort is the one failure that propagates (and is not cached)
  reset({'/api/run-templates': Object.assign(new Error('aborted'), {name: 'AbortError'})});
  await assert.rejects(api.loadTemplates(), (e) => e.name === 'AbortError');
  routes['/api/run-templates'] = PAYLOAD;
  assert.equal((await api.loadTemplates()).templates.length, 3);

  // pickTemplate: found / abstract / unknown / no id
  assert.equal(api.pickTemplate(PAYLOAD, 'lab-x').template, LAB);
  assert.equal(api.pickTemplate(PAYLOAD, 'lab-x').fallback, false);
  let pick = api.pickTemplate(PAYLOAD, 'lab-abs');
  assert.deepEqual([pick.fallback, pick.id, pick.requested], [true, 'ml-rl', 'lab-abs'], 'an abstract template is not usable for a run');
  pick = api.pickTemplate(PAYLOAD, 'nope');
  assert.deepEqual([pick.fallback, pick.id, pick.requested], [true, 'ml-rl', 'nope']);
  assert.equal(api.pickTemplate(PAYLOAD, undefined).fallback, false, 'no id means the default');
  assert.equal(api.pickTemplate({templates: []}, 'x').template, api.ML_RL, 'even an empty list resolves');

  // the list pages ask only when a row is not plain ml-rl
  reset({'/api/run-templates': PAYLOAD});
  assert.equal(await api.templatesForRows([{id: 'a'}, {id: 'b', template_id: 'ml-rl'}]), null);
  assert.equal(await api.templatesForRows([]), null);
  assert.equal(count('/api/run-templates'), 0, 'no request for a list of plain ml-rl runs');
  const view = await api.templatesForRows([{id: 'a'}, {id: 'b', template_id: 'lab-x'}, {id: 'c', template_id: 'gone'}]);
  assert.equal(view.byId.get('lab-x'), LAB);
  assert.equal(view.byId.get('ml-rl'), PAYLOAD.templates[0].resolved);
  assert.equal(view.byId.get('gone'), PAYLOAD.templates[0].resolved, 'an unknown id lists as the default');
}

// ---- predicates (3.1 `when`) ------------------------------------------------------------------------------------------
{
  const run = {purpose: 'p', status: 'finished', metadata: {a: 'x', b: '', n: 1, list: [1], empty: [], o: {k: 1}, z: 0}};
  const value = (key) => valueOf(run, key);
  assert.equal(valueOf(run, 'purpose'), 'p');
  assert.equal(valueOf(run, 'a'), 'x');
  assert.equal(valueOf({metadata: null}, 'a'), undefined);
  assert.equal(holds(undefined, value), true);
  assert.equal(holds({present: 'a'}, value), true);
  assert.equal(holds({present: 'b'}, value), false);
  assert.equal(holds({present: 'nope'}, value), false);
  assert.equal(holds({present: 'empty'}, value), false);
  assert.equal(holds({present: 'list'}, value), true);
  assert.equal(holds({present: 'o'}, value), true);
  assert.equal(holds({present: 'z'}, value), true, '0 is a value');
  assert.equal(holds({present: 'status'}, value), true, 'a base field');
  assert.equal(holds({absent: 'nope'}, value), true);
  assert.equal(holds({absent: 'a'}, value), false);
  assert.equal(holds({equals: ['a', 'x']}, value), true);
  assert.equal(holds({equals: ['n', '1']}, value), true, 'a stored "1" equals 1');
  assert.equal(holds({equals: ['a', 'y']}, value), false);
  assert.equal(holds({equals: ['o', {k: 1}]}, value), true);
  assert.equal(holds({any: [{present: 'nope'}, {present: 'a'}]}, value), true);
  assert.equal(holds({any: []}, value), false);
  assert.equal(holds({all: [{present: 'a'}, {present: 'n'}]}, value), true);
  assert.equal(holds({all: [{present: 'a'}, {present: 'nope'}]}, value), false);
  assert.equal(holds({mystery: 1}, value), true, 'an unreadable predicate shows its section');
}

// ---- TemplatePage ------------------------------------------------------------------------------------------------------
registry.define({id: 'tt-boom', version: 1, accepts: {}, needs: [], render() { throw new Error('kaboom'); }});
const RUN = {
  id: 'lab-run-1', template_id: 'lab-x', status: 'planned', collection_id: 'm', collection_title: 'Collection', topic_title: 'Topic',
  purpose: 'Does X help?', purpose_html: 'Does X help?', relation: 'After r0', relation_html: 'After r0', result: 'n/a', result_html: 'n/a',
  analysis: '', analysis_html: '', updated_at: '2026-01-01T00:00:00Z',
  metadata: {'lab.operator': 'ann', 'lab.success': {k: 14, n: 20}, other: 1, wandb_url: 'https://example.test/e/p/r'}, docs: [],
};
const pageFor = (extra = {}) => new TemplatePage({arg: RUN.id, ws: null, signal: new AbortController().signal, params: new URLSearchParams(), ...extra});
const open = async (run = RUN, extra = {}) => {
  reset({'/api/run-templates': PAYLOAD, [`/api/runs/${run.id}`]: run, '/api/runs/lab-run-1/wandb': {available: false}});
  const page = pageFor(extra);
  await page.start();
  await settle();
  return page;
};

{
  const page = await open();
  const node = page.node;
  assert.equal(page.titleText, 'lab-run-1');
  // the sections of the template, in its order; `relation` is hidden, `ghost` fails its `when`
  assert.deepEqual(sectionIds(node), ['purpose', 'result', 'kv', 'mystery', 'boom', 'live', 'metadata', 'analysis', 'docs']);
  const body = node.byClass('run-sections')[0];
  assert.deepEqual(body.children.map((e) => e.byClass('section-body')[0].getAttribute('data-section')), ['purpose', 'result', 'kv', 'mystery', 'boom', 'live', 'metadata', 'analysis'], 'region main is inside .run-sections');
  assert.equal(body.parentNode.byClass('run-sections').length, 1);
  // a main section: <section class="markdown"> + <h2> + <div class="section-body">
  const purpose = body.children[0];
  assert.equal(purpose.tagName, 'SECTION');
  assert.equal(purpose.getAttribute('class'), 'markdown');
  assert.equal(purpose.children[0].tagName, 'H2');
  assert.equal(text(purpose.children[0]), 'Question', 'template `labels` relabel a base-field section');
  assert.equal(purpose.children[0].hasAttribute('data-i18n'), false, 'an inline label has no catalog key (bound instead)');
  assert.equal(purpose.children[1].getAttribute('class'), 'section-body');
  assert.match(text(purpose.children[1]), /Does X help\?/, 'the text component drew the run field');
  // `title: null` -> no heading; a `@key` title is a data-i18n heading
  assert.equal(body.children[1].children.length, 1);
  const analysisH2 = bySection(node, 'analysis').parentNode.children[0];
  assert.equal(analysisH2.getAttribute('data-i18n'), 'runs.run.analysis');
  // dom_id, inline label, the kv component with a typed value
  const kv = bySection(node, 'kv').parentNode;
  assert.equal(kv.getAttribute('id'), 'lab-panel');
  assert.equal(text(kv.children[0]), 'Lab data');
  assert.match(text(kv), /ann/);
  assert.match(text(kv), /14\/20/);
  assert.match(text(kv), /48\.1–85\.5%/, 'the CI is drawn (its label comes from the catalog)');
  // an unknown component and a throwing one each cost only their own section
  assert.match(text(bySection(node, 'mystery')), /Component "acme\.unknown" is not available\./);
  assert.match(text(bySection(node, 'boom')), /Component "tt-boom" failed: kaboom/);
  assert.equal(bySection(node, 'boom').byClass('run-unavailable')[0].getAttribute('data-state'), 'error');
  assert.match(text(bySection(node, 'metadata')), /lab\.operator/);
  assert.ok(!text(bySection(node, 'metadata')).includes('wandb_url'), 'only_prefixes reaches the component');
  // the live section mounted (writable workspace) and its host carries no dom_id
  assert.ok(bySection(node, 'live'));
  // region after: heading + body directly after .run-sections, not inside a <section>
  const docs = bySection(node, 'docs');
  assert.equal(docs.parentNode, body.parentNode);
  const after = body.parentNode.children;
  const at = after.indexOf(docs);
  assert.equal(after[at - 1].tagName, 'H2');
  assert.equal(after[at - 1].getAttribute('data-i18n'), 'runs.run.relatedDocs');
  assert.ok(after.indexOf(body) < at);
  // hero: status badge with the template's tone + label, then collection / topic
  const hero = node.byClass('hero')[0];
  const badge = hero.byClass('badge')[0];
  assert.equal(badge.getAttribute('data-run-status'), 'planned');
  assert.equal(badge.getAttribute('data-tone'), 'neutral');
  assert.equal(text(badge), 'planned');
  // an edit button exists in a writable workspace (editable base text fields)
  assert.ok(node.query((e) => e.getAttribute('data-action') === 'edit')[0]);
  assert.equal(page.mounted.length, 9, 'every visible section has a handle');
  assert.equal(exact('/api/runs/lab-run-1'), 1, 'the run is fetched once');
  page.destroy();
  assert.equal(page.mounted.length, 0);
}

// ---- a read-only (linked) workspace ----------------------------------------------------------------------------------------
{
  reset({'/api/run-templates': PAYLOAD, '/api/runs/lab-run-1': {...RUN, readonly: true, workspace_key: 'w1'}});
  const page = pageFor({ws: 'w1'});
  await page.start();
  await settle();
  assert.ok(!sectionIds(page.node).includes('live'), 'a live (metrics) section is not drawn at all');
  assert.ok(sectionIds(page.node).includes('kv'));
  assert.equal(page.node.query((e) => e.getAttribute('data-action') === 'edit').length, 0, 'no edit button');
  assert.equal(page.node.byClass('readonly-note').length, 1);
  assert.ok(calls.some((c) => c.path === '/api/run-templates?ws=w1'), 'templates are read from the linked workspace');
  assert.ok(calls.some((c) => c.path === '/api/runs/lab-run-1?ws=w1'));
  assert.ok(!calls.some((c) => c.path.includes('/wandb')), 'and nothing live is fetched');
  page.destroy();
}

// ---- ml-rl through TemplatePage matches the section order of today's page --------------------------------------------------------
{
  const run = {...RUN, template_id: 'ml-rl', id: 'lab-run-1', status: 'finished', metadata: {seed: 1, algo: 'sac', wandb_url: 'https://example.test/e/p/r', tensorboard_dir: '/data/tb'}};
  const page = await open(run);
  assert.deepEqual(sectionIds(page.node), ['purpose', 'relation', 'result', 'metadata', 'wandb', 'tensorboard', 'analysis', 'docs']);
  assert.ok(page.node.query((e) => e.getAttribute('id') === 'wandb-panel')[0], 'the metrics host keeps today\'s panel id');
  assert.ok(page.node.query((e) => e.getAttribute('id') === 'tensorboard-panel')[0]);
  assert.ok(page.node.query((e) => e.getAttribute('id') === 'wandbFetch')[0], 'and the component its element ids');
  const badge = page.node.byClass('hero')[0].byClass('badge')[0];
  assert.equal(badge.getAttribute('data-tone'), null, 'ml-rl declares no statuses: the legacy badge');
  page.destroy();
  // without a URL/dir the panels are not drawn
  const bare = await open({...run, metadata: {seed: 1}});
  assert.deepEqual(sectionIds(bare.node), ['purpose', 'relation', 'result', 'metadata', 'analysis', 'docs']);
  bare.destroy();
}

// ---- an unknown template renders as the default, with a notice -------------------------------------------------------------
{
  const page = await open({...RUN, template_id: 'gone-t'});
  assert.deepEqual(sectionIds(page.node), ['purpose', 'relation', 'result', 'metadata', 'wandb', 'analysis', 'docs'].filter((id) => id !== 'tensorboard'));
  assert.match(text(page.node.byClass('template-note')[0]), /Template (?:"|&quot;)gone-t(?:"|&quot;) was not found; showing the default\./);
  assert.ok(count('/api/run-templates') >= 2, 'a template the list did not know is asked for once more');
  page.destroy();
  // the server says so itself (`template_error`)
  const served = await open({...RUN, template_id: 'ml-rl', template_error: {requested: 'broken-t', message: 'bad key'}});
  assert.match(text(served.node.byClass('template-note')[0]), /broken-t/);
  served.destroy();
}

// ---- edit: the editable sections, rows, dirty guard, save, 409 ------------------------------------------------------------------
{
  const page = await open();
  page.beginEdit();
  await settle();
  const form = page.node.byTag('form')[0];
  assert.ok(form);
  const names = form.byTag('textarea').map((a) => a.getAttribute('name'));
  assert.deepEqual(names, ['purpose', 'result', 'analysis'], 'editable sections in order; `relation` is hidden by the template');
  assert.deepEqual(form.byTag('textarea').map((a) => a.getAttribute('rows')), ['4', '3', '12']);
  assert.equal(text(form.byTag('label')[0]), 'Question');
  assert.equal(form.byTag('label')[1].getAttribute('data-i18n'), 'runs.run.result', 'a section without a title labels its field with the base-field key');
  assert.equal(form.query((e) => e.getAttribute('name') === 'expected_updated_at')[0].getAttribute('value'), RUN.updated_at);
  assert.equal(form.byClass('conflict-banner')[0].hasAttribute('hidden'), true);
  assert.equal(page.isEditing(), true);
  assert.equal(page.isDirty(), false);
  page.form.result.value = 'changed';
  assert.equal(page.isDirty(), true);
  assert.match(page.draftText(), /^## purpose\nDoes X help\?\n\n## result\nchanged\n\n## analysis\n/);

  // save: only the editable fields are sent, and the run keeps its template afterwards
  routes['/api/runs/lab-run-1'] = (path, init) => (init.method === 'PATCH' ? {...RUN, result: 'changed', result_html: 'changed', updated_at: '2026-01-02T00:00:00Z'} : RUN);
  calls.length = 0;
  await page.save();
  await settle();
  const patch = calls.find((c) => c.method === 'PATCH');
  assert.deepEqual(JSON.parse(patch.body), {expected_updated_at: RUN.updated_at, purpose: 'Does X help?', result: 'changed', analysis: ''});
  assert.equal(page.isEditing(), false);
  assert.ok(bySection(page.node, 'kv'), 'drawn again as a lab-x run although the PATCH response named no template');
  assert.match(text(bySection(page.node, 'result')), /changed/);

  // 409: the form and the draft stay, the banner shows
  page.beginEdit();
  await settle();
  page.form.purpose.value = 'my draft';
  routes['/api/runs/lab-run-1'] = () => asStatus(409, {detail: 'Record changed since it was loaded. Refresh before saving.'});
  await page.save();
  assert.equal(page.node.byClass('conflict-banner')[0].hidden, false);
  assert.equal(page.form.purpose.value, 'my draft');
  assert.equal(page.isEditing(), true);
  assert.ok(page.node.byClass('edit-status')[0].className.includes('error'));
  // Copy draft goes through ui.js copyText; its label says whether it copied.
  const {copyMessage} = await import('/research/ui.js');
  const copyDraft = page.node.query((n) => n.getAttribute?.('data-action') === 'copy-draft')[0];
  const drafts = [];
  navigator.clipboard.writeText = async (text) => { drafts.push(text); };
  copyDraft.dispatch('click');
  await settle();
  assert.deepEqual(drafts, [page.draftText()]);
  assert.match(drafts[0], /## purpose\nmy draft/);
  assert.equal(copyDraft.byTag('span')[0].textContent, copyMessage('copied'));
  navigator.clipboard.writeText = async () => {};
  page.destroy();
}

// ---- the route picks the page ----------------------------------------------------------------------------------------------------------------
{
  const route = async (id, run, ws = null) => {
    reset({'/api/run-templates': PAYLOAD, [`/api/runs/${id}`]: run});
    const parts = ws ? ['w', ws, 'run', id] : ['run', id];
    const view = await runsPage({parts, params: new URLSearchParams(), signal: new AbortController().signal});
    await settle();
    return view;
  };
  let view = await route('lab-run-1', RUN);
  assert.ok(view.page instanceof TemplatePage, 'a non-ml-rl template is drawn by TemplatePage');
  assert.equal(exact('/api/runs/lab-run-1'), 1, 'the route and the page share one fetch');
  view.dispose();
  view = await route('lab-run-1', {...RUN, template_id: 'ml-rl'});
  assert.ok(view.page instanceof TemplatePage, 'ml-rl is drawn by TemplatePage too');
  assert.equal(exact('/api/runs/lab-run-1'), 1);
  view.dispose();
  const {template_id, ...untagged} = RUN;
  view = await route('lab-run-1', untagged);
  assert.ok(view.page instanceof TemplatePage, 'a server that tags nothing gets TemplatePage with ml-rl');
  view.dispose();
  // a missing run is the page error of today, not a crash of the router
  reset();
  await assert.rejects(runsPage({parts: ['run', 'nope'], params: new URLSearchParams(), signal: new AbortController().signal}));
}

console.log('ok');
