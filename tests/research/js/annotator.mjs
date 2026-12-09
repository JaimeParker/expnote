import assert from 'node:assert/strict';
import {Element_,Text_} from './dom_shim.mjs';
import {readDocumentText,captureSelection,composerKey} from '/research/annotator.js';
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
