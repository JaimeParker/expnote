// An adopted project's pages from API payloads (PAGES_PAYLOAD, invented placeholders):
// archived old-model records wait for nobody and offer no button; they are shown
// read-only with what replaced them; a document's archived annotations stay on their
// version; a migrated standing is never shown as the user's words; an old ruling's
// number opens its archive record.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const {installDom,toHtml,Element_}=await import('./dom_shim.mjs');
installDom();
const {PAGES}=await import('/research/pages.js');
const {wordsView,migratedView,MIGRATED_HEAD}=await import('/research/methodology.js');
const {annotate}=await import('/research/annotator.js');
const P=JSON.parse(readFileSync(process.env.PAGES_PAYLOAD,'utf8'));
const {ids}=P;
const clone=(x)=>JSON.parse(JSON.stringify(x));
const safe=(node)=>assert.doesNotMatch(toHtml(node),/\[object (?:Object|HTMLElement)\]|>undefined<|>null</);
const byAttr=(root,name,value)=>root.query((e)=>e.getAttribute&&e.getAttribute(name)===value);
const hrefs=(root)=>root.byTag('a').map((a)=>a.getAttribute('href'));
const panelOf=(root,title)=>root.query((e)=>e.tagName==='SECTION'&&(e.byTag('h2')[0]?.textContent||'').startsWith(title))[0];
const controls=(root)=>root.query((e)=>['BUTTON','SELECT','TEXTAREA'].includes(e.tagName));
globalThis.fetch=async()=>{throw new Error('an archive page writes nothing');};

// ---- the topic pages: nothing archived waits; the old question is in the fold.
async function topicPage(id){
  const view=await PAGES.methodology({project:'mockid',arg:`topic/${id}`,params:new URLSearchParams(),api:async()=>({ok:true,data:clone(P.topics[id])})});
  safe(view.node);
  return view.node;
}
let node=await topicPage(ids.otherTopic);
assert.equal(node.byClass('discuss-undecided-panel').length,0,'no archived question as undecided');
const fold=node.byClass('discuss-legacy')[0];
assert.equal(fold.byTag('summary')[0].textContent,'Before the methodology model · 旧模型的记录（只读）');
const dqRow=byAttr(fold,'data-decision',ids.dq)[0];
assert.ok(dqRow.hasAttribute('data-archived'));
assert.ok(hrefs(dqRow).includes(`#/p/mockid/m/${ids.dq}`));
assert.equal(dqRow.byClass('discuss-successors')[0].textContent,'无接替');
assert.equal(controls(fold).length,0,'the fold is read-only');
for(const id of P.topics[ids.otherTopic].decisions.map((d)=>d.id))assert.equal(byAttr(node,'data-decision',id).filter((e)=>!e.hasAttribute('data-archived')).length,0,id);
// The old ruling links to its archive record and names what replaced it.
node=await topicPage(ids.mapTopic);
const ruling=byAttr(node,'data-ruling',ids.old)[0];
assert.ok(ruling.hasAttribute('data-archived'));
assert.equal(ruling.byClass('discuss-ruling-link')[0].getAttribute('href'),`#/p/mockid/m/${ids.old}`);
assert.ok(ruling.byClass('discuss-successors')[0].getAttribute('data-successors').split(' ').includes(ids.dsn));
assert.ok(!ruling.textContent.includes('confirm'));

// ---- a document page: the version's archived annotations, in place and read-only.
const docView=(await PAGES.methodology({project:'mockid',arg:`doc/${P.document.data.doc_id}`,params:new URLSearchParams(`v=${P.document.data.versionSeq}`),api:async()=>clone(P.document)})).node;
safe(docView);
// The page hands its payload to the annotator once the text is in the page; here, directly.
globalThis.MutationObserver=class {observe(){} disconnect(){}};
Element_.prototype.matches=function(){return false;};
Element_.prototype.closest=function(){return null;};
const cards=annotate(new Element_('article'),clone(P.document.data),async()=>{throw new Error('no write');},async()=>{},false,new Element_('div'));
const archivedCards=cards.query((e)=>e.tagName==='SECTION'&&e.hasAttribute('data-archived'));
const expected=P.document.data.annotations.filter((a)=>a.archived&&a.visibility==='published').map((a)=>a.id);
assert.ok(expected.includes(ids.ann));
assert.deepEqual(archivedCards.map((c)=>c.attrs.id).sort(),[...expected].sort());
for(const c of archivedCards){
  assert.match(c.textContent,/archived · 已归档（只读）/);
  // Only the locate icon button (scroll to the anchor), which writes nothing.
  const cardControls=controls(c);
  assert.equal(cardControls.length,1,`no write control on ${c.attrs.id}`);
  assert.equal(cardControls[0].tagName,'BUTTON');
  assert.match(cardControls[0].getAttribute('class'),/btn small ghost annotation-icon-button annotation-locate/);
  assert.equal(cardControls[0].getAttribute('aria-label'),'定位');
  assert.equal(cardControls[0].getAttribute('title'),'定位');
  assert.ok(!cardControls[0].textContent.includes('定位'),'icon-only: no visible label text');
  assert.equal(cardControls[0].byClass('icon').length,1);
}
assert.match(cards.textContent,/0\/\d+ 未闭环 · \d+ 条已归档（只读）/);

// ---- record pages of the archive
async function recordPage(id){
  const view=await PAGES.m({project:'mockid',arg:id,params:new URLSearchParams(),api:async(path)=>{
    if(path.endsWith(`/records/${id}`))return clone(P.records[id]);
    if(path.endsWith(`/trace/${id}`))return clone(P.trace);
    throw new Error(`unexpected ${path}`);
  }});
  safe(view.node);
  return view.node;
}
// An old question: its question and options; no successor said plainly.
node=await recordPage(ids.dq);
const oldRow=P.records[ids.dq].data.archive.row;
const archivePanel=node.byClass('m-archive-panel')[0];
assert.ok(archivePanel.byClass('m-old-question')[0].textContent.includes(oldRow.question));
assert.equal(archivePanel.byClass('m-options')[0].byTag('li').length,JSON.parse(oldRow.options_json).length);
assert.equal(node.byClass('m-successors-panel')[0].byClass('m-no-successor')[0].textContent,'已归档，无接替。');
assert.equal(controls(node).filter((e)=>e.tagName!=='BUTTON'||!/copy|复制/i.test(e.textContent)).length,0,'no act on an archive record');
// An old ruling with its successors: two that supersede it, an agreement, a term.
node=await recordPage(ids.old);
const successors=node.byClass('m-successors-panel')[0];
const named=byAttr(successors,'data-successor',ids.dsn);
assert.equal(named.length,1);
const s=P.records[ids.old].data.successors;
assert.equal(successors.byTag('li').length,s.supersedes.length+s.agreements.length+s.terms.length);
assert.ok(s.supersedes.length===2&&s.agreements.length&&s.terms.length);
assert.ok(node.byClass('m-old-ruling')[0].textContent.includes(P.records[ids.old].data.archive.row.decided));
// An annotation: its text, the version it is on, its replies.
node=await recordPage(ids.ann);
const annRow=P.records[ids.ann].data.archive.row;
const annView=node.byClass('m-annotation')[0];
assert.ok(annView.textContent.includes(annRow.body));
assert.ok(hrefs(annView).some((x)=>x.startsWith(`#/p/mockid/methodology/doc/${annRow.doc_id}?v=${annRow.version_seq}`)));
const replies=P.records[ids.ann].data.replies;
if(replies.length)assert.equal(annView.byClass('m-replies')[0].byTag('li').length,replies.length);
else assert.match(annView.textContent,/没有回复。/);

// ---- a Decision decided on a migrated standing: never "Your words".
node=await recordPage(ids.dsn);
const migratedPanel=panelOf(node,MIGRATED_HEAD);
assert.ok(migratedPanel,'the migrated panel');
assert.match(migratedPanel.textContent,/invented standing label/);
assert.ok(hrefs(migratedPanel).includes(`#/p/mockid/m/${ids.old}`));
assert.equal(panelOf(node,'Your words'),undefined);
assert.ok(!node.byClass('m-words-panel').some((x)=>x.textContent.includes('invented standing label')));
// On its own: a heading that says what it is, no quote marks.
const alone=migratedView('mockid',{kind:'migrated',standing:'invented standing',archiveRef:ids.old});
assert.ok(alone.textContent.startsWith(MIGRATED_HEAD));
assert.equal(alone.byTag('q').length+alone.byTag('blockquote').length,0);
// A typed page act shows what the user typed; a chosen one, the option.
const typedView=wordsView([{wordsId:1,kind:'page',selected:['edit-agree'],
  shown:[{label:'invented-term',act:'term'},{label:'edit-agree',act:'edit-agree'},{label:'term',act:'typed',text:'Invented term the user typed.'}]}],'mockid');
assert.match(typedView.textContent,/term — 你输入：Invented term the user typed\./);
assert.equal(typedView.byClass('m-typed')[0].textContent,'Invented term the user typed.');

// ---- an old ruling's number: its archive record at m/<id>, no review.
let moved=null;
globalThis.window.history={replaceState:(_s,_t,url)=>{moved=url;}};
const detail=await PAGES.decision({project:'mockid',arg:String(ids.number),params:new URLSearchParams(),api:async(path)=>{
  if(path.endsWith(`/decisions/${ids.number}`))return clone(P.detail);
  if(path.endsWith(`/records/${ids.old}`))return clone(P.records[ids.old]);
  if(path.endsWith(`/trace/${ids.old}`))return clone(P.trace);
  throw new Error(`unexpected ${path}`);
}});
assert.equal(moved,`#/p/mockid/m/${ids.old}`);
assert.ok(detail.node.byClass('m-successors-panel').length,'the archive record page');
console.log('ok');
