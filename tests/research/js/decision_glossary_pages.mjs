// The Undecided panel lists (one row and a link per decision); the document page holds the
// decision card at the linked section and answers it there; the Glossary panel lets the
// user agree, edit and agree, reject and retire terms. Also with the new fields removed
// (an older server): the pages still render, falling back to the question text.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const {installDom,Element_,Text_,toHtml}=await import('./dom_shim.mjs');
installDom();
const {discussionsPage,headingAt,placeCards}=await import('/research/discussions.js');
const {readDocumentText}=await import('/research/annotator.js');
const {topic,document:docPayload,expect}=JSON.parse(readFileSync(process.env.PAGES_PAYLOAD,'utf8'));
const clone=x=>JSON.parse(JSON.stringify(x));
const posts=[];
globalThis.fetch=async(url,options)=>{
  posts.push([url,JSON.parse(options.body)]);
  return {ok:true,json:async()=>({ok:true,data:{}})};
};
const settle=()=>new Promise(r=>setTimeout(r,0));
const page=async(payload,kind='round',params='')=>(await discussionsPage({
  project:'mockid',arg:kind==='round'?payload.data.topic_id:payload.data.doc_id,kind,
  params:new URLSearchParams(params),api:async()=>clone(payload),
})).node;
const safe=node=>assert.doesNotMatch(toHtml(node),/\[object (?:Object|HTMLElement)\]|undefined/);

// ---- Undecided: one row per decision, the linked one points into the document.
let node=await page(topic);
safe(node);
const undecided=node.byClass('discuss-undecided-panel')[0];
const row=id=>undecided.query(e=>e.attrs.id===id)[0];
const linked=row(expect.linked);
assert.ok(linked.attrs.class.includes('discuss-decision-row'));
assert.match(linked.textContent,/Eviction policy for the cache/);
const goto=linked.byClass('discuss-decision-goto')[0];
assert.equal(goto.getAttribute('href'),`#/p/mockid/methodology/doc/${encodeURIComponent(expect.docId)}?dq=${expect.linked}`);
assert.match(goto.textContent,/11 §1/);
assert.equal(linked.query(e=>e.getAttribute('data-option')).length,0,'no options in a linked row');
assert.equal(linked.byClass('discuss-decision-question').length,0,'no full question in a linked row');
assert.equal(linked.byTag('details').length,0);
// Not linked to a document: the full card is folded under the row, and answers there.
const unlinked=row(expect.unlinked);
assert.match(unlinked.byClass('discuss-decision-line')[0].textContent,/^Which cache eviction policy\?$/);
const fold=unlinked.byClass('discuss-decision-fold')[0];
assert.equal(fold.tagName,'DETAILS');
const card=fold.byClass('discuss-decision')[0];
assert.equal(card.getAttribute('data-decision'),expect.unlinked);
assert.equal(card.attrs.id,undefined,'only the row carries the id');
card.query(e=>e.getAttribute('data-option')==='LRU')[0].dispatch('click');
await settle();
assert.ok(posts.at(-1)[0].endsWith(`/topics/toy/decisions/${expect.unlinked}/answer`));
assert.equal(posts.at(-1)[1].option,'LRU');

// ---- Glossary: proposed first with Agree / Edit and agree / Reject; agreed folded.
const glossary=node.byClass('discuss-glossary-panel')[0];
assert.ok(glossary,'glossary panel');
const proposedCard=glossary.query(e=>e.getAttribute('data-term')===expect.proposed&&e.tagName==='ARTICLE')[0];
assert.match(proposedCard.textContent,/proposed/);
const button=(root,name)=>root.query(e=>e.getAttribute('data-glossary')===name)[0];
// Every act on a term sends what the card showed (the server checks it: PAGE_STALE).
const shownOf=t=>({version:t.version,status:t.status,term:t.term,definition:t.definition});
const shownProposed=shownOf(topic.data.glossary.find(t=>t.id===expect.proposed));
button(proposedCard,'agree').dispatch('click');
await settle();
assert.ok(posts.at(-1)[0].endsWith(`/glossary/${expect.proposed}/agree`));
assert.deepEqual(posts.at(-1)[1],{shown:shownProposed});
const [term,aliases]=proposedCard.byTag('input');
term.value='replacement policy';
aliases.value='eviction policy， victim rule';
proposedCard.byTag('textarea')[0].value='Which entry leaves the cache.';
button(proposedCard,'edit-agree').dispatch('click');
await settle();
assert.deepEqual(posts.at(-1)[1],{shown:shownProposed,term:'replacement policy',definition:'Which entry leaves the cache.',aliases:['eviction policy','victim rule'],aliasesText:'eviction policy， victim rule'});
button(proposedCard,'reject').dispatch('click');
await settle();
assert.ok(posts.at(-1)[0].endsWith(`/glossary/${expect.proposed}/reject`));
assert.deepEqual(posts.at(-1)[1],{shown:shownProposed});
const agreed=glossary.byClass('discuss-glossary-agreed')[0];
assert.equal(agreed.tagName,'DETAILS');
assert.match(agreed.textContent,/cache line/);
button(agreed,'retire').dispatch('click');
await settle();
assert.ok(posts.at(-1)[0].match(/\/glossary\/TERM-\d+\/retire$/));
const retiredId=posts.at(-1)[0].match(/\/glossary\/(TERM-\d+)\/retire$/)[1];
assert.deepEqual(posts.at(-1)[1],{shown:shownOf(topic.data.glossary.find(t=>t.id===retiredId))});

// ---- An older server: no summary, no link target, no glossary. Nothing breaks.
const old=clone(topic);
delete old.data.glossary;
for(const d of old.data.decisions){delete d.summary;delete d.summaryHtml;delete d.linkTarget;}
node=await page(old);
safe(node);
assert.equal(node.byClass('discuss-glossary-panel').length,0);
const oldRow=node.query(e=>e.attrs.id===expect.linked)[0];
assert.match(oldRow.byClass('discuss-decision-line')[0].textContent,/^Which cache eviction policy\?$/);
assert.equal(oldRow.byClass('discuss-decision-fold').length,1,'answerable where it is listed');

// ---- The document page: the card at the top here (the shim renders no headings), with
// a note, highlighted when followed from the panel; answered with the page's version.
node=await page(docPayload,'document',`dq=${expect.linked}`);
safe(node);
const slot=node.query(e=>e.getAttribute('data-decision-slot')===expect.linked)[0];
assert.ok(slot.hasAttribute('data-annotate-skip'));
const docCard=slot.byClass('discuss-decision')[0];
assert.ok(docCard.attrs.class.includes('is-highlighted'));
assert.equal(docCard.attrs.id,expect.linked);
assert.match(docCard.byClass('discuss-decision-note')[0].textContent,/§1/);
assert.match(docCard.textContent,/Eviction policy for the cache/);
const dq=docPayload.data.decisions.find(d=>d.id===expect.linked);
docCard.query(e=>e.getAttribute('data-option')==='LFU')[0].dispatch('click');
await settle();
assert.ok(posts.at(-1)[0].endsWith(`/topics/toy/decisions/${expect.linked}/answer`));
assert.equal(posts.at(-1)[1].option,'LFU');
assert.equal(posts.at(-1)[1].expectedVersion,dq.version);
docCard.byTag('textarea')[0].value='Which is cheaper?';
docCard.byClass('discuss-ask-back')[0].dispatch('click');
await settle();
assert.ok(posts.at(-1)[0].endsWith(`/topics/toy/decisions/${expect.linked}/ask-back`));
assert.equal(posts.at(-1)[1].text,'Which is cheaper?');
// An older server sends no `decisions`: the document renders without cards.
const plain=clone(docPayload);
delete plain.data.decisions;
node=await page(plain,'document');
safe(node);
assert.equal(node.byClass('discuss-decision').length,0);

// ---- Placement: the heading at the position the server resolved the section to.
const heading=text=>{const e=new Element_('h2');e.append(new Text_(text));return e;};
const heads=[heading('1 Part'),heading('§2 Method'),heading('10 Results')];
assert.equal(headingAt(heads,0),heads[0]);
assert.equal(headingAt(heads,2),heads[2]);
assert.equal(headingAt(heads,3),null);
assert.equal(headingAt(heads,-1),null);
assert.equal(headingAt(heads,null),null);
assert.equal(headingAt(heads,undefined),null);
// A card goes right after its heading, cards of one heading keep their order, and a card
// with no heading is returned for the top of the document.
const after=[];
for(const e of heads)e.after=function(slot){after.push([this.textContent,slot.name]);this.last=slot;};
const slots=['a','b','c','d'].map(name=>({name,after(next){after.push([name,next.name]);}}));
const top=placeCards(heads,[{index:1,slot:slots[0]},{index:1,slot:slots[1]},{index:null,slot:slots[2]},{index:7,slot:slots[3]}]);
assert.deepEqual(after,[['§2 Method','a'],['a','b']]);
assert.deepEqual(top.map(x=>x.name),['c','d']);
// Cards placed inside the document are not part of the annotated text.
Element_.prototype.matches=function(selector){return selector.split(',').some(s=>s==='[data-annotate-skip]'?this.hasAttribute('data-annotate-skip'):s===this.tagName.toLowerCase());};
const prose=new Element_('article');
const para=new Element_('p');para.append(new Text_('Body text'));
const skipped=new Element_('div');skipped.setAttribute('data-annotate-skip','');skipped.append(new Text_('Decision card'));
prose.append(para,skipped);
assert.equal(readDocumentText(prose).text,'Body text\n');
console.log('decision rows, document cards and glossary panel passed');

// ---- i18n: a mounted topic page relocalizes in place; typed answers/terms survive ----
{
  const i18n = await import('/research/i18n-research.js');
  const liveNode = await page(topic);
  document.body.append(liveNode);
  const liveUndecided = liveNode.byClass('discuss-undecided-panel')[0];
  assert.ok(liveUndecided);
  assert.match(liveUndecided.textContent, /Undecided · 待你决定/);
  const liveCard = liveUndecided.query(e => e.getAttribute('data-decision') === expect.unlinked)[0]
    .byClass('discuss-decision')[0];
  const answer = liveCard.byTag('textarea')[0];
  answer.value = 'typed answer in progress';
  const liveGlossary = liveNode.byClass('discuss-glossary-panel')[0];
  const termInput = liveGlossary.query(e => e.getAttribute('data-term') === expect.proposed && e.tagName === 'ARTICLE')[0].byTag('input')[0];
  termInput.value = 'edited term in progress';
  i18n.setLang('en');
  assert.ok(liveNode.isConnected);
  assert.match(liveUndecided.textContent, /^Undecided/);
  assert.equal(answer.value, 'typed answer in progress', 'decision textarea survives switch');
  assert.equal(answer.getAttribute('placeholder'), 'Answer freely (may be sent with an option); ask back first if you need clarity…');
  assert.equal(termInput.value, 'edited term in progress', 'glossary edit survives switch');
  i18n.setLang('zh');
  assert.equal(answer.value, 'typed answer in progress');
  assert.equal(termInput.value, 'edited term in progress');
  assert.match(liveGlossary.textContent, /术语表/);
  i18n.setLang('mixed');
  assert.equal(answer.value, 'typed answer in progress');
  console.log('decision/glossary live language switching preserves drafts passed');
}
