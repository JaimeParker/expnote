import {renderMapView,renderMapDiff} from '/research/map-view.js';
import {h,prose,clear,chip,pageHead,panel,table,emptyState} from '/research/ui.js';
import {replyRefs} from '/research/annotator.js';
import {annotate} from '/research/annotator.js';
import {diffView} from '/research/diff-view.js';
const enc=encodeURIComponent;
export const discussionHref=(p,kind='',id='',query='')=>`#/p/${enc(p)}/${kind||'discussions'}${id?'/'+enc(id):''}${query}`;
const status=value=>chip(value,value==='open'?'info':value==='settled'?'ok':'muted');
const provenance=doc=>{const p=doc.provenance||{};return [p.author_model||p.author_type,p.dispatcher,p.created_at].filter(Boolean).join(' · ');};
export async function discussionsPage(ctx) {
  const base=`/projects/${enc(ctx.project)}/discussions`, node=h('div',{class:'discussion-page'}), url=(kind,id,q='')=>discussionHref(ctx.project,kind,id,q);
  const crumbs=[{label:'Discussions',href:url()}];
  const docLink=doc=>h('a',{href:url('discuss-doc',doc.doc_id)},doc.title);
  const write=async(path,body,method='POST')=>{const response=await fetch('/api/research'+base+'/'+path,{method,headers:{'Content-Type':'application/json','X-Expnote-Token':document.querySelector('meta[name="expnote-token"]')?.content || document.querySelector('meta[name="expnote-write-token"]')?.content || ''},body:JSON.stringify(body)});const result=await response.json();if(!response.ok)throw new Error(result.error?.message||'Write failed');return result;};
  if(ctx.kind==='round') {
    const d=(await ctx.api(base+'/rounds/'+enc(ctx.arg))).data;
    const summaries=d.docs.filter(x=>x.doc_kind==='summary'), reports=d.docs.filter(x=>x.doc_kind==='report'), notes=d.docs.filter(x=>x.doc_kind==='note');
    node.append(pageHead({crumbs:[...crumbs,{label:ctx.arg}],title:d.title,chips:[status(d.status)],meta:[chip(`Summary v${summaries[0]?.current_version_seq||'—'}`),chip(`${reports.length} reports`),chip(`${d.annotations.filter(a=>a.status==='open').length} open annotations`),chip(`${d.linked_decisions.length} linked decisions`)]}));
    const jump=a=>a.doc_id?url('discuss-doc',a.doc_id,`?v=${a.version_seq}&ann=${a.id}`):url('discuss',ctx.arg);
    const error=h('p',{role:'alert'});
    const act=async(path,body)=>{try{await write(path,body);window.location.reload();}catch(e){error.textContent=e.message;}};
    if(d.unconfirmed?.length)node.append(panel('Confirm what was recorded as your words',h('div',null,
      h('button',{class:'btn primary',onclick:()=>act(`topics/${enc(ctx.arg)}/confirm-all`,{expectedTargets:d.unconfirmed.map(a=>a.target)})},'确认全部 (Confirm all)'),
      d.unconfirmed.map(a=>{const replacement=h('textarea',{'aria-label':`Correct ${a.target}`});return h('article',{class:'annotation-card'},chip(a.id||a.target),h('p',{class:'discussion-verbatim'},a.body),
        h('button',{class:'btn',onclick:()=>act('confirmations',{target:a.target,state:'confirmed'})},'确认'),
        h('details',null,h('summary',null,'更正 (Correct)'),replacement,h('button',{class:'btn',onclick:()=>act('confirmations',{target:a.target,state:'corrected',replacement:replacement.value})},'保存更正')));})),{count:d.unconfirmed.length}));
    const ruling=r=>h('article',{class:'discuss-ruling'},h('a',{href:`#/p/${enc(ctx.project)}/decision/${r.number}`},r.title?`${r.id} · ${r.title}`:r.id),h('p',{class:'discussion-verbatim'},r.decided),
      r.predecessors?.length?h('details',null,h('summary',null,`replaces ${r.predecessors.map(p=>p.id).join(', ')}`),r.predecessors.map(ruling)):null);
    node.append(panel('Current Rulings',d.rulings?.length?h('div',null,d.rulings.map(ruling)):emptyState('尚无已确认裁定。'),{count:d.rulings?.length||0}));
    node.append(panel('Main-Line Map',renderMapView({project:ctx.project,topicId:ctx.arg,mapData:d.map||{},docs:d.docs,write,reload:()=>window.location.reload()})));
    const groups=new Map();
    for(const a of d.open_feedback||[]){const key=a.doc_id||a.target; if(!groups.has(key))groups.set(key,[]);groups.get(key).push(a);}
    node.append(panel('Open Feedback',h('div',null,[...groups].map(([key,items])=>h('section',null,h('h3',null,d.docs.find(doc=>doc.doc_id===key)?.title||key),
      [...new Set(items.map(a=>a.status))].map(st=>h('div',null,h('h4',null,status(st)),items.filter(a=>a.status===st).map(a=>h('article',{class:'annotation-card',id:a.id},h('a',{href:jump(a)},a.id),a.carried_from_version?chip(`carried from v${a.carried_from_version}`):null,h('p',{class:'discussion-verbatim'},a.body)))))))),{count:d.open_feedback?.length||0}));
    node.append(panel('Rounds Timeline',h('div',{class:'discuss-timeline'},(d.rounds||[]).map(r=>h('section',{class:'panel'},h('h3',null,`#${r.round_no} `,chip(r.mode),status(r.status)),h('p',{class:'meta-line'},r.opened_at||'', ' · ',r.closed_at||''),h('p',null,r.close_note||''),renderMapDiff(r.map_diff),
      (r.docs||[]).map(doc=>h('div',{class:doc.doc_kind==='summary'?'discuss-summary-card':doc.doc_kind==='note'?'discuss-note-card':'discuss-report'},chip(doc.doc_kind),docLink(doc))),
      (r.replies||[]).map(reply=>h('article',null,h('p',{class:'discussion-verbatim'},reply.body),replyRefs(reply,ctx.project,d.docs))), (r.rulings||[]).map(ruling))))));
    const results=h('div',{'aria-live':'polite'}), search=h('input',{type:'search','aria-label':'Find in topic'}), versions=h('input',{type:'checkbox','aria-label':'Include old versions'});let generation=0;
    const find=async()=>{const current=++generation;try{const data=(await ctx.api(base+`/topics/${enc(ctx.arg)}/find`,{q:search.value,versions:versions.checked?'1':'0'})).data;if(current!==generation)return;clear(results);for(const hit of data.hits){const doc=d.docs.find(doc=>doc.file_key===hit.path);results.append(h('article',null,chip(hit.type),hit.status?status(hit.status):null,h('a',{href:doc?url('discuss-doc',doc.doc_id):url('discuss',ctx.arg)},hit.sectionPath?.join(' / ')||hit.type),h('p',{class:'discussion-verbatim'},hit.excerpt)));}}catch(e){results.textContent=e.message;}};
    node.append(panel('Find Box',h('div',{class:'discuss-topic-form'},search,h('label',null,versions,' Include old versions'),h('button',{class:'btn',onclick:find},'Find'),results)));
    const body=h('textarea',{'aria-label':'Comment on the topic'}), kind=h('select',{'aria-label':'Comment kind'},h('option',{value:'comment'},'comment'),h('option',{value:'approval'},'approval'));
    node.append(panel('Comment on the topic',h('div',{class:'discuss-topic-form'},body,kind,h('button',{class:'btn primary',onclick:()=>act(`topics/${enc(ctx.arg)}/comments`,{body:body.value,kind:kind.value||'comment'})},'Publish'),error)));
    const questions=d.annotations.filter(a=>a.kind==='agent_question'&&a.status==='open');
    if(questions.length)node.append(panel('Agent Questions · 待你回答的问题',h('ol',{class:'discuss-questions'},questions.map(a=>h('li',null,h('div',{class:'chips'},chip(a.id),chip(`v${a.version_seq}`)),a.anchor?.exact?h('blockquote',null,a.anchor.exact):null,h('p',{class:'discussion-verbatim'},a.body),h('a',{href:url('discuss-doc',a.doc_id,`?v=${a.version_seq}&ann=${a.id}`)},'前往回答 →')))),{className:'discussion-alert',count:questions.length}));
    node.append(h('section',{class:'discuss-summaries'},summaries.length?summaries.map(doc=>h('article',{class:'panel discuss-summary-card'},h('header',{class:'panel-head'},h('span',{class:'discuss-eyebrow'},'ACTIVE SUMMARY'),chip(`v${doc.current_version_seq}`,'info')),h('div',{class:'panel-body'},h('h2',null,docLink(doc)),h('p',{class:'meta-line'},provenance(doc)),h('div',{class:'actions'},h('a',{class:'btn primary',href:url('discuss-doc',doc.doc_id)},'阅读与批注'),h('a',{class:'btn',href:url('discuss-doc',doc.doc_id,`?v=${doc.current_version_seq}&diff=1`)},'对比版本 Diff'))))):panel('Active Summary',emptyState('尚无 Summary。'))));
    node.append(panel('Reports',table(['#','Report Title','Version','Model / Author','Dispatcher','Updated / Action'],reports.map((doc,i)=>[String(i+1).padStart(2,'0'),docLink(doc),chip(`v${doc.current_version_seq}`),doc.provenance?.author_model||doc.provenance?.author_type||'—',doc.provenance?.dispatcher||'—',h('div',null,h('span',{class:'muted small'},doc.provenance?.created_at||''),' ',h('a',{href:url('discuss-doc',doc.doc_id)},'阅读 →'))]),{className:'discuss-reports-table',empty:'尚无 Reports。'}),{count:reports.length}));
    node.append(panel('Notes',notes.length?h('div',{class:'discuss-notes-grid'},notes.map(doc=>h('article',{class:'discuss-note-card'},chip('NOTE'),h('h3',null,docLink(doc)),h('p',{class:'meta-line'},chip(`v${doc.current_version_seq}`),provenance(doc))))):emptyState('尚无 Notes。'),{count:notes.length}));
    const summary=h('textarea',{'aria-label':'Approval summary',placeholder:'记录本轮批准结论…'}), err=h('p',{role:'alert'});
    const approvalForm=h('div',{class:'discuss-approval-form'},summary,h('button',{class:'btn primary',onclick:async()=>{try{err.textContent='';await write(`rounds/${enc(ctx.arg)}/approve`,{summary:summary.value});window.location.reload();}catch(e){err.textContent=e.message||String(e);}}},'批准本轮'),err);
    node.append(h('div',{class:'discuss-round-panels'},panel('Methodology Decisions',d.linked_decisions.length?h('ul',{class:'discuss-decisions'},d.linked_decisions.map(([scope,n])=>h('li',null,chip(scope),h('a',{href:`#/p/${enc(ctx.project)}/decision/${n}`},`#${n}`)))):emptyState('尚无关联 Decision。')),panel('Round Approvals',h('div',null,d.approvals.length?h('ol',{class:'discuss-approvals'},d.approvals.map(a=>h('li',null,h('strong',null,a.approved_by),h('time',{class:'muted small'},a.created_at),h('p',{class:'discussion-verbatim'},a.summary)))):emptyState('尚无批准记录。'),approvalForm))));
  } else if(ctx.kind==='document') {
    let gen=0;
    async function load() {
      const token=++gen;
      const d=(await ctx.api(base+'/docs/'+enc(ctx.arg),ctx.params.get('v')?{version:ctx.params.get('v')}:{})).data;
      if(token!==gen)return;
      clear(node);
      const archived=d.versionSeq<d.current_version_seq;
      const diffSlot=h('div',{class:'discussion-diff-slot'});
      const toggleDiff=()=>{const existing=diffSlot.querySelector('.discussion-diff');if(existing){existing.remove();return;}diffView(ctx,d,diffSlot).catch(e=>{diffError.textContent=e.message||String(e);});};
      const diffError=h('p',{role:'alert'});
      const versions=h('select',{'aria-label':'Version',onchange:e=>{window.location.hash=url('discuss-doc',d.doc_id,'?v='+e.target.value);}},d.versions.map(v=>h('option',{value:v.version_seq,selected:v.version_seq===d.versionSeq},`v${v.version_seq} (${v.source==='external_edit'?`你的直接编辑 · ${v.annotation_count||0} 条`:v.version_seq===d.current_version_seq?'当前':'历史只读'})`)));
      node.append(h('section',{class:'panel discuss-document-header'},pageHead({crumbs:[...crumbs,{label:d.round_id,href:url('discuss',d.round_id)},{label:d.title}],title:d.title,chips:[chip({summary:'Summary',report:'Report',note:'Note'}[d.doc_kind]||d.doc_kind),chip(`v${d.versionSeq}`,'info')]}),h('div',{class:'discuss-document-toolbar'},h('label',null,'版本 ',versions),h('span',{class:'meta-line'},provenance(d)),h('button',{class:'btn',onclick:toggleDiff},'对比版本 Diff'),h('a',{class:'btn',href:url('discuss',d.round_id)},'返回轮次')),diffError));
      if(archived)node.append(h('aside',{class:'discussion-banner discussion-archived'},`正在浏览历史版本 v${d.versionSeq} 的只读快照及原批注`,h('a',{class:'btn',href:url('discuss-doc',d.doc_id)},`返回最新版 v${d.current_version_seq}`)));
      const prev=d.previousVersionBanner;if(!archived&&prev?.openCount>0)node.append(h('aside',{class:'discussion-banner'},h('a',{href:url('discuss-doc',d.doc_id,`?v=${prev.versionSeq}`)},`查看上一版 v${prev.versionSeq}（含 ${prev.openCount} 条历史未闭环批注）→`),h('button',{class:'btn',onclick:toggleDiff},`对比 v${prev.versionSeq} ↔ v${d.versionSeq}`)));
      if(d.carriedOpen?.length)node.append(panel('Carried forward',h('ul',null,d.carriedOpen.map(a=>h('li',null,h('a',{href:url('discuss-doc',a.doc_id,`?v=${a.version_seq}&ann=${a.id}`)},`${a.id} · v${a.version_seq}`),h('p',{class:'discussion-verbatim'},a.body)))),{count:d.carriedOpen.length}));
      node.append(diffSlot);
      const content=prose(d.html,'discussion-document panel');
      const outlineItems=[];
      if(content.querySelectorAll){
        let hIdx=0;
        for(const el of content.querySelectorAll('h2, h3')){
          if(!el.id)el.id=`discuss-h-${++hIdx}`;
          outlineItems.push({id:el.id,text:el.textContent,level:el.tagName==='H3'?3:2,el});
        }
      }
      const here=url('discuss-doc',d.doc_id,archived?`?v=${d.versionSeq}`:'');
      const makeOutline=()=>h('ul',{class:'outline'},outlineItems.map(o=>h('li',{'data-level':o.level},h('a',{href:here,'data-target':o.id,onclick:e=>{e.preventDefault();o.el.scrollIntoView({behavior:'smooth',block:'start'});}},o.text))));
      const sideOutline=outlineItems.length?h('nav',{class:'outline-side discuss-outline-side','aria-label':'Contents'},h('h2',null,'目录 Contents'),makeOutline()):h('div',{class:'outline-side discuss-outline-side'});
      const foldOutline=outlineItems.length?h('details',{class:'outline-fold discuss-outline-fold'},h('summary',null,'目录 Contents ',h('span',{class:'count'},String(outlineItems.length))),makeOutline()):null;
      const mainCol=h('article',{class:'discussion-main'},foldOutline,content);
      const reader=h('div',{class:'discussion-reader'},sideOutline,mainCol);
      if(d.annotationIndex.length)node.append(panel('批注 → 回答章节',h('nav',{'aria-label':'批注 → 回答章节'},h('ul',null,d.annotationIndex.map(a=>h('li',null,h('a',{href:'#',onclick:e=>{e.preventDefault();const headings=[...content.querySelectorAll('h1,h2,h3,h4,h5,h6')];headings.find(x=>x.textContent===a.section.at(-1))?.scrollIntoView();}},`${a.annotation_id} → ${a.section.join(' / ')}`))))),{className:'discussion-annotation-index'}));
      node.append(reader);
      if(typeof IntersectionObserver==='function'&&outlineItems.length){
        const links=new Map();
        for(const a of sideOutline.querySelectorAll('a'))links.set(a.getAttribute('data-target'),a);
        const visible=new Set();
        const obs=new IntersectionObserver(entries=>{
          for(const entry of entries)(entry.isIntersecting?visible.add(entry.target.id):visible.delete(entry.target.id));
          const first=outlineItems.find(o=>visible.has(o.id));
          if(!first)return;
          for(const [id,a] of links)(id===first.id?a.setAttribute('aria-current','location'):a.removeAttribute('aria-current'));
        },{rootMargin:'-72px 0px -65% 0px'});
        for(const o of outlineItems)obs.observe(o.el);
      }
      if(ctx.params.get('diff')==='1')toggleDiff();
      const section=ctx.params.get('section');if(section)setTimeout(()=>outlineItems.find(o=>o.text.startsWith(section))?.el.scrollIntoView(),0);
      // Attach after the page has mounted so ranges see the rendered document.
      setTimeout(()=>{if(token!==gen||!content.isConnected)return;annotate(content,d,write,load,false,reader);const ann=ctx.params.get('ann');if(ann)node.querySelector('#'+ann)?.scrollIntoView();},0);
    }
    await load();
  } else {
    const d=(await ctx.api(base)).data;
    const topics=d.topics||d.rounds;
    node.append(pageHead({title:'Discussions',chips:[chip(`${topics.length} topics`)]}),panel('Discussion topics',table(['Topic','Open Round','Awaiting Agent / User','Drafts','Unconfirmed records','Last ruling date'],topics.map(r=>[h('div',null,h('a',{href:url('discuss',r.topic_id||r.round_id)},r.title),h('div',{class:'muted small'},r.topic_id||r.round_id)),r.open_round?h('div',null,`#${r.open_round.round_no} `,chip(r.open_round.mode)):'—',`${r.awaiting_agent_count||0} / ${r.awaiting_user_count||0}`,String(r.draft_count||0),String(r.unconfirmed_count||0),r.last_ruling_date||'—']),{className:'discuss-rounds-table'})));
    if(!d.rounds.length)node.append(emptyState('使用 CLI 创建第一轮讨论。','expnote discuss round new --help'));
  }
  return {node,title:'Discussions'};
}
