import {renderMermaidPanel} from '/research/mermaid-view.js';
import {h,prose,mdBlock,mdInline,clear,chip,pageHead,panel,table,emptyState,store,route,pressedButton,holdCard} from '/research/ui.js';
import {toast} from '/research/actions.js';
import {annotate,batchList} from '/research/annotator.js';
import {fieldValue,plainText,idLink,actor,flashBox,openDecision,reviewDecision,questionItem} from '/research/methodology.js';
import {diffView} from '/research/diff-view.js';
import {fetchJson} from '/research/request.js';
import {mathNodes,renderMath} from '/research/math.js';

const enc=encodeURIComponent;
// The pages' links (spec 6.1): the methodology page, a topic page (`discuss`) and a
// document page (`discuss-doc`).
export const discussionHref=(p,kind='',id='',query='')=>{
  const base=`#/p/${enc(p)}/methodology`;
  if(kind==='discuss'&&id)return `${base}/topic/${enc(id)}${query}`;
  if(kind==='discuss-doc'&&id)return `${base}/doc/${enc(id)}${query}`;
  return `${base}${query}`;
};
const status=value=>chip(value,value==='open'?'info':value==='settled'||value==='confirmed'?'ok':value==='unconfirmed'||value==='needs_research'?'warn':'muted');
const REVIEW_LABEL={'user':'你本人','relayed':'agent 转述 · 未标记审阅','relayed-unreviewed':'agent 转述 · 待你审阅','relayed-reviewed':'agent 转述 · 已审阅','proposed':'提议 · 未生效','corrected':'agent 转述 · 已被你更正','rejected':'agent 转述 · 已被你拒绝','comment':'agent 据你的批注拟定 · 未标记审阅','comment-unreviewed':'agent 据你的批注拟定 · 待你审阅','comment-reviewed':'agent 据你的批注拟定 · 已审阅','relayed-delegated':'agent 转述 · agent 代你确认（常设许可）','comment-delegated':'agent 据你的批注拟定 · agent 代你确认（常设许可）'};
// Agent-relayed and not flagged, or confirmed for you by the agent under your standing
// permission: in force without your review, shown with a quiet mark that differs from
// "your own" and from "reviewed".
const RELAYED_QUIET=new Set(['relayed','comment','relayed-delegated','comment-delegated']);
const reviewChip=value=>value?chip(REVIEW_LABEL[value]||value,String(value).endsWith('-unreviewed')?'warn':value==='proposed'?'muted':RELAYED_QUIET.has(value)?'info':'ok'):null;
const ROADMAP_TONE={settled:'ok',established:'info',in_progress:'warn',open:'muted',rejected:'muted'};
// A decision's thread: the user's ask-backs, the agent's replies, an answer kept when the
// agent reopened the decision because it was really a question.
const THREAD_LABEL={'ask-back':'你反问','reply':'agent 回复','previous-answer':'你之前的回答（已重新打开）'};
const TURN_CHIP={'needs-you':['needs you · 待你决定','warn'],'waiting-for-agent':['waiting for the agent · 等待 agent 回复','info']};
const turnChip=t=>TURN_CHIP[t]?chip(...TURN_CHIP[t]):null;
let roadmapBodySequence = 0;

export function renderRoadmap(roadmap) {
  const root = h('div', {class:'discuss-roadmap'}), cards = [];
  const nodesByKey = new Map(roadmap.nodes.map(n => [n.key, n]));
  function measure() {
    for (const {card, body, button, expanded} of cards) {
      const measurable = body.clientHeight > 0 && body.scrollHeight > 0;
      const overflowing = measurable && body.scrollHeight > body.clientHeight + 1;
      button.hidden = !expanded() && measurable && !overflowing;
      button.textContent = expanded() ? '收起' : '展开';
      button.setAttribute('aria-expanded', String(expanded()));
      setClass(card, 'is-overflowing', !expanded() && overflowing);
    }
  }
  for (const lane of roadmap.subjects) {
    const steps = (lane.nodes || []).map(key => nodesByKey.get(key)).filter(Boolean);
    const unassigned = lane.id === 'unassigned';
    const laneNode = h(unassigned ? 'details' : 'section', {class:`discuss-roadmap-lane${unassigned ? ' is-unassigned' : ''}`},
      h(unassigned ? 'summary' : 'h3', null, mdInline(lane.titleHtml, lane.title), unassigned ? chip(String(steps.length)) : null),
      h('ol', {class:'discuss-roadmap-steps'}, steps.map(n => {
        let isExpanded = false;
        const id = `roadmap-step-body-${++roadmapBodySequence}`;
        const content = h('div', {class:'discuss-roadmap-step-content'},
          mdBlock(n.statementHtml, n.statement),
          n.needsNext ? h('div', {class:'muted small'}, 'Needs next: ', mdBlock(n.nextStepHtml, n.needsNext)) : null,
        );
        const body = h('div', {class:'discuss-roadmap-step-body', id}, content);
        const button = h('button', {type:'button', class:'btn small ghost discuss-roadmap-toggle',
          'aria-expanded':'false', 'aria-controls':id,
          onclick:() => { isExpanded = !isExpanded; setClass(card, 'is-expanded', isExpanded); measure(); },
        }, '展开');
        const card = h('li', {class:`discuss-roadmap-step is-${n.status}`},
          h('div', {class:'chips'}, chip(n.date || 'undated'), chip(n.key), chip(n.status, ROADMAP_TONE[n.status] || 'muted'), n.decision ? chip(n.decision, 'warn') : null),
          body, button,
        );
        cards.push({card, body, content, button, expanded:() => isExpanded});
        return card;
      })),
    );
    if (unassigned) laneNode.addEventListener('toggle', measure);
    root.append(laneNode);
  }
  const resize = typeof ResizeObserver === 'function' ? new ResizeObserver(measure) : null;
  for (const {body, content} of cards) { resize?.observe(body); resize?.observe(content); }
  const removal = typeof MutationObserver === 'function' && document.body
    ? new MutationObserver(() => { if (!root.isConnected) root.destroy(); }) : null;
  removal?.observe(document.body, {childList:true, subtree:true});
  root.destroy = () => { resize?.disconnect(); removal?.disconnect(); };
  root.measure = measure;
  measure();
  return root;
}

export function threadView(dq){
  const entries=dq.thread||[];
  if(!entries.length)return null;
  return h('ol',{class:'discuss-thread','data-thread':dq.id},entries.map(e=>h('li',{class:`discuss-thread-entry is-${e.author}`,'data-kind':e.kind},
    h('div',{class:'discuss-thread-head small muted'},
      e.kind==='reply'&&e.author==='user'?'你的回复':(THREAD_LABEL[e.kind]||e.kind),
      e.at?` · ${String(e.at).slice(0,10)}`:'',
      e.model?` · ${e.model}`:'',
      e.handled?' · marked handled':'',
    ),
    e.reason?h('p',{class:'small muted'},'reopened because: ',mdInline(e.reopenReasonHtml,e.reason)):null,
    mdBlock(e.bodyHtml,e.body),
  )));
}
// "Latest from the agent": the newest brief of the topic, what it published, and what
// needs the user now. Items waiting for the agent are shown as the agent's, never counted
// as the user's work. Older briefs are folded. An older server sends no `briefs`.
// `counts: false` leaves out the "needs you" and "waiting" lines (the topic page: the
// user's queue is the methodology page's).
export function briefPanel(d,{url,docHref,counts=true}){
  if(!Array.isArray(d.briefs))return null;
  const [latest,...older]=d.briefs;
  const needs=d.needs_you||{decisions:[],toConfirm:0,questions:0,count:0};
  const waiting=d.waiting_for_agent||{decisions:[],items:0};
  const body=b=>mdBlock(b.html,b.body,'discuss-brief-body');
  const docs=b=>(b.documents||[]).length
    ?h('p',{class:'discuss-brief-docs small'},'New documents: ',b.documents.map((doc,i)=>[i?', ':null,h('a',{href:docHref(doc.docId)},`${doc.label} `,mdInline(doc.titleHtml,doc.title))]))
    :null;
  const needsLine=h('p',{class:'discuss-brief-needs small','data-needs-you':String(needs.count)},
    h('strong',null,`Needs you (${needs.count}): `),
    needs.count
      ?[
          needs.decisions.map((id,i)=>[i?', ':null,h('a',{href:`#${id}`,onclick:e=>{e.preventDefault?.();document.getElementById?.(id)?.scrollIntoView?.();}},id)]),
          needs.decisions.length&&(needs.toConfirm||needs.questions)?'; ':null,
          needs.toConfirm?`${needs.toConfirm} to confirm`:null,
          needs.toConfirm&&needs.questions?'; ':null,
          needs.questions?`${needs.questions} agent question${needs.questions>1?'s':''}`:null,
        ]
      :'nothing',
  );
  const waitingCount=(waiting.decisions||[]).length+(waiting.items||0);
  const waitingLine=waitingCount
    ?h('p',{class:'discuss-brief-waiting small muted','data-waiting':String(waitingCount)},`Waiting for the agent: ${[(waiting.decisions||[]).join(', '),waiting.items?`${waiting.items} feedback item${waiting.items>1?'s':''}`:''].filter(Boolean).join('; ')}`)
    :null;
  const olderFold=older.length
    ?h('details',{class:'discuss-brief-older'},h('summary',null,`Earlier briefs of this topic (${older.length})`),
        older.map(b=>h('article',{class:'discuss-brief is-older','data-brief':b.id},
          h('p',{class:'small muted'},`${b.id} · ${String(b.at||'').slice(0,16).replace('T',' ')}${b.model?` · ${b.model}`:''}${b.round?` · round ${b.round}`:''}`),
          body(b),docs(b))))
    :null;
  return panel(
    latest?`Latest from the agent · ${String(latest.at||'').slice(0,10)}`:'Latest from the agent',
    h('div',{class:'discuss-brief-wrap'},
      latest
        ?h('article',{class:'discuss-brief','data-brief':latest.id},
            h('p',{class:'small muted'},`${latest.id} · ${String(latest.at||'').slice(0,16).replace('T',' ')}${latest.model?` · ${latest.model}`:''}${latest.round?` · round ${latest.round}`:''}`),
            body(latest),docs(latest))
        :h('p',{class:'muted small'},'No brief from the agent yet.'),
      counts?needsLine:null,counts?waitingLine:null,olderFold,
    ),
    {count:counts?needs.count:undefined,tone:counts&&needs.count?'warn':undefined,className:'discuss-brief-panel'},
  );
}
const provenance=doc=>{const p=doc.provenance||{};return [p.author_model||p.author_type,p.dispatcher,p.created_at].filter(Boolean).join(' · ');};
// One line naming a decision: its summary, or the first line of its question (cut at 120
// characters) when it has none or the server sends no summary.
const firstLine=text=>{const line=String(text||'').split('\n').map(x=>x.trim()).find(Boolean)||'';return line.length>120?line.slice(0,119)+'…':line;};
export const decisionLine=dq=>dq.summary?mdInline(dq.summaryHtml,dq.summary):h('span',null,mathNodes(firstLine(dq.question)));
const sectionLabel=t=>t?`${t.label}${t.section?` §${t.section}`:''}`:'';
// A decision in full: question, thread, options with descriptions, free-text answer and
// "Ask back"; an answered one shows its answer instead of the controls. `act(path, body,
// okMsg)` posts with the version the page was read at and reloads. Shown on the document
// page at the section the decision's link names, and folded in the Undecided panel for a
// decision linked to no document.
export function decisionCard(dq,{act,topic,id=dq.id,note=null,project=null}){
  if(dq.archived)return archivedDecisionCard(dq,{id,note,project});
  const text=h('textarea',{'aria-label':`Answer ${dq.id}`,placeholder:'自由回答（可与选项一起提交）；要先问清楚就用“反问”…'});
  const answer=option=>act(`topics/${enc(topic)}/decisions/${enc(dq.id)}/answer`,{option,text:text.value,expectedVersion:dq.version},`已回答 ${dq.id}`);
  const askBack=()=>act(`topics/${enc(topic)}/decisions/${enc(dq.id)}/ask-back`,{text:text.value,expectedVersion:dq.version},`已反问 ${dq.id}，等待 agent 回复`);
  const waitingForAgent=dq.turn==='waiting-for-agent';
  const answered=dq.status==='answered'&&dq.answer;
  return h('article',{class:`annotation-card discuss-decision${waitingForAgent?' is-waiting':''}${answered?' is-answered':''}`,id,'data-decision':dq.id,'data-turn':dq.turn||''},
    h('div',{class:'chips'},chip(dq.id,answered?'ok':waitingForAgent?'info':'warn'),answered?chip('answered · 已回答','ok'):turnChip(dq.turn),dq.carried?chip(`carried from round ${dq.round}`,'warn'):null,dq.topic?null:chip('project-wide','info'),dq.link?chip(dq.link):null),
    note?h('p',{class:'discuss-decision-note small muted',role:'note'},note):null,
    dq.summary?h('p',{class:'discuss-decision-summary'},h('strong',null,mdInline(dq.summaryHtml,dq.summary))):null,
    mdBlock(dq.questionHtml,dq.question,'discuss-decision-question'),
    threadView(dq),
    answered
      ?h('p',{class:'discuss-decision-answer'},h('strong',null,'→ ',['option','text'].filter(key=>dq.answer[key]).map((key,i)=>[i?' — ':null,mdInline(dq.answer[key+'Html'],dq.answer[key])])),' ',reviewChip(dq.answer.review))
      :[
          h('div',{class:'discuss-decision-options'},
            (dq.options||[]).map(o=>h('button',{type:'button',class:`btn small${o.recommended?' primary':''}`,'data-option':o.label,onclick:()=>answer(o.label)},
              h('strong',null,mdInline(o.labelHtml,o.label),o.recommended?' (Recommended)':''),
              h('span',{class:'muted small'},' — ',mdInline(o.descriptionHtml,o.description)),
            )),
          ),
          h('div',{class:'discuss-decision-free'},text,
            h('button',{type:'button',class:'btn small',onclick:()=>answer(null)},'只提交文字回答'),
            h('button',{type:'button',class:'btn small ghost discuss-ask-back',title:'先提问：决定保持未决，问题交给 agent 回复',onclick:askBack},'反问 (Ask back)'),
          ),
        ],
  );
}
// What replaced an archived old-model record, in one line: the records that supersede it,
// the agreements and terms resting on it, or "无接替".
export function successorLine(project,s){
  const ids=[...(s?.supersedes||[]),...(s?.agreements||[]),...(s?.terms||[])].map(x=>x.id);
  return h('span',{class:'discuss-successors small','data-successors':ids.join(' ')},ids.length?['接替：',ids.map((x,i)=>[i?'、':null,idLink(project,x)])]:'无接替');
}
// An archived old-model decision question: read-only, with its answer when it had one,
// its record and what replaced it. It offers no button.
function archivedDecisionCard(dq,{id,note,project}){
  const answered=dq.status==='answered'&&dq.answer;
  return h('article',{class:'annotation-card discuss-decision is-archived',id,'data-decision':dq.id,'data-archived':''},
    h('div',{class:'chips'},chip(dq.id,'muted'),chip('archived · 已归档（只读）','muted'),chip(dq.status,'muted'),dq.link?chip(dq.link):null),
    note?h('p',{class:'discuss-decision-note small muted',role:'note'},note):null,
    dq.summary?h('p',{class:'discuss-decision-summary'},h('strong',null,mdInline(dq.summaryHtml,dq.summary))):null,
    mdBlock(dq.questionHtml,dq.question,'discuss-decision-question'),
    answered?h('p',{class:'discuss-decision-answer'},h('strong',null,'→ ',['option','text'].filter(key=>dq.answer[key]).map((key,i)=>[i?' — ':null,mdInline(dq.answer[key+'Html'],dq.answer[key])]))):null,
    project?h('p',{class:'small'},idLink(project,dq.archiveId||dq.id),' · ',successorLine(project,dq.successors)):null,
  );
}
// The glossary of a topic: project-level terms and the topic's. Proposed terms first, each
// with Agree, Edit and agree (the user's own wording) and Reject; agreed terms in a folded
// table with Retire. `act(path, body, okMsg)` posts what the card showed (`shown`).
const splitAliases=text=>String(text||'').split(/[,，;；]/).map(x=>x.trim()).filter(Boolean);
export function glossaryPanel(items,{act}){
  const proposed=items.filter(t=>t.status==='proposed');
  const agreed=items.filter(t=>t.status==='agreed');
  const level=t=>t.level==='project'?chip('project-wide','info'):chip('this topic');
  // What a term's card showed, sent with every act on it (stale: PAGE_STALE).
  const shown=t=>({version:t.version,status:t.status,term:t.term,definition:t.definition});
  const proposedCard=t=>{
    const term=h('input',{type:'text','aria-label':`Term ${t.id}`,value:t.term});
    const definition=h('textarea',{'aria-label':`Definition ${t.id}`},t.definition);
    const aliasesText=(t.aliases||[]).join(', ');
    const aliases=h('input',{type:'text','aria-label':`Replaces ${t.id}`,value:aliasesText,placeholder:'它替换的说法，逗号分隔'});
    return h('article',{class:'annotation-card discuss-term is-proposed','data-term':t.id},
      h('div',{class:'chips'},chip(t.id,'warn'),level(t),chip('proposed · agent 提出，未生效','warn'),t.proposedBy?chip(`by ${t.proposedBy}`):null,t.refines?chip(`refines ${t.refines}`,'info'):null),
      h('p',{class:'discuss-term-line'},h('strong',null,mdInline(t.termHtml,t.term)),' — ',mdInline(t.definitionHtml,t.definition)),
      (t.aliases||[]).length?h('p',{class:'small muted'},'replaces: ',t.aliases.join(', ')):null,
      h('div',{class:'discuss-confirm-actions'},
        h('button',{type:'button',class:'btn small primary','data-glossary':'agree',onclick:()=>act(`glossary/${enc(t.id)}/agree`,{shown:shown(t)},`已同意术语 ${t.term}`)},'同意 (Agree)'),
        h('button',{type:'button',class:'btn small ghost','data-glossary':'reject',onclick:()=>act(`glossary/${enc(t.id)}/reject`,{shown:shown(t)},`已拒绝术语 ${t.term}`)},'拒绝 (Reject)'),
      ),
      h('details',{class:'discuss-correct-fold'},h('summary',null,'修改后同意 (Edit and agree)'),
        h('div',{class:'discuss-term-edit'},term,definition,aliases,
          h('button',{type:'button',class:'btn small','data-glossary':'edit-agree',onclick:()=>{
            // Only the fields the user changed are sent; nothing changed is a plain agree (ruling 83).
            const body={shown:shown(t)};
            // Each field is compared as typed with the text it was prefilled with.
            if(plainText(fieldValue(term))!==plainText(t.term))body.term=fieldValue(term);
            if(plainText(fieldValue(definition))!==plainText(t.definition))body.definition=fieldValue(definition);
            // The list is what the server applies; the text as typed is what is stored as the user's own.
            if(fieldValue(aliases)!==aliasesText){body.aliases=splitAliases(fieldValue(aliases));body.aliasesText=fieldValue(aliases);}
            const edited=Object.keys(body).length>1;
            return act(`glossary/${enc(t.id)}/agree`,body,edited?`已按你的措辞同意 ${body.term??t.term}`:`已同意术语 ${t.term}`);
          }},'保存并同意'),
        ),
      ),
    );
  };
  const agreedTable=agreed.length
    ?h('details',{class:'discuss-glossary-agreed'},
        h('summary',null,`已同意 ${agreed.length} · Agreed terms`),
        table(['Term','Definition','Replaces','Level',''],agreed.map(t=>[
          h('strong',{'data-term':t.id},mdInline(t.termHtml,t.term)),
          mdInline(t.definitionHtml,t.definition),
          (t.aliases||[]).join(', '),
          h('span',{class:'chips'},level(t),t.refinedBy?chip(`refined by ${t.refinedBy}`,'muted'):null,t.refines?chip(`refines ${t.refines}`,'info'):null),
          h('button',{type:'button',class:'btn small ghost','data-glossary':'retire',title:'不再使用这个术语（历史保留）',onclick:()=>act(`glossary/${enc(t.id)}/retire`,{shown:shown(t)},`已停用术语 ${t.term}`)},'停用 (Retire)'),
        ]),{className:'discuss-glossary-table'}),
      )
    :null;
  return panel('Glossary · 术语表',
    h('div',{class:'discuss-glossary'},
      proposed.length?h('div',{class:'discuss-glossary-proposed'},proposed.map(proposedCard)):null,
      agreedTable,
      !proposed.length&&!agreed.length?emptyState('尚无术语。Agent 会在讨论中提议术语，由你同意。'):null,
    ),
    {count:proposed.length,tone:proposed.length?'warn':undefined,className:'discuss-glossary-panel'},
  );
}
// The heading at position `index` among a document's headings (h1-h6, in page order), the
// position the server resolves a section anchor to (`render.locate_anchor`); null when
// there is no such position.
export function headingAt(headings,index){
  return Number.isInteger(index)&&index>=0?headings[index]||null:null;
}
// Put each item's card (`slot`) right after the heading at its `index`, in the order given
// (cards of one heading keep that order); the slots with no heading to go after are
// returned, for the top of the document.
export function placeCards(headings,items){
  const last=new Map(),top=[];
  for(const {slot,index} of items){
    const heading=headingAt(headings,index);
    if(!heading||typeof heading.after!=='function'){top.push(slot);continue;}
    (last.get(heading)||heading).after(slot);
    last.set(heading,slot);
  }
  return top;
}
// An archived old-model card whose successor is shown in the same document: one line that
// names the replacement and jumps to its card.
export function replacedLine(project,dq,newId,{scrollTo}={}){
  return h('p',{class:'discuss-decision-replaced small muted','data-decision':dq.id,'data-archived':'','data-replaced-by':newId},
    `${dq.id} archived, replaced by `,
    h('a',{class:'num m-id',href:route.methodologyRecord(project,newId),onclick:e=>{if(scrollTo&&scrollTo(newId))e.preventDefault?.();}},newId));
}
// A methodology record that cites this document, as the document page shows it: a live card
// for an open Decision, a Decision under review and an open Question (the methodology page's
// own cards, acting through the same endpoints); one line for a decided Decision or an
// answered Question.
export function recordCard(project,rec,act){
  const r=rec.record;
  if(rec.kind==='decision'&&rec.status==='open')return openDecision(project,r,act);
  if(rec.kind==='decision'&&rec.status==='review')return reviewDecision(project,r,act);
  if(rec.kind==='question'&&rec.status==='open')return h('ul',{class:'m-questions'},questionItem(project,r));
  const result=rec.kind==='decision'
    ?(r.chosen?[h('strong',null,mathNodes(r.chosen.label)),r.chosen.text?[' — ',mathNodes(r.chosen.text)]:null]:'—')
    :mathNodes(r.answer||'');
  return h('p',{class:'discuss-doc-record-line small',id:rec.id,'data-decision':rec.kind==='decision'?rec.id:null,'data-question':rec.kind==='question'?rec.id:null},
    idLink(project,rec.id),' ',mathNodes(rec.kind==='decision'?r.title:r.text),' → ',result);
}
// Why a record's card is at the top of the document, or null when it is at its section.
export function placementNote(rec){
  if(Number.isInteger(rec.index)&&rec.found)return null;
  if(!rec.anchor)return '来源未指明章节，此记录显示在文档开头。';
  return rec.found?`${rec.anchor} 位于第一个标题之前，此记录显示在文档开头。`:`${rec.anchor} 未在本文档中找到，此记录显示在文档开头。`;
}

function setHidden(el, hide) {
  if (!el) return;
  el.hidden = Boolean(hide);
  if (hide) el.setAttribute('hidden', '');
  else el.removeAttribute('hidden');
}
function setClass(el, name, on) {
  if (!el) return;
  if (el.classList) { el.classList.toggle(name, Boolean(on)); return; }
  const parts = new Set((el.getAttribute('class') || '').split(/\s+/).filter(Boolean));
  if (on) parts.add(name); else parts.delete(name);
  el.setAttribute('class', [...parts].join(' '));
}
function notify(msg, opts) {
  try { toast(msg, opts); } catch { /* headless test shim */ }
}

export async function discussionsPage(ctx) {
  const base=`/projects/${enc(ctx.project)}/discussions`, node=h('div',{class:'discussion-page'}), url=(kind,id,q='')=>discussionHref(ctx.project,kind,id,q);
  const crumbs=[{label:'Methodology',href:url()}];
  const docLink=doc=>h('a',{href:url('discuss-doc',doc.doc_id)},mdInline(doc.titleHtml,doc.title));
  // Every write of the page, the annotator's too, has a time limit (a RequestTimeout, code TIMEOUT).
  const write=async(path,body,method='POST')=>{
    const {response,body:result}=await fetchJson('/api/research'+base+'/'+path,{
      method,
      headers:{
        'Content-Type':'application/json',
        'X-Expnote-Token':document.querySelector('meta[name="expnote-token"]')?.content || document.querySelector('meta[name="expnote-write-token"]')?.content || '',
      },
      body:JSON.stringify(body),
    });
    if(!response.ok||result===null){
      const error=new Error(result?.error?.message||(result===null?`The server answered ${response.status} without JSON.`:'Write failed'));
      error.code=result?.error?.code||null;
      error.status=response.status;
      throw error;
    }
    return result;
  };

  if(ctx.kind==='round') {
    let renderGen = 0;
    let flash = null;
    // What an act's response said beyond "done" (a round close's export), shown once.
    let notice = null;
    // Cards (a path without its last segment) with a request pending; a click on one
    // of them sends nothing.
    const pendingActs = new Set();
    const mermaidState = {};
    let mermaidControl = null;

    async function renderTopic(silent = false) {
      const token = ++renderGen;
      const savedScroll = silent ? (window.scrollY || 0) : 0;
      const d = (await ctx.api(base + '/topics/' + enc(ctx.arg))).data;
      if (token !== renderGen) return;
      mermaidControl?.destroy?.();
      clear(node);

      const docs = [...(d.docs || [])].sort((a, b) => (a.seq ?? 0) - (b.seq ?? 0));
      const rounds = d.rounds || [];
      const openRound = rounds.find(r => r.status === 'open');
      const allDecisions = d.decisions || [];

      // The page says what the server said; a stale page (409) is reloaded with the
      // message kept, and nothing is sent again.
      const error = h('div', {class:'discuss-inline-error', role:'alert'},
        flash ? [flash.code ? h('strong', null, `${flash.code}: `) : null, flash.text, flash.stale ? ' 页面已按当前数据重新载入。' : null] : null);
      flash = null;
      const noticeBox = notice
        ? h('div', {class:'discuss-inline-notice', role:'status', 'data-tone':notice.tone}, notice.lines.map(line => h('p', null, line)))
        : null;
      notice = null;
      // `okMsg`: the toast after a success, or a function of the response giving
      // {tone, lines} to show on the page (the toast is its first line).
      const act = async (path, body, okMsg) => {
        const card = path.split('/').slice(0, -1).join('/');
        if (pendingActs.has(card)) return;
        pendingActs.add(card);
        const release = holdCard(pressedButton());
        try {
          error.textContent = '';
          const result = await write(path, body);
          if (typeof okMsg === 'function') {
            notice = okMsg(result);
            notify(notice.lines[0]);
          } else if (okMsg) notify(okMsg);
          await renderTopic(true);
        } catch (e) {
          const text = e.message || String(e);
          notify(text, {tone:'bad'});
          if (e.status === 409) {
            flash = {code:e.code, text, stale:true};
            await renderTopic(true);
            return;
          }
          error.textContent = '';
          error.append(e.code ? h('strong', null, `${e.code}: `) : '', text);
        } finally {
          pendingActs.delete(card);
          release();
        }
      };

      // ---- Rounds: closed ones with the user's words; the open one with "关闭这一轮".
      // A close is done once the server answers; the bundle it writes after the close
      // (11.2) is said apart: written (files and directory), or the warning.
      const closeNotice = (r, result) => {
        const exported = result?.data?.export;
        const warnings = (result?.warnings || []).filter(w => /^EXPORT_/.test(w.code || ''));
        const files = Array.isArray(exported?.files) ? exported.files.length : exported?.files;
        const lines = [`已关闭 Round #${r.round_no}`];
        if (exported?.written) lines.push(`已写出导出 bundle：${files ?? '?'} 个文件 → ${exported.exportDir || ''}`);
        for (const w of warnings) lines.push(`${w.code}: ${w.message || ''}`);
        if (!exported?.written && !warnings.length && exported?.reason) lines.push(`导出未写出：${exported.reason}`);
        return {tone: warnings.length || (exported && !exported.written) ? 'warn' : 'ok', lines};
      };
      const closeWordsView = w => {
        if (!w) return null;
        return h('div', {class:'discuss-close-words', 'data-words':String(w.wordsId ?? '')},
          h('p', {class:'small muted'}, w.kind === 'page' ? '你在页面上关闭了这一轮' : w.kind === 'choice' ? '你在终端选择关闭这一轮' : '你关轮时的话'),
          w.quote ? h('blockquote', {class:'discussion-verbatim'}, mathNodes(w.quote)) : null,
        );
      };
      const closeForm = r => {
        const note = h('input', {type:'text', 'aria-label':'Close round note', placeholder:'本轮结束说明（可选）…'});
        const said = h('textarea', {'aria-label':'Your words on closing', placeholder:'可选：写一句话，随关轮一起记下（原样保存）'});
        const carried = allDecisions.filter(x => x.round === r.round_no && x.status === 'open' && !x.archived);
        const send = () => {
          const body = {round:r.round_no};
          if (fieldValue(note).trim()) body.note = fieldValue(note);
          if (fieldValue(said).trim()) body.words = fieldValue(said);
          return act(`topics/${enc(ctx.arg)}/rounds/close`, body, result => closeNotice(r, result));
        };
        return h('details', {class:'discuss-close-round'},
          h('summary', {class:'btn small'}, '关闭这一轮'),
          h('div', {class:'discuss-close-round-pop'},
            carried.length ? h('p', {class:'muted small'}, `仍有 ${carried.length} 项未决定：${carried.map(x => x.id).join(', ')}`) : null,
            note, said,
            h('button', {type:'button', class:'btn primary small', 'data-act':'close-round', onclick:send}, `关闭 Round #${r.round_no}`),
          ),
        );
      };
      const roundCard = r => h('section', {class:`discuss-round-card is-${r.status}`, 'data-round':String(r.round_no)},
        h('header', {class:'discuss-round-head'},
          h('h3', {class:'num'}, `#${r.round_no}`),
          r.mode ? chip(r.mode) : null,
          status(r.status),
          h('span', {class:'meta-line small'}, [r.opened_at, r.closed_at].filter(Boolean).map(x => String(x).slice(0, 16).replace('T', ' ')).join(' → ')),
        ),
        r.open_note ? h('div', {class:'discuss-round-note'}, 'Topic: ', mdBlock(r.openNoteHtml,r.open_note)) : null,
        r.close_note ? mdBlock(r.closeNoteHtml,r.close_note,'discuss-round-note') : null,
        closeWordsView(r.closeWords),
        (r.docs || []).length
          ? h('div', {class:'discuss-round-docs'}, (r.docs || []).map(doc => h('div', {class:'discuss-round-doc-item'}, chip(doc.doc_kind), docLink(doc))))
          : null,
        r.status === 'closed' && (r.docs || []).some(doc => doc.doc_kind === 'summary')
          ? h('button', {
              type:'button',
              class:'btn small ghost',
              title:'把本轮的总结与项目记录复制到 vault（只由你决定）',
              onclick: () => {
                if (typeof window.confirm === 'function' && !window.confirm(`把 Round #${r.round_no} 的总结和项目记录复制到 vault？`)) return;
                act(`topics/${enc(ctx.arg)}/rounds/${r.round_no}/promote`, {}, `已提升 Round #${r.round_no} 到 vault`);
              },
            }, '提升到 vault (Promote)')
          : null,
        r.status === 'open' ? closeForm(r) : null,
      );
      const roundsPanel = panel('Rounds · 轮次',
        rounds.length ? h('div', {class:'discuss-timeline'}, rounds.map(roundCard)) : emptyState('尚无轮次记录。'),
        {count:rounds.length, className:'discuss-rounds-panel'},
      );

      // ---- Documents, by seq.
      const docsPanel = panel('Documents · 文档',
        table(['#', 'Kind', 'Title', 'Version', 'Model / Author', ''], docs.map(doc => [
          h('span', {class:'num'}, String(doc.seq ?? '').padStart(2, '0')),
          chip(doc.doc_kind),
          docLink(doc),
          chip(`v${doc.current_version_seq}`),
          provenance(doc) || '—',
          doc.current_version_seq > 1 ? h('a', {class:'btn small ghost', href:url('discuss-doc', doc.doc_id, `?v=${doc.current_version_seq}&diff=1`)}, 'Diff') : null,
        ]), {className:'discuss-docs-table', empty:'尚无 document。'}),
        {count:docs.length, className:'discuss-docs-panel'},
      );

      // ---- The records raised in this topic (6.3). An older server sends no `raised`.
      const raised = d.raised;
      const rid = id => h('a', {class:'num', href:route.methodologyRecord(ctx.project, id)}, id);
      const raisedPanel = raised
        ? (() => {
            const parts = [
              ['Ruling 提议', raised.rulingTexts || [], t => [h('a', {class:'num', href:`${route.methodology(ctx.project)}?anchor=${enc(t.ruling)}`, title:'在 Methodology 页的卡片上批准或驳回'}, t.ruling), ' ', h('span', {class:'num muted'}, t.label || ''), ' ', mathNodes(t.title || ''), ' — ', {create:'提议', amend:'提议改为', retire:'提议停用'}[t.action] || t.action, '：', mathNodes(t.body || ''), ' ', chip(t.status, t.status === 'proposed' ? 'warn' : t.status === 'approved' ? 'ok' : 'muted'), t.mergedInto ? h('span', {class:'muted small'}, ` · 随 ${t.mergedInto} 的合并一起批准`) : null]],
              ['Decisions', raised.decisions || [], x => [rid(x.id), ' ', mathNodes(x.title || ''), ' ', chip(x.status, x.status === 'open' || x.status === 'review' ? 'warn' : 'muted'), x.chosen ? [' → ', mathNodes(x.chosen.label)] : null]],
              ['Questions', raised.questions || [], x => [rid(x.id), ' ', mathNodes(x.text || ''), ' ', chip(x.status)]],
              ['Risks', raised.risks || [], x => [rid(x.id), ' ', mathNodes(x.statement || ''), ' ', chip(x.status), x.fallback ? h('span', {class:'muted small'}, ' · fallback：', mathNodes(x.fallback)) : null]],
              ['Findings', raised.findings || [], x => [rid(x.id), ' ', chip(x.grade), ' ', mathNodes(x.statement || ''), x.noConsequence ? h('span', {class:'muted small'}, ` · 对方法无影响：${x.noConsequence}`) : null]],
            ];
            const total = parts.reduce((n, [, items]) => n + items.length, 0);
            return panel('Raised here · 本 topic 提出的记录',
              total
                ? h('div', {class:'discuss-raised'}, parts.filter(([, items]) => items.length).map(([title, items, line]) => h('section', {class:'discuss-raised-part'},
                    h('h3', null, `${title} (${items.length})`),
                    h('ul', null, items.map(x => h('li', {'data-raised':x.id || x.ruling || ''}, line(x)))),
                  )))
                : emptyState('本 topic 尚未提出 methodology 记录。'),
              {count:total, className:'discuss-raised-panel'},
            );
          })()
        : null;

      // Batches published with the options dialog (or waiting for an instruction);
      // batches published before the dialog are history.
      const liveBatches = (d.batches || []).filter(b => b.state !== 'history');
      const batchPanel = liveBatches.length ? panel('批注批次', batchList(liveBatches, ctx.project), {count:liveBatches.filter(b => b.state === 'open' || b.state === 'uninstructed').length, className:'discuss-batches-panel'}) : null;

      // An older server sends no `glossary`: then there is no panel.
      const glossary = Array.isArray(d.glossary) ? glossaryPanel(d.glossary, {act}) : null;

      // ---- What the topic held before the methodology model: open decision questions
      // (answered here or on their document), the rulings, diagrams and the topic search.
      // On an adopted project they are archived: read-only, in the fold, each with what
      // replaced it; none of them waits for the user.
      const needsDecisions = allDecisions.filter(x => x.status === 'open' && x.turn !== 'waiting-for-agent' && !x.archived);
      const waitingDecisions = allDecisions.filter(x => x.status === 'open' && x.turn === 'waiting-for-agent' && !x.archived);
      const archivedDecisions = allDecisions.filter(x => x.archived);
      const decisionRow = dq => {
        const target = dq.linkTarget;
        const waitingForAgent = dq.turn === 'waiting-for-agent';
        return h('article', {class:`discuss-decision-row${waitingForAgent ? ' is-waiting' : ''}`, id:dq.id, 'data-decision':dq.id, 'data-turn':dq.turn || ''},
          h('div', {class:'discuss-decision-row-head'},
            chip(dq.id, waitingForAgent ? 'info' : 'warn'),
            h('span', {class:'discuss-decision-line'}, decisionLine(dq)),
            turnChip(dq.turn),
            dq.topic ? null : chip('project-wide', 'info'),
            target ? h('a', {class:'btn small discuss-decision-goto', href:url('discuss-doc', target.docId, `?dq=${enc(dq.id)}`)}, `${sectionLabel(target)} · 去文档回答 →`) : null,
          ),
          target
            ? null
            : h('details', {class:'discuss-decision-fold'},
                h('summary', {class:'small'}, dq.link ? `展开回答（${dq.link} 不是文档章节）` : '展开回答（未关联文档）'),
                decisionCard(dq, {act, topic:ctx.arg, id:null}),
              ),
        );
      };
      const undecidedPanel = needsDecisions.length || waitingDecisions.length
        ? panel('Undecided · 待你决定（旧模型的 DQ）',
            h('div', {class:'discuss-decisions-panel'},
              needsDecisions.map(decisionRow),
              waitingDecisions.length
                ? h('section', {class:'discuss-decisions-waiting'}, h('h3', null, `Waiting for the agent · 等待 agent 回复 (${waitingDecisions.length})`), waitingDecisions.map(decisionRow))
                : null,
            ),
            {count:needsDecisions.length, tone:needsDecisions.length ? 'warn' : undefined, className:'discuss-undecided-panel'},
          )
        : null;

      const legacyRuling = r => h('article', {class:'discuss-ruling', 'data-ruling':r.id, 'data-archived':r.archived ? '' : null},
        h('div', {class:'discuss-ruling-head'},
          h('a', {class:'discuss-ruling-link', href:r.archived ? route.methodologyRecord(ctx.project, r.archiveId) : `#/p/${enc(ctx.project)}/decision/${r.number}`}, r.id, r.title ? [' · ', mdInline(r.titleHtml,r.title)] : null),
          r.archived ? successorLine(ctx.project, r.successors) : null,
        ),
        h('div', {class:'chips'}, r.category ? chip(r.category) : null, r.level === 'project' ? chip('project-wide', 'info') : null, r.archived ? chip('archived · 已归档', 'muted') : reviewChip(r.review)),
        mdBlock(r.decidedHtml,r.decided),
        r.basisQuote ? h('blockquote', {class:'discussion-verbatim muted'}, mathNodes(r.basisQuote)) : null,
      );
      const md = d.main_decisions;
      const legacyRulings = md
        ? [...(md.groups || []).map(g => h('details', {class:'discuss-main-group', 'data-main':g.id},
              h('summary', null, h('span', {class:'date'}, g.date), ' ', h('strong', {class:'discuss-main-statement'}, mdInline(g.statementHtml,g.statement)), ' ', chip(g.statementBy === 'user' ? 'your words' : 'agent summary', g.statementBy === 'user' ? 'ok' : 'muted')),
              h('div', {class:'discuss-rulings-list'}, (g.members || []).map(legacyRuling)),
            )),
            (md.ungrouped || []).length ? h('details', {class:'discuss-main-group discuss-main-ungrouped'}, h('summary', null, `Ungrouped · ${md.ungrouped.length} rulings`), h('div', {class:'discuss-rulings-list'}, md.ungrouped.map(legacyRuling))) : null]
        : (d.rulings || []).map(legacyRuling);
      const legacyCount = md ? (md.groups || []).length + (md.ungrouped || []).length : (d.rulings || []).length;
      const archivedDQs = archivedDecisions.length
        ? panel('Decision questions (old model) · 旧模型的 DQ', h('ul', {class:'discuss-legacy-dqs'}, archivedDecisions.map(x => h('li', {'data-decision':x.id, 'data-archived':''},
            idLink(ctx.project, x.archiveId || x.id), ' ', h('span', {class:'discuss-decision-line'}, decisionLine(x)), ' ', chip(x.status, 'muted'),
            x.status === 'answered' && x.answer ? h('span', {class:'small muted'}, ' → ', [x.answer.option, x.answer.text].filter(Boolean).map((v, i) => [i ? ' — ' : null, mathNodes(String(v).length > 120 ? `${String(v).slice(0, 119)}…` : String(v))])) : null,
            ' · ', successorLine(ctx.project, x.successors),
          ))), {count:archivedDecisions.length, className:'discuss-legacy-dqs-panel'})
        : null;

      const results = h('div', {class:'discuss-find-results', 'aria-live':'polite'});
      const search = h('input', {type:'search', 'aria-label':'Find in topic', placeholder:'搜索文档、批注与裁定…'});
      const versions = h('input', {type:'checkbox', 'aria-label':'Include old versions'});
      let findGen = 0;
      const runFind = async () => {
        const current = ++findGen;
        try {
          const data = (await ctx.api(base + `/topics/${enc(ctx.arg)}/find`, {q:search.value, versions:versions.checked ? '1' : '0'})).data;
          if (current !== findGen) return;
          clear(results);
          if (!data.hits?.length) {
            results.append(h('p', {class:'muted small'}, '未找到匹配内容。'));
            return;
          }
          for (const hit of data.hits) {
            const doc = docs.find(item => item.file_key === hit.path || item.doc_id === hit.docId);
            const href = doc ? url('discuss-doc', doc.doc_id, hit.versionSeq ? `?v=${hit.versionSeq}` : '') : url('discuss', ctx.arg);
            results.append(h('article', {class:'discuss-find-hit'},
              h('div', {class:'chips'}, chip(hit.type), hit.status ? status(hit.status) : null, hit.versionSeq ? chip(`v${hit.versionSeq}`) : null),
              h('a', {href}, mathNodes(hit.sectionPath?.join(' / ') || hit.type)),
              mdBlock(hit.excerptHtml,hit.excerpt,'small'),
            ));
          }
          renderMath(results);
        } catch (e) {
          results.textContent = e.message;
        }
      };
      search.addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); runFind(); } });
      const findPanel = panel('Find in topic', h('div', {class:'discuss-topic-form'},
        h('div', {class:'discuss-find-row'}, search, h('button', {type:'button', class:'btn small', onclick:runFind}, 'Find')),
        h('label', {class:'field check small'}, versions, ' Include old versions'),
        results,
      ), {className:'discuss-find-panel'});

      mermaidControl = (d.diagrams || []).length
        ? renderMermaidPanel({diagrams:d.diagrams, state:mermaidState, onCopyMermaid:text => navigator.clipboard.writeText(text), onToast:notify})
        : null;
      const legacy = legacyCount || mermaidControl || archivedDQs
        ? h('details', {class:'discuss-legacy'},
            h('summary', null, 'Before the methodology model · 旧模型的记录（只读）'),
            archivedDQs,
            legacyCount ? panel('Rulings (old model)', h('div', {class:'discuss-main-decisions'}, legacyRulings), {count:legacyCount, className:'discuss-current-rulings'}) : null,
            mermaidControl ? panel('Algorithm Flow', mermaidControl, {count:d.diagrams.length, className:'discuss-mermaid-panel'}) : null,
          )
        : null;

      const head = h('div', {class:'discuss-workbench-head'},
        pageHead({
          crumbs: [...crumbs, {label:ctx.arg}],
          title: mdInline(d.titleHtml,d.title),
          chips: [status(d.status), openRound ? chip(`Round #${openRound.round_no} open`, 'info') : null],
          meta: [chip(`${docs.length} documents`), chip(`${rounds.length} rounds`)],
        }),
        error,
        noticeBox,
        briefPanel(d, {url, docHref: id => url('discuss-doc', id), counts:false}),
      );
      node.append(...[head, roundsPanel, docsPanel, raisedPanel, batchPanel, undecidedPanel, glossary, findPanel, legacy].filter(Boolean));
      renderMath(node);
      if (silent && typeof window.scrollTo === 'function') window.scrollTo(0, savedScroll);
    }

    // Esc leaves the diagram's full screen (the only full-screen view on the page).
    const abort = typeof AbortController === 'function' ? new AbortController() : null;
    document.addEventListener('keydown', e => {
      if (!node.isConnected || e.key !== 'Escape') return;
      if (mermaidControl?.isFullscreen?.()) {
        mermaidControl.setFullscreen(false);
        e.preventDefault();
      }
    }, abort ? {signal:abort.signal} : undefined);
    if (abort && typeof MutationObserver === 'function') {
      const obs = new MutationObserver(() => {
        if (!node.isConnected) { abort.abort(); obs.disconnect(); }
      });
      obs.observe(document.body, {childList:true, subtree:true});
    }

    await renderTopic(false);
  } else if(ctx.kind==='document') {
    let gen=0;
    // The record whose card an act was on (the page returns to it after the reload) and
    // whether the page is on its first load (a link's `section` and `rec` apply then).
    let focus=null,first=true;
    const flash=flashBox();
    const recordAct=actor(ctx,`/projects/${enc(ctx.project)}/methodology`,()=>load(),flash);
    let outlineHidden = Boolean(store.get('discuss.doc.outlineHidden', false));
    async function load() {
      const token=++gen;
      const query={};
      if(ctx.params.get('v'))query.version=ctx.params.get('v');
      if(ctx.params.get('section'))query.section=ctx.params.get('section');
      const d=(await ctx.api(base+'/docs/'+enc(ctx.arg),query)).data;
      if(token!==gen)return;
      clear(node);
      const archived=d.versionSeq<d.current_version_seq;
      const diffSlot=h('div',{class:'discussion-diff-slot'});
      const toggleDiff=()=>{const existing=diffSlot.querySelector?.('.discussion-diff');if(existing){existing.remove();return;}diffView(ctx,d,diffSlot).catch(e=>{diffError.textContent=e.message||String(e);});};
      const diffError=h('p',{role:'alert'});
      const versions=h('select',{'aria-label':'Version',onchange:e=>{window.location.hash=url('discuss-doc',d.doc_id,'?v='+e.target.value);}},d.versions.map(v=>h('option',{value:v.version_seq,selected:v.version_seq===d.versionSeq},`v${v.version_seq} (${v.source==='external_edit'?`你的直接编辑 · ${v.annotation_count||0} 条`:`${v.version_seq===d.current_version_seq?'当前':'历史只读'}${v.annotation_count?` · ${v.annotation_count} 条批注`:''}`})`)));
      // Annotations stay on the version they were made on: the other versions that hold
      // some are named, with a link to each.
      const elsewhere=(d.versions||[]).filter(v=>v.version_seq!==d.versionSeq&&v.source!=='external_edit'&&(v.annotation_count||0)>0);
      const versionNote=elsewhere.length?h('p',{class:'discussion-version-notes small muted'},'批注留在它们所在的版本上：',elsewhere.map((v,i)=>[i?'、':null,h('a',{href:url('discuss-doc',d.doc_id,`?v=${v.version_seq}`)},`v${v.version_seq}（${v.annotation_count} 条批注）`)])):null;

      const content=prose(d.html,'discussion-document panel');
      if(d.anchorLayout){content.setAttribute?.('data-anchor-layout',String(d.anchorLayout));if(content.dataset)content.dataset.anchorLayout=String(d.anchorLayout);}
      const outlineItems=[];
      if(content.querySelectorAll){
        let hIdx=0;
        for(const el of content.querySelectorAll('h2, h3')){
          if(!el.id)el.id=`discuss-h-${++hIdx}`;
          outlineItems.push({id:el.id,text:el.textContent,level:el.tagName==='H3'?3:2,el});
        }
      }
      // Decisions and Questions that cite this document: each card right after the heading
      // its source names (the server resolves the anchor to the heading's position among the
      // page's headings), or at the top of the document, with a note, when the source names
      // no section or the version shown does not hold it. Old-model decisions linked to the
      // document are placed the same way. Cards inside the document are skipped by the
      // annotator (`data-annotate-skip`). An older server sends no `decisions` or `records`.
      const decisionError=h('p',{class:'discuss-inline-error',role:'alert'});
      const decisionAct=async(path,body,okMsg)=>{
        try{
          decisionError.textContent='';
          await write(path,body);
          if(okMsg)notify(okMsg);
          await load();
        }catch(e){
          decisionError.textContent=e.message||String(e);
          notify(e.message||String(e),{tone:'bad'});
        }
      };
      const methodologyAct=(path,body,done)=>{focus=path.split('/')[1]||null;return recordAct(path,body,done);};
      const headings=content.querySelectorAll?[...content.querySelectorAll('h1,h2,h3,h4,h5,h6')]:[];
      const decisionCards=new Map(), recordSlots=new Map(), items=[];
      const records=Array.isArray(d.records)?d.records:[];
      const shown=new Set(records.map(r=>r.id));
      const jump=id=>{const el=document.getElementById?.(id);if(!el)return false;el.scrollIntoView?.({behavior:'smooth',block:'center'});return true;};
      for(const dq of Array.isArray(d.decisions)?d.decisions:[]){
        const successor=dq.archived?(dq.successors?.supersedes||[]).map(x=>x.id).find(id=>shown.has(id)):null;
        const heading=headingAt(headings,dq.sectionIndex);
        const placed=heading&&typeof heading.after==='function';
        const note=placed?null:dq.linkSection?`§${dq.linkSection} 未在本文档中找到，此决定显示在文档开头。`:'链接未指明章节，此决定显示在文档开头。';
        const card=successor?replacedLine(ctx.project,dq,successor,{scrollTo:jump}):decisionCard(dq,{act:decisionAct,topic:d.round_id,note,project:ctx.project});
        decisionCards.set(dq.id,card);
        items.push({index:dq.sectionIndex,slot:h('div',{class:'discuss-doc-decision','data-annotate-skip':'','data-decision-slot':dq.id},card)});
      }
      for(const rec of records){
        const note=placementNote(rec);
        const card=recordCard(ctx.project,rec,methodologyAct);
        const slot=h('div',{class:'discuss-doc-decision discuss-doc-record','data-annotate-skip':'','data-decision-slot':rec.id},
          note?h('p',{class:'discuss-decision-note small muted',role:'note'},note):null,card);
        recordSlots.set(rec.id,slot);
        items.push({index:note?null:rec.index,slot});
      }
      const topCards=placeCards(headings,items);
      const topDecisions=topCards.length||decisionCards.size||records.length?h('section',{class:'discuss-doc-decisions-top','aria-label':'Decisions'},flash.node,decisionError,topCards):null;
      const here=url('discuss-doc',d.doc_id,archived?`?v=${d.versionSeq}`:'');
      const makeOutline=()=>h('ul',{class:'outline'},outlineItems.map(o=>h('li',{'data-level':o.level},h('a',{href:here,'data-target':o.id,onclick:e=>{e.preventDefault();o.el.scrollIntoView({behavior:'smooth',block:'start'});}},o.text))));
      const sideOutline=outlineItems.length?h('nav',{class:'outline-side discuss-outline-side','aria-label':'Contents'},h('h2',null,'目录 Contents'),makeOutline()):h('div',{class:'outline-side discuss-outline-side'});
      const foldOutline=outlineItems.length?h('details',{class:'outline-fold discuss-outline-fold'},h('summary',null,'目录 Contents ',h('span',{class:'count'},String(outlineItems.length))),makeOutline()):null;
      const mainCol=h('article',{class:'discussion-main'},foldOutline,topDecisions,content);
      const reader=h('div',{class:`discussion-reader${outlineHidden?' is-outline-hidden':''}`},sideOutline,mainCol);

      const outlineToggle=outlineItems.length?h('button',{
        type:'button',
        class:'btn small ghost',
        'aria-pressed':String(!outlineHidden),
        onclick:()=>{
          outlineHidden=!outlineHidden;
          store.set('discuss.doc.outlineHidden',outlineHidden);
          setClass(reader,'is-outline-hidden',outlineHidden);
          outlineToggle.setAttribute('aria-pressed',String(!outlineHidden));
          outlineToggle.textContent=outlineHidden?'显示目录':'收起目录';
        },
      },outlineHidden?'显示目录':'收起目录'):null;

      node.append(h('section',{class:'panel discuss-document-header'},
        pageHead({
          crumbs:[...crumbs,{label:d.round_id,href:url('discuss',d.round_id)},{label:d.title}],
          title:d.title,
          chips:[chip({summary:'Summary',report:'Report',note:'Note'}[d.doc_kind]||d.doc_kind),chip(`v${d.versionSeq}`,'info')],
        }),
        h('div',{class:'discuss-document-toolbar'},
          h('label',null,'版本 ',versions),
          h('span',{class:'meta-line'},provenance(d)),
          h('div',{class:'discuss-doc-toolbar-right'},
            outlineToggle,
            h('button',{type:'button',class:'btn small',onclick:toggleDiff},'对比版本 Diff'),
            h('a',{class:'btn small',href:url('discuss',d.round_id)},'返回议题'),
          ),
        ),
        diffError,
        versionNote,
      ));
      if(archived)node.append(h('aside',{class:'discussion-banner discussion-archived'},`正在浏览历史版本 v${d.versionSeq} 的只读快照及原批注`,h('a',{class:'btn small',href:url('discuss-doc',d.doc_id)},`返回最新版 v${d.current_version_seq}`)));
      const prev=d.previousVersionBanner;
      if(!archived&&prev?.openCount>0)node.append(h('aside',{class:'discussion-banner'},h('a',{href:url('discuss-doc',d.doc_id,`?v=${prev.versionSeq}`)},`查看上一版 v${prev.versionSeq}（含 ${prev.openCount} 条历史未闭环批注）→`),h('button',{type:'button',class:'btn small',onclick:toggleDiff},`对比 v${prev.versionSeq} ↔ v${d.versionSeq}`)));
      node.append(diffSlot);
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
      // Where the page lands: the card an act was on, else (on the first load) the record
      // and the section the link names; the server resolved the section to a heading.
      const rec=ctx.params.get('rec'),at=d.sectionTarget;
      const land=focus&&recordSlots.get(focus)||(first&&rec&&recordSlots.get(rec))||(first&&Number.isInteger(at?.index)?headingAt(headings,at.index):null);
      focus=null;first=false;
      if(land)setTimeout(()=>{if(token===gen)land.scrollIntoView?.();},0);
      // Attach after the page has mounted so ranges see the rendered document.
      setTimeout(()=>{if(token!==gen||!content.isConnected)return;annotate(content,d,write,load,false,reader,notify);const ann=ctx.params.get('ann');if(ann)node.querySelector('#'+ann)?.scrollIntoView();},0);
      // Followed from the Undecided panel (`?dq=DQ-n`): scroll to the decision and mark it.
      const dqParam=ctx.params.get('dq'),target=dqParam&&decisionCards.get(dqParam);
      if(target){setClass(target,'is-highlighted',true);setTimeout(()=>{if(token===gen)target.scrollIntoView?.({behavior:'smooth',block:'center'});},0);}
    }
    await load();
  } else {
    const d=(await ctx.api(base)).data;
    const topics=d.topics||d.rounds;
    const totalAgent=topics.reduce((acc,r)=>acc+(r.awaiting_agent_count||0),0);
    const totalUser=topics.reduce((acc,r)=>acc+(r.awaiting_user_count||0),0);
    const totalUnconf=topics.reduce((acc,r)=>acc+(r.unconfirmed_count||0),0);
    node.append(
      pageHead({
        title:'Discussions',
        chips:[
          chip(`${topics.length} topics`),
          totalUser?chip(`${totalUser} 待你处理`,'warn'):null,
          totalUnconf?chip(`${totalUnconf} 待确认`,'warn'):null,
          totalAgent?chip(`${totalAgent} 待 Agent`,'info'):null,
        ],
      }),
      panel('Discussion topics',table(
        ['Topic','Open Round','Awaiting Agent / User','Drafts','Unconfirmed records','Last ruling date'],
        topics.map(r=>[
          h('div',null,h('a',{class:'d-title',href:url('discuss',r.topic_id||r.round_id)},r.title),h('div',{class:'muted small num'},r.topic_id||r.round_id)),
          r.open_round?h('div',null,h('span',{class:'num'},`#${r.open_round.round_no}`),' ',chip(r.open_round.mode)):'—',
          h('div',{class:'chips'},
            chip(`Agent ${r.awaiting_agent_count||0}`,r.awaiting_agent_count?'info':'muted'),
            chip(`You ${r.awaiting_user_count||0}`,r.awaiting_user_count?'warn':'muted'),
          ),
          h('span',{class:'num'},String(r.draft_count||0)),
          r.unconfirmed_count?chip(String(r.unconfirmed_count),'warn'):h('span',{class:'muted num'},'0'),
          h('span',{class:'date'},r.last_ruling_date||'—'),
        ]),
        {className:'discuss-rounds-table'},
      )),
    );
    if(!d.rounds.length)node.append(emptyState('使用 CLI 创建第一轮讨论。','expnote discuss topic new --help'));
  }
  return {node,title:ctx.kind==='round'?`${ctx.arg} · Methodology`:'Methodology'};
}
