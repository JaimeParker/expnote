// The annotation panel on a tree without C/D's `annotation-activity.js`
// (an older static export, or the module not built yet). The loader simulates a missing file, so the dynamic import in annotator.js fails exactly as it
// does in such a tree: the cards, the folded threads and every control must
// still render, and nothing may escape as an unhandled rejection.
import assert from 'node:assert/strict';
import {register} from 'node:module';
register('./annotation-activity.hook.mjs', import.meta.url, {data: {absent: true}});
import {Element_, Text_, installDom} from './dom_shim.mjs';

const dom = installDom();
globalThis.MutationObserver = class { observe() {} disconnect() { this.disconnected = true; } };
globalThis.innerWidth = 1200; globalThis.innerHeight = 800;
Element_.prototype.matches = function () { return false; };
Element_.prototype.closest = function () { return null; };
Element_.prototype.scrollIntoView = function () {};
Object.defineProperty(Element_.prototype, 'parentElement', {configurable: true, get() { return this.parentNode; }});
Object.defineProperty(Text_.prototype, 'parentElement', {configurable: true, get() { return this.parentNode; }});

const rejections = [];
process.on('unhandledRejection', e => rejections.push(e));

const settle = async (n = 12) => { for (let i = 0; i < n; i++) await new Promise(r => setTimeout(r, 0)); };
const {annotate} = await import('/research/annotator.js');
(await import('/research/i18n-research.js')).setLang('en');

// The module really is absent from this tree.
let missing = false;
try { await import('/research/annotation-activity.js'); } catch { missing = true; }
assert.equal(missing, true, 'the activity module is absent, as on an older static export');

const root = new Element_('article');
const para = new Element_('p');
para.append(new Text_('body text'));
root.append(para);
const host = new Element_('div');
dom.body.append(host, root);
const writes = [];
const panel = annotate(root, {
  doc_id: 'DOC-1', sha256: 'sha', project_id: 'p', versionSeq: 2,
  activeDraftBatch: {batch_id: 'BAT-1', version: 3},
  batchActions: [], batches: [],
  annotations: [
    {id: 'ANN-1', label: 'ANN-1', kind: 'comment', status: 'open', version: 2, visibility: 'published', origin: 'ui', body: 'published body', anchor: {exact: 'body text'}, unreadCount: 1, replies: [{author_type: 'agent', author_model: 'Model', body: 'an answer'}]},
    {id: 'ANN-2', label: 'ANN-2', kind: 'comment', status: 'draft', version: 1, visibility: 'draft', origin: 'ui', body: 'a draft', anchor: {exact: 'body text'}, batch_id: 'BAT-1', replies: []},
  ],
}, async (...args) => { writes.push(args); }, async () => {}, false, host);
await settle();

const cards = panel.byClass('annotation-card');
assert.equal(cards.length, 2, 'both cards render without the module');
const thread = cards[0].byClass('annotation-thread')[0];
assert.ok(thread, 'the published replies still fold');
// Ordinary published: the body renders outside the fold even without the
// activity module, and the fold title is only the counts.
assert.ok(cards[0].textContent.includes('published body'), 'the card body renders in full');
assert.ok(!thread.byClass('annotation-thread-body')[0].textContent.includes('published body'), 'the body is not inside the reply fold');
assert.equal(thread.byTag('summary')[0].textContent, '1 reply1 unread', 'fold title is only reply count + unread count');
assert.equal(thread.byClass('annotation-replies')[0].byTag('li').length, 1, 'the replies still render');
assert.equal(thread.byClass('annotation-reply-fold').length, 1, 'the follow-up box still renders');
assert.equal(cards[0].byTag('select').length, 1, 'the status select still renders (inside More)');
assert.equal(cards[0].byClass('annotation-more')[0].getAttribute('aria-label').length > 0, true, 'the More button renders');
assert.equal(cards[0].byClass('annotation-reply-open').length, 1, 'the reply bubble renders');
// The folded row still shows the unread mark (the panel's own count).
assert.equal(thread.getAttribute('data-unread'), '1');
// The draft card still offers its controls, send-now included: locate/
// edit/send-now/delete stay quick head tools, More carries routing only.
assert.ok(cards[1].byTag('button').some(b => b.textContent.length > 0), 'toggle labels still render');
assert.equal(cards[1].byClass('annotation-send-now').length, 1, 'send-now icon renders without the activity module');
assert.deepEqual(cards[1].byClass('annotation-card-tools')[0].children.map(b => b.getAttribute('aria-label')), ['Locate', 'Edit', 'Turn into a question and send', 'Delete', 'More'], 'draft head tools render without the activity module');
assert.equal(cards[1].byClass('annotation-card-more')[0].byClass('annotation-delete').length, 0, 'delete draft is a head tool, not inside More, without the activity module');
assert.equal(cards[1].byClass('annotation-card-tools')[0].byClass('annotation-delete').length, 1, 'delete draft in the head tools without the activity module');
assert.equal(cards[1].byClass('annotation-card-more')[0].byClass('annotation-category-toggle').length, 1, 'type toggle grouped inside More without the activity module');
assert.equal(root.textContent, 'body text', 'the document body is untouched');
// No light panel was mounted, and nothing escaped as an unhandled rejection.
assert.equal(panel.byClass('annotation-activity').length, 0);
assert.deepEqual(rejections.map(String), [], 'a missing activity module must not raise');
console.log('ok');
