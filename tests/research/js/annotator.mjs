import assert from 'node:assert/strict';
import {Element_,Text_,Node_} from './dom_shim.mjs';
import {readDocumentText,captureSelection,composerKey} from '/research/annotator.js';
// The shim's isConnected is getter-only; give this test's nodes a settable override
// (same parent walk, with an explicit value winning when assigned).
const connectedOverride=new WeakMap();
Object.defineProperty(Node_.prototype,'isConnected',{configurable:true,get(){if(connectedOverride.has(this))return connectedOverride.get(this);const doc=globalThis.document;if(!doc)return true;let cur=this;while(cur){if(cur===doc.documentElement||cur===doc.body)return true;cur=cur.parent;}return false;},set(v){connectedOverride.set(this,Boolean(v));}});
const el=(tag,...children)=>{const n=new Element_(tag);n.append(...children);return n;};
const a=new Text_('甲 '), b=new Text_('bold'), c=new Text_(' 尾');
const math=el('span',new Text_('duplicated KaTeX output'));math.setAttribute('class','math');math.setAttribute('data-display','0');math.setAttribute('data-tex','x^2');
math.dataset={tex:'x^2'};
Object.defineProperty(Element_.prototype,'parentElement',{get(){return this.parent;}});
Object.defineProperty(Text_.prototype,'parentElement',{get(){return this.parent;}});
Element_.prototype.closest=function(){return null;};
const root=el('article',el('p',a,el('strong',b),math,c),el('table',el('tr',el('td',new Text_('A')),el('td',new Text_('B')))));
// The production browser supplies matches; this narrow shim covers stream selectors.
Element_.prototype.matches=function(selector){return selector.split(',').some(s=>s==='.math[data-display]'?this.getAttribute('class')==='math':s===this.tagName.toLowerCase());};
const stream=readDocumentText(root);
assert.equal(stream.text,'甲 boldx^2 尾\nA\nB\n\n');
assert.equal(stream.chunks.filter(x=>x.atomic).length,1);
assert.equal(stream.chunks.find(x=>x.atomic).node,math);
const range={startContainer:a,startOffset:1,endContainer:c,endOffset:1,intersectsNode:n=>[a,b,math,c].includes(n)};
assert.equal(captureSelection(root,range).exact,' boldx^2 ');
assert.equal('anchorLayout' in captureSelection(root,range),false);
root.setAttribute('data-anchor-layout','2');
assert.equal(captureSelection(root,range).anchorLayout,2);
root.removeAttribute('data-anchor-layout');
root.dataset={anchorLayout:'2'};
assert.equal(captureSelection(root,range).anchorLayout,2);
delete root.dataset;
const formula={startContainer:math.firstChild,startOffset:1,endContainer:math.firstChild,endOffset:3,intersectsNode:n=>n===math};
assert.equal(captureSelection(root,formula).exact,'x^2');
let saved=0,cancelled=0;const key=(key,extra={})=>composerKey({key,preventDefault(){},...extra},()=>saved++,()=>cancelled++);
key('Enter',{isComposing:true});key('Enter',{keyCode:229});key('Enter',{shiftKey:true});assert.equal(saved,0);
key('Enter');key('Enter',{metaKey:true});assert.equal(saved,2);key('Escape');assert.equal(cancelled,1);
console.log('annotation canonical stream, atomic formulas, cross-format selection and IME shortcuts passed');
Element_.prototype.closest=function(selector){for(let n=this;n;n=n.parentElement)if(n.matches(selector))return n;return null;};
const cells=root.children[1].children[0].children, x=cells[0].firstChild,y=cells[1].firstChild;
cells[0].dataset={tableIdx:'0',row:'0',col:'0'};
assert.equal(captureSelection(root,{startContainer:x,startOffset:0,endContainer:x,endOffset:1,intersectsNode:n=>n===x}).targetKind,'table_cell');
assert.equal(captureSelection(root,{startContainer:x,startOffset:0,endContainer:y,endOffset:1,intersectsNode:n=>n===x||n===y}).exact,'A\nB');
const {restoreRange,resolveAnchorRange}=await import('/research/annotator.js');
globalThis.document={createRange:()=>({setStartBefore(n){this.start=n;},setEndAfter(n){this.end=n;},setStart(n,o){this.start=n;this.startOffset=o;},setEnd(n,o){this.end=n;this.endOffset=o;}})};
const atomic=stream.chunks.find(x=>x.atomic), restored=restoreRange(root,atomic.start+1,atomic.end-1);
assert.equal(restored.start,math);assert.equal(restored.end,math);
const exactOnly=resolveAnchorRange(root,{exact:'bold'});
assert.equal(exactOnly.start,b);assert.equal(exactOnly.end,b);
assert.equal(resolveAnchorRange(root,{exact:'missing-text'}),null);

// Discussion views must render actual nodes, including nested mapped collections.
const {installDom, toHtml}=await import('./dom_shim.mjs');
const dom=installDom();
const {discussionsPage}=await import('/research/discussions.js');
const docs=['summary','report','note'].map((doc_kind,i)=>({seq:i+1,doc_kind,doc_id:`doc-${i}`,title:`Document ${i}`,current_version_seq:2,provenance:{author_model:'Model',dispatcher:'main'}}));
const round={title:'Review',status:'open',docs,annotations:[{id:'ANN-0001',kind:'agent_question',status:'open',doc_id:'doc-1',version_seq:1,body:'Full question?',anchor:{exact:'Quote'}}],approvals:[{approved_by:'user',created_at:'today',summary:'Approved'}],linked_decisions:[['methodology',1]]};
const ctx={project:'test',arg:'round',kind:'round',params:new URLSearchParams(),api:async()=>({data:round})};
const view=(await discussionsPage(ctx)).node;
// The topic page lists every document by seq; agent questions and round approvals are
// no longer shown (spec 15 A10).
const listed=view.byClass('discuss-docs-table')[0];
assert.deepEqual(docs.map(d=>listed.textContent.includes(d.title)),[true,true,true]);
assert.doesNotMatch(view.textContent,/Full question\?/);
assert.doesNotMatch(view.textContent,/Approved/);
assert.doesNotMatch(toHtml(view),/\[object (?:Object|HTMLElement)\]/);
const listing=(await discussionsPage({...ctx,kind:'list',api:async()=>({data:{rounds:[{round_id:'round',title:'Review',status:'open',doc_count:3,draft_count:1,latest_summary_version:2,open_annotation_count:1,unanswered_agent_questions:1}]}})})).node;
assert.equal(listing.byTag('table').length,1);
assert.doesNotMatch(toHtml(listing),/\[object (?:Object|HTMLElement)\]/);
const documentView=(await discussionsPage({...ctx,kind:'document',api:async()=>({data:{...docs[0],round_id:'round',versionSeq:2,versions:[{version_seq:1},{version_seq:2}],html:'<p>Body</p>',annotationIndex:[]}})})).node;
assert.equal(documentView.byClass('discussion-annotation-index').length,0);
const indexed=(await discussionsPage({...ctx,kind:'document',api:async()=>({data:{...docs[0],round_id:'round',versionSeq:1,current_version_seq:2,versions:[{version_seq:1},{version_seq:2}],html:'<p>Body</p>',annotationIndex:[{annotation_id:'ANN-0001',section:['Answer']}]}})})).node;
assert.equal(indexed.byClass('discussion-annotation-index').length,1);
assert.equal(indexed.byClass('discussion-archived').length,1);
assert.match(indexed.textContent,/ANN-0001 → Answer/);
assert.doesNotMatch(toHtml(indexed),/\[object (?:Object|HTMLElement)\]/);
const {diffView}=await import('/research/diff-view.js');
const diffParent=new Element_('div');
await diffView({...ctx,api:async()=>({data:{unified:'@@ hunk @@\n-old\n+new',split:[]}})},{doc_id:'doc',versionSeq:2,versions:[{version_seq:1},{version_seq:2}]},diffParent);
assert.equal(diffParent.byClass('add').length,1);
assert.equal(diffParent.byClass('del').length,1);
assert.doesNotMatch(toHtml(diffParent),/\[object (?:Object|HTMLElement)\]/);
const noRounds=(await discussionsPage({...ctx,kind:'list',api:async()=>({data:{rounds:[]}})})).node;
assert.match(noRounds.textContent,/expnote discuss topic new --help/);
assert.equal(documentView.byClass('discuss-outline-side').length,1);
assert.equal(documentView.byClass('discussion-diff-slot').length,1);
const {walk}=await import('./dom_shim.mjs');
for(const rendered of [view,listing,documentView,indexed,diffParent,noRounds]){
  walk(rendered,n=>{if(n.nodeType===1)assert.equal(n.getAttribute('style'),null);});
}

// Phase 1 provenance, direct-edit versions and safe before/after controls.
const directVersion=(await discussionsPage({...ctx,kind:'document',api:async()=>({data:{...docs[0],round_id:'round',versionSeq:3,current_version_seq:3,versions:[{version_seq:1},{version_seq:2,source:'external_edit',annotation_count:2},{version_seq:3}],previousVersionBanner:{versionSeq:2,annotationCount:0,openCount:4},html:'<p>Body</p>',annotationIndex:[]}})})).node;
assert.deepEqual(directVersion.byTag('option').map(n=>n.textContent),['v1 (历史只读)','v2 (你的直接编辑 · 2 条)','v3 (当前)']);
assert.match(directVersion.textContent,/含 4 条历史未闭环批注/);
const {annotate,authorLabel}=await import('/research/annotator.js');
for(const [author,label] of [[{author_type:'user',origin:'external_edit',attribution:'assumed'},'你·直接编辑 (未标记，推定为你)'],[{author_type:'user',origin:'external_edit',attribution:'marked'},'你·直接编辑 (by user 标记)'],[{author_type:'user'},'你'],[{author_type:'user',origin:'external_edit'},'你·直接编辑'],[{author_type:'user',origin:'relayed',confirmation:'unconfirmed'},'你·由 agent 转述 (未确认)'],[{author_type:'agent',author_model:'Model'},'agent · Model']])assert.equal(authorLabel({...author,author_id:'SECRET AUTHOR'}),label);
globalThis.MutationObserver=class {observe(){} disconnect(){}};
const writes=[];
const annotations=[
  {origin:'external_edit',kind:'edit_suggestion',edit_json:JSON.stringify({before:'<old>\nline',after:'<new>\nline'})},
  {origin:'external_edit',kind:'edit_suggestion',edit:{before:'removed',after:''},status:'dismissed'},
  {origin:'ui',kind:'comment'},
  {origin:'relayed',kind:'comment',confirmation:'unconfirmed'},
].map((a,i)=>({id:`ANN-${i}`,author_type:'user',author_id:'SECRET AUTHOR',status:'open',version:7,visibility:'published',body:'Feedback',anchor:{exact:'missing-text'},replies:[{author_type:'agent',author_model:'Model',author_id:'SECRET REPLY',body:'Reply'}],...a}));
const cards=annotate(new Element_('article'),{annotations},async(...args)=>writes.push(args),async()=>{},false,new Element_('div'));
assert.equal(cards.byTag('blockquote').length,0);
assert.match(cards.textContent,/Feedback/);
assert.equal(cards.byTag('button').filter(n=>n.textContent==='定位').length,4);
assert.equal(cards.byClass('annotation-edit-before')[0].textContent,'<old>\nline');
assert.equal(cards.byClass('annotation-edit-after')[0].textContent,'<new>\nline');
assert.equal(cards.byClass('annotation-edit-after')[1].textContent,'');
assert.equal(cards.byTag('del').length,2);
assert.equal(cards.byTag('ins').length,2);
const notMine=cards.byTag('button').filter(n=>n.textContent==='不是我的');
assert.equal(notMine.length,1);
notMine[0].dispatch('click');
await new Promise(resolve=>setTimeout(resolve,0));
assert.deepEqual(writes,[['annotations/ANN-0/status',{expectedVersion:7,status:'dismissed'}]]);
for(const select of cards.byTag('select'))assert.deepEqual(select.byTag('option').map(n=>n.getAttribute('value')),['open','needs_research','answered','settled','dismissed']);
assert.match(cards.textContent,/你·直接编辑/);
assert.match(cards.textContent,/你·由 agent 转述 \(未确认\)/);
assert.match(cards.textContent,/agent · Model/);
assert.doesNotMatch(cards.textContent,/SECRET/);
for(const rendered of [directVersion,cards,document.body]){
  walk(rendered,n=>{if(n.nodeType===1)assert.equal(n.getAttribute('style'),null);});
  assert.doesNotMatch(toHtml(rendered),/\[object (?:Object|HTMLElement)\]/);
}
const topicData={...round,decisions:[{id:'DQ-0001',round:1,carried:true,topic:'round',status:'open',question:'Pick one?',version:1,options:[{label:'Alpha',description:'first',recommended:true},{label:'Beta',description:'second',recommended:false}]},{id:'DQ-0002',round:1,topic:'round',status:'answered',question:'Done?',options:[],answer:{option:'Yes',text:null,review:'relayed-unreviewed'}}],map:{nodes:[{node_id:'M1',kind:'claim',statement:'Map claim',status:'open',main_line:true,evidence:[{seq:1,section:'Proof'}]}],edges:[]},roadmap:{subjects:[{id:'L1',title:'Definitions',nodes:['R1']}],nodes:[{key:'R1',date:'2026-11-20',status:'settled',statement:'Defined'}]},unconfirmed:[{id:'ANN-22',target:'ANN-22',body:'Recorded words',queueKind:'relayed-words'}],rulings:[{id:'D-002',number:2,decided:'Current',category:'constraint',level:'project',review:'relayed-unreviewed',basisQuote:'user words',predecessors:[{id:'D-001',number:1,decided:'Old'}]}],open_feedback:[{id:'ANN-23',doc_id:'doc-0',version_seq:1,status:'open',body:'Carried',carried_from_version:1}],rounds:[{round_no:1,mode:'documents',status:'closed',docs,replies:[{body:'Answer',refs:['D-002','01 §Section']}],rulings:[]}]};
const topicView=(await discussionsPage({...ctx,api:async()=>({data:topicData})})).node;
for(const title of ['Rulings (old model)','Rounds · 轮次','Find in topic','Undecided','Alpha (Recommended)','Beta','carried from round 1','agent 转述 · 待你审阅','project-wide'])assert.ok(topicView.textContent.includes(title),title);
// Taken away (spec 15 A10): the confirm queue, feedback, the comment form, the map and roadmap.
for(const title of ['Confirm what was recorded as your words','Open Feedback','Comment on the topic','carried from v1','拒绝 (Reject)','Roadmap · 按主题与时间','Map claim'])assert.ok(!topicView.textContent.includes(title),title);
assert.ok(!topicView.textContent.includes('Beta (Recommended)'));
const optionButtons=topicView.byTag('button').filter(b=>b.getAttribute('data-option'));
assert.deepEqual(optionButtons.map(b=>b.getAttribute('data-option')),['Alpha','Beta']);
assert.ok(topicView.byTag('details').length>=2);
assert.doesNotMatch(toHtml(topicView),/style=|\[object (?:Object|HTMLElement)\]/);
const {replyRefs}=await import('/research/annotator.js');
const refsNode=replyRefs({refs_json:'["D-002","01 §Section"]'},'test',[{doc_id:'doc-1',seq:1}]);
assert.match(toHtml(refsNode),/methodology\/doc\/doc-1\?section=Section/);
assert.match(toHtml(refsNode),/decision\/2/);
assert.doesNotMatch(toHtml(refsNode),/style=|\[object HTMLElement\]/);

// The topic page is one column: no tabs, no side preview, no hand-made map (spec 6.3).
assert.equal(topicView.byClass('discuss-tabs').length,0);
assert.equal(topicView.byClass('discuss-peek').length,0);
assert.equal(topicView.byClass('map-view').length,0);
const annFilters=cards.byClass('annotation-filters')[0].byTag('button');
assert.equal(annFilters.length,4);
annFilters[3].dispatch('click'); // direct edits only
assert.equal(cards.byClass('annotation-card').filter(c=>!c.hidden).length,2);
annFilters[0].dispatch('click'); // all
assert.equal(cards.byClass('annotation-card').filter(c=>!c.hidden).length,4);
walk(topicView,n=>{if(n.nodeType===1)assert.equal(n.getAttribute('style'),null);});
walk(cards,n=>{if(n.nodeType===1)assert.equal(n.getAttribute('style'),null);});

// ---- Annotation trigger: only a live selection inside root may show it -----------------
globalThis.innerWidth=1200;globalThis.innerHeight=800;
// The production browser supplies layout; this stub keeps the visibility maths deterministic.
globalThis.getComputedStyle=()=>({display:'block',visibility:'visible',userSelect:'auto',overflow:'visible',overflowX:'visible',overflowY:'visible'});
const observers=[];
globalThis.MutationObserver=class{
  constructor(callback){this.callback=callback;this.targets=[];observers.push(this);}
  observe(target){this.targets.push(target);}
  disconnect(){this.disconnected=true;this.targets=[];}
};
const triggerDom=installDom();
const triggerMath=el('span',new Text_('x^2 rendered'));
triggerMath.setAttribute('class','math');
triggerMath.dataset={tex:'x^2',mathIndex:'0',display:'1'};
const triggerText=new Text_('甲 正文'), triggerParagraph=el('p',triggerText,triggerMath);
const triggerCell=el('td',new Text_('单元格')), triggerTable=el('table',el('tr',triggerCell));
const triggerRoot=el('article',triggerParagraph,triggerTable);
triggerRoot.isConnected=true;
annotate(triggerRoot,{annotations:[]},async()=>{},async()=>{},false,new Element_('div'));
const trigger=triggerDom.body.byClass('annotation-trigger')[0], composerBox=triggerDom.body.byClass('annotation-composer')[0];
assert.ok(trigger&&composerBox);
assert.equal(trigger.hidden,true);
assert.equal(composerBox.hidden,true);
const selectRange=range=>triggerDom.setSelection(range?{rangeCount:1,isCollapsed:false,getRangeAt:()=>range}:null);
const textRange=document.createRange();textRange.selectNodeContents(triggerText);
const formulaRange=document.createRange();formulaRange.selectNodeContents(triggerMath);

// Hovering a formula or a cell without selecting must not surface the trigger.
triggerRoot.dispatch('pointerover',{target:triggerMath});
assert.equal(trigger.hidden,true);
triggerRoot.dispatch('pointerover',{target:triggerCell});
assert.equal(trigger.hidden,true);

// A real selection inside root shows the trigger, labelled by target kind.
selectRange(textRange);
triggerDom.fireDocument('selectionchange');
assert.equal(trigger.hidden,false);
assert.equal(trigger.getAttribute('hidden'),null);
assert.equal(trigger.textContent,'批注');
selectRange(formulaRange);
triggerDom.fireDocument('selectionchange');
assert.equal(trigger.hidden,false);
assert.equal(trigger.textContent,'批注公式');

// Collapsing the selection hides it again.
triggerDom.setSelection({rangeCount:1,isCollapsed:true,getRangeAt:()=>textRange});
triggerDom.fireDocument('selectionchange');
assert.equal(trigger.hidden,true);
assert.equal(trigger.getAttribute('hidden'),'');

// A pointerdown inside root hides it; releasing anywhere (even outside root) settles it.
selectRange(formulaRange);
triggerDom.fireDocument('selectionchange');
assert.equal(trigger.hidden,false);
triggerRoot.dispatch('pointerdown',{target:triggerMath});
assert.equal(trigger.hidden,true);
triggerDom.fireDocument('pointerup');
assert.equal(trigger.hidden,false);

// Clicking outside root hides it immediately.
triggerDom.fireDocument('pointerdown',{target:new Element_('section')});
assert.equal(trigger.hidden,true);

// Losing page focus hides it.
selectRange(textRange);
triggerDom.fireDocument('selectionchange');
assert.equal(trigger.hidden,false);
triggerDom.fireWindow('blur');
assert.equal(trigger.hidden,true);

// Double-clicking a formula still opens the composer directly (the listener sits on root).
triggerRoot.dispatch('dblclick',{target:triggerMath});
assert.equal(composerBox.hidden,false);
assert.equal(composerBox.getAttribute('hidden'),null);
assert.equal(trigger.hidden,true);
assert.equal(composerBox.getAttribute('style'),null);
// An open composer keeps the floating trigger out of the way even while text is selected.
selectRange(textRange);
triggerDom.fireDocument('selectionchange');
assert.equal(trigger.hidden,true);
triggerDom.fireKeyDown({key:'Escape'});
assert.equal(composerBox.hidden,true);

// Unmounting root must retract the floating prompts instead of leaking them into the next route.
triggerRoot.isConnected=false;
triggerRoot.remove();
for(const observer of observers) if(!observer.disconnected) observer.callback([],observer);
assert.equal(triggerDom.body.byClass('annotation-trigger').length,0);
assert.equal(triggerDom.body.byClass('annotation-composer').length,0);
console.log('annotation trigger only shows for a live in-root selection and retracts on every selection loss');

// Roadmap folds only unassigned lanes and measures each full-text card with one observer.
const {renderRoadmap} = await import('/research/discussions.js');
const savedMutationObserver = globalThis.MutationObserver;
const roadmapRemovals = [];
globalThis.MutationObserver = class {
  constructor(callback) { this.callback = callback; roadmapRemovals.push(this); }
  observe() {}
  disconnect() { this.disconnected = true; }
};
const roadmapView = renderRoadmap({subjects:[
  {id:'assigned', title:'Assigned', nodes:['R1']},
  {id:'unassigned', title:'Unassigned', nodes:['R2']},
], nodes:[
  {key:'R1', status:'open', statement:'Full statement '.repeat(100), needsNext:'Complete next step'},
  {key:'R2', status:'open', statement:'Second'},
]});
const lanes = roadmapView.byClass('discuss-roadmap-lane');
assert.equal(lanes[0].tagName, 'SECTION');
assert.equal(lanes[1].tagName, 'DETAILS');
assert.equal(lanes[1].hasAttribute('open'), false);
assert.equal(lanes[1].byTag('summary')[0].byClass('chip')[0].textContent, '1');
const bodies = roadmapView.byClass('discuss-roadmap-step-body');
const contents = roadmapView.byClass('discuss-roadmap-step-content');
const toggles = roadmapView.byClass('discuss-roadmap-toggle');
assert.equal(new Set(bodies.map(b => b.getAttribute('id'))).size, 2);
assert.equal(toggles[0].getAttribute('aria-controls'), bodies[0].getAttribute('id'));
assert.equal(toggles[0].hidden, false); // hidden tab / unmeasurable remains usable
const observer = triggerDom.resizeObservers.filter(o => o.targets.has(bodies[0]));
assert.equal(observer.length, 1);
assert.equal(observer[0].targets.size, 4);
assert.ok(observer[0].targets.has(contents[0]));
const fullText = contents[0].textContent;
bodies[0].clientHeight = 192; bodies[0].scrollHeight = 193;
triggerDom.resize(bodies[0]);
assert.equal(toggles[0].hidden, true);
bodies[0].scrollHeight = 400;
triggerDom.resize(contents[0]);
assert.equal(toggles[0].hidden, false);
assert.ok(roadmapView.byClass('discuss-roadmap-step')[0].getAttribute('class').includes('is-overflowing'));
toggles[0].dispatch('click');
assert.equal(toggles[0].textContent, '收起');
assert.equal(toggles[0].getAttribute('aria-expanded'), 'true');
bodies[0].clientHeight = 400;
triggerDom.resize(bodies[0]);
assert.equal(toggles[0].hidden, false);
assert.equal(contents[0].textContent, fullText);
toggles[0].dispatch('click');
assert.equal(toggles[0].getAttribute('aria-expanded'), 'false');
bodies[1].clientHeight = 50; bodies[1].scrollHeight = 50;
lanes[1].dispatch('toggle');
assert.equal(toggles[1].hidden, true);
bodies[1].clientHeight = 0;
roadmapView.measure();
assert.equal(toggles[1].hidden, false);
assert.doesNotMatch(toHtml(roadmapView), /style=/);
roadmapView.isConnected = true;
roadmapRemovals[0].callback();
assert.equal(observer[0].disconnected, false);
roadmapView.isConnected = false;
roadmapRemovals[0].callback();
assert.equal(observer[0].disconnected, true);
assert.equal(roadmapRemovals[0].disconnected, true);
globalThis.MutationObserver = savedMutationObserver;

// Layout-2 anchors: resolved legacy anchors highlight/locate in the new
// stream, marker-only selections land on their block, and editing keeps the
// saved legacy anchor verbatim.
const layoutText=new Text_('first item');
const layoutLi=el('li',layoutText); layoutLi.setAttribute('data-block-idx','1');
const layoutP=el('p',new Text_('intro')); layoutP.setAttribute('data-block-idx','0');
const layoutRoot=el('article',layoutP,el('ul',layoutLi));
layoutRoot.isConnected=true;
assert.equal(readDocumentText(layoutRoot).text,'intro\nfirst item\n');
const resolvedHit=resolveAnchorRange(layoutRoot,{startOffset:6,endOffset:16,exact:'first item',blockIndex:1});
assert.equal(resolvedHit.startContainer,layoutText);
assert.equal(resolvedHit.startOffset,0);
assert.equal(resolvedHit.endOffset,layoutText.data.length);
const markerHit=resolveAnchorRange(layoutRoot,{markerOnly:true,blockIndex:1});
assert.ok(markerHit);
assert.equal(markerHit.startContainer,layoutText);
assert.equal(markerHit.endContainer,layoutText);
assert.equal(resolveAnchorRange(layoutRoot,{markerOnly:true,blockIndex:99}),null);
const legacyAnnotation={id:'ANN-9001',kind:'comment',status:'open',version:3,visibility:'draft',origin:'ui',body:'legacy body',anchor:{exact:'- first item',startOffset:4,endOffset:14},resolvedAnchor:{startOffset:6,endOffset:16,exact:'first item',blockIndex:1},replies:[]};
globalThis.CSS={highlights:new Map()};
globalThis.Highlight=class{constructor(...ranges){this.ranges=ranges;}};
const layoutPanel=annotate(layoutRoot,{doc_id:'DOC-0001',sha256:'x',annotations:[legacyAnnotation],activeDraftBatch:null,batchActions:[]},async()=>{},async()=>{},false,new Element_('div'));
const draftHighlight=globalThis.CSS.highlights.get('expnote-ann-draft');
assert.equal(draftHighlight.ranges.length,1);
assert.equal(draftHighlight.ranges[0].startContainer,layoutText);
const locateNote=layoutPanel.byClass('annotation-locate-note')[0];
layoutPanel.byTag('button').find(n=>n.textContent==='定位').dispatch('click');
assert.equal(locateNote.textContent,'');
const editButton=layoutPanel.byTag('button').find(n=>n.textContent==='编辑');
assert.ok(editButton);
editButton.dispatch('click');
const quotePreviews=triggerDom.body.byClass('annotation-quote-preview');
assert.equal(quotePreviews.at(-1).textContent,'- first item');
console.log('layout-2 capture, resolvedAnchor highlight/locate, markerOnly and legacy-preserving edit passed');

// ---- i18n: stock batch labels localize only for exact stock tuples; payloads identical;
// live language switch with an open composer/dialog preserves state -------------------
{
  const {readFileSync} = await import('node:fs');
  const i18n = await import('/research/i18n-research.js');
  const {setLang, getLang, t} = i18n;
  const seed = JSON.parse(readFileSync(new URL('../../../expnote/research/methodology_data/batch_actions.json', import.meta.url), 'utf8'));
  const stock = seed.map(r => ({key:r.action_key, label:r.label, delivers:r.delivers, needsText:Boolean(r.needs_text)}));
  const {publishDialog: pub2} = await import('/research/annotator.js');
  const radiosOf = d => d.byTag('input').filter(n => n.getAttribute('type') === 'radio');
  const chooseKey = (d, key) => { for (const r of radiosOf(d)) r.checked = r.getAttribute('data-action') === key; radiosOf(d).find(r => r.getAttribute('data-action') === key).dispatch('change'); };
  const submitBtn = d => d.byTag('button').find(b => /Publish|发布/.test(b.textContent));
  const settle2 = () => new Promise(r => setTimeout(r, 0));

  // Stock labels localize in en/zh; the posted choice is byte-identical in all 3 modes.
  const posted = {};
  for (const lang of ['en', 'zh', 'mixed']) {
    setLang(lang);
    const sent = [];
    const d = pub2(stock, 2, c => sent.push(c));
    document.body.append(d);
    if (lang === 'en') assert.match(d.textContent, /Rewrite the current document/);
    if (lang === 'zh') assert.ok(d.textContent.includes(stock[0].label), 'zh stock label shown');
    if (lang === 'mixed') assert.ok(d.textContent.includes(stock[0].label), 'mixed stock label shown');
    chooseKey(d, 'free');
    const box = d.byTag('textarea')[0];
    assert.equal(box.getAttribute('aria-label'), lang === 'en' ? 'Write an instruction freely in one sentence' : stock[2].label);
    box.value = '  Keep as typed.  '; box.dispatch('input');
    submitBtn(d).dispatch('click'); await settle2();
    assert.equal(sent.length, 1, lang);
    posted[lang] = JSON.stringify(sent[0]);
    d.dispatch('close');
  }
  assert.equal(posted.en, posted.zh);
  assert.equal(posted.zh, posted.mixed);
  assert.deepEqual(JSON.parse(posted.en).shownActions, stock.map(a => ({key:a.key, label:a.label, needsText:a.needsText})));

  // A customized label (or a changed delivers) stays verbatim in every mode.
  const custom = stock.map(a => a.key === 'rewrite' ? {...a, label:'My own rewrite label'} : a);
  const changedTuple = stock.map(a => a.key === 'research' ? {...a, delivers:'version'} : a);
  for (const lang of ['en', 'zh']) {
    setLang(lang);
    const d = pub2(custom, 1, () => {});
    document.body.append(d);
    assert.ok(d.textContent.includes('My own rewrite label'), lang);
    d.dispatch('close');
    const d2 = pub2(changedTuple, 1, () => {});
    document.body.append(d2);
    assert.ok(d2.textContent.includes(stock[1].label), `${lang}: non-stock tuple stays verbatim`);
    d2.dispatch('close');
  }

  // Live switch with the dialog open: radio + typed instruction survive, labels relocalize.
  setLang('mixed');
  const live = pub2(stock, 3, () => {});
  document.body.append(live);
  chooseKey(live, 'free');
  const liveBox = live.byTag('textarea')[0];
  liveBox.value = 'instruction in progress'; liveBox.dispatch('input');
  assert.deepEqual(radiosOf(live).filter(r => r.checked).map(r => r.getAttribute('data-action')), ['free']);
  setLang('en');
  assert.equal(live.parent, document.body, 'dialog not closed by language switch');
  assert.equal(liveBox.value, 'instruction in progress');
  assert.deepEqual(radiosOf(live).filter(r => r.checked).map(r => r.getAttribute('data-action')), ['free']);
  assert.match(live.textContent, /What should the agent do/);
  assert.match(submitBtn(live).textContent, /Publish 3 annotations/);
  setLang('zh');
  assert.equal(liveBox.value, 'instruction in progress');
  assert.match(live.textContent, /这一批批注要 agent 做什么/);
  live.dispatch('close');

  // Live switch with the annotation composer open: typed text survives.
  globalThis.getComputedStyle = globalThis.getComputedStyle || (() => ({display:'block',visibility:'visible',userSelect:'auto',overflow:'visible',overflowX:'visible',overflowY:'visible'}));
  setLang('mixed');
  const cRoot = el('article', el('p', new Text_('composer body')));
  cRoot.isConnected = true;
  const cHost = new Element_('div'); document.body.append(cHost, cRoot);
  const cAnn = {id:'ANN-9100', kind:'comment', status:'open', version:2, visibility:'draft', origin:'ui', body:'draft body', anchor:{exact:'composer body'}, replies:[]};
  const cPanel = annotate(cRoot, {doc_id:'DOC-9100', sha256:'x', annotations:[cAnn], activeDraftBatch:null, batchActions:stock}, async () => {}, async () => {}, false, cHost);
  const editBtn = cPanel.byTag('button').find(n => n.textContent === '编辑');
  assert.ok(editBtn, 'draft edit button in mixed');
  editBtn.dispatch('click');
  const composers = document.body.byClass('annotation-composer');
  const composer = composers.at(-1);
  assert.ok(composer && !composer.hidden, 'composer open');
  const cInput = composer.byTag('textarea')[0];
  cInput.value = 'keep this draft text';
  setLang('en');
  assert.equal(composer.hidden, false, 'composer stays open');
  assert.equal(cInput.value, 'keep this draft text');
  assert.match(composer.textContent, /Add an annotation draft/);
  assert.equal(cInput.getAttribute('placeholder'), 'Enter the annotation…');
  setLang('mixed');
  assert.equal(cInput.value, 'keep this draft text');
  console.log('stock localization, byte-identical publish payloads, live composer/dialog switching passed');
}

// ---- Queue header never renders a reader function; chips/options localize live -------
{
  const i18n = await import('/research/i18n-research.js');
  const {setLang} = i18n;
  setLang('mixed');
  const qRoot = el('article', el('p', new Text_('queue body')));
  qRoot.isConnected = true;
  const qHost = new Element_('div'); document.body.append(qHost, qRoot);
  const qAnns = [
    {id:'ANN-Q1', kind:'comment', status:'open', version:1, visibility:'published', origin:'ui', body:'first', anchor:{exact:'queue body'}, replies:[]},
    {id:'ANN-Q2', kind:'edit_suggestion', status:'needs_research', version:1, visibility:'draft', origin:'ui', body:'second', anchor:{exact:'queue body'}, replies:[]},
    {id:'ANN-Q3', kind:'agent_question', status:'answered', version:1, visibility:'published', origin:'ui', body:'third', anchor:{exact:'queue body'}, replies:[], archived:true},
  ];
  const qPanel = annotate(qRoot, {doc_id:'DOC-Q', sha256:'x', annotations:qAnns, activeDraftBatch:null, batchActions:[]}, async () => {}, async () => {}, false, qHost);
  const qHead = qPanel.byClass('annotation-queue-head')[0];
  assert.ok(qHead, 'queue head rendered');
  const openSpan = qHead.byTag('span').find(n => /\d+\/\d+/.test(n.textContent));
  assert.ok(openSpan, 'openLine span rendered');
  const expectedLine = {
    mixed: '2/3 未闭环 · 1 条已归档（只读）',
    en: '2/3 open · 1 archived (read-only)',
    zh: '2/3 未闭环 · 1 条已归档（只读）',
  };
  const expectedOptions = {
    mixed: ['open', 'needs_research', 'answered', 'settled', 'dismissed'],
    en: ['open', 'needs research', 'answered', 'settled', 'dismissed'],
    zh: ['未闭环', '待调研', '已回答', '已解决', '已忽略'],
  };
  const rawValues = ['open', 'needs_research', 'answered', 'settled', 'dismissed'];
  for (const lang of ['mixed', 'en', 'zh']) {
    setLang(lang);
    assert.doesNotMatch(qPanel.textContent, /=>/, `${lang}: queue/chips must not render function source`);
    assert.doesNotMatch(openSpan.textContent, /=>/, lang);
    assert.equal(openSpan.textContent, expectedLine[lang], `${lang} openLine`);
    const sel = qPanel.byTag('select')[0];
    assert.ok(sel, `${lang} status select rendered`);
    const opts = sel.byTag('option');
    assert.deepEqual(opts.map(n => n.getAttribute('value')), rawValues, `${lang} option values stay raw`);
    assert.deepEqual(opts.map(n => n.textContent), expectedOptions[lang], `${lang} option labels localize`);
  }
  // Chips localize in zh/mixed/en while the underlying tokens stay raw in mixed.
  setLang('zh');
  assert.ok(qPanel.textContent.includes('编辑建议'), 'zh kind chip');
  assert.ok(qPanel.textContent.includes('待调研'), 'zh status chip');
  assert.ok(qPanel.textContent.includes('草稿'), 'zh visibility chip');
  setLang('mixed');
  assert.ok(qPanel.textContent.includes('edit_suggestion'), 'mixed kind chip keeps raw token');
  assert.ok(qPanel.textContent.includes('needs_research'), 'mixed status chip keeps raw token');
  assert.ok(qPanel.textContent.includes('agent_question'), 'mixed agent_question chip keeps raw token');
  setLang('en');
  assert.ok(qPanel.textContent.includes('edit suggestion'), 'en kind chip');
  assert.ok(qPanel.textContent.includes('needs research'), 'en status chip');
  setLang('mixed');
  console.log('queue header openLine, chips and status select localization passed');
}

// ---- Adapter (Track T5): defaults reproduce legacy paths/hrefs/titles; an
// Overview-style adapter reroutes creates, follow-ups and gates -------------
{
  const {resolveAnnotatorAdapter} = await import('/research/annotator.js');
  const fallback = resolveAnnotatorAdapter({doc_id:'DOC-0009', sha256:'x'});
  assert.equal(fallback.createPath, 'docs/DOC-0009/drafts');
  assert.equal(fallback.annPath({id:'ANN-0009'}, 'status'), 'annotations/ANN-0009/status');
  assert.equal(fallback.annPath({id:'ANN-0009'}, ''), 'annotations/ANN-0009');
  assert.equal(fallback.labelFor({id:'ANN-0009'}), 'ANN-0009', 'label falls back to internal id');
  assert.equal(fallback.labelFor({id:'ANN-0009', label:'ANN-3'}), 'ANN-3');
  assert.equal(fallback.domIdFor({id:'ANN-0009', label:'ANN-3'}), 'ANN-0009', 'DOM id stays internal');
  assert.equal(fallback.supportsBatches, true);
  assert.equal(fallback.supportsDecide, true);
  assert.deepEqual(fallback.createBodyExtra({}), {});

  // Two annotations both labelled ANN-1 (different docs/scopes) keep distinct
  // DOM ids because the DOM id is the internal id; titles show the label.
  const own = {id:'ANN-0171', label:'ANN-1', address:'DOC-0042/ANN-1', kind:'comment', status:'open', version:2, visibility:'published', origin:'ui', body:'own', anchor:{exact:'missing'}, replies:[]};
  const carried = {...own, id:'ANN-0172', label:'DOC-0033/ANN-1', address:'DOC-0033/ANN-1', body:'carried'};
  const writes = [];
  const followWrites = [];
  const overviewAdapter = {
    createPath: 'annotations',
    createBodyExtra: {kind:'comment'},
    capabilities: {batches:false, decide:false},
    writeFor: () => async (...args) => followWrites.push(args),
    hrefFor: (ref) => ref.kind === 'decision' ? '#/custom/decision/' + ref.number : null,
  };
  const resolvedOverview = resolveAnnotatorAdapter({doc_id:'DOC-0042', sha256:'sha'}, overviewAdapter);
  assert.equal(resolvedOverview.createPath, 'annotations');
  assert.deepEqual(resolvedOverview.createBodyExtra({body:'b'}), {kind:'comment'});
  assert.equal(resolvedOverview.supportsBatches, false);
  assert.equal(resolvedOverview.supportsDecide, false);
  const panel = annotate(new Element_('article'),
    {doc_id:'DOC-0042', sha256:'sha', project_id:'test', annotations:[own, carried], activeDraftBatch:{batch_id:'BAT-1', version:1}, batchActions:[], batches:[{batchId:'BAT-0', state:'history'}], capabilities:{batches:false, decide:false}},
    async (...args) => writes.push(args), async () => {}, false, new Element_('div'), null, overviewAdapter);
  const cards = panel.byClass('annotation-card');
  assert.deepEqual(cards.map(c => c.getAttribute('id')), ['ANN-0171', 'ANN-0172'], 'distinct DOM ids under one label');
  assert.deepEqual(cards.map(c => c.byTag('h3')[0].textContent), ['ANN-1', 'DOC-0033/ANN-1'], 'card title is the label, no i+1 prefix');
  assert.equal(panel.byClass('batch-list').length, 0, 'batch list hidden when batches=false');
  assert.equal(panel.byClass('annotation-queue').length, 0, 'publish queue hidden when batches=false');
  for (const card of cards) {
    assert.equal(card.byTag('select').length, 1, 'status select still shown');
    assert.ok(!card.byTag('button').some(b => /转为 Decision|Turn into a Decision/.test(b.textContent)), 'decide hidden when decide=false');
  }
  // Follow-ups go through the adapter write fn with the legacy relative path.
  const sel = cards[0].byTag('select')[0];
  sel.dispatch('change', {target:{value:'settled'}});
  await new Promise(r => setTimeout(r, 0)); await new Promise(r => setTimeout(r, 0));
  assert.deepEqual(followWrites, [['annotations/ANN-0171/status', {expectedVersion:2, status:'settled'}]]);
  assert.deepEqual(writes, [], 'page write unused for follow-ups under an adapter writeFor');
  console.log('adapter defaults, labels/DOM ids, overview create+follow-up routing and capability gates passed');
}
