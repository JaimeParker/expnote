import { h, chip, emptyState, mdBlock } from '/research/ui.js';
import { mathNodes, renderMath } from '/research/math.js';

function setHidden(el, hide) {
  if (!el) return;
  el.hidden = Boolean(hide);
  if (hide) el.setAttribute('hidden', '');
  else el.removeAttribute('hidden');
}

export function replyRefs(reply, project, docs=[], onPeek=null) {
  let refs=reply.refs;
  if(!refs){try{refs=JSON.parse(reply.refs_json||'[]');}catch{refs=[];}}
  return h('div',{class:'chips reply-refs'},refs.map(ref=>{
    const [name,section]=ref.split(' §'), doc=docs.find(d=>[String(d.seq),String(d.seq).padStart(2,'0'),d.doc_id,d.file_key].includes(name));
    const decision=/^(?:D|DEC)-([0-9]+)$/.exec(ref);
    const href=decision?`#/p/${encodeURIComponent(project)}/decision/${Number(decision[1])}`:doc?`#/p/${encodeURIComponent(project)}/methodology/doc/${encodeURIComponent(doc.doc_id)}${section?'?section='+encodeURIComponent(section):''}`:`#/p/${encodeURIComponent(project)}/methodology/topic/${encodeURIComponent(reply.topic_id||'')}?ref=${encodeURIComponent(ref)}`;
    const onclick=onPeek&&(decision||doc)?e=>{
      e.preventDefault();
      if(decision) onPeek({kind:'decision',number:Number(decision[1]),label:ref,href});
      else onPeek({kind:'doc',docId:doc.doc_id,section:section||'',label:ref,href});
    }:null;
    return h('a',{class:'chip reply-ref-chip',href,onclick},mathNodes(ref));
  }));
}

export function readDocumentText(root) {
  let text = ''; const chunks = [];
  function walk(node) {
    if (node.nodeType === 3) { const start = text.length; text += node.textContent; chunks.push({node, start, end: text.length}); return; }
    if (node.nodeType !== 1) return;
    if (node.matches('script,style,svg,button,input,textarea,select,[hidden],[aria-hidden="true"],[data-annotate-skip]') || ['none','hidden'].includes(globalThis.getComputedStyle?.(node).display) || globalThis.getComputedStyle?.(node).visibility === 'hidden' || globalThis.getComputedStyle?.(node).userSelect === 'none') return;
    if (node.matches('.math[data-display]')) { const start = text.length; text += node.dataset.tex ?? node.textContent; chunks.push({node, start, end:text.length, atomic:true}); return; }
    for (const child of node.childNodes) walk(child);
    if (node.matches('p,li,pre,tr,td,th,h1,h2,h3,h4,h5,h6,br')) text += '\n';
  }
  walk(root); return {text, chunks};
}
export function restoreRange(root, start, end) {
  if (!Number.isFinite(start) || !Number.isFinite(end) || end <= start) return null;
  const {chunks} = readDocumentText(root), range = document.createRange();
  const a = chunks.find(c => c.end > start), b = [...chunks].reverse().find(c => c.start < end);
  if (!a || !b) return null;
  if (a.atomic) range.setStartBefore(a.node); else range.setStart(a.node, Math.max(0,start-a.start));
  if (b.atomic) range.setEndAfter(b.node); else range.setEnd(b.node, Math.min(b.end-b.start,end-b.start));
  return range;
}
export function resolveAnchorRange(root, anchor) {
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
  const {text} = readDocumentText(root);
  const start = anchor.startOffset ?? anchor.start, end = anchor.endOffset ?? anchor.end;
  if (Number.isFinite(start) && Number.isFinite(end) && end > start) {
    if (!anchor.exact || text.slice(start, end) === anchor.exact) {
      const exactRange = restoreRange(root, start, end);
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
  return restoreRange(root, best, best + exact.length);
}
export function captureSelection(root, range) {
  const {text,chunks} = readDocumentText(root);
  const selected = chunks.filter(c => range.intersectsNode(c.node) && !(range.endContainer === c.node && range.endOffset === 0) && !(range.startContainer === c.node && range.startOffset === c.end-c.start));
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
  if(author.author_type==='agent')return `agent · ${author.author_model||'agent'}`;
  if(author.origin==='external_edit'){
    if(author.attribution==='marked')return '你·直接编辑 (by user 标记)';
    if(author.attribution==='assumed'&&author.user_attributed==='mine')return '你·直接编辑 (你已确认是你的)';
    if(author.attribution==='assumed')return '你·直接编辑 (未标记，推定为你)';
    return '你·直接编辑';
  }
  if(author.origin==='relayed')return `你·由 agent 转述${author.confirmation==='unconfirmed'?' (未确认)':''}`;
  return '你';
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
  const lead=error?.code==='TIMEOUT'?'发布没有得到回应，无法知道这一批是否已经发布。请关闭对话框，重新载入页面查看当前状态。'
    :error?.status===409?'这一批批注在你打开页面之后已被改动，没有发布。请关闭对话框、重新载入页面后再发布。'
    :'发布没有成功。请核对下面服务器的说明，必要时关闭对话框、重新载入页面后再试。';
  return {lead,detail:`${code}${text}`};
}
export function publishDialog(actions, count, onPublish, onCancel) {
  const dialog=h('dialog',{class:'panel batch-publish-dialog','aria-label':'发布批注'});
  const error=h('p',{class:'annotation-error',role:'alert'});
  const texts=new Map();
  const radios=new Map();
  let busy=false;
  // The picked option is the checked radio; nothing else holds the choice.
  const picked=()=>actions.find(a=>radios.get(a.key)?.checked);
  const submit=h('button',{type:'button',class:'btn primary small',disabled:true,onclick:async()=>{
    if(busy)return;
    const action=picked();
    if(!action){error.textContent='请选择一项：这一批批注要 agent 做什么。';return;}
    const instruction=action.needsText?(texts.get(action.key).value||''):'';
    if(action.needsText&&!instruction.trim()){error.textContent='这一项需要写一句指示。';return;}
    error.textContent='';
    busy=true;refresh();
    try{
      await onPublish({action:action.key,...(action.needsText?{instruction}:{}),shownActions:actions.map(a=>({key:a.key,label:a.label,needsText:Boolean(a.needsText)}))});
    }catch(e){
      const {lead,detail}=publishRefusal(e);
      error.textContent='';
      error.append(lead,h('br'),h('span',{class:'small muted'},detail));
    }finally{
      busy=false;refresh();
    }
  }},`发布 ${count} 条批注`);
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
  const options=actions.map(a=>{
    const radio=h('input',{type:'radio',name:'batch-action',value:a.key,'data-action':a.key,onchange:()=>check(a.key),onclick:()=>check(a.key)});
    radios.set(a.key,radio);
    const row=h('label',{class:'field check batch-action-option'},radio,a.label);
    if(!a.needsText)return row;
    const text=h('textarea',{'aria-label':a.label,'data-instruction':a.key,placeholder:'写下你的指示…',onfocus:()=>check(a.key),oninput:()=>check(a.key)});
    texts.set(a.key,text);
    return h('div',{class:'batch-action-text'},row,text);
  });
  refresh();
  dialog.append(
    h('h2',null,'这一批批注要 agent 做什么？'),
    actions.length?h('div',{class:'batch-action-options',role:'radiogroup'},options):h('p',{class:'muted'},'没有可选的选项，暂时不能发布。'),
    error,
    // The button that publishes comes first in the tab order; the style puts it on the right.
    h('div',{class:'actions'},
      submit,
      h('button',{type:'button',class:'btn small',onclick:()=>onCancel?.()},'取消'),
    ),
  );
  dialog.addEventListener('close',()=>{dialog.remove();onCancel?.();});
  return dialog;
}

// What a published batch asks of the agent, as the page says it.
export function batchState(batch) {
  const action=batch.action?.label||batch.action?.key||'';
  if(batch.state==='history')return '发布于选项对话框之前';
  if(batch.state==='uninstructed')return '已发布，尚无指示：agent 会在终端问你要做什么';
  if(batch.state==='notes')return '你的笔记';
  if(batch.state==='open')return `已交给 agent：${action}${batch.instruction?`（${batch.instruction}）`:''}`;
  if(batch.state==='delivered'){
    if(batch.delivered)return `已交付：${batch.delivered.doc} v${batch.delivered.versionSeq}`;
    return `已交付：${(batch.deliveredRecords||[]).join('、')}`;
  }
  return '';
}

export function batchList(batches, project) {
  const href=batch=>batch.delivered?`#/p/${encodeURIComponent(project||'')}/methodology/doc/${encodeURIComponent(batch.delivered.doc)}?v=${batch.delivered.versionSeq}`:null;
  return h('ul',{class:'batch-list'},batches.map(batch=>h('li',{'data-batch':batch.batchId,'data-state':batch.state},
    h('span',{class:'num'},batch.batchId),' ',
    href(batch)?h('a',{href:href(batch)},batchState(batch)):h('span',null,batchState(batch)),
    batch.deliveryNote?h('p',{class:'muted small'},batch.deliveryNote):null,
  )));
}

export function annotate(root, data, write, reload, readonly=false, panelHost=null, onToast=null) {
  const panel=h('aside',{class:'annotation-panel','aria-label':'Annotations'}), composer=h('div',{class:'annotation-composer'}), floating=h('button',{type:'button',class:'btn annotation-trigger',onpointerdown:e=>e.preventDefault()},'批注');
  setHidden(composer,true); setHidden(floating,true);
  let anchor=null, editing=null, dragging=false;
  const error=h('p',{class:'annotation-error',role:'alert'}), quotePreview=h('blockquote',{class:'annotation-quote-preview'}), input=h('textarea',{'aria-label':'批注内容',placeholder:'输入批注内容…'});
  async function act(fn, okMsg=null) {
    try {
      error.textContent='';
      await fn();
      if (okMsg) onToast?.(okMsg);
    } catch(e) {
      error.textContent=e.message || String(e);
      onToast?.(e.message || String(e), {tone:'bad'});
      if (!composer.hidden) setHidden(composer,false);
    }
  }
  const hideFloating=()=>setHidden(floating,true);
  const close=()=>{setHidden(composer,true); hideFloating(); highlight('expnote-ann-active',[]);};
  const save=()=>act(async()=>{
    if(!input.value.trim()) return;
    await write(editing?`annotations/${editing.id}`:`docs/${data.doc_id}/drafts`,{body:input.value,anchor,expectedSha256:data.sha256,...(editing?{expectedVersion:editing.version}:{})},editing?'PATCH':'POST');
    close();
    await reload();
  }, editing?'批注草稿已更新':'已保存批注草稿');
  input.addEventListener('keydown',e=>composerKey(e,save,close));
  composer.append(h('h3',null,'添加批注草稿'),quotePreview,input,h('p',{class:'muted small'},'Enter 保存草稿 · Shift+Enter 换行 · Esc 取消'),h('div',{class:'actions'},h('button',{type:'button',class:'btn primary small',onclick:save},'保存草稿'),h('button',{type:'button',class:'btn small',onclick:close},'取消')),error);
  if(panelHost) panelHost.append(panel); else root.after(panel);
  document.body.append(floating,composer);

  const targetAnchor = ann => ann?.resolvedAnchor || ann?.anchor;
  function open(a,ann=null) {
    // Measure the trigger before hiding it: the composer anchors next to it.
    const fRect=floating.hidden?null:floating.getBoundingClientRect();
    anchor=a; editing=ann; error.textContent='';
    quotePreview.textContent=a.exact||'';
    input.value=ann?.body || '';
    const range=resolveAnchorRange(root,ann?.resolvedAnchor||a);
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
    const r=resolveAnchorRange(root,targetAnchor(ann));
    if(!r) {
      if(feedbackEl) feedbackEl.textContent='未在当前渲染正文中找到原引文位置。';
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
    const captured=captureSelection(root,r);
    if(!captured?.exact.trim()) { if(!editing) anchor=null; return; }
    let rect=[...r.getClientRects()].find(r=>r.width&&r.height); if(!rect) return;
    anchor=captured;
    floating.textContent=captured.targetKind==='formula'?'批注公式':captured.targetKind==='table_cell'?'批注单元格':'批注';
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
  root.addEventListener('dblclick',e=>{if(readonly)return;const target=e.target.closest('.math[data-display],td,th');if(!target)return;const range=document.createRange();range.selectNodeContents(target);const a=captureSelection(root,range);if(a)open(a);},opts);
  root.addEventListener('click',e=>{
    const point=document.caretRangeFromPoint?.(e.clientX,e.clientY);if(!point)return;
    for(const ann of data.annotations){
      const r=resolveAnchorRange(root,targetAnchor(ann));
      if(r?.isPointInRange(point.startContainer,point.startOffset)){
        const cardEl=panel.querySelector('#'+ann.id);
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

  if (!readonly) {
    panel.append(h('div', {class: drafts.length ? 'annotation-queue has-drafts' : 'annotation-queue'},
      h('div', {class:'annotation-queue-head'},
        h('h3', null, `草稿中：${drafts.length} 条批注`),
        h('span', {class:'muted small num'}, `${openCount}/${annotations.length} 未闭环${archivedCount ? ` · ${archivedCount} 条已归档（只读）` : ''}`),
      ),
      drafts.length
        ? h('button', {
            type:'button',
            class:'btn primary small',
            onclick: () => {
              const shut=()=>{dialog.close?.();dialog.remove();};
              const dialog=publishDialog(data.batchActions||[], drafts.length, async choice => {
                await write(`batches/${data.activeDraftBatch.batch_id}/publish`, {expectedVersion:data.activeDraftBatch.version, ...choice});
                shut();
                onToast?.(`已发布 ${drafts.length} 条批注`);
                await reload();
              }, shut);
              document.body.append(dialog);
              dialog.showModal?.();
            },
          }, `文档批注完成（发布 ${drafts.length} 条批注）`)
        : h('p', {class:'muted small'}, '划选正文或公式，或双击公式、单元格添加草稿。'),
    ));
  }
  if ((data.batches || []).length) {
    panel.append(h('div', {class:'batch-states'},
      h('h3', null, '已发布的批注批次'),
      batchList(data.batches, data.project_id),
    ));
  }

  let activeFilter = 'all';
  const cardEntries = [];
  const filterDefs = [
    ['all', `全部 ${annotations.length}`],
    ['open', `未闭环 ${openCount}`],
    ['draft', `草稿 ${drafts.length}`],
    ['direct', `直接编辑 ${directCount}`],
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
    const seg = h('div', {class:'segmented annotation-filters', role:'group', 'aria-label':'Filter annotations'},
      filterDefs.map(([key, label]) => {
        const btn = h('button', {
          type:'button',
          'aria-pressed': String(key === activeFilter),
          onclick: () => applyFilter(key),
        }, label);
        filterButtons.set(key, btn);
        return btn;
      }),
    );
    panel.append(seg);
  }

  if (!annotations.length) {
    panel.append(emptyState(
      readonly ? '此版本没有批注。' : '划选正文或公式，或双击公式、单元格添加批注草稿。',
      readonly ? '历史版本为只读快照。' : '完成后点击「文档批注完成」统一发布。',
    ));
  }

  const listWrap = h('div', {class:'annotation-list'});
  for (const [i, ann] of annotations.entries()) {
    const locateNote = h('p', {class:'annotation-locate-note muted small', role:'status'});
    const settled = ['settled','dismissed'].includes(ann.status);
    const card = h('section', {
      class: `annotation-card${settled ? ' is-resolved' : ''}${ann.visibility === 'draft' ? ' is-draft' : ''}${ann.archived ? ' is-archived' : ''}`,
      id: ann.id,
      'data-status': ann.status,
      'data-visibility': ann.visibility,
      'data-origin': ann.origin || 'ui',
      'data-archived': ann.archived ? '' : null,
    });
    // Bi-directional hover tethering: hovering card softly pulses anchor in document.
    card.addEventListener('pointerenter', () => {
      const r = resolveAnchorRange(root, targetAnchor(ann));
      if (r) highlight('expnote-ann-pulse', [r]);
    });
    card.addEventListener('pointerleave', () => highlight('expnote-ann-pulse', []));

    const head = h('div', {class:'annotation-card-head'},
      h('h3', {class:'num'}, `${i+1}. ${ann.id}`),
      chip(authorLabel(ann)),
      chip(ann.kind),
      chip(ann.status, statusTone(ann.status)),
      chip(ann.visibility, ann.visibility==='draft'?'info':'muted'),
      ann.archived ? chip('archived · 已归档（只读）', 'muted') : null,
    );
    card.append(head);
    if (ann.anchor?.exact) card.append(h('blockquote', null, ann.anchor.exact));
    if (ann.body) card.append(mdBlock(ann.bodyHtml, ann.body));

    if (ann.kind === 'edit_suggestion' && (ann.edit || ann.edit_json)) {
      const edit = ann.edit || (typeof ann.edit_json === 'string' ? JSON.parse(ann.edit_json) : ann.edit_json);
      card.append(h('div', {class:'annotation-edit-diff', 'aria-label':'编辑建议：修改前后'},
        h('div', {class:'annotation-edit-side'}, h('strong', null, '修改前'), h('del', {class:'annotation-edit-before'}, edit.before || '')),
        h('div', {class:'annotation-edit-side'}, h('strong', null, '修改后'), h('ins', {class:'annotation-edit-after'}, edit.after || ''))));
    }

    const actions = h('div', {class:'annotation-card-actions'},
      h('button', {type:'button', class:'btn small', onclick: () => locate(ann, locateNote)}, '定位'),
    );
    if (ann.origin === 'external_edit' && ann.status !== 'dismissed' && !ann.archived) {
      actions.append(h('button', {
        type:'button',
        class:'btn small',
        onclick: () => act(async () => {
          await write(`annotations/${ann.id}/status`, {expectedVersion:ann.version, status:'dismissed'});
          await reload();
        }, '已标记为非本人编辑'),
      }, '不是我的'));
      if (ann.attribution === 'assumed' && ann.user_attributed !== 'mine') {
        actions.append(h('button', {
          type:'button',
          class:'btn small',
          onclick: () => act(async () => {
            await write(`annotations/${ann.id}/attribute`, {mine:true});
            await reload();
          }, '已标记为本人编辑'),
        }, '是我的'));
      }
    }
    if (!readonly && ann.visibility === 'draft') {
      actions.append(
        h('button', {type:'button', class:'btn small', onclick: () => open(ann.anchor, ann)}, '编辑'),
        h('button', {type:'button', class:'btn small ghost', onclick: () => act(async () => {
          await write(`annotations/${ann.id}`, {expectedVersion:ann.version}, 'DELETE');
          await reload();
        }, '已删除批注草稿')}, '删除'),
      );
    }
    if (ann.decision_number) {
      actions.append(h('a', {class:'chip', href:`#/p/${encodeURIComponent(data.project_id||globalThis.location?.hash.split('/')[2]||'')}/decision/${ann.decision_number}`}, `Decision #${ann.decision_number}`));
    }

    if (ann.visibility === 'published' && ann.archived) {
      card.append(actions, locateNote);
      const replies = ann.replies || [];
      if (replies.length) {
        const proj = data.project_id || globalThis.location?.hash.split('/')[2] || '';
        const docs = data.topic_docs || [data];
        card.append(h('ul', {class:'annotation-replies'}, replies.map(r => h('li', null, h('strong', null, authorLabel(r)), mdBlock(r.bodyHtml, r.body), replyRefs(r, proj, docs)))));
      }
    } else if (ann.visibility === 'published') {
      const statusSel = h('select', {
        class:'annotation-status-select',
        'aria-label':'Status',
        onchange: e => act(async () => {
          await write(`annotations/${ann.id}/status`, {expectedVersion:ann.version, status:e.target.value});
          await reload();
        }, `状态已更新为 ${e.target.value}`),
      }, ['open','needs_research','answered','settled','dismissed'].map(s => h('option', {value:s, selected:ann.status===s}, s)));

      const decideBtn = h('button', {
        type:'button',
        class:'btn small ghost',
        onclick: () => {
          const dialog=h('dialog',{class:'panel annotation-decision-dialog'}),title=h('input',{'aria-label':'Decision title',placeholder:'裁定标题…'}),decided=h('textarea',{'aria-label':'Decided'}),confirm=h('input',{type:'checkbox'});
          decided.value=ann.body;
          dialog.append(
            h('h2',null,'转为 Decision'),
            h('label',{class:'field'},h('span',null,'标题'),title),
            h('label',{class:'field'},h('span',null,'裁定内容'),decided),
            h('label',{class:'field check'},confirm,'确认 Decision'),
            h('div',{class:'actions'},
              h('button',{type:'button',class:'btn primary small',onclick:()=>act(async()=>{await write(`annotations/${ann.id}/decide`,{expectedVersion:ann.version,title:title.value,decided:decided.value,confirm:confirm.checked});dialog.close();dialog.remove();await reload();},'已转为 Decision')},'保存'),
              h('button',{type:'button',class:'btn small',onclick:()=>{dialog.close();dialog.remove();}},'取消'),
            ),
          );
          document.body.append(dialog);
          dialog.showModal();
        },
      }, '转为 Decision');

      actions.append(statusSel, decideBtn);
      card.append(actions, locateNote);

      const replies = ann.replies || [];
      if (replies.length) {
        const proj = data.project_id || globalThis.location?.hash.split('/')[2] || '';
        const docs = data.topic_docs || [data];
        const renderReply = r => h('li', null, h('strong', null, authorLabel(r)), mdBlock(r.bodyHtml, r.body), replyRefs(r, proj, docs));
        if (replies.length > 2) {
          const earlier = replies.slice(0, -2);
          const recent = replies.slice(-2);
          card.append(
            h('details', {class:'annotation-replies-earlier'},
              h('summary', {class:'muted small'}, `展开更早的 ${earlier.length} 条回复`),
              h('ul', {class:'annotation-replies'}, earlier.map(renderReply)),
            ),
            h('ul', {class:'annotation-replies'}, recent.map(renderReply)),
          );
        } else {
          card.append(h('ul', {class:'annotation-replies'}, replies.map(renderReply)));
        }
      }

      const reply = h('textarea', {
        'aria-label': ann.kind === 'agent_question' ? '回答 Agent 问题' : 'Reply',
        placeholder: ann.kind === 'agent_question' ? '输入回答内容…' : '添加回复…',
      });
      const replyFold = h('details', {
        class:'annotation-reply-fold',
        open: ann.kind === 'agent_question' && ann.status === 'open' ? true : null,
      },
      h('summary', null, ann.kind === 'agent_question' ? '回答 Agent 问题' : '回复'),
      h('div', {class:'annotation-reply-box'},
        reply,
        h('button', {
          type:'button',
          class:'btn primary small',
          onclick: () => act(async () => {
            await write(`annotations/${ann.id}/reply`, {
              expectedVersion: ann.version,
              body: reply.value,
              ...(ann.kind === 'agent_question' ? {status:'answered'} : {}),
            });
            await reload();
          }, '已发送回复'),
        }, 'Reply'),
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
    highlight(`expnote-ann-${visibility}`, annotations.filter(a => a.visibility === visibility).map(a => resolveAnchorRange(root, targetAnchor(a))));
  }
  const observer = new MutationObserver(() => {
    if (!root.isConnected) {
      abort.abort();
      setHidden(floating,true); setHidden(composer,true);
      anchor=null; editing=null;
      floating.remove();
      composer.remove();
      observer.disconnect();
      for (const key of ['active','draft','published','pulse']) highlight(`expnote-ann-${key}`, []);
    }
  });
  if (document.body) observer.observe(document.body, {childList:true, subtree:true});
  return panel;
}
