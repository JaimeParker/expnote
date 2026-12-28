// Methodology supplement DOCs: Topic Documents fold, main-doc Contents
// section, supplement page source banner. Contract: topic rows and a
// standalone DOC payload carry supplements + supplementParents lists of
// {slot,address,docId,versionSeq,title,owned}; on a parent they name the
// child, on a child (supplementParents) they name the parent. Child jumps
// use the real docId with ?v=&parent=&pv=&slot=; the DOC-xxxx/Sxx alias is
// presentation only (internal ANN addresses stay as they are).
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {Element_, Text_} from './dom_shim.mjs';
const {installDom} = await import('./dom_shim.mjs');
installDom();
const settle = async (n = 8) => { for (let i = 0; i < n; i++) await new Promise(r => setTimeout(r, 0)); };
function matchesPart(el, part) {
  if (part.startsWith('.')) return (el.getAttribute('class') || '').split(/\s+/).includes(part.slice(1));
  if (part.startsWith('#')) return el.getAttribute('id') === part.slice(1);
  if (part.startsWith('[')) { const inner = part.slice(1, -1), eq = inner.indexOf('='); return eq === -1 ? el.hasAttribute(inner) : el.getAttribute(inner.slice(0, eq)) === inner.slice(eq + 1).replace(/^"|"$/g, ''); }
  return el.tagName.toLowerCase() === part.toLowerCase();
}
Element_.prototype.matches = function (s) { return s.split(',').some(p => matchesPart(this, p.trim())); };
Element_.prototype.closest = function (s) { for (let n = this; n; n = n.parentNode) if (n.nodeType === 1 && n.matches?.(s)) return n; return null; };
Element_.prototype.querySelectorAll = function (s) { return this.query(el => s.split(',').some(p => matchesPart(el, p.trim()))); };
Element_.prototype.scrollIntoView = function () { this.scrolledIntoView = true; };
Object.defineProperty(Element_.prototype, 'parentElement', {configurable: true, get() { return this.parentNode; }});
Object.defineProperty(Text_.prototype, 'parentElement', {configurable: true, get() { return this.parentNode; }});
Object.defineProperty(Element_.prototype, 'innerHTML', {configurable: true, set(html) { this.replaceChildren(); const stack = [this]; for (const part of html.match(/<[^>]+>|[^<]+/g) || []) { const parent = stack.at(-1); if (part.startsWith('</')) stack.pop(); else if (part.startsWith('<')) { const [, tag] = part.match(/^<(\w+)/); const el = document.createElement(tag); for (const [, name, value] of part.matchAll(/([\w-]+)="([^"]*)"/g)) el.setAttribute(name, value); parent.append(el); if (!/\/>$/.test(part)) stack.push(el); } else parent.append(document.createTextNode(part)); } }, get() { return this.raw ?? ''; }});
globalThis.IntersectionObserver = class { constructor() { this.targets = new Set(); } observe(t) { this.targets.add(t); } disconnect() { this.targets.clear(); } };
globalThis.MutationObserver = class { observe() {} disconnect() {} };
globalThis.getComputedStyle = () => ({display: 'block', visibility: 'visible', getPropertyValue: () => ''});
globalThis.innerWidth = 1400; globalThis.innerHeight = 900; globalThis.scrollY = 0;
document.compatMode = 'CSS1Compat';
const scrollCalls = [];
globalThis.window.scrollTo = (arg) => { scrollCalls.push(arg); if (arg && typeof arg.top === 'number') globalThis.scrollY = arg.top; };
globalThis.scrollTo = globalThis.window.scrollTo;
const sessionMap = new Map();
globalThis.sessionStorage = {getItem: k => sessionMap.has(String(k)) ? sessionMap.get(String(k)) : null, setItem: (k, v) => sessionMap.set(String(k), String(v)), removeItem: k => sessionMap.delete(String(k)), clear: () => sessionMap.clear()};
const S = await import('/research/doc-supplements.js');
const {discussionsPage, MethodologyDocPage} = await import('/research/discussions.js');
const i18n = await import('/research/i18n-research.js');
const {setLang, t, has, _inspect} = i18n;
// ---- pure helpers: normalize, hrefs, source resolution, hiding --------
const childEntry = {slot: 'S01', address: 'DOC-0047/S01', docId: 'DOC-0048', versionSeq: 2, title: 'Child study', owned: true};
const parentEntry = {slot: 'S01', address: 'DOC-0047/S01', docId: 'DOC-0047', versionSeq: 1, title: 'Main report', owned: true};
assert.deepEqual(S.normalizeSupplements(null), []);
assert.deepEqual(S.normalizeSupplements('x'), []);
assert.deepEqual(S.normalizeSupplements([childEntry, null, 7]), [childEntry]);
assert.deepEqual(S.normalizeSupplements([{address: 'DOC-0047/S02', doc_id: 'DOC-0049', version_seq: 3}]), [{slot: 'S02', address: 'DOC-0047/S02', docId: 'DOC-0049', versionSeq: 3, title: '', owned: false}]);
assert.equal(S.supplementChildHref('mockid', {doc_id: 'DOC-0047', current_version_seq: 1}, childEntry), '#/p/mockid/methodology/doc/DOC-0048?v=2&parent=DOC-0047&pv=1&slot=S01');
assert.equal(S.supplementChildHref('mockid', {doc_id: 'DOC-0047', versionSeq: 5}, childEntry), '#/p/mockid/methodology/doc/DOC-0048?v=2&parent=DOC-0047&pv=5&slot=S01', 'viewed parent version is pv');
assert.equal(S.supplementParentHref('mockid', parentEntry), '#/p/mockid/methodology/doc/DOC-0047?v=1');
assert.equal(S.supplementParentHref('mockid', {docId: 'DOC-0047'}), '#/p/mockid/methodology/doc/DOC-0047');
assert.deepEqual(S.resolveSupplementSource({supplementParents: [parentEntry]}, new URLSearchParams()), parentEntry);
assert.equal(S.resolveSupplementSource({}, new URLSearchParams()), null);
{
  const src = S.resolveSupplementSource({supplementParents: [parentEntry]}, new URLSearchParams('parent=DOC-0047&pv=9&slot=S01'));
  assert.equal(src.docId, 'DOC-0047'); assert.equal(src.versionSeq, 9, 'URL pv wins over payload');
  const other = S.resolveSupplementSource({supplementParents: [parentEntry]}, new URLSearchParams('parent=DOC-0090&pv=3&slot=S01'));
  assert.equal(other.address, 'DOC-0090/S01');
  assert.equal(other.title, '', 'never borrow another parent title for the same slot');
  const synth = S.resolveSupplementSource({supplementParents: []}, new URLSearchParams('parent=DOC-0047&pv=3&slot=S02'));
  assert.deepEqual(synth, {slot: 'S02', address: 'DOC-0047/S02', docId: 'DOC-0047', versionSeq: 3, title: '', owned: false});
  assert.equal(S.supplementParentHref('mockid', synth), '#/p/mockid/methodology/doc/DOC-0047?v=3');
}
const topicDocs = [
  {doc_id: 'DOC-0047', supplements: [childEntry, {slot: 'S02', address: 'DOC-0047/S02', docId: 'DOC-0049', versionSeq: 1, title: 'External', owned: false}]},
  {doc_id: 'DOC-0048', supplements: []},
  {doc_id: 'DOC-0049', supplements: []},
  {doc_id: 'DOC-0050'},
];
assert.deepEqual([...S.groupedSupplementChildIds(topicDocs)], ['DOC-0048'], 'only owned+grouped child hides');
assert.deepEqual(S.visibleTopicDocs(topicDocs).map(d => d.doc_id), ['DOC-0047', 'DOC-0049', 'DOC-0050']);
assert.equal(S.visibleTopicDocs([topicDocs[0], {...topicDocs[1], current_version_seq: 3}]).length, 2, 'newer independent version remains accessible');
// Parent absent from this topic: the owned child row must stay.
assert.deepEqual(S.visibleTopicDocs([{doc_id: 'DOC-0048', supplements: []}]).map(d => d.doc_id), ['DOC-0048']);
// A grouped child that itself parents supplements keeps its row (its fold would vanish).
const nested = [{doc_id: 'DOC-0047', supplements: [childEntry]}, {doc_id: 'DOC-0048', supplements: [{slot: 'S01', address: 'DOC-0048/S01', docId: 'DOC-0051', versionSeq: 1, title: 'Grand', owned: true}]}, {doc_id: 'DOC-0051', supplements: []}];
assert.deepEqual(S.visibleTopicDocs(nested).map(d => d.doc_id), ['DOC-0047', 'DOC-0048']);
{
  const store = {m: new Map(), getItem(k) { return this.m.has(k) ? this.m.get(k) : null; }, setItem(k, v) { this.m.set(k, String(v)); }, removeItem(k) { this.m.delete(k); }};
  S.rememberReturnPosition(store, 'DOC-0047', 1, {y: 420, key: null, top: 0});
  assert.equal(S.takeReturnPosition(store, 'DOC-0047', 2), null, 'other version does not consume');
  assert.deepEqual(S.takeReturnPosition(store, 'DOC-0047', 1), {y: 420, key: null, top: 0});
  assert.equal(S.takeReturnPosition(store, 'DOC-0047', 1), null, 'consumed once');
  assert.equal(S.takeReturnPosition(null, 'DOC-0047', 1), null);
}
// ---- i18n: keys in en/zh/mixed, placeholders match, golden locks mixed --
{
  const keys = ['disc.supplements.title', 'disc.supplements.count', 'disc.supplements.sourceTitle', 'disc.supplements.backToSource', 'disc.supplements.ofParent'];
  const golden = JSON.parse(readFileSync(new URL('./i18n-discussions.golden.json', import.meta.url), 'utf8'));
  const ph = (v) => [...new Set(typeof v === 'string' ? [...v.matchAll(/\{(\w+)\}/g)].map(m => m[1]) : Object.values(v).flatMap(x => ph(x)))].sort();
  for (const k of keys) {
    for (const lang of ['en', 'zh', 'mixed']) assert.ok(has(k, {lang}), `${k} in ${lang}`);
    const en = _inspect().domainKeys.discussions.en[k], zh = _inspect().domainKeys.discussions.zh[k], mx = _inspect().domainKeys.discussions.mixed[k];
    assert.deepEqual(ph(zh), ph(en), `${k} zh placeholders`); assert.deepEqual(ph(mx), ph(en), `${k} mixed placeholders`);
    assert.equal(golden[k], mx, `${k} golden locks mixed`);
  }
  assert.equal(t('disc.supplements.title', {}, {lang: 'en'}), 'Supplements');
  assert.equal(t('disc.supplements.count', {count: 1}, {lang: 'en'}), '1 supplement');
  assert.equal(t('disc.supplements.count', {count: 2}, {lang: 'en'}), '2 supplements');
}
// ---- fold builder: default collapsed, alias + real-docId link, live lang -
{
  setLang('en');
  const fold = S.supplementFold('mockid', {doc_id: 'DOC-0047', current_version_seq: 1}, [childEntry]);
  document.body.append(fold);
  assert.equal(fold.tagName, 'DETAILS');
  assert.equal(fold.hasAttribute('open'), false, 'default collapsed');
  assert.match(fold.byTag('summary')[0].textContent, /1 supplement/);
  const link = fold.byClass('doc-supplement-link')[0];
  assert.equal(link.getAttribute('href'), '#/p/mockid/methodology/doc/DOC-0048?v=2&parent=DOC-0047&pv=1&slot=S01');
  assert.match(fold.textContent, /DOC-0047\/S01/); assert.match(fold.textContent, /Child study/); assert.match(fold.textContent, /v2/);
  setLang('zh');
  assert.match(fold.byTag('summary')[0].textContent, /1/); assert.ok(!/supplement/.test(fold.byTag('summary')[0].textContent), 'zh summary relocalizes live');
  setLang('en');
  assert.equal(S.supplementFold('mockid', {doc_id: 'DOC-0047'}, []), null);
  assert.equal(S.supplementFold('mockid', {doc_id: 'DOC-0047'}, null), null);
}
console.log('pure helpers, i18n keys, fold builder passed');
// ---- Topic Documents: owned grouped child folds away, nothing is lost --
function topicPayload(docs) {
  return {data: {topic_id: 'toy', title: 'Toy topic', status: 'open', docs, rounds: [], decisions: []}};
}
const row = (doc_id, seq, kind, title, extra = {}) => ({doc_id, seq, doc_kind: kind, title, current_version_seq: 1, updated_at: '2026-01-01', created_at: '2026-01-01', ...extra});
{
  const docs = [
    row('DOC-0047', 1, 'report', 'Main report', {supplements: [childEntry, {slot: 'S02', address: 'DOC-0047/S02', docId: 'DOC-0049', versionSeq: 1, title: 'External study', owned: false}]}),
    row('DOC-0048', 2, 'report', 'Child study', {current_version_seq: 2, supplements: []}),
    row('DOC-0049', 3, 'report', 'External study', {supplements: []}),
    row('DOC-0050', 4, 'summary', 'Plain summary'),
  ];
  const ctx = {project: 'mockid', arg: 'toy', kind: 'round', params: new URLSearchParams(), api: async () => topicPayload(docs)};
  const {node} = await discussionsPage(ctx);
  const panel = node.byClass('discuss-docs-panel')[0];
  assert.ok(panel, 'documents panel rendered');
  assert.equal(panel.byTag('tr').length, 4, 'header + 3 visible rows (owned DOC-0048 folded, unowned DOC-0049 kept)');
  const fold = panel.byClass('discuss-doc-supplements')[0];
  assert.ok(fold && !fold.hasAttribute('open'), 'main report fold starts collapsed');
  assert.match(fold.byTag('summary')[0].textContent, /2 supplements/);
  const hrefs = fold.byTag('a').map(a => a.getAttribute('href'));
  assert.ok(hrefs.includes('#/p/mockid/methodology/doc/DOC-0048?v=2&parent=DOC-0047&pv=1&slot=S01'), 'child jump by real docId: ' + hrefs.join(','));
  assert.ok(hrefs.includes('#/p/mockid/methodology/doc/DOC-0049?v=1&parent=DOC-0047&pv=1&slot=S02'));
  assert.match(fold.textContent, /DOC-0047\/S01/); assert.match(fold.textContent, /DOC-0047\/S02/);
  // No document lost: every doc is reachable from the panel (row or fold).
  const allHrefs = panel.byTag('a').map(a => a.getAttribute('href') || '');
  for (const id of ['DOC-0047', 'DOC-0048', 'DOC-0049', 'DOC-0050']) assert.ok(allHrefs.some(h => h.includes(`/doc/${id}`)), `${id} reachable`);
}
{
  // Older server (no supplements fields): every row shows, no folds.
  const docs = [row('DOC-0047', 1, 'report', 'Main report'), row('DOC-0048', 2, 'report', 'Child study')];
  const ctx = {project: 'mockid', arg: 'toy', kind: 'round', params: new URLSearchParams(), api: async () => topicPayload(docs)};
  const {node} = await discussionsPage(ctx);
  const panel = node.byClass('discuss-docs-panel')[0];
  assert.equal(panel.byTag('tr').length, 3, 'old payload: all rows');
  assert.equal(panel.byClass('discuss-doc-supplements').length, 0);
  console.log('topic documents fold + hiding passed');
}
{
  // The topic counts main documents and supplements; a closed round's main documents
  // go to the vault, the ones checked when it has several.
  const main = (id, seq) => row(id, seq, 'document', `Main ${id}`, {role: 'main', round_no: 1, supplements: []});
  const docs = [main('DOC-0001', 1), main('DOC-0002', 2), row('DOC-0001-S01', 3, 'document', 'Check', {role: 'supplement', supplements: []})];
  const rounds = [
    {round_no: 1, status: 'closed', docs: docs.slice(0, 2)},
    // Round 2 revised DOC-0001 of round 1, which is not its own to promote.
    {round_no: 2, status: 'closed', docs: [docs[0], {...main('DOC-0003', 4), round_no: 2}]},
    {round_no: 3, status: 'closed', docs: []},
  ];
  const payload = topicPayload(docs); payload.data.rounds = rounds;
  const posts = [], asked = [];
  window.confirm = text => { asked.push(text); return true; };
  globalThis.fetch = async (url, options) => {
    posts.push([String(url), JSON.parse(options.body)]);
    const text = JSON.stringify({data: {}});
    return {ok: true, status: 200, headers: new Map(), text: async () => text, json: async () => ({data: {}})};
  };
  const {node} = await discussionsPage({project: 'mockid', arg: 'toy', kind: 'round', params: new URLSearchParams(), api: async () => payload});
  assert.match(node.byClass('topic-gauge-docs')[0].textContent, /2 main · 1 supplementary/);
  const promote = card => card.byTag('button').filter(b => b.getAttribute('data-act') === 'promote');
  const card = no => node.byClass('discuss-round-card').find(c => c.getAttribute('data-round') === String(no));
  const [first, second, third] = [1, 2, 3].map(card);
  assert.equal(promote(third).length, 0, 'a round without a document offers nothing');
  assert.equal(second.byClass('discuss-promote').length, 0, 'one main document: no choice to make');
  const boxes = first.byTag('input').filter(i => i.getAttribute('type') === 'checkbox');
  assert.equal(boxes.length, 2);
  promote(first)[0].dispatch('click');
  assert.equal(asked.length, 0, 'nothing checked, nothing sent');
  boxes[1].checked = true;
  promote(first)[0].dispatch('click');
  for (let i = 0; i < 6; i++) await new Promise(r => setTimeout(r, 0));
  assert.match(asked[0], /1 main document of Round #1/);
  assert.ok(posts[0][0].endsWith('/topics/toy/rounds/1/promote'), posts[0][0]);
  assert.deepEqual(posts[0][1], {docs: ['DOC-0002']});
  console.log('document counts and promote choice passed');
}
// ---- MethodologyDocPage fixtures -----------------------------------------
function docEnv(over = {}) {
  return {
    doc_id: 'DOC-0047', title: 'Main report', doc_kind: 'report', round_id: 'toy',
    html: '<h2 id="s1">Alpha</h2><p>main body</p><h2 id="s2">Beta</h2><p>more body</p>',
    versionSeq: 1, current_version_seq: 1, versions: [{version_seq: 1, annotation_count: 0}],
    annotations: [], records: [], decisions: [], annotationIndex: [],
    capabilities: {annotate: false},
    sha256: 'x', supplements: [], supplementParents: [], ...over,
  };
}
async function loadDoc(env, params = '') {
  const ctx = {project: 'mockid', arg: env.doc_id, params: new URLSearchParams(params), api: async () => ({data: JSON.parse(JSON.stringify(env))})};
  const page = new MethodologyDocPage(ctx, {onToast: () => {}});
  document.body.append(page.node);
  await page.load(); await settle();
  return page;
}
// ---- main DOC: Contents gains Supplements; click stores the ----
// ---- reading position; a fresh load at that version restores it ---------
{
  sessionMap.clear(); scrollCalls.length = 0; globalThis.scrollY = 0;
  const page = await loadDoc(docEnv({supplements: [childEntry], html: '<h2 id="s1">Alpha</h2><p><a class="wl supplement" data-slot="S01">S01</a></p>'}));
  const inline = page.node.byClass('supplement')[0];
  inline.dispatch('click');
  assert.equal(sessionMap.size, 1, 'inline references also remember position');
  sessionMap.clear();
  const side = page.node.byClass('outline-side')[0];
  assert.ok(side, 'outline side rendered');
  const section = side.byClass('doc-supplements-contents')[0];
  assert.ok(section, 'supplements in left Contents');
  assert.match(section.textContent, /Supplements/);
  assert.match(section.textContent, /DOC-0047\/S01/);
  const link = section.byClass('doc-supplement-link')[0];
  assert.equal(link.getAttribute('href'), '#/p/mockid/methodology/doc/DOC-0048?v=2&parent=DOC-0047&pv=1&slot=S01');
  assert.equal(page.node.byClass('discuss-supplement-source').length, 0, 'main doc has no source banner');
  globalThis.scrollY = 420;
  link.dispatch('click');
  assert.equal(sessionMap.size, 1, 'click remembered the reading position');
  page.destroy();
  const back = await loadDoc(docEnv({supplements: [childEntry]}), 'v=1');
  await new Promise(r => setTimeout(r, 60)); await settle();
  assert.ok(scrollCalls.some(c => c && c.top === 420), 'return restored scroll 420: ' + JSON.stringify(scrollCalls));
  assert.equal(sessionMap.size, 0, 'position consumed once');
  back.destroy();
  S.rememberReturnPosition(globalThis.sessionStorage, 'mockid/DOC-0047', 1, {y: 735});
  const targeted = await loadDoc(docEnv({supplements: [childEntry]}), 'v=1&ann=ANN-1');
  assert.equal(sessionMap.size, 0, 'explicit landing discards old position');
  assert.ok(!scrollCalls.some(c => c?.top === 735));
  targeted.destroy();
  console.log('main doc contents + reading-position return passed');
}
// ---- supplement DOC: alias chip + source banner (direct open, and by ----
// ---- URL params when the payload carries no parents) ---------------------
{
  const child = docEnv({doc_id: 'DOC-0048', title: 'Child study', versionSeq: 2, current_version_seq: 2, versions: [{version_seq: 2, annotation_count: 0}], supplementParents: [parentEntry]});
  const page = await loadDoc(child);
  const head = page.node.byClass('discuss-document-header')[0];
  assert.ok(head.byClass('chip').some(c => c.textContent === 'DOC-0047/S01'), 'level alias chip in header');
  const banner = page.node.byClass('discuss-supplement-source')[0];
  assert.ok(banner, 'source banner for directly opened supplement');
  const order = page.node.children;
  assert.ok(order.indexOf(banner) < order.findIndex(n => n.byClass('doc-main').length), 'the source is named above the text, not under the page');
  assert.match(banner.textContent, /DOC-0047\/S01/); assert.match(banner.textContent, /Main report/);
  const back = banner.byClass('discuss-supplement-back')[0];
  assert.equal(back.getAttribute('href'), '#/p/mockid/methodology/doc/DOC-0047?v=1', 'back to the original parent version');
  assert.equal(page.node.byClass('doc-supplements-contents').length, 0, 'no supporting section without own supplements');
  page.destroy();
  const page2 = await loadDoc(docEnv({doc_id: 'DOC-0048', title: 'Child study', versionSeq: 2, current_version_seq: 2, versions: [{version_seq: 2, annotation_count: 0}], supplementParents: []}), 'v=2&parent=DOC-0047&pv=3&slot=S01');
  const banner2 = page2.node.byClass('discuss-supplement-source')[0];
  assert.ok(banner2, 'source banner from URL params alone');
  assert.equal(banner2.byClass('discuss-supplement-back')[0].getAttribute('href'), '#/p/mockid/methodology/doc/DOC-0047?v=3');
  assert.equal(page2.hrefForVersion(1, child), '#/p/mockid/methodology/doc/DOC-0048?v=1&parent=DOC-0047&pv=3&slot=S01');
  assert.equal(page2.hrefForVersion('current', child), '#/p/mockid/methodology/doc/DOC-0048?parent=DOC-0047&pv=3&slot=S01');
  page2.destroy();
}
// ---- old payload (no supplement fields at all): page unchanged ----------
{
  const env = docEnv({}); delete env.supplements; delete env.supplementParents;
  const page = await loadDoc(env);
  assert.equal(page.node.byClass('doc-supplements-contents').length, 0);
  assert.equal(page.node.byClass('discuss-supplement-source').length, 0);
  assert.ok(!page.node.byClass('discuss-document-header')[0].byClass('chip').some(c => /\/S\d+/.test(c.textContent)), 'no alias chip');
  assert.match(page.node.textContent, /main body/);
  page.destroy();
  console.log('supplement source banner + old-page behaviour passed');
}
console.log('ok');
