import { h, chip, emptyState, mdBlock } from '/research/ui.js';
import { mathNodes, renderMath } from '/research/math.js';
import { t, bind, onLangChange, getLang, has, formatError } from '/research/i18n-research.js';

const L = (key, params) => t(key, params);
function bindText(el, key, params) {
  bind(el, 'text', () => typeof key === 'function' ? key() : t(key, typeof params === 'function' ? params() : params));
  return el;
}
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
function locSpan(key, params, props) {
  const s = h('span', props || null, t(key, typeof params === 'function' ? params() : params));
  bind(s, 'text', () => t(key, typeof params === 'function' ? params() : params));
  return s;
}
function locChip(key, params, tone) {
  const c = chip(t(key, typeof params === 'function' ? params() : params), tone);
  if (c) bind(c, 'text', () => t(key, typeof params === 'function' ? params() : params));
  return c;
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
    if (node.matches('p,li,pre,tr,td,th,h1,h2,h3,h4,h5,h6,br')) text += '\n';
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
  const {text} = idx;
  const start = anchor.startOffset ?? anchor.start, end = anchor.endOffset ?? anchor.end;
  if (Number.isFinite(start) && Number.isFinite(end) && end > start) {
    if (!anchor.exact || text.slice(start, end) === anchor.exact) {
      const exactRange = restoreRange(root, start, end, idx);
      if (exactRange) return exactRange;
    }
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
  return restoreRange(root, best, best + exact.length, idx);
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

// The publish dialog: one option of the project's batch actions must be picked
// (built from `actions`, so a change of the option set changes the dialog); an
// option with `needsText` takes the instruction typed beside it. `onPublish`
// gets {action, instruction, shownActions}; the instruction is sent as typed.
// While the request runs the button is disabled (one publish per press); a refusal
// is said in the dialog's own language with the server's words under it; Esc closes
// the dialog and takes it out of the page.
export function publishRefusal(error) {
  const code=error?.code?`${error.code}: `:'';
  const text=error?.message||String(error);
  const lead=t(error?.code==='TIMEOUT'?'ann.publish.refusalTimeout':error?.status===409?'ann.publish.refusalStale':'ann.publish.refusalGeneric');
  return {lead,detail:`${code}${text}`};
}
export function publishDialog(actions, count, onPublish, onCancel) {
  const dialog=h('dialog',{class:'panel batch-publish-dialog'});
  bind(dialog,'aria-label',()=>t('ann.publish.dialogAria'));
  const error=h('p',{class:'annotation-error',role:'alert'});
  const texts=new Map();
  const radios=new Map();
  const labelSpans=new Map();
  const byKey=new Map(actions.map(a=>[a.key,a]));
  let busy=false;
  let lastError=null; // {key} for a dialog-own message, or {refusal:error}
  const renderError=()=>{
    error.textContent='';
    if(!lastError)return;
    if(lastError.key)error.textContent=t(lastError.key);
    else{const {lead,detail}=publishRefusal(lastError.refusal);error.append(lead,h('br'),h('span',{class:'small muted'},detail));}
  };
  // The picked option is the checked radio; nothing else holds the choice.
  const picked=()=>actions.find(a=>radios.get(a.key)?.checked);
  const submit=h('button',{type:'button',class:'btn primary small',disabled:true,onclick:async()=>{
    if(busy)return;
    const action=picked();
    if(!action){lastError={key:'ann.publish.chooseOne'};renderError();return;}
    const instruction=action.needsText?(texts.get(action.key).value||''):'';
    if(action.needsText&&!instruction.trim()){lastError={key:'ann.publish.needsInstruction'};renderError();return;}
    lastError=null;renderError();
    busy=true;refresh();
    try{
      await onPublish({action:action.key,...(action.needsText?{instruction}:{}),shownActions:actions.map(a=>({key:a.key,label:a.label,needsText:Boolean(a.needsText)}))});
    }catch(e){
      lastError={refusal:e};renderError();
    }finally{
      busy=false;refresh();
    }
  }},t('ann.publish.submit',{count}));
  // The text box works only while its option is the checked one; its text
  // stays in the box when another option is checked.
  const refresh=()=>{
    const action=picked();
    for(const [key,box] of texts){
      if(action?.key===key)box.removeAttribute('disabled');else box.setAttribute('disabled','');
    }
    const ready=Boolean(action)&&(!action.needsText||Boolean((texts.get(action.key).value||'').trim()));
    if(ready&&!busy)submit.removeAttribute('disabled');else submit.setAttribute('disabled','');
    if(busy)submit.setAttribute('aria-busy','true');else submit.removeAttribute('aria-busy');
  };
  const check=key=>{
    for(const [k,r] of radios)r.checked=k===key;
    refresh();
  };
  const heading=h('h2',null,t('ann.publish.heading'));
  const cancelBtn=h('button',{type:'button',class:'btn small',onclick:()=>onCancel?.()},t('ann.publish.cancel'));
  let noOptionsNode=null;
  let optionsNode=null;
  const options=actions.map(a=>{
    const radio=h('input',{type:'radio',name:'batch-action',value:a.key,'data-action':a.key,onchange:()=>check(a.key),onclick:()=>check(a.key)});
    radios.set(a.key,radio);
    const labelSpan=h('span',null,batchActionLabel(a));
    labelSpans.set(a.key,labelSpan);
    const row=h('label',{class:'field check batch-action-option'},radio,labelSpan);
    if(!a.needsText)return row;
    const text=h('textarea',{'aria-label':batchActionLabel(a),'data-instruction':a.key,placeholder:t('ann.publish.instructionPlaceholder'),onfocus:()=>check(a.key),oninput:()=>check(a.key)});
    texts.set(a.key,text);
    return h('div',{class:'batch-action-text'},row,text);
  });
  // Live language switch: rewrite only the dialog's own chrome/labels. Radio
  // checkedness, textarea text and caret, the submit enablement and any shown
  // refusal are all preserved (the refusal detail stays the server's words).
  const refreshTexts=()=>{
    dialog.setAttribute('aria-label',t('ann.publish.dialogAria'));
    heading.textContent=t('ann.publish.heading');
    cancelBtn.textContent=t('ann.publish.cancel');
    submit.textContent=t('ann.publish.submit',{count});
    if(noOptionsNode)noOptionsNode.textContent=t('ann.publish.noOptions');
    if(optionsNode)optionsNode.setAttribute('aria-label',t('ann.publish.optionsAria'));
    for(const [key,span] of labelSpans)span.textContent=batchActionLabel(byKey.get(key));
    for(const [key,box] of texts){box.setAttribute('aria-label',batchActionLabel(byKey.get(key)));box.setAttribute('placeholder',t('ann.publish.instructionPlaceholder'));}
    renderError();
  };
  const unsubscribe=onLangChange(refreshTexts);
  refresh();
  if(!actions.length)noOptionsNode=h('p',{class:'muted'},t('ann.publish.noOptions'));
  dialog.append(
    heading,
    actions.length?(optionsNode=h('div',{class:'batch-action-options',role:'radiogroup','aria-label':t('ann.publish.optionsAria')},options)):noOptionsNode,
    error,
    // The button that publishes comes first in the tab order; the style puts it on the right.
    h('div',{class:'actions'},
      submit,
      cancelBtn,
    ),
  );
  dialog.addEventListener('close',()=>{unsubscribe();dialog.remove();onCancel?.();});
  return dialog;
}

// What a published batch asks of the agent, as the page says it.
export function batchState(batch) {
  const action=batchActionLabel(batch.action);
  if(batch.state==='history')return t('ann.batchState.history');
  if(batch.state==='uninstructed')return t('ann.batchState.uninstructed');
  if(batch.state==='notes')return t('ann.batchState.notes');
  if(batch.state==='open')return batch.instruction?t('ann.batchState.openWithInstruction',{action,instruction:batch.instruction}):t('ann.batchState.open',{action});
  if(batch.state==='delivered'){
    if(batch.delivered)return t('ann.batchState.deliveredDoc',{doc:batch.delivered.doc,version:batch.delivered.versionSeq});
    return t('ann.batchState.deliveredRecords',{records:(batch.deliveredRecords||[]).join(getLang()==='en'?', ':'、')});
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
    const stateEl = href(batch) ? h('a',{href:href(batch)},batchState(batch)) : h('span',null,batchState(batch));
    bind(stateEl,'text',()=>batchState(batch));
    return h('li',{'data-batch':batch.batchId,'data-state':batch.state},
      h('span',{class:'num'},batch.batchId),' ',
      stateEl,
      batch.deliveryNote?h('p',{class:'muted small'},batch.deliveryNote):null,
    );
  }));
}

// Annotator adapter contract (optional trailing parameter of annotate();
// DocPage in doc-page.js builds one per document kind). Every field is
// optional; the defaults reproduce the pre-adapter behaviour exactly:
//   labelFor(ann) -> card title (default: ann.label || ann.id)
//   domIdFor(ann) -> card DOM id (default: ann.id, the internal id)
//   hrefFor(ref) -> href string to override a legacy link, else null
//     (refs: see replyRefs, plus {kind:'batch',...} and
//      {kind:'decision',number,annotation} for the decision chip)
//   annPath(ann, action) -> follow-up path (default:
//     `annotations/${ann.id}` + (action ? `/${action}` : ''))
//   createPath -> new-annotation path, string or (data) => string
//     (default: `docs/${data.doc_id}/drafts`)
//   createBodyExtra -> object or (body, data) => object merged into the
//     create body only (Overview sends e.g. {kind:'comment'})
//   createKind -> string added as `kind` to the create body when set
//   writeFor(ann, action) -> write fn for that annotation's follow-ups
//     (reply/status/edit/delete/decide/attribute); default: the page write.
//     Overview pages return a discussions-base write here while creates go
//     through the page write (the documents/{kind}/{ident} base).
//   capabilities / supportsBatches / supportsDecide -> gates. `batches`
//     false hides the publish queue and the published-batch list; `decide`
//     false hides the decide button. Explicit adapter flags win over
//     data.capabilities; both default to the legacy shown behaviour.
export function resolveAnnotatorAdapter(data, adapter=null) {
  const caps = {...((data && data.capabilities) || {}), ...((adapter && adapter.capabilities) || {})};
  const pick = (obj, fn, dflt) => { const v = obj ? fn(obj) : undefined; return v === undefined ? dflt : v; };
  return {
    raw: adapter || null,
    capabilities: caps,
    labelFor: ann => (adapter?.labelFor ? adapter.labelFor(ann) : (ann.label || ann.id)),
    domIdFor: ann => (adapter?.domIdFor ? adapter.domIdFor(ann) : ann.id),
    hrefFor: adapter?.hrefFor || null,
    annPath: (ann, action) => adapter?.annPath ? adapter.annPath(ann, action)
      : `annotations/${ann.id}${action ? `/${action}` : ''}`,
    createPath: adapter?.createPath !== undefined
      ? (typeof adapter.createPath === 'function' ? adapter.createPath(data) : adapter.createPath)
      : `docs/${data?.doc_id}/drafts`,
    createBodyExtra: (body) => {
      const extra = typeof adapter?.createBodyExtra === 'function' ? adapter.createBodyExtra(body, data) : adapter?.createBodyExtra;
      return {...(extra || {}), ...(adapter?.createKind ? {kind: typeof adapter.createKind === 'function' ? adapter.createKind(body, data) : adapter.createKind} : {})};
    },
    writeFor: (ann, action) => {
      const fn = adapter?.writeFor ? adapter.writeFor(ann, action) : null;
      return typeof fn === 'function' ? fn : null;
    },
    supportsBatches: pick(adapter, a => a.supportsBatches, caps.batches !== false),
    supportsDecide: pick(adapter, a => a.supportsDecide, caps.decide !== false),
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

export function annotate(root, data, write, reload, readonly=false, panelHost=null, onToast=null, adapter=null) {
  const A = resolveAnnotatorAdapter(data, adapter);
  const writeForAnn = (ann, action) => A.writeFor(ann, action) || write;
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
      indexObserver=new MutationObserver(()=>{ docIndex=null; });
      indexObserver.observe(root,{childList:true,subtree:true,characterData:true,attributes:true,attributeFilter:['hidden','class','style','data-tex','data-display']});
    } catch { indexObserver=null; }
  }
  const error=h('p',{class:'annotation-error',role:'alert'}), quotePreview=h('blockquote',{class:'annotation-quote-preview'}), input=h('textarea');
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
  const close=()=>{setHidden(composer,true); hideFloating(); highlight('expnote-ann-active',[]);};
  const save=()=>act(async()=>{
    if(!input.value.trim()) return;
    if (editing) await writeForAnn(editing, '')(A.annPath(editing, ''),{body:input.value,anchor,expectedSha256:data.sha256,expectedVersion:editing.version},'PATCH');
    else await write(A.createPath,{body:input.value,anchor,expectedSha256:data.sha256,...A.createBodyExtra({body:input.value,anchor,expectedSha256:data.sha256})},'POST');
    close();
    await reload();
  }, editing?t('ann.composer.savedEdit'):t('ann.composer.savedNew'));
  input.addEventListener('keydown',e=>composerKey(e,save,close));
  composer.append(bindText(h('h3',null),'ann.composer.heading'),quotePreview,input,bindText(h('p',{class:'muted small'}),'ann.composer.hint'),h('div',{class:'actions'},bindText(h('button',{type:'button',class:'btn primary small',onclick:save}),'ann.composer.saveDraft'),bindText(h('button',{type:'button',class:'btn small',onclick:close}),'ann.composer.cancel')),error);
  if(panelHost) panelHost.append(panel); else root.after(panel);
  document.body.append(floating,composer);

  const targetAnchor = ann => ann?.resolvedAnchor || ann?.anchor;
  function open(a,ann=null) {
    // Measure the trigger before hiding it: the composer anchors next to it.
    const fRect=floating.hidden?null:floating.getBoundingClientRect();
    anchor=a; editing=ann; error.textContent='';
    quotePreview.textContent=a.exact||'';
    input.value=ann?.body || '';
    const range=resolveAnn(ann?.resolvedAnchor||a);
    const rRect=range?.getBoundingClientRect?.();
    const rect=(fRect&&fRect.width&&fRect.height)?fRect:(rRect&&rRect.width&&rRect.height)?rRect:{left:24,top:80,bottom:80};
    setHidden(floating,true);
    setHidden(composer,false);
    const width=composer.offsetWidth||360, height=composer.offsetHeight||220;
    composer.style.left=`${Math.max(8,Math.min(innerWidth-width-8,rect.left||24))}px`;
    const below=(rect.bottom??rect.top??80)+8;
    const top=below+height+8<=innerHeight?below:Math.max(8,(rect.top||80)-height-8);
    composer.style.top=`${Math.max(8,Math.min(innerHeight-height-8,top))}px`;
    highlight('expnote-ann-active',[range]); input.focus();
  }
  floating.onclick=()=>{if(anchor)open(anchor);};

  function locate(ann, feedbackEl=null) {
    const r=resolveAnn(targetAnchor(ann));
    if(!r) {
      if(feedbackEl) feedbackEl.textContent=t('ann.composer.locateNotFound');
      return false;
    }
    if(feedbackEl) feedbackEl.textContent='';
    const el=r.startContainer.nodeType===3?r.startContainer.parentElement:r.startContainer;
    const block=el?.closest?.('[data-block-idx]')||el;
    block?.scrollIntoView?.({behavior:'smooth',block:'center'});
    highlight('expnote-ann-pulse',[r]);
    if(block?.classList){
      block.classList.remove('annotation-locate-flash');
      void block.offsetWidth;
      block.classList.add('annotation-locate-flash');
      setTimeout(()=>block.classList.remove('annotation-locate-flash'),1600);
    }
    setTimeout(()=>highlight('expnote-ann-pulse',[]),1800);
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
  root.addEventListener('click',e=>{
    const point=document.caretRangeFromPoint?.(e.clientX,e.clientY);if(!point)return;
    for(const ann of data.annotations){
      const r=resolveAnn(targetAnchor(ann));
      if(r?.isPointInRange(point.startContainer,point.startOffset)){
        const cardEl=findById(panel,A.domIdFor(ann))||panel.querySelector('#'+A.domIdFor(ann));
        cardEl?.scrollIntoView?.({behavior:'smooth',block:'nearest'});
        if(cardEl?.classList){
          cardEl.classList.remove('annotation-card-flash');
          void cardEl.offsetWidth;
          cardEl.classList.add('annotation-card-flash');
          setTimeout(()=>cardEl.classList.remove('annotation-card-flash'),1400);
        }
        locate(ann);
        break;
      }
    }
  },opts);

  const annotations = data.annotations || [];
  const drafts = annotations.filter(a => a.visibility === 'draft');
  // Archived annotations (an adopted project's old ones) are history: shown in place,
  // read-only, and not counted as open.
  const isOpen = a => !a.archived && !['settled','dismissed'].includes(a.status);
  const openCount = annotations.filter(isOpen).length;
  const archivedCount = annotations.filter(a => a.archived).length;
  const directCount = annotations.filter(a => a.origin === 'external_edit').length;

  if (!readonly && A.supportsBatches) {
    panel.append(h('div', {class: drafts.length ? 'annotation-queue has-drafts' : 'annotation-queue'},
      h('div', {class:'annotation-queue-head'},
        bindText(h('h3', null),'ann.queue.draftsHeading',{count:drafts.length}),
        bindText(h('span', {class:'muted small num'}),()=>t('ann.queue.openLine',{open:openCount,total:annotations.length})+(archivedCount?t('ann.queue.archivedSuffix',{count:archivedCount}):'')),
      ),
      drafts.length
        ? bindText(h('button', {
            type:'button',
            class:'btn primary small',
            onclick: () => {
              const shut=()=>{dialog.close?.();dialog.remove();};
              const dialog=publishDialog(data.batchActions||[], drafts.length, async choice => {
                await write(`batches/${data.activeDraftBatch.batch_id}/publish`, {expectedVersion:data.activeDraftBatch.version, ...choice});
                shut();
                onToast?.(t('ann.queue.publishedToast',{count:drafts.length}));
                await reload();
              }, shut);
              document.body.append(dialog);
              dialog.showModal?.();
            },
          }, ''),'ann.queue.publishButton',{count:drafts.length})
        : bindText(h('p', {class:'muted small'}),'ann.queue.hint'),
    ));
  }
  if (A.supportsBatches && (data.batches || []).length) {
    panel.append(h('div', {class:'batch-states'},
      bindText(h('h3', null),'ann.queue.publishedHeading'),
      batchList(data.batches, data.project_id, adapter),
    ));
  }

  let activeFilter = 'all';
  const cardEntries = [];
  const filterDefs = [
    ['all', () => t('ann.filter.all',{count:annotations.length})],
    ['open', () => t('ann.filter.open',{count:openCount})],
    ['draft', () => t('ann.filter.draft',{count:drafts.length})],
    ['direct', () => t('ann.filter.direct',{count:directCount})],
  ];
  const filterButtons = new Map();
  const applyFilter = next => {
    activeFilter = next;
    for (const [key, btn] of filterButtons) btn.setAttribute('aria-pressed', String(key === next));
    for (const {ann, card} of cardEntries) {
      const show = next === 'all'
        || (next === 'open' && isOpen(ann))
        || (next === 'draft' && ann.visibility === 'draft')
        || (next === 'direct' && ann.origin === 'external_edit');
      setHidden(card, !show);
    }
  };
  if (annotations.length) {
    const seg = h('div', {class:'segmented annotation-filters', role:'group'},
      filterDefs.map(([key, label]) => {
        const btn = h('button', {
          type:'button',
          'aria-pressed': String(key === activeFilter),
          onclick: () => applyFilter(key),
        }, label());
        bind(btn,'text',label);
        filterButtons.set(key, btn);
        return btn;
      }),
    );
    bind(seg,'aria-label',()=>t('ann.filter.groupAria'));
    panel.append(seg);
  }

  if (!annotations.length) {
    panel.append(emptyState(
      locSpan(readonly ? 'ann.empty.readonly' : 'ann.empty.editable'),
      locSpan(readonly ? 'ann.empty.readonlyHint' : 'ann.empty.editableHint'),
    ));
  }

  const listWrap = h('div', {class:'annotation-list'});
  for (const [i, ann] of annotations.entries()) {
    const locateNote = h('p', {class:'annotation-locate-note muted small', role:'status'});
    const settled = ['settled','dismissed'].includes(ann.status);
    const card = h('section', {
      class: `annotation-card${settled ? ' is-resolved' : ''}${ann.visibility === 'draft' ? ' is-draft' : ''}${ann.archived ? ' is-archived' : ''}`,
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
      const r = resolveAnn(targetAnchor(ann));
      if (r) highlight('expnote-ann-pulse', [r]);
    });
    card.addEventListener('pointerleave', () => highlight('expnote-ann-pulse', []));

    const authorChip = chip(authorLabel(ann));
    if (authorChip) bind(authorChip,'text',()=>authorLabel(ann));
    const head = h('div', {class:'annotation-card-head'},
      h('h3', {class:'num', ...(A.labelFor(ann) !== ann.id ? {title: ann.id} : {})}, A.labelFor(ann)),
      authorChip,
      boundChip('ann.kind', ann.kind),
      boundChip('ann.status', ann.status, statusTone(ann.status)),
      boundChip('ann.visibility', ann.visibility, ann.visibility==='draft'?'info':'muted'),
      ann.archived ? locChip('ann.card.archivedChip', null, 'muted') : null,
    );
    card.append(head);
    if (ann.body) card.append(mdBlock(ann.bodyHtml, ann.body));

    if (ann.kind === 'edit_suggestion' && (ann.edit || ann.edit_json)) {
      const edit = ann.edit || (typeof ann.edit_json === 'string' ? JSON.parse(ann.edit_json) : ann.edit_json);
      const editDiff = h('div', {class:'annotation-edit-diff'},
        h('div', {class:'annotation-edit-side'}, bindText(h('strong', null),'ann.editDiff.before'), h('del', {class:'annotation-edit-before'}, edit.before || '')),
        h('div', {class:'annotation-edit-side'}, bindText(h('strong', null),'ann.editDiff.after'), h('ins', {class:'annotation-edit-after'}, edit.after || '')));
      bind(editDiff,'aria-label',()=>t('ann.editDiff.aria'));
      card.append(editDiff);
    }

    const actions = h('div', {class:'annotation-card-actions'},
      bindText(h('button', {type:'button', class:'btn small', onclick: () => locate(ann, locateNote)}),'ann.card.locate'),
    );
    if (ann.origin === 'external_edit' && ann.status !== 'dismissed' && !ann.archived) {
      actions.append(bindText(h('button', {
        type:'button',
        class:'btn small',
        onclick: () => act(async () => {
          await writeForAnn(ann, 'status')(A.annPath(ann, 'status'), {expectedVersion:ann.version, status:'dismissed'});
          await reload();
        }, t('ann.card.notMineToast')),
      }, ''),'ann.card.notMine'));
      if (ann.attribution === 'assumed' && ann.user_attributed !== 'mine') {
        actions.append(bindText(h('button', {
          type:'button',
          class:'btn small',
          onclick: () => act(async () => {
            await writeForAnn(ann, 'attribute')(A.annPath(ann, 'attribute'), {mine:true});
            await reload();
          }, t('ann.card.mineToast')),
        }, ''),'ann.card.mine'));
      }
    }
    if (!readonly && ann.visibility === 'draft') {
      actions.append(
        bindText(h('button', {type:'button', class:'btn small', onclick: () => open(ann.anchor, ann)}),'ann.card.edit'),
        bindText(h('button', {type:'button', class:'btn small ghost', onclick: () => act(async () => {
          await writeForAnn(ann, '')(A.annPath(ann, ''), {expectedVersion:ann.version}, 'DELETE');
          await reload();
        }, t('ann.card.deleteToast'))}),'ann.card.delete'),
      );
    }
    if (ann.decision_number) {
      const proj = data.project_id || globalThis.location?.hash.split('/')[2] || '';
      const legacyHref = `#/p/${encodeURIComponent(proj)}/decision/${ann.decision_number}`;
      const replaced = adapter?.hrefFor?.({kind:'decision', number:ann.decision_number, annotation:ann, label:A.labelFor(ann), href:legacyHref, project:proj});
      actions.append(bindText(h('a', {class:'chip', href: typeof replaced === 'string' ? replaced : legacyHref}),'ann.card.decisionLink',{number:ann.decision_number}));
    }

    if (ann.visibility === 'published' && ann.archived) {
      card.append(actions, locateNote);
      const replies = ann.replies || [];
      if (replies.length) {
        const proj = data.project_id || globalThis.location?.hash.split('/')[2] || '';
        const docs = data.topic_docs || [data];
        card.append(h('ul', {class:'annotation-replies'}, replies.map(r => h('li', null, bind(h('strong', null, authorLabel(r)),'text',()=>authorLabel(r)), mdBlock(r.bodyHtml, r.body), replyRefs(r, proj, docs, null, adapter)))));
      }
    } else if (ann.visibility === 'published') {
      const statusSel = h('select', {
        class:'annotation-status-select',
        onchange: e => act(async () => {
          await writeForAnn(ann, 'status')(A.annPath(ann, 'status'), {expectedVersion:ann.version, status:e.target.value});
          await reload();
        }, t('ann.status.updatedToast',{status:enumLabel('ann.status', e.target.value)})),
      }, ['open','needs_research','answered','settled','dismissed'].map(s => {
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

      if (A.supportsDecide) actions.append(statusSel, decideBtn); else actions.append(statusSel);
      card.append(actions, locateNote);

      const replies = ann.replies || [];
      if (replies.length) {
        const proj = data.project_id || globalThis.location?.hash.split('/')[2] || '';
        const docs = data.topic_docs || [data];
        const renderReply = r => h('li', null, bind(h('strong', null, authorLabel(r)),'text',()=>authorLabel(r)), mdBlock(r.bodyHtml, r.body), replyRefs(r, proj, docs, null, adapter));
        if (replies.length > 2) {
          const earlier = replies.slice(0, -2);
          const recent = replies.slice(-2);
          card.append(
            h('details', {class:'annotation-replies-earlier'},
              bindText(h('summary', {class:'muted small'}),'ann.reply.earlier',{count:earlier.length}),
              h('ul', {class:'annotation-replies'}, earlier.map(renderReply)),
            ),
            h('ul', {class:'annotation-replies'}, recent.map(renderReply)),
          );
        } else {
          card.append(h('ul', {class:'annotation-replies'}, replies.map(renderReply)));
        }
      }

      const reply = h('textarea');
      bind(reply,'aria-label',()=>t(ann.kind === 'agent_question' ? 'ann.reply.questionAria' : 'ann.reply.generalAria'));
      bind(reply,'placeholder',()=>t(ann.kind === 'agent_question' ? 'ann.reply.questionPlaceholder' : 'ann.reply.generalPlaceholder'));
      const replyFold = h('details', {
        class:'annotation-reply-fold',
        open: ann.kind === 'agent_question' && ann.status === 'open' ? true : null,
      },
      bindText(h('summary', null), ann.kind === 'agent_question' ? 'ann.reply.questionSummary' : 'ann.reply.generalSummary'),
      h('div', {class:'annotation-reply-box'},
        reply,
        bindText(h('button', {
          type:'button',
          class:'btn primary small',
          onclick: () => act(async () => {
            await writeForAnn(ann, 'reply')(A.annPath(ann, 'reply'), {
              expectedVersion: ann.version,
              body: reply.value,
              ...(ann.kind === 'agent_question' ? {status:'answered'} : {}),
            });
            await reload();
          }, t('ann.reply.toast')),
        }, ''),'ann.reply.button'),
      ));
      card.append(replyFold);
    } else {
      card.append(actions, locateNote);
    }

    listWrap.append(card);
    cardEntries.push({ann, card});
  }
  panel.append(listWrap);
  renderMath(listWrap);

  for (const visibility of ['draft','published']) {
    highlight(`expnote-ann-${visibility}`, annotations.filter(a => a.visibility === visibility).map(a => resolveAnn(targetAnchor(a))));
  }
  const observer = typeof MutationObserver === 'function' ? new MutationObserver(() => {
    if (!root.isConnected) {
      abort.abort();
      setHidden(floating,true); setHidden(composer,true);
      anchor=null; editing=null;
      floating.remove();
      composer.remove();
      observer?.disconnect();
      indexObserver?.disconnect(); indexObserver=null; docIndex=null;
      for (const key of ['active','draft','published','pulse']) highlight(`expnote-ann-${key}`, []);
    }
  }) : null;
  if (observer && document.body) observer.observe(document.body, {childList:true, subtree:true});
  return panel;
}
