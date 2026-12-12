// Frontend A/B of the annotation workflow v2 (docs/design/annotation-workflow-v2.md).
//
//   A  the folded thread (ANN, first line, reply count, unread mark, status;
//      expanded state kept per project/document/version/ANN and never moved by
//      a refresh or a new reply), "转为提问并发送" on an existing draft, and the
//      record-only note (intent hidden, Ask hidden, never sent).
//   B  the review dialog: per-draft tick / body / intent / category, notes set
//      apart, the selection posted for the ticked rows only (notes included),
//      the whole request kept, an empty selection never widening to the batch.
//
// The C/D worker's `annotation-activity.js` is stubbed through the loader so
// its mount can be observed without the module being in the tree.
import assert from 'node:assert/strict';
import {register} from 'node:module';
import {Element_, Text_, installDom, toHtml, walk} from './dom_shim.mjs';

// C/D's `annotation-activity.js` is stubbed for this file: a loader hook
// registered last wins, so the test double answers the specifier
// annotator.js imports whether or not the real module is in the tree. The
// "module missing" case runs in annotation_workflow_absent.mjs (a hook
// cannot be switched off from here: it has its own thread).
register('./annotation-activity.hook.mjs', import.meta.url);

const dom = installDom();
globalThis.MutationObserver = class { observe() {} disconnect() { this.disconnected = true; } };
globalThis.innerWidth = 1200; globalThis.innerHeight = 800;
// The production browser supplies these; this fixture has no layout.
Element_.prototype.matches = function () { return false; };
Element_.prototype.closest = function () { return null; };
Element_.prototype.scrollIntoView = function () { this.scrolledIntoView = true; };
Object.defineProperty(Element_.prototype, 'parentElement', {configurable: true, get() { return this.parent; }});
Object.defineProperty(Text_.prototype, 'parentElement', {configurable: true, get() { return this.parent; }});
const activityCalls = [];
globalThis.__activityCalls = activityCalls;

const settle = async (n = 6) => { for (let i = 0; i < n; i++) await new Promise(r => setTimeout(r, 0)); };
const el = (tag, ...children) => { const n = new Element_(tag); n.append(...children); return n; };
const {setLang} = await import('/research/i18n-research.js');
const {annotate, publishDialog, intentOf, intentForWrite, ANNOTATION_INTENTS} = await import('/research/annotator.js');

// The label follows the id unless one is given, so a card and its folded
// thread row always name the same annotation.
const draft = (over = {}) => {
  const id = over.id ?? 'ANN-1';
  return {
    id, label: id, kind: 'comment', status: 'draft', version: 3,
    visibility: 'draft', origin: 'ui', body: 'draft body', anchor: {exact: 'x'},
    replies: [], batch_id: 'BAT-1', version_sha256: 'sha', ...over,
  };
};
const published = (over = {}) => {
  const id = over.id ?? 'ANN-2';
  return {
    id, label: id, kind: 'comment', status: 'open', version: 4,
    visibility: 'published', origin: 'ui', body: 'published body', anchor: {exact: 'x'},
    replies: [], ...over,
  };
};
const mount = (annotations, over = {}, onToast = null) => {
  const writes = [];
  const root = el('article', el('p', new Text_('body text')));
  // Appended to the document body: the shim's isConnected walk is true
  // (it is a getter, so assigning to it would throw in a module).
  const host = new Element_('div');
  dom.body.append(host, root);
  const panel = annotate(root, {
    doc_id: 'DOC-1', sha256: 'sha', project_id: 'p', versionSeq: 2,
    annotations, activeDraftBatch: null, batchActions: [], batches: [],
    ...over,
  }, async (...args) => { writes.push(args); }, async () => {}, false, host, onToast);
  return {panel, writes, root, host};
};
const cardOf = (panel, id) => panel.byClass('annotation-card').find(c => c.getAttribute('data-ann-id') === id);
const threadOf = (panel, id) => cardOf(panel, id).byClass('annotation-thread')[0];
const buttonOf = (root, text) => root.byTag('button').find(b => b.textContent === text);

// ---- intents: the vocabulary, what a write sends, and the note exception ----
{
  assert.deepEqual(ANNOTATION_INTENTS, ['comment', 'question', 'revision', 'research']);
  for (const v of ANNOTATION_INTENTS) assert.equal(intentOf(v), v);
  for (const v of ['note', 'shout', '', null, undefined, 3]) assert.equal(intentOf(v), null, String(v));
  assert.equal(intentOf({intent: 'research'}), 'research');
  // A note is record-only: it carries no intent. Anything else defaults to
  // plain feedback, and a chosen intent is kept.
  assert.equal(intentForWrite('question', 'read'), 'question');
  assert.equal(intentForWrite(null, 'read'), 'comment');
  assert.equal(intentForWrite('question', 'note'), null);
  assert.equal(intentForWrite('research', 'dispatch'), 'research');
  console.log('intent vocabulary and what a write sends passed');
}

// ---- the composer sends the intent; a note hides the intent and Ask now -----
{
  setLang('en');
  const {panel, writes} = mount([], {activeDraftBatch: {batch_id: 'BAT-1', version: 2}});
  const composer = dom.body.byClass('annotation-composer').at(-1);
  const category = composer.byClass('annotation-category-select')[0];
  const intent = composer.byClass('annotation-intent-select')[0];
  const hint = composer.byClass('annotation-note-hint')[0];
  const ask = composer.byTag('button').find(b => b.textContent === 'Ask now');
  assert.ok(category && intent && hint && ask, 'composer offers category, intent, note hint and Ask now');
  assert.deepEqual(intent.byTag('option').map(o => o.getAttribute('value')), ANNOTATION_INTENTS);
  assert.equal(intent.value, 'comment', 'a new annotation defaults to plain feedback');
  assert.equal(hint.hidden, true, 'no note hint while the annotation goes to the agent');
  assert.equal(ask.hidden, false, 'Ask now offered for a new annotation');
  // Choosing the note: the hint says it is not handed over (and is not
  // private), the intent has nothing to say, and Ask now is not offered.
  category.value = 'note'; category.dispatch('change');
  assert.equal(hint.hidden, false, 'note hint shown for 仅记录');
  assert.match(hint.textContent, /Not handed to the agent/);
  assert.match(hint.textContent, /can still read it/, 'the note is not private');
  assert.equal(intent.hidden, true, 'a note carries no intent');
  assert.equal(ask.hidden, true, 'Ask now hidden while the note is chosen');
  category.value = 'read'; category.dispatch('change');
  assert.equal(hint.hidden, true);
  assert.equal(intent.hidden, false);
  assert.equal(ask.hidden, true === false, 'Ask now back for a sendable annotation');
  // Create with a chosen intent.
  intent.value = 'research';
  intent.dispatch('change');
  assert.equal(ask.hidden, true);
  composer.byTag('textarea')[0].value = 'look this up';
  composer.byTag('button').find(b => b.textContent === 'Save draft').dispatch('click');
  await settle();
  assert.deepEqual(writes, [['docs/DOC-1/drafts', {
    body: 'look this up', anchor: null, expectedSha256: 'sha',
    category: 'read', intent: 'research',
  }, 'POST']]);
  // A note is created with no intent at all.
  writes.length = 0;
  category.value = 'note'; category.dispatch('change');
  composer.byTag('textarea')[0].value = 'just for me';
  composer.byTag('button').find(b => b.textContent === 'Save draft').dispatch('click');
  await settle();
  assert.deepEqual(writes, [['docs/DOC-1/drafts', {
    body: 'just for me', anchor: null, expectedSha256: 'sha',
    category: 'note', intent: null,
  }, 'POST']]);
  // Ask now is a question, and asks with the intent the server stores.
  writes.length = 0;
  category.value = 'read'; category.dispatch('change');
  intent.value = 'question';
  intent.dispatch('change');
  assert.equal(ask.hidden, false);
  composer.byTag('textarea')[0].value = 'why?';
  ask.dispatch('click');
  await settle();
  assert.deepEqual(writes, [['docs/DOC-1/asks', {
    expectedSha256: 'sha', versionSeq: 2, anchor: null, body: 'why?', intent: 'question',
  }, 'POST']]);
  // Ask now while the note is chosen sends nothing.
  writes.length = 0;
  category.value = 'note'; category.dispatch('change');
  composer.byTag('textarea')[0].value = 'never sent';
  ask.dispatch('click');
  await settle();
  assert.deepEqual(writes, [], 'a note is never sent by Ask now');
  walk(panel, n => { if (n.nodeType === 1) assert.equal(n.getAttribute('style'), null); });
  walk(composer, n => { if (n.nodeType === 1) assert.equal(n.getAttribute('style'), null); });
  setLang('mixed');
  console.log('composer intent, note hint, and note/Ask routing passed');
}

// ---- a draft card: intent select PATCHes; "转为提问并发送" converts --------
{
  setLang('en');
  const plain = draft();
  const noted = draft({id: 'ANN-3', label: 'ANN-3', category: 'note', intent: null});
  const other = draft({id: 'ANN-4', label: 'ANN-4', batch_id: 'BAT-OTHER'});
  const {panel, writes} = mount([plain, noted, other], {activeDraftBatch: {batch_id: 'BAT-1', version: 9}});
  const plainCard = cardOf(panel, 'ANN-1');
  const intentSel = plainCard.byClass('annotation-intent-select')[0];
  assert.ok(intentSel, 'a draft card offers the intent');
  assert.equal(intentSel.value, 'comment', 'a draft with no stored intent reads as plain feedback');
  intentSel.value = 'question';
  intentSel.dispatch('change');
  await settle();
  assert.deepEqual(writes, [['annotations/ANN-1', {expectedVersion: 3, intent: 'question'}, 'PATCH']]);
  // The category select keeps the intent in step: to a note clears it, back
  // from a note restores plain feedback.
  writes.length = 0;
  const categorySel = plainCard.byClass('annotation-category-select')[0];
  categorySel.value = 'note'; categorySel.dispatch('change');
  await settle();
  assert.deepEqual(writes, [['annotations/ANN-1', {expectedVersion: 3, category: 'note', intent: null}, 'PATCH']]);
  writes.length = 0;
  categorySel.value = 'read'; categorySel.dispatch('change');
  await settle();
  assert.deepEqual(writes, [['annotations/ANN-1', {expectedVersion: 3, category: 'read', intent: 'comment'}, 'PATCH']]);
  // Send now exists for a sendable draft of the active batch only.
  const sendOf = card => card.byTag('button').find(b => b.textContent === 'Turn into a question and send');
  assert.ok(sendOf(plainCard), 'send-now on a sendable draft of the active batch');
  assert.equal(sendOf(cardOf(panel, 'ANN-3')), undefined, 'no send-now on a note');
  // A note is record-only: its card offers no intent either.
  assert.equal(cardOf(panel, 'ANN-3').byClass('annotation-intent-select')[0].hidden, true, 'no intent on a note card');
  assert.equal(cardOf(panel, 'ANN-1').byClass('annotation-intent-select')[0].hidden, false);
  assert.equal(sendOf(cardOf(panel, 'ANN-4')), undefined, 'no send-now on another batch');
  // The conversion posts to the same prefix as its edits, with the three
  // versions it is checked against and the question intent.
  writes.length = 0;
  sendOf(plainCard).dispatch('click');
  await settle();
  assert.deepEqual(writes, [['annotations/ANN-1/send-now', {
    expectedVersion: 3,
    expectedBatchVersion: 9,
    expectedSha256: 'sha',
    body: 'draft body',
    intent: 'question',
  }, 'POST']]);
  // One conversion per click: a second click while the first is in flight
  // would ask the server to convert an already published ask.
  writes.length = 0;
  sendOf(plainCard).dispatch('click');
  sendOf(plainCard).dispatch('click');
  await settle();
  assert.equal(writes.length, 1, 'a second click while in flight sends nothing');
  setLang('mixed');
  console.log('draft intent select, category/intent coupling and send-now passed');
}

// ---- the folded thread: row, default, memory, no interference --------------
{
  setLang('en');
  dom.localStorage.clear();
  const threadAnn = published({
    id: 'ANN-T1', ask: true, body: 'Does this still hold under large noise?   It matters for §2.',
    status: 'open', replies: [
      {author_type: 'agent', author_model: 'Model', body: 'First answer'},
      {author_type: 'user', body: 'Follow-up'},
    ], unreadCount: 2, intent: 'question',
  });
  const asked = published({id: 'ANN-T2', kind: 'agent_question', status: 'open', body: 'Which baseline?', replies: []});
  const settled = published({id: 'ANN-T3', status: 'settled', body: 'Old thread', replies: [{author_type: 'agent', body: 'done'}]});
  const first = mount([threadAnn, asked, settled]);
  const t1 = threadOf(first.panel, 'ANN-T1');
  const summary = t1.byTag('summary')[0];
  assert.equal(t1.open, false, 'a thread with history is folded by default');
  assert.ok(t1.byClass('annotation-thread-body')[0].textContent.includes(threadAnn.body),
    'the full question folds with the replies');
  // The folded row: ANN, the first line, the reply count, the unread mark
  // and the status.
  assert.equal(summary.byClass('annotation-thread-id')[0].textContent, 'ANN-T1');
  assert.equal(summary.byClass('annotation-thread-preview')[0].textContent, 'Does this still hold under large noise? It matters for §2.');
  assert.equal(summary.byClass('annotation-thread-count')[0].textContent, '2 replies');
  assert.equal(summary.byClass('chip').find(c => c.textContent === '2 unread').getAttribute('data-tone'), 'warn');
  assert.ok(summary.byClass('chip').some(c => c.textContent === 'open'), 'status on the folded row');
  assert.equal(t1.getAttribute('data-unread'), '2');
  // Expanding shows the conversation in time order and the follow-up box;
  // the nodes were there all along (the fold only hides them).
  assert.equal(t1.byClass('annotation-replies')[0].byTag('li').length, 2);
  assert.equal(t1.byClass('annotation-reply-fold').length, 1);
  assert.deepEqual(t1.byClass('annotation-replies')[0].byTag('li').map(li => li.byTag('strong')[0].textContent), ['agent · Model', 'You']);
  // An agent question still waiting for the user opens by default; a
  // settled thread stays folded.
  assert.equal(threadOf(first.panel, 'ANN-T2').open, true, 'an open agent question starts expanded');
  assert.equal(threadOf(first.panel, 'ANN-T3').open, false, 'settled history stays folded');
  // The reader's intent is shown as a chip; the card's own body is intact.
  assert.ok(cardOf(first.panel, 'ANN-T1').byClass('chip').some(c => c.textContent === 'Question'), 'intent chip');
  // The user expands it: the state is remembered for this project /
  // document / version / ANN, and a refresh (a rebuilt panel) keeps it.
  t1.open = true; t1.setAttribute('open', ''); t1.dispatch('toggle');
  assert.equal(t1.open, true);
  const second = mount([threadAnn, asked, settled]);
  assert.equal(threadOf(second.panel, 'ANN-T1').open, true, 'a refresh keeps the expanded thread');
  // A reply arriving changes nothing about the fold.
  const replied = {...threadAnn, replies: [...threadAnn.replies, {author_type: 'agent', body: 'New answer'}], unreadCount: 1};
  const third = mount([replied, asked, settled]);
  const t1b = threadOf(third.panel, 'ANN-T1');
  assert.equal(t1b.open, true, 'a new reply does not move the fold');
  assert.equal(t1b.byTag('summary')[0].byClass('annotation-thread-count')[0].textContent, '3 replies');
  assert.equal(t1b.getAttribute('data-unread'), '1');
  // The user closes it, and it stays closed across a refresh.
  t1b.open = false; t1b.removeAttribute('open'); t1b.dispatch('toggle');
  const fourth = mount([replied, asked, settled]);
  assert.equal(threadOf(fourth.panel, 'ANN-T1').open, false, 'a closed thread stays closed');
  // Another document, another version and another project are other keys:
  // they keep their own default.
  const otherVersion = mount([threadAnn, asked, settled], {versionSeq: 3});
  assert.equal(threadOf(otherVersion.panel, 'ANN-T1').open, false, 'another version keeps its own state');
  const otherProject = mount([threadAnn, asked, settled], {project_id: 'q'});
  assert.equal(threadOf(otherProject.panel, 'ANN-T1').open, false, 'another project keeps its own state');
  // The document body is untouched: the fold lives in the panel only.
  assert.equal(first.root.textContent, 'body text');
  setLang('mixed');
  console.log('folded thread row, defaults, per-key memory and no interference passed');
}

// ---- folding never writes; the open thread is announced on the card ---------
{
  setLang('en');
  dom.localStorage.clear();
  const ann = published({id: 'ANN-E1', replies: [{author_type: 'agent', body: 'answer'}]});
  const {panel, writes, root} = mount([ann]);
  const fold = threadOf(panel, 'ANN-E1');
  const seen = [];
  const card = cardOf(panel, 'ANN-E1');
  card.addEventListener('annotation-thread-open', e => seen.push(e));
  assert.equal(seen.length, 0, 'a folded thread announces nothing');
  fold.open = true; fold.setAttribute('open', ''); fold.dispatch('toggle');
  assert.equal(seen.length, 1, 'expanding announces the thread once');
  assert.equal(seen[0].type, 'annotation-thread-open');
  assert.equal(seen[0].detail.ann.id, 'ANN-E1');
  assert.equal(seen[0].detail.card, card);
  assert.equal(seen[0].detail.data.doc_id, 'DOC-1');
  // Re-opening announces again (the reader opened content again).
  fold.open = false; fold.removeAttribute('open'); fold.dispatch('toggle');
  assert.equal(seen.length, 1, 'closing announces nothing');
  fold.open = true; fold.setAttribute('open', ''); fold.dispatch('toggle');
  assert.equal(seen.length, 2, 're-opening announces again');
  assert.deepEqual(writes, [], 'folding writes nothing and never reloads');
  // Nothing in the document body moved.
  assert.equal(root.textContent, 'body text');
  assert.equal(root.byClass('annotation-thread').length, 0);
  setLang('mixed');
  console.log('folding writes nothing; annotation-thread-open fired on expand passed');
}

// ---- C/D's activity mounts on the card, outside the folded body ------------
{
  setLang('en');
  dom.localStorage.clear();
  activityCalls.length = 0;
  const ann = published({id: 'ANN-A1', body: 'thread body', replies: [{author_type: 'agent', body: 'answer'}]});
  // Earlier blocks left panels whose cards mount on their own schedule;
  // let those finish, then count only the mounts for this block's card.
  await settle(12);
  const before = activityCalls.length;
  const {panel} = mount([ann]);
  await settle(12);
  const mine = activityCalls.slice(before);
  assert.equal(mine.length, 1, 'the activity module mounted once for the published card');
  const call = mine[0];
  for (const key of ['ann', 'card', 'data', 'adapter', 'write', 'reload', 'onToast']) {
    assert.ok(key in call, `mount receives ${key}`);
  }
  assert.equal(call.ann.id, 'ANN-A1');
  assert.equal(call.card, cardOf(panel, 'ANN-A1'));
  assert.equal(call.data.doc_id, 'DOC-1');
  assert.equal(typeof call.write, 'function');
  assert.equal(typeof call.reload, 'function');
  // `onToast` is the page's (null when the page passes none); a page that
  // has one hands it on.
  assert.equal(call.onToast, null);
  assert.ok(call.adapter && typeof call.adapter.annPath === 'function', 'the resolved adapter is passed');
  // Outside the folded body: the mount target is the card, not the thread.
  assert.equal(call.card.byClass('annotation-thread-body').length, 1);
  assert.equal(call.card.byClass('annotation-thread')[0].byClass('annotation-thread-body').length, 1);
  assert.notEqual(call.card, call.card.byClass('annotation-thread-body')[0]);
  // A draft and an archived thread get no lights.
  await settle(12);
  const before2 = activityCalls.length;
  const {panel: p2} = mount([
    draft({id: 'ANN-D1'}),
    published({id: 'ANN-AR', archived: true, replies: [{author_type: 'agent', body: 'x'}]}),
  ]);
  await settle(12);
  assert.equal(activityCalls.length, before2, 'no activity on a draft or an archived thread');
  // The module's own writes go through the page write on the follow-up base.
  await settle(12);
  const before3 = activityCalls.length;
  const toastsW = [];
  const {panel: p3, writes} = mount([published({id: 'ANN-W1'})], {}, m => toastsW.push(m));
  await settle(12);
  const mineW = activityCalls.slice(before3);
  assert.equal(mineW.length, 1, 'one mount for the written card');
  assert.equal(typeof mineW[0].onToast, 'function', 'the page toast is handed to the module');
  await mineW[0].write('annotations/ANN-W1/handled', {expectedVersion: 4});
  assert.deepEqual(writes, [['annotations/ANN-W1/handled', {expectedVersion: 4}, 'POST']]);
  // (A tree without the module at all: annotation_workflow_absent.mjs.)
  void p2; void p3;
  setLang('mixed');
  console.log('activity mount contract (card, outside the folded body) passed');
}

// ---- B: the review dialog posts the selection for the ticked rows only -----
{
  setLang('en');
  const drafts = [
    draft({id: 'ANN-B1', body: 'alpha', intent: 'question', anchor: {exact: 'alpha quote', sectionPath: ['Results', '§2']}}),
    draft({id: 'ANN-B2', body: 'beta', intent: null, anchor: {exact: 'beta quote'}}),
    draft({id: 'ANN-B3', body: 'gamma note', category: 'note', intent: null, anchor: {exact: 'gamma quote'}}),
    draft({id: 'ANN-B4', body: 'delta', intent: 'revision', anchor: {exact: 'delta quote'}}),
  ];
  const sent = [];
  const dialog = publishDialog({send: 3, notes: 1}, c => { sent.push(c); }, () => {}, drafts, {versionSeq: 7});
  dom.body.append(dialog);
  // The version being published is shown; the notes are set apart.
  assert.equal(dialog.byClass('batch-publish-version-line')[0].textContent, 'v7');
  const items = dialog.byClass('batch-publish-item');
  assert.deepEqual(items.map(i => i.getAttribute('data-ann-id')), ['ANN-B1', 'ANN-B2', 'ANN-B4', 'ANN-B3']);
  assert.deepEqual(dialog.byClass('batch-publish-sends')[0].byClass('batch-publish-item').map(i => i.getAttribute('data-ann-id')), ['ANN-B1', 'ANN-B2', 'ANN-B4']);
  assert.deepEqual(dialog.byClass('batch-publish-notes')[0].byClass('batch-publish-item').map(i => i.getAttribute('data-ann-id')), ['ANN-B3']);
  // Sendable drafts are ticked, the note is not (it is archived by default).
  const checks = dialog.byClass('batch-publish-select');
  assert.deepEqual(checks.map(c => c.hasAttribute('checked')), [true, true, true, false]);
  // The quote and the section travel with the row.
  assert.equal(items[0].byClass('batch-publish-item-quote')[0].textContent, 'alpha quote');
  assert.equal(items[0].byClass('batch-publish-item-section')[0].textContent, 'Results › §2');
  // A note row shows no intent.
  assert.equal(items[3].getAttribute('data-note'), '');
  assert.equal(items[3].byClass('annotation-intent-select').length, 1, 'the control exists but is not shown for a note');
  // The counts follow the ticks, not the batch size: three sendable drafts
  // are ticked and the note is not.
  assert.match(dialog.byClass('batch-publish-summary-line')[0].textContent, /3 annotations to send · 0 notes to archive/);
  // Untick a row: it stays visible (so it can be ticked again) but is not
  // published, and the summary, the submit label and the posted counts all
  // follow the selection. The whole request is still there.
  const bodyOf = id => items.find(i => i.getAttribute('data-ann-id') === id).byClass('batch-publish-item-body')[0];
  const intentOfRow = id => items.find(i => i.getAttribute('data-ann-id') === id).byClass('annotation-intent-select')[0];
  const catOf = id => items.find(i => i.getAttribute('data-ann-id') === id).byClass('annotation-category-select')[0];
  checks[1].checked = false; checks[1].dispatch('change');
  assert.equal(items[1].hidden, false, 'an unticked row stays visible');
  assert.equal(items[1].getAttribute('data-selected'), null, 'an unticked row is not selected');
  assert.match(dialog.byClass('batch-publish-summary-line')[0].textContent, /2 annotations to send · 0 notes to archive/);
  assert.match(dialog.byTag('button').find(b => /^Publish/.test(b.textContent)).textContent, /Publish 2 annotations/,
    'the submit label counts the selection');
  const rewrite = dialog.byTag('input').find(i => i.getAttribute('type') === 'checkbox' && (i.getAttribute('class') || '').includes('batch-publish-request-check'));
  rewrite.checked = true; rewrite.dispatch('change');
  const note = dialog.byTag('textarea').find(t => (t.getAttribute('class') || '').includes('batch-publish-request-note'));
  note.value = '  keep the whole note  '; note.dispatch('input');
  // Edit a ticked row: its body and its intent go with the publish.
  bodyOf('ANN-B1').value = 'alpha, edited in the dialog'; bodyOf('ANN-B1').dispatch('input');
  intentOfRow('ANN-B1').value = 'research'; intentOfRow('ANN-B1').dispatch('change');
  // Editing the unticked row's body raises the warning at once (that edit
  // will not be saved); the posted selection leaves the row out entirely.
  bodyOf('ANN-B2').value = 'beta, edited but unticked'; bodyOf('ANN-B2').dispatch('input');
  assert.equal(dialog.byClass('batch-publish-unselected-edits')[0].textContent,
    '1 unticked annotation was edited here; only ticked annotations are saved.');
  // Choosing the default intent on a row that stores none is not an edit.
  intentOfRow('ANN-B2').value = 'comment'; intentOfRow('ANN-B2').dispatch('change');
  assert.match(dialog.byClass('batch-publish-unselected-edits')[0].textContent, /^1 unticked/);
  dialog.byTag('button').find(b => /^Publish/.test(b.textContent)).dispatch('click');
  await settle();
  assert.equal(sent.length, 1);
  assert.deepEqual(sent[0], {
    request: {rewrite: true, research: false, note: 'keep the whole note'},
    counts: {send: 2, notes: 0},
    selection: [
      {id: 'ANN-B1', expectedVersion: 3, body: 'alpha, edited in the dialog', intent: 'research', category: 'read'},
      {id: 'ANN-B4', expectedVersion: 3, body: 'delta', intent: 'revision', category: 'read'},
    ],
  });
  // The posted selection is exactly the ticked rows: nothing else, and the
  // edited-but-unticked row's edits are not in it.
  dialog.dispatch('close');
  setLang('mixed');
  console.log('review dialog: ticked-only selection with edits, whole request kept passed');
}

// ---- B: an unticked row's edits are never written; an empty selection -------
{
  setLang('en');
  const drafts = [draft({id: 'ANN-C1', body: 'alpha'}), draft({id: 'ANN-C2', body: 'beta'})];
  const sent = [];
  const dialog = publishDialog({send: 2, notes: 0}, c => { sent.push(c); }, () => {}, drafts);
  dom.body.append(dialog);
  const items = dialog.byClass('batch-publish-item');
  const checks = dialog.byClass('batch-publish-select');
  // Edit the second row, then untick it: its edit stays in the dialog only.
  items[1].byClass('batch-publish-item-body')[0].value = 'beta, edited but unticked';
  items[1].byClass('batch-publish-item-body')[0].dispatch('input');
  checks[1].checked = false; checks[1].dispatch('change');
  // Said as soon as it happens, not only at submit: those edits will not be saved.
  assert.equal(dialog.byClass('batch-publish-unselected-edits')[0].textContent,
    '1 unticked annotation was edited here; only ticked annotations are saved.');
  dialog.byTag('button').find(b => /^Publish/.test(b.textContent)).dispatch('click');
  await settle();
  assert.deepEqual(sent[0].selection, [{id: 'ANN-C1', expectedVersion: 3, body: 'alpha', intent: null, category: 'read'}]);
  // Ticking it again clears the warning and publishes it with the edit.
  checks[1].checked = true; checks[1].dispatch('change');
  assert.equal(dialog.byClass('batch-publish-unselected-edits')[0].textContent, '');
  sent.length = 0;
  dialog.byTag('button').find(b => /^Publish/.test(b.textContent)).dispatch('click');
  await settle();
  assert.deepEqual(sent[0].selection.map(s => s.id), ['ANN-C1', 'ANN-C2']);
  assert.equal(sent[0].selection[1].body, 'beta, edited but unticked');
  // Unticking everything: nothing can be published, and the dialog says so
  // rather than posting (an empty selection is never widened to the batch).
  sent.length = 0;
  for (const check of checks) { check.checked = false; check.dispatch('change'); }
  const submit = dialog.byTag('button').find(b => /^Publish/.test(b.textContent));
  assert.ok(submit.hasAttribute('disabled'), 'nothing ticked cannot be published');
  assert.match(dialog.byClass('batch-publish-empty')[0].textContent, /Nothing is ticked/);
  submit.dispatch('click');
  await settle();
  assert.deepEqual(sent, [], 'an empty selection posts nothing');
  // A ticked row emptied of its text is refused here, naming the row.
  sent.length = 0;
  checks[1].checked = true; checks[1].dispatch('change');
  assert.equal(checks[0].checked, false, 'the first row stays unticked');
  items[1].byClass('batch-publish-item-body')[0].value = '   ';
  items[1].byClass('batch-publish-item-body')[0].dispatch('input');
  dialog.byTag('button').find(b => /^Publish/.test(b.textContent)).dispatch('click');
  await settle();
  assert.deepEqual(sent, [], 'a blank selected body posts nothing');
  assert.match(dialog.byClass('annotation-error')[0].textContent, /ANN-C2 is ticked but has no text/);
  // Cancel writes nothing at all: the edits never left this dialog.
  let cancelled = 0;
  dialog.dispatch('close');
  const again = publishDialog({send: 2, notes: 0}, () => { throw new Error('must not publish'); }, () => { cancelled++; }, drafts);
  dom.body.append(again);
  assert.equal(again.byClass('batch-publish-item-body')[1].value, 'beta', 'a new dialog starts from the stored drafts');
  assert.equal(again.byClass('batch-publish-select')[1].hasAttribute('checked'), true);
  assert.equal(again.byClass('batch-publish-unselected-edits')[0].textContent, '', 'a new dialog carries no warning');
  again.byTag('button').find(b => b.textContent === 'Cancel').dispatch('click');
  assert.equal(cancelled, 1, 'Cancel runs the cancel hook and writes nothing');
  setLang('mixed');
  console.log('unticked edits never written; empty selection refused; Cancel writes nothing passed');
}

// ---- B: a note recategorised in the dialog, and single revision/research ---
{
  setLang('en');
  const drafts = [draft({id: 'ANN-R1', body: 'a revision request', intent: 'revision'})];
  const sent = [];
  const dialog = publishDialog({send: 1, notes: 0}, c => { sent.push(c); }, () => {}, drafts);
  dom.body.append(dialog);
  const item = dialog.byClass('batch-publish-item')[0];
  // One revision alone: a partial submission of the batch, with the whole
  // request still sent (the request never overrides the per-row intent).
  dialog.byTag('button').find(b => /^Publish/.test(b.textContent)).dispatch('click');
  await settle();
  assert.deepEqual(sent[0].selection, [{id: 'ANN-R1', expectedVersion: 3, body: 'a revision request', intent: 'revision', category: 'read'}]);
  assert.deepEqual(sent[0].counts, {send: 1, notes: 0});
  sent.length = 0;
  // Turning it into a note in the dialog reroutes it: it goes to the notes,
  // with no intent, and nothing is sent to the agent.
  const category = item.byClass('annotation-category-select')[0];
  category.value = 'note'; category.dispatch('change');
  assert.equal(item.getAttribute('data-note'), '');
  assert.ok(dialog.byClass('batch-publish-notes')[0].byClass('batch-publish-item').includes(item));
  assert.match(dialog.byClass('batch-publish-summary-line')[0].textContent, /0 annotations to send · 1 note to archive/);
  assert.equal(dialog.byClass('batch-publish-request').length, 0, 'no request form when only notes are published');
  assert.match(dialog.byClass('batch-publish-notes-only')[0].textContent, /Notes only/);
  dialog.byTag('button').find(b => /^Publish/.test(b.textContent)).dispatch('click');
  await settle();
  assert.deepEqual(sent[0], {
    request: {rewrite: false, research: false, note: ''},
    counts: {send: 0, notes: 1},
    selection: [{id: 'ANN-R1', expectedVersion: 3, body: 'a revision request', intent: null, category: 'note'}],
  });
  dialog.dispatch('close');
  setLang('mixed');
  console.log('single revision submission and dialog recategorisation to a note passed');
}

// ---- the legacy dialog (no drafts) is unchanged ----------------------------
{
  setLang('en');
  const sent = [];
  const dialog = publishDialog({send: 2, notes: 1}, c => { sent.push(c); }, () => {});
  dom.body.append(dialog);
  assert.equal(dialog.byClass('batch-publish-review').length, 0, 'no review list without drafts');
  assert.equal(dialog.byClass('batch-publish-item').length, 0);
  assert.match(dialog.byClass('batch-publish-summary-line')[0].textContent, /2 annotations to send · 1 note to archive/);
  dialog.byTag('button').find(b => /^Publish/.test(b.textContent)).dispatch('click');
  await settle();
  assert.deepEqual(sent, [{request: {rewrite: false, research: false, note: ''}, counts: {send: 2, notes: 1}}],
    'the legacy payload carries no selection');
  dialog.dispatch('close');
  // A refused publish keeps the dialog open with its rows and edits.
  const refused = publishDialog({send: 1, notes: 0}, async () => { const e = new Error('the drafts changed'); e.code = 'BATCH_DRAFTS_CHANGED'; e.status = 409; throw e; }, () => {}, [draft({id: 'ANN-F1'})]);
  dom.body.append(refused);
  refused.byClass('batch-publish-item-body')[0].value = 'kept through the refusal';
  refused.byClass('batch-publish-item-body')[0].dispatch('input');
  refused.byTag('button').find(b => /^Publish/.test(b.textContent)).dispatch('click');
  await settle(); await settle();
  assert.match(refused.byClass('annotation-error')[0].textContent, /BATCH_DRAFTS_CHANGED: the drafts changed/);
  assert.equal(refused.byClass('batch-publish-item-body')[0].value, 'kept through the refusal', 'input kept after a refusal');
  refused.dispatch('close');
  setLang('mixed');
  console.log('legacy dialog unchanged; a refusal keeps the rows and the input passed');
}

// ---- the page: the publish button opens the review dialog for the batch -----
{
  setLang('mixed');
  dom.localStorage.clear();
  const writes = [];
  const toasts = [];
  const root = el('article', el('p', new Text_('body text')));
  // Appended to the document body: the shim's isConnected walk is true
  // (it is a getter, so assigning to it would throw in a module).
  const host = new Element_('div');
  dom.body.append(host, root);
  const panel = annotate(root, {
    doc_id: 'DOC-9', sha256: 'sha9', project_id: 'p', versionSeq: 3,
    activeDraftBatch: {batch_id: 'BAT-9', version: 5, versionSeq: 3},
    batchActions: [], batches: [],
    annotations: [
      draft({id: 'ANN-P1', body: 'first', batch_id: 'BAT-9', intent: 'question'}),
      draft({id: 'ANN-P2', body: 'second', batch_id: 'BAT-9', category: 'note'}),
      draft({id: 'ANN-P3', body: 'other batch', batch_id: 'BAT-OTHER'}),
    ],
  }, async (...args) => { writes.push(args); }, async () => {}, false, host, m => toasts.push(m));
  const open = panel.byTag('button').find(b => /文档批注完成/.test(b.textContent));
  assert.match(open.textContent, /发布 2 条批注/, 'the button counts the active batch only');
  open.dispatch('click');
  const dialog = dom.body.byClass('batch-publish-dialog').at(-1);
  assert.equal(dialog.byClass('batch-publish-item').length, 2, 'only the active batch is reviewed');
  assert.deepEqual(dialog.byClass('batch-publish-item').map(i => i.getAttribute('data-ann-id')), ['ANN-P1', 'ANN-P2']);
  // The note is listed apart and left unticked, so publishing sends the one
  // sendable draft and leaves the note in its draft batch: a partial publish.
  assert.deepEqual(dialog.byClass('batch-publish-select').map(c => c.hasAttribute('checked')), [true, false]);
  assert.match(dialog.byClass('batch-publish-summary-line')[0].textContent, /1 条批注将发送 · 0 条笔记待归档/);
  dialog.byTag('button').find(b => /^发布/.test(b.textContent)).dispatch('click');
  await settle();
  assert.deepEqual(writes, [['batches/BAT-9/publish', {
    expectedVersion: 5,
    request: {rewrite: false, research: false, note: ''},
    counts: {send: 1, notes: 0},
    selection: [
      {id: 'ANN-P1', expectedVersion: 3, body: 'first', intent: 'question', category: 'read'},
    ],
  }]]);
  assert.match(toasts.at(-1), /已发布 1 条批注/, 'the toast counts what was published');
  // Ticking the note archives it with the same publish.
  writes.length = 0;
  const noteCheck = dialog.byClass('batch-publish-select')[1];
  noteCheck.checked = true; noteCheck.dispatch('change');
  assert.match(dialog.byClass('batch-publish-summary-line')[0].textContent, /1 条批注将发送 · 1 条笔记待归档/);
  dialog.byTag('button').find(b => /^发布/.test(b.textContent)).dispatch('click');
  await settle();
  assert.deepEqual(writes[0][1].counts, {send: 1, notes: 1});
  assert.deepEqual(writes[0][1].selection.map(s => [s.id, s.intent, s.category]), [
    ['ANN-P1', 'question', 'read'],
    ['ANN-P2', null, 'note'],
  ]);
  void cardOf; void buttonOf; void toHtml;
  console.log('page publish button: review dialog for the active batch, partial publish passed');
}
console.log('ok');

// Reusing a note never edits or sends its original record.
{
  setLang('en');
  const note = published({category:'note', status:'settled', body:'Keep this thought'});
  const {panel, writes} = mount([note]);
  const card = cardOf(panel, note.id);
  assert.equal(card.byClass('annotation-reply-box').length, 0);
  buttonOf(card, 'Quote in new draft').dispatch('click');
  const composer = dom.body.byClass('annotation-composer').at(-1);
  assert.equal(composer.byTag('textarea')[0].value, note.body);
  assert.equal(buttonOf(composer, 'Ask now').hidden, true);
  assert.deepEqual(writes, []);
  const category = composer.byClass('annotation-category-select')[0];
  category.value = 'read';
  category.dispatch('change');
  buttonOf(composer, 'Save draft').dispatch('click');
  await settle();
  assert.equal(writes.length, 1);
  assert.equal(writes[0][0], 'docs/DOC-1/drafts');
  assert.equal(writes[0][1].body, note.body);
  assert.equal(writes[0][1].category, 'read');
}

for (const intent of ['revision','research']) {
  const ann = draft({intent});
  const {panel} = mount([ann], {activeDraftBatch: {batch_id:'BAT-1',version:1}});
  assert.equal(cardOf(panel,ann.id).byClass('annotation-send-now').length, 0);
}
