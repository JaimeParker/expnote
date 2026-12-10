import {renderMermaidPanel} from '/research/mermaid-view.js';
import {h,prose,mdBlock,mdInline,clear,chip,pageHead,panel,table,emptyState,store,route,pressedButton,holdCard,invalidateProject} from '/research/ui.js';
import {toast} from '/research/actions.js';
import {annotate,batchList} from '/research/annotator.js';
import {fieldValue,plainText,idLink,actor,flashBox,openDecision,reviewDecision,questionItem} from '/research/methodology.js';
import {diffView} from '/research/diff-view.js';
import {fetchJson} from '/research/request.js';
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
export function briefPanel(d,{url,docHref,counts=true}){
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
            body(latest),docs(latest))
        :bindText(h('p',{class:'muted small'}),'disc.brief.none'),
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

export async function discussionsPage(ctx) {
  const base=`/projects/${enc(ctx.project)}/discussions`, node=h('div',{class:'discussion-page'}), url=(kind,id,q='')=>discussionHref(ctx.project,kind,id,q);
  const crumbLabel=()=>t('disc.crumb.methodology');
  const crumbs=[{label:crumbLabel(),href:url()}];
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
        (r.docs || []).length
          ? h('div', {class:'discuss-round-docs'}, (r.docs || []).map(doc => h('div', {class:'discuss-round-doc-item'}, chip(doc.doc_kind), docLink(doc))))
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

      // ---- Documents, by seq.
      const docsPanel = panel(locSpan('disc.docs.title'),
        table(['#', locSpan('disc.docs.colKind'), locSpan('disc.docs.colTitle'), locSpan('disc.docs.colVersion'), locSpan('disc.docs.colModelAuthor'), ''], docs.map(doc => [
          h('span', {class:'num'}, String(doc.seq ?? '').padStart(2, '0')),
          chip(doc.doc_kind),
          docLink(doc),
          chip(`v${doc.current_version_seq}`),
          provenance(doc) || '—',
          doc.current_version_seq > 1 ? bindText(h('a', {class:'btn small ghost', href:url('discuss-doc', doc.doc_id, `?v=${doc.current_version_seq}&diff=1`)}),'disc.docs.diff') : null,
        ]), {className:'discuss-docs-table', empty:locSpan('disc.docs.empty')}),
        {count:docs.length, className:'discuss-docs-panel'},
      );

      // ---- The records raised in this topic (6.3). An older server sends no `raised`.
      const raised = d.raised;
      const rid = id => h('a', {class:'num', href:route.methodologyRecord(ctx.project, id)}, id);
      const raisedPanel = raised
        ? (() => {
            const parts = [
              ['disc.raised.rulingsTitle', raised.rulingTexts || [], rt => [bind(h('a', {class:'num', href:`${route.methodology(ctx.project)}?anchor=${enc(rt.ruling)}`}, rt.ruling),'title',()=>L('disc.raised.rulingLinkTitle')), ' ', h('span', {class:'num muted'}, rt.label || ''), ' ', mathNodes(rt.title || ''), ' — ', {create:locSpan('disc.raised.actionCreate'), amend:locSpan('disc.raised.actionAmend'), retire:locSpan('disc.raised.actionRetire')}[rt.action] || rt.action, '：', mathNodes(rt.body || ''), ' ', chip(rt.status, rt.status === 'proposed' ? 'warn' : rt.status === 'approved' ? 'ok' : 'muted'), rt.mergedInto ? bindText(h('span', {class:'muted small'}),'disc.raised.mergedInto',{id:rt.mergedInto}) : null]],
              ['disc.raised.decisionsTitle', raised.decisions || [], x => [rid(x.id), ' ', mathNodes(x.title || ''), ' ', chip(x.status, x.status === 'open' || x.status === 'review' ? 'warn' : 'muted'), x.chosen ? [' → ', mathNodes(x.chosen.label)] : null]],
              ['disc.raised.questionsTitle', raised.questions || [], x => [rid(x.id), ' ', mathNodes(x.text || ''), ' ', chip(x.status)]],
              ['disc.raised.risksTitle', raised.risks || [], x => [rid(x.id), ' ', mathNodes(x.statement || ''), ' ', chip(x.status), x.fallback ? h('span', {class:'muted small'}, locSpan('disc.raised.fallback'), mathNodes(x.fallback)) : null]],
              ['disc.raised.findingsTitle', raised.findings || [], x => [rid(x.id), ' ', chip(x.grade), ' ', mathNodes(x.statement || ''), x.noConsequence ? bindText(h('span', {class:'muted small'}),'disc.raised.noConsequence',{text:x.noConsequence}) : null]],
            ];
            const total = parts.reduce((n, [, items]) => n + items.length, 0);
            return panel(locSpan('disc.raised.title'),
              total
                ? h('div', {class:'discuss-raised'}, parts.filter(([, items]) => items.length).map(([title, items, line]) => h('section', {class:'discuss-raised-part'},
                    h('h3', null, locSpan(title), ` (${items.length})`),
                    h('ul', null, items.map(x => h('li', {'data-raised':x.id || x.ruling || ''}, line(x)))),
                  )))
                : emptyState(locSpan('disc.raised.empty')),
              {count:total, className:'discuss-raised-panel'},
            );
          })()
        : null;

      // Batches published with the options dialog (or waiting for an instruction);
      // batches published before the dialog are history.
      const liveBatches = (d.batches || []).filter(b => b.state !== 'history');
      const batchPanel = liveBatches.length ? panel(locSpan('disc.batches.title'), batchList(liveBatches, ctx.project), {count:liveBatches.filter(b => b.state === 'open' || b.state === 'uninstructed').length, className:'discuss-batches-panel'}) : null;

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
            target ? bindText(h('a', {class:'btn small discuss-decision-goto', href:url('discuss-doc', target.docId, `?dq=${enc(dq.id)}`)}),()=>t('disc.decision.goto',{label:sectionLabel(target)})) : null,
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

      const head = h('div', {class:'discuss-workbench-head'},
        pageHead({
          crumbs: [...crumbs, {label:ctx.arg}],
          title: mdInline(d.titleHtml,d.title),
          chips: [status(d.status), openRound ? locChip('disc.topic.openRoundChip',{round:openRound.round_no},'info') : null],
          meta: [locChip('disc.topic.documentsChip',{count:docs.length},'muted'), locChip('disc.topic.roundsChip',{count:rounds.length},'muted')],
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
    // The outline scroll-spy observer of the current load; disconnected on the
    // next load and when the page node leaves the document (never leaked).
    let outlineObserver=null, outlineRemoval=null;
    const stopOutline=()=>{ outlineObserver?.disconnect(); outlineObserver=null; };
    if(typeof MutationObserver==='function'&&document.body){
      outlineRemoval=new MutationObserver(()=>{ if(!node.isConnected){ stopOutline(); outlineRemoval.disconnect(); outlineRemoval=null; } });
      outlineRemoval.observe(document.body,{childList:true,subtree:true});
    }
    async function load() {
      const token=++gen;
      stopOutline();
      const query={};
      if(ctx.params.get('v'))query.version=ctx.params.get('v');
      if(ctx.params.get('section'))query.section=ctx.params.get('section');
      const d=(await ctx.api(base+'/docs/'+enc(ctx.arg),query)).data;
      if(token!==gen)return;
      clear(node);
      const archived=d.versionSeq<d.current_version_seq;
      const diffSlot=h('div',{class:'discussion-diff-slot'});
      const toggleDiff=()=>{const existing=diffSlot.querySelector?.('.discussion-diff');if(existing){existing.destroy?.();existing.remove();return;}diffView(ctx,d,diffSlot).catch(e=>{diffError.textContent=e.message||String(e);});};
      const diffError=h('p',{role:'alert'});
      const versionOptionText=v=>v.source==='external_edit'
        ? t('disc.doc.versionExternal',{seq:v.version_seq,count:v.annotation_count||0})
        : (v.version_seq===d.current_version_seq?t('disc.doc.versionCurrent',{seq:v.version_seq}):t('disc.doc.versionHistorical',{seq:v.version_seq}))+(v.annotation_count?t('disc.doc.versionAnnotations',{count:v.annotation_count}):'');
      const versions=h('select',{onchange:e=>{window.location.hash=url('discuss-doc',d.doc_id,'?v='+e.target.value);}},d.versions.map(v=>{const o=h('option',{value:v.version_seq,selected:v.version_seq===d.versionSeq},versionOptionText(v));bind(o,'text',()=>versionOptionText(v));return o;}));
      bind(versions,'aria-label',()=>t('disc.doc.versionAria'));
      // Annotations stay on the version they were made on: the other versions that hold
      // some are named, with a link to each.
      const elsewhere=(d.versions||[]).filter(v=>v.version_seq!==d.versionSeq&&v.source!=='external_edit'&&(v.annotation_count||0)>0);
      const versionNote=elsewhere.length?h('p',{class:'discussion-version-notes small muted'},locSpan('disc.doc.annotationsStayOnVersion'),elsewhere.map((v,i)=>{const a=h('a',{href:url('discuss-doc',d.doc_id,`?v=${v.version_seq}`)},t('disc.doc.versionWithAnnotations',{seq:v.version_seq,count:v.annotation_count}));bind(a,'text',()=>t('disc.doc.versionWithAnnotations',{seq:v.version_seq,count:v.annotation_count}));return [i?'、':null,a];})):null;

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
          const formatted=formatError({code:e.code,message:e.message||String(e),remediation:e.remediation,ui:e.ui,details:e.details});
          const text=formatted.message||e.message||String(e);
          decisionError.textContent=formatted.remediation?`${text} ${formatted.remediation}`:text;
          notify(text,{tone:'bad'});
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
        const note=placed?null:(dq.linkSection?t('disc.doc.decisionNotFound',{section:dq.linkSection}):t('disc.doc.decisionNoSection'));
        const card=successor?replacedLine(ctx.project,dq,successor,{scrollTo:jump}):decisionCard(dq,{act:decisionAct,topic:d.round_id,note,project:ctx.project});
        decisionCards.set(dq.id,card);
        items.push({index:dq.sectionIndex,slot:h('div',{class:'discuss-doc-decision','data-annotate-skip':'','data-decision-slot':dq.id},card)});
      }
      for(const rec of records){
        const note=placementNote(rec);
        const card=recordCard(ctx.project,rec,methodologyAct);
        const slot=h('div',{class:'discuss-doc-decision discuss-doc-record','data-annotate-skip':'','data-decision-slot':rec.id},
          note?bindText(h('p',{class:'discuss-decision-note small muted',role:'note'}),()=>placementNote(rec)):null,card);
        recordSlots.set(rec.id,slot);
        items.push({index:note?null:rec.index,slot});
      }
      const topCards=placeCards(headings,items);
      const topDecisions=topCards.length||decisionCards.size||records.length?bind(h('section',{class:'discuss-doc-decisions-top'},flash.node,decisionError,topCards),'aria-label',()=>t('disc.doc.decisionsAria')):null;
      const here=url('discuss-doc',d.doc_id,archived?`?v=${d.versionSeq}`:'');
      const makeOutline=()=>h('ul',{class:'outline'},outlineItems.map(o=>h('li',{'data-level':o.level},h('a',{href:here,'data-target':o.id,onclick:e=>{e.preventDefault();o.el.scrollIntoView({behavior:'smooth',block:'start'});}},o.text))));
      const sideOutline=outlineItems.length?bind(h('nav',{class:'outline-side discuss-outline-side'},bindText(h('h2',null),'disc.doc.contents'),makeOutline()),'aria-label',()=>t('disc.doc.contentsAria')):h('div',{class:'outline-side discuss-outline-side'});
      const foldOutline=outlineItems.length?h('details',{class:'outline-fold discuss-outline-fold'},h('summary',null,locSpan('disc.doc.contents'),' ',h('span',{class:'count'},String(outlineItems.length))),makeOutline()):null;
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
          outlineToggle.textContent=t(outlineHidden?'disc.doc.showContents':'disc.doc.hideContents');
        },
      },t(outlineHidden?'disc.doc.showContents':'disc.doc.hideContents')):null;
      if(outlineToggle)bind(outlineToggle,'text',()=>t(outlineHidden?'disc.doc.showContents':'disc.doc.hideContents'));

      node.append(h('section',{class:'panel discuss-document-header'},
        pageHead({
          crumbs:[...crumbs,{label:d.round_id,href:url('discuss',d.round_id)},{label:d.title}],
          title:d.title,
          chips:[locChip({summary:'disc.doc.kindSummary',report:'disc.doc.kindReport',note:'disc.doc.kindNote'}[d.doc_kind]||'',null,'muted')||chip(d.doc_kind),chip(`v${d.versionSeq}`,'info')],
        }),
        h('div',{class:'discuss-document-toolbar'},
          h('label',null,locSpan('disc.doc.versionLabel'),versions),
          h('span',{class:'meta-line'},provenance(d)),
          h('div',{class:'discuss-doc-toolbar-right'},
            outlineToggle,
            bindText(h('button',{type:'button',class:'btn small',onclick:toggleDiff}),'disc.doc.diffButton'),
            bindText(h('a',{class:'btn small',href:url('discuss',d.round_id)}),'disc.doc.backToTopic'),
          ),
        ),
        diffError,
        versionNote,
      ));
      if(archived)node.append(h('aside',{class:'discussion-banner discussion-archived'},bindText(h('span',null),'disc.doc.archivedBanner',{version:d.versionSeq}),bindText(h('a',{class:'btn small',href:url('discuss-doc',d.doc_id)}),'disc.doc.backToLatest',{version:d.current_version_seq})));
      const prev=d.previousVersionBanner;
      if(!archived&&prev?.openCount>0)node.append(h('aside',{class:'discussion-banner'},bindText(h('a',{href:url('discuss-doc',d.doc_id,`?v=${prev.versionSeq}`)}),()=>t('disc.doc.prevBanner',{version:prev.versionSeq,count:prev.openCount})),bindText(h('button',{type:'button',class:'btn small',onclick:toggleDiff}),'disc.doc.prevDiffButton',{from:prev.versionSeq,to:d.versionSeq})));
      node.append(diffSlot);
      if(d.annotationIndex.length)node.append(panel(locSpan('disc.doc.annotationIndex'),bind(h('nav',null,h('ul',null,d.annotationIndex.map(a=>h('li',null,h('a',{href:'#',onclick:e=>{e.preventDefault();const headings=[...content.querySelectorAll('h1,h2,h3,h4,h5,h6')];headings.find(x=>x.textContent===a.section.at(-1))?.scrollIntoView();}},`${a.annotation_id} → ${a.section.join(' / ')}`))))),'aria-label',()=>t('disc.doc.annotationIndex')),{className:'discussion-annotation-index'}));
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
        outlineObserver=obs;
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
