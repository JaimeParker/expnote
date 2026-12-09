// The topic payload produced by the API (QUEUE_PAYLOAD file) still carries the old review
// queue with each item's kind and verbatim quote; the topic page no longer shows that
// queue (spec 15 A10: the user's queue is the methodology page's, 6.4).
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const {installDom,toHtml}=await import('./dom_shim.mjs');
installDom();
const {discussionsPage}=await import('/research/discussions.js');
const payload=JSON.parse(readFileSync(process.env.QUEUE_PAYLOAD,'utf8'));
const kinds=new Set(payload.unconfirmed.map(a=>a.queueKind));
for(const kind of JSON.parse(process.env.QUEUE_KINDS))assert.ok(kinds.has(kind),`payload lacks queue kind ${kind}`);
for(const item of payload.unconfirmed){
  assert.ok(item.target&&item.queueKind&&typeof item.body==='string',`queue item fields: ${JSON.stringify(item)}`);
  assert.ok(item.quote,`queue item ${item.target} (${item.queueKind}) has no quote`);
}
const ctx={project:'p',arg:payload.topic_id,kind:'round',params:new URLSearchParams(),api:async()=>({data:payload})};
const view=(await discussionsPage(ctx)).node;
assert.equal(view.byClass('discuss-confirm-panel').length,0);
assert.equal(view.byClass('discuss-queue-quote').length,0);
assert.ok(!view.textContent.includes('Confirm what was recorded as your words'));
assert.doesNotMatch(toHtml(view),/\[object (?:Object|HTMLElement)\]/);
