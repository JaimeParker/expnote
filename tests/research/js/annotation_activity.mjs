// Annotation workflow v2 D (docs/design/annotation-workflow-v2.md §D):
// annotation-activity.js — per-card lights/outcomes/read progress, and
// the cockpit panel on a topic page.
// Run: node --import ./register.mjs annotation_activity.mjs (RESEARCH_STATIC set)
// Read progress advances only after an expanded+visible thread or an
// explicit "Mark as read" click — never folded/hidden, never twice.
// D3's annotation-links.js is absent here; mounts must tolerate that.
import assert from 'node:assert/strict';
import {installDom} from './dom_shim.mjs';

const dom = installDom();
const rejections = [];
process.on('unhandledRejection', (e) => rejections.push(e));
const settle = async (n = 10) => { while (n-- > 0) await new Promise((r) => setTimeout(r, 0)); };
const {setLang, t} = await import('/research/i18n-research.js');
const {h} = await import('/research/ui.js');
const {
  ACTIVITY_BUCKETS, activityHref, activitySignals, annotationActivityPanel, annotationSourceLinks,
  mountAnnotationActivity, normalizeAnnotationActivity, versionHref,
} = await import('/research/annotation-activity.js');

const item = (over = {}) => ({
  id: 'ANN-1', address: 'DOC-1/ANN-1', label: 'ANN-1', docId: 'DOC-1', versionSeq: 3,
  title: 'Noise assumption', preview: 'Does this hold under large noise?', unreadCount: 2, ...over,
});

// ---- normalize: absent vs present-but-empty, dedupe, overlap, doc scope ---
{
  assert.equal(normalizeAnnotationActivity(undefined), null, 'absent payload is null');
  assert.equal(normalizeAnnotationActivity(null), null);
  assert.equal(normalizeAnnotationActivity('nope'), null);
  const empty = normalizeAnnotationActivity({});
  assert.deepEqual(empty, {unread: [], awaiting: [], review: [], researched: []}, 'present but empty stays empty');
  const a = item();
  const b = item({id: 'ANN-2', address: 'DOC-2/ANN-2', docId: 'DOC-2', versionSeq: 1});
  const got = normalizeAnnotationActivity({
    unread: [a, a, {nope: true}, null],
    awaiting: 'not-an-array',
    review: [a],
    researched: [b],
  });
  assert.equal(got.unread.length, 1, 'deduped by thread within a bucket');
  assert.equal(got.awaiting.length, 0, 'a non-array bucket reads as empty');
  assert.equal(got.review.length, 1, 'the same thread may sit in two buckets (overlap)');
  assert.equal(got.researched[0].docId, 'DOC-2');
  const scoped = normalizeAnnotationActivity({unread: [a, b]}, {docId: 'DOC-1'});
  assert.deepEqual(scoped.unread.map((x) => x.id), ['ANN-1'], 'docId scopes the buckets');
  const snake = normalizeAnnotationActivity({unread: [{id: 'ANN-9', doc_id: 'DOC-9', version_seq: 2}]});
  assert.equal(snake.unread[0].docId, 'DOC-9');
  assert.equal(snake.unread[0].versionSeq, 2);
  console.log('normalizeAnnotationActivity passed');
}
// ---- explicit version/ANN/diff hrefs --------------------------------------
{
  const href = activityHref('mockid', item());
  const sources = annotationSourceLinks('mockid', [item()]);
  assert.equal(sources.byTag('a')[0].getAttribute('href'), href);
  assert.equal(annotationSourceLinks('mockid', []), null);
  assert.equal(href, '#/p/mockid/methodology/doc/DOC-1?v=3&ann=DOC-1%2FANN-1');
  assert.match(activityHref('mockid', item(), {diff: true}), /&diff=1$/);
  assert.equal(activityHref('mockid', item({address: null, label: null})), '#/p/mockid/methodology/doc/DOC-1?v=3&ann=ANN-1', 'falls back to the id');
  assert.equal(activityHref('mockid', item({docId: null})), null, 'no doc, no guessed href');
  assert.equal(activityHref('mockid', null), null);
  assert.equal(versionHref('mockid', {docId: 'DOC-1', versionSeq: 5, ann: 'DOC-1/ANN-1', section: 'A B'}),
    '#/p/mockid/methodology/doc/DOC-1?v=5&ann=DOC-1%2FANN-1&section=A%20B');
  assert.deepEqual(ACTIVITY_BUCKETS, ['unread', 'awaiting', 'review', 'researched']);
  console.log('activity hrefs passed');
}

// ---- signals are derived, never summed ------------------------------------
{
  assert.deepEqual(activitySignals({}), {unread: 0, awaiting: false, review: false, researched: false});
  assert.deepEqual(activitySignals({unreadCount: 2.9}), {unread: 2, awaiting: false, review: false, researched: false});
  const s = activitySignals({
    awaiting: 'agent', status: 'answered', intent: 'research', unreadCount: 1,
    outcomes: [{kind: 'researched'}, {kind: 'ack'}],
  });
  assert.deepEqual(s, {unread: 1, awaiting: false, review: true, researched: true});
  // A bare ack does not fulfil a research intent, so nothing is delivered yet.
  assert.equal(activitySignals({status: 'answered', intent: 'research', outcomes: [{kind: 'ack'}]}).review, false);
  // An ordinary answered ask read to its latest agent reply no longer
  // awaits confirmation; still-unread asks keep both signals.
  const askRead = {ask: true, intent: 'question', status: 'answered', unreadCount: 0, lastAgentReplyId: 9, readSeq: 9, outcomes: [{kind: 'answered'}]};
  assert.deepEqual(activitySignals(askRead), {unread: 0, awaiting: false, review: false, researched: false});
  assert.deepEqual(activitySignals({...askRead, unreadCount: 1, readSeq: 4}), {unread: 1, awaiting: false, review: true, researched: false}, 'unread ask keeps the unread hint and the pending confirmation');
  assert.equal(activitySignals({...askRead, outcomes: [{kind: 'answered'}, {kind: 'needs_review'}]}).review, true, 'an explicit latest needs_review still shows');
  assert.equal(activitySignals({...askRead, ask: false}).review, true, 'a non-ask question behaves as before');
  assert.equal(activitySignals({...askRead, intent: 'revision', outcomes: [{kind: 'revised'}]}).review, true, 'revision intents are unchanged');
  assert.equal(activitySignals({...askRead, intent: 'research', outcomes: [{kind: 'researched'}]}).review, true, 'research intents are unchanged');
  assert.equal(activitySignals({...askRead, intent: 'comment', outcomes: [{kind: 'answered'}]}).review, true, 'ordinary comments are unchanged');
  // Old payloads without the ask flag cannot prove an Ask Now thread, so
  // they keep the old pending-confirmation signal (legacy/demo compat).
  const legacy = {...askRead};
  delete legacy.ask;
  delete legacy.intent;
  delete legacy.readSeq;
  assert.equal(activitySignals(legacy).review, true, 'no ask flag: no suppression');
  assert.equal(activitySignals({...askRead, ask: undefined, kind: 'agent_question'}).review, true, 'an agent question is not an Ask Now');
  assert.equal(activitySignals({...askRead, lastAgentReplyId: null, readSeq: null}).review, true, 'no read-to-latest evidence: still pending');
  assert.equal(activitySignals({...askRead, unreadCount: undefined, readSeq: 9}).review, false, 'readSeq at the latest reply alone proves the read');
  console.log('activitySignals passed');
}
// ---- card mounting helpers -------------------------------------------------
setLang('en');
const mountCard = (ann, {open = false, data = {}, summaryUnread = false, askWaiting = false} = {}) => {
  const writes = [];
  const toasts = [];
  let reloads = 0;
  const fold = h('details', {class: 'annotation-thread', ...(open ? {open: true} : {})});
  fold.open = open;
  fold.getBoundingClientRect = () => ({top: 10, bottom: 110});
  if (summaryUnread) {
    fold.setAttribute('data-unread', String(ann.unreadCount || 0));
    fold.append(h('summary', {class: 'annotation-thread-summary'},
      h('span', {class: 'muted small num annotation-thread-count'}, '2 replies'),
      h('span', {class: 'chip annotation-thread-unread', 'data-tone': 'warn'}, `${ann.unreadCount} unread`)));
  }
  const deliveries = h('div', {class: 'annotation-deliveries'});
  const waiting = askWaiting ? h('p', {class: 'annotation-ask-waiting muted small'}, 'Waiting for the agent: ask it in the terminal') : null;
  const card = h('section', {class: 'annotation-card', 'data-ann-id': ann.id}, waiting, deliveries, fold);
  dom.body.append(card);
  const ctx = {
    ann, card, adapter: {},
    data: {doc_id: 'DOC-1', versionSeq: 3, project_id: 'mockid', ...data},
    write: async (...args) => { writes.push(args); },
    reload: async () => { reloads += 1; },
    onToast: (m, o) => toasts.push([m, o]),
  };
  const node = mountAnnotationActivity(ctx);
  return {ctx, card, fold, node, deliveries, writes, toasts, reloads: () => reloads};
};
const openThread = (card, ann) => {
  card.dispatch('annotation-thread-open', {detail: {ann, card}});
};
const readWrites = (writes) => writes.filter((w) => String(w[0]).endsWith('/read'));

// ---- a folded thread: lights + outcomes render, nothing is marked read ----
{
  const ann = {
    id: 'ANN-1', address: 'DOC-1/ANN-1', label: 'ANN-1', unreadCount: 2, lastAgentReplyId: 42,
    intent: 'revision', status: 'answered',
    outcomes: [{seq: 7, kind: 'revised', note: 'Rewrote the noise paragraph.', actor: 'agent', createdAt: '2026-01-02T03:04:05', target: {docId: 'DOC-1', versionSeq: 5, section: 'Results'}}],
  };
  const {card, node, deliveries, writes} = mountCard(ann);
  assert.ok(node, 'mounted');
  assert.equal(node.parentNode, card);
  assert.ok(card.childNodes.indexOf(node) < card.childNodes.indexOf(card.byClass('annotation-thread')[0]), 'outside (before) the folded thread');
  assert.match(node.textContent, /2 unread/);
  assert.match(node.textContent, /Delivered · awaiting confirmation/, 'pending confirmation is neutral (the agent may confirm too)');
  // Delivery evidence renders in the deliveries slot, outside the reply
  // fold, so a delivery shows even when the replies stay folded.
  assert.equal(deliveries.parent, card, 'deliveries slot is a direct card child, outside the fold');
  assert.match(deliveries.textContent, /Rewrote the noise paragraph\./);
  assert.ok(!node.textContent.includes('Rewrote the noise paragraph'), 'the outcome list is not buried in the lights node');
  const hrefs = card.byClass('annotation-activity-target-link').map((a) => a.getAttribute('href'));
  assert.ok(hrefs.some((x) => x.includes('v=3') && x.includes('ann=DOC-1%2FANN-1')), 'original version link');
  assert.ok(hrefs.some((x) => x.includes('v=5') && x.includes('section=Results') && !x.includes('ann=')), 'new version link');
  assert.ok(hrefs.some((x) => x.includes('v=5') && x.includes('diff=1&from=3')), 'working Diff link');
  await settle();
  assert.deepEqual(writes, [], 'folded: no auto read, no D3 write');
  // An announcement while still folded is not actual visibility either.
  openThread(card, ann);
  await settle();
  assert.deepEqual(writes, [], 'announced but folded: still no read');
  console.log('folded card: lights, outcomes, version/diff links, no read passed');
}
// ---- expanded + visible: exactly one read POST per reply seq ----------------
{
  const ann = {id: 'ANN-2', address: 'DOC-1/ANN-2', unreadCount: 3, lastAgentReplyId: 9, outcomes: []};
  const {card, fold, writes, toasts, reloads} = mountCard(ann);
  const composer = h('textarea', {class: 'annotation-reply-box'});
  composer.value = 'unsent follow-up';
  card.append(composer);
  const fold2 = card.byClass('annotation-thread')[0];
  fold2.open = true; fold2.setAttribute('open', '');
  openThread(card, ann);
  await settle();
  assert.deepEqual(readWrites(writes), [['annotations/ANN-2/read', {replySeq: 9}, 'POST']]);
  assert.equal(reloads(), 0, 'mark-read settles locally: no reload, no body swap');
  assert.equal(composer.parent, card, 'the composer node survives the read');
  assert.equal(composer.value, 'unsent follow-up', 'unsent input is preserved');
  assert.equal(fold.open, true, 'the thread stays expanded');
  assert.equal(ann.unreadCount, 0, 'the local row now reads as read');
  assert.equal(ann.readSeq, 9);
  assert.deepEqual(toasts.map((x) => x[0]), ['Marked as read']);
  // Re-announcing the same replies posts nothing more, and the button goes.
  fold.open = true;
  openThread(card, ann);
  await settle();
  assert.equal(readWrites(writes).length, 1, 'same seq never re-posts');
  assert.equal(card.byClass('annotation-activity-mark-read')[0].hidden, true);
  console.log('expanded thread marks read once passed');
}

// An expanded reply below the viewport is still unread.
{
  const ann = {id: 'ANN-offscreen', unreadCount: 1, lastAgentReplyId: 17};
  const {card, fold, writes} = mountCard(ann);
  fold.getBoundingClientRect = () => ({top: 100000, bottom: 100100});
  fold.open = true;
  openThread(card, ann);
  await settle();
  assert.deepEqual(writes, []);
}
// ---- already expanded at mount (the annotator announcement may race) -------
{
  const ann = {id: 'ANN-3', address: 'DOC-1/ANN-3', unreadCount: 1, lastAgentReplyId: 4, outcomes: []};
  const {writes} = mountCard(ann, {open: true});
  await settle();
  assert.deepEqual(readWrites(writes), [['annotations/ANN-3/read', {replySeq: 4}, 'POST']]);
  console.log('already-open thread marks read passed');
}

// ---- a hidden page never marks read; returning and re-opening does ---------
{
  const ann = {id: 'ANN-4', address: 'DOC-1/ANN-4', unreadCount: 1, lastAgentReplyId: 5, outcomes: []};
  const {card, writes} = mountCard(ann, {open: true});
  document.hidden = true;
  await settle();
  assert.deepEqual(writes, [], 'hidden tab: the mount-time check does not post');
  openThread(card, ann);
  await settle();
  assert.deepEqual(writes, [], 'hidden tab: an announcement does not post either');
  document.hidden = false;
  openThread(card, ann);
  await settle();
  assert.deepEqual(readWrites(writes), [['annotations/ANN-4/read', {replySeq: 5}, 'POST']]);
  console.log('hidden page defers read progress passed');
}
// ---- explicit mark-read: folded is fine, failure is retryable ---------------
{
  let fail = true;
  const ann = {id: 'ANN-5', address: 'DOC-1/ANN-5', unreadCount: 1, lastAgentReplyId: 6, outcomes: []};
  const writes = [];
  const card = h('section', {class: 'annotation-card', 'data-ann-id': 'ANN-5'},
    h('details', {class: 'annotation-thread'}));
  dom.body.append(card);
  let reloads = 0;
  mountAnnotationActivity({
    ann, card, data: {doc_id: 'DOC-1', versionSeq: 3, project_id: 'mockid'}, adapter: {},
    write: async (...args) => { writes.push(args); if (fail) throw new Error('server down'); },
    reload: async () => { reloads += 1; }, onToast: () => {},
  });
  const btn = card.byClass('annotation-activity-mark-read')[0];
  assert.ok(btn, 'mark-read button offered while folded');
  btn.dispatch('click');
  await settle();
  assert.equal(readWrites(writes).length, 1, 'the click posted once');
  assert.ok(card.byClass('annotation-activity-error')[0].textContent.includes('server down'), 'the refusal is shown on the card');
  assert.equal(btn.getAttribute('disabled'), null, 'the button is usable again');
  fail = false;
  btn.dispatch('click');
  await settle();
  assert.equal(readWrites(writes).length, 2, 'a failed post may be retried');
  btn.dispatch('click');
  await settle();
  assert.equal(readWrites(writes).length, 2, 'a settled seq is not posted again');
  assert.equal(reloads, 0, 'a manual mark-read never reloads either');
  console.log('explicit mark-read, refusal shown and retry passed');
}

// ---- ordinary ask: reading to the latest reply clears the pending chip ----
{
  const ann = {
    id: 'ANN-ASK', address: 'DOC-1/ANN-ASK', ask: true, intent: 'question', status: 'answered',
    unreadCount: 1, lastAgentReplyId: 9, readSeq: 0, outcomes: [{kind: 'answered', note: 'Because.', target: {}}],
  };
  const {card, fold, writes, reloads} = mountCard(ann, {open: true});
  const signalsRow = () => card.byClass('annotation-activity-signals')[0];
  const chipWith = (text) => signalsRow().childNodes.find((c) => String(c.textContent || '').includes(text));
  assert.ok(chipWith('awaiting confirmation'), 'unread: the pending-confirmation chip shows');
  const composer = h('textarea', {class: 'annotation-reply-box'});
  composer.value = 'keep typing';
  card.append(composer);
  openThread(card, ann);
  await settle();
  assert.deepEqual(readWrites(writes), [['annotations/ANN-ASK/read', {replySeq: 9}, 'POST']]);
  assert.equal(reloads(), 0, 'auto read settles locally');
  assert.equal(chipWith('awaiting confirmation').hidden, true, 'the pending chip is gone once read to the latest reply');
  assert.equal(signalsRow().childNodes.find((c) => String(c.textContent || '').includes('1 unread')).hidden, true);
  assert.equal(card.byClass('annotation-activity-mark-read')[0].hidden, true);
  assert.equal(ann.unreadCount, 0);
  assert.equal(ann.readSeq, 9);
  assert.equal(composer.parent, card);
  assert.equal(composer.value, 'keep typing', 'session input survives the local update');
  assert.equal(fold.open, true, 'scroll/fold state is untouched (no body swap)');
  console.log('answered ask clears awaiting-confirmation locally passed');
}
// ---- ...and a refresh (already-read payload) never brings it back ----------
{
  const ann = {
    id: 'ANN-ASK2', ask: true, intent: 'question', status: 'answered',
    unreadCount: 0, lastAgentReplyId: 9, readSeq: 9, outcomes: [{kind: 'answered', note: 'Because.', target: {}}],
  };
  const staleBucket = {review: [{id: 'ANN-ASK2', docId: 'DOC-1'}]};
  const {node, card, reloads} = mountCard(ann, {data: {annotationActivity: staleBucket}});
  assert.ok(node, 'the delivery outcome still renders');
  assert.ok(!/awaiting confirmation/.test(node.textContent), 'no pending chip even from a stale bucket');
  assert.equal(card.byClass('annotation-activity-mark-read').length, 0);
  assert.equal(reloads(), 0);
  console.log('read ask stays read on refresh passed');
}
// ---- non-ask deliveries and explicit needs_review keep their chip ----------
{
  const revision = {
    id: 'ANN-REV', ask: false, intent: 'revision', status: 'answered',
    unreadCount: 1, lastAgentReplyId: 9, readSeq: 0,
    outcomes: [{kind: 'revised', note: 'Rewrote.', target: {docId: 'DOC-1', versionSeq: 5}}],
  };
  const rev = mountCard(revision, {open: true});
  openThread(rev.card, revision);
  await settle();
  assert.equal(rev.reloads(), 0);
  const revChip = rev.card.byClass('annotation-activity-signals')[0].childNodes.find((c) => String(c.textContent || '').includes('awaiting confirmation'));
  assert.equal(revChip.hidden, false, 'a revision still awaits confirmation after it is read');
  const blocked = {
    id: 'ANN-BLOCKED', ask: true, intent: 'question', status: 'open',
    unreadCount: 1, lastAgentReplyId: 9, readSeq: 0,
    outcomes: [{kind: 'needs_review', note: 'cannot run', target: {}}],
  };
  const blk = mountCard(blocked, {open: true, data: {annotationActivity: {review: [{id: 'ANN-BLOCKED', docId: 'DOC-1'}]}}});
  openThread(blk.card, blocked);
  await settle();
  assert.equal(blk.reloads(), 0);
  const blkChip = blk.card.byClass('annotation-activity-signals')[0].childNodes.find((c) => String(c.textContent || '').includes('Awaiting confirmation'));
  assert.ok(blkChip && blkChip.hidden === false, 'an explicit needs_review still shows after the read');
  console.log('revision and needs_review chips survive a read passed');
}
// ---- a concurrent new reply is not swallowed by the read response ----------
{
  let posts = 0;
  const ann = {
    id: 'ANN-CONC', ask: true, intent: 'question', status: 'answered',
    unreadCount: 1, lastAgentReplyId: 9, readSeq: 0, outcomes: [{kind: 'answered', note: 'First.', target: {}}],
  };
  const writes = [];
  let reloads = 0;
  const card = h('section', {class: 'annotation-card', 'data-ann-id': 'ANN-CONC'},
    h('details', {class: 'annotation-thread'}));
  dom.body.append(card);
  mountAnnotationActivity({
    ann, card, data: {doc_id: 'DOC-1', versionSeq: 3, project_id: 'mockid'}, adapter: {},
    write: async (...args) => {
      writes.push(args);
      posts += 1;
      return posts === 1
        ? {data: {replySeq: 9, readSeq: 9, unreadCount: 1, lastAgentReplyId: 10}}
        : {data: {replySeq: 10, readSeq: 10, unreadCount: 0, lastAgentReplyId: 10}};
    },
    reload: async () => { reloads += 1; }, onToast: () => {},
  });
  const btn = card.byClass('annotation-activity-mark-read')[0];
  btn.dispatch('click');
  await settle();
  assert.equal(reloads, 0);
  assert.equal(ann.unreadCount, 1, 'the newer reply stays unread locally');
  assert.equal(ann.lastAgentReplyId, 10);
  assert.equal(btn.hidden, false, 'the mark-read button stays for the newer reply');
  assert.equal(btn.getAttribute('disabled'), null);
  const signalsRow = card.byClass('annotation-activity-signals')[0];
  const unreadChip = signalsRow.childNodes.find((c) => String(c.textContent || '').includes('1 unread'));
  assert.ok(unreadChip && unreadChip.hidden === false, 'the unread hint remains visible');
  // The newer reply was never shown expanded, so re-announcing the thread
  // must not auto-mark it; only the explicit click may.
  openThread(card, ann);
  await settle();
  card.byClass('annotation-thread')[0].open = true;
  openThread(card, ann);
  await settle();
  assert.equal(readWrites(writes).length, 1, 'no auto read of the unseen concurrent reply');
  btn.dispatch('click');
  await settle();
  assert.deepEqual(readWrites(writes).at(-1), ['annotations/ANN-CONC/read', {replySeq: 10}, 'POST']);
  assert.equal(ann.unreadCount, 0);
  assert.equal(btn.hidden, true);
  console.log('concurrent reply preserved, explicit read only passed');
}

// ---- nothing unread: no button, no post; a quiet card mounts nothing -------
{
  const ann = {id: 'ANN-6', address: 'DOC-1/ANN-6', unreadCount: 0, lastAgentReplyId: null, outcomes: []};
  const quiet = mountCard(ann, {open: true});
  assert.equal(quiet.node, null, 'no signals, no container');
  const ann2 = {id: 'ANN-7', address: 'DOC-1/ANN-7', unreadCount: 2, lastAgentReplyId: null, outcomes: []};
  const noCursor = mountCard(ann2, {open: true});
  assert.ok(noCursor.node, 'the unread count still shows');
  assert.equal(noCursor.card.byClass('annotation-activity-mark-read').length, 0, 'no cursor, no mark-read');
  await settle();
  assert.deepEqual(noCursor.writes, []);
  console.log('no cursor / no signals passed');
}
// ---- outcomes without a version target fall back to words and records ------
{
  const ann = {
    id: 'ANN-8', address: 'DOC-1/ANN-8', intent: 'research', awaiting: 'agent', status: 'open',
    outcomes: [
      {seq: 1, kind: 'researched', note: 'Report written.', target: {recordId: 'REC-1'}},
      {seq: 2, kind: 'linked', note: 'Plan updated.', target: {planId: 'PLAN-9'}},
      {seq: 3, kind: 'needs_review', note: '', target: null},
      {seq: 4, kind: 'mystery', note: 'Odd kind.', target: {section: 'Intro'}},
    ],
  };
  const {node, card: card8} = mountCard(ann);
  assert.ok(node);
  assert.match(node.textContent, /Waiting for the agent/);
  assert.match(card8.textContent, /Research delivered/, 'the researched outcome shows in the deliveries');
  assert.ok(!node.textContent.includes('Research delivered'), 'no duplicate researched chip beside the outcome list');
  assert.match(card8.textContent, /mystery/, 'an unknown kind is shown raw, not crashed on');
  const hrefs = card8.byTag('a').map((a) => a.getAttribute('href'));
  assert.ok(hrefs.some((x) => x === '#/p/mockid/m/REC-1'));
  assert.ok(hrefs.some((x) => x === '#/p/mockid/plan/PLAN-9'));
  assert.ok(hrefs.every((x) => x && !x.includes('undefined')), 'no broken hrefs');
  assert.match(card8.textContent, /§ Intro/);
  console.log('outcome target fallbacks passed');
}

// ---- status de-duplication: fold title / waiting line already say it -----
{
  const ann = {id: 'ANN-REPLY', status: 'answered', replies: [
    {author_type: 'agent', body: 'First line.\nMore detail.'},
  ], outcomes: [{kind: 'answered', note: 'First line.', target: {}}]};
  assert.equal(mountCard(ann).deliveries.textContent, '', 'the reply already contains the delivery summary');
  assert.match(mountCard({...ann, replies: []}).deliveries.textContent, /First line/);
  assert.match(mountCard({...ann, outcomes: [{...ann.outcomes[0], target: {planId: 'PLAN-5'}}]}).deliveries.textContent, /PLAN-5/);
}
{
  const ann = {id: 'ANN-DUP', address: 'DOC-1/ANN-DUP', unreadCount: 2, lastAgentReplyId: 21};
  const dup = mountCard(ann, {summaryUnread: true});
  assert.ok(dup.node, 'mark-read still mounts');
  assert.ok(dup.card.byClass('annotation-activity-mark-read')[0], 'the mark-read action stays');
  assert.ok(!/2 unread/.test(dup.node.textContent), 'no second unread chip beside the fold title');
  dup.card.byClass('annotation-activity-mark-read')[0].dispatch('click');
  await settle();
  assert.equal(dup.card.byClass('annotation-thread-unread').length, 0, 'read clears the fold count even before the page swaps');
  const waitingAnn = {id: 'ANN-DUP2', awaiting: 'agent', status: 'open'};
  const waiting = mountCard(waitingAnn, {askWaiting: true});
  assert.ok(waiting.node);
  assert.ok(!waiting.node.textContent.includes('Waiting for the agent'), 'no awaiting chip beside the ask waiting line');
  assert.match(waiting.card.textContent, /Waiting for the agent: ask it in the terminal/, 'the single waiting line stays');
  console.log('activity status de-duplication passed');
}
// ---- mounting twice is one container and one read ----------------------------
{
  const ann = {id: 'ANN-9', address: 'DOC-1/ANN-9', unreadCount: 1, lastAgentReplyId: 11, outcomes: []};
  const first = mountCard(ann, {open: true});
  const again = mountAnnotationActivity(first.ctx);
  assert.equal(again, first.node);
  assert.equal(first.card.byClass('annotation-activity').length, 1);
  await settle();
  assert.equal(readWrites(first.writes).length, 1);
  console.log('double mount is a no-op passed');
}
// ---- the cockpit panel: lights filter, rows link out explicitly ------------
{
  assert.equal(annotationActivityPanel({project: 'mockid', activity: undefined}), null, 'absent payload: no panel');
  const a = item();
  const b = item({id: 'ANN-2', address: 'DOC-2/ANN-2', label: 'ANN-2', docId: 'DOC-2', versionSeq: 7, title: '', preview: 'second', unreadCount: 0});
  const panel = annotationActivityPanel({
    project: 'mockid',
    activity: {unread: [a], awaiting: [], review: [a], researched: [b]},
  });
  assert.ok(panel);
  dom.body.append(panel);
  const cells = panel.byClass('act-tab');
  const toneOf = (key) => cells.find((c) => c.getAttribute('data-key') === key).getAttribute('data-tone');
  const countOf = (key) => cells.find((c) => c.getAttribute('data-key') === key).byClass('act-tab-count')[0].textContent;
  assert.equal(toneOf('unread'), 'warn');
  assert.equal(toneOf('awaiting'), 'off', 'zero is dark');
  assert.equal(toneOf('review'), 'warn');
  assert.equal(toneOf('researched'), 'ok');
  assert.deepEqual(['unread', 'awaiting', 'review', 'researched'].map(countOf), ['1', '0', '1', '1'], 'buckets overlap; never summed');
  const rows = () => panel.byClass('annotation-activity-item');
  assert.deepEqual(rows().map((r) => r.getAttribute('data-ann-id')), ['ANN-1'], 'defaults to the first lit bucket');
  const clickCell = (key) => cells.find((c) => c.getAttribute('data-key') === key).dispatch('click');
  clickCell('review');
  assert.deepEqual(rows().map((r) => r.getAttribute('data-ann-id')), ['ANN-1'], 'the overlapping thread is listed under review too');
  const reviewCell = cells.find((c) => c.getAttribute('data-key') === 'review');
  assert.equal(reviewCell.getAttribute('aria-pressed'), 'true');
  assert.match(reviewCell.getAttribute('class'), /is-active/);
  clickCell('researched');
  assert.deepEqual(rows().map((r) => r.getAttribute('data-ann-id')), ['ANN-2']);
  const link = panel.byClass('annotation-activity-item-link')[0];
  assert.equal(link.getAttribute('href'), '#/p/mockid/methodology/doc/DOC-2?v=7&ann=DOC-2%2FANN-2');
  assert.match(link.textContent, /DOC-2\/ANN-2/, 'the address is explicit');
  clickCell('awaiting');
  assert.equal(rows().length, 0);
  assert.match(panel.textContent, /Nothing here right now\./);
  // Sidebar scoping: another document's threads are not this doc's cockpit.
  assert.equal(annotationActivityPanel({project: 'mockid', activity: {unread: [b]}, docId: 'DOC-1', hideWhenEmpty: true}), null);
  assert.ok(annotationActivityPanel({project: 'mockid', activity: {unread: [b]}, hideWhenEmpty: false}));
  console.log('cockpit panel passed');
}
// ---- host wiring: the doc page passes D1 activity through ------------------
{
  const {AnnotatableDocPage} = await import('/research/doc-page.js');
  const page = new AnnotatableDocPage({project: 'mockid'});
  const activity = {unread: [item()]};
  assert.deepEqual(page.annotatorData({annotation: {doc_id: 'DOC-1', annotationActivity: activity}}).annotationActivity, activity);
  assert.deepEqual(page.annotatorData({annotation: {doc_id: 'DOC-1'}, annotationActivity: activity}).annotationActivity, activity, 'env-level fallback');
  assert.equal(page.annotatorData({annotation: {doc_id: 'DOC-1'}}).annotationActivity, null);
  console.log('doc-page annotationActivity passthrough passed');
}

// ---- i18n: every D2 label exists in en, zh and mixed -------------------------
{
  const keys = [
    'ann.activity.aria', 'ann.activity.unread', 'ann.activity.awaiting', 'ann.activity.review',
    'ann.activity.researched', 'ann.activity.filterEmpty', 'ann.activity.markRead',
    'ann.activity.readToast', 'ann.activity.delivered', 'ann.activity.outcomesHeading',
    'ann.activity.originalVersion', 'ann.activity.newVersion', 'ann.activity.diffLink',
  ];
  for (const lang of ['en', 'zh', 'mixed']) {
    for (const key of keys) {
      const value = t(key, {version: 3, from: 2, to: 3, address: 'DOC-1/ANN-1', id: 'X', section: 'S'}, {lang});
      assert.ok(value && value !== key && !value.includes('{'), `${lang} ${key}: ${value}`);
    }
  }
  assert.equal(t('ann.activity.unread', {}, {lang: 'en'}), 'Unread replies');
  assert.equal(t('ann.activity.unread', {}, {lang: 'zh'}), '未读回复');
  assert.equal(t('ann.activity.review', {}, {lang: 'mixed'}), 'Awaiting confirmation · 待确认');
  assert.equal(t('ann.activity.review', {}, {lang: 'en'}), 'Awaiting confirmation', 'en pending-confirmation wording is neutral');
  assert.equal(t('ann.activity.review', {}, {lang: 'zh'}), '待确认', 'zh pending-confirmation wording is neutral');
  assert.equal(t('ann.activity.delivered', {}, {lang: 'en'}), 'Delivered · awaiting confirmation');
  assert.equal(t('ann.activity.outcome.needs_review', {}, {lang: 'zh'}), '待确认');
  assert.equal(t('ann.activity.unreadCount', {count: 2}, {lang: 'zh'}), '2 条未读');
  for (const kind of ['ack', 'answered', 'revised', 'researched', 'needs_review', 'linked']) {
    assert.equal(t(`ann.activity.outcome.${kind}`, {}, {lang: 'zh'}) !== `ann.activity.outcome.${kind}`, true, kind);
  }
  setLang('zh');
  assert.equal(t('ann.activity.markRead'), '标记已读');
  setLang('mixed');
  console.log('ann.activity catalogs passed');
}

await settle(16);
assert.deepEqual(rejections.map(String), [], 'no unhandled rejection (missing D3 stays silent)');
console.log('ok');
