// Delegated confirmation is retired from the topic page (spec 15 A10): with the setting
// on or off, and from an older server, the page shows neither the delegated list nor the
// confirm queue, and renders without error.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const {installDom,toHtml}=await import('./dom_shim.mjs');
installDom();
const {discussionsPage}=await import('/research/discussions.js');
const {on,off}=JSON.parse(readFileSync(process.env.DELEGATION_PAYLOAD,'utf8'));
const clone=x=>JSON.parse(JSON.stringify(x));
const page=async payload=>(await discussionsPage({
  project:'mockid',arg:payload.data.topic_id,kind:'round',
  params:new URLSearchParams(''),api:async()=>clone(payload),
})).node;
const safe=node=>assert.doesNotMatch(toHtml(node),/\[object (?:Object|HTMLElement)\]|undefined/);
const old=clone(off);
delete old.data.review_delegation;
delete old.data.delegated;
for(const payload of [on,off,old]){
  assert.ok(payload.data.topic_id);
  const node=await page(payload);
  safe(node);
  assert.equal(node.byClass('discuss-delegated-panel').length,0);
  assert.equal(node.byClass('discuss-confirm-panel').length,0);
  assert.equal(node.query(e=>e.getAttribute('data-delegation')).length,0);
  assert.ok(!node.textContent.includes('Confirmed for you by the agent'));
}
console.log('delegated confirmation panel retired');
