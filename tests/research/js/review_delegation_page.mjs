// Delegated confirmation on the topic page: the switch, and the items an agent confirmed
// for the user (newest first) with Reject / Flag for my review / Confirm. With the
// setting off and nothing delegated only the switch shows; an older server sends no
// setting and gets no panel.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const {installDom,toHtml}=await import('./dom_shim.mjs');
installDom();
const {discussionsPage}=await import('/research/discussions.js');
const {on,off,expect}=JSON.parse(readFileSync(process.env.DELEGATION_PAYLOAD,'utf8'));
const clone=x=>JSON.parse(JSON.stringify(x));
const posts=[];
globalThis.fetch=async(url,options)=>{
  posts.push([url,JSON.parse(options.body)]);
  return {ok:true,json:async()=>({ok:true,data:{}})};
};
const settle=()=>new Promise(r=>setTimeout(r,0));
const page=async payload=>(await discussionsPage({
  project:'off2on',arg:payload.data.topic_id,kind:'round',
  params:new URLSearchParams(''),api:async()=>clone(payload),
})).node;
const safe=node=>assert.doesNotMatch(toHtml(node),/\[object (?:Object|HTMLElement)\]|undefined/);

// ---- On, with items: no queue panel, the list newest first with words and notes.
let node=await page(on);
safe(node);
assert.equal(node.byClass('discuss-confirm-panel').length,0,'nothing waits in the queue');
const panel=node.byClass('discuss-delegated-panel')[0];
assert.ok(panel,'delegated panel');
assert.match(panel.textContent,/Confirmed for you by the agent/);
assert.match(panel.textContent,new RegExp(expect.words));
const cards=panel.query(e=>e.getAttribute('data-delegated')&&e.tagName==='ARTICLE');
assert.deepEqual(cards.map(c=>c.getAttribute('data-delegated')),expect.order);
const ruling=cards.find(c=>c.getAttribute('data-delegated')===expect.ruling);
assert.match(ruling.textContent,/never overwrite an archived response/);
assert.match(ruling.textContent,/agent added: (<p>)?says stored/);
const action=(card,name)=>card.query(e=>e.getAttribute('data-delegated-action')===name)[0];
action(ruling,'reject').dispatch('click');
await settle();
assert.ok(posts.at(-1)[0].endsWith('/discussions/confirmations'));
assert.deepEqual(posts.at(-1)[1],{target:expect.ruling,state:'rejected'});
action(ruling,'flag').dispatch('click');
await settle();
assert.ok(posts.at(-1)[0].endsWith('/discussions/review-flags'));
assert.deepEqual(posts.at(-1)[1],{target:expect.ruling});
action(ruling,'confirm').dispatch('click');
await settle();
assert.deepEqual(posts.at(-1)[1],{target:expect.ruling,state:'confirmed'});
// Turning it off needs no confirmation dialog.
panel.query(e=>e.getAttribute('data-delegation')==='off')[0].dispatch('click');
await settle();
assert.ok(posts.at(-1)[0].endsWith('/discussions/review-delegation'));
assert.deepEqual(posts.at(-1)[1],{on:false});

// ---- Off: the queue panel with Confirm all, and the switch; turning on asks first.
// What was confirmed for the user before stays listed.
node=await page(off);
safe(node);
const queue=node.byClass('discuss-confirm-panel')[0];
assert.ok(queue,'the queue');
assert.match(queue.textContent,/Confirm all/);
const offPanel=node.byClass('discuss-delegated-panel')[0];
assert.match(offPanel.textContent,/off/);
const turnOn=offPanel.query(e=>e.getAttribute('data-delegation')==='on')[0];
let asked=0;
globalThis.confirm=()=>{asked+=1;return false;};
const before=posts.length;
turnOn.dispatch('click');
await settle();
assert.equal(asked,1);
assert.equal(posts.length,before,'declined: nothing sent');
globalThis.confirm=()=>true;
turnOn.dispatch('click');
await settle();
assert.deepEqual(posts.at(-1)[1],{on:true});

// ---- An older server: no setting, no panel.
const old=clone(off);
delete old.data.review_delegation;
delete old.data.delegated;
node=await page(old);
safe(node);
assert.equal(node.byClass('discuss-delegated-panel').length,0);
console.log('delegated confirmation panel passed');
