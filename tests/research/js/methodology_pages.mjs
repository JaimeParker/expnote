// Renders the project home and a topic page from API payloads (PAGES_PAYLOAD), once as
// this server sends them and once with the new fields removed (an older server running
// the same static files): both must render; the new sections appear only with the fields.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const {installDom}=await import('./dom_shim.mjs');
installDom();
const {PAGES}=await import('/research/pages.js');
const {discussionsPage}=await import('/research/discussions.js');
const {bodies,topic}=JSON.parse(readFileSync(process.env.PAGES_PAYLOAD,'utf8'));
const clone=(x)=>JSON.parse(JSON.stringify(x));

async function home(payload){
  const api=async(path)=>{
    const name=path.split('?')[0].split('/').pop();
    assert.ok(payload[name],`unexpected request ${path}`);
    return payload[name];
  };
  const ctx={project:'off2on',params:new URLSearchParams(),api,state:{homeLayout:'default',projects:[{id:'off2on',name:'Off2on'}]}};
  return (await PAGES.project(ctx)).node;
}

// Home, new payload: the Methodology section directly below Plans.
let node=await home(bodies);
const center=node.byClass('col-mid')[0];
const order=center.children.map((c)=>(c.attrs.class||'').split(/\s+/).find((k)=>k.endsWith('-panel')));
assert.deepEqual(order.slice(0,2),['plans-panel','methodology-panel'],`center column: ${order}`);
const section=node.byClass('methodology-panel')[0];
const text=section.textContent;
const entry=bodies.home.data.methodology.topics[0];
assert.ok(text.includes(entry.title),'topic title shown');
assert.ok(text.includes(`${entry.toConfirm} to confirm`),'to-confirm count shown');
// The main decision is the unit counted: "n decisions · m ungrouped".
assert.ok(entry.countLabel && text.includes(entry.countLabel),'main-decision count shown');
assert.ok(text.includes('Objective is A'),'latest main decision shown');
assert.ok(text.includes('Open discussion'),'link into the discussion');
assert.ok(section.byTag('h2')[0].textContent==='Methodology');

// Home, no topic yet: the section shows its empty state exactly once.
const none=clone(bodies);
none.home.data.methodology={count:0,topics:[]};
node=await home(none);
const empty=node.byClass('methodology-panel');
assert.equal(empty.length,1);
assert.equal(empty[0].byClass('empty').length,1);
assert.equal(empty[0].textContent.split('No discussion yet.').length-1,1);
assert.equal(empty[0].byClass('method-topic').length,0);
assert.ok(empty[0].byClass('count')[0].textContent==='0 topics');

// Home, older server: no `methodology` field, no section, no error.
const old=clone(bodies);
delete old.home.data.methodology;
node=await home(old);
assert.equal(node.byClass('methodology-panel').length,0);
assert.ok(node.byClass('plans-panel').length===1);

// Topic page, new payload: groups folded, the member rulings folded under the group;
// "Confirm this group (n)" on the summary row, reachable without unfolding.
async function page(payload){
  const ctx={project:'off2on',arg:payload.data.topic_id,kind:'round',params:new URLSearchParams(),api:async()=>payload};
  return (await discussionsPage(ctx)).node;
}
node=await page(topic);
const mainPanel=node.byClass('discuss-main-panel')[0];
const groups=mainPanel.byClass('discuss-main-group').filter((g)=>g.attrs['data-main']);
assert.equal(groups.length,topic.data.main_decisions.groups.length);
const group=groups[0];
const data=topic.data.main_decisions.groups[0];
assert.equal(group.tagName,'DETAILS');
const summary=group.byTag('summary')[0];
assert.ok(summary.textContent.includes('agent summary'),'statement labelled as an agent summary');
assert.ok(data.awaitingReview>0,'fixture has members to review');
assert.ok(summary.textContent.includes(`${data.awaitingReview} to review`),'to-review count on the row');
assert.equal(summary.byClass('discuss-group-confirm').length,1,'group confirm on the summary row');
assert.ok(summary.textContent.includes(`Confirm this group (${data.awaitingReview})`));
const members=group.byClass('discuss-main-members')[0];
assert.ok(members.byTag('summary')[0].textContent.startsWith('your words behind this'));
// A flagged member shows its note and its own Confirm / Correct / Reject.
const flagged=data.members.find((m)=>m.needsReview);
const controls=members.byClass('discuss-ruling-review').find((c)=>c.getAttribute('data-review')===flagged.target);
assert.ok(controls,'review controls on the ruling card');
const added=controls.byClass('discuss-adds-note')[0];
assert.ok(added.textContent.startsWith('agent added: '));
assert.equal(added.byClass('discuss-md')[0].innerHTML,flagged.agentAddedHtml);
assert.ok(controls.textContent.includes('确认')&&controls.textContent.includes('Reject')&&controls.textContent.includes('Correct'));
// Counts: the panel headline is the main decisions, as on the home page.
const counts=topic.data.main_decisions.counts;
assert.ok(mainPanel.textContent.includes(counts.label),'panel count is the main decisions');
assert.ok(node.textContent.includes('Ungrouped'),'ungrouped rulings listed');
// Queue, group chips and the Confirm-all button agree.
const queue=topic.data.unconfirmed.length;
const awaiting=topic.data.main_decisions.groups.reduce((n,g)=>n+g.awaitingReview,0)+topic.data.main_decisions.ungrouped.filter((r)=>r.needsReview).length;
assert.equal(awaiting,queue,'every queued ruling is counted once in the groups');

// An agent-relayed ruling that is not flagged: a quiet mark and a folded Correct / Reject.
const quiet=clone(topic);
for(const g of quiet.data.main_decisions.groups)for(const m of g.members){m.needsReview=false;m.review='relayed';m.adds=null;}
quiet.data.unconfirmed=[];
node=await page(quiet);
const fix=node.byClass('discuss-main-panel')[0].byClass('discuss-ruling-fix');
assert.ok(fix.length>0,'folded fix on unflagged relayed rulings');
assert.ok(fix[0].byTag('summary')[0].textContent==='Correct / Reject');
assert.ok(node.textContent.includes('agent 转述 · 未标记审阅'),'quiet relayed mark');

// A methodology ruling's own page: its review state, note and the same controls.
const {decisionDetail}=await import('/research/detail.js');
const {ruling}=JSON.parse(readFileSync(process.env.PAGES_PAYLOAD,'utf8'));
const posts=[];
const detail=decisionDetail({project:'off2on',params:new URLSearchParams(),post:async(path,body)=>{posts.push([path,body]);return {data:{}};}},ruling.data);
const review=ruling.data.decision.methodology.review;
const box=detail.byClass('methodology-review').find((c)=>c.getAttribute('data-review')===review.target);
assert.ok(box,'review controls on the ruling page');
assert.ok(detail.textContent.includes(`agent added: ${review.adds}`));
const confirmButton=box.byTag('button').find((b)=>b.textContent==='Confirm');
confirmButton.dispatch('click');
await new Promise((r)=>setTimeout(r,0));
assert.deepEqual(posts[0],['/projects/off2on/discussions/confirmations',{target:review.target,state:'confirmed'}]);

// Topic page, older server: the panel lists linked rulings as before.
const oldTopic=clone(topic);
delete oldTopic.data.main_decisions;
node=await page(oldTopic);
assert.equal(node.byClass('discuss-main-group').length,0);
assert.ok(node.textContent.includes('Methodology Decisions'));
console.log('ok');
