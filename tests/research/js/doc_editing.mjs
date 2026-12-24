// Edit and annotation switches (Phase 3): withEditing(AnnotatableDocPage) gives the Overview
// leaves and the Runs document page an Edit form gated by `capabilities.edit`, the Overview
// body is fetched before editing and saved with PUT .../body + expectedSha256 (a conflict keeps
// the draft), Runs annotations write to the workspace sidecar routes, and Settings > Documents
// writes the switches through the capability endpoints.
// usage: RESEARCH_STATIC=<static> node --import ./register.mjs doc_editing.mjs
import assert from 'node:assert/strict';
import {Element_, Text_, installDom} from './dom_shim.mjs';
const dom = installDom();
const settle = async (n = 4) => { for (let i = 0; i < n; i++) await new Promise(r => setTimeout(r, 0)); };
Object.defineProperty(Element_.prototype, 'parentElement', {configurable: true, get() { return this.parentNode; }});
Object.defineProperty(Text_.prototype, 'parentElement', {configurable: true, get() { return this.parentNode; }});
function matchesSimple(el, part) {
  if (part.startsWith('.')) return (el.getAttribute('class') || '').split(/\s+/).includes(part.slice(1));
  if (part.startsWith('#')) return el.getAttribute('id') === part.slice(1);
  if (part.startsWith('[')) { const inner = part.slice(1, -1), eq = inner.indexOf('='); return eq === -1 ? el.hasAttribute(inner) : el.getAttribute(inner.slice(0, eq)) === inner.slice(eq + 1).replace(/^"|"$/g, ''); }
  return el.tagName.toLowerCase() === part.toLowerCase();
}
// compound selectors (`.doc-chart[data-chart-id]`): every simple part must match the element
function matchesPart(el, part) {
  const simple = part.match(/\.[\w-]+|#[\w-]+|\[[^\]]+\]|^[\w-]+/g);
  return Boolean(simple) && simple.every((p) => matchesSimple(el, p));
}
Element_.prototype.matches = function (selector) { return selector.split(',').some(p => matchesPart(this, p.trim())); };
Element_.prototype.closest = function (selector) { for (let n = this; n; n = n.parentElement) if (n.matches?.(selector)) return n; return null; };
Element_.prototype.querySelectorAll = function (selector) { return this.query(el => selector.split(',').some(p => matchesPart(el, p.trim()))); };
Element_.prototype.scrollIntoView = function () { this.scrolledIntoView = true; };
if (!Object.getOwnPropertyDescriptor(Element_.prototype, 'classList')) Object.defineProperty(Element_.prototype, 'classList', {configurable: true, get() {
  const el = this, names = () => (el.getAttribute('class') || '').split(/\s+/).filter(Boolean), write = (list) => el.setAttribute('class', list.join(' '));
  return {
    contains: (n) => names().includes(n),
    add: (...n) => write([...new Set([...names(), ...n])]),
    remove: (...n) => write(names().filter(x => !n.includes(x))),
    toggle: (n, force) => { const has = names().includes(n), on = force === undefined ? !has : Boolean(force); write(on ? [...new Set([...names(), n])] : names().filter(x => x !== n)); return on; },
  };
}});
Object.defineProperty(Element_.prototype, 'innerHTML', {configurable: true, set(html) { this.replaceChildren(); const stack = [this]; for (const part of html.match(/<[^>]+>|[^<]+/g) || []) { const parent = stack.at(-1); if (part.startsWith('</')) stack.pop(); else if (part.startsWith('<')) { const [, tag] = part.match(/^<(\w+)/); const el = document.createElement(tag); for (const [, name, value] of part.matchAll(/([\w-]+)="([^"]*)"/g)) el.setAttribute(name, value); parent.append(el); if (!/\/>$/.test(part)) stack.push(el); } else parent.append(document.createTextNode(part)); } }, get() { return this.raw ?? ''; }});
globalThis.IntersectionObserver = class { constructor(cb) { this.callback = cb; } observe() {} disconnect() { this.disconnected = true; } };
globalThis.MutationObserver = class { observe() {} disconnect() { this.disconnected = true; } };
globalThis.getComputedStyle = () => ({display: 'block', visibility: 'visible', userSelect: 'auto', overflow: 'visible', overflowX: 'visible', overflowY: 'visible'});
globalThis.innerWidth = 1200; globalThis.innerHeight = 800;
document.compatMode = 'CSS1Compat';
dom.setToken('tok123');
const {AnalysisDocPage} = await import('/research/pages.js');
const {withEditing, EditableDocPage} = await import('/research/editable-doc-page.js');
const {AnnotatableDocPage, DocumentReaderPage} = await import('/research/doc-page.js');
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


// ---- the mixin keeps its two bases ------------------------------------------------------------
assert.ok(EditableDocPage.prototype instanceof DocumentReaderPage, 'EditableDocPage = withEditing(DocumentReaderPage)');
assert.ok(AnalysisDocPage.prototype instanceof AnnotatableDocPage, 'Overview leaves are annotatable');
assert.equal(typeof AnalysisDocPage.prototype.beginEdit, 'function', 'and editable');
assert.equal(typeof withEditing(AnnotatableDocPage).prototype.beginEdit, 'function');

function noteEnv(caps) {
  return {
    note: {type: 'research-analysis', stem: 'Toy guide', title: 'Toy guide', status: 'confirmed', path: 'notes/x.md', sha256: 'sha-cur', frontmatter: {}, planRevision: null},
    html: '<h2 id="n1">Body</h2><p>note body words</p>', backlinks: [], history: [],
    annotation: annBlock({kind: 'analysis', docId: 'DOC-0045', scope: 'DOC-0045', addressPrefix: 'DOC-0045', capabilities: {annotate: true, edit: true, editLock: null, batches: false, decide: false, recordVersion: true, ...caps}}),
  };
}
const buttons = (page, cls) => page.node.byTag('button').filter(b => (b.getAttribute('class') || '').split(/\s+/).includes(cls));

// ---- an Overview leaf edits its body: GET .../body first, PUT with the stamp, then reloads ----
{
  const calls = [], writes = [];
  const api = async (path, params, opts) => {
    calls.push({path, params, opts});
    if (path.endsWith('/body')) return {ok: true, data: {kind: 'analysis', body: '# Toy\n\nold text\n', sha256: 'sha-body', capabilities: {edit: true}}};
    return {ok: true, data: noteEnv()};
  };
  globalThis.fetch = async (url, options) => { writes.push({url, options}); return {ok: true, status: 200, json: async () => ({ok: true, data: {sha256: 'sha-new'}})}; };
  const {ctx} = makeCtx({arg: 'Toy guide', api});
  const page = new AnalysisDocPage(ctx);
  document.body.append(page.node);
  await page.start();
  await settle();
  assert.equal(buttons(page, 'doc-edit').length, 1, 'the toolbar offers Edit when capabilities.edit is true');
  const before = calls.filter(c => !c.path.endsWith('/body')).length;
  await page.beginEdit();
  assert.ok(calls.some(c => c.path === '/projects/mockid/documents/analysis/Toy%20guide/body'), 'the stored text is fetched');
  assert.equal(page.isEditing(), true);
  const area = page.node.byTag('textarea')[0];
  assert.equal(area.value, '# Toy\n\nold text\n', 'the form starts from the stored text');
  area.value = '# Toy\n\nnew text\n';
  assert.equal(page.isDirty(), true);
  await page._submit(page.env);
  await settle();
  assert.equal(writes.length, 1);
  assert.equal(writes[0].url, '/api/research/projects/mockid/documents/analysis/Toy%20guide/body');
  assert.equal(writes[0].options.method, 'PUT');
  assert.equal(writes[0].options.headers['X-Expnote-Token'], 'tok123');
  assert.deepEqual(JSON.parse(writes[0].options.body), {expectedSha256: 'sha-body', body: '# Toy\n\nnew text\n'});
  assert.equal(page.isEditing(), false, 'a saved edit leaves the form');
  assert.ok(calls.filter(c => !c.path.endsWith('/body')).length > before, 'and fetches the page again');
  page.destroy();
  console.log('overview edit: body fetch, PUT with expectedSha256, reload passed');
}
// ---- a conflict keeps the draft; a 403 from the server is shown, not swallowed -----------------
{
  const api = async (path) => (path.endsWith('/body')
    ? {ok: true, data: {body: 'text', sha256: 'sha-body'}} : {ok: true, data: noteEnv()});
  globalThis.fetch = async () => ({ok: false, status: 409, json: async () => ({ok: false, error: {code: 'CONFLICT', message: 'document changed', remediation: 'reload'}})});
  const {ctx} = makeCtx({arg: 'Toy guide', api});
  const page = new AnalysisDocPage(ctx);
  document.body.append(page.node);
  await page.start();
  await settle();
  await page.beginEdit();
  page.node.byTag('textarea')[0].value = 'my draft';
  await page._submit(page.env);
  await settle();
  assert.equal(page.isEditing(), true, 'a conflict keeps the form');
  assert.equal(page.node.byTag('textarea')[0].value, 'my draft', 'and the draft');
  assert.equal(page.node.byClass('conflict-banner')[0].hasAttribute('hidden'), false);
  assert.match(page.node.textContent, /document changed/);
  page.destroy();
  console.log('overview edit: conflict keeps the draft passed');
}
// ---- the switches gate the page ------------------------------------------------------------------
for (const [caps, expectButton, expectNote] of [
  [{edit: false, editLock: null}, 0, /Settings|设置/],
  [{edit: false, editLock: 'status_not_draft'}, 0, /draft|草稿/],
  [{edit: true}, 1, null],
]) {
  const api = async () => ({ok: true, data: noteEnv(caps)});
  const {ctx} = makeCtx({arg: 'Toy guide', api});
  const page = new AnalysisDocPage(ctx);
  document.body.append(page.node);
  await page.start();
  await settle();
  assert.equal(buttons(page, 'doc-edit').length, expectButton, JSON.stringify(caps));
  assert.equal(page.canEdit(page.env), expectButton === 1);
  if (expectNote) assert.match(page.node.byClass('doc-edit-off')[0].textContent, expectNote);
  await page.beginEdit();
  assert.equal(page.isEditing(), expectButton === 1, 'beginEdit is a no-op without the switch');
  page.destroy();
}
console.log('overview edit: capabilities gate the button and beginEdit passed');
// annotate off: the annotator is read-only but the toolbar still carries what is allowed
{
  const api = async () => ({ok: true, data: noteEnv({annotate: false, recordVersion: false, edit: true})});
  const {ctx} = makeCtx({arg: 'Toy guide', api});
  const page = new AnalysisDocPage(ctx);
  document.body.append(page.node);
  await page.start();
  await settle();
  assert.equal(page.readonlyOf(page.env), true);
  assert.equal(buttons(page, 'doc-record-version').length, 0);
  assert.equal(buttons(page, 'doc-edit').length, 1, 'Edit does not depend on the annotate switch');
  page.destroy();
  console.log('annotate and edit switches are independent passed');
}

// annotate off, with a thread on the page: its reply box and status controls are not drawn,
// annotate on: they are
{
  const thread = {id: 'ANN-0007', label: 'ANN-1', address: 'DOC-0045/ANN-1', legacyId: 'ANN-0007', status: 'open', version: 2, body: 'a note', anchor: {exact: 'note body'}, replies: [{reply_id: 1, author_type: 'agent', body: 'an answer', created_at: '2026-01-01T00:00:00Z'}], visibility: 'published', category: 'read'};
  const cardCounts = async (annotate) => {
    const env = noteEnv({annotate, recordVersion: annotate});
    env.annotation.annotations = [clone(thread)];
    const {ctx} = makeCtx({arg: 'Toy guide', api: async () => ({ok: true, data: env})});
    const page = new AnalysisDocPage(ctx);
    document.body.append(page.node);
    await page.start();
    await settle(8);
    const out = {
      cards: page.node.byClass('annotation-card').length + page.node.byClass('annotation').length,
      replyBoxes: page.node.byClass('annotation-reply-fold').length,
      statusSelects: page.node.byTag('select').length,
      thread: page.node.textContent.includes('an answer') || page.node.byClass('annotation-thread').length > 0,
    };
    page.destroy();
    return out;
  };
  const off = await cardCounts(false), on = await cardCounts(true);
  assert.ok(on.replyBoxes > 0, `annotate on draws the reply box (${JSON.stringify(on)})`);
  assert.equal(off.replyBoxes, 0, 'annotate off draws no reply box');
  assert.ok(off.statusSelects < on.statusSelects, 'and no status control');
  console.log('annotate off hides reply and status controls passed');
}

// a draft typed while the edit source loads is asked about again, and a stale reload cannot repaint
{
  const api = async (path) => (path.endsWith('/body') ? {ok: true, data: {body: 'text', sha256: 'sha-body'}} : {ok: true, data: noteEnv()});
  const {ctx} = makeCtx({arg: 'Toy guide', api});
  const page = new AnalysisDocPage(ctx);
  document.body.append(page.node);
  await page.start();
  await settle();
  const asked = [];
  window.confirm = (message) => { asked.push(message); return false; };
  const load = page.loadEditSource.bind(page);
  page.loadEditSource = async (env) => {
    const fold = document.createElement('details'); fold.setAttribute('class', 'annotation-reply-fold');
    const box = document.createElement('textarea'); box.value = 'typed while loading'; fold.append(box); page.node.append(fold);
    return load(env);
  };
  const before = page.generation;
  await page.beginEdit();
  assert.equal(asked.length, 1, 'asked once after the load (none before: nothing was typed yet)');
  assert.equal(page.isEditing(), false, 'declined: the reader stays');
  assert.ok(page.generation > before, 'an in-flight reload is fenced off by the generation token');
  page.destroy();
  window.confirm = () => true;
  console.log('overview edit: draft typed during the load is confirmed again passed');
}

// ---- the Runs document page: sidecar write base, capabilities, edit through PATCH ----------------
{
  const {SqliteDocPage} = await import('/research/runs/doc-page.js');
  assert.ok(SqliteDocPage.prototype instanceof AnnotatableDocPage, 'SqliteDocPage = withEditing(AnnotatableDocPage)');
  const make = (arg, ws) => { const page = Object.create(SqliteDocPage.prototype); page.ctx = {arg, params: new URLSearchParams()}; page.ws = ws; page.env = null; page.opts = {}; return page; };
  const page = make('doc-a', null);
  assert.equal(page.writeBase(), '/workspaces/current/documents/runs_doc/doc-a');
  assert.equal(page.followupWriteBase(), page.writeBase());
  assert.equal(page.createPath(), 'annotations');
  assert.equal(page.askPath(), null);
  const linked = make('far-doc', 'w0123456789');
  assert.equal(linked.writeBase(), '/workspaces/w0123456789/documents/runs_doc/far-doc');
  assert.equal(linked.hrefForVersion(2), '#/doc/far-doc?ws=w0123456789&v=2');
  assert.equal(linked.hrefForVersion('current'), '#/doc/far-doc?ws=w0123456789');
  const env = (caps, extra = {}) => ({id: 'doc-a', title: 'Doc A', annotation: {capabilities: caps, annotations: [], versions: []}, capabilities: caps, ...extra});
  assert.equal(page.canEdit(env({edit: true, annotate: true})), true);
  assert.equal(page.canEdit(env({edit: false})), false, 'the Documents switch turns Edit off');
  assert.equal(page.canEdit(env({edit: true}, {readonly: true})), false, 'a linked workspace is read-only');
  assert.equal(page.readonlyOf(env({annotate: false})), true, 'annotate off: the annotator is read-only');
  assert.deepEqual(page.editFields().map(f => f.name), ['title', 'body']);
  console.log('runs doc page: sidecar base + capability gating passed');
}

// ---- the real Runs document page: save with the token, workspace, frame, charts, drafts --------
{
  const {SqliteDocPage} = await import('/research/runs/doc-page.js');
  const docEnv = (extra = {}) => ({
    id: 'doc-a', title: 'Doc A', body: '# Heading\n\ntext', body_html: '<h2 id="h1">Heading</h2><p>text</p><div class="doc-chart" data-chart-id="c1"></div>',
    updated_at: '2026-01-01T00:00:00+00:00', runs: [], capabilities: {annotate: true, edit: true, editLock: null, recordVersion: true},
    annotation: annBlock({kind: 'runs_doc', docId: 'DOC-0001', scope: 'DOC-0001', addressPrefix: 'DOC-0001', capabilities: {annotate: true, edit: true, editLock: null, recordVersion: true}}),
    ...extra,
  });
  const requests = [];
  globalThis.fetch = async (url, options = {}) => {
    requests.push({url: String(url), options});
    if (options.method === 'PATCH') return {ok: true, status: 200, json: async () => docEnv({title: 'Doc A', body: 'changed', updated_at: '2026-01-01T00:00:01+00:00'})};
    return {ok: true, status: 200, json: async () => (String(url).includes('/charts/') ? {type: 'python', title: 'C', data: {}} : docEnv({workspace_key: 'w0123456789'}))};
  };
  const confirms = [];
  window.confirm = (message) => { confirms.push(message); return false; };
  const {ctx} = makeCtx({arg: 'doc-a', api: async () => ({ok: true, data: {}})});
  ctx.ws = 'w0123456789';
  const page = new SqliteDocPage(ctx);
  document.body.append(page.node);
  await page.start();
  await settle(8);
  // the frame wraps the reader, and the page offers Edit
  assert.ok(page.frame && page.frame.node, 'the runs frame is mounted around the reader');
  assert.ok(page.readerHost, 'the reader host sits inside the frame');
  assert.equal(page.node.query(e => e.getAttribute && e.getAttribute('data-action') === 'edit').length, 1, 'Edit is offered');
  // the document is read from the workspace named by the page
  assert.ok(requests.some(r => r.url.startsWith('/api/docs/doc-a') && r.url.includes('ws=w0123456789')), 'the read names the workspace');
  // charts: mounted for the right document and workspace (the GET carries the workspace too)
  await settle(8);
  assert.ok(requests.some(r => r.url.startsWith('/api/docs/doc-a/charts/c1') && r.url.includes('ws=w0123456789')), 'the chart is loaded from the page workspace');
  // an unsent reply draft asks before the edit form replaces the reader, and keeps the reader if declined
  const fold = document.createElement('details'); fold.setAttribute('class', 'annotation-reply-fold');
  const draft = document.createElement('textarea'); draft.value = 'half a reply'; fold.append(draft); page.node.append(fold);
  assert.equal(page.hasUnsentInput(), true, 'the reader reports the unsent reply');
  await page.beginEdit();
  assert.equal(confirms.length, 1, 'beginEdit asks first');
  assert.equal(confirms[0], (await import('/research/i18n-research.js')).t('common.dirty.leave'));
  assert.equal(page.isEditing(), false, 'a declined confirmation keeps the reader');
  window.confirm = () => true;
  await page.beginEdit();
  assert.equal(page.isEditing(), true, 'a confirmed one opens the form');
  // save: PATCH with the page's token header, the workspace and the stamp it read
  requests.length = 0;
  page.node.byTag('textarea')[0].value = 'changed';
  await page._submit(page.env);
  await settle(6);
  const patch = requests.find(r => r.options.method === 'PATCH');
  assert.ok(patch, 'the save is a PATCH');
  assert.ok(patch.url.startsWith('/api/docs/doc-a?') && patch.url.includes('ws=w0123456789'), `the save names the workspace: ${patch.url}`);
  assert.equal(patch.options.headers['X-Expnote-Token'], 'tok123', 'and carries the write token');
  assert.equal(JSON.parse(patch.options.body).expected_updated_at, '2026-01-01T00:00:00+00:00');
  // the diff cache is scoped to the workspace
  const adapter = page.diffAdapter(page.env);
  assert.equal(adapter.cacheKey, 'runs_doc/w0123456789/doc-a');
  // CSP: no inline style attribute or inline handler anywhere in the mounted page
  const inlineOf = (root) => root.query(e => Object.keys(e.attrs || {}).some(n => n === 'style' || /^on/i.test(n)));
  const control = document.createElement('div'); control.setAttribute('style', 'color:red'); page.node.append(control);
  assert.equal(inlineOf(page.frame.node).length + inlineOf(page.node).length > 0, true, 'the check sees a style attribute (positive control)');
  control.remove?.();
  if (!control.remove) page.node.children.splice(page.node.children.indexOf(control), 1);
  const withInline = [...inlineOf(page.frame.node), ...inlineOf(page.node)];
  assert.equal(withInline.length, 0, 'the mounted page carries no inline style or on* attribute');
  page.destroy();
  console.log('runs doc page: real mount, token + workspace save, charts, draft prompt, frame, CSP passed');
}
// ---- an Overview or Runs document thread shows its unread chip and Mark as read, nothing methodology ----
{
  const {mountAnnotationActivity} = await import('/research/annotation-activity.js');
  const i18n = await import('/research/i18n-research.js');
  const writes = [];
  const mount = (over = {}) => {
    const card = document.createElement('div'); card.setAttribute('class', 'annotation-card');
    document.body.append(card);
    const ann = {id: 'ANN-0001', status: 'answered', unreadCount: 2, lastAgentReplyId: 7, replies: [{author_type: 'agent', reply_id: 7, body: 'done'}], outcomes: [{seq: 1, kind: 'revised', note: 'n', target: {docId: 'DOC-0001', versionSeq: 2}}], ...over};
    const node = mountAnnotationActivity({
      ann, card, data: {annotationActivity: {awaiting: [{id: 'ANN-0001'}], review: [{id: 'ANN-0001'}], researched: [{id: 'ANN-0001'}]}},
      adapter: {supportsBatches: false}, documentOnly: true,
      write: async (path, body, method) => { writes.push({path, body, method}); return {data: {unreadCount: 0}}; }, onToast() {},
    });
    return {card, node};
  };
  const {card, node} = mount();
  assert.ok(node, 'the document thread mounts its unread signal');
  assert.equal(card.byClass('annotation-activity-mark-read').length, 1, 'with Mark as read');
  assert.equal(node.getAttribute('data-unread'), '2', 'and the unread count');
  const texts = card.textContent;
  assert.ok(texts.includes(i18n.t('ann.activity.unreadCount', {count: 2})), 'the badge reads the unread count');
  assert.equal(card.byClass('annotation-activity-outcomes').length, 0, 'no delivery outcomes (no rounds)');
  assert.ok(!texts.includes(i18n.t('ann.activity.awaiting')) && !texts.includes(i18n.t('ann.activity.review')), 'no round lights');
  card.byClass('annotation-activity-mark-read')[0].dispatch('click');
  await settle(6);
  assert.deepEqual(writes, [{path: 'annotations/ANN-0001/read', body: {replySeq: 7}, method: 'POST'}], 'Mark as read posts the newest agent reply only');
  console.log('document threads: unread badge and mark-read, no round lights passed');
}
// ---- Settings: Documents (project) and Defaults (all projects) ---------------------------------------------------------------------------
{
  const {wireDocumentSettings} = await import('/research/documents-settings.js');
  const kinds = ['plan', 'evidence', 'result', 'analysis', 'runs_doc', 'methodology'].map(kind => ({
    kind, fixed: kind === 'methodology',
    annotate: {value: true, source: 'builtin', builtin: true, global: null, project: null},
    edit: {value: kind !== 'evidence', source: kind === 'plan' ? 'project' : 'builtin', builtin: kind !== 'evidence', global: null, project: kind === 'plan' ? true : null},
  }));
  const payload = (projectId) => ({kinds, projectId, path: '/cfg/document-capabilities.toml', global: {}, project: {}});
  const gets = [], puts = [];
  const api = async (path) => { gets.push(path); return {ok: true, data: payload(path.includes('/projects/') ? 'mockid' : null)}; };
  const put = async (path, body) => { puts.push({path, body}); return {ok: true, data: {}}; };
  const panel = document.createElement('section');
  document.body.append(panel);
  const docs = wireDocumentSettings({panel, api, put, scope: 'project'});
  await docs.open('mockid');
  await settle();
  assert.deepEqual(gets, ['/projects/mockid/document-capabilities']);
  let selects = panel.byTag('select');
  assert.equal(selects.length, 10, 'two switches for each of the five switchable kinds');
  assert.equal(panel.byClass('doc-caps-fixed').length, 1, 'methodology is shown as fixed');
  const badges = panel.byClass('doc-caps-source').map(e => e.getAttribute('data-source'));
  assert.ok(badges.includes('project') && badges.includes('builtin') && badges.includes('lock'), `source badges: ${badges}`);
  const badge = source => panel.byClass('doc-caps-source').find(e => e.getAttribute('data-source') === source).textContent;
  assert.deepEqual(['builtin', 'project', 'lock'].map(badge), ['默认 Default', '本项目 This project', '已锁定 Locked']);
  const resets = panel.byClass('doc-caps-reset');
  assert.deepEqual(resets.map(e => e.getAttribute('data-switch')), ['plan-edit'], 'only a switch set here can be reset');
  assert.equal(resets[0].textContent, '恢复继承 Reset to inherited');
  resets[0].dispatch('click', {type: 'click'});
  await settle(6);
  assert.deepEqual(puts, [{path: '/projects/mockid/document-capabilities', body: {kind: 'plan', edit: 'inherit'}}], 'reset is choosing Inherit');
  puts.length = 0; gets.length = 1;
  selects = panel.byTag('select');
  const planEdit = selects.find(s => s.getAttribute('name') === 'plan-edit');
  assert.equal(planEdit.value, 'true', 'the project layer value is shown for the open project');
  planEdit.value = 'false';
  planEdit.dispatch('change', {type: 'change'});
  await settle(6);
  assert.deepEqual(puts, [{path: '/projects/mockid/document-capabilities', body: {kind: 'plan', edit: false}}]);
  // the Defaults section: only the global layer, written to the global endpoint
  puts.length = 0; gets.length = 0;
  const defaults = document.createElement('section');
  document.body.append(defaults);
  await wireDocumentSettings({panel: defaults, api, put, scope: 'global'}).open();
  await settle();
  assert.deepEqual(gets, ['/document-capabilities']);
  assert.ok(defaults.textContent.includes('各项目继承这些设置'), 'Defaults says projects inherit');
  defaults.byTag('select').find(s => s.getAttribute('name') === 'result-annotate').value = 'inherit';
  defaults.byTag('select').find(s => s.getAttribute('name') === 'result-annotate').dispatch('change', {type: 'change'});
  await settle(6);
  assert.deepEqual(puts, [{path: '/document-capabilities', body: {kind: 'result', annotate: 'inherit'}}]);
  assert.equal(panel.query(e => Object.keys(e.attrs || {}).some(n => n === 'style' || /^on/i.test(n))).length, 0, 'no inline style or handler attribute in the settings panel');
  console.log('settings documents: layers, fixed methodology, PUT bodies passed');
}
// ---- the new strings exist in English, Chinese and mixed, with no CJK in the English ------------------
{
  const {t, has} = await import('/research/i18n-research.js');
  const keys = ['core.doc.edit', 'core.doc.editBody', 'core.doc.editOff.switch', 'core.doc.editOff.status_not_draft', 'core.docCaps.intro', 'core.docCaps.value.inherit', 'core.docCaps.kind.runsDoc', 'common.settings.section.documents'];
  for (const key of keys) {
    for (const lang of ['en', 'zh', 'mixed']) assert.ok(has(key, {lang}), `${key} in ${lang}`);
    assert.ok(!/[\u3400-\u9fff]/.test(t(key, {}, {lang: 'en'})), `${key} en has no CJK`);
    assert.ok(/[\u3400-\u9fff]/.test(t(key, {}, {lang: 'zh'})), `${key} zh is Chinese`);
  }
  assert.equal(t('common.settings.section.documents', {}, {lang: 'en'}), 'Documents');
  console.log('i18n: en/zh/mixed present passed');
}
console.log('ok');
