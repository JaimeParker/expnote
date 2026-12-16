// The methodology topic page's "Raised here", "Annotation activity" and
// "Annotation batches" sections: structure, state classes, tones, empty
// states, CSP-safe segment widths, and en/zh/mixed text. Invented data only.
// Run: node --import ./register.mjs topic_sections.mjs (RESEARCH_STATIC set)
import assert from 'node:assert/strict';
import {installDom, toHtml} from './dom_shim.mjs';

installDom();
globalThis.MutationObserver = class { observe() {} disconnect() {} };
globalThis.innerWidth = 1200; globalThis.innerHeight = 800;
const {setLang, t} = await import('/research/i18n-research.js');
const {raisedPanel} = await import('/research/discussions.js');
const {annotationActivityPanel} = await import('/research/annotation-activity.js');
const {batchList, batchState} = await import('/research/annotator.js');

const cls = (el) => String(el.getAttribute('class') || '').split(/\s+/);
const ledOf = (row) => row.byClass('led')[0].getAttribute('data-tone');
const rowOf = (root, id) => root.query((e) => e.getAttribute && e.getAttribute('data-raised') === id)[0];
const safe = (node) => assert.doesNotMatch(toHtml(node), /\[object (?:Object|HTMLElement)\]|>undefined<|>null<|style="/);

// ---- Raised here -------------------------------------------------------------
const raised = {
  rulingTexts: [
    {ruling: 'RUL-0101', label: 'c2', title: 'Invented cap on queue depth', action: 'amend', body: 'Keep at most four jobs queued.', status: 'proposed', mergedInto: 'RUL-0098'},
    {ruling: 'RUL-0102', label: 'e1', title: 'Invented warm-up rule', action: 'create', body: 'Run one warm-up pass.', status: 'approved', mergedInto: null},
  ],
  decisions: [
    {id: 'DSN-0104', title: 'Pick a trigger', status: 'review', chosen: null},
    {id: 'DSN-0105', title: 'Pick a layout', status: 'decided', chosen: {label: 'Option B'}},
  ],
  questions: [{id: 'QST-0102', text: 'Does it stall?', status: 'open'}],
  risks: [{id: 'RSK-0103', statement: 'Bursts may starve workers.', status: 'realized', fallback: 'Pin the hub.'}],
  findings: [{id: 'FND-0107', grade: 'toy', statement: 'Cut latency on the toy graphs.', noConsequence: 'Flat on random graphs.'}],
};

{
  setLang('en');
  assert.equal(raisedPanel(undefined, 'mockid'), null, 'an older server sends no `raised`: no panel');
  const panel = raisedPanel(raised, 'mockid');
  safe(panel);
  assert.ok(cls(panel).includes('discuss-raised-panel'));
  assert.equal(panel.byClass('count')[0].textContent, '7');
  const strip = panel.byClass('raised-summary-strip')[0];
  assert.deepEqual(strip.byClass('raised-summary-item').map((e) => e.getAttribute('data-kind')), ['rulings', 'decisions', 'questions', 'risks', 'findings']);
  assert.deepEqual(strip.byClass('raised-summary-item').map((e) => e.byTag('b')[0].textContent), ['2', '2', '1', '1', '1']);
  const groups = panel.byClass('raised-group');
  assert.equal(groups.length, 5);
  assert.ok(groups.every((g) => g.tagName === 'DETAILS' && g.hasAttribute('open')), 'groups are open details');
  assert.deepEqual(groups.map((g) => g.byClass('raised-group-count')[0].textContent), ['2', '2', '1', '1', '1']);
  assert.equal(panel.byClass('raised-row').length, 7);
  assert.equal(panel.query((e) => e.tagName === 'BUTTON').length, 0, 'no buttons of its own');

  const ruling = rowOf(panel, 'RUL-0101');
  assert.equal(ruling.getAttribute('data-attention'), 'true', 'a proposed text waits for the user');
  assert.equal(ledOf(ruling), 'warn');
  assert.equal(ruling.byClass('raised-id')[0].getAttribute('href'), '#/p/mockid/methodology?anchor=RUL-0101');
  assert.equal(ruling.byClass('raised-subid')[0].textContent, 'c2');
  assert.equal(ruling.byClass('raised-action-tag')[0].textContent, 'propose amendment');
  assert.match(ruling.byClass('raised-title')[0].textContent, /Invented cap on queue depth/);
  assert.match(ruling.byClass('raised-excerpt')[0].textContent, /Keep at most four jobs queued\./);
  assert.match(ruling.byClass('raised-meta-note')[0].textContent, /RUL-0098/);
  const status = ruling.byClass('raised-status-col')[0].byClass('chip')[0];
  assert.equal(status.textContent, 'proposed');
  assert.equal(status.getAttribute('data-tone'), 'warn');
  const approved = rowOf(panel, 'RUL-0102');
  assert.equal(approved.getAttribute('data-attention'), null);
  assert.equal(ledOf(approved), 'ok');
  assert.equal(approved.byClass('raised-status-col')[0].byClass('chip')[0].getAttribute('data-tone'), 'ok');

  const open = rowOf(panel, 'DSN-0104');
  assert.equal(open.getAttribute('data-attention'), 'true');
  assert.equal(ledOf(open), 'warn');
  const decided = rowOf(panel, 'DSN-0105');
  assert.equal(ledOf(decided), 'ok');
  assert.equal(decided.byClass('raised-status-col')[0].byClass('chip')[0].getAttribute('data-tone'), 'ok');
  assert.match(decided.byClass('raised-outcome')[0].textContent, /Option B/);
  assert.equal(decided.byClass('raised-id')[0].getAttribute('href'), '#/p/mockid/m/DSN-0105');

  const question = rowOf(panel, 'QST-0102');
  assert.equal(ledOf(question), 'info');
  assert.equal(question.byClass('chip')[0].getAttribute('data-tone'), 'info');
  const risk = rowOf(panel, 'RSK-0103');
  assert.equal(risk.getAttribute('data-attention'), 'bad', 'a realized risk is flagged');
  assert.equal(ledOf(risk), 'bad');
  assert.equal(risk.byClass('chip')[0].getAttribute('data-tone'), 'bad');
  assert.match(risk.byClass('raised-meta-note')[0].textContent, /Pin the hub\./);
  const finding = rowOf(panel, 'FND-0107');
  assert.equal(finding.byClass('chip')[0].textContent, 'toy');
  assert.match(finding.byClass('raised-meta-note')[0].textContent, /Flat on random graphs\./);

  // A payload with one kind only, and missing keys, still renders.
  const some = raisedPanel({decisions: raised.decisions}, 'mockid');
  safe(some);
  assert.equal(some.byClass('raised-group').length, 1);
  assert.equal(some.byClass('raised-summary-item').length, 1);

  // Empty: a dashed box with the existing copy; no strip, no groups.
  const empty = raisedPanel({rulingTexts: [], decisions: [], questions: [], risks: [], findings: []}, 'mockid');
  assert.equal(empty.byClass('count')[0].textContent, '0');
  assert.equal(empty.byClass('empty-box')[0].textContent, t('disc.raised.empty'));
  assert.equal(empty.byClass('raised-group').length, 0);
  assert.equal(empty.byClass('raised-summary-strip').length, 0);

  for (const lang of ['zh', 'mixed']) {
    setLang(lang);
    safe(raisedPanel(raised, 'mockid'));
  }
  setLang('en');
  console.log('raised panel passed');
}

// ---- Annotation activity -------------------------------------------------------
const item = (over = {}) => ({
  id: 'ANN-1', address: 'DOC-0101/A04', label: 'A04', docId: 'DOC-0101', versionSeq: 2,
  title: 'Invented controller design', preview: 'Does the smoothing factor hold when the rate jumps?', unreadCount: 2, ...over,
});
const tabOf = (panel, key) => panel.byClass('act-tab').find((e) => e.getAttribute('data-key') === key);

{
  setLang('en');
  const a = item();
  const b = item({id: 'ANN-2', address: 'DOC-0102/A02', docId: 'DOC-0102', versionSeq: 1, title: '', preview: 'second', unreadCount: 0});
  const panel = annotationActivityPanel({project: 'mockid', activity: {unread: [a], awaiting: [], review: [a, b], researched: [b]}});
  safe(panel);
  assert.ok(cls(panel).includes('annotation-activity-panel'));
  const tabs = panel.byClass('act-tab');
  assert.deepEqual(tabs.map((e) => e.getAttribute('data-key')), ['unread', 'awaiting', 'review', 'researched']);
  assert.ok(tabs.every((e) => e.tagName === 'BUTTON'));
  assert.deepEqual(tabs.map((e) => e.getAttribute('data-tone')), ['warn', 'off', 'warn', 'ok']);
  assert.deepEqual(tabs.map((e) => e.byClass('act-tab-count')[0].textContent), ['1', '0', '2', '1'], 'overlapping buckets are not summed');
  assert.ok(tabs.every((e) => e.byClass('led').length === 1));
  assert.deepEqual(tabs.map((e) => e.getAttribute('aria-pressed')), ['true', 'false', 'false', 'false']);
  assert.equal(tabs[0].byClass('act-tab-label')[0].textContent, 'Unread replies');
  assert.equal(cls(tabs[0]).includes('ann-cell'), false, 'no longer the page-level annunciator cell');

  const wrap = panel.byClass('act-list-wrap')[0];
  assert.equal(wrap.getAttribute('data-tone'), 'warn');
  const row = panel.byClass('act-item')[0];
  const link = row.byClass('act-row-link')[0];
  assert.equal(link.tagName, 'A');
  assert.equal(link.getAttribute('href'), '#/p/mockid/methodology/doc/DOC-0101?v=2&ann=DOC-0101%2FA04');
  assert.equal(link.getAttribute('aria-label'), 'Open DOC-0101/A04 on v2');
  assert.equal(link.byClass('act-addr')[0].textContent, 'DOC-0101/A04');
  assert.equal(link.byClass('act-ver')[0].textContent, 'v2');
  assert.equal(link.byClass('act-title')[0].textContent, 'Invented controller design');
  assert.match(link.byClass('act-preview')[0].textContent, /smoothing factor/);
  const unread = link.byClass('act-trail')[0].byClass('chip')[0];
  assert.equal(unread.textContent, '2 unread');
  assert.equal(unread.getAttribute('data-tone'), 'warn');
  assert.equal(link.byClass('act-arrow').length, 1);
  assert.equal(row.getAttribute('data-ann-id'), 'ANN-1');

  tabOf(panel, 'researched').dispatch('click');
  assert.deepEqual(panel.byClass('act-tab').map((e) => e.getAttribute('aria-pressed')), ['false', 'false', 'false', 'true']);
  assert.equal(panel.byClass('act-list-wrap')[0].getAttribute('data-tone'), 'ok');
  assert.deepEqual(panel.byClass('act-item').map((r) => r.getAttribute('data-ann-id')), ['ANN-2']);
  assert.equal(panel.byClass('act-trail')[0].byClass('chip').length, 0, 'no unread chip when nothing is unread');
  // One bucket empty while others hold items: the tab stays selected, a dashed box says so.
  tabOf(panel, 'awaiting').dispatch('click');
  assert.equal(tabOf(panel, 'awaiting').getAttribute('aria-pressed'), 'true');
  assert.equal(panel.byClass('act-item').length, 0);
  assert.equal(panel.byClass('empty-box')[0].textContent, t('ann.activity.filterEmpty'));
  assert.equal(panel.byClass('act-quiet-bar').length, 0);
  console.log('activity panel (populated) passed');

  // All four buckets zero: nothing is selected, a calm quiet bar says so.
  const quiet = annotationActivityPanel({project: 'mockid', activity: {}});
  safe(quiet);
  assert.ok(quiet.byClass('act-tab').every((e) => e.getAttribute('data-tone') === 'off' && e.getAttribute('aria-pressed') === 'false'));
  assert.ok(quiet.byClass('act-tab').every((e) => e.hasAttribute('disabled')), 'nothing to open');
  const bar = quiet.byClass('act-quiet-bar')[0];
  assert.equal(bar.byClass('led')[0].getAttribute('data-tone'), 'ok');
  assert.equal(bar.textContent.trim(), t('ann.activity.quiet'));
  assert.equal(quiet.byClass('act-list-wrap').length, 0);
  assert.equal(quiet.byClass('empty-box').length, 0);
  assert.equal(annotationActivityPanel({project: 'mockid', activity: {}, hideWhenEmpty: true}), null, 'the document sidebar still hides it');

  // A thread without a document has nothing to open: the row is not a link.
  const orphan = annotationActivityPanel({project: 'mockid', activity: {unread: [item({docId: ''})]}});
  assert.equal(orphan.byClass('act-item')[0].byTag('a').length, 0);
  console.log('activity panel (empty states) passed');

  // en / zh / mixed: the mixed caption is two lines (English, then Chinese) so
  // a narrow cell never breaks a word in the middle.
  setLang('mixed');
  const mixed = annotationActivityPanel({project: 'mockid', activity: {unread: [a], review: [b]}});
  safe(mixed);
  const label = tabOf(mixed, 'unread').byClass('act-tab-label')[0];
  assert.equal(label.byClass('act-tab-main')[0].textContent, 'Unread replies');
  assert.equal(label.byClass('act-tab-sub')[0].textContent, '未读回复');
  assert.equal(tabOf(mixed, 'review').byClass('act-tab-sub')[0].textContent, '待确认');
  setLang('zh');
  const zh = annotationActivityPanel({project: 'mockid', activity: {unread: [a]}});
  const zhLabel = tabOf(zh, 'unread').byClass('act-tab-label')[0];
  assert.equal(zhLabel.byClass('act-tab-main')[0].textContent, t('ann.activity.unread'));
  assert.equal(zhLabel.byClass('act-tab-sub')[0].textContent, '');
  setLang('en');
  const en = annotationActivityPanel({project: 'mockid', activity: {unread: [a]}});
  assert.equal(tabOf(en, 'unread').byClass('act-tab-sub')[0].textContent, '');
  console.log('activity panel (locales) passed');
}

// ---- Annotation batches --------------------------------------------------------
{
  setLang('en');
  const progress = {total: 5, delivered: 3, pendingUserConfirmation: 1, userResolved: 1, agentResolved: 1};
  const batches = [
    {batchId: 'BAT-0104', docId: 'DOC-0102', versionSeq: 1, state: 'uninstructed', publishedAt: '2026-12-16T09:30:00Z', annotations: ['a', 'b', 'c'], delivered: null},
    {batchId: 'BAT-0103', docId: 'DOC-0101', versionSeq: 2, state: 'open', publishedAt: '2026-12-15T09:30:00Z', annotations: ['a', 'b', 'c', 'd', 'e'], request: {rewrite: true, research: false, note: 'Check the table.', perItem: true}, perItem: true, progress, delivered: null},
    {batchId: 'BAT-0102', docId: 'DOC-0101', versionSeq: 1, state: 'delivered', publishedAt: '2026-12-10T09:30:00Z', closedAt: '2026-12-12T08:00:00Z', annotations: ['a'], delivered: {doc: 'DOC-0101', versionSeq: 2}, deliveryNote: 'Added the warm-up note.'},
    {batchId: 'BAT-0101', docId: 'DOC-0100', versionSeq: 1, state: 'notes', publishedAt: '2026-12-09T09:30:00Z', annotations: ['a', 'b'], delivered: null},
  ];
  const list = batchList(batches, 'mockid');
  safe(list);
  assert.ok(cls(list).includes('batch-list'));
  const rows = list.byClass('batch-row');
  assert.deepEqual(rows.map((r) => r.getAttribute('data-batch')), ['BAT-0104', 'BAT-0103', 'BAT-0102', 'BAT-0101']);
  assert.deepEqual(rows.map((r) => r.getAttribute('data-state')), ['uninstructed', 'open', 'delivered', 'notes']);
  assert.deepEqual(rows.map(ledOf), ['warn', 'info', 'ok', 'off']);
  assert.deepEqual(rows.map((r) => r.byClass('batch-id')[0].textContent), ['BAT-0104', 'BAT-0103', 'BAT-0102', 'BAT-0101']);
  assert.deepEqual(rows.map((r) => r.byClass('batch-source')[0].textContent), [
    'DOC-0102 v1 · 3 annotations', 'DOC-0101 v2 · 5 annotations', 'DOC-0101 v1 · 1 annotation', 'DOC-0100 v1 · 2 annotations',
  ]);
  const chips = rows.map((r) => r.byClass('batch-meta-col')[0].byClass('chip')[0]);
  assert.deepEqual(chips.map((c) => c.textContent), ['Awaiting instruction', 'In progress', 'Delivered', 'Notes']);
  assert.deepEqual(chips.map((c) => c.getAttribute('data-tone')), ['warn', 'info', 'ok', 'muted']);
  assert.deepEqual(rows.map((r) => r.byClass('batch-date')[0].textContent), ['2026-12-16', '2026-12-15', '2026-12-12', '2026-12-09'], 'the closing day for a closed batch');
  for (const [row, batch] of rows.map((r, i) => [r, batches[i]])) {
    assert.equal(row.byClass('batch-headline')[0].textContent, batchState(batch), 'the headline is the batch state');
  }

  // A delivered batch links to what it delivered; its note sits apart.
  const link = rows[2].byClass('batch-delivery-link')[0];
  assert.equal(link.tagName, 'A');
  assert.equal(link.getAttribute('href'), '#/p/mockid/methodology/doc/DOC-0101?v=2');
  assert.equal(rows[2].byClass('batch-note')[0].textContent, 'Added the warm-up note.');
  assert.equal(rows[0].byClass('batch-delivery-link').length, 0);

  // Per-item progress: a segmented meter (widths through the CSSOM, never a style attribute) and the words.
  const open = rows[1];
  const meter = open.byClass('batch-meter')[0];
  const seg = (name) => meter.byClass(name)[0];
  assert.equal(seg('is-resolved').style.getPropertyValue('flex-grow'), '2');
  assert.equal(seg('is-review').style.getPropertyValue('flex-grow'), '1');
  assert.equal(seg('is-pending').style.getPropertyValue('flex-grow'), '2');
  assert.ok(meter.byTag('i').concat(meter.byClass('batch-seg')).every((e) => e.getAttribute('style') === null));
  assert.match(open.byClass('annotation-progress')[0].textContent, /3\/5 delivered · 1 awaiting confirmation · 2 resolved/);
  assert.equal(rows[0].byClass('batch-meter').length, 0, 'no meter without progress');
  assert.equal(rows[0].byClass('annotation-progress').length, 0);
  // A finished meter has no empty remainder.
  const done = batchList([{batchId: 'BAT-0200', state: 'open', docId: 'DOC-0101', versionSeq: 1, annotations: [], progress: {total: 2, delivered: 2, pendingUserConfirmation: 0, userResolved: 2, agentResolved: 0}}], 'mockid');
  assert.equal(done.byClass('is-pending').length, 0);
  assert.equal(done.byClass('is-review').length, 0);
  // An older payload without doc, count or dates still renders.
  const bare = batchList([{batchId: 'BAT-0300', state: 'notes'}], 'mockid');
  safe(bare);
  assert.equal(bare.byClass('batch-source').length, 0);
  assert.equal(bare.byClass('batch-date').length, 0);
  console.log('batch list passed');

  // Locales: every state chip has its own text in each language, and the mixed heading has both halves.
  for (const lang of ['zh', 'mixed']) {
    setLang(lang);
    const localized = batchList(batches, 'mockid');
    safe(localized);
    for (const c of localized.byClass('batch-meta-col').map((e) => e.byClass('chip')[0].textContent)) assert.ok(c && !/^ann\./.test(c), c);
  }
  setLang('zh');
  assert.equal(batchList(batches, 'mockid').byClass('batch-source')[0].textContent, 'DOC-0102 v1 · 3 条批注');
  assert.equal(t('disc.batches.title', {}, {lang: 'mixed'}), 'Annotation batches · 批注批次');
  assert.equal(t('disc.batches.title', {}, {lang: 'en'}), 'Annotation batches');
  setLang('en');
  console.log('batch list locales passed');
}
console.log('ok');
