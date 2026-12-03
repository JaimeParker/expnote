// Renders a topic payload produced by the API (QUEUE_PAYLOAD file) and checks
// that every review-queue item shows its kind and its verbatim quote.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const {installDom}=await import('./dom_shim.mjs');
installDom();
const {discussionsPage}=await import('/research/discussions.js');
const payload=JSON.parse(readFileSync(process.env.QUEUE_PAYLOAD,'utf8'));
const ctx={project:'p',arg:payload.topic_id,kind:'round',params:new URLSearchParams(),api:async()=>({data:payload})};
const view=(await discussionsPage(ctx)).node;
const quotes=view.byClass('discuss-queue-quote');
const kinds=new Set(payload.unconfirmed.map(a=>a.queueKind));
for(const kind of JSON.parse(process.env.QUEUE_KINDS))assert.ok(kinds.has(kind),`payload lacks queue kind ${kind}`);
for(const item of payload.unconfirmed){
  assert.ok(item.target&&item.queueKind&&typeof item.body==='string',`queue item fields: ${JSON.stringify(item)}`);
  assert.ok(item.quote,`queue item ${item.target} (${item.queueKind}) has no quote`);
  const shown=quotes.find(q=>q.getAttribute('data-queue-quote')===item.target);
  assert.ok(shown,`no quote rendered for ${item.target}`);
  assert.equal(shown.textContent,item.quote);
  if(item.warning)assert.ok(view.textContent.includes(item.warning),`warning not shown for ${item.target}`);
}
