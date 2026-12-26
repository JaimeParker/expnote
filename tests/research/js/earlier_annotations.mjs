// The "Earlier versions" group of the annotation panel: unresolved annotations
// of older versions on the current page of an Overview or Runs document.
// usage: RESEARCH_STATIC=<static> node --import ./register.mjs earlier_annotations.mjs
import assert from 'node:assert/strict';
import {Element_, Text_, installDom} from './dom_shim.mjs';
installDom();
Object.defineProperty(Element_.prototype, 'parentElement', {configurable: true, get() { return this.parentNode; }});
Object.defineProperty(Text_.prototype, 'parentElement', {configurable: true, get() { return this.parentNode; }});
globalThis.MutationObserver = class { observe() {} disconnect() {} };
globalThis.getComputedStyle = () => ({display: 'block', visibility: 'visible', userSelect: 'auto'});
document.compatMode = 'CSS1Compat';
Element_.prototype.matches = () => false;
document.createRange = () => ({setStart() {}, setEnd() {}, setStartBefore() {}, setEndAfter() {}});
const {annotate} = await import('/research/annotator.js');
const {DocumentReaderPage, AnnotatableDocPage} = await import('/research/doc-page.js');
const {setLang} = await import('/research/i18n-research.js');
const settle = async () => { for (let i = 0; i < 4; i++) await new Promise(r => setTimeout(r, 0)); };

const earlier = () => ({
  id: 'ANN-7', label: 'ANN-7', kind: 'comment', status: 'answered', version: 3, visibility: 'published', origin: 'ui',
  author_type: 'user', body: 'please fix this', version_seq: 2, versionSeq: 2, anchor: {exact: 'old quoted words'},
  replies: [{reply_id: 1, author_type: 'agent', body: 'done in the new text'}],
});
// The Overview pages' declaration (DocumentsApiPage).
const overview = {annotations: {intents: ['question', 'comment', 'revision', 'research'], statuses: ['open', 'answered', 'settled', 'dismissed']},
  createPath: 'annotations', send: null, hrefForVersion: (seq) => `#/plan/PLAN-002?v=${seq}`};
function mount(data, {adapter = overview, readonly = false} = {}) {
  const root = new Element_('article'); root.append(new Text_('current text'));
  const writes = [], followups = [];
  const host = new Element_('div'); document.body.append(host, root);
  let reloads = 0;
  const panel = annotate(root, {sha256: 's', versionSeq: 3, annotations: [], ...data},
    async (...a) => { writes.push(a); }, async () => { reloads++; }, readonly, host, null,
    {...adapter, writeFor: () => async (...a) => { followups.push(a); }});
  return {panel, writes, followups, reloads: () => reloads};
}

setLang('en');
{
  const {panel, followups, writes, reloads} = mount({earlierOpen: [earlier()]});
  const [group] = panel.byClass('annotation-earlier');
  assert.ok(group, 'the group renders');
  assert.match(group.byTag('h3')[0].textContent, /Earlier versions/);
  const [card] = group.byClass('annotation-card');
  assert.equal(card.getAttribute('data-ann-id'), 'ANN-7');
  assert.equal(card.byClass('annotation-earlier-version')[0].textContent, 'v2');
  assert.equal(card.byClass('annotation-earlier-quote')[0].textContent, 'old quoted words');
  assert.match(card.textContent, /please fix this/);
  assert.match(card.textContent, /done in the new text/);
  const link = card.byTag('a').find(a => a.textContent === 'View in v2');
  assert.equal(link.getAttribute('href'), '#/plan/PLAN-002?v=2');
  assert.equal(card.byClass('annotation-locate').length, 0, 'not located in the current text');

  card.byTag('textarea')[0].value = 'thanks';
  card.byTag('button').find(b => b.textContent === 'Reply').dispatch('click');
  await settle();
  assert.deepEqual(followups[0], ['annotations/ANN-7/reply', {expectedVersion: 3, body: 'thanks'}]);
  const select = card.byClass('annotation-status-select')[0];
  select.value = 'settled';
  select.dispatch('change');
  await settle();
  assert.deepEqual(followups[1], ['annotations/ANN-7/status', {expectedVersion: 4, status: 'settled'}]);
  assert.equal(writes.length, 0, 'follow-ups use the follow-up route');
  assert.equal(reloads(), 2);
}
// Nothing to show: nothing rendered.
for (const data of [{}, {earlierOpen: []}]) {
  assert.equal(mount(data).panel.byClass('annotation-earlier').length, 0);
}
// Annotating switched off: the thread reads, with no controls.
{
  const {panel} = mount({earlierOpen: [earlier()], capabilities: {annotate: false}});
  const [card] = panel.byClass('annotation-card');
  assert.equal(card.byTag('textarea').length, 0);
  assert.equal(card.byClass('annotation-status-select').length, 0);
}
// Methodology (batches) payloads carry no list: the panel is as before.
{
  const current = {...earlier(), id: 'ANN-8', label: 'ANN-8', version_seq: 3, versionSeq: 3};
  const {panel} = mount({doc_id: 'DOC-1', annotations: [current], carriedOpen: [earlier()], activeDraftBatch: null, batchActions: []},
    {adapter: {}});
  assert.equal(panel.byClass('annotation-earlier').length, 0);
  assert.equal(panel.byClass('annotation-card').length, 1);
}
for (const [lang, heading, view] of [['zh', '更早版本的批注', '在 v2 中查看'], ['mixed', '更早版本的批注', '在 v2 中查看']]) {
  setLang(lang);
  const {panel} = mount({earlierOpen: [earlier()]});
  const [group] = panel.byClass('annotation-earlier');
  assert.match(group.byTag('h3')[0].textContent, new RegExp(heading));
  assert.ok(group.byTag('a').some(a => a.textContent === view), lang);
}
// The server's rendered Markdown (`bodyHtml`) is what a card shows, for the body and each reply.
{
  const md = {...earlier(), id: 'ANN-9', label: 'ANN-9', version_seq: 3, versionSeq: 3,
    body: '**Short** answer', bodyHtml: '<p><strong>Short</strong> answer</p>',
    replies: [{reply_id: 1, author_type: 'agent', body: '- one\n- two', bodyHtml: '<ul><li>one</li><li>two</li></ul>'}]};
  const {panel} = mount({annotations: [md]});
  const [card] = panel.byClass('annotation-card');
  // The shim keeps a prose block's HTML as written (`innerHTML`).
  const shown = card.byClass('discuss-md').map(el => el.innerHTML);
  assert.deepEqual(shown, ['<p><strong>Short</strong> answer</p>', '<ul><li>one</li><li>two</li></ul>'], 'the body and the reply are rendered');
  assert.doesNotMatch(card.textContent, /\*\*Short\*\*|- one/, 'no Markdown source on the card');
}
// Document pages hand their version links to the panel, and `?ann=` finds an earlier card.
{
  const env = {annotation: {annotations: [], carriedOpen: [], earlierOpen: [earlier()], capabilities: {}}};
  const page = new AnnotatableDocPage({project: 'mockid', params: new URLSearchParams(), api: async () => ({})});
  globalThis.location = {hash: '#/doc/doc-a'};
  assert.equal(page.annotatorAdapter(env).hrefForVersion(2), '#/doc/doc-a?v=2');
  assert.equal(page.resolveAnnotation('ANN-7', env).id, 'ANN-7');
}
console.log('earlier versions group passed');
