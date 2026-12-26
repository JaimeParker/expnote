// Annotation conversations: chat rows and avatars, "Waiting for", the @mention
// hint, replying to a thread over the same text, the highlight picker, the
// user's own Edit / Delete, and reading an agent's unanswered thread.
// usage: RESEARCH_STATIC=<static> node --import ./register.mjs annotation_chat.mjs
import assert from 'node:assert/strict';
import {Element_, Range_, Text_, installDom} from './dom_shim.mjs';
installDom();
Object.defineProperty(Element_.prototype, 'parentElement', {configurable: true, get() { return this.parentNode; }});
Object.defineProperty(Text_.prototype, 'parentElement', {configurable: true, get() { return this.parentNode; }});
Element_.prototype.matches = function (selector) { return selector.split(',').includes(this.tagName.toLowerCase()); };
Element_.prototype.closest = function (selector) {
  for (let n = this; n; n = n.parentNode) if (n.matches(selector)) return n;
  return null;
};
Range_.prototype.isPointInRange = function (_node, offset) { return offset >= this.startOffset && offset <= this.endOffset; };
globalThis.MutationObserver = class { observe() {} disconnect() {} };
globalThis.getComputedStyle = () => ({display: 'block', visibility: 'visible', userSelect: 'auto'});
globalThis.innerWidth = 1200;
globalThis.innerHeight = 800;
document.compatMode = 'CSS1Compat';

const {resetAvatarState, avatarEl, avatarKind, setOverride} = await import('/research/avatars.js');
const {awaitingLine, mentionHint, mentionToken, overlappingThreads} = await import('/research/thread-ui.js');
const {annotate} = await import('/research/annotator.js');
const {mountAnnotationActivity} = await import('/research/annotation-activity.js');
const {setLang} = await import('/research/i18n-research.js');
setLang('en');
const settle = async () => { for (let i = 0; i < 6; i++) await new Promise(r => setTimeout(r, 0)); };

const products = {'claude-code': 'Claude Code', codex: 'Codex', 'gemini-cli': 'Gemini CLI'};
const useState = (over = {}) => resetAvatarState({products, logos: {'claude-code': 'claude-code.svg', codex: 'codex.svg'}, overrides: {}, ...over});
const agent = (product, extra = {}) => ({type: 'agent', product, productName: products[product] || product, productInferred: false, model: null, ...extra});

// ---- avatars: override, logo, initial, generic agent; the user's own -------
{
  useState();
  assert.equal(avatarKind({type: 'user'}), 'user');
  assert.equal(avatarKind(agent('claude-code')), 'logo');
  assert.equal(avatarKind(agent('codex')), 'mono', 'single-colour marks follow the theme');
  assert.equal(avatarKind(agent('gemini-cli')), 'initial');
  assert.equal(avatarEl(agent('gemini-cli')).textContent, 'G');
  assert.equal(avatarKind(agent(null)), 'agent');
  useState({overrides: {user: 'a'.repeat(64), 'agent:claude-code': 'b'.repeat(64)}});
  assert.equal(avatarKind({type: 'user'}), 'override');
  assert.equal(avatarEl(agent('claude-code')).byTag('img')[0].getAttribute('src'),
    `/api/research/avatars/agent%3Aclaude-code?v=${'b'.repeat(12)}`);
  assert.match(avatarEl(agent('codex', {productInferred: true})).getAttribute('title'), /inferred from the model/);
  useState();
  const node = avatarEl({type: 'user'});
  document.body.append(node);
  setOverride('user', 'c'.repeat(64));
  assert.equal(node.getAttribute('data-avatar'), 'override', 'mounted avatars follow a new upload');
  setOverride('user', null);
  assert.equal(node.getAttribute('data-avatar'), 'user');
  node.remove();
}

// ---- who is awaited ---------------------------------------------------------
{
  useState();
  assert.equal(awaitingLine([]), null);
  assert.equal(awaitingLine(undefined), null);
  assert.match(awaitingLine(['*']).textContent, /Waiting for.*any agent/);
  const line = awaitingLine(['codex', 'claude-code']);
  assert.equal(line.byClass('avatar').length, 2);
  assert.match(line.textContent, /Codex.*Claude Code/);
  // A named agent of a product: its own name, the product's look.
  const named = awaitingLine(['claude-code-reviewer']);
  assert.match(named.textContent, /Claude Code \(reviewer\)/);
  assert.equal(named.byClass('avatar')[0].getAttribute('data-avatar'), 'logo');
  assert.equal(avatarKind(agent('codex-two')), 'mono');
  assert.equal(avatarEl(agent('codex-two')).byClass('avatar-mono-codex').length, 1);
  assert.equal(avatarKind(agent('my-bot')), 'initial');
  useState({overrides: {'agent:claude-code': 'b'.repeat(64)}});
  assert.equal(avatarKind(agent('claude-code-reviewer')), 'override', "the product's own image too");
}

// ---- @mention hint ----------------------------------------------------------
{
  useState();
  assert.equal(mentionToken('mail a@co', 9), null, 'an address is not a mention');
  assert.equal(mentionToken('path/@co'), null);
  assert.deepEqual(mentionToken('ask @co'), {query: 'co', start: 4, end: 7});
  const area = new Element_('textarea');
  const hint = mentionHint(area, () => ['gemini-cli']);
  const type = value => { area.value = value; area.selectionStart = value.length; area.dispatch('input'); };
  const key = k => hint.handleKey({key: k, preventDefault() {}, stopPropagation() {}});
  const slugs = () => hint.node.byTag('li').map(li => li.getAttribute('data-slug'));
  type('hi @');
  assert.deepEqual(slugs(), ['gemini-cli', 'claude-code', 'codex'], 'the thread first, then the known products');
  key('ArrowDown');
  assert.equal(hint.node.byTag('li')[1].getAttribute('aria-selected'), 'true');
  assert.equal(key('Enter'), true);
  assert.equal(area.value, 'hi @claude-code ');
  assert.equal(hint.node.hidden, true);
  assert.equal(key('Enter'), false, 'a closed hint leaves Enter to the box');
  type('@co');
  assert.deepEqual(slugs(), ['codex']);
  key('ArrowUp');
  assert.equal(key('Escape'), true);
  assert.equal(hint.node.hidden, true);
  assert.equal(area.value, '@co', 'Escape keeps the text');
  type('@cod');
  hint.node.byTag('li')[0].dispatch('click');
  assert.equal(area.value, '@codex ');
}

// ---- overlap ----------------------------------------------------------------
{
  const at = {a: {start: 0, end: 5}, b: {start: 3, end: 9}, c: {start: 9, end: 12}, d: null};
  const rows = [
    {id: 'a', created_at: '2026-01-01', replies: []},
    {id: 'b', created_at: '2026-01-01', replies: [{created_at: '2026-02-01'}]},
    {id: 'c', created_at: '2026-03-01', replies: []},
    {id: 'd', created_at: '2026-03-01'},
  ];
  const found = overlappingThreads(rows, {startOffset: 4, endOffset: 9}, ann => at[ann.id]);
  assert.deepEqual(found.map(a => a.id), ['b', 'a'], 'touching is not overlapping; most recently active first');
}

// ---- the panel --------------------------------------------------------------
const thread = (over = {}) => ({
  id: 'ANN-1', label: 'ANN-1', kind: 'comment', status: 'open', version: 2, visibility: 'published', origin: 'ui',
  author_type: 'user', author: {type: 'user', product: null}, body: 'First question', created_at: '2026-04-01T10:00:00Z',
  anchor: {startOffset: 0, endOffset: 5, exact: 'alpha'}, replies: [], awaitingAgents: ['*'], ...over,
});
// The Overview pages' declaration and send path (DocumentsApiPage), on the page write.
const OVERVIEW = {intents: ['question', 'comment', 'revision', 'research'], statuses: ['open', 'answered', 'settled', 'dismissed']};
const overview = write => ({annotations: OVERVIEW, createPath: 'annotations', send: (intent, body) => write('annotations', {...body, intent}, 'POST')});
// `adapter` is an object, or a function of the page write.
function mount(annotations, {adapter = overview, fail = null} = {}) {
  const cell = new Element_('td'); cell.append(new Text_('alpha beta gamma'));
  cell.dataset.tableIdx = '0'; cell.dataset.row = '0'; cell.dataset.col = '0';
  const row = new Element_('tr'); row.append(cell);
  const root = new Element_('article'); root.append(row);
  const host = new Element_('div'); document.body.append(host, root);
  const writes = [], followups = [], reloads = [];
  const write = async (...a) => { writes.push(a); return {ok: true, data: {annotation: {id: 'ANN-9'}}}; };
  const panel = annotate(root, {sha256: 's', versionSeq: 3, annotations}, write, async (opts) => { reloads.push(opts); }, false, host, null,
    {...(typeof adapter === 'function' ? adapter(write) : adapter), writeFor: () => async (...a) => { followups.push(a); if (fail) throw fail; }});
  const composer = document.body.children.filter(n => n.getAttribute('class') === 'annotation-composer').at(-1);
  return {panel, root, cell, composer, writes, followups, reloads};
}
const buttonNamed = (scope, name) => scope.byTag('button').find(b => b.textContent === name && !b.hidden);
const shown = el => !el.hidden && !el.hasAttribute('hidden');

// chat rows
{
  useState();
  const {panel} = mount([thread({replies: [{
    reply_id: 4, author_type: 'agent', author: agent('codex', {model: 'gpt-9'}), body: 'An answer', created_at: '2026-04-02T10:00:00Z',
  }]})]);
  const rows = panel.byClass('annotation-msg');
  assert.equal(rows.length, 2);
  assert.deepEqual(rows.map(r => r.byClass('annotation-msg-name')[0].textContent), ['You', 'Codex']);
  assert.deepEqual(rows.map(r => r.byClass('avatar')[0].getAttribute('data-avatar')), ['user', 'mono']);
  assert.equal(rows[1].byClass('annotation-msg-model')[0].textContent, 'gpt-9');
  assert.equal(rows[1].byTag('time').length, 1);
  assert.equal(panel.byClass('annotation-awaiting-any').length, 1);
}

// replying over the same text
{
  useState();
  const older = thread({id: 'ANN-2', label: 'ANN-2', created_at: '2026-03-01T00:00:00Z'});
  const {cell, root, composer, writes, followups, reloads} = mount([older, thread()]);
  root.dispatch('dblclick', {target: cell});
  const heading = () => composer.byTag('h3').filter(shown).map(n => n.textContent);
  assert.deepEqual(heading(), ['Reply in ANN-1'], 'the most recently active thread is the default');
  // The composer says why it replies before anything is sent.
  const note = composer.byClass('annotation-continue-note')[0];
  assert.ok(shown(note));
  assert.equal(note.textContent, 'The selected text overlaps ANN-1, so this is sent as a reply there.');
  const choice = composer.byClass('annotation-continue-choice')[0];
  assert.equal(choice.byTag('option').length, 2);
  assert.ok(!composer.byClass('annotation-save').some(shown));
  assert.ok(!composer.byClass('annotation-note-type').some(shown));
  choice.value = 'ANN-2';
  choice.dispatch('change');
  assert.deepEqual(heading(), ['Reply in ANN-2']);
  assert.match(note.textContent, /overlaps ANN-2/);
  const box = composer.byTag('textarea')[0];
  box.value = 'and also';
  composer.byClass('annotation-continue-send')[0].dispatch('click');
  await settle();
  assert.deepEqual(followups, [['annotations/ANN-2/reply', {expectedVersion: 2, body: 'and also'}, 'POST']]);
  root.dispatch('dblclick', {target: cell});
  // One click makes a new annotation instead, and one goes back.
  const toggle = composer.byClass('annotation-continue-separate')[0];
  assert.equal(toggle.textContent, 'New annotation instead');
  toggle.dispatch('click');
  assert.ok(shown(composer.byClass('annotation-save')[0]));
  assert.ok(shown(composer.byClass('annotation-note-type')[0]));
  assert.ok(!shown(composer.byClass('annotation-continue-send')[0]));
  assert.ok(!shown(note));
  assert.equal(toggle.textContent, 'Reply in ANN-1 instead');
  toggle.dispatch('click');
  assert.deepEqual(heading(), ['Reply in ANN-1']);
  assert.ok(shown(composer.byClass('annotation-continue-send')[0]));
  toggle.dispatch('click');
  box.value = 'another';
  const type = composer.byClass('annotation-note-type-select')[0];
  type.value = 'revision';
  type.dispatch('change');
  composer.byClass('annotation-save')[0].dispatch('click');
  await settle();
  assert.equal(writes.at(-1)[0], 'annotations');
  assert.deepEqual([writes.at(-1)[1].category, writes.at(-1)[1].intent], ['read', 'revision']);
  assert.deepEqual(reloads.at(-1), {reveal: 'ANN-9'}, 'the reload brings the created card into view');
  // text nobody annotated: an ordinary new annotation
  const fresh = mount([thread({anchor: {startOffset: 100, endOffset: 104, exact: 'zzzz'}})]);
  fresh.root.dispatch('dblclick', {target: fresh.cell});
  assert.ok(!shown(fresh.composer.byClass('annotation-continue')[0]));
}

// a note where annotations are sent on save: one select says what it is for
{
  useState();
  const {cell, root, composer, writes} = mount([]);
  const box = composer.byTag('textarea')[0];
  const type = composer.byClass('annotation-note-type-select')[0];
  const hint = composer.byClass('annotation-note-hint')[0];
  const routed = () => { const {category, intent} = writes.at(-1)[1]; return [category, intent]; };
  const pick = value => { type.value = value; type.dispatch('change'); };
  root.dispatch('dblclick', {target: cell});
  assert.equal(type.value, 'comment', 'feedback unless the reader says otherwise');
  for (const [value, stored] of [['comment', ['read', 'comment']], ['research', ['read', 'research']], ['note', ['note', null]]]) {
    root.dispatch('dblclick', {target: cell});
    assert.equal(type.value, 'comment', 'every new annotation starts over');
    pick(value);
    assert.equal(shown(hint), value === 'note', 'only a record-only note says so');
    assert.ok(shown(composer.byClass('annotation-ask-now')[0]), 'Ask now does not depend on the note type');
    box.value = 'a note';
    composer.byClass('annotation-save')[0].dispatch('click');
    await settle();
    assert.deepEqual(routed(), stored);
  }
  // Ask now sends a question whatever type is chosen.
  root.dispatch('dblclick', {target: cell});
  pick('note');
  box.value = 'a question';
  composer.byClass('annotation-ask-now')[0].dispatch('click');
  await settle();
  assert.equal(writes.at(-1)[1].intent, 'question');
  assert.ok(!('category' in writes.at(-1)[1]));
  // A second click while the first is on its way does not send twice.
  root.dispatch('dblclick', {target: cell});
  box.value = 'once';
  const sent = writes.length;
  composer.byClass('annotation-save')[0].dispatch('click');
  composer.byClass('annotation-save')[0].dispatch('click');
  await settle();
  assert.equal(writes.length, sent + 1);
}

// a record-only note on a page without drafts: no thread, no turn, never replied to
{
  useState();
  const note = thread({category: 'note', intent: null, status: 'settled', awaitingAgents: [], userEditable: true});
  const {panel, root, cell, composer, followups} = mount([note]);
  const card = panel.byClass('annotation-card')[0];
  assert.ok(card.byClass('chip').some(c => c.textContent === 'note'));
  assert.equal(card.byClass('annotation-reply-open').length, 0);
  assert.equal(card.byClass('annotation-status-select').length, 0);
  root.dispatch('dblclick', {target: cell});
  assert.ok(!shown(composer.byClass('annotation-continue')[0]), 'text under a note starts a new annotation');
  // Its type can change until someone answers.
  panel.byClass('annotation-edit')[0].dispatch('click');
  const type = panel.byClass('annotation-inline-edit')[0].byClass('annotation-note-type-select')[0];
  assert.equal(type.value, 'note');
  type.value = 'revision';
  panel.byClass('annotation-inline-save')[0].dispatch('click');
  await settle();
  assert.deepEqual([followups.at(-1)[1].category, followups.at(-1)[1].intent], ['read', 'revision']);
  // A question stays one.
  const asked = mount([thread({ask: true, intent: 'question', userEditable: true})]);
  asked.panel.byClass('annotation-edit')[0].dispatch('click');
  assert.equal(asked.panel.byClass('annotation-note-type-select').length, 0);
}

// the highlight picker
{
  useState();
  document.caretRangeFromPoint = () => ({startContainer: null, startOffset: 2});
  const pickers = () => document.body.children.filter(n => n.getAttribute('class') === 'annotation-picker');
  const one = mount([thread()]);
  let opened = 0;
  one.panel.byClass('annotation-card')[0].scrollIntoView = () => { opened++; };
  one.root.dispatch('click', {clientX: 10, clientY: 10});
  assert.equal(pickers().length, 0, 'one thread opens directly');
  assert.equal(opened, 1);
  const two = mount([thread(), thread({id: 'ANN-2', label: 'ANN-2', body: 'Second\nmore', unreadCount: 1})]);
  two.root.dispatch('click', {clientX: 10, clientY: 10});
  const [picker] = pickers();
  const items = picker.byClass('annotation-picker-item');
  assert.equal(items.length, 2);
  assert.match(items[1].textContent, /ANN-2.*Second.*1 unread/);
  assert.equal(items[1].byClass('avatar').length, 1);
  let chosen = 0;
  two.panel.byClass('annotation-card')[1].scrollIntoView = () => { chosen++; };
  items[1].dispatch('click');
  assert.equal(pickers().length, 0);
  assert.equal(chosen, 1);
}

// edit and delete the user's own message
{
  useState();
  const locked = mount([thread({userEditable: false})]);
  assert.equal(locked.panel.byClass('annotation-edit').length, 0);
  assert.equal(locked.panel.byClass('annotation-delete').length, 0);
  const {panel, followups} = mount([thread({userEditable: true})]);
  panel.byClass('annotation-edit')[0].dispatch('click');
  const editor = panel.byClass('annotation-inline-edit')[0];
  assert.equal(editor.byTag('textarea')[0].value, 'First question');
  editor.byTag('textarea')[0].value = 'Better question';
  editor.byClass('annotation-inline-save')[0].dispatch('click');
  await settle();
  assert.deepEqual(followups.at(-1), ['annotations/ANN-1', {body: 'Better question', expectedVersion: 2, expectedSha256: 's'}, 'PATCH']);
  panel.byClass('annotation-delete')[0].dispatch('click');
  assert.equal(followups.length, 1, 'Delete asks first');
  panel.byClass('annotation-delete-yes')[0].dispatch('click');
  await settle();
  assert.deepEqual(followups.at(-1), ['annotations/ANN-1', {expectedVersion: 2}, 'DELETE']);
  const refused = Object.assign(new Error('raw'), {code: 'ANNOTATION_LOCKED'});
  const late = mount([thread({userEditable: true})], {fail: refused});
  late.panel.byClass('annotation-delete')[0].dispatch('click');
  late.panel.byClass('annotation-delete-yes')[0].dispatch('click');
  await settle();
  assert.match(late.panel.byClass('annotation-own')[0].textContent, /can no longer be changed/);
}

// an agent's thread nobody answered is read with replySeq 0
{
  useState();
  const writes = [];
  const card = new Element_('section'); document.body.append(card);
  const ann = thread({author_type: 'agent', author: agent('codex'), unreadCount: 1, awaitingAgents: []});
  mountAnnotationActivity({
    ann, card, data: {}, adapter: overview, documentOnly: true,
    write: async (...a) => { writes.push(a); return {data: {replySeq: 0, unreadCount: 0}}; },
  });
  card.dispatch('click');
  await settle();
  assert.deepEqual(writes, [['annotations/ANN-1/read', {replySeq: 0}, 'POST']]);
}
// a folded Ask card says who asked and who replied
{
  useState();
  const methodology = {createPath: 'annotations'};
  const ask = thread({ask: 1, intent: 'question', status: 'answered', replies: [
    {reply_id: 5, author_type: 'agent', author: agent('gemini-cli', {model: 'gemini-4'}), body: 'Short answer', created_at: '2026-04-02T10:00:00Z'},
    {reply_id: 6, author_type: 'user', author: {type: 'user', product: null}, body: 'Thanks', created_at: '2026-04-02T11:00:00Z'},
    {reply_id: 7, author_type: 'agent', author: agent('gemini-cli', {model: 'gemini-4'}), body: 'More', created_at: '2026-04-02T12:00:00Z'},
  ]});
  const {panel} = mount([ask], {adapter: methodology});
  const summary = panel.byClass('annotation-thread-summary')[0];
  assert.ok(summary, 'the Ask card folds its conversation');
  const kinds = summary.byClass('avatar').map(a => a.getAttribute('data-avatar'));
  assert.equal(kinds[0], 'user', 'the asker comes first, before the peek');
  const repliers = summary.byClass('annotation-fold-authors')[0].byClass('avatar');
  assert.equal(repliers.length, 2, 'one avatar per distinct reply author');
}
console.log('annotation conversation UI passed');
