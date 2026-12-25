// Reload / history scroll restoration with adaptive fallback.
//
// A browser reload (F5) used to lose the reading position: the router
// scrolls to the top (or to a `?section=` deep link) even when the user
// was halfway down a long document. This module remembers a small
// per-route snapshot in sessionStorage (never localStorage: a reload
// restore is a within-tab concern, and sessionStorage dies with the tab)
// and, on a true reload or a back/forward traversal, re-applies it
// adaptively: an exact semantic anchor wins regardless of height
// changes, otherwise the decision degrades through fingerprint / bare
// key / section-path matches to clamped pixels or a proportional
// ratio -- and honestly resets to the top when the content identity
// changed underneath the snapshot.
//
// A bounded settle window re-aligns while KaTeX/images grow the page,
// and the first trusted user gesture (wheel/touch/pointer/scroll key)
// cancels it permanently: restoration never fights the user.
//
// The pure decision core (`resolveAdaptiveScroll`) is deliberately
// DOM-free so it can be unit-tested under Node against the dom_shim.
//
// The reading-position anchor (captureScrollAnchor / matchScrollAnchor /
// restoreScrollAnchor) is the one implementation: a document reader's
// in-place reload and its edit form use it too (doc-page.js).

// A reading position waits at most this long for KaTeX: a reader's reload swap
// (doc-page.js awaitMathWithTimeout) and the settle window below.
export const MATH_READY_TIMEOUT_MS = 3000;

export const SCROLL_STORAGE_KEY = 'expnote.scroll.v1';
export const SCROLL_TTL_MS = 1_800_000; // 30 minutes
export const SCROLL_MAX_ENTRIES = 25;
export const SCROLL_SETTLE_QUIET_MS = 200;
export const SCROLL_SETTLE_HARD_MS = MATH_READY_TIMEOUT_MS; // 3_000, aligned with the math cap
export const SCROLL_CAPTURE_THROTTLE_MS = 150;
const USER_GESTURE_KEYS = new Set(['ArrowUp', 'ArrowDown', 'PageUp', 'PageDown', 'Home', 'End', ' ', 'Spacebar']);
const USER_GESTURE_EVENTS = ['wheel', 'touchstart', 'touchmove', 'pointerdown', 'keydown'];

function num(value, fallback = 0) {
  return typeof value === 'number' && Number.isFinite(value) ? value : fallback;
}
function clamp(value, lo, hi) {
  return Math.min(hi, Math.max(lo, num(value, lo)));
}
function str(value) {
  return value === null || value === undefined ? null : String(value);
}
function nonBlank(value) {
  const s = str(value);
  return s !== null && s.trim() !== '' ? s : null;
}
export function normalizeRouteKey(hash) {
  let h = str(hash) || '';
  if (!h.startsWith('#')) h = `#${h}`;
  if (h === '#' || h === '') h = '#/';
  return h;
}
// ---------------------------------------------------------------- storage
function storageOf(env = {}) {
  if ('storage' in env) return env.storage || null;
  try {
    return env.window?.sessionStorage || globalThis.sessionStorage || null;
  } catch { return null; }
}
function readIndex(storage, now = Date.now()) {
  if (!storage) return [];
  let raw = null;
  try { raw = storage.getItem(SCROLL_STORAGE_KEY); } catch { return []; }
  if (!raw) return [];
  let parsed = null;
  try { parsed = JSON.parse(raw); } catch { return []; }
  const entries = Array.isArray(parsed?.entries) ? parsed.entries
    : Array.isArray(parsed) ? parsed : [];
  // Prune expired entries on every read so a stale snapshot can never win.
  return entries.filter(e => e && e.routeKey && typeof e.ts === 'number' && now - e.ts <= SCROLL_TTL_MS && now - e.ts >= 0);
}
function writeIndex(storage, entries) {
  if (!storage) return false;
  try {
    storage.setItem(SCROLL_STORAGE_KEY, JSON.stringify({ entries: entries.slice(0, SCROLL_MAX_ENTRIES) }));
    return true;
  } catch { return false; }
}
export function loadSnapshots(storage, now = Date.now()) {
  return readIndex(storage, now);
}
export function saveSnapshot(snapshot, storage, now = Date.now()) {
  if (!snapshot?.routeKey || !storage) return false;
  const entries = readIndex(storage, now).filter(e => e.routeKey !== snapshot.routeKey);
  entries.unshift(snapshot);
  return writeIndex(storage, entries.slice(0, SCROLL_MAX_ENTRIES));
}
export function loadSnapshot(routeKey, storage, now = Date.now()) {
  const key = normalizeRouteKey(routeKey);
  return readIndex(storage, now).find(e => e.routeKey === key) || null;
}
export function clearSnapshots(storage) {
  if (!storage) return;
  try { storage.removeItem(SCROLL_STORAGE_KEY); } catch { /* headless */ }
}
// ------------------------------------------------------- adaptive decision
function versionChanged(snapshot, metrics, opts) {
  if (opts.contentIdentityChanged === true || metrics.contentIdentityChanged === true) return true;
  const before = snapshot?.contentVersion ?? opts.snapshotVersion;
  const after = metrics.contentVersion ?? metrics.currentContentVersion ?? opts.currentVersion;
  return nonBlank(before) !== null && nonBlank(after) !== null && String(before) !== String(after);
}
function alignedYFrom(match, snapshot, metrics) {
  if (!match) return null;
  if (typeof match.alignedY === 'number') return match.alignedY;
  const recordedTop = num(match.recordedTop ?? snapshot?.anchor?.top ?? match.top ?? 0, 0);
  if (typeof match.matchedTop === 'number' && typeof metrics.currentScrollY === 'number') {
    return metrics.currentScrollY + (match.matchedTop - recordedTop);
  }
  if (typeof match.absY === 'number') return match.absY - recordedTop;
  if (typeof match.targetY === 'number') return match.targetY;
  return null;
}
// Pure tiered decision. `anchorMatch` is shaped by matchScrollAnchor:
//   {tier:'exact'|'fingerprint'|'bare'|'section'|'none', kind, value,
//    alignedY?, matchedTop?, absY?, sectionAbsY?, sectionHeight?, sectionRatio?}
// Returns {mode, y} with mode 'top'|'anchor'|'section'|'bottom'|'pixel'|'ratio'.
export function resolveAdaptiveScroll(snapshot, metrics = {}, anchorMatch = null, opts = {}) {
  const maxScroll = Math.max(0, num(metrics.maxScroll, 0));
  if (!snapshot || typeof snapshot.y !== 'number') return { mode: 'top', y: 0 };
  const barH = num(metrics.barH ?? opts.barH, 56);
  const snapRatio = typeof snapshot.ratio === 'number' ? snapshot.ratio
    : snapshot.y / Math.max(num(snapshot.maxScroll, 0), 1);
  // 1. Near the top (or nowhere to scroll): top is the honest answer.
  if (metrics.maxScroll <= 0 || snapshot.y <= Math.max(120, 2 * barH) || snapRatio < 0.01) {
    return { mode: 'top', y: 0 };
  }
  const oldScrollH = Math.max(num(snapshot.scrollHeight, 0), num(snapshot.viewportH, 0), 1);
  const deltaH = Math.abs(num(metrics.scrollHeight, oldScrollH) - oldScrollH) / oldScrollH;
  const changed = versionChanged(snapshot, metrics, opts);
  const tier = anchorMatch?.tier || 'none';
  const kind = anchorMatch?.kind || snapshot.anchor?.key?.kind || null;
  // 2-4. Semantic matches.
  if (tier === 'exact' || tier === 'fingerprint') {
    const y = alignedYFrom(anchorMatch, snapshot, metrics);
    if (y !== null) return { mode: 'anchor', y: clamp(y, 0, maxScroll) };
  }
  if (tier === 'bare') {
    // Sequential indexes (data-block-idx) are positional guesses: trust
    // them only when the content is the same version and the height is
    // broadly unchanged. Semantic bare keys always align.
    const sequential = kind === 'block' || anchorMatch?.sequential === true;
    const rejected = sequential && (changed || deltaH > 0.50);
    if (!rejected) { // semantic keys always align; sequential keys reach here only when kept
      const y = alignedYFrom(anchorMatch, snapshot, metrics);
      if (y !== null) return { mode: 'anchor', y: clamp(y, 0, maxScroll) };
    }
    // Rejected sequential bare key: fall through to T5/rest.
  }
  // 5. Section-path fallback: surviving heading/section + intra ratio.
  if (tier === 'section') {
    if (typeof anchorMatch.alignedY === 'number') return { mode: 'section', y: clamp(anchorMatch.alignedY, 0, maxScroll) };
    if (typeof anchorMatch.sectionAbsY === 'number') {
      const ratio = num(anchorMatch.sectionRatio ?? snapshot.anchor?.sectionRatio ?? snapshot.anchor?.key?.sectionRatio, 0);
      const height = num(anchorMatch.sectionHeight, 0);
      return { mode: 'section', y: clamp(anchorMatch.sectionAbsY + ratio * height, 0, maxScroll) };
    }
  }
  // 6. No semantic match and the content identity changed: reset.
  if (changed) return { mode: 'top', y: 0 };
  // 7. Was at the bottom: stay at the (new) bottom.
  const snapMax = num(snapshot.maxScroll, 0);
  if (snapMax > 0 && snapMax - snapshot.y <= 8) return { mode: 'bottom', y: maxScroll };
  // 8. Viewport reflow: pixels no longer mean the same thing.
  const oldW = Math.max(num(snapshot.viewportW, 0), 1);
  const oldH = Math.max(num(snapshot.viewportH, 0), 1);
  const reflowW = Math.abs(num(metrics.viewportW ?? oldW, oldW) - oldW) / oldW > 0.10;
  const reflowH = Math.abs(num(metrics.viewportH ?? oldH, oldH) - oldH) / oldH > 0.20;
  if (reflowW || reflowH) return { mode: 'ratio', y: clamp(snapRatio * maxScroll, 0, maxScroll) };
  // 9. Height delta: small -> pixels, drastic -> proportional.
  if (deltaH <= 0.25) return { mode: 'pixel', y: clamp(snapshot.y, 0, maxScroll) };
  return { mode: 'ratio', y: clamp(snapRatio * maxScroll, 0, maxScroll) };
}
// Precedence for arming a restore on a show(): a true reload on the boot
// route wins over every deep-link param; a fresh navigate never restores;
// back/forward restores when there is a valid snapshot; silent refreshes
// and bfcache restores never do. Pure, for tests.
export function shouldRestoreOnNav({ navType = 'navigate', fromHistory = false, silent = false, bfcache = false, isBootRoute = false, hasSnapshot = false } = {}) {
  if (silent || bfcache || !hasSnapshot) return null;
  if (navType === 'reload' && isBootRoute) return 'reload';
  if (fromHistory) return 'history';
  return null;
}
export function detectNavType(perf) {
  const p = perf || (typeof globalThis !== 'undefined' ? globalThis.performance : null);
  try {
    const entry = p?.getEntriesByType?.('navigation')?.[0];
    if (entry?.type) return entry.type;
  } catch { /* fall through */ }
  try { return p?.navigation?.type === 1 ? 'reload' : 'navigate'; } catch { return 'navigate'; }
}
// ------------------------------------------------------------- DOM capture
const HEADING_TAGS = new Set(['H1', 'H2', 'H3', 'H4', 'H5', 'H6']);
function walkAll(root, fn) {
  if (!root) return;
  if (root.nodeType === 1) fn(root);
  for (const child of root.childNodes || []) walkAll(child, fn);
}
// An element's client rect, or null (detached, or no layout).
export function rectOf(el) {
  try {
    const r = el?.getBoundingClientRect?.();
    return r && typeof r.top === 'number' && typeof r.bottom === 'number' ? r : null;
  } catch { return null; }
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
// The window to read and scroll: `view`, or this one (a test shim's own window object).
function windowOf(view) {
  const v = view || globalThis;
  return v?.window && v.window !== v ? v.window : v;
}
function headingKeyOf(el) {
  const id = el.id || el.getAttribute?.('id');
  return id ? { kind: 'id', value: String(id) } : { kind: 'text', value: (el.textContent || '').trim() };
}
function keyOfEnhanced(el) {
  const attr = (name) => el.getAttribute?.(name);
  const blockIdx = attr('data-block-idx');
  if (blockIdx !== null && blockIdx !== undefined) return { kind: 'block', value: String(blockIdx) };
  const section = attr('data-section');
  if (nonBlank(section)) return { kind: 'section', value: String(section) };
  const ruling = attr('data-ruling');
  if (nonBlank(ruling)) return { kind: 'ruling', value: String(ruling) };
  const record = attr('data-record');
  if (nonBlank(record)) return { kind: 'record', value: String(record) };
  const annId = attr('data-ann-id');
  if (nonBlank(annId)) return { kind: 'ann', value: String(annId) };
  const dataId = attr('data-id');
  if (nonBlank(dataId) && (attr('aria-current') !== null && attr('aria-current') !== undefined)) {
    return { kind: 'data-id', value: String(dataId) };
  }
  if (HEADING_TAGS.has(String(el.tagName || '').toUpperCase())) return headingKeyOf(el);
  return null;
}
// All anchor candidates in doc order, each with fingerprint, ordinal,
// nearest preceding heading (section path) and intra-section ratio.
export function collectAnchorCandidates(root) {
  const out = [];
  let lastHeading = null;
  walkAll(root, (el) => {
    const base = keyOfEnhanced(el);
    const isHeading = HEADING_TAGS.has(String(el.tagName || '').toUpperCase());
    if (!base) return;
    const explicit = nonBlank(el.getAttribute?.('data-section-path'));
    let sectionPath = explicit;
    if (!sectionPath && lastHeading) sectionPath = lastHeading.id || lastHeading.text || null;
    const cand = {
      el,
      key: { ...base, fp: fingerprintOf(el), pos: out.length },
      sectionPath: sectionPath ? String(sectionPath) : null,
      headingEl: lastHeading?.el || null,
      isHeading,
    };
    if (isHeading) {
      const hk = headingKeyOf(el);
      lastHeading = { el, id: el.id || el.getAttribute?.('id') || null, text: (el.textContent || '').trim() };
      cand.sectionPath = String(hk.value);
      cand.headingEl = el;
    }
    out.push(cand);
  });
  // Intra-section ratios need layout: anchor abs top vs heading abs top
  // over the distance to the next heading (or the root bottom).
  return out;
}
function absTopOf(el, view) {
  const rect = rectOf(el);
  if (!rect) return null;
  const y = num(view?.scrollY ?? globalThis.scrollY, 0);
  return y + rect.top;
}
function barBottomOf(view) {
  try {
    const docEl = view?.document?.documentElement || globalThis.document?.documentElement;
    const style = docEl ? globalThis.getComputedStyle?.(docEl) : null;
    const parsed = parseFloat(style?.getPropertyValue?.('--bar-h'));
    if (Number.isFinite(parsed) && parsed > 0) return parsed;
  } catch { /* fall through */ }
  return 56;
}
// The reading position under `root`: the topmost visible anchor candidate
// (block, heading, section/ruling/record/ann/data-id) and its viewport-top
// offset, its sectionPath + sectionRatio for the T4 fallback, and the numeric
// scrollY (the only part when nothing is visible: key null).
export function captureScrollAnchor(root, view) {
  const win = windowOf(view);
  const y = num(win?.scrollY ?? globalThis.scrollY, 0);
  const viewportH = num(win?.innerHeight || globalThis.innerHeight, 0);
  const barBottom = barBottomOf(win);
  const candidates = collectAnchorCandidates(root);
  let straddler = null;
  let firstBelow = null;
  for (const cand of candidates) {
    const rect = rectOf(cand.el);
    if (!rect) continue;
    const visible = rect.bottom > barBottom && (!viewportH || rect.top < viewportH);
    if (!visible) continue;
    if (rect.top <= barBottom) { if (!straddler || rect.top > straddler.top) straddler = { cand, top: rect.top }; }
    else if (!firstBelow) firstBelow = { cand, top: rect.top };
  }
  const best = straddler || firstBelow;
  if (!best) return { y, key: null, top: 0 };
  const { cand } = best;
  let sectionRatio = 0;
  const headingEl = cand.headingEl && cand.headingEl !== cand.el ? cand.headingEl : null;
  if (headingEl) {
    const anchorAbs = absTopOf(cand.el, win);
    const headAbs = absTopOf(headingEl, win);
    if (anchorAbs !== null && headAbs !== null) {
      const idx = candidates.indexOf(cand);
      let nextAbs = null;
      for (let i = idx + 1; i < candidates.length; i++) {
        if (candidates[i].isHeading) { nextAbs = absTopOf(candidates[i].el, win); break; }
      }
      const span = (nextAbs !== null ? nextAbs - headAbs : 0) || Math.max(1, anchorAbs - headAbs);
      sectionRatio = clamp((anchorAbs - headAbs) / Math.max(span, 1), 0, 1);
    }
  }
  return {
    y,
    key: { ...cand.key, pos: candidates.indexOf(cand) },
    top: best.top,
    sectionPath: cand.sectionPath,
    sectionRatio,
  };
}
// Match a snapshot anchor against a (new) tree. Returns the anchorMatch
// shape consumed by resolveAdaptiveScroll.
export function matchScrollAnchor(anchor, root, view) {
  const none = { tier: 'none' };
  if (!anchor?.key || !root) return none;
  const win = windowOf(view);
  const want = anchor.key;
  const candidates = collectAnchorCandidates(root);
  const recordedTop = num(anchor.top ?? 0, 0);
  const base = (cand, tier) => {
    const rect = rectOf(cand.el);
    return {
      tier,
      kind: want.kind,
      value: want.value,
      sequential: want.kind === 'block',
      recordedTop,
      matchedTop: rect ? rect.top : undefined,
      absY: rect ? num(win?.scrollY ?? globalThis.scrollY, 0) + rect.top : undefined,
      sectionPath: cand.sectionPath,
    };
  };
  const nearest = (list) => {
    let hit = null;
    for (const cand of list) {
      const i = candidates.indexOf(cand);
      if (!hit || typeof want.pos !== 'number' || Math.abs(i - want.pos) < Math.abs(candidates.indexOf(hit) - want.pos)) hit = cand;
    }
    return hit;
  };
  const fp = want.fp || '';
  if (fp) {
    const exact = nearest(candidates.filter(c => c.key.kind === want.kind && c.key.value === want.value && c.key.fp === fp));
    if (exact) return base(exact, 'exact');
    const byFp = nearest(candidates.filter(c => c.key.fp === fp));
    if (byFp) return base(byFp, 'fingerprint');
  }
  const bare = nearest(candidates.filter(c => c.key.kind === want.kind && c.key.value === want.value));
  if (bare) return base(bare, 'bare');
  // T4: recorded heading / section path survives.
  const sectionPath = anchor.sectionPath || want.sectionPath || null;
  if (sectionPath) {
    const hit = candidates.find(c => c.isHeading && (String(c.key.value) === String(sectionPath) || c.sectionPath === sectionPath))
      || candidates.find(c => c.sectionPath === sectionPath);
    if (hit) {
      const headEl = hit.isHeading ? hit.el : hit.headingEl;
      const rect = rectOf(headEl || hit.el);
      if (rect) {
        const absY = num(win?.scrollY ?? globalThis.scrollY, 0) + rect.top;
        const idx = candidates.indexOf(hit);
        let nextAbs = null;
        for (let i = idx + 1; i < candidates.length; i++) {
          if (candidates[i].isHeading) { const r = rectOf(candidates[i].el); if (r) nextAbs = num(win?.scrollY ?? globalThis.scrollY, 0) + r.top; break; }
        }
        return {
          tier: 'section',
          kind: want.kind,
          value: want.value,
          recordedTop,
          sectionAbsY: absY,
          sectionHeight: nextAbs !== null ? Math.max(0, nextAbs - absY) : lastSectionHeightOf(absY, root, win),
          sectionRatio: num(anchor.sectionRatio ?? want.sectionRatio, 0),
          sectionPath,
        };
      }
    }
  }
  return none;
}
// Scroll so the anchor's match under `root` (same key and text, same text, or
// same key; nearest the old position) keeps its recorded viewport offset;
// otherwise back to the recorded scrollY. True when the anchor matched.
export function restoreScrollAnchor(anchor, root, view) {
  if (!anchor) return false;
  const win = windowOf(view);
  const match = matchScrollAnchor(anchor, root, win);
  const matched = ['exact', 'fingerprint', 'bare'].includes(match.tier) && typeof match.matchedTop === 'number';
  const y = matched ? num(win?.scrollY ?? globalThis.scrollY, 0) + match.matchedTop - match.recordedTop : num(anchor.y, 0);
  const scrollTo = win?.scrollTo || globalThis.scrollTo;
  if (typeof scrollTo === 'function') scrollTo.call(win, { top: y, left: 0, behavior: 'instant' });
  return matched;
}
// Last section: no next heading, so the section runs to the bottom of
// the content (root bottom vs document scrollHeight, whichever is larger).
function lastSectionHeightOf(absY, root, view) {
  const win = windowOf(view);
  const scrollY = num(win?.scrollY ?? globalThis.scrollY, 0);
  const rootRect = rectOf(root);
  const rootBottom = rootRect ? scrollY + rootRect.bottom : 0;
  const docEl = win?.document?.documentElement || globalThis.document?.documentElement;
  const scrollHeight = Math.max(num(docEl?.scrollHeight, 0), num(root?.scrollHeight, 0));
  return Math.max(0, Math.max(rootBottom, scrollHeight) - num(absY, 0));
}
function ariaCurrentSelId(root) {
  try {
    const rows = root?.querySelectorAll?.('[data-id]') || [];
    for (const el of rows) {
      if (el.getAttribute?.('aria-current') !== null && el.getAttribute?.('aria-current') !== undefined) {
        return el.getAttribute('data-id');
      }
    }
  } catch { /* shim */ }
  return null;
}
function containerMax(el) {
  return Math.max(0, num(el?.scrollHeight, 0) - num(el?.clientHeight, 0));
}
function firstByClass(root, cls) {
  try { return root?.querySelectorAll?.(`.${cls}`)?.[0] || null; } catch { return null; }
}
export function captureContainers(root, { selId = null } = {}) {
  const containers = {};
  const panel = firstByClass(root, 'annotation-panel');
  if (panel) {
    let annId = nonBlank(panel.getAttribute?.('data-ann-id'));
    let offset = 0;
    try {
      const cards = panel.querySelectorAll?.('[data-ann-id]') || [];
      const panelRect = rectOf(panel);
      for (const card of cards) {
        const r = rectOf(card);
        if (r && panelRect && r.bottom > panelRect.top && r.top < panelRect.bottom) {
          annId = annId || card.getAttribute('data-ann-id');
          offset = r.top - panelRect.top;
          break;
        }
      }
      if (!annId && cards[0]) annId = cards[0].getAttribute?.('data-ann-id');
      if (offset === 0 && cards[0] && panelRect) { const r = rectOf(cards[0]); if (r) offset = r.top - panelRect.top; }
    } catch { /* shim */ }
    containers.annotationPanel = {
      scrollTop: num(panel.scrollTop, 0), maxScroll: containerMax(panel),
      ratio: num(panel.scrollTop, 0) / Math.max(containerMax(panel), 1),
      annId: annId || undefined, offset,
    };
  }
  const mdList = firstByClass(root, 'md-list');
  if (mdList && (mdList.scrollTop > 0 || containerMax(mdList) > 0)) {
    let foundSel = selId;
    try {
      const current = [...(mdList.querySelectorAll?.('[data-id]') || [])]
        .find(el => el.getAttribute?.('aria-current') !== null && el.getAttribute?.('aria-current') !== undefined);
      foundSel = foundSel || current?.getAttribute?.('data-id') || undefined;
    } catch { /* shim */ }
    containers.mdList = {
      scrollTop: num(mdList.scrollTop, 0), maxScroll: containerMax(mdList),
      ratio: num(mdList.scrollTop, 0) / Math.max(containerMax(mdList), 1),
      selId: foundSel || undefined,
    };
  }
  const previewBody = firstByClass(root, 'preview-body');
  if (previewBody && (previewBody.scrollTop > 0 || containerMax(previewBody) > 0)) {
    containers.previewBody = {
      scrollTop: num(previewBody.scrollTop, 0), maxScroll: containerMax(previewBody),
      ratio: num(previewBody.scrollTop, 0) / Math.max(containerMax(previewBody), 1),
      selId: selId || ariaCurrentSelId(root) || undefined,
    };
  }
  return containers;
}
function containerTarget(saved, el) {
  const maxScroll = containerMax(el);
  if (saved.maxScroll > 0 && maxScroll > 0 && Math.abs(maxScroll - saved.maxScroll) / saved.maxScroll > 0.5) {
    return clamp(num(saved.ratio, 0) * maxScroll, 0, maxScroll);
  }
  return clamp(num(saved.scrollTop, 0), 0, maxScroll);
}
// Restore one secondary container from its saved slice. `selId`, when
// given, must match the saved selection for list/preview containers.
export function restoreContainerScroll(saved, el, { selId = null, annotation = false } = {}) {
  if (!saved || !el) return false;
  if (!annotation && selId && saved.selId && String(saved.selId) !== String(selId)) return false;
  let target = containerTarget(saved, el);
  if (annotation && saved.annId) {
    try {
      const cards = el.querySelectorAll?.('[data-ann-id]') || [];
      const card = [...cards].find(c => String(c.getAttribute?.('data-ann-id')) === String(saved.annId));
      const cardRect = rectOf(card);
      const panelRect = rectOf(el);
      if (cardRect && panelRect) target = clamp(num(el.scrollTop, 0) + (cardRect.top - panelRect.top) - num(saved.offset, 0), 0, containerMax(el));
    } catch { /* fall through to pixels/ratio */ }
  }
  try { el.scrollTop = target; } catch { return false; }
  return true;
}
// -------------------------------------------------------------- controller
export function createScrollRestoration(env = {}) {
  const win = env.window || globalThis.window || globalThis;
  const doc = env.document || win?.document || globalThis.document || null;
  const storage = storageOf(env);
  const nowFn = typeof env.now === 'function' ? env.now : () => Date.now();
  const perf = env.performance || globalThis.performance || null;
  const navType = env.navType || detectNavType(perf);
  const state = {
    inited: false,
    navType,
    bfcache: false,
    bootRouteKey: null,
    bootConsumed: false,
    restoreCancelled: false,
    _preArm: false,
    _preArmHandler: null,
    suppress: 0,
    isRestoring: false,
    isNavigating: false,
    contentVersion: null,
    currentRouteKey: null,
    active: null, // {snapshot, mode, routeKey, token}
    token: 0,
    settle: null,
    captureTimer: null,
    captureRaf: null,
    lastHash: null,
  };
  const routeKeyOf = (hash) => normalizeRouteKey(hash ?? win?.location?.hash ?? '');
  const mainEl = () => {
    try { return doc?.getElementById?.('main') || env.main || null; } catch { return env.main || null; }
  };
  const metricsOf = (contentVersion) => {
    const docEl = doc?.documentElement;
    const scrollHeight = Math.max(num(docEl?.scrollHeight, 0), num(doc?.body?.scrollHeight, 0), 0);
    const viewportH = num(win?.innerHeight || globalThis.innerHeight, 0);
    return {
      maxScroll: Math.max(0, scrollHeight - viewportH),
      scrollHeight,
      viewportW: num(win?.innerWidth || globalThis.innerWidth, 0),
      viewportH,
      currentScrollY: num(win?.scrollY ?? globalThis.scrollY, 0),
      barH: barBottomOf(win),
      contentVersion: contentVersion ?? state.contentVersion ?? undefined,
    };
  };
  function captureSnapshotNow() {
    const routeKey = state.currentRouteKey || routeKeyOf();
    const root = mainEl() || doc?.body || null;
    if (!root) return null;
    const y = num(win?.scrollY ?? globalThis.scrollY, 0);
    const metrics = metricsOf();
    let anchor = null;
    try { anchor = captureScrollAnchor(root, win); } catch { anchor = null; }
    if (!anchor?.key) anchor = { y, key: null, top: 0 };
    let selId = null;
    try { selId = new URLSearchParams(routeKey.split('?')[1] || '').get('sel'); } catch { selId = null; }
    let containers = {};
    try { containers = captureContainers(root, { selId }); } catch { containers = {}; }
    const snap = {
      routeKey,
      ts: nowFn(),
      y,
      maxScroll: metrics.maxScroll,
      scrollHeight: metrics.scrollHeight,
      viewportW: metrics.viewportW,
      viewportH: metrics.viewportH,
      ratio: y / Math.max(metrics.maxScroll, 1),
      anchor,
      contentVersion: state.contentVersion ?? undefined,
      containers,
    };
    return snap;
  }
  function hasMountedContent(m) {
    if (!m) return false;
    const kids = m.children || m.childNodes || [];
    for (const child of kids) {
      if (!child || child.nodeType !== 1) continue;
      const tag = String(child.tagName || '').toUpperCase();
      if (tag === 'NOSCRIPT') continue;
      const cls = `${child.getAttribute?.('class') || ''} ${child.className || ''}`;
      if (/\bskeleton\b/.test(cls)) continue;
      return true;
    }
    return false;
  }
  function isSuppressed() {
    if (state.suppress > 0 || state.isRestoring || state.isNavigating) return true;
    const m = mainEl();
    try { if (m?.getAttribute?.('aria-busy') === 'true') return true; } catch { /* shim */ }
    if (!hasMountedContent(m)) return true; // no view mounted (noscript/skeleton/cleared)
    return false;
  }
  // Pre-swap user-agency guard: armed at resolveForShow, BEFORE any fetch
  // or math wait, so a gesture during the wait cancels the pending
  // restore permanently (applyRestore/reapply then no-op). Synthetic
  // untrusted events (isTrusted === false) never cancel; Node dom_shim
  // events carry no isTrusted and count as trusted.
  const onPreArmGesture = (e) => {
    if (!state._preArm) return;
    if (e && e.isTrusted === false) return;
    if (e?.type === 'keydown' && !USER_GESTURE_KEYS.has(e.key)) return;
    controller.cancelRestore('user');
  };
  function armUserCancel() {
    if (state._preArm) return;
    state._preArm = true;
    state._preArmHandler = onPreArmGesture;
    for (const t of USER_GESTURE_EVENTS) {
      try { win?.addEventListener?.(t, onPreArmGesture, { passive: true }); } catch { try { win?.addEventListener?.(t, onPreArmGesture); } catch { /* shim */ } }
      try { doc?.addEventListener?.(t, onPreArmGesture); } catch { /* */ }
    }
  }
  function disarmUserCancel() {
    if (!state._preArm) return;
    state._preArm = false;
    for (const t of USER_GESTURE_EVENTS) {
      try { win?.removeEventListener?.(t, onPreArmGesture); } catch { /* shim has none; flag guards it */ }
      try { doc?.removeEventListener?.(t, onPreArmGesture); } catch { /* */ }
    }
    state._preArmHandler = null;
  }
  const controller = {
    state,
    navType,
    get activeSnapshot() { return state.active?.snapshot || null; },
    // Always set/clear: every mounted route reports its version (or null),
    // so the T3/T5 identity guards work on the first reload and no stale
    // version leaks from one document onto the next.
    setContentVersion(version) { state.contentVersion = version ?? null; },
    // Keep the capture route key in sync with address-bar-only changes
    // (`?sel=` selections via pushState/replaceState never fire show()).
    // Flush the OUTGOING route's capture under its existing key first.
    syncRouteKey(newHash, { flush = true } = {}) {
      const newKey = normalizeRouteKey(newHash ?? routeKeyOf());
      if (flush && state.currentRouteKey && state.currentRouteKey !== newKey) {
        controller.captureNow();
      }
      state.currentRouteKey = newKey;
      return newKey;
    },
    // Flush the outgoing route's snapshot (under its existing key) before
    // a route switch suppresses capture and clears #main.
    flushOutgoingRoute() { return controller.captureNow(); },
    // Permanent user-agency cancellation for the armed restore.
    cancelRestore(reason = 'user') {
      state.restoreCancelled = true;
      disarmUserCancel();
      controller.cancelSettle(reason);
    },
    // Re-run the adaptive restore for the still-current armed navigation
    // (doc-page mount calls this after annotate() mounts its panel).
    // No-op once the user cancelled or a newer navigation superseded it.
    reapply({ root = null } = {}) {
      const active = state.active;
      if (!active || state.restoreCancelled) return null;
      if (active.token !== state.token) return null;
      if (state.settle?.cancelled) { state.restoreCancelled = true; return null; }
      const targetRoot = root || mainEl() || doc?.body || null;
      if (!targetRoot) return null;
      const metrics = metricsOf();
      const match = matchScrollAnchor(active.snapshot.anchor, targetRoot, win);
      const decision = resolveAdaptiveScroll(active.snapshot, metrics, match, {});
      state.isRestoring = true;
      try { controller._scrollToY(decision.y); controller.restoreSecondary(active.snapshot, targetRoot); }
      finally { state.isRestoring = false; }
      return decision;
    },
    setCurrentRoute(routeKey) {
      state.currentRouteKey = routeKey ? normalizeRouteKey(routeKey) : routeKeyOf();
      return state.currentRouteKey;
    },
    init() {
      if (state.inited) return controller;
      state.inited = true;
      try { if (win?.history) win.history.scrollRestoration = 'manual'; } catch { /* guarded */ }
      try { if (globalThis.history && win !== globalThis) globalThis.history.scrollRestoration = 'manual'; } catch { /* guarded */ }
      state.bootRouteKey = routeKeyOf();
      state.currentRouteKey = state.bootRouteKey;
      const onPageshow = (e) => { if (e?.persisted) state.bfcache = true; };
      const onScroll = () => controller.scheduleCapture();
      // Secondary containers scroll without window scroll events: capture
      // their scrolls (capture phase on #main/document) so panel/list/
      // preview positions are snapshotted too. Throttled by scheduleCapture.
      const onContainerScroll = (e) => {
        const t = e?.target;
        const el = t && t.nodeType === 1 ? t : null;
        if (!el) return;
        let hit = false;
        try {
          const host = el.closest?.('.annotation-panel, .md-list, .preview-body') || el;
          const cls = `${host.getAttribute?.('class') || ''} ${host.className || ''}`;
          hit = /annotation-panel|md-list|preview-body/.test(cls);
        } catch { hit = false; }
        if (hit) controller.scheduleCapture();
      };
      const onPagehide = () => controller.flushCapture();
      const onVis = () => { if (doc?.visibilityState === 'hidden') controller.flushCapture(); };
      try { win?.addEventListener?.('pageshow', onPageshow); } catch { /* shim */ }
      try { win?.addEventListener?.('scroll', onScroll); } catch { /* shim */ }
      try { win?.addEventListener?.('pagehide', onPagehide); } catch { /* shim */ }
      try { doc?.addEventListener?.('visibilitychange', onVis); } catch { /* shim */ }
      try { doc?.addEventListener?.('scroll', onContainerScroll, true); } catch { /* shim */ }
      try { mainEl()?.addEventListener?.('scroll', onContainerScroll, true); } catch { /* shim */ }
      controller._handlers = { onPageshow, onScroll, onContainerScroll, onPagehide, onVis };
      return controller;
    },
    // Decide whether this show() arms a restore; records it as active.
    resolveForShow(routeKey, { fromHistory = false, silent = false } = {}) {
      const key = normalizeRouteKey(routeKey ?? routeKeyOf());
      state.currentRouteKey = key;
      if (silent) { state.active = null; return null; }
      // One-shot boot arming: only the FIRST non-silent show may arm
      // 'reload'. That call is the boot route (post-redirectHash, so it
      // arms directly even when bootRouteKey was captured pre-redirect);
      // any later fresh navigation back to the boot route never re-arms.
      const wasBootConsumed = state.bootConsumed;
      state.bootConsumed = true;
      const isBootRoute = !wasBootConsumed;
      if (!wasBootConsumed) state.bootRouteKey = key;
      const snapshot = loadSnapshot(key, storage, nowFn());
      const mode = shouldRestoreOnNav({
        navType: state.navType, fromHistory, silent, bfcache: state.bfcache,
        isBootRoute, hasSnapshot: Boolean(snapshot),
      });
      if (!mode || !snapshot) {
        state.active = null;
        state.restoreCancelled = false;
        disarmUserCancel();
        return null;
      }
      const token = ++state.token;
      state.active = { snapshot, mode, routeKey: key, token };
      state.restoreCancelled = false;
      armUserCancel();
      return { snapshot, mode, routeKey: key, token };
    },
    getArmed(routeKey) {
      const key = normalizeRouteKey(routeKey ?? routeKeyOf());
      if (state.active?.routeKey === key) return state.active;
      return null;
    },
    beginNavigation() {
      state.suppress += 1;
      state.isNavigating = true;
      state.contentVersion = null; // no previous route's version ever leaks
      controller.cancelSettle('navigation');
      state.active = state.active; // armed snapshot survives until resolveForShow replaces it
      return state.suppress;
    },
    endNavigation() {
      state.suppress = Math.max(0, state.suppress - 1);
      if (state.suppress === 0) state.isNavigating = false;
    },
    suppressCapture() { state.suppress += 1; },
    releaseCapture() { state.suppress = Math.max(0, state.suppress - 1); },
    captureNow({ force = false } = {}) {
      if (!force && isSuppressed()) return null;
      const snap = captureSnapshotNow();
      if (!snap) return null;
      saveSnapshot(snap, storage, nowFn());
      return snap;
    },
    flushCapture() {
      if (state.captureTimer !== null) { try { clearTimeout(state.captureTimer); } catch { /* */ } state.captureTimer = null; }
      if (state.captureRaf !== null) { try { (win?.cancelAnimationFrame || globalThis.cancelAnimationFrame)?.(state.captureRaf); } catch { /* */ } state.captureRaf = null; }
      // pagehide flush is synchronous even when a navigation suppressed
      // throttled captures -- but never while restoring/busy/skeleton:
      // a 0 from a cleared main must not poison the saved position.
      const m = mainEl();
      try { if (m?.getAttribute?.('aria-busy') === 'true') return null; } catch { /* */ }
      if (state.isRestoring) return null;
      if (!hasMountedContent(m)) return null;
      return controller.captureNow({ force: true });
    },
    scheduleCapture() {
      if (state.captureTimer !== null || state.captureRaf !== null) return;
      const run = () => {
        state.captureTimer = null; state.captureRaf = null;
        controller.captureNow();
      };
      const raf = win?.requestAnimationFrame || globalThis.requestAnimationFrame;
      if (typeof raf === 'function') {
        try { state.captureRaf = raf(run); return; } catch { /* fall through */ }
      }
      try { state.captureTimer = setTimeout(run, SCROLL_CAPTURE_THROTTLE_MS); } catch { /* headless */ }
    },
    applyRestore({ root = null, snapshot = null, contentVersion } = {}) {
      const snap = snapshot || state.active?.snapshot || null;
      const targetRoot = root || mainEl() || doc?.body || null;
      if (!snap || !targetRoot) return null;
      const armedActive = state.active && snap === state.active.snapshot ? state.active : null;
      // User gestured during the fetch/math wait: already cancelled.
      if (armedActive && state.restoreCancelled) { disarmUserCancel(); return null; }
      if (contentVersion !== undefined) state.contentVersion = contentVersion ?? null;
      disarmUserCancel(); // the settle window takes over gesture duty
      const token = armedActive ? armedActive.token : ++state.token;
      state.isRestoring = true;
      let decision = null;
      try {
        const match = matchScrollAnchor(snap.anchor, targetRoot, win);
        const metrics = metricsOf(contentVersion);
        decision = resolveAdaptiveScroll(snap, metrics, match, {});
        controller._scrollToY(decision.y);
        controller.restoreSecondary(snap, targetRoot);
      } finally { state.isRestoring = false; }
      const settle = controller.startSettle({ root: targetRoot, snapshot: snap, contentVersion, token });
      return { decision, settle, token };
    },
    _scrollToY(y) {
      try {
        if (typeof win?.scrollTo === 'function') win.scrollTo({ top: y, left: 0, behavior: 'instant' });
        else if (typeof globalThis.scrollTo === 'function') globalThis.scrollTo(0, y);
      } catch {
        try { win?.scrollTo?.(0, y); } catch { /* shim */ }
      }
    },
    restoreActiveSecondary(root, { selId = null, token = null } = {}) {
      if (state.restoreCancelled || !state.active) return false;
      if (state.active.token !== state.token) return false;
      if (token !== null && token !== state.token) return false;
      return controller.restoreSecondary(state.active.snapshot, root, { selId });
    },
    restoreSecondary(snap, root, { selId = null } = {}) {
      if (!snap?.containers || !root) return false;
      // Selection identity: explicit arg, else `?sel=` in the snapshot's
      // route key, else the aria-current row — enforced for both the
      // list and the preview so a stale selection never restores.
      let sel = selId;
      if (!sel) { try { sel = new URLSearchParams(String(snap.routeKey || '').split('?')[1] || '').get('sel'); } catch { sel = null; } }
      if (!sel) sel = ariaCurrentSelId(root);
      let any = false;
      const c = snap.containers;
      if (c.annotationPanel) any = restoreContainerScroll(c.annotationPanel, firstByClass(root, 'annotation-panel'), { annotation: true }) || any;
      if (c.mdList) any = restoreContainerScroll(c.mdList, firstByClass(root, 'md-list'), { selId: sel }) || any;
      if (c.previewBody) any = restoreContainerScroll(c.previewBody, firstByClass(root, 'preview-body'), { selId: sel }) || any;
      return any;
    },
    startSettle({ root = null, snapshot = null, contentVersion, token = state.token, quietMs = SCROLL_SETTLE_QUIET_MS, hardMs = SCROLL_SETTLE_HARD_MS } = {}) {
      controller.cancelSettle('replaced');
      const targetRoot = root || mainEl() || doc?.body || null;
      const snap = snapshot || state.active?.snapshot || null;
      let cancelled = false;
      let quietTimer = null;
      let hardTimer = null;
      let observer = null;
      let lastY = num(win?.scrollY ?? globalThis.scrollY, 0);
      let lastScrollHeight = metricsOf(contentVersion).scrollHeight;
      const handle = {
        token,
        get cancelled() { return cancelled; },
        cancel(reason = 'cancel') { cleanup(reason); },
      };
      function cleanup(_reason) {
        if (cancelled) return;
        cancelled = true;
        if (quietTimer !== null) { try { clearTimeout(quietTimer); } catch { /* */ } quietTimer = null; }
        if (hardTimer !== null) { try { clearTimeout(hardTimer); } catch { /* */ } hardTimer = null; }
        try { observer?.disconnect?.(); } catch { /* */ }
        observer = null;
        for (const t of USER_GESTURE_EVENTS) {
          try { win?.removeEventListener?.(t, onUser); } catch { /* shim has none */ }
          try { doc?.removeEventListener?.(t, onUser); } catch { /* */ }
        }
        if (state.settle === handle) state.settle = null;
      }
      function onUser(event) {
        if (event && event.isTrusted === false) return;
        if (event?.type === 'keydown') {
          const k = event.key;
          if (!USER_GESTURE_KEYS.has(k) && k !== ' ') return;
        }
        state.restoreCancelled = true; // reapply() stays a no-op for good
        cleanup('user'); // golden rule: never fight the user
      }
      for (const t of USER_GESTURE_EVENTS) {
        try { win?.addEventListener?.(t, onUser, { passive: true }); } catch { try { win?.addEventListener?.(t, onUser); } catch { /* shim */ } }
        try { doc?.addEventListener?.(t, onUser); } catch { /* */ }
      }
      function reapply() {
        if (cancelled || token !== state.token) return;
        if (!snap || !targetRoot) return;
        const metrics = metricsOf(contentVersion);
        const match = matchScrollAnchor(snap.anchor, targetRoot, win);
        const decision = resolveAdaptiveScroll(snap, metrics, match, {});
        const heightChanged = Math.abs(metrics.scrollHeight - lastScrollHeight) > 8;
        const shifted = Math.abs(decision.y - num(win?.scrollY ?? globalThis.scrollY, 0)) > 8;
        if (heightChanged || shifted) {
          state.isRestoring = true;
          try { controller._scrollToY(decision.y); controller.restoreSecondary(snap, targetRoot); }
          finally { state.isRestoring = false; }
          lastY = decision.y;
        }
        lastScrollHeight = metrics.scrollHeight;
      }
      try {
        if (typeof globalThis.ResizeObserver === 'function' && targetRoot) {
          observer = new globalThis.ResizeObserver(() => {
            if (cancelled) return;
            if (quietTimer !== null) { try { clearTimeout(quietTimer); } catch { /* */ } }
            try { quietTimer = setTimeout(reapply, quietMs); } catch { /* headless */ }
          });
          const observeTarget = mainEl() || targetRoot;
          observer.observe?.(observeTarget);
        }
      } catch { observer = null; }
      try { hardTimer = setTimeout(() => cleanup('hard-cap'), hardMs); } catch { /* headless */ }
      state.settle = handle;
      handle._reapply = reapply;
      handle._cleanup = cleanup;
      return handle;
    },
    cancelSettle(reason = 'cancel') {
      const settle = state.settle;
      if (settle) { try { settle.cancel(reason); } catch { /* */ } }
      state.settle = null;
    },
    // Test / integration aid: capture a snapshot object without saving.
    peekSnapshot() { return captureSnapshotNow(); },
    _isSuppressed: isSuppressed,
    _metricsOf: metricsOf,
  };
  return controller;
}
// --------------------------------------------------------------- singleton
let singleton = null;
export function initScrollRestoration(env = {}) {
  if (!singleton) singleton = createScrollRestoration(env);
  singleton.init();
  return singleton;
}
export function getScrollRestoration() {
  return singleton || initScrollRestoration();
}
export function getActiveScrollRestore() {
  const s = singleton?.state;
  if (!s?.active || s.restoreCancelled || s.active.token !== s.token) return null;
  return s.active;
}
export function getActiveScrollRestoreSnapshot() {
  return getActiveScrollRestore()?.snapshot || null;
}
