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
import {readFileSync} from 'node:fs';
import {Element_, Text_, installDom} from './dom_shim.mjs';
const dom = installDom();
const settle = async (n = 4) => { for (let i = 0; i < n; i++) await new Promise(r => setTimeout(r, 0)); };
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
globalThis.IntersectionObserver = class { constructor(cb) { this.callback = cb; } observe() {} disconnect() { this.disconnected = true; } };
globalThis.MutationObserver = class { observe() {} disconnect() { this.disconnected = true; } };
globalThis.getComputedStyle = () => ({display: 'block', visibility: 'visible', userSelect: 'auto', overflow: 'visible', overflowX: 'visible', overflowY: 'visible'});
globalThis.innerWidth = 1200; globalThis.innerHeight = 800;
document.compatMode = 'CSS1Compat';
dom.setToken('tok123');
const {PAGES, PlanDocPage, EvidenceDocPage, ResultDocPage, AnalysisDocPage, ExecPlanDocPage} = await import('/research/pages.js');
const {annotationDocTarget} = await import('/research/methodology.js');
const enc = encodeURIComponent;
const clone = (x) => JSON.parse(JSON.stringify(x));
const byAttr = (root, name, value) => root.query((e) => e.getAttribute && e.getAttribute(name) === value);
function annBlock(over = {}) {
  return {kind: 'plan', docId: 'DOC-0042', registered: true, scope: 'DOC-0042', addressPrefix: 'DOC-0042', sha256: 'sha-cur', versionSeq: 1, matchedVersionSeq: 1, currentRecorded: true, versions: [{version_seq: 1, annotation_count: 1, source: 'external_snapshot'}], annotations: [], carriedOpen: [], capabilities: {annotate: true}, project_id: 'mockid', ...over};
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
// The foot of a page (DocumentReaderPage.footSections): one card that ends the reading
// column, under the text; nothing follows the reader. The files kept with a page
// (attachmentsOf) are a row of it, whatever the page family.
const files = [{name: 'fig.png', role: 'figure', size: 2048, href: '/files/fig.png', available: true}];
function assertFilesInMain(node, what) {
  const found = byAttr(node, 'id', 'attachments');
  assert.equal(found.length, 1, `${what}: one attachments section`);
  const foot = node.byClass('doc-foot');
  assert.equal(foot.length, 1, `${what}: one foot`);
  assert.equal(node.byClass('doc-main')[0].children.at(-1), foot[0], `${what}: the foot ends the reading column`);
  assert.equal(found[0].parentNode, foot[0], `${what}: attachments are a row of the foot`);
  const last = node.children.at(-1);
  assert.ok(last.byClass('doc-main').length, `${what}: nothing follows the reader`);
}
const footTitles = (node) => node.byClass('doc-foot')[0].children.map(row => row.byTag('h2')[0].textContent);
// The image-review shell (DocumentReaderPage.reviewShell) holds the whole reader.
const inShell = (node) => node.byClass('review-reader').length === 1 && node.byClass('review-reader')[0].byClass('doc-reader').length === 1;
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
    return {ok: true, data: planEnv({attachments: files})};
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
  const planHead = page.node.byClass('plan-head')[0];
  assert.deepEqual(planHead.byClass('crumbs')[0].byTag('a').map(a => [a.getAttribute('href'), a.textContent]),
    [['#/', 'Research'], ['#/p/mockid/plans', 'Mock Project']], 'the project crumb leads to the plans dashboard');
  const planTitle = planHead.byTag('h1')[0];
  assert.equal(planTitle.getAttribute('class'), 'plan-h1');
  assert.deepEqual(planTitle.byTag('span').map(el => el.getAttribute('class')), ['tick', 'pid', 'ptitle']);
  assert.equal(page.node.byClass('rail').length, 1, 'context rail mounted');
  const side = page.node.byClass('plan-side')[0];
  assert.deepEqual(['rail', 'annotation-panel'].map(cls => side.byClass(cls).length), [1, 1], 'the rail and the annotations share one column');
  assertFilesInMain(page.node, 'plan');
  assert.equal(page.node.byClass('review-reader').length, 0, 'a plan reads outside the image-review shell');
  // Unrecorded current: selector entry selected, record button offered.
  const toolbar = page.node.byClass('doc-version-toolbar')[0];
  assert.ok(toolbar, 'version toolbar present');
  const options = toolbar.byTag('option');
  assert.deepEqual(options.map(o => o.getAttribute('value')), ['1', 'current']);
  assert.equal(options[1].hasAttribute('selected'), true, 'current (not recorded) selected');
  assert.deepEqual(page.node.byClass('doc-record-version').map(b => b.getAttribute('data-mode')), ['amend', 'new-version'], 'both record choices shown');
  // Create writes to documents/plan/{ident}/annotations with the token header.
  await page.makeWrite()('annotations', {body: 'hi', anchor: {exact: 'plan body'}, expectedSha256: 'sha-cur', kind: 'comment'});
  const create = fetchCalls.at(-1);
  assert.equal(create.url, '/api/research/projects/mockid/documents/plan/PLAN-900A/annotations');
  assert.equal(create.options.headers['X-Expnote-Token'], 'tok123');
  assert.deepEqual(JSON.parse(create.options.body), {body: 'hi', anchor: {exact: 'plan body'}, expectedSha256: 'sha-cur', kind: 'comment'});
  assert.deepEqual(invalidated, ['mockid'], 'write invalidated the project');
  // Record this version: POST versions, then reload bypassing the cache.
  const apiBefore = calls.length;
  page.node.byClass('doc-record-version')[1].dispatch('click');
  await settle(8);
  const rec = fetchCalls.find(c => c.url.endsWith('/documents/plan/PLAN-900A/versions'));
  assert.ok(rec, 'record-version POST to documents base');
  assert.deepEqual(JSON.parse(rec.options.body), {expectedSha256: 'sha-cur', mode: 'new-version'});
  assert.equal(calls[apiBefore].opts.cacheMode, 'bypass', 'reload after record bypasses cache');
  page.destroy();
  // Overview annotations are published at once: Ask now and Save note
  // create on the documents route with the intent (no asks route here).
  assert.deepEqual(page.annotatorAdapter({}).annotations.intents, ['question', 'comment', 'revision', 'research']);
  // An annotation is made on the version the reader sees: the shown version
  // reaches the annotator, which sends it with each create.
  const shownEnv = planEnv({annotation: annBlock({versionSeq: 1})});
  assert.equal(page.annotatorData(shownEnv).versionSeq, 1);
  assert.equal(page.annotatorData(planEnv()).versionSeq, null, 'the unrecorded current body has none');
  await page.annotatorAdapter(shownEnv).send('revision', {body: 'hi', anchor: {exact: 'plan body'}, expectedSha256: 'sha-cur', versionSeq: 1});
  assert.equal(fetchCalls.at(-1).url, '/api/research/projects/mockid/documents/plan/PLAN-900A/annotations');
  assert.deepEqual(JSON.parse(fetchCalls.at(-1).options.body), {body: 'hi', anchor: {exact: 'plan body'}, expectedSha256: 'sha-cur', versionSeq: 1, intent: 'revision'});
  console.log('plan leaf: annotations fetch, bundle, unrecorded current, create + record-version passed');
}
// Historical version: ?v=1 fetch param, no record button, not readonly-selected current.
{
  const calls = [];
  const api = async (path, params, opts) => {
    calls.push({path, params, opts});
    if (path.endsWith('/bundle')) return {ok: true, data: clone(bundle), warnings: []};
    return {ok: true, data: planEnv({annotation: annBlock({kind: 'plan', versionSeq: 1, currentRecorded: false, capabilities: {annotate: false, readonlyReason: 'historical version'}})})};
  };
  const {ctx} = makeCtx({arg: 'PLAN-900A', params: 'v=1', api});
  const page = new PlanDocPage(ctx);
  document.body.append(page.node);
  await page.start();
  await settle();
  const shown = calls.find(c => c.path.endsWith('/plans/PLAN-900A'));
  assert.equal(shown.params.version, '1', 'historical fetch carries version=N');
  assert.equal(page.node.byClass('doc-record-version').length, 0, 'no record button on a historical version');
  // The older-version banner (VersionedDocPage.versionBanners) sits under the version toolbar.
  const kids = page.node.children.map(n => (n.getAttribute('class') || '').split(/\s+/));
  const at = kids.findIndex(c => c.includes('discussion-archived'));
  assert.ok(at > 0 && kids[at - 1].includes('doc-version-toolbar'), 'the older-version banner sits under the toolbar');
  assert.equal(page.node.byClass('discussion-archived')[0].byTag('a')[0].getAttribute('href'), page.hrefForVersion('current', page.env));
  page.destroy();
  console.log('plan leaf historical: version param + no record button + older-version banner passed');
}

// ---- EvidenceDocPage: ev route with annotations=1, evDetail sections kept --
{
  const calls = [];
  const evEnv = {
    ev: {stem: 'EV--PLAN-900A demo', status: 'labelled', labelState: 'na', labelTable: null, figures: [], figureUrls: [], endpointTable: null, frontmatter: {}, runs: [], history: [], remark: null, html: '<h2 id="e1">Evidence</h2><p>evidence body words</p>', sha256: 'def456', reviewRequired: false, plan: 'PLAN-900A'},
    display: {},
    annotation: annBlock({kind: 'evidence', docId: 'DOC-0043', scope: 'DOC-0043'}),
    attachments: files,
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
  assert.ok(inShell(page.node), 'evidence reads inside the shared review shell');
  assertFilesInMain(page.node, 'evidence');
  // A section with nothing in it says so on its row: there is nothing to unfold.
  for (const id of ['figures', 'endpoints']) assert.equal(byAttr(page.node, 'id', id)[0].tagName, 'DIV', `${id}: a plain row when empty`);
  assert.equal(byAttr(page.node, 'id', 'labels')[0].tagName, 'DETAILS');
  assert.match(page.node.byClass('review-reader')[0].textContent, /evidence body words/, 'the body is on the page');
  assert.equal(page.writeBase(), '/projects/mockid/documents/evidence/' + enc('EV--PLAN-900A demo'));
  assert.equal(page.createPath(), 'annotations');
  page.destroy();
  console.log('evidence leaf: annotations fetch, sections, single prose passed');
}
// The evidence preview (evDetail, not a reader page) keeps its attachments after the
// evidence sections, where the evidence page's reader places them.
{
  const {evDetail} = await import('/research/detail.js');
  const ev = {id: 'EV-PLAN-900A-2', stem: 'EV--x', title: 'T', status: 'labelled', labelState: 'na', labelTable: null, figures: [], frontmatter: {}, runs: [], sha256: 'def456', reviewRequired: false, html: '<p>preview words</p>'};
  const node = evDetail({project: 'mockid'}, {ev, display: {}, attachments: files});
  assert.ok(node.getAttribute('class').split(/\s+/).includes('review-reader'), 'the preview composes the review shell itself');
  assert.deepEqual(node.byClass('detail')[0].children.map(c => c.getAttribute('id')).slice(-2), ['attachments', 'text']);
  console.log('evidence preview: attachments after the sections passed');
}
// The head shows the page's title; a page without labels says why.
{
  const {evDetailParts} = await import('/research/detail.js');
  const ev = {id: 'EV-PLAN-900A-2', stem: 'EV--file name', title: 'Audit of the logs', status: 'label-na', labelState: 'na', labelNaReason: 'no figure to read', labelTable: null, figures: [], frontmatter: {}, runs: [], sha256: 'def456'};
  const {head, labelSection} = evDetailParts({project: 'mockid'}, {ev, display: {}});
  assert.equal(head.byClass('detail-title')[0].textContent, 'Audit of the logs');
  assert.match(labelSection.byClass('label-na-reason')[0].textContent, /no figure to read/);
  assert.equal(labelSection.byClass('empty').length, 0, 'the reason replaces the empty state');
  const plain = evDetailParts({project: 'mockid'}, {ev: {...ev, title: undefined, labelNaReason: null}, display: {}});
  assert.equal(plain.head.byClass('detail-title')[0].textContent, 'EV--file name');
  assert.equal(plain.labelSection.byClass('label-na-reason').length, 0);
  console.log('evidence head and label-na reason passed');
}
// A stored page is addressed and shown by its plan-owned id, never by its DOC number.
{
  const id = 'EV-PLAN-900A-1', stem = 'EV--PLAN-900A demo', path = 'Study/@docs/DOC-0043.md';
  const ev = {id, stem, path, status: 'labelled', labelState: 'na', labelTable: null, figures: [], figureUrls: [], endpointTable: null, frontmatter: {}, runs: [], history: [], remark: null, html: '<p>words</p>', sha256: 'def456', reviewRequired: false, plan: 'PLAN-900A', appendix: {id: `${id}-A`, stem: `Appendix ${stem}`, path: 'Study/@docs/DOC-0044.md'}};
  const label = {pageLabel: id};
  const evPage = new EvidenceDocPage(makeCtx({arg: stem, api: async () => ({ok: true, data: {ev, display: {}, annotation: annBlock({kind: 'evidence', docId: 'DOC-0043', scope: 'DOC-0043', ...label})}})}).ctx);
  document.body.append(evPage.node);
  await evPage.start();
  await settle();
  assert.equal(evPage.hrefBase({ev}), `#/p/mockid/ev/${id}`);
  assert.ok(evPage.node.textContent.includes(id), 'the head names the page');
  assert.ok(evPage.node.byTag('a').some(a => a.getAttribute('href') === `#/p/mockid/note/${id}-A`), 'the appendix link uses its id');
  assert.doesNotMatch(evPage.node.textContent, /DOC-/);
  evPage.destroy();
  const env = noteEnv('result', 'RES--PLAN-900A read', 'result', 'DOC-0045');
  Object.assign(env.note, {id: 'RES-PLAN-900A', path: 'Study/@docs/DOC-0045.md', pathLabel: 'RES-PLAN-900A'});
  const resPage = new ResultDocPage(makeCtx({arg: 'RES--PLAN-900A read', api: async () => ({ok: true, data: env})}).ctx);
  document.body.append(resPage.node);
  await resPage.start();
  await settle();
  assert.match(resPage.node.textContent, /RES-PLAN-900A/);
  assert.doesNotMatch(resPage.node.textContent, /@docs|DOC-/);
  resPage.destroy();
  console.log('plan-owned ids: evidence address, appendix link, no DOC number passed');
}
// Evidence links carry the id; a selection in the list may name the page by id or stem.
{
  const {todoTarget} = await import('/research/detail.js');
  const id = 'EV-PLAN-900A-1', stem = 'EV--PLAN-900A 演示 page：scores、notes', bare = 'EV--PLAN-900A file page';
  const at = (t) => todoTarget({project: 'mockid'}, t);
  assert.equal(at({kind: 'ev-unlabelled', ref: stem, pageId: id}), `#/p/mockid/ev/${id}`);
  assert.equal(at({kind: 'ev-unlabelled', ref: bare}), `#/p/mockid/ev/${enc(bare)}`);
  assert.equal(at({kind: 'res-awaiting-review', ref: 'RES-PLAN-900A'}), '#/p/mockid/note/RES-PLAN-900A', 'a plan page item carries no stem');
  const wide = globalThis.matchMedia;
  globalThis.matchMedia = window.matchMedia = () => ({matches: true, addEventListener() {}, removeEventListener() {}});
  const item = (over) => ({status: 'rendered', labelState: 'empty', labelTable: null, figures: [], endpointTable: null, frontmatter: {}, runs: [], sha256: 'def456', reviewRequired: false, plan: 'PLAN-900A', ...over});
  const rows = [item({id: null, stem: bare}), item({id, stem})];
  for (const [sel, key] of [[id, id], [stem, id], [bare, bare]]) {
    const loads = [];
    const api = async (path) => {
      if (path.endsWith('/ev')) return {ok: true, data: {ev: rows, display: {}}};
      if (!path.includes('/ev/')) return {ok: true, data: {plans: []}};
      loads.push(path);
      return {ok: true, data: {ev: {...rows[1], html: '<p>pane words</p>'}, display: {}}};
    };
    const {ctx} = makeCtx({params: new URLSearchParams({sel}).toString(), api});
    const view = await PAGES.ev(ctx);
    await settle(8);
    const current = byAttr(view.node, 'aria-current', 'true').map((e) => e.getAttribute('data-id'));
    assert.deepEqual(current, [key], `sel=${sel} marks its row`);
    assert.deepEqual(loads, [`/projects/mockid/ev/${enc(key)}`]);
    assert.match(view.node.byClass('preview-body')[0].textContent, /pane words/);
    assert.equal(view.node.byClass('open-full')[0].getAttribute('href'), `#/p/mockid/ev/${enc(key)}`);
  }
  globalThis.matchMedia = window.matchMedia = wide;
  console.log('evidence links and list selection: id and stem passed');
}
// ---- ResultDocPage / AnalysisDocPage: note route, foot, review panel slot --
function noteEnv(type, stem, kind, docId) {
  return {
    note: {type, stem, title: 'Note title', status: 'confirmed', path: 'notes/x.md', sha256: '789abc', frontmatter: {}, planRevision: null},
    html: '<h2 id="n1">Body</h2><p>note body words</p>', backlinks: [], history: [],
    annotation: annBlock({kind, docId, scope: docId, addressPrefix: docId}), attachments: files,
  };
}
{
  const calls = [];
  const api = async (path, params, opts) => { calls.push({path, params, opts}); return {ok: true, data: env}; };
  const env = noteEnv('result', 'RES--PLAN-900A read', 'result', 'DOC-0044');
  Object.assign(env, {history: ['aaa111', 'bbb222'], backlinks: [{stem: 'Toy guide', href: '#/p/mockid/note/Toy%20guide', type: 'analysis'}], madeUnder: {plan: 'PLAN-900A', version: 1, latest: 1, current: true, later: []}});
  env.note.frontmatter = {type: 'result', reviewed_by: 'user'};
  const {ctx} = makeCtx({arg: 'RES--PLAN-900A read', api});
  const page = new ResultDocPage(ctx);
  document.body.append(page.node);
  await page.start();
  await settle();
  assert.equal(calls[0].params.annotations, '1', 'result fetch asks for annotations');
  assert.equal(calls[0].path, `/projects/mockid/note/${enc('RES--PLAN-900A read')}`);
  assert.equal(page.node.byClass('prose').length, 1, 'single prose mount');
  assert.deepEqual(footTitles(page.node), ['Review', 'Plan version', 'Attachments', 'Previous revisions', 'Linked from', 'Frontmatter']);
  const rows = page.node.byClass('doc-foot')[0].children;
  assert.deepEqual(rows.map(row => row.tagName), ['DETAILS', 'DIV', 'DETAILS', 'DETAILS', 'DETAILS', 'DETAILS'], 'one value is shown on its row');
  assert.ok(inShell(page.node), 'result reads inside the shared review shell');
  assertFilesInMain(page.node, 'result');
  assert.match(page.node.byClass('review-reader')[0].textContent, /note body words/, 'the body is on the page');
  assert.equal(page.writeBase(), '/projects/mockid/documents/result/' + enc('RES--PLAN-900A read'));
  page.destroy();
  console.log('result leaf: annotations fetch, foot, review reader passed');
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
  assertFilesInMain(page.node, 'analysis');
  assert.deepEqual(footTitles(page.node), ['Attachments', 'Linked from', 'Frontmatter']);
  assert.equal(page.node.byClass('doc-foot')[0].byTag('details').length, 1, 'no backlinks, no frontmatter: said on the row, nothing to unfold');
  assert.match(page.node.byClass('doc-foot')[0].textContent, /Nothing links here/);
  assert.equal(page.node.byClass('review-reader').length, 0, 'an analysis reads outside the image-review shell');
  const planLinks = (node) => node.byClass('page-head')[0].byClass('meta-line')[0].byTag('a').map(a => [a.getAttribute('href'), a.textContent]);
  assert.deepEqual(planLinks(page.node), [], 'no plan: none is shown');
  page.destroy();
  const owned = new AnalysisDocPage(makeCtx({arg: 'Toy guide', api: async () => ({ok: true, data: {...noteEnv('research-analysis', 'Toy guide', 'analysis', 'DOC-0045'), ownerPlan: {id: 'PLAN-001A', title: 'Toy plan'}}})}).ctx);
  document.body.append(owned.node);
  await owned.start();
  await settle();
  assert.deepEqual(planLinks(owned.node), [['#/p/mockid/plan/PLAN-001A', 'PLAN-001A']], 'the owning plan is linked in the header');
  owned.destroy();
  console.log('analysis leaf: annotations fetch + write base + attachments passed');
}
// The note route (`PAGES.note`, which reads the note once to choose its class) opens the version
// its address names. The version select shows what is on the page: a pick moves the address, and
// the page it opens draws its own select, so a declined or repeated pick never leaves it wrong.
for (const [type, kind] of [['result', 'result'], ['research-analysis', 'analysis'], ['exec-plan', 'plan']]) {
  const calls = [];
  const versions = [{version_seq: 1, annotation_count: 0}, {version_seq: 2, annotation_count: 0}];
  const api = async (path, params) => {
    calls.push(params);
    const seq = Number(params?.version || 2);
    const env = noteEnv(type, 'Toy guide', kind, 'DOC-0045');
    env.html = `<p>text of version ${seq}</p>`;
    env.annotation = {...env.annotation, versionSeq: seq, matchedVersionSeq: seq, versions, ...(seq < 2 ? {capabilities: {annotate: false, readonlyReason: 'historical version'}} : {})};
    return {ok: true, data: env};
  };
  const {ctx} = makeCtx({arg: 'Toy guide', params: 'v=1', api});
  const view = await PAGES.note(ctx);
  document.body.append(view.node);
  await settle();
  assert.deepEqual(calls, [{annotations: '1', version: '1'}], `${kind}: read once, at the version of the address`);
  assert.match(view.node.byClass('prose')[0].textContent, /text of version 1/, kind);
  assert.equal(view.node.byClass('doc-version-banner').length, 1, `${kind}: says it is an older version`);
  const select = view.node.byClass('doc-version-toolbar')[0].byTag('select')[0];
  const had = Object.getOwnPropertyDescriptor(globalThis, 'location');
  Object.defineProperty(globalThis, 'location', {configurable: true, writable: true, value: {hash: '#/p/mockid/note/Toy%20guide?v=1'}});
  select.value = '2';
  select.dispatch('change');
  assert.match(String(globalThis.location.hash), /\/note\/Toy%20guide$/, `${kind}: the current version is the plain page`);
  assert.equal(select.value, '1', `${kind}: until that page is drawn, the select names the text shown`);
  select.value = '1';
  select.dispatch('change');
  assert.match(String(globalThis.location.hash), /\?v=1$/, `${kind}: an older one is named in the address`);
  if (had) Object.defineProperty(globalThis, 'location', had); else delete globalThis.location;
  view.dispose();
}
console.log('note route: the version in the address passed');
// An exec-plan is stored under the plan kind but reads on the note page, with its annotations.
{
  const env = noteEnv('exec-plan', 'PLAN-900A-S1', 'plan', 'PLAN-900A-S1');
  env.note.planRevision = 'abc123def';
  const view = await PAGES.note(makeCtx({arg: 'PLAN-900A-S1', api: async () => ({ok: true, data: env})}).ctx);
  document.body.append(view.node);
  await settle();
  assert.ok(view.page instanceof ExecPlanDocPage, 'an annotatable leaf, not the plain reader');
  assert.equal(view.page.writeBase(), '/projects/mockid/documents/plan/PLAN-900A-S1');
  assert.equal(view.page.hrefForVersion(1, env), '#/p/mockid/note/PLAN-900A-S1?v=1');
  assert.equal(view.node.byClass('review-reader').length, 0, 'an exec-plan has no result review');
  assert.ok(view.node.byClass('doc-foot')[0].byTag('a').some(a => a.getAttribute('href') === '#/p/mockid/revision/abc123def'), 'the plan version it was frozen under stays in the foot');
  view.dispose();
  // The record page of the document opens the page the server names.
  const pageTarget = {kind: 'note', docKind: 'plan', docId: 'PLAN-900A-S1', ident: 'PLAN-900A-S1', path: 'note/PLAN-900A-S1', href: '#/p/mockid/note/PLAN-900A-S1?v=1', versionSeq: 1};
  const record = {id: 'PLAN-900A-S1', kind: 'document', doc_id: 'PLAN-900A-S1', doc_kind: 'plan', note_uid: 'PLAN-900A-S1'};
  const page = await PAGES.m(makeCtx({arg: 'PLAN-900A-S1', api: async () => ({ok: true, data: {record, pageTarget, links: {out: [], in: []}, sources: [], history: [], words: [], supersededBy: []}})}).ctx);
  const hrefs = page.node.byTag('a').map(a => String(a.getAttribute('href')));
  assert.ok(hrefs.some(href => href.startsWith('#/p/mockid/note/PLAN-900A-S1')), 'the record opens the note page');
  assert.ok(!hrefs.some(href => href.includes('/plan/PLAN-900A-S1')), 'never a plan page that does not exist');
  console.log('exec-plan leaf: note page, annotations, links passed');
}
// ---- A result waiting for the user's review says so on its own page ----
{
  const open = async (over = {}, params = '') => {
    const env = {...noteEnv('result', 'RES--PLAN-900A read', 'result', 'DOC-0044'), revisionHtml: '<p>submitted version words</p>', sourceChanged: false, ...over.env};
    Object.assign(env.note, {status: 'first-read', frontmatter: {status: 'first-read', deviation_impact: 'none'}}, over.note);
    Object.assign(env.annotation, over.annotation);
    const view = await PAGES.note(makeCtx({arg: 'RES--PLAN-900A read', params, api: async () => ({ok: true, data: env})}).ctx);
    document.body.append(view.node);
    await settle();
    return view;
  };
  const hrefs = (node) => node.byTag('a').map(a => a.getAttribute('href') || '');
  const status = (node) => node.byClass('page-head')[0].byClass('status')[0];

  const waiting = await open();
  assert.equal(waiting.node.byClass('res-review').length, 1, 'the page a result opens on carries the review card');
  assert.match(waiting.node.byClass('res-review')[0].textContent, /awaiting your review/i);
  assert.equal(waiting.node.byClass('res-review-changed').length, 0, 'the text is the submitted one: nothing to warn about');
  assert.equal(status(waiting.node).getAttribute('data-tone'), 'warn', 'the status is coloured as waiting for the user');
  assert.ok(!hrefs(waiting.node).some(href => href.includes('review=1')), 'the same text is not offered as a second page');
  assert.doesNotMatch(waiting.node.textContent, /Obsidian/, 'no storage is named');
  waiting.dispose();

  const changed = await open({env: {sourceChanged: true}});
  assert.equal(changed.node.byClass('res-review').length, 1, 'a changed text still waits for the review');
  assert.equal(changed.node.byClass('res-review-changed').length, 1, 'and says it is not the text submitted');
  assert.ok(hrefs(changed.node).some(href => href.endsWith('?review=1')), 'the submitted text is linked');
  assert.match(changed.node.textContent, /Submitted version/);
  assert.doesNotMatch(changed.node.textContent, /Obsidian/);
  changed.dispose();

  const older = await open({annotation: {versionSeq: 1, matchedVersionSeq: 1, versions: [{version_seq: 1, annotation_count: 0}, {version_seq: 2, annotation_count: 0}], capabilities: {annotate: false, readonlyReason: 'historical version'}}}, 'v=1');
  assert.equal(older.node.byClass('res-review').length, 0, 'an older version is not what the user reviews');
  older.dispose();

  const passed = await open({note: {status: 'confirmed', frontmatter: {status: 'confirmed', reviewed_by: 'user'}}});
  assert.equal(passed.node.byClass('res-review').length, 0, 'a confirmed result asks for nothing');
  assert.equal(status(passed.node).getAttribute('data-tone'), 'ok');
  passed.dispose();
  console.log('result review card: on the page itself passed');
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
    carriedOpen: [], capabilities: {annotate: true},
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
// ---- an approved plan: edited as a revision, approved on the same page, with its versions ----
window.addEventListener ||= () => {};
window.removeEventListener ||= () => {};
{
  const facts = {
    revision: 'f'.repeat(64), kind: 'text', reason: 'A slip', author: 'agent:model-x', flagged: true, detected: null, pageDrift: false, frontmatterDiff: '', unaffected: 'The old cell was a slip',
    changed: {ids: ['R1'], tables: ['1. Rules'], lines: [{section: '1. Rules', before: '5%', after: '8%', why: ['table', 'number']}], sections: ['1. Rules']},
    impact: null, labels: {}, runningDetails: {}, deliverables: null, stale: [], body: 'pending text\n', diff: '--- a\n+++ b\n@@ -1 +1 @@\n-old line\n+new line\n',
  };
  const pending = (over = {}) => ({revision: 'f'.repeat(64), decision: 'M-DEC-2', html: '<p>x</p>', revise: {...facts, ...over}, decisionRow: {id: 'M-DEC-2', number: 2, status: 'proposed', version: 3, source: 'db', submission: 'e'.repeat(64)}});
  // The route's own payload (test_plan_revise.py compares the two).
  const compared = JSON.parse(readFileSync(new URL('./plan_versions.fixture.json', import.meta.url), 'utf8')).diff;
  const versions = [
    {version: 1, revision: 'a'.repeat(64), kind: null, at: '2026-01-01T00:00:00Z', decision: 'M-DEC-1', reason: 'long approval text', author: null, confirmedOn: '2026-01-01', current: false},
    {version: 2, revision: 'b'.repeat(64), kind: 'text', at: '2026-01-02T00:00:00Z', decision: 'M-DEC-3', reason: 'Typo', author: 'user', confirmedOn: '2026-01-02', current: true},
  ];
  const caps = (over) => annBlock({kind: 'plan', capabilities: {annotate: true, edit: false, editLock: 'status_not_draft', revise: true, ...over}});
  const open = async (over, posts = []) => {
    const calls = [];
    const api = async (path, params) => {
      calls.push({path, params});
      if (path.endsWith('/bundle')) return {ok: true, data: clone(bundle), warnings: []};
      if (path.endsWith('/body')) return {ok: true, data: {body: 'approved text\n', sha256: 'sha-body'}};
      if (path.endsWith('/versions')) return {ok: true, data: {diff: compared}};
      return {ok: true, data: planEnv({annotation: caps(), submissions: [], versions, ...over})};
    };
    const {ctx} = makeCtx({arg: 'PLAN-900A', api});
    ctx.post = async (path, body) => { posts.push({path, body}); return {ok: true, data: {changes: []}}; };
    const page = new PlanDocPage(ctx);
    document.body.append(page.node);
    await page.start();
    await settle();
    return {page, calls};
  };
  const button = (page, cls) => page.node.byTag('button').filter(b => (b.getAttribute('class') || '').split(/\s+/).includes(cls));

  // Nothing pending: the form starts from the approved text and posts a proposal.
  let {page, calls} = await open();
  assert.match(button(page, 'doc-edit')[0].textContent, /revision|修订/);
  await page.beginEdit();
  const field = (name) => [...page.node.byTag('textarea'), ...page.node.byTag('input')].find(e => e.getAttribute('name') === name);
  assert.equal(field('body').value, 'approved text\n');
  field('body').value = 'fixed text\n';
  field('reason').value = 'Typo';
  fetchCalls.length = 0;
  await page._submit(page.env);
  await settle();
  const put = fetchCalls.find(c => c.url.endsWith('/plans/PLAN-900A/revise'));
  assert.equal(put.options.method, 'POST');
  assert.deepEqual(JSON.parse(put.options.body), {expectedSha256: 'sha-body', body: 'fixed text\n', reason: 'Typo'});
  assert.equal(page.isEditing(), false);
  // Version history, with a comparison on request.
  const rows = page.node.byClass('plan-versions')[0].byTag('li');
  assert.deepEqual(rows.map(r => r.getAttribute('data-version')), ['2', '1'], 'newest first');
  assert.doesNotMatch(rows[1].textContent, /long approval text/);
  button(page, 'version-compare')[0].dispatch('click');
  await settle();
  assert.deepEqual(calls.at(-1).params, {from: '1', to: '2'});
  assert.match(rows[0].byClass('diff')[0].textContent, /\+\| R1 \| Method A beats the baseline \| 8% \|/);
  page.destroy();

  // One pending: its facts, its diff and the buttons that decide it.
  const posts = [];
  ({page} = await open({submissions: [pending()]}, posts));
  const panel = page.node.byClass('pending-revision')[0];
  for (const text of [/model-x/, /A slip/, /R1/, /5%.*8%/, /The old cell was a slip/, /\+new line/]) assert.match(panel.textContent, text);
  assert.equal(panel.byClass('decision-actions').length, 1, 'Approve and Reject are on the page');
  panel.byClass('decision-actions')[0].byTag('button')[0].dispatch('click');
  await settle();
  assert.equal(posts[0].path, '/projects/mockid/decisions/M-DEC-2/approve');
  assert.equal(posts[0].body.version, 3);
  assert.equal(posts[0].body.submission, 'e'.repeat(64), 'the approval names what the page shows');
  await page.beginEdit();
  assert.equal(field('body').value, 'pending text\n', 'the pending text is edited further');
  assert.equal(page.savePayload(page._editSource, {body: 'b', reason: 'r', unaffected: ''}).decision, 'M-DEC-2');
  // The claim goes with the text it was made for; one typed for the new text stays.
  assert.equal(field('unaffected').value, 'The old cell was a slip');
  field('body').value = 'pending text, changed\n';
  field('body').dispatch('input');
  assert.equal(field('unaffected').value, '', 'an earlier claim does not carry over');
  field('unaffected').value = 'Also a slip';
  field('body').dispatch('input');
  assert.equal(field('unaffected').value, 'Also a slip');
  page.destroy();

  // What the tool detected is shown as its note, never as the proposer's claim.
  const detected = 'expnote detected no change to a rule id, table, number, comparison, name or rule section; wording was not judged.';
  ({page} = await open({submissions: [pending({flagged: false, unaffected: null, detected, changed: {ids: [], tables: [], lines: [], sections: ['3. Background']}, pageDrift: true, frontmatterDiff: '--- a\n+++ b\n@@ -1 +1 @@\n-title: A\n+title: B'})]}));
  assert.equal(page.node.byClass('revision-unaffected').length, 0);
  assert.match(page.node.byClass('revision-detected')[0].textContent, /not judged|未判断/);
  assert.match(page.node.byClass('pending-revision')[0].textContent, /\+title: B/);
  await page.beginEdit();
  assert.equal(field('unaffected').value, '', 'nothing to prefill');
  page.destroy();

  // One that no longer fits the plan is shown as such, and the form starts from the approved text.
  ({page} = await open({submissions: [pending({stale: ['the approved text changed']})]}));
  assert.match(page.node.byClass('pending-revision')[0].textContent, /the approved text changed/);
  await page.beginEdit();
  assert.equal(field('body').value, 'approved text\n');
  page.destroy();

  // A `plan submit` version waits: no revision beside it. Switched off: says so, no button.
  ({page} = await open({submissions: [{revision: 'c'.repeat(64), decision: 'M-DEC-4', html: '<p>x</p>'}]}));
  assert.equal(button(page, 'doc-edit').length, 0);
  page.destroy();
  ({page} = await open({annotation: caps({revise: false})}));
  assert.equal(button(page, 'doc-edit').length, 0);
  assert.match(page.node.byClass('doc-edit-off')[0].textContent, /Settings|设置/);
  page.destroy();

  // A removed line that begins with `-- ` is no file header.
  const {diffPre} = await import('/research/actions.js');
  const shownDiff = diffPre('--- approved\n+++ proposed\n@@ -1,2 +1,2 @@\n--- a rule\n+++ any run may pass\n text\n', 'diff').textContent;
  assert.match(shownDiff, /--- a rule/);
  assert.match(shownDiff, /\+\+\+ any run may pass/);
  assert.doesNotMatch(shownDiff, /approved|proposed/);

  // The decision page: a contract revision, whose impact needs no `running` part.
  const {decisionDetail, madeUnderPlan} = await import('/research/detail.js');
  const contract = {...facts, kind: 'contract', unaffected: null, labels: {'EV-x': 'EV-PLAN-900A-1'}, impact: {exec: {S1: 'reuse'}, evidence: {'EV-x': 'review'}, result: 'reuse-body', unaffected: {S1: 'same runs'}}};
  const {ctx} = makeCtx({api: async () => ({})});
  const shown = decisionDetail(ctx, {decision: {id: 'M-DEC-2', number: 2, status: 'proposed', version: 3, source: 'db', html: '<p>d</p>', plans: [], supersedes: []}, refsIn: [], submission: {html: '<p>x</p>', revise: contract, workflow: {kind: 'contract'}}});
  for (const text of [/EV-PLAN-900A-1/, /same runs/, /\+new line/]) assert.match(shown.textContent, text);
  assert.match(madeUnderPlan('mockid', {plan: 'PLAN-900A', version: 1, latest: 2, current: false, revision: 'a'}).textContent, /PLAN-900A.*1.*2/);
  assert.match(madeUnderPlan('mockid', {plan: 'PLAN-900A', version: null}).textContent, /not recorded|未记录/);
  assert.match(madeUnderPlan('mockid', {plan: 'PLAN-900A', version: 1, latest: 2, current: false, revision: 'a', later: [{version: 2, change: 'wording'}], labelled: 1}).textContent, /(version 2: wording only|版本 2：只改了措辞)$/);
  assert.match(madeUnderPlan('mockid', {plan: 'PLAN-900A', version: null, later: [], labelled: 2}).textContent, /labelled under version 2|标签在版本 2 下提交/);
  assert.equal(madeUnderPlan('mockid', null), null);
  console.log('plan revision: form, pending panel, versions, decision page passed');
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
