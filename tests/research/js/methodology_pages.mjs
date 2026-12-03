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

// Topic page, new payload: groups folded; "confirm this group" only inside the fold.
async function page(payload){
  const ctx={project:'off2on',arg:payload.data.topic_id,kind:'round',params:new URLSearchParams(),api:async()=>payload};
  return (await discussionsPage(ctx)).node;
}
node=await page(topic);
const groups=node.byClass('discuss-main-group').filter((g)=>g.attrs['data-main']);
assert.equal(groups.length,topic.data.main_decisions.groups.length);
const group=groups[0];
assert.equal(group.tagName,'DETAILS');
const summary=group.byTag('summary')[0];
assert.ok(summary.textContent.includes('agent summary'),'statement labelled as an agent summary');
assert.ok(!summary.textContent.includes('Confirm this group'),'no group confirm while collapsed');
assert.ok(group.byClass('discuss-main-body')[0].textContent.includes('Confirm this group'));
assert.ok(node.textContent.includes('Ungrouped'),'ungrouped rulings listed');

// Topic page, older server: the panel lists linked rulings as before.
const oldTopic=clone(topic);
delete oldTopic.data.main_decisions;
node=await page(oldTopic);
assert.equal(node.byClass('discuss-main-group').length,0);
assert.ok(node.textContent.includes('Methodology Decisions'));
console.log('ok');
