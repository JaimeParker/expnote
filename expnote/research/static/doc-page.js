// The shared document-page classes. Each class's contract is at its head; this
// module must not import pages.js, discussions.js or the Runs modules.
//
//   PageView (page-view.js)
//     DocumentReaderPage = DocPage: load, staged render and swap, outline, scroll restore
//       EditableDocPage = withEditing(DocumentReaderPage) (editable-doc-page.js)
//       PlainNotePage = withNoteReader(DocumentReaderPage) (pages.js)
//       VersionedDocPage: version selector and compare
//         AnnotatableDocPage = withAnnotations(VersionedDocPage): annotator, "Record this version"
//           MethodologyDocPage (discussions.js)
//           DocumentsApiPage = withEditing(AnnotatableDocPage) (editable-doc-page.js)
//             OverviewDocPage (pages.js): PlanDocPage, EvidenceDocPage,
//               NoteDocPage = withNoteReader(OverviewDocPage): ResultDocPage, AnalysisDocPage
//             SqliteDocPage (runs/doc-page.js)
//     RunsPage (runs/page.js): TemplatePage, BenchmarkPage, the list pages
//
// withEditing (editable-doc-page.js) is the in-place edit form; withNoteReader
// (pages.js) the note header, aside and image-review shell.
//
// ctx: router context {project, arg, kind, params.get(), api(path, params?,
// options?) -> envelope (.data payload), invalidateProject?, onToast?}.
// env: fetched payload; Overview payloads carry the annotation block at
// env.annotation, methodology payloads are the block (annotationOf hides it).
import { attachmentsSection, bindText, docFoot, h, prose, clear, store, invalidateProject, documentHref, scrollSpy } from '/research/ui.js';
import { annotate, annotationFeatures, readDocumentText } from '/research/annotator.js';
import { followAmendments } from '/research/amend-anchors.js';
import { diffView, versionSeqOf } from '/research/diff-view.js';
import { reviewReader } from '/research/image-viewer.js';
import { fetchJson } from '/research/request.js';
import { t, bind, getLang, onLangChange } from '/research/i18n-research.js';
import { nav } from '/research/nav.js';
import { PageView } from '/research/page-view.js';
import { splitter } from '/research/splitter.js';
import { captureScrollAnchor, MATH_READY_TIMEOUT_MS, rectOf, restoreScrollAnchor } from '/research/scroll-restore.js';

const enc = encodeURIComponent;
// Resizable reader columns, on pages whose family declares a `static
// readerResize` config. The handles are splitter.js separators; widths ride on
// the --reader-outline-w / --reader-annotations-w custom properties, set via
// the CSSOM on the reader element; the stored shape is {outline, annotations}
// under the config's storeKey. "annotations" is the side column (on the plan
// page, the rail and the annotations stacked). A config names:
// - storeKey: the localStorage key (each family its own);
// - outlineMinViewport: the viewport width from which the CSS shows the
//   outline track (below it there is no outline track to budget for);
// - sideMinViewport: the same for the side column (0: always budgeted);
// - defaults, min (and min.main, the main column's floor) and max widths;
// - sideLabelKey: the i18n key naming the side handle.
// Methodology and Overview documents share these numbers (research.css
// `.doc-reader.is-resizable`); they add only their storeKey.
export const DOCUMENT_READER_RESIZE = Object.freeze({
  outlineMinViewport: 1180,
  sideMinViewport: 0,
  defaults: { outline: 210, annotations: 368 },
  min: { outline: 160, annotations: 280, main: 420 },
  max: { outline: 480, annotations: 640 },
  sideLabelKey: 'core.doc.resizeAnnotations',
});
const READER_HANDLE_TRACK_W = 12;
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
// What the shown side columns may take: the reader less the main column's
// floor and one handle track per shown column.
function readerSideBudget(availableWidth, outlineVisible, sideVisible, config) {
  const avail = typeof availableWidth === 'number' ? availableWidth : NaN;
  if (!(Number.isFinite(avail) && avail > 0)) return Infinity;
  return avail - config.min.main - READER_HANDLE_TRACK_W * (Number(outlineVisible) + Number(sideVisible));
}
// Clamp desired column widths to the config's [min, max] and to the available
// reader width so the main column keeps at least config.min.main. Only the
// shown columns are budgeted. The side column shrinks first, then the
// outline; the minimums are kept even if the available width cannot
// satisfy all of them.
export function clampReaderWidths(widths = {}, availableWidth = Infinity, outlineVisible = true, sideVisible = true, config = DOCUMENT_READER_RESIZE) {
  const { defaults, min, max } = config;
  const budget = readerSideBudget(availableWidth, outlineVisible, sideVisible, config);
  let outline = clampReaderNum(readerWidthValue(widths, 'outline'), defaults.outline, min.outline, max.outline);
  let annotations = clampReaderNum(readerWidthValue(widths, 'annotations'), defaults.annotations, min.annotations, max.annotations);
  if (sideVisible && (outlineVisible ? outline : 0) + annotations > budget) {
    annotations = Math.max(min.annotations, Math.min(annotations, budget - (outlineVisible ? outline : 0)));
  }
  if (outlineVisible && outline + (sideVisible ? annotations : 0) > budget) {
    outline = Math.max(min.outline, Math.min(outline, budget - (sideVisible ? annotations : 0)));
  }
  return { outline, annotations };
}
function appendNodes(parent, value) {
  if (!value) return;
  for (const node of Array.isArray(value) ? value : [value]) {
    if (node) parent.append(node);
  }
}
// A static list declared on any class of `ctor`'s chain, base classes first, each
// name once (a class lists only its own additions).
function staticListOf(ctor, name) {
  const lists = [];
  for (let c = ctor; c && c !== Function.prototype; c = Object.getPrototypeOf(c)) {
    if (Object.prototype.hasOwnProperty.call(c, name)) lists.unshift(c[name] || []);
  }
  return [...new Set(lists.flat())];
}
// A static object declared on any class of `ctor`'s chain, merged base first (a
// class names only what it changes).
function staticObjectOf(ctor, name) {
  const parts = [];
  for (let c = ctor; c && c !== Function.prototype; c = Object.getPrototypeOf(c)) {
    if (Object.prototype.hasOwnProperty.call(c, name)) parts.unshift(c[name] || {});
  }
  return Object.assign({}, ...parts);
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
// mid-reload. The reading position is restored by anchor (scroll-restore.js:
// the topmost visible block/heading keeps its viewport offset, falling back
// to the numeric scrollY), in the same frame as the swap.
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
// Stable <details> key: its own id, else owning card/slot id + class + ordinal
// within that scope, falling back to class + summary text + ordinal.
function detailsStateKey(el, counts) {
  const id = el?.getAttribute?.('id');
  if (id) return `#${id}`;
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
  // Staged hook fields. A render is built detached (_stageRender), and its hooks
  // (header, versionToolbar, placeCards, extraPanels) may write fields onto the page
  // while they run. Each class lists the fields its own hooks write in `stagedFields`
  // (collected up the class chain). While the render is current they are captured
  // after every await, written back at swap time by commitStaged(), and put back as
  // they were when a current render fails. `committedFields` names the live fields a
  // commitStaged() override sets from staged values; a failed render restores them too.
  static stagedFields = [];
  static committedFields = [];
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
    this._readerMediaQueries = []; // [{mq, handler}], one per breakpoint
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
  // Leaving the page (or closing the tab) would lose that text, so the router asks first.
  isDirty() { return this.hasUnsentInput(); }
  // At swap time: the values this render's hooks staged (field name -> value) become
  // the page's. A class whose staged value lands on a differently named live field
  // overrides this (PlanDocPage).
  commitStaged(staged) { Object.assign(this, staged); }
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
  // Notices about the shown version, placed under the version toolbar.
  versionBanners(env) { return null; } // eslint-disable-line no-unused-vars
  // The reader reads inside the image-review shell (viewer dock, and a shortcut to the
  // page's review: {target, label} or {href, label}). The render applies it after
  // extraPanels, so the shortcut may point at a node the page built there.
  reviewShell(env) { return false; } // eslint-disable-line no-unused-vars
  reviewShortcut(env) { return null; } // eslint-disable-line no-unused-vars
  // The rows of the card under the text (`docFoot`), in order. A page family adds its own
  // around the files kept with the page.
  footSections(env, { attachments }) { return [attachments]; } // eslint-disable-line no-unused-vars
  // The files kept with the page (`attachments.listing`); the render places them at
  // the end of the reading column, under the document text.
  attachmentsOf(env) { return env?.attachments; }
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
  // The content version the router gives the scroll restore (research.js): the one the
  // last render recorded, else the payload's.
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
  // Whether the Contents outline is hidden is kept per reader family, under the
  // family's declared `static docKind`. A family whose key changed names the old full
  // key in `static legacyOutlineStoreKey`; it is read once.
  outlineStoreKey() {
    if (typeof this.opts.outlineStoreKey === 'function') return this.opts.outlineStoreKey();
    if (this.opts.outlineStoreKey) return this.opts.outlineStoreKey;
    return `doc.outlineHidden.${this.constructor.docKind || 'doc'}`;
  }
  _storedOutlineHidden(key) {
    return Boolean(store.get(key, false, { was: this.constructor.legacyOutlineStoreKey || null }));
  }
  outlineToggleEnabled(env) { return true; } // eslint-disable-line no-unused-vars
  // Non-null (a family's `static readerResize`, see DOCUMENT_READER_RESIZE)
  // gives the reader draggable columns; the default is fixed columns.
  readerResizeConfig() { return this.constructor.readerResize || null; }
  _readerClassName(opts) {
    const resizable = this.readerResizeConfig();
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
  // The viewport is at one of the config's CSS breakpoints (0: always).
  _viewportAtLeast(width) {
    if (!width) return true;
    const viewport = globalThis.innerWidth || globalThis.window?.innerWidth || 0;
    const byViewport = typeof viewport === 'number' && viewport > 0 ? viewport >= width : null;
    let byMediaQuery = null;
    try {
      const mq = globalThis.matchMedia?.(`(min-width: ${width}px)`) || globalThis.window?.matchMedia?.(`(min-width: ${width}px)`);
      if (mq && typeof mq.matches === 'boolean') byMediaQuery = mq.matches;
    } catch { byMediaQuery = null; }
    // Both signals describe the same CSS breakpoint; requiring both keeps
    // the budget honest in a real browser (scrollbar edge) and under test
    // shims that stub only one of them.
    if (byViewport !== null && byMediaQuery !== null) return byViewport && byMediaQuery;
    return byViewport ?? byMediaQuery ?? true;
  }
  // The outline track is only budgeted/shown when the CSS shows it: the
  // document has an outline, it is not hidden, and the viewport is at the
  // config's outline breakpoint (below it the outline is a fold in main).
  _readerOutlineVisible() {
    return this._readerHasOutline && !this._outlineHidden && this._viewportAtLeast(this.readerResizeConfig().outlineMinViewport);
  }
  // The side column sits beside the document (below its breakpoint it is under it).
  _readerSideVisible() { return this._viewportAtLeast(this.readerResizeConfig().sideMinViewport); }
  _effectiveReaderWidths() {
    const config = this.readerResizeConfig();
    return clampReaderWidths(this._readerWidths || config.defaults, this._readerAvailableWidth(),
      this._readerOutlineVisible(), this._readerSideVisible(), config);
  }
  // Preferred widths: per-column [min, max] only, never the viewport clamp.
  _preferredReaderWidths(widths) {
    const config = this.readerResizeConfig();
    return clampReaderWidths(widths || config.defaults, Infinity, false, false, config);
  }
  // A column's maximum: its own cap, and what the reader has left beside the
  // main column's minimum and the other column as applied.
  _readerWidthMax(target, effective) {
    const { min, max } = this.readerResizeConfig();
    const eff = effective || this._effectiveReaderWidths();
    const outlineVisible = this._readerOutlineVisible();
    const sideVisible = this._readerSideVisible();
    const budget = readerSideBudget(this._readerAvailableWidth(), outlineVisible, sideVisible, this.readerResizeConfig());
    if (target === 'outline') return Math.max(min.outline, Math.min(max.outline, budget - (sideVisible ? eff.annotations : 0)));
    return Math.max(min.annotations, Math.min(max.annotations, budget - (outlineVisible ? eff.outline : 0)));
  }
  _readerWidthsFromStore() {
    const key = this.readerResizeConfig()?.storeKey;
    let saved = null;
    try { saved = key ? store.get(key, null) : null; } catch { saved = null; }
    const raw = saved && typeof saved === 'object' ? saved : {};
    // A malformed entry is ignored field by field (finding 7).
    return this._preferredReaderWidths({ outline: readerWidthValue(raw, 'outline'), annotations: readerWidthValue(raw, 'annotations') });
  }
  // Apply the effective widths to the reader (CSSOM custom properties) and
  // the handles' aria values. Never stores: a load-time clamp must not
  // overwrite widths saved on a wider screen (a handle saves once its change is over).
  _applyReaderWidths() {
    const effective = this._effectiveReaderWidths();
    const reader = this._reader;
    if (reader?.style?.setProperty) {
      reader.style.setProperty('--reader-outline-w', `${effective.outline}px`);
      reader.style.setProperty('--reader-annotations-w', `${effective.annotations}px`);
    }
    for (const handle of Object.values(this._readerHandles || {})) handle.sync();
    return effective;
  }
  // Store the preferred widths, never the viewport-clamped applied ones, so
  // moving one column cannot shrink the other's preference.
  _saveReaderWidths() {
    const key = this.readerResizeConfig()?.storeKey;
    if (!key) return;
    const preferred = this._preferredReaderWidths(this._readerWidths);
    store.set(key, { outline: preferred.outline, annotations: preferred.annotations });
  }
  setReaderWidth(target, value) {
    const config = this.readerResizeConfig();
    if (!config || !config.max[target]) return null;
    // Only the moved column's preferred width changes, and never past
    // its own announced maximum (computed against the other column as
    // applied): the clamp shrinks the applied widths for display but
    // must not rewrite the other column's preference to fit this one.
    const preferred = this._preferredReaderWidths(this._readerWidths);
    const max = this._readerWidthMax(target, this._effectiveReaderWidths());
    const requested = typeof value === 'number' && Number.isFinite(value) ? value : config.min[target];
    const clamped = Math.round(Math.min(max, Math.max(config.min[target], requested)));
    this._readerWidths = { ...preferred, [target]: clamped };
    return this._applyReaderWidths()[target];
  }
  _setReaderClassFlag(name, on, readerEl) {
    const reader = readerEl || this._reader;
    if (!reader?.getAttribute || !reader?.setAttribute) return;
    const parts = new Set((reader.getAttribute('class') || '').split(/\s+/).filter(Boolean));
    if (on) parts.add(name); else parts.delete(name);
    reader.setAttribute('class', [...parts].join(' '));
  }
  _syncReaderResize() {
    if (!this.readerResizeConfig() || !this._reader) return null;
    const shown = { outline: this._readerOutlineVisible(), annotations: this._readerSideVisible() };
    for (const [target, visible] of Object.entries(shown)) {
      const node = this._readerHandles[target]?.node;
      if (!node) continue;
      node.hidden = !visible;
      if (visible) node.removeAttribute?.('hidden');
      else node.setAttribute?.('hidden', '');
    }
    return this._applyReaderWidths();
  }
  _teardownReaderMediaQuery() {
    for (const { mq, handler } of this._readerMediaQueries) {
      try { mq.removeEventListener?.('change', handler); } catch { /* headless */ }
      try { mq.removeListener?.(handler); } catch { /* headless */ }
    }
    this._readerMediaQueries = [];
  }
  // Re-sync when the viewport crosses one of the config's breakpoints.
  _setupReaderMediaQuery() {
    this._teardownReaderMediaQuery();
    const { outlineMinViewport, sideMinViewport } = this.readerResizeConfig();
    for (const width of new Set([outlineMinViewport, sideMinViewport].filter(Boolean))) {
      let mq = null;
      try {
        mq = globalThis.matchMedia?.(`(min-width: ${width}px)`)
          || globalThis.window?.matchMedia?.(`(min-width: ${width}px)`) || null;
      } catch { mq = null; }
      if (!mq || (typeof mq.addEventListener !== 'function' && typeof mq.addListener !== 'function')) continue;
      const handler = () => { if (!this.destroyed) this._syncReaderResize(); };
      try {
        if (typeof mq.addEventListener === 'function') mq.addEventListener('change', handler);
        else mq.addListener(handler);
        this._readerMediaQueries.push({ mq, handler });
      } catch { /* ResizeObserver still re-clamps */ }
    }
  }
  // A column handle for a render still staging: it registers into `handles` (the
  // staged set) and acts only once that set is the page's (this._readerHandles), so
  // a superseded or replaced handle is inert.
  _makeReaderResizeHandle(target, handles) {
    const config = this.readerResizeConfig();
    const labelKey = target === 'outline' ? 'core.doc.resizeOutline' : config.sideLabelKey;
    const node = h('div', { class: `reader-resize-handle is-${target}`, 'data-resize-target': target });
    bind(node, 'aria-label', () => t(labelKey));
    let dragReader = null;
    const handle = splitter(node, {
      value: () => this._effectiveReaderWidths()[target],
      set: (width) => this.setReaderWidth(target, width),
      min: config.min[target],
      max: () => this._readerWidthMax(target),
      // The outline column grows to the right, the side column to the left.
      sign: target === 'outline' ? 1 : -1,
      step: 16, shiftStep: 48, pageStep: 96,
      reset: () => config.defaults[target],
      save: () => this._saveReaderWidths(),
      enabled: () => !this.destroyed && this._readerHandles[target] === handle
        && (target === 'outline' ? this._readerOutlineVisible() : this._readerSideVisible()),
      onDrag: (dragging) => {
        if (dragging) { dragReader = this._reader; this._readerDrag = handle; }
        else if (this._readerDrag === handle) this._readerDrag = null;
        this._setReaderClassFlag('is-resizing', dragging, dragReader);
        if (!dragging && this._reader !== dragReader) this._setReaderClassFlag('is-resizing', false);
      },
    });
    handles[target] = handle;
    return node;
  }
  onDestroy() { this._cleanupObservers(); }
  _cleanupObservers() {
    for (const obs of this._observers) { try { obs.disconnect(); } catch { /* already gone */ } }
    this._observers.clear();
    this._removalObserver?.disconnect?.();
    this._removalObserver = null;
    this._teardownReaderMediaQuery();
    this._readerDrag?.end();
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
  // The side outline marks the heading the reader is in (ui.js scrollSpy, as the section index).
  wireOutline(items, sideNav) {
    if (!items.length || !sideNav?.querySelectorAll) return null;
    const links = [...sideNav.querySelectorAll('a')];
    const spy = scrollSpy(items, (current) => {
      for (const a of links) {
        if (current && a.getAttribute('data-target') === current.id) a.setAttribute('aria-current', 'location');
        else a.removeAttribute('aria-current');
      }
    }, sideNav);
    return spy ? this._track(spy) : null;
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
    appendNodes(staging, this.versionBanners(env));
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
    const outlineState = { hidden: items.length ? this._storedOutlineHidden(key) : false };
    const hasOutline = items.length > 0;
    const sideOutline = items.length
      ? h('nav', { class: 'outline-side' }, bindText(h('h2', null), 'core.doc.contents'), this.outlineLinks(items, here), this._outlineExtra(env, content, 'side'))
      : h('div', { class: 'outline-side' });
    bind(sideOutline, 'aria-label', () => t('core.doc.contentsAria'));
    const foldOutline = items.length
      ? h('details', { class: 'outline-fold' }, bindText(h('summary', null), 'core.doc.contents'), ' ', h('span', { class: 'count' }, String(items.length)), this.outlineLinks(items, here), this._outlineExtra(env, content, 'fold'))
      : null;
    const main = h('article', { class: 'discussion-main doc-main' }, foldOutline, topCards || null, content);
    const resizeKey = this.readerResizeConfig()?.storeKey || null;
    const stagedHandles = {};
    // No outline in the document: no outline handle at all (the reader
    // carries is-no-outline and the CSS uses the 2-track grid).
    const outlineHandle = resizeKey && items.length ? this._makeReaderResizeHandle('outline', stagedHandles) : null;
    const annotationsHandle = resizeKey ? this._makeReaderResizeHandle('annotations', stagedHandles) : null;
    const readerOpts = { hidden: outlineState.hidden, hasOutline, resizable: Boolean(resizeKey) };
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
    appendNodes(main, docFoot(this.footSections(env, { attachments: attachmentsSection(this.attachmentsOf(env)), content })));
    captureHook();
    // reviewReader moves the reader into its shell: the shell takes the reader's slot.
    if (this.reviewShell(env)) {
      const parent = reader.parentNode, next = reader.nextSibling;
      parent.insertBefore(reviewReader(reader, this.reviewShortcut(env)), next);
    }
    return { staging, content, reader, main, items, hasOutline, outlineState, outlineToggle, resizeKey, stagedHandles, key, sideOutline };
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
    // Subclass hook fields staged during the build, committed only at swap
    // (see `stagedFields` above).
    const stagedKeys = staticListOf(this.constructor, 'stagedFields');
    const restoreKeys = [...new Set([...stagedKeys, ...staticListOf(this.constructor, 'committedFields')])];
    const preHook = {};
    for (const k of restoreKeys) preHook[k] = this[k];
    const stagedHook = {};
    const captureHook = () => { for (const k of stagedKeys) stagedHook[k] = this[k]; };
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
      // An outline toggle or a width change during the waits went to the
      // store but not to this staged tree: refresh both from the store.
      if (items.length) {
        outlineState.hidden = this._storedOutlineHidden(key);
        reader.setAttribute('class', this._readerClassName({ hidden: outlineState.hidden, hasOutline, resizable: Boolean(resizeKey) }));
        if (outlineToggle) {
          outlineToggle.setAttribute('aria-pressed', String(!outlineState.hidden));
          outlineToggle.textContent = t(outlineState.hidden ? 'core.doc.showContents' : 'core.doc.hideContents');
        }
      }
      // A drag still running on the live reader ends here (the swap would end
      // it anyway) and saves, so the store holds its width.
      if (resizeKey) this._readerDrag?.end();
      const newWidths = resizeKey ? this._readerWidthsFromStore() : null;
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
      this.commitStaged(stagedHook);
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
        for (const k of restoreKeys) this[k] = preHook[k];
      }
      throw e;
    } finally {
      try { unsubscribeLang?.(); } catch { /* headless */ }
    }
  }
}

export const DocPage = DocumentReaderPage;

// The two ways to write changed text over a document that has a recorded
// version. The edit form and "Record this version" both offer them, and the
// chosen `mode` goes with the write; `primary` is the visual default.
const VERSION_CHOICES = [
  { mode: 'amend', labelKey: 'core.doc.amend', primary: true },
  { mode: 'new-version', labelKey: 'core.doc.newVersion' },
];
// The server's refusals of a write's version mode. Either means the document's
// versions changed since the page was loaded.
const VERSION_REFUSALS = {
  VERSION_CHOICE_REQUIRED: 'core.doc.versionChoiceRequired',
  NOTHING_TO_AMEND: 'core.doc.nothingToAmend',
};
// Why such a write was refused, in words; null for any other error.
export function versionRefusal(error) {
  const key = VERSION_REFUSALS[error?.code];
  return key ? t(key) : null;
}

export class VersionedDocPage extends DocPage {
  // Written by versionToolbar() while a render is staged.
  static stagedFields = ['_diffSlot', '_diffError', '_toggleDiff', '_versionWrap'];
  annotationOf(env) { return annotationOf(env); }
  versionsOf(env) {
    const ann = this.annotationOf(env);
    return ann.versions || env?.versions || [];
  }
  // None while nothing is recorded: there is no version to choose about.
  versionChoicesOf(env) { return this.versionsOf(env).length ? VERSION_CHOICES : []; }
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
  // The version the plain page shows, whichever one is on screen: the one the
  // payload names (currentSeqOf), else the newest recorded one; none while the
  // current body is not recorded.
  currentVersionOf(env) {
    const named = this.currentSeqOf(env);
    if (named !== null && named !== undefined) return named;
    return this.currentRecordedOf(env) ? this.latestSeqOf(env) : null;
  }
  // Label for one version row {version_seq}; the unrecorded current body
  // ('current') is labelled by the selector. The plain page's version reads
  // "(current)", a version fixed in place "· fixed N×" (its amendRev).
  versionLabel(v, env) {
    const seq = versionSeqOf(v);
    const count = v.annotation_count || 0;
    const fixes = Number(v.amendRev) || 0;
    const fixed = fixes ? t('core.doc.versionAmended', { count: fixes }) : '';
    if (v.source === 'external_edit') return t('core.doc.versionExternal', { seq, count }) + fixed;
    const base = seq === this.currentVersionOf(env)
      ? t('core.doc.versionCurrent', { seq })
      : t('core.doc.versionHistorical', { seq });
    return base + fixed + (count ? t('core.doc.versionAnnotations', { count }) : '');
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
  // Override point: is the shown version an older one, read only? The documents
  // API (Overview, Runs) marks a ?v= view of one in the payload's capabilities.
  isOlderVersion(env) {
    const ann = this.annotationOf(env);
    return (ann.capabilities || env?.capabilities)?.readonlyReason === 'historical version';
  }
  // Override point: the number of the version the plain page shows, named by the
  // way back from an older one; null when the payload does not say.
  currentSeqOf(env) { return null; } // eslint-disable-line no-unused-vars
  // Override point: the previous version, {versionSeq, openCount}, when it holds
  // open annotations worth a look from this one (the payload's previousVersionBanner).
  previousVersionOf(env) {
    const prev = this.annotationOf(env).previousVersionBanner ?? env?.previousVersionBanner;
    return prev?.openCount > 0 ? prev : null;
  }
  // Under the toolbar: an older version reads as a read-only snapshot with the way
  // back; otherwise a previous version with open annotations is linked and compared.
  versionBanners(env) {
    if (this.isOlderVersion(env)) {
      const current = this.currentSeqOf(env);
      const back = h('a', { class: 'btn small', href: this.hrefForVersion('current', env) });
      if (current === null || current === undefined) bindText(back, 'core.doc.backToCurrent');
      else bindText(back, 'core.doc.backToLatest', { version: current });
      return h('aside', { class: 'discussion-banner discussion-archived doc-version-banner' },
        bindText(h('span', null), 'core.doc.archivedBanner', { version: this.versionSeqOfEnv(env) }), back);
    }
    const prev = this.previousVersionOf(env);
    if (!prev) return null;
    // Bind THIS tree's toggle at build time: during a staged reload this._toggleDiff
    // is repointed at the detached staged slot, so a click on the live button must
    // not look it up dynamically (it would open the compare into the invisible
    // detached tree). The swap carries an open compare over via _pendingDiffOpen.
    const toggleDiff = this._toggleDiff;
    return h('aside', { class: 'discussion-banner doc-version-banner' },
      bindText(h('a', { href: this.hrefForVersion(prev.versionSeq, env) }), 'core.doc.prevBanner', { version: prev.versionSeq, count: prev.openCount }),
      bindText(h('button', { type: 'button', class: 'btn small', onclick: () => toggleDiff?.() }), 'core.doc.prevDiffButton', { from: prev.versionSeq, to: this.versionSeqOfEnv(env) }));
  }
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
    const isShown = (entry) => shown !== null && shown !== undefined ? entry.value === String(shown) : entry.value === 'current';
    const select = h('select', {
      onchange: (e) => {
        const value = e.target.value;
        // The current version is the plain page: its text and what the project adds to it
        // (a result's review remarks), which the recorded text of a version does not hold.
        const plain = value === 'current' || value === String(this.currentVersionOf(env));
        const href = this.hrefForVersion(plain ? 'current' : Number(value), env);
        try { globalThis.location.hash = href; } catch { /* headless */ }
        // The version picked opens as a page of its own, with its own select. This one
        // keeps naming the text it stands over: the move may be declined (an unsent draft).
        const here = entries.find(isShown);
        if (here) select.value = here.value;
      },
    }, entries.map(entry => {
      const selected = isShown(entry);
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

// withAnnotations(Base): annotation as an optional page capability. A page
// declares how far it supports annotation in `static annotations` (the fields
// are FULL_ANNOTATIONS' in annotator.js; merged up the class chain), and the
// payload's capabilities only narrow it. The mixin mounts the annotator after
// each swap, routes its writes and reloads, and offers "Record this version".
// Base is a VersionedDocPage (versionSeqOfEnv, versionToolbar, hrefForVersion).
// Leaf hooks: writeBase(), followupWriteBase(), createPath(env),
// sendAnnotation(env), annPath(), labelFor(), annotatorHrefFor(),
// annotatorWrite(), recordVersionPath(env), recordVersionBody(env).
export const withAnnotations = (Base) => class AnnotatablePage extends Base {
  // Written by toolbarExtra() while a render is staged.
  static stagedFields = ['_recordError'];
  capabilitiesOf(env) {
    const ann = this.annotationOf(env);
    return ann.capabilities || env?.capabilities || {};
  }
  readonlyOf(env) {
    const caps = this.capabilitiesOf(env);
    return caps.annotate === false;
  }
  // The page's declaration, and what this payload shows of it.
  annotationsDeclared() { return staticObjectOf(this.constructor, 'annotations'); }
  annotationFeaturesOf(env) { return annotationFeatures(this.annotationsDeclared(), this.capabilitiesOf(env)); }
  docIdOf(env) {
    const ann = this.annotationOf(env);
    return ann.docId || ann.doc_id || env?.doc_id || env?.docId || null;
  }
  // --- override points ------------------------------------------------------
  writeBase() { return `/projects/${enc(this.ctx.project)}/discussions`; }
  followupWriteBase() { return `/projects/${enc(this.ctx.project)}/discussions`; }
  // Where Save creates a new annotation (drafts).
  createPath(env) { return `docs/${this.docIdOf(env)}/annotations`; }
  annPath(ann, action, env) { return `annotations/${ann.id}${action ? `/${action}` : ''}`; } // eslint-disable-line no-unused-vars
  // The one "send with intent" path: a function publishing a new annotation at
  // once, or null for none. Here (methodology) a question goes to the
  // discussions asks route on the follow-ups base.
  sendAnnotation(env) {
    const id = this.docIdOf(env);
    if (!id) return null;
    const write = makeWrite(this.ctx, this.followupWriteBase());
    return (intent, body) => write(`docs/${id}/asks`, { ...body, intent }, 'POST');
  }
  labelFor(ann, env) { return ann.label || ann.id; } // eslint-disable-line no-unused-vars
  annotatorHrefFor(ref, env) { return null; } // eslint-disable-line no-unused-vars
  annotatorWrite(ann, action, env) { return makeWrite(this.ctx, this.followupWriteBase()); } // eslint-disable-line no-unused-vars
  // The project whose writing rules a comment here can join; null offers none.
  ruleProject() { return null; }
  recordVersionPath(env) { return 'versions'; } // eslint-disable-line no-unused-vars
  recordVersionBody(env) {
    const ann = this.annotationOf(env);
    return { expectedSha256: ann.sha256 || env?.sha256 || undefined };
  }
  makeWrite() { return makeWrite(this.ctx, this.writeBase()); }
  // The annotator's reload: `reveal` names a card (just created) that the next
  // mount scrolls into view and flashes.
  annotatorReload({ reveal = null } = {}) {
    this._revealAfterMount = reveal;
    return this.reload();
  }
  annotatorData(env) {
    const ann = this.annotationOf(env);
    return {
      ...ann,
      annotations: ann.annotations || env?.annotations || [],
      doc_id: this.docIdOf(env),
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
  // The shown version's annotations, those made on an earlier revision of it
  // carried to the text shown (amend-anchors.js). An earlier revision renders
  // through the reader's prose pipeline; its formulas stay untypeset and its
  // diagrams fences, which the canonical text reads the same way. It is read
  // in place next to the shown text, so the page's CSS hides the same parts
  // of both (a plan's title), and taken away at once.
  followedAnnotations(env, content, annotations) {
    const ann = this.annotationOf(env);
    const textOf = (html) => {
      const box = prose(html, this.proseClass(env), { ...this.proseOptions(env), mermaid: false, math: false });
      content.parentNode?.insertBefore(box, content.nextSibling);
      try { return readDocumentText(box).text; } finally { box.remove(); }
    };
    return followAmendments(annotations, {
      amendRev: ann.amendRev, revisionHtml: ann.revisionHtml,
      shownText: () => readDocumentText(content).text, textOf,
    });
  }
  // What differs per page: the declaration, routes, hrefs, labels and writes.
  annotatorAdapter(env) {
    const project = this.ruleProject();
    return {
      addRule: project ? (ann, text) => makeWrite(this.ctx, `/projects/${enc(project)}`)('writing-rules', { text, annotation: ann.id }) : null,
      annotations: this.annotationsDeclared(),
      labelFor: (ann) => this.labelFor(ann, env),
      hrefFor: (ref) => this.annotatorHrefFor(ref, env),
      hrefForVersion: (seq) => this.hrefForVersion(seq, env),
      annPath: (ann, action) => this.annPath(ann, action, env),
      createPath: this.createPath(env),
      send: this.sendAnnotation(env),
      writeFor: (ann, action) => this.annotatorWrite(ann, action, env),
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
    if (!this.annotationFeaturesOf(env).recordVersion) return null;
    // Nothing to record: the text shown is already a recorded version.
    if (this.versionsOf(env).length && this.currentRecordedOf(env)) return null;
    const error = h('p', { class: 'doc-record-error', role: 'alert' });
    const record = async (mode) => {
      error.textContent = '';
      try {
        await this.makeWrite()(this.recordVersionPath(env), { ...this.recordVersionBody(env), ...(mode && { mode }) });
        await this.reload();
      } catch (e) { error.textContent = versionRefusal(e) ?? (e.message || String(e)); }
    };
    const button = ({ mode, labelKey, primary }) => bindText(h('button', {
      type: 'button', class: `btn small${primary ? ' primary' : ''} doc-record-version`,
      'data-mode': mode, onclick: () => record(mode),
    }), labelKey);
    const choices = this.versionChoicesOf(env);
    // The choices say how to record, so a caption says what they do here.
    const buttons = choices.length
      ? [bindText(h('span', { class: 'small muted' }), 'core.doc.recordText'), ...choices.map(button)]
      : [button({ labelKey: 'core.doc.recordVersion' })];
    this._recordError = error;
    return h('span', { class: 'doc-record-version-slot' }, ...buttons, error);
  }
  annotationRowsOf(env) {
    const ann = this.annotationOf(env);
    return [...(ann.annotations || env?.annotations || []), ...(ann.carriedOpen || []), ...(ann.earlierOpen || [])];
  }
  resolveAnnotation(ref, env) { return resolveAnnotationRow(this.annotationRowsOf(env), ref); }
  // Scroll to the card for `ref` (address or legacy internal id); the card's
  // DOM id is the internal id. Returns the element or null.
  scrollToAnnotation(ref, env, { scroll = true, block = 'center', expand = true } = {}) {
    const row = this.resolveAnnotation(ref, env);
    const el = findById(this.node, row?.id ?? ref);
    if (!el) return null;
    // A card of an earlier version sits in a folded group: open it first.
    const group = qsaAll(this.node, '.annotation-earlier').find(g => g.contains(el));
    if (group) { try { group.open = true; } catch { /* headless */ } group.setAttribute?.('open', ''); }
    // A deep link lands expanded: open the card's folded thread (the
    // replies on an ordinary card, the whole segment on an ask card)
    // and let the annotator's toggle handler record + announce it.
    const thread = expand ? qsaAll(el, '.annotation-thread')[0] || null : null;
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
    if (scroll) el.scrollIntoView?.({ behavior: 'smooth', block });
    if (el.classList) {
      el.classList.remove('annotation-card-flash');
      el.classList.add('annotation-card-flash');
    }
    return el;
  }
  // A card just created: it flashes, and shows by scrolling its panel only,
  // never the page (a panel below the document would take the reader away
  // from the passage just annotated). Its thread stays as the user left it.
  revealCard(ref, env) {
    const card = this.scrollToAnnotation(ref, env, { scroll: false, expand: false });
    if (!card) return null;
    scrollPanelTo(card);
    setTimeout(() => card.classList?.remove('annotation-card-flash'), 1400);
    return card;
  }
  // Override point: the node the annotation panel is mounted in.
  annotationHost() { return this._reader; }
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
      data.annotations = this.followedAnnotations(env, content, data.annotations);
      const panel = annotate(content, data, this.makeWrite(), (opts) => this.annotatorReload(opts), this.readonlyOf(env), this.annotationHost(), (m, o) => this.notify(m, o), this.annotatorAdapter(env));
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
      const reveal = this._revealAfterMount;
      this._revealAfterMount = null;
      if (reveal) this.revealCard(reveal, env);
      // Consume the boot restore now that the first mount finished:
      // later in-place reloads never re-apply its panel scroll or
      // suppress ?ann=/?rec=/?dq= landings (see _consumeScrollRestore).
      if (srHandle) this._consumeScrollRestore();
    };
    setTimeout(attempt, 0);
  }
};
export const AnnotatableDocPage = withAnnotations(VersionedDocPage);

// Scroll the annotation panel holding `card` just enough to show it, when the
// panel is a scroll container of its own; otherwise nothing scrolls.
function scrollPanelTo(card) {
  const panel = card.closest?.('.annotation-panel');
  if (!panel || !(panel.scrollHeight > panel.clientHeight)) return;
  const overflow = globalThis.getComputedStyle?.(panel)?.overflowY;
  if (overflow !== 'auto' && overflow !== 'scroll') return;
  const c = rectOf(card), p = rectOf(panel);
  if (!c || !p) return;
  if (c.top < p.top) panel.scrollTop -= p.top - c.top;
  else if (c.bottom > p.bottom) panel.scrollTop += Math.min(c.bottom - p.bottom, c.top - p.top);
}
