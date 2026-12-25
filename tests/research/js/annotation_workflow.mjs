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
Object.defineProperty(Element_.prototype, 'parentElement', {configurable: true, get() { return this.parentNode; }});
Object.defineProperty(Text_.prototype, 'parentElement', {configurable: true, get() { return this.parentNode; }});
const activityCalls = [];
globalThis.__activityCalls = activityCalls;

const settle = async (n = 6) => { for (let i = 0; i < n; i++) await new Promise(r => setTimeout(r, 0)); };
const el = (tag, ...children) => { const n = new Element_(tag); n.append(...children); return n; };
const {setLang, t} = await import('/research/i18n-research.js');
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
  composer.byTag('button').find(b => b.textContent === 'Save').dispatch('click');
  await settle();
  // Every create carries the version shown.
  assert.deepEqual(writes, [['docs/DOC-1/annotations', {
    body: 'look this up', anchor: null, expectedSha256: 'sha', versionSeq: 2,
    category: 'read', intent: 'research',
  }, 'POST']]);
  // A note is created with no intent at all.
  writes.length = 0;
  category.value = 'note'; category.dispatch('change');
  composer.byTag('textarea')[0].value = 'just for me';
  composer.byTag('button').find(b => b.textContent === 'Save').dispatch('click');
  await settle();
  assert.deepEqual(writes, [['docs/DOC-1/annotations', {
    body: 'just for me', anchor: null, expectedSha256: 'sha', versionSeq: 2,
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
  const sendOf = card => card.byClass('annotation-send-now')[0];
  // Compact head: Locate/Edit/Send-now/Delete stay quick in the head
  // and More carries the rest; ANN/author/draft stay, the ordinary
  // comment kind and the duplicate intent chip go. Delete draft is a
  // plain head tool (before More), not buried inside More any more.
  {
    const head = plainCard.byClass('annotation-card-head')[0];
    const tools = plainCard.byClass('annotation-card-tools')[0];
    assert.ok(tools && head.children.at(-1) === tools, 'draft tools grouped at end of head');
    assert.deepEqual(tools.children.map(b => b.getAttribute('class')), [
      'btn small ghost annotation-icon-button annotation-locate',
      'btn small ghost annotation-icon-button annotation-edit',
      'btn small ghost annotation-icon-button annotation-send-now',
      'btn small ghost annotation-icon-button annotation-delete',
      'btn small ghost annotation-icon-button annotation-more',
    ]);
    assert.deepEqual(tools.children.map(b => [b.getAttribute('title'), b.getAttribute('aria-label')]), [
      ['Locate', 'Locate'], ['Edit', 'Edit'], ['Turn into a question and send', 'Turn into a question and send'], ['Delete', 'Delete'], ['More', 'More'],
    ]);
    assert.equal(tools.children.at(-1).getAttribute('aria-expanded'), 'false', 'draft More starts collapsed');
    assert.ok(tools.children.every(b => !['Locate', 'Edit', 'More'].includes(b.textContent)), 'no visible label text on tool buttons');
    assert.ok(tools.children.every(b => b.byClass('icon').length === 1), 'tool buttons carry ui icons');
    assert.ok(head.textContent.includes('ANN-1') && head.textContent.includes('draft'), 'ANN and draft stay in head');
    assert.ok(!plainCard.byClass('chip').some(c => c.textContent === 'comment'), 'no ordinary comment chip on an editable draft');
    assert.ok(head.byClass('chip').some(c => c.textContent === 'Feedback'), 'draft intent stays visible with More closed');
    const morePanel = plainCard.byClass('annotation-card-more')[0];
    assert.ok(morePanel && morePanel.hidden, 'draft More panel starts hidden');
    const del = plainCard.byClass('annotation-delete')[0];
    assert.ok(del && tools.children.includes(del), 'delete draft is a plain head tool');
    assert.equal(morePanel.byClass('annotation-delete').length, 0, 'delete draft is not inside More');
    assert.ok(!morePanel.byClass('annotation-draft-delete-group')[0], 'no draft delete group inside More');
    const routing = plainCard.byClass('annotation-draft-routing')[0];
    assert.ok(routing && morePanel.byClass('annotation-draft-routing').includes(routing), 'type/intent routing is grouped inside More');
    assert.equal(plainCard.byClass('annotation-more')[0].getAttribute('aria-controls'), morePanel.getAttribute('id'), 'More controls its panel');
    plainCard.byClass('annotation-more')[0].dispatch('click');
    assert.equal(morePanel.hidden, false, 'draft More opens');
    assert.equal(plainCard.byClass('annotation-more')[0].getAttribute('aria-expanded'), 'true');
  }
  const intentSel = plainCard.byClass('annotation-intent-select')[0];
  assert.ok(intentSel, 'a draft card offers the intent');
  assert.equal(intentSel.getAttribute('data-intent'), 'comment');
  assert.equal(intentSel.value, 'comment', 'a draft with no stored intent reads as plain feedback');
  intentSel.value = 'question';
  intentSel.dispatch('change');
  await settle();
  assert.deepEqual(writes, [['annotations/ANN-1', {expectedVersion: 3, intent: 'question'}, 'PATCH']]);
  assert.equal(intentSel.getAttribute('data-intent'), 'question');
  assert.equal(plainCard.byClass('chip').filter(c => c.textContent === 'Question').length, 1, 'the visible draft type follows the selector');
  // The segmented toggle keeps the intent in step: to a note hides the
  // intent and send-now at once and clears it; back to read the intent
  // defaults to plain feedback again.
  writes.length = 0;
  const toggle = plainCard.byClass('annotation-category-toggle')[0];
  assert.ok(toggle, 'draft category toggle exists');
  assert.equal(toggle.getAttribute('role'), 'group');
  assert.equal(toggle.getAttribute('aria-label'), 'Annotation category');
  const toggleBtns = toggle.byTag('button');
  assert.deepEqual(toggleBtns.map(b => b.getAttribute('data-category')), ['read', 'note']);
  assert.deepEqual(toggleBtns.map(b => b.getAttribute('aria-pressed')), ['true', 'false']);
  assert.equal(toggleBtns[0].textContent, 'Annotation');
  assert.equal(toggleBtns[1].textContent, t('ann.card.noteShort'));
  assert.equal(toggleBtns[1].getAttribute('title'), 'Note (record only)');
  assert.equal(sendOf(plainCard).getAttribute('class'), 'btn small ghost annotation-icon-button annotation-send-now');
  assert.equal(sendOf(plainCard).getAttribute('aria-label'), 'Turn into a question and send');
  assert.equal(sendOf(plainCard).getAttribute('title'), 'Turn into a question and send');
  assert.ok(!sendOf(plainCard).textContent.includes('Turn into a question and send'), 'no visible label text on the send icon');
  assert.ok(plainCard.byClass('annotation-card-tools')[0].children.includes(sendOf(plainCard)), 'send icon stays a quick head tool');
  assert.ok(!plainCard.byClass('annotation-card-more')[0].children.includes(sendOf(plainCard)), 'send icon is not buried in More');
  toggleBtns[1].dispatch('click');
  assert.equal(intentSel.hidden, true, 'note hides the intent at once');
  assert.equal(sendOf(plainCard).hidden, true, 'note hides send-now at once');
  assert.deepEqual(toggleBtns.map(b => b.getAttribute('aria-pressed')), ['false', 'true']);
  await settle();
  assert.deepEqual(writes, [['annotations/ANN-1', {expectedVersion: 4, category: 'note', intent: null}, 'PATCH']]);
  writes.length = 0;
  toggleBtns[0].dispatch('click');
  assert.equal(intentSel.hidden, false, 'back to read shows the intent again');
  assert.equal(intentSel.value, 'comment', 'back to read defaults to plain feedback');
  assert.equal(intentSel.getAttribute('data-intent'), 'comment');
  assert.equal(sendOf(plainCard).hidden, false, 'back to read shows send-now again');
  await settle();
  assert.deepEqual(writes, [['annotations/ANN-1', {expectedVersion: 5, category: 'read', intent: 'comment'}, 'PATCH']]);
  // Send now exists for a sendable draft of the active batch only.
  assert.ok(sendOf(plainCard), 'send-now on a sendable draft of the active batch');
  assert.equal(sendOf(cardOf(panel, 'ANN-3')), undefined, 'no send-now on a note');
  // A note is record-only: its card offers no intent either.
  assert.deepEqual(cardOf(panel, 'ANN-3').byClass('annotation-category-toggle')[0].byTag('button').map(b => b.getAttribute('aria-pressed')), ['false', 'true'], 'note toggle pressed on a note');
  assert.equal(cardOf(panel, 'ANN-3').byClass('annotation-intent-select')[0].hidden, true, 'no visible intent on a note card');
  assert.equal(cardOf(panel, 'ANN-1').byClass('annotation-intent-select')[0].hidden, false);
  assert.equal(sendOf(cardOf(panel, 'ANN-4')), undefined, 'no send-now on another batch');
  // The conversion posts to the same prefix as its edits, with the three
  // versions it is checked against and the question intent.
  writes.length = 0;
  sendOf(plainCard).dispatch('click');
  await settle();
  assert.deepEqual(writes, [['annotations/ANN-1/send-now', {
    expectedVersion: 6,
    expectedBatchVersion: 12,
    expectedSha256: 'sha',
    body: 'draft body',
    intent: 'question',
  }, 'POST']]);
  sendOf(plainCard).dispatch('click');
  await settle();
  assert.equal(writes.length, 1, 'a converted draft cannot send again before remount');
  // A card that starts as a Note has no send button (and More is already
  // appended after Delete); switching it back to an Annotation creates
  // send-now -- it must land before Delete and before More, not at the
  // end. (After the send-now assertions above: this PATCH also bumps
  // the shared batch version.)
  {
    const noteCard = cardOf(panel, 'ANN-3');
    const noteTools = noteCard.byClass('annotation-card-tools')[0];
    assert.deepEqual(noteTools.children.map(b => b.getAttribute('aria-label')), ['Locate', 'Edit', 'Delete', 'More'], 'note draft head tools carry Delete without send-now');
    noteCard.byClass('annotation-category-toggle')[0].byTag('button')[0].dispatch('click');
    assert.ok(sendOf(noteCard), 'send-now appears when a note becomes an annotation');
    assert.deepEqual(noteTools.children.map(b => b.getAttribute('aria-label')), ['Locate', 'Edit', 'Turn into a question and send', 'Delete', 'More'], 'late send-now is inserted before Delete and More');
    await settle();
  }
  setLang('mixed');
  console.log('draft intent select, category/intent coupling and send-now passed');
}

// ---- category/intent PATCH in flight: card writes lock, repeats are
// refused, failures roll the toggle/intent/send visibility back ---------
{
  setLang('en');
  const lockWrites = [];
  let gate = null, releaseGate = null, failWrites = false;
  const lockRoot = el('article', el('p', new Text_('body text')));
  const lockHost = new Element_('div');
  dom.body.append(lockHost, lockRoot);
  const lockPanel = annotate(lockRoot, {
    doc_id: 'DOC-1', sha256: 'sha', project_id: 'p', versionSeq: 2,
    annotations: [draft({id: 'ANN-L1', label: 'ANN-L1', intent: 'question'})],
    activeDraftBatch: {batch_id: 'BAT-1', version: 9}, batchActions: [], batches: [],
  }, async (...args) => {
    lockWrites.push(args);
    if (failWrites) throw new Error('patch refused');
    if (gate) await gate;
  }, async () => {}, false, lockHost);
  const lockCard = cardOf(lockPanel, 'ANN-L1');
  const lockToggleBtns = lockCard.byClass('annotation-category-toggle')[0].byTag('button');
  const lockIntent = lockCard.byClass('annotation-intent-select')[0];
  const lockEdit = lockCard.byClass('annotation-edit')[0];
  const lockDelete = lockCard.byClass('annotation-delete')[0];
  const lockSend = lockCard.byClass('annotation-send-now')[0];
  const composerEl = dom.body.byClass('annotation-composer').at(-1);
  const writeControls = [...lockToggleBtns, lockIntent, lockEdit, lockDelete, lockSend];
  const assertLocked = locked => {
    for (const c of writeControls) assert.equal(c.hasAttribute('disabled'), locked, `${c.getAttribute('class') || c.getAttribute('data-category')} disabled=${locked}`);
  };
  assertLocked(false);
  gate = new Promise(resolve => { releaseGate = resolve; });
  lockToggleBtns[1].dispatch('click'); // to note, PATCH in flight
  assert.equal(lockWrites.length, 1, 'category PATCH started');
  assertLocked(true);
  assert.equal(lockCard.byClass('annotation-locate')[0].hasAttribute('disabled'), false, 'locate is not a write and stays usable');
  assert.equal(lockIntent.hidden, true, 'intent hidden at once while switching to note');
  assert.equal(lockSend.hidden, true, 'send hidden at once while switching to note');
  // Repeats and other writes while the PATCH is in flight send nothing.
  lockToggleBtns[0].dispatch('click');
  lockToggleBtns[1].dispatch('click');
  lockIntent.value = 'research'; lockIntent.dispatch('change');
  lockEdit.dispatch('click');
  lockDelete.dispatch('click');
  lockSend.dispatch('click');
  assert.equal(lockWrites.length, 1, 'no duplicate or racing write while PATCH is in flight');
  assert.equal(composerEl.hidden, true, 'edit refused while PATCH is in flight');
  assert.equal(lockIntent.value, 'comment', 'refused intent change did not take');
  releaseGate(); gate = null;
  await settle();
  assert.deepEqual(lockWrites, [['annotations/ANN-L1', {expectedVersion: 3, category: 'note', intent: null}, 'PATCH']]);
  assertLocked(false);
  // Back to read with a failing PATCH: toggle, intent and send roll back.
  failWrites = true;
  lockWrites.length = 0;
  lockToggleBtns[0].dispatch('click');
  assert.equal(lockIntent.hidden, false, 'read shows the intent at once');
  assert.equal(lockIntent.value, 'comment', 'read resets the intent at once');
  await settle();
  assert.deepEqual(lockWrites, [['annotations/ANN-L1', {expectedVersion: 4, category: 'read', intent: 'comment'}, 'PATCH']]);
  assert.deepEqual(lockToggleBtns.map(b => b.getAttribute('aria-pressed')), ['false', 'true'], 'failed category rolls the toggle back');
  assert.equal(lockIntent.hidden, true, 'failed category keeps the intent hidden');
  assert.equal(lockSend.hidden, true, 'failed category keeps send hidden');
  assertLocked(false);
  // A failing intent PATCH rolls the select (and its data-intent) back.
  failWrites = false;
  lockToggleBtns[0].dispatch('click');
  await settle();
  assert.equal(lockIntent.value, 'comment');
  assert.equal(lockSend.hidden, false);
  failWrites = true;
  lockWrites.length = 0;
  lockIntent.value = 'revision'; lockIntent.dispatch('change');
  assert.equal(lockIntent.getAttribute('data-intent'), 'revision', 'data-intent follows the optimistic change');
  assert.equal(lockSend.hidden, true, 'a revision intent hides send-now at once');
  await settle();
  assert.deepEqual(lockWrites, [['annotations/ANN-L1', {expectedVersion: 5, intent: 'revision'}, 'PATCH']]);
  assert.equal(lockIntent.value, 'comment', 'failed intent rolls the select value back');
  assert.equal(lockIntent.getAttribute('data-intent'), 'comment');
  assert.equal(lockSend.hidden, false, 'failed intent restores send-now');
  assertLocked(false);
  // A failed send/delete also locks all other writes until it finishes.
  for (const action of [lockSend, lockDelete]) {
    lockWrites.length = 0;
    action.dispatch('click');
    assertLocked(true);
    lockToggleBtns[1].dispatch('click');
    lockSend.dispatch('click');
    lockDelete.dispatch('click');
    assert.equal(lockWrites.length, 1);
    await settle();
    assertLocked(false);
  }
  // The labels of the icon buttons and the toggle follow a language switch.
  failWrites = false;
  setLang('zh');
  assert.equal(lockCard.byClass('annotation-locate')[0].getAttribute('aria-label'), t('ann.card.locate'));
  assert.equal(lockCard.byClass('annotation-locate')[0].getAttribute('title'), t('ann.card.locate'));
  assert.equal(lockEdit.getAttribute('aria-label'), t('ann.card.edit'));
  assert.equal(lockDelete.getAttribute('title'), t('ann.card.delete'));
  assert.equal(lockSend.getAttribute('aria-label'), t('ann.card.sendNow'));
  assert.equal(lockToggleBtns[0].textContent, t('ann.draftCategory.read'));
  assert.equal(lockToggleBtns[1].textContent, t('ann.card.noteShort'));
  assert.equal(lockToggleBtns[1].getAttribute('title'), t('ann.draftCategory.note'));
  assert.equal(lockCard.byClass('annotation-category-toggle')[0].getAttribute('aria-label'), t('ann.category.aria'));
  setLang('en');
  assert.equal(lockCard.byClass('annotation-locate')[0].getAttribute('aria-label'), 'Locate');
  setLang('mixed');
  console.log('draft routing lock, duplicate refusal, rollback and live labels passed');
}

// A deferred reload (another reply has unsaved text) must not hold the
// writing lock. A failed reload must not roll back a successful PATCH.
{
  const root = el('article', el('p', new Text_('body text')));
  const host = new Element_('div');
  dom.body.append(host, root);
  const writes = [];
  let resume;
  const held = new Promise(resolve => { resume = resolve; });
  const panel = annotate(root, {
    doc_id: 'DOC-1', sha256: 'sha', project_id: 'p', versionSeq: 2,
    annotations: [draft()], activeDraftBatch: {batch_id: 'BAT-1', version: 9},
    batchActions: [], batches: [],
  }, async (...args) => { writes.push(args); return {data: {version: 4}}; },
  async () => { await held; throw new Error('reload failed'); }, false, host);
  const card = cardOf(panel, 'ANN-1');
  const note = card.byClass('annotation-category-toggle')[0].byTag('button')[1];
  const send = card.byClass('annotation-send-now')[0];
  document.activeElement = note;
  note.dispatch('click');
  assert.equal(note.hasAttribute('disabled'), false, 'keyboard focus survives the lock');
  assert.equal(note.getAttribute('aria-disabled'), 'true');
  await settle();
  assert.equal(note.hasAttribute('aria-disabled'), false);
  assert.equal(card.byClass('annotation-edit')[0].hasAttribute('disabled'), false, 'unlock before refresh');
  document.activeElement = document.body;
  resume();
  await settle();
  assert.equal(note.getAttribute('aria-pressed'), 'true');
  assert.equal(send.hidden, true);
  send.dispatch('click');
  assert.equal(writes.length, 1, 'a retained send button cannot send a note');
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
  // Ask Now keeps the whole segment folded, but the row is streamlined:
  // no repeated ANN (the head carries it) and no status chip; the first
  // line is the folded peek at the question, then count and unread only.
  assert.equal(summary.byClass('annotation-thread-id').length, 0, 'no repeated ANN id on the folded row');
  assert.equal(summary.byClass('annotation-thread-preview')[0].textContent, 'Does this still hold under large noise? It matters for §2.');
  assert.equal(summary.byClass('annotation-thread-count')[0].textContent, '2 replies');
  assert.equal(summary.byClass('chip').find(c => c.textContent === '2 unread').getAttribute('data-tone'), 'warn');
  assert.deepEqual(summary.byClass('chip').map(c => c.textContent), ['2 unread'], 'no status chip repeats on the folded row');
  assert.equal(t1.getAttribute('data-unread'), '2');
  // Expanding shows the conversation in time order and the follow-up box;
  // the nodes were there all along (the fold only hides them).
  assert.equal(t1.byClass('annotation-replies')[0].byTag('li').length, 2);
  assert.equal(t1.byClass('annotation-reply-fold').length, 1);
  assert.deepEqual(t1.byClass('annotation-replies')[0].byTag('li').map(li => li.byTag('strong')[0].textContent), ['agent · Model', 'You']);
  // An agent question still waiting for the user opens by default; a
  // settled thread stays folded.
  assert.equal(cardOf(first.panel, 'ANN-T2').byClass('annotation-reply-fold')[0].hasAttribute('open'), true, 'an open agent question starts expanded');
  assert.equal(threadOf(first.panel, 'ANN-T3').open, false, 'settled history stays folded');
  assert.match(cardOf(first.panel, 'ANN-T3').byClass('annotation-card-head')[0].textContent, /settled/i);
  // The reader's intent is shown as a chip; the card's own body is intact.
  assert.ok(cardOf(first.panel, 'ANN-T1').byClass('chip').some(c => c.textContent === 'Question' && c.getAttribute('data-intent') === 'question'), 'published intent chip carries data-intent');
  assert.equal(cardOf(first.panel, 'ANN-T1').byClass('annotation-locate')[0].getAttribute('aria-label'), 'Locate', 'published locate is icon-only with a bound label');
  // Published head: ANN + colored intent + Locate/reply/more tools only;
  // author/kind/status/visibility/category chips are not repeated there.
  {
    const card = cardOf(first.panel, 'ANN-T1');
    const head = card.byClass('annotation-card-head')[0];
    assert.deepEqual(head.byClass('chip').map(c => c.textContent), ['Question'], 'only the intent chip stays in the published head');
    const tools = card.byClass('annotation-card-tools')[0];
    assert.ok(tools && head.children.at(-1) === tools, 'published tools grouped at end of head');
    assert.deepEqual(tools.children.map(b => b.getAttribute('class')), [
      'btn small ghost annotation-icon-button annotation-locate',
      'btn small ghost annotation-icon-button annotation-reply-open',
      'btn small ghost annotation-icon-button annotation-more',
    ]);
    assert.deepEqual(tools.children.map(b => b.getAttribute('aria-label')), ['Locate', 'Reply', 'More']);
    assert.ok(tools.children.every(b => b.byClass('icon').length === 1), 'published tools are icon-only');
  }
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

// ---- ordinary published: body always shown; only replies fold ------------
{
  setLang('en');
  dom.localStorage.clear();
  const inside = (root, cls) => {
    for (let n = root; n; n = n.parentNode) if ((n.getAttribute?.('class') || '').split(/\s+/).includes(cls)) return true;
    return false;
  };
  const zero = published({id: 'ANN-Z1', body: 'ordinary body in full, never folded', intent: 'revision', replies: []});
  const withReplies = published({
    id: 'ANN-Z2', body: 'ordinary body stays outside the reply fold', intent: 'comment', unreadCount: 1,
    replies: [{author_type: 'agent', body: 'first reply'}, {author_type: 'user', body: 'second reply'}],
  });
  const askZero = published({id: 'ANN-Z3', ask: true, body: 'ask body with no replies yet', status: 'open', replies: []});
  const first = mount([zero, withReplies, askZero]);
  // Zero replies: no thread fold, no duplicate summary, no "0 replies".
  const zeroCard = cardOf(first.panel, 'ANN-Z1');
  assert.equal(zeroCard.byClass('annotation-thread').length, 0, 'zero-reply ordinary card has no empty fold');
  assert.equal(zeroCard.byClass('annotation-thread-count').length, 0, 'no 0 replies count');
  assert.ok(zeroCard.textContent.includes('ordinary body in full, never folded'), 'ordinary body renders in full');
  assert.deepEqual(zeroCard.byClass('annotation-card-head')[0].byClass('chip').map(c => [c.textContent, c.getAttribute('data-intent')]), [['Revision', 'revision']], 'colored intent chip in the head');
  // The reply box exists outside any fold; the bubble opens it directly.
  const zeroFold = zeroCard.byClass('annotation-reply-fold')[0];
  assert.ok(zeroFold && !inside(zeroFold.parentNode, 'annotation-thread'), 'reply box sits outside the (absent) thread fold');
  assert.equal(zeroFold.hasAttribute('open'), false);
  zeroCard.byClass('annotation-reply-open')[0].dispatch('click');
  assert.equal(zeroFold.open, true, 'reply bubble opens the reply input directly');
  assert.equal(zeroFold.byTag('textarea').length, 1);
  // More carries the low-frequency controls: status editing and Decide.
  const more = zeroCard.byClass('annotation-card-more')[0];
  const moreBtn = zeroCard.byClass('annotation-more')[0];
  assert.ok(more && more.hidden, 'more panel starts hidden');
  assert.equal(moreBtn.getAttribute('aria-expanded'), 'false');
  assert.equal(more.byClass('annotation-status-select').length, 1, 'status editing kept inside More');
  assert.ok(more.byTag('button').some(b => b.textContent === 'Record decision'), 'decide kept inside More');
  moreBtn.dispatch('click');
  assert.equal(more.hidden, false, 'More opens');
  assert.equal(moreBtn.getAttribute('aria-expanded'), 'true');
  moreBtn.dispatch('click');
  assert.equal(more.hidden, true, 'More closes again');
  // Grouped, not piled: status gets its own labelled group and Decide
  // (record a conclusion) sits apart from the pending-DSN/Plan/agent
  // link groups annotation-links.js mounts into the slot; the slot
  // itself stays a direct More child for that module.
  {
    const stateGroup = more.byClass('annotation-more-group').find(g => g.getAttribute('data-group') === 'state');
    assert.ok(stateGroup, 'state group present in More');
    assert.equal(stateGroup.byClass('annotation-status-select').length, 1, 'status select inside the state group');
    assert.ok(stateGroup.textContent.includes('Thread status'), 'state group is labelled');
    const conclusionGroup = more.byClass('annotation-more-group').find(g => g.getAttribute('data-group') === 'conclusion');
    assert.ok(conclusionGroup, 'conclusion group present in More');
    assert.ok(conclusionGroup.byTag('button').some(b => b.textContent === 'Record decision'), 'decide inside the conclusion group');
    assert.ok(!stateGroup.byTag('button').some(b => b.textContent === 'Record decision'), 'decide is not piled into the state group');
    assert.match(conclusionGroup.textContent, /conclusion/i, 'conclusion group explains decide vs a pending DSN');
    assert.ok(more.byClass('annotation-more-links').length === 1, 'link slot kept inside More for annotation-links.js');
  }
  // With replies: the body is outside the fold and the summary says only
  // the reply count and the unread count.
  const z2Card = cardOf(first.panel, 'ANN-Z2');
  const z2Thread = threadOf(first.panel, 'ANN-Z2');
  assert.ok(z2Thread && z2Thread.open === false, 'replies fold by default');
  assert.ok(!z2Thread.byClass('annotation-thread-body')[0].textContent.includes('ordinary body stays outside'), 'card body is not inside the reply fold');
  assert.ok(z2Card.textContent.includes('ordinary body stays outside'), 'card body still renders');
  const z2Summary = z2Thread.byTag('summary')[0];
  assert.equal(z2Summary.textContent, '2 replies1 unread', 'fold title is only reply count + unread count');
  assert.equal(z2Summary.byClass('annotation-thread-preview').length + z2Summary.byClass('annotation-thread-id').length, 0, 'no body preview or ANN repeats in the fold title');
  assert.equal(z2Thread.byClass('annotation-replies')[0].byTag('li').length, 2, 'replies render inside the fold');
  // The bubble expands the replies and the follow-up box together...
  z2Card.byClass('annotation-reply-open')[0].dispatch('click');
  assert.equal(z2Thread.open, true, 'reply bubble expands the fold');
  assert.equal(z2Thread.byClass('annotation-reply-fold')[0].open, true, 'reply bubble opens the input');
  // ...and that choice is the remembered fold state across a refresh.
  const second = mount([zero, withReplies, askZero]);
  assert.equal(threadOf(second.panel, 'ANN-Z2').open, true, 'bubble expansion is remembered like a manual expand');
  // Ask Now with zero replies keeps its whole-segment fold, streamlined:
  // the folded peek carries the question line, never a 0-replies count.
  const askThread = threadOf(first.panel, 'ANN-Z3');
  assert.ok(askThread, 'ask card keeps the folded thread');
  assert.ok(askThread.byClass('annotation-thread-body')[0].textContent.includes('ask body with no replies yet'), 'ask body folds with the segment');
  assert.ok(!askThread.byTag('summary')[0].textContent.includes('0 replies'), 'no 0 replies on the ask fold either');
  assert.equal(askThread.byClass('annotation-reply-fold').length, 1, 'ask follow-up box inside the fold');
  setLang('mixed');
  console.log('ordinary published redesign: full body, replies-only fold, zero-reply, More, bubble passed');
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
  assert.match(dialog.byTag('button').find(b => /^Send/.test(b.textContent)).textContent, /Send 2 annotations/,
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
  dialog.byTag('button').find(b => /^Send/.test(b.textContent)).dispatch('click');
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
  dialog.byTag('button').find(b => /^Send/.test(b.textContent)).dispatch('click');
  await settle();
  assert.deepEqual(sent[0].selection, [{id: 'ANN-C1', expectedVersion: 3, body: 'alpha', intent: null, category: 'read'}]);
  // Ticking it again clears the warning and publishes it with the edit.
  checks[1].checked = true; checks[1].dispatch('change');
  assert.equal(dialog.byClass('batch-publish-unselected-edits')[0].textContent, '');
  sent.length = 0;
  dialog.byTag('button').find(b => /^Send/.test(b.textContent)).dispatch('click');
  await settle();
  assert.deepEqual(sent[0].selection.map(s => s.id), ['ANN-C1', 'ANN-C2']);
  assert.equal(sent[0].selection[1].body, 'beta, edited but unticked');
  // Unticking everything: nothing can be published, and the dialog says so
  // rather than posting (an empty selection is never widened to the batch).
  sent.length = 0;
  for (const check of checks) { check.checked = false; check.dispatch('change'); }
  const submit = dialog.byTag('button').find(b => /^Send/.test(b.textContent));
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
  dialog.byTag('button').find(b => /^Send/.test(b.textContent)).dispatch('click');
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
  dialog.byTag('button').find(b => /^Send/.test(b.textContent)).dispatch('click');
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
  dialog.byTag('button').find(b => /^Send/.test(b.textContent)).dispatch('click');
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
  dialog.byTag('button').find(b => /^Send/.test(b.textContent)).dispatch('click');
  await settle();
  assert.deepEqual(sent, [{request: {rewrite: false, research: false, note: ''}, counts: {send: 2, notes: 1}}],
    'the legacy payload carries no selection');
  dialog.dispatch('close');
  // A refused publish keeps the dialog open with its rows and edits.
  const refused = publishDialog({send: 1, notes: 0}, async () => { const e = new Error('the drafts changed'); e.code = 'BATCH_DRAFTS_CHANGED'; e.status = 409; throw e; }, () => {}, [draft({id: 'ANN-F1'})]);
  dom.body.append(refused);
  refused.byClass('batch-publish-item-body')[0].value = 'kept through the refusal';
  refused.byClass('batch-publish-item-body')[0].dispatch('input');
  refused.byTag('button').find(b => /^Send/.test(b.textContent)).dispatch('click');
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
  const open = panel.byTag('button').find(b => /审阅完成/.test(b.textContent));
  assert.match(open.textContent, /发送 3 条批注/, 'the button counts every waiting annotation');
  open.dispatch('click');
  const dialog = dom.body.byClass('batch-publish-dialog').at(-1);
  assert.equal(dialog.byClass('batch-publish-item').length, 3, 'every waiting annotation is reviewed');
  assert.deepEqual(dialog.byClass('batch-publish-item').map(i => i.getAttribute('data-ann-id')), ['ANN-P1', 'ANN-P3', 'ANN-P2']);
  // The note is listed apart and left unticked, so sending hands over the two
  // others and leaves the note in its draft batch.
  assert.deepEqual(dialog.byClass('batch-publish-select').map(c => c.hasAttribute('checked')), [true, true, false]);
  assert.match(dialog.byClass('batch-publish-summary-line')[0].textContent, /2 条批注将发送 · 0 条笔记待归档/);
  dialog.byTag('button').find(b => /^发送/.test(b.textContent)).dispatch('click');
  await settle();
  assert.deepEqual(writes, [['docs/DOC-9/review', {
    versionSeq: 3,
    request: {rewrite: false, research: false, note: ''},
    counts: {send: 2, notes: 0},
    selection: [
      {id: 'ANN-P1', expectedVersion: 3, body: 'first', intent: 'question', category: 'read'},
      {id: 'ANN-P3', expectedVersion: 3, body: 'other batch', intent: null, category: 'read'},
    ],
  }]]);
  assert.match(toasts.at(-1), /已发送 2 条批注/, 'the toast counts what was sent');
  // Ticking the note archives it with the same publish.
  writes.length = 0;
  const noteCheck = dialog.byClass('batch-publish-select')[2];
  noteCheck.checked = true; noteCheck.dispatch('change');
  assert.match(dialog.byClass('batch-publish-summary-line')[0].textContent, /2 条批注将发送 · 1 条笔记待归档/);
  dialog.byTag('button').find(b => /^发送/.test(b.textContent)).dispatch('click');
  await settle();
  assert.deepEqual(writes[0][1].counts, {send: 2, notes: 1});
  assert.deepEqual(writes[0][1].selection.map(s => [s.id, s.intent, s.category]), [
    ['ANN-P1', 'question', 'read'],
    ['ANN-P2', null, 'note'],
    ['ANN-P3', null, 'read'],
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
  buttonOf(card, 'Quote in new annotation').dispatch('click');
  const composer = dom.body.byClass('annotation-composer').at(-1);
  assert.equal(composer.byTag('textarea')[0].value, note.body);
  assert.equal(buttonOf(composer, 'Ask now').hidden, true);
  assert.deepEqual(writes, []);
  const category = composer.byClass('annotation-category-select')[0];
  category.value = 'read';
  category.dispatch('change');
  buttonOf(composer, 'Save').dispatch('click');
  await settle();
  assert.equal(writes.length, 1);
  assert.equal(writes[0][0], 'docs/DOC-1/annotations');
  assert.equal(writes[0][1].body, note.body);
  assert.equal(writes[0][1].category, 'read');
}

for (const intent of ['revision','research']) {
  const ann = draft({intent});
  const {panel} = mount([ann], {activeDraftBatch: {batch_id:'BAT-1',version:1}});
  assert.equal(cardOf(panel,ann.id).byClass('annotation-send-now').length, 0);
}

// ---- More entry for a published Note: locate + More in the head, the
// existing "quote in new draft" op grouped inside More, no reply bubble;
// an archived card and a readonly page offer no such writes -------------
{
  setLang('en');
  const note = published({id: 'ANN-N9', category: 'note', status: 'settled', body: 'a kept thought', replies: []});
  const {panel} = mount([note]);
  const card = cardOf(panel, 'ANN-N9');
  const tools = card.byClass('annotation-card-tools')[0];
  assert.ok(tools, 'note head carries tools');
  assert.deepEqual(tools.children.map(b => b.getAttribute('class')), [
    'btn small ghost annotation-icon-button annotation-locate',
    'btn small ghost annotation-icon-button annotation-more',
  ], 'note head: locate + More, no reply bubble');
  assert.equal(card.byClass('annotation-reply-open').length, 0, 'a record-only note has no reply bubble');
  const morePanel = card.byClass('annotation-card-more')[0];
  assert.ok(morePanel && morePanel.hidden, 'note More panel starts hidden');
  const quoteBtn = buttonOf(card, 'Quote in new annotation');
  assert.ok(quoteBtn, 'quote-in-new-draft still offered');
  assert.ok(morePanel.byClass('annotation-note-quote-group')[0], 'quote op grouped inside More');
  assert.ok(morePanel.byClass('annotation-note-quote-group')[0].byTag('button').includes(quoteBtn), 'quote op inside its group');
  card.byClass('annotation-more')[0].dispatch('click');
  assert.equal(morePanel.hidden, false, 'note More opens');
  // Archived stays read-only history: no More entry, no write controls.
  const archived = published({id: 'ANN-AR9', archived: true, body: 'old', replies: []});
  const second = mount([archived]);
  const arCard = cardOf(second.panel, 'ANN-AR9');
  assert.equal(arCard.byClass('annotation-more').length, 0, 'archived card has no More entry');
  assert.equal(arCard.byClass('annotation-status-select').length, 0, 'archived card has no status editing');
  assert.equal(arCard.byClass('annotation-recall').length, 0, 'archived card has no recall');
  setLang('mixed');
  console.log('note More entry and archived read-only passed');
}

// ---- recall an unanswered ask to a draft: only when canRecall, behind
// an explicit confirm, single-flight, error kept for retry, reload -------
{
  setLang('en');
  const root = el('article', el('p', new Text_('body text')));
  const host = new Element_('div');
  dom.body.append(host, root);
  const writes = [];
  const toasts = [];
  let reloads = 0;
  let failRecall = true;
  const ask = published({
    id: 'ANN-RC1', ask: true, status: 'open', intent: 'question', canRecall: true,
    version: 4, version_sha256: 'sha-ann', body: 'unanswered question', replies: [],
  });
  const panel = annotate(root, {
    doc_id: 'DOC-1', sha256: 'sha', project_id: 'p', versionSeq: 2,
    annotations: [ask], activeDraftBatch: null, batchActions: [], batches: [],
  }, async (...args) => {
    writes.push(args);
    if (failRecall) throw new Error('recall refused');
    return {data: {annotation: {version: 5}}};
  }, async () => { reloads += 1; }, false, host, m => toasts.push(m));
  const card = cardOf(panel, 'ANN-RC1');
  // Ordinary published/Ask head is unchanged: locate, bubble, More.
  assert.deepEqual(card.byClass('annotation-card-tools')[0].children.map(b => b.getAttribute('aria-label')), ['Locate', 'Reply', 'More'], 'ask head keeps locate/bubble/More');
  const stateGroup = card.byClass('annotation-more-group').find(g => g.getAttribute('data-group') === 'state');
  assert.ok(stateGroup, 'state group present');
  const recallBtn = card.byClass('annotation-recall')[0];
  assert.ok(recallBtn, 'recall offered when canRecall === true');
  assert.equal(recallBtn.textContent, 'Recall to an annotation draft');
  assert.ok(stateGroup.byClass('annotation-recall').includes(recallBtn), 'recall lives in the state group');
  const confirmWrap = card.byClass('annotation-recall-confirm')[0];
  assert.ok(confirmWrap && confirmWrap.hidden, 'recall needs an explicit confirm step');
  recallBtn.dispatch('click');
  assert.equal(confirmWrap.hidden, false, 'confirm step opens');
  assert.deepEqual(writes, [], 'opening the confirm writes nothing');
  const confirmBtn = card.byClass('annotation-recall-confirm-btn')[0];
  // Failing confirm: error shown in place, no reload, retry still possible.
  confirmBtn.dispatch('click');
  confirmBtn.dispatch('click');
  await settle();
  assert.equal(writes.length, 1, 'a double confirm writes once');
  assert.deepEqual(writes[0], ['annotations/ANN-RC1/recall', {expectedVersion: 4, expectedSha256: 'sha-ann'}, 'POST']);
  assert.equal(reloads, 0, 'a failed recall does not reload');
  const recallError = card.byClass('annotation-recall-error')[0];
  assert.ok(recallError && !recallError.hidden && recallError.textContent.includes('recall refused'), 'failure is shown in place');
  assert.equal(confirmWrap.hidden, false, 'confirm stays open for a retry');
  // Retry succeeds: one more POST, toast, reload.
  failRecall = false;
  confirmBtn.dispatch('click');
  await settle();
  assert.equal(writes.length, 2, 'retry writes again');
  assert.deepEqual(writes[1], writes[0], 'retry sends the same expectedVersion/expectedSha256');
  assert.equal(reloads, 1, 'a successful recall reloads');
  assert.ok(toasts.some(m => /Recalled/.test(m)), 'success toast fires: ' + toasts.join(','));
  // No canRecall (absent or false): no recall control at all.
  for (const over of [{canRecall: false}, {}]) {
    const plain = published({id: 'ANN-RC2', ask: true, status: 'open', body: 'q', replies: [], ...over});
    const {panel: p2} = mount([plain]);
    assert.equal(cardOf(p2, 'ANN-RC2').byClass('annotation-recall').length, 0, 'no recall without canRecall === true');
  }
  setLang('mixed');
  console.log('recall to draft: confirm gate, single-flight, error/retry, reload passed');
}
