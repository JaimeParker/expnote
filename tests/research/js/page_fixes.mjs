// Page behaviour that needs no server payload (invented placeholder content): the request time
// limit and its wording, the pending cue on a pressed button, a Question's record page, an archive annotation's
// record page without an empty first panel.
import assert from 'node:assert/strict';
const {installDom,toHtml}=await import('./dom_shim.mjs');
installDom();
const {fetchJson,RequestTimeout,REQUEST_TIMEOUT_MS}=await import('/research/request.js');
const {h,holdCard,pressedButton}=await import('/research/ui.js');
const {PAGES}=await import('/research/pages.js');
const {publishRefusal}=await import('/research/annotator.js');
const settle=()=>new Promise((r)=>setTimeout(r,0));

// ---- the request helper: 30 s, an AbortController, a readable error.
assert.equal(REQUEST_TIMEOUT_MS,30000);
let seenSignal=null;
globalThis.fetch=(url,options)=>new Promise((_resolve,reject)=>{
  seenSignal=options.signal;
  options.signal.addEventListener('abort',()=>reject(Object.assign(new Error('aborted'),{name:'AbortError'})));
});
await assert.rejects(fetchJson('/x',{},10),(e)=>{
  assert.ok(e instanceof RequestTimeout);
  assert.equal(e.code,'TIMEOUT');
  assert.match(e.message,/没有回应/);
  assert.match(e.message,/did not answer within 0 seconds|did not answer/);
  return true;
});
assert.ok(seenSignal.aborted,'the request was aborted');
// The caller's own abort stays an AbortError, not a timeout.
const outer=new AbortController();
const pending=fetchJson('/x',{signal:outer.signal},5000);
outer.abort();
await assert.rejects(pending,(e)=>e.name==='AbortError'&&!(e instanceof RequestTimeout));
// A body that never ends counts too.
globalThis.fetch=async(url,options)=>({ok:true,status:200,json:()=>new Promise((_r,reject)=>options.signal.addEventListener('abort',()=>reject(Object.assign(new Error('aborted'),{name:'AbortError'}))))});
await assert.rejects(fetchJson('/x',{},10),(e)=>e instanceof RequestTimeout);
// An answer in time is returned with its parsed body; a body that is not JSON is null.
globalThis.fetch=async()=>({ok:true,status:200,json:async()=>({ok:true})});
assert.deepEqual((await fetchJson('/x')).body,{ok:true});
globalThis.fetch=async()=>({ok:false,status:502,json:async()=>{throw new SyntaxError('no json');}});
const bad=await fetchJson('/x');
assert.equal(bad.body,null);assert.equal(bad.response.status,502);

// ---- the TIMEOUT wording: the server did not answer in time, so the act may or may not have been
// recorded; the text says the outcome is unknown and that reloading shows the current state.
{
  const timeout=new RequestTimeout(30000);
  assert.equal(timeout.code,'TIMEOUT');
  assert.match(timeout.message,/服务器 30 秒内没有回应/);
  assert.match(timeout.remediation,/是否已经记录/);
  assert.match(timeout.remediation,/Whether the act was recorded is unknown/);
  assert.match(timeout.remediation,/重新载入页面会显示当前的状态/);
  assert.match(timeout.remediation,/reloading the page shows the current state/);
  for (const text of [timeout.message,timeout.remediation]) {
    assert.doesNotMatch(text,/可能没有生效|may not have been recorded|请求已放弃/);
  }

  const {lead}=publishRefusal(timeout);
  assert.match(lead,/发布没有得到回应/);
  assert.match(lead,/无法知道这一批是否已经发布/);
  assert.match(lead,/重新载入页面查看当前状态/);
  assert.doesNotMatch(lead,/可能没有发布/);
}

// ---- the pending cue: the pressed button, the card's buttons.
let release;
const card=h('article',null,
  h('button',{type:'button','data-b':'one',onclick:()=>{release=holdCard(pressedButton());}},'One'),
  h('button',{type:'button','data-b':'two'},'Two'));
const [one,two]=card.byTag('button');
one.dispatch('click');
assert.equal(pressedButton(),null,'nothing is pressed once the handler returned');
assert.ok(one.hasAttribute('disabled')&&two.hasAttribute('disabled'));
assert.equal(one.getAttribute('class')??'', 'is-pending');
assert.equal(one.getAttribute('aria-busy'),'true');
assert.equal(two.getAttribute('class'),null);
release();
assert.ok(!one.hasAttribute('disabled')&&!two.hasAttribute('disabled'));
assert.equal(one.getAttribute('aria-busy'),null);
// A button already disabled stays disabled; no pressed button changes nothing.
two.setAttribute('disabled','');
one.dispatch('click');release();
assert.ok(two.hasAttribute('disabled'));
assert.equal(holdCard(null)(),undefined);

// ---- a record page of a Question lists where it was raised (B2); a Risk too.
const record=(data)=>async(path)=>{
  if(path.includes('/trace/'))throw new Error('no trace');
  return {ok:true,data};
};
const base={links:{out:[],in:[]},sources:[],history:[],words:[],archive:null,supersededBy:[]};
async function recordPage(data){
  const view=await PAGES.m({project:'mockid',arg:data.record.id,params:new URLSearchParams(),api:record(data)});
  assert.doesNotMatch(toHtml(view.node),/\[object (?:Object|HTMLElement)\]|>undefined<|>null</);
  return view.node;
}
let node=await recordPage({...base,record:{id:'QST-0001',kind:'question',title:'Invented question?',text:'Invented question?',status:'open',answer:'',raisedIn:['20260101_invented','DOC-0001','ANN-0002']}});
const raised=node.byClass('m-raised')[0];
assert.ok(raised,'a Question lists where it was raised');
assert.deepEqual(raised.byTag('a').map((a)=>a.getAttribute('href')),['#/p/mockid/m/20260101_invented','#/p/mockid/m/DOC-0001','#/p/mockid/m/ANN-0002']);
node=await recordPage({...base,record:{id:'QST-0002',kind:'question',title:'Invented?',text:'Invented?',status:'open',answer:'',raisedIn:[]}});
assert.equal(node.byClass('m-raised').length,0,'nothing raised-in, nothing listed');
node=await recordPage({...base,record:{id:'RSK-0001',kind:'risk',title:'Invented',statement:'Invented risk.',fallback:'Invented fallback.',raisedIn:['20260101_invented']}});
assert.equal(node.byClass('m-raised')[0].byTag('a').length,1);

// ---- an archive annotation: no near-empty first panel (P19).
const panelTitles=(root)=>root.query((e)=>e.tagName==='SECTION').map((s)=>s.byTag('h2')[0]?.textContent||'');
const row={id:'ANN-0007',doc_id:'DOC-0001',version_seq:2,status:'open',kind:'question',body:'Invented annotation.',anchor_json:'{"exact":"invented quote"}',author_type:'user'};
const archived={...base,record:{id:'ANN-0007',kind:'annotation',title:'ANN-0007',status:'open',doc_id:'DOC-0001',version_seq:2},archive:{table:'annotations',key:'ANN-0007',row},replies:[],successors:{supersedes:[],agreements:[],terms:[]}};
node=await recordPage(archived);
const titles=panelTitles(node);
assert.ok(titles.some((t)=>t.startsWith('Archive')),`the archive panel: ${titles}`);
assert.ok(!titles.includes('annotation'),`no empty panel titled with the kind: ${titles}`);
assert.equal(node.byClass('m-fields').length,1,'one Fields list, the old row\'s');
assert.ok(node.byClass('m-annotation')[0].textContent.includes('Invented annotation.'));
// The old row gone: the record's own fields are still reachable.
node=await recordPage({...archived,archive:{table:'annotations',key:'ANN-0007',row:null}});
assert.equal(node.byClass('m-fields').length,1);
// A live annotation keeps its panel.
node=await recordPage({...archived,archive:null,record:{...row,...archived.record}});
assert.ok(panelTitles(node).includes('annotation'));
console.log('page fixes ok');
