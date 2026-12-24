// The document page with methodology records (PAGES_PAYLOAD, invented placeholders): each
// record's card goes right after the heading its anchor resolved to, the cards are the
// methodology page's own and act through its endpoints, a record whose section is not
// found is at the top with a note, a decided one is one line, an archived old card whose
// successor is shown collapses to one line, and the page returns to the card after an act.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const {installDom,Element_,Text_}=await import('./dom_shim.mjs');
const dom=installDom();
const {PAGES}=await import('/research/pages.js');
const {headingAt,placeCards,placementNote,replacedLine}=await import('/research/discussions.js');
const P=JSON.parse(readFileSync(process.env.PAGES_PAYLOAD,'utf8'));
const {ids}=P;
const clone=(x)=>JSON.parse(JSON.stringify(x));
const settle=()=>new Promise((r)=>setTimeout(r,0));
// The page never scrolls a node that is not in the document (a scroll on a detached node
// leaves the reader at the top), and polls for it to be attached. `open` therefore puts the
// page in the document body, as the router does, and `landed` lets that poll run.
const landed=()=>new Promise((r)=>setTimeout(r,60));
const byAttr=(root,name,value)=>root.query((e)=>e.getAttribute&&e.getAttribute(name)===value);
const button=(root,act,option)=>root.query((e)=>e.tagName==='BUTTON'&&e.getAttribute('data-act')===act&&(option===undefined||e.getAttribute('data-option')===option))[0];

// Headings of the rendered document: the shim keeps no parsed HTML, so the page's heading
// query returns these, which record where cards are put after them.
// A placed card is put in the document body (a heading's `after` would put it in the page),
// so it is connected and the page may scroll to it.
const placed=[],placedSlots={},inBody=[];
const place=(slot)=>{placedSlots[slot.getAttribute('data-decision-slot')]=slot;inBody.push(slot);dom.body.append(slot);};
const fakeHeadings=['Widget calibration','1. Setup','1.2.3 Probe','Loss terms','方法说明'].map((text)=>({
  textContent:text,
  isConnected:true,
  after(slot){placed.push([text,slot.getAttribute('data-decision-slot')]);place(slot);},
}));
const query=Element_.prototype.querySelectorAll;
Element_.prototype.querySelectorAll=function(selector){
  if(selector==='h1,h2,h3,h4,h5,h6'&&(this.attrs.class||'').includes('discussion-document'))return fakeHeadings;
  return query.call(this,selector);
};
// A card put after another one (the shim has no `after`).
Element_.prototype.after=function(slot){placed.push([this.getAttribute('data-decision-slot'),slot.getAttribute('data-decision-slot')]);place(slot);};
// Scrolling: remember what the page scrolled to.
const scrolled=[];
Element_.prototype.scrollIntoView=function(){scrolled.push(this.getAttribute('data-decision-slot')||this.getAttribute('id'));};
fakeHeadings.forEach((h)=>{h.scrollIntoView=function(){scrolled.push(`heading:${this.textContent}`);};});

let calls,posts;
async function open(payload,params=''){
  calls=0;posts=[];placed.length=0;scrolled.length=0;for(const k of Object.keys(placedSlots))delete placedSlots[k];
  const ctx={
    project:'mockid',arg:`doc/${payload.data.doc_id}`,params:new URLSearchParams(params),
    api:async()=>{calls+=1;return clone(payload);},
    post:async(path,body)=>{posts.push([path,body]);return {ok:true,data:{}};},
  };
  const view=await PAGES.methodology(ctx);
  for(const old of dom.body.childNodes.filter((n)=>n.getAttribute&&n.getAttribute('data-test-page')))dom.body.removeChild(old);
  for(const old of inBody.splice(0))if(old.parentNode)old.parentNode.removeChild(old);
  view.node.setAttribute('data-test-page','1');
  dom.body.append(view.node);
  await landed();
  return view.node;
}

// ---- headingAt, placeCards and the notes
assert.equal(headingAt(fakeHeadings,1),fakeHeadings[1]);
assert.equal(headingAt(fakeHeadings,5),null);
assert.equal(headingAt(fakeHeadings,null),null);
assert.equal(placementNote({index:2,found:true,anchor:'§1.2.3'}),null);
assert.match(placementNote({index:null,found:false,anchor:'§Gone'}),/§Gone 未在本文档中找到/);
assert.match(placementNote({index:null,found:false,anchor:''}),/来源未指明章节/);
assert.match(placementNote({index:null,found:true,anchor:'"intro"'}),/第一个标题之前/);

// ---- the page
let node=await open(P.document);
const slot=(id)=>placedSlots[id]||byAttr(node,'data-decision-slot',id)[0];
const wanted=ids.placed;
// Placement: the open Decision after heading 2, the review Decision and the Question
// after heading 1 in id order; the ones without a section are on top.
const expected=[],lastAt={};
for(const [id,index] of wanted){expected.push([lastAt[index]||fakeHeadings[index].textContent,id]);lastAt[index]=id;}
assert.deepEqual(placed,expected);
for(const id of [ids.open,ids.review,ids.decided,ids.question,ids.bare,ids.gone]){
  assert.ok(slot(id).hasAttribute('data-annotate-skip'),`${id} is skipped by the annotator`);
}
const top=node.byClass('discuss-doc-decisions-top')[0];
for(const id of ids.top)assert.ok(top.byClass('discuss-doc-record').some((e)=>e.getAttribute('data-decision-slot')===id),`${id} on top`);
assert.equal(top.byClass('discuss-doc-record').length,ids.top.length);
const note=(id)=>slot(id).byClass('discuss-decision-note')[0]?.textContent;
assert.match(note(ids.gone),/§Gone 未在本文档中找到/);
assert.match(note(ids.bare),/来源未指明章节/);
assert.equal(note(ids.open),undefined,'a placed card has no note');

// The open Decision is the methodology page's card: one button per option, a words field.
const open_=slot(ids.open);
assert.ok(open_.byClass('m-decision')[0].hasAttribute('data-decision'));
assert.equal(open_.byClass('m-words-field').length,1);
const optionLabels=open_.query((e)=>e.tagName==='BUTTON'&&e.getAttribute('data-act')==='answer').map((b)=>b.getAttribute('data-option'));
assert.deepEqual(optionLabels,['a','b']);
// An answer posts what the methodology page posts, then reloads and returns to the card.
button(open_,'answer','b').dispatch('click');
await settle();
const shown=P.document.data.records.find((r)=>r.id===ids.open).record;
assert.deepEqual(posts.at(-1),[`/projects/mockid/methodology/decisions/${ids.open}/answer`,{option:'b',shown:{
  version:shown.version,status:'open',question:shown.question,chosen:null,
  options:shown.options.map((o)=>({label:o.label,text:o.text})),willSupersede:shown.willSupersede}}]);
await settle();
await landed();
assert.equal(calls,2,'the document reloaded after the act');
assert.ok(scrolled.includes(ids.open),`returned to the card: ${scrolled}`);

// The Decision under review: keep / change / reopen.
node=await open(P.document);
const rev=slot(ids.review);
assert.ok(button(rev,'keep')&&button(rev,'reopen'));
button(rev,'keep').dispatch('click');
await settle();
assert.ok(posts.at(-1)[0].endsWith(`/decisions/${ids.review}/keep`));

// A decided Decision is one line: its id (a link to the record), the title, the option.
node=await open(P.document);
const line=slot(ids.decided).byClass('discuss-doc-record-line')[0];
assert.ok(line.textContent.includes(ids.decided));
assert.ok(line.textContent.includes('Calibrate daily'));
assert.equal(slot(ids.decided).byTag('button').length,0);
assert.equal(line.byTag('a')[0].getAttribute('href'),`#/p/mockid/m/${ids.decided}`);
// An open Question is shown with its text; no button.
assert.ok(slot(ids.question).textContent.includes('Is the bench level?'));
assert.equal(slot(ids.question).byTag('button').length,0);

// ---- a link with ?section= and ?rec=: lands on the record's card, else on the heading
node=await open(P.document,`rec=${ids.open}&section=${encodeURIComponent('§1.2.3')}`);
assert.equal(scrolled.at(-1),ids.open);
const withTarget=clone(P.document);
withTarget.data.sectionTarget={anchor:'§Loss',found:true,index:3};
node=await open(withTarget,'section=%C2%A7Loss');
assert.deepEqual(scrolled,['heading:Loss terms']);
const noTarget=clone(P.document);
noTarget.data.sectionTarget={anchor:'§Nope',found:false,index:null};
node=await open(noTarget,'section=%C2%A7Nope');
assert.deepEqual(scrolled,[]);

// ---- an archived old card whose successor is shown collapses to one line
const old=clone(P.document);
const base={id:'DQ-0001',status:'open',archived:true,archiveId:'DQ-0001',question:'Old?',options:[],sectionIndex:1,linkSection:'1',version:1,successors:{supersedes:[{id:ids.open,kind:'decision'}],agreements:[],terms:[]}};
old.data.decisions=[base,{...base,id:'DQ-0002',successors:{supersedes:[],agreements:[],terms:[]}}];
node=await open(old);
const collapsed=slot('DQ-0001').byClass('discuss-decision-replaced')[0];
assert.equal(collapsed.textContent,`DQ-0001 archived, replaced by ${ids.open}`);
assert.equal(collapsed.getAttribute('data-replaced-by'),ids.open);
assert.equal(collapsed.byTag('a')[0].getAttribute('href'),`#/p/mockid/m/${ids.open}`);
// Without a shown successor the card keeps its read-only rendering.
const kept=slot('DQ-0002').byClass('is-archived')[0];
assert.ok(kept.byClass('chips')[0].textContent.includes('archived'));
assert.equal(kept.hasAttribute('data-replaced-by'),false);
assert.equal(replacedLine('mockid',{id:'DQ-1'},'DSN-9').textContent,'DQ-1 archived, replaced by DSN-9');

// ---- an older server: no records, no sectionTarget
const older=clone(P.document);
delete older.data.records;delete older.data.sectionTarget;
node=await open(older);
assert.equal(node.byClass('discuss-doc-record').length,0);
console.log('document records passed');
