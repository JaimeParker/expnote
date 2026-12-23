// Overview doc leaves (Track T6): PlanDocPage/EvidenceDocPage/ResultDocPage/
// AnalysisDocPage mount through their classes with ?annotations=1, create
// and record-version write to documents/{kind}/{ident}/..., the unrecorded
// current body is a selector entry with a record button, a result's
// ?review=1 view never asks for annotations, the methodology document page
// keeps its disc.* labels/cards/landing, an Overview annotation's record
// page replaceStates to its document page, and an Overview write fences
// the navigation cache (request.js).
// usage: RESEARCH_STATIC=<static> node --import ./register.mjs overview_docs.mjs
import assert from 'node:assert/strict';
import {Element_, Text_, installDom} from './dom_shim.mjs';
const dom = installDom();
const settle = async (n = 4) => { for (let i = 0; i < n; i++) await new Promise(r => setTimeout(r, 0)); };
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
globalThis.IntersectionObserver = class { constructor(cb) { this.callback = cb; } observe() {} disconnect() { this.disconnected = true; } };
globalThis.MutationObserver = class { observe() {} disconnect() { this.disconnected = true; } };
globalThis.getComputedStyle = () => ({display: 'block', visibility: 'visible', userSelect: 'auto', overflow: 'visible', overflowX: 'visible', overflowY: 'visible'});
globalThis.innerWidth = 1200; globalThis.innerHeight = 800;
document.compatMode = 'CSS1Compat';
dom.setToken('tok123');
const {PAGES, PlanDocPage, EvidenceDocPage, ResultDocPage, AnalysisDocPage} = await import('/research/pages.js');
const {annotationDocTarget} = await import('/research/methodology.js');
const enc = encodeURIComponent;
const clone = (x) => JSON.parse(JSON.stringify(x));
const byAttr = (root, name, value) => root.query((e) => e.getAttribute && e.getAttribute(name) === value);
function annBlock(over = {}) {
  return {kind: 'plan', docId: 'DOC-0042', registered: true, scope: 'DOC-0042', addressPrefix: 'DOC-0042', sha256: 'sha-cur', versionSeq: 1, matchedVersionSeq: 1, currentRecorded: true, versions: [{version_seq: 1, annotation_count: 1, source: 'external_snapshot'}], annotations: [], carriedOpen: [], capabilities: {annotate: true, batches: false, decide: false, recordVersion: true}, project_id: 'mockid', ...over};
}
function makeCtx({arg = '', params = '', api} = {}) {
  const invalidated = [], toasts = [];
  return {
    ctx: {
      project: 'mockid', arg, params: new URLSearchParams(params), api,
      post: async () => ({ok: true, data: {}}),
      invalidateProject: async (p) => { invalidated.push(p); },
      onToast: (m, o) => toasts.push([m, o]),
      state: {projects: [{id: 'mockid', name: 'Mock Project'}], features: {}},
    },
    invalidated, toasts,
  };
}
const fetchCalls = [];
globalThis.fetch = async (url, options) => { fetchCalls.push({url, options}); return {ok: true, status: 200, json: async () => ({ok: true, data: {}})}; };

// ---- PlanDocPage: annotations=1 fetch, parallel bundle, unrecorded current --
const bundle = {decisions: [], results: [], evidence: [], execPlans: [], runs: [], analysisDocs: [], related: [], openItems: [], deviations: [], findings: {items: []}};
function planEnv(over = {}) {
  return {
    plan: {id: 'PLAN-900A', title: 'PLAN-900A Demo', status: 'draft', sha256: 'abc123', path: 'plans/x.md', owner: null, reopenedOn: null, legacy: false, workflow: null},
    frontmatter: {}, gates: {known: false, next: [], currentUnmet: []},
    html: '<h2 id="s1">Section</h2><p>plan body words</p>', display: {},
    annotation: annBlock({kind: 'plan', versionSeq: null, matchedVersionSeq: null, currentRecorded: false, versions: [{version_seq: 1, annotation_count: 1, source: 'external_snapshot'}]}),
    ...over,
  };
}
{
  const calls = [];
  const api = async (path, params, opts) => {
    calls.push({path, params, opts});
    if (path.endsWith('/bundle')) return {ok: true, data: clone(bundle), warnings: []};
    return {ok: true, data: planEnv()};
  };
  const {ctx, invalidated} = makeCtx({arg: 'PLAN-900A', api});
  const page = new PlanDocPage(ctx);
  document.body.append(page.node);
  await page.start();
  await settle();
  const shown = calls.find(c => c.path.endsWith('/plans/PLAN-900A'));
  assert.ok(shown, 'plan fetch issued');
  assert.equal(shown.params.annotations, '1', 'plan fetch asks for annotations');
  assert.ok(calls.some(c => c.path.endsWith('/plans/PLAN-900A/bundle')), 'bundle fetched in parallel');
  assert.equal(page.node.byClass('prose').length, 1, 'single prose mount');
  assert.equal(page.node.byClass('plan-head').length, 1, 'plan head in header');
  assert.equal(page.node.byClass('rail').length, 1, 'context rail mounted');
  // Unrecorded current: selector entry selected, record button offered.
  const toolbar = page.node.byClass('doc-version-toolbar')[0];
  assert.ok(toolbar, 'version toolbar present');
  const options = toolbar.byTag('option');
  assert.deepEqual(options.map(o => o.getAttribute('value')), ['1', 'current']);
  assert.equal(options[1].hasAttribute('selected'), true, 'current (not recorded) selected');
  assert.equal(page.node.byClass('doc-record-version').length, 1, 'record-version button shown');
  // Create writes to documents/plan/{ident}/annotations with the token header.
  await page.makeWrite()('annotations', {body: 'hi', anchor: {exact: 'plan body'}, expectedSha256: 'sha-cur', kind: 'comment'});
  const create = fetchCalls.at(-1);
  assert.equal(create.url, '/api/research/projects/mockid/documents/plan/PLAN-900A/annotations');
  assert.equal(create.options.headers['X-Expnote-Token'], 'tok123');
  assert.deepEqual(JSON.parse(create.options.body), {body: 'hi', anchor: {exact: 'plan body'}, expectedSha256: 'sha-cur', kind: 'comment'});
  assert.deepEqual(invalidated, ['mockid'], 'write invalidated the project');
  // Record this version: POST versions, then reload bypassing the cache.
  const apiBefore = calls.length;
  page.node.byClass('doc-record-version')[0].dispatch('click');
  await settle(8);
  const rec = fetchCalls.find(c => c.url.endsWith('/documents/plan/PLAN-900A/versions'));
  assert.ok(rec, 'record-version POST to documents base');
  assert.deepEqual(JSON.parse(rec.options.body), {expectedSha256: 'sha-cur'});
  assert.equal(calls[apiBefore].opts.cacheMode, 'bypass', 'reload after record bypasses cache');
  page.destroy();
  // Overview annotations are published at once: no "Ask now" route here.
  assert.equal(page.askPath(), null, 'no Ask now on an Overview document');
  assert.equal(page.annotatorAdapter({}).askPath, null, 'adapter hides Ask now');
  assert.equal(page.annotatorAdapter({}).sendsIntent, true, 'the composer sends the intent with the annotation');
  console.log('plan leaf: annotations fetch, bundle, unrecorded current, create + record-version passed');
}
// Historical version: ?v=1 fetch param, no record button, not readonly-selected current.
{
  const calls = [];
  const api = async (path, params, opts) => {
    calls.push({path, params, opts});
    if (path.endsWith('/bundle')) return {ok: true, data: clone(bundle), warnings: []};
    return {ok: true, data: planEnv({annotation: annBlock({kind: 'plan', versionSeq: 1, currentRecorded: false, capabilities: {annotate: false, batches: false, decide: false, recordVersion: false, readonlyReason: 'historical version'}})})};
  };
  const {ctx} = makeCtx({arg: 'PLAN-900A', params: 'v=1', api});
  const page = new PlanDocPage(ctx);
  document.body.append(page.node);
  await page.start();
  await settle();
  const shown = calls.find(c => c.path.endsWith('/plans/PLAN-900A'));
  assert.equal(shown.params.version, '1', 'historical fetch carries version=N');
  assert.equal(page.node.byClass('doc-record-version').length, 0, 'no record button on a historical version');
  page.destroy();
  console.log('plan leaf historical: version param + no record button passed');
}

// ---- EvidenceDocPage: ev route with annotations=1, evDetail sections kept --
{
  const calls = [];
  const evEnv = {
    ev: {stem: 'EV--PLAN-900A demo', status: 'labelled', labelState: 'na', labelTable: null, figures: [], figureUrls: [], endpointTable: null, frontmatter: {}, runs: [], history: [], remark: null, html: '<h2 id="e1">Evidence</h2><p>evidence body words</p>', sha256: 'def456', reviewRequired: false, plan: 'PLAN-900A'},
    display: {},
    annotation: annBlock({kind: 'evidence', docId: 'DOC-0043', scope: 'DOC-0043'}),
  };
  const api = async (path, params, opts) => { calls.push({path, params, opts}); return {ok: true, data: clone(evEnv)}; };
  const {ctx} = makeCtx({arg: 'EV--PLAN-900A demo', api});
  const page = new EvidenceDocPage(ctx);
  document.body.append(page.node);
  await page.start();
  await settle();
  assert.equal(calls[0].path, `/projects/mockid/ev/${enc('EV--PLAN-900A demo')}`);
  assert.equal(calls[0].params.annotations, '1', 'evidence fetch asks for annotations');
  assert.equal(page.node.byClass('prose').length, 1, 'single prose mount (no page-text duplicate)');
  assert.ok(byAttr(page.node, 'id', 'figures').length, 'figures section kept');
  assert.ok(byAttr(page.node, 'id', 'labels').length, 'labels section kept');
  assert.equal(page.node.byClass('review-reader').length, 1, 'evidence keeps the shared review reader');
  assert.equal(page.writeBase(), '/projects/mockid/documents/evidence/' + enc('EV--PLAN-900A demo'));
  assert.equal(page.createPath(), 'annotations');
  page.destroy();
  console.log('evidence leaf: annotations fetch, sections, single prose passed');
}
// ---- ResultDocPage / AnalysisDocPage: note route, aside, review panel slot --
function noteEnv(type, stem, kind, docId) {
  return {
    note: {type, stem, title: 'Note title', status: 'confirmed', path: 'notes/x.md', sha256: '789abc', frontmatter: {}, planRevision: null},
    html: '<h2 id="n1">Body</h2><p>note body words</p>', backlinks: [], history: [],
    annotation: annBlock({kind, docId, scope: docId, addressPrefix: docId}),
  };
}
{
  const calls = [];
  const api = async (path, params, opts) => { calls.push({path, params, opts}); return {ok: true, data: noteEnv('result', 'RES--PLAN-900A read', 'result', 'DOC-0044')}; };
  const {ctx} = makeCtx({arg: 'RES--PLAN-900A read', api});
  const page = new ResultDocPage(ctx);
  document.body.append(page.node);
  await page.start();
  await settle();
  assert.equal(calls[0].params.annotations, '1', 'result fetch asks for annotations');
  assert.equal(calls[0].path, `/projects/mockid/note/${enc('RES--PLAN-900A read')}`);
  assert.equal(page.node.byClass('prose').length, 1, 'single prose mount');
  assert.equal(page.node.byClass('overview-doc-aside').length, 1, 'aside sections kept below the reader');
  assert.equal(page.node.byClass('review-reader').length, 1, 'result keeps the shared review reader');
  assert.equal(page.writeBase(), '/projects/mockid/documents/result/' + enc('RES--PLAN-900A read'));
  page.destroy();
  console.log('result leaf: annotations fetch, aside, review reader passed');
}
{
  const calls = [];
  const api = async (path, params, opts) => { calls.push({path, params, opts}); return {ok: true, data: noteEnv('research-analysis', 'Toy guide', 'analysis', 'DOC-0045')}; };
  const {ctx} = makeCtx({arg: 'Toy guide', api});
  const page = new AnalysisDocPage(ctx);
  document.body.append(page.node);
  await page.start();
  await settle();
  assert.equal(calls[0].params.annotations, '1', 'analysis fetch asks for annotations');
  assert.equal(page.writeBase(), '/projects/mockid/documents/analysis/Toy%20guide');
  assert.equal(page.node.byClass('prose').length, 1, 'single prose mount');
  page.destroy();
  console.log('analysis leaf: annotations fetch + write base passed');
}
// ---- Result ?review=1: legacy review view, never annotations=1 ----
{
  const calls = [];
  const api = async (path, params, opts) => {
    calls.push({path, params});
    return {ok: true, data: {note: {type: 'result', stem: 'RES--PLAN-900A read', title: 'Result title', status: 'first-read', path: 'results/x.md', sha256: '789abc', frontmatter: {}}, html: '<p>current source words</p>', revisionHtml: '<p>submitted version words</p>', backlinks: [], history: []}};
  };
  const {ctx} = makeCtx({arg: 'RES--PLAN-900A read', params: 'review=1', api});
  const view = await PAGES.note(ctx);
  await settle();
  assert.ok(calls.every(c => !c.params || c.params.annotations === undefined), 'review view never sends annotations=1: ' + JSON.stringify(calls));
  assert.match(view.node.textContent, /submitted version words/);
  assert.equal(view.node.byClass('prose').length, 1, 'review view single prose mount');
  assert.equal(view.node.byClass('annotation-card').length, 0, 'no annotator on the review view');
  console.log('result review view: no annotations request passed');
}

// ---- Methodology document page: disc.* labels, legacy classes, ?ann= address ----
{
  const docPayload = {
    doc_id: 'DOC-0001', round_id: 'toy1', title: 'Doc title', doc_kind: 'summary',
    versionSeq: 2, current_version_seq: 2,
    versions: [{version_seq: 1, annotation_count: 0}, {version_seq: 2, annotation_count: 1}],
    html: '<h2 id="a1">Alpha</h2><p>method body words</p>', anchorLayout: 0,
    annotationIndex: [], decisions: [], records: [],
    annotations: [{id: 'ANN-0007', label: 'ANN-1', address: 'DOC-0001/ANN-1', legacyId: 'ANN-0007', status: 'open', version: 2, body: 'meth note', anchor: {exact: 'method body'}, replies: []}],
    carriedOpen: [], capabilities: {annotate: true, batches: true, decide: true},
    sha256: 'sha-m', topic_docs: [], provenance: {}, sectionTarget: null,
  };
  const api = async () => ({ok: true, data: clone(docPayload)});
  const {ctx} = makeCtx({arg: 'doc/DOC-0001', params: 'ann=' + enc('DOC-0001/ANN-1'), api});
  const view = await PAGES.methodology(ctx);
  document.body.append(view.node);
  await settle(8);
  const node = view.node;
  assert.equal(node.byClass('prose').length, 1, 'methodology doc single prose mount');
  assert.equal(node.byClass('discuss-outline-side').length, 1, 'legacy outline class kept');
  assert.equal(node.byClass('discussion-diff-slot').length, 1, 'legacy diff slot class kept');
  const toolbar = node.byClass('doc-version-toolbar')[0];
  assert.ok(toolbar, 'version toolbar present');
  assert.equal(toolbar.byTag('option').length, 2, 'disc version options only (no current entry: recorded)');
  const card = byAttr(node, 'id', 'ANN-0007')[0];
  assert.ok(card, 'annotation card mounted by internal id');
  assert.equal(card.scrolledIntoView, true, '?ann= by percent-encoded address scrolled to the card');
  console.log('methodology doc: disc labels, legacy classes, ?ann= address passed');
}
// ---- Record page redirect: Overview annotation -> its document page ----
{
  const moved = [];
  globalThis.window = globalThis;
  globalThis.history = {replaceState: (_s, _t, url) => moved.push(String(url))};
  // The shape methodology_cli.show_record returns (pageTarget from
  // methodology_views.doc_page_target).
  const recPayload = {
    record: {id: 'ANN-0009', kind: 'annotation', doc_id: 'DOC-0042', version_seq: 2, local_no: 1, topic_id: null, status: 'open', body: 'plan note',
      address: 'DOC-0042/ANN-1', localNo: 1, scope: {kind: 'doc', id: 'DOC-0042'}},
    pageTarget: {kind: 'plan', docKind: 'plan', docId: 'DOC-0042', ident: 'PLAN-900A', path: 'plan/PLAN-900A',
      href: `#/p/mockid/plan/PLAN-900A?v=2&ann=${enc('DOC-0042/ANN-1')}`, versionSeq: 2, ann: 'DOC-0042/ANN-1'},
    archive: null, replies: [], links: {out: [], in: []}, sources: [], history: [], words: [], supersededBy: [],
  };
  const api = async (path) => {
    if (path.endsWith('/records/ANN-0009')) return {ok: true, data: clone(recPayload)};
    if (path.endsWith('/plans/PLAN-900A/bundle')) return {ok: true, data: clone(bundle), warnings: []};
    if (path.endsWith('/plans/PLAN-900A')) return {ok: true, data: planEnv()};
    throw new Error('unexpected ' + path);
  };
  const {ctx} = makeCtx({arg: 'ANN-0009', api});
  const view = await PAGES.m(ctx);
  await settle(8);
  assert.deepEqual(moved, [`#/p/mockid/plan/PLAN-900A?v=2&ann=${enc('DOC-0042/ANN-1')}`], 'replaceState to the plan page with version + address');
  assert.equal(view.node.byClass('plan-head').length, 1, 'the document page is rendered, not the record');
  console.log('record redirect: replaceState + doc page render passed');
  // A discussion-doc annotation keeps its record page even though its
  // payload carries a (methodology) pageTarget.
  const disc = {record: {id: 'ANN-0010', kind: 'annotation', doc_id: 'DOC-0001', topic_id: 'T1', status: 'open', body: 'x'},
    pageTarget: {kind: 'methodology', docKind: 'proposal', docId: 'DOC-0001', href: '#/p/mockid/methodology/doc/DOC-0001'}};
  assert.equal(annotationDocTarget('mockid', disc.record, disc), null, 'discussion annotation: no redirect');
}
// ---- Cache: an Overview write fences the cached annotated GET (request.js) ----
{
  const {fetchJson, fetchJsonCached, clearNavCache} = await import('/research/request.js');
  const {isNavCacheable} = await import('/research/request.js');
  clearNavCache();
  const url = '/api/research/projects/cacheproj/plans/PLAN-1?annotations=1';
  assert.equal(isNavCacheable(url), true, 'annotated plan GET is nav-cacheable');
  assert.equal(isNavCacheable('/api/research/projects/cacheproj/documents/plan/PLAN-1/diff?from=1&to=current'), false, 'documents diff GET is not cached');
  const gets = [];
  globalThis.fetch = async (u, opts) => {
    const method = String(opts?.method || 'GET').toUpperCase();
    if (method === 'GET') gets.push(u);
    return {ok: true, status: 200, json: async () => ({ok: true, data: {v: gets.length}})};
  };
  await fetchJsonCached(url);
  await fetchJsonCached(url);
  assert.equal(gets.length, 1, 'second read served from cache');
  await fetchJson('/api/research/projects/cacheproj/documents/plan/PLAN-1/annotations', {method: 'POST', body: JSON.stringify({body: 'x'})});
  await fetchJsonCached(url);
  assert.equal(gets.length, 2, 'write invalidated the project generation: refetch');
  clearNavCache();
  console.log('cache: overview write fences cached annotated GET passed');
}
console.log('ok');
// Every check above has run. A detached test page keeps retrying its
// annotator mount for 10 s (doc-page.js), so leave instead of waiting.
process.exit(0);
