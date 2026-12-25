// The publish dialog of a batch of annotations: the request form. It splits
// the drafts into send/notes, lets the user ask for a rewrite and/or
// follow-up research with an optional note, shows refusals in its own
// language, and disables its button while a request runs.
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
const settle=()=>new Promise(resolve=>setTimeout(resolve,0));
const checksOf=dialog=>dialog.byTag('input').filter(i=>i.getAttribute('type')==='checkbox');
const noteOf=dialog=>dialog.byTag('textarea')[0];
const submitOf=dialog=>dialog.byTag('button').find(b=>/^(Send|发送)/.test(b.textContent));
const check=dialog=>dialog.byClass('batch-publish-ack-hint')[0];

// The summary line splits send/notes (the older per-category counts object
// still works: everything but `note` is sent), with rewrite/research
// checkboxes, a note box, and the acknowledge hint while neither box is
// checked and the note is empty.
let sent=[];
let dialog=publishDialog({read:2,note:1},choice=>{sent.push(choice);});
assert.deepEqual(dialog.byClass('batch-publish-summary-row'),[],'no per-category rows');
assert.equal(dialog.byClass('batch-publish-summary-line')[0].textContent,'2 条批注将发送 · 1 条笔记待归档');
assert.equal(checksOf(dialog).length,2);
assert.deepEqual(dialog.byClass('batch-publish-request-option').map(l=>l.textContent),['改写当前文档','进行后续调研']);
assert.equal(noteOf(dialog).getAttribute('aria-label'),'给 agent 的备注（可选）');
assert.equal(check(dialog).hidden,false,'hint shown when nothing is checked and the note is empty');
assert.match(dialog.textContent,/将这些批注发送给 agent/);
assert.match(submitOf(dialog).textContent,/发送 3 条批注/);
assert.ok(!submitOf(dialog).hasAttribute('disabled'));
submitOf(dialog).dispatch('click');await settle();
assert.deepEqual(sent,[{request:{rewrite:false,research:false,note:''},counts:{send:2,notes:1}}]);

// Checking a box or writing a note hides the hint; clearing both shows it again.
dialog=publishDialog({send:5,notes:0},()=>{});
assert.match(dialog.byClass('batch-publish-summary-line')[0].textContent,/5 条批注将发送 · 0 条笔记待归档/);
assert.match(submitOf(dialog).textContent,/发送 5 条批注/);
checksOf(dialog)[0].checked=true;checksOf(dialog)[0].dispatch('change');
assert.equal(check(dialog).hidden,true,'hint hidden once a box is checked');
checksOf(dialog)[0].checked=false;checksOf(dialog)[0].dispatch('change');
assert.equal(check(dialog).hidden,false);
noteOf(dialog).value='  ';noteOf(dialog).dispatch('input');
assert.equal(check(dialog).hidden,false,'whitespace-only note counts as empty');
noteOf(dialog).value='one line';noteOf(dialog).dispatch('input');
assert.equal(check(dialog).hidden,true,'hint hidden once a note is written');

// Notes-only (send === 0): no checkboxes, no note box, no ack hint — a
// line saying nothing is sent, and the posted request stays empty.
sent=[];
dialog=publishDialog({send:0,notes:2},choice=>{sent.push(choice);});
assert.equal(checksOf(dialog).length,0,'notes-only: no checkboxes');
assert.equal(dialog.byTag('textarea').length,0,'notes-only: no note textarea');
assert.equal(dialog.byClass('batch-publish-request-option').length,0,'notes-only: no request options');
assert.equal(dialog.byClass('batch-publish-ack-hint').length,0,'notes-only: no ack hint');
assert.equal(dialog.byClass('batch-publish-notes-only')[0].textContent,'仅归档笔记，无需 agent 处理。','notes-only line');
assert.match(dialog.byClass('batch-publish-summary-line')[0].textContent,/0 条批注将发送 · 2 条笔记待归档/);
assert.ok(!submitOf(dialog).hasAttribute('disabled'),'notes-only can still publish the notes');
submitOf(dialog).dispatch('click');await settle();
assert.deepEqual(sent,[{request:{rewrite:false,research:false,note:''},counts:{send:0,notes:2}}],'notes-only posts an empty request');
// The older per-category counts object reads the same way (`note` only).
dialog=publishDialog({note:1},()=>{});
assert.equal(dialog.byTag('input').length,0,'notes-only via {note}: no checkboxes');
assert.equal(dialog.byTag('textarea').length,0,'notes-only via {note}: no note textarea');
assert.equal(dialog.byClass('batch-publish-notes-only')[0].textContent,'仅归档笔记，无需 agent 处理。');

// No drafts: no form and the button cannot publish.
dialog=publishDialog({},()=>{});
assert.equal(dialog.byTag('input').length,0);
assert.equal(dialog.byTag('textarea').length,0);
assert.ok(submitOf(dialog).hasAttribute('disabled'));
assert.match(dialog.textContent,/没有待发送的批注/);

// A refused publish shows the reason in the dialog.
dialog=publishDialog({send:1,notes:0},async()=>{throw new Error('refused for a placeholder reason');});
submitOf(dialog).dispatch('click');await settle();await settle();
assert.match(dialog.textContent,/refused for a placeholder reason/);

// A refusal is said in the dialog's language first, with the server's words under it;
// stale counts come back as BATCH_DRAFTS_CHANGED (409) and read as the stale lead.
dialog=publishDialog({send:1,notes:0},async()=>{const e=new Error('the drafts changed since the page was loaded');e.code='BATCH_DRAFTS_CHANGED';e.status=409;throw e;});
submitOf(dialog).dispatch('click');await settle();await settle();
assert.match(dialog.textContent,/未发送任何内容/);
assert.match(dialog.textContent,/BATCH_DRAFTS_CHANGED: the drafts changed since the page was loaded/);
assert.match(dialog.byClass('annotation-error')[0].textContent,/^打开页面后这些批注有变化/);
dialog=publishDialog({send:1,notes:0},async()=>{const e=new Error('The server did not answer.');e.code='TIMEOUT';throw e;});
submitOf(dialog).dispatch('click');await settle();await settle();
assert.match(dialog.textContent,/发布没有得到回应/);

// The button is disabled while the request runs: a second press sends nothing; after a
// refusal it can be pressed again.
let release,calls=0;
dialog=publishDialog({send:1,notes:0},()=>{calls++;return new Promise((resolve,reject)=>{release=reject;});});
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
dialog=publishDialog({send:1,notes:0},()=>{},()=>{cancelled++;});
host.append(dialog);
assert.equal(host.children.length,1);
dialog.dispatch('close');
assert.equal(host.children.length,0,'no dialog left in the page');
assert.equal(cancelled,1);

// Tab order: the request controls first, then Publish, then Cancel.
dialog=publishDialog({send:1,notes:0},()=>{});
const order=dialog.query(e=>['INPUT','TEXTAREA','BUTTON'].includes(e.tagName)).map(e=>e.tagName==='BUTTON'?e.textContent.slice(0,2):e.tagName);
assert.deepEqual(order,['INPUT','INPUT','TEXTAREA','发送','取消']);

// What a published batch shows (the stock action labels are still used here).
const label=actions[0].label;
assert.equal(batchState({state:'open',request:{perItem:true}}),'已交给 agent：逐条处理');
assert.equal(batchState({state:'history'}),'发布于选项对话框之前');
assert.equal(batchState({state:'notes',action:{key:'record-only',label:actions[3].label}}),'你的笔记');
assert.equal(batchState({state:'open',action:{key:'free',label:'Free'},instruction:'Typed.'}),'已交给 agent：Free（Typed.）');
assert.equal(batchState({state:'open',action:{key:'rewrite',label}}),`已交给 agent：${label}`);
assert.equal(batchState({state:'delivered',delivered:{doc:'DOC-0041',versionSeq:1}}),'已交付：DOC-0041 v1');
assert.equal(batchState({state:'delivered',delivered:null,deliveredRecords:['DSN-0001']}),'已交付：DSN-0001');
assert.match(batchState({state:'uninstructed'}),/尚无指示/);
// Request batches name what the request asked for, with the note when present;
// neither box checked reads as read-and-acknowledge.
assert.equal(batchState({state:'open',request:{rewrite:true,research:true,note:'看 §2'}}),'已交给 agent：改写当前文档 + 进行后续调研 · 备注：看 §2');
assert.equal(batchState({state:'open',request:{rewrite:true,research:false,note:''}}),'已交给 agent：改写当前文档');
assert.equal(batchState({state:'open',request:{rewrite:false,research:true,note:'  '}}),'已交给 agent：进行后续调研');
assert.equal(batchState({state:'open',request:{rewrite:false,research:false,note:''}}),'已交给 agent：阅读并确认');
assert.equal(batchState({state:'open',request:{rewrite:false,research:false,note:'只看一眼'}}),'已交给 agent：阅读并确认 · 备注：只看一眼');
assert.equal(batchState({state:'delivered',request:{rewrite:true,research:false,note:''},delivered:{doc:'DOC-0041',versionSeq:1}}),'已交付：DOC-0041 v1','delivered request batch keeps the delivered wording');
// A closed request batch (`delivers: 'any'`) the agent acknowledged with
// `--ack` has no delivered doc and no records: it reads as acknowledged,
// with the delivery note when there is one — never an empty delivery label.
assert.equal(batchState({state:'delivered',request:{rewrite:false,research:false,note:''},action:{key:'request',delivers:'any'},delivered:null,deliveredRecords:[]}),'agent 已阅读','acknowledged request batch without a note');
assert.equal(batchState({state:'delivered',request:{rewrite:true,research:true,note:'看 §2'},action:{key:'request',delivers:'any'},delivered:null,deliveredRecords:[],deliveryNote:'看过了'}),'agent 已阅读：看过了','acknowledged request batch with a note');
assert.equal(batchState({state:'delivered',request:{rewrite:false,research:false,note:''},action:{key:'request',delivers:'any'},delivered:{doc:'DOC-0041',versionSeq:2},deliveredRecords:[]}),'已交付：DOC-0041 v2','request batch delivered with a doc keeps the delivered wording');
assert.equal(batchState({state:'delivered',request:{rewrite:false,research:false,note:''},action:{key:'request',delivers:'any'},delivered:null,deliveredRecords:['DSN-0001']}),'已交付：DSN-0001','request batch delivered with records keeps the delivered wording');
assert.equal(batchState({state:'delivered',action:{key:'read',delivers:'ack'},delivered:null,deliveredRecords:[]}),'agent 已阅读','ack action still reads as acknowledged');
const list=batchList([{batchId:'BAT-0001',state:'delivered',delivered:{doc:'DOC-0002',versionSeq:3}}],'mockid');
const progress = {total:3, delivered:3, pendingUserConfirmation:1, userResolved:1, agentResolved:1};
assert.match(batchList([{batchId:'BAT-0002',state:'delivered',progress}],'mockid').textContent, /已解决 2/);
assert.equal(progress.userResolved, 1);
assert.match(list.byTag('a')[0].getAttribute('href'),/methodology\/doc\/DOC-0002\?v=3/);

// On the page: the publish button opens the request dialog; the request and
// the send/notes counts go with the write.
const writes=[];
const data={doc_id:'DOC-0001',sha256:'x',versionSeq:1,project_id:'mockid',batchActions:actions,activeDraftBatch:{batch_id:'BAT-0009',version:4},
  batches:[{batchId:'BAT-0003',state:'history'}],
  annotations:[{id:'ANN-0001',author_type:'user',status:'draft',visibility:'draft',batch_id:'BAT-0009',version:1,body:'Draft',anchor:{exact:'x'}}]};
const panel=annotate(new Element_('article'),data,async(...args)=>{writes.push(args);},async()=>{},false,new Element_('div'));
assert.match(panel.textContent,/发布于选项对话框之前/);
panel.byTag('button').find(b=>/审阅完成/.test(b.textContent)).dispatch('click');
const opened=document.body.byClass('batch-publish-dialog').at(-1);
assert.ok(opened,'dialog opened');
assert.match(opened.byClass('batch-publish-summary-line')[0].textContent,/1 条批注将发送 · 0 条笔记待归档/);
// The page reviews the waiting annotations: the request and counts go with the
// write, and so does the selection of the ticked rows (workflow v2 B).
assert.deepEqual(opened.byClass('batch-publish-item').map(i=>i.getAttribute('data-ann-id')),['ANN-0001']);
submitOf(opened).dispatch('click');await settle();
assert.deepEqual(writes,[['docs/DOC-0001/review',{versionSeq:1,request:{rewrite:false,research:false,note:''},counts:{send:1,notes:0},
  selection:[{id:'ANN-0001',expectedVersion:1,body:'Draft',intent:null,category:'read'}]}]]);
console.log('batch publish dialog passed');

// Legacy drafts in two draft batches and a saved annotation on one version:
// "Review complete" lists them all, splitting send (everything but `note`,
// including NULL/unknown categories) from notes.
{
  const twoWrites=[];
  const twoData={doc_id:'DOC-0002',sha256:'y',versionSeq:2,project_id:'mockid',batchActions:actions,activeDraftBatch:{batch_id:'BAT-ACTIVE',version:7},batches:[],
    annotations:[
      {id:'ANN-A1',author_type:'user',status:'draft',visibility:'draft',batch_id:'BAT-ACTIVE',category:'note',version:1,body:'active note',anchor:{exact:'x'}},
      {id:'ANN-A2',author_type:'user',status:'draft',visibility:'draft',batch_id:'BAT-ACTIVE',category:null,version:1,body:'active plain',anchor:{exact:'x'}},
      {id:'ANN-A3',author_type:'user',status:'draft',visibility:'draft',batch_id:'BAT-ACTIVE',category:'bogus',version:1,body:'active unknown',anchor:{exact:'x'}},
      {id:'ANN-B1',author_type:'user',status:'draft',visibility:'draft',batch_id:'BAT-OTHER',category:'dispatch',version:1,body:'other dispatch',anchor:{exact:'x'}},
      {id:'ANN-B2',author_type:'user',status:'draft',visibility:'draft',batch_id:'BAT-OTHER',category:'revise',version:1,body:'other revise',anchor:{exact:'x'}},
    ]};
  const twoPanel=annotate(new Element_('article'),twoData,async(...args)=>{twoWrites.push(args);},async()=>{},false,new Element_('div'));
  const twoButton=twoPanel.byTag('button').find(b=>/审阅完成/.test(b.textContent));
  assert.ok(twoButton,'review button');
  assert.match(twoButton.textContent,/发送 5 条批注/,'button counts every waiting annotation');
  twoButton.dispatch('click');
  const twoDialog=document.body.byClass('batch-publish-dialog').at(-1);
  assert.ok(twoDialog,'dialog opened');
  // The summary counts the ticked rows: the sendable ones, with the note
  // left out.
  assert.match(twoDialog.byClass('batch-publish-summary-line')[0].textContent,/4 条批注将发送 · 0 条笔记待归档/,'summary counts the ticked rows');
  // The note is listed apart and left unticked: 4 send, 0 notes.
  assert.match(submitOf(twoDialog).textContent,/发送 4 条批注/);
  const twoChecks=twoDialog.byClass('batch-publish-select');
  // Rows are grouped: the sendable drafts first, the note apart and last.
  assert.deepEqual(twoDialog.byClass('batch-publish-item').map(i=>i.getAttribute('data-ann-id')),['ANN-A2','ANN-A3','ANN-B1','ANN-B2','ANN-A1']);
  assert.deepEqual(twoChecks.map(c=>c.hasAttribute('checked')),[true,true,true,true,false],'only the sendable ones are ticked');
  const twoRequest=twoDialog.byTag('input').filter(i=>i.getAttribute('type')==='checkbox'&&(i.getAttribute('class')||'').includes('batch-publish-request-check'));
  twoRequest[1].checked=true;twoRequest[1].dispatch('change');
  // In review mode the first textarea is a row's body; the request note is
  // the one in the request form.
  const twoNote=twoDialog.byClass('batch-publish-request-note')[0];
  twoNote.value='  做完回我一声  ';twoNote.dispatch('input');
  submitOf(twoDialog).dispatch('click');await settle();
  assert.deepEqual(twoWrites,[['docs/DOC-0002/review',{versionSeq:2,request:{rewrite:false,research:true,note:'做完回我一声'},counts:{send:4,notes:0},
    selection:[
      {id:'ANN-A2',expectedVersion:1,body:'active plain',intent:null,category:'read'},
      {id:'ANN-A3',expectedVersion:1,body:'active unknown',intent:null,category:'read'},
      {id:'ANN-B1',expectedVersion:1,body:'other dispatch',intent:null,category:'dispatch'},
      {id:'ANN-B2',expectedVersion:1,body:'other revise',intent:null,category:'revise'},
    ]}]]);
  console.log('two draft batches: every waiting annotation is counted and posted');
}

// ---- i18n: golden locks the mixed catalog; the request payload is
// byte-identical in en/zh/mixed for every checkbox combination; an open
// dialog survives a language switch with its state intact -----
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
  assert.equal(t('ann.category.read', {}, {lang:'zh'}), '交给 agent 阅读');
  assert.equal(t('ann.category.dispatch', {}, {lang:'zh'}), '派发 agent 做事');
  assert.equal(t('ann.category.revise', {}, {lang:'zh'}), '建议修改本文档');
  assert.equal(t('ann.category.note', {}, {lang:'zh'}), '仅记录');
  assert.equal(t('ann.draftCategory.read', {}, {lang:'en'}), 'Annotation');
  assert.equal(t('ann.draftCategory.read', {}, {lang:'zh'}), '批注');
  assert.equal(t('ann.draftCategory.note', {}, {lang:'en'}), 'Note (record only)');
  assert.equal(t('ann.composer.askNow', {}, {lang:'zh'}), '立即提问');
  assert.equal(t('ann.publish.notesOnly', {}, {lang:'en'}), 'Notes only. No agent action requested.');
  assert.equal(t('ann.publish.notesOnly', {}, {lang:'zh'}), '仅归档笔记，无需 agent 处理。');
  assert.equal(t('ann.publish.notesOnly', {}, {lang:'mixed'}), '仅归档笔记，无需 agent 处理。');
  assert.equal(t('ann.ask.chip', {}, {lang:'en'}), 'ask');
  assert.equal(t('ann.ask.chip', {}, {lang:'zh'}), '提问');

  // Every checkbox combination, with and without a note, posts
  // byte-identical JSON in en, zh and mixed.
  const combos = [
    {rewrite:false, research:false, note:''},
    {rewrite:true, research:false, note:''},
    {rewrite:false, research:true, note:'   '},
    {rewrite:true, research:true, note:'  hello agent  '},
    {rewrite:false, research:false, note:'只看一眼'},
  ];
  for (const combo of combos) {
    const posted = {};
    for (const lang of ['en', 'zh', 'mixed']) {
      setLang(lang);
      let sent = null;
      const d = publishDialog({send:3, notes:1}, c => { sent = c; });
      document.body.append(d);
      checksOf(d)[0].checked = combo.rewrite;
      checksOf(d)[0].dispatch('change');
      checksOf(d)[1].checked = combo.research;
      checksOf(d)[1].dispatch('change');
      noteOf(d).value = combo.note;
      noteOf(d).dispatch('input');
      d.byTag('button').find(b => /^(Send|发送)/.test(b.textContent)).dispatch('click');
      await settle();
      posted[lang] = JSON.stringify(sent);
      d.dispatch('close');
    }
    assert.equal(posted.en, posted.zh, JSON.stringify(combo));
    assert.equal(posted.zh, posted.mixed, JSON.stringify(combo));
    assert.deepEqual(JSON.parse(posted.en), {request:{rewrite:combo.rewrite, research:combo.research, note:combo.note.trim()}, counts:{send:3, notes:1}}, JSON.stringify(combo));
  }

  // Live switch: the counts stay, chrome relocalizes, and the checkbox and
  // note state survive.
  setLang('mixed');
  let liveSent = null;
  const live = publishDialog({send:2, notes:1}, c => { liveSent = c; });
  document.body.append(live);
  checksOf(live)[0].checked = true;
  checksOf(live)[0].dispatch('change');
  noteOf(live).value = '保留这句备注';
  noteOf(live).dispatch('input');
  setLang('en');
  assert.equal(live.parentNode, document.body);
  assert.match(live.textContent, /Send these annotations to the agent/);
  assert.match(live.textContent, /2 annotations to send · 1 note to archive/);
  assert.match(live.textContent, /Rewrite the current document/);
  assert.match(live.textContent, /Do follow-up research/);
  assert.match(live.textContent, /Note to the agent \(optional\)/);
  assert.match(live.byTag('button').find(b => /^Send/.test(b.textContent)).textContent, /Send 3 annotations/);
  assert.equal(checksOf(live)[0].checked, true, 'rewrite survives switch to en');
  assert.ok(!checksOf(live)[1].checked, 'research survives switch to en');
  assert.equal(noteOf(live).value, '保留这句备注', 'note survives switch to en');
  assert.equal(check(live).hidden, true, 'hint stays hidden in en');
  setLang('zh');
  assert.match(live.textContent, /将这些批注发送给 agent/);
  assert.match(live.textContent, /改写当前文档/);
  assert.match(live.textContent, /进行后续调研/);
  assert.equal(checksOf(live)[0].checked, true, 'rewrite survives switch to zh');
  assert.equal(noteOf(live).value, '保留这句备注', 'note survives switch to zh');
  live.byTag('button').find(b => /^发送/.test(b.textContent)).dispatch('click');
  await settle();
  assert.deepEqual(liveSent, {request:{rewrite:true, research:false, note:'保留这句备注'}, counts:{send:2, notes:1}});
  live.dispatch('close');
  console.log('i18n golden, request payload identity and live dialog switching passed');
}

// ---- A page that declares no batches (Overview pages), or a payload whose
// capabilities.batches is false, has no publish queue and no published-batch list ----
{
  const gated = {doc_id:'DOC-0001', sha256:'x', project_id:'mockid', batchActions:actions, activeDraftBatch:{batch_id:'BAT-0009', version:4},
    batches:[{batchId:'BAT-0003', state:'history'}],
    annotations:[{id:'ANN-0001', author_type:'user', status:'draft', visibility:'draft', version:1, body:'Draft', anchor:{exact:'x'}}]};
  const hiddenPanel = annotate(new Element_('article'), gated, async () => {}, async () => {}, false, new Element_('div'), null, {annotations:{intents:['question', 'revision'], statuses:['open', 'answered', 'settled', 'dismissed']}});
  assert.equal(hiddenPanel.byClass('annotation-queue').length, 0, 'publish queue hidden');
  assert.equal(hiddenPanel.byClass('batch-list').length, 0, 'batch list hidden');
  assert.ok(!hiddenPanel.byTag('button').some(b => /文档批注完成|finished drafting|Publish/.test(b.textContent)), 'no publish button');
  const viaData = annotate(new Element_('article'), {...gated, capabilities:{batches:false}}, async () => {}, async () => {}, false, new Element_('div'));
  assert.equal(viaData.byClass('annotation-queue').length, 0, 'data.capabilities.batches=false also hides');
  const custom = batchList([{batchId:'BAT-0001', state:'delivered', delivered:{doc:'DOC-0002', versionSeq:3}}], 'mockid', {hrefFor: ref => ref.kind === 'batch' ? '#/custom/doc/' + ref.docId + '?v=' + ref.versionSeq : null});
  assert.equal(custom.byTag('a')[0].getAttribute('href'), '#/custom/doc/DOC-0002?v=3', 'batchList honours adapter hrefFor');
  console.log('batch UI hidden without declared batches or with capabilities.batches=false passed');
}
