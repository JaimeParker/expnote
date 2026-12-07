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
    const href=decision?`#/p/${encodeURIComponent(project)}/decision/${Number(decision[1])}`:doc?`#/p/${encodeURIComponent(project)}/discuss-doc/${encodeURIComponent(doc.doc_id)}${section?'?section='+encodeURIComponent(section):''}`:`#/p/${encodeURIComponent(project)}/discuss/${encodeURIComponent(reply.topic_id||'')}?ref=${encodeURIComponent(ref)}`;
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
  return {targetKind:a===b&&a.atomic?'formula':cell&&cell===last?'table_cell':'text', exact:text.slice(start,end), startOffset:start,endOffset:end,start,end, sectionPath:JSON.parse(block?.dataset.sectionPath||'[]'),blockIndex:block?+block.dataset.blockIdx:null, ...(a===b&&a.atomic?{formula:{mathIndex:+a.node.dataset.mathIndex,display:a.node.dataset.display==='1',tex:a.node.dataset.tex}}:{}), prefix:text.slice(Math.max(0,start-32),start),suffix:text.slice(end,end+32), ...(cell&&cell===last?{table:{tableIndex:+cell.dataset.tableIdx,row:+cell.dataset.row,col:+cell.dataset.col}}:{})};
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

  function open(a,ann=null) {
    // Measure the trigger before hiding it: the composer anchors next to it.
    const fRect=floating.hidden?null:floating.getBoundingClientRect();
    anchor=a; editing=ann; error.textContent='';
    quotePreview.textContent=a.exact||'';
    input.value=ann?.body || '';
    const range=resolveAnchorRange(root,a);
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
    const r=resolveAnchorRange(root,ann.anchor);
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
      const r=resolveAnchorRange(root,ann.anchor);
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
  const openCount = annotations.filter(a => !['settled','dismissed'].includes(a.status)).length;
  const directCount = annotations.filter(a => a.origin === 'external_edit').length;

  if (!readonly) {
    panel.append(h('div', {class: drafts.length ? 'annotation-queue has-drafts' : 'annotation-queue'},
      h('div', {class:'annotation-queue-head'},
        h('h3', null, `草稿中：${drafts.length} 条批注`),
        h('span', {class:'muted small num'}, `${openCount}/${annotations.length} 未闭环`),
      ),
      drafts.length
        ? h('button', {
            type:'button',
            class:'btn primary small',
            onclick: () => act(async () => {
              await write(`batches/${data.activeDraftBatch.batch_id}/publish`, {expectedVersion:data.activeDraftBatch.version});
              await reload();
            }, `已发布 ${drafts.length} 条批注`),
          }, `文档批注完成（发布 ${drafts.length} 条批注）`)
        : h('p', {class:'muted small'}, '划选正文或公式，或双击公式、单元格添加草稿。'),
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
        || (next === 'open' && !['settled','dismissed'].includes(ann.status))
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
      class: `annotation-card${settled ? ' is-resolved' : ''}${ann.visibility === 'draft' ? ' is-draft' : ''}`,
      id: ann.id,
      'data-status': ann.status,
      'data-visibility': ann.visibility,
      'data-origin': ann.origin || 'ui',
    });
    // Bi-directional hover tethering: hovering card softly pulses anchor in document.
    card.addEventListener('pointerenter', () => {
      const r = resolveAnchorRange(root, ann.anchor);
      if (r) highlight('expnote-ann-pulse', [r]);
    });
    card.addEventListener('pointerleave', () => highlight('expnote-ann-pulse', []));

    const head = h('div', {class:'annotation-card-head'},
      h('h3', {class:'num'}, `${i+1}. ${ann.id}`),
      chip(authorLabel(ann)),
      chip(ann.kind),
      chip(ann.status, statusTone(ann.status)),
      chip(ann.visibility, ann.visibility==='draft'?'info':'muted'),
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
    if (ann.origin === 'external_edit' && ann.status !== 'dismissed') {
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

    if (ann.visibility === 'published') {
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
    highlight(`expnote-ann-${visibility}`, annotations.filter(a => a.visibility === visibility).map(a => resolveAnchorRange(root, a.anchor)));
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
