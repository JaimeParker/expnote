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
// nothing here wakes an agent or reloads content on its own.
//
// D3 (`./annotation-links.js`, `mountAnnotationLinks(ctx)`) owns the
// DSN/plan/research/revise controls; this module only hands it the same
// context object and tolerates its absence.
import { h, annunciator, chip, clear, documentHref, panel, route } from '/research/ui.js';
import { t, bind, has, formatError } from '/research/i18n-research.js';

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
// What a card has to say, derived only from the fields its payload carries.
// The buckets may overlap (a thread can be unread AND researched); signals
// are never summed into a total anywhere.
export function activitySignals(ann) {
  const unread = Math.max(0, Math.floor(num(ann?.unreadCount) ?? 0));
  const outcomes = outcomesOf(ann);
  const fulfilling = FULFILLING[intentOfAnn(ann)] || [];
  const review = ann?.status === 'answered' && outcomes.some((o) => fulfilling.includes(o.kind));
  return {
    unread,
    awaiting: !review && ann?.awaiting === 'agent',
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
  const { ann, card, data, write, reload, onToast } = ctx || {};
  if (!ann || !card || typeof write !== 'function') return null;
  if (byClassAll(card, 'annotation-activity').length) return byClassAll(card, 'annotation-activity')[0];

  if (ann.category === 'note' || ann.archived) return null;
  // Even a quiet thread can become a research task.
  import('/research/annotation-links.js').then(mod => {
    if (!ctx.signal?.aborted) mod.mountAnnotationLinks(ctx);
  }).catch(() => {});
  const signals = activitySignals(ann);
  // The server knows which evidence predates a follow-up. Keep the full
  // history below, but take current state from the same buckets as the panel.
  for (const key of ['awaiting', 'review', 'researched']) {
    const items = data?.annotationActivity?.[key];
    if (Array.isArray(items)) signals[key] = items.some(item => item.id === ann.id);
  }
  // A plain answer's outcome copies the first nonblank reply line.
  // Keep standalone deliveries and anything carrying evidence links.
  const replyLines = new Set((ann.replies || []).filter(r => r.author_type === 'agent')
    .map(r => r.body?.trim().split(/\r?\n/, 1)[0].trim()).filter(Boolean));
  const outcomes = outcomesOf(ann).filter(o => o.kind !== 'answered'
    || Object.keys(o.target || {}).length || !replyLines.has(o.note));
  const lastAgentReplyId = ann.lastAgentReplyId ?? null;
  const canMarkRead = signals.unread > 0 && lastAgentReplyId !== null && lastAgentReplyId !== undefined;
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
  const unreadChip = signals.unread && !foldSaysUnread ? locChip('ann.activity.unreadCount', { count: signals.unread }, 'warn') : null;
  const markReadBtn = canMarkRead
    ? bind(h('button', { type: 'button', class: 'btn small ghost annotation-activity-mark-read' },
        L('ann.activity.markRead')), 'text', () => L('ann.activity.markRead'))
    : null;
  if (unreadChip) chipsRow.append(unreadChip);
  if (markReadBtn) chipsRow.append(markReadBtn);
  if (signals.awaiting && !waitingSaysAwaiting) chipsRow.append(locChip('ann.activity.awaiting', null, 'info'));
  if (signals.review) chipsRow.append(locChip(ann.status === 'answered' ? 'ann.activity.delivered' : 'ann.activity.review', null, 'warn'));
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
  const markRead = async () => {
    if (!canMarkRead || posting || postedSeq === lastAgentReplyId) return false;
    posting = true;
    if (markReadBtn) markReadBtn.setAttribute?.('disabled', '');
    try {
      await write(`annotations/${ann.id}/read`, { replySeq: lastAgentReplyId }, 'POST');
    } catch (error) {
      posting = false;
      if (markReadBtn) markReadBtn.removeAttribute?.('disabled');
      sayError(error);
      return false;
    }
    observer?.disconnect();
    postedSeq = lastAgentReplyId;
    posting = false;
    setHidden(errorLine, true);
    if (unreadChip) setHidden(unreadChip, true);
    if (markReadBtn) { setHidden(markReadBtn, true); markReadBtn.removeAttribute?.('disabled'); }
    node.setAttribute?.('data-unread', '0');
    const fold = byClassAll(card, 'annotation-thread')[0];
    fold?.removeAttribute?.('data-unread');
    byClassAll(card, 'annotation-thread-unread')[0]?.remove();
    if (typeof onToast === 'function') { try { onToast(L('ann.activity.readToast')); } catch { /* headless */ } }
    // Refresh the aggregates (the fold's own count) through
    // the page's normal reload; unsent replies hold the swap upstream.
    try { await reload?.(); } catch { /* the local state above already settled */ }
    return true;
  };
  const latestReply = card.querySelector?.('[data-reply-id="' + lastAgentReplyId + '"]');
  let observer = null;
  let intersecting = false;
  const checkVisibleRead = () => {
    if (ctx.signal?.aborted || !threadIsOpen(card) || !pageVisible() || !cardConnected(card)) return;
    if (observer && !intersecting) return;
    const target = latestReply || byClassAll(card, 'annotation-thread')[0];
    const rect = target?.getBoundingClientRect?.();
    if (rect && (rect.bottom <= 0 || rect.top >= (globalThis.innerHeight || 10000))) return;
    void markRead();
  };
  if (canMarkRead && latestReply && typeof IntersectionObserver === 'function') {
    observer = new IntersectionObserver(entries => {
      intersecting = entries.at(-1)?.isIntersecting === true;
      if (intersecting) checkVisibleRead();
    });
    observer.observe(latestReply);
    ctx.signal?.addEventListener('abort', () => observer.disconnect(), {once:true});
  }
  markReadBtn?.addEventListener?.('click', () => { void markRead(); });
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
  if (canMarkRead && threadIsOpen(card)) scheduleVisibilityCheck(checkVisibleRead);

  return node;
}

// ---- the cockpit panel (topic page) ---------------

function activityRow(project, item) {
  const label = item.address || item.label || String(item.id || '');
  const href = activityHref(project, item);
  const linkText = h('span', { class: 'num annotation-activity-item-address' }, label);
  const link = href
    ? h('a', {
        class: 'annotation-activity-item-link',
        href,
        'aria-label': L('ann.activity.openAria', { address: label, version: item.versionSeq ?? '—' }),
      }, linkText)
    : linkText;
  if (href) bind(link, 'aria-label', () => L('ann.activity.openAria', { address: label, version: item.versionSeq ?? '—' }));
  return h('li', { class: 'annotation-activity-item', 'data-ann-id': item.id || '', 'data-address': item.address || '', 'data-doc-id': item.docId || '' },
    link,
    item.versionSeq !== null && item.versionSeq !== undefined
      ? h('span', { class: 'muted small num annotation-activity-item-version' }, ` v${item.versionSeq}`)
      : null,
    item.unreadCount > 0 ? locChip('ann.activity.unreadCount', { count: item.unreadCount }, 'warn') : null,
    item.title && item.title !== label ? h('span', { class: 'annotation-activity-item-title' }, item.title) : null,
    item.preview ? h('p', { class: 'muted small annotation-activity-item-preview' }, item.preview) : null,
  );
}

// The reusable annunciator + filtered list. Returns null when `activity`
// is absent (an older payload) or, with `hideWhenEmpty`, when the scoped
// buckets are all empty. Clicking a light filters the list; every row is
// an explicit link to its own document version and ANN thread. Buckets
// overlap by design and are never summed into a total.
export function annotationActivityPanel({ project, activity, docId = null, hideWhenEmpty = false } = {}) {
  const buckets = normalizeAnnotationActivity(activity, { docId });
  if (!buckets) return null;
  const total = ACTIVITY_BUCKETS.reduce((n, k) => n + buckets[k].length, 0);
  if (hideWhenEmpty && total === 0) return null;

  let active = ACTIVITY_BUCKETS.find((k) => buckets[k].length) || 'unread';
  const list = h('div', { class: 'annotation-activity-list' });
  const renderList = () => {
    clear(list);
    const rows = buckets[active] || [];
    if (!rows.length) {
      const empty = h('p', { class: 'muted small annotation-activity-empty' }, L('ann.activity.filterEmpty'));
      bind(empty, 'text', () => L('ann.activity.filterEmpty'));
      list.append(empty);
      return;
    }
    list.append(h('ul', { class: 'annotation-activity-items' }, rows.map((item) => activityRow(project, item))));
  };
  const lights = annunciator(
    ACTIVITY_BUCKETS.map((key) => ({
      key,
      label: locSpan(BUCKET_LABEL_KEYS[key]),
      count: buckets[key].length,
      tone: buckets[key].length ? ACTIVITY_TONES[key] : 'off',
      onSelect: () => setActive(key),
    })),
    { className: 'annotation-activity-lights' },
  );
  function syncLights() {
    for (const cell of byClassAll(lights, 'ann-cell')) {
      if (cell.tagName !== 'BUTTON') continue;
      const on = cell.getAttribute?.('data-key') === active;
      cell.setAttribute?.('aria-pressed', String(on));
      const cls = String(cell.getAttribute?.('class') || '').split(/\s+/).filter(Boolean);
      const next = on ? [...new Set([...cls, 'is-active'])] : cls.filter((c) => c !== 'is-active');
      cell.setAttribute?.('class', next.join(' '));
    }
  }
  function setActive(key) {
    active = key;
    syncLights();
    renderList();
    try { node?.setAttribute?.('data-activity-panel', active); } catch { /* before first render */ }
  }
  const node = panel(locSpan('ann.activity.aria'), [lights, list], {className: 'annotation-activity-panel'});
  node.setAttribute('data-activity-panel', active);
  syncLights();
  renderList();
  return node;
}
