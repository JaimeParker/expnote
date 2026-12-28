import { h, bindText, chip, docLabel, emptyState, icon, led, liveChip, liveLabel, mdBlock, segmented, store, withStyle } from '/research/ui.js';
import { mathNodes, renderMath } from '/research/math.js';
import { authorOf, awaitingLine, mentionHint, messageRow, overlappingThreads, replyAuthors, threadPicker, threadProducts } from '/research/thread-ui.js';
import { avatarEl } from '/research/avatars.js';
import { t, bind, onLangChange, getLang, has, formatError } from '/research/i18n-research.js';

function enumLabel(prefix, value) {
  const raw = String(value ?? '');
  const key = `${prefix}.${raw}`;
  return raw && has(key) ? t(key) : raw;
}
function boundChip(prefix, value, tone) {
  const c = chip(enumLabel(prefix, value), tone);
  if (c) bind(c, 'text', () => enumLabel(prefix, value));
  return c;
}
// A compact card action: a native icon-only button whose accessible name
// and tooltip follow the language (the visible text used to carry both).
function iconButton(className, iconName, labelKey, onclick) {
  const btn = h('button', {type:'button', class:`btn small ghost annotation-icon-button ${className}`, onclick}, icon(iconName));
  bind(btn, 'title', () => t(labelKey));
  bind(btn, 'aria-label', () => t(labelKey));
  return btn;
}
export const ANNOTATION_CATEGORIES = ['read', 'dispatch', 'revise', 'note'];
// The draft select offers only these two: every other stored category
// (`dispatch`/`revise` from an older publish, or none at all) is sent to the
// agent, so it reads as the plain annotation `read`.
export const DRAFT_CATEGORIES = ['read', 'note'];
// The reader's intent for an annotation (workflow v2): plain feedback, a
// question for the agent, a revision, or research. Record-only is not an
// intent: it is the `note` category. A row written before intents existed
// (or one whose reader never chose) carries none and reads as null.
export const ANNOTATION_INTENTS = ['comment', 'question', 'revision', 'research'];
// What a thread's status control can offer, in this order.
export const ANNOTATION_STATUSES = ['open', 'needs_research', 'answered', 'settled', 'dismissed'];
// How far a page supports annotation: one declaration (`static annotations`
// on the page class, doc-page.js), narrowed by the payload's capabilities.
//   intents  what the composer offers: `question` is Ask now. With drafts all
//            are the intent select of a saved annotation; without, the others
//            and the record-only note are the types of Save note.
//   drafts   a saved annotation waits: the category select, Save, draft cards.
//            Without drafts a saved note is with the agent at once.
//   batches  the Review complete queue, the published batches and rounds
//   decide   Record decision
//   statuses what the status control offers (`needs_research` only where
//            research links are mounted, that is with batches)
//   recordVersion  the page's "Record this version" button
// The default, with no declaration at all, is the full methodology set.
export const FULL_ANNOTATIONS = Object.freeze({
  intents: ANNOTATION_INTENTS, drafts: true, batches: true, decide: true,
  statuses: ANNOTATION_STATUSES, recordVersion: false,
});
// The features a page shows: what it declared. The server's capabilities
// (`annotate`, `edit`, `editLock`, ... from doc_capabilities) carry no feature
// keys; only `annotate: false` (an older version, a locked page) takes
// "Record this version" away.
export function annotationFeatures(declared = FULL_ANNOTATIONS, caps = {}) {
  const d = declared || {};
  const batches = Boolean(d.batches);
  return {
    intents: ANNOTATION_INTENTS.filter(i => (d.intents || []).includes(i)),
    drafts: Boolean(d.drafts),
    batches,
    decide: Boolean(d.decide),
    statuses: ANNOTATION_STATUSES.filter(s => (d.statuses || []).includes(s) && (s !== 'needs_research' || batches)),
    recordVersion: Boolean(d.recordVersion) && caps.annotate !== false,
  };
}
export function intentOf(input) {
  const v = typeof input === 'string' ? input : (input?.intent ?? input?.value);
  return ANNOTATION_INTENTS.includes(v) ? v : null;
}
// What a create/update write sends as `intent`: a note has none, anything
// else defaults to plain feedback (the design's default intent).
export function intentForWrite(input, category) {
  if (category === 'note') return null;
  return intentOf(input) ?? 'comment';
}
export function categoryOf(input) {
  const v = typeof input === 'string' ? input : (input?.category ?? input?.value);
  return ANNOTATION_CATEGORIES.includes(v) ? v : 'read';
}
export function draftCategoryOf(input) {
  const v = typeof input === 'string' ? input : (input?.category ?? input?.value);
  return v === 'note' ? 'note' : 'read';
}
export function categoryCounts(drafts) {
  const counts = {};
  for (const d of drafts || []) {
    const cat = categoryOf(d);
    counts[cat] = (counts[cat] || 0) + 1;
  }
  const ordered = {};
  for (const c of ANNOTATION_CATEGORIES) if (counts[c] > 0) ordered[c] = counts[c];
  return ordered;
}
function categoryTone(c) {
  const cat = categoryOf(c);
  return cat === 'dispatch' ? 'warn' : cat === 'revise' ? 'accent' : cat === 'note' ? 'muted' : 'info';
}
function intentTone(intent) {
  return intent === 'question' ? 'warn' : intent === 'revision' ? 'accent' : intent === 'research' ? 'info' : 'muted';
}
// What a note is for where it is sent on save (no drafts): one of the declared
// intents but the question, which is Ask now, or record only. One value stands
// for the stored `category` and `intent`.
export function noteTypeOf(ann) {
  return categoryOf(ann) === 'note' ? 'note' : intentOf(ann) ?? 'comment';
}
export function noteRouting(type) {
  return {category: type === 'note' ? 'note' : 'read', intent: intentForWrite(type, type)};
}
// One select over a fixed vocabulary: the value is normalized on the way in
// and on the way out, and the option labels follow the language live.
function setSelectValue(sel, value, normalize = draftCategoryOf) {
  const v = normalize(value);
  if (sel) sel.value = v;
  for (const opt of sel?.byTag?.('option') || []) {
    const on = opt.getAttribute?.('value') === v;
    if (on) opt.setAttribute?.('selected', ''); else opt.removeAttribute?.('selected');
    opt.selected = on;
  }
  return v;
}
function selectValue(sel, allowed = DRAFT_CATEGORIES, normalize = draftCategoryOf) {
  if (sel?.value && allowed.includes(sel.value)) return sel.value;
  const opt = (sel?.byTag?.('option') || []).find(o => o.getAttribute?.('selected') !== null || o.selected);
  return normalize(opt?.getAttribute?.('value'));
}
function choiceSelect(className, labelPrefix, ariaKey, options, current, normalize, onchange) {
  let sel = null;
  sel = h('select', {class:className, onchange: onchange ? e => onchange(e, sel) : null}, options.map(v => {
    const opt = h('option', {value:v}, enumLabel(labelPrefix, v));
    bind(opt, 'text', () => enumLabel(labelPrefix, v));
    return opt;
  }));
  bind(sel, 'aria-label', () => t(ariaKey));
  setSelectValue(sel, current, normalize);
  return sel;
}
function categorySelect(current, onchange) {
  return choiceSelect('annotation-category-select', 'ann.draftCategory', 'ann.category.aria', DRAFT_CATEGORIES, current, draftCategoryOf, onchange);
}
function intentSelect(current, onchange, intents = ANNOTATION_INTENTS) {
  return choiceSelect('annotation-intent-select', 'ann.intent', 'ann.intent.aria', intents, current, v => intentOf(v) ?? 'comment', onchange);
}
function noteTypeSelect(current, intents, onchange) {
  const types = [...intents.filter(i => i !== 'question'), 'note'];
  return choiceSelect('annotation-note-type-select', 'ann.noteType', 'ann.noteType.aria', types, current,
    v => { const type = typeof v === 'string' ? v : noteTypeOf(v); return types.includes(type) ? type : types[0]; }, onchange);
}
// Stock batch actions (methodology_data/batch_actions.json): the visible label is
// localized only when all four stock fields match; a customized action stays verbatim.
const STOCK_BATCH_ACTIONS = {
  rewrite: {key:'rewrite', label:'按批注改写当前 document（同一 document 的新版本）', delivers:'version', needsText:false},
  research: {key:'research', label:'深入调研后写下一份 document', delivers:'document', needsText:false},
  free: {key:'free', label:'自由写一句指示', delivers:'any', needsText:true},
  'record-only': {key:'record-only', label:'只记录，不要 agent 做事', delivers:'none', needsText:false},
};
function actionKeyOf(a) { return a?.key || a?.action_key || ''; }
export function isStockBatchAction(a) {
  if (!a) return false;
  const stock = STOCK_BATCH_ACTIONS[actionKeyOf(a)];
  if (!stock) return false;
  const needsText = a.needsText !== undefined ? a.needsText : a.needs_text;
  return a.label === stock.label && a.delivers === stock.delivers && Boolean(needsText) === stock.needsText;
}
export function batchActionLabel(a) {
  if (!a) return '';
  if (isStockBatchAction(a)) return t(`ann.batchAction.${actionKeyOf(a)}`);
  return a.label || actionKeyOf(a) || '';
}

function setHidden(el, hide) {
  if (!el) return;
  el.hidden = Boolean(hide);
  if (hide) el.setAttribute('hidden', '');
  else el.removeAttribute('hidden');
}
// A presence attribute: `''` when on, absent when off (never "null").
function setFlag(el, name, on) {
  if (!el) return;
  if (on) el.setAttribute(name, ''); else el.removeAttribute(name);
}

// Optional trailing `adapter` (see resolveAnnotatorAdapter): `hrefFor(ref)`
// may replace the legacy methodology hrefs below. `ref` is
// {kind:'decision',number,label,href,project} |
// {kind:'doc',docId,section,label,href,project} |
// {kind:'topic',topicId,label,href,project,ref:rawRef}; `href` is the legacy
// default. Returning a string overrides it; null/undefined keeps it.
export function replyRefs(reply, project, docs=[], onPeek=null, adapter=null) {
  let refs=reply.refs;
  if(!refs){try{refs=JSON.parse(reply.refs_json||'[]');}catch{refs=[];}}
  return h('div',{class:'chips reply-refs'},refs.map(ref=>{
    const [name,section]=ref.split(' §'), doc=docs.find(d=>[String(d.seq),String(d.seq).padStart(2,'0'),d.doc_id,d.file_key].includes(name));
    const decision=/^(?:D|DEC)-([0-9]+)$/.exec(ref);
    const legacyHref=decision?`#/p/${encodeURIComponent(project)}/decision/${Number(decision[1])}`:doc?`#/p/${encodeURIComponent(project)}/methodology/doc/${encodeURIComponent(doc.doc_id)}${section?'?section='+encodeURIComponent(section):''}`:`#/p/${encodeURIComponent(project)}/methodology/topic/${encodeURIComponent(reply.topic_id||'')}?ref=${encodeURIComponent(ref)}`;
    const refObj=decision?{kind:'decision',number:Number(decision[1]),label:ref,href:legacyHref,project}:doc?{kind:'doc',docId:doc.doc_id,section:section||'',label:ref,href:legacyHref,project}:{kind:'topic',topicId:reply.topic_id||'',label:ref,ref:ref,href:legacyHref,project};
    const replaced=adapter?.hrefFor?adapter.hrefFor(refObj):null;
    const href=typeof replaced==='string'?replaced:legacyHref;
    const onclick=onPeek&&(decision||doc)?e=>{
      e.preventDefault();
      if(decision) onPeek({kind:'decision',number:Number(decision[1]),label:ref,href});
      else onPeek({kind:'doc',docId:doc.doc_id,section:section||'',label:ref,href});
    }:null;
    return h('a',{class:'chip reply-ref-chip',href,onclick},mathNodes(ref));
  }));
}

// The canonical text stream and its chunks. One computed-style read per element
// (it used to be three). `byNode` maps each chunk's node to its index so a
// selection can be sliced by binary search instead of filtering every chunk.
export function readDocumentText(root) {
  let text = ''; const chunks = []; const byNode = new Map();
  function walk(node) {
    if (node.nodeType === 3) { const start = text.length; text += node.textContent; byNode.set(node, chunks.length); chunks.push({node, start, end: text.length}); return; }
    if (node.nodeType !== 1) return;
    let style = null;
    try { style = globalThis.getComputedStyle?.(node) ?? null; } catch { style = null; }
    if (node.matches('script,style,svg,button,input,textarea,select,[hidden],[aria-hidden="true"],[data-annotate-skip]') || (style && (['none','hidden'].includes(style.display) || style.visibility === 'hidden' || style.userSelect === 'none'))) return;
    if (node.matches('.math[data-display]')) { const start = text.length; text += node.dataset?.tex ?? node.getAttribute?.('data-tex') ?? node.textContent; byNode.set(node, chunks.length); chunks.push({node, start, end:text.length, atomic:true}); return; }
    for (const child of node.childNodes) walk(child);
    if (node.matches('p,li,pre,tr,td,th,h1,h2,h3,h4,h5,h6,br,.figure-block')) text += '\n';
  }
  walk(root); return {text, chunks, byNode};
}
// First chunk with end > pos / last chunk with start < pos (chunks are in
// document order with non-decreasing starts and ends).
function chunkAfter(chunks, pos) {
  let lo = 0, hi = chunks.length;
  while (lo < hi) { const mid = (lo + hi) >> 1; if (chunks[mid].end > pos) hi = mid; else lo = mid + 1; }
  return lo;
}
function chunkBefore(chunks, pos) {
  let lo = 0, hi = chunks.length;
  while (lo < hi) { const mid = (lo + hi) >> 1; if (chunks[mid].start < pos) lo = mid + 1; else hi = mid; }
  return lo - 1;
}
function indexFor(root, index) { return index && Array.isArray(index.chunks) ? index : readDocumentText(root); }
export function restoreRange(root, start, end, index = null) {
  if (!Number.isFinite(start) || !Number.isFinite(end) || end <= start) return null;
  const {chunks} = indexFor(root, index), range = document.createRange();
  const aIdx = chunkAfter(chunks, start), bIdx = chunkBefore(chunks, end);
  if (aIdx >= chunks.length || bIdx < aIdx) return null;
  const a = chunks[aIdx], b = chunks[bIdx];
  if (a.atomic) range.setStartBefore(a.node); else range.setStart(a.node, Math.max(0,start-a.start));
  if (b.atomic) range.setEndAfter(b.node); else range.setEnd(b.node, Math.min(b.end-b.start,end-b.start));
  return range;
}
export function resolveAnchorRange(root, anchor, index = null) {
  if (!anchor) return null;
  if (anchor.markerOnly && Number.isInteger(anchor.blockIndex)) {
    let block = null;
    try { block = root.querySelector?.(`[data-block-idx="${anchor.blockIndex}"]`); } catch { block = null; }
    if (!block) {
      const findBlock = node => {
        if (!node || node.nodeType !== 1) return null;
        if (node.getAttribute?.('data-block-idx') === String(anchor.blockIndex)) return node;
        for (const child of node.childNodes || []) { const found = findBlock(child); if (found) return found; }
        return null;
      };
      block = findBlock(root);
    }
    if (!block) return null;
    const markerRange = document.createRange();
    if (markerRange.selectNodeContents) markerRange.selectNodeContents(block);
    else { markerRange.setStartBefore?.(block); markerRange.setEndAfter?.(block); }
    return markerRange;
  }
  const idx = indexFor(root, index);
  const at = resolveAnchorOffsets(root, anchor, idx);
  return at ? restoreRange(root, at.start, at.end, idx) : null;
}
// Where a stored anchor's quote sits in the canonical text: {start, end} or null.
export function resolveAnchorOffsets(root, anchor, index = null) {
  if (!anchor) return null;
  const {text} = indexFor(root, index);
  const start = anchor.startOffset ?? anchor.start, end = anchor.endOffset ?? anchor.end;
  if (Number.isFinite(start) && Number.isFinite(end) && end > start) {
    if (!anchor.exact || text.slice(start, end) === anchor.exact) return {start, end};
  }
  const exact = anchor.exact;
  if (typeof exact !== 'string' || !exact.length) return null;
  const matches = [];
  let pos = text.indexOf(exact);
  while (pos !== -1) {
    matches.push(pos);
    pos = text.indexOf(exact, pos + 1);
  }
  if (!matches.length) return null;
  let best = matches[0];
  if (matches.length > 1) {
    const prefix = anchor.prefix || '', suffix = anchor.suffix || '';
    let bestScore = -1;
    for (const idx of matches) {
      let score = 0;
      if (prefix && text.slice(Math.max(0, idx - prefix.length), idx) === prefix) score += 2;
      if (suffix && text.slice(idx + exact.length, idx + exact.length + suffix.length) === suffix) score += 2;
      if (score > bestScore) { bestScore = score; best = idx; }
    }
  }
  return {start: best, end: best + exact.length};
}
// Split a range for display highlighting: text outside formulas keeps a
// CSS Highlight range, but no range may enter a rendered formula. KaTeX
// builds its glyphs from absolutely/fractionally positioned vlist spans
// (accents, bars, sub/superscripts live in separate rows), and painting a
// ::highlight fragment on the text nodes inside .katex clips or shifts
// those pieces (a \tilde accent loses its base glyph, a \bar is cut).
// Formulas intersecting the range are returned whole instead, to be
// marked by a class on the .math wrapper that only paints a background.
export function splitRangeAroundFormulas(root, range, index = null) {
  if (!range || !range.startContainer || !range.endContainer) return {ranges: [], formulas: []};
  let idx = null;
  try { idx = indexFor(root, index); } catch { return {ranges: [range], formulas: []}; }
  const {chunks, byNode} = idx;
  if (!chunks?.length || !byNode) return {ranges: [range], formulas: []};
  const chunkOf = (node) => {
    for (let n = node; n; n = n.parentElement || n.parent) {
      if (byNode.has(n)) return chunks[byNode.get(n)];
      if (n === root) break;
    }
    return null;
  };
  // First/last chunk under a node, stopping at the first hit instead of
  // collecting every descendant chunk (element boundaries only need one).
  const firstDescendantChunk = (node) => {
    if (!node) return null;
    if (byNode.has(node)) return chunks[byNode.get(node)];
    for (const child of node.childNodes || []) { const found = firstDescendantChunk(child); if (found) return found; }
    return null;
  };
  const lastDescendantChunk = (node) => {
    if (!node) return null;
    if (byNode.has(node)) return chunks[byNode.get(node)];
    const children = node.childNodes || [];
    for (let i = children.length - 1; i >= 0; i--) { const found = lastDescendantChunk(children[i]); if (found) return found; }
    return null;
  };
  // Canonical offset of a range boundary. A boundary inside a formula
  // (a text node in the KaTeX subtree, or the .math element itself from
  // setStartBefore/setEndAfter) maps to the whole atomic chunk; an
  // element boundary (selectNodeContents, before/after a child) maps to
  // the first/last chunk on that side of it.
  const boundaryOffset = (container, offset, isStart) => {
    const direct = chunkOf(container);
    if (direct) {
      if (direct.atomic) return isStart ? direct.start : direct.end;
      if (container.nodeType === 3) return direct.start + (offset || 0);
    }
    if (container.nodeType === 1) {
      const children = container.childNodes || [];
      if (isStart) {
        for (let i = offset || 0; i < children.length; i++) { const found = firstDescendantChunk(children[i]); if (found) return found.start; }
        const last = lastDescendantChunk(container);
        return last ? last.end : null;
      }
      for (let i = Math.min(offset || 0, children.length) - 1; i >= 0; i--) { const found = lastDescendantChunk(children[i]); if (found) return found.end; }
      const first = firstDescendantChunk(container);
      return first ? first.start : null;
    }
    return null;
  };
  const start = boundaryOffset(range.startContainer, range.startOffset, true);
  const end = boundaryOffset(range.endContainer, range.endOffset, false);
  if (start === null || end === null || end <= start) return {ranges: [], formulas: []};
  // Only the chunks this range actually covers can hold a formula: binary
  // search to the first/last covered chunk, then walk that window. A short
  // plain-text range touches O(log n + covered) chunks, not the document.
  const loIdx = chunkAfter(chunks, start), hiIdx = chunkBefore(chunks, end);
  if (loIdx >= chunks.length || hiIdx < loIdx) return {ranges: [], formulas: []};
  const atomics = [];
  for (let i = loIdx; i <= hiIdx; i++) { const c = chunks[i]; if (c && c.atomic) atomics.push(c); }
  if (!atomics.length) return {ranges: [range], formulas: []};
  const ranges = [];
  let cursor = start;
  for (const atomic of atomics) {
    if (atomic.start > cursor) { const seg = restoreRange(root, cursor, Math.min(atomic.start, end), idx); if (seg) ranges.push(seg); }
    cursor = Math.max(cursor, atomic.end);
  }
  if (cursor < end) { const seg = restoreRange(root, cursor, end, idx); if (seg) ranges.push(seg); }
  return {ranges, formulas: atomics.map(c => c.node)};
}
// Split a range for display highlighting so that no part of it holds an image:
// the browser paints a ::highlight background over an <img>, which hides the
// figure. `images` are the document's, in order.
export function splitRangeAroundImages(range, images) {
  const ranges = [];
  let rest = range;
  for (const img of images) {
    if (!rest.intersectsNode?.(img)) continue;
    const before = document.createRange(), after = document.createRange();
    before.setStart(rest.startContainer, rest.startOffset); before.setEndBefore(img);
    after.setStartAfter(img); after.setEnd(rest.endContainer, rest.endOffset);
    ranges.push(before);
    rest = after;
  }
  return [...ranges, rest];
}
function addClassToken(el, cls) {
  if (!el || !cls) return;
  if (el.classList?.add) { el.classList.add(cls); return; }
  const cur = (el.getAttribute?.('class') || '').split(/\s+/).filter(Boolean);
  if (!cur.includes(cls)) el.setAttribute?.('class', [...cur, cls].join(' '));
}
function removeClassToken(el, cls) {
  if (!el || !cls) return;
  if (el.classList?.remove) { el.classList.remove(cls); return; }
  const cur = (el.getAttribute?.('class') || '').split(/\s+/).filter(t => t && t !== cls);
  el.setAttribute?.('class', cur.join(' '));
}
export function captureSelection(root, range, index = null) {
  const idx = indexFor(root, index); const {text, chunks} = idx;
  // Slice the candidate chunks between the boundary containers (walking up to a
  // chunk node covers selections inside a rendered formula) instead of testing
  // every chunk; fall back to the full intersectsNode scan when a boundary
  // container is not a chunk at all (e.g. an element range over the root).
  const chunkIndexOf = (container) => {
    if (!idx.byNode) return -1;
    for (let n = container; n; n = n.parentElement || n.parent) {
      if (idx.byNode.has(n)) return idx.byNode.get(n);
      if (n === root) break;
    }
    return -1;
  };
  const loIdx = chunkIndexOf(range.startContainer), hiIdx = chunkIndexOf(range.endContainer);
  const candidates = loIdx >= 0 && hiIdx >= loIdx ? chunks.slice(loIdx, hiIdx + 1) : chunks;
  const selected = candidates.filter(c => range.intersectsNode(c.node) && !(range.endContainer === c.node && range.endOffset === 0) && !(range.startContainer === c.node && range.startOffset === c.end-c.start));
  if (!selected.length) return null;
  const a=selected[0], b=selected.at(-1);
  const start=a.start+(range.startContainer===a.node&&!a.atomic?range.startOffset:0), end=b.start+(range.endContainer===b.node&&!b.atomic?range.endOffset:b.end-b.start);
  const block=(a.atomic?a.node:a.node.parentElement)?.closest('[data-block-idx]');
  const cell=(a.node.parentElement || a.node).closest('td,th'), last=(b.node.parentElement || b.node).closest('td,th');
  const layout=Number(root.getAttribute?.('data-anchor-layout') || root.dataset?.anchorLayout || 0);
  return {targetKind:a===b&&a.atomic?'formula':cell&&cell===last?'table_cell':'text', exact:text.slice(start,end), startOffset:start,endOffset:end,start,end, sectionPath:JSON.parse(block?.dataset.sectionPath||'[]'),blockIndex:block?+block.dataset.blockIdx:null, ...(layout>=2?{anchorLayout:layout}:{}), ...(a===b&&a.atomic?{formula:{mathIndex:+a.node.dataset.mathIndex,display:a.node.dataset.display==='1',tex:a.node.dataset.tex}}:{}), prefix:text.slice(Math.max(0,start-32),start),suffix:text.slice(end,end+32), ...(cell&&cell===last?{table:{tableIndex:+cell.dataset.tableIdx,row:+cell.dataset.row,col:+cell.dataset.col}}:{})};
}
export function composerKey(e, save, cancel) {
  if (e.isComposing || e.keyCode === 229) return;
  if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); save(); }
  if (e.key === 'Escape') { e.preventDefault(); cancel(); }
}
export function authorLabel(author) {
  if(author.author_type==='agent')return t('ann.author.agent',{model:author.author_model||'agent'});
  if(author.origin==='external_edit'){
    if(author.attribution==='marked')return t('ann.author.youDirectMarked');
    if(author.attribution==='assumed'&&author.user_attributed==='mine')return t('ann.author.youDirectMine');
    if(author.attribution==='assumed')return t('ann.author.youDirectAssumed');
    return t('ann.author.youDirect');
  }
  if(author.origin==='relayed')return author.confirmation==='unconfirmed'?t('ann.author.youRelayedUnconfirmed'):t('ann.author.youRelayed');
  return t('ann.author.you');
}
function highlight(name,ranges) { if (globalThis.CSS?.highlights && globalThis.Highlight) CSS.highlights.set(name,new Highlight(...ranges.filter(Boolean))); }
function statusTone(st) {
  return st==='settled'?'ok':st==='open'||st==='needs_research'?'info':st==='answered'?'warn':'muted';
}

export function publishRefusal(error) {
  const code=error?.code?`${error.code}: `:'';
  const text=error?.message||String(error);
  const lead=t(error?.code==='TIMEOUT'?'ann.publish.refusalTimeout':error?.status===409?'ann.publish.refusalStale':'ann.publish.refusalGeneric');
  return {lead,detail:`${code}${text}`};
}
// The publish counts of a set of drafts: `send` is every draft whose
// category is not `note` (the plain annotation, and older `dispatch`/
// `revise` drafts, all go to the agent); `notes` are the `note` drafts.
export function publishCounts(drafts) {
  let send = 0, notes = 0;
  for (const d of drafts || []) {
    if (categoryOf(d) === 'note') notes += 1; else send += 1;
  }
  return {send, notes};
}
function normalizePublishCounts(input) {
  if (input && ('send' in input || 'notes' in input)) {
    const send = Number(input.send), notes = Number(input.notes);
    return {send: Number.isFinite(send) && send > 0 ? send : 0, notes: Number.isFinite(notes) && notes > 0 ? notes : 0};
  }
  // The older per-category counts object: everything but `note` is sent.
  let send = 0;
  for (const c of ANNOTATION_CATEGORIES) {
    if (c === 'note') continue;
    const n = Number(input?.[c]);
    if (Number.isFinite(n) && n > 0) send += n;
  }
  const notes = Number(input?.note);
  return {send, notes: Number.isFinite(notes) && notes > 0 ? notes : 0};
}
// The publish dialog: the request form for the active draft batch — how
// many go to the agent and how many stay notes, what the agent should do
// with the sent ones (rewrite and/or follow-up research, or neither), and
// an optional note. `onPublish` gets {request:{rewrite, research, note},
// counts:{send, notes}} with the note trimmed. While the request runs the
// button is disabled (one publish per press); a refusal is said in the
// dialog's own language with the server's words under it; Esc closes the
// dialog and takes it out of the page. `countsInput` is {send, notes}
// (see publishCounts); the older {category: n} object still works.
//
// Review mode (workflow v2 B): `drafts` is given, and the dialog lists the
// batch's drafts one by one — a tick each, the quoted passage, the body
// (editable), the intent, and the notes set apart. Only the ticked drafts
// are published; what stays unticked waits in its draft batch. `onPublish`
// then also gets `selection: [{id, expectedVersion, body, intent,
// category}]` for the ticked ones only (notes included), with the edits
// made here, and `counts` counting that selection. Edits of unticked
// drafts are never written; the dialog says so before publishing them.
// Dialog edits are only in this dialog: Cancel writes nothing at all.
export function publishDialog(countsInput, onPublish, onCancel, drafts=null, context={}) {
  const review = Array.isArray(drafts);
  // Review mode keeps the batch's drafts as rows the user ticks, edits and
  // routes; nothing here writes until onPublish runs (Cancel writes nothing).
  const rows = review ? drafts.map(d => ({
    ann: d,
    // A saved annotation somebody already answered is sent as it is.
    locked: d?.visibility === 'published' && Boolean(d?.replies?.length),
    checked: categoryOf(d) !== 'note',
    body: String(d?.body ?? ''),
    intent: intentOf(d) ?? 'comment',
    // Untouched, a row keeps what it stores: an older `dispatch`/`revise`
    // draft stays that, and a row written before intents existed keeps no
    // intent (nothing is inferred for it).
    category: categoryOf(d),
    intentTouched: false,
    categoryTouched: false,
  })) : [];
  const fixedCounts = review ? {send: 0, notes: 0} : normalizePublishCounts(countsInput);
  const liveCounts = () => {
    if (!review) return fixedCounts;
    let send = 0, notes = 0;
    for (const r of rows) { if (!r.checked) continue; if (r.category === 'note') notes += 1; else send += 1; }
    return {send, notes};
  };
  const totalOf = () => { const c = liveCounts(); return c.send + c.notes; };
  const notesOnly = () => totalOf() > 0 && liveCounts().send === 0;
  const dialog = h('dialog', {class:`panel batch-publish-dialog${review ? ' is-review' : ''}`});
  bind(dialog, 'aria-label', () => t('ann.publish.dialogAria'));
  const error = h('p', {class:'annotation-error', role:'alert'});
  // The unticked-edits warning has its own class (not `annotation-error`),
  // so the page's one error line keeps its meaning and its selector.
  const warn = h('p', {class:'batch-publish-unselected-edits', role:'alert'});
  let busy = false;
  let lastError = null; // {refusal:error}
  let lastWarn = null; // {key, params}
  const renderError = () => {
    error.textContent = '';
    if (!lastError) return;
    if (lastError.key) error.textContent = t(lastError.key, lastError.params);
    else { const {lead, detail} = publishRefusal(lastError.refusal); error.append(lead, h('br'), h('span', {class:'small muted'}, detail)); }
  };
  const renderWarn = () => {
    warn.textContent = '';
    if (lastWarn) warn.textContent = t(lastWarn.key, lastWarn.params);
  };
  // The request goes to the agent only when something is sent: publishing
  // notes alone asks nothing, so the request stays empty.
  const requestOf = () => notesOnly()
    ? {rewrite:false, research:false, note:''}
    : {rewrite:Boolean(rewriteCheck.checked), research:Boolean(researchCheck.checked), note:String(noteInput.value || '').trim()};
  // The selection: the ticked rows only, notes included, each at the
  // version the page read and with the edits made here. An explicit empty
  // selection is refused by the server; it never falls back to everything.
  // A row the dialog did not touch keeps exactly what it stores: an older
  // `dispatch`/`revise` draft stays that, and a row written before intents
  // existed keeps no intent.
  const selectionOf = () => rows.filter(r => r.checked).map(r => r.locked ? {
    id: r.ann.id,
    expectedVersion: r.ann.version,
  } : ({
    id: r.ann.id,
    expectedVersion: r.ann.version,
    body: r.body,
    intent: r.category === 'note' ? null : (r.intentTouched ? r.intent : intentOf(r.ann)),
    category: r.categoryTouched ? r.category : categoryOf(r.ann),
  }));
  const editedUnselected = () => rows.filter(r => !r.checked && (
    r.body !== String(r.ann?.body ?? '')
    || (r.intentTouched && r.intent !== (intentOf(r.ann) ?? 'comment'))
    || (r.categoryTouched && r.category !== categoryOf(r.ann))));
  // An unticked row is not published, so its edits would be lost: say so
  // as soon as it happens (and keep saying it), rather than at submit.
  const syncWarn = () => {
    const stale = review ? editedUnselected() : [];
    lastWarn = stale.length ? {key:'ann.publish.unselectedEdits', params:{count: stale.length}} : null;
    renderWarn();
  };
  // A ticked row with no text cannot be published (the server refuses it);
  // the dialog says which row instead of posting.
  const blankSelected = () => rows.filter(r => r.checked && !r.body.trim());
  const refresh = () => {
    const n = totalOf();
    if (busy || !n) submit.setAttribute('disabled', ''); else submit.removeAttribute('disabled');
    if (busy) submit.setAttribute('aria-busy', 'true'); else submit.removeAttribute('aria-busy');
    // The wording follows the selection, not only the language: the bound
    // readers below re-run on a language switch, this runs on every tick.
    const c = liveCounts();
    const next = {summary: `${t('ann.publish.sendLine', {count: c.send})} · ${t('ann.publish.notesLine', {count: c.notes})}`, submit: t('ann.publish.submit', {count: n})};
    if (summaryLine.textContent !== next.summary) summaryLine.textContent = next.summary;
    if (submit.textContent !== next.submit) submit.textContent = next.submit;
  };
  const submit = bindText(h('button', {type:'button', class:'btn primary small', onclick: async () => {
    if (busy || !totalOf()) return;
    lastError = null; renderError();
    if (review) {
      syncWarn();
      const blank = blankSelected();
      if (blank.length) {
        lastError = {key:'ann.publish.bodyEmpty', params:{id: blank[0].ann.label || blank[0].ann.id}};
        renderError();
        return;
      }
    }
    busy = true; refresh();
    try {
      await onPublish?.({
        request: requestOf(),
        counts: {...liveCounts()},
        ...(review ? {selection: selectionOf()} : {}),
      });
    } catch (e) {
      lastError = {refusal:e}; renderError();
    } finally {
      busy = false; refresh();
    }
  }}, ''), () => t('ann.publish.submit', {count: totalOf()}));
  const heading = bindText(h('h2', null), 'ann.publish.summaryHeading');
  const versionLine = review && Number.isFinite(context?.versionSeq)
    ? h('p', {class:'muted small batch-publish-version-line'}, `v${context.versionSeq}`)
    : null;
  const summaryLine = h('p', {class:'muted small batch-publish-summary-line'});
  bind(summaryLine, 'text', () => { const c = liveCounts(); return `${t('ann.publish.sendLine', {count: c.send})} · ${t('ann.publish.notesLine', {count: c.notes})}`; });
  const cancelBtn = bindText(h('button', {type:'button', class:'btn small', onclick: () => onCancel?.()}), 'ann.publish.cancel');
  const ackHint = bindText(h('p', {class:'muted small batch-publish-ack-hint'}), 'ann.publish.ackHint');
  const refreshHint = () => {
    const hasSpecificRequest = rows.some(r => r.checked && r.category !== 'note' && r.intent !== 'comment');
    setHidden(ackHint, Boolean(hasSpecificRequest || rewriteCheck.checked || researchCheck.checked || String(noteInput.value || '').trim()));
  };
  const rewriteCheck = h('input', {type:'checkbox', class:'batch-publish-request-check', onchange: refreshHint});
  const researchCheck = h('input', {type:'checkbox', class:'batch-publish-request-check', onchange: refreshHint});
  const noteInput = h('textarea', {class:'batch-publish-request-note', onchange: refreshHint, oninput: refreshHint});
  bind(noteInput, 'aria-label', () => t('ann.publish.noteLabel'));
  const requestForm = h('div', {class:'batch-publish-request'},
    h('label', {class:'field check batch-publish-request-option'},
      rewriteCheck,
      bindText(h('span', null), 'ann.publish.rewrite'),
    ),
    h('label', {class:'field check batch-publish-request-option'},
      researchCheck,
      bindText(h('span', null), 'ann.publish.research'),
    ),
    h('label', {class:'field batch-publish-request-note-field'},
      bindText(h('span', null), 'ann.publish.noteLabel'),
      noteInput,
    ),
    ackHint,
  );
  const notesOnlyLine = bindText(h('p', {class:'muted small batch-publish-notes-only'}), 'ann.publish.notesOnly');
  const emptyLine = bindText(h('p', {class:'muted batch-publish-empty'}), review ? 'ann.publish.selectionEmpty' : 'ann.publish.noDrafts');
  // The form slot holds exactly one of the three: something sent -> the
  // request form; only notes -> the line saying nothing is sent; nothing
  // to publish -> the line saying so. An unused form is not in the page at
  // all (no stray controls, and the tab order stays what it was).
  const bodySlot = h('div', {class:'batch-publish-body-slot'});
  let shownBody = null;
  const syncBody = () => {
    const n = totalOf();
    const next = !n ? emptyLine : notesOnly() ? notesOnlyLine : requestForm;
    if (next === shownBody) return;
    if (shownBody) bodySlot.removeChild(shownBody);
    bodySlot.append(next);
    shownBody = next;
  };
  // Review mode: the batch's drafts one by one, the notes set apart. A row
  // keeps its draft's stored values until the user changes one.
  let reviewTree = null;
  if (review) {
    const sendList = h('ul', {class:'batch-publish-items'});
    const noteList = h('ul', {class:'batch-publish-items'});
    const noteSection = h('section', {class:'batch-publish-notes'},
      bindText(h('h3', null), 'ann.publish.notesHeading'),
      bindText(h('p', {class:'muted small batch-publish-notes-hint'}, null), 'ann.publish.notesHint'),
      noteList,
    );
    const sendSection = h('section', {class:'batch-publish-sends'},
      bindText(h('h3', null), 'ann.publish.sendsHeading'),
      sendList,
    );
    const sync = () => {
      for (const r of rows) {
        // An unticked row stays visible and editable -- it is simply not
        // published, and can be ticked again. Nothing is hidden but the
        // intent of a note (a note carries none).
        setFlag(r.el, 'data-selected', r.checked);
        setHidden(r.intentEl, r.category === 'note');
        r.el.setAttribute('data-category', r.category);
        setFlag(r.el, 'data-note', r.category === 'note');
      }
      setHidden(sendSection, !sendList.children.length);
      setHidden(noteSection, !noteList.children.length);
      refresh();
      syncBody();
      refreshHint();
      syncWarn();
    };
    for (const r of rows) {
      const name = r.ann.label || r.ann.id;
      const check = h('input', {type:'checkbox', class:'batch-publish-select', onchange: e => {
        r.checked = Boolean(e.target.checked);
        sync();
      }});
      if (r.checked) check.setAttribute('checked', '');
      bind(check, 'aria-label', () => t('ann.publish.selectAria', {id: name}));
      const body = h('textarea', {class:'batch-publish-item-body', oninput: e => {
        r.body = String(e.target.value ?? '');
        syncWarn();
      }});
      body.value = r.body;
      bind(body, 'aria-label', () => t('ann.publish.bodyAria', {id: name}));
      if (r.locked) body.setAttribute('disabled', '');
      r.intentEl = intentSelect(r.intent, (e, sel) => {
        r.intent = selectValue(sel, ANNOTATION_INTENTS, v => intentOf(v) ?? 'comment');
        r.intentTouched = true;
        refreshHint();
        syncWarn();
      });
      const category = categorySelect(r.category, (e, sel) => {
        r.category = draftCategoryOf(selectValue(sel));
        r.categoryTouched = true;
        // A note is record-only: it carries no intent. Turning one back
        // into a sendable annotation restores plain feedback.
        if (r.category === 'note') { r.intent = 'comment'; r.intentTouched = true; }
        const destination = r.category === 'note' ? noteList : sendList;
        destination.append(r.el);
        sel.focus?.({preventScroll:true});
        setSelectValue(r.intentEl, r.intent, v => intentOf(v) ?? 'comment');
        sync();
      });
      const quote = r.ann?.anchor?.exact
        ? h('blockquote', {class:'annotation-quote-preview batch-publish-item-quote'}, String(r.ann.anchor.exact))
        : null;
      const section = sectionLabelOf(r.ann);
      if (r.locked) for (const control of [category, r.intentEl]) {
        for (const el of [control, ...(control.querySelectorAll?.('select, button') || [])]) el.setAttribute?.('disabled', '');
      }
      r.el = h('li', {class:'batch-publish-item', 'data-ann-id': r.ann.id, 'data-category': r.category, 'data-note': r.category === 'note' ? '' : null, 'data-selected': r.checked ? '' : null},        h('div', {class:'batch-publish-item-head'},
          h('label', {class:'batch-publish-item-check'}, check, h('span', {class:'num batch-publish-item-id'}, name)),
          section ? h('span', {class:'muted small batch-publish-item-section'}, section) : null,
        ),
        quote,
        body,
        h('div', {class:'batch-publish-item-routing'}, category, r.intentEl),
      );
      (r.category === 'note' ? noteList : sendList).append(r.el);
    }
    reviewTree = h('div', {class:'batch-publish-review'}, sendSection, noteSection);
    sync();
  }
  // Live language switch: bound texts relabel themselves and the checkbox
  // states / note text are untouched; only a shown refusal (whose lead is
  // in the dialog's language) needs a re-render.
  const unsubscribe = onLangChange(() => { renderError(); renderWarn(); });
  refresh();
  refreshHint();
  syncBody();
  // `append(null)` prints "null": the version line and the review list are optional.
  dialog.append(...[
    heading,
    versionLine,
    summaryLine,
    reviewTree,
    bodySlot,
    warn,
    error,
    h('div', {class:'actions'},
      submit,
      cancelBtn,
    ),
  ].filter(Boolean));
  dialog.addEventListener('close', () => { unsubscribe(); dialog.remove(); onCancel?.(); });
  return dialog;
}
// The section a draft was made under, as one line of text ('' when unknown).
function sectionLabelOf(ann) {
  const path = ann?.anchor?.sectionPath;
  if (!Array.isArray(path) || !path.length) return '';
  return path.map(String).filter(Boolean).join(' › ');
}

// What a published batch asks of the agent, as the page says it.
export function batchState(batch) {
  // A batch published by category is named by its category (the page's words); an older
  // batch by its action; a request batch by what the request asked for.
  const action=batch.category?t(`ann.category.${batch.category}`):batchActionLabel(batch.action);
  if(batch.state==='history')return t('ann.batchState.history');
  if(batch.state==='uninstructed')return t('ann.batchState.uninstructed');
  if(batch.state==='notes')return t('ann.batchState.notes');
  if(batch.state==='open'){
    if(batch.request){
      const parts=[];
      if(batch.request.rewrite)parts.push(t('ann.publish.rewrite'));
      if(batch.request.research)parts.push(t('ann.publish.research'));
      const handed=t('ann.batchState.open',{action:parts.length?parts.join(' + '):t(batch.request.perItem ? 'ann.batchState.perItem' : 'ann.batchState.readAcknowledge')});
      const note=String(batch.request.note||'').trim();
      return note?`${handed} · ${t('ann.batchState.requestNote',{note})}`:handed;
    }
    return batch.instruction?t('ann.batchState.openWithInstruction',{action,instruction:batch.instruction}):t('ann.batchState.open',{action});
  }
  if(batch.state==='delivered'){
    if(batch.delivered)return t('ann.batchState.deliveredDoc',{doc:batch.delivered.doc,version:batch.delivered.versionSeq});
    const records=batch.deliveredRecords||[];
    if(records.length)return t('ann.batchState.deliveredRecords',{records:records.join(getLang()==='en'?', ':'、')});
    // Closed with no delivery: an `ack` action, or any batch (a request
    // batch delivers `any`) the agent closed with `--ack`.
    return batch.deliveryNote?t('ann.batchState.acknowledgedNote',{note:batch.deliveryNote}):t('ann.batchState.acknowledged');
  }
  return '';
}

export function batchList(batches, project, adapter=null) {
  const href=batch=>{
    if(!batch.delivered)return null;
    const legacy=`#/p/${encodeURIComponent(project||'')}/methodology/doc/${encodeURIComponent(batch.delivered.doc)}?v=${batch.delivered.versionSeq}`;
    const replaced=adapter?.hrefFor?.({kind:'batch',batch,batchId:batch.batchId,docId:batch.delivered.doc,delivered:batch.delivered,versionSeq:batch.delivered.versionSeq,label:batch.delivered.doc,href:legacy,project});
    return typeof replaced==='string'?replaced:legacy;
  };
  return h('ul',{class:'batch-list'},batches.map(batch=>{
    const stateEl = href(batch) ? h('a',{class:'batch-delivery-link',href:href(batch)},batchState(batch)) : h('span',null,batchState(batch));
    bind(stateEl,'text',()=>batchState(batch));
    const source=batchSource(batch);
    const date=String((batch.state==='delivered'&&batch.closedAt)||batch.publishedAt||'').slice(0,10);
    const sourceEl=source?h('span',{class:'batch-source'},source):null;
    if(sourceEl)bind(sourceEl,'text',()=>batchSource(batch));
    return h('li',{class:'batch-row','data-batch':batch.batchId,'data-state':batch.state},
      led(BATCH_TONES[batch.state]?.led||'off'),
      h('div',{class:'batch-id-col'},h('span',{class:'num batch-id'},batch.batchId),sourceEl),
      h('div',{class:'batch-main'},
        h('div',{class:'batch-headline'},stateEl),
        batch.progress ? batchProgress(batch.progress) : null,
        batch.deliveryNote?h('p',{class:'batch-note'},batch.deliveryNote):null,
      ),
      h('div',{class:'batch-meta-col'},batchChip(batch),date?h('span',{class:'num batch-date'},date):null),
    );
  }));
}

// A batch's state as light and chip tones (the row's headline carries the full sentence).
const BATCH_TONES={uninstructed:{led:'warn',chip:'warn'},open:{led:'info',chip:'info'},delivered:{led:'ok',chip:'ok'},notes:{led:'off',chip:'muted'},history:{led:'off',chip:'muted'}};
function batchChip(batch){
  const tones=BATCH_TONES[batch.state];
  if(!tones)return chip(batch.state,'muted');
  const key=`ann.batchChip.${batch.state}`;
  return bind(chip(t(key),tones.chip),'text',()=>t(key));
}
// "DOC-0102 v1 · 3 annotations": where the batch was published and how many it holds.
function batchSource(batch){
  const parts=[];
  if(batch.docId)parts.push(batch.versionSeq!==null&&batch.versionSeq!==undefined?`${docLabel(batch.docId)} v${batch.versionSeq}`:docLabel(batch.docId));
  const count=Array.isArray(batch.annotations)?batch.annotations.length:0;
  if(count)parts.push(t('ann.batchSource.annotations',{count}));
  return parts.join(' · ');
}
// Delivery progress of a per-item batch: a segmented meter (delivered or resolved, still to
// deliver; widths set through the CSSOM, never a style attribute) and the words.
function batchProgress(progress){
  const resolved=(progress.userResolved||0)+(progress.agentResolved||0);
  // `pendingUserConfirmation`: delivered and not settled. It draws as delivered.
  const done=resolved+(progress.pendingUserConfirmation||0);
  const rest=Math.max(0,(progress.total||0)-done);
  const seg=(name,n)=>n>0?withStyle(h('i',{class:`batch-seg ${name}`}),'flex-grow',String(n)):null;
  return h('div',{class:'batch-progress-block'},
    done+rest>0?h('div',{class:'batch-meter','aria-hidden':'true'},seg('is-delivered',done),seg('is-pending',rest)):null,
    bindText(h('p',{class:'small num annotation-progress'}),'ann.batchState.progress',{...progress,resolved}),
  );
}

// Annotator adapter contract (optional trailing parameter of annotate();
// AnnotatableDocPage in doc-page.js builds one per page). It carries what
// differs per page: routes, hrefs, labels and writes, plus the page's
// `annotations` declaration (see FULL_ANNOTATIONS). Every field is optional;
// the defaults reproduce the pre-adapter (methodology) behaviour:
//   annotations -> the page's declaration (default: FULL_ANNOTATIONS),
//     narrowed by data.capabilities (annotationFeatures)
//   labelFor(ann) -> card title (default: ann.label || ann.id)
//   hrefForVersion(seq) -> the page of recorded version `seq`, for the
//     "View in vN" link of the earlier-versions cards
//   domIdFor(ann) -> card DOM id (default: ann.id, the internal id)
//   hrefFor(ref) -> href string to override a legacy link, else null
//     (refs: see replyRefs, plus {kind:'batch',...} and
//      {kind:'decision',number,annotation} for the decision chip)
//   annPath(ann, action) -> follow-up path (default:
//     `annotations/${ann.id}` + (action ? `/${action}` : ''))
//   createPath -> where Save creates a new annotation
//     (default: `docs/${data.doc_id}/annotations`)
//   send(intent, body) -> publishes a new annotation at once with `intent`
//     and returns the write's result; null offers no send button (default:
//     a question on `docs/${data.doc_id}/asks` when a doc id is known)
//   writeFor(ann, action) -> write fn for that annotation's follow-ups
//     (reply/status/edit/delete/decide/attribute); default: the page write.
//     Overview pages return a discussions-base write here while creates go
//     through the page write (the documents/{kind}/{ident} base).
export function resolveAnnotatorAdapter(data, adapter=null, write=null) {
  const caps = (data && data.capabilities) || {};
  return {
    raw: adapter || null,
    capabilities: caps,
    features: annotationFeatures(adapter?.annotations ?? FULL_ANNOTATIONS, caps),
    labelFor: ann => (adapter?.labelFor ? adapter.labelFor(ann) : (ann.label || ann.id)),
    domIdFor: ann => (adapter?.domIdFor ? adapter.domIdFor(ann) : ann.id),
    hrefFor: adapter?.hrefFor || null,
    hrefForVersion: adapter?.hrefForVersion || null,
    addRule: adapter?.addRule || null,
    annPath: (ann, action) => adapter?.annPath ? adapter.annPath(ann, action)
      : `annotations/${ann.id}${action ? `/${action}` : ''}`,
    createPath: adapter?.createPath ?? `docs/${data?.doc_id}/annotations`,
    send: adapter && 'send' in adapter ? adapter.send || null
      : data?.doc_id && write ? (intent, body) => write(`docs/${data.doc_id}/asks`, {...body, intent}, 'POST') : null,
    writeFor: (ann, action) => {
      const fn = adapter?.writeFor ? adapter.writeFor(ann, action) : null;
      return typeof fn === 'function' ? fn : null;
    },
  };
}
function findById(root, id) {
  if (!root || id === null || id === undefined) return null;
  const stack = [root];
  while (stack.length) {
    const node = stack.pop();
    if (node.nodeType === 1 && (node.getAttribute?.('id') === String(id) || node.id === String(id))) return node;
    for (const child of node.childNodes || []) stack.push(child);
  }
  return null;
}

// ---- workflow v2 A: folding and sending an existing draft ------------------
// The expanded threads of this document, remembered per project/document/
// version/ANN. A refresh (or a reply arriving) must never open or close a
// thread by itself: only the user does, and the user's choice survives the
// swap that rebuilds the panel.
const FOLD_STORE_KEY = 'annotationFoldState';
function foldStateKey(data, ann) {
  return [data?.project_id || '', data?.doc_id || '', data?.versionSeq ?? '', ann?.id || ''].join('|');
}
function readFoldState() {
  const saved = store.get(FOLD_STORE_KEY, {});
  return saved && typeof saved === 'object' ? saved : {};
}
function rememberedFold(key) {
  const value = readFoldState()[key];
  return value === true || value === false ? value : null;
}
function rememberFold(key, open) {
  const saved = {...readFoldState(), [key]: Boolean(open)};
  // Keep the store small: only the most recent entries are ever needed.
  const keys = Object.keys(saved);
  if (keys.length > 400) for (const old of keys.slice(0, keys.length - 400)) delete saved[old];
  store.set(FOLD_STORE_KEY, saved);
}
// A published annotation's thread is folded unless something asks for it
// open: the user expanded it, or it is an agent question still waiting for
// the user's answer. History stays folded.
function defaultFoldOpen(ann) {
  return ann.kind === 'agent_question' && ann.status === 'open';
}
// The first line of the annotation, for the folded row.
function foldPreview(ann) {
  const text = String(ann?.body ?? '').replace(/\s+/g, ' ').trim();
  return text.length > 120 ? `${text.slice(0, 120)}…` : text;
}
// The folded row's preview with its `$...$` formulas as math spans (typeset by the page pass).
export const foldPreviewNodes = (ann) => mathNodes(foldPreview(ann));
// What an amendment of the version did to the annotated passage
// (amend-anchors.js): the quote then and now, "X → Y", or that the passage
// was removed. Null when the text there is unchanged.
const clip = (text) => { const one = String(text ?? '').replace(/\s+/g, ' ').trim(); return one.length > 80 ? `${one.slice(0, 80)}…` : one; };
export function amendmentNote(ann) {
  if (ann?.passageRemoved) {
    const before = ann.anchor?.exact;
    return h('p', {class:'annotation-amend is-removed small', 'data-amend':'removed'},
      liveChip('ann.amend.removed', 'warn', null),
      before ? h('del', {class:'annotation-amend-before', title: String(before)}, clip(before)) : null);
  }
  const change = ann?.quoteChange;
  if (!change) return null;
  const note = h('p', {class:'annotation-amend small', 'data-amend':'changed'},
    h('del', {class:'annotation-amend-before', title: String(change.before ?? '')}, clip(change.before)),
    h('span', {class:'annotation-amend-arrow', 'aria-hidden':'true'}, ' → '),
    h('ins', {class:'annotation-amend-after', title: String(change.after ?? '')}, clip(change.after)));
  bind(note, 'aria-label', () => t('ann.amend.changedAria', {before: change.before ?? '', after: change.after ?? ''}));
  return note;
}
// The text an anchor was taken on, as the sha a draft edit sends with it: the
// text shown for a new selection; for the draft's own anchor, the revision of
// the shown version it was made on (rev 0 is the text the first amendment
// fixed). Undefined when the payload does not say.
function anchorTextSha(data, ann, anchor) {
  const rev = Number(ann?.anchorRev) || 0;
  if (!ann || anchor !== ann.anchor || rev >= (Number(data.amendRev) || 0)) return data.sha256;
  const amends = data.amends || [];
  return rev ? amends.find(a => Number(a.rev) === rev)?.sha256 : amends.find(a => Number(a.rev) === 1)?.parentSha256;
}
// A thread a reader can send at once: a draft of the active batch, not a
// note (a note is record-only until it is explicitly recategorised).
function canSendDraftNow(data, ann) {
  return Boolean(data?.activeDraftBatch?.batch_id)
    && ann?.visibility === 'draft'
    && ann?.batch_id === data.activeDraftBatch.batch_id
    && draftCategoryOf(ann) !== 'note'
    && !['revision', 'research'].includes(intentOf(ann));
}

// `reload({reveal})` reloads the page; `reveal` names a card the reload should
// bring into view (the one just created), since the panel may hide it.
export function annotate(root, data, write, reload, readonly=false, panelHost=null, onToast=null, adapter=null) {
  const A = resolveAnnotatorAdapter(data, adapter, write);
  const F = A.features;
  const writeForAnn = (ann, action) => A.writeFor(ann, action) || write;
  // After a create the new card is shown and flashed: it may land out of
  // sight in the sticky panel.
  const reloadRevealing = result => reload({reveal: (result?.data ?? result)?.annotation?.id ?? null});
  // A successful reply/status bumps the annotation version server-side.
  // Adopt the new version from the response (the annotation payload) so a
  // follow-up write from this same card -- e.g. while a preserved draft
  // holds the reload swap -- does not send the stale expectedVersion and
  // 409. Both endpoints bump by exactly one, the fallback when a write
  // returns no payload.
  const adoptAnnVersion = (ann, result) => {
    const row = result?.data ?? result;
    const v = row?.annotation?.version ?? row?.version;
    if (typeof v === 'number' && Number.isFinite(v)) ann.version = v;
    else if (typeof ann.version === 'number') ann.version += 1;
  };
  const panel=h('aside',{class:'annotation-panel'}), composer=h('div',{class:'annotation-composer'}), floating=h('button',{type:'button',class:'btn annotation-trigger',onpointerdown:e=>e.preventDefault()});
  bind(panel,'aria-label',()=>t('ann.composer.panelAria'));
  let floatingKind='text';
  const floatingKey=()=>floatingKind==='formula'?'ann.composer.triggerFormula':floatingKind==='table_cell'?'ann.composer.triggerCell':'ann.composer.trigger';
  floating.textContent=t(floatingKey());
  bind(floating,'text',()=>t(floatingKey()));
  setHidden(composer,true); setHidden(floating,true);
  let anchor=null, editing=null, dragging=false;
  // One canonical index for this reading of the document, reused by every
  // highlight/locate/capture instead of re-walking the DOM (and re-reading
  // computed styles) per annotation. Math spans are atomic chunks keyed by
  // their data-tex, so KaTeX rendering inside them does not stale the index;
  // any other mutation drops it and the next use rebuilds it once.
  let docIndex=null;
  const getIndex=()=>{ if(!docIndex) docIndex=readDocumentText(root); return docIndex; };
  const resolveAnn=(anchor)=>anchor?resolveAnchorRange(root,anchor,getIndex()):null;
  let indexObserver=null;
  if (typeof MutationObserver === 'function' && root) {
    try {
      // Highlighting a formula toggles only annotation-formula-* classes on
      // its .math wrapper; those tokens never affect the canonical stream,
      // so a mutation batch whose every record is such a toggle must not
      // invalidate the index (each invalidation would rebuild it and
      // re-read computed styles on the next hover). Any other change —
      // a non-formula class token, another attribute, character data,
      // child list — still drops the index.
      const FORMULA_CLASS_TOKEN=/^annotation-formula-(?:active|draft|published|pulse)$/;
      const onlyFormulaClassToggle=rec=>{
        if(!rec || rec.type!=='attributes' || rec.attributeName!=='class') return false;
        const before=new Set(String(rec.oldValue||'').split(/\s+/).filter(Boolean));
        const after=new Set(String(rec.target?.getAttribute?.('class')||'').split(/\s+/).filter(Boolean));
        for(const tok of before) if(!after.has(tok) && !FORMULA_CLASS_TOKEN.test(tok)) return false;
        for(const tok of after) if(!before.has(tok) && !FORMULA_CLASS_TOKEN.test(tok)) return false;
        return true;
      };
      indexObserver=new MutationObserver(records=>{
        if(Array.isArray(records) && records.length && records.every(onlyFormulaClassToggle)) return;
        docIndex=null;
      });
      indexObserver.observe(root,{childList:true,subtree:true,characterData:true,attributes:true,attributeOldValue:true,attributeFilter:['hidden','class','style','data-tex','data-display']});
    } catch { indexObserver=null; }
  }
  const error=h('p',{class:'annotation-error',role:'alert'}), quotePreview=h('blockquote',{class:'annotation-quote-preview'}), input=h('textarea');
  // A new selection over an existing thread's text continues that thread
  // unless the user asks for a separate one.
  let candidates=[], replyTo=null;
  const mention=mentionHint(input,()=>threadProducts(replyTo));
  // With drafts a saved annotation takes a category and an intent; without,
  // one select says what kind of note Save note sends.
  const composerCategory=F.drafts ? categorySelect('read') : null;
  const composerIntent=F.drafts ? intentSelect('comment', null, F.intents) : null;
  const composerNoteType=F.drafts ? null : noteTypeSelect('comment', F.intents, ()=>syncComposerRouting());
  const noteTypeRow=composerNoteType ? h('label',{class:'annotation-note-type small'},bindText(h('span',null),'ann.noteType.label'),composerNoteType) : null;
  // "仅记录": the note is not handed to the agent, and whoever can read the
  // document's annotations -- agent included -- can still read it. Saying so
  // here, next to the choice, is the whole point of the option.
  const noteHint=bindText(h('p',{class:'muted small annotation-note-hint'}),'ann.note.hint');
  const syncComposerRouting=()=>{
    const isNote=composerCategory ? selectValue(composerCategory)==='note' : composerNoteType.value==='note';
    setHidden(noteHint, !isNote);
    // A note is record-only: it carries no intent, so the select goes with it.
    setHidden(composerIntent, isNote);
  };
  composerCategory?.addEventListener?.('change',syncComposerRouting);
  syncComposerRouting();
  bind(input,'aria-label',()=>t('ann.composer.inputAria')); bind(input,'placeholder',()=>t('ann.composer.placeholder'));
  async function act(fn, okMsg=null) {
    try {
      error.textContent='';
      await fn();
      if (okMsg) onToast?.(okMsg);
    } catch(e) {
      const msg = formatError(e).message || e.message || String(e);
      error.textContent=msg;
      onToast?.(msg, {tone:'bad'});
      if (!composer.hidden) setHidden(composer,false);
    }
  }
  const hideFloating=()=>setHidden(floating,true);
  // Display highlight for one name: CSS Highlight ranges over the text
  // outside formulas and images, plus a paint-only class on each .math wrapper the
  // range covers (see splitRangeAroundFormulas). The per-kind sets track
  // which wrappers carry each class so replacing/clearing a highlight
  // leaves no stale formula marking behind.
  const FORMULA_CLASS={active:'annotation-formula-active',draft:'annotation-formula-draft',published:'annotation-formula-published',pulse:'annotation-formula-pulse'};
  const formulaHighlightSets=new Map();
  function applyHighlight(name,ranges) {
    const kind=String(name).replace('expnote-ann-','');
    const textRanges=[], formulas=new Set();
    const images=ranges?.some(Boolean) ? [...(root.querySelectorAll?.('img') || [])] : [];
    for (const r of ranges || []) {
      if (!r) continue;
      const split=splitRangeAroundFormulas(root,r,getIndex());
      for (const part of split.ranges) textRanges.push(...splitRangeAroundImages(part,images));
      for (const f of split.formulas) formulas.add(f);
    }
    highlight(name,textRanges);
    const cls=FORMULA_CLASS[kind];
    if (cls) {
      const prev=formulaHighlightSets.get(kind) || new Set();
      for (const el of prev) if (!formulas.has(el)) removeClassToken(el,cls);
      for (const el of formulas) addClassToken(el,cls);
      formulaHighlightSets.set(kind,formulas);
    }
  }
  // Pulse ownership: every externally-driven pulse set/clear bumps the
  // generation and cancels the previous Locate timer, so a timer can only
  // ever clear the pulse it set. Text ranges and formula classes always go
  // through applyHighlight together, so a stale clear can never split the
  // two paint paths. Unmount clears the timers outright.
  let pulseGeneration=0, pulseTimer=null;
  const flashTimers=new Set();
  function clearPulseTimer(){ if(pulseTimer!==null){ clearTimeout(pulseTimer); pulseTimer=null; } }
  function setPulseHighlight(ranges){
    clearPulseTimer();
    pulseGeneration++;
    applyHighlight('expnote-ann-pulse',ranges);
  }
  function clearPulseTimers(){
    clearPulseTimer();
    for(const id of flashTimers) clearTimeout(id);
    flashTimers.clear();
    pulseGeneration++;
  }
  const close=()=>{setHidden(composer,true); mention.hide(); hideFloating(); applyHighlight('expnote-ann-active',[]);};
  // Every create carries the shown version: an annotation is made on the
  // version the reader is looking at.
  const createBody=()=>({body:input.value,anchor,expectedSha256:data.sha256,...(Number.isInteger(data.versionSeq) ? {versionSeq:data.versionSeq} : {})});
  // One write per click: a second click while the first post is in
  // flight would publish the same annotation twice.
  let sending=false;
  const once=async(fn)=>{
    const buttons=[askBtn, saveBtn].filter(Boolean);
    sending=true; for(const btn of buttons) btn.setAttribute('disabled','');
    try { await fn(); } finally { sending=false; for(const btn of buttons) btn.removeAttribute('disabled'); }
  };
  const save=()=>sending ? undefined : act(()=>once(async()=>{
    if(!input.value.trim()) return;
    const category=F.drafts ? selectValue(composerCategory) : undefined;
    const intent=F.drafts ? intentForWrite(selectValue(composerIntent, F.intents, v => intentOf(v) ?? 'comment'), category) : undefined;
    // An edit names the type only when it changes.
    const routing=F.drafts ? {category, intent}
      : editing && composerNoteType.value===noteTypeOf(editing) ? {} : noteRouting(composerNoteType.value);
    let created=null;
    if (editing) await writeForAnn(editing, '')(A.annPath(editing, ''),{body:input.value,anchor,expectedSha256:anchorTextSha(data,editing,anchor),expectedVersion:editing.version,...routing},'PATCH');
    else created=await write(A.createPath,{...createBody(),...routing},'POST');
    close();
    // Toast now that the write has landed: the reload may be held by an
    // unrelated unsent reply, and the toast must not wait for the swap.
    onToast?.(t(editing ? 'ann.composer.savedChange' : F.drafts ? 'ann.composer.savedSent'
      : routing.category==='note' ? 'ann.composer.noteKept' : 'ann.composer.noteSent'));
    await reloadRevealing(created);
  }));
  // Every control that writes to a thread (reply, status, recall, new notes) needs the
  // `annotate` switch on and a writable page; reading progress needs neither.
  const canWrite=!readonly && A.capabilities.annotate !== false;
  // Ask now publishes a question at once, through the page's one send path;
  // everything else is saved. An edit of an existing annotation has only Save.
  const canAsk=canWrite && Boolean(A.send) && F.intents.includes('question');
  // "仅记录" is record-only: nothing is sent to the agent, so Ask now is
  // not offered while the note is chosen (changing the choice back brings
  // it back), nor while a revision or research is chosen. The editor and
  // the server both refuse to send a note.
  const sendBlocked=()=>Boolean(editing) || (F.drafts && (selectValue(composerCategory)==='note'
    || ['revision', 'research'].includes(intentOf(composerIntent))));
  const ask=()=>sending ? undefined : act(async()=>{
    if(!input.value.trim() || sendBlocked()) return;
    await once(async()=>{
      const created=await A.send('question', createBody());
      close();
      onToast?.(t('ann.ask.sentToast'));
      await reloadRevealing(created);
    });
  });
  const askBtn=canAsk ? bindText(h('button',{type:'button',class:'btn small annotation-ask-now',onclick:ask}),'ann.composer.askNow') : null;
  const syncSend=()=>{ if(askBtn) setHidden(askBtn, sendBlocked()); };
  composerIntent?.addEventListener?.('change',syncSend);
  composerCategory?.addEventListener?.('change',syncSend);
  const sendReply=()=>sending || !replyTo ? undefined : act(async()=>{
    const sentBody=input.value;
    if(!sentBody.trim()) return;
    const target=replyTo;
    sending=true; replyBtn.setAttribute('disabled','');
    try {
      await writeForAnn(target,'reply')(A.annPath(target,'reply'),{
        expectedVersion:target.version, body:sentBody,
        ...(target.kind==='agent_question' ? {status:'answered'} : {}),
      },'POST');
      close();
      onToast?.(t('ann.reply.toast'));
      await reload();
    } finally { sending=false; replyBtn.removeAttribute('disabled'); }
  });
  const replyBtn=bindText(h('button',{type:'button',class:'btn primary small annotation-continue-send',onclick:sendReply}),'ann.continue.send');
  const continueTitle=h('h3',null);
  const continueChoice=h('select',{class:'annotation-continue-choice',onchange:()=>{
    replyTo=candidates.find(c=>c.id===continueChoice.value)||replyTo; syncContinue();
  }});
  bind(continueChoice,'aria-label',()=>t('ann.continue.choose'));
  // Say why the composer replies before anything is sent, with one click to
  // make a new annotation instead (and one to come back).
  const chosenThread=()=>replyTo||candidates.find(c=>c.id===continueChoice.value)||candidates[0]||null;
  const continueNoteText=()=>replyTo ? t('ann.continue.note',{label:A.labelFor(replyTo)}) : '';
  const continueToggleText=()=>replyTo ? t('ann.continue.separate') : t('ann.continue.rejoin',{label:chosenThread() ? A.labelFor(chosenThread()) : ''});
  const continueNote=h('p',{class:'annotation-continue-note small',role:'status'});
  const continueToggle=h('button',{type:'button',class:'btn small annotation-continue-separate',onclick:()=>{
    replyTo=replyTo ? null : chosenThread();
    syncContinue();
  }});
  bind(continueNote,'text',continueNoteText);
  bind(continueToggle,'text',continueToggleText);
  const continueBox=h('div',{class:'annotation-continue'},continueNote,continueChoice,continueToggle);
  // With drafts Enter saves; without, it is a newline: Ask now and Save note
  // both reach the agent at once, so neither is the key's default.
  input.addEventListener('keydown',e=>{
    if(mention.handleKey(e)) return;
    if(F.drafts || e.key==='Escape') composerKey(e,replyTo?sendReply:save,close);
  });
  // A save is visible to agents at once; "Review complete" later hands it
  // over. Without drafts Save note hands it over itself.
  const saveBtn=bindText(h('button',{type:'button',class:'btn primary small annotation-save',onclick:save}),F.drafts ? 'ann.composer.save' : 'ann.composer.saveNote');
  const actionButtons=[askBtn, saveBtn].filter(Boolean);
  const newTitle=bindText(h('h3',null),'ann.composer.headingSave');
  const newHint=bindText(h('p',{class:'muted small'}),F.drafts ? 'ann.composer.hintSave' : 'ann.composer.hintNote');
  // `append(null)` would print "null": the draft selects or the note type are absent.
  composer.append(...[
    newTitle,continueTitle,continueBox,
    quotePreview,input,mention.node,composerCategory,composerIntent,noteTypeRow,noteHint,
    newHint,
    h('div',{class:'actions'},...actionButtons,replyBtn,bindText(h('button',{type:'button',class:'btn small',onclick:close}),'ann.composer.cancel')),
    error,
  ].filter(Boolean));
  bind(continueTitle,'text',()=>replyTo ? t('ann.continue.heading',{label:A.labelFor(replyTo)}) : '');
  // Show the controls of the mode the composer is in: a new annotation or a
  // reply to `replyTo`.
  function syncContinue(){
    const replying=Boolean(replyTo);
    continueTitle.textContent=replying ? t('ann.continue.heading',{label:A.labelFor(replyTo)}) : '';
    setHidden(continueTitle,!replying);
    continueNote.textContent=continueNoteText();
    setHidden(continueNote,!replying);
    continueToggle.textContent=continueToggleText();
    setHidden(continueBox,!candidates.length);
    setHidden(continueToggle,!candidates.length);
    setHidden(continueChoice,!replying || candidates.length<2);
    setHidden(replyBtn,!replying);
    setHidden(newTitle,replying);
    setHidden(newHint,replying);
    for(const btn of actionButtons) setHidden(btn,replying);
    setHidden(composerCategory,replying);
    setHidden(noteTypeRow,replying);
    if(replying) { setHidden(composerIntent,true); setHidden(noteHint,true); return; }
    syncComposerRouting();
    syncSend();
  }
  const offsetsOf=ann=>resolveAnchorOffsets(root,targetAnchor(ann),getIndex());
  const canContinue=a=>a.visibility==='published' && !a.archived
    && !['settled','dismissed'].includes(a.status) && categoryOf(a)!=='note';
  if(panelHost) panelHost.append(panel); else root.after(panel);
  document.body.append(floating,composer);

  const targetAnchor = ann => ann?.resolvedAnchor || ann?.anchor;
  // Where Locate and hover point: the passage, or for a removed one the
  // character where it stood (its block stays the annotation's place).
  const placeOf = ann => {
    if (!ann?.passageRemoved) return resolveAnn(targetAnchor(ann));
    const {text} = getIndex(), at = Number(ann.resolvedAnchor?.startOffset);
    if (!Number.isFinite(at) || !text.length) return null;
    const start = Math.max(0, Math.min(at, text.length - 1));
    return restoreRange(root, start, start + 1, getIndex());
  };
  // A removed passage has no quote left to start a new draft from.
  const quotable = ann => Boolean(targetAnchor(ann)) && !ann?.passageRemoved;
  function open(a,ann=null,{asDraft=false}={}) {
    // Measure the trigger before hiding it: the composer anchors next to it.
    const fRect=floating.hidden?null:floating.getBoundingClientRect();
    anchor=a; editing=asDraft ? null : ann; error.textContent='';
    quotePreview.textContent=a.exact||'';
    input.value=ann?.body || '';
    setSelectValue(composerCategory, ann);
    setSelectValue(composerIntent, ann, v => intentOf(v) ?? 'comment');
    if (composerNoteType) composerNoteType.value=noteTypeOf(ann);
    syncComposerRouting();
    const range=resolveAnn(ann?.resolvedAnchor||a);
    const rRect=range?.getBoundingClientRect?.();
    const rect=(fRect&&fRect.width&&fRect.height)?fRect:(rRect&&rRect.width&&rRect.height)?rRect:{left:24,top:80,bottom:80};
    setHidden(floating,true);
    setHidden(composer,false);
    mention.hide();
    candidates=!ann && canWrite ? overlappingThreads((data.annotations||[]).filter(canContinue),a,offsetsOf) : [];
    replyTo=candidates[0]||null;
    continueChoice.replaceChildren(...candidates.map(c=>h('option',{value:c.id},`${A.labelFor(c)} — ${String(c.body||'').split('\n')[0].slice(0,60)}`)));
    continueChoice.value=replyTo?.id||'';
    syncContinue();
    const width=composer.offsetWidth||360, height=composer.offsetHeight||220;
    composer.style.left=`${Math.max(8,Math.min(innerWidth-width-8,rect.left||24))}px`;
    const below=(rect.bottom??rect.top??80)+8;
    const top=below+height+8<=innerHeight?below:Math.max(8,(rect.top||80)-height-8);
    composer.style.top=`${Math.max(8,Math.min(innerHeight-height-8,top))}px`;
    applyHighlight('expnote-ann-active',[range]); input.focus();
  }
  floating.onclick=()=>{if(anchor)open(anchor);};

  function locate(ann, feedbackEl=null) {
    const r=placeOf(ann);
    if(!r) {
      if(feedbackEl) feedbackEl.textContent=t('ann.composer.locateNotFound');
      return false;
    }
    if(feedbackEl) feedbackEl.textContent='';
    const el=r.startContainer.nodeType===3?r.startContainer.parentElement:r.startContainer;
    const block=el?.closest?.('[data-block-idx]')||el;
    block?.scrollIntoView?.({behavior:'smooth',block:'center'});
    setPulseHighlight([r]);
    const pulseGen=pulseGeneration;
    if(block?.classList){
      block.classList.remove('annotation-locate-flash');
      void block.offsetWidth;
      block.classList.add('annotation-locate-flash');
      let flashId;
      flashId=setTimeout(()=>{flashTimers.delete(flashId); block.classList.remove('annotation-locate-flash');},1600);
      flashTimers.add(flashId);
    }
    let pulseTimerId;
    pulseTimerId=setTimeout(()=>{
      if(pulseTimer===pulseTimerId) pulseTimer=null;
      if(pulseGen!==pulseGeneration) return;
      pulseGeneration++;
      applyHighlight('expnote-ann-pulse',[]);
    },1800);
    pulseTimer=pulseTimerId;
    return true;
  }

  // The trigger is only ever visible while a live, non-empty selection sits inside root.
  function showSelection() {
    hideFloating();
    if(!composer.hidden) return;
    const sel=window.getSelection?.();
    const r=sel?.rangeCount&&!sel.isCollapsed?sel.getRangeAt(0):null;
    if(readonly||!root.isConnected||!r||!root.contains?.(r.commonAncestorContainer)) { if(!editing) anchor=null; return; }
    if(dragging) return;
    const captured=captureSelection(root,r,getIndex());
    if(!captured?.exact.trim()) { if(!editing) anchor=null; return; }
    let rect=[...r.getClientRects()].find(r=>r.width&&r.height); if(!rect) return;
    anchor=captured;
    floatingKind=captured.targetKind; floating.textContent=t(floatingKey());
    let left=Math.max(8,rect.left),right=Math.min(innerWidth-8,rect.right),top=Math.max(8,rect.top),bottom=Math.min(innerHeight-8,rect.bottom);
    for(let el=r.startContainer.parentElement;el&&el!==document.body;el=el.parentElement) { const style=getComputedStyle(el); if(/auto|scroll|hidden/.test(style.overflow+style.overflowX+style.overflowY)) { const b=el.getBoundingClientRect(); left=Math.max(left,b.left);right=Math.min(right,b.right);top=Math.max(top,b.top);bottom=Math.min(bottom,b.bottom); } }
    if(right<=left||bottom<=top)return;
    setHidden(floating,false); const box=floating.getBoundingClientRect(); floating.style.left=`${Math.max(8,Math.min(innerWidth-box.width-8,right+8))}px`; floating.style.top=`${bottom+box.height+16<innerHeight?bottom+8:Math.max(8,top-box.height-8)}px`;
  }

  const abort=new AbortController(), opts={signal:abort.signal};
  root.addEventListener('pointerdown',()=>{dragging=true;hideFloating();},opts);
  // Release anywhere on the page: a drag that ends outside root still settles the trigger.
  for(const event of ['pointerup','mouseup']) document.addEventListener(event,()=>{dragging=false;showSelection();},opts);
  document.addEventListener('pointerdown',e=>{
    if(e.target!==floating&&!floating.contains?.(e.target))hideFloating();
    if(root.contains?.(e.target))dragging=true;
  },opts);
  document.addEventListener('selectionchange',showSelection,opts);
  for(const event of ['scroll','resize']) window.addEventListener(event,hideFloating,{...opts,capture:true});
  window.addEventListener('blur',hideFloating,opts);
  document.addEventListener('visibilitychange',()=>{if(document.hidden)hideFloating();},opts);
  document.addEventListener('keydown',e=>{if(!e.isComposing&&e.keyCode!==229&&e.key==='Escape')close();},opts);
  root.addEventListener('dblclick',e=>{if(readonly)return;const target=e.target.closest('.math[data-display],td,th');if(!target)return;const range=document.createRange();range.selectNodeContents(target);const a=captureSelection(root,range,getIndex());if(a)open(a);},opts);
  let picker=null;
  const closePicker=()=>{ picker?.remove(); picker=null; };
  const openThread=ann=>{
    const cardEl=findById(panel,A.domIdFor(ann))||panel.querySelector('#'+A.domIdFor(ann));
    cardEl?.scrollIntoView?.({behavior:'smooth',block:'nearest'});
    if(cardEl?.classList){
      cardEl.classList.remove('annotation-card-flash');
      void cardEl.offsetWidth;
      cardEl.classList.add('annotation-card-flash');
      setTimeout(()=>cardEl.classList.remove('annotation-card-flash'),1400);
    }
    locate(ann);
  };
  // Choosing from the list opens the thread itself: its fold, and (for an
  // agent's unanswered one) the read mark its activity lights wait for.
  const revealThread=ann=>{
    openThread(ann);
    const cardEl=findById(panel,A.domIdFor(ann));
    if(!cardEl) return;
    const fold=cardEl.querySelectorAll?.('.annotation-thread')?.[0];
    if(fold){ fold.open=true; fold.setAttribute?.('open',''); }
    const detail={ann,card:cardEl,data,adapter:A};
    try {
      if(typeof cardEl.dispatchEvent==='function') cardEl.dispatchEvent(new CustomEvent('annotation-thread-open',{bubbles:true,detail}));
      else cardEl.dispatch?.('annotation-thread-open',{bubbles:true,detail});
    } catch { /* headless */ }
  };
  document.addEventListener('pointerdown',e=>{ if(picker&&!picker.contains?.(e.target)) closePicker(); },opts);
  document.addEventListener('keydown',e=>{ if(e.key==='Escape') closePicker(); },opts);
  window.addEventListener('scroll',closePicker,{...opts,capture:false});
  abort.signal.addEventListener?.('abort',closePicker);
  root.addEventListener('click',e=>{
    closePicker();
    const point=document.caretRangeFromPoint?.(e.clientX,e.clientY);if(!point)return;
    const hits=data.annotations.filter(ann=>resolveAnn(targetAnchor(ann))?.isPointInRange(point.startContainer,point.startOffset));
    if(!hits.length) return;
    if(hits.length===1){ openThread(hits[0]); return; }
    picker=threadPicker(hits,{labelFor:ann=>A.labelFor(ann),onPick:ann=>{closePicker(); revealThread(ann);},onClose:closePicker});
    document.body.append(picker);
    const width=picker.offsetWidth||300, height=picker.offsetHeight||160;
    picker.style.left=`${Math.max(8,Math.min(innerWidth-width-8,e.clientX))}px`;
    picker.style.top=`${Math.max(8,Math.min(innerHeight-height-8,e.clientY+12))}px`;
    picker.children?.[0]?.focus?.();
  },opts);

  const annotations = data.annotations || [];
  // Annotations sent with a publish request are all the same kind: their
  // stored category says nothing, so their cards carry no category chip.
  const requestBatchIds = new Set((data.batches || []).filter(b => b?.request).map(b => b.batchId));
  // What "Review complete" hands over: saved annotations not yet sent, and
  // drafts left from before annotations were saved at once.
  const unsent = annotations.filter(a => !a.archived && (a.notSent || a.visibility === 'draft'));
  // C/D's `annotation-activity.js` is loaded once, lazily, and only for a
  // published methodology card: it mounts the cockpit lights on the card
  // itself (outside the folded thread body). A tree without the module
  // (an older static export) simply shows no lights; nothing else changes.
  // The module is the only thing that knows when the card stops being
  // current, so a failed import is swallowed and a mount error must not
  // take the card down.
  let activityModule = null;
  let activityLoading = null;
  const loadActivity = () => {
    if (activityModule) return Promise.resolve(activityModule);
    if (!activityLoading) {
      activityLoading = import('/research/annotation-activity.js')
        .then(mod => { activityModule = mod; return mod; })
        .catch(() => null);
    }
    return activityLoading;
  };
  const mountActivity = (ann, card, onMounted) => {
    // A methodology page (rounds, batches) mounts the full lights only while it is
    // writable. An Overview or Runs document has no rounds: it mounts the document
    // unread chip and "Mark as read" alone, and keeps them when annotating is
    // switched off (reading progress writes nothing a switch guards).
    if (F.batches && readonly) return;
    loadActivity().then(mod => {
      if (!mod?.mountAnnotationActivity) return;
      try {
        mod.mountAnnotationActivity({
          ann,
          card,
          data,
          adapter: A,
          documentOnly: !F.batches,
          signal: abort.signal,
          write: (path, body, method = 'POST') => writeForAnn(ann, 'activity')(path, body, method),
          reload,
          onToast,
        });
      } catch { /* a broken light panel must not take the card down */ }
      try { onMounted?.(); } catch { /* headless */ }
    });
  };
  // A comment that holds for every document becomes a writing rule of the project:
  // the user words it, and agents get it before they write (Settings → Templates).
  function ruleGroup(ann) {
    const text = h('textarea', {class:'annotation-rule-text', rows:'4'});
    bind(text, 'aria-label', () => t('ann.rule.aria'));
    const fail = h('p', {class:'annotation-error small', role:'alert', hidden:true});
    const form = h('div', {class:'annotation-reply-box annotation-rule-form', hidden:true}, text, fail);
    const show = open => { setHidden(form, !open); setHidden(openBtn, open); };
    const openBtn = bindText(h('button', {type:'button', class:'btn small ghost annotation-rule-open', onclick: () => {
      text.value = ann.body || '';
      show(true);
      try { text.focus?.({preventScroll:true}); } catch { /* headless */ }
    }}), 'ann.rule.open');
    let busy = false;
    form.append(h('div', {class:'actions'},
      bindText(h('button', {type:'button', class:'btn small', onclick: () => show(false)}), 'ann.decide.cancel'),
      bindText(h('button', {type:'button', class:'btn primary small annotation-rule-save', onclick: async () => {
        if (busy || !text.value.trim()) return;
        busy = true;
        setHidden(fail, true);
        try {
          await A.addRule(ann, text.value.trim());
          show(false);
          onToast?.(t('ann.rule.toast'));
        } catch (e) {
          fail.textContent = formatError(e)?.message || e?.message || String(e);
          setHidden(fail, false);
        } finally { busy = false; }
      }}), 'ann.rule.save')));
    setHidden(form, true);
    return h('div', {class:'annotation-more-group', 'data-group':'rule'},
      bindText(h('span', {class:'annotation-more-group-title'}), 'ann.rule.group'),
      bindText(h('p', {class:'annotation-more-group-hint muted small'}), 'ann.rule.hint'),
      openBtn, form);
  }
  // Edit and Delete of the user's own message, in place. A refusal (the
  // thread was answered or handed over meanwhile) is said on the card.
  function inlineOwn(ann, bodyOf) {
    const status = h('div', {class:'annotation-own'});
    const fail = h('p', {class:'annotation-error small', role:'alert', hidden:true});
    let busy = false;
    const run = async (fn) => {
      if (busy) return;
      busy = true; setHidden(fail, true);
      try { await fn(); }
      catch (e) { fail.textContent = formatError(e).message || e.message || String(e); setHidden(fail, false); }
      finally { busy = false; }
    };
    let panelEl = null;
    const clearPanel = () => {
      panelEl?.remove(); panelEl = null; setHidden(fail, true);
      if (bodyOf()) setHidden(bodyOf(), false);
    };
    const button = (cls, key, onclick) => bindText(h('button', {type:'button', class:`btn small ${cls}`, onclick}), key);
    const edit = iconButton('annotation-edit', 'pencil', 'ann.card.edit', () => {
      clearPanel();
      const area = h('textarea');
      area.value = ann.body || '';
      bind(area, 'aria-label', () => t('ann.composer.inputAria'));
      const hint = mentionHint(area, () => threadProducts(ann));
      const category = F.drafts ? categorySelect(draftCategoryOf(ann)) : null;
      const intent = F.drafts ? intentSelect(intentOf(ann) ?? 'comment', null, F.intents) : null;
      const syncIntent = () => setHidden(intent, Boolean(category) && selectValue(category) === 'note');
      category?.addEventListener?.('change', syncIntent);
      if (intent) syncIntent();
      // Without drafts the type of a note can still change; a question stays one.
      const noteType = F.drafts || ann.ask ? null : noteTypeSelect(noteTypeOf(ann), F.intents);
      const save = () => run(async () => {
        if (!area.value.trim()) return;
        const nextCategory = category ? selectValue(category) : undefined;
        await writeForAnn(ann, '')(A.annPath(ann, ''), {
          body: area.value, expectedVersion: ann.version, expectedSha256: data.sha256,
          ...(category ? {category: nextCategory, intent: intentForWrite(selectValue(intent, F.intents, v => intentOf(v) ?? 'comment'), nextCategory)} : {}),
          ...(noteType && noteType.value !== noteTypeOf(ann) ? noteRouting(noteType.value) : {}),
        }, 'PATCH');
        clearPanel();
        onToast?.(t('ann.composer.savedChange'));
        await reload();
      });
      area.addEventListener('keydown', e => {
        if (hint.handleKey(e)) return;
        if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation?.(); clearPanel(); }
      });
      // A reload waits while this box holds text (see doc-page `unsentHolder`).
      panelEl = h('div', {class:'annotation-inline-edit'}, area, hint.node, category, intent, noteType,
        h('div', {class:'actions'}, button('primary annotation-inline-save', 'ann.edit.save', save),
          button('annotation-inline-cancel', 'ann.composer.cancel', clearPanel)));
      if (bodyOf()) setHidden(bodyOf(), true);
      status.append(panelEl);
      area.focus?.();
    });
    const remove = iconButton('annotation-delete', 'trash', 'ann.card.delete', () => {
      clearPanel();
      panelEl = h('div', {class:'annotation-delete-confirm'},
        bindText(h('span', {class:'small'}), 'ann.delete.confirmText'),
        h('div', {class:'actions'},
          button('primary annotation-delete-yes', 'ann.card.delete', () => run(async () => {
            await writeForAnn(ann, '')(A.annPath(ann, ''), {expectedVersion: ann.version}, 'DELETE');
            clearPanel();
            onToast?.(t('ann.card.deletedToast'));
            await reload();
          })),
          button('annotation-delete-no', 'ann.composer.cancel', clearPanel)));
      status.append(panelEl);
    });
    status.append(fail);
    return {tools: [edit, remove], status};
  }
  // Keep all writes on one draft mutually exclusive. A successful conversion
  // or deletion retires the card even if the reader defers its next repaint.
  function draftControls(ann, locateBtn, actions, typeChip) {
    let category = draftCategoryOf(ann);
    let intent = intentOf(ann) ?? 'comment';
    let busy = false;
    let sendBtn = null;
    let intentSel = null;
    const toggles = [];
    const edit = iconButton('annotation-edit', 'pencil', 'ann.card.edit', () => {
      if (!busy) open(ann.anchor, ann);
    });
    const remove = iconButton('annotation-delete', 'trash', 'ann.card.delete', () =>
      runWrite(async () => {
        await writeForAnn(ann, '')(A.annPath(ann, ''), {expectedVersion:ann.version}, 'DELETE');
        onToast?.(t('ann.card.deleteToast'));
      }, true));
    // Delete stays a plain head tool alongside Locate/Edit on both the
    // Methodology and Overview paths: Send-now is inserted before it in
    // showRouting and the caller appends More after it, so the head
    // order is Locate/Edit/(Send-now)/Delete/(More). The More panel
    // carries only the draft routing group, appended to `actions` below.
    const tools = h('div', {class:'annotation-card-tools'}, locateBtn, edit, remove);

    function lock(value) {
      busy = value;
      for (const control of [edit, remove, ...toggles, intentSel, sendBtn]) {
        if (!control) continue;
        // Keep the initiating control focused. Its handler checks busy.
        if (value && control === document.activeElement) control.setAttribute('aria-disabled', 'true');
        else if (value) control.setAttribute('disabled', '');
        else {
          control.removeAttribute('disabled');
          control.removeAttribute('aria-disabled');
        }
      }
    }
    function runWrite(writeDraft, retire=false) {
      if (busy) return;
      lock(true);
      return act(async () => {
        let saved = false;
        try {
          await writeDraft();
          saved = true;
        } finally {
          if (!saved || !retire) lock(false);
        }
        // The swap can wait indefinitely for another unsent reply.
        await reload();
      });
    }
    if (!F.drafts) return tools;

    // Convert this draft in place, checking its batch and document snapshot.
    function send() {
      if (!canSendDraftNow(data, ann)) return;
      return runWrite(async () => {
        await writeForAnn(ann, 'send-now')(A.annPath(ann, 'send-now'), {
          expectedVersion: ann.version,
          expectedBatchVersion: data.activeDraftBatch.version,
          expectedSha256: ann.version_sha256 ?? data.sha256,
          body: ann.body,
          intent: 'question',
        }, 'POST');
        onToast?.(t('ann.card.sendNowToast'));
      }, true);
    }
    const typeLabel = () => typeChip.hasAttribute('data-intent')
      ? enumLabel('ann.intent', typeChip.getAttribute('data-intent')) : t('ann.card.noteShort');
    bind(typeChip, 'text', typeLabel);
    function showRouting(nextCategory, nextIntent) {
      if (nextCategory === 'note') typeChip.removeAttribute('data-intent');
      else typeChip.setAttribute('data-intent', nextIntent);
      typeChip.textContent = typeLabel();
      routing.set(nextCategory);
      setSelectValue(intentSel, nextIntent, v => intentOf(v) ?? 'comment');
      intentSel.setAttribute('data-intent', nextIntent);
      setHidden(intentSel, nextCategory === 'note');
      const eligible = canSendDraftNow(data, {...ann, category:nextCategory, intent:nextIntent});
      if (eligible && !sendBtn) {
        sendBtn = iconButton('annotation-send-now', 'send', 'ann.card.sendNow', send);
        // Send-now is a quick action: it lives in the head tools, not
        // buried in More (the type toggle/intent stay grouped in More),
        // before Delete -- and before More too, which the caller has
        // already appended when a Note draft (no send button yet) is
        // switched back to an Annotation.
        tools.insertBefore(sendBtn, remove);
      }
      setHidden(sendBtn, !eligible);
    }
    function changeRouting(nextCategory, nextIntent) {
      if (busy) {
        intentSel.value = intentSel.getAttribute('data-intent');
        return;
      }
      if (category === nextCategory && (category === 'note' || intent === nextIntent)) {
        showRouting(category, intent);
        return;
      }
      const patch = {expectedVersion:ann.version, intent:intentForWrite(nextIntent, nextCategory)};
      const categoryChanged = category !== nextCategory;
      if (categoryChanged) patch.category = nextCategory;
      showRouting(nextCategory, nextIntent);
      return runWrite(async () => {
        let result;
        try {
          result = await writeForAnn(ann, '')(A.annPath(ann, ''), patch, 'PATCH');
        } catch (error) {
          showRouting(category, intent);
          throw error;
        }
        // A refresh may be deferred while a reader has unsaved text.
        // edit_draft advances both versions in the same transaction.
        category = nextCategory;
        intent = nextIntent;
        if (categoryChanged) ann.category = category;
        ann.intent = patch.intent;
        adoptAnnVersion(ann, result);
        const batch = data.activeDraftBatch;
        if (batch && batch.batch_id === ann.batch_id && Number.isInteger(batch.version)) batch.version++;
        onToast?.(categoryChanged
          ? t('ann.category.updatedToast', {category:enumLabel('ann.draftCategory', category)})
          : t('ann.intent.updatedToast', {intent:enumLabel('ann.intent', intent)}));
      });
    }
    // changeRouting moves the selection itself, and puts it back when the write fails.
    const routing = segmented(DRAFT_CATEGORIES.map(cat => ({
      key: cat,
      'data-category': cat,
      label: () => t(cat === 'read' ? 'ann.draftCategory.read' : 'ann.card.noteShort'),
      title: cat === 'note' ? () => t('ann.draftCategory.note') : null,
    })), {
      className: 'segmented annotation-category-toggle',
      label: () => t('ann.category.aria'),
      value: category,
      onSelect: cat => { changeRouting(cat, cat === category ? intent : 'comment'); return false; },
    });
    toggles.push(...routing.node.children);
    intentSel = intentSelect(ann, (e, sel) => changeRouting(category, intentOf(sel.value) ?? 'comment'), F.intents);
    actions.append(routing.node, intentSel);
    showRouting(category, intent);
    return tools;
  }
  // Archived annotations (an adopted project's old ones) are history: shown in place,
  // read-only, and not counted as open.
  const isOpen = a => !a.archived && !['settled','dismissed'].includes(a.status);
  const openCount = annotations.filter(isOpen).length;
  const archivedCount = annotations.filter(a => a.archived).length;
  const directCount = annotations.filter(a => a.origin === 'external_edit').length;

  if (!readonly && F.batches) {
    panel.append(h('div', {class: unsent.length ? 'annotation-queue has-drafts' : 'annotation-queue'},
      h('div', {class:'annotation-queue-head'},
        bindText(h('h3', null),'ann.queue.draftsHeading',{count:unsent.length}),
        bindText(h('span', {class:'muted small num'}),()=>t('ann.queue.openLine',{open:openCount,total:annotations.length})+(archivedCount?t('ann.queue.archivedSuffix',{count:archivedCount}):'')),
      ),
      unsent.length
        ? bindText(h('button', {
            type:'button',
            class:'btn primary small',
            onclick: () => {
              const shut=()=>{dialog.close?.();dialog.remove();};
              // Review mode: the waiting annotations one by one. The sent
              // count is what was ticked, not the list size.
              const versionSeq = unsent[0].version_seq ?? data.versionSeq;
              const dialog=publishDialog(publishCounts(unsent), async choice => {
                await write(`docs/${data.doc_id}/review`, {versionSeq, ...choice});
                shut();
                onToast?.(t('ann.queue.publishedToast',{count:(choice.counts?.send||0)+(choice.counts?.notes||0)}));
                await reload();
              }, shut, unsent, {versionSeq});
              document.body.append(dialog);
              dialog.showModal?.();
            },
          }, ''),'ann.queue.publishButton',{count:unsent.length})
        : bindText(h('p', {class:'muted small'}),'ann.queue.hint'),
    ));
  }
  if (F.batches && (data.batches || []).length) {
    panel.append(h('div', {class:'batch-states'},
      bindText(h('h3', null),'ann.queue.publishedHeading'),
      batchList(data.batches, data.project_id, adapter),
    ));
  }

  const cardEntries = [];
  const filterDefs = [
    ['all', () => t('ann.filter.all',{count:annotations.length})],
    ['open', () => t('ann.filter.open',{count:openCount})],
    ['draft', () => t('ann.filter.draft',{count:unsent.length})],
    ['direct', () => t('ann.filter.direct',{count:directCount})],
  ];
  const applyFilter = next => {
    for (const {ann, card} of cardEntries) {
      const show = next === 'all'
        || (next === 'open' && isOpen(ann))
        || (next === 'draft' && unsent.includes(ann))
        || (next === 'direct' && ann.origin === 'external_edit');
      setHidden(card, !show);
    }
  };
  if (annotations.length) {
    // Where annotations are published on send there are no drafts to filter.
    const items = filterDefs.filter(([key]) => key !== 'draft' || F.drafts).map(([key, label]) => ({key, label}));
    panel.append(segmented(items, {
      className: 'segmented annotation-filters', label: () => t('ann.filter.groupAria'), value: 'all', onSelect: applyFilter,
    }).node);
  }

  if (!annotations.length) {
    panel.append(emptyState(
      liveLabel(readonly ? 'ann.empty.readonly' : F.drafts ? 'ann.empty.editable' : 'ann.empty.sendEditable'),
      liveLabel(readonly ? 'ann.empty.readonlyHint' : F.drafts ? 'ann.empty.editableHint' : 'ann.empty.sendEditableHint'),
    ));
  }

  // Unresolved annotations of earlier versions (Overview and Runs documents):
  // the same cards and thread controls in their own group, never located or
  // highlighted in the current text, and outside the filters. The group is
  // folded like the older replies of a thread: the current text comes first.
  const earlier = data.earlierOpen || [];
  const listWrap = h('div', {class:'annotation-list'});
  const earlierWrap = h('div', {class:'annotation-list'});
  for (const [i, ann] of [...annotations, ...earlier].entries()) {
    const isEarlier = i >= annotations.length;
    const locateNote = h('p', {class:'annotation-locate-note muted small', role:'status'});
    const settled = ['settled','dismissed'].includes(ann.status);
    const card = h('section', {
      class: `annotation-card${settled ? ' is-resolved' : ''}${ann.visibility === 'draft' ? ' is-draft' : ''}${ann.archived ? ' is-archived' : ''}${ann.ask ? ' is-ask' : ''}`,
      id: A.domIdFor(ann),
      'data-ann-id': ann.id,
      ...(ann.address ? {'data-address': ann.address} : {}),
      'data-status': ann.status,
      'data-visibility': ann.visibility,
      'data-origin': ann.origin || 'ui',
      'data-archived': ann.archived ? '' : null,
    });
    // Bi-directional hover tethering: hovering card softly pulses anchor in document.
    card.addEventListener('pointerenter', () => {
      const r = isEarlier ? null : placeOf(ann);
      if (r) setPulseHighlight([r]);
    });
    card.addEventListener('pointerleave', () => setPulseHighlight([]));

    const editableDraft = !readonly && !ann.archived && ann.visibility === 'draft';
    // A record-only note: published, never sent, no thread.
    const recordOnly = categoryOf(ann) === 'note';
    // The one layout of a published thread, on every page: the head is ANN +
    // coloured intent + Locate/reply/more tools; the body always renders and
    // only the replies fold. Notes, archived cards and drafts keep their own
    // head and actions.
    const publishedCard = ann.visibility === 'published' && !ann.archived && !recordOnly;
    // The More entry: published cards (above) plus editable drafts and
    // record-only notes. Archived cards stay read-only with no More, and a
    // note gets one only when the quote-as-new-draft op is actually offered.
    const draftMore = editableDraft && F.drafts;
    const noteMore = recordOnly && !ann.archived && !readonly && ann.visibility === 'published'
      && quotable(ann) && A.capabilities.annotate !== false;
    const unifiedMore = publishedCard || draftMore || noteMore;
    const locateBtn = iconButton('annotation-locate', 'locate', 'ann.card.locate', () => locate(ann, locateNote));
    const actions = h('div', {class: unifiedMore ? 'annotation-card-actions annotation-card-more' : 'annotation-card-actions', ...(unifiedMore ? {id: `${A.domIdFor(ann)}-more`} : {})}, editableDraft || unifiedMore || isEarlier ? null : locateBtn);
    if (unifiedMore) setHidden(actions, true);
    let draftRoutingGroup = null;
    if (draftMore) {
      draftRoutingGroup = h('div', {class:'annotation-more-group annotation-draft-routing', 'data-group':'routing'},
        bindText(h('span', {class:'annotation-more-group-title'}), 'ann.more.routingGroup'));
      actions.append(draftRoutingGroup);
    }
    const draftType = draftMore ? h('span', {class:'chip'}) : null;
    const cardTools = editableDraft
      ? draftControls(ann, locateBtn, draftRoutingGroup || actions, draftType)
      : null;
    // Filled in by the published branch below; the head tools close over
    // these so the reply bubble can open the fold and the input directly.
    let replyFoldEl = null, replyTextareaEl = null, threadFoldEl = null;
    let moreOpen = false;
    const expandThread = () => {
      const fold = threadFoldEl;
      if (!fold || fold.open === true) return;
      try { fold.open = true; } catch { /* headless */ }
      fold.setAttribute?.('open', '');
      try {
        if (typeof fold.dispatchEvent === 'function' && typeof Event !== 'undefined') fold.dispatchEvent(new Event('toggle'));
        else fold.dispatch?.('toggle', {type: 'toggle'});
      } catch { try { fold.dispatch?.('toggle', {type: 'toggle'}); } catch { /* headless */ } }
    };
    // Edit/Delete on the user's own saved, unanswered, not-sent annotation,
    // both in place on the card. `rootRow` is the message they act on.
    let rootRow = null, rootBody = null;
    const inline = !readonly && !ann.archived && ann.visibility === 'published'
      && ann.userEditable === true && A.capabilities.annotate !== false ? inlineOwn(ann, () => rootBody) : null;
    const ownTools = inline ? inline.tools : [];
    let publishedTools = null;
    if (unifiedMore) {
      const moreBtn = iconButton('annotation-more', 'more', 'ann.card.more', () => {
        moreOpen = !moreOpen;
        setHidden(actions, !moreOpen);
        moreBtn.setAttribute('aria-expanded', String(moreOpen));
      });
      moreBtn.setAttribute('aria-expanded', 'false');
      const panelId = actions.getAttribute?.('id');
      if (panelId) moreBtn.setAttribute('aria-controls', panelId);
      actions.addEventListener?.('keydown', e => {
        if (e?.key !== 'Escape') return;
        moreOpen = false;
        setHidden(actions, true);
        moreBtn.setAttribute('aria-expanded', 'false');
        try { moreBtn.focus?.(); } catch { /* headless */ }
      });
      if (publishedCard) {
        const replyBtn = iconButton('annotation-reply-open', 'reply', 'ann.reply.button', () => {
          expandThread();
          if (replyFoldEl) {
            try { replyFoldEl.open = true; } catch { /* headless */ }
            replyFoldEl.setAttribute?.('open', '');
          }
          if (replyTextareaEl) {
            try { replyTextareaEl.focus?.({preventScroll: true}); } catch { try { replyTextareaEl.focus?.(); } catch { /* headless */ } }
          }
        });
        // An earlier version's card is never located in the current text.
        publishedTools = h('div', {class: 'annotation-card-tools annotation-published-tools'}, isEarlier ? null : locateBtn, replyBtn, ...ownTools, moreBtn);
      } else if (draftMore) {
        cardTools.append(moreBtn);
        publishedTools = cardTools;
      } else {
        publishedTools = h('div', {class: 'annotation-card-tools annotation-published-tools'}, locateBtn, ...ownTools, moreBtn);
      }
    }
    // Show the draft type even when its controls are tucked inside More.
    const kindChip = editableDraft && ann.kind === 'comment' ? null : boundChip('ann.kind', ann.kind);
    const publishedIntent = intentOf(ann);
    let intentChip = draftType;
    if (!draftMore && publishedIntent && categoryOf(ann) !== 'note') {
      intentChip = boundChip('ann.intent', publishedIntent, intentTone(publishedIntent));
      intentChip?.setAttribute?.('data-intent', publishedIntent);
    }
    const head = h('div', {class:'annotation-card-head'},
      h('h3', {class:'num', ...(A.labelFor(ann) !== ann.id ? {title: ann.id} : {})}, A.labelFor(ann)),
      publishedCard ? null : kindChip,
      (publishedCard && !settled) || ann.status === 'draft' ? null : boundChip('ann.status', ann.status, statusTone(ann.status)),
      publishedCard ? null : boundChip('ann.visibility', ann.visibility, ann.visibility==='draft'?'info':'muted'),
      publishedCard ? null : (ann.ask ? liveChip('ann.ask.chip', ann.awaiting === 'agent' ? 'warn' : 'info', null)
        : ann.visibility === 'published' && (F.drafts || recordOnly) && !requestBatchIds.has(ann.batch_id) ? boundChip('ann.category', categoryOf(ann), categoryTone(ann.category)) : null),
      intentChip,
      publishedCard ? null : (ann.archived ? liveChip('ann.card.archivedChip', 'muted', null) : null),
      unifiedMore ? publishedTools : cardTools ?? (ownTools.length ? h('div', {class:'annotation-card-tools'}, ownTools) : null),
    );
    card.append(head);
    if (isEarlier) {
      const version = ann.versionSeq ?? ann.version_seq;
      const href = A.hrefForVersion?.(version);
      card.append(h('p', {class:'annotation-earlier-meta small'},
        bindText(h('span', {class:'chip annotation-earlier-version'}), 'ann.earlier.version', {version}),
        href ? bindText(h('a', {href}), 'ann.earlier.view', {version}) : null));
      if (ann.anchor?.exact) card.append(h('blockquote', {class:'annotation-earlier-quote muted small'}, ann.anchor.exact));
    } else {
      const amended = amendmentNote(ann);
      if (amended) card.append(amended);
    }
    const foldQuestion = ann.ask && !ann.archived && ann.visibility === 'published';
    // The first message of the conversation. An ask thread keeps it inside
    // the fold (appended below).
    const directEdit = ann.author_type !== 'agent' && ['external_edit','relayed'].includes(ann.origin);
    rootBody = ann.body ? mdBlock(ann.bodyHtml, ann.body) : null;
    rootRow = messageRow('div', ann, {
      userLabel: directEdit ? () => authorLabel(ann) : null,
      body: rootBody ? [rootBody] : [],
      props: {'data-root': ''},
    });
    if (!foldQuestion) card.append(rootRow);
    if (inline) card.append(inline.status);

    if (ann.kind === 'edit_suggestion' && (ann.edit || ann.edit_json)) {
      const edit = ann.edit || (typeof ann.edit_json === 'string' ? JSON.parse(ann.edit_json) : ann.edit_json);
      const editDiff = h('div', {class:'annotation-edit-diff'},
        h('div', {class:'annotation-edit-side'}, bindText(h('strong', null),'ann.editDiff.before'), h('del', {class:'annotation-edit-before'}, edit.before || '')),
        h('div', {class:'annotation-edit-side'}, bindText(h('strong', null),'ann.editDiff.after'), h('ins', {class:'annotation-edit-after'}, edit.after || '')));
      bind(editDiff,'aria-label',()=>t('ann.editDiff.aria'));
      card.append(editDiff);
    }

    // Attribution/decision-link ops appended below sit in one misc
    // group inside a published More panel instead of piling loose at
    // its top; on legacy cards they keep their plain actions row.
    let miscGroup = null;
    const miscTarget = () => {
      if (!publishedCard) return actions;
      if (!miscGroup) {
        miscGroup = h('div', {class:'annotation-more-group', 'data-group':'misc'});
        actions.append(miscGroup);
      }
      return miscGroup;
    };
    if (ann.origin === 'external_edit' && ann.status !== 'dismissed' && !ann.archived) {
      miscTarget().append(bindText(h('button', {
        type:'button',
        class:'btn small',
        onclick: () => act(async () => {
          adoptAnnVersion(ann, await writeForAnn(ann, 'status')(A.annPath(ann, 'status'), {expectedVersion:ann.version, status:'dismissed'}));
          onToast?.(t('ann.card.notMineToast'));
          await reload();
        }),
      }, ''),'ann.card.notMine'));
      if (ann.attribution === 'assumed' && ann.user_attributed !== 'mine') {
        miscTarget().append(bindText(h('button', {
          type:'button',
          class:'btn small',
          onclick: () => act(async () => {
            await writeForAnn(ann, 'attribute')(A.annPath(ann, 'attribute'), {mine:true});
            await reload();
          }, t('ann.card.mineToast')),
        }, ''),'ann.card.mine'));
      }
    }
    if (ann.decision_number) {
      const proj = data.project_id || globalThis.location?.hash.split('/')[2] || '';
      const legacyHref = `#/p/${encodeURIComponent(proj)}/decision/${ann.decision_number}`;
      const replaced = adapter?.hrefFor?.({kind:'decision', number:ann.decision_number, annotation:ann, label:A.labelFor(ann), href:legacyHref, project:proj});
      miscTarget().append(bindText(h('a', {class:'chip', href: typeof replaced === 'string' ? replaced : legacyHref}),'ann.card.decisionLink',{number:ann.decision_number}));
    }

    const replyProject = data.project_id || globalThis.location?.hash.split('/')[2] || '';
    // Own-document references resolve against this document when the payload lists no topic docs.
    const replyDocs = data.topic_docs?.length ? data.topic_docs : [data];
    const renderReply = r => messageRow('li', r, {
      userLabel: r.author_type !== 'agent' && ['external_edit','relayed'].includes(r.origin) ? () => authorLabel(r) : null,
      body: [mdBlock(r.bodyHtml, r.body), replyRefs(r, replyProject, replyDocs, null, adapter)],
      props: {'data-reply-id': r.reply_id ?? null},
    });
    const awaited = ann.archived || ['settled','dismissed'].includes(ann.status) ? null : awaitingLine(ann.awaitingAgents);

    if (ann.visibility === 'published' && (ann.archived || recordOnly)) {
      if (recordOnly && !readonly && quotable(ann) && A.capabilities.annotate !== false) {
        const quoteBtn = bindText(h('button', {
          type:'button', class:'btn small',
          onclick: () => open(targetAnchor(ann), ann, {asDraft:true}),
        }), 'ann.note.quoteDraft');
        if (noteMore) {
          actions.append(h('div', {class:'annotation-more-group annotation-note-quote-group', 'data-group':'note'},
            bindText(h('span', {class:'annotation-more-group-title'}), 'ann.more.noteGroup'),
            bindText(h('p', {class:'annotation-more-group-hint muted small'}), 'ann.more.noteHint'),
            quoteBtn));
        } else {
          actions.append(quoteBtn);
        }
      }
      card.append(actions, locateNote);
      const replies = ann.replies || [];
      if (replies.length) {
        card.append(h('ul', {class:'annotation-replies'}, replies.map(renderReply)));
      }
      // An archived thread is history: it waits for nobody, so it has no
      // fold row, no follow-up box and no lights.
    } else if (ann.visibility === 'published') {
      const statusSel = h('select', {
        class:'annotation-status-select',
        onchange: e => act(async () => {
          // The status this write sends: the select may change again
          // before the response, and the toast must name what was saved.
          const status = e.target.value;
          adoptAnnVersion(ann, await writeForAnn(ann, 'status')(A.annPath(ann, 'status'), {expectedVersion:ann.version, status}));
          // Toast now that the write has landed: the reload may be held by
          // an unsent reply, and the toast must not wait for the swap.
          onToast?.(t('ann.status.updatedToast',{status:enumLabel('ann.status', status)}));
          await reload();
        }),
      // The declared statuses, and the thread's own even when not declared.
      }, ANNOTATION_STATUSES.filter(s => F.statuses.includes(s) || s === ann.status).map(s => {
        const opt = h('option', {value:s, selected:ann.status===s}, enumLabel('ann.status', s));
        bind(opt,'text',()=>enumLabel('ann.status', s));
        return opt;
      }));
      bind(statusSel,'aria-label',()=>t('ann.status.aria'));

      const decideBtn = h('button', {
        type:'button',
        class:'btn small ghost',
        onclick: () => {
          const dialog=h('dialog',{class:'panel annotation-decision-dialog'}),title=h('input'),decided=h('textarea'),confirm=h('input',{type:'checkbox'});
          bind(title,'aria-label',()=>t('ann.decide.titleAria')); bind(title,'placeholder',()=>t('ann.decide.titlePlaceholder'));
          bind(decided,'aria-label',()=>t('ann.decide.decidedAria'));
          decided.value=ann.body;
          dialog.append(
            bindText(h('h2',null),'ann.decide.heading'),
            bindText(h('p',{class:'muted small'}),'ann.more.conclusionHint'),
            h('label',{class:'field'},bindText(h('span',null),'ann.decide.titleLabel'),title),
            h('label',{class:'field'},bindText(h('span',null),'ann.decide.decidedLabel'),decided),
            h('label',{class:'field check'},confirm,bindText(h('span',null),'ann.decide.confirmLabel')),
            h('div',{class:'actions'},
              bindText(h('button',{type:'button',class:'btn primary small',onclick:()=>act(async()=>{await writeForAnn(ann, 'decide')(A.annPath(ann, 'decide'),{expectedVersion:ann.version,title:title.value,decided:decided.value,confirm:confirm.checked});dialog.close();dialog.remove();await reload();},t('ann.decide.toast'))}),'ann.decide.save'),
              bindText(h('button',{type:'button',class:'btn small',onclick:()=>{dialog.close();dialog.remove();}}),'ann.decide.cancel'),
            ),
          );
          document.body.append(dialog);
          dialog.showModal();
        },
      }, '');
      bind(decideBtn,'text',()=>t('ann.decide.button'));

      // "Recall to a draft annotation": only an unanswered ask the
      // server marks canRecall, in the state group, behind an explicit
      // confirm. One flight at a time (a retried confirm reuses the
      // same expectedVersion/expectedSha256); a failure stays in place
      // for another try, a success toasts and reloads.
      const appendRecall = groupEl => {
        if (readonly || ann.canRecall !== true) return;
        let recallBusy = false;
        const recallError = h('p', {class:'annotation-recall-error small', role:'alert', hidden:true});
        const recallConfirmBtn = bindText(h('button', {type:'button', class:'btn primary small annotation-recall-confirm-btn'}), 'ann.more.recallConfirm');
        const recallCancelBtn = bindText(h('button', {type:'button', class:'btn small annotation-recall-cancel'}), 'ann.decide.cancel');
        const confirmWrap = h('div', {class:'annotation-recall-confirm', hidden:true},
          bindText(h('span', {class:'annotation-recall-confirm-text'}), 'ann.more.recallConfirmText'),
          h('div', {class:'actions annotation-recall-confirm-actions'}, recallConfirmBtn, recallCancelBtn));
        setHidden(recallError, true);
        setHidden(confirmWrap, true);
        const recallBtn = bindText(h('button', {type:'button', class:'btn small ghost annotation-recall'}), 'ann.more.recall');
        const setRecallBusy = value => {
          recallBusy = value;
          for (const btn of [recallBtn, recallConfirmBtn, recallCancelBtn]) {
            if (value) btn.setAttribute?.('disabled', ''); else btn.removeAttribute?.('disabled');
          }
        };
        recallBtn.addEventListener?.('click', () => {
          if (recallBusy) return;
          setHidden(recallError, true);
          setHidden(confirmWrap, false);
          try { recallConfirmBtn.focus?.(); } catch { /* headless */ }
        });
        recallCancelBtn.addEventListener?.('click', () => {
          if (recallBusy) return;
          setHidden(confirmWrap, true);
          try { recallBtn.focus?.(); } catch { /* headless */ }
        });
        recallConfirmBtn.addEventListener?.('click', async () => {
          if (recallBusy) return;
          setRecallBusy(true);
          setHidden(recallError, true);
          try {
            await writeForAnn(ann, 'recall')(A.annPath(ann, 'recall'), {expectedVersion: ann.version, expectedSha256: ann.version_sha256 ?? data.sha256}, 'POST');
          } catch (e) {
            let msg = '';
            try { msg = formatError(e)?.message || e?.message || String(e); } catch { msg = e?.message || String(e); }
            recallError.textContent = msg;
            setHidden(recallError, false);
            setRecallBusy(false);
            return;
          }
          onToast?.(t('ann.more.recallToast'));
          try { await reload(); } catch { /* the write landed; the toast already said so */ }
          setRecallBusy(false);
        });
        groupEl.append(
          bindText(h('p', {class:'annotation-more-group-hint muted small'}), 'ann.more.recallHint'),
          recallBtn, confirmWrap, recallError);
      };
      // With the `annotate` switch off, or on a read-only page, the thread can
      // only be read: nothing to reply to, set the status of or recall.
      if (canWrite) {
        // Grouped More, never one loose pile: thread state (status +
        // recall) apart from recording a conclusion (Decide, with its
        // explanation), apart from the pending-DSN/Plan/agent link
        // groups annotation-links.js mounts into the slot below.
        const stateGroup = h('div', {class:'annotation-more-group', 'data-group':'state'},
          bindText(h('span', {class:'annotation-more-group-title'}), 'ann.more.stateGroup'), statusSel);
        appendRecall(stateGroup);
        actions.append(stateGroup);
        if (F.decide) {
          actions.append(h('div', {class:'annotation-more-group', 'data-group':'conclusion'},
            bindText(h('span', {class:'annotation-more-group-title'}), 'ann.more.conclusionGroup'),
            bindText(h('p', {class:'annotation-more-group-hint muted small'}), 'ann.more.conclusionHint'),
            decideBtn));
        }
        if (A.addRule && ann.author_type !== 'agent') actions.append(ruleGroup(ann));
        actions.append(h('div', {class: 'annotation-more-links'}));
      }
      // Delivery evidence slot (annotation-activity.js): outside the
      // reply fold, so it stays visible with zero replies. Ask cards
      // keep their deliveries inside the folded segment instead.
      const deliveriesSlot = foldQuestion ? null : h('div', {class: 'annotation-deliveries'});

      const replies = ann.replies || [];
      const unread = Number.isFinite(ann.unreadCount) ? Math.max(0, Math.floor(ann.unreadCount)) : 0;
      // The thread is one fold (workflow v2 A): the folded row shows the
      // ANN, the question's first line, the reply count, the unread mark
      // and the status; expanding shows the conversation in time order and
      // the follow-up box. Only the user opens or closes it: the state is
      // remembered per project/document/version/ANN, so neither a refresh
      // nor a reply arriving moves it. The fold only hides; the nodes stay
      // in the card, so a typed reply and the focus survive a reload.
      const foldKey = foldStateKey(data, ann);
      const remembered = rememberedFold(foldKey);
      const startOpen = remembered === null ? defaultFoldOpen(ann) : remembered;
      const fold = h('details', {
        class:'annotation-thread',
        'data-unread': unread ? String(unread) : null,
        open: startOpen ? true : null,
      });
      const setOpen = open => {
        try { fold.open = open; } catch { /* headless */ }
        if (open) fold.setAttribute?.('open', ''); else fold.removeAttribute?.('open');
      };
      setOpen(startOpen);
      const unreadChip = liveChip('ann.thread.unread', 'warn', () => ({count: ann.unreadCount ?? unread}));
      if (unreadChip) unreadChip.setAttribute?.('class', `${unreadChip.getAttribute?.('class') || 'chip'} annotation-thread-unread`);
      const replyCount = h('span', {class:'muted small num annotation-thread-count'});
      bind(replyCount, 'text', () => t('ann.thread.replies', {count: replies.length}));
      // Streamlined fold titles (status is said once, by the status
      // control in More and the activity lights): an ordinary card's
      // title is only the reply count and the unread count; an Ask
      // card keeps its first line as the folded peek, with the counts
      // only when there are replies to count. The ANN stays in the head.
      // An Ask card's first message sits inside the fold, so its title
      // says who is talking: the asker before the peek, and whoever
      // replied beside the count.
      fold.append(
        h('summary', {class:'annotation-thread-summary'},
          foldQuestion ? avatarEl(authorOf(ann)) : null,
          foldQuestion ? h('span', {class:'annotation-thread-preview'}, foldPreviewNodes(ann)) : null,
          replies.length ? replyCount : null,
          foldQuestion && replies.length ? replyAuthors(replies) : null,
          unread ? unreadChip : null,
        ),
      );
      if (foldQuestion || replies.length) threadFoldEl = fold;
      const threadBody = h('div', {class:'annotation-thread-body'});
      if (foldQuestion) {
        if (ann.body) addClassToken(card, 'annotation-ask-thread');
        threadBody.append(rootRow);
      }
      fold.append(threadBody);
      // Reading progress belongs to the reader, not to the fold: an
      // expanded thread is content the reader opened, so the card says so
      // (D's module decides what to do with it). Nothing here writes,
      // marks read, scrolls or replaces a node.
      const emitThreadOpen = () => {
        const detail = {ann, card, data, adapter: A};
        try {
          // A real browser takes the DOM event; the test shim only has
          // `dispatch(type, event)`, which carries the same detail.
          if (typeof card.dispatchEvent === 'function') card.dispatchEvent(new CustomEvent('annotation-thread-open', {bubbles: true, detail}));
          else card.dispatch?.('annotation-thread-open', {bubbles: true, detail});
        } catch { /* headless */ }
      };
      let announcedOpen = false;
      const announceIfOpen = () => {
        if (fold.open !== true || announcedOpen) return;
        announcedOpen = true;
        emitThreadOpen();
      };
      fold.addEventListener('toggle', () => {
        rememberFold(foldKey, fold.open === true);
        // Re-opening announces again; the first announcement of an
        // already-expanded thread waits for the module to be listening.
        if (fold.open !== true) { announcedOpen = false; return; }
        announceIfOpen();
      });
      // C/D's cockpit lights (unread replies, waiting for the agent, ...)
      // mount on the card, OUTSIDE the folded body, so they stay visible
      // whether the thread is folded or not. The module is loaded lazily
      // and its absence is not an error: an older static tree simply has
      // no lights. A thread that is already expanded is announced once
      // the module is listening.
      mountActivity(ann, card, announceIfOpen);

      if (replies.length) {
        if (replies.length > 2) {
          const earlier = replies.slice(0, -2);
          const recent = replies.slice(-2);
          threadBody.append(
            h('details', {class:'annotation-replies-earlier'},
              bindText(h('summary', {class:'muted small'}),'ann.reply.earlier',{count:earlier.length}),
              h('ul', {class:'annotation-replies'}, earlier.map(renderReply)),
            ),
            h('ul', {class:'annotation-replies'}, recent.map(renderReply)),
          );
        } else {
          threadBody.append(h('ul', {class:'annotation-replies'}, replies.map(renderReply)));
        }
      }

      const reply = h('textarea');
      const replyMention = mentionHint(reply, () => threadProducts(ann));
      reply.addEventListener('keydown', e => { replyMention.handleKey(e); });
      bind(reply,'aria-label',()=>t(ann.kind === 'agent_question' ? 'ann.reply.questionAria' : 'ann.reply.generalAria'));
      bind(reply,'placeholder',()=>t(ann.kind === 'agent_question' ? 'ann.reply.questionPlaceholder' : 'ann.reply.generalPlaceholder'));
      const replyFold = h('details', {
        class:'annotation-reply-fold',
        open: ann.kind === 'agent_question' && ann.status === 'open' ? true : null,
      },
      bindText(h('summary', null), ann.kind === 'agent_question' ? 'ann.reply.questionSummary' : 'ann.reply.generalSummary'),
      h('div', {class:'annotation-reply-box'},
        reply, replyMention.node,
        bindText(h('button', {
          type:'button',
          class:'btn primary small',
          onclick: () => act(async () => {
            const sentBody = reply.value;
            adoptAnnVersion(ann, await writeForAnn(ann, 'reply')(A.annPath(ann, 'reply'), {
              expectedVersion: ann.version,
              body: sentBody,
              ...(ann.kind === 'agent_question' ? {status:'answered'} : {}),
            }));
            // Clear only if the box still holds exactly what was sent:
            // text typed after Send started is a new unsent reply and
            // must survive (on failure nothing is cleared at all).
            if (reply.value === sentBody) reply.value = '';
            onToast?.(t('ann.reply.toast'));
            await reload();
          }),
        }, ''),'ann.reply.button'),
      ));
      replyFoldEl = replyFold;
      replyTextareaEl = reply;
      const replyOutsideFold = !foldQuestion && !replies.length;
      if (canWrite && !replyOutsideFold) threadBody.append(replyFold);
      // More (status, Decide, link actions) drops under the head; the
      // deliveries slot and the folded replies follow below it. A
      // zero-reply ordinary card has no thread fold at all: its reply
      // box sits directly on the card, opened by the head bubble.
      card.append(actions);
      if (deliveriesSlot) card.append(deliveriesSlot);
      card.append(locateNote);
      if (ann.ask && ann.awaiting === 'agent') {
        card.append(bindText(h('p', {class:'annotation-ask-waiting muted small'}), 'ann.ask.waiting'));
      }
      if (foldQuestion || replies.length) card.append(fold);
      if (awaited) card.append(awaited);
      if (canWrite && replyOutsideFold) card.append(replyFold);
    } else {
      if (actions.childNodes.length) card.append(actions);
      card.append(locateNote);
    }

    if (isEarlier) earlierWrap.append(card);
    else {
      listWrap.append(card);
      cardEntries.push({ann, card});
    }
  }
  panel.append(listWrap);
  renderMath(listWrap);
  if (earlier.length) {
    // The lights of these cards are hidden with them: the row says how many replies are unread.
    const unreadChip = h('span', {class:'chip warn annotation-earlier-unread'});
    const countUnread = () => earlier.reduce((n, a) => n + (a.unreadCount > 0 ? a.unreadCount : 0), 0);
    bind(unreadChip, 'text', () => t('ann.thread.unread', {count: countUnread()}));
    setHidden(unreadChip, !countUnread());
    const group = h('details', {class:'annotation-earlier', id:'annotation-earlier'},
      h('summary', null,
        bindText(h('h3', null), 'ann.earlier.heading', {count: earlier.length}),
        unreadChip),
      earlierWrap);
    group.addEventListener('toggle', () => {
      unreadChip.textContent = t('ann.thread.unread', {count: countUnread()});
      setHidden(unreadChip, group.open === true || !countUnread());
    });
    panel.append(group);
    renderMath(earlierWrap);
  }

  for (const visibility of ['draft','published']) {
    applyHighlight(`expnote-ann-${visibility}`, annotations.filter(a => a.visibility === visibility).map(a => resolveAnn(targetAnchor(a))));
  }
  const observer = typeof MutationObserver === 'function' ? new MutationObserver(() => {
    if (!root.isConnected) {
      abort.abort();
      setHidden(floating,true); setHidden(composer,true);
      anchor=null; editing=null;
      floating.remove();
      composer.remove();
      closePicker();
      observer?.disconnect();
      indexObserver?.disconnect(); indexObserver=null; docIndex=null;
      clearPulseTimers();
      for (const key of ['active','draft','published','pulse']) applyHighlight(`expnote-ann-${key}`, []);
    }
  }) : null;
  if (observer && document.body) observer.observe(document.body, {childList:true, subtree:true});
  return panel;
}
