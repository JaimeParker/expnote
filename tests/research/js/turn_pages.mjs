// The end of an agent turn on the page (TURN_PAYLOAD): the "Latest from the agent" panel at
// the top of a topic, decision threads and "Ask back", "Mark as handled", and counts that
// never show the agent's work as the user's. Also with the new fields removed (an older
// server): the page still renders, without the new pieces.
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
  const ctx={project:'off2on',arg:payload.data.topic_id,kind:'round',params:new URLSearchParams(),api:async()=>payload};
  return (await discussionsPage(ctx)).node;
}

const d=topic.data;
let node=await page(topic);

// The panel is at the top: the first panel of the page, above the tab bar.
const panels=node.byClass('panel');
assert.ok((panels[0].attrs.class||'').includes('discuss-brief-panel'),'brief panel first');
const head=node.byClass('discuss-workbench-head')[0];
const order=head.children.map((c)=>c.attrs.class||'');
assert.ok(order.findIndex((c)=>c.includes('discuss-brief-panel'))<order.findIndex((c)=>c.includes('discuss-workbench-bar')),`order: ${order}`);
const brief=panels[0];
const [latest,older]=d.briefs;
assert.equal(brief.byClass('discuss-brief')[0].getAttribute('data-brief'),latest.id);
assert.ok(brief.byTag('h2')[0].textContent.startsWith('Latest from the agent · '+latest.at.slice(0,10)));
assert.ok(brief.byClass('discuss-brief')[0].textContent.includes('Second brief text.'));
assert.ok(brief.textContent.includes(latest.model),'author model shown');
// Older briefs are folded; their math comes as the server's math markup.
const fold=brief.byClass('discuss-brief-older')[0];
assert.equal(fold.tagName,'DETAILS');
assert.ok(fold.textContent.includes(older.id)&&fold.textContent.includes('class="math"'));
// Needs you: the user's work only; what waits for the agent is shown as the agent's.
const needs=brief.byClass('discuss-brief-needs')[0];
assert.equal(needs.getAttribute('data-needs-you'),String(d.needs_you.count));
for(const id of expect.needs)assert.ok(needs.textContent.includes(id),`needs ${id}`);
for(const id of expect.waiting)assert.ok(!needs.textContent.includes(id),`not needs ${id}`);
const waitingLine=brief.byClass('discuss-brief-waiting')[0];
for(const id of expect.waiting)assert.ok(waitingLine.textContent.includes(id),`waiting ${id}`);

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

// "Mark as handled": on the user's own item and on a round's group of them.
const feedback=node.query((e)=>e.attrs['data-tab']==='feedback')[0];
const own=d.open_feedback.find((a)=>a.author_type==='user'&&a.awaiting==='agent');
const button=feedback.query((e)=>e.attrs['data-handle']===own.id)[0];
assert.ok(button,'Mark as handled on the item');
button.dispatch('click');
await settle();
assert.ok(posts.at(-1)[0].endsWith(`/annotations/${own.id}/handled`));
assert.deepEqual(posts.at(-1)[1],{handled:true});
node=await page(topic);
const round=d.handle_rounds.find((r)=>r.round===2);
const roundButton=node.query((e)=>e.attrs['data-handle-round']==='2')[0];
assert.ok(roundButton.textContent.includes(`(${round.waiting.length})`));
roundButton.dispatch('click');
await settle();
assert.ok(posts.at(-1)[0].endsWith('/discussions/topics/toy/handled'));
assert.deepEqual(posts.at(-1)[1],{round:2,handled:true,expectedIds:round.waiting});

// Tab counts: the user's work only.
node=await page(topic);
const tab=(key)=>node.query((e)=>e.attrs['data-tab-btn']===key)[0];
assert.equal(tab('overview').byClass('count')[0]?.textContent||'0',String(d.needs_you.count));
const userFeedback=d.open_feedback.filter((a)=>a.awaiting==='user').length;
assert.equal(tab('feedback').byClass('count')[0]?.textContent||'0',String(userFeedback));

// Handled items are listed apart with Reopen.
const handledTopic=clone(topic);
handledTopic.data.handled_feedback=[{...own,handled_at:'2026-12-03T00:00:00+00:00'}];
node=await page(handledTopic);
const reopen=node.byClass('discuss-fb-handled')[0].byTag('button')[0];
assert.equal(reopen.textContent,'Reopen');
reopen.dispatch('click');
await settle();
assert.deepEqual(posts.at(-1)[1],{handled:false});

// An older server: no briefs, threads or counts; the page renders without the new pieces.
const old=clone(topic);
for(const key of ['briefs','needs_you','waiting_for_agent','handle_rounds','handled_feedback'])delete old.data[key];
for(const dq of old.data.decisions){delete dq.thread;delete dq.turn;}
node=await page(old);
assert.equal(node.byClass('discuss-brief-panel').length,0);
assert.equal(node.byClass('discuss-decisions-waiting').length,0);
assert.ok(node.byClass('discuss-undecided-panel').length===1);

// Project home: one line per topic with the latest brief and the "needs you" count.
const api=async(path)=>{
  const name=path.split('?')[0].split('/').pop();
  assert.ok(home[name],`unexpected request ${path}`);
  return home[name];
};
const ctx={project:'off2on',params:new URLSearchParams(),api,state:{homeLayout:'default',projects:[{id:'off2on',name:'Off2on'}]}};
const homeNode=(await PAGES.project(ctx)).node;
const entry=home.home.data.methodology.topics[0];
const line=homeNode.byClass('method-brief')[0];
assert.ok(line.textContent.startsWith('latest from the agent'),line.textContent);
assert.equal(line.getAttribute('data-needs-you'),String(entry.needsYou));
assert.ok(line.textContent.includes(`${entry.needsYou} need`));
assert.ok(homeNode.byClass('method-agent')[0].textContent.includes(`${entry.waitingForAgent} waiting for the agent`));
// Older server: no line.
const oldHome=clone(home);
for(const t of oldHome.home.data.methodology.topics){delete t.latestBrief;delete t.needsYou;delete t.waitingForAgent;}
const oldCtx={...ctx,api:async(path)=>oldHome[path.split('?')[0].split('/').pop()]};
assert.equal((await PAGES.project(oldCtx)).node.byClass('method-brief').length,0);
console.log('ok');
