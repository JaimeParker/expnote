// DocPage shared layer (Track T5): load lifecycle, outline, version
// selector, ?ann= resolution, Overview adapter end-to-end, diff cache.
// usage: RESEARCH_STATIC=<static dir> node --import ./register.mjs doc_page.mjs
import assert from 'node:assert/strict';
import {Element_, Text_, installDom} from './dom_shim.mjs';
const dom = installDom();
const settle = async (n = 3) => { for (let i = 0; i < n; i++) await new Promise(r => setTimeout(r, 0)); };
Object.defineProperty(Element_.prototype, 'parentElement', {configurable: true, get() { return this.parent; }});
Object.defineProperty(Text_.prototype, 'parentElement', {configurable: true, get() { return this.parent; }});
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
const {DocPage, VersionedDocPage, AnnotatableDocPage, makeWrite, resolveAnnotationRow} = await import('/research/doc-page.js');
const {diffView} = await import('/research/diff-view.js');
// ---- lifecycle: stale load discarded, one prose mount, observer cleanup --
{
  const resolvers = [];
  class SlowPage extends DocPage {
    fetch() { return new Promise(r => resolvers.push(r)); }
  }
  const page = new SlowPage({project: 'test', params: new URLSearchParams()});
  document.body.append(page.node);
  const first = page.load();
  const second = page.load();
  resolvers[1]({title: 'Second', html: '<h2 id="doc-h-1">First</h2><p>second body</p><h2>Third</h2>'});
  await second;
  assert.equal(page.node.byClass('prose').length, 1, 'exactly one prose mount per load');
  assert.match(page.node.textContent, /second body/);
  const ioAfterSecond = ioInstances.at(-1);
  assert.equal(ioAfterSecond.disconnected, false);
  resolvers[0]({title: 'First(stale)', html: '<p>stale body</p>'});
  await first;
  assert.doesNotMatch(page.node.textContent, /stale body/, 'stale load discarded by generation token');
  assert.equal(page.node.byClass('prose').length, 1);
  // Outline ids: server id kept, generated ids unique and collision-free.
  const headings = page.node.byClass('prose')[0].querySelectorAll('h2');
  assert.deepEqual(headings.map(h => h.id), ['doc-h-1', 'doc-h-2']);
  assert.equal(new Set(headings.map(h => h.id)).size, headings.length);
  assert.equal(page.node.byClass('outline-side')[0].byTag('a').length, 2);
  // Reload disconnects the previous scroll-spy observer; destroy the last.
  const third = page.load();
  resolvers[2]({title: 'Third', html: '<h2>Only</h2><p>third body</p>'});
  await third;
  assert.equal(ioAfterSecond.disconnected, true, 'previous observer cleaned on reload');
  const ioLast = ioInstances.at(-1);
  page.destroy();
  assert.equal(ioLast.disconnected, true, 'observer cleaned on destroy');
  console.log('lifecycle: stale load discarded, single prose mount, outline ids + observer cleanup passed');
}
// ---- AnnotatableDocPage with an Overview-style subclass --------------------
const annRows = [
  {id: 'ANN-0171', label: 'ANN-1', address: 'DOC-0042/ANN-1', legacyId: 'ANN-0171', localNo: 1, kind: 'comment', status: 'open', version: 5, visibility: 'published', origin: 'ui', body: 'own note', anchor: {exact: 'second body'}, replies: []},
  {id: 'ANN-0172', label: 'DOC-0033/ANN-1', address: 'DOC-0033/ANN-1', legacyId: 'ANN-0172', localNo: 1, kind: 'comment', status: 'open', version: 3, visibility: 'published', origin: 'ui', body: 'carried note', anchor: {exact: 'second body'}, replies: []},
];
function overviewEnv() {
  return {
    title: 'Plan', html: '<h2 id="s1">Section</h2><p>second body text</p>',
    annotation: {
      kind: 'plan', docId: 'DOC-0042', registered: true, scope: {kind: 'doc', id: 'DOC-0042'},
      sha256: 'sha-current', versionSeq: null, matchedVersionSeq: null,
      currentRecorded: false,
      versions: [{version_seq: 1, annotation_count: 1}, {version_seq: 2, annotation_count: 0}],
      annotations: annRows, carriedOpen: [], capabilities: {annotate: true, batches: false, decide: false, recordVersion: true},
      project_id: 'test',
    },
  };
}
class OverviewPage extends AnnotatableDocPage {
  constructor(ctx) { super(ctx); this.fetchModes = []; this.diffCalls = []; }
  async fetch(cacheMode) { this.fetchModes.push(cacheMode); return overviewEnv(); }
  writeBase() { return `/projects/${encodeURIComponent(this.ctx.project)}/documents/plan/PLAN-1`; }
  createPath() { return 'annotations'; }
  createBodyExtra() { return {kind: 'comment'}; }
  hrefForVersion(seq) { return seq === 'current' ? '#/p/test/plan/PLAN-1' : `#/p/test/plan/PLAN-1?v=${seq}`; }
  diffAdapter(env) {
    return {cacheKey: 'plan/PLAN-1', offerCurrent: true, currentSha: 'sha-current', hrefForVersion: (s) => this.hrefForVersion(s), fetchDiff: async (from, to) => { this.diffCalls.push([from, to]); return {unified: '@@\n-old\n+new', split: []}; }};
  }
}
const enc = encodeURIComponent;
// fetch stub for makeWrite (request.js fetchJson uses globalThis.fetch)
const fetchCalls = [];
globalThis.fetch = async (url, options) => { fetchCalls.push({url, options}); return {ok: true, status: 200, json: async () => ({ok: true, data: {}})}; };
dom.setToken('tok123');
{
  const invalidated = [];
  const ctx = {project: 'test', params: new URLSearchParams('ann=DOC-0042/ANN-1'), invalidateProject: async (p) => invalidated.push(p)};
  const page = new OverviewPage(ctx);
  document.body.append(page.node);
  await page.load();
  await settle();
  // Version selector includes the unrecorded current body, selected.
  const options = page.node.byClass('doc-version-toolbar')[0].byTag('option');
  assert.deepEqual(options.map(o => o.getAttribute('value')), ['1', '2', 'current']);
  assert.equal(options[2].hasAttribute('selected'), true, 'current entry selected');
  assert.match(options[2].textContent, /core\.doc\.currentNotRecorded|current body|当前正文/, 'unrecorded label via i18n key (catalogued by T7)');
  // Record-this-version button (capabilities.recordVersion).
  assert.equal(page.node.byClass('doc-record-version').length, 1);
  // Annotator attached: distinct DOM ids, labels as titles, ?ann= by address.
  const cards = page.node.byClass('annotation-card');
  assert.deepEqual(cards.map(c => c.getAttribute('id')), ['ANN-0171', 'ANN-0172']);
  assert.deepEqual(cards.map(c => c.byTag('h3')[0].textContent), ['ANN-1', 'DOC-0033/ANN-1']);
  assert.equal(cards[0].scrolledIntoView, true, '?ann= by canonical address scrolled to internal-id card');
  assert.equal(page.node.byClass('batch-list').length, 0, 'no batch UI (batches=false)');
  for (const card of cards) assert.ok(!card.byTag('button').some(b => /转为 Decision|Turn into a Decision/.test(b.textContent)), 'decide hidden (decide=false)');
  // makeWrite: token header, documents base, invalidate, no dry-run skip.
  const write = page.makeWrite();
  await write('annotations', {body: 'x', anchor: {}, expectedSha256: 'sha-current', kind: 'comment'});
  const call = fetchCalls.at(-1);
  assert.equal(call.url, '/api/research/projects/test/documents/plan/PLAN-1/annotations');
  assert.equal(call.options.headers['X-Expnote-Token'], 'tok123');
  assert.deepEqual(JSON.parse(call.options.body), {body: 'x', anchor: {}, expectedSha256: 'sha-current', kind: 'comment'});
  assert.deepEqual(invalidated, ['test']);
  const before = fetchCalls.length;
  await write('annotations', {dryRun: true});
  assert.equal(fetchCalls.length, before + 1);
  assert.deepEqual(invalidated, ['test'], 'dry run does not invalidate');
  // Standalone makeWrite(ctx, base) export.
  await makeWrite(ctx, '/projects/test/discussions')('annotations/ANN-0171/status', {expectedVersion: 5, status: 'settled'});
  assert.equal(fetchCalls.at(-1).url, '/api/research/projects/test/discussions/annotations/ANN-0171/status');
  // Record this version: POST versions on the documents base, reload bypass.
  const modesBefore = page.fetchModes.length;
  page.node.byClass('doc-record-version')[0].dispatch('click');
  await settle(6);
  assert.ok(fetchCalls.some(c => c.url.endsWith('/documents/plan/PLAN-1/versions')), 'record-version POST');
  assert.deepEqual(JSON.parse(fetchCalls.find(c => c.url.endsWith('/versions')).options.body), {expectedSha256: 'sha-current'});
  assert.equal(page.fetchModes[modesBefore], 'bypass', 'reload after write uses cacheMode bypass');
  page.destroy();
  console.log('version selector, record-version, makeWrite, ?ann= by address passed');
}
// ---- ?ann= by legacy internal id; Overview create through the composer ----
{
  assert.equal(resolveAnnotationRow(annRows, 'DOC-0042/ANN-1').id, 'ANN-0171');
  assert.equal(resolveAnnotationRow(annRows, 'ANN-0171').id, 'ANN-0171');
  assert.equal(resolveAnnotationRow(annRows, 'ANN-1').id, 'ANN-0171', 'in-scope label resolves');
  assert.equal(resolveAnnotationRow(annRows, 'DOC-9999/ANN-9'), null);
  const ctx = {project: 'test', params: new URLSearchParams('ann=ANN-0172'), invalidateProject: async () => {}};
  const page = new OverviewPage(ctx);
  document.body.append(page.node);
  await page.load();
  await settle();
  const cards = page.node.byClass('annotation-card');
  assert.equal(cards[1].scrolledIntoView, true, '?ann= by legacy internal id scrolled');
  assert.notEqual(cards[0].scrolledIntoView, true);
  // Create: select text in the prose -> floating trigger -> composer -> save
  // must POST documents/plan/PLAN-1/annotations with the Overview body shape.
  const proseBox = page.node.byClass('prose')[0];
  const paragraph = proseBox.byTag('p')[0];
  const range = document.createRange();
  range.selectNodeContents(paragraph);
  dom.setSelection({rangeCount: 1, isCollapsed: false, getRangeAt: () => range});
  dom.fireDocument('selectionchange');
  const floating = document.body.byClass('annotation-trigger').at(-1);
  assert.ok(floating && !floating.hidden, 'selection trigger shown');
  floating.onclick();
  const composer = document.body.byClass('annotation-composer').at(-1);
  assert.ok(composer && !composer.hidden, 'composer opened');
  composer.byTag('textarea')[0].value = 'Overview note';
  const saveBtn = composer.byTag('button').find(b => (b.getAttribute('class') || '').includes('primary'));
  const callsBefore = fetchCalls.length;
  saveBtn.dispatch('click');
  await settle(8);
  const createCall = fetchCalls.slice(callsBefore).find(c => c.url.endsWith('/documents/plan/PLAN-1/annotations'));
  assert.ok(createCall, 'overview create POSTed to documents/{kind}/{ident}/annotations: ' + fetchCalls.slice(callsBefore).map(c => c.url).join(','));
  const sent = JSON.parse(createCall.options.body);
  assert.equal(sent.body, 'Overview note');
  assert.equal(sent.expectedSha256, 'sha-current');
  assert.equal(sent.kind, 'comment', 'adapter createBodyExtra merged');
  assert.ok(sent.anchor && sent.anchor.exact.includes('second body'), 'anchor captured: ' + JSON.stringify(sent.anchor));
  assert.ok(page.fetchModes.includes('bypass'), 'post-save reload bypassed cache');
  page.destroy();
  console.log('?ann= by legacy id + overview composer create passed');
}
// ---- diff-view adapter: cache isolation, to=current, legacy default ------
{
  const ctx = {project: 'test', api: async (url, params) => { ctx.lastDiff = [url, params]; return {data: {unified: '@@\n-a\n+b', split: [[{tag: 'del', oldLines: ['a'], newLines: []}, {tag: 'add', oldLines: [], newLines: ['b']}]]}}; }};
  const doc = {doc_id: 'DOC-1', versionSeq: 2, versions: [{version_seq: 1, annotation_count: 0}, {version_seq: 2, annotation_count: 1}]};
  // Legacy default (no adapter): discussions diff URL, methodology href.
  const legacyParent = new Element_('div');
  await diffView(ctx, doc, legacyParent);
  assert.match(ctx.lastDiff[0], /\/discussions\/docs\/DOC-1\/diff$/);
  assert.deepEqual(ctx.lastDiff[1], {from: '1', to: '2'});
  assert.match(legacyParent.byTag('a')[0].getAttribute('href'), /methodology\/doc\/DOC-1\?v=1/);
  assert.equal(legacyParent.byClass('add').length, 1);
  // Cache isolation by adapter cacheKey.
  let calls = 0;
  const counting = (key) => ({cacheKey: key, fetchDiff: async () => { calls++; return {unified: 'x', split: []}; }, hrefForVersion: (s) => '#/v/' + s});
  const p1 = new Element_('div'); await diffView(ctx, doc, p1, counting('plan/PLAN-1'));
  const p2 = new Element_('div'); await diffView(ctx, doc, p2, counting('plan/PLAN-1'));
  assert.equal(calls, 1, 'same cacheKey reuses the payload');
  const p3 = new Element_('div'); await diffView(ctx, doc, p3, counting('evidence/EV-1'));
  assert.equal(calls, 2, 'different cacheKey fetches separately');
  assert.equal(p3.byTag('a')[0].getAttribute('href'), '#/v/1', 'adapter hrefForVersion used');
  // Split layout still honours the `split` payload key.
  const splitBtn = legacyParent.byTag('button').find(b => b.textContent === 'Split' || b.textContent.includes('Split'));
  // (layout buttons are bound text; fall back to the second segmented button)
  const segmented = legacyParent.byClass('segmented')[0];
  (splitBtn || segmented.byTag('button')[1]).dispatch('click');
  await settle();
  assert.equal(legacyParent.byClass('diff-split').length, 2);
  // to='current' with the shown sha in the cache key.
  const seen = [];
  const currentDoc = {doc_id: 'DOC-2', docId: 'DOC-2', versionSeq: null, sha256: 'aaa', currentRecorded: false, versions: [{version_seq: 1}, {version_seq: 2}]};
  const currentAdapter = (sha) => ({cacheKey: 'plan/PLAN-9', offerCurrent: true, currentSha: sha, fetchDiff: async (from, to) => { seen.push([from, to]); return {unified: 'u', split: []}; }, hrefForVersion: (s) => '#/cur/' + s});
  const c1 = new Element_('div'); await diffView(ctx, currentDoc, c1, currentAdapter('aaa'));
  assert.deepEqual(seen, [['2', 'current']]);
  const c2 = new Element_('div'); await diffView(ctx, currentDoc, c2, currentAdapter('bbb'));
  assert.deepEqual(seen, [['2', 'current'], ['2', 'current']], 'changed current sha misses the cache');
  const c3 = new Element_('div'); await diffView(ctx, currentDoc, c3, currentAdapter('aaa'));
  assert.equal(seen.length, 2, 'same sha hits the cache again');
  console.log('diff adapter cache isolation + to=current + split payload passed');
}
console.log('ok');
