// Annotation workflow v2, phase D (docs/design/annotation-workflow-v2.md §D):
// the per-thread activity lights on an annotation card, their delivery
// outcomes and target links, the reader's own read progress, and the
// cross-document cockpit panel on the current topic page.
//
// Contracts this module is built against:
//   - `annotator.js` lazily imports this module and calls
//     `mountAnnotationActivity({ann, card, data, adapter, write, reload,
//     onToast})` once per published card (outside the folded thread body),
//     and dispatches an `annotation-thread-open` event on the card whenever
//     the reader expands the thread. A missing module (an older static
//     export) is swallowed by the annotator, so nothing here may assume it
//     is the only thing rendering the card.
//   - `ann.unreadCount` counts unread agent replies, `ann.lastAgentReplyId`
//     is the newest of them (the read-progress cursor), and `ann.outcomes`
//     is the per-delivery history
//     [{seq, kind, note, target:{docId, versionSeq, section?, recordId?,
//     planId?}, actor, createdAt}]. All three may be absent on older
//     payloads: every signal below degrades to "nothing to say".
//   - D1 supplies `data.annotationActivity` =
//     {unread:[], awaiting:[], review:[], researched:[]}, each an array of
//     {id, address, label, docId, versionSeq, title, preview, unreadCount}.
//     The cockpit panel (`annotationActivityPanel`) consumes exactly that
//     shape and renders nothing when it is absent.
//
// Read progress is the reader's own cursor, independent of the agent inbox:
// it advances ONLY when the reader actually saw the replies (the thread is
// expanded in a visible page) or clicks "Mark as read". Folding, background
// refreshes, focus/scroll loss and new replies arriving never move it, and
// nothing here wakes an agent or reloads content on its own: a successful
// read settles this card in place (counts/chips/buttons), preserving
// scroll, focus and unsent input, while the write's own project-cache
// invalidation leaves the topic page to re-read fresh buckets on return.
//
// D3 (`./annotation-links.js`, `mountAnnotationLinks(ctx)`) owns the
// DSN/plan/research/revise controls; this module only hands it the same
// context object and tolerates its absence.
import { h, chip, clear, documentHref, emptyBox, led, panel, route } from '/research/ui.js';
import { t, bind, getLang, has, formatError } from '/research/i18n-research.js';
import { mathNodes } from '/research/math.js';

const L = (key, params) => t(key, params);
function locSpan(key, params, props) {
  const s = h('span', props || null, L(key, typeof params === 'function' ? params() : params));
  bind(s, 'text', () => L(key, typeof params === 'function' ? params() : params));
  return s;
}
function locChip(key, params, tone) {
  const c = chip(L(key, typeof params === 'function' ? params() : params), tone);
  if (c) bind(c, 'text', () => L(key, typeof params === 'function' ? params() : params));
  return c;
}
function byClassAll(root, name) {
  try {
    if (typeof root?.querySelectorAll === 'function') {
      const found = [...root.querySelectorAll(`.${name}`)];
      if (found.length || typeof root.byClass !== 'function') return found;
    }
  } catch { /* fall through to the shim walker */ }
  return typeof root?.byClass === 'function' ? root.byClass(name) : [];
}
function insertBeforeNode(parent, node, ref) {
  if (!parent || !node) return;
  if (ref && typeof parent.insertBefore === 'function') { parent.insertBefore(node, ref); return; }
  if (typeof parent.insertBefore === 'function') { parent.appendChild?.(node); return; }
  if (ref && parent.childNodes) {
    const i = parent.childNodes.indexOf(ref);
    if (i >= 0) {
      if (node.parent) node.parent.removeChild(node);
      parent.childNodes.splice(i, 0, node);
      node.parent = parent;
      return;
    }
  }
  parent.append?.(node);
}
function setHidden(el, hide) {
  if (!el) return;
  el.hidden = Boolean(hide);
  if (hide) el.setAttribute?.('hidden', '');
  else el.removeAttribute?.('hidden');
}

// ---- buckets and lifecycle signals ----------------------------------------

export const ACTIVITY_BUCKETS = ['unread', 'awaiting', 'review', 'researched'];
// Cockpit tones (design §D): amber = waiting for the user, blue = advisory
// (waiting for the agent), green = done; a zero count is dark (`off`).
export const ACTIVITY_TONES = { unread: 'warn', awaiting: 'info', review: 'warn', researched: 'ok' };
const BUCKET_LABEL_KEYS = {
  unread: 'ann.activity.unread',
  awaiting: 'ann.activity.awaiting',
  review: 'ann.activity.review',
  researched: 'ann.activity.researched',
};
// Which outcome kinds fulfil which intent (annotation_outcomes.FULFILLING).
const FULFILLING = {
  comment: ['ack', 'answered', 'linked'],
  question: ['answered'],
  revision: ['revised'],
  research: ['researched'],
};
const OUTCOME_KINDS = ['ack', 'answered', 'revised', 'researched', 'needs_review', 'linked'];

const num = (v) => (typeof v === 'number' && Number.isFinite(v) ? v : null);
function intentOfAnn(ann) {
  if (FULFILLING[ann?.intent]) return ann.intent;
  if (ann?.ask || ann?.kind === 'agent_question') return 'question';
  if (ann?.category === 'revise') return 'revision';
  return 'comment';
}
function outcomesOf(ann) {
  return Array.isArray(ann?.outcomes) ? ann.outcomes.filter((o) => o && typeof o === 'object') : [];
}
// An ordinary Ask Now thread: the user's own immediately-published
// question (`ask` set, question intent). An agent's question
// (`kind: 'agent_question'`, no `ask` flag) and every other intent are
// not Ask Now threads and keep their existing signals.
function isOrdinaryAskNow(ann) {
  return Boolean(ann?.ask) && intentOfAnn(ann) === 'question';
}
function lastAgentReplyIdOf(ann) {
  const direct = num(ann?.lastAgentReplyId ?? ann?.last_agent_reply_id);
  if (direct !== null) return direct;
  let last = null;
  for (const reply of Array.isArray(ann?.replies) ? ann.replies : []) {
    const id = num(reply?.reply_id ?? reply?.replyId);
    if (reply?.author_type === 'agent' && id !== null) last = Math.max(last ?? id, id);
  }
  return last;
}
// True when an ordinary Ask Now thread is `answered` and the reader has
// seen its latest agent reply, so no confirmation is pending any more.
// Requires positive read evidence (an explicit unread count of zero, or
// a read cursor at/above the latest agent reply): payloads that carry
// neither (older shapes, the offline demo) keep the old signal. An
// explicit latest `needs_review` outcome always still shows.
function askReadSuppressed(ann) {
  if (!isOrdinaryAskNow(ann) || ann?.status !== 'answered') return false;
  if (outcomesOf(ann).at(-1)?.kind === 'needs_review') return false;
  const last = lastAgentReplyIdOf(ann);
  if (last === null) return false;
  const readSeq = num(ann?.readSeq ?? ann?.read_seq);
  if (readSeq !== null) return readSeq >= last;
  const unread = num(ann?.unreadCount ?? ann?.unread_count);
  return unread !== null && unread <= 0;
}
// What a card has to say, derived only from the fields its payload carries.
// The buckets may overlap (a thread can be unread AND researched); signals
// are never summed into a total anywhere.
export function activitySignals(ann) {
  const unread = Math.max(0, Math.floor(num(ann?.unreadCount) ?? 0));
  const outcomes = outcomesOf(ann);
  const fulfilling = FULFILLING[intentOfAnn(ann)] || [];
  const suppressed = askReadSuppressed(ann);
  const review = !suppressed && ann?.status === 'answered' && outcomes.some((o) => fulfilling.includes(o.kind));
  return {
    unread,
    awaiting: !suppressed && !review && ann?.awaiting === 'agent',
    review,
    researched: outcomes.some((o) => o.kind === 'researched'),
  };
}

// ---- the D1 aggregate -------------------------------------------------------

export function activityItemKey(item) {
  if (!item || typeof item !== 'object') return null;
  const address = item.address || item.label || null;
  const id = item.id || null;
  if (!address && !id) return null;
  const docId = item.docId ?? item.doc_id ?? null;
  return address || (docId ? `${docId}/${id}` : String(id));
}
function normalizeItem(item) {
  if (!item || typeof item !== 'object') return null;
  const key = activityItemKey(item);
  if (!key) return null;
  return {
    id: item.id ?? null,
    address: item.address || item.label || null,
    label: item.label || item.address || item.id || null,
    docId: item.docId ?? item.doc_id ?? null,
    versionSeq: num(item.versionSeq ?? item.version_seq),
    title: item.title || '',
    preview: item.preview || '',
    unreadCount: Math.max(0, Math.floor(num(item.unreadCount) ?? 0)),
  };
}
// `source` is D1's `annotationActivity` (or null when a payload predates
// it). Returns null for an absent/non-object source so callers can tell
// "no data" from "data, all zero". Each bucket is deduplicated by thread
// (address/id); overlap across buckets is kept. `docId` scopes the result
// to one document (the doc-page sidebar).
export function normalizeAnnotationActivity(source, { docId = null } = {}) {
  if (!source || typeof source !== 'object' || Array.isArray(source)) return null;
  const buckets = {};
  for (const key of ACTIVITY_BUCKETS) {
    const seen = new Set();
    const rows = [];
    for (const raw of Array.isArray(source[key]) ? source[key] : []) {
      const item = normalizeItem(raw);
      if (!item) continue;
      if (docId && item.docId && String(item.docId) !== String(docId)) continue;
      if (docId && !item.docId) continue;
      const k = activityItemKey(item);
      if (seen.has(k)) continue;
      seen.add(k);
      rows.push(item);
    }
    buckets[key] = rows;
  }
  return buckets;
}

// ---- links ------------------------------------------------------------------
// Every link is explicit: it carries the document, the version the thread
// belongs to (`?v=`) and the annotation itself (`?ann=`), so it lands on the
// correct version and thread instead of the document's current head. The
// diff variant adds `?diff=1`, which the doc page opens as a version Diff
// (shown version as `to`, its predecessor as `from`).

function withDiff(href) {
  return `${href}${href.includes('?') ? '&' : '?'}diff=1`;
}
export function versionHref(project, { docId, versionSeq = null, ann = null, section = null, diff = false } = {}) {
  if (!project || !docId) return null;
  const href = documentHref(project, { docId }, { version: versionSeq ?? undefined, ann: ann ?? undefined });
  const base = section ? `${href}${href.includes('?') ? '&' : '?'}section=${encodeURIComponent(section)}` : href;
  return diff ? withDiff(base) : base;
}
export function annotationSourceLinks(project, sources) {
  if (!sources?.length) return null;
  return h('div', {class: 'chips annotation-sources'}, sources.map(item =>
    h('a', {class: 'chip num', href: activityHref(project, item)}, item.address + ' · v' + item.versionSeq)));
}
export function activityHref(project, item, { diff = false } = {}) {
  if (!item) return null;
  return versionHref(project, {
    docId: item.docId ?? item.doc_id,
    versionSeq: item.versionSeq ?? item.version_seq ?? null,
    ann: item.address || item.label || item.id || null,
    diff,
  });
}
function annRefOf(ann, data) {
  return ann?.address || ann?.label || ann?.id || data?.address || null;
}
function annVersionOf(ann, data) {
  return ann?.versionSeq ?? ann?.version_seq ?? data?.versionSeq ?? data?.version_seq ?? null;
}
function outcomeLabel(kind) {
  const key = `ann.activity.outcome.${kind}`;
  return kind && OUTCOME_KINDS.includes(kind) && has(key) ? L(key) : String(kind ?? '');
}
function boundOutcomeLabel(kind) {
  const key = `ann.activity.outcome.${kind}`;
  const span = h('span', { class: 'annotation-activity-outcome-kind' }, outcomeLabel(kind));
  if (OUTCOME_KINDS.includes(kind) && has(key)) bind(span, 'text', () => L(key));
  return span;
}
// One delivery outcome: its kind, note, actor/time, and its targets as
// explicit links with safe fallbacks. A target version links to that
// version and to its Diff; a target without a version falls back to plain
// words (record/plan links when those ids are present) — never a guessed
// or `undefined` href.
function outcomeView(project, ann, data, outcome) {
  const target = outcome?.target && typeof outcome.target === 'object' ? outcome.target : {};
  const annRef = annRefOf(ann, data);
  const original = annVersionOf(ann, data);
  const targetDoc = target.docId ?? target.doc_id ?? ann?.docId ?? ann?.doc_id ?? data?.doc_id ?? data?.docId ?? null;
  const targetVersion = num(target.versionSeq ?? target.version_seq);
  const links = [];
  if (target.requestAddress && targetDoc) {
    const href = versionHref(project, {docId: targetDoc, versionSeq: targetVersion, ann: target.requestAddress});
    if (href) links.push(h('a', {class: 'chip annotation-activity-target-link', href}, target.requestAddress));
  } else if (targetVersion !== null && targetDoc) {
    const versionLink = (key, params, href) => {
      const a = h('a', { class: 'chip annotation-activity-target-link', href }, L(key, params));
      bind(a, 'text', () => L(key, params));
      return a;
    };
    const originalDoc = ann?.docId ?? ann?.doc_id ?? data?.doc_id ?? data?.docId ?? targetDoc;
    if (original !== null && String(original) !== String(targetVersion)) {
      const href = versionHref(project, { docId: originalDoc, versionSeq: original, ann: annRef });
      if (href) links.push(versionLink('ann.activity.originalVersion', { version: original }, href));
    }
    const newHref = versionHref(project, { docId: targetDoc, versionSeq: targetVersion, section: target.section || null });
    if (newHref) links.push(versionLink('ann.activity.newVersion', { version: targetVersion }, newHref));
    if (originalDoc === targetDoc && original > 0 && original < targetVersion) {
      const href = versionHref(project, { docId: targetDoc, versionSeq: targetVersion, diff: true });
      if (href) links.push(versionLink('ann.activity.diffLink', { from: original, to: targetVersion }, href + '&from=' + original));
    }
  }
  if (target.recordId) {
    const label = h('span', null, L('ann.activity.recordTarget', { id: target.recordId }));
    bind(label, 'text', () => L('ann.activity.recordTarget', { id: target.recordId }));
    links.push(project ? h('a', { class: 'chip annotation-activity-target-link', href: route.methodologyRecord(project, target.recordId) }, label) : label);
  }
  if (target.planId) {
    const label = h('span', null, L('ann.activity.planTarget', { id: target.planId }));
    bind(label, 'text', () => L('ann.activity.planTarget', { id: target.planId }));
    links.push(project ? h('a', { class: 'chip annotation-activity-target-link', href: route.plan(project, target.planId) }, label) : label);
  }
  if (target.section && targetVersion === null) {
    const label = h('span', { class: 'muted small' }, L('ann.activity.sectionTarget', { section: target.section }));
    bind(label, 'text', () => L('ann.activity.sectionTarget', { section: target.section }));
    links.push(label);
  }
  const meta = [outcome?.actor, outcome?.createdAt ? String(outcome.createdAt).slice(0, 16).replace('T', ' ') : null].filter(Boolean).join(' · ');
  return h('li', { class: 'annotation-activity-outcome', 'data-kind': outcome?.kind || '', 'data-seq': outcome?.seq ?? null },
    boundOutcomeLabel(outcome?.kind),
    outcome?.note ? h('span', { class: 'annotation-activity-outcome-note' }, String(outcome.note).replace(/^expnote-annotation-link:[^\n]+\n([^\n]+)[\s\S]*$/, '$1')) : null,
    meta ? h('span', { class: 'muted small annotation-activity-outcome-meta' }, meta) : null,
    links.length ? h('span', { class: 'chips annotation-activity-outcome-links' }, links) : null,
  );
}

// ---- the card ---------------------------------------------------------------

function threadIsOpen(card) {
  const fold = byClassAll(card, 'annotation-thread')[0];
  if (!fold) return false;
  return fold.open === true || (typeof fold.hasAttribute === 'function' && fold.hasAttribute('open'));
}
function pageVisible() {
  try {
    const doc = globalThis.document;
    if (!doc) return true;
    if (doc.hidden === true || doc.visibilityState === 'hidden') return false;
    if (typeof doc.hasFocus === 'function' && doc.hasFocus() === false) return false;
  } catch { /* headless: assume the reader is present */ }
  return true;
}
function cardConnected(card) {
  return card?.isConnected !== false;
}
function scheduleVisibilityCheck(run) {
  // requestAnimationFrame only fires while the tab is actually painted, so
  // a thread expanded in a background tab cannot pass it by accident.
  if (typeof globalThis.requestAnimationFrame === 'function') globalThis.requestAnimationFrame(run);
  else setTimeout(run, 0);
}

// Mount one thread's activity lights + outcomes on its card. Returns the
// mounted node, or null when the card has nothing to say (and no read
// progress to advance). Mounting twice on the same card is a no-op.
export function mountAnnotationActivity(ctx) {
  // Deliberately no `reload`: a successful read settles locally on this
  // card only (see markRead below), so scroll, focus, the composer
  // session and unsent input all survive. The write itself still
  // invalidates the project's cached data upstream, so the topic page
  // -- a different page entirely -- reads the latest buckets on return.
  const { ann, card, data, write, onToast } = ctx || {};
  if (!ann || !card || typeof write !== 'function') return null;
  if (byClassAll(card, 'annotation-activity').length) return byClassAll(card, 'annotation-activity')[0];

  if (ann.category === 'note' || ann.archived) return null;
  // An Overview or Runs document thread (`documentOnly`) belongs to no round and
  // plans nothing: only its own unread chip and "Mark as read" are mounted.
  const documentOnly = ctx.documentOnly === true;
  // Even a quiet thread can become a research task.
  if (!documentOnly) {
    import('/research/annotation-links.js').then(mod => {
      if (!ctx.signal?.aborted) mod.mountAnnotationLinks(ctx);
    }).catch(() => {});
  }
  const signals = activitySignals(ann);
  if (documentOnly) { signals.awaiting = false; signals.review = false; signals.researched = false; }
  // The server knows which evidence predates a follow-up. Keep the full
  // history below, but take current state from the same buckets as the panel.
  for (const key of documentOnly ? [] : ['awaiting', 'review', 'researched']) {
    const items = data?.annotationActivity?.[key];
    if (Array.isArray(items)) signals[key] = items.some(item => item.id === ann.id);
  }
  // A read-to-latest answered ask never resurrects its pending chip,
  // even when a stale/cached bucket still lists it in `review`.
  if (askReadSuppressed(ann)) { signals.review = false; signals.awaiting = false; }
  // A plain answer's outcome copies the first nonblank reply line.
  // Keep standalone deliveries and anything carrying evidence links.
  const replyLines = new Set((ann.replies || []).filter(r => r.author_type === 'agent')
    .map(r => r.body?.trim().split(/\r?\n/, 1)[0].trim()).filter(Boolean));
  const outcomes = documentOnly ? [] : outcomesOf(ann).filter(o => o.kind !== 'answered'
    || Object.keys(o.target || {}).length || !replyLines.has(o.note));
  const lastAgentReplyId = ann.lastAgentReplyId ?? ann.last_agent_reply_id ?? null;
  // `seenSeq` is the newest agent reply this card arrived with -- the
  // only seq an automatic (visibility) read may ever post. `cursorSeq`
  // may move past it when the server reports a concurrent newer reply;
  // only the explicit button may then advance through that newer seq.
  // A thread an agent opened and nobody answered has no reply to read
  // through: its first message is the unread one, marked with seq 0.
  const openingOnly = ann.author_type === 'agent' && (lastAgentReplyId === null || lastAgentReplyId === undefined);
  const seenSeq = openingOnly ? 0 : lastAgentReplyId;
  let cursorSeq = seenSeq;
  const canMarkRead = signals.unread > 0 && seenSeq !== null && seenSeq !== undefined;
  if (!signals.unread && !signals.awaiting && !signals.review && !signals.researched && !outcomes.length) return null;

  const project = data?.project_id || data?.project || ctx?.project || null;
  const node = h('div', {
    class: 'annotation-activity',
    'data-ann-id': ann.id || null,
    'data-unread': signals.unread ? String(signals.unread) : null,
  });
  bind(node, 'aria-label', () => L('ann.activity.aria'));

  // Status de-duplication: the annotator's fold title already shows the
  // unread count and an ask card already shows its waiting line, so the
  // lights do not repeat either. The researched chip likewise yields to
  // the outcome list below when there is one to show.
  const foldEl = byClassAll(card, 'annotation-thread')[0];
  const foldSaysUnread = signals.unread > 0
    && byClassAll(card, 'annotation-thread-summary').length > 0
    && Number(foldEl?.getAttribute?.('data-unread')) > 0;
  const waitingSaysAwaiting = signals.awaiting && byClassAll(card, 'annotation-ask-waiting').length > 0;
  const chipsRow = h('div', { class: 'chips annotation-activity-signals' });
  const unreadChip = signals.unread && !foldSaysUnread ? locChip('ann.activity.unreadCount', () => ({ count: ann.unreadCount ?? signals.unread }), 'warn') : null;
  const markReadBtn = canMarkRead
    ? bind(h('button', { type: 'button', class: 'btn small ghost annotation-activity-mark-read' },
        L('ann.activity.markRead')), 'text', () => L('ann.activity.markRead'))
    : null;
  if (unreadChip) chipsRow.append(unreadChip);
  if (markReadBtn) chipsRow.append(markReadBtn);
  if (signals.awaiting && !waitingSaysAwaiting) chipsRow.append(locChip('ann.activity.awaiting', null, 'info'));
  const reviewChip = signals.review ? locChip(ann.status === 'answered' ? 'ann.activity.delivered' : 'ann.activity.review', null, 'warn') : null;
  if (reviewChip) chipsRow.append(reviewChip);
  if (signals.researched && !outcomes.length) chipsRow.append(locChip('ann.activity.outcome.researched', null, 'ok'));
  node.append(chipsRow);

  if (outcomes.length) {
    const list = h('ul', { class: 'annotation-activity-outcomes' },
      outcomes.map((o) => outcomeView(project, ann, data, o)));
    const heading = bind(h('h4', { class: 'annotation-activity-outcomes-heading' }), 'text', () => L('ann.activity.outcomesHeading'));
    // Ask cards fold the whole segment, deliveries included. Ordinary
    // cards keep deliveries in the annotator's slot outside the reply
    // fold, so a delivery (even with zero replies) is visible at once;
    // a bare card without the slot falls back to the lights node.
    const slot = card.querySelector?.('.annotation-deliveries') || byClassAll(card, 'annotation-deliveries')[0] || null;
    const isAsk = byClassAll(card, 'annotation-ask-thread').length > 0;
    if (!isAsk && slot) slot.append(heading, list);
    else (card.querySelector?.('.annotation-thread-body') || node).append(heading, list);
  }
  const errorLine = h('p', { class: 'annotation-activity-error small', role: 'alert', hidden: true });
  node.append(errorLine);

  // Read progress: one POST per newest-reply seq, only from an actual
  // sighting (expanded + visible page) or the explicit button. A second
  // expansion, a retry click or a late announcement never re-posts the
  // same seq; a failed post may be retried.
  let postedSeq = null;
  let posting = false;
  const sayError = (error) => {
    let message = '';
    try { message = formatError(error).message || error?.message || String(error); } catch { message = error?.message || String(error); }
    errorLine.textContent = message;
    setHidden(errorLine, false);
    if (typeof onToast === 'function') { try { onToast(message, { tone: 'bad' }); } catch { /* headless */ } }
  };
  // The server's read reply, unwrapped tolerantly: the live envelope
  // (`{data: {...}}`), a bare payload, snake_case field names, or
  // nothing at all (an older/demo write stub) all read the same way.
  const readPayloadOf = (result) => {
    if (!result || typeof result !== 'object') return {};
    return result.data && typeof result.data === 'object' ? result.data : result;
  };
  const payloadNum = (payload, ...names) => {
    for (const name of names) {
      const value = num(payload?.[name]);
      if (value !== null) return value;
    }
    return null;
  };
  // Keep the shared payload buckets in step with this card so nothing
  // mounted later on this page resurrects the settled signals. (The
  // topic cockpit is another page and re-reads the server buckets.)
  const syncLocalBuckets = (remaining) => {
    try {
      const buckets = data?.annotationActivity;
      if (!buckets || typeof buckets !== 'object') return;
      if (Array.isArray(buckets.unread)) {
        if (remaining > 0) {
          for (const item of buckets.unread) if (item?.id === ann.id) item.unreadCount = remaining;
        } else buckets.unread = buckets.unread.filter((item) => item?.id !== ann.id);
      }
      if (remaining === 0 && askReadSuppressed(ann) && Array.isArray(buckets.review)) {
        buckets.review = buckets.review.filter((item) => item?.id !== ann.id);
      }
    } catch { /* local bookkeeping only */ }
  };
  // Advance read progress locally. Automatic reads post only `seenSeq`
  // (the reply actually shown); the button posts the newest known seq.
  // On success this card's counts, chips and buttons settle in place --
  // no reload and no body swap, so scroll, focus and unsent input are
  // preserved. A server-reported newer reply survives: its count stays
  // visible, the button stays usable, and nothing auto-marks it.
  const markRead = async (explicit = false) => {
    const targetSeq = explicit ? cursorSeq : seenSeq;
    if (!canMarkRead || posting || targetSeq === null || targetSeq === undefined) return false;
    if (postedSeq !== null && targetSeq <= postedSeq) return false;
    posting = true;
    if (markReadBtn) markReadBtn.setAttribute?.('disabled', '');
    let result;
    try {
      result = await write(`annotations/${ann.id}/read`, { replySeq: targetSeq }, 'POST');
    } catch (error) {
      posting = false;
      if (markReadBtn) markReadBtn.removeAttribute?.('disabled');
      sayError(error);
      return false;
    }
    const payload = readPayloadOf(result);
    const remaining = payloadNum(payload, 'unreadCount', 'unread_count') ?? 0;
    const effectiveSeq = payloadNum(payload, 'readSeq', 'read_seq', 'replySeq', 'reply_seq');
    const latestSeq = payloadNum(payload, 'lastAgentReplyId', 'last_agent_reply_id');
    observer?.disconnect();
    postedSeq = Math.max(postedSeq ?? 0, targetSeq);
    posting = false;
    if (latestSeq !== null && latestSeq > (cursorSeq ?? latestSeq)) cursorSeq = latestSeq;
    try {
      ann.unreadCount = remaining;
      ann.readSeq = effectiveSeq ?? targetSeq;
      if (latestSeq !== null) ann.lastAgentReplyId = latestSeq;
    } catch { /* a frozen payload still settles the visible card below */ }
    setHidden(errorLine, true);
    node.setAttribute?.('data-unread', String(remaining));
    const fold = byClassAll(card, 'annotation-thread')[0];
    if (remaining > 0) {
      if (unreadChip) unreadChip.textContent = L('ann.activity.unreadCount', { count: remaining });
      if (markReadBtn) { setHidden(markReadBtn, false); markReadBtn.removeAttribute?.('disabled'); }
      fold?.setAttribute?.('data-unread', String(remaining));
      const foldChip = byClassAll(card, 'annotation-thread-unread')[0];
      if (foldChip) foldChip.textContent = L('ann.activity.unreadCount', { count: remaining });
    } else {
      if (unreadChip) setHidden(unreadChip, true);
      if (markReadBtn) { setHidden(markReadBtn, true); markReadBtn.removeAttribute?.('disabled'); }
      fold?.removeAttribute?.('data-unread');
      byClassAll(card, 'annotation-thread-unread')[0]?.remove();
      if (reviewChip && askReadSuppressed(ann)) setHidden(reviewChip, true);
    }
    syncLocalBuckets(remaining);
    if (typeof onToast === 'function') { try { onToast(L('ann.activity.readToast')); } catch { /* headless */ } }
    return true;
  };
  const latestReply = card.querySelector?.('[data-reply-id="' + lastAgentReplyId + '"]');
  let observer = null;
  let intersecting = false;
  const checkVisibleRead = () => {
    // With no reply there is no fold to open: the message is on the card.
    if (ctx.signal?.aborted || !(openingOnly || threadIsOpen(card)) || !pageVisible() || !cardConnected(card)) return;
    if (observer && !intersecting) return;
    const target = openingOnly ? card : latestReply || byClassAll(card, 'annotation-thread')[0];
    const rect = target?.getBoundingClientRect?.();
    if (rect && (rect.bottom <= 0 || rect.top >= (globalThis.innerHeight || 10000))) return;
    void markRead();
  };
  const watched = openingOnly ? card : latestReply;
  if (canMarkRead && watched && typeof IntersectionObserver === 'function') {
    observer = new IntersectionObserver(entries => {
      intersecting = entries.at(-1)?.isIntersecting === true;
      if (intersecting) checkVisibleRead();
    });
    observer.observe(watched);
    ctx.signal?.addEventListener('abort', () => observer.disconnect(), {once:true});
  }
  markReadBtn?.addEventListener?.('click', () => { void markRead(true); });
  if (canMarkRead && openingOnly) card.addEventListener?.('click', () => { void markRead(); });
  if (typeof card.addEventListener === 'function') {
    card.addEventListener('annotation-thread-open', (event) => {
      const detailAnn = event?.detail?.ann;
      if (detailAnn && ann.id && detailAnn.id !== ann.id) return;
      scheduleVisibilityCheck(checkVisibleRead);
    });
  }
  // Outside the folded thread body, before it when the card is built, so
  // the lights stay visible whether the thread is folded or not.
  const fold = byClassAll(card, 'annotation-thread')[0];
  if (fold && fold.parentNode === card) insertBeforeNode(card, node, fold);
  else card.append(node);
  // A thread that was already expanded when the module loaded usually
  // arrives via the annotator's post-mount announcement above; this check
  // covers a missed announcement. It is deduped by seq inside markRead.
  if (canMarkRead && (openingOnly || threadIsOpen(card))) scheduleVisibilityCheck(checkVisibleRead);

  return node;
}

// ---- the cockpit panel (topic page) ---------------

// One thread: the whole row is a single link to its document version and ANN thread.
// Left the address and version, then the title with a two-line preview, then the unread count.
function activityRow(project, item) {
  const label = item.address || item.label || String(item.id || '');
  const href = activityHref(project, item);
  const row = h(href ? 'a' : 'div', {
    class: 'annotation-activity-item-link act-row-link',
    href: href || null,
    'aria-label': href ? L('ann.activity.openAria', { address: label, version: item.versionSeq ?? '—' }) : null,
  },
    h('span', { class: 'act-addr-col' },
      h('span', { class: 'num act-addr annotation-activity-item-address' }, label),
      item.versionSeq !== null && item.versionSeq !== undefined ? h('span', { class: 'num act-ver annotation-activity-item-version' }, `v${item.versionSeq}`) : null,
    ),
    h('span', { class: 'act-content' },
      item.title && item.title !== label ? h('span', { class: 'act-title annotation-activity-item-title' }, mathNodes(item.title)) : null,
      item.preview ? h('span', { class: 'act-preview annotation-activity-item-preview' }, mathNodes(item.preview)) : null,
    ),
    h('span', { class: 'act-trail' },
      item.unreadCount > 0 ? locChip('ann.activity.unreadCount', { count: item.unreadCount }, 'warn') : null,
      href ? h('span', { class: 'act-arrow', 'aria-hidden': 'true' }, '→') : null,
    ),
  );
  if (href) bind(row, 'aria-label', () => L('ann.activity.openAria', { address: label, version: item.versionSeq ?? '—' }));
  return h('li', { class: 'annotation-activity-item act-item', 'data-ann-id': item.id || '', 'data-address': item.address || '', 'data-doc-id': item.docId || '' }, row);
}

// In the mixed language a caption reads "English · 中文": two lines, so a narrow cell
// never breaks a word in the middle. Other languages have one line only.
function splitCaption(text) {
  const i = getLang() === 'mixed' ? String(text).indexOf(' · ') : -1;
  return i > 0 ? [text.slice(0, i), text.slice(i + 3)] : [text, ''];
}
function tabLabel(key) {
  const main = h('span', { class: 'act-tab-main' }, splitCaption(t(key))[0]);
  const sub = h('span', { class: 'act-tab-sub' }, splitCaption(t(key))[1]);
  bind(main, 'text', () => splitCaption(t(key))[0]);
  bind(sub, 'text', () => splitCaption(t(key))[1]);
  return h('span', { class: 'act-tab-label' }, main, sub);
}

// The reusable tab bar + filtered list. Returns null when `activity`
// is absent (an older payload) or, with `hideWhenEmpty`, when the scoped
// buckets are all empty. Clicking a tab filters the list; every row is
// a link to its own document version and ANN thread. Buckets overlap by
// design and are never summed into a total. With all four empty, the tabs
// are dark and a quiet bar says so (nothing is selected).
export function annotationActivityPanel({ project, activity, docId = null, hideWhenEmpty = false } = {}) {
  const buckets = normalizeAnnotationActivity(activity, { docId });
  if (!buckets) return null;
  const total = ACTIVITY_BUCKETS.reduce((n, k) => n + buckets[k].length, 0);
  if (hideWhenEmpty && total === 0) return null;

  let active = total ? ACTIVITY_BUCKETS.find((k) => buckets[k].length) : null;
  const list = h('div', { class: 'annotation-activity-list' });
  const renderList = () => {
    clear(list);
    if (!total) {
      const text = h('span', null, L('ann.activity.quiet'));
      bind(text, 'text', () => L('ann.activity.quiet'));
      list.append(h('div', { class: 'act-quiet-bar' }, led('ok'), text));
      return;
    }
    const rows = buckets[active] || [];
    if (!rows.length) {
      list.append(emptyBox(locSpan('ann.activity.filterEmpty')));
      return;
    }
    list.append(h('div', { class: 'act-list-wrap', 'data-tone': ACTIVITY_TONES[active] },
      h('ul', { class: 'annotation-activity-items act-items' }, rows.map((item) => activityRow(project, item)))));
  };
  const tabs = h('div', { class: 'act-tabs annotation-activity-lights', role: 'group' }, ACTIVITY_BUCKETS.map((key) => {
    const count = buckets[key].length;
    const tone = count ? ACTIVITY_TONES[key] : 'off';
    return h('button', {
      class: 'act-tab', type: 'button', 'data-key': key, 'data-tone': tone, 'aria-pressed': 'false',
      disabled: total ? null : true, onclick: () => setActive(key),
    },
      h('span', { class: 'act-tab-top' }, led(tone), h('span', { class: 'act-tab-count num' }, String(count))),
      tabLabel(BUCKET_LABEL_KEYS[key]),
    );
  }));
  function syncTabs() {
    for (const tab of byClassAll(tabs, 'act-tab')) {
      const on = tab.getAttribute?.('data-key') === active;
      tab.setAttribute?.('aria-pressed', String(on));
      const cls = String(tab.getAttribute?.('class') || '').split(/\s+/).filter(Boolean);
      tab.setAttribute?.('class', (on ? [...new Set([...cls, 'is-active'])] : cls.filter((c) => c !== 'is-active')).join(' '));
    }
  }
  function setActive(key) {
    active = key;
    syncTabs();
    renderList();
    try { node?.setAttribute?.('data-activity-panel', active); } catch { /* before first render */ }
  }
  const node = panel(locSpan('ann.activity.aria'), [tabs, list], {className: 'annotation-activity-panel'});
  node.setAttribute('data-activity-panel', active || '');
  syncTabs();
  renderList();
  return node;
}
