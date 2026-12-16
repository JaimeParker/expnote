// Methodology supplement (附属) DOCs, presentation layer only.
// Server contract: every topic doc row and every standalone DOC payload
// may carry `supplements` and `supplementParents`, both lists of
// {slot,address,docId,versionSeq,title,owned}. On a parent's
// `supplements` docId/versionSeq/title name the CHILD document; on a
// child's `supplementParents` they name the PARENT, while `address`
// stays the level alias (DOC-0047/S01). Internal ANN addresses are
// untouched: links below always use the real docId (the alias is only
// shown), so ?ann= resolution keeps working on the child's own page.
import {h, chip, documentHref} from '/research/ui.js';
import {t, bind} from '/research/i18n-research.js';
import {mathNodes} from '/research/math.js';

function bindText(el, key, params) {
  bind(el, 'text', () => t(key, typeof params === 'function' ? params() : params));
  return el;
}
const docIdOf = (doc) => doc?.doc_id || doc?.docId || null;
function versionOf(entry) {
  const v = entry?.versionSeq ?? entry?.version_seq ?? null;
  if (v === null || v === undefined || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : v;
}
// One normalized supplement entry, or null for junk. Missing fields stay
// empty instead of dropping the entry: a row the server sent is shown.
export function normalizeSupplement(entry) {
  if (!entry || typeof entry !== 'object') return null;
  const address = String(entry.address || '');
  const slot = String(entry.slot || address.split('/')[1] || '');
  const parentFromAddress = address.split('/')[0] || '';
  return {
    slot,
    address: address || (slot ? `${parentFromAddress}/${slot}` : ''),
    docId: entry.docId || entry.doc_id || null,
    versionSeq: versionOf(entry),
    title: String(entry.title || ''),
    owned: entry.owned === true,
  };
}
export function normalizeSupplements(list) {
  if (!Array.isArray(list)) return [];
  return list.map(normalizeSupplement).filter(Boolean);
}
export const supplementsOf = (doc) => normalizeSupplements(doc?.supplements);
export const supplementParentsOf = (doc) => normalizeSupplements(doc?.supplementParents);
// The parent doc id an entry belongs to: its address prefix, else the row.
export function supplementParentId(entry, fallback = null) {
  const fromAddress = String(entry?.address || '').split('/')[0];
  return fromAddress || docIdOf(fallback) || (typeof fallback === 'string' ? fallback : null);
}
// The level alias shown for an entry (DOC-0047/S01), presentation only.
export function supplementAlias(entry, parent = null) {
  const e = normalizeSupplement(entry) || {};
  if (e.address) return e.address;
  const parentId = supplementParentId(e, parent);
  return parentId && e.slot ? `${parentId}/${e.slot}` : (e.slot || e.docId || '');
}
function appendParams(baseHref, params) {
  const clean = {};
  for (const [k, v] of Object.entries(params)) if (v !== null && v !== undefined && v !== '') clean[k] = v;
  const qs = new URLSearchParams(clean).toString();
  return qs ? `${baseHref}${baseHref.includes('?') ? '&' : '?'}${qs}` : baseHref;
}
// Jump to a child supplement: its REAL docId at its own version, carrying
// the source parent + the parent version being viewed (pv) + the slot.
export function supplementChildHref(project, parentDoc, entry) {
  const e = normalizeSupplement(entry);
  if (!e?.docId) return null;
  const parentId = supplementParentId(e, parentDoc);
  const pv = parentDoc && typeof parentDoc === 'object'
    ? (parentDoc.versionSeq ?? parentDoc.current_version_seq ?? null)
    : null;
  const base = String(documentHref(project, {doc_id: e.docId})).split('?')[0];
  return appendParams(base, {v: e.versionSeq, parent: parentId, pv, slot: e.slot || null});
}
// Back to the parent document at the recorded parent version.
export function supplementParentHref(project, entry) {
  const e = normalizeSupplement(entry);
  if (!e?.docId) return null;
  return documentHref(project, {doc_id: e.docId}, {version: e.versionSeq ?? undefined});
}
function paramGet(params, key) {
  if (!params) return null;
  if (typeof params.get === 'function') return params.get(key);
  return params[key] ?? null;
}
// The source parent of the document being read, if any. URL params
// (parent/pv/slot, set by supplementChildHref) win over the payload so a
// version switch on the child still lands on the original parent
// version; with no params the payload's supplementParents speak (a child
// opened directly, e.g. from a bookmark, can still view its source).
// Null when the payload carries no supplement data: old pages unchanged.
export function resolveSupplementSource(payload, params) {
  const parents = supplementParentsOf(payload);
  const pParent = paramGet(params, 'parent');
  const pSlot = paramGet(params, 'slot');
  const pPv = paramGet(params, 'pv');
  if (pParent && pSlot) {
    const hit = parents.find(e => e.slot === pSlot && supplementParentId(e) === pParent);
    if (hit) return {...hit, slot: String(pSlot), address: hit.address || `${pParent}/${pSlot}`, docId: String(pParent), versionSeq: pPv !== null && pPv !== undefined && pPv !== '' ? versionOf({versionSeq: pPv}) : hit.versionSeq};
    return {slot: String(pSlot), address: `${pParent}/${pSlot}`, docId: String(pParent), versionSeq: versionOf({versionSeq: pPv}), title: '', owned: false};
  }
  return parents[0] || null;
}
// Child docIds already listed, by group, under a parent row in this
// topic: owned supplements whose parent row is present. Only those rows
// hide on the Topic page (the child stays reachable through its parent's
// fold, so no document is lost). A grouped child that itself parents
// supplements keeps its row: hiding it would hide its whole fold.
export function groupedSupplementChildIds(docs) {
  const list = Array.isArray(docs) ? docs : [];
  const present = new Map(list.map(doc => [docIdOf(doc), doc]));
  const hidden = new Set();
  for (const doc of list) {
    const parentId = docIdOf(doc);
    if (!parentId || !present.has(parentId)) continue;
    for (const e of supplementsOf(doc)) {
      if (e.owned !== true || !e.docId || !present.has(e.docId)) continue;
      if (supplementParentId(e, parentId) !== parentId) continue;
      const childRow = present.get(e.docId);
      if (childRow?.current_version_seq && childRow.current_version_seq !== e.versionSeq) continue;
      if (childRow && supplementsOf(childRow).length) continue;
      hidden.add(e.docId);
    }
  }
  return hidden;
}
export function visibleTopicDocs(docs) {
  const list = Array.isArray(docs) ? docs : [];
  const hidden = groupedSupplementChildIds(list);
  return list.filter(doc => !hidden.has(docIdOf(doc)));
}
// Reading-position handoff: leaving a main document for a supplement
// remembers the scroll anchor (captureScrollAnchor's plain shape) under
// the parent doc + viewed version; returning consumes it once.
export function supplementReturnKey(parentDocId, parentVersionSeq) {
  return `expnote.supplementReturn.${parentDocId}.${parentVersionSeq ?? 'current'}`;
}
export function rememberReturnPosition(storage, parentDocId, parentVersionSeq, anchor) {
  if (!storage || !parentDocId || !anchor) return;
  try { storage.setItem(supplementReturnKey(parentDocId, parentVersionSeq), JSON.stringify(anchor)); } catch { /* private mode */ }
}
export function takeReturnPosition(storage, parentDocId, parentVersionSeq) {
  if (!storage || !parentDocId) return null;
  const key = supplementReturnKey(parentDocId, parentVersionSeq);
  try {
    const raw = storage.getItem(key);
    if (raw === null || raw === undefined) return null;
    storage.removeItem(key);
    return JSON.parse(raw);
  } catch { return null; }
}
export function supplementSessionStorage() {
  try { return globalThis.sessionStorage || globalThis.window?.sessionStorage || null; } catch { return null; }
}
// The hierarchical supplement list: level alias, linked title (by the
// child's real docId), its version. `onNavigate(entry, event)` runs on
// a link click (the main-document page uses it to remember the reading
// position before the router swaps views).
export function supplementList(project, parentDoc, entries, {onNavigate} = {}) {
  const list = normalizeSupplements(entries);
  return h('ul', {class: 'doc-supplements-list'}, list.map(raw => {
    const e = normalizeSupplement(raw);
    const alias = supplementAlias(e, parentDoc);
    const href = supplementChildHref(project, parentDoc, e);
    const label = e.title || alias;
    return h('li', {class: 'doc-supplement-item', 'data-slot': e.slot || null, 'data-address': alias || null, 'data-doc-id': e.docId || null},
      h('span', {class: 'num doc-supplement-alias'}, alias),
      ' ',
      href ? h('a', {class: 'doc-supplement-link', href, title: alias || null, onclick: onNavigate ? (event) => onNavigate(e, event) : null}, mathNodes(label)) : h('span', {class: 'doc-supplement-label'}, mathNodes(label)),
      e.versionSeq !== null && e.versionSeq !== undefined ? [' ', chip(`v${e.versionSeq}`, 'muted')] : null,
    );
  }));
}
// Topic Documents fold: one collapsed row per parent, its summary
// carrying the supplement count; expanded it lists the hierarchy.
export function supplementFold(project, parentDoc, entries, opts = {}) {
  const list = normalizeSupplements(entries);
  if (!list.length) return null;
  const parentId = docIdOf(parentDoc) || supplementParentId(list[0]);
  return h('details', {class: 'discuss-doc-supplements doc-supplement-fold', 'data-supplements-for': parentId || null, 'data-supplement-count': String(list.length)},
    bindText(h('summary', {class: 'discuss-doc-supplements-summary'}), 'disc.supplements.count', {count: list.length}),
    supplementList(project, parentDoc, list, opts));
}
// The same list as a titled section, for the main document's left
// Contents (the doc-page outline mounts one copy in the side rail and
// one in the narrow fold).
export function supplementContentsSection(project, parentDoc, entries, opts = {}) {
  const list = normalizeSupplements(entries);
  if (!list.length) return null;
  const parentId = docIdOf(parentDoc) || supplementParentId(list[0]);
  const section = h('section', {class: 'outline-supplements doc-supplements-contents', 'data-supplements-for': parentId || null},
    bindText(h('h3', {class: 'outline-supplements-title'}), 'disc.supplements.title'),
    supplementList(project, parentDoc, list, opts));
  bind(section, 'aria-label', () => t('disc.supplements.title'));
  return section;
}
// A supplement document's source banner: the level alias and parent
// title, a version chip, and the way back to the original parent
// version. Shown whenever resolveSupplementSource found a source
// (payload supplementParents, or the parent/pv/slot URL params).
export function supplementSourceBanner(project, source) {
  const e = normalizeSupplement(source);
  if (!e?.docId) return null;
  const alias = supplementAlias(e);
  const href = supplementParentHref(project, e);
  return h('aside', {class: 'discussion-banner discuss-supplement-source', 'data-supplement-address': alias || null, 'data-slot': e.slot || null},
    bindText(h('strong', null), 'disc.supplements.sourceTitle'),
    ' ',
    bindText(h('span', null), 'disc.supplements.ofParent', {slot: e.slot || alias, parent: e.docId}),
    e.title ? [' ', h('span', {class: 'discuss-supplement-source-title'}, mathNodes(e.title))] : null,
    alias ? [' ', h('span', {class: 'num discuss-supplement-alias'}, alias)] : null,
    e.versionSeq !== null && e.versionSeq !== undefined ? [' ', chip(`v${e.versionSeq}`, 'info')] : null,
    href ? bindText(h('a', {class: 'btn small discuss-supplement-back', href}), 'disc.supplements.backToSource') : null);
}
export function supplementAliasChip(source) {
  const e = normalizeSupplement(source);
  const alias = e ? supplementAlias(e) : '';
  return alias ? chip(alias, 'muted') : null;
}
