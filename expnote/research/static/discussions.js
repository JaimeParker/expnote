import {renderMapView,renderMapDiff} from '/research/map-view.js';
import {renderMermaidPanel} from '/research/mermaid-view.js';
import {h,prose,mdBlock,mdInline,clear,chip,pageHead,panel,table,emptyState,store,icon} from '/research/ui.js';
import {toast} from '/research/actions.js';
import {replyRefs,annotate} from '/research/annotator.js';
import {diffView} from '/research/diff-view.js';
import {mathNodes,mathSpan,renderMath} from '/research/math.js';

const enc=encodeURIComponent;
export const discussionHref=(p,kind='',id='',query='')=>`#/p/${enc(p)}/${kind||'discussions'}${id?'/'+enc(id):''}${query}`;
const status=value=>chip(value,value==='open'?'info':value==='settled'||value==='confirmed'?'ok':value==='unconfirmed'||value==='needs_research'?'warn':'muted');
const QUEUE_KIND={'relayed-words':'转述原话','ruling':'裁定','decision-answer':'决定的回答','round-close':'结束轮次'};
const REVIEW_LABEL={'user':'你本人','relayed':'agent 转述 · 未标记审阅','relayed-unreviewed':'agent 转述 · 待你审阅','relayed-reviewed':'agent 转述 · 已审阅','proposed':'提议 · 未生效','corrected':'agent 转述 · 已被你更正','rejected':'agent 转述 · 已被你拒绝','comment':'agent 据你的批注拟定 · 未标记审阅','comment-unreviewed':'agent 据你的批注拟定 · 待你审阅','comment-reviewed':'agent 据你的批注拟定 · 已审阅','relayed-delegated':'agent 转述 · agent 代你确认（常设许可）','comment-delegated':'agent 据你的批注拟定 · agent 代你确认（常设许可）'};
// Agent-relayed and not flagged, or confirmed for you by the agent under your standing
// permission: in force without your review, shown with a quiet mark that differs from
// "your own" and from "reviewed".
const RELAYED_QUIET=new Set(['relayed','comment','relayed-delegated','comment-delegated']);
const reviewChip=value=>value?chip(REVIEW_LABEL[value]||value,String(value).endsWith('-unreviewed')?'warn':value==='proposed'?'muted':RELAYED_QUIET.has(value)?'info':'ok'):null;
const addsNote=(item,target)=>item.adds?h('div',{class:'discuss-adds-note small','data-adds':target||''},'agent added: ',mdBlock(item.agentAddedHtml,item.adds)):null;
const quoteNodes=(text,formula)=>formula?.tex ? mathSpan(formula.tex,formula.display) : mathNodes(text);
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
export function briefPanel(d,{url,docHref}){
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
      needsLine,waitingLine,olderFold,
    ),
    {count:needs.count,tone:needs.count?'warn':undefined,className:'discuss-brief-panel'},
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
export function decisionCard(dq,{act,topic,id=dq.id,note=null}){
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
// The glossary of a topic: project-level terms and the topic's. Proposed terms first, each
// with Agree, Edit and agree (the user's own wording) and Reject; agreed terms in a folded
// table with Retire. `act(path, body, okMsg)` posts with the version the page was read at.
const splitAliases=text=>String(text||'').split(/[,，;；]/).map(x=>x.trim()).filter(Boolean);
// Delegated confirmation: the project's switch (the user's act), and the items an agent
// confirmed for you under it, newest first. Each can still be rejected (as from the
// queue), put back in your review queue, or confirmed by you.
export function delegatedPanel(d,{act}){
  const setting=d.review_delegation||{on:false};
  const items=d.delegated||[];
  const toggle=h('button',{
    type:'button',
    class:`btn small ${setting.on?'ghost':''}`.trim(),
    'data-delegation':setting.on?'off':'on',
    onclick:()=>{
      if(!setting.on&&typeof globalThis.confirm==='function'&&!globalThis.confirm('开启后，agent 记录的带 adds 的条目不再进入待确认队列，而是由 agent 代你确认；你随时可以在这里拒绝或放回队列。开启？'))return;
      act('review-delegation',{on:!setting.on},setting.on?'已关闭代为确认':'已开启代为确认');
    },
  },setting.on?'关闭 (Turn off)':'开启 (Turn on)');
  const state=h('div',{class:'discuss-delegation-bar'},
    chip(setting.on?'on · 已开启':'off · 未开启',setting.on?'warn':'muted'),
    h('span',{class:'muted small'},setting.on
      ?'agent 记录的、措辞超出你原话的条目（adds）由 agent 按你的常设许可代为确认，不进入待确认队列。'
      :'开启后，agent 记录的、措辞超出你原话的条目（adds）由 agent 代你确认，不再弹出待确认队列；已在队列中的条目不受影响。'),
    setting.on&&setting.at?h('span',{class:'muted small'},`since ${String(setting.at).slice(0,16).replace('T',' ')}`,setting.setBy==='agent-for-user'?' · set by agent on your words':' · set by you'):null,
    toggle,
  );
  const words=setting.on&&setting.words?h('blockquote',{class:'discussion-verbatim small'},mathNodes(setting.words)):null;
  const card=i=>h('article',{class:'annotation-card discuss-delegated-item','data-delegated':i.target},
    h('div',{class:'chips'},chip(i.id||i.target,'info'),chip(QUEUE_KIND[i.kind]||i.kind,'info'),chip('agent 代你确认','info'),i.at?chip(String(i.at).slice(0,16).replace('T',' ')):null),
    mdBlock(i.statementHtml,i.statement,'discuss-confirm-body'),
    i.quote?h('blockquote',{class:'discussion-verbatim discuss-queue-quote'},mathNodes(i.quote)):null,
    addsNote(i,i.target),
    h('div',{class:'discuss-confirm-actions'},
      h('button',{type:'button',class:'btn small ghost','data-delegated-action':'reject',title:'不是我的意思：撤回（裁定被撤销、回答被清空），历史保留',onclick:()=>act('confirmations',{target:i.target,state:'rejected'},`已拒绝 ${i.id||i.target}`)},'拒绝 (Reject)'),
      h('button',{type:'button',class:'btn small','data-delegated-action':'flag',title:'放回待确认队列，由你亲自审阅',onclick:()=>act('review-flags',{target:i.target},`已放回队列 ${i.id||i.target}`)},'放回队列 (Flag for my review)'),
      h('button',{type:'button',class:'btn small ghost','data-delegated-action':'confirm',onclick:()=>act('confirmations',{target:i.target,state:'confirmed'},`已确认 ${i.id||i.target}`)},'我已确认 (Confirm)'),
    ),
  );
  return panel('Confirmed for you by the agent · agent 代你确认',
    h('div',{class:'discuss-delegated'},
      state,
      words,
      items.length?h('div',{class:'discuss-delegated-list'},items.map(card)):null,
    ),
    {count:items.length,className:'discuss-delegated-panel'},
  );
}

export function glossaryPanel(items,{act}){
  const proposed=items.filter(t=>t.status==='proposed');
  const agreed=items.filter(t=>t.status==='agreed');
  const level=t=>t.level==='project'?chip('project-wide','info'):chip('this topic');
  const proposedCard=t=>{
    const term=h('input',{type:'text','aria-label':`Term ${t.id}`,value:t.term});
    const definition=h('textarea',{'aria-label':`Definition ${t.id}`},t.definition);
    const aliases=h('input',{type:'text','aria-label':`Replaces ${t.id}`,value:(t.aliases||[]).join(', '),placeholder:'它替换的说法，逗号分隔'});
    return h('article',{class:'annotation-card discuss-term is-proposed','data-term':t.id},
      h('div',{class:'chips'},chip(t.id,'warn'),level(t),chip('proposed · 待你同意','warn'),t.proposedBy?chip(`by ${t.proposedBy}`):null,t.refines?chip(`refines ${t.refines}`,'info'):null),
      h('p',{class:'discuss-term-line'},h('strong',null,mdInline(t.termHtml,t.term)),' — ',mdInline(t.definitionHtml,t.definition)),
      (t.aliases||[]).length?h('p',{class:'small muted'},'replaces: ',t.aliases.join(', ')):null,
      h('div',{class:'discuss-confirm-actions'},
        h('button',{type:'button',class:'btn small primary','data-glossary':'agree',onclick:()=>act(`glossary/${enc(t.id)}/agree`,{expectedVersion:t.version},`已同意术语 ${t.term}`)},'同意 (Agree)'),
        h('button',{type:'button',class:'btn small ghost','data-glossary':'reject',onclick:()=>act(`glossary/${enc(t.id)}/reject`,{expectedVersion:t.version},`已拒绝术语 ${t.term}`)},'拒绝 (Reject)'),
      ),
      h('details',{class:'discuss-correct-fold'},h('summary',null,'修改后同意 (Edit and agree)'),
        h('div',{class:'discuss-term-edit'},term,definition,aliases,
          h('button',{type:'button',class:'btn small','data-glossary':'edit-agree',onclick:()=>act(`glossary/${enc(t.id)}/agree`,{expectedVersion:t.version,term:term.value,definition:definition.value,aliases:splitAliases(aliases.value)},`已按你的措辞同意 ${term.value}`)},'保存并同意'),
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
          h('button',{type:'button',class:'btn small ghost','data-glossary':'retire',title:'不再使用这个术语（历史保留）',onclick:()=>act(`glossary/${enc(t.id)}/retire`,{expectedVersion:t.version},`已停用术语 ${t.term}`)},'停用 (Retire)'),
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
// Where a decision card goes in a rendered document: right after the heading its link
// names (matched like `NN §<heading>` references: the heading text starts with the
// section, optionally after "§"), or null when the link names no section or no heading
// matches.
export function sectionHeading(headings,section){
  if(!section)return null;
  const esc=String(section).replace(/[.*+?^${}()|[\]\\]/g,'\\$&');
  const re=new RegExp(`^(?:§\\s*)?${esc}(?:\\s|[.)、:]|$)`);
  return headings.find(el=>re.test(String(el.textContent||'').trim()))||null;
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
  const crumbs=[{label:'Discussions',href:url()}];
  const docLink=doc=>h('a',{href:url('discuss-doc',doc.doc_id)},mdInline(doc.titleHtml,doc.title));
  const write=async(path,body,method='POST')=>{
    const response=await fetch('/api/research'+base+'/'+path,{
      method,
      headers:{
        'Content-Type':'application/json',
        'X-Expnote-Token':document.querySelector('meta[name="expnote-token"]')?.content || document.querySelector('meta[name="expnote-write-token"]')?.content || '',
      },
      body:JSON.stringify(body),
    });
    const result=await response.json();
    if(!response.ok)throw new Error(result.error?.message||'Write failed');
    return result;
  };

  if(ctx.kind==='round') {
    const tabKey = `discuss.tab.${ctx.project}.${ctx.arg}`;
    const validTabs = ['overview','map','rounds','feedback'];
    const initialTab = validTabs.includes(ctx.params?.get('tab'))
      ? ctx.params.get('tab')
      : (validTabs.includes(store.get(tabKey, null)) ? store.get(tabKey, null) : 'overview');
    const uiState = {
      tab: initialTab,
      feedbackFilter: 'all',
      mapState: {},
      mermaidState: {},
      peek: null,
      triageIdx: -1,
    };
    let renderGen = 0;
    let peekGen = 0;
    const abort = new AbortController();
    let searchInputRef = null;
    let activeTabSetter = null;
    let closePeekRef = null;
    let mapFullscreenControl = null;
    let mermaidFullscreenControl = null;
    let triageItems = [];

    function visibleTriage() {
      return triageItems.filter(it => it.tab === uiState.tab && !it.el.hidden);
    }

    function setTriageIndex(next) {
      const list = visibleTriage();
      if (!list.length) return;
      const idx = ((next % list.length) + list.length) % list.length;
      uiState.triageIdx = idx;
      for (const item of triageItems) setClass(item.el, 'is-active-triage', false);
      setClass(list[idx].el, 'is-active-triage', true);
      list[idx].el.scrollIntoView?.({behavior:'smooth', block:'nearest'});
    }

    async function renderTopic(silent = false) {
      const token = ++renderGen;
      const savedScroll = silent ? (window.scrollY || 0) : 0;
      const d = (await ctx.api(base + '/rounds/' + enc(ctx.arg))).data;
      if (token !== renderGen) return;
      mermaidFullscreenControl?.destroy?.();
      clear(node);
      triageItems = [];

      const summaries = (d.docs || []).filter(x => x.doc_kind === 'summary');
      const reports = (d.docs || []).filter(x => x.doc_kind === 'report');
      const notes = (d.docs || []).filter(x => x.doc_kind === 'note');
      const openRound = (d.rounds || []).find(r => r.status === 'open');
      const unconfirmed = d.unconfirmed || [];
      const openFeedback = d.open_feedback || [];
      const rulings = d.rulings || [];
      const questions = (d.annotations || []).filter(a => a.kind === 'agent_question' && a.status === 'open');
      const mapNodes = d.map?.nodes || [];
      const jump = a => a.doc_id ? url('discuss-doc', a.doc_id, `?v=${a.version_seq}&ann=${a.id}`) : url('discuss', ctx.arg);

      const error = h('p', {class:'discuss-inline-error', role:'alert'});
      const act = async (path, body, okMsg) => {
        try {
          error.textContent = '';
          await write(path, body);
          if (okMsg) notify(okMsg);
          await renderTopic(true);
        } catch (e) {
          error.textContent = e.message || String(e);
          notify(e.message || String(e), {tone:'bad'});
        }
      };

      // ---- Trailing Side-Peek Drawer (on-demand preview without leaving Topic / Map) ----
      const peekBody = h('div', {class:'discuss-peek-body'});
      const peekTitle = h('h3', {class:'discuss-peek-title'}, '');
      const peekOpenLink = h('a', {class:'btn small ghost', href:'#'}, '全屏打开 ↗');
      const peekCloseBtn = h('button', {
        type:'button',
        class:'btn small ghost',
        'aria-label':'Close preview',
        onclick: () => closePeek(),
      }, '×');
      const peekDrawer = h('aside', {class:'discuss-peek panel', 'aria-label':'Side preview', hidden:true},
        h('header', {class:'discuss-peek-head'}, peekTitle, h('div', {class:'discuss-peek-actions'}, peekOpenLink, peekCloseBtn)),
        peekBody,
      );
      setHidden(peekDrawer, true);
      const workbenchBody = h('div', {class:'discuss-workbench-body'});

      function closePeek() {
        uiState.peek = null;
        setHidden(peekDrawer, true);
        setClass(workbenchBody, 'has-peek', false);
      }
      closePeekRef = closePeek;

      async function openPeek(req) {
        uiState.peek = req;
        const myPeek = ++peekGen;
        setHidden(peekDrawer, false);
        setClass(workbenchBody, 'has-peek', true);
        peekTitle.replaceChildren(...mathNodes(req.label || 'Preview'));
        peekOpenLink.setAttribute('href', req.href || '#');
        clear(peekBody);
        peekBody.append(h('p', {class:'muted small'}, '正在加载预览…'));
        try {
          if (req.kind === 'doc') {
            const q = req.version ? {version: String(req.version)} : {};
            const docData = (await ctx.api(base + '/docs/' + enc(req.docId), q)).data;
            if (myPeek !== peekGen) return;
            clear(peekBody);
            peekTitle.replaceChildren(mdInline(docData.titleHtml,docData.title), ` · v${docData.versionSeq}`);
            peekOpenLink.setAttribute('href', req.href || url('discuss-doc', docData.doc_id, req.section ? `?section=${enc(req.section)}` : ''));
            const content = prose(docData.html || '', 'discuss-peek-prose');
            peekBody.append(
              h('p', {class:'meta-line small'}, provenance(docData)),
              content,
            );
            if (req.section && content.querySelectorAll) {
              const headings = [...content.querySelectorAll('h1,h2,h3,h4,h5,h6')];
              const match = headings.find(el => el.textContent.trim().startsWith(req.section) || el.textContent.includes(req.section));
              if (match) {
                if (typeof peekBody.scrollTo === 'function' && typeof match.offsetTop === 'number') {
                  peekBody.scrollTo({top: Math.max(0, match.offsetTop - 16), behavior: 'smooth'});
                } else {
                  match.scrollIntoView?.({behavior:'smooth', block:'start'});
                }
              }
            }
          } else if (req.kind === 'decision') {
            const href = `#/p/${enc(ctx.project)}/decision/${req.number}`;
            peekOpenLink.setAttribute('href', href);
            const local = rulings.find(r => Number(r.number) === Number(req.number));
            let dec = local;
            if (!dec) {
              try {
                const res = await ctx.api(`/projects/${enc(ctx.project)}/decisions/${req.number}`);
                dec = res.data?.decision || res.data;
              } catch { /* fall back */ }
            }
            if (myPeek !== peekGen) return;
            clear(peekBody);
            if (!dec) {
              peekBody.append(emptyState(`未找到 Decision #${req.number}。`));
              return;
            }
            const decidedHtml = dec.decidedHtml ?? dec.sectionsHtml?.decided ?? dec.decisionTextHtml;
            const reasonHtml = dec.reasonHtml ?? dec.sectionsHtml?.reason;
            const authorizationHtml = dec.authorizationHtml ?? dec.sectionsHtml?.authorization;
            const reason = dec.reason ?? dec.sections?.reason;
            peekTitle.replaceChildren(`${dec.id || `#${dec.number}`} · `, mdInline(dec.titleHtml,dec.title));
            peekBody.append(
              h('div', {class:'chips'}, status(dec.status || 'confirmed'), dec.layer ? chip(dec.layer) : null, dec.date ? chip(dec.date) : null),
              h('h4', null, '裁定内容'),
              mdBlock(decidedHtml, dec.decided ?? dec.sections?.decided ?? dec.decisionText),
              reasonHtml || reason ? h('div', null, h('h4', null, '依据'), mdBlock(reasonHtml, reason, 'muted')) : null,
              authorizationHtml || dec.authorization ? h('div', null, h('h4', null, '用户授权原文'), h('blockquote', null, mdBlock(authorizationHtml, dec.authorization))) : null,
              local ? h('div', {class:'chips'}, reviewChip(local.review)) : null,
              local ? rewordNote(local) : null,
              local ? reviewControls(local) : null,
            );
          }
        } catch (err) {
          if (myPeek !== peekGen) return;
          clear(peekBody);
          peekBody.append(h('p', {role:'alert'}, err.message || '预览加载失败'));
        } finally {
          if (myPeek === peekGen) renderMath(peekDrawer);
        }
      }

      // ---- Shared renderers ----
      // Review controls where a ruling is shown: Confirm / Reject / Correct for one that
      // needs your review (same requests as the queue card); a folded Correct / Reject for
      // an agent-relayed ruling that is not flagged, so a record can be fixed where found.
      const reviewControls = r => {
        if (!r || !r.target || !r.inForce) return null;
        const replacement = h('textarea', {'aria-label':`Correct ${r.target}`, placeholder:'输入你的原话或更正内容…'});
        const reject = h('button', {
          type:'button',
          class:'btn small ghost',
          title:'不是我的意思：撤回裁定，历史保留',
          onclick: () => act('confirmations', {target:r.target, state:'rejected'}, `已拒绝 ${r.id}`),
        }, '拒绝 (Reject)');
        const correct = h('div', {class:'discuss-correct-box'},
          replacement,
          h('button', {type:'button', class:'btn small', onclick: () => act('confirmations', {target:r.target, state:'corrected', replacement:replacement.value}, `已更正 ${r.id}`)}, '保存更正'),
        );
        if (r.needsReview) {
          return h('div', {class:'discuss-ruling-review', 'data-review':r.target},
            addsNote(r, r.target),
            h('div', {class:'discuss-confirm-actions'},
              h('button', {type:'button', class:'btn small primary', onclick: () => act('confirmations', {target:r.target, state:'confirmed'}, `已确认 ${r.id}`)}, '确认'),
              reject,
            ),
            h('details', {class:'discuss-correct-fold'}, h('summary', null, '更正 (Correct)'), correct),
          );
        }
        if (RELAYED_QUIET.has(r.review)) {
          return h('details', {class:'discuss-correct-fold discuss-ruling-fix', 'data-review':r.target},
            h('summary', null, 'Correct / Reject'),
            correct,
            h('div', {class:'discuss-confirm-actions'}, reject),
          );
        }
        return null;
      };
      const rewordNote = r => r.rewordedAt
        ? h('details', {class:'discuss-reworded'},
            h('summary', {class:'small muted'}, `reworded by agent on ${String(r.rewordedAt).slice(0, 10)}`),
            (r.previousWording || []).map(w => h('div', {class:'discuss-previous-wording small'},
              h('p', {class:'muted'}, `v${w.version}`, w.why ? [' · ', mdInline(w.whyHtml,w.why)] : null),
              w.title ? h('p', null, mdInline(w.titleHtml,w.title)) : null,
              w.decided ? mdBlock(w.previousWordingHtml,w.decided,'muted') : null,
              w.reason ? mdBlock(w.previousReasonHtml,w.reason,'muted') : null,
            )),
          )
        : null;
      const rulingCard = r => h('article', {class:`discuss-ruling${r.needsReview ? ' needs-review' : ''}`},
        h('div', {class:'discuss-ruling-head'},
          h('a', {
            class:'discuss-ruling-link',
            href:`#/p/${enc(ctx.project)}/decision/${r.number}`,
            onclick: e => { e.preventDefault(); openPeek({kind:'decision', number:r.number, label:r.id, href:`#/p/${enc(ctx.project)}/decision/${r.number}`}); },
          }, r.id, r.title ? [' · ', mdInline(r.titleHtml,r.title)] : null),
          h('a', {class:'btn small ghost', href:`#/p/${enc(ctx.project)}/decision/${r.number}`}, '详情 →'),
        ),
        h('div', {class:'chips'}, r.category ? chip(r.category) : null, r.level === 'project' ? chip('project-wide', 'info') : null, reviewChip(r.review)),
        r.warning ? h('p', {class:'discuss-queue-warning', role:'note'}, '⚠ ', mdInline(r.warningHtml,r.warning)) : null,
        mdBlock(r.decidedHtml,r.decided),
        r.basisQuote ? h('blockquote', {class:'discussion-verbatim muted'}, mathNodes(r.basisQuote)) : null,
        (r.restatedFrom || []).map(o => o.basisQuote ? h('blockquote', {class:'discussion-verbatim muted', title:`basis of ${o.id}`}, `${o.id}: `, mathNodes(o.basisQuote)) : null),
        rewordNote(r),
        reviewControls(r),
        r.predecessors?.length
          ? h('details', {class:'discuss-predecessors'},
              h('summary', null, `replaces ${r.predecessors.map(p => p.id).join(', ')}`),
              r.predecessors.map(rulingCard),
            )
          : null,
      );

      // Main decisions group the methodology rulings by roadmap subject; the main decision
      // is the unit counted, its member rulings are the record behind it (folded). An older
      // server sends no `main_decisions`: then the panel lists the linked rulings as before.
      const groupConfirm = g => g.awaitingReview
        ? h('button', {
            type:'button',
            class:'btn small primary discuss-group-confirm',
            onclick: e => {
              // On the summary row: confirm without unfolding the group.
              e?.preventDefault?.();
              e?.stopPropagation?.();
              act(`topics/${enc(ctx.arg)}/confirm-all`, {group:g.id, expectedTargets:g.awaitingTargets}, `已确认 ${g.id} 的 ${g.awaitingTargets.length} 条裁定`);
            },
          }, `Confirm this group (${g.awaitingReview})`)
        : null;
      const mainGroup = g => {
        const statementBox = h('textarea', {'aria-label':`Statement of ${g.id}`}, g.statement);
        const members = g.members || [];
        const live = members.filter(m => m.inForce || m.status === 'proposed');
        const ended = members.filter(m => !(m.inForce || m.status === 'proposed'));
        const fold = h('details', {class:'discuss-main-group', 'data-main':g.id, open: store.get(`fold.main.${g.id}`, false) ? true : null},
          h('summary', null,
            h('span', {class:'date'}, g.date), ' ',
            h('strong', {class:'discuss-main-statement'}, mdInline(g.statementHtml,g.statement)), ' ',
            chip(g.statementBy === 'user' ? 'your words' : 'agent summary', g.statementBy === 'user' ? 'ok' : 'muted'), ' ',
            g.awaitingReview ? chip(`${g.awaitingReview} to review`, 'warn') : null,
            g.inForce ? null : chip('not in force', 'muted'),
            groupConfirm(g),
          ),
          h('div', {class:'discuss-main-body'},
            h('p', {class:'muted small'}, g.statementBy === 'user'
              ? 'The statement is in your words; the rulings below are the record.'
              : `The statement is ${g.author || 'an agent'}'s summary of the rulings below, not your words.`),
            h('details', {class:'discuss-main-members', open: g.awaitingReview ? true : null},
              h('summary', null, `your words behind this (${live.length})`),
              h('div', {class:'discuss-rulings-list'}, live.map(rulingCard)),
              ended.length
                ? h('details', {class:'discuss-main-history'},
                    h('summary', {class:'small muted'}, `history (${ended.length})`),
                    h('div', {class:'discuss-rulings-list'}, ended.map(rulingCard)),
                  )
                : null,
            ),
            g.otherMembers ? h('p', {class:'muted small'}, `${g.otherMembers} more rulings of this main decision belong to other topics.`) : null,
            h('details', {class:'discuss-main-edit'},
              h('summary', null, 'Edit the statement'),
              statementBox,
              h('button', {type:'button', class:'btn small', onclick: () => act(`main-decisions/${enc(g.id)}/statement`, {statement:statementBox.value, expectedVersion:g.version}, `已更新 ${g.id}`)}, 'Save as my words'),
            ),
          ),
        );
        fold.addEventListener('toggle', () => store.set(`fold.main.${g.id}`, fold.hasAttribute('open')));
        return fold;
      };
      const methodologyBody = () => {
        const md = d.main_decisions;
        if (!md) {
          return (d.linked_decisions || []).length
            ? h('ul', {class:'discuss-decisions'}, (d.linked_decisions || []).map(([scope, n]) => h('li', null, chip(scope), h('a', {href:`#/p/${enc(ctx.project)}/decision/${n}`, onclick: e => { e.preventDefault(); openPeek({kind:'decision', number:n, label:`#${n}`, href:`#/p/${enc(ctx.project)}/decision/${n}`}); }}, `#${n}`))))
            : emptyState('尚无关联 Decision。');
        }
        const groups = md.groups || [];
        const ungrouped = md.ungrouped || [];
        if (!groups.length && !ungrouped.length) return emptyState('尚无方法论裁定。');
        const bySubject = new Map();
        for (const g of groups) {
          if (!bySubject.has(g.subject)) bySubject.set(g.subject, {title:g.subjectTitle, titleHtml:g.subjectTitleHtml, items:[]});
          bySubject.get(g.subject).items.push(g);
        }
        const waiting = ungrouped.filter(r => r.needsReview).length;
        return h('div', {class:'discuss-main-decisions'},
          [...bySubject].map(([id, sub]) => h('section', {class:'discuss-main-subject'},
            h('h3', null, mdInline(sub.titleHtml,sub.title), ' ', h('span', {class:'muted small'}, id)),
            sub.items.map(mainGroup),
          )),
          ungrouped.length
            ? h('details', {class:'discuss-main-group discuss-main-ungrouped', open: waiting ? true : null},
                h('summary', null, `Ungrouped · ${ungrouped.length} rulings`, waiting ? ' ' : null, waiting ? chip(`${waiting} to review`, 'warn') : null),
                h('div', {class:'discuss-rulings-list'}, ungrouped.map(rulingCard)),
              )
            : null,
        );
      };
      // Headline: main decisions in force, then ungrouped rulings (as the home page says).
      const mainCount = d.main_decisions
        ? (d.main_decisions.counts?.label || `${(d.main_decisions.groups || []).length} decisions`)
        : (d.linked_decisions || []).length;

      // ---- Tab 1: Overview (Triage Queue + Agent Questions + Rulings + Active Summary + Quick Find/Comment) ----
      const overviewTab = h('div', {class:'discuss-tab-panel', 'data-tab':'overview'});

      const allDecisions = d.decisions || [];
      const openDecisions = allDecisions.filter(x => x.status === 'open');
      // An open decision whose last thread entry is the user's ask-back waits for the agent:
      // shown, but not counted as the user's work.
      const waitingDecisions = openDecisions.filter(x => x.turn === 'waiting-for-agent');
      const needsDecisions = openDecisions.filter(x => x.turn !== 'waiting-for-agent');
      const answeredDecisions = allDecisions.filter(x => x.status === 'answered');
      // The Undecided panel lists: one row per decision with a link to the document
      // section where its card is shown and answered. A decision linked to no document
      // (no link, a ruling or a map node, or an older server without `linkTarget`) keeps
      // its full card folded under the row.
      const decisionRow = dq => {
        const target = dq.linkTarget;
        const waitingForAgent = dq.turn === 'waiting-for-agent';
        return h('article', {class:`discuss-decision-row${waitingForAgent ? ' is-waiting' : ''}`, id:dq.id, 'data-decision':dq.id, 'data-turn':dq.turn || ''},
          h('div', {class:'discuss-decision-row-head'},
            chip(dq.id, waitingForAgent ? 'info' : 'warn'),
            h('span', {class:'discuss-decision-line'}, decisionLine(dq)),
            turnChip(dq.turn),
            dq.carried ? chip(`carried from round ${dq.round}`, 'warn') : null,
            dq.topic ? null : chip('project-wide', 'info'),
            target
              ? h('a', {class:'btn small discuss-decision-goto', href:url('discuss-doc', target.docId, `?dq=${enc(dq.id)}`)}, `${sectionLabel(target)} · 去文档回答 →`)
              : null,
          ),
          target
            ? null
            : h('details', {class:'discuss-decision-fold'},
                h('summary', {class:'small'}, dq.link ? `展开回答（${dq.link} 不是文档章节）` : '展开回答（未关联文档）'),
                decisionCard(dq, {act, topic:ctx.arg, id:null}),
              ),
        );
      };
      const byRound = new Map();
      for (const dq of needsDecisions) {
        const key = dq.round || 0;
        if (!byRound.has(key)) byRound.set(key, []);
        byRound.get(key).push(dq);
      }
      overviewTab.append(panel(
        'Undecided · 待你决定',
        h('div', {class:'discuss-decisions-panel'},
          needsDecisions.length
            ? [...byRound].sort((a, b) => a[0] - b[0]).map(([roundNo, items]) => h('section', {class:'discuss-decision-round'},
                h('h3', null, roundNo ? `Round #${roundNo}` : 'Project-wide'),
                items.map(decisionRow),
              ))
            : emptyState('目前没有待你决定的事项。'),
          waitingDecisions.length
            ? h('section', {class:'discuss-decisions-waiting'},
                h('h3', null, `Waiting for the agent · 等待 agent 回复 (${waitingDecisions.length})`),
                h('p', {class:'muted small'}, '你已反问，agent 回复后会回到上面的列表。'),
                waitingDecisions.map(decisionRow),
              )
            : null,
          answeredDecisions.length
            ? h('details', {class:'discuss-decisions-answered'},
                h('summary', null, `已回答 ${answeredDecisions.length}`),
                h('ul', null, answeredDecisions.map(dq => h('li', {'data-decision':dq.id},
                  chip(dq.id), mdBlock(dq.questionHtml,dq.question,'discuss-decision-question'),
                  h('strong', null, '→ ', ['option', 'text'].filter(key => dq.answer[key]).map((key, i) => [i ? ' — ' : null, mdInline(dq.answer[key + 'Html'],dq.answer[key])])),
                  ' ', reviewChip(dq.answer.review),
                  threadView(dq),
                ))),
              )
            : null,
        ),
        {count:needsDecisions.length, tone:needsDecisions.length ? 'warn' : undefined, className:'discuss-undecided-panel'},
      ));

      if (unconfirmed.length) {
        const queueList = h('div', {class:'discuss-confirm-list'},
          unconfirmed.map(a => {
            const replacement = h('textarea', {'aria-label':`Correct ${a.target}`, placeholder:'输入你的原话或更正内容…'});
            const confirmFn = () => act('confirmations', {target:a.target, state:'confirmed'}, `已确认 ${a.id || a.target}`);
            const formula = a.anchor?.formula;
            const card = h('article', {class:'annotation-card discuss-triage-item discuss-confirm-item'},
              h('div', {class:'discuss-confirm-row'},
                chip(a.id || a.target, 'warn'),
                a.queueKind ? chip(QUEUE_KIND[a.queueKind] || a.queueKind, 'info') : null,
                a.warning ? h('p', {class:'discuss-queue-warning', role:'note'}, '⚠ ', mdInline(a.warningHtml,a.warning)) : null,
                a.queueKind === 'relayed-words' && !formula?.tex ? null : mdBlock(a.bodyHtml,a.body,'discuss-confirm-body'),
                a.quote || formula?.tex ? h('blockquote', {class:'discussion-verbatim discuss-queue-quote', 'data-queue-quote':a.target}, quoteNodes(a.quote, formula)) : null,
                addsNote(a, a.target),
                h('div', {class:'discuss-confirm-actions'},
                  h('button', {type:'button', class:'btn small primary', onclick:confirmFn}, '确认'),
                  h('button', {
                    type:'button',
                    class:'btn small ghost',
                    title:'不是我的意思：撤回（裁定被撤销、回答被清空），历史保留',
                    onclick: () => act('confirmations', {target:a.target, state:'rejected'}, `已拒绝 ${a.id || a.target}`),
                  }, '拒绝 (Reject)'),
                ),
              ),
              h('details', {class:'discuss-correct-fold'},
                h('summary', null, '更正 (Correct)'),
                h('div', {class:'discuss-correct-box'},
                  replacement,
                  h('button', {
                    type:'button',
                    class:'btn small',
                    onclick: () => act('confirmations', {target:a.target, state:'corrected', replacement:replacement.value}, `已更正 ${a.id || a.target}`),
                  }, '保存更正'),
                ),
              ),
            );
            triageItems.push({el:card, confirm:confirmFn, tab:'overview'});
            return card;
          }),
        );
        overviewTab.append(panel(
          'Confirm what was recorded as your words',
          h('div', {class:'discuss-confirm-wrap'},
            h('div', {class:'discuss-confirm-bar'},
              h('span', {class:'muted small'}, '以下内容由 agent 转述或代为记录，请核对是否为你的原意（快捷键 J/K 切换，C 确认）。'),
              h('button', {
                type:'button',
                class:'btn primary small',
                onclick: () => act(`topics/${enc(ctx.arg)}/confirm-all`, {expectedTargets:unconfirmed.map(a => a.target)}, `已确认全部 ${unconfirmed.length} 条记录`),
              }, '确认全部 (Confirm all)'),
            ),
            queueList,
          ),
          {count:unconfirmed.length, tone:'warn', className:'discuss-confirm-panel'},
        ));
      }

      // An older server sends no `review_delegation`: then there is no panel.
      if (d.review_delegation) overviewTab.append(delegatedPanel(d, {act}));

      if (questions.length) {
        overviewTab.append(panel(
          'Agent Questions · 待你回答的问题',
          h('ol', {class:'discuss-questions'},
            questions.map(a => h('li', null,
              h('div', {class:'chips'}, chip(a.id, 'info'), chip(`v${a.version_seq}`)),
              a.anchor?.exact || a.anchor?.formula?.tex ? h('blockquote', {class:'discussion-verbatim'}, quoteNodes(a.anchor.exact, a.anchor.formula)) : null,
              mdBlock(a.bodyHtml,a.body),
              a.warning ? h('p', {class:'discuss-queue-warning', role:'note'}, '⚠ ', mdInline(a.warningHtml,a.warning)) : null,
              addsNote(a, a.id),
              h('div', {class:'actions'},
                h('a', {class:'btn small primary', href:url('discuss-doc', a.doc_id, `?v=${a.version_seq}&ann=${a.id}`)}, '前往回答 →'),
                a.doc_id ? h('button', {type:'button', class:'btn small ghost', onclick: () => openPeek({kind:'doc', docId:a.doc_id, version:a.version_seq, label:`${a.id} · v${a.version_seq}`, href:url('discuss-doc', a.doc_id, `?v=${a.version_seq}&ann=${a.id}`)})}, '侧滑预览') : null,
              ),
            )),
          ),
          {className:'discussion-alert', count:questions.length, tone:'warn'},
        ));
      }

      // An older server sends no `glossary`: then there is no panel.
      if (Array.isArray(d.glossary)) overviewTab.append(glossaryPanel(d.glossary, {act}));

      const overviewGrid = h('div', {class:'discuss-overview-grid'});
      overviewGrid.append(
        d.main_decisions
          ? panel('Current Rulings', methodologyBody(), {count:mainCount, className:'discuss-current-rulings'})
          : panel('Current Rulings', rulings.length ? h('div', {class:'discuss-rulings-list'}, rulings.map(rulingCard)) : emptyState('尚无已确认裁定。'), {count:rulings.length}),
        h('section', {class:'discuss-summaries'},
          summaries.length
            ? summaries.map(doc => h('article', {class:'panel discuss-summary-card'},
                h('header', {class:'panel-head'}, h('span', {class:'discuss-eyebrow'}, 'ACTIVE SUMMARY'), chip(`v${doc.current_version_seq}`, 'info')),
                h('div', {class:'panel-body'},
                  h('h2', null, docLink(doc)),
                  h('p', {class:'meta-line'}, provenance(doc)),
                  h('div', {class:'actions'},
                    h('a', {class:'btn primary small', href:url('discuss-doc', doc.doc_id)}, '阅读与批注'),
                    h('a', {class:'btn small', href:url('discuss-doc', doc.doc_id, `?v=${doc.current_version_seq}&diff=1`)}, '对比版本 Diff'),
                    h('button', {type:'button', class:'btn small ghost', onclick: () => openPeek({kind:'doc', docId:doc.doc_id, label:doc.title, href:url('discuss-doc', doc.doc_id)})}, '侧滑预览'),
                  ),
                ),
              ))
            : panel('Active Summary', emptyState('尚无 Summary。')),
        ),
      );
      overviewTab.append(overviewGrid);

      // Find Box + Topic Comment (compact side-by-side utility row in Overview)
      const results = h('div', {class:'discuss-find-results', 'aria-live':'polite'});
      const search = h('input', {type:'search', 'aria-label':'Find in topic', placeholder:'搜索文档、批注与裁定（按 / 聚焦）…'});
      searchInputRef = search;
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
            const doc = (d.docs || []).find(item => item.file_key === hit.path || item.doc_id === hit.docId);
            const href = doc ? url('discuss-doc', doc.doc_id, hit.versionSeq ? `?v=${hit.versionSeq}` : '') : url('discuss', ctx.arg);
            results.append(h('article', {class:'discuss-find-hit'},
              h('div', {class:'chips'}, chip(hit.type), hit.status ? status(hit.status) : null, hit.versionSeq ? chip(`v${hit.versionSeq}`) : null),
              h('a', {
                href,
                onclick: doc ? e => { e.preventDefault(); openPeek({kind:'doc', docId:doc.doc_id, version:hit.versionSeq, section:hit.sectionPath?.at(-1) || '', label:hit.sectionPath?.join(' / ') || doc.title, href}); } : null,
              }, mathNodes(hit.sectionPath?.join(' / ') || hit.type)),
              mdBlock(hit.excerptHtml,hit.excerpt,'small'),
            ));
          }
          renderMath(results);
        } catch (e) {
          results.textContent = e.message;
        }
      };
      search.addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); runFind(); } });

      const commentBody = h('textarea', {'aria-label':'Comment on the topic', placeholder:'对本议题发表评论或批准意见…'});
      const commentKind = h('select', {'aria-label':'Comment kind'}, h('option', {value:'comment'}, 'comment'), h('option', {value:'approval'}, 'approval'));
      const utilityGrid = h('div', {class:'discuss-utility-grid'},
        panel('Find Box', h('div', {class:'discuss-topic-form'},
          h('div', {class:'discuss-find-row'}, search, h('button', {type:'button', class:'btn small', onclick:runFind}, 'Find')),
          h('label', {class:'field check small'}, versions, ' Include old versions'),
          results,
        )),
        panel('Comment on the topic', h('div', {class:'discuss-topic-form'},
          commentBody,
          h('div', {class:'discuss-comment-actions'},
            commentKind,
            h('button', {
              type:'button',
              class:'btn primary small',
              onclick: () => act(`topics/${enc(ctx.arg)}/comments`, {body:commentBody.value, kind:commentKind.value || 'comment'}, '已发布主题评论'),
            }, 'Publish'),
          ),
          error,
        )),
      );
      overviewTab.append(utilityGrid);

      // ---- Tab 2: Main-Line Map ----
      const mapTab = h('div', {class:'discuss-tab-panel', 'data-tab':'map'});
      mapFullscreenControl = renderMapView({
        project: ctx.project,
        topicId: ctx.arg,
        mapData: d.map || {},
        docs: d.docs || [],
        write,
        reload: () => renderTopic(true),
        onPeek: openPeek,
        onToast: notify,
        state: uiState.mapState,
      });
      mapTab.append(panel(
        'Main-Line Map',
        mapFullscreenControl,
        {count:mapNodes.length, className:'discuss-map-panel'},
      ));
      mermaidFullscreenControl = renderMermaidPanel({
        diagrams:d.diagrams || [],
        state:uiState.mermaidState,
        onCopyMermaid:text => navigator.clipboard.writeText(text),
        onToast:notify,
      });
      mapTab.append(panel(
        'Algorithm Flow',
        mermaidFullscreenControl,
        {count:(d.diagrams || []).length, className:'discuss-mermaid-panel'},
      ));

      const roadmap = d.roadmap || {subjects:[], nodes:[]};
      const roadmapView = roadmap.nodes.length ? renderRoadmap(roadmap) : null;
      if (roadmapView) {
        mapTab.append(panel('Roadmap · 按主题与时间', roadmapView,
          {count:roadmap.nodes.length, className:'discuss-roadmap-panel'}));
      }

      // ---- Tab 3: Rounds Timeline & Documents ----
      const roundsTab = h('div', {class:'discuss-tab-panel', 'data-tab':'rounds'});
      roundsTab.append(panel(
        'Rounds Timeline',
        (d.rounds || []).length
          ? h('div', {class:'discuss-timeline'},
              (d.rounds || []).map(r => h('section', {class:'panel discuss-round-card'},
                h('header', {class:'discuss-round-head'},
                  h('h3', {class:'num'}, `#${r.round_no}`),
                  chip(r.mode),
                  status(r.status),
                  h('span', {class:'meta-line small'}, [r.opened_at, r.closed_at].filter(Boolean).join(' → ')),
                ),
                r.open_note ? h('div', {class:'discuss-round-note'}, 'Topic: ', mdBlock(r.openNoteHtml,r.open_note)) : null,
                r.close_note ? mdBlock(r.closeNoteHtml,r.close_note,'discuss-round-note') : null,
                r.status === 'closed' && (r.docs || []).some(doc => doc.doc_kind === 'summary')
                  ? h('button', {
                      type:'button',
                      class:'btn small',
                      title:'把本轮的总结与项目记录复制到 vault（只由你决定）',
                      onclick: () => {
                        if (typeof window.confirm === 'function' && !window.confirm(`把 Round #${r.round_no} 的总结和 ROADMAP / CONSENSUS / DECISIONS 复制到 vault？`)) return;
                        act(`topics/${enc(ctx.arg)}/rounds/${r.round_no}/promote`, {}, `已提升 Round #${r.round_no} 到 vault`);
                      },
                    }, '提升到 vault (Promote)')
                  : null,
                r.closed_by ? h('div', {class:'chips'}, chip({'user-ui':'由你在界面结束','user':'由你结束','user-comment':'依你的批注结束','relayed':'agent 转述你的话结束'}[r.closed_by] || r.closed_by, r.closed_by === 'relayed' ? 'warn' : 'ok')) : null,
                allDecisions.filter(x => x.round === r.round_no && x.status === 'open').length
                  ? h('p', {class:'muted small'}, `未决定 (carried): ${allDecisions.filter(x => x.round === r.round_no && x.status === 'open').map(x => x.id).join(', ')}`)
                  : null,
                renderMapDiff(r.map_diff),
                (r.docs || []).length
                  ? h('div', {class:'discuss-round-docs'},
                      (r.docs || []).map(doc => h('div', {class:'discuss-round-doc-item'},
                        chip(doc.doc_kind),
                        docLink(doc),
                        h('button', {type:'button', class:'btn small ghost', onclick: () => openPeek({kind:'doc', docId:doc.doc_id, label:doc.title, href:url('discuss-doc', doc.doc_id)})}, '预览'),
                      )),
                    )
                  : null,
                (r.replies || []).length
                  ? h('div', {class:'discuss-round-replies'},
                      (r.replies || []).map(reply => h('article', {class:'discuss-reply-item'},
                        mdBlock(reply.bodyHtml,reply.body),
                        replyRefs(reply, ctx.project, d.docs || [], openPeek),
                      )),
                    )
                  : null,
                (r.rulings || []).map(rulingCard),
              )),
            )
          : emptyState('尚无轮次记录。'),
        {count:(d.rounds || []).length},
      ));

      roundsTab.append(panel(
        'Reports',
        table(
          ['#','Report Title','Version','Model / Author','Dispatcher','Action'],
          reports.map((doc, i) => [
            h('span', {class:'num'}, String(i + 1).padStart(2, '0')),
            docLink(doc),
            chip(`v${doc.current_version_seq}`),
            doc.provenance?.author_model || doc.provenance?.author_type || '—',
            doc.provenance?.dispatcher || '—',
            h('div', {class:'actions'},
              h('button', {type:'button', class:'btn small ghost', onclick: () => openPeek({kind:'doc', docId:doc.doc_id, label:doc.title, href:url('discuss-doc', doc.doc_id)})}, '预览'),
              h('a', {class:'btn small', href:url('discuss-doc', doc.doc_id)}, '阅读 →'),
            ),
          ]),
          {className:'discuss-reports-table', empty:'尚无 Reports。'},
        ),
        {count:reports.length},
      ));

      roundsTab.append(panel(
        'Notes',
        notes.length
          ? h('div', {class:'discuss-notes-grid'},
              notes.map(doc => h('article', {class:'discuss-note-card'},
                chip('NOTE'),
                h('h3', null, docLink(doc)),
                h('p', {class:'meta-line'}, chip(`v${doc.current_version_seq}`), provenance(doc)),
                h('button', {type:'button', class:'btn small ghost', onclick: () => openPeek({kind:'doc', docId:doc.doc_id, label:doc.title, href:url('discuss-doc', doc.doc_id)})}, '侧滑预览'),
              )),
            )
          : emptyState('尚无 Notes。'),
        {count:notes.length},
      ));

      const approvalSummary = h('textarea', {'aria-label':'Approval summary', placeholder:'记录本轮批准结论…'});
      const approvalErr = h('p', {role:'alert'});
      const approvalForm = h('div', {class:'discuss-approval-form'},
        approvalSummary,
        h('button', {
          type:'button',
          class:'btn primary small',
          onclick: async () => {
            try {
              approvalErr.textContent = '';
              await write(`rounds/${enc(ctx.arg)}/approve`, {summary:approvalSummary.value});
              notify('已记录本轮批准');
              await renderTopic(true);
            } catch (e) {
              approvalErr.textContent = e.message || String(e);
            }
          },
        }, '批准本轮'),
        approvalErr,
      );
      roundsTab.append(h('div', {class:'discuss-round-panels'},
        panel('Methodology Decisions', methodologyBody(), {count:mainCount, className:'discuss-main-panel'}),
        panel('Round Approvals',
          h('div', null,
            (d.approvals || []).length
              ? h('ol', {class:'discuss-approvals'}, (d.approvals || []).map(a => h('li', null, h('strong', null, a.approved_by), h('time', {class:'muted small'}, a.created_at), mdBlock(a.summaryHtml,a.summary))))
              : emptyState('尚无批准记录。'),
            approvalForm,
          ),
        ),
      ));

      // ---- Tab 4: Feedback Triage Queue ----
      const feedbackTab = h('div', {class:'discuss-tab-panel', 'data-tab':'feedback'});
      const feedbackCards = [];
      const fbFilterDefs = [
        ['all', `全部 ${openFeedback.length}`],
        ['agent', `待 Agent ${openFeedback.filter(a => a.awaiting === 'agent').length}`],
        ['user', `待你处理 ${openFeedback.filter(a => a.awaiting === 'user').length}`],
        ['carried', `跨版本携带 ${openFeedback.filter(a => a.carried_from_version).length}`],
      ];
      const fbFilterBtns = new Map();
      const applyFbFilter = next => {
        uiState.feedbackFilter = next;
        for (const [k, b] of fbFilterBtns) b.setAttribute('aria-pressed', String(k === next));
        for (const {a, card} of feedbackCards) {
          const show = next === 'all'
            || (next === 'agent' && a.awaiting === 'agent')
            || (next === 'user' && a.awaiting === 'user')
            || (next === 'carried' && Boolean(a.carried_from_version));
          setHidden(card, !show);
        }
      };
      const fbSeg = h('div', {class:'segmented discuss-fb-filters', role:'group', 'aria-label':'Filter feedback'},
        fbFilterDefs.map(([k, label]) => {
          const btn = h('button', {type:'button', 'aria-pressed':String(k === uiState.feedbackFilter), onclick: () => applyFbFilter(k)}, label);
          fbFilterBtns.set(k, btn);
          return btn;
        }),
      );
      const groups = new Map();
      const feedbackDocs = new Map((d.docs || []).map(doc => [doc.doc_id, doc]));
      for (const a of openFeedback) {
        const key = a.doc_id || a.target || 'topic';
        if (!groups.has(key)) groups.set(key, []);
        groups.get(key).push(a);
      }
      const fbGroupsNode = openFeedback.length
        ? h('div', {class:'discuss-fb-groups'},
            [...groups].map(([key, items]) => h('section', {class:'discuss-fb-group'},
              h('h3', null, mdInline(feedbackDocs.get(key)?.titleHtml,feedbackDocs.get(key)?.title || key)),
              [...new Set(items.map(a => a.status))].map(st => h('div', {class:'discuss-fb-status-group'},
                h('h4', null, status(st)),
                items.filter(a => a.status === st).map(a => {
                  const card = h('article', {class:'annotation-card discuss-triage-item', id:a.id},
                    h('div', {class:'discuss-fb-card-head'},
                      h('a', {class:'num', href:jump(a)}, a.id),
                      a.awaiting ? chip(a.awaiting === 'agent' ? '待 Agent' : '待你处理', a.awaiting === 'user' ? 'warn' : 'info') : null,
                      a.carried_from_version ? chip(`carried from v${a.carried_from_version}`, 'warn') : null,
                      a.attribution ? chip(a.attribution === 'marked' ? 'by user 标记' : '未标记 · 推定为你', a.attribution === 'marked' ? 'info' : 'warn') : null,
                      h('div', {class:'discuss-fb-card-actions'},
                        a.doc_id ? h('button', {type:'button', class:'btn small ghost', onclick: () => openPeek({kind:'doc', docId:a.doc_id, version:a.version_seq, label:`${a.id} · v${a.version_seq}`, href:jump(a)})}, '侧滑预览') : null,
                        h('a', {class:'btn small', href:jump(a)}, '定位 →'),
                      ),
                    ),
                    mdBlock(a.bodyHtml,a.body),
                    a.author_type === 'user' && a.kind !== 'agent_question'
                      ? h('div', {class:'discuss-fb-handle'},
                          h('button', {type:'button', class:'btn small ghost', 'data-handle':a.id, title:'已在别处处理：不再算作等待 agent，可随时重新打开', onclick: () => act(`annotations/${enc(a.id)}/handled`, {handled:true}, `已标记 ${a.id} 为已处理`)}, 'Mark as handled'),
                        )
                      : null,
                  );
                  feedbackCards.push({a, card});
                  triageItems.push({el:card, confirm:null, tab:'feedback'});
                  return card;
                }),
              )),
            )),
          )
        : emptyState('所有反馈已闭环！');
      // Per round: mark all of the user's items that still wait for the agent as handled.
      const handleRounds = (d.handle_rounds || []).filter(r => (r.waiting || []).length);
      const roundHandleBar = handleRounds.length
        ? h('div', {class:'discuss-fb-round-handle'},
            handleRounds.map(r => h('button', {
              type:'button',
              class:'btn small ghost',
              'data-handle-round':String(r.round),
              title:'这一轮你的批注都已在别处处理',
              onclick: () => act(`topics/${enc(ctx.arg)}/handled`, {round:r.round, handled:true, expectedIds:r.waiting}, `已标记 Round #${r.round} 的 ${r.waiting.length} 条为已处理`),
            }, `Mark round #${r.round} as handled (${r.waiting.length})`)),
          )
        : null;
      const handledList = (d.handled_feedback || []).length
        ? h('details', {class:'discuss-fb-handled'},
            h('summary', null, `Handled by you (${d.handled_feedback.length})`),
            h('ul', null, d.handled_feedback.map(a => h('li', {'data-handled':a.id},
              h('a', {class:'num', href:jump(a)}, a.id), ' ',
              h('span', {class:'discussion-verbatim small'}, mdInline(a.handledExcerptHtml,a.body)), ' ',
              h('button', {type:'button', class:'btn small ghost', onclick: () => act(`annotations/${enc(a.id)}/handled`, {handled:false}, `已重新打开 ${a.id}`)}, 'Reopen'),
            ))),
          )
        : null;
      feedbackTab.append(panel('Open Feedback', h('div', null, fbSeg, roundHandleBar, fbGroupsNode, handledList), {count:openFeedback.length}));
      applyFbFilter(uiState.feedbackFilter);

      // ---- Workbench Header + Apple Segmented Tabs ----
      const tabPanels = {overview:overviewTab, map:mapTab, rounds:roundsTab, feedback:feedbackTab};
      const tabButtons = new Map();
      const tabDefs = [
        // Counted as the user's work only: items waiting for the agent are left out.
        ['overview', '总览', d.needs_you ? d.needs_you.count : unconfirmed.length + questions.length + needsDecisions.length],
        ['map', '主线地图', mapNodes.length],
        ['rounds', '轮次与文档', (d.rounds || []).length],
        ['feedback', '反馈队列', openFeedback.filter(a => a.awaiting === 'user').length],
      ];
      function selectTab(next) {
        if (!tabPanels[next]) return;
        if (next !== 'map') {
          mapFullscreenControl?.setFullscreen(false);
          mermaidFullscreenControl?.setFullscreen(false);
        }
        uiState.tab = next;
        uiState.triageIdx = -1;
        store.set(tabKey, next);
        for (const [k, p] of Object.entries(tabPanels)) setHidden(p, k !== next);
        if (next === 'map') roadmapView?.measure();
        for (const [k, btn] of tabButtons) {
          btn.setAttribute('aria-pressed', String(k === next));
          btn.setAttribute('aria-selected', String(k === next));
        }
      }
      activeTabSetter = selectTab;

      const tabBar = h('div', {class:'segmented discuss-tabs', role:'tablist', 'aria-label':'Topic views'},
        tabDefs.map(([key, label, cnt]) => {
          const btn = h('button', {
            type:'button',
            role:'tab',
            'data-tab-btn': key,
            'aria-pressed': String(key === uiState.tab),
            'aria-selected': String(key === uiState.tab),
            onclick: () => selectTab(key),
          }, label, cnt ? h('span', {class:'count'}, String(cnt)) : null);
          tabButtons.set(key, btn);
          return btn;
        }),
      );

      const closeRoundFold = openRound
        ? (() => {
            const noteInput = h('input', {type:'text', 'aria-label':'Close round note', placeholder:'本轮结束说明（可选）…'});
            const carried = allDecisions.filter(x => x.round === openRound.round_no && x.status === 'open');
            return h('details', {class:'discuss-close-round'},
              h('summary', {class:'btn small'}, `结束 Round #${openRound.round_no}`),
              h('div', {class:'discuss-close-round-pop panel'},
                carried.length ? h('p', {class:'muted small'}, `仍有 ${carried.length} 项未决定，将带到下一轮：${carried.map(x => x.id).join(', ')}`) : null,
                noteInput,
                h('button', {
                  type:'button',
                  class:'btn primary small',
                  onclick: () => act(`topics/${enc(ctx.arg)}/rounds/close`, {note:noteInput.value}, `已结束 Round #${openRound.round_no}`),
                }, '确认结束本轮'),
              ),
            );
          })()
        : null;

      const headerActions = h('div', {class:'discuss-workbench-actions'},
        h('button', {
          type:'button',
          class:'btn small ghost',
          title:'Find in topic (/)',
          onclick: () => { selectTab('overview'); searchInputRef?.focus?.(); },
        }, icon('search'), 'Find', h('kbd', null, '/')),
        closeRoundFold,
      );

      const latestPanel = briefPanel(d, {url, docHref: id => url('discuss-doc', id)});
      const head = h('div', {class:'discuss-workbench-head'},
        pageHead({
          crumbs: [...crumbs, {label:ctx.arg}],
          title: mdInline(d.titleHtml,d.title),
          chips: [status(d.status), openRound ? chip(`Round #${openRound.round_no} · ${openRound.mode}`, 'info') : null],
          meta: [
            chip(`Summary v${summaries[0]?.current_version_seq || '—'}`),
            chip(`${reports.length} reports`),
            chip(`${(d.annotations || []).filter(a => a.status === 'open').length} open annotations`),
            chip(`${(d.linked_decisions || []).length} linked decisions`),
          ],
        }),
        latestPanel,
        h('div', {class:'discuss-workbench-bar'}, tabBar, headerActions),
      );

      const stage = h('div', {class:'discuss-stage'}, overviewTab, mapTab, roundsTab, feedbackTab);
      workbenchBody.append(stage, peekDrawer);
      node.append(head, workbenchBody);
      renderMath(node).then(() => roadmapView?.measure());
      roadmapView?.measure();
      selectTab(uiState.tab);
      if (uiState.peek) openPeek(uiState.peek);
      if (silent && typeof window.scrollTo === 'function') window.scrollTo(0, savedScroll);
    }

    // Keyboard shortcuts: / Find, 1-4 tabs, J/K triage nav, C confirm, Esc close peek.
    document.addEventListener('keydown', e => {
      if (!node.isConnected) return;
      if (e.isComposing || e.keyCode === 229 || e.ctrlKey || e.metaKey || e.altKey) return;
      const tag = e.target?.tagName || '';
      if (e.key === 'Escape') {
        if (uiState.peek) {
          closePeekRef?.();
          e.preventDefault();
        } else if (mapFullscreenControl?.isFullscreen()) {
          mapFullscreenControl.setFullscreen(false);
          e.preventDefault();
        } else if (mermaidFullscreenControl?.isFullscreen()) {
          mermaidFullscreenControl.setFullscreen(false);
          e.preventDefault();
        } else if (['INPUT','TEXTAREA','SELECT'].includes(tag)) {
          e.target.blur?.();
        }
        return;
      }
      if (['INPUT','TEXTAREA','SELECT'].includes(tag)) {
        return;
      }
      if (e.key === '/') { e.preventDefault(); activeTabSetter?.('overview'); searchInputRef?.focus?.(); }
      else if (e.key === '1') activeTabSetter?.('overview');
      else if (e.key === '2') activeTabSetter?.('map');
      else if (e.key === '3') activeTabSetter?.('rounds');
      else if (e.key === '4') activeTabSetter?.('feedback');
      else if (e.key === 'j' || e.key === 'J') {
        if (visibleTriage().length) { e.preventDefault(); setTriageIndex(uiState.triageIdx + 1); }
      } else if (e.key === 'k' || e.key === 'K') {
        if (visibleTriage().length) { e.preventDefault(); setTriageIndex(uiState.triageIdx - 1); }
      } else if ((e.key === 'c' || e.key === 'C') && uiState.triageIdx >= 0) {
        const current = visibleTriage()[uiState.triageIdx];
        if (current?.confirm) { e.preventDefault(); current.confirm(); }
      }
    }, {signal: abort.signal});

    if (typeof MutationObserver === 'function') {
      const obs = new MutationObserver(() => {
        if (!node.isConnected) { abort.abort(); obs.disconnect(); }
      });
      obs.observe(document.body, {childList:true, subtree:true});
    }

    await renderTopic(false);
  } else if(ctx.kind==='document') {
    let gen=0;
    let outlineHidden = Boolean(store.get('discuss.doc.outlineHidden', false));
    async function load() {
      const token=++gen;
      const d=(await ctx.api(base+'/docs/'+enc(ctx.arg),ctx.params.get('v')?{version:ctx.params.get('v')}:{})).data;
      if(token!==gen)return;
      clear(node);
      const archived=d.versionSeq<d.current_version_seq;
      const diffSlot=h('div',{class:'discussion-diff-slot'});
      const toggleDiff=()=>{const existing=diffSlot.querySelector?.('.discussion-diff');if(existing){existing.remove();return;}diffView(ctx,d,diffSlot).catch(e=>{diffError.textContent=e.message||String(e);});};
      const diffError=h('p',{role:'alert'});
      const versions=h('select',{'aria-label':'Version',onchange:e=>{window.location.hash=url('discuss-doc',d.doc_id,'?v='+e.target.value);}},d.versions.map(v=>h('option',{value:v.version_seq,selected:v.version_seq===d.versionSeq},`v${v.version_seq} (${v.source==='external_edit'?`你的直接编辑 · ${v.annotation_count||0} 条`:v.version_seq===d.current_version_seq?'当前':'历史只读'})`)));

      const content=prose(d.html,'discussion-document panel');
      const outlineItems=[];
      if(content.querySelectorAll){
        let hIdx=0;
        for(const el of content.querySelectorAll('h2, h3')){
          if(!el.id)el.id=`discuss-h-${++hIdx}`;
          outlineItems.push({id:el.id,text:el.textContent,level:el.tagName==='H3'?3:2,el});
        }
      }
      // Decisions linked to this document: each card right after the heading its link
      // names, or at the top of the document (with a note) when the link names no section
      // or the heading is not found. Cards inside the document are skipped by the
      // annotator (`data-annotate-skip`). An older server sends no `decisions`.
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
      const headings=content.querySelectorAll?[...content.querySelectorAll('h1,h2,h3,h4,h5,h6')]:[];
      const decisionCards=new Map(), topCards=[];
      for(const dq of Array.isArray(d.decisions)?d.decisions:[]){
        const heading=sectionHeading(headings,dq.linkSection);
        const placed=heading&&typeof heading.after==='function';
        const note=placed?null:dq.linkSection?`§${dq.linkSection} 未在本文档中找到，此决定显示在文档开头。`:'链接未指明章节，此决定显示在文档开头。';
        const card=decisionCard(dq,{act:decisionAct,topic:d.round_id,note});
        decisionCards.set(dq.id,card);
        const slot=h('div',{class:'discuss-doc-decision','data-annotate-skip':'','data-decision-slot':dq.id},card);
        if(placed)heading.after(slot);else topCards.push(slot);
      }
      const topDecisions=topCards.length||decisionCards.size?h('section',{class:'discuss-doc-decisions-top','aria-label':'Decisions'},decisionError,topCards):null;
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
      ));
      if(archived)node.append(h('aside',{class:'discussion-banner discussion-archived'},`正在浏览历史版本 v${d.versionSeq} 的只读快照及原批注`,h('a',{class:'btn small',href:url('discuss-doc',d.doc_id)},`返回最新版 v${d.current_version_seq}`)));
      const prev=d.previousVersionBanner;
      if(!archived&&prev?.openCount>0)node.append(h('aside',{class:'discussion-banner'},h('a',{href:url('discuss-doc',d.doc_id,`?v=${prev.versionSeq}`)},`查看上一版 v${prev.versionSeq}（含 ${prev.openCount} 条历史未闭环批注）→`),h('button',{type:'button',class:'btn small',onclick:toggleDiff},`对比 v${prev.versionSeq} ↔ v${d.versionSeq}`)));
      if(d.carriedOpen?.length)node.append(panel('Carried forward',h('ul',{class:'discuss-carried-list'},d.carriedOpen.map(a=>h('li',null,h('a',{class:'num',href:url('discuss-doc',a.doc_id,`?v=${a.version_seq}&ann=${a.id}`)},`${a.id} · v${a.version_seq}`),h('p',{class:'discussion-verbatim'},a.body)))),{count:d.carriedOpen.length,tone:'warn'}));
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
      const section=ctx.params.get('section');if(section)setTimeout(()=>outlineItems.find(o=>o.text.startsWith(section))?.el.scrollIntoView(),0);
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
  return {node,title:'Discussions'};
}
