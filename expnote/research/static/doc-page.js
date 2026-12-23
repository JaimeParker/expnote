// Shared document-page hierarchy (Track T5). See the contract notes at the
// head of each class. Leaves are wired by Track T6; this module must not
// import pages.js/discussions.js.
//
//   PageView -> DocumentReaderPage (alias DocPage) -> VersionedDocPage -> AnnotatableDocPage
//   DocumentReaderPage -> EditableDocPage (SQLite documents edited in place)
//
// ctx: router context {project, arg, kind, params.get(), api(path, params?,
// options?) -> envelope (.data payload), invalidateProject?, onToast?}.
// env: fetched payload; Overview payloads carry the annotation block at
// env.annotation, methodology payloads are the block (annotationOf hides it).
import { h, prose, clear, store, invalidateProject, documentHref } from '/research/ui.js';
import { annotate } from '/research/annotator.js';
import { diffView, versionSeqOf } from '/research/diff-view.js';
import { fetchJson } from '/research/request.js';
import { t, bind, getLang, onLangChange } from '/research/i18n-research.js';
import { nav } from '/research/nav.js';
import { PageView } from '/research/page-view.js';

const enc = encodeURIComponent;
// Resizable reader columns (only on pages whose resizableReaderStoreKey()
// is set -- today the methodology document page). Widths ride on the
// --reader-outline-w / --reader-annotations-w custom properties, set via
// the CSSOM on the reader element; the persisted shape is
// {outline, annotations} under that store key.
export const READER_RESIZE_DEFAULTS = { outline: 210, annotations: 368 };
export const READER_RESIZE_MIN = { outline: 160, annotations: 280, main: 420 };
export const READER_RESIZE_MAX = { outline: 480, annotations: 640 };
const READER_HANDLE_TRACK_W = 12;
// The >=1180px breakpoint at which the CSS shows the outline track (see
// research.css `.doc-reader.is-resizable`): below it the 2-column layout
// has no outline track to budget for.
const READER_OUTLINE_MIN_VIEWPORT_W = 1180;
function readerWidthValue(source, key) {
  try {
    const value = source?.[key];
    return typeof value === 'number' && Number.isFinite(value) ? value : undefined;
  } catch { return undefined; }
}
function clampReaderNum(value, fallback, lo, hi) {
  const base = typeof value === 'number' && Number.isFinite(value) ? value : fallback;
  return Math.round(Math.min(hi, Math.max(lo, base)));
}
// Clamp desired column widths to [min, max] and to the available reader
// width so the main column keeps at least READER_RESIZE_MIN.main. The
// annotations column shrinks first, then the outline; the minimums are
// kept even if the available width cannot satisfy all of them.
export function clampReaderWidths(widths = {}, availableWidth = Infinity, outlineVisible = true) {
  const avail = typeof availableWidth === 'number' ? availableWidth : NaN;
  const budget = Number.isFinite(avail) && avail > 0
    ? avail - READER_RESIZE_MIN.main - READER_HANDLE_TRACK_W * (outlineVisible ? 2 : 1)
    : Infinity;
  let outline = clampReaderNum(readerWidthValue(widths, 'outline'), READER_RESIZE_DEFAULTS.outline, READER_RESIZE_MIN.outline, READER_RESIZE_MAX.outline);
  let annotations = clampReaderNum(readerWidthValue(widths, 'annotations'), READER_RESIZE_DEFAULTS.annotations, READER_RESIZE_MIN.annotations, READER_RESIZE_MAX.annotations);
  const sideTotal = (outlineVisible ? outline : 0) + annotations;
  if (sideTotal > budget) {
    annotations = Math.max(READER_RESIZE_MIN.annotations, Math.min(annotations, budget - (outlineVisible ? outline : 0)));
  }
  if (outlineVisible && outline + annotations > budget) {
    outline = Math.max(READER_RESIZE_MIN.outline, Math.min(outline, budget - annotations));
  }
  return { outline, annotations };
}
function bindText(el, key, params) {
  bind(el, 'text', () => t(key, typeof params === 'function' ? params() : params));
  return el;
}
function appendNodes(parent, value) {
  if (!value) return;
  for (const node of Array.isArray(value) ? value : [value]) {
    if (node) parent.append(node);
  }
}
export function findById(root, id) {
  if (!root || id === null || id === undefined) return null;
  const stack = [root];
  while (stack.length) {
    const node = stack.pop();
    if (node.nodeType === 1 && (node.getAttribute?.('id') === String(id) || node.id === String(id))) return node;
    for (const child of node.childNodes || []) stack.push(child);
  }
  return null;
}
// --- swap-after-math scroll restore --------------------------------------
// A reload builds its tree detached and awaits the prose math pass before
// swapping it in, so the page never collapses to its pre-KaTeX height
// mid-reload. The reading position is restored by anchor (the topmost
// visible block/heading keeps its viewport offset), falling back to the
// numeric scrollY, in the same frame as the swap.
export const MATH_READY_TIMEOUT_MS = 3000;
const ANCHOR_HEADING_TAGS = new Set(['H1', 'H2', 'H3', 'H4', 'H5', 'H6']);
function walkElements(root, visit) {
  if (!root) return;
  if (root.nodeType === 1) visit(root);
  for (const child of root.childNodes || []) walkElements(child, visit);
}
function collectMathPromises(root) {
  const promises = [];
  walkElements(root, (el) => { if (el._mathReady?.then) promises.push(el._mathReady); });
  return promises;
}
// Race a math promise against a cap so a hung KaTeX load can never block a
// reload forever; the swap proceeds when the cap wins.
export function awaitMathWithTimeout(promise, timeoutMs = MATH_READY_TIMEOUT_MS) {
  if (!promise?.then) return Promise.resolve();
  let timer = null;
  return Promise.race([
    promise,
    new Promise((resolve) => { timer = setTimeout(resolve, timeoutMs); }),
  ]).finally(() => { if (timer !== null) clearTimeout(timer); });
}
function scrollViewOf(view) {
  const v = view || globalThis;
  return v?.window && v.window !== v ? v.window : v;
}
function scrollYOf(view) {
  const v = scrollViewOf(view);
  const y = v?.scrollY ?? view?.scrollY ?? globalThis?.scrollY ?? 0;
  return typeof y === 'number' && Number.isFinite(y) ? y : 0;
}
function scrollToY(view, y) {
  const v = scrollViewOf(view);
  const fn = v?.scrollTo || view?.scrollTo || globalThis?.scrollTo;
  if (typeof fn !== 'function') return;
  fn.call(v, { top: y, left: 0, behavior: 'instant' });
}
// Full-text fingerprint: normalized text hashed (FNV-1a) with its length,
// so a paragraph sharing only a prefix with the anchor cannot tie with it.
export function fingerprintOf(el) {
  const raw = el && typeof el === 'object' ? (el.textContent ?? '') : (el ?? '');
  const text = String(raw).replace(/\s+/g, ' ').trim();
  let hash = 0x811c9dc5;
  for (let i = 0; i < text.length; i++) {
    hash ^= text.charCodeAt(i);
    hash = Math.imul(hash, 0x01000193) >>> 0;
  }
  return `${text.length}:${hash.toString(16)}`;
}
function anchorCandidates(root) {
  const out = [];
  walkElements(root, (el) => {
    const fp = fingerprintOf(el);
    const blockIdx = el.getAttribute?.('data-block-idx');
    if (blockIdx !== null && blockIdx !== undefined) out.push({ el, key: { kind: 'block', value: String(blockIdx), fp } });
    else if (ANCHOR_HEADING_TAGS.has(String(el.tagName || '').toUpperCase())) {
      const id = el.id || el.getAttribute?.('id');
      out.push({ el, key: id ? { kind: 'id', value: String(id), fp } : { kind: 'text', value: (el.textContent || '').trim(), fp } });
    }
  });
  return out;
}
// Bottom of the sticky top bar: a block counts as visible only below it.
function barBottomOf(view) {
  try {
    const docEl = scrollViewOf(view)?.document?.documentElement || globalThis.document?.documentElement;
    const style = docEl ? getComputedStyle(docEl) : null;
    const parsed = parseFloat(style?.getPropertyValue?.('--bar-h'));
    if (Number.isFinite(parsed) && parsed > 0) return parsed;
  } catch { /* fall through */ }
  return 56;
}
function rectOf(el) {
  try {
    const rect = el.getBoundingClientRect?.();
    return rect && typeof rect.top === 'number' && typeof rect.bottom === 'number' ? rect : null;
  } catch { return null; }
}
// Record the topmost visible anchor element and its viewport-top offset,
// plus the numeric scrollY as the fallback. Null key = numeric only.
export function captureScrollAnchor(root, view) {
  const y = scrollYOf(view);
  const viewportH = scrollViewOf(view)?.innerHeight || globalThis?.innerHeight || 0;
  const barBottom = barBottomOf(view);
  let straddler = null;
  let firstBelow = null;
  for (const { el, key } of anchorCandidates(root)) {
    const rect = rectOf(el);
    if (!rect) continue;
    const visible = rect.bottom > barBottom && (!viewportH || rect.top < viewportH);
    if (!visible) continue;
    if (rect.top <= barBottom) { if (!straddler || rect.top > straddler.top) straddler = { el, key, top: rect.top }; }
    else if (!firstBelow) firstBelow = { el, key, top: rect.top };
  }
  const best = straddler || firstBelow;
  if (!best) return { y, key: null, top: 0 };
  // Ordinal among the old tree's anchor candidates: the tie-break metric
  // when several blocks carry the same fingerprint in the new tree.
  const candidates = anchorCandidates(root);
  const pos = candidates.findIndex(c => c.key === best.key || c.el === best.el);
  return { y, key: { ...best.key, pos: pos >= 0 ? pos : 0 }, top: best.top };
}
// Scroll so the anchor's match in the new tree sits at the recorded
// viewport offset; fall back to the numeric scrollY when nothing matches.
export function restoreScrollAnchor(anchor, root, view) {
  if (!anchor) return false;
  if (anchor.key) {
    const candidates = anchorCandidates(root);
    const fp = anchor.key.fp || '';
    // Sequential block indexes shift when a paragraph is inserted above
    // the anchor, so match idx+fingerprint first, then fingerprint alone
    // (any block/heading), then the bare key, then numeric scrollY.
    const tiers = [
      fp ? (c) => c.key.kind === anchor.key.kind && c.key.value === anchor.key.value && c.key.fp === fp : null,
      fp ? (c) => c.key.fp === fp : null,
      (c) => c.key.kind === anchor.key.kind && c.key.value === anchor.key.value,
    ].filter(Boolean);
    for (const matches of tiers) {
      // Nearest candidate to the old ordinal wins (an inserted duplicate
      // paragraph must not steal the anchor from the original).
      const wantPos = anchor.key.pos;
      let hit = null;
      candidates.forEach((c, i) => {
        if (!matches(c)) return;
        if (!hit || typeof wantPos !== 'number' || Math.abs(i - wantPos) < Math.abs(hit.i - wantPos)) hit = { el: c.el, i };
      });
      const hitEl = hit?.el;
      const rect = hitEl && rectOf(hitEl);
      if (rect) {
        scrollToY(view, scrollYOf(view) + (rect.top - anchor.top));
        return true;
      }
    }
  }
  scrollToY(view, anchor.y);
  return false;
}
// --- unsent input, fold state, lost focus ----------------------------------
// A swap discards the old tree, so it must never happen while the user has
// unsent text: the reload waits (no cap) until the composer/reply boxes are
// empty or closed and no focused text field holds text. Nothing is carried
// over; only <details> open state (by stable key) and a lost-focus target
// (the card's reply summary) survive the swap.
function qsaAll(root, selector) {
  try { return root?.querySelectorAll ? [...root.querySelectorAll(selector)] : []; } catch { return []; }
}
function cardKeyOf(el) {
  const card = el?.closest?.('.annotation-card');
  if (!card) return null;
  return card.getAttribute?.('data-ann-id') || card.getAttribute?.('data-address') || card.id || null;
}
function cardByKey(root, key) {
  if (!key) return null;
  return qsaAll(root, '.annotation-card').find(c => cardKeyOf(c) === key || c.id === key) || null;
}
function foldOf(card) { return card ? qsaAll(card, '.annotation-reply-fold')[0] || null : null; }
function textareaOf(scope) { return scope ? qsaAll(scope, 'textarea')[0] || null : null; }
function summaryOf(fold) { return fold ? qsaAll(fold, 'summary')[0] || null : null; }
function isShown(el) { return Boolean(el) && el.hidden !== true && !el.hasAttribute?.('hidden'); }
function docOf(root, docEl) {
  return docEl || root?.ownerDocument || (typeof document !== 'undefined' ? document : null);
}
function nonEmptyValue(el) {
  return typeof el?.value === 'string' && el.value.trim() !== '';
}
function composerOf(d) {
  return qsaAll(d?.body || d, '.annotation-composer')[0] || null;
}
// The unsent holder keeping a swap paused, if any: a visible composer with
// text wins (its own wording), else the first reply box with text (its fold
// may be collapsed, which is exactly the invisible-hold case). Exported for
// tests and for the paused-status line in _waitForUnsentClear.
export function unsentHolder(root, docEl) {
  const d = docOf(root, docEl);
  if (d) {
    for (const composer of qsaAll(d?.body || d, '.annotation-composer').filter(isShown)) {
      const textarea = qsaAll(composer, 'textarea').find(nonEmptyValue) || null;
      if (textarea) return { kind: 'composer', composer, textarea };
    }
  }
  for (const preview of qsaAll(root, '.annotation-links-preview').filter(isShown)) {
    const textarea = qsaAll(preview, 'textarea, input')[0];
    if (textarea) return {kind: 'composer', composer: preview, textarea};
  }
  for (const textarea of qsaAll(root, 'textarea')) {
    const fold = textarea.closest?.('.annotation-reply-fold, .annotation-inline-edit');
    if (fold && nonEmptyValue(textarea)) return { kind: 'reply', fold, textarea };
  }
  return null;
}
// Unsent input blocks the swap: a visible composer with text, any reply
// textarea in the reader with text, or a focused text field holding text.
export function hasUnsentInput(root, docEl) {
  if (!root) return false;
  const d = docOf(root, docEl);
  if (qsaAll(root, '.annotation-links-preview').some(isShown)) return true;
  const composers = d ? qsaAll(d?.body || d, '.annotation-composer') : [];
  if (composers.filter(isShown).some(c => qsaAll(c, 'textarea, input').some(nonEmptyValue))) return true;
  const composer = composers[0] || null;
  if (qsaAll(root, 'textarea').filter(t => t.closest?.('.annotation-reply-fold, .annotation-inline-edit')).some(nonEmptyValue)) return true;
  const active = d?.activeElement || null;
  if (active && active !== d?.body
    && ['TEXTAREA', 'INPUT'].includes(String(active.tagName || '').toUpperCase())
    && !['checkbox', 'radio', 'button', 'submit', 'file', 'hidden'].includes(String(active.type || '').toLowerCase())
    && nonEmptyValue(active)
    && (root.contains?.(active) || composer?.contains?.(active))) return true;
  return false;
}
function detailsIsOpen(el) {
  return el?.open === true || Boolean(el?.hasAttribute?.('open'));
}
// Stable <details> key: owning card/slot id + class + ordinal within that
// scope, falling back to class + summary text + ordinal.
function detailsStateKey(el, counts) {
  const anc = el?.closest?.('[data-decision-slot]');
  const scope = cardKeyOf(el) || anc?.getAttribute?.('data-decision-slot') || null;
  const cls = String(el?.getAttribute?.('class') || '').trim().replace(/\s+/g, ' ');
  const summary = (summaryOf(el)?.textContent || '').trim().replace(/\s+/g, ' ');
  const base = scope ? `${scope}|${cls}` : `${cls}|${summary}`;
  const ordinal = counts.get(base) || 0;
  counts.set(base, ordinal + 1);
  return `${base}|${ordinal}`;
}
export function captureDetailsState(root) {
  const state = new Map();
  const counts = new Map();
  for (const el of qsaAll(root, 'details')) state.set(detailsStateKey(el, counts), detailsIsOpen(el));
  return state;
}
export function applyDetailsState(root, state) {
  if (!root || !state) return;
  const counts = new Map();
  for (const el of qsaAll(root, 'details')) {
    const key = detailsStateKey(el, counts);
    if (!state.has(key)) continue;
    const open = state.get(key);
    try { el.open = open; } catch { /* headless */ }
    if (open) el.setAttribute?.('open', ''); else el.removeAttribute?.('open');
  }
}
// Remember where focus was inside a card at swap time; restore it to the
// same draft control or reply summary in the new tree, only once focus is
// actually lost (body / detached node), never stealing a newer focus.
export function captureLostFocus(root, docEl) {
  const d = docOf(root, docEl);
  const active = d?.activeElement || null;
  if (!active || active === d?.body || String(active.tagName || '').toUpperCase() === 'BODY') return null;
  const cardKey = cardKeyOf(active);
  return cardKey ? { cardKey, active } : null;
}
export function restoreLostFocus(root, pending, docEl) {
  if (!root || !pending?.cardKey) return false;
  const d = docOf(root, docEl);
  const active = d?.activeElement || null;
  const lost = !active || active === d?.body || active.isConnected === false;
  if (!lost) return false;
  const card = cardByKey(root, pending.cardKey);
  if (!card) return false;
  const category = pending.active?.getAttribute?.('data-category');
  const control = category
    ? qsaAll(card, '[data-category]').find(b => b.getAttribute('data-category') === category)
    : pending.active?.matches?.('.annotation-intent-select') && qsaAll(card, '.annotation-intent-select')[0];
  const target = isShown(control) ? control
    : qsaAll(card, '.annotation-reply-open')[0] || summaryOf(foldOf(card)) || card;
  try { target.focus?.({ preventScroll: true }); } catch { try { target.focus?.(); } catch { return false; } }
  return true;
}
// Where a cross-document reference in an annotation opens: the topic document it names
// (plan / evidence / result / analysis), at `ref.section` when given; null otherwise.
// Shared by every annotatable page that resolves `kind: "doc"` references.
export function topicDocHref(page, ref, env) {
  if (ref?.kind !== 'doc') return null;
  const docs = env?.topic_docs || page.annotationOf(env).topic_docs || [];
  const doc = docs.find(x => x.doc_id === ref.docId);
  if (!doc || !['plan', 'evidence', 'result', 'analysis'].includes(doc.doc_kind || doc.docKind)) return null;
  const href = documentHref(page.ctx.project, doc);
  return ref.section ? `${href}${href.includes('?') ? '&' : '?'}section=${encodeURIComponent(ref.section)}` : href;
}

export function annotationOf(env) {
  if (!env) return {};
  return env.annotation || env;
}
// Resolve a ?ann= reference (canonical address, in-scope label, or legacy
// internal id) against payload rows. Rows carry id (internal, DOM id),
// address (canonical), label (in-scope display), legacyId (= id).
export function resolveAnnotationRow(rows, ref) {
  const list = rows || [];
  const wanted = String(ref ?? '');
  if (!wanted) return null;
  let hit = list.find(a => a.address === wanted || a.label === wanted || a.id === wanted || a.legacyId === wanted);
  if (hit) return hit;
  if (/^ANN-\d+$/.test(wanted)) {
    const suffix = list.filter(a => String(a.address || '').endsWith(`/${wanted}`));
    if (suffix.length === 1) hit = suffix[0];
  }
  return hit || null;
}
export function writeToken() {
  try {
    const meta = document.querySelector('meta[name="expnote-token"]');
    const value = meta?.content || meta?.getAttribute?.('content');
    if (value) return value;
    const legacy = document.querySelector('meta[name="expnote-write-token"]');
    return legacy?.content || legacy?.getAttribute?.('content') || '';
  } catch { return ''; }
}
// makeWrite(ctx, base) -> async write(path, body, method='POST').
// `base` is the API base without the /api/research prefix and without a
// trailing slash, e.g. `/projects/{p}/discussions`. Sends the write-token
// header exactly like discussions.js write(), and on a successful non-dry-run
// write invalidates the project's cached data. Reloading (with cacheMode
// 'bypass') is the caller's reload fn (AnnotatableDocPage.reload), because
// the annotator's save flow already calls reload() after write() — reloading
// inside write() would fetch twice.
export function makeWrite(ctx, base) {
  const root = String(typeof base === 'function' ? base(ctx) : base).replace(/\/$/, '');
  return async (path, body, method = 'POST') => {
    const { response, body: result } = await fetchJson(`/api/research${root}/${String(path).replace(/^\//, '')}`, {
      method,
      headers: { 'Content-Type': 'application/json', 'X-Expnote-Token': writeToken() },
      body: JSON.stringify(body),
    });
    if (!response.ok || result === null) {
      const error = new Error(result?.error?.message || (result === null ? t('disc.error.serverWithoutJson', { status: response.status }) : t('disc.error.writeFailed')));
      error.code = result?.error?.code || null;
      error.ui = result?.error?.ui || null;
      error.remediation = result?.error?.remediation || '';
      error.details = result?.error?.details || {};
      error.status = response.status;
      throw error;
    }
    if (body?.dryRun !== true) await invalidateProject(ctx);
    return result;
  };
}

export class DocumentReaderPage extends PageView {
  static nodeClass = 'page doc-page';
  // opts (all optional, subclass methods win): {node, onToast, fetchPath,
  // fetchParams, pageClass, proseClass, outlineStoreKey}
  constructor(ctx, opts = {}) {
    super(ctx, opts);
    this._observers = new Set();
    this._removalObserver = null;
    this._outlineItems = [];
    this._reader = null;
    this._content = null;
    this._outlineHidden = false;
    this._readerHasOutline = false;
    // Preferred (stored/user-set) widths, clamped only per column. The
    // applied widths are derived from these on every relayout, so a
    // viewport clamp never discards them for the page load.
    this._readerWidths = null;
    this._readerHandles = {};
    this._readerDrag = null;
    this._readerMediaQuery = null;
    this._readerMediaQueryHandler = null;
    this._scrollRestoreHandle = null; // armed boot-restore handle for this render
    this._scrollRestoreDone = false; // consumed after the first mount
  }
  // Synchronous hook run inside the swap, after the fresh tree is attached
  // and column widths applied but BEFORE the scroll anchor is restored:
  // place shared nodes (e.g. the methodology flash live region) in their
  // final position here so their height is part of the restored layout.
  beforeAnchorRestore() { return null; }
  // True while the reader holds an annotation or reply the user has typed and not sent.
  hasUnsentInput() { return hasUnsentInput(this.node); }
  // --- hooks subclasses override -------------------------------------------
  async fetch(cacheMode) { // eslint-disable-line no-unused-vars
    const path = typeof this.fetchPath === 'function' ? this.fetchPath() : this.opts.fetchPath;
    if (!path) throw new Error('DocPage.fetch: subclass must override fetch() or fetchPath()');
    const params = typeof this.fetchParams === 'function' ? this.fetchParams() : (this.opts.fetchParams || {});
    const res = await this.ctx.api(path, params, { cacheMode });
    return res?.data ?? res;
  }
  header(env) { return null; } // eslint-disable-line no-unused-vars
  extraPanels(env, slots) { return null; } // eslint-disable-line no-unused-vars
  placeCards(env, content) { return null; } // eslint-disable-line no-unused-vars
  // Extra node(s) appended inside the Contents outline (side rail and
  // narrow fold each get a fresh copy): a leaf with supplement data
  // lists its supporting documents there. Null (the default) leaves
  // every other reader's outline exactly as it was.
  outlineExtra(env, content, mount) { return null; } // eslint-disable-line no-unused-vars
  mount(env, content, token) { return null; } // eslint-disable-line no-unused-vars
  afterMount(env, content) { return null; } // eslint-disable-line no-unused-vars
  versionToolbar(env) { return null; } // eslint-disable-line no-unused-vars
  pageClass(env) { return this.opts.pageClass || this.constructor.pageClass || ''; } // eslint-disable-line no-unused-vars
  proseClass(env) { return this.opts.proseClass || this.constructor.proseClass || ''; } // eslint-disable-line no-unused-vars
  htmlOf(env) { return env?.html ?? env?.data?.html ?? ''; }
  titleOf(env) { return env?.title || env?.doc?.title || ''; }
  // Content identity for reload scroll restoration (scroll-restore.js):
  // the doc sha when the payload carries one, else its versionSeq.
  contentVersionOf(env) {
    const ann = annotationOf(env);
    const version = ann?.sha256 || env?.sha256 || (ann?.versionSeq ?? ann?.version_seq ?? env?.versionSeq ?? env?.version_seq ?? null);
    return version === null || version === undefined || version === '' ? null : String(version);
  }
  scrollRestoreVersionOf(env) { return this._scrollRestoreVersion ?? this.contentVersionOf(env); }
  // Mark the armed reload/history restore consumed: later in-place
  // reloads (annotation saves, decision edits) must never re-apply the
  // boot snapshot's scroll or suppress ?ann=/?rec=/?dq= landings again.
  _consumeScrollRestore() {
    this._scrollRestoreDone = true;
    this._scrollRestoreHandle = null;
    try { if (this.ctx) this.ctx.scrollRestore = null; } catch { /* headless */ }
  }
  anchorLayoutOf(env) { const a = annotationOf(env); return env?.anchorLayout ?? a.anchorLayout ?? 0; }
  hereHref(env) { return this.opts.hereHref || '#'; } // eslint-disable-line no-unused-vars
  outlineStoreKey() {
    if (typeof this.opts.outlineStoreKey === 'function') return this.opts.outlineStoreKey();
    if (this.opts.outlineStoreKey) return this.opts.outlineStoreKey;
    if (this.constructor.outlineStoreKey) return this.constructor.outlineStoreKey;
    const kind = this.constructor.docKind || this.constructor.name.replace(/DocPage$/, '').toLowerCase() || 'doc';
    return `doc.outlineHidden.${kind}`;
  }
  outlineToggleEnabled(env) { return true; } // eslint-disable-line no-unused-vars
  // Non-null (store key) enables the draggable reader columns on this page.
  // Default off, so plan/evidence/result/analysis readers are unchanged;
  // MethodologyDocPage sets it (shared across methodology documents).
  resizableReaderStoreKey() {
    if (typeof this.opts.resizableReaderStoreKey === 'function') return this.opts.resizableReaderStoreKey();
    if (this.opts.resizableReaderStoreKey) return this.opts.resizableReaderStoreKey;
    return this.constructor.resizableReaderStoreKey || null;
  }
  _readerClassName(opts) {
    const resizable = this.resizableReaderStoreKey();
    const hidden = opts ? opts.hidden : this._outlineHidden;
    const hasOutline = opts ? opts.hasOutline : this._readerHasOutline;
    return `discussion-reader doc-reader${hidden ? ' is-outline-hidden' : ''}${resizable && !hasOutline ? ' is-no-outline' : ''}${resizable ? ' is-resizable' : ''}`;
  }
  _readerAvailableWidth() {
    const reader = this._reader;
    const fromReader = reader?.clientWidth || reader?.getBoundingClientRect?.()?.width || 0;
    if (fromReader > 0) return fromReader;
    const viewport = globalThis.innerWidth || globalThis.window?.innerWidth || 0;
    return viewport > 0 ? viewport : Infinity;
  }
  _readerOutlineViewportVisible() {
    const viewport = globalThis.innerWidth || globalThis.window?.innerWidth || 0;
    const byViewport = typeof viewport === 'number' && viewport > 0 ? viewport >= READER_OUTLINE_MIN_VIEWPORT_W : null;
    let byMediaQuery = null;
    try {
      const mq = globalThis.matchMedia?.(`(min-width: ${READER_OUTLINE_MIN_VIEWPORT_W}px)`) || globalThis.window?.matchMedia?.(`(min-width: ${READER_OUTLINE_MIN_VIEWPORT_W}px)`);
      if (mq && typeof mq.matches === 'boolean') byMediaQuery = mq.matches;
    } catch { byMediaQuery = null; }
    // Both signals describe the same CSS breakpoint; requiring both keeps
    // the budget honest in a real browser (scrollbar edge) and under test
    // shims that stub only one of them.
    if (byViewport !== null && byMediaQuery !== null) return byViewport && byMediaQuery;
    return byViewport ?? byMediaQuery ?? true;
  }
  // The outline track is only budgeted/shown when the CSS shows it:
  // the document has an outline, it is not hidden, and the viewport is
  // at the >=1180px breakpoint (below it the layout is 2-column).
  _readerOutlineVisible() { return this._readerHasOutline && !this._outlineHidden && this._readerOutlineViewportVisible(); }
  _effectiveReaderWidths() {
    return clampReaderWidths(this._readerWidths || READER_RESIZE_DEFAULTS, this._readerAvailableWidth(), this._readerOutlineVisible());
  }
  _readerWidthMaxFor(target, eff, avail, outlineVisible) {
    const budget = Number.isFinite(avail) && avail > 0
      ? avail - READER_RESIZE_MIN.main - READER_HANDLE_TRACK_W * (outlineVisible ? 2 : 1)
      : Infinity;
    if (target === 'outline') return Math.max(READER_RESIZE_MIN.outline, Math.min(READER_RESIZE_MAX.outline, budget - eff.annotations));
    return Math.max(READER_RESIZE_MIN.annotations, Math.min(READER_RESIZE_MAX.annotations, budget - (outlineVisible ? eff.outline : 0)));
  }
  _readerWidthMax(target, effective) {
    const eff = effective || this._effectiveReaderWidths();
    return this._readerWidthMaxFor(target, eff, this._readerAvailableWidth(), this._readerOutlineVisible());
  }
  _readerWidthsFromStore() {
    const key = this.resizableReaderStoreKey();
    let saved = null;
    try { saved = key ? store.get(key, null) : null; } catch { saved = null; }
    const raw = saved && typeof saved === 'object' ? saved : {};
    // Preferred widths: per-column [min, max] only, never the viewport
    // clamp. A malformed entry is ignored field by field (finding 7).
    return clampReaderWidths(
      { outline: readerWidthValue(raw, 'outline'), annotations: readerWidthValue(raw, 'annotations') },
      Infinity, false,
    );
  }
  _loadReaderWidths() { this._readerWidths = this._readerWidthsFromStore(); }
  // Apply the effective widths to the reader (CSSOM custom properties) and
  // the handles' aria values. Persisting is opt-in: a load-time clamp must
  // not overwrite widths saved on a wider screen.
  _applyReaderWidths({ persist = false } = {}) {
    const effective = this._effectiveReaderWidths();
    const reader = this._reader;
    if (reader?.style?.setProperty) {
      reader.style.setProperty('--reader-outline-w', `${effective.outline}px`);
      reader.style.setProperty('--reader-annotations-w', `${effective.annotations}px`);
    }
    for (const target of ['outline', 'annotations']) {
      const handle = this._readerHandles?.[target];
      if (!handle) continue;
      handle.setAttribute?.('aria-valuemin', String(READER_RESIZE_MIN[target]));
      handle.setAttribute?.('aria-valuemax', String(this._readerWidthMax(target, effective)));
      handle.setAttribute?.('aria-valuenow', String(effective[target]));
    }
    if (persist) {
      const key = this.resizableReaderStoreKey();
      // Persist the preferred widths, never the viewport-clamped applied
      // ones, so moving one column cannot shrink the other's preference.
      const preferred = clampReaderWidths(this._readerWidths || effective, Infinity, false);
      if (key) store.set(key, { outline: preferred.outline, annotations: preferred.annotations });
    }
    return effective;
  }
  setReaderWidth(target, value) {
    if (!this.resizableReaderStoreKey() || !READER_RESIZE_MIN[target]) return null;
    // Only the moved column's preferred width changes, and never past
    // its own announced maximum (computed against the other column as
    // applied): the clamp shrinks the applied widths for display but
    // must not rewrite the other column's preference to fit this one.
    const preferred = clampReaderWidths(this._readerWidths || READER_RESIZE_DEFAULTS, Infinity, false);
    const max = this._readerWidthMax(target, this._effectiveReaderWidths());
    const requested = typeof value === 'number' && Number.isFinite(value) ? value : READER_RESIZE_MIN[target];
    const clamped = Math.round(Math.min(max, Math.max(READER_RESIZE_MIN[target], requested)));
    this._readerWidths = { ...preferred, [target]: clamped };
    return this._applyReaderWidths({ persist: true })[target];
  }
  resetReaderWidth(target) {
    if (!READER_RESIZE_DEFAULTS[target]) return null;
    return this.setReaderWidth(target, READER_RESIZE_DEFAULTS[target]);
  }
  _setReaderClassFlag(name, on, readerEl) {
    const reader = readerEl || this._reader;
    if (!reader?.getAttribute || !reader?.setAttribute) return;
    const parts = new Set((reader.getAttribute('class') || '').split(/\s+/).filter(Boolean));
    if (on) parts.add(name); else parts.delete(name);
    reader.setAttribute('class', [...parts].join(' '));
  }
  _syncReaderResize() {
    if (!this.resizableReaderStoreKey() || !this._reader) return null;
    const hideOutline = !this._readerOutlineVisible();
    const outlineHandle = this._readerHandles.outline;
    if (outlineHandle) {
      outlineHandle.hidden = hideOutline;
      if (hideOutline) outlineHandle.setAttribute?.('hidden', '');
      else outlineHandle.removeAttribute?.('hidden');
    }
    return this._applyReaderWidths();
  }
  _onReaderHandleKey(target, e, handle) {
    if (this.destroyed) return;
    // Bound to its own handle/reader instance: a handle replaced by a
    // newer render (or dispatched while detached) is inert, while the
    // mounted handle stays consistent until it is replaced.
    if (handle && this._readerHandles?.[target] !== handle) return;
    if (target === 'outline' && !this._readerOutlineVisible()) return;
    const key = e?.key;
    const eff = this._effectiveReaderWidths();
    const step = e?.shiftKey ? 48 : 16;
    let value = null;
    if (key === 'Home') value = READER_RESIZE_MIN[target];
    else if (key === 'End') value = this._readerWidthMax(target, eff);
    else if (key === 'ArrowLeft' || key === 'ArrowDown' || key === 'ArrowRight' || key === 'ArrowUp') {
      const sign = (key === 'ArrowRight' || key === 'ArrowUp' ? 1 : -1) * (target === 'outline' ? 1 : -1);
      value = eff[target] + sign * step;
    } else if (key === 'PageUp' || key === 'PageDown') {
      const sign = (key === 'PageUp' ? 1 : -1) * (target === 'outline' ? 1 : -1);
      value = eff[target] + sign * 96;
    } else return;
    e?.preventDefault?.();
    this.setReaderWidth(target, value);
  }
  _detachReaderDragListeners(drag) {
    for (const [targetEl, type, fn] of drag?._globalListeners || []) {
      try { targetEl?.removeEventListener?.(type, fn); } catch { /* headless */ }
    }
    if (drag) drag._globalListeners = [];
  }
  _attachReaderDragListeners(drag) {
    const listeners = [];
    const end = () => { if (this._readerDrag === drag) this._endReaderDrag(); };
    const onVisibility = () => {
      try { if (document.hidden || document.visibilityState === 'hidden') end(); } catch { end(); }
    };
    const add = (targetEl, type, fn) => {
      if (!targetEl || typeof targetEl.addEventListener !== 'function') return;
      try { targetEl.addEventListener(type, fn); listeners.push([targetEl, type, fn]); } catch { /* headless */ }
    };
    const win = globalThis.window && globalThis.window !== globalThis ? globalThis.window : globalThis;
    add(win, 'pointerup', end);
    add(win, 'pointercancel', end);
    add(win, 'blur', end);
    add(globalThis, 'blur', end);
    if (typeof document !== 'undefined') add(document, 'visibilitychange', onVisibility);
    drag._globalListeners = listeners;
  }
  _endReaderDrag(e) {
    const drag = this._readerDrag;
    if (!drag) return;
    this._readerDrag = null;
    this._detachReaderDragListeners(drag);
    this._setReaderClassFlag('is-resizing', false, drag.reader);
    if (this._reader !== drag.reader) this._setReaderClassFlag('is-resizing', false);
    const handle = drag.handle || this._readerHandles?.[drag.target];
    try { handle?.releasePointerCapture?.(e?.pointerId); } catch { /* headless */ }
    if (handle?.classList) { try { handle.classList.remove('is-dragging'); } catch { /* headless */ } }
    else if (handle?.setAttribute) handle.setAttribute('class', (handle.getAttribute?.('class') || '').replace(/\s*is-dragging\b/, '').trim());
  }
  _onReaderHandlePointerDown(target, e, handleEl) {
    if (this.destroyed || !this.resizableReaderStoreKey()) return;
    if (typeof e?.button === 'number' && e.button > 0) return;
    // Bound to its own handle: capture/focus resolve to the element the
    // handler was created for, never a stale bookkeeping lookup.
    const handle = handleEl || this._readerHandles[target];
    if (!handle || this._readerHandles?.[target] !== handle) return;
    if (target === 'outline' && !this._readerOutlineVisible()) return;
    e?.preventDefault?.();
    try { handle?.focus?.(); } catch { /* headless */ }
    try { handle?.setPointerCapture?.(e?.pointerId); } catch { /* headless */ }
    const drag = { target, handle, reader: this._reader, startX: Number(e?.clientX) || 0, startWidths: this._effectiveReaderWidths(), _globalListeners: [] };
    this._readerDrag = drag;
    this._attachReaderDragListeners(drag);
    this._setReaderClassFlag('is-resizing', true, drag.reader);
    if (handle?.classList) { try { handle.classList.add('is-dragging'); } catch { /* headless */ } }
    else if (handle?.setAttribute) handle.setAttribute('class', `${handle.getAttribute?.('class') || ''} is-dragging`.trim());
  }
  _onReaderHandlePointerMove(e, handle) {
    const drag = this._readerDrag;
    if (!drag || this.destroyed) return;
    if (handle && drag.handle !== handle) return;
    const delta = (Number(e?.clientX) || 0) - drag.startX;
    const value = drag.startWidths[drag.target] + (drag.target === 'outline' ? delta : -delta);
    this.setReaderWidth(drag.target, value);
  }
  _onReaderHandlePointerUp(e, handle) {
    const drag = this._readerDrag;
    if (!drag) return;
    if (handle && drag.handle !== handle) return;
    this._endReaderDrag(e);
  }
  _teardownReaderMediaQuery() {
    const mq = this._readerMediaQuery;
    const handler = this._readerMediaQueryHandler;
    try { mq?.removeEventListener?.('change', handler); } catch { /* headless */ }
    try { mq?.removeListener?.(handler); } catch { /* headless */ }
    this._readerMediaQuery = null;
    this._readerMediaQueryHandler = null;
  }
  _setupReaderMediaQuery() {
    this._teardownReaderMediaQuery();
    let mq = null;
    try {
      mq = globalThis.matchMedia?.(`(min-width: ${READER_OUTLINE_MIN_VIEWPORT_W}px)`)
        || globalThis.window?.matchMedia?.(`(min-width: ${READER_OUTLINE_MIN_VIEWPORT_W}px)`) || null;
    } catch { mq = null; }
    this._readerMediaQuery = mq;
    if (!mq || (typeof mq.addEventListener !== 'function' && typeof mq.addListener !== 'function')) return;
    const handler = () => { if (!this.destroyed) this._syncReaderResize(); };
    this._readerMediaQueryHandler = handler;
    try {
      if (typeof mq.addEventListener === 'function') mq.addEventListener('change', handler);
      else mq.addListener(handler);
    } catch { /* ResizeObserver still re-clamps */ }
  }
  // opts {widths, availableWidth, outlineVisible, stagedHandles}: build
  // from LOCALS for a render still staging (no instance reads/writes);
  // the handle registers into this._readerHandles only when committed
  // (stagedHandles given -> registers there instead).
  _makeReaderResizeHandle(target, opts = {}) {
    const eff = opts.widths
      ? clampReaderWidths(opts.widths, opts.availableWidth ?? Infinity, opts.outlineVisible ?? true)
      : this._effectiveReaderWidths();
    const avail = opts.widths ? (opts.availableWidth ?? Infinity) : this._readerAvailableWidth();
    const outlineVisible = opts.widths ? (opts.outlineVisible ?? true) : this._readerOutlineVisible();
    const labelKey = target === 'outline' ? 'core.doc.resizeOutline' : 'core.doc.resizeAnnotations';
    const handle = h('div', {
      class: `reader-resize-handle is-${target}`,
      'data-resize-target': target,
      role: 'separator', tabindex: '0', 'aria-orientation': 'vertical',
      'aria-label': t(labelKey),
      'aria-valuemin': String(READER_RESIZE_MIN[target]),
      'aria-valuemax': String(this._readerWidthMaxFor(target, eff, avail, outlineVisible)),
      'aria-valuenow': String(eff[target]),
      onpointerdown: (e) => this._onReaderHandlePointerDown(target, e, handle),
      onpointermove: (e) => this._onReaderHandlePointerMove(e, handle),
      onpointerup: (e) => this._onReaderHandlePointerUp(e, handle),
      onpointercancel: (e) => this._onReaderHandlePointerUp(e, handle),
      onlostpointercapture: (e) => this._onReaderHandlePointerUp(e, handle),
      onkeydown: (e) => this._onReaderHandleKey(target, e, handle),
      ondblclick: () => { if (this._readerHandles?.[target] === handle) this.resetReaderWidth(target); },
    });
    bind(handle, 'aria-label', () => t(labelKey));
    (opts.stagedHandles || this._readerHandles)[target] = handle;
    return handle;
  }
  onDestroy() { this._cleanupObservers(); }
  _cleanupObservers() {
    for (const obs of this._observers) { try { obs.disconnect(); } catch { /* already gone */ } }
    this._observers.clear();
    this._removalObserver?.disconnect?.();
    this._removalObserver = null;
    this._teardownReaderMediaQuery();
    this._endReaderDrag();
    // _readerHandles is intentionally left alone here: it is reset in
    // render() when the old nodes are actually replaced (and handlers
    // guard on handle identity + destroyed, so a torn-down page is
    // inert). Clearing it here detached still-mounted handles from
    // their aria/CSS updates after a failed reload.
  }
  _track(observer) { this._observers.add(observer); return observer; }
  // Outline entries from the mounted prose. Headings keep their server id;
  // missing ids get `doc-h-{n}` names that cannot collide with existing ids
  // on the page or with each other.
  // Which headings feed the Contents outline. Research documents keep h2/h3; a leaf
  // whose bodies start at h1 (SQLite documents) overrides this.
  outlineSelector(env, content) { return 'h2, h3'; } // eslint-disable-line no-unused-vars
  // Options for the prose() mount. ```mermaid fences render as diagram cards everywhere;
  // the card sits beside the fence's own <pre>, which stays in the DOM, so annotation
  // anchors are unaffected. A subclass may pass `{ mermaid: false }` to keep raw code.
  proseOptions(env) { return {}; } // eslint-disable-line no-unused-vars
  outlineOf(content, extraRoot, selector = 'h2, h3') {
    const items = [];
    if (!content?.querySelectorAll) return items;
    const used = new Set();
    const collect = (root) => {
      if (!root) return;
      if (root.nodeType === 1 && root.getAttribute?.('id')) used.add(root.getAttribute('id'));
      for (const child of root.childNodes || []) collect(child);
    };
    collect(content);
    // render() builds detached and passes its staging root, so ids from
    // the still-visible old tree do not shift the generated heading ids.
    collect(extraRoot || this.node);
    let n = 0;
    for (const el of content.querySelectorAll(selector)) {
      const existing = el.id || el.getAttribute?.('id');
      if (existing) el.id = existing;
      if (!existing) {
        let candidate;
        do { candidate = `doc-h-${++n}`; } while (used.has(candidate));
        el.id = candidate;
        el.setAttribute?.('id', candidate);
      }
      used.add(el.id);
      items.push({ id: el.id, text: el.textContent, level: String(el.tagName).toUpperCase() === 'H3' ? 3 : 2, el });
    }
    // Callers commit this._outlineItems at swap time; staging builds locals.
    return items;
  }
  _outlineExtra(env, content, mount) {
    try { return this.outlineExtra(env, content, mount); } catch { return null; }
  }
  outlineLinks(items, href) {
    return h('ul', { class: 'outline' }, items.map(o =>
      h('li', { 'data-level': o.level }, h('a', { href, 'data-target': o.id, onclick: (e) => { e.preventDefault(); o.el.scrollIntoView?.({ behavior: 'smooth', block: 'start' }); } }, o.text))));
  }
  wireOutline(items, sideNav) {
    if (typeof IntersectionObserver !== 'function' || !items.length || !sideNav?.querySelectorAll) return null;
    const links = new Map();
    for (const a of sideNav.querySelectorAll('a')) links.set(a.getAttribute('data-target'), a);
    const visible = new Set();
    const observer = new IntersectionObserver((entries) => {
      for (const entry of entries) (entry.isIntersecting ? visible.add(entry.target.id) : visible.delete(entry.target.id));
      const first = items.find(o => visible.has(o.id));
      if (!first) return;
      for (const [id, a] of links) (id === first.id ? a.setAttribute('aria-current', 'location') : a.removeAttribute('aria-current'));
    }, { rootMargin: '-72px 0px -65% 0px' });
    for (const o of items) observer.observe(o.el);
    return this._track(observer);
  }
  // Wait until nothing unsent remains in the live (old) tree. Listens for
  // input/blur/close/click and polls as a backstop; resolves false when
  // this render went stale (a newer reload supersedes, or destroyed).
  _waitForUnsentClear(stale) {
    if (!hasUnsentInput(this.node)) return Promise.resolve(!stale());
    const d = docOf(this.node);
    return new Promise((resolve) => {
      let done = false;
      const cleanups = [];
      // While the swap is held, say so at the top of the annotation panel
      // (a collapsed reply fold would otherwise hide the saved draft
      // indefinitely, with no indication). Clicking the line opens the
      // holding fold and focuses its box (or focuses the composer).
      let pausedLine = null;
      let pausedBtn = null;
      const removePausedLine = () => {
        try { pausedLine?.remove?.(); } catch { /* headless */ }
        pausedLine = null;
        pausedBtn = null;
      };
      const syncPausedLine = () => {
        const holder = unsentHolder(this.node, d);
        const panel = qsaAll(this.node, '.annotation-panel')[0] || null;
        if (!holder || !panel) { removePausedLine(); return; }
        // Real DOM nodes expose parentNode (never `parent`, a shim-only
        // property): checking `.parent` here recreated the line on every
        // poll tick and detached the focused button within ~200ms. The
        // line is created once per holder and only its text is updated
        // when the holder kind changes; it is never replaced while
        // connected under the panel.
        if (!pausedLine || pausedLine.parentNode !== panel) {
          removePausedLine();
          pausedBtn = h('button', {
            type: 'button', class: 'btn small ghost annotation-updates-paused-btn',
            onclick: () => {
              const hNow = unsentHolder(this.node, d);
              if (!hNow) return;
              const thread = hNow.textarea.closest?.('.annotation-thread');
              if (thread) { thread.open = true; thread.setAttribute?.('open', ''); }
              if (hNow.kind === 'reply') {
                try { hNow.fold.open = true; } catch { /* headless */ }
                hNow.fold.setAttribute?.('open', '');
              }
              try { hNow.textarea.focus?.(); } catch { /* headless */ }
            },
          });
          pausedLine = h('div', { class: 'annotation-updates-paused', role: 'status', 'aria-live': 'polite' }, pausedBtn);
          if (panel.insertBefore) panel.insertBefore(pausedLine, panel.firstChild || null);
          else panel.append(pausedLine);
        }
        const key = holder.kind === 'composer' ? 'ann.updatesPausedComposer' : 'ann.updatesPaused';
        const text = t(key);
        if (pausedBtn && pausedBtn.textContent !== text) pausedBtn.textContent = text;
      };
      const finish = () => {
        if (done) return;
        done = true;
        clearInterval(timer);
        removePausedLine();
        for (const fn of cleanups) { try { fn(); } catch { /* headless */ } }
        resolve(!stale());
      };
      const check = () => {
        if (done) return;
        if (stale() || this.node?.isConnected === false) { finish(); return; }
        syncPausedLine();
        if (!hasUnsentInput(this.node, d)) finish();
      };
      const on = (target, type) => {
        try {
          target?.addEventListener?.(type, check);
          cleanups.push(() => target?.removeEventListener?.(type, check));
        } catch { /* headless */ }
      };
      on(d, 'input'); on(d, 'focusout'); on(d, 'click'); on(d, 'change');
      on(this.node, 'input'); on(this.node, 'focusout');
      const composer = d ? composerOf(d) : null;
      for (const c of d ? qsaAll(d?.body || d, '.annotation-composer') : []) { on(c, 'input'); on(c, 'click'); }
      // Direct listeners on the current fields: non-bubbling test shims
      // dispatch on the element itself.
      for (const el of qsaAll(this.node, 'textarea, input')) { on(el, 'input'); on(el, 'blur'); }
      if (composer) for (const el of qsaAll(composer, 'textarea, input')) { on(el, 'input'); on(el, 'blur'); }
      const timer = setInterval(check, 50);
      check();
    });
  }
  // Build one render into LOCALS (never instance fields). After EVERY await
  // the generation is re-checked before anything is read: a stale render
  // captures nothing and writes nothing. Hook-written subclass fields are
  // captured into `stagedHook` only while this render is still current and
  // committed at swap time.
  async _stageRender(env, stale, captureHook) {
    const staging = h('div');
    appendNodes(staging, await this.header(env));
    if (stale()) return null;
    captureHook();
    appendNodes(staging, await this.versionToolbar(env));
    if (stale()) return null;
    captureHook();
    // Exactly one prose() mount per load: chunked KaTeX sees a single tree.
    const content = prose(this.htmlOf(env), this.proseClass(env), this.proseOptions(env));
    const layout = this.anchorLayoutOf(env);
    if (layout) { content.setAttribute?.('data-anchor-layout', String(layout)); if (content.dataset) content.dataset.anchorLayout = String(layout); }
    const items = this.outlineOf(content, staging, this.outlineSelector(env, content));
    const topCards = await this.placeCards(env, content);
    if (stale()) return null;
    captureHook();
    const here = this.hereHref(env);
    const key = this.outlineStoreKey();
    const outlineState = { hidden: items.length ? Boolean(store.get(key, false)) : false };
    const hasOutline = items.length > 0;
    const sideOutline = items.length
      ? h('nav', { class: 'outline-side' }, bindText(h('h2', null), 'core.doc.contents'), this.outlineLinks(items, here), this._outlineExtra(env, content, 'side'))
      : h('div', { class: 'outline-side' });
    bind(sideOutline, 'aria-label', () => t('core.doc.contentsAria'));
    const foldOutline = items.length
      ? h('details', { class: 'outline-fold' }, bindText(h('summary', null), 'core.doc.contents'), ' ', h('span', { class: 'count' }, String(items.length)), this.outlineLinks(items, here), this._outlineExtra(env, content, 'fold'))
      : null;
    const main = h('article', { class: 'discussion-main doc-main' }, foldOutline, topCards || null, content);
    const resizeKey = this.resizableReaderStoreKey();
    let newWidths = null;
    const stagedHandles = {};
    let outlineHandle = null, annotationsHandle = null;
    const readerOpts = { hidden: outlineState.hidden, hasOutline, resizable: Boolean(resizeKey) };
    if (resizeKey) {
      newWidths = this._readerWidthsFromStore();
      const avail = this._readerAvailableWidth();
      const outlineVisible = hasOutline && !outlineState.hidden && this._readerOutlineViewportVisible();
      const handleOpts = { widths: newWidths, availableWidth: avail, outlineVisible, stagedHandles };
      // No outline in the document: emit no outline handle at all (the
      // reader carries is-no-outline and the CSS uses the 2-track grid).
      outlineHandle = items.length ? this._makeReaderResizeHandle('outline', handleOpts) : null;
      annotationsHandle = this._makeReaderResizeHandle('annotations', handleOpts);
    }
    const reader = h('div', { class: this._readerClassName(readerOpts) }, sideOutline, outlineHandle, main, annotationsHandle);
    let outlineToggle = null;
    if (items.length && this.outlineToggleEnabled(env)) {
      outlineToggle = h('button', {
        type: 'button', class: 'btn small ghost doc-outline-toggle', 'aria-pressed': String(!outlineState.hidden),
        onclick: () => {
          outlineState.hidden = !outlineState.hidden;
          this._outlineHidden = outlineState.hidden;
          store.set(key, outlineState.hidden);
          reader.setAttribute('class', this._readerClassName({ hidden: outlineState.hidden, hasOutline, resizable: Boolean(resizeKey) }));
          outlineToggle.setAttribute('aria-pressed', String(!outlineState.hidden));
          outlineToggle.textContent = t(outlineState.hidden ? 'core.doc.showContents' : 'core.doc.hideContents');
          this._syncReaderResize();
        },
      }, t(outlineState.hidden ? 'core.doc.showContents' : 'core.doc.hideContents'));
      bind(outlineToggle, 'text', () => t(outlineState.hidden ? 'core.doc.showContents' : 'core.doc.hideContents'));
      reader.insertBefore ? reader.insertBefore(outlineToggle, reader.firstChild) : main.append(outlineToggle);
    }
    staging.append(reader);
    appendNodes(staging, await this.extraPanels(env, { content, reader, main, node: staging }));
    if (stale()) return null;
    captureHook();
    return { staging, content, reader, main, items, hasOutline, outlineState, outlineToggle, resizeKey, newWidths, stagedHandles, key, sideOutline };
  }
  async render(env, token) {
    // Swap-after-math: on a reload of an already-rendered page the new
    // tree is built detached and its prose math is awaited (capped)
    // before it replaces the old tree, so the page never collapses to its
    // pre-KaTeX height mid-reload. First loads keep painting immediately:
    // nobody is scrolled into an unpainted page yet. A reload additionally
    // waits, uncapped, while the user has unsent input in the live tree.
    const gen = token ?? this.generation;
    const stale = () => this.destroyed || gen !== this.generation;
    const isReload = this._content != null && (this.node?.childNodes?.length || 0) > 0;
    // Armed reload/history restore (ctx.scrollRestore, set by research.js
    // only on a true reload of the boot route or a back/forward): the
    // first load waits for prose math (capped) like an in-place reload
    // does, then carries the snapshot anchor into _pendingAnchor so the
    // annotator mount re-applies it. In-place reloads keep their own
    // anchorNow path untouched.
    const scrollRestoreSnap = !isReload && !this._scrollRestoreDone ? this.ctx?.scrollRestore?.snapshot : null;
    this._scrollRestoreVersion = this.contentVersionOf(env);
    // Subclass hook fields staged during the build, committed only at swap.
    const HOOK_KEYS = ['_headings', '_decisionCards', '_recordSlots', '_decisionError', '_flashSlot', '_diffSlot', '_diffError', '_toggleDiff', '_versionWrap', '_recordError', '_evParts', '_evPartsEnv', '_reviewPanel', '_stagedKeyState', '_stagedBundle', '_stagedBundleWarnings'];
    // Staged fields that commit onto a differently-named live field at swap
    // time only (Plan's keyState/bundle): a superseded render that sets
    // them late must never rewire the fresh page's live fields. The alias
    // commit is skipped when nothing was staged (undefined).
    const HOOK_COMMIT = { _stagedKeyState: 'keyState', _stagedBundle: 'bundle', _stagedBundleWarnings: 'bundleWarnings' };
    const preHook = {};
    for (const k of HOOK_KEYS) preHook[k] = this[k];
    for (const target of Object.values(HOOK_COMMIT)) preHook[target] = this[target];
    const stagedHook = {};
    const captureHook = () => { for (const k of HOOK_KEYS) stagedHook[k] = this[k]; };
    const langNow = () => { try { return getLang(); } catch { return null; } };
    // Restage on ANY language change during staging, counted by change
    // events (not locale equality): en->zh->en during one staging returns
    // to the start locale, but the intermediate switch pruned the staged
    // tree's live bindings, so its labels are stale either way.
    let langChanges = 0;
    let unsubscribeLang = null;
    try {
      if (typeof onLangChange === 'function') unsubscribeLang = onLangChange(() => { langChanges += 1; });
    } catch { unsubscribeLang = null; }
    try {
      let langAtStart = langNow();
      let langMark = langChanges;
      let built = null;
      for (;;) {
        built = await this._stageRender(env, stale, captureHook);
        if (!built || stale()) return;
        if (isReload && this.node?.isConnected === false) return;
        if (isReload || scrollRestoreSnap) {
          await awaitMathWithTimeout(Promise.allSettled(collectMathPromises(built.staging)));
          if (stale()) return;
          if (isReload) {
            if (this.node?.isConnected === false) return;
            const cleared = await this._waitForUnsentClear(stale);
            if (!cleared || stale()) return;
            if (this.node?.isConnected === false) return;
          }
        }
        // Language switched while staging/waiting: the staged tree holds
        // unbound labels in the old language. Discard and re-render the
        // same data in the current language.
        const langNowVal = langNow();
        const langMoved = langChanges !== langMark
          || (langAtStart !== null && langNowVal !== null && langNowVal !== langAtStart);
        if (langMoved) {
          langAtStart = langNowVal;
          langMark = langChanges;
          built = null;
          continue;
        }
        break;
      }
      const { staging, content, reader, main, items, hasOutline, outlineState, outlineToggle, resizeKey, stagedHandles, key, sideOutline } = built;
      let newWidths = built.newWidths;
      // An outline toggle or width drag during the waits persisted to the
      // store but not to this staged tree: refresh both from the store.
      if (items.length) {
        outlineState.hidden = Boolean(store.get(key, false));
        reader.setAttribute('class', this._readerClassName({ hidden: outlineState.hidden, hasOutline, resizable: Boolean(resizeKey) }));
        if (outlineToggle) {
          outlineToggle.setAttribute('aria-pressed', String(!outlineState.hidden));
          outlineToggle.textContent = t(outlineState.hidden ? 'core.doc.showContents' : 'core.doc.hideContents');
        }
      }
      if (resizeKey) newWidths = this._readerWidthsFromStore();
      // Capture reading position, fold state and lost-focus target NOW, at
      // swap time: the old page still has correct heights, and a user
      // scroll during the waits must not be snapped back.
      const anchorNow = isReload ? captureScrollAnchor(this._content || this.node) : null;
      // A compare panel opened on the live page during the wait must
      // survive the swap (same carry-over as the ?diff=1 param). Ask the
      // live tree itself: this._diffSlot, and even the slot captured at
      // render start, may already point at a detached staged slot (a
      // superseded reload's staging repoints it before this one starts).
      const diffOpenNow = isReload && Boolean(this.node?.querySelector?.('.discussion-diff'));
      const detailsState = isReload ? captureDetailsState(this.node) : null;
      const lostFocus = isReload ? captureLostFocus(this.node) : null;
      if (detailsState) applyDetailsState(staging, detailsState);
      // Swap (synchronous): the old tree stays mounted until its
      // replacement is fully ready; only now are observers torn down and
      // nodes replaced, widths applied, shared nodes placed, and the
      // scroll position restored in the same frame.
      this._cleanupObservers();
      clear(this.node);
      const pageClass = this.pageClass(env);
      if (pageClass) this.node.setAttribute('class', `page doc-page ${pageClass}`.trim());
      while (staging.firstChild) this.node.append(staging.firstChild);
      this._content = content;
      this._reader = reader;
      this._main = main;
      this._outlineItems = items;
      this._outlineHidden = outlineState.hidden;
      this._readerHasOutline = hasOutline;
      if (resizeKey) { this._readerHandles = stagedHandles; this._readerWidths = newWidths; }
      for (const k of HOOK_KEYS) {
        if (!(k in stagedHook)) continue;
        const target = HOOK_COMMIT[k];
        if (target) {
          if (stagedHook[k] === undefined) continue;
          // Plan tabs: pressing [ / ] during the wait moved the LIVE
          // rail; carry its current index into the committed keyState
          // (step re-activates the staged rail's tab, so the visible
          // selection matches the carried index).
          if (k === '_stagedKeyState' && this.keyState && stagedHook[k]
            && typeof this.keyState.index === 'number' && Number.isFinite(this.keyState.index)) {
            const staged = stagedHook[k];
            if (typeof staged.step === 'function' && staged.index !== this.keyState.index) {
              try { staged.step(this.keyState.index - staged.index); } catch { staged.index = this.keyState.index; }
            } else staged.index = this.keyState.index;
          }
          this[target] = stagedHook[k];
        }
        else this[k] = stagedHook[k];
      }
      this._pendingLostFocus = lostFocus;
      // Annotator cards mount after the swap (AnnotatableDocPage.mount):
      // their folds do not exist in the staged tree yet, so the mount
      // re-applies this state once the panel is in place.
      this._pendingDetailsState = detailsState;
      // The annotator panel mounts after the swap and can change the
      // layout (the stacked narrow reader especially): the anchor is
      // re-applied once right after mount, when the panel is in place.
      // _pendingAnchor is strictly the in-place-reload anchor: an armed
      // boot restore goes through ctx.scrollRestore.reapply() at mount.
      this._pendingAnchor = isReload ? anchorNow : null;
      this._scrollRestoreHandle = scrollRestoreSnap ? (this.ctx?.scrollRestore || null) : null;
      this._pendingDiffOpen = diffOpenNow;
      this._mathReady = content._mathReady || null;
      if (resizeKey) {
        this._syncReaderResize();
        this._setupReaderMediaQuery();
        // Re-clamp (without persisting) when the reader itself changes size.
        if (typeof ResizeObserver === 'function') {
          try {
            const resizeObserver = new ResizeObserver(() => { if (!this.destroyed) this._syncReaderResize(); });
            resizeObserver.observe(reader);
            this._track(resizeObserver);
          } catch { /* window resize still leaves the load-time clamp */ }
        }
      }
      this.beforeAnchorRestore();
      if (isReload) restoreScrollAnchor(anchorNow, content);
      if (items.length) this.wireOutline(items, sideOutline);
      if (typeof MutationObserver === 'function' && document.body) {
        this._removalObserver = new MutationObserver(() => { if (!this.node.isConnected) this._cleanupObservers(); });
        try { this._removalObserver.observe(document.body, { childList: true, subtree: true }); this._track(this._removalObserver); } catch { this._removalObserver = null; }
      }
      if (stale()) return;
      await this.afterMount(env, content);
      if (stale()) return;
      await this.mount(env, content, gen);
    } catch (e) {
      // A staging failure while still current restores the live page's
      // hook fields; a stale render touches nothing.
      if (!stale()) {
        for (const k of HOOK_KEYS) this[k] = preHook[k];
        for (const target of Object.values(HOOK_COMMIT)) this[target] = preHook[target];
      }
      throw e;
    } finally {
      try { unsubscribeLang?.(); } catch { /* headless */ }
    }
  }
}

export const DocPage = DocumentReaderPage;

export class VersionedDocPage extends DocPage {
  annotationOf(env) { return annotationOf(env); }
  versionsOf(env) {
    const ann = this.annotationOf(env);
    return ann.versions || env?.versions || [];
  }
  versionSeqOfEnv(env) {
    const ann = this.annotationOf(env);
    return ann.versionSeq ?? ann.version_seq ?? env?.versionSeq ?? env?.version_seq ?? null;
  }
  // Is the shown body one of the recorded versions? Absent means the legacy
  // methodology payload, where the shown version is always recorded.
  currentRecordedOf(env) {
    const ann = this.annotationOf(env);
    if (typeof ann.currentRecorded === 'boolean') return ann.currentRecorded;
    return true;
  }
  latestSeqOf(env) {
    const seqs = this.versionsOf(env).map(v => versionSeqOf(v)).filter(s => s !== null && s !== undefined);
    return seqs.length ? seqs[seqs.length - 1] : null;
  }
  // Override point: label for one version row {version_seq}. seq may also be
  // the string 'current' (handled by the selector, not here).
  versionLabel(v, env) {
    const seq = versionSeqOf(v);
    const count = v.annotation_count || 0;
    if (v.source === 'external_edit') return t('core.doc.versionExternal', { seq, count });
    const base = seq === this.versionSeqOfEnv(env)
      ? t('core.doc.versionCurrent', { seq })
      : t('core.doc.versionHistorical', { seq });
    return base + (count ? t('core.doc.versionAnnotations', { count }) : '');
  }
  // Override point: hash href showing version `seq` (number) or the
  // unrecorded current body ('current'). Default: current hash minus its
  // query, plus ?v={seq} (no v for 'current' — the plain page is current).
  hrefForVersion(seq, env) { // eslint-disable-line no-unused-vars
    let base = '';
    try { base = String(globalThis.location?.hash || '').split('?')[0]; } catch { base = ''; }
    if (!base.startsWith('#')) base = '#';
    return seq === 'current' ? base : `${base}?v=${enc(seq)}`;
  }
  // Override point: hash href to one annotation (prefer its own version).
  hrefForAnnotation(ann, env) {
    const seq = ann.version_seq ?? ann.versionSeq ?? this.versionSeqOfEnv(env) ?? 'current';
    let base;
    try { base = String(this.hrefForVersion(seq, env)).split('?')[0]; } catch { base = '#'; }
    const ref = ann.address || ann.label || ann.id;
    return `${base}?ann=${enc(ref)}`;
  }
  // Override point: diff adapter for diff-view.js. Default reproduces the
  // legacy discussions diff when a doc id is known; Overview leaves supply
  // the documents/{kind}/{ident}/diff endpoint instead.
  diffAdapter(env) {
    const ann = this.annotationOf(env);
    const docId = ann.docId || ann.doc_id || env?.doc_id || env?.docId;
    if (!docId) return null;
    return {
      cacheKey: String(docId),
      offerCurrent: this.currentRecordedOf(env) === false,
      currentSha: ann.sha256 || env?.sha256 || '',
      hrefForVersion: (seq) => seq === 'current' ? this.hrefForVersionForDiff('current', env) : this.hrefForVersionForDiff(Number(seq), env),
      fetchDiff: async (from, to) => (await this.ctx.api(`/projects/${enc(this.ctx.project)}/discussions/docs/${enc(docId)}/diff`, { from, to })).data,
    };
  }
  hrefForVersionForDiff(seq, env) { return this.hrefForVersion(seq, env); }
  toolbarExtra(env) { return null; } // eslint-disable-line no-unused-vars
  versionToolbar(env) {
    const ann = this.annotationOf(env);
    const versions = this.versionsOf(env);
    const recorded = this.currentRecordedOf(env);
    if (!versions.length && recorded) return null;
    const shown = this.versionSeqOfEnv(env);
    const wrap = h('div', { class: 'doc-version-toolbar' });
    const entries = versions.map(v => ({ value: String(versionSeqOf(v)), label: () => this.versionLabel(v, env) }));
    if (!recorded) entries.push({ value: 'current', label: () => t('core.doc.currentNotRecorded') });
    const select = h('select', {
      onchange: (e) => {
        const value = e.target.value;
        const href = value === 'current' ? this.hrefForVersion('current', env) : this.hrefForVersion(Number(value), env);
        try { globalThis.location.hash = href; } catch { /* headless */ }
      },
    }, entries.map(entry => {
      const selected = shown !== null && shown !== undefined ? entry.value === String(shown) : entry.value === 'current';
      const opt = h('option', { value: entry.value, ...(selected ? { selected: true } : {}) }, entry.label());
      bind(opt, 'text', entry.label);
      return opt;
    }));
    bind(select, 'aria-label', () => t('core.doc.versionAria'));
    const diffSlot = h('div', { class: 'doc-diff-slot' });
    const diffError = h('p', { class: 'doc-diff-error', role: 'alert' });
    this._diffSlot = diffSlot;
    this._diffError = diffError;
    const toggleDiff = () => {
      const existing = diffSlot.querySelector?.('.discussion-diff');
      if (existing) { existing.destroy?.(); existing.remove(); return; }
      const docLike = {
        versions, versionSeq: shown ?? this.latestSeqOf(env),
        doc_id: ann.docId || ann.doc_id || env?.doc_id, docId: ann.docId || ann.doc_id || env?.doc_id,
        sha256: ann.sha256 || env?.sha256 || '', currentRecorded: recorded,
      };
      const adapter = this.diffAdapter(env);
      diffView(this.ctx, docLike, diffSlot, adapter).catch(e => { diffError.textContent = e.message || String(e); });
    };
    this._toggleDiff = toggleDiff;
    const canDiff = versions.length >= 2 || (!recorded && versions.length >= 1);
    const diffBtn = canDiff ? bindText(h('button', { type: 'button', class: 'btn small', onclick: toggleDiff }), 'core.doc.diffButton') : null;
    const elsewhere = versions.filter(v => versionSeqOf(v) !== shown && v.source !== 'external_edit' && (v.annotation_count || 0) > 0);
    const note = elsewhere.length ? h('p', { class: 'doc-version-notes small muted' },
      bindText(h('span', null), 'core.doc.annotationsStayOnVersion'),
      elsewhere.map((v, i) => {
        const seq = versionSeqOf(v);
        const a = h('a', { href: this.hrefForVersion(seq, env) }, t('core.doc.versionWithAnnotations', { seq, count: v.annotation_count }));
        bind(a, 'text', () => t('core.doc.versionWithAnnotations', { seq, count: v.annotation_count }));
        return [i ? ' · ' : null, a];
      })) : null;
    const extra = this.toolbarExtra(env);
    wrap.append(...[
      h('label', null, bindText(h('span', null), 'core.doc.versionLabel'), select),
      diffBtn,
      extra,
      diffError,
      note,
      diffSlot,
    ].filter(Boolean));
    this._versionWrap = wrap;
    return wrap;
  }
  afterMount(env, content) { // eslint-disable-line no-unused-vars
    const carryDiff = this._pendingDiffOpen === true;
    this._pendingDiffOpen = false;
    if ((this.ctx?.params?.get?.('diff') === '1' || carryDiff) && this._toggleDiff) this._toggleDiff();
  }
}

export class AnnotatableDocPage extends VersionedDocPage {
  capabilitiesOf(env) {
    const ann = this.annotationOf(env);
    return ann.capabilities || env?.capabilities || {};
  }
  readonlyOf(env) {
    const caps = this.capabilitiesOf(env);
    return caps.annotate === false || caps.readonly === true;
  }
  // --- override points ------------------------------------------------------
  writeBase() { return `/projects/${enc(this.ctx.project)}/discussions`; }
  followupWriteBase() { return `/projects/${enc(this.ctx.project)}/discussions`; }
  createPath(env) { // eslint-disable-line no-unused-vars
    const ann = this.annotationOf(env);
    return `docs/${ann.docId || ann.doc_id}/annotations`;
  }
  createBodyExtra(body, env) {
    const seq = this.annotationOf(env)?.versionSeq;
    return Number.isInteger(seq) ? {versionSeq: seq} : {};
  }
  annPath(ann, action, env) { return `annotations/${ann.id}${action ? `/${action}` : ''}`; } // eslint-disable-line no-unused-vars
  // "Ask now" publishes straight away on the discussions docs route, even
  // on leaves whose creates go to another base (Overview documents):
  // askPath names the route and askWrite posts to it on the follow-ups base.
  askPath(env) { // eslint-disable-line no-unused-vars
    const ann = this.annotationOf(env);
    const id = ann.docId || ann.doc_id || env?.doc_id || env?.docId;
    return id ? `docs/${id}/asks` : null;
  }
  askWrite() { return makeWrite(this.ctx, this.followupWriteBase()); }
  labelFor(ann, env) { return ann.label || ann.id; } // eslint-disable-line no-unused-vars
  annotatorHrefFor(ref, env) { return null; } // eslint-disable-line no-unused-vars
  annotatorWrite(ann, action, env) { return makeWrite(this.ctx, this.followupWriteBase()); } // eslint-disable-line no-unused-vars
  recordVersionPath(env) { return 'versions'; } // eslint-disable-line no-unused-vars
  recordVersionBody(env) {
    const ann = this.annotationOf(env);
    return { expectedSha256: ann.sha256 || env?.sha256 || undefined };
  }
  makeWrite() { return makeWrite(this.ctx, this.writeBase()); }
  annotatorData(env) {
    const ann = this.annotationOf(env);
    return {
      ...ann,
      annotations: ann.annotations || env?.annotations || [],
      doc_id: ann.docId || ann.doc_id || env?.doc_id || env?.docId || null,
      sha256: ann.sha256 || env?.sha256 || null,
      versionSeq: this.versionSeqOfEnv(env),
      project_id: ann.project_id || env?.project_id || this.ctx.project,
      topic_docs: ann.topic_docs || env?.topic_docs || [],
      activeDraftBatch: ann.activeDraftBatch ?? env?.activeDraftBatch ?? null,
      batchActions: ann.batchActions || env?.batchActions || [],
      batches: ann.batches || env?.batches || [],
      // Per-thread signals use the current document’s activity buckets.
      annotationActivity: ann.annotationActivity ?? env?.annotationActivity ?? null,
      capabilities: this.capabilitiesOf(env),
    };
  }
  annotatorAdapter(env) {
    return {
      labelFor: (ann) => this.labelFor(ann, env),
      domIdFor: (ann) => ann.id,
      hrefFor: (ref) => this.annotatorHrefFor(ref, env),
      hrefForVersion: (seq) => this.hrefForVersion(seq, env),
      annPath: (ann, action) => this.annPath(ann, action, env),
      askPath: this.askPath(env),
      askWrite: this.askWrite(),
      createPath: this.createPath(env),
      createBodyExtra: (body) => this.createBodyExtra(body, env),
      writeFor: (ann, action) => this.annotatorWrite(ann, action, env),
      capabilities: this.capabilitiesOf(env),
    };
  }
  versionToolbar(env) {
    const node = super.versionToolbar(env);
    if (node) return node;
    // No versions to select, but recording (or editing) is offered: a toolbar
    // with just those buttons.
    const extra = this.toolbarExtra(env);
    if (!extra) return null;
    const wrap = h('div', { class: 'doc-version-toolbar' });
    wrap.append(extra);
    this._versionWrap = wrap;
    return wrap;
  }
  toolbarExtra(env) {
    const caps = this.capabilitiesOf(env);
    if (!caps.recordVersion) return null;
    const error = h('p', { class: 'doc-record-error', role: 'alert' });
    const button = bindText(h('button', {
      type: 'button', class: 'btn small doc-record-version',
      onclick: async () => {
        error.textContent = '';
        try {
          await this.makeWrite()(this.recordVersionPath(env), this.recordVersionBody(env));
          await this.reload();
        } catch (e) { error.textContent = e.message || String(e); }
      },
    }), 'core.doc.recordVersion');
    this._recordError = error;
    return h('span', { class: 'doc-record-version-slot' }, button, error);
  }
  annotationRowsOf(env) {
    const ann = this.annotationOf(env);
    return [...(ann.annotations || env?.annotations || []), ...(ann.carriedOpen || []), ...(ann.earlierOpen || [])];
  }
  resolveAnnotation(ref, env) { return resolveAnnotationRow(this.annotationRowsOf(env), ref); }
  // Scroll to the card for `ref` (address or legacy internal id); the card's
  // DOM id is the internal id. Returns the element or null.
  scrollToAnnotation(ref, env, { scroll = true } = {}) {
    const row = this.resolveAnnotation(ref, env);
    const el = findById(this.node, row?.id ?? ref);
    if (!el) return null;
    // A deep link lands expanded: open the card's folded thread (the
    // replies on an ordinary card, the whole segment on an ask card)
    // and let the annotator's toggle handler record + announce it.
    const thread = qsaAll(el, '.annotation-thread')[0] || null;
    if (thread && thread.open !== true && !thread.hasAttribute?.('open')) {
      try { thread.open = true; } catch { /* headless */ }
      thread.setAttribute?.('open', '');
      try {
        if (typeof thread.dispatchEvent === 'function' && typeof Event !== 'undefined') thread.dispatchEvent(new Event('toggle'));
        else thread.dispatch?.('toggle', {type: 'toggle'});
      } catch { try { thread.dispatch?.('toggle', {type: 'toggle'}); } catch { /* headless */ } }
    }
    // Armed reload restore owns scroll positioning: still expand the
    // located thread (param-driven state) but skip the competing jump.
    if (scroll) el.scrollIntoView?.({ behavior: 'smooth', block: 'center' });
    if (el.classList) {
      el.classList.remove('annotation-card-flash');
      el.classList.add('annotation-card-flash');
    }
    return el;
  }
  mount(env, content, token) {
    const generation = token ?? this.generation;
    // The tree may still be detached when this runs: first loads mount
    // before the router appends the node, and a silent (language-switch)
    // refresh appends only after the math wait. Retry until connected
    // (capped) instead of dropping the annotator on the floor.
    const started = Date.now();
    const attempt = () => {
      if (this.destroyed || generation !== this.generation) return;
      // The node this attempt would mount into was replaced by a newer
      // swap on this same page instance: stop, never mount the stale tree.
      if (this._content !== content) return;
      if (content.isConnected === false) {
        // Abandoned page: another view is the router's current one (a
        // discarded silent refresh never becomes nav.view; a navigation
        // away installs a different view). Stop retrying instead of
        // polling a detached tree for the full cap. Direct loads with no
        // router view (tests, late attach) keep retrying below.
        const current = nav?.view;
        const otherCurrent = Boolean(current && current.page && current.page !== this);
        const foreignCurrent = Boolean(current && !current.page && current.node && current.node !== this.node);
        if (otherCurrent || foreignCurrent) return;
        if (Date.now() - started < 10000) setTimeout(attempt, 16);
        return;
      }
      const data = this.annotatorData(env);
      const panel = annotate(content, data, this.makeWrite(), () => this.reload(), this.readonlyOf(env), this._reader, (m, o) => this.notify(m, o), this.annotatorAdapter(env));
      this.annotatorPanel = panel;
      const pendingDetails = this._pendingDetailsState;
      this._pendingDetailsState = null;
      if (pendingDetails) applyDetailsState(this.node, pendingDetails);
      const pendingFocus = this._pendingLostFocus;
      this._pendingLostFocus = null;
      if (pendingFocus) restoreLostFocus(this.node, pendingFocus);
      // Re-apply the swap-time anchor now that the annotator panel (and
      // the details state above) is in the layout: at narrow widths the
      // first restore ran before the panel mounted, when the maximum
      // scroll was far smaller, and clamped the reading position.
      // On the desktop layout the anchor rect is unchanged by the
      // panel, so this is a no-op scroll to the same offset.
      const pendingAnchor = this._pendingAnchor;
      this._pendingAnchor = null;
      // Armed boot restore: the handle captured at render time (null on
      // in-place reloads, where _pendingAnchor owns the restore). Prefer
      // the controller-backed reapply() — it honours the navigation token
      // and user cancellation the legacy anchor path knows nothing of.
      const srHandle = this._scrollRestoreHandle || (pendingAnchor ? null : this.ctx?.scrollRestore || null);
      const srSnap = srHandle?.snapshot || null;
      if (pendingAnchor) restoreScrollAnchor(pendingAnchor, content);
      else if (srHandle && typeof srHandle.reapply === 'function') {
        try { srHandle.reapply(); } catch { /* restoration is best-effort */ }
        // Secondary containers (incl. .annotation-panel by saved card)
        // ride along with the adaptive restore, now that annotate() has
        // mounted the panel into the layout.
        try { srHandle.restoreSecondary?.(this.node); } catch { /* best-effort */ }
      } else if (srSnap) {
        // Plain-object handle without a controller: legacy anchor path.
        restoreScrollAnchor({ y: srSnap.y || 0, key: srSnap.anchor?.key || null, top: srSnap.anchor?.top || 0, sectionPath: srSnap.anchor?.sectionPath, sectionRatio: srSnap.anchor?.sectionRatio }, content);
      }
      // Reload restore also carried the annotation panel's own scroll:
      // re-apply it by saved card (data-ann-id) or clamped pixels/ratio.
      // (Fallback path only; the reapply() branch restored it above.)
      const savedPanel = !pendingAnchor && srSnap && !(srHandle && typeof srHandle.reapply === 'function') ? srSnap.containers?.annotationPanel : null;
      if (savedPanel) {
        const panelEl = (panel?.nodeType === 1 ? panel : panel?.node) || qsaAll(content, '.annotation-panel')[0] || qsaAll(this.node, '.annotation-panel')[0];
        if (panelEl) {
          let target = null;
          const card = savedPanel.annId ? qsaAll(panelEl, '[data-ann-id]').find(c => String(c.getAttribute?.('data-ann-id')) === String(savedPanel.annId)) : null;
          const cardRect = rectOf(card);
          const panelRect = rectOf(panelEl);
          if (cardRect && panelRect) target = (panelEl.scrollTop || 0) + (cardRect.top - panelRect.top) - (savedPanel.offset || 0);
          else {
            const maxScroll = Math.max(0, (panelEl.scrollHeight || 0) - (panelEl.clientHeight || 0));
            target = savedPanel.maxScroll > 0 && maxScroll > 0 && Math.abs(maxScroll - savedPanel.maxScroll) / savedPanel.maxScroll > 0.5
              ? (savedPanel.ratio || 0) * maxScroll : (savedPanel.scrollTop || 0);
            target = Math.min(Math.max(target, 0), maxScroll);
          }
          try { panelEl.scrollTop = Math.max(0, target); } catch { /* headless */ }
        }
      }
      const ann = this.ctx?.params?.get?.('ann');
      if (ann && this._locatedAnnotation !== ann) {
        if (this.scrollToAnnotation(ann, env, { scroll: !srSnap })) this._locatedAnnotation = ann;
      }
      // Consume the boot restore now that the first mount finished:
      // later in-place reloads never re-apply its panel scroll or
      // suppress ?ann=/?rec=/?dq= landings (see _consumeScrollRestore).
      if (srHandle) this._consumeScrollRestore();
    };
    setTimeout(attempt, 0);
  }
}
