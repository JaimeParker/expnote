// The end of an agent turn on the page (TURN_PAYLOAD): the "Latest from the agent" panel at
// the top of a topic, decision threads and "Ask back". The topic page opens with what needs
// the user here; the brief carries no "needs you" counts, and there is no "Mark as handled"
// and no tabs (the cross-topic queue is the methodology page's)
// (spec 6.4, 15 A10). Also with the new fields removed (an older server): the page still
// renders, without the new pieces.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const {installDom}=await import('./dom_shim.mjs');
installDom();
const {discussionsPage}=await import('/research/discussions.js');
const {PAGES}=await import('/research/pages.js');
const {topic,home,expect}=JSON.parse(readFileSync(process.env.TURN_PAYLOAD,'utf8'));
const clone=(x)=>JSON.parse(JSON.stringify(x));
const posts=[];
globalThis.fetch=async(url,options)=>{
  posts.push([url,JSON.parse(options.body)]);
  return {ok:true,json:async()=>({ok:true,data:{}})};
};
const settle=()=>new Promise((r)=>setTimeout(r,0));

async function page(payload){
  const ctx={project:'mockid',arg:payload.data.topic_id,kind:'round',params:new URLSearchParams(),api:async()=>payload};
  return (await discussionsPage(ctx)).node;
}

const d=topic.data;
let node=await page(topic);

// "Needs you" opens the page (what the user has to do here), then the agent's latest brief.
const panels=node.byClass('panel');
assert.ok((panels[0].attrs.class||'').includes('topic-now-panel'),'needs-you panel first');
assert.ok((panels[1].attrs.class||'').includes('discuss-brief-panel'),'brief panel second');
const nowIds=panels[0].byClass('topic-now-id').map((e)=>e.textContent);
for(const id of expect.needs)assert.ok(nowIds.includes(id),`needs-you lists ${id}`);
for(const id of expect.waiting)assert.ok(!nowIds.includes(id),`needs-you leaves out ${id} (the agent's turn)`);
const brief=panels[1];
const [latest,older]=d.briefs;
assert.equal(brief.byClass('discuss-brief')[0].getAttribute('data-brief'),latest.id);
assert.ok(brief.byTag('h2')[0].textContent.startsWith('Latest from the agent · '+latest.at.slice(0,10)));
assert.ok(brief.byClass('discuss-brief')[0].textContent.includes('Second brief text.'));
assert.ok(brief.textContent.includes(latest.model),'author model shown');
// Older briefs are folded; their math comes as the server's math markup.
const fold=brief.byClass('discuss-brief-older')[0];
assert.equal(fold.tagName,'DETAILS');
assert.ok(fold.textContent.includes(older.id)&&fold.textContent.includes('class="math"'));
// No "needs you" or "waiting" counts on the topic page.
assert.equal(brief.byClass('discuss-brief-needs').length,0);
assert.equal(brief.byClass('discuss-brief-waiting').length,0);

// The Undecided panel counts the decisions that need the user; the one waiting for the
// agent is listed apart, with its thread.
const undecided=node.byClass('discuss-undecided-panel')[0];
assert.equal(undecided.byClass('count')[0].textContent,String(expect.needs.length));
const waiting=undecided.byClass('discuss-decisions-waiting')[0];
const waitingCard=waiting.byClass('discuss-decision')[0];
assert.equal(waitingCard.getAttribute('data-turn'),'waiting-for-agent');
assert.equal(waitingCard.getAttribute('data-decision'),expect.waiting[0]);
const thread=waitingCard.byClass('discuss-thread')[0];
assert.equal(thread.getAttribute('data-thread'),expect.waiting[0]);
assert.equal(thread.byClass('discuss-thread-entry')[0].getAttribute('data-kind'),'ask-back');
assert.ok(waitingCard.textContent.includes('waiting for the agent'));

// "Ask back" on an open decision posts the free text as the user's question.
const card=undecided.query((e)=>e.attrs.id===expect.needs[0])[0];
card.byTag('textarea')[0].value='What does it cost?';
card.byClass('discuss-ask-back')[0].dispatch('click');
await settle();
const [askUrl,askBody]=posts.at(-1);
assert.ok(askUrl.endsWith(`/discussions/topics/toy/decisions/${expect.needs[0]}/ask-back`),askUrl);
assert.equal(askBody.text,'What does it cost?');
node=await page(topic);

// No "Mark as handled", no tabs, no handled list (spec 15 A10).
assert.equal(node.query((e)=>e.attrs['data-handle']||e.attrs['data-handle-round']).length,0);
assert.equal(node.query((e)=>e.attrs['data-tab-btn']).length,0);
assert.equal(node.byClass('discuss-fb-handled').length,0);

// An older server: no briefs, threads or counts; the page renders without the new pieces.
const old=clone(topic);
for(const key of ['briefs','needs_you','waiting_for_agent','handle_rounds','handled_feedback'])delete old.data[key];
for(const dq of old.data.decisions){delete dq.thread;delete dq.turn;}
node=await page(old);
assert.equal(node.byClass('discuss-brief-panel').length,0);
assert.equal(node.byClass('discuss-decisions-waiting').length,0);
assert.ok(node.byClass('discuss-undecided-panel').length===1);

// The plans dashboard: the user's queue as counts; a server older than the queue sends one
// line per topic with the latest brief and the "needs you" count.
const api=async(path)=>{
  const name=path.split('?')[0].split('/').pop();
  assert.ok(home[name],`unexpected request ${path}`);
  return home[name];
};
const ctx={project:'mockid',params:new URLSearchParams(),api,state:{homeLayout:'default',projects:[{id:'mockid',name:'Invented Project'}]}};
let homeNode=(await PAGES.plans(ctx)).node;
assert.equal(homeNode.byClass('method-brief').length,0);
assert.equal(homeNode.byClass('m-home-queue').length,1);
const noQueue=clone(home);
delete noQueue.home.data.methodology.queue;
homeNode=(await PAGES.plans({...ctx,api:async(path)=>noQueue[path.split('?')[0].split('/').pop()]})).node;
const entry=home.home.data.methodology.topics[0];
const line=homeNode.byClass('method-brief')[0];
assert.ok(line.textContent.startsWith('latest from the agent'),line.textContent);
assert.equal(line.getAttribute('data-needs-you'),String(entry.needsYou));
assert.ok(line.textContent.includes(`${entry.needsYou} need`));
assert.ok(homeNode.byClass('method-agent')[0].textContent.includes(`${entry.waitingForAgent} waiting for the agent`));
// Older server: no line.
const oldHome=clone(noQueue);
for(const t of oldHome.home.data.methodology.topics){delete t.latestBrief;delete t.needsYou;delete t.waitingForAgent;}
const oldCtx={...ctx,api:async(path)=>oldHome[path.split('?')[0].split('/').pop()]};
assert.equal((await PAGES.plans(oldCtx)).node.byClass('method-brief').length,0);
console.log('ok');
