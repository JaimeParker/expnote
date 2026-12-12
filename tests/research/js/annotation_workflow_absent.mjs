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
Object.defineProperty(Element_.prototype, 'parentElement', {configurable: true, get() { return this.parent; }});
Object.defineProperty(Text_.prototype, 'parentElement', {configurable: true, get() { return this.parent; }});

const rejections = [];
process.on('unhandledRejection', e => rejections.push(e));

const settle = async (n = 12) => { for (let i = 0; i < n; i++) await new Promise(r => setTimeout(r, 0)); };
const {annotate} = await import('/research/annotator.js');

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
assert.ok(thread, 'the published thread still folds');
assert.equal(thread.byClass('annotation-thread-count')[0].textContent.length > 0, true);
assert.equal(thread.byClass('annotation-replies')[0].byTag('li').length, 1, 'the replies still render');
assert.equal(thread.byClass('annotation-reply-fold').length, 1, 'the follow-up box still renders');
assert.equal(cards[0].byTag('select').length, 1, 'the status select still renders');
// The folded row still shows the unread mark (the panel's own count).
assert.equal(thread.getAttribute('data-unread'), '1');
// The draft card still offers its controls, send-now included.
assert.ok(cards[1].byTag('button').some(b => b.textContent.length > 0));
assert.equal(root.textContent, 'body text', 'the document body is untouched');
// No light panel was mounted, and nothing escaped as an unhandled rejection.
assert.equal(panel.byClass('annotation-activity').length, 0);
assert.deepEqual(rejections.map(String), [], 'a missing activity module must not raise');
console.log('ok');
