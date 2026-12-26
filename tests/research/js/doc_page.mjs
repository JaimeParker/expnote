// DocPage shared layer (Track T5): load lifecycle, outline, version
// selector, ?ann= resolution, Overview adapter end-to-end, diff cache.
// usage: RESEARCH_STATIC=<static dir> node --import ./register.mjs doc_page.mjs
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
Element_.prototype.scrollIntoView = function (opts) { this.scrolledIntoView = true; this.scrollOpts = opts; };
Object.defineProperty(Element_.prototype, 'innerHTML', {configurable: true, set(html) { this.replaceChildren(); const stack = [this]; for (const part of html.match(/<[^>]+>|[^<]+/g) || []) { const parent = stack.at(-1); if (part.startsWith('</')) stack.pop(); else if (part.startsWith('<')) { const [, tag] = part.match(/^<(\w+)/); const el = document.createElement(tag); for (const [, name, value] of part.matchAll(/([\w-]+)="([^"]*)"/g)) el.setAttribute(name, value); parent.append(el); if (!/\/>$/.test(part)) stack.push(el); } else parent.append(document.createTextNode(part)); } }, get() { return this.raw ?? ''; }});
const ioInstances = [];
globalThis.IntersectionObserver = class { constructor(cb) { this.callback = cb; this.targets = new Set(); this.disconnected = false; ioInstances.push(this); } observe(t) { this.targets.add(t); } disconnect() { this.disconnected = true; this.targets.clear(); } };
globalThis.MutationObserver = class { observe() {} disconnect() { this.disconnected = true; } };
globalThis.getComputedStyle = () => ({display: 'block', visibility: 'visible', userSelect: 'auto', overflow: 'visible', overflowX: 'visible', overflowY: 'visible'});
globalThis.innerWidth = 1200; globalThis.innerHeight = 800;
document.compatMode = 'CSS1Compat';
const {DocPage, DOCUMENT_READER_RESIZE, VersionedDocPage, AnnotatableDocPage, makeWrite, resolveAnnotationRow, awaitMathWithTimeout, hasUnsentInput, unsentHolder, captureDetailsState, applyDetailsState} = await import('/research/doc-page.js');
const {captureScrollAnchor, restoreScrollAnchor, fingerprintOf} = await import('/research/scroll-restore.js');
const i18nApi = await import('/research/i18n-research.js');
const {diffView} = await import('/research/diff-view.js');
// ---- lifecycle: stale load discarded, one prose mount, outline spy cleanup --
{
  // The outline's scroll-spy measures one frame at a time: frames run by hand here.
  const frames = [];
  globalThis.window.requestAnimationFrame = (fn) => { frames.push(fn); return frames.length; };
  const runFrames = () => { while (frames.length) frames.shift()(); };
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
  runFrames();
  const secondLinks = page.node.byClass('outline-side')[0].byTag('a');
  assert.deepEqual(secondLinks.map(a => a.getAttribute('aria-current')), [null, 'location'], 'the outline marks the heading the reader is in (both tops passed the line)');
  resolvers[0]({title: 'First(stale)', html: '<p>stale body</p>'});
  await first;
  assert.doesNotMatch(page.node.textContent, /stale body/, 'stale load discarded by generation token');
  assert.equal(page.node.byClass('prose').length, 1);
  // Outline ids: server id kept, generated ids unique and collision-free.
  const headings = page.node.byClass('prose')[0].querySelectorAll('h2');
  assert.deepEqual(headings.map(h => h.id), ['doc-h-1', 'doc-h-2']);
  assert.equal(new Set(headings.map(h => h.id)).size, headings.length);
  assert.equal(page.node.byClass('outline-side')[0].byTag('a').length, 2);
  // Reload stops the previous scroll-spy; destroy stops the last.
  const third = page.load();
  resolvers[2]({title: 'Third', html: '<h2>Only</h2><p>third body</p>'});
  await third;
  runFrames();
  dom.fireWindow('scroll');
  assert.equal(frames.length, 1, 'only the live outline measures: the previous spy stopped on reload');
  runFrames();
  page.destroy();
  dom.fireWindow('scroll');
  assert.equal(frames.length, 0, 'destroy stops the outline spy');
  delete globalThis.window.requestAnimationFrame;
  console.log('lifecycle: stale load discarded, single prose mount, outline ids + spy cleanup passed');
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
      annotations: annRows, carriedOpen: [], capabilities: {annotate: true},
      project_id: 'test',
    },
  };
}
class OverviewPage extends AnnotatableDocPage {
  static annotations = {intents: ['question', 'comment', 'revision', 'research'], statuses: ['open', 'answered', 'settled', 'dismissed'], recordVersion: true};
  constructor(ctx) { super(ctx); this.fetchModes = []; this.diffCalls = []; }
  async fetch(cacheMode) { this.fetchModes.push(cacheMode); return overviewEnv(); }
  writeBase() { return `/projects/${encodeURIComponent(this.ctx.project)}/documents/plan/PLAN-1`; }
  createPath() { return 'annotations'; }
  sendAnnotation() { const write = this.makeWrite(); return (intent, body) => write('annotations', {...body, intent}); }
  hrefForVersion(seq) { return seq === 'current' ? '#/p/test/plan/PLAN-1' : `#/p/test/plan/PLAN-1?v=${seq}`; }
  diffAdapter(env) {
    return {cacheKey: 'plan/PLAN-1', offerCurrent: true, currentSha: 'sha-current', hrefForVersion: (s) => this.hrefForVersion(s), fetchDiff: async (from, to) => { this.diffCalls.push([from, to]); return {unified: '@@\n-old\n+new', split: []}; }};
  }
}
const enc = encodeURIComponent;
// fetch stub for makeWrite (request.js fetchJson uses globalThis.fetch)
const fetchCalls = [];
let answer = {}; // the data every write answers with
globalThis.fetch = async (url, options) => { fetchCalls.push({url, options}); return {ok: true, status: 200, json: async () => ({ok: true, data: answer})}; };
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
  // Record-this-version button (the page declares recordVersion).
  assert.deepEqual(page.node.byClass('doc-record-version').map(b => b.getAttribute('data-mode')), ['amend', 'new-version']);
  // Annotator attached: distinct DOM ids, labels as titles, ?ann= by address.
  const cards = page.node.byClass('annotation-card');
  assert.deepEqual(cards.map(c => c.getAttribute('id')), ['ANN-0171', 'ANN-0172']);
  assert.deepEqual(cards.map(c => c.byTag('h3')[0].textContent), ['ANN-1', 'DOC-0033/ANN-1']);
  assert.equal(cards[0].scrolledIntoView, true, '?ann= by canonical address scrolled to internal-id card');
  assert.equal(page.node.byClass('batch-list').length, 0, 'no batch UI (batches not declared)');
  for (const card of cards) assert.ok(!card.byTag('button').some(b => /记录 Decision|Record decision/.test(b.textContent)), 'decide hidden (decide not declared)');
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
  assert.deepEqual(JSON.parse(fetchCalls.find(c => c.url.endsWith('/versions')).options.body), {expectedSha256: 'sha-current', mode: 'amend'});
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
  // Create: select text in the prose -> floating trigger -> composer -> Ask
  // now must POST documents/plan/PLAN-1/annotations with the Overview body shape.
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
  const saveBtn = composer.byTag('button').find(b => (b.getAttribute('class') || '').includes('annotation-ask-now'));
  const callsBefore = fetchCalls.length;
  answer = {annotation: {id: 'ANN-0171'}};
  saveBtn.dispatch('click');
  await settle(8);
  answer = {};
  const createCall = fetchCalls.slice(callsBefore).find(c => c.url.endsWith('/documents/plan/PLAN-1/annotations'));
  assert.ok(createCall, 'overview create POSTed to documents/{kind}/{ident}/annotations: ' + fetchCalls.slice(callsBefore).map(c => c.url).join(','));
  const sent = JSON.parse(createCall.options.body);
  assert.equal(sent.body, 'Overview note');
  assert.equal(sent.expectedSha256, 'sha-current');
  assert.equal(sent.intent, 'question', 'the page send path took the intent');
  assert.ok(sent.anchor && sent.anchor.exact.includes('second body'), 'anchor captured: ' + JSON.stringify(sent.anchor));
  assert.ok(page.fetchModes.includes('bypass'), 'post-save reload bypassed cache');
  // The created card is revealed in its panel only: the page never scrolls
  // to it (the shim has no classList, so the flash is not seen here).
  const created = page.node.byClass('annotation-card')[0];
  assert.equal(created.getAttribute('id'), 'ANN-0171');
  assert.notEqual(created.scrolledIntoView, true, 'the reading position stays');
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
  // The layout in use shows as selected from the start.
  const layoutPressed = () => legacyParent.byClass('segmented')[0].byTag('button').map(b => b.getAttribute('aria-pressed'));
  assert.deepEqual(layoutPressed(), ['true', 'false']);
  // Split layout still honours the `split` payload key.
  const splitBtn = legacyParent.byTag('button').find(b => b.textContent === 'Split' || b.textContent.includes('Split'));
  // (layout buttons are bound text; fall back to the second segmented button)
  const segmented = legacyParent.byClass('segmented')[0];
  (splitBtn || segmented.byTag('button')[1]).dispatch('click');
  await settle();
  assert.equal(legacyParent.byClass('diff-split').length, 2);
  assert.deepEqual(layoutPressed(), ['false', 'true']);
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
// ---- swap-after-math: detached reload, anchor restore, stale/timeout ----
{
  // Gate prose()'s math promise: a prototype accessor lets the test hold
  // the pass open and release it on demand.
  let gate = null;
  Object.defineProperty(Element_.prototype, '_mathReady', {
    configurable: true,
    get() { return gate && gate.box === this ? gate.promise : this.__realMathReady; },
    set(v) { this.__realMathReady = v; if (gate) gate.box = this; },
  });
  const armGate = () => {
    let release;
    gate = { box: null, promise: new Promise((r) => { release = r; }), release };
    return gate;
  };
  // Rectangles by block index, switched by phase (capture vs restore).
  let rectPhase = 'old';
  const origRect = Element_.prototype.getBoundingClientRect;
  Element_.prototype.getBoundingClientRect = function () {
    const idx = this.getAttribute?.('data-block-idx');
    // Phase by tree identity (marker text): the anchor is now captured
    // at swap time from the OLD tree, so rects cannot switch globally.
    const phase = (this.textContent || '').includes('first') ? 'old' : rectPhase;
    // Sequential, non-overlapping: block 3 straddles the 56px sticky
    // bar (bottom below it = visible), block 4 sits fully below it.
    if (idx === '3') return phase === 'old' ? { top: -20, bottom: 70, left: 0, right: 0, width: 0, height: 90 } : { top: 120, bottom: 170, left: 0, right: 0, width: 0, height: 50 };
    if (idx === '4') return phase === 'old' ? { top: 70, bottom: 120, left: 0, right: 0, width: 0, height: 50 } : { top: 180, bottom: 230, left: 0, right: 0, width: 0, height: 50 };
    return origRect.call(this);
  };
  const scrollCalls = [];
  globalThis.window.scrollTo = (arg) => { scrollCalls.push(arg); globalThis.scrollY = arg.top; };
  const html = (marker) => `<p data-block-idx="3">${marker} three</p><p data-block-idx="4">${marker} four</p>`;
  class GatePage extends DocPage {
    async fetch() { return { title: 'T', html: html(this.marker) }; }
  }
  const ctx = { project: 'test', params: new URLSearchParams() };
  // First load paints immediately even while math is still pending.
  const page = new GatePage(ctx);
  page.marker = 'first';
  document.body.append(page.node);
  const g0 = armGate();
  await page.load();
  assert.match(page.node.textContent, /first three/, 'first load paints without awaiting math');
  assert.equal(scrollCalls.length, 0, 'first load does no scroll restore');
  g0.release(); gate = null;
  await settle();
  // Reload: old content stays until the gate opens, then anchor restore.
  globalThis.scrollY = 1000;
  page.marker = 'second';
  const g1 = armGate();
  const reloading = page.load();
  await settle(4);
  assert.match(page.node.textContent, /first three/, 'old page stays mounted while math is pending');
  assert.doesNotMatch(page.node.textContent, /second/);
  assert.equal(scrollCalls.length, 0, 'no scroll before the swap');
  // User scrolls during the wait: the anchor must be captured at swap
  // time (scrollY 2000), not snapped back to the wait-start value.
  globalThis.scrollY = 2000;
  rectPhase = 'new';
  g1.release();
  await reloading;
  gate = null;
  assert.match(page.node.textContent, /second three/, 'new page swapped in after math');
  assert.equal(scrollCalls.length, 1, 'exactly one scroll restore, after the swap');
  assert.deepEqual(scrollCalls[0], { top: 2140, left: 0, behavior: 'instant' }, 'anchor captured at swap time (scrollY 2000 during wait); block 3 kept its offset (-20 -> 120)');
  await settle();
  // Superseded reload never swaps or scrolls.
  rectPhase = 'old'; globalThis.scrollY = 500; scrollCalls.length = 0;
  page.marker = 'third';
  const g2 = armGate();
  const staleLoad = page.load();
  await settle(3);
  page.marker = 'fourth';
  const freshLoad = page.load();
  await settle(3);
  g2.release();
  await Promise.all([staleLoad, freshLoad]);
  gate = null;
  assert.match(page.node.textContent, /fourth three/, 'fresh reload wins');
  assert.doesNotMatch(page.node.textContent, /third three/, 'stale reload never swapped in');
  assert.equal(scrollCalls.length, 1, 'only the fresh reload restored scroll');
  // Destroyed page never swaps or scrolls.
  rectPhase = 'old'; scrollCalls.length = 0;
  page.marker = 'fifth';
  const g3 = armGate();
  const doomed = page.load();
  await settle(3);
  page.destroy();
  g3.release();
  await doomed;
  gate = null;
  assert.match(page.node.textContent, /fourth three/, 'destroyed page keeps its last tree');
  assert.equal(scrollCalls.length, 0, 'destroyed page never scrolls');
  console.log('swap-after-math: deferred swap, anchor restore, stale + destroyed guards passed');
}
// ---- scrollSpy (ui.js): the outline and the section index follow the same reading line ----
{
  const {scrollSpy} = await import('/research/ui.js');
  const frames = [];
  globalThis.window.requestAnimationFrame = (fn) => { frames.push(fn); return frames.length; };
  const runFrames = () => { while (frames.length) frames.shift()(); };
  const tops = {a: 300, b: 500, c: 900};
  const entry = (key) => { const el = document.createElement('section'); el.getBoundingClientRect = () => ({top: tops[key], bottom: tops[key] + 300}); return {key, el}; };
  const entries = ['a', 'b', 'c'].map(entry);
  const root = document.createElement('nav'); document.body.append(root);
  const seen = [];
  globalThis.window.innerHeight = 800; globalThis.window.scrollY = 0;
  document.documentElement.scrollHeight = 5000;
  const spy = scrollSpy(entries, (current) => seen.push(current?.key ?? null), root);
  runFrames();
  assert.deepEqual(seen, [null], 'above the first section nothing is marked (line = 72 + 200)');
  tops.a = 200; tops.b = 260; dom.fireWindow('scroll'); runFrames();
  assert.deepEqual(seen, [null, 'b'], 'the last section whose top passed the line');
  dom.fireWindow('scroll'); runFrames();
  assert.deepEqual(seen, [null, 'b'], 'told only when it changes');
  globalThis.window.scrollY = 4200; tops.c = 700; dom.fireWindow('resize'); runFrames();
  assert.deepEqual(seen.at(-1), 'c', 'at the very bottom, the last one in view');
  root.remove(); dom.fireWindow('scroll'); runFrames();
  dom.fireWindow('scroll');
  assert.equal(frames.length, 0, 'stops once its root leaves the page');
  spy.disconnect();
  delete globalThis.window.requestAnimationFrame; delete globalThis.window.innerHeight; delete globalThis.window.scrollY;
  console.log('scrollSpy: reading line, change-only, bottom, stops when detached passed');
}
// ---- anchor helpers + math timeout cap (unit) -----------------------------
{
  const mk = (idx, top, bottom) => {
    const el = document.createElement('p');
    el.setAttribute('data-block-idx', String(idx));
    el.getBoundingClientRect = () => ({ top, bottom, left: 0, right: 0, width: 0, height: bottom - top });
    return el;
  };
  const oldTree = document.createElement('div');
  oldTree.append(mk(1, -300, -260), mk(2, -50, -10), mk(3, 80, 140), mk(4, 200, 260));
  globalThis.scrollY = 900;
  const anchor = captureScrollAnchor(oldTree);
  assert.equal(anchor.key.kind, 'block'); assert.equal(anchor.key.value, '3', 'first visible block below the fold-top (2 is fully above)'); assert.equal(anchor.key.pos, 2, 'anchor records its candidate ordinal'); assert.match(anchor.key.fp, /^0:[0-9a-f]+$/, 'empty text fingerprints as length+hash');
  assert.equal(anchor.top, 80);
  assert.equal(anchor.y, 900);
  const newTree = document.createElement('div');
  newTree.append(mk(3, 80, 140), mk(4, 200, 260));
  const calls = [];
  globalThis.window.scrollTo = (arg) => { calls.push(arg); globalThis.scrollY = arg.top; };
  assert.equal(restoreScrollAnchor(anchor, newTree), true, 'anchor matched');
  assert.deepEqual(calls.at(-1), { top: 900, left: 0, behavior: 'instant' }, 'same offset -> same scrollY');
  assert.equal(restoreScrollAnchor({ y: 4242, key: { kind: 'block', value: '99' }, top: 10 }, newTree), false, 'unmatched anchor falls back');
  assert.deepEqual(calls.at(-1), { top: 4242, left: 0, behavior: 'instant' }, 'numeric scrollY fallback');
  // Timeout cap: a hung math promise still lets the caller proceed.
  const t0 = Date.now();
  await awaitMathWithTimeout(new Promise(() => {}), 25);
  assert.ok(Date.now() - t0 < 1000, 'timeout cap resolves promptly');
  await awaitMathWithTimeout(Promise.resolve(), 25);
  await awaitMathWithTimeout(null);
  console.log('anchor capture/restore + timeout cap passed');
}
// ---- review findings: fingerprint anchor + bar-hidden blocks ------------
{
  const mkT = (idx, top, bottom, text) => {
    const el = document.createElement('p');
    el.setAttribute('data-block-idx', String(idx));
    el.textContent = text;
    el.getBoundingClientRect = () => ({ top, bottom, left: 0, right: 0, width: 0, height: bottom - top });
    return el;
  };
  // A block crossing y=0 but ending above the 56px bar bottom is hidden.
  const oldTree = document.createElement('div');
  oldTree.append(mkT(7, -100, 40, 'hidden under the bar'), mkT(8, 80, 140, 'the anchored paragraph  text here'));
  globalThis.scrollY = 900;
  const anchor = captureScrollAnchor(oldTree);
  assert.equal(anchor.key.value, '8', 'block hidden under the sticky bar is not the anchor');
  assert.match(anchor.key.fp, /^\d+:[0-9a-f]+$/, 'anchor carries a full-text hash fingerprint');
  assert.equal(anchor.key.fp, fingerprintOf(oldTree.childNodes[1]), 'fingerprint is over the full normalized block text');
  // A paragraph inserted ABOVE shifts block indexes: idx 8 -> 9, same text.
  const newTree = document.createElement('div');
  newTree.append(mkT(3, 10, 60, 'inserted above'), mkT(9, 200, 260, 'the anchored   paragraph text here'));
  const calls = [];
  globalThis.window.scrollTo = (arg) => { calls.push(arg); globalThis.scrollY = arg.top; };
  assert.equal(restoreScrollAnchor(anchor, newTree), true, 'fingerprint matched despite shifted idx');
  assert.deepEqual(calls.at(-1), { top: 1020, left: 0, behavior: 'instant' }, 'fingerprint match kept the viewport offset (80 -> 200)');
  console.log('fingerprint anchor (idx shift) + bar-hidden block passed');
}
// ---- review findings: detached route page never swaps/scrolls; widths first
{
  const order = [];
  const scrolls = [];
  globalThis.window.scrollTo = (arg) => { order.push('scroll'); scrolls.push(arg); globalThis.scrollY = arg.top; };
  class ResizePage extends DocPage {
    static readerResize = {...DOCUMENT_READER_RESIZE, storeKey: 'test.rw'};
    async fetch() { return { title: 'T', html: '<h2>Sec</h2><p data-block-idx="3">body three</p>' }; }
  }
  const page = new ResizePage({ project: 'test', params: new URLSearchParams() });
  document.body.append(page.node);
  await page.load();
  await settle();
  const origSync = page._syncReaderResize.bind(page);
  page._syncReaderResize = (...a) => { order.push('widths'); return origSync(...a); };
  // Gated reload: hold the math wait, detach the route node (navigated
  // away), then release. The stale reload must not swap or scroll.
  let release1;
  const gate1 = new Promise(r => { release1 = r; });
  page.extraPanels = (env, slots) => { slots.content._mathReady = gate1; return null; };
  const doomed = page.load();
  await settle(4);
  document.body.removeChild(page.node);
  release1();
  await doomed;
  assert.equal(scrolls.length, 0, 'detached (navigated-away) page never scrolls');
  assert.match(page.node.textContent, /body three/);
  page.destroy();
  console.log('detached route page: no swap, no scroll passed');
}
// ---- review findings: stale reload leaves fresh handles working; widths before anchor
{
  const order = [];
  const scrolls = [];
  globalThis.window.scrollTo = (arg) => { order.push('scroll'); scrolls.push(arg); globalThis.scrollY = arg.top; };
  class ResizePage extends DocPage {
    static readerResize = {...DOCUMENT_READER_RESIZE, storeKey: 'test.rw2'};
    async fetch() { return { title: 'T', html: '<h2>Sec</h2><p data-block-idx="3">body three</p>' }; }
  }
  const page = new ResizePage({ project: 'test', params: new URLSearchParams() });
  document.body.append(page.node);
  await page.load();
  await settle();
  const origSync = page._syncReaderResize.bind(page);
  page._syncReaderResize = (...a) => { order.push('widths'); return origSync(...a); };
  // Widths are synced before the anchor restore scrolls (P2-4a).
  order.length = 0; scrolls.length = 0;
  await page.reload();
  assert.ok(order.indexOf('widths') !== -1 && order.indexOf('scroll') !== -1, 'reload synced widths and restored scroll');
  assert.ok(order.indexOf('widths') < order.indexOf('scroll'), `widths applied before anchor restore (${order.join(',')})`);
  // Superseded reload A must not clobber fresh reload B's handles (P2-3).
  let releaseA;
  const gateA = new Promise(r => { releaseA = r; });
  let first = true;
  page.extraPanels = (env, slots) => { if (first) { first = false; slots.content._mathReady = gateA; } return null; };
  globalThis.scrollY = 300;
  const slowA = page.reload();
  await settle(4);
  await page.reload();
  const fresh = page._readerHandles.annotations;
  assert.ok(fresh, 'fresh annotations handle present');
  const before = fresh.node.getAttribute('aria-valuenow');
  releaseA();
  await slowA;
  assert.equal(page._readerHandles.annotations, fresh, 'stale reload did not restore old handle bookkeeping');
  fresh.node.dispatch('keydown', { key: 'Home' });
  assert.notEqual(fresh.node.getAttribute('aria-valuenow'), before, 'fresh handle still responds after stale reload released');
  page.destroy();
  console.log('stale reload keeps fresh handles working; widths-before-anchor passed');
}
// ---- unsent input defers the swap; clear/close releases it ----------------
{
  Element_.prototype.focus = function () { document.activeElement = this; };
  const sleep = (ms) => new Promise(r => setTimeout(r, ms));
  const ctx = { project: 'test', params: new URLSearchParams(), invalidateProject: async () => {} };
  const page = new OverviewPage(ctx);
  document.body.append(page.node);
  await page.load();
  await settle(6);
  const foldNow = (id = 'ANN-0171') => {
    const card = page.node.byClass('annotation-card').find(c => c.getAttribute('id') === id);
    const fold = card.byClass('annotation-reply-fold')[0];
    return { card, fold, ta: fold.byTag('textarea')[0] };
  };
  const gateReload = () => {
    let rel;
    const g = new Promise(r => { rel = r; });
    page.extraPanels = (env, slots) => { slots.content._mathReady = g; return null; };
    return rel;
  };
  // Reply typed during the wait: swap waits, text stays in the live tree,
  // and the swap follows once the box is cleared.
  let release = gateReload();
  let pending = page.reload();
  await settle(4);
  let cur = foldNow();
  cur.fold.open = true;
  cur.ta.value = 'typed while staged';
  cur.ta.dispatch('input');
  const contentBefore = page._content;
  release();
  await sleep(140);
  assert.equal(page._content, contentBefore, 'swap deferred while reply text is unsent');
  assert.equal(foldNow().ta.value, 'typed while staged', 'typed reply kept in the live tree');
  assert.equal(hasUnsentInput(page.node), true, 'unsent reply detected');
  assert.equal(page.isDirty(), true, 'leaving would lose the unsent reply, so the router asks');
  cur = foldNow();
  cur.ta.value = '';
  cur.ta.dispatch('input');
  await pending;
  await settle(6);
  assert.notEqual(page._content, contentBefore, 'swap happened after the reply was cleared');
  assert.equal(page.isDirty(), false, 'nothing unsent, nothing to ask');
  assert.ok(!foldNow().ta.value, 'new reply box starts empty (nothing carried over)');
  page.extraPanels = () => null;
  // Composer typed during the wait: stays usable; closing it releases.
  const composer = document.body.byClass('annotation-composer').at(-1);
  composer.hidden = false;
  composer.removeAttribute?.('hidden');
  const composerTa = composer.byTag('textarea')[0];
  composerTa.value = 'composer draft';
  release = gateReload();
  pending = page.reload();
  await settle(4);
  release();
  await sleep(140);
  const contentWithComposer = page._content;
  assert.equal(page._content, contentWithComposer, 'swap deferred while composer has unsent text');
  composer.hidden = true;
  composer.setAttribute?.('hidden', '');
  await pending;
  await settle(6);
  assert.notEqual(page._content, contentWithComposer, 'swap followed composer close');
  page.extraPanels = () => null;
  page.destroy();
  console.log('unsent reply/composer defers swap; clear/close releases it passed');
}
// Keep the same draft control focused through a card replacement.
{
  const {captureLostFocus, restoreLostFocus} = await import('/research/doc-page.js');
  const root = document.createElement('div');
  document.body.append(root);
  for (const index of [1, 2]) {
    const mount = () => {
      root.innerHTML = '<div class="annotation-card" data-ann-id="ANN-1"><div class="annotation-category-toggle"><button data-category="read"></button><button data-category="note"></button></div><select class="annotation-intent-select"></select></div>';
      return root.querySelectorAll('button,select')[index];
    };
    const d = {activeElement: mount(), body: document.body};
    const pending = captureLostFocus(root, d);
    const next = mount();
    let focused = false;
    next.focus = opts => { focused = opts.preventScroll; };
    d.activeElement = document.body;
    assert.equal(restoreLostFocus(root, pending, d), true);
    assert.equal(focused, true);
  }
  root.remove();
}
// ---- lost focus: moved to the card summary only when actually lost -------
{
  const ctx = { project: 'test', params: new URLSearchParams(), invalidateProject: async () => {} };
  const page = new OverviewPage(ctx);
  document.body.append(page.node);
  await page.load();
  await settle(6);
  const foldNow = (id = 'ANN-0171') => {
    const card = page.node.byClass('annotation-card').find(c => c.getAttribute('id') === id);
    const fold = card.byClass('annotation-reply-fold')[0];
    return { card, fold, ta: fold.byTag('textarea')[0] };
  };
  // Focus on the reply submit button after a send: lands on the card's reply button.
  foldNow().fold.byTag('button')[0].focus();
  assert.equal(document.activeElement.tagName, 'BUTTON');
  await page.reload();
  await settle(8);
  assert.match(document.activeElement.getAttribute('class'), /annotation-reply-open/, 'lost focus moved to the card reply button');
  assert.equal(document.activeElement.closest('.annotation-card').getAttribute('data-ann-id'), 'ANN-0171', 'reply button matched by annotation id');
  // Focus moved outside the page during the wait: never stolen.
  let release;
  const g = new Promise(r => { release = r; });
  page.extraPanels = (env, slots) => { slots.content._mathReady = g; return null; };
  foldNow().fold.byTag('button')[0].focus();
  const outside = document.createElement('button');
  document.body.append(outside);
  const pending = page.reload();
  await settle(4);
  outside.focus();
  release();
  await pending;
  await settle(8);
  assert.equal(document.activeElement, outside, 'focus that moved elsewhere is not stolen');
  page.extraPanels = () => null;
  document.body.removeChild(outside);
  // <details> open/closed state is kept across the swap by stable key.
  let cur = foldNow();
  cur.fold.open = true;
  cur.fold.setAttribute('open', '');
  await page.reload();
  await settle(6);
  assert.equal(foldNow().fold.open, true, 'user-opened fold stays open');
  cur = foldNow();
  cur.fold.open = false;
  cur.fold.removeAttribute('open');
  await page.reload();
  await settle(6);
  assert.equal(foldNow().fold.open, false, 'user-closed fold stays closed');
  // capture/apply round-trip on a bare tree.
  const bare = document.createElement('div');
  const d1 = document.createElement('details');
  d1.setAttribute('class', 'outline-fold');
  d1.setAttribute?.('open', '');
  const sum = document.createElement('summary');
  sum.textContent = 'Contents';
  d1.append(sum);
  bare.append(d1);
  const state = captureDetailsState(bare);
  const bare2 = document.createElement('div');
  const d2 = document.createElement('details');
  d2.setAttribute('class', 'outline-fold');
  const sum2 = document.createElement('summary');
  sum2.textContent = 'Contents';
  d2.append(sum2);
  bare2.append(d2);
  applyDetailsState(bare2, state);
  assert.equal(d2.open, true, 'details state applied by key on a fresh tree');
  page.destroy();
  console.log('lost-focus-to-summary only when lost; details state kept passed');
}
// ---- annotator mounts after a late attach (silent refresh) ----------------
{
  const sleep = (ms) => new Promise(r => setTimeout(r, ms));
  const ctx = { project: 'test', params: new URLSearchParams(), invalidateProject: async () => {} };
  const page = new OverviewPage(ctx);
  await page.load();
  await sleep(70);
  assert.equal(page.node.byClass('annotation-card').length, 0, 'no mount while the tree is detached');
  document.body.append(page.node);
  await sleep(90);
  assert.deepEqual(page.node.byClass('annotation-card').map(c => c.getAttribute('id')), ['ANN-0171', 'ANN-0172'], 'annotator mounted after late attach');
  document.body.removeChild(page.node);
  page.destroy();
  console.log('mount after late attach (silent refresh) passed');
}
// ---- stale render with a delayed async extraPanels touches nothing -------
{
  class ResizePage3 extends DocPage {
    static readerResize = {...DOCUMENT_READER_RESIZE, storeKey: 'test.rw3'};
    async fetch() { return { title: 'T', html: '<h2>Sec</h2><p data-block-idx="3">body three</p>' }; }
  }
  const page = new ResizePage3({ project: 'test', params: new URLSearchParams() });
  document.body.append(page.node);
  await page.load();
  await settle();
  let release;
  const gate = new Promise(r => { release = r; });
  let first = true;
  page.extraPanels = async () => { if (first) { first = false; await gate; } return null; };
  const slow = page.reload();
  await settle(4);
  await page.reload();
  const freshHandles = page._readerHandles.annotations;
  const freshReader = page._reader;
  const freshContent = page._content;
  release();
  await slow;
  await settle();
  assert.equal(page._readerHandles.annotations, freshHandles, 'stale async render did not touch _readerHandles');
  assert.equal(page._reader, freshReader, 'stale async render did not touch _reader');
  assert.equal(page._content, freshContent, 'stale async render did not touch _content');
  const before = freshHandles.node.getAttribute('aria-valuenow');
  freshHandles.node.dispatch('keydown', { key: 'Home' });
  assert.notEqual(freshHandles.node.getAttribute('aria-valuenow'), before, 'fresh handle still works after stale release');
  page.destroy();
  console.log('stale render with async extraPanels never touches instance fields passed');
}
// ---- language change during staging restages (unbound labels switch) -----
{
  i18nApi.setLang('en', { updateUrl: false, persist: false });
  class LangPage extends DocPage {
    async fetch() { return { title: 'T', html: '<p>body</p>' }; }
    header() {
      const span = document.createElement('span');
      span.textContent = i18nApi.t('core.doc.contents'); // unbound, like the breadcrumb
      return span;
    }
  }
  const page = new LangPage({ project: 'test', params: new URLSearchParams() });
  document.body.append(page.node);
  await page.load();
  let release;
  const g = new Promise(r => { release = r; });
  page.extraPanels = (env, slots) => { slots.content._mathReady = g; return null; };
  const pending = page.reload();
  await settle(4);
  i18nApi.setLang('zh', { updateUrl: false, persist: false });
  release();
  await pending;
  await settle(4);
  const probe = page.node.byTag('span')[0];
  assert.equal(probe.textContent, i18nApi.t('core.doc.contents'), 'staged tree restaged in the language current at swap');
  assert.notEqual(probe.textContent, 'Contents', 'unbound label did not stay in the old language');
  i18nApi.setLang('en', { updateUrl: false, persist: false });
  page.destroy();
  console.log('language change during staging restages passed');
}
// ---- fingerprint tie-break: identical duplicate near the old position ----
{
  const mkT = (idx, top, bottom, text) => {
    const el = document.createElement('p');
    el.setAttribute('data-block-idx', String(idx));
    el.textContent = text;
    el.getBoundingClientRect = () => ({ top, bottom, left: 0, right: 0, width: 0, height: bottom - top });
    return el;
  };
  const shared = 'A duplicate paragraph that appears twice in the document with enough words to share any prefix fingerprint entirely and then some more text follows here.';
  const a = document.createElement('p'); a.textContent = shared + ' tail-a';
  const b = document.createElement('p'); b.textContent = shared + ' tail-b';
  assert.notEqual(fingerprintOf(a), fingerprintOf(b), 'full-text hash separates paragraphs sharing a long prefix');
  // Old target is the 4th candidate (ordinal 3). The new tree inserts an
  // identical duplicate at ordinal 1; the original sits at ordinal 3.
  const oldTree = document.createElement('div');
  oldTree.append(mkT(1, -300, -260, 'hidden one'), mkT(2, -100, 40, 'hidden two'), mkT(3, -40, 50, 'hidden three'), mkT(4, 80, 140, shared), mkT(5, 200, 260, 'after'));
  globalThis.scrollY = 900;
  const anchor = captureScrollAnchor(oldTree);
  assert.equal(anchor.key.value, '4');
  assert.equal(anchor.key.pos, 3);
  const newTree = document.createElement('div');
  newTree.append(mkT(1, -300, -260, 'hidden one'), mkT(2, 120, 180, shared), mkT(3, 200, 260, 'after'), mkT(4, 320, 380, shared));
  const calls = [];
  globalThis.window.scrollTo = (arg) => { calls.push(arg); globalThis.scrollY = arg.top; };
  assert.equal(restoreScrollAnchor(anchor, newTree), true);
  assert.deepEqual(calls.at(-1), { top: 1140, left: 0, behavior: 'instant' }, 'tie broken to the duplicate nearest the old position (320, not 120)');
  console.log('fingerprint tie-break nearest old position passed');
}
// ---- flash-class shared nodes land before the anchor restore -------------
{
  const order = [];
  globalThis.window.scrollTo = (arg) => { order.push('scroll'); globalThis.scrollY = arg.top; };
  class FlashPage extends DocPage {
    async fetch() { return { title: 'T', html: '<p data-block-idx="3">flash body three</p>' }; }
    beforeAnchorRestore() { order.push('flash'); }
  }
  const page = new FlashPage({ project: 'test', params: new URLSearchParams() });
  document.body.append(page.node);
  await page.load();
  await settle();
  globalThis.scrollY = 1000;
  let release;
  const g = new Promise(r => { release = r; });
  page.extraPanels = (env, slots) => { slots.content._mathReady = g; return null; };
  order.length = 0;
  const pending = page.reload();
  await settle(4);
  release();
  await pending;
  assert.ok(order.includes('flash') && order.includes('scroll'), 'both placement and restore ran');
  assert.ok(order.indexOf('flash') < order.indexOf('scroll'), `shared node placed before anchor restore (${order.join(',')})`);
  page.destroy();
  console.log('flash placed before anchor restore passed');
}
// ---- review findings: flash live region stays in the visible page --------
{
  const { MethodologyDocPage } = await import('/research/discussions.js');
  const ctx = { project: 'test', params: new URLSearchParams(), api: async () => ({ data: {} }) };
  const page = new MethodologyDocPage(ctx, {});
  document.body.append(page.node);
  page.node.append(page._flash.node); // old tree: live region visible
  const content = document.createElement('div');
  const env = { doc_id: 'DOC-0001', records: [], decisions: [], versionSeq: 1, current_version_seq: 1 };
  page.placeCards(env, content);
  assert.equal(page.node.contains(page._flash.node), true, 'staging placeCards does not move the live region into the detached tree');
  assert.equal(page._flash.node.isConnected, true, 'live region stays connected during the wait');
  // Inside the swap (old tree discarded, staged section attached),
  // beforeAnchorRestore re-homes the node before the anchor restore.
  page.node.replaceChildren();
  page.node.append(page._flashSlot);
  page.beforeAnchorRestore();
  assert.equal(page.node.contains(page._flash.node), true, 'live region re-homed into the swapped-in page');
  assert.equal(page._flashSlot.contains(page._flash.node), true, 'flash node placed inside its slot (final place)');
  page.destroy();
  console.log('flash live region stays connected during staging passed');
}
// ---- held swap shows a paused-status line; clicking it focuses the holder -
{
  i18nApi.setLang('en', {updateUrl: false, persist: false});
  Element_.prototype.focus = function () { document.activeElement = this; };
  const sleepP = (ms) => new Promise(r => setTimeout(r, ms));
  const ctx = { project: 'test', params: new URLSearchParams(), invalidateProject: async () => {} };
  const page = new OverviewPage(ctx);
  document.body.append(page.node);
  await page.load();
  await settle(6);
  const foldNowP = () => {
    const card = page.node.byClass('annotation-card').find(c => c.getAttribute('id') === 'ANN-0171');
    const fold = card.byClass('annotation-reply-fold')[0];
    return { card, fold, ta: fold.byTag('textarea')[0] };
  };
  const gateMathP = () => {
    let rel;
    const g = new Promise(r => { rel = r; });
    page.extraPanels = (env, slots) => { slots.content._mathReady = g; return null; };
    return rel;
  };
  // Collapsed reply with a saved draft: swap held, line visible, click
  // opens the fold and focuses the box; clearing releases and removes it.
  let cur = foldNowP();
  cur.fold.open = false;
  cur.ta.value = 'collapsed draft text';
  cur.ta.dispatch('input');
  assert.equal(unsentHolder(page.node)?.kind, 'reply', 'collapsed reply is the holder');
  let release = gateMathP();
  let pending = page.reload();
  await settle(4);
  const contentHeld = page._content;
  release();
  await sleepP(160);
  assert.equal(page._content, contentHeld, 'swap held by collapsed draft');
  const panel = page.node.byClass('annotation-panel')[0];
  const line = panel.byClass('annotation-updates-paused')[0];
  assert.ok(line, 'paused-status line shown in the annotation panel');
  assert.match(line.textContent, /Updates paused: you have an unsent reply/, 'reply paused wording (en): ' + line.textContent);
  assert.equal(line.getAttribute('role'), 'status', 'polite status role');
  assert.equal(line.getAttribute('aria-live'), 'polite', 'aria-live polite');
  // The line is created once and never replaced while connected: the
  // 50ms poll must not detach a focused button (real DOM nodes have no
  // `.parentNode`; production code keys on parentNode / isConnected).
  const pausedBtn = line.byClass('annotation-updates-paused-btn')[0];
  assert.equal(line.parentNode, panel, 'paused line parentNode is the panel (real-DOM property)');
  pausedBtn.focus();
  assert.equal(document.activeElement, pausedBtn, 'paused button focused');
  await sleepP(260);
  assert.equal(page.node.byClass('annotation-panel')[0].byClass('annotation-updates-paused-btn')[0], pausedBtn, 'same paused button object after >250ms of poll ticks');
  assert.equal(pausedBtn.isConnected, true, 'paused button still connected');
  assert.equal(document.activeElement, pausedBtn, 'paused button keeps keyboard focus across poll ticks');
  line.byClass('annotation-updates-paused-btn')[0].dispatch('click');
  await settle(2);
  assert.equal(foldNowP().fold.open, true, 'clicking the line opens the holding fold');
  assert.equal(document.activeElement, foldNowP().ta, 'clicking the line focuses the reply box');
  cur = foldNowP();
  cur.ta.value = '';
  cur.ta.dispatch('input');
  await pending;
  await settle(6);
  assert.notEqual(page._content, contentHeld, 'swap followed clearing the draft');
  assert.equal(page.node.byClass('annotation-updates-paused').length, 0, 'paused line removed when the swap happens');
  page.extraPanels = () => null;
  // Composer variant.
  const composer = document.body.byClass('annotation-composer').at(-1);
  composer.hidden = false;
  composer.removeAttribute?.('hidden');
  const composerTa = composer.byTag('textarea')[0];
  composerTa.value = 'composer held text';
  release = gateMathP();
  pending = page.reload();
  await settle(4);
  release();
  await sleepP(160);
  const line2 = page.node.byClass('annotation-panel')[0]?.byClass('annotation-updates-paused')[0];
  assert.ok(line2, 'composer paused line shown');
  assert.match(line2.textContent, /unsent draft/, 'composer paused wording: ' + line2.textContent);
  line2.byClass('annotation-updates-paused-btn')[0].dispatch('click');
  await settle(2);
  assert.equal(document.activeElement, composerTa, 'clicking the composer line focuses the composer');
  composer.hidden = true;
  composer.setAttribute?.('hidden', '');
  await pending;
  await settle(6);
  assert.equal(page.node.byClass('annotation-updates-paused').length, 0, 'composer paused line removed after swap');
  page.extraPanels = () => null;
  page.destroy();
  console.log('held swap paused-status line (reply + composer variants) passed');
}
// ---- language away-and-back during staging restages (en->zh->en) ---------
{
  i18nApi.setLang('en', {updateUrl: false, persist: false});
  let builds = 0;
  class LangPage2 extends DocPage {
    async fetch() { return { title: 'T', html: '<p>body</p>' }; }
    header() {
      builds += 1;
      const unbound = document.createElement('span');
      unbound.textContent = i18nApi.t('core.doc.contents');
      const boundEl = document.createElement('span');
      i18nApi.bind(boundEl, 'text', () => i18nApi.t('core.doc.contents'));
      return [unbound, boundEl];
    }
  }
  const page = new LangPage2({ project: 'test', params: new URLSearchParams() });
  document.body.append(page.node);
  await page.load();
  const buildsAfterLoad = builds;
  let release;
  const g = new Promise(r => { release = r; });
  page.extraPanels = (env, slots) => { slots.content._mathReady = g; return null; };
  const pending = page.reload();
  await settle(4);
  i18nApi.setLang('zh', {updateUrl: false, persist: false});
  i18nApi.setLang('en', {updateUrl: false, persist: false});
  release();
  await pending;
  await settle(4);
  assert.ok(builds > buildsAfterLoad, `en->zh->en during staging restaged (header builds ${buildsAfterLoad} -> ${builds})`);
  const spans = page.node.byTag('span');
  assert.equal(spans[0].textContent, 'Contents', 'unbound label in the final (en) language');
  assert.equal(spans[1].textContent, 'Contents', 'bound label live again after restage');
  i18nApi.setLang('zh', {updateUrl: false, persist: false});
  assert.equal(spans[1].textContent, i18nApi.t('core.doc.contents'), 'restaged bound label still updates on later switches');
  i18nApi.setLang('en', {updateUrl: false, persist: false});
  page.extraPanels = () => null;
  page.destroy();
  console.log('language en->zh->en during staging restages passed');
}
// ---- Plan: superseded reload with delayed extraPanels never rewires keys -
{
  const {PlanDocPage} = await import('/research/pages.js');
  const cloneP = (x) => JSON.parse(JSON.stringify(x));
  const bundleP = {decisions: [], results: [], evidence: [], execPlans: [], runs: [], analysisDocs: [], related: [], openItems: [], deviations: [], findings: {items: []}};
  let bundleSeq = 0;
  const apiP = async (path) => {
    if (path.endsWith('/bundle')) return {ok: true, data: {...cloneP(bundleP), _tag: ++bundleSeq}, warnings: []};
    return {ok: true, data: {
      plan: {id: 'PLAN-900A', title: 'PLAN-900A Demo', status: 'draft', sha256: 'abc123', path: 'plans/x.md', owner: null, reopenedOn: null, legacy: false, workflow: null},
      frontmatter: {}, gates: {known: false, next: [], currentUnmet: []},
      html: '<h2 id="s1">Section</h2><p>plan body words</p>', display: {},
      annotation: {kind: 'plan', docId: 'DOC-0042', registered: true, scope: 'DOC-0042', addressPrefix: 'DOC-0042', sha256: 'sha-cur', versionSeq: 1, matchedVersionSeq: 1, currentRecorded: true, versions: [{version_seq: 1, annotation_count: 1, source: 'external_snapshot'}], annotations: [], carriedOpen: [], capabilities: {annotate: true}, project_id: 'mockid'},
    }};
  };
  const ctxP = {project: 'mockid', arg: 'PLAN-900A', params: new URLSearchParams(), api: apiP, invalidateProject: async () => {}, state: {projects: [{id: 'mockid', name: 'Mock Project'}], features: {}}};
  const page = new PlanDocPage(ctxP);
  document.body.append(page.node);
  await page.start();
  await settle(6);
  assert.equal(page.bundle?._tag, 1, 'first bundle committed at swap');
  const realExtra = page.extraPanels.bind(page);
  let releaseP;
  const gateP = new Promise(r => { releaseP = r; });
  let hookCalls = 0;
  page.extraPanels = async (env, slots) => { if (++hookCalls === 1) await gateP; return realExtra(env, slots); };
  const slowA = page.reload();
  await settle(8);
  assert.ok(hookCalls >= 1, 'stale Plan render is inside the delayed hook');
  await page.reload();
  await settle(6);
  const freshKeyState = page.keyState;
  const freshBundle = page.bundle;
  assert.equal(freshBundle._tag, 3, 'fresh bundle committed');
  const tabsLive = page.node.byClass('tab');
  assert.ok(tabsLive.length > 1, 'live rail tabs present');
  const indexBefore = freshKeyState.index;
  releaseP();
  await slowA;
  await settle(4);
  assert.equal(page.keyState, freshKeyState, 'stale extraPanels did not rewire keyState to the detached rail');
  assert.equal(page.bundle, freshBundle, 'stale render did not overwrite the committed bundle');
  page.keyState.step(1);
  assert.equal(page.keyState.index, (indexBefore + 1) % tabsLive.length, 'keyboard step works on the live rail after the stale release');
  assert.equal(tabsLive[page.keyState.index].getAttribute('aria-selected'), 'true', 'live tab selected by the step');
  page.extraPanels = realExtra;
  page.destroy();
  console.log('Plan delayed-hook race: keyState/bundle commit only when current passed');
}
// ---- Plan tab pressed during the math wait survives the swap -----------
{
  const {PlanDocPage} = await import('/research/pages.js');
  const bundleT = {decisions: [], results: [], evidence: [], execPlans: [], runs: [], analysisDocs: [], related: [], openItems: [], deviations: [], findings: {items: []}};
  const apiT = async (path) => path.endsWith('/bundle')
    ? {ok: true, data: JSON.parse(JSON.stringify(bundleT)), warnings: []}
    : {ok: true, data: {
        plan: {id: 'PLAN-901B', title: 'PLAN-901B Demo', status: 'draft', sha256: 'abc123', path: 'plans/y.md', owner: null, reopenedOn: null, legacy: false, workflow: null},
        frontmatter: {}, gates: {known: false, next: [], currentUnmet: []},
        html: '<h2 id="s1">Section</h2><p>plan tab body</p>', display: {},
        annotation: {kind: 'plan', docId: 'DOC-0042', registered: true, scope: 'DOC-0042', addressPrefix: 'DOC-0042', sha256: 'sha-cur', versionSeq: 1, matchedVersionSeq: 1, currentRecorded: true, versions: [{version_seq: 1, annotation_count: 1, source: 'external_snapshot'}], annotations: [], carriedOpen: [], capabilities: {annotate: true}, project_id: 'mockid'},
      }};
  const ctxT = {project: 'mockid', arg: 'PLAN-901B', params: new URLSearchParams(), api: apiT, invalidateProject: async () => {}, state: {projects: [{id: 'mockid', name: 'Mock Project'}], features: {}}};
  const page = new PlanDocPage(ctxT);
  document.body.append(page.node);
  await page.start();
  await settle(6);
  const realExtraT = page.extraPanels.bind(page);
  let releaseT;
  const gateT = new Promise(r => { releaseT = r; });
  page.extraPanels = (env, slots) => { slots.content._mathReady = gateT; return realExtraT(env, slots); };
  const pendingT = page.reload();
  await settle(8);
  page.keyState.step(1); // live rail: Decisions -> next tab, during the wait
  const expectedT = page.keyState.index;
  releaseT();
  await pendingT;
  await settle(6);
  assert.equal(page.keyState.index, expectedT, 'committed keyState carries the tab index chosen during the wait');
  const tabsT = page.node.byClass('tab');
  assert.equal(tabsT[expectedT].getAttribute('aria-selected'), 'true', 'staged rail shows the carried tab selected');
  // The keyboard reaches every tab, and [ / ] go on from where it left off.
  const press = (key) => page.node.byClass('tab-strip')[0].dispatch('keydown', {key});
  const selectedT = () => tabsT.findIndex(t => t.getAttribute('aria-selected') === 'true');
  press('Home');
  const reached = tabsT.map(() => { const at = selectedT(); press('ArrowRight'); return at; });
  assert.deepEqual(reached, tabsT.map((_, i) => i), 'ArrowRight walks every tab');
  press('End');
  assert.equal(selectedT(), tabsT.length - 1);
  press('ArrowLeft');
  assert.equal(page.keyState.index, tabsT.length - 2);
  page.keyState.step(1);
  assert.equal(selectedT(), tabsT.length - 1);
  page.extraPanels = realExtraT;
  page.destroy();
  console.log('Plan tab change during the wait is carried into the committed keyState passed');
}
// ---- Plan rail: a fresh page opens the stored tab; tab labels follow the language --
{
  const {PlanDocPage} = await import('/research/pages.js');
  const {store} = await import('/research/ui.js');
  const bundleS = {decisions: [], results: [], evidence: [], execPlans: [], runs: [], analysisDocs: [], related: [], openItems: [], deviations: [], findings: {items: []}};
  const apiS = async (path) => path.endsWith('/bundle')
    ? {ok: true, data: JSON.parse(JSON.stringify(bundleS)), warnings: []}
    : {ok: true, data: {
        plan: {id: 'PLAN-902C', title: 'PLAN-902C Demo', status: 'draft', sha256: 'abc123', path: 'plans/z.md', owner: null, reopenedOn: null, legacy: false, workflow: null},
        frontmatter: {}, gates: {known: false, next: [], currentUnmet: []},
        html: '<h2 id="s1">Section</h2><p>plan store body</p>', display: {},
        annotation: {kind: 'plan', docId: 'DOC-0042', registered: true, scope: 'DOC-0042', addressPrefix: 'DOC-0042', sha256: 'sha-cur', versionSeq: 1, matchedVersionSeq: 1, currentRecorded: true, versions: [], annotations: [], carriedOpen: [], capabilities: {annotate: true}, project_id: 'mockid'},
      }};
  i18nApi.setLang('en', {updateUrl: false, persist: false});
  store.set('planTab', 'runs');
  const ctxS = {project: 'mockid', arg: 'PLAN-902C', params: new URLSearchParams(), api: apiS, invalidateProject: async () => {}, state: {projects: [{id: 'mockid', name: 'Mock Project'}], features: {}}};
  const page = new PlanDocPage(ctxS);
  document.body.append(page.node);
  await page.start();
  await settle(6);
  const tabsS = page.node.byClass('tab');
  const runsAt = tabsS.findIndex(t => t.getAttribute('id') === 'tab-runs');
  assert.equal(tabsS[runsAt].getAttribute('aria-selected'), 'true', 'the stored tab is open on a fresh page');
  assert.equal(page.keyState.index, runsAt, 'keyboard steps go on from the stored tab');
  assert.equal(store.get('planTab'), 'runs', 'the stored tab is not overwritten by the first tab');
  i18nApi.setLang('zh', {updateUrl: false, persist: false});
  assert.match(tabsS[runsAt].textContent, new RegExp(i18nApi.t('core.pages.tabRuns')), 'tab label follows the language without a re-render');
  i18nApi.setLang('en', {updateUrl: false, persist: false});
  assert.match(tabsS[runsAt].textContent, /Runs/);
  page.destroy();
  console.log('Plan rail opens the stored tab and its labels follow the language passed');
}
// ---- compare opened during the wait is carried over the swap -----------
{
  const ctx = {project: 'test', params: new URLSearchParams(), invalidateProject: async () => {}};
  const page = new OverviewPage(ctx);
  document.body.append(page.node);
  await page.load();
  await settle(6);
  page._toggleDiff();
  await settle(6);
  assert.equal(page._diffSlot.byClass('discussion-diff').length, 1, 'live compare panel open before the reload');
  let releaseD;
  const gateD = new Promise(r => { releaseD = r; });
  page.extraPanels = (env, slots) => { slots.content._mathReady = gateD; return null; };
  const pendingD = page.reload();
  await settle(8);
  releaseD();
  await pendingD;
  await settle(8);
  assert.equal(page.node.byClass('discussion-diff').length, 1, 'compare panel reopened in the swapped-in tree');
  // A reload superseded by a newer one: the newer render starts while the
  // first one's staging has already repointed this._diffSlot at its
  // detached slot; the open live panel must still carry over.
  let releaseA, releaseB;
  const gateA = new Promise(r => { releaseA = r; });
  const gateB = new Promise(r => { releaseB = r; });
  let calls = 0;
  page.extraPanels = (env, slots) => { slots.content._mathReady = ++calls === 1 ? gateA : gateB; return null; };
  const pendingA = page.reload();
  await settle(8);
  const pendingB = page.reload();
  await settle(8);
  releaseB();
  await pendingB;
  await settle(8);
  releaseA();
  await pendingA;
  await settle(8);
  assert.equal(page.node.byClass('discussion-diff').length, 1, 'compare panel survives a superseded reload');
  // (diffCalls may not grow: diffView serves the cached payload.)
  page.extraPanels = () => null;
  page.destroy();
  console.log('compare opened during the wait carries over the swap passed');
}
// ---- anchor re-applied after the annotator panel mounts -----------------
{
  const ctx = {project: 'test', params: new URLSearchParams(), invalidateProject: async () => {}};
  const page = new OverviewPage(ctx);
  document.body.append(page.node);
  await page.load();
  await settle(6);
  const heading = page.node.byTag('h2')[0];
  assert.ok(heading, 'anchor heading present');
  const origRectA = Element_.prototype.getBoundingClientRect;
  Element_.prototype.getBoundingClientRect = function () {
    if (this.getAttribute?.('id') === 's1') return {top: 180, bottom: 220, left: 0, right: 0, width: 0, height: 40};
    return origRectA.call(this);
  };
  const scrollCallsA = [];
  globalThis.scrollY = 1000;
  globalThis.scrollTo = (arg) => { scrollCallsA.push(arg); globalThis.scrollY = arg.top; };
  if (globalThis.window) globalThis.window.scrollTo = globalThis.scrollTo;
  page._pendingAnchor = {y: 999, key: {kind: 'id', value: 's1', fp: fingerprintOf(heading)}, top: 50};
  page.mount(page.env, page._content);
  await settle(8);
  Element_.prototype.getBoundingClientRect = origRectA;
  assert.equal(page._pendingAnchor, null, 'pending anchor consumed by the mount');
  assert.ok(scrollCallsA.length >= 1, 'anchor restore ran after mount');
  assert.equal(scrollCallsA.at(-1).top, 1130, 'anchor re-applied after panel mount: scrollY 1000 + (180 - 50)');
  page.destroy();
  console.log('scroll anchor re-applied once after annotator mount passed');
}
// ---- abandoned page mount retry stops (router moved on / destroyed) ------
{
  const {nav} = await import('/research/nav.js');
  const sleepM = (ms) => new Promise(r => setTimeout(r, ms));
  const ctx = { project: 'test', params: new URLSearchParams(), invalidateProject: async () => {} };
  const prevView = nav.view;
  // Router moved on to another page while this one was still detached:
  // the retry must stop permanently, not mount when the node appears.
  const page = new OverviewPage(ctx);
  await page.load();
  await sleepM(50);
  assert.equal(page.node.byClass('annotation-card').length, 0, 'no mount while detached');
  nav.view = {node: document.createElement('div'), page: {}};
  await sleepM(80);
  nav.view = null;
  document.body.append(page.node);
  await sleepM(120);
  assert.equal(page.node.byClass('annotation-card').length, 0, 'abandoned mount retry stopped after navigation');
  document.body.removeChild(page.node);
  page.destroy();
  // Destroyed page: retry stops too.
  const page2 = new OverviewPage(ctx);
  await page2.load();
  await sleepM(40);
  page2.destroy();
  document.body.append(page2.node);
  await sleepM(100);
  assert.equal(page2.node.byClass('annotation-card').length, 0, 'destroyed page never mounts');
  document.body.removeChild(page2.node);
  nav.view = prevView;
  console.log('abandoned/destroyed page mount retry stops passed');
}

// ---- deep link (?ann=): scrolls to the card and expands its thread -------
{
  const ctx = {project: 'test', params: new URLSearchParams('ann=ANN-DL1'), invalidateProject: async () => {}};
  const page = new AnnotatableDocPage(ctx);
  document.body.append(page.node);
  const card = document.createElement('section');
  card.setAttribute('class', 'annotation-card');
  card.setAttribute('id', 'ANN-DL1');
  card.setAttribute('data-ann-id', 'ANN-DL1');
  const thread = document.createElement('details');
  thread.setAttribute('class', 'annotation-thread');
  let scrolls = 0;
  card.scrollIntoView = () => { scrolls += 1; };
  card.append(thread);
  page.node.append(card);
  const env = {annotations: [{id: 'ANN-DL1', address: 'DOC-1/ANN-DL1', label: 'ANN-DL1'}]};
  const found = page.scrollToAnnotation('ANN-DL1', env);
  assert.equal(found, card, 'the card is found by the deep link');
  assert.equal(scrolls, 1, 'the card is scrolled into view');
  assert.equal(thread.open, true, 'the deep-linked thread expands');
  assert.ok(thread.hasAttribute('open'), 'the open attribute is set for the CSS fold');
  page.destroy();
  document.body.removeChild(page.node);
  console.log('deep-link scroll and thread expansion passed');
}

// ---- a card just created: the panel scrolls, never the page; the fold stays -
{
  const page = new AnnotatableDocPage({project: 'test', params: new URLSearchParams(), invalidateProject: async () => {}});
  document.body.append(page.node);
  const made = (id, panelScrolls) => {
    const panel = document.createElement('aside');
    panel.setAttribute('class', 'annotation-panel');
    const card = document.createElement('section');
    card.setAttribute('class', 'annotation-card');
    card.setAttribute('id', id);
    const classes = new Set();
    card.classList = {add: (c) => classes.add(c), remove: (c) => classes.delete(c), contains: (c) => classes.has(c)};
    const thread = document.createElement('details');
    thread.setAttribute('class', 'annotation-thread');
    let toggles = 0;
    thread.addEventListener?.('toggle', () => { toggles += 1; });
    card.append(thread);
    panel.append(card);
    page.node.append(panel);
    Object.assign(panel, {scrollTop: 0, scrollHeight: panelScrolls ? 2000 : 300, clientHeight: 300, overflowY: panelScrolls ? 'auto' : 'visible'});
    panel.getBoundingClientRect = () => ({top: 100, bottom: 400});
    card.getBoundingClientRect = () => ({top: 900, bottom: 1000});
    card.scrollIntoView = () => { throw new Error('the page must not scroll'); };
    return {panel, card, thread, toggles: () => toggles};
  };
  const prevStyle = globalThis.getComputedStyle;
  globalThis.getComputedStyle = (el) => ({overflowY: el.overflowY || 'visible'});
  try {
    const below = made('ANN-R1', false);
    const env = {annotations: [{id: 'ANN-R1'}, {id: 'ANN-R2'}]};
    assert.equal(page.revealCard('ANN-R1', env), below.card);
    assert.equal(below.panel.scrollTop, 0, 'a panel in the page flow does not scroll');
    assert.ok(below.card.classList.contains('annotation-card-flash'), 'the card flashes');
    assert.notEqual(below.thread.open, true, 'its thread stays folded');
    assert.equal(below.toggles(), 0, 'no toggle is announced or remembered');
    const side = made('ANN-R2', true);
    page.revealCard('ANN-R2', env);
    assert.equal(side.panel.scrollTop, 600, 'a scrolling panel scrolls the card into view');
  } finally { globalThis.getComputedStyle = prevStyle; }
  page.destroy();
  document.body.removeChild(page.node);
  console.log('a created card reveals in its panel only passed');
}
{
  const root = new Element_('section'), preview = new Element_('div'), field = new Element_('input');
  preview.setAttribute('class', 'annotation-links-preview');
  field.value = 'edited title';
  preview.append(field);
  root.append(preview);
  assert.equal(hasUnsentInput(root), true);
  assert.equal(unsentHolder(root).textarea, field);
  preview.hidden = true;
  assert.equal(hasUnsentInput(root), false);
}
// Diagram fences render on every Markdown reader (annotated documents included): the default
// prose options never turn Mermaid off.
{
  const {MethodologyDocPage} = await import('/research/discussions.js');
  for (const Page of [DocPage, VersionedDocPage, AnnotatableDocPage, MethodologyDocPage]) {
    const options = Page.prototype.proseOptions.call({}, {});
    assert.notEqual(options.mermaid, false, `${Page.name} keeps Mermaid on`);
  }
}
// The selector names the version the plain page shows "(current)", whichever
// version is on screen; with an unrecorded current body, none is.
{
  const {t} = i18nApi;
  const page = new VersionedDocPage({project: 'test', params: new URLSearchParams()});
  const versions = [{version_seq: 1}, {version_seq: 2, amendRev: 2}, {version_seq: 3}];
  const labels = (versionSeq, currentRecorded = true) => {
    const env = {annotation: {versionSeq, currentRecorded, versions}};
    return versions.map(v => page.versionLabel(v, env));
  };
  const older = (seq, fixed = '') => t('core.doc.versionHistorical', {seq}) + fixed;
  const fixedTwice = t('core.doc.versionAmended', {count: 2});
  const newest = [older(1), older(2, fixedTwice), t('core.doc.versionCurrent', {seq: 3})];
  assert.deepEqual(labels(3), newest, 'the plain page');
  assert.deepEqual(labels(2), newest, 'an older version on screen');
  assert.deepEqual(labels(null, false), [older(1), older(2, fixedTwice), older(3)], 'unrecorded body');
  // A page whose payload names its current version keeps that word.
  class Named extends VersionedDocPage { currentSeqOf() { return 2; } }
  const named = new Named({project: 'test', params: new URLSearchParams()});
  const env = {annotation: {versionSeq: 1, currentRecorded: true, versions}};
  assert.deepEqual(versions.map(v => named.versionLabel(v, env)),
    [older(1), t('core.doc.versionCurrent', {seq: 2}) + fixedTwice, older(3)]);
}
console.log('ok');
