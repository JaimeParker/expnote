// Each page family shows exactly the annotation controls it declares
// (`static annotations`), through its own adapter, in the one card and
// composer layout: methodology the full set, the plan and result pages and
// the Runs document Ask now and Request change, published at once. The last
// line prints the declarations for test_annotation_declarations.py, which
// checks them against the intents the server accepts.
// usage: RESEARCH_STATIC=<static> node --import ./register.mjs annotation_families.mjs
import assert from 'node:assert/strict';
import {Element_, Text_, installDom} from './dom_shim.mjs';
installDom();
Object.defineProperty(Element_.prototype, 'parentElement', {configurable: true, get() { return this.parentNode; }});
Object.defineProperty(Text_.prototype, 'parentElement', {configurable: true, get() { return this.parentNode; }});
Element_.prototype.matches = function (selector) { return selector.split(',').includes(this.tagName.toLowerCase()); };
Element_.prototype.closest = function (selector) {
  for (let n = this; n; n = n.parentNode) if (n.matches(selector)) return n;
  return null;
};
globalThis.MutationObserver = class { observe() {} disconnect() {} };
globalThis.IntersectionObserver = class { observe() {} disconnect() {} };
globalThis.getComputedStyle = () => ({display: 'block', visibility: 'visible', userSelect: 'auto'});
globalThis.innerWidth = 1200;
globalThis.innerHeight = 800;
document.compatMode = 'CSS1Compat';

const {annotate} = await import('/research/annotator.js');
const {MethodologyDocPage} = await import('/research/discussions.js');
const {PlainNotePage, PlanDocPage, ResultDocPage} = await import('/research/pages.js');
const {SqliteDocPage} = await import('/research/runs/doc-page.js');
const {setLang} = await import('/research/i18n-research.js');
setLang('en');

const thread = {
  id: 'ANN-1', label: 'ANN-1', kind: 'comment', status: 'open', version: 2, visibility: 'published', origin: 'ui',
  author_type: 'user', body: 'A question', anchor: {startOffset: 100, endOffset: 104, exact: 'zzzz'}, replies: [],
};
const caps = (over = {}) => ({annotate: true, batches: false, decide: false, recordVersion: true, ...over});
const block = (over = {}) => ({docId: 'DOC-1', sha256: 'sha', versionSeq: 2, versions: [], annotations: [thread], carriedOpen: [], capabilities: caps(), ...over});
const ctx = {project: 'mockid', arg: 'X-1', params: new URLSearchParams(), invalidateProject: async () => {}};
const families = {
  methodology: [MethodologyDocPage, {doc_id: 'DOC-1', sha256: 'sha', versionSeq: 2, annotations: [thread], capabilities: caps({batches: true, decide: true, recordVersion: false}), activeDraftBatch: null, batches: []}],
  plan: [PlanDocPage, {plan: {id: 'PLAN-1'}, annotation: block()}],
  result: [ResultDocPage, {annotation: block()}],
  runs: [SqliteDocPage, {id: 'doc-a', annotation: block()}],
};
const shown = el => !el.hidden && !el.hasAttribute('hidden');
const visibleLabels = box => box.byTag('button').filter(shown).map(b => b.textContent);
const declarations = {};
for (const [name, [Page, env]] of Object.entries(families)) {
  const page = Object.create(Page.prototype);
  Object.assign(page, {ctx, env, opts: {}, ws: null});
  declarations[name] = page.annotationsDeclared();
  // Mount the annotator the way the page's mount() does.
  const cell = new Element_('td'); cell.append(new Text_('alpha beta gamma'));
  cell.dataset.tableIdx = '0'; cell.dataset.row = '0'; cell.dataset.col = '0';
  const row = new Element_('tr'); row.append(cell);
  const root = new Element_('article'); root.append(row);
  const host = new Element_('div'); document.body.append(host, root);
  const panel = annotate(root, page.annotatorData(env), async () => ({}), async () => {}, page.readonlyOf(env), host, null, page.annotatorAdapter(env));
  root.dispatch('dblclick', {target: cell});
  const composer = document.body.children.filter(n => n.getAttribute('class') === 'annotation-composer').at(-1);
  const [card] = panel.byClass('annotation-card');
  const statuses = card.byClass('annotation-status-select')[0].byTag('option').map(o => o.getAttribute('value'));
  const full = name === 'methodology';
  // The composer: Save with the category and intent selects, or one button per intent.
  assert.deepEqual(visibleLabels(composer), full ? ['Ask now', 'Save', 'Cancel'] : ['Ask now', 'Request change', 'Cancel'], name);
  assert.equal(composer.byClass('annotation-category-select').length, full ? 1 : 0, `${name}: category select`);
  assert.deepEqual(composer.byClass('annotation-intent-select').flatMap(s => s.byTag('option').map(o => o.getAttribute('value'))),
    full ? ['comment', 'question', 'revision', 'research'] : [], `${name}: intent select`);
  // One card layout: Locate, reply and More in the head; status and Decide in More.
  assert.deepEqual(card.byClass('annotation-card-head')[0].byClass('annotation-card-tools')[0].children.map(b => b.getAttribute('aria-label')),
    ['Locate', 'Reply', 'More'], `${name}: head tools`);
  assert.deepEqual(statuses, full ? ['open', 'needs_research', 'answered', 'settled', 'dismissed'] : ['open', 'answered', 'settled', 'dismissed'], `${name}: statuses`);
  assert.equal(card.byClass('annotation-more-group').some(g => g.getAttribute('data-group') === 'conclusion'), full, `${name}: Record decision`);
  assert.equal(card.byClass('chip').filter(c => /question|ask/i.test(c.textContent)).length <= 1, true, `${name}: one intent chip at most`);
  // The panel: the Review complete queue and the draft filter come with drafts and batches.
  assert.equal(panel.byClass('annotation-queue').length, full ? 1 : 0, `${name}: Review complete queue`);
  assert.equal(panel.byClass('annotation-filters')[0].byTag('button').length, full ? 4 : 3, `${name}: draft filter`);
  assert.equal(page.annotationFeaturesOf(env).recordVersion, !full, `${name}: Record this version`);
  console.log(`${name}: declared controls only passed`);
}
// A server capability only narrows: batches on a page that declares none add nothing.
{
  const page = Object.assign(Object.create(ResultDocPage.prototype), {ctx, opts: {}});
  const features = page.annotationFeaturesOf({annotation: block({capabilities: caps({batches: true, decide: true})})});
  assert.deepEqual([features.drafts, features.batches, features.decide], [false, false, false]);
  console.log('server capabilities never add an undeclared feature passed');
}
// Resizable reader columns: each family declares its own store key, or fixed columns.
{
  const keys = Object.fromEntries(Object.entries(families).map(([name, [Page]]) =>
    [name, Object.assign(Object.create(Page.prototype), {ctx, opts: {}}).resizableReaderStoreKey()]));
  assert.deepEqual(keys, {methodology: 'methodology.readerWidths', plan: null, result: 'overview.readerWidths', runs: null});
  // The outline key comes from the family's declared kind, never its class name.
  const outlineKeys = Object.fromEntries([...Object.entries(families).map(([name, [Page]]) => [name, Page]), ['note', PlainNotePage]]
    .map(([name, Page]) => [name, Object.assign(Object.create(Page.prototype), {ctx, opts: {}}).outlineStoreKey()]));
  assert.deepEqual(outlineKeys, {methodology: 'doc.outlineHidden.methodology', plan: 'doc.outlineHidden.plan',
    result: 'doc.outlineHidden.result', runs: 'doc.outlineHidden.runs', note: 'doc.outlineHidden.note'});
  console.log('resizable column and outline keys per family passed');
}
// The version banners (VersionedDocPage.versionBanners) on every family: an older
// version reads as a read-only snapshot with the way back (methodology names the
// current version, the documents API does not), and a previous version with open
// annotations is linked, its compare bound to the toggle of the tree it was built in.
{
  const versions = [{version_seq: 1}, {version_seq: 2}];
  const older = caps({annotate: false, recordVersion: false, readonlyReason: 'historical version'});
  const olderEnvs = {
    methodology: {doc_id: 'DOC-1', versionSeq: 1, current_version_seq: 2, versions},
    plan: {plan: {id: 'PLAN-1'}, annotation: block({versionSeq: 1, versions, capabilities: older})},
    result: {annotation: block({versionSeq: 1, versions, capabilities: older})},
    runs: {id: 'doc-a', annotation: block({versionSeq: 1, versions, capabilities: older})},
  };
  for (const [name, [Page, currentEnv]] of Object.entries(families)) {
    const page = Object.assign(Object.create(Page.prototype), {ctx, opts: {}});
    const env = olderEnvs[name];
    const banner = page.versionBanners(env);
    assert.equal(banner.getAttribute('class'), 'discussion-banner discussion-archived doc-version-banner', name);
    assert.equal(banner.byTag('span')[0].textContent, 'Browsing a read-only snapshot of historical version v1 with its original annotations', name);
    const back = banner.byTag('a')[0];
    assert.equal(back.textContent, name === 'methodology' ? 'Back to latest v2' : 'Back to the current version', name);
    assert.equal(back.getAttribute('href'), page.hrefForVersion('current', env), name);
    assert.equal(page.versionBanners({...currentEnv, versions}), null, `${name}: no banner on the current version`);
  }
  const page = Object.assign(Object.create(MethodologyDocPage.prototype), {ctx, opts: {}});
  const opened = [];
  page._toggleDiff = () => opened.push('built');
  const prev = page.versionBanners({doc_id: 'DOC-1', versionSeq: 2, current_version_seq: 2, versions, previousVersionBanner: {versionSeq: 1, openCount: 2}});
  page._toggleDiff = () => opened.push('staged later');
  assert.equal(prev.byTag('a')[0].textContent, 'View previous version v1 (2 historical open annotations) →');
  const [compare] = prev.byTag('button');
  assert.equal(compare.textContent, 'Compare v1 ↔ v2');
  compare.dispatch('click', {});
  assert.deepEqual(opened, ['built']);
  console.log('version banners on every family passed');
}
console.log(`DECLARATIONS ${JSON.stringify(declarations)}`);
