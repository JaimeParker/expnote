// The publish dialog of a batch of annotations (invented placeholder content):
// built from the project's options, it publishes nothing without a choice, an
// option that needs text needs text, and it sends what the user typed as typed.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {installDom} from './dom_shim.mjs';

installDom();
globalThis.MutationObserver=class {observe(){} disconnect(){}};
globalThis.innerWidth=1200;globalThis.innerHeight=800;
const {publishDialog,batchState,batchList,annotate}=await import('/research/annotator.js');
const {Element_}=await import('./dom_shim.mjs');
// The production browser supplies these; the page's document text is empty here.
Element_.prototype.matches=function(){return false;};
Element_.prototype.closest=function(){return null;};
const actions=JSON.parse(readFileSync(process.env.BATCH_ACTIONS,'utf8'));
const shownOf=list=>list.map(a=>({key:a.key,label:a.label,needsText:Boolean(a.needsText)}));
const settle=()=>new Promise(resolve=>setTimeout(resolve,0));
const radios=dialog=>dialog.byTag('input').filter(n=>n.getAttribute('type')==='radio');
// What the browser does when the user picks a radio of the group.
const choose=(dialog,key)=>{
  for(const r of radios(dialog))r.checked=r.getAttribute('data-action')===key;
  radios(dialog).find(r=>r.getAttribute('data-action')===key).dispatch('change');
};
const checkedOf=dialog=>radios(dialog).filter(r=>r.checked).map(r=>r.getAttribute('data-action'));
const submitOf=dialog=>dialog.byTag('button').find(b=>b.textContent.startsWith('发布'));

// All four options, in order, each with its label; a text box for `free` only.
let sent=[];
let dialog=publishDialog(actions,2,choice=>{sent.push(choice);});
assert.deepEqual(radios(dialog).map(r=>r.getAttribute('data-action')),['rewrite','research','free','record-only']);
for(const action of actions)assert.ok(dialog.textContent.includes(action.label),action.label);
assert.deepEqual(dialog.byTag('textarea').map(t=>t.getAttribute('data-instruction')),['free']);
assert.match(submitOf(dialog).textContent,/发布 2 条批注/);

// No choice: the button is disabled, and a click sends nothing.
assert.ok(submitOf(dialog).hasAttribute('disabled'));
submitOf(dialog).dispatch('click');await settle();
assert.deepEqual(sent,[]);
assert.match(dialog.textContent,/请选择一项/);

// `free` without text sends nothing; with text it sends the text as typed.
choose(dialog,'free');
assert.ok(submitOf(dialog).hasAttribute('disabled'));
const box=dialog.byTag('textarea')[0];
box.value='   ';box.dispatch('input');
assert.ok(submitOf(dialog).hasAttribute('disabled'));
submitOf(dialog).dispatch('click');await settle();
assert.deepEqual(sent,[]);
box.value='  Placeholder instruction.  ';box.dispatch('input');
assert.ok(!submitOf(dialog).hasAttribute('disabled'));
submitOf(dialog).dispatch('click');await settle();
assert.deepEqual(sent,[{action:'free',instruction:'  Placeholder instruction.  ',shownActions:shownOf(actions)}]);

// An option without text sends no instruction, even after text was typed; the
// box is disabled, keeps its text, and sends it again when `free` is picked back.
sent=[];
choose(dialog,'rewrite');
assert.ok(box.hasAttribute('disabled'));
assert.equal(box.value,'  Placeholder instruction.  ');
assert.deepEqual(checkedOf(dialog),['rewrite']);
submitOf(dialog).dispatch('click');await settle();
assert.deepEqual(sent,[{action:'rewrite',shownActions:shownOf(actions)}]);
sent=[];
choose(dialog,'free');
assert.ok(!box.hasAttribute('disabled'));
assert.equal(box.value,'  Placeholder instruction.  ');
submitOf(dialog).dispatch('click');await settle();
assert.deepEqual(sent,[{action:'free',instruction:'  Placeholder instruction.  ',shownActions:shownOf(actions)}]);

// Typing (or focusing) in the box while another radio is checked checks the
// radio of its option, and the posted action is that option.
sent=[];
dialog=publishDialog(actions,1,choice=>{sent.push(choice);});
const typed=dialog.byTag('textarea')[0];
assert.ok(typed.hasAttribute('disabled'));
choose(dialog,'rewrite');
assert.ok(typed.hasAttribute('disabled'));
typed.value='Typed after picking another option.';typed.dispatch('input');
assert.deepEqual(checkedOf(dialog),['free']);
assert.ok(!typed.hasAttribute('disabled'));
submitOf(dialog).dispatch('click');await settle();
assert.deepEqual(sent,[{action:'free',instruction:'Typed after picking another option.',shownActions:shownOf(actions)}]);
sent=[];
dialog=publishDialog(actions,1,choice=>{sent.push(choice);});
choose(dialog,'research');
dialog.byTag('textarea')[0].dispatch('focus');
assert.deepEqual(checkedOf(dialog),['free']);

// Picking another option after typing posts that option and no text; the text
// stays in the box.
sent=[];
const kept=dialog.byTag('textarea')[0];
kept.value='Kept placeholder text.';kept.dispatch('input');
choose(dialog,'record-only');
assert.ok(kept.hasAttribute('disabled'));
submitOf(dialog).dispatch('click');await settle();
assert.deepEqual(sent,[{action:'record-only',shownActions:shownOf(actions)}]);
assert.equal(kept.value,'Kept placeholder text.');

// A refused publish shows the reason in the dialog.
dialog=publishDialog(actions,1,async()=>{throw new Error('refused for a placeholder reason');});
choose(dialog,'record-only');
submitOf(dialog).dispatch('click');await settle();await settle();
assert.match(dialog.textContent,/refused for a placeholder reason/);

// A refusal is said in the dialog's language first, with the server's words under it.
dialog=publishDialog(actions,1,async()=>{const e=new Error('the batch changed since the page was loaded');e.code='PAGE_STALE';e.status=409;throw e;});
choose(dialog,'record-only');
submitOf(dialog).dispatch('click');await settle();await settle();
assert.match(dialog.textContent,/没有发布/);
assert.match(dialog.textContent,/PAGE_STALE: the batch changed since the page was loaded/);
assert.match(dialog.byClass('annotation-error')[0].textContent,/^这一批批注在你打开页面之后已被改动/);
dialog=publishDialog(actions,1,async()=>{const e=new Error('The server did not answer.');e.code='TIMEOUT';throw e;});
choose(dialog,'record-only');
submitOf(dialog).dispatch('click');await settle();await settle();
assert.match(dialog.textContent,/发布没有得到回应/);

// The button is disabled while the request runs: a second press sends nothing; after a
// refusal it can be pressed again.
let release,calls=0;
dialog=publishDialog(actions,1,()=>{calls++;return new Promise((resolve,reject)=>{release=reject;});});
choose(dialog,'record-only');
submitOf(dialog).dispatch('click');submitOf(dialog).dispatch('click');
await settle();
assert.equal(calls,1,'one request per press');
assert.ok(submitOf(dialog).hasAttribute('disabled'));
assert.equal(submitOf(dialog).getAttribute('aria-busy'),'true');
release(new Error('refused for a placeholder reason'));
await settle();await settle();
assert.ok(!submitOf(dialog).hasAttribute('disabled'));
assert.equal(submitOf(dialog).getAttribute('aria-busy'),null);
submitOf(dialog).dispatch('click');await settle();
assert.equal(calls,2);

// Esc closes the dialog (the browser fires `close`): it leaves the page and the cancel hook runs.
let cancelled=0;
const host=new Element_('body');
dialog=publishDialog(actions,1,()=>{},()=>{cancelled++;});
host.append(dialog);
assert.equal(host.children.length,1);
dialog.dispatch('close');
assert.equal(host.children.length,0,'no dialog left in the page');
assert.equal(cancelled,1);

// Tab order: the radios and the text box, then Publish, then Cancel.
dialog=publishDialog(actions,1,()=>{});
const order=dialog.query(e=>['INPUT','TEXTAREA','BUTTON'].includes(e.tagName)).map(e=>e.tagName==='BUTTON'?e.textContent.slice(0,2):e.tagName);
assert.deepEqual(order.slice(-2),['发布','取消']);

// A changed option set changes the dialog.
const changed=[actions[0],actions[3],{key:'summary',label:'Placeholder summary option',delivers:'document',needsText:false}];
dialog=publishDialog(changed,1,()=>{});
assert.deepEqual(radios(dialog).map(r=>r.getAttribute('data-action')),['rewrite','record-only','summary']);
assert.ok(dialog.textContent.includes('Placeholder summary option'));
assert.ok(!dialog.textContent.includes(actions[1].label));
assert.equal(dialog.byTag('textarea').length,0);
dialog=publishDialog([],1,()=>{});
assert.equal(radios(dialog).length,0);
assert.ok(submitOf(dialog).hasAttribute('disabled'));

// What a published batch shows.
const label=actions[0].label;
assert.equal(batchState({state:'history'}),'发布于选项对话框之前');
assert.equal(batchState({state:'notes',action:{key:'record-only',label:actions[3].label}}),'你的笔记');
assert.equal(batchState({state:'open',action:{key:'free',label:'Free'},instruction:'Typed.'}),'已交给 agent：Free（Typed.）');
assert.equal(batchState({state:'open',action:{key:'rewrite',label}}),`已交给 agent：${label}`);
assert.equal(batchState({state:'delivered',delivered:{doc:'DOC-0041',versionSeq:1}}),'已交付：DOC-0041 v1');
assert.equal(batchState({state:'delivered',delivered:null,deliveredRecords:['DSN-0001']}),'已交付：DSN-0001');
assert.match(batchState({state:'uninstructed'}),/尚无指示/);
const list=batchList([{batchId:'BAT-0001',state:'delivered',delivered:{doc:'DOC-0002',versionSeq:3}}],'mockid');
assert.match(list.byTag('a')[0].getAttribute('href'),/methodology\/doc\/DOC-0002\?v=3/);

// On the page: the publish button opens the dialog; the choice goes with the write.
const writes=[];
const data={doc_id:'DOC-0001',sha256:'x',project_id:'mockid',batchActions:actions,activeDraftBatch:{batch_id:'BAT-0009',version:4},
  batches:[{batchId:'BAT-0003',state:'history'}],
  annotations:[{id:'ANN-0001',author_type:'user',status:'draft',visibility:'draft',version:1,body:'Draft',anchor:{exact:'x'}}]};
const panel=annotate(new Element_('article'),data,async(...args)=>{writes.push(args);},async()=>{},false,new Element_('div'));
assert.match(panel.textContent,/发布于选项对话框之前/);
panel.byTag('button').find(b=>/文档批注完成/.test(b.textContent)).dispatch('click');
const opened=document.body.byClass('batch-publish-dialog').at(-1);
assert.ok(opened,'dialog opened');
submitOf(opened).dispatch('click');await settle();
assert.deepEqual(writes,[]);
choose(opened,'record-only');
submitOf(opened).dispatch('click');await settle();
assert.deepEqual(writes,[['batches/BAT-0009/publish',{expectedVersion:4,action:'record-only',shownActions:shownOf(actions)}]]);
console.log('batch publish dialog passed');

// ---- i18n: golden locks the mixed catalog; stock display labels localize while the
// raw shownActions stay byte-identical; an open dialog survives a language switch -----
{
  const i18n = await import('/research/i18n-research.js');
  const {setLang, t, _inspect} = i18n;
  const golden = JSON.parse(readFileSync(new URL('./i18n-discussions.golden.json', import.meta.url), 'utf8'));
  const mixedKeys = Object.keys(_inspect().domainKeys.discussions.mixed).sort();
  assert.deepEqual(Object.keys(golden).sort(), mixedKeys, 'golden locks exactly the mixed keys');
  for (const [key, value] of Object.entries(golden)) {
    if (!value.includes('{')) assert.equal(t(key, {}, {lang:'mixed'}), value, key);
  }
  assert.equal(t('ann.batchAction.rewrite', {}, {lang:'en'}), 'Rewrite the current document from the annotations (a new version of the same document)');
  assert.equal(t('ann.batchAction.rewrite', {}, {lang:'zh'}), actions[0].label);
  assert.equal(t('ann.batchAction.rewrite', {}, {lang:'mixed'}), actions[0].label);

  // The same publish posts byte-identical JSON in en, zh and mixed.
  const posted = {};
  for (const lang of ['en', 'zh', 'mixed']) {
    setLang(lang);
    let sent = null;
    const d = publishDialog(actions, 2, c => { sent = c; });
    document.body.append(d);
    choose(d, 'free');
    const box = d.byTag('textarea')[0];
    box.value = 'byte identical'; box.dispatch('input');
    d.byTag('button').find(b => /Publish|发布/.test(b.textContent)).dispatch('click');
    await settle();
    posted[lang] = JSON.stringify(sent);
    d.dispatch('close');
  }
  assert.equal(posted.en, posted.zh);
  assert.equal(posted.zh, posted.mixed);
  assert.deepEqual(JSON.parse(posted.en).shownActions, shownOf(actions));

  // Live switch: selected radio and typed instruction are kept, chrome relocalizes.
  setLang('mixed');
  const live = publishDialog(actions, 1, () => {});
  document.body.append(live);
  choose(live, 'free');
  const liveBox = live.byTag('textarea')[0];
  liveBox.value = 'still typing'; liveBox.dispatch('input');
  setLang('en');
  assert.equal(live.parent, document.body);
  assert.equal(liveBox.value, 'still typing');
  assert.deepEqual(checkedOf(live), ['free']);
  assert.match(live.textContent, /What should the agent do/);
  assert.match(live.textContent, /Write an instruction freely/);
  setLang('mixed');
  assert.equal(liveBox.value, 'still typing');
  live.dispatch('close');
  console.log('i18n golden, stock payload identity and live dialog switching passed');
}

// ---- Track T5 adapter: capabilities.batches=false hides the publish queue
// and the published-batch list entirely (Overview pages have no batches) ----
{
  const gated = {doc_id:'DOC-0001', sha256:'x', project_id:'mockid', batchActions:actions, activeDraftBatch:{batch_id:'BAT-0009', version:4},
    batches:[{batchId:'BAT-0003', state:'history'}],
    annotations:[{id:'ANN-0001', author_type:'user', status:'draft', visibility:'draft', version:1, body:'Draft', anchor:{exact:'x'}}]};
  const hiddenPanel = annotate(new Element_('article'), gated, async () => {}, async () => {}, false, new Element_('div'), null, {capabilities:{batches:false}});
  assert.equal(hiddenPanel.byClass('annotation-queue').length, 0, 'publish queue hidden');
  assert.equal(hiddenPanel.byClass('batch-list').length, 0, 'batch list hidden');
  assert.ok(!hiddenPanel.byTag('button').some(b => /文档批注完成|finished drafting|Publish/.test(b.textContent)), 'no publish button');
  const viaData = annotate(new Element_('article'), {...gated, capabilities:{batches:false}}, async () => {}, async () => {}, false, new Element_('div'));
  assert.equal(viaData.byClass('annotation-queue').length, 0, 'data.capabilities.batches=false also hides');
  const custom = batchList([{batchId:'BAT-0001', state:'delivered', delivered:{doc:'DOC-0002', versionSeq:3}}], 'mockid', {hrefFor: ref => ref.kind === 'batch' ? '#/custom/doc/' + ref.docId + '?v=' + ref.versionSeq : null});
  assert.equal(custom.byTag('a')[0].getAttribute('href'), '#/custom/doc/DOC-0002?v=3', 'batchList honours adapter hrefFor');
  console.log('batch UI hidden when capabilities.batches=false passed');
}
