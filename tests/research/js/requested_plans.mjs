// The methodology page's list of plans the user asked for that no record links yet
// (PLANS_PAYLOAD, written by test_requested_plans.py): one entry per plan with its
// id linked to the plan's record page, its title, the user's words as the record pages
// show them, and the agent's prediction labelled as the agent's; no button; absent when
// empty and on a payload without the key (an older server).
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const {installDom,toHtml}=await import('./dom_shim.mjs');
installDom();
const {PAGES}=await import('/research/pages.js');
const P=JSON.parse(readFileSync(process.env.PLANS_PAYLOAD,'utf8'));
const clone=(x)=>JSON.parse(JSON.stringify(x));
const safe=(node)=>assert.doesNotMatch(toHtml(node),/\[object (?:Object|HTMLElement)\]|>undefined<|>null</);

async function render(payload){
  const ctx={project:'mockid',arg:'',params:new URLSearchParams(),
    api:async(path)=>{assert.equal(path,'/projects/mockid/methodology');return clone(payload);},
    post:async()=>assert.fail('the list sends nothing')};
  return (await PAGES.methodology(ctx)).node;
}

let node=await render(P.page);
safe(node);
const panel=node.byClass('m-requested-plans-panel')[0];
assert.ok(panel,'the panel is there');
const head=panel.byTag('h2')[0].textContent;
assert.ok(head.startsWith('Plans requested by the user, not yet linked to a record'),head);
assert.ok(head.includes('你要求的 plan'),head);
const items=panel.byTag('li').filter((li)=>li.getAttribute('data-plan'));
assert.deepEqual(items.map((li)=>li.getAttribute('data-plan')),P.plans.listed);
const first=items[0];
assert.equal(first.byTag('a')[0].getAttribute('href'),'#/p/mockid/m/PLAN-901');
assert.equal(first.byTag('a')[0].textContent,'PLAN-901');
assert.ok(first.textContent.includes('Placeholder plan 901'));
// The user's words as a record page shows them.
const said=first.byClass('m-words-item')[0];
assert.equal(said.getAttribute('data-kind'),'quote');
assert.equal(said.byTag('blockquote')[0].textContent,'Run the placeholder plan.');
assert.ok(said.textContent.includes('你的原话'));
// No prediction: no prediction line. A prediction is labelled as the agent's.
assert.equal(first.byClass('m-plan-prediction').length,0);
const second=items.find((li)=>li.getAttribute('data-plan')===P.plans.with_prediction);
const prediction=second.byClass('m-plan-prediction')[0];
assert.ok(prediction.textContent.includes('recorded by the agent'));
assert.ok(prediction.textContent.includes('The invented measure will rise.'));
assert.ok(!said.textContent.includes('The invented measure'),'the prediction is not among the user\'s words');
// Read-only.
assert.equal(panel.query((e)=>['BUTTON','TEXTAREA','INPUT','FORM'].includes(e.tagName)).length,0);
// Absent when empty and on an older server's payload.
const none=clone(P.page);
none.data.requestedPlans=[];
node=await render(none);
safe(node);
assert.equal(node.byClass('m-requested-plans-panel').length,0);
delete none.data.requestedPlans;
node=await render(none);
safe(node);
assert.equal(node.byClass('m-requested-plans-panel').length,0);
