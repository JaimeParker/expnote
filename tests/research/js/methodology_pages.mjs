// The methodology pages (spec 6.1-6.4) from API payloads (PAGES_PAYLOAD): the plans
// dashboard's Methodology section, the methodology page, a topic page, a document page, a
// record's page and a markdown source; the bodies every act sends; a stale card is
// reloaded, never sent again; old hashes move to the new routes. Each page renders the
// payload as this server sends it and with the newer keys removed (an older server).
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const {installDom,toHtml}=await import('./dom_shim.mjs');
installDom();
const {PAGES}=await import('/research/pages.js');
const {redirectHash}=await import('/research/nav.js');
const P=JSON.parse(readFileSync(process.env.PAGES_PAYLOAD,'utf8'));
const {bodies,ids}=P;
const clone=(x)=>JSON.parse(JSON.stringify(x));
const settle=()=>new Promise((r)=>setTimeout(r,0));
const safe=(node)=>assert.doesNotMatch(toHtml(node),/\[object (?:Object|HTMLElement)\]|>undefined<|>null</);
const byAttr=(root,name,value)=>root.query((e)=>e.getAttribute&&e.getAttribute(name)===value);
const button=(root,act,option)=>root.query((e)=>e.tagName==='BUTTON'&&e.getAttribute('data-act')===act&&(option===undefined||e.getAttribute('data-option')===option))[0];

// ---- old hashes (6.1)
assert.equal(redirectHash('#/p/mockid/discussions'),'#/p/mockid/methodology');
// The plans dashboard was the project home: its filtered hash opens Plans; the bare hash stays.
assert.equal(redirectHash('#/p/mockid?status=closed'),'#/p/mockid/plans?status=closed');
assert.equal(redirectHash('#/p/mockid'),null);
assert.equal(redirectHash('#/p/mockid/discuss/toy?tab=map'),'#/p/mockid/methodology/topic/toy');
assert.equal(redirectHash('#/p/mockid/discuss/toy?tab=map&ref=11'),'#/p/mockid/methodology/topic/toy?ref=11');
assert.equal(redirectHash('#/p/mockid/discuss-doc/DOC-0001?v=2&ann=ANN-0003&diff=1'),'#/p/mockid/methodology/doc/DOC-0001?v=2&ann=ANN-0003&diff=1');
assert.equal(redirectHash('#/p/mockid/discuss-doc/DOC-0001?v=2&dq=DQ-0004'),'#/p/mockid/m/DQ-0004');
// An old link to an annotation lands on the annotation's record page.
assert.equal(redirectHash('#/p/mockid/discuss/toy#ANN-0001'),'#/p/mockid/m/ANN-0001');
assert.equal(redirectHash('#/p/mockid/discuss/toy?tab=map#ANN-0001'),'#/p/mockid/m/ANN-0001');
assert.equal(redirectHash('#/p/mockid/discuss-doc/DOC-0001#ANN-0002'),'#/p/mockid/m/ANN-0002');
assert.equal(redirectHash('#/p/mockid/discuss/toy#section'),'#/p/mockid/methodology/topic/toy','another fragment is dropped');
for(const fresh of ['#/p/mockid/methodology','#/p/mockid/methodology/topic/toy','#/p/mockid/m/DSN-0001','#/p/mockid/decision/3','#/','#section'])assert.equal(redirectHash(fresh),null,fresh);

// ---- the plans dashboard: three counts with links (6.4)
async function home(payload){
  const api=async(path)=>{
    const name=path.split('?')[0].split('/').pop();
    assert.ok(payload[name],`unexpected request ${path}`);
    return payload[name];
  };
  const ctx={project:'mockid',params:new URLSearchParams(),api,state:{homeLayout:'default',projects:[{id:'mockid',name:'Invented Project'}]}};
  return (await PAGES.plans(ctx)).node;
}
let node=await home(bodies);
safe(node);
const center=node.byClass('col-mid')[0];
const order=center.children.map((c)=>(c.attrs.class||'').split(/\s+/).find((k)=>k.endsWith('-panel')));
assert.deepEqual(order.slice(0,2),['plans-panel','methodology-panel'],`center column: ${order}`);
const section=node.byClass('methodology-panel')[0];
const queue=bodies.home.data.methodology.queue;
assert.equal(queue.count,5);
assert.equal(queue.blueprintProposals,1);
const counts=section.byClass('m-home-counts')[0].byTag('li').map((li)=>li.textContent);
assert.deepEqual(counts,[`${queue.blueprintProposals} Blueprint 待批提案`,`${queue.rulingTexts} Ruling 待批文字`,`${queue.openDecisions} 待你决定的 Decision`,`${queue.reviewDecisions} 待重看的 Decision`]);
assert.ok(section.byTag('a').every((a)=>a.getAttribute('href')==='#/p/mockid/methodology'));
assert.equal(section.byClass('method-topic').length,0,'only the counts');
// A server older than the queue: one entry per topic, linking to the new topic page.
const noQueue=clone(bodies);
delete noQueue.home.data.methodology.queue;
node=await home(noQueue);
const topicEntry=node.byClass('methodology-panel')[0].byClass('method-topic')[0];
assert.ok(topicEntry.byTag('a')[0].getAttribute('href').startsWith('#/p/mockid/methodology/topic/'));
// Older still: no section.
const old=clone(bodies);
delete old.home.data.methodology;
node=await home(old);
assert.equal(node.byClass('methodology-panel').length,0);

// ---- the methodology page (6.2)
let ctx,calls;
async function fresh(payload=P.page,{fail}={}){
  calls={get:0,posts:[]};
  ctx={
    project:'mockid',arg:'',params:new URLSearchParams(),
    api:async(path)=>{assert.equal(path,'/projects/mockid/methodology');calls.get+=1;return clone(payload);},
    post:async(path,body)=>{
      calls.posts.push([path,body]);
      if(fail){const e=new Error(fail.message);Object.assign(e,fail);throw e;}
      return {ok:true,data:{}};
    },
  };
  const view=await PAGES.methodology(ctx);
  assert.ok(['Methodology','方法论'].includes(view.title),`page title ${view.title}`);
  return view.node;
}
const page=P.page.data;
node=await fresh();
safe(node);
// The queue: the waiting blueprint proposal, the merge (one item for it and its retire
// texts), the draft, the open and the reviewed.
const q=node.byClass('m-queue-panel')[0];
assert.deepEqual(q.byTag('li').map((li)=>li.getAttribute('data-id')),['blueprint',ids.merge,ids.draft,ids.open,ids.review]);
const blueprintItem=byAttr(q,'data-queue','blueprint-proposal')[0];
assert.ok(blueprintItem,'a waiting blueprint proposal is in the queue');
assert.equal(blueprintItem.getAttribute('data-id'),'blueprint');
assert.equal(blueprintItem.byTag('a')[0].getAttribute('href'),'#/p/mockid/methodology/blueprint');
assert.ok(blueprintItem.textContent.includes('Invented waiting blueprint reason.'));
// Rulings by set; the merge's card with its buttons; the retire texts without.
assert.deepEqual(node.byClass('m-ruling-set').map((s)=>s.getAttribute('data-set')),['subject','constraints','main-line','evaluation']);
const card=(id)=>byAttr(node,'data-ruling',id)[0];
const merge=card(ids.merge);
assert.ok(merge.attrs.class.includes('is-draft'),'a new Ruling is a draft');
assert.ok(merge.byClass('m-merges')[0].textContent.includes(ids.olds[0]));
for(const id of ids.olds){
  const retire=card(id);
  assert.equal(retire.query((e)=>e.tagName==='BUTTON').length,0,'no buttons on a merged retire text');
  assert.equal(retire.byClass('m-merged-into')[0].textContent,`随 ${ids.merge} 的合并一起批准`);
}
// The cockpit head: each status light counts what the payload carries, and its tone says
// red a warning, amber waiting for the user, an advisory, green settled, dark nothing.
{
  const cells=node.byClass('ann-cell');
  const cell=(key)=>cells.find((c)=>c.getAttribute('data-key')===key);
  const n=(key)=>Number(cell(key).byClass('ann-count')[0].textContent);
  const tone=(key)=>cell(key).getAttribute('data-tone');
  // A light is a button exactly when the section it counts is on the page.
  const sectionOf={waiting:'queue',proposed:(page.agreements||[]).some((a)=>a.status==='proposed')||!Array.isArray(page.glossary)?'agreements':'glossary'};
  for(const c of cells){
    const key=c.getAttribute('data-key');
    const there=byAttr(node,'data-section',sectionOf[key]||key).length>0;
    assert.equal(c.tagName,there?'BUTTON':'DIV',key);
  }
  // The state is said in words too, not by colour alone.
  for(const c of cells)assert.equal(c.query((e)=>e.getAttribute&&e.getAttribute('data-tone-word')!==null)[0].getAttribute('data-tone-word'),c.getAttribute('data-tone'));
  assert.equal(n('waiting'),page.queue.count);
  assert.equal(tone('waiting'),page.queue.count?'warn':'off');
  const proposed=[...(page.agreements||[]),...(page.glossary||[])].filter((x)=>x.status==='proposed').length;
  assert.equal(n('proposed'),proposed);
  assert.equal(tone('proposed'),proposed?'warn':'off');
  assert.equal(n('risks'),page.risks.length);
  assert.equal(tone('risks'),page.risks.some((r)=>r.status==='realized')?'bad':(page.risks.length?'info':'off'));
  assert.equal(n('questions'),page.questions.length);
  assert.equal(tone('questions'),page.questions.length?'info':'off');
  const dec=page.decisions;
  const total=dec.open.length+dec.review.length+(dec.agentDefault||[]).length+dec.decided.reduce((k,g)=>k+g.decisions.length,0);
  assert.equal(n('decisions'),total);
  assert.equal(tone('decisions'),dec.open.length+dec.review.length?'warn':(total?'ok':'off'));
  // The index: the sections in reading order, each one on the page under its key; the ruling
  // sets under Rulings, each in its own lane colour.
  const idx=node.byClass('sec-index')[0];
  const keys=idx.byClass('sec-index-item').filter((b)=>!b.attrs.class.includes('sec-index-sub')).map((b)=>b.getAttribute('data-section'));
  const expected=['queue','topics','rulings','decisions','questions','risks',
    ...((page.requestedPlans||[]).length?['requestedPlans']:[]),
    ...(Array.isArray(page.agreements)?['agreements']:[]),...(Array.isArray(page.glossary)?['glossary']:[])];
  assert.deepEqual(keys,expected);
  for(const key of keys)assert.equal(byAttr(node,'data-section',key).filter((e)=>e.getAttribute('id')===`sec-${key}`).length,1,key);
  assert.deepEqual(idx.byClass('sec-index-sub').map((b)=>b.getAttribute('data-sub')),page.rulings.sets.map((s)=>s.key));
  node.byClass('m-ruling-set').forEach((s,i)=>assert.equal(s.getAttribute('data-lane'),String(i%8)));
  // The page's CSP refuses style attributes: nothing on the page carries one.
  assert.equal(node.query((e)=>e.getAttribute&&e.getAttribute('style')!==null).length,0,'no inline style');
}
// The instruments' measures go through the CSSOM (the CSP refuses style attributes): the ring
// holds the closed share, each set's segment its weight in rulings in force.
{
  const make=document.createElement;
  document.createElement=(tag)=>{const el=make.call(document,tag);el.style.setProperty=(k,v)=>{el.style[k]=v;};return el;};
  let measured;
  try{measured=await fresh();}finally{document.createElement=make;}
  const dec=page.decisions;
  const closed=(dec.agentDefault||[]).length+dec.decided.reduce((k,g)=>k+g.decisions.length,0);
  const total=closed+dec.open.length+dec.review.length;
  assert.equal(measured.byClass('ring')[0].style['--share'],(total?closed/total:0).toFixed(3));
  const weights=page.rulings.sets.map((s)=>(s.rulings||[]).filter((r)=>!r.draft).length).filter(Boolean).map(String);
  assert.deepEqual(measured.byClass('segments')[0].byTag('i').map((i)=>i.style['flex-grow']),weights);
}
// A light whose section is not on the page is no button: no requested plans, no panel.
{
  const none=clone(P.page);
  none.data.requestedPlans=[];
  const view=await PAGES.methodology({...ctx,api:async()=>clone(none)});
  const cell=view.node.byClass('ann-cell').find((c)=>c.getAttribute('data-key')==='requestedPlans');
  assert.equal(cell.tagName,'DIV');
  assert.equal(cell.getAttribute('data-tone'),'off');
  assert.equal(typeof view.dispose,'function','the page lets go of its window listeners');
  view.dispose();
}
// A decided option whose text only repeats its label is said once.
{
  const same=clone(P.page);
  const group=same.data.decisions.decided.find((g)=>(g.decisions||[]).length);
  const d=group.decisions[0];
  d.chosen={label:'Same words',text:'Same words'};
  const one=await fresh(same);
  const summary=byAttr(one,'data-decision',d.id)[0].byTag('summary')[0].textContent;
  assert.equal(summary.split('Same words').length-1,1,summary);
  node=await fresh();
}
{
  const {led}=await import('/research/ui.js');
  assert.equal(led('warn').getAttribute('data-tone'),'warn');
  assert.equal(led('nonsense').getAttribute('data-tone'),'off','an unknown tone is a dark light');
  assert.equal(led().getAttribute('aria-hidden'),'true');
}
const mergeData=page.rulings.sets[0].rulings.find((r)=>r.id===ids.merge);
button(merge,'approve').dispatch('click');
await settle();
assert.deepEqual(calls.posts.at(-1),[`/projects/mockid/methodology/rulings/${ids.merge}/approve`,{shown:{
  textId:mergeData.pending.textId,action:'create',body:'Merged ruling text.',reason:'Placeholder reason.',proposedIn:mergeData.pending.proposedIn,merges:ids.olds,text:null}}]);
assert.equal(calls.get,2,'reloaded after the act');
node=await fresh();
assert.ok(card(ids.draft).attrs.class.includes('is-draft'));
button(card(ids.draft),'reject').dispatch('click');
await settle();
assert.ok(calls.posts.at(-1)[0].endsWith(`/rulings/${ids.draft}/reject`));
assert.equal(calls.posts.at(-1)[1].words,undefined,'nothing typed: no words');
// Reject with a sentence typed in the card's words field: sent as typed.
node=await fresh();
const rejectWords=card(ids.draft).byClass('m-words-field')[0];
assert.ok(rejectWords,'a words field on a pending Ruling');
rejectWords.byTag('textarea')[0].value='Invented reason for rejecting.';
button(card(ids.draft),'reject').dispatch('click');
await settle();
assert.equal(calls.posts.at(-1)[1].words,'Invented reason for rejecting.');
assert.ok(calls.posts.at(-1)[1].shown,'with what the card showed');

// The open Decision: the original choices and a built-in response with feedback.
const decision=(id)=>byAttr(node,'data-decision',id)[0];
const open=decision(ids.open);
assert.equal(open.byClass('m-will-supersede')[0].textContent,`回答后将取代 ${ids.first}`);
const openData=page.decisions.open.find((d)=>d.id===ids.open);
const shownOpen={version:openData.version,status:'open',question:'Open placeholder?',chosen:null,
  options:[{label:'a',text:'Placeholder option a'},{label:'b',text:'Placeholder option b'}],willSupersede:[ids.first]};
button(open,'answer','b').dispatch('click');
await settle();
assert.deepEqual(calls.posts.at(-1),[`/projects/mockid/methodology/decisions/${ids.open}/answer`,{option:'b',shown:shownOpen}]);
node=await fresh();
const typed=decision(ids.open).byClass('m-words-field')[0];
assert.equal(typed.byTag('summary')[0].textContent,'写一句再选');
typed.byTag('textarea')[0].value='Invented sentence typed.';
button(decision(ids.open),'answer','a').dispatch('click');
await settle();
assert.deepEqual(calls.posts.at(-1)[1],{option:'a',shown:shownOpen,words:'Invented sentence typed.'});

node=await fresh();
const feedbackCard=decision(ids.open);
const feedbackField=feedbackCard.byClass('m-words-field')[0];
const other=button(feedbackCard,'request-options');
assert.equal(other.textContent,'以上选项都不合适');
other.dispatch('click');
await settle();
assert.equal(calls.posts.length,0,'selecting the built-in response requires words');
assert.ok(feedbackField.hasAttribute('open'),'the button opens the existing words field');
const feedback='  Neither option fits.\nPlease offer another.  ';
feedbackField.byTag('textarea')[0].value=feedback;
other.dispatch('click');
await settle();
assert.deepEqual(calls.posts.at(-1),[
  `/projects/mockid/methodology/decisions/${ids.open}/request-options`,
  {shown:shownOpen,words:feedback},
]);

// Under review: keep, change, reopen, each with the card's shown.
node=await fresh();
const review=decision(ids.review);
assert.ok(review.textContent.includes('Placeholder review reason.'));
assert.ok(review.byClass('m-finding')[0].textContent.includes('Placeholder finding.'));
const reviewData=page.decisions.review[0];
const shownReview={version:reviewData.version,status:'review',question:'Reviewed placeholder?',chosen:'a',
  options:shownOpen.options,willSupersede:[]};
for(const [act,option,body] of [['keep',undefined,{shown:shownReview}],['change','b',{option:'b',shown:shownReview}],['reopen',undefined,{shown:shownReview}]]){
  button(review,act,option).dispatch('click');
  await settle();
  assert.deepEqual(calls.posts.at(-1),[`/projects/mockid/methodology/decisions/${ids.review}/${act}`,body],act);
}
// Decided, by topic and folded; the agent's, with its method; reopen sends the card.
node=await fresh();
const group=node.byClass('m-decided-group')[0];
assert.equal(group.tagName,'DETAILS');
assert.equal(group.getAttribute('data-topic'),'toy');
assert.ok(decision(ids.first).textContent.includes('Placeholder words of the user.'),'the user\'s words');
const agent=decision(ids.default);
assert.ok(agent.textContent.includes('Invented Author, 2026.'));
button(agent,'reopen').dispatch('click');
await settle();
assert.equal(calls.posts.at(-1)[0],`/projects/mockid/methodology/decisions/${ids.default}/reopen`);
assert.equal(calls.posts.at(-1)[1].shown.status,'decided');

// Questions, Risks (fallback, raised in), the Finding's markdown source in the viewer.
node=await fresh();
assert.ok(byAttr(node,'data-question',ids.question)[0].textContent.includes('Placeholder question?'));
const risk=byAttr(node,'data-risk',ids.risk)[0];
assert.ok(risk.textContent.includes('fallback：Placeholder fallback.'));
assert.ok(risk.byClass('m-raised')[0].textContent.includes('toy'));
const source=node.byClass('m-source')[0];
assert.equal(source.getAttribute('data-kind'),'markdown');
assert.equal(source.byTag('a')[0].getAttribute('href'),`#/p/mockid/methodology/source/${P.source.data.ref}`);

// Working agreements and the glossary: the agent's proposals marked, not in force.
const agreement=byAttr(node,'data-agreement',ids.agreement)[0];
assert.ok(agreement.textContent.includes('agent 提出，未生效'));
assert.ok(agreement.textContent.includes('Placeholder note.'));
button(agreement,'approve').dispatch('click');
await settle();
assert.deepEqual(calls.posts.at(-1),[`/projects/mockid/methodology/agreements/${ids.agreement}/approve`,{shown:{status:'proposed',text:'Placeholder agreement.',note:'Placeholder note.'}}]);
const termData=page.glossary.find((t)=>t.id===ids.term);
const shownTerm={version:termData.version,status:'proposed',term:'placeholder term',definition:'An invented definition.'};
let term=byAttr(node,'data-term',ids.term)[0];
assert.ok(term.textContent.includes('agent 提出，未生效'));
button(term,'agree').dispatch('click');
await settle();
assert.deepEqual(calls.posts.at(-1),[`/projects/mockid/methodology/glossary/${ids.term}/agree`,{shown:shownTerm}]);
// "改写后同意" with nothing changed (or only the spaces around it) is a plain agree.
node=await fresh();
term=byAttr(node,'data-term',ids.term)[0];
term.byClass('m-edit-agree')[0].byTag('textarea')[0].value='  An invented definition.  ';
button(term,'edit-agree').dispatch('click');
await settle();
assert.deepEqual(calls.posts.at(-1)[1],{shown:shownTerm},'nothing edited: no definition');
node=await fresh();
term=byAttr(node,'data-term',ids.term)[0];
term.byClass('m-edit-agree')[0].byTag('textarea')[0].value='A definition in my words.';
button(term,'edit-agree').dispatch('click');
await settle();
assert.deepEqual(calls.posts.at(-1)[1],{shown:shownTerm,definition:'A definition in my words.'},'definition, never words');
button(term,'reject').dispatch('click');
await settle();
assert.ok(calls.posts.at(-1)[0].endsWith(`/glossary/${ids.term}/retire`));
// A definition with CRLF line ends, untouched (a text area holds it with "\n"): a plain agree.
const crlfPage=clone(P.page);
crlfPage.data.glossary.find((x)=>x.id===ids.term).definition='Line one.\r\nLine two.';
node=await fresh(crlfPage);
term=byAttr(node,'data-term',ids.term)[0];
term.byClass('m-edit-agree')[0].byTag('textarea')[0].value='Line one.\nLine two.';
button(term,'edit-agree').dispatch('click');
await settle();
assert.equal('definition' in calls.posts.at(-1)[1],false,'CRLF only: no definition');
// A second click while the first request is pending sends nothing.
node=await fresh();
let release;
ctx.post=(path,body)=>{calls.posts.push([path,body]);return new Promise((r)=>{release=r;});};
term=byAttr(node,'data-term',ids.term)[0];
button(term,'agree').dispatch('click');
button(term,'agree').dispatch('click');
button(term,'reject').dispatch('click');
await settle();
assert.equal(calls.posts.length,1,'one request per card while pending');
assert.ok(calls.posts[0][0].endsWith(`/glossary/${ids.term}/agree`));
// The pressed button shows it is waiting and the card's buttons cannot be pressed meanwhile.
const cardButtons=term.byTag('button');
assert.ok(cardButtons.length>=3);
assert.ok(cardButtons.every(b=>b.hasAttribute('disabled')),'every button of the card is disabled');
assert.match(button(term,'agree').getAttribute('class'),/is-pending/);
assert.equal(button(term,'agree').getAttribute('aria-busy'),'true');
assert.doesNotMatch(button(term,'reject').getAttribute('class'),/is-pending/);
release({ok:true,data:{}});
await settle();await settle();
assert.ok(cardButtons.every(b=>!b.hasAttribute('disabled')),'buttons are free again');
assert.doesNotMatch(button(term,'agree').getAttribute('class'),/is-pending/);
assert.equal(calls.get,2,'reloaded after the response');

// Topics table links to the new topic page.
assert.equal(node.byClass('m-topics-table')[0].byTag('a')[0].getAttribute('href'),'#/p/mockid/methodology/topic/toy');

// A stale card: the server's message, the data loaded again, nothing sent again.
node=await fresh(P.page,{fail:{status:409,code:'PAGE_STALE',message:'the pending text changed since the page was loaded'}});
button(card(ids.merge),'approve').dispatch('click');
await settle();await settle();
assert.equal(calls.posts.length,1,'sent once');
assert.equal(calls.get,2,'reloaded');
assert.match(node.byClass('m-flash')[0].textContent,/PAGE_STALE: the pending text changed since the page was loaded/);
// Any other refusal: the message as given, no reload.
node=await fresh(P.page,{fail:{status:422,code:'USAGE_BAD_OPTION',message:'Invented refusal.'}});
button(decision(ids.open),'answer','a').dispatch('click');
await settle();
assert.equal(calls.get,1);
assert.match(node.byClass('m-flash')[0].textContent,/USAGE_BAD_OPTION: Invented refusal\./);

// An older payload (before the merge and raised-in keys, the lists of agreements and
// terms, and the queue): renders, without those pieces.
const older=clone(P.page);
delete older.data.queue;delete older.data.agreements;delete older.data.glossary;
for(const s of older.data.rulings.sets)for(const r of s.rulings)if(r.pending)delete r.pending.mergedInto;
for(const r of older.data.risks)delete r.raisedIn;
for(const d of older.data.decisions.review)for(const f of d.findings)delete f.raisedIn;
for(const d of older.data.decisions.open)delete d.willSupersede;
node=await fresh(older);
safe(node);
assert.equal(node.byClass('m-queue-panel').length,0);
assert.equal(node.byClass('m-agreements').length,0);
assert.equal(node.byClass('m-will-supersede').length,0);
button(decision(ids.open),'answer','a').dispatch('click');
await settle();
assert.deepEqual(calls.posts.at(-1)[1].shown.willSupersede,[]);

// ---- the topic page (6.3)
const fetches=[];
let reply={ok:true,status:200,body:{ok:true,data:{}}};
globalThis.fetch=async(url,options)=>{
  fetches.push([url,JSON.parse(options.body)]);
  return {ok:reply.ok,status:reply.status,json:async()=>reply.body};
};
async function topicPage(payload){
  let gets=0;
  const tctx={project:'mockid',arg:`topic/${payload.data.topic_id}`,params:new URLSearchParams(),api:async()=>{gets+=1;return clone(payload);}};
  const view=await PAGES.methodology(tctx);
  return {node:view.node,gets:()=>gets};
}
const topic=P.topic.data;
let t=await topicPage(P.topic);
safe(t.node);
// None of the panels taken away (15 A10).
const gone=['discuss-confirm-panel','discuss-delegated-panel','discuss-questions','discuss-tabs','discuss-map-panel','discuss-roadmap-panel','discuss-approval-form','discuss-fb-groups','discuss-utility-grid'];
for(const cls of gone)assert.equal(t.node.byClass(cls).length,0,cls);
for(const text of ['Comment on the topic','Round Approvals','Agent Questions','Confirm what was recorded','Main-Line Map','Roadmap','Carried forward'])assert.ok(!t.node.textContent.includes(text),text);
// Rounds: the closed one with the user's words; the open one with "关闭这一轮".
const closedRound=topic.rounds.find((r)=>r.closeWords);
const roundCard=(n)=>byAttr(t.node,'data-round',String(n))[0];
assert.ok(roundCard(closedRound.round_no).byClass('discuss-close-words')[0].textContent.includes('Invented closing words.'));
const openRound=topic.open_round;
const closeForm=roundCard(openRound.round_no).byClass('discuss-close-round')[0];
assert.equal(closeForm.byTag('summary')[0].textContent,'关闭这一轮');
assert.equal(byAttr(t.node,'data-act','close-round').length,1,'only on the open round');
closeForm.byTag('textarea')[0].value='Invented sentence on closing.';
button(closeForm,'close-round').dispatch('click');
await settle();
assert.ok(fetches.at(-1)[0].endsWith('/discussions/topics/toy/rounds/close'));
assert.deepEqual(fetches.at(-1)[1],{round:openRound.round_no,words:'Invented sentence on closing.'});
// A stale round: the message, a reload, nothing sent again.
t=await topicPage(P.topic);
reply={ok:false,status:409,body:{ok:false,error:{code:'PAGE_STALE',message:'round #9 is not the open round'}}};
const sent=fetches.length;
button(t.node,'close-round').dispatch('click');
await settle();await settle();
assert.equal(fetches.length,sent+1);
assert.equal(t.gets(),2);
assert.match(t.node.byClass('discuss-inline-error')[0].textContent,/PAGE_STALE: round #9 is not the open round/);
// A close: done, and what the export said (files and directory, or the warning).
for(const [body,expected] of [
  [{ok:true,data:{export:{written:true,exportDir:'/invented/export',files:['a.md','b.jsonl','c.json']}},warnings:[]},
    [`已关闭 Round #${openRound.round_no}`,'已写出导出 bundle：3 个文件 → /invented/export']],
  [{ok:true,data:{export:{written:false,reason:'EXPORT_DIR_UNSET'}},warnings:[{code:'EXPORT_DIR_UNSET',message:'no export directory is set'}]},
    [`已关闭 Round #${openRound.round_no}`,'EXPORT_DIR_UNSET: no export directory is set']],
  [{ok:true,data:{export:{written:false,error:'disk full'}},warnings:[{code:'EXPORT_FAILED',message:'the bundle was not written: disk full'}]},
    [`已关闭 Round #${openRound.round_no}`,'EXPORT_FAILED: the bundle was not written: disk full']],
]){
  t=await topicPage(P.topic);
  reply={ok:true,status:200,body};
  button(t.node,'close-round').dispatch('click');
  await settle();await settle();
  const shownNotice=t.node.byClass('discuss-inline-notice')[0];
  assert.ok(shownNotice,'the close result is shown');
  assert.deepEqual(shownNotice.byTag('p').map((x)=>x.textContent),expected);
  assert.equal(shownNotice.getAttribute('data-tone'),body.data.export.written?'ok':'warn');
}
reply={ok:true,status:200,body:{ok:true,data:{}}};
// An act's silent refresh keeps the reading position by its section, not the raw scrollY.
{
  t=await topicPage(P.topic);
  document.body.append(t.node);
  const isSection=(e)=>Boolean(e.getAttribute?.('data-section'))&&!(e.getAttribute('class')||'').includes('sec-index-item');
  const key=t.node.query(isSection)[0].getAttribute('data-section');
  const before=new Set(t.node.query((e)=>isSection(e)&&e.getAttribute('data-section')===key));
  const proto=Object.getPrototypeOf(t.node), origRect=proto.getBoundingClientRect, origScroll=globalThis.window.scrollTo;
  proto.getBoundingClientRect=function(){
    if(!isSection(this)||this.getAttribute('data-section')!==key)return origRect.call(this);
    const top=before.has(this)?-40:-90; // the refreshed page has 50px more above the section
    return {top,bottom:top+600,left:0,right:0,width:0,height:600};
  };
  const scrolls=[];
  globalThis.scrollY=1000;
  globalThis.window.scrollTo=(arg)=>scrolls.push(arg);
  button(t.node,'close-round').dispatch('click');
  await settle();await settle();
  proto.getBoundingClientRect=origRect;
  globalThis.window.scrollTo=origScroll;
  assert.deepEqual(scrolls.at(-1),{top:950,left:0,behavior:'instant'},'the section keeps its offset: 1000 + (-90 - -40)');
  t.node.remove();
}
// Documents by seq, linked at the new route.
t=await topicPage(P.topic);
const docLinks=t.node.byClass('discuss-docs-table')[0].query((e)=>e.tagName==='A'&&!e.getAttribute('class'));
assert.ok(docLinks[0].getAttribute('href').startsWith('#/p/mockid/methodology/doc/'));
// The records raised here; a Ruling text links to its card, with no buttons of its own.
const raised=t.node.byClass('discuss-raised-panel')[0];
for(const id of [ids.open,ids.question,ids.risk,ids.finding])assert.ok(byAttr(raised,'data-raised',id).length,id);
const rulingText=byAttr(raised,'data-raised',ids.merge)[0];
assert.equal(rulingText.byTag('a')[0].getAttribute('href'),`#/p/mockid/methodology?anchor=${ids.merge}`);
assert.equal(raised.query((e)=>e.tagName==='BUTTON').length,0);
// What a term's card showed, sent with every act on it.
const shownOf=(t)=>({version:t.version,status:t.status,term:t.term,definition:t.definition});
// The topic glossary's "保存并同意" with nothing edited is a plain agree.
const proposed=t.node.query((e)=>e.tagName==='ARTICLE'&&e.getAttribute('data-term')===ids.term)[0];
assert.ok(proposed,'project term on the topic glossary');
proposed.query((e)=>e.getAttribute('data-glossary')==='edit-agree')[0].dispatch('click');
await settle();
assert.deepEqual(fetches.at(-1)[1],{shown:shownOf(termData)},'nothing edited: no fields');
proposed.byTag('textarea')[0].value='A definition in my words.';
proposed.query((e)=>e.getAttribute('data-glossary')==='edit-agree')[0].dispatch('click');
await settle();
assert.deepEqual(fetches.at(-1)[1],{shown:shownOf(termData),definition:'A definition in my words.'},'only the changed field');
// Untouched: a CRLF definition and an alias with a separator send neither field.
const sepTopic=clone(P.topic);
const sepTerm=sepTopic.data.glossary.find((x)=>x.id===ids.term);
sepTerm.definition='Line one.\r\nLine two.';
sepTerm.aliases=['alpha, beta'];
t=await topicPage(sepTopic);
const sepCard=t.node.query((e)=>e.tagName==='ARTICLE'&&e.getAttribute('data-term')===ids.term)[0];
sepCard.byTag('textarea')[0].value='Line one.\nLine two.';
sepCard.query((e)=>e.getAttribute('data-glossary')==='edit-agree')[0].dispatch('click');
await settle();
assert.deepEqual(fetches.at(-1)[1],{shown:shownOf(sepTerm)},'untouched: no definition, no aliases');
// Aliases retyped with another set are sent.
t=await topicPage(sepTopic);
const sepCard2=t.node.query((e)=>e.tagName==='ARTICLE'&&e.getAttribute('data-term')===ids.term)[0];
sepCard2.byTag('input')[1].value='alpha, beta, gamma';
sepCard2.query((e)=>e.getAttribute('data-glossary')==='edit-agree')[0].dispatch('click');
await settle();
assert.deepEqual(fetches.at(-1)[1],{shown:shownOf(sepTerm),aliases:['alpha','beta','gamma'],aliasesText:'alpha, beta, gamma'});
// Typed with other separators and spacing: the list is parsed, the text is sent as typed.
t=await topicPage(sepTopic);
const sepCard3=t.node.query((e)=>e.tagName==='ARTICLE'&&e.getAttribute('data-term')===ids.term)[0];
sepCard3.byTag('input')[1].value='  alias one；alias two,,  third ';
sepCard3.query((e)=>e.getAttribute('data-glossary')==='edit-agree')[0].dispatch('click');
await settle();
assert.deepEqual(fetches.at(-1)[1],{shown:shownOf(sepTerm),aliases:['alias one','alias two','third'],aliasesText:'  alias one；alias two,,  third '});
// A second click while the first request is pending sends one request.
t=await topicPage(P.topic);
const pendingCard=t.node.query((e)=>e.tagName==='ARTICLE'&&e.getAttribute('data-term')===ids.term)[0];
const pendingFetch=globalThis.fetch;
let releaseFetch;
globalThis.fetch=(url,options)=>{fetches.push([url,JSON.parse(options.body)]);return new Promise((r)=>{releaseFetch=()=>r({ok:true,status:200,json:async()=>({ok:true,data:{}})});});};
const beforePending=fetches.length;
for(const name of ['agree','agree','reject'])pendingCard.query((e)=>e.getAttribute('data-glossary')===name)[0].dispatch('click');
await settle();
assert.equal(fetches.length,beforePending+1,'one request while pending');
const pendingAgree=pendingCard.query((e)=>e.getAttribute('data-glossary')==='agree')[0];
assert.match(pendingAgree.getAttribute('class'),/is-pending/);
assert.ok(pendingCard.byTag('button').every((b)=>b.hasAttribute('disabled')));
releaseFetch();
await settle();await settle();
assert.ok(pendingCard.byTag('button').every((b)=>!b.hasAttribute('disabled')));
// A hanging request is given up on after the time limit, with a readable message on the page.
{
  const hanging=globalThis.fetch;
  const {REQUEST_TIMEOUT_MS}=await import('/research/request.js');
  assert.equal(REQUEST_TIMEOUT_MS,30000);
  globalThis.fetch=(url,options)=>new Promise((_resolve,reject)=>{options.signal.addEventListener('abort',()=>reject(Object.assign(new Error('aborted'),{name:'AbortError'})));});
  const realTimeout=globalThis.setTimeout;
  globalThis.setTimeout=(fn,ms,...rest)=>realTimeout(fn,ms===REQUEST_TIMEOUT_MS?5:ms,...rest);
  t=await topicPage(P.topic);
  const slow=t.node.query((e)=>e.tagName==='ARTICLE'&&e.getAttribute('data-term')===ids.term)[0];
  slow.query((e)=>e.getAttribute('data-glossary')==='agree')[0].dispatch('click');
  await new Promise((r)=>realTimeout(r,60));await settle();
  globalThis.setTimeout=realTimeout;
  assert.match(t.node.textContent,/TIMEOUT: 服务器 30 秒内没有回应/);
  assert.ok(t.node.query((e)=>e.tagName==='BUTTON').filter((b)=>b.hasAttribute('disabled')).length===0,'nothing stays disabled');
  globalThis.fetch=hanging;
}
globalThis.fetch=pendingFetch;
// An older server: no `raised`, no close words; the page renders without them.
const oldTopic=clone(P.topic);
delete oldTopic.data.raised;
for(const r of oldTopic.data.rounds)delete r.closeWords;
t=await topicPage(oldTopic);
safe(t.node);
assert.equal(t.node.byClass('discuss-raised-panel').length,0);
assert.equal(t.node.byClass('discuss-close-words').length,0);

// ---- the document page: at the new route, without "Carried forward".
const docCtx={project:'mockid',arg:`doc/${P.document.data.doc_id}`,params:new URLSearchParams(),api:async()=>clone(P.document)};
const docView=(await PAGES.methodology(docCtx)).node;
safe(docView);
assert.ok(!docView.textContent.includes('Carried forward'));
const crumbs=docView.byClass('crumbs')[0].byTag('a').map((a)=>a.getAttribute('href'));
assert.deepEqual(crumbs,['#/p/mockid/methodology',`#/p/mockid/methodology/topic/${P.document.data.round_id}`]);

// ---- a record's page with its trace, and a markdown source
const recCtx={project:'mockid',arg:ids.review,params:new URLSearchParams(),api:async(path)=>{
  if(path.endsWith(`/records/${ids.review}`))return clone(P.record);
  if(path.endsWith(`/trace/${ids.review}`))return clone(P.trace);
  throw new Error(`unexpected ${path}`);
}};
const rec=(await PAGES.m(recCtx)).node;
safe(rec);
assert.ok(rec.textContent.includes('Reviewed placeholder'));
assert.ok(rec.byClass('m-trace-panel')[0].textContent.includes(ids.finding));
// A plan's prediction in the trace is labelled as recorded by the agent that wrote it.
const withPlans=clone(P.trace);
withPlans.data.plans=[
  {id:'PLAN-902',origin:'methodology',prediction:'The invented measure will rise.',recordedBy:'test-model',produced:[]},
  {id:'PLAN-903',origin:'user-request',prediction:'Another invented guess.',recordedBy:null,produced:[]},
  {id:'PLAN-904',origin:'user-request',prediction:null,recordedBy:null,produced:[]},
];
const tracedCtx={...recCtx,api:async(path)=>path.includes('/trace/')?clone(withPlans):clone(P.record)};
const traced=(await PAGES.m(tracedCtx)).node;
safe(traced);
const planItems=traced.byClass('m-trace-panel')[0].byTag('li').filter((li)=>li.byTag('a').some((a)=>a.textContent.startsWith('PLAN-90')));
assert.equal(planItems.length,3);
const predictions=planItems.map((li)=>li.byClass('m-plan-prediction')[0]);
assert.ok(predictions[0].textContent.includes('recorded by the agent (test-model)'));
assert.ok(predictions[0].textContent.includes('The invented measure will rise.'));
assert.ok(predictions[1].textContent.includes('recorded by the agent'));
assert.ok(!predictions[1].textContent.includes('(null)')&&!predictions[1].textContent.includes('(undefined)'));
assert.ok(predictions[1].textContent.includes('Another invented guess.'));
assert.equal(predictions[2],undefined,'a plan without a prediction shows none');
const srcCtx={project:'mockid',arg:`source/${P.source.data.ref}`,params:new URLSearchParams(),api:async(path)=>{
  assert.ok(path.endsWith(`/methodology/sources/${P.source.data.ref}/view`));
  return clone(P.source);
}};
const src=(await PAGES.methodology(srcCtx)).node;
safe(src);
assert.ok(src.byClass('m-source-prose')[0].innerHTML.includes('Invented.'));

// ---- i18n: golden mixed catalog, localized rendering, byte-identical acts, live switching
const i18n = await import('/research/i18n-research.js');
const golden = JSON.parse(readFileSync(new URL('./i18n-methodology.golden.json', import.meta.url), 'utf8'));
const methMixed = i18n._inspect().domainKeys.methodology.mixed;
const sortedMixed = {};
for (const k of Object.keys(methMixed).sort()) sortedMixed[k] = methMixed[k];
assert.deepEqual(sortedMixed, golden, 'mixed catalog locks the exact pre-i18n literals');
assert.equal(i18n.getLang(), 'mixed', 'default mode is mixed');

async function actBodiesIn(lang) {
  i18n.setLang(lang);
  const posts = [];
  node = await fresh();
  button(card(ids.merge), 'approve').dispatch('click');
  await settle();
  posts.push(clone(calls.posts.at(-1)));
  node = await fresh();
  button(decision(ids.open), 'answer', 'b').dispatch('click');
  await settle();
  posts.push(clone(calls.posts.at(-1)));
  node = await fresh();
  // A typed sentence rides along verbatim in every language.
  decision(ids.open).byClass('m-words-field')[0].byTag('textarea')[0].value = 'Typed in this language.';
  button(decision(ids.open), 'answer', 'a').dispatch('click');
  await settle();
  posts.push(clone(calls.posts.at(-1)));
  node = await fresh();
  decision(ids.open).byClass('m-words-field')[0].byTag('textarea')[0].value = 'Please offer another.';
  button(decision(ids.open), 'request-options').dispatch('click');
  await settle();
  posts.push(clone(calls.posts.at(-1)));
  node = await fresh();
  button(byAttr(node, 'data-agreement', ids.agreement)[0], 'approve').dispatch('click');
  await settle();
  posts.push(clone(calls.posts.at(-1)));
  node = await fresh();
  button(byAttr(node, 'data-term', ids.term)[0], 'agree').dispatch('click');
  await settle();
  posts.push(clone(calls.posts.at(-1)));
  node = await fresh();
  const review2 = decision(ids.review);
  button(review2, 'keep').dispatch('click');
  await settle();
  posts.push(clone(calls.posts.at(-1)));
  return {posts, node};
}
const mixedActs = await actBodiesIn('mixed');
const english = await actBodiesIn('en');
node = english.node;
// English rendering: pure English headings, buttons and chips.
assert.equal(node.byClass('m-rulings-panel')[0].byTag('h2')[0].textContent, 'Rulings');
assert.equal(node.byClass('m-decisions-panel')[0].byTag('h2')[0].textContent, 'Decisions');
assert.equal(node.byClass('m-queue-panel')[0].byTag('h2')[0].textContent, 'Your queue');
assert.equal(byAttr(node,'data-queue','blueprint-proposal')[0].byTag('a')[0].textContent, 'Blueprint revision 1');
assert.ok(byAttr(node,'data-queue','blueprint-proposal')[0].textContent.includes('Blueprint proposal awaiting approval'));
assert.deepEqual(node.byClass('m-ruling-set').map((s) => s.byTag('h3')[0].textContent), ['a · Subject', 'b · Constraints', 'c · Main line', 'd · Evaluation']);
assert.equal(button(card(ids.merge), 'approve').textContent, 'Approve');
assert.equal(button(card(ids.merge), 'reject').textContent, 'Reject');
assert.equal(decision(ids.open).byClass('m-words-field')[0].byTag('summary')[0].textContent, 'Write a sentence before choosing');
assert.equal(button(decision(ids.open), 'request-options').textContent, 'None of the above');
assert.equal(node.byClass('m-blueprint-link')[0].byTag('a')[0].getAttribute('href'), '#/p/mockid/methodology/blueprint');
assert.equal(node.byClass('m-blueprint-link')[0].textContent, 'Blueprint · whole method overview');
const zhActs = await actBodiesIn('zh');
node = zhActs.node;
assert.equal(node.byClass('m-rulings-panel')[0].byTag('h2')[0].textContent, '裁定');
assert.equal(node.byClass('m-decisions-panel')[0].byTag('h2')[0].textContent, '决策');
assert.equal(node.byClass('m-queue-panel')[0].byTag('h2')[0].textContent, '待你处理');
assert.equal(byAttr(node,'data-queue','blueprint-proposal')[0].byTag('a')[0].textContent, '蓝图第 1 版');
assert.ok(byAttr(node,'data-queue','blueprint-proposal')[0].textContent.includes('待批蓝图提案'));
assert.equal(button(card(ids.merge), 'approve').textContent, '批准');
assert.equal(decision(ids.open).byClass('m-words-field')[0].byTag('summary')[0].textContent, '写一句再选');
assert.equal(button(decision(ids.open), 'request-options').textContent, '以上选项都不合适');
assert.equal(node.byClass('m-blueprint-link')[0].textContent, '蓝图 · 方法整体概览');
assert.deepEqual(english.posts, mixedActs.posts, 'en acts send exactly what mixed sends');
assert.deepEqual(zhActs.posts, mixedActs.posts, 'zh acts send exactly what mixed sends');
assert.equal(JSON.stringify(english.posts), JSON.stringify(zhActs.posts), 'POST bodies are byte-identical across en/zh/mixed');

// Live switching in place: typed text and the mounted page survive a language change.
i18n.setLang('en');
node = await fresh();
document.body.appendChild(node);
const typedArea = decision(ids.open).byClass('m-words-field')[0].byTag('textarea')[0];
typedArea.value = 'Keep this sentence.';
const rulingArea = card(ids.draft).byClass('m-words-field')[0].byTag('textarea')[0];
rulingArea.value = 'And this one.';
assert.equal(typedArea.getAttribute('placeholder'), 'Optional: write a sentence to record with this action (saved verbatim)');
i18n.setLang('zh');
assert.equal(typedArea.value, 'Keep this sentence.', 'typed words field survives en -> zh');
assert.equal(rulingArea.value, 'And this one.', 'ruling words field survives en -> zh');
assert.equal(typedArea.getAttribute('placeholder'), '可选：写一句话，与这次操作一起记下（原样保存）');
assert.equal(node.byClass('m-rulings-panel')[0].byTag('h2')[0].textContent, '裁定', 'heading updates in place');
assert.equal(decision(ids.open).byClass('m-words-field')[0].byTag('summary')[0].textContent, '写一句再选');
i18n.setLang('mixed');
assert.equal(node.byClass('m-rulings-panel')[0].byTag('h2')[0].textContent, 'Rulings · 裁定');
assert.equal(typedArea.value, 'Keep this sentence.');
node.remove();
console.log('ok');
