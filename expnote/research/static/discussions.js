import {renderMermaidPanel} from '/research/mermaid-view.js';
import {h,prose,mdBlock,mdInline,clear,chip,emptyBox,pageHead,panel,table,emptyState,store,route,pressedButton,holdCard,invalidateProject,documentHref,annunciator,asSection,gauge,jumpTo,led,pfd,sectionShell} from '/research/ui.js';
import {toast} from '/research/actions.js';
import {annotationActivityPanel} from '/research/annotation-activity.js';
import {batchList} from '/research/annotator.js';
import {fieldValue,plainText,idLink,actor,flashBox,openDecision,reviewDecision,questionItem} from '/research/methodology.js';
import {fetchJson} from '/research/request.js';
import {AnnotatableDocPage, captureScrollAnchor, restoreScrollAnchor, topicDocHref} from '/research/doc-page.js';
import {supplementsOf, supplementFold, supplementList, supplementContentsSection, supplementSourceBanner, supplementAliasChip, resolveSupplementSource, visibleTopicDocs, rememberReturnPosition, takeReturnPosition, supplementSessionStorage} from '/research/doc-supplements.js';
import {mathNodes,renderMath} from '/research/math.js';
import {t,t as tr,bind,has,formatError} from '/research/i18n-research.js';
const L=(key,params)=>tr(key,params); // alias: glossary callbacks shadow the name t

const enc=encodeURIComponent;
function bindText(el,key,params){ bind(el,'text',()=>typeof key==='function'?key():t(key, typeof params==='function'?params():params)); return el; }
function locSpan(key,params,props){ const s=h('span',props||null,t(key, typeof params==='function'?params():params)); bind(s,'text',()=>t(key, typeof params==='function'?params():params)); return s; }
function locChip(key,params,tone){ const c=chip(t(key, typeof params==='function'?params():params),tone); if(c)bind(c,'text',()=>t(key, typeof params==='function'?params():params)); return c; }
// The pages' links (spec 6.1): the methodology page, a topic page (`discuss`) and a
// document page (`discuss-doc`).
export const discussionHref=(p,kind='',id='',query='')=>{
  const base=`#/p/${enc(p)}/methodology`;
  if(kind==='discuss'&&id)return `${base}/topic/${enc(id)}${query}`;
  if(kind==='discuss-doc'&&id)return `${base}/doc/${enc(id)}${query}`;
  return `${base}${query}`;
};
const appendQuery=(href,params)=>{const q=new URLSearchParams(params).toString();return q?href+(href.includes('?')?'&':'?')+q:href;};
const status=value=>chip(value,value==='open'?'info':value==='settled'||value==='confirmed'?'ok':value==='unconfirmed'||value==='needs_research'?'warn':'muted');
const reviewLabel=value=>{const key=`disc.review.${value}`;return has(key)?t(key):value;};
// Agent-relayed and not flagged, or confirmed for you by the agent under your standing
// permission: in force without your review, shown with a quiet mark that differs from
// "your own" and from "reviewed".
const RELAYED_QUIET=new Set(['relayed','comment','relayed-delegated','comment-delegated']);
const reviewChip=value=>{if(!value)return null;const tone=String(value).endsWith('-unreviewed')?'warn':value==='proposed'?'muted':RELAYED_QUIET.has(value)?'info':'ok';const c=chip(reviewLabel(value),tone);bind(c,'text',()=>reviewLabel(value));return c;};
const ROADMAP_TONE={settled:'ok',established:'info',in_progress:'warn',open:'muted',rejected:'muted'};
// A decision's thread: the user's ask-backs, the agent's replies, an answer kept when the
// agent reopened the decision because it was really a question.
const threadLabel=kind=>{const key=`disc.thread.${kind==='ask-back'?'askBack':kind==='reply'?'reply':kind==='previous-answer'?'previousAnswer':''}`;return kind&&has(key)?t(key):kind;};
const turnChip=value=>value==='needs-you'?locChip('disc.turn.needsYou',null,'warn'):value==='waiting-for-agent'?locChip('disc.turn.waitingForAgent',null,'info'):null;
let roadmapBodySequence = 0;

export function renderRoadmap(roadmap) {
  const root = h('div', {class:'discuss-roadmap'}), cards = [];
  const nodesByKey = new Map(roadmap.nodes.map(n => [n.key, n]));
  function measure() {
    for (const {card, body, button, expanded} of cards) {
      const measurable = body.clientHeight > 0 && body.scrollHeight > 0;
      const overflowing = measurable && body.scrollHeight > body.clientHeight + 1;
      button.hidden = !expanded() && measurable && !overflowing;
      button.textContent = t(expanded() ? 'disc.roadmap.collapse' : 'disc.roadmap.expand');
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
          n.needsNext ? h('div', {class:'muted small'}, locSpan('disc.roadmap.needsNext'), mdBlock(n.nextStepHtml, n.needsNext)) : null,
        );
        const body = h('div', {class:'discuss-roadmap-step-body', id}, content);
        const button = h('button', {type:'button', class:'btn small ghost discuss-roadmap-toggle',
          'aria-expanded':'false', 'aria-controls':id,
          onclick:() => { isExpanded = !isExpanded; setClass(card, 'is-expanded', isExpanded); measure(); },
        }, t('disc.roadmap.expand'));
        bind(button, 'text', () => t(isExpanded ? 'disc.roadmap.collapse' : 'disc.roadmap.expand'));
        const card = h('li', {class:`discuss-roadmap-step is-${n.status}`},
          h('div', {class:'chips'}, (n.date ? chip(n.date) : locChip('disc.roadmap.undated',null,'muted')), chip(n.key), chip(n.status, ROADMAP_TONE[n.status] || 'muted'), n.decision ? chip(n.decision, 'warn') : null),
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
      bind(h('span',null,e.kind==='reply'&&e.author==='user'?t('disc.thread.yourReply'):threadLabel(e.kind)),'text',()=>e.kind==='reply'&&e.author==='user'?t('disc.thread.yourReply'):threadLabel(e.kind)),
      e.at?` · ${String(e.at).slice(0,10)}`:'',
      e.model?` · ${e.model}`:'',
      e.handled?locSpan('disc.thread.handled'):null,
    ),
    e.reason?h('p',{class:'small muted'},locSpan('disc.thread.reopenedBecause'),mdInline(e.reopenReasonHtml,e.reason)):null,
    mdBlock(e.bodyHtml,e.body),
  )));
}
// "Latest from the agent": the newest brief of the topic, what it published, and what
// needs the user now. Items waiting for the agent are shown as the agent's, never counted
// as the user's work. Older briefs are folded. An older server sends no `briefs`.
// `counts: false` leaves out the "needs you" and "waiting" lines (the topic page: the
// user's queue is the methodology page's).
// `clamp`: the latest brief shows its first few blocks, with a button for the rest.
export function briefPanel(d,{url,docHref,counts=true,clamp=false}){
  if(!Array.isArray(d.briefs))return null;
  const [latest,...older]=d.briefs;
  const needs=d.needs_you||{decisions:[],toConfirm:0,questions:0,count:0};
  const waiting=d.waiting_for_agent||{decisions:[],items:0};
  const body=b=>mdBlock(b.html,b.body,'discuss-brief-body');
  const docs=b=>(b.documents||[]).length
    ?h('p',{class:'discuss-brief-docs small'},locSpan('disc.brief.newDocuments'),b.documents.map((doc,i)=>[i?', ':null,h('a',{href:docHref(doc.docId)},`${doc.label} `,mdInline(doc.titleHtml,doc.title))]))
    :null;
  const needsLine=h('p',{class:'discuss-brief-needs small','data-needs-you':String(needs.count)},
    bindText(h('strong',null),'disc.brief.needsYou',{count:needs.count}),
    needs.count
      ?[
          needs.decisions.map((id,i)=>[i?', ':null,h('a',{href:`#${id}`,onclick:e=>{e.preventDefault?.();document.getElementById?.(id)?.scrollIntoView?.();}},id)]),
          needs.decisions.length&&(needs.toConfirm||needs.questions)?'; ':null,
          needs.toConfirm?locSpan('disc.brief.toConfirm',{count:needs.toConfirm}):null,
          needs.toConfirm&&needs.questions?'; ':null,
          needs.questions?locSpan('disc.brief.agentQuestions',{count:needs.questions}):null,
        ]
      :locSpan('disc.brief.nothing'),
  );
  const waitingCount=(waiting.decisions||[]).length+(waiting.items||0);
  const waitingLine=waitingCount
    ?bindText(h('p',{class:'discuss-brief-waiting small muted','data-waiting':String(waitingCount)}),()=>t('disc.brief.waiting',{items:[(waiting.decisions||[]).join(', '),waiting.items?t('disc.brief.feedbackItems',{count:waiting.items}):''].filter(Boolean).join('; ')}))
    :null;
  // The body is cut at a block boundary: the first blocks show, the rest wait in a `hidden`
  // container (out of view and out of the tab order) behind a disclosure button.
  const KEEP=3;
  const clamped=el=>{
    const blocks=[...(el.children||[])];
    if(blocks.length<=KEEP)return el;
    const rest=h('div',{class:'discuss-brief-rest'});
    rest.setAttribute('id',`brief-rest-${latest.id}`);
    rest.setAttribute('hidden','');
    rest.append(...blocks.slice(KEEP));
    el.append(rest);
    const more=h('button',{type:'button',class:'btn small ghost discuss-brief-more','aria-expanded':'false','aria-controls':`brief-rest-${latest.id}`,onclick:()=>{
      const open=more.getAttribute('aria-expanded')!=='true';
      more.setAttribute('aria-expanded',open?'true':'false');
      if(open)rest.removeAttribute('hidden');else rest.setAttribute('hidden','');
      more.textContent=t(open?'disc.brief.showLess':'disc.brief.showAll');
    }},t('disc.brief.showAll'));
    bind(more,'text',()=>t(more.getAttribute('aria-expanded')==='true'?'disc.brief.showLess':'disc.brief.showAll'));
    return h('div',{class:'discuss-brief-main'},el,more);
  };
  const olderFold=older.length
    ?h('details',{class:'discuss-brief-older'},bindText(h('summary',null),'disc.brief.earlier',{count:older.length}),
        older.map(b=>h('article',{class:'discuss-brief is-older','data-brief':b.id},
          h('p',{class:'small muted'},`${b.id} · ${String(b.at||'').slice(0,16).replace('T',' ')}${b.model?` · ${b.model}`:''}`,b.round?[' · ',locSpan('disc.brief.round',{round:b.round})]:null),
          body(b),docs(b))))
    :null;
  return panel(
    latest?locSpan('disc.brief.latestAt',{date:String(latest.at||'').slice(0,10)}):locSpan('disc.brief.latest'),
    h('div',{class:'discuss-brief-wrap'},
      latest
        ?h('article',{class:'discuss-brief','data-brief':latest.id},
            h('p',{class:'small muted'},`${latest.id} · ${String(latest.at||'').slice(0,16).replace('T',' ')}${latest.model?` · ${latest.model}`:''}`,latest.round?[' · ',locSpan('disc.brief.round',{round:latest.round})]:null),
            clamp?clamped(body(latest)):body(latest),docs(latest))
        :bindText(h('p',{class:'muted small'}),'disc.brief.none'),
      counts?needsLine:null,counts?waitingLine:null,olderFold,
    ),
    {count:counts?needs.count:undefined,tone:counts&&needs.count?'warn':undefined,className:'discuss-brief-panel'},
  );
}
// A document's number as the topic counts it (01, 02, 03.1).
const docNo=doc=>`${String(doc.seq ?? '').padStart(2,'0')}${doc.sub_seq?`.${doc.sub_seq}`:''}`;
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
  const text=h('textarea');
  bind(text,'aria-label',()=>t('disc.decision.answerAria',{id:dq.id})); bind(text,'placeholder',()=>t('disc.decision.placeholder'));
  const answer=option=>act(`topics/${enc(topic)}/decisions/${enc(dq.id)}/answer`,{option,text:text.value,expectedVersion:dq.version},t('disc.decision.answeredToast',{id:dq.id}));
  const askBack=()=>act(`topics/${enc(topic)}/decisions/${enc(dq.id)}/ask-back`,{text:text.value,expectedVersion:dq.version},t('disc.decision.askBackToast',{id:dq.id}));
  const waitingForAgent=dq.turn==='waiting-for-agent';
  const answered=dq.status==='answered'&&dq.answer;
  return h('article',{class:`annotation-card discuss-decision${waitingForAgent?' is-waiting':''}${answered?' is-answered':''}`,id,'data-decision':dq.id,'data-turn':dq.turn||''},
    h('div',{class:'chips'},chip(dq.id,answered?'ok':waitingForAgent?'info':'warn'),answered?locChip('disc.decision.answered',null,'ok'):turnChip(dq.turn),dq.carried?locChip('disc.decision.carriedFromRound',{round:dq.round},'warn'):null,dq.topic?null:locChip('disc.common.projectWide',null,'info'),dq.link?chip(dq.link):null),
    note?h('p',{class:'discuss-decision-note small muted',role:'note'},note):null,
    dq.summary?h('p',{class:'discuss-decision-summary'},h('strong',null,mdInline(dq.summaryHtml,dq.summary))):null,
    mdBlock(dq.questionHtml,dq.question,'discuss-decision-question'),
    threadView(dq),
    answered
      ?h('p',{class:'discuss-decision-answer'},h('strong',null,'→ ',['option','text'].filter(key=>dq.answer[key]).map((key,i)=>[i?' — ':null,mdInline(dq.answer[key+'Html'],dq.answer[key])])),' ',reviewChip(dq.answer.review))
      :[
          h('div',{class:'discuss-decision-options'},
            (dq.options||[]).map(o=>h('button',{type:'button',class:`btn small${o.recommended?' primary':''}`,'data-option':o.label,onclick:()=>answer(o.label)},
              h('strong',null,mdInline(o.labelHtml,o.label),o.recommended?locSpan('disc.decision.recommended'):null),
              h('span',{class:'muted small'},' — ',mdInline(o.descriptionHtml,o.description)),
            )),
          ),
          h('div',{class:'discuss-decision-free'},text,
            bindText(h('button',{type:'button',class:'btn small',onclick:()=>answer(null)}),'disc.decision.textOnly'),
            bind(bindText(h('button',{type:'button',class:'btn small ghost discuss-ask-back',onclick:askBack},t('disc.decision.askBack')),'disc.decision.askBack'),'title',()=>t('disc.decision.askBackTitle')),
          ),
        ],
  );
}
// What replaced an archived old-model record, in one line: the records that supersede it,
// the agreements and terms resting on it, or "无接替".
export function successorLine(project,s){
  const ids=[...(s?.supersedes||[]),...(s?.agreements||[]),...(s?.terms||[])].map(x=>x.id);
  return h('span',{class:'discuss-successors small','data-successors':ids.join(' ')},ids.length?[locSpan('disc.successor.prefix'),ids.map((x,i)=>[i?'、':null,idLink(project,x)])]:locSpan('disc.successor.none'));
}
// An archived old-model decision question: read-only, with its answer when it had one,
// its record and what replaced it. It offers no button.
function archivedDecisionCard(dq,{id,note,project}){
  const answered=dq.status==='answered'&&dq.answer;
  return h('article',{class:'annotation-card discuss-decision is-archived',id,'data-decision':dq.id,'data-archived':''},
    h('div',{class:'chips'},chip(dq.id,'muted'),locChip('disc.decision.archivedChip',null,'muted'),chip(dq.status,'muted'),dq.link?chip(dq.link):null),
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
  const level=t=>t.level==='project'?locChip('disc.common.projectWide',null,'info'):locChip('disc.glossary.thisTopic',null,'muted');
  // What a term's card showed, sent with every act on it (stale: PAGE_STALE).
  const shown=t=>({version:t.version,status:t.status,term:t.term,definition:t.definition});
  const LC=(key,params,tone)=>{const c=chip(tr(key,params),tone);bind(c,'text',()=>tr(key,params));return c;};
  const BT=(el,key,params)=>{bind(el,'text',()=>tr(key,params));return el;};
  const locSpanG=(key,params)=>{const el=h('span',null,tr(key,params));bind(el,'text',()=>tr(key,params));return el;};
  const proposedCard=t=>{
    const term=h('input',{type:'text',value:t.term});
    bind(term,'aria-label',()=>L('disc.glossary.termAria',{id:t.id}));
    const definition=h('textarea',null,t.definition);
    bind(definition,'aria-label',()=>L('disc.glossary.definitionAria',{id:t.id}));
    const aliasesText=(t.aliases||[]).join(', ');
    const aliases=h('input',{type:'text',value:aliasesText});
    bind(aliases,'aria-label',()=>L('disc.glossary.replacesAria',{id:t.id})); bind(aliases,'placeholder',()=>L('disc.glossary.aliasesPlaceholder'));
    return h('article',{class:'annotation-card discuss-term is-proposed','data-term':t.id},
      h('div',{class:'chips'},chip(t.id,'warn'),level(t),LC('disc.glossary.proposedChip',null,'warn'),t.proposedBy?BT(chip(L('disc.glossary.by',{by:t.proposedBy})),'disc.glossary.by',{by:t.proposedBy}):null,t.refines?BT(chip(L('disc.glossary.refines',{id:t.refines}),'info'),'disc.glossary.refines',{id:t.refines}):null),
      h('p',{class:'discuss-term-line'},h('strong',null,mdInline(t.termHtml,t.term)),' — ',mdInline(t.definitionHtml,t.definition)),
      (t.aliases||[]).length?h('p',{class:'small muted'},locSpanG('disc.glossary.replaces'),t.aliases.join(', ')):null,
      h('div',{class:'discuss-confirm-actions'},
        BT(h('button',{type:'button',class:'btn small primary','data-glossary':'agree',onclick:()=>act(`glossary/${enc(t.id)}/agree`,{shown:shown(t)},L('disc.glossary.agreeToast',{term:t.term}))},L('disc.glossary.agree')),'disc.glossary.agree'),
        BT(h('button',{type:'button',class:'btn small ghost','data-glossary':'reject',onclick:()=>act(`glossary/${enc(t.id)}/reject`,{shown:shown(t)},L('disc.glossary.rejectToast',{term:t.term}))},L('disc.glossary.reject')),'disc.glossary.reject'),
      ),
      h('details',{class:'discuss-correct-fold'},BT(h('summary',null),'disc.glossary.editAgreeSummary'),
        h('div',{class:'discuss-term-edit'},term,definition,aliases,
          BT(h('button',{type:'button',class:'btn small','data-glossary':'edit-agree',onclick:()=>{
            // Only the fields the user changed are sent; nothing changed is a plain agree (ruling 83).
            const body={shown:shown(t)};
            // Each field is compared as typed with the text it was prefilled with.
            if(plainText(fieldValue(term))!==plainText(t.term))body.term=fieldValue(term);
            if(plainText(fieldValue(definition))!==plainText(t.definition))body.definition=fieldValue(definition);
            // The list is what the server applies; the text as typed is what is stored as the user's own.
            if(fieldValue(aliases)!==aliasesText){body.aliases=splitAliases(fieldValue(aliases));body.aliasesText=fieldValue(aliases);}
            const edited=Object.keys(body).length>1;
            return act(`glossary/${enc(t.id)}/agree`,body,edited?L('disc.glossary.editAgreeToast',{term:body.term??t.term}):L('disc.glossary.agreeToast',{term:t.term}));
          }},''),'disc.glossary.saveAndAgree'),
        ),
      ),
    );
  };
  const agreedTable=agreed.length
    ?h('details',{class:'discuss-glossary-agreed'},
        BT(h('summary',null),'disc.glossary.agreedSummary',{count:agreed.length}),
        table([BT(h('span',null),'disc.glossary.colTerm'),BT(h('span',null),'disc.glossary.colDefinition'),BT(h('span',null),'disc.glossary.colReplaces'),BT(h('span',null),'disc.glossary.colLevel'),BT(h('span',null),'disc.glossary.colLevel')].slice(0,4).concat(''),agreed.map(t=>[
          h('strong',{'data-term':t.id},mdInline(t.termHtml,t.term)),
          mdInline(t.definitionHtml,t.definition),
          (t.aliases||[]).join(', '),
          h('span',{class:'chips'},level(t),t.refinedBy?BT(chip(L('disc.glossary.refinedBy',{id:t.refinedBy}),'muted'),'disc.glossary.refinedBy',{id:t.refinedBy}):null,t.refines?BT(chip(L('disc.glossary.refines',{id:t.refines}),'info'),'disc.glossary.refines',{id:t.refines}):null),
          BT(bind(h('button',{type:'button',class:'btn small ghost','data-glossary':'retire',onclick:()=>act(`glossary/${enc(t.id)}/retire`,{shown:shown(t)},L('disc.glossary.retireToast',{term:t.term}))},L('disc.glossary.retire')),'title',()=>L('disc.glossary.retireTitle')),'disc.glossary.retire'),
        ]),{className:'discuss-glossary-table'}),
      )
    :null;
  return panel(locSpanG('disc.glossary.title'),
    h('div',{class:'discuss-glossary'},
      proposed.length?h('div',{class:'discuss-glossary-proposed'},proposed.map(proposedCard)):null,
      agreedTable,
      !proposed.length&&!agreed.length?emptyState(locSpanG('disc.glossary.empty')):null,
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
    locSpan('disc.decision.replacedBy',{id:dq.id}),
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
  if(!rec.anchor)return t('disc.placement.noSection');
  return rec.found?t('disc.placement.beforeFirst',{anchor:rec.anchor}):t('disc.placement.notFound',{anchor:rec.anchor});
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

// The methodology document page as an AnnotatableDocPage leaf: the shared
// base owns the load lifecycle, the single prose mount, the outline and
// scroll-spy and the annotator attach (batches/decide as the payload's
// capabilities say); this leaf keeps the disc.* version labels, the
// decision/record cards placed at their sections, the banners and the
// ?rec/sectionTarget/?dq landing.
export class MethodologyDocPage extends AnnotatableDocPage {
  static outlineStoreKey = 'discuss.doc.outlineHidden';
  // Draggable outline/main/annotations columns, shared across documents.
  static resizableReaderStoreKey = 'methodology.readerWidths';
  constructor(ctx, opts = {}) {
    super(ctx, opts);
    this._flash = flashBox();
    this._first = true;
    this._focus = null;
    this._decisionCards = new Map();
    this._recordSlots = new Map();
    this._headings = [];
    this._recordAct = actor(ctx, `/projects/${enc(ctx.project)}/methodology`, () => this.reload(), this._flash);
  }
  pageClass() { return 'discussion-page'; }
  proseClass() { return 'discussion-document panel'; }
  hereHref(env) {
    const archived = env.versionSeq < env.current_version_seq;
    return this.hrefForVersion(archived ? env.versionSeq : 'current', env);
  }
  hrefForVersion(seq, env) {
    const query = new URLSearchParams();
    if (seq !== 'current') query.set('v', seq);
    for (const name of ['parent', 'pv', 'slot']) {
      const value = this.ctx.params.get(name);
      if (value) query.set(name, value);
    }
    return discussionHref(this.ctx.project, 'discuss-doc', env.doc_id, query.size ? `?${query}` : '');
  }
  versionLabel(v, env) {
    const seq = v.version_seq;
    return v.source === 'external_edit'
      ? t('disc.doc.versionExternal', {seq, count: v.annotation_count || 0})
      : (seq === env.current_version_seq ? t('disc.doc.versionCurrent', {seq}) : t('disc.doc.versionHistorical', {seq})) + (v.annotation_count ? t('disc.doc.versionAnnotations', {count: v.annotation_count}) : '');
  }
  async fetch(cacheMode) {
    const query = {};
    if (this.ctx.params.get('v')) query.version = this.ctx.params.get('v');
    if (this.ctx.params.get('section')) query.section = this.ctx.params.get('section');
    const res = await this.ctx.api(`/projects/${enc(this.ctx.project)}/discussions/docs/${enc(this.ctx.arg)}`, query, {cacheMode});
    return res?.data ?? res;
  }
  mount(env, content, token) { if (typeof MutationObserver !== 'function') return; super.mount(env, content, token); }
  header(d) {
    const baseHref = discussionHref(this.ctx.project);
    return h('section', {class: 'panel discuss-document-header'},
      pageHead({
        crumbs: [{label: t('disc.crumb.methodology'), href: baseHref}, {label: d.round_id, href: discussionHref(this.ctx.project, 'discuss', d.round_id)}, {label: d.title}],
        title: d.title,
        chips: [locChip({summary: 'disc.doc.kindSummary', report: 'disc.doc.kindReport', note: 'disc.doc.kindNote'}[d.doc_kind] || '', null, 'muted') || chip(d.doc_kind), chip(`v${d.versionSeq}`, 'info'), supplementAliasChip(resolveSupplementSource(d, this.ctx.params))],
      }),
      h('div', {class: 'discuss-document-toolbar'},
        h('span', {class: 'meta-line'}, provenance(d)),
        h('div', {class: 'discuss-doc-toolbar-right'},
          bindText(h('a', {class: 'btn small', href: discussionHref(this.ctx.project, 'discuss', d.round_id)}), 'disc.doc.backToTopic'),
        ),
      ),
    );
  }
  placeCards(d, content) {
    const decisionError = h('p', {class: 'discuss-inline-error', role: 'alert'});
    this._decisionError = decisionError;
    const write = this.makeWrite();
    const decisionAct = async (path, body, okMsg) => {
      try {
        decisionError.textContent = '';
        await write(path, body);
        if (okMsg) notify(okMsg);
        await this.reload();
      } catch (e) {
        const formatted = formatError({code: e.code, message: e.message || String(e), remediation: e.remediation, ui: e.ui, details: e.details});
        const text = formatted.message || e.message || String(e);
        decisionError.textContent = formatted.remediation ? `${text} ${formatted.remediation}` : text;
        notify(text, {tone: 'bad'});
      }
    };
    const methodologyAct = (path, body, done) => { this._focus = path.split('/')[1] || null; return this._recordAct(path, body, done); };
    const headings = content.querySelectorAll ? [...content.querySelectorAll('h1,h2,h3,h4,h5,h6')] : [];
    this._headings = headings;
    const decisionCards = new Map(), recordSlots = new Map(), items = [];
    const records = Array.isArray(d.records) ? d.records : [];
    const shown = new Set(records.map(r => r.id));
    const jump = id => { const el = document.getElementById?.(id); if (!el) return false; el.scrollIntoView?.({behavior: 'smooth', block: 'center'}); return true; };
    for (const dq of Array.isArray(d.decisions) ? d.decisions : []) {
      const successor = dq.archived ? (dq.successors?.supersedes || []).map(x => x.id).find(id => shown.has(id)) : null;
      const heading = headingAt(headings, dq.sectionIndex);
      const placed = heading && typeof heading.after === 'function';
      const note = placed ? null : (dq.linkSection ? t('disc.doc.decisionNotFound', {section: dq.linkSection}) : t('disc.doc.decisionNoSection'));
      const card = successor ? replacedLine(this.ctx.project, dq, successor, {scrollTo: jump}) : decisionCard(dq, {act: decisionAct, topic: d.round_id, note, project: this.ctx.project});
      decisionCards.set(dq.id, card);
      items.push({index: dq.sectionIndex, slot: h('div', {class: 'discuss-doc-decision', 'data-annotate-skip': '', 'data-decision-slot': dq.id}, card)});
    }
    for (const rec of records) {
      const note = placementNote(rec);
      const card = recordCard(this.ctx.project, rec, methodologyAct);
      const slot = h('div', {class: 'discuss-doc-decision discuss-doc-record', 'data-annotate-skip': '', 'data-decision-slot': rec.id},
        note ? bindText(h('p', {class: 'discuss-decision-note small muted', role: 'note'}), () => placementNote(rec)) : null, card);
      recordSlots.set(rec.id, slot);
      items.push({index: note ? null : rec.index, slot});
    }
    this._decisionCards = decisionCards;
    this._recordSlots = recordSlots;
    const placed = placeCards(headings, items);
    // The shared flash / aria-live node stays in the VISIBLE old tree
    // while this reload is staged detached; beforeAnchorRestore (inside
    // the swap, before the anchor restore) moves it into the swapped-in
    // section so announcements are never lost mid-wait.
    const section = bind(h('section', {class: 'discuss-doc-decisions-top'}, decisionError, placed), 'aria-label', () => t('disc.doc.decisionsAria'));
    this._flashSlot = section;
    return placed.length || decisionCards.size || records.length ? section : null;
  }
  // Left Contents gains a Supporting documents section when this
  // document parents supplements; clicking one remembers the reading
  // position so the way back restores it (see afterMount).
  _rememberSupplementPosition(env, content) {
    try { rememberReturnPosition(supplementSessionStorage(), `${this.ctx.project}/${env.doc_id}`, env.versionSeq, captureScrollAnchor(this._content || content)); } catch { /* shim */ }
  }
  outlineExtra(env, content) {
    const supplements = supplementsOf(env);
    if (!supplements.length) return null;
    return supplementContentsSection(this.ctx.project, env, supplements, {onNavigate: () => this._rememberSupplementPosition(env, content)});
  }
  extraPanels(d, {content}) {
    const out = [];
    const sourceBanner = supplementSourceBanner(this.ctx.project, resolveSupplementSource(d, this.ctx.params));
    if (sourceBanner) out.push(sourceBanner);
    const ownSupplements = supplementsOf(d);
    const hasOutline = Boolean(content?.querySelectorAll?.('h2,h3')?.length);
    if (ownSupplements.length && !hasOutline) out.push(panel(locSpan('disc.supplements.title'), supplementList(this.ctx.project, d, ownSupplements, {onNavigate: () => this._rememberSupplementPosition(d, content)}), {className: 'discuss-supplements-panel'}));
    const archived = d.versionSeq < d.current_version_seq;
    if (archived) out.push(h('aside', {class: 'discussion-banner discussion-archived'},
      bindText(h('span', null), 'disc.doc.archivedBanner', {version: d.versionSeq}),
      bindText(h('a', {class: 'btn small', href: this.hrefForVersion('current', d)}), 'disc.doc.backToLatest', {version: d.current_version_seq})));
    const prev = d.previousVersionBanner;
    const toggleDiffOf = this._toggleDiff;
    if (!archived && prev?.openCount > 0) out.push(h('aside', {class: 'discussion-banner'},
      bindText(h('a', {href: this.hrefForVersion(prev.versionSeq, d)}), () => t('disc.doc.prevBanner', {version: prev.versionSeq, count: prev.openCount})),
      // Bind THIS tree's toggle at build time: during a staged reload
      // this._toggleDiff is repointed at the detached staged slot, so a
      // click on the live button must not look it up dynamically (it
      // would open the compare into the invisible detached tree). The
      // swap carries an open compare over via _pendingDiffOpen.
      bindText(h('button', {type: 'button', class: 'btn small', onclick: () => toggleDiffOf?.()}), 'disc.doc.prevDiffButton', {from: prev.versionSeq, to: d.versionSeq})));
    if ((d.annotationIndex || []).length) out.push(panel(locSpan('disc.doc.annotationIndex'),
      bind(h('nav', null, h('ul', null, d.annotationIndex.map(a => h('li', null, h('a', {href: '#', onclick: e => { e.preventDefault(); const hs = [...content.querySelectorAll('h1,h2,h3,h4,h5,h6')]; hs.find(x => x.textContent === a.section.at(-1))?.scrollIntoView(); }}, `${a.annotation_id} \u2192 ${a.section.join(' / ')}`))))), 'aria-label', () => t('disc.doc.annotationIndex')),
      {className: 'discussion-annotation-index'}));
    return out;
  }
  // Runs inside the swap, before the scroll anchor is restored, so the
  // flash node's height is already part of the layout being restored to.
  beforeAnchorRestore() {
    const flashNode = this._flash?.node;
    if (flashNode && !this.node.contains?.(flashNode)) {
      const slot = this._flashSlot && this.node.contains?.(this._flashSlot) ? this._flashSlot : null;
      if (slot) slot.insertBefore ? slot.insertBefore(flashNode, slot.firstChild) : slot.append(flashNode);
      else if (this.node.insertBefore) this.node.insertBefore(flashNode, this.node.firstChild);
      else this.node.append(flashNode);
    }
  }
  afterMount(d, content) {
    super.afterMount(d, content);
    this.beforeAnchorRestore();
    // Legacy class names the shared reader's CSS and older surfaces use.
    const addCls = (el, cls) => { if (!el) return; const cur = el.getAttribute?.('class') || ''; if (!cur.split(/\s+/).includes(cls)) el.setAttribute('class', `${cur} ${cls}`.trim()); };
    for (const el of this.node.querySelectorAll?.('.outline-side') || []) addCls(el, 'discuss-outline-side');
    for (const el of this.node.querySelectorAll?.('.outline-fold') || []) addCls(el, 'discuss-outline-fold');
    addCls(this._diffSlot, 'discussion-diff-slot');
    const firstMount = this._first;
    const rec = this.ctx.params.get('rec'), at = d.sectionTarget;
    const land = (this._focus && this._recordSlots.get(this._focus))
      || (this._first && rec && this._recordSlots.get(rec))
      || (this._first && Number.isInteger(at?.index) ? headingAt(this._headings, at.index) : null);
    this._focus = null;
    this._first = false;
    // Landing scrolls wait for BOTH the prose math pass (capped) and
    // the target to be CONNECTED: on a first load the router has not
    // attached this page yet when the math settles, and scrolling a
    // detached heading is a no-op that leaves the reader at the top.
    // Never scroll a detached node (rAF loop, capped at 3s).
    const waitConnected = async (el) => {
      const deadline = Date.now() + 3000;
      while (!this.destroyed && !el.isConnected && Date.now() < deadline) {
        await new Promise(r => (typeof requestAnimationFrame === 'function' ? requestAnimationFrame(r) : setTimeout(r, 16)));
      }
      return !this.destroyed && el.isConnected;
    };
    const landWhenReady = (el, options) => {
      const go = async () => { if (await waitConnected(el)) el.scrollIntoView?.(options); };
      if (content?._mathReady?.then) Promise.race([content._mathReady, new Promise(r => setTimeout(r, 3000))]).then(go, go);
      else go();
    };
    // Armed reload restore (ctx.scrollRestore) owns scroll positioning:
    // rec/section/dq state still applies (highlight below), but the
    // competing land/dq scroll jumps are suppressed while it is active.
    // First mount only: the restore is consumed at mount, and later
    // in-place reloads must land on ?rec=/?dq= normally again.
    const scrollRestoreActive = Boolean(this.ctx?.scrollRestore) && firstMount;
    if (land && !scrollRestoreActive) landWhenReady(land);
    const dqParam = this.ctx.params.get('dq'), target = dqParam && this._decisionCards.get(dqParam);
    if (target) { setClass(target, 'is-highlighted', true); if (!scrollRestoreActive) landWhenReady(target, {behavior: 'smooth', block: 'center'}); }
    // Returning from a supplement (its back link lands on the parent
    // version the reader left): restore the remembered reading
    // position once, unless a rec/dq/section landing already claimed
    // this load. Only the first mount of a fresh page consumes it.
    for (const link of content.querySelectorAll('.supplement')) {
      link.addEventListener('click', event => {
        if (!event.defaultPrevented && !event.ctrlKey && !event.metaKey && !event.shiftKey) {
          this._rememberSupplementPosition(d, content);
        }
      });
    }
    if (firstMount) {
      const anchor = takeReturnPosition(supplementSessionStorage(), `${this.ctx.project}/${d.doc_id}`, d.versionSeq);
      const explicit = ['ann', 'diff', 'section', 'rec', 'dq'].some(key => this.ctx.params.get(key)) || Boolean(this.ctx?.scrollRestore);
      if (anchor && !explicit && !land && !target) {
        const restore = async () => { if (await waitConnected(content)) restoreScrollAnchor(anchor, content); };
        if (content?._mathReady?.then) Promise.race([content._mathReady, new Promise(r => setTimeout(r, 3000))]).then(restore, restore);
        else restore();
      }
    }
  }
  annotatorHrefFor(ref, env) { return topicDocHref(this, ref, env); }
}

// ---- "Raised here": the records this topic's discussion produced, as a ledger. One group
// per kind, each row a status light, the id (a link), what it says and its status chip. A row
// that waits for the user (a proposed Ruling text, an open decision) or a realized risk carries
// an edge (`data-attention`). An older server sends no `raised`: then there is no panel.
const RAISED_KINDS=[['rulings','disc.raised.rulingsTitle'],['decisions','disc.raised.decisionsTitle'],['questions','disc.raised.questionsTitle'],['risks','disc.raised.risksTitle'],['findings','disc.raised.findingsTitle']];
const RAISED_ACTIONS={create:'disc.raised.actionCreate',amend:'disc.raised.actionAmend',retire:'disc.raised.actionRetire'};
const RAISED_TONES={
  rulings:{proposed:'warn',approved:'ok',rejected:'bad'},
  decisions:{open:'warn',review:'warn',decided:'ok',confirmed:'ok',rejected:'bad'},
  questions:{open:'info',answered:'ok',settled:'ok',resolved:'ok'},
  risks:{realized:'bad',open:'info',active:'info'},
};
const raisedTone=(kind,status)=>(RAISED_TONES[kind]||{})[status]||'off';
function raisedRow(kind,{id,idHref,idTitle,sub,status,chipTone,title,tag,excerpt,outcome,notes=[]}){
  const tone=kind==='findings'?'ok':raisedTone(kind,status);
  const attention=kind==='rulings'&&status==='proposed'||kind==='decisions'&&tone==='warn'?'true':kind==='risks'&&status==='realized'?'bad':null;
  const idLink=h('a',{class:'num raised-id',href:idHref},id);
  if(idTitle)bind(idLink,'title',()=>L(idTitle));
  return h('li',{class:'raised-row','data-raised':id,'data-attention':attention},
    led(tone),
    h('div',{class:'raised-id-col'},idLink,sub?h('span',{class:'raised-subid'},sub):null),
    h('div',{class:'raised-body'},
      h('div',{class:'raised-title-line'},tag||null,h('span',{class:'raised-title'},mathNodes(title||''))),
      excerpt?h('div',{class:'raised-excerpt'},mathNodes(excerpt)):null,
      outcome||null,
      notes.filter(Boolean),
    ),
    h('div',{class:'raised-status-col'},chip(status,chipTone||(tone==='off'?'muted':tone))),
  );
}
export function raisedPanel(raised,project){
  if(!raised)return null;
  const recordHref=id=>route.methodologyRecord(project,id);
  const groups={
    rulings:(raised.rulingTexts||[]).map(rt=>raisedRow('rulings',{
      id:rt.ruling,idHref:`${route.methodology(project)}?anchor=${enc(rt.ruling)}`,idTitle:'disc.raised.rulingLinkTitle',sub:rt.label||'',status:rt.status,
      title:rt.title,tag:RAISED_ACTIONS[rt.action]?h('span',{class:'raised-action-tag'},locSpan(RAISED_ACTIONS[rt.action])):rt.action?h('span',{class:'raised-action-tag'},rt.action):null,
      excerpt:rt.body,notes:[rt.mergedInto?bindText(h('div',{class:'raised-meta-note'}),'disc.raised.mergedInto',{id:rt.mergedInto}):null],
    })),
    decisions:(raised.decisions||[]).map(x=>raisedRow('decisions',{
      id:x.id,idHref:recordHref(x.id),status:x.status,title:x.title,
      outcome:x.chosen?h('div',{class:'raised-outcome'},h('span',{class:'raised-outcome-arrow','aria-hidden':'true'},'→'),mathNodes(x.chosen.label)):null,
    })),
    questions:(raised.questions||[]).map(x=>raisedRow('questions',{id:x.id,idHref:recordHref(x.id),status:x.status,title:x.text})),
    risks:(raised.risks||[]).map(x=>raisedRow('risks',{
      id:x.id,idHref:recordHref(x.id),status:x.status,title:x.statement,
      notes:[x.fallback?h('div',{class:'raised-meta-note'},locSpan('disc.raised.fallback'),mathNodes(x.fallback)):null],
    })),
    findings:(raised.findings||[]).map(x=>raisedRow('findings',{
      id:x.id,idHref:recordHref(x.id),status:x.grade,chipTone:'muted',title:x.statement,
      notes:[x.noConsequence?bindText(h('div',{class:'raised-meta-note'}),'disc.raised.noConsequence',{text:x.noConsequence}):null],
    })),
  };
  const present=RAISED_KINDS.filter(([kind])=>groups[kind].length);
  const total=present.reduce((n,[kind])=>n+groups[kind].length,0);
  const swatch=kind=>h('i',{class:'raised-swatch','aria-hidden':'true'});
  return panel(locSpan('disc.raised.title'),
    total
      ? h('div',{class:'discuss-raised'},
          h('div',{class:'raised-summary-strip'},present.map(([kind,title])=>h('span',{class:'raised-summary-item','data-kind':kind},swatch(kind),locSpan(title),h('b',{class:'num'},String(groups[kind].length))))),
          present.map(([kind,title])=>h('details',{class:'raised-group','data-kind':kind,open:true},
            h('summary',{class:'raised-group-head'},h('span',{class:'raised-group-chev','aria-hidden':'true'},'▸'),swatch(kind),h('h3',{class:'raised-group-title'},locSpan(title)),h('span',{class:'raised-group-count num'},String(groups[kind].length))),
            h('ul',{class:'raised-list'},groups[kind]),
          )),
        )
      : emptyBox(locSpan('disc.raised.empty')),
    {count:total,className:'discuss-raised-panel'},
  );
}

export async function discussionsPage(ctx) {
  const base=`/projects/${enc(ctx.project)}/discussions`, node=h('div',{class:'discussion-page'}), url=(kind,id,q='')=>discussionHref(ctx.project,kind,id,q);
  const crumbLabel=()=>t('disc.crumb.methodology');
  const crumbs=[{label:crumbLabel(),href:url()}];
  const docLink=doc=>h('a',{href:documentHref(ctx.project,doc)},mdInline(doc.titleHtml,doc.title));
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
      const error=new Error(result?.error?.message||(result===null?t('disc.error.serverWithoutJson',{status:response.status}):t('disc.error.writeFailed')));
      error.code=result?.error?.code||null;
      error.ui=result?.error?.ui||null;
      error.remediation=result?.error?.remediation||'';
      error.details=result?.error?.details||{};
      error.status=response.status;
      throw error;
    }
    // A real write (annotation drafts included) invalidates the project's cached
    // data when the shell offers it; a dry run changes nothing, so it never does.
    if(body?.dryRun!==true) await invalidateProject(ctx);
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
    // The section index's scroll-spy; a rebuild or leaving the page lets go of it.
    let spy = null;
    // Set when the router replaces this view: a render still in flight (an act's refresh)
    // then neither rebuilds the detached page nor moves the next page's scroll.
    let disposed = false;

    async function renderTopic(silent = false) {
      if (disposed) return;
      const token = ++renderGen;
      const savedScroll = silent ? (window.scrollY || 0) : 0;
      const d = (await ctx.api(base + '/topics/' + enc(ctx.arg))).data;
      if (disposed || token !== renderGen) return;
      mermaidControl?.destroy?.();
      spy?.disconnect?.();
      clear(node);
      node.setAttribute('class', 'discussion-page cockpit-page topic-page');

      const docs = [...(d.docs || [])].sort((a, b) => (a.seq ?? 0) - (b.seq ?? 0));
      const rounds = d.rounds || [];
      const openRound = rounds.find(r => r.status === 'open');
      const allDecisions = d.decisions || [];

      // The page says what the server said; a stale page (409) is reloaded with the
      // message kept, and nothing is sent again.
      const error = h('div', {class:'discuss-inline-error', role:'alert'},
        flash ? [flash.code ? h('strong', null, `${flash.code}: `) : null, flash.text, flash.remediation ? h('span', {class:'small muted'}, ` ${flash.remediation}`) : null, flash.stale ? locSpan('disc.error.staleSuffix') : null] : null);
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
          const formatted = formatError({code:e.code, message:e.message||String(e), remediation:e.remediation, ui:e.ui, details:e.details});
          const text = formatted.message || e.message || String(e);
          notify(text, {tone:'bad'});
          if (e.status === 409) {
            flash = {code:e.code, text, remediation:formatted.remediation, stale:true};
            await renderTopic(true);
            return;
          }
          error.textContent = '';
          error.append(e.code ? h('strong', null, `${e.code}: `) : '', text, formatted.remediation ? h('span', {class:'small muted'}, ` ${formatted.remediation}`) : null);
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
        const lines = [t('disc.round.closedToast',{round:r.round_no})];
        if (exported?.written) lines.push(t('disc.round.exportWritten',{count:files ?? '?',dir:exported.exportDir || ''}));
        for (const w of warnings) lines.push(`${w.code}: ${w.message || ''}`);
        if (!exported?.written && !warnings.length && exported?.reason) lines.push(t('disc.round.exportNotWritten',{reason:exported.reason}));
        return {tone: warnings.length || (exported && !exported.written) ? 'warn' : 'ok', lines};
      };
      const closeWordsView = w => {
        if (!w) return null;
        return h('div', {class:'discuss-close-words', 'data-words':String(w.wordsId ?? '')},
          bindText(h('p', {class:'small muted'}), w.kind === 'page' ? 'disc.round.closedOnPage' : w.kind === 'choice' ? 'disc.round.closedInTerminal' : 'disc.round.yourWordsOnClose'),
          w.quote ? h('blockquote', {class:'discussion-verbatim'}, mathNodes(w.quote)) : null,
        );
      };
      const closeForm = r => {
        const note = h('input', {type:'text'});
        bind(note,'aria-label',()=>t('disc.round.closeNoteAria')); bind(note,'placeholder',()=>t('disc.round.closeNotePlaceholder'));
        const said = h('textarea');
        bind(said,'aria-label',()=>t('disc.round.saidAria')); bind(said,'placeholder',()=>t('disc.round.saidPlaceholder'));
        const carried = allDecisions.filter(x => x.round === r.round_no && x.status === 'open' && !x.archived);
        const send = () => {
          const body = {round:r.round_no};
          if (fieldValue(note).trim()) body.note = fieldValue(note);
          if (fieldValue(said).trim()) body.words = fieldValue(said);
          return act(`topics/${enc(ctx.arg)}/rounds/close`, body, result => closeNotice(r, result));
        };
        return h('details', {class:'discuss-close-round'},
          bindText(h('summary', {class:'btn small'}),'disc.round.closeSummary'),
          h('div', {class:'discuss-close-round-pop'},
            carried.length ? bindText(h('p', {class:'muted small'}),()=>t('disc.round.stillUndecided',{count:carried.length,ids:carried.map(x => x.id).join(', ')})) : null,
            note, said,
            bindText(h('button', {type:'button', class:'btn primary small', 'data-act':'close-round', onclick:send}),'disc.round.closeButton',{round:r.round_no}),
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
        r.open_note ? h('div', {class:'discuss-round-note'}, locSpan('disc.round.topicLabel'), mdBlock(r.openNoteHtml,r.open_note)) : null,
        r.close_note ? mdBlock(r.closeNoteHtml,r.close_note,'discuss-round-note') : null,
        closeWordsView(r.closeWords),
        // A round names its documents by number; the titles are listed once, in Documents.
        (r.docs || []).length
          ? h('div', {class:'discuss-round-docs'}, (r.docs || []).map(doc => h('a', {class:'discuss-round-doc-item num', href:documentHref(ctx.project,doc), title:doc.title || '', 'data-kind':doc.doc_kind || ''}, docNo(doc))))
          : null,
        r.status === 'closed' && (r.docs || []).some(doc => doc.doc_kind === 'summary')
          ? bindText(bind(h('button', {
              type:'button',
              class:'btn small ghost',
              onclick: () => {
                if (typeof window.confirm === 'function' && !window.confirm(t('disc.round.promoteConfirm',{round:r.round_no}))) return;
                act(`topics/${enc(ctx.arg)}/rounds/${r.round_no}/promote`, {}, t('disc.round.promoteToast',{round:r.round_no}));
              },
            }, t('disc.round.promote')),'title',()=>t('disc.round.promoteTitle')),'disc.round.promote')
          : null,
        r.status === 'open' ? closeForm(r) : null,
      );
      const roundsPanel = panel(locSpan('disc.rounds.title'),
        rounds.length ? h('div', {class:'discuss-timeline'}, rounds.map(roundCard)) : emptyState(locSpan('disc.rounds.empty')),
        {count:rounds.length, className:'discuss-rounds-panel'},
      );

      // ---- Documents, by seq. Who wrote one is a quiet line under its title.
      // A parent's supplements fold under its title (collapsed, with the
      // count); an owned child already listed there hides its own row in
      // this topic only — it stays reachable through the fold.
      const visibleDocs = visibleTopicDocs(docs);
      const docsPanel = panel(locSpan('disc.docs.title'),
        table(['#', locSpan('disc.docs.colKind'), locSpan('disc.docs.colTitle'), locSpan('disc.docs.colVersion'), locSpan('disc.docs.colUpdated'), ''], visibleDocs.map(doc => [
          h('span', {class:'num'}, docNo(doc)),
          chip(doc.doc_kind),
          h('div', {class:'discuss-doc-title'}, docLink(doc), provenance(doc) ? h('span', {class:'discuss-doc-by', title:provenance(doc)}, provenance(doc)) : null, supplementFold(ctx.project, doc, doc.supplements)),
          chip(`v${doc.current_version_seq}`),
          h('span', {class:'date'}, String(doc.updated_at || doc.created_at || '').slice(0, 10) || '—'),
          doc.current_version_seq > 1 ? bindText(h('a', {class:'btn small ghost', href:url('discuss-doc', doc.doc_id, `?v=${doc.current_version_seq}&diff=1`)}),'disc.docs.diff') : null,
        ]), {className:'discuss-docs-table', empty:locSpan('disc.docs.empty')}),
        {count:docs.length, className:'discuss-docs-panel'},
      );

      // ---- The records raised in this topic (6.3). An older server sends no `raised`.
      const raised = d.raised;
      const rid = id => h('a', {class:'num', href:route.methodologyRecord(ctx.project, id)}, id);
      const raisedSection = raisedPanel(raised, ctx.project);

      // Batches published with the options dialog (or waiting for an instruction);
      // batches published before the dialog are history.
      const liveBatches = (d.batches || []).filter(b => b.state !== 'history');
      const batchPanel = liveBatches.length ? panel(locSpan('disc.batches.title'), batchList(liveBatches, ctx.project), {count:liveBatches.length, tone:liveBatches.some(b => b.state === 'uninstructed') ? 'warn' : 'muted', className:'discuss-batches-panel'}) : null;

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
            dq.topic ? null : locChip('disc.common.projectWide', null, 'info'),
            target ? bindText(h('a', {class:'btn small discuss-decision-goto', href:appendQuery(documentHref(ctx.project,target),{dq:dq.id})}),()=>t('disc.decision.goto',{label:sectionLabel(target)})) : null,
          ),
          target
            ? null
            : h('details', {class:'discuss-decision-fold'},
                bindText(h('summary', {class:'small'}),()=>dq.link?t('disc.decision.expandNotSection',{link:dq.link}):t('disc.decision.expandUnlinked')),
                decisionCard(dq, {act, topic:ctx.arg, id:null}),
              ),
        );
      };
      const undecidedPanel = needsDecisions.length || waitingDecisions.length
        ? panel(locSpan('disc.undecided.title'),
            h('div', {class:'discuss-decisions-panel'},
              needsDecisions.map(decisionRow),
              waitingDecisions.length
                ? h('section', {class:'discuss-decisions-waiting'}, bindText(h('h3', null),'disc.undecided.waitingHeading',{count:waitingDecisions.length}), waitingDecisions.map(decisionRow))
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
        h('div', {class:'chips'}, r.category ? chip(r.category) : null, r.level === 'project' ? locChip('disc.common.projectWide', null, 'info') : null, r.archived ? locChip('disc.ruling.archived', null, 'muted') : reviewChip(r.review)),
        mdBlock(r.decidedHtml,r.decided),
        r.basisQuote ? h('blockquote', {class:'discussion-verbatim muted'}, mathNodes(r.basisQuote)) : null,
      );
      const md = d.main_decisions;
      const legacyRulings = md
        ? [...(md.groups || []).map(g => h('details', {class:'discuss-main-group', 'data-main':g.id},
              h('summary', null, h('span', {class:'date'}, g.date), ' ', h('strong', {class:'discuss-main-statement'}, mdInline(g.statementHtml,g.statement)), ' ', locChip(g.statementBy === 'user' ? 'disc.ruling.yourWords' : 'disc.ruling.agentSummary', null, g.statementBy === 'user' ? 'ok' : 'muted')),
              h('div', {class:'discuss-rulings-list'}, (g.members || []).map(legacyRuling)),
            )),
            (md.ungrouped || []).length ? h('details', {class:'discuss-main-group discuss-main-ungrouped'}, bindText(h('summary', null),'disc.ruling.ungrouped',{count:md.ungrouped.length}), h('div', {class:'discuss-rulings-list'}, md.ungrouped.map(legacyRuling))) : null]
        : (d.rulings || []).map(legacyRuling);
      const legacyCount = md ? (md.groups || []).length + (md.ungrouped || []).length : (d.rulings || []).length;
      const archivedDQs = archivedDecisions.length
        ? panel(locSpan('disc.legacy.archivedDecisions'), h('ul', {class:'discuss-legacy-dqs'}, archivedDecisions.map(x => h('li', {'data-decision':x.id, 'data-archived':''},
            idLink(ctx.project, x.archiveId || x.id), ' ', h('span', {class:'discuss-decision-line'}, decisionLine(x)), ' ', chip(x.status, 'muted'),
            x.status === 'answered' && x.answer ? h('span', {class:'small muted'}, ' → ', [x.answer.option, x.answer.text].filter(Boolean).map((v, i) => [i ? ' — ' : null, mathNodes(String(v).length > 120 ? `${String(v).slice(0, 119)}…` : String(v))])) : null,
            ' · ', successorLine(ctx.project, x.successors),
          ))), {count:archivedDecisions.length, className:'discuss-legacy-dqs-panel'})
        : null;

      const results = h('div', {class:'discuss-find-results', 'aria-live':'polite'});
      const search = h('input', {type:'search'});
      bind(search,'aria-label',()=>t('disc.find.searchAria')); bind(search,'placeholder',()=>t('disc.find.placeholder'));
      const versions = h('input', {type:'checkbox'});
      bind(versions,'aria-label',()=>t('disc.find.versionsAria'));
      let findGen = 0;
      const runFind = async () => {
        const current = ++findGen;
        try {
          const data = (await ctx.api(base + `/topics/${enc(ctx.arg)}/find`, {q:search.value, versions:versions.checked ? '1' : '0'})).data;
          if (current !== findGen) return;
          clear(results);
          if (!data.hits?.length) {
            results.append(bindText(h('p', {class:'muted small'}),'disc.find.noHits'));
            return;
          }
          for (const hit of data.hits) {
            const doc = docs.find(item => item.file_key === hit.path || item.doc_id === hit.docId);
            const href = doc ? documentHref(ctx.project, doc, {version:hit.versionSeq || undefined}) : url('discuss', ctx.arg);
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
      const findPanel = panel(locSpan('disc.find.title'), h('div', {class:'discuss-topic-form'},
        h('div', {class:'discuss-find-row'}, search, bindText(h('button', {type:'button', class:'btn small', onclick:runFind}),'disc.find.button')),
        h('label', {class:'field check small'}, versions, locSpan('disc.find.versionsLabel')),
        results,
      ), {className:'discuss-find-panel'});

      mermaidControl = (d.diagrams || []).length
        ? renderMermaidPanel({diagrams:d.diagrams, state:mermaidState, lazy:true, onCopyMermaid:text => navigator.clipboard.writeText(text), onToast:notify})
        : null;
      const legacy = legacyCount || mermaidControl || archivedDQs
        ? h('details', {class:'discuss-legacy'},
            bindText(h('summary', null),'disc.legacy.summary'),
            archivedDQs,
            legacyCount ? panel(locSpan('disc.legacy.rulings'), h('div', {class:'discuss-main-decisions'}, legacyRulings), {count:legacyCount, className:'discuss-current-rulings'}) : null,
            mermaidControl ? panel(locSpan('disc.legacy.mermaid'), mermaidControl, {count:d.diagrams.length, className:'discuss-mermaid-panel'}) : null,
          )
        : null;

      // ---- What waits for the user here, in one place: decisions raised in this topic that
      // are open or under review, proposed ruling texts, batches waiting for an instruction
      // (`uninstructed`; an `open` batch waits for the agent), decision questions from before
      // the methodology model, the agent's questions to the user, and what the agent relayed
      // for confirmation. Each row leads to where it is done.
      const raisedDecisions = (raised?.decisions || []).filter(x => x.status === 'open' || x.status === 'review');
      const proposedTexts = (raised?.rulingTexts || []).filter(x => x.status === 'proposed');
      const approvedTexts = (raised?.rulingTexts || []).filter(x => x.status === 'approved');
      const instructBatches = liveBatches.filter(b => b.state === 'uninstructed');
      const agentQuestions = Number(d.needs_you?.questions) || 0;
      const unconfirmed = Number(d.unconfirmed_count) || 0;
      const waitingAgent = d.waiting_for_agent || {decisions:[], items:0};
      const agentTurn = (waitingAgent.decisions || []).length + (Number(waitingAgent.items) || 0);
      const nowRow = (tone, idNode, text, tagKey) => h('li', {class:'topic-now-row', 'data-tone':tone}, led(tone), h('span', {class:'topic-now-id num'}, idNode), h('span', {class:'topic-now-text'}, text), tagKey ? locChip(tagKey, null, tone === 'warn' ? 'warn' : 'muted') : null);
      const nowRows = [
        ...raisedDecisions.map(x => nowRow('warn', rid(x.id), mathNodes(x.title || ''), 'disc.now.decide')),
        ...proposedTexts.map(x => nowRow('warn', bind(h('a', {class:'num', href:`${route.methodology(ctx.project)}?anchor=${enc(x.ruling)}`}, x.label ? `${x.label} ${x.ruling}` : x.ruling),'title',()=>L('disc.raised.rulingLinkTitle')), mathNodes(x.title || x.body || ''), 'disc.now.approveText')),
        // The link is the topic route with an anchor (a new tab opens the page there); a plain
        // click stays on this page and jumps.
        ...needsDecisions.map(x => nowRow('warn', h('a', {class:'num', href:`${route.methodologyTopic(ctx.project, ctx.arg)}?anchor=${enc(x.id)}`, onclick:e => {
          if (e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
          e.preventDefault?.(); jumpTo(document.getElementById?.(x.id), 'center');
        }}, x.id), decisionLine(x), 'disc.now.decide')),
        ...instructBatches.map(b => nowRow('warn', h('a', {class:'num', href:documentHref(ctx.project, {doc_id:b.docId})}, b.batchId || b.docId || ''), locSpan('disc.now.batchLine', {doc:b.docId || '', count:(b.annotations || []).length}), 'disc.now.instruct')),
        agentQuestions ? nowRow('warn', locSpan('disc.now.questionsId'), locSpan('disc.brief.agentQuestions', {count:agentQuestions}), 'disc.now.answer') : null,
        unconfirmed ? nowRow('warn', locSpan('disc.now.unconfirmedId'), locSpan('disc.now.unconfirmed', {count:unconfirmed}), 'disc.now.confirm') : null,
      ].filter(Boolean);
      const nowCount = nowRows.length - (unconfirmed ? 1 : 0) + unconfirmed - (agentQuestions ? 1 : 0) + agentQuestions;
      const nowPanel = panel(locSpan('disc.now.title'),
        [
          nowRows.length ? h('ul', {class:'topic-now'}, nowRows) : bindText(h('p', {class:'muted small topic-now-empty'}), 'disc.now.empty'),
          agentTurn ? bindText(h('p', {class:'small muted topic-now-agent'}), () => t('disc.brief.waiting', {items:[(waitingAgent.decisions || []).join(', '), waitingAgent.items ? t('disc.brief.feedbackItems', {count:waitingAgent.items}) : ''].filter(Boolean).join('; ')})) : null,
        ],
        {count:nowCount, tone:nowCount ? 'warn' : undefined, className:'topic-now-panel'},
      );

      const activity = annotationActivityPanel({project: ctx.project, activity: d.annotationActivity});
      const brief = briefPanel(d, {url, docHref: id => documentHref(ctx.project, {doc_id: id}), counts:false, clamp:true});
      const entries = [
        {key:'now', el:asSection(nowPanel, 'now'), count:nowCount, label:locSpan('disc.now.title')},
        {key:'brief', el:asSection(brief, 'brief'), count:(d.briefs || []).length || null, label:locSpan('disc.index.brief')},
        {key:'rounds', el:asSection(roundsPanel, 'rounds'), count:rounds.length, label:locSpan('disc.rounds.title')},
        {key:'documents', el:asSection(docsPanel, 'documents'), count:docs.length, label:locSpan('disc.docs.title')},
        {key:'raised', el:asSection(raisedSection, 'raised'), count:raised ? (raised.rulingTexts || []).length + (raised.decisions || []).length + (raised.questions || []).length + (raised.risks || []).length + (raised.findings || []).length : null, label:locSpan('disc.raised.title')},
        {key:'activity', el:asSection(activity, 'activity'), label:locSpan('ann.activity.aria')},
        {key:'batches', el:asSection(batchPanel, 'batches'), count:liveBatches.length, label:locSpan('disc.batches.title')},
        {key:'undecided', el:asSection(undecidedPanel, 'undecided'), count:needsDecisions.length, label:locSpan('disc.undecided.title')},
        {key:'glossary', el:asSection(glossary, 'glossary'), count:Array.isArray(d.glossary) ? d.glossary.filter(x => x.status === 'proposed').length : null, label:locSpan('disc.glossary.title')},
        {key:'find', el:asSection(findPanel, 'find'), count:null, label:locSpan('disc.find.title')},
        {key:'legacy', el:asSection(legacy, 'legacy'), count:null, label:locSpan('disc.index.legacy')},
      ].filter(e => e.el);
      // A light leads to its section, and only when that section is on the page.
      const to = key => { const el = entries.find(e => e.key === key)?.el; return el ? () => jumpTo(el) : null; };
      const lit = (n, tone) => (n ? tone : 'off');
      const openAnnotations = Number(d.open_annotation_count) || 0;
      const drafts = Number(d.draft_count) || 0;
      const decide = raisedDecisions.length + needsDecisions.length;
      const lights = annunciator([
        {key:'decide', label:locSpan('disc.ann.decide'), count:decide, tone:lit(decide, 'warn'), onSelect:to('now')},
        raised ? {key:'texts', label:locSpan('disc.ann.texts'), count:proposedTexts.length, tone:lit(proposedTexts.length, 'warn'), onSelect:proposedTexts.length ? to('now') : null} : null,
        {key:'batches', label:locSpan('disc.ann.batches'), count:instructBatches.length, tone:lit(instructBatches.length, 'warn'), onSelect:to('batches')},
        {key:'confirm', label:locSpan('disc.ann.confirm'), count:unconfirmed, tone:lit(unconfirmed, 'warn'), onSelect:unconfirmed ? to('now') : null},
        {key:'annotations', label:locSpan('disc.ann.annotations'), count:openAnnotations, tone:lit(openAnnotations, 'info'), onSelect:to('documents')},
        {key:'agent', label:locSpan('disc.ann.agent'), count:agentTurn, tone:lit(agentTurn, 'info'), onSelect:to('now')},
        {key:'drafts', label:locSpan('disc.ann.drafts'), count:drafts, tone:lit(drafts, 'info'), onSelect:null},
        raised ? {key:'rulings', label:locSpan('disc.ann.rulings'), count:approvedTexts.length, tone:lit(approvedTexts.length, 'ok'), onSelect:to('raised')} : null,
      ], {className:'topic-lights'});
      lights.setAttribute('aria-label', t('disc.ann.aria'));
      bind(lights, 'aria-label', () => t('disc.ann.aria'));

      // Instruments: the open round, the documents by kind, the records raised here.
      const kinds = docs.reduce((m, doc) => (m[doc.doc_kind] = (m[doc.doc_kind] || 0) + 1, m), {});
      const day = iso => String(iso || '').slice(0, 10);
      const instruments = [
        openRound
          ? gauge({label:locSpan('disc.inst.round', {round:openRound.round_no}), value:(openRound.docs || []).length, of:null,
              note:locSpan('disc.inst.roundNote', {date:day(openRound.opened_at), count:Array.isArray(openRound.replies) ? openRound.replies.length : (Number(openRound.replies) || 0)}), className:'topic-gauge-round'})
          : gauge({label:locSpan('disc.inst.rounds'), value:rounds.length, className:'topic-gauge-round'}),
        gauge({label:locSpan('disc.inst.documents'), value:docs.length,
          segments:Object.entries(kinds).map(([kind, n], i) => ({key:kind, lane:String(i % 8), weight:n})),
          note:locSpan('disc.inst.documentsNote', {reports:kinds.report || 0, summaries:kinds.summary || 0}), className:'topic-gauge-docs'}),
        raised
          ? gauge({label:locSpan('disc.inst.raised'), value:(raised.rulingTexts || []).length + (raised.decisions || []).length,
              note:locSpan('disc.inst.raisedNote', {rulings:(raised.rulingTexts || []).length, decisions:(raised.decisions || []).length}), className:'topic-gauge-raised'})
          : null,
      ];

      const head = pfd(
        pageHead({
          crumbs: [...crumbs, {label:ctx.arg}],
          title: mdInline(d.titleHtml,d.title),
          chips: [status(d.status), openRound ? locChip('disc.topic.openRoundChip',{round:openRound.round_no},'warn') : null],
          meta: [locChip('disc.topic.documentsChip',{count:docs.length},'muted'), locChip('disc.topic.roundsChip',{count:rounds.length},'muted'), d.topic?.created_at ? h('span', {class:'small muted'}, locSpan('disc.topic.since', {date:day(d.topic.created_at)})) : null],
        }),
        instruments,
        {className:'discuss-workbench-head'},
      );
      const shell = sectionShell(entries, entries.map(e => e.el), {ariaKey:'disc.index.aria'});
      node.append(...[head, lights, error, noticeBox, shell.node].filter(Boolean));
      spy = shell.follow();
      renderMath(node);
      if (silent && node.isConnected !== false && typeof window.scrollTo === 'function') window.scrollTo(0, savedScroll);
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
    return {node, title:t('disc.page.methodologyTitle',{arg:ctx.arg}), dispose:() => { disposed = true; renderGen += 1; spy?.disconnect?.(); abort?.abort(); }};
  } else if(ctx.kind==='document') {
    const page = new MethodologyDocPage(ctx, {onToast: (m, o) => notify(m, o)});
    const {node: docNode} = await page.start();
    // Route disposal destroys the page so a reload held in its math
    // wait can neither swap nor scroll the page navigated to next.
    return {node: docNode, title: t('disc.crumb.methodology'), page, dispose: () => page.destroy()};
  } else {
    const d=(await ctx.api(base)).data;
    const topics=d.topics||d.rounds;
    const totalAgent=topics.reduce((acc,r)=>acc+(r.awaiting_agent_count||0),0);
    const totalUser=topics.reduce((acc,r)=>acc+(r.awaiting_user_count||0),0);
    const totalUnconf=topics.reduce((acc,r)=>acc+(r.unconfirmed_count||0),0);
    node.append(
      pageHead({
        title:locSpan('disc.title'),
        chips:[
          locChip('disc.list.topicsChip',{count:topics.length},'muted'),
          totalUser?locChip('disc.list.awaitingUser',{count:totalUser},'warn'):null,
          totalUnconf?locChip('disc.list.awaitingUnconfirmed',{count:totalUnconf},'warn'):null,
          totalAgent?locChip('disc.list.awaitingAgent',{count:totalAgent},'info'):null,
        ],
      }),
      panel(locSpan('disc.list.title'),table(
        [locSpan('disc.list.colTopic'),locSpan('disc.list.colOpenRound'),locSpan('disc.list.colAwaiting'),locSpan('disc.list.colDrafts'),locSpan('disc.list.colUnconfirmed'),locSpan('disc.list.colLastRuling')],
        topics.map(r=>[
          h('div',null,h('a',{class:'d-title',href:url('discuss',r.topic_id||r.round_id)},r.title),h('div',{class:'muted small num'},r.topic_id||r.round_id)),
          r.open_round?h('div',null,h('span',{class:'num'},`#${r.open_round.round_no}`),' ',chip(r.open_round.mode)):'—',
          h('div',{class:'chips'},
            locChip('disc.list.agentCount',{count:r.awaiting_agent_count||0},r.awaiting_agent_count?'info':'muted'),
            locChip('disc.list.youCount',{count:r.awaiting_user_count||0},r.awaiting_user_count?'warn':'muted'),
          ),
          h('span',{class:'num'},String(r.draft_count||0)),
          r.unconfirmed_count?chip(String(r.unconfirmed_count),'warn'):h('span',{class:'muted num'},'0'),
          h('span',{class:'date'},r.last_ruling_date||'—'),
        ]),
        {className:'discuss-rounds-table'},
      )),
    );
    if(!d.rounds.length)node.append(emptyState(locSpan('disc.list.empty'),'expnote discuss topic new --help'));
  }
  return {node,title:ctx.kind==='round'?t('disc.page.methodologyTitle',{arg:ctx.arg}):t('disc.crumb.methodology')};
}
