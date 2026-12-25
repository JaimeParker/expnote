// Runs-in-the-shell modules: bootstrap flags, routes, chart theming, benchmark widths,
// trusted local images and the EditableDocPage edit/409/save contract.
// usage: RESEARCH_STATIC=<static dir> node --import ./register.mjs runs_modules.mjs
import assert from 'node:assert/strict';
import {Element_, Text_, installDom} from './dom_shim.mjs';
const dom = installDom();
const settle = async (n = 3) => { for (let i = 0; i < n; i++) await new Promise(r => setTimeout(r, 0)); };
Object.defineProperty(Element_.prototype, 'parentElement', {configurable: true, get() { return this.parentNode; }});
Object.defineProperty(Text_.prototype, 'parentElement', {configurable: true, get() { return this.parentNode; }});
function matchesPart(el, part) {
  if (part === '.math[data-display]') return (el.getAttribute('class') || '').split(/\s+/).includes('math') && el.hasAttribute('data-display');
  if (part.startsWith('.')) return (el.getAttribute('class') || '').split(/\s+/).includes(part.slice(1));
  if (part.startsWith('#')) return el.getAttribute('id') === part.slice(1);
  if (part.startsWith('[')) { const inner = part.slice(1, -1), eq = inner.indexOf('='); return eq === -1 ? el.hasAttribute(inner) : el.getAttribute(inner.slice(0, eq)) === inner.slice(eq + 1).replace(/^"|"$/g, ''); }
  return el.tagName.toLowerCase() === part.toLowerCase();
}
Element_.prototype.matches = function (selector) { return selector.split(',').some(p => matchesPart(this, p.trim())); };
Element_.prototype.closest = function (selector) { for (let n = this; n; n = n.parentElement) if (n.matches?.(selector)) return n; return null; };
Element_.prototype.querySelectorAll = function (selector) { return this.query(el => selector.split(',').some(p => matchesPart(el, p.trim()))); };
Element_.prototype.scrollIntoView = function () { this.scrolledIntoView = true; };
Object.defineProperty(Element_.prototype, 'innerHTML', {configurable: true, set(html) { this.replaceChildren(); const stack = [this]; for (const part of html.match(/<[^>]+>|[^<]+/g) || []) { const parent = stack.at(-1); if (part.startsWith('</')) stack.pop(); else if (part.startsWith('<')) { const [, tag] = part.match(/^<(\w+)/); const el = document.createElement(tag); for (const [, name, value] of part.matchAll(/([\w-]+)="([^"]*)"/g)) el.setAttribute(name, value); parent.append(el); if (!/\/>$/.test(part)) stack.push(el); } else parent.append(document.createTextNode(part)); } }, get() { return this.raw ?? ''; }});
const ioInstances = [];
globalThis.IntersectionObserver = class { constructor(cb) { this.callback = cb; this.targets = new Set(); this.disconnected = false; ioInstances.push(this); } observe(t) { this.targets.add(t); } disconnect() { this.disconnected = true; this.targets.clear(); } };
globalThis.MutationObserver = class { observe() {} disconnect() { this.disconnected = true; } };
globalThis.getComputedStyle = () => ({display: 'block', visibility: 'visible', userSelect: 'auto', overflow: 'visible', overflowX: 'visible', overflowY: 'visible'});
globalThis.innerWidth = 1200; globalThis.innerHeight = 800;
document.compatMode = 'CSS1Compat';
const {DocPage, VersionedDocPage, AnnotatableDocPage, makeWrite, resolveAnnotationRow, awaitMathWithTimeout, hasUnsentInput, unsentHolder, captureDetailsState, applyDetailsState} = await import('/research/doc-page.js');
const {captureScrollAnchor, restoreScrollAnchor, fingerprintOf} = await import('/research/scroll-restore.js');
const i18nApi = await import('/research/i18n-research.js');
const {diffView} = await import('/research/diff-view.js');
// ---- lifecycle: stale load discarded, one prose mount, observer cleanup --

const {EditableDocPage} = await import('/research/editable-doc-page.js');
const {RUNS_KINDS, readBootstrap, rootIsRuns} = await import('/research/bootstrap.js');
const {runsRoute} = await import('/research/runs/index.js');
const {linkUpdatesNote} = await import('/research/runs/doc-page.js');
const {layoutFor, themeLayout, colorForRun} = await import('/research/runs/charts.js');
const {widthRules} = await import('/research/runs/benchmark-page.js');
const {isTrustedLocalImage} = await import('/research/ui.js');

// ---- bootstrap: legacy defaults without the meta; flags from the injected JSON -------------
{
  const none = readBootstrap({querySelector: () => null});
  assert.deepEqual([none.hasWorkspace, none.hasResearch, none.entryContext, none.declared], [false, true, 'research', false]);
  assert.equal(rootIsRuns(none), false);
  const meta = json => ({querySelector: () => ({getAttribute: () => json})});
  const root = readBootstrap(meta(JSON.stringify({hasWorkspace: true, hasResearch: true, entryContext: 'root'})));
  assert.equal(root.declared, true);
  assert.equal(rootIsRuns(root), true, '`/` with a workspace opens the Runs overview');
  const research = readBootstrap(meta(JSON.stringify({hasWorkspace: true, hasResearch: true, entryContext: 'research'})));
  assert.equal(rootIsRuns(research), false, '`/research/` keeps the Research project index');
  const runsOnly = readBootstrap(meta(JSON.stringify({hasWorkspace: true, hasResearch: false, entryContext: 'research'})));
  assert.equal(rootIsRuns(runsOnly), true, 'no research: the shell is the Runs app');
  assert.equal(rootIsRuns(readBootstrap(meta(JSON.stringify({hasWorkspace: false, hasResearch: true, entryContext: 'root'})))), false);
  assert.equal(readBootstrap(meta('{broken')).declared, false, 'a corrupt meta falls back to legacy');
  for (const kind of ['run', 'doc', 'benchmark', 'collection', 'topic', 'runs', 'docs', 'benchmarks', 'collections', 'w']) assert.ok(RUNS_KINDS.has(kind), kind);
  assert.equal(RUNS_KINDS.has('plan'), false);
}

// ---- runs routes ------------------------------------------------------------------------
{
  assert.deepEqual(runsRoute(['run', 'run-a']), {kind: 'run', ws: null, arg: 'run-a'});
  assert.deepEqual(runsRoute(['benchmark', 'bm-1']), {kind: 'benchmark', ws: null, arg: 'bm-1'});
  assert.deepEqual(runsRoute(['w', 'w1234567890', 'doc', 'doc-a']), {kind: 'doc', ws: 'w1234567890', arg: 'doc-a'});
  assert.equal(runsRoute(['w', 'w1234567890', 'benchmark', 'x']), null, 'only run/doc open in a linked workspace');
  assert.equal(runsRoute(['plan', 'x']), null);
  assert.equal(runsRoute(['w', 'only-ws']), null);
}

// ---- charts: the default look is byte-identical; a theme merges; user templates stay under explicit values
{
  const rec = {mode: 'metric', layout: {title: 'loss', paper_bgcolor: '#fff'}};
  assert.equal(themeLayout({isDefault: true, bg: '#fff'}), null);
  assert.equal(layoutFor(rec, {isDefault: true, bg: '#fff'}), rec.layout, 'cockpit default untouched');
  const palette = {isDefault: false, bg: '#101010', panel: '#181818', ink: '#eee', rule: '#333', accent: '#0af', lanes: ['#f50']};
  const themed = layoutFor(rec, palette);
  assert.equal(themed.paper_bgcolor, '#181818');
  assert.equal(themed.title, 'loss');
  assert.equal(themed.colorway[0], '#0af');
  const user = {mode: 'user', layout: {title: 'mine', template: {layout: {font: {color: 'red'}}}}};
  const merged = layoutFor(user, palette);
  assert.equal(merged.title, 'mine');
  assert.equal(merged.template.layout.font.color, 'red', 'the user template wins over the theme');
  assert.equal(merged.template.layout.paper_bgcolor, '#181818', 'the theme fills what the template leaves out');
  const namedTemplate = {mode: 'user', layout: {title: 'named', template: 'plotly_white'}};
  assert.equal(layoutFor(namedTemplate, palette), namedTemplate.layout, 'named string templates are not spread');
  assert.equal(colorForRun('r1', {isDefault: true}), colorForRun('r1', {isDefault: true}));
}

// ---- benchmark widths: rules per <col>, keyed by table ---------------------------------------
{
  const css = widthRules('bm1', [{id: 'a'}, {id: 'b'}], {task: 300, algo: {a: 200}});
  assert.match(css, /^table\[data-bm-key="bm1"\] \{ width: 620px; \}/);
  assert.match(css, /col\[data-col-idx="0"\] \{ width: 300px; \}/);
  assert.match(css, /col\[data-col-idx="1"\] \{ width: 200px; \}/);
  assert.match(css, /col\[data-col-idx="2"\] \{ width: 120px; \}/);
  assert.doesNotMatch(css, /style=/);
}

// ---- trusted local images ---------------------------------------------------------------------
{
  assert.equal(isTrustedLocalImage('/api/docs/doc-a/assets/fig.png'), true);
  assert.equal(isTrustedLocalImage('/api/research/projects/p/assets/fig.png'), true);
  assert.equal(isTrustedLocalImage('https://evil.example/x.png'), false);
  assert.equal(isTrustedLocalImage('/other/x.png'), false);
  assert.equal(isTrustedLocalImage(''), false);
}

// ---- EditableDocPage: edit, dirty, 409 keeps the draft, save leaves edit mode without a refetch -------
{
  let fetches = 0;
  let saveImpl = async () => { throw new Error('unset'); };
  class Rec extends EditableDocPage {
    async fetch() { fetches += 1; return {title: 'Rec', html: '<h2>Sec</h2><p>body one</p>', updated_at: 'u1', purpose: 'old'}; }
    editFields() { return [{name: 'purpose', labelKey: 'runs.actions.save', kind: 'textarea'}]; }
    save(payload) { return saveImpl(payload); }
  }
  const page = new Rec({project: 'test', params: new URLSearchParams()});
  document.body.append(page.node);
  await page.load();
  assert.equal(page.isEditing(), false);
  assert.equal(page.isDirty(), false);
  await page.beginEdit();
  assert.equal(page.isEditing(), true);
  const form = page.node.byClass('edit-form')[0];
  assert.ok(form, 'the edit form replaces the reader');
  const area = form.byTag('textarea')[0];
  assert.equal(area.value, 'old');
  assert.equal(page.isDirty(), false);
  area.value = 'new draft';
  assert.equal(page.isDirty(), true);

  // 409: no redraw, the draft stays, the banner opens.
  saveImpl = async () => { const e = new Error('Record changed'); e.status = 409; throw e; };
  await page._submit(page.env, {status: document.createElement('span'), banner: page.node.byClass('conflict-banner')[0]});
  assert.equal(page.isEditing(), true);
  assert.equal(page.node.byTag('textarea')[0].value, 'new draft', 'the draft survives a conflict');
  assert.equal(page.node.byClass('conflict-banner')[0].hasAttribute('hidden'), false);

  // success: leaves edit mode, draws the PATCH response, no extra fetch.
  const before = fetches;
  let sent = null;
  saveImpl = async payload => { sent = payload; return {title: 'Rec', html: '<h2>Sec</h2><p>saved body</p>', updated_at: 'u2', purpose: 'new draft'}; };
  await page._submit(page.env, {status: document.createElement('span'), banner: page.node.byClass('conflict-banner')[0]});
  assert.equal(sent.expected_updated_at, 'u1');
  assert.equal(sent.purpose, 'new draft');
  assert.equal(page.isEditing(), false);
  assert.equal(fetches, before, 'the save response is drawn without a second request');
  assert.match(page.node.textContent, /saved body/);
  assert.equal(page.node.byClass('edit-form').length, 0);

  // cancel with a dirty form asks first.
  await page.beginEdit();
  page.node.byTag('textarea')[0].value = 'dirty';
  let asked = 0; window.confirm = () => { asked += 1; return false; };
  assert.equal(await page.cancelEdit(), false);
  assert.equal(asked, 1);
  assert.equal(page.isEditing(), true);
  window.confirm = () => true;
  assert.equal(await page.cancelEdit(), true);
  assert.equal(page.isEditing(), false);
  page.destroy();
}
// ---- linked-workspace docs: charts follow the record's workspace, no Refresh when read-only --------
{
  const {SqliteDocPage} = await import('/research/runs/doc-page.js');
  const {renderDocChartPayload} = await import('/research/runs/charts.js');
  document.contains = () => true;
  const urls = [];
  const realFetch = globalThis.fetch;
  const baseQuery = Element_.prototype.querySelectorAll;
  Element_.prototype.querySelectorAll = function (selector) {
    return selector === '.doc-chart[data-chart-id]' ? this.byClass('doc-chart').filter(e => e.hasAttribute('data-chart-id')) : baseQuery.call(this, selector);
  };
  globalThis.fetch = async (url) => { urls.push(String(url)); return {ok: true, json: async () => ({available: false, id: 'c1', reason: 'read_only_not_rendered', message: 'not rendered yet'})}; };
  const content = document.createElement('div');
  const chart = document.createElement('div');
  chart.setAttribute('class', 'doc-chart'); chart.setAttribute('data-chart-id', 'c1');
  content.append(chart); document.body.append(content);
  // `#/doc/<id>` (no ws in the route) that the server found in a linked workspace.
  const page = Object.create(SqliteDocPage.prototype);
  page.ws = null; page.destroyed = false; page.node = document.createElement('div');
  await page.afterMount({id: 'far-doc', readonly: true, workspace_key: 'w1234567890'}, content);
  await settle(5);
  assert.deepEqual(urls, ['/api/docs/far-doc/charts/c1?ws=w1234567890'], 'charts of a linked doc ask its workspace');
  assert.match(chart.textContent, /read_only_not_rendered: not rendered yet/, 'the server answer is shown');
  // a route with an explicit ws keeps it; a current-workspace doc sends none
  urls.length = 0;
  page.ws = 'w0000000001';
  await page.afterMount({id: 'far-doc', readonly: true, workspace_key: 'w1234567890'}, content); await settle(5);
  assert.deepEqual(urls, ['/api/docs/far-doc/charts/c1?ws=w0000000001']);
  urls.length = 0; page.ws = null;
  await page.afterMount({id: 'doc-a'}, content); await settle(5);
  assert.deepEqual(urls, ['/api/docs/doc-a/charts/c1']);
  globalThis.fetch = realFetch;
  Element_.prototype.querySelectorAll = baseQuery;

  const python = {available: true, id: 'c1', type: 'python', title: 'C', png_url: '/api/docs/far-doc/assets/c.png?ws=w1'};
  const refreshOf = (node) => node.byTag('button').filter(b => b.getAttribute('data-action') === 'refresh-chart');
  const own = document.createElement('div'); own.setAttribute('data-chart-id', 'c1'); document.body.append(own);
  await renderDocChartPayload('doc-a', own, python, null);
  assert.equal(refreshOf(own).length, 1, 'a current-workspace python chart can be refreshed');
  const linked = document.createElement('div'); linked.setAttribute('data-chart-id', 'c1'); document.body.append(linked);
  await renderDocChartPayload('far-doc', linked, python, 'w1234567890');
  assert.equal(refreshOf(linked).length, 0, 'a read-only (linked) chart has no Refresh button');
}
// ---- links card: outgoing links and backlinks of a workspace doc (schema 8 doc_links) -------------------
{
  const {docLinksCard} = await import('/research/runs/doc-page.js');
  assert.equal(docLinksCard({links: [], backlinks: []}), '', 'no links, no card');
  assert.equal(docLinksCard({}), '');
  const env = {
    id: 'd1', readonly: false,
    links: [
      {raw: 'd2', target_raw: 'd2', target_kind: 'doc', target_id: 'd2', target_title: 'Beta <b>', section: '', label: '', line_no: 3, resolution: 'ok'},
      {raw: 'Beta#Part|shown', target_raw: 'Beta', target_kind: 'doc', target_id: 'd2', target_title: 'Beta', section: 'Part', label: 'shown', line_no: 4, resolution: 'title'},
      {raw: 'Dup', target_raw: 'Dup', target_kind: null, target_id: null, section: '', label: '', line_no: 5, resolution: 'ambiguous', candidates: [{id: 'd4', title: 'Dup'}, {id: 'd5', title: 'dup'}]},
      {raw: 'Gone', target_raw: 'Gone', target_kind: null, target_id: null, section: '', label: '', line_no: 6, resolution: 'missing'},
      {raw: 'b1', target_raw: 'b1', target_kind: 'benchmark', target_id: 'b1', target_title: 'Bench', section: '', label: '', line_no: 7, resolution: 'ok'},
    ],
    backlinks: [{src_doc_id: 'd9', title: 'Zed <i>', line_no: 2, raw: 'Alpha', section: 'Sec', label: ''}],
  };
  const html = docLinksCard(env);
  assert.match(html, /<section class="doc-links card">/);
  assert.match(html, /data-i18n="runs\.doc\.links\.title"/);
  assert.match(html, /data-links="outgoing"/);
  assert.match(html, /data-links="incoming"/);
  // resolved links, by id and by title, are navigation buttons wired through `[data-nav]`
  assert.equal((html.match(/data-nav="#\/doc\/d2"/g) || []).length, 2);
  assert.match(html, /data-nav="#\/doc\/d9"/, 'a backlink opens the source doc');
  assert.match(html, /data-nav="#\/benchmark\/b1"/);
  // an ambiguous link is never a link itself: it lists its candidates
  assert.match(html, /<span class="wl ambiguous"[^>]*>Dup<\/span>/);
  assert.match(html, /data-nav="#\/doc\/d4"/);
  assert.match(html, /data-nav="#\/doc\/d5"/);
  assert.doesNotMatch(html, /data-nav="#\/doc\/Dup"/);
  // a missing one is plain text
  assert.match(html, /<span class="wl missing"[^>]*>Gone<\/span>/);
  assert.doesNotMatch(html, /data-nav="[^"]*Gone/);
  // everything is escaped; nothing inline
  assert.doesNotMatch(html, /<b>|<i>/);
  assert.match(html, /Beta &lt;b&gt;/);
  assert.doesNotMatch(html, /style=|onclick=|onerror=/);
  // a thing of the research project opens its own page, named by the server
  const research = docLinksCard({links: [
    {raw: 'PLAN-001', target_raw: 'PLAN-001', target_kind: 'plan', target_id: 'PLAN-001', target_title: 'A <i>plan</i>', href: '/research/#/p/ppo/plan/PLAN-001', section: '', label: '', line_no: 2, resolution: 'ok'},
    {raw: 'x', target_raw: 'x', target_kind: 'plan', target_id: 'X-1', href: '//evil.test/x', section: '', label: '', line_no: 3, resolution: 'ok'},
  ], backlinks: []});
  assert.match(research, /<a class="wl typed plan" data-ref="PLAN-001" href="\/research\/#\/p\/ppo\/plan\/PLAN-001">A &lt;i&gt;plan&lt;\/i&gt;<\/a>/);
  assert.doesNotMatch(research, /evil\.test/, 'a protocol-relative href is never emitted');
  assert.doesNotMatch(research, /data-nav="[^"]*PLAN-001/);
  // a linked (read-only) workspace keeps its key and has no route for benchmarks
  const linked = docLinksCard({...env, readonly: true, workspace_key: 'w123'});
  assert.match(linked, /data-nav="#\/w\/w123\/doc\/d2"/);
  assert.match(linked, /data-nav="#\/w\/w123\/doc\/d9"/);
  assert.doesNotMatch(linked, /data-nav="[^"]*benchmark/);
}
// ---- saving: the form is locked while the PATCH is in flight, one save at a time, the 409 banner is live
{
  let saveCalls = 0;
  let pending = null;
  class Slow extends EditableDocPage {
    async fetch() { return {title: 'Rec', html: '<h2>Sec</h2><p>body</p>', updated_at: 'u1', purpose: 'old'}; }
    editFields() { return [{name: 'purpose', labelKey: 'runs.actions.save', kind: 'textarea'}]; }
    save() { saveCalls += 1; return new Promise((resolve, reject) => { pending = {resolve, reject}; }); }
  }
  const page = new Slow({project: 'test', params: new URLSearchParams()});
  document.body.append(page.node);
  await page.load();
  await page.beginEdit();
  const area = () => page.node.byTag('textarea')[0];
  const submit = () => page.node.byTag('button').find(b => b.getAttribute('type') === 'submit');
  area().value = 'draft';
  const first = page._submit(page.env);
  assert.equal(area().disabled, true, 'the fields cannot be typed in while saving');
  assert.equal(submit().disabled, true, 'Save is disabled while saving');
  await page._submit(page.env);
  assert.equal(saveCalls, 1, 'a second save is not sent while one is in flight');
  // the form is re-rendered during the flight (language switch): still locked
  await page._renderEdit(page.env);
  assert.equal(area().disabled, true);
  assert.equal(submit().disabled, true);
  // 409: the banner on the page (not the one of the form that was replaced) opens, the form unlocks
  pending.reject(Object.assign(new Error('Record changed'), {status: 409}));
  await first;
  const banner = page.node.byClass('conflict-banner')[0];
  assert.equal(banner.hasAttribute('hidden'), false, 'the conflict banner is shown on the page');
  assert.equal(area().disabled, false);
  assert.equal(submit().disabled, false);
  // and a later save goes out again
  const again = page._submit(page.env);
  assert.equal(saveCalls, 2);
  pending.resolve({title: 'Rec', html: '<p>saved</p>', updated_at: 'u2', purpose: 'draft'});
  await again;
  assert.equal(page.isEditing(), false);
  page.destroy();
}

{
  const {TemplatePage} = await import('/research/runs/template-page.js');
  const names = ['expected_updated_at', 'purpose', 'relation', 'result', 'analysis'];
  const run = Object.create(TemplatePage.prototype);
  run.fields = {purpose: {}, relation: {}, result: {}, analysis: {}};
  run.node = document.createElement('div');
  const status = document.createElement('span'); status.setAttribute('id', 'runEditStatus');
  const button = document.createElement('button'); button.setAttribute('type', 'submit');
  const banner = document.createElement('div'); banner.setAttribute('class', 'conflict-banner'); banner.hidden = true;
  run.formNode = document.createElement('form');
  run.formNode.append(banner, button);
  run.node.append(status, run.formNode);
  run.form = Object.fromEntries(names.map(name => [name, {value: name === 'expected_updated_at' ? 'u1' : 'text', disabled: false}]));
  run.env = {id: 'run-a'};
  run._editing = true;
  let calls = 0; let pending = null;
  const realFetch = globalThis.fetch;
  globalThis.fetch = async () => { calls += 1; return new Promise((resolve) => { pending = resolve; }); };
  const first = run.save();
  assert.equal(run.form.purpose.disabled, true, 'the run fields are locked while saving');
  assert.equal(button.disabled, true, 'Save is disabled while saving');
  await run.save();
  assert.equal(calls, 1, 'a second save is not sent while one is in flight');
  pending({ok: false, status: 409, text: async () => JSON.stringify({detail: 'Record changed since it was loaded'})});
  await first;
  globalThis.fetch = realFetch;
  assert.equal(run.form.purpose.disabled, false);
  assert.equal(button.disabled, false);
  assert.equal(run._saving, false);
}
// ---- the note after a retitle that rewrote links ------------------------------------------------
{
  const tr = (key, params) => `${key}:${JSON.stringify(params)}`;
  assert.equal(linkUpdatesNote(undefined, tr), '');
  assert.equal(linkUpdatesNote({links: 0, documents: 0, unresolved: []}, tr), '');
  assert.equal(
    linkUpdatesNote({links: 3, documents: 2, unresolved: []}, tr),
    'runs.doc.linksUpdated:{"count":3,"documents":"runs.doc.nDocuments:{\\"count\\":2}"}',
  );
  assert.match(linkUpdatesNote({links: 0, documents: 0, unresolved: [{}]}, tr), /^runs\.doc\.linksUnresolved:\{"count":1\}$/);
}
console.log('ok');
