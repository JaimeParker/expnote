import assert from 'node:assert/strict';
import {Element_,Text_,Node_} from './dom_shim.mjs';
import {readDocumentText,captureSelection,composerKey} from '/research/annotator.js';
// The shim's isConnected is getter-only; give this test's nodes a settable override
// (same parent walk, with an explicit value winning when assigned).
const connectedOverride=new WeakMap();
Object.defineProperty(Node_.prototype,'isConnected',{configurable:true,get(){if(connectedOverride.has(this))return connectedOverride.get(this);const doc=globalThis.document;if(!doc)return true;let cur=this;while(cur){if(cur===doc.documentElement||cur===doc.body)return true;cur=cur.parentNode;}return false;},set(v){connectedOverride.set(this,Boolean(v));}});
const el=(tag,...children)=>{const n=new Element_(tag);n.append(...children);return n;};
const a=new Text_('甲 '), b=new Text_('bold'), c=new Text_(' 尾');
const math=el('span',new Text_('duplicated KaTeX output'));math.setAttribute('class','math');math.setAttribute('data-display','0');math.setAttribute('data-tex','x^2');
math.dataset={tex:'x^2'};
Object.defineProperty(Element_.prototype,'parentElement',{get(){return this.parentNode;}});
Object.defineProperty(Text_.prototype,'parentElement',{get(){return this.parentNode;}});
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
round.batches = [{batchId:'BAT-1',state:'open',annotations:[]}];
round.annotationActivity = {unread:[],awaiting:[],review:[],researched:[]};
const view=(await discussionsPage(ctx)).node;
assert.equal(view.byClass('annotation-activity-panel').length, 1);
const activitySection = view.byClass('sec-main')[0].byClass('annotation-activity-panel')[0];
assert.equal(activitySection.getAttribute('id'), 'sec-activity');
const items = view.byClass('sec-index-item');
const batchIndex = items.findIndex(el => el.getAttribute('data-section') === 'batches');
assert.equal(items[batchIndex-1].getAttribute('data-section'), 'activity');
let jumped = false;
activitySection.scrollIntoView = () => { jumped = true; };
items[batchIndex-1].dispatch('click');
assert.ok(jumped, 'the topic index jumps to annotation activity');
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
const documentView=(await discussionsPage({...ctx,kind:'document',api:async()=>({data:{...docs[0],annotationActivity:round.annotationActivity,round_id:'round',versionSeq:2,versions:[{version_seq:1},{version_seq:2}],html:'<p>Body</p>',annotationIndex:[]}})})).node;
assert.equal(documentView.byClass('discussion-annotation-index').length,0);
assert.equal(documentView.byClass('annotation-activity-panel').length,0);
const indexed=(await discussionsPage({...ctx,kind:'document',api:async()=>({data:{...docs[0],round_id:'round',versionSeq:1,current_version_seq:2,versions:[{version_seq:1},{version_seq:2}],html:'<p>Body</p>',annotationIndex:[{annotation_id:'ANN-0001',section:['Answer']}],attachments:[{name:'fig.png',role:'figure',size:10,href:'/f',available:true}]}})})).node;
assert.equal(indexed.byClass('discussion-annotation-index').length,1);
assert.equal(indexed.byClass('discussion-archived').length,1);
{const files=indexed.query(n=>n.getAttribute?.('id')==='attachments');assert.equal(files.length,1);const foot=indexed.byClass('doc-main')[0].children.at(-1);assert.equal(foot,indexed.byClass('doc-foot')[0],'the foot ends the reading column');assert.equal(foot.children.at(-1),files[0],'methodology attachments are a row of it');assert.ok(foot.byClass('discussion-annotation-index').length,'the annotation index too');}
{const kids=indexed.children.map(n=>(n.getAttribute('class')||'').split(/\s+/)),at=kids.findIndex(c=>c.includes('discussion-archived'));assert.ok(at>0&&kids[at-1].includes('doc-version-toolbar'),'the archived banner sits under the version toolbar');}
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
const {annotate,authorLabel,FULL_ANNOTATIONS}=await import('/research/annotator.js');
// The Overview and Runs documents' declaration (DocumentsApiPage), and an
// adapter that sends with it through `write` the way those pages do.
const OVERVIEW={intents:['question','comment','revision','research'], statuses:['open','answered','settled','dismissed'], recordVersion:true};
const overviewAdapter=(write, extra={})=>({annotations:OVERVIEW, createPath:'annotations', send:(intent, body)=>write('annotations', {...body, intent}, 'POST'), ...extra});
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
assert.equal(cards.byClass('annotation-locate').length,4, 'published cards keep an icon-only locate button');
for(const loc of cards.byClass('annotation-locate')){assert.equal(loc.getAttribute('aria-label'),'定位');assert.equal(loc.getAttribute('title'),'定位');assert.ok(!loc.textContent.includes('定位'),'no visible label text on the icon button');assert.match(loc.getAttribute('class'),/btn small ghost annotation-icon-button annotation-locate/);assert.equal(loc.byClass('icon').length,1);}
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
layoutPanel.byClass('annotation-locate')[0].dispatch('click');
assert.equal(locateNote.textContent,'');
const editButton=layoutPanel.byClass('annotation-edit')[0];
assert.ok(editButton);
editButton.dispatch('click');
const quotePreviews=triggerDom.body.byClass('annotation-quote-preview');
assert.equal(quotePreviews.at(-1).textContent,'- first item');
console.log('layout-2 capture, resolvedAnchor highlight/locate, markerOnly and legacy-preserving edit passed');

// ---- i18n: category summary payloads identical; stock batch labels localize only for exact tuples;
// live language switch with an open composer/dialog preserves state -------------------
{
  const {readFileSync} = await import('node:fs');
  const i18n = await import('/research/i18n-research.js');
  const {setLang, getLang, t} = i18n;
  const seed = JSON.parse(readFileSync(new URL('../../../expnote/research/methodology_data/batch_actions.json', import.meta.url), 'utf8'));
  const stock = seed.map(r => ({key:r.action_key, label:r.label, delivers:r.delivers, needsText:Boolean(r.needs_text)}));
  const {publishDialog: pub2, batchActionLabel} = await import('/research/annotator.js');
  const rowsOf = d => d.byClass('batch-publish-summary-row');
  const submitBtn = d => d.byTag('button').find(b => /^(Send|发送)/.test(b.textContent));
  const settle2 = () => new Promise(r => setTimeout(r, 0));

  // The request dialog splits send/notes and offers rewrite/research/note;
  // the posted choice is byte-identical in all 3 modes.
  const checksOf = d => d.byTag('input').filter(i => i.getAttribute('type') === 'checkbox');
  const posted = {};
  const expectedSummary = {
    en: '1 annotation to send · 1 note to archive',
    zh: '1 条批注将发送 · 1 条笔记待归档',
    mixed: '1 条批注将发送 · 1 条笔记待归档',
  };
  for (const lang of ['en', 'zh', 'mixed']) {
    setLang(lang);
    const sent = [];
    const d = pub2({send:1, notes:1}, c => sent.push(c));
    document.body.append(d);
    assert.deepEqual(rowsOf(d), [], `${lang}: no per-category rows`);
    assert.equal(checksOf(d).length, 2, lang);
    assert.equal(d.byTag('textarea').length, 1, lang);
    assert.ok(d.textContent.includes(expectedSummary[lang]), `${lang} summary line`);
    assert.equal(d.byClass('batch-publish-ack-hint')[0].hidden, false, `${lang} ack hint shown when nothing checked`);
    submitBtn(d).dispatch('click'); await settle2();
    assert.equal(sent.length, 1, lang);
    posted[lang] = JSON.stringify(sent[0]);
    d.dispatch('close');
  }
  assert.equal(posted.en, posted.zh);
  assert.equal(posted.zh, posted.mixed);
  assert.deepEqual(JSON.parse(posted.en), {request:{rewrite:false, research:false, note:''}, counts:{send:1, notes:1}});

  // Stock batch labels (still used for published batches) localize only for
  // exact stock tuples; a customized label stays verbatim in every mode.
  const custom = stock.map(a => a.key === 'rewrite' ? {...a, label:'My own rewrite label'} : a);
  const changedTuple = stock.map(a => a.key === 'research' ? {...a, delivers:'version'} : a);
  for (const lang of ['en', 'zh']) {
    setLang(lang);
    assert.equal(batchActionLabel(custom[0]), 'My own rewrite label', lang);
    assert.equal(batchActionLabel(changedTuple[1]), stock[1].label, `${lang}: non-stock tuple stays verbatim`);
    if (lang === 'en') assert.equal(batchActionLabel(stock[0]), 'Rewrite the current document from the annotations (a new version of the same document)');
  }

  // Live switch with the dialog open: counts stay, chrome relocalizes, and
  // the checkbox state and note text survive untouched.
  setLang('mixed');
  const liveSent = [];
  const live = pub2({send:2, notes:1}, c => liveSent.push(c));
  document.body.append(live);
  checksOf(live)[0].checked = true;
  checksOf(live)[0].dispatch('change');
  const liveNote = live.byTag('textarea')[0];
  liveNote.value = 'keep this note';
  liveNote.dispatch('input');
  setLang('en');
  assert.equal(live.parentNode, document.body, 'dialog not closed by language switch');
  assert.match(live.textContent, /Send these annotations to the agent/);
  assert.match(live.textContent, /2 annotations to send · 1 note to archive/);
  assert.match(live.textContent, /Rewrite the current document/);
  assert.match(submitBtn(live).textContent, /Send 3 annotations/);
  assert.equal(checksOf(live)[0].checked, true, 'rewrite checked survives switch to en');
  assert.ok(!checksOf(live)[1].checked, 'research unchecked survives switch to en');
  assert.equal(liveNote.value, 'keep this note', 'note text survives switch to en');
  assert.equal(live.byClass('batch-publish-ack-hint')[0].hidden, true, 'hint stays hidden once a box is checked');
  setLang('zh');
  assert.match(live.textContent, /将这些批注发送给 agent/);
  assert.match(live.textContent, /改写当前文档/);
  assert.equal(checksOf(live)[0].checked, true, 'rewrite checked survives switch to zh');
  assert.equal(liveNote.value, 'keep this note', 'note text survives switch to zh');
  submitBtn(live).dispatch('click'); await settle2();
  assert.deepEqual(liveSent, [{request:{rewrite:true, research:false, note:'keep this note'}, counts:{send:2, notes:1}}]);
  live.dispatch('close');

  // Live switch with the annotation composer open: typed text and the
  // selected category survive; saving the edit sends its category.
  globalThis.getComputedStyle = globalThis.getComputedStyle || (() => ({display:'block',visibility:'visible',userSelect:'auto',overflow:'visible',overflowX:'visible',overflowY:'visible'}));
  setLang('mixed');
  const cRoot = el('article', el('p', new Text_('composer body')));
  cRoot.isConnected = true;
  const cHost = new Element_('div'); document.body.append(cHost, cRoot);
  const cWrites = [];
  const cAnn = {id:'ANN-9100', kind:'comment', status:'open', version:2, visibility:'draft', origin:'ui', body:'draft body', category:'dispatch', anchor:{exact:'composer body'}, replies:[]};
  const cPanel = annotate(cRoot, {doc_id:'DOC-9100', sha256:'x', annotations:[cAnn], activeDraftBatch:null, batchActions:stock}, async (...args) => { cWrites.push(args); }, async () => {}, false, cHost);
  const editBtn = cPanel.byClass('annotation-edit')[0];
  assert.ok(editBtn, 'draft edit button in mixed');
  editBtn.dispatch('click');
  const composers = document.body.byClass('annotation-composer');
  const composer = composers.at(-1);
  assert.ok(composer && !composer.hidden, 'composer open');
  const cInput = composer.byTag('textarea')[0];
  const cCategory = composer.byClass('annotation-category-select')[0];
  assert.ok(cCategory, 'composer category select');
  assert.deepEqual(cCategory.byTag('option').map(o => o.getAttribute('value')), ['read', 'note'], 'draft select offers two categories');
  assert.equal(cCategory.value, 'read', 'a stored dispatch draft shows as the plain annotation');
  const cAsk = composer.byTag('button').find(b => b.textContent === '立即提问');
  assert.ok(cAsk && cAsk.hidden, 'Ask now hidden while editing a draft');
  cInput.value = 'keep this draft text';
  cCategory.value = 'note';
  setLang('en');
  assert.equal(composer.hidden, false, 'composer stays open');
  assert.equal(cInput.value, 'keep this draft text');
  assert.equal(cCategory.value, 'note', 'category survives language switch');
  assert.deepEqual(cCategory.byTag('option').map(o => o.textContent), ['Annotation', 'Note (record only)']);
  assert.match(composer.textContent, /Add an annotation/);
  assert.equal(cInput.getAttribute('placeholder'), 'Enter the annotation…');
  setLang('mixed');
  assert.equal(cInput.value, 'keep this draft text');
  assert.equal(cCategory.value, 'note');
  composer.byTag('button').find(b => b.textContent === '保存').dispatch('click');
  await settle2(); await settle2();
  assert.deepEqual(cWrites, [['annotations/ANN-9100', {body:'keep this draft text', anchor:{exact:'composer body'}, expectedSha256:'x', expectedVersion:2, category:'note', intent:null}, 'PATCH']]);
  console.log('category summary localization, byte-identical publish payloads, live composer/dialog switching passed');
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
// Overview-style declaration reroutes creates and follow-ups and narrows the
// features; the server's capabilities only take Record this version away ------
{
  const {resolveAnnotatorAdapter, annotationFeatures} = await import('/research/annotator.js');
  const fallback = resolveAnnotatorAdapter({doc_id:'DOC-0009', sha256:'x'});
  assert.equal(fallback.createPath, 'docs/DOC-0009/annotations');
  assert.equal(fallback.annPath({id:'ANN-0009'}, 'status'), 'annotations/ANN-0009/status');
  assert.equal(fallback.annPath({id:'ANN-0009'}, ''), 'annotations/ANN-0009');
  assert.equal(fallback.labelFor({id:'ANN-0009'}), 'ANN-0009', 'label falls back to internal id');
  assert.equal(fallback.labelFor({id:'ANN-0009', label:'ANN-3'}), 'ANN-3');
  assert.equal(fallback.domIdFor({id:'ANN-0009', label:'ANN-3'}), 'ANN-0009', 'DOM id stays internal');
  assert.deepEqual(fallback.features, annotationFeatures(FULL_ANNOTATIONS), 'no declaration: the full methodology set');
  assert.equal(fallback.features.batches, true);
  assert.equal(fallback.features.decide, true);
  assert.equal(fallback.send, null, 'without a write there is nothing to send with');
  const narrowed = resolveAnnotatorAdapter({capabilities:{annotate:false}}, {annotations:{...FULL_ANNOTATIONS, batches:false, decide:false, recordVersion:true}}).features;
  assert.deepEqual([narrowed.batches, narrowed.decide, narrowed.recordVersion], [false, false, false], 'the declaration leaves batches and decide out; annotate:false takes Record this version away');
  const ignored = resolveAnnotatorAdapter({capabilities:{batches:false, decide:false}}).features;
  assert.deepEqual([ignored.batches, ignored.decide], [true, true], 'no server key switches a declared feature off');
  assert.ok(!narrowed.statuses.includes('needs_research'), 'no research status without research links');
  assert.equal(annotationFeatures(OVERVIEW, {annotate:true}).recordVersion, true, 'declared and annotatable: Record this version');
  assert.equal(annotationFeatures(OVERVIEW, {annotate:false}).recordVersion, false, 'not annotatable: no Record this version');
  assert.equal(annotationFeatures(FULL_ANNOTATIONS, {recordVersion:true}).recordVersion, false, 'a server value never adds a feature');

  // Two annotations both labelled ANN-1 (different docs/scopes) keep distinct
  // DOM ids because the DOM id is the internal id; titles show the label.
  const own = {id:'ANN-0171', label:'ANN-1', address:'DOC-0042/ANN-1', kind:'comment', status:'open', version:2, visibility:'published', origin:'ui', body:'own', anchor:{exact:'missing'}, replies:[]};
  const carried = {...own, id:'ANN-0172', label:'DOC-0033/ANN-1', address:'DOC-0033/ANN-1', body:'carried'};
  const writes = [];
  const followWrites = [];
  const overviewAdapter = {
    annotations: {intents:['question', 'comment', 'revision', 'research'], statuses:['open', 'answered', 'settled', 'dismissed']},
    createPath: 'annotations',
    writeFor: () => async (...args) => followWrites.push(args),
    hrefFor: (ref) => ref.kind === 'decision' ? '#/custom/decision/' + ref.number : null,
  };
  const resolvedOverview = resolveAnnotatorAdapter({doc_id:'DOC-0042', sha256:'sha', capabilities:{batches:true, decide:true}}, overviewAdapter);
  assert.equal(resolvedOverview.createPath, 'annotations');
  assert.equal(resolvedOverview.features.batches, false, 'a capability never adds an undeclared feature');
  assert.equal(resolvedOverview.features.decide, false);
  assert.deepEqual(resolvedOverview.features.intents, ['comment', 'question', 'revision', 'research']);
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
    assert.ok(!card.byTag('button').some(b => /记录 Decision|Record decision/.test(b.textContent)), 'decide hidden when decide=false');
  }
  // Follow-ups go through the adapter write fn with the legacy relative path.
  const sel = cards[0].byTag('select')[0];
  sel.dispatch('change', {target:{value:'settled'}});
  await new Promise(r => setTimeout(r, 0)); await new Promise(r => setTimeout(r, 0));
  assert.deepEqual(followWrites, [['annotations/ANN-0171/status', {expectedVersion:2, status:'settled'}]]);
  assert.deepEqual(writes, [], 'page write unused for follow-ups under an adapter writeFor');
  console.log('adapter defaults, labels/DOM ids, overview create+follow-up routing and capability gates passed');
}

// ---- Annotation categories: one draft chip, draft category select (PATCH),
// published head (no category chip), composer create sends its category ---
{
  const {setLang, t} = await import('/research/i18n-research.js');
  const settleC = () => new Promise(r => setTimeout(r, 0));
  setLang('en');
  const catWrites = [];
  const catRoot = el('article', el('p', new Text_('category body')));
  catRoot.isConnected = true;
  const catHost = new Element_('div'); document.body.append(catHost, catRoot);
  const catAnns = [
    {id:'ANN-C1', kind:'comment', status:'draft', version:5, visibility:'draft', origin:'ui', body:'draft one', category:'dispatch', anchor:{exact:'category body'}, replies:[]},
    {id:'ANN-C2', kind:'comment', status:'draft', version:3, visibility:'draft', origin:'ui', body:'draft two', anchor:{exact:'category body'}, replies:[]},
    {id:'ANN-C3', kind:'comment', status:'open', version:2, visibility:'published', origin:'ui', body:'published one', category:'revise', anchor:{exact:'category body'}, replies:[]},
    {id:'ANN-C4', kind:'comment', status:'open', version:2, visibility:'published', origin:'ui', body:'published two', anchor:{exact:'category body'}, replies:[], archived:true},
  ];
  const catPanel = annotate(catRoot, {doc_id:'DOC-C', sha256:'x', annotations:catAnns, activeDraftBatch:{batch_id:'BAT-C', version:1}, batchActions:[]}, async (...args) => { catWrites.push(args); }, async () => {}, false, catHost);
  const catCards = catPanel.byClass('annotation-card');
  assert.equal(catCards.length, 4);
  // Exactly one "draft" chip on a draft card (no status chip for drafts).
  for (const draftCard of catCards.slice(0, 2)) {
    assert.equal(draftCard.byClass('chip').filter(ch => ch.textContent === 'draft').length, 1, 'one draft chip');
  }
  // The published redesign drops the category chip from the head (the
  // intent chip and the left stripe carry the type); an archived card
  // keeps its old head, chip included.
  assert.ok(!catCards[2].byClass('chip').some(ch => ch.textContent === 'revise'), 'no category chip on a redesigned published card');
  assert.ok(catCards[3].byClass('chip').some(ch => ch.textContent === 'read'), 'archived published defaults to read chip');
  assert.equal(catCards[2].byClass('annotation-category-select').length, 0, 'no category select on published');
  assert.equal(catCards[2].byClass('annotation-category-toggle').length, 0, 'no category toggle on published');
  assert.equal(catCards[2].byClass('annotation-card-head')[0].byClass('annotation-card-tools')[0].children[0], catCards[2].byClass('annotation-locate')[0], 'locate is first in the published head tools');
  assert.ok(!catCards[2].byClass('annotation-card-actions')[0].children.includes(catCards[2].byClass('annotation-locate')[0]), 'locate no longer sits in the actions row');
  // Draft cards: Locate/Edit/Delete stay quick icon tools at the end of
  // the head and More carries only the type toggle (grouped inside the
  // panel); the ordinary comment kind chip is gone but ANN/author/draft stay.
  for(const draftCard of catCards.slice(0,2)){
    const head=draftCard.byClass('annotation-card-head')[0];
    const tools=head.byClass('annotation-card-tools')[0];
    assert.ok(tools, 'draft tools in head');
    assert.equal(head.children.at(-1), tools, 'tools at end of head');
    assert.deepEqual(tools.children.map(b=>b.getAttribute('class')), [
      'btn small ghost annotation-icon-button annotation-locate',
      'btn small ghost annotation-icon-button annotation-edit',
      'btn small ghost annotation-icon-button annotation-delete',
      'btn small ghost annotation-icon-button annotation-more',
    ]);
    assert.deepEqual(tools.children.map(b=>b.getAttribute('aria-label')), ['Locate','Edit','Delete','More']);
    assert.deepEqual(tools.children.map(b=>b.getAttribute('title')), ['Locate','Edit','Delete','More']);
    assert.ok(tools.children.every(b=>b.byClass('icon').length===1&&!['Locate','Edit','Delete','More'].includes(b.textContent)), 'icon-only tool buttons');
    assert.ok(!draftCard.byClass('chip').some(ch=>ch.textContent==='comment'), 'no redundant comment kind chip on an editable draft');
    assert.equal(draftCard.byClass('annotation-locate')[0].parentNode, tools, 'locate lives in tools, not draft actions');
    const morePanel=draftCard.byClass('annotation-card-more')[0];
    assert.ok(morePanel && morePanel.hidden, 'draft More starts hidden');
    assert.equal(tools.byClass('annotation-delete').length, 1, 'delete draft is a plain head tool');
    assert.equal(morePanel.byClass('annotation-delete').length, 0, 'delete draft is not inside More');
    assert.equal(morePanel.byClass('annotation-draft-delete-group').length, 0, 'no draft delete group inside More');
  }
  // The draft category is a segmented toggle of exactly two values; a
  // stored `dispatch` draft shows as the plain annotation (read).
  const draftToggle = catCards[0].byClass('annotation-category-toggle')[0];
  assert.ok(draftToggle, 'draft category toggle');
  assert.equal(draftToggle.getAttribute('role'), 'group');
  assert.equal(draftToggle.getAttribute('aria-label'), 'Annotation category');
  assert.equal(draftToggle.parentNode, catCards[0].byClass('annotation-draft-routing')[0], 'type toggle grouped inside More routing group');
  assert.ok(catCards[0].byClass('annotation-card-more')[0].byClass('annotation-category-toggle').includes(draftToggle), 'type toggle inside the More panel');
  const toggleBtns = draftToggle.byTag('button');
  assert.deepEqual(toggleBtns.map(b=>b.getAttribute('data-category')), ['read','note']);
  assert.deepEqual(toggleBtns.map(b=>b.getAttribute('aria-pressed')), ['true','false'], 'stored dispatch shows as Annotation');
  assert.equal(toggleBtns[0].textContent, 'Annotation');
  assert.equal(toggleBtns[1].textContent, t('ann.card.noteShort'));
  assert.equal(toggleBtns[1].getAttribute('title'), 'Note (record only)', 'note keeps its full explanation as title');
  assert.deepEqual(catCards[1].byClass('annotation-category-toggle')[0].byTag('button').map(b=>b.getAttribute('aria-pressed')), ['true','false']);
  // The composer sends its selected category on create (default read).
  const catComposer = document.body.byClass('annotation-composer').at(-1);
  const catComposerSel = catComposer.byClass('annotation-category-select')[0];
  assert.ok(catComposerSel, 'composer category select');
  assert.equal(catComposerSel.value, 'read', 'composer defaults to read');
  catComposer.byTag('textarea')[0].value = 'brand new draft';
  catComposerSel.value = 'note';
  catComposer.byTag('button').find(b => b.textContent === 'Save').dispatch('click');
  await settleC(); await settleC();
  // The intent rides with the category: plain feedback by default, and
  // none at all for a note (a note is record-only).
  assert.deepEqual(catWrites, [['docs/DOC-C/annotations', {body:'brand new draft', anchor:null, expectedSha256:'x', category:'note', intent:null}, 'POST']]);
  catWrites.length = 0;
  // Changing a draft card's toggle PATCHes only expectedVersion + category.
  toggleBtns[1].dispatch('click');
  await settleC(); await settleC();
  assert.deepEqual(catWrites, [['annotations/ANN-C1', {expectedVersion:5, category:'note', intent:null}, 'PATCH']]);
  // No style attributes anywhere in the new UI.
  walk(catPanel, n => { if (n.nodeType === 1) assert.equal(n.getAttribute('style'), null); });
  walk(catComposer, n => { if (n.nodeType === 1) assert.equal(n.getAttribute('style'), null); });
  setLang('mixed');
  // Neither a request-batch nor a category-batch annotation carries a
  // category chip in the redesigned published head.
  const reqRoot = el('article', el('p', new Text_('request body')));
  reqRoot.isConnected = true;
  const reqHost = new Element_('div'); document.body.append(reqHost, reqRoot);
  const reqPanel = annotate(reqRoot, {doc_id:'DOC-R', sha256:'x', activeDraftBatch:null, batchActions:[],
    batches:[{batchId:'BAT-R', state:'open', request:{rewrite:true, research:false, note:''}, annotations:['ANN-R1']},
             {batchId:'BAT-K', state:'open', category:'revise', request:null, annotations:['ANN-R2']}],
    annotations:[
      {id:'ANN-R1', kind:'comment', status:'open', version:2, visibility:'published', origin:'ui', batch_id:'BAT-R', category:'read', body:'sent', anchor:{exact:'request body'}, replies:[]},
      {id:'ANN-R2', kind:'comment', status:'open', version:2, visibility:'published', origin:'ui', batch_id:'BAT-K', category:'revise', body:'older', anchor:{exact:'request body'}, replies:[]},
    ]}, async () => {}, async () => {}, false, reqHost);
  const [reqCard, oldCard] = reqPanel.byClass('annotation-card');
  assert.ok(!reqCard.byClass('chip').some(ch => ['read', 'dispatch', 'revise', 'note'].includes(ch.textContent)), 'no category chip on a request batch annotation');
  assert.ok(!oldCard.byClass('chip').some(ch => ch.textContent === 'revise'), 'a category batch annotation drops its chip too');
  console.log('annotation categories: draft chip, card/composer selects and published head passed');
}

// ---- Overview path (no drafts): no category select anywhere and no
// `category` in the create/edit bodies, which would be discarded ----
{
  const {setLang} = await import('/research/i18n-research.js');
  const settleO = () => new Promise(r => setTimeout(r, 0));
  setLang('en');
  const oWrites = [];
  const oRoot = el('article', el('p', new Text_('overview body')));
  oRoot.isConnected = true;
  const oHost = new Element_('div'); document.body.append(oHost, oRoot);
  const oAnns = [
    {id:'ANN-O1', kind:'comment', status:'draft', version:3, visibility:'draft', origin:'ui', body:'overview draft', category:'note', anchor:{exact:'overview body'}, replies:[]},
    {id:'ANN-O2', kind:'comment', status:'open', version:2, visibility:'published', origin:'ui', body:'overview published', category:'revise', anchor:{exact:'overview body'}, replies:[]},
  ];
  const oWrite = async (...args) => { oWrites.push(args); };
  const oPanel = annotate(oRoot, {doc_id:'DOC-O', sha256:'sha', annotations:oAnns, activeDraftBatch:null, batchActions:[]}, oWrite, async () => {}, false, oHost, null, overviewAdapter(oWrite));
  assert.equal(oPanel.byClass('annotation-category-select').length, 0, 'no category select on cards without drafts');
  assert.equal(oPanel.byClass('annotation-category-toggle').length, 0, 'no category toggle without drafts');
  assert.equal(oPanel.byClass('annotation-intent-select').length, 0, 'no intent select without drafts');
  assert.equal(oPanel.byClass('annotation-send-now').length, 0, 'no send-now icon without drafts');
  const oCards = oPanel.byClass('annotation-card');
  assert.equal(oCards[0].byClass('annotation-card-actions').length, 0, 'no empty actions on overview draft');
  assert.ok(!oCards[1].byClass('chip').some(ch => ch.textContent === 'revise'), 'no category chip without drafts');
  const oComposer = document.body.byClass('annotation-composer').at(-1);
  assert.ok(oComposer, 'composer present');
  assert.equal(oComposer.byClass('annotation-category-select').length, 0, 'no composer category select without drafts');
  // Save note sends what the note is for.
  oComposer.byTag('textarea')[0].value = 'brand new overview annotation';
  oComposer.byClass('annotation-note-type-select')[0].value = 'revision';
  oComposer.byTag('button').find(b => b.textContent === 'Save note').dispatch('click');
  await settleO(); await settleO();
  assert.deepEqual(oWrites, [['annotations', {body:'brand new overview annotation', anchor:null, expectedSha256:'sha', category:'read', intent:'revision'}, 'POST']]);
  oWrites.length = 0;
  // Editing the draft through the composer PATCHes without a category either.
  assert.equal(oCards[0].byClass('annotation-card-tools').length, 1, 'overview draft still has head tools');
  assert.deepEqual(oCards[0].byClass('annotation-card-tools')[0].children.map(b => b.getAttribute('aria-label')), ['Locate', 'Edit', 'Delete'], 'overview draft head keeps its Locate/Edit/Delete trio');
  const oEdit = oCards[0].byClass('annotation-edit')[0];
  assert.ok(oEdit, 'draft edit button without batches');
  oEdit.dispatch('click');
  assert.equal(oComposer.hidden, false, 'composer open for edit');
  oComposer.byTag('textarea')[0].value = 'overview draft edited';
  oComposer.byTag('button').find(b => b.textContent === 'Save note' && !b.hidden).dispatch('click');
  await settleO(); await settleO();
  assert.deepEqual(oWrites, [['annotations/ANN-O1', {body:'overview draft edited', anchor:{exact:'overview body'}, expectedSha256:'sha', expectedVersion:3}, 'PATCH']]);
  assert.ok(!('category' in oWrites[0][1]), 'an edit that keeps the type names none');
  setLang('mixed');
  console.log('overview without drafts: no category select; Save note names the type');
}

// ---- Ask now + ask cards: the composer posts a published ask at once
// (also without batches support, never while editing a draft), and an
// `ask: true` annotation shows the ask chip, replies and waiting line ----
{
  const {setLang} = await import('/research/i18n-research.js');
  const settleA = () => new Promise(r => setTimeout(r, 0));
  setLang('en');
  const {resolveAnnotatorAdapter: resolveAsk} = await import('/research/annotator.js');
  const sent = [];
  await resolveAsk({doc_id:'DOC-0009', sha256:'x'}, null, async (...a) => sent.push(a)).send('question', {body:'b'});
  assert.deepEqual(sent, [['docs/DOC-0009/asks', {body:'b', intent:'question'}, 'POST']], 'default send: a question on the asks route');
  assert.equal(resolveAsk({doc_id:'DOC-0009', sha256:'x'}, {send:null}, async () => {}).send, null, 'adapter can offer no send');
  const askWrites = [];
  const toasts = [];
  const askRoot = el('article', el('p', new Text_('ask body')));
  askRoot.isConnected = true;
  const askHost = new Element_('div'); document.body.append(askHost, askRoot);
  const askAnns = [
    {id:'ANN-ASK1', kind:'comment', status:'open', version:2, visibility:'published', origin:'ui', ask:true, awaiting:'agent', category:'dispatch', body:'Please check this claim', anchor:{exact:'ask body'}, replies:[{author_type:'agent', author_model:'Model', body:'Looking into it'}]},
    {id:'ANN-ASK2', kind:'comment', status:'answered', version:2, visibility:'published', origin:'ui', ask:true, awaiting:'user', body:'Settled question', anchor:{exact:'ask body'}, replies:[]},
    {id:'ANN-NORM1', kind:'comment', status:'open', version:2, visibility:'published', origin:'ui', awaiting:'agent', category:'revise', body:'Normal published', anchor:{exact:'ask body'}, replies:[]},
    {id:'ANN-DRAFT1', kind:'comment', status:'draft', version:1, visibility:'draft', origin:'ui', body:'a draft', anchor:{exact:'ask body'}, replies:[]},
  ];
  const askPanel = annotate(askRoot, {doc_id:'DOC-ASK', sha256:'sha-ask', versionSeq:4, annotations:askAnns, activeDraftBatch:null, batchActions:[]}, async (...args) => { askWrites.push(args); }, async () => {}, false, askHost, m => toasts.push(m));
  const askCards = askPanel.byClass('annotation-card');
  const askCard = askCards[0];
  assert.ok(!askCard.byClass('chip').some(c => c.textContent === 'ask'), 'no ask chip repeats the intent/status in the streamlined head');
  assert.ok(!askCard.byClass('chip').some(c => ['read', 'dispatch', 'revise', 'note'].includes(c.textContent)), 'no category chip on an ask card');
  assert.deepEqual(askCard.byClass('annotation-card-head')[0].byClass('annotation-card-tools')[0].children.map(b => b.getAttribute('class')), [
    'btn small ghost annotation-icon-button annotation-locate',
    'btn small ghost annotation-icon-button annotation-reply-open',
    'btn small ghost annotation-icon-button annotation-more',
  ], 'ask head carries locate, reply bubble and More');
  assert.match(askCard.textContent, /Looking into it/, 'ask replies render');
  assert.equal(askCard.byClass('annotation-ask-waiting')[0]?.textContent, 'Waiting for the agent: ask it in the terminal', 'waiting line');
  assert.equal(askCard.byTag('select').length, 1, 'status select on ask card');
  assert.ok(askCard.byTag('textarea').length >= 1, 'reply box on ask card');
  const askCard2 = askCards[1];
  assert.ok(!askCard2.byClass('chip').some(c => c.textContent === 'ask'), 'no ask chip once answered either');
  assert.equal(askCard2.byClass('annotation-ask-waiting').length, 0, 'no waiting line once answered');
  assert.ok(!askCards[2].byClass('chip').some(c => c.textContent === 'revise'), 'normal published card drops the duplicate category chip');
  assert.equal(askCards[2].byClass('annotation-thread').length, 0, 'zero-reply ordinary card has no empty fold');
  assert.ok(askCards[2].textContent.includes('Normal published'), 'ordinary body renders in full');
  assert.equal(askCards[2].byClass('annotation-ask-waiting').length, 0, 'no ask waiting line on ordinary feedback awaiting the agent');
  // The composer shows Ask now for a new annotation and posts the ask.
  const askComposer = document.body.byClass('annotation-composer').at(-1);
  const askBtnEl = askComposer.byTag('button').find(b => b.textContent === 'Ask now');
  assert.ok(askBtnEl, 'Ask now in the composer');
  assert.equal(askBtnEl.hidden, false, 'Ask now shown for a new annotation');
  askComposer.byTag('textarea')[0].value = 'What does this proof assume?';
  askBtnEl.dispatch('click');
  askBtnEl.dispatch('click'); // a second click while the first is in flight
  await settleA(); await settleA();
  assert.deepEqual(askWrites, [['docs/DOC-ASK/asks', {expectedSha256:'sha-ask', versionSeq:4, anchor:null, body:'What does this proof assume?', intent:'question'}, 'POST']], 'Ask now posts {expectedSha256, versionSeq, anchor, body, intent}');
  assert.deepEqual(toasts, ['Asked — the agent can see it now; ask it in the terminal to answer']);
  // Editing an existing draft hides Ask now (draft-only).
  askCards[3].byClass('annotation-edit')[0].dispatch('click');
  assert.equal(askComposer.hidden, false, 'composer open for the edit');
  assert.equal(askBtnEl.hidden, true, 'Ask now hidden while editing a draft');
  askComposer.byTag('button').find(b => b.textContent === 'Cancel').dispatch('click');
  assert.equal(askComposer.hidden, true, 'composer closed');
  // Without batches support Ask now is still offered and posts the same way.
  const nbWrites = [];
  const nbRoot = el('article', el('p', new Text_('nb body')));
  nbRoot.isConnected = true;
  const nbHost = new Element_('div'); document.body.append(nbHost, nbRoot);
  annotate(nbRoot, {doc_id:'DOC-NB', sha256:'sha-nb', annotations:[], capabilities:{batches:false}}, async (...args) => { nbWrites.push(args); }, async () => {}, false, nbHost, null, {capabilities:{batches:false}});
  const nbComposer = document.body.byClass('annotation-composer').at(-1);
  const nbAsk = nbComposer.byTag('button').find(b => b.textContent === 'Ask now');
  assert.ok(nbAsk && nbAsk.hidden === false, 'Ask now shown when batches are unsupported');
  nbComposer.byTag('textarea')[0].value = 'nb question';
  nbAsk.dispatch('click');
  await settleA(); await settleA();
  assert.deepEqual(nbWrites, [['docs/DOC-NB/asks', {expectedSha256:'sha-nb', anchor:null, body:'nb question', intent:'question'}, 'POST']]);
  assert.ok(!('versionSeq' in nbWrites[0][1]), 'Ask now omits versionSeq when the page data has none');
  // A non-numeric versionSeq is omitted too (the typeof guard).
  const strWrites = [];
  const strRoot = el('article', el('p', new Text_('str body')));
  strRoot.isConnected = true;
  const strHost = new Element_('div'); document.body.append(strHost, strRoot);
  annotate(strRoot, {doc_id:'DOC-STR', sha256:'sha-str', versionSeq:'4', annotations:[]}, async (...args) => { strWrites.push(args); }, async () => {}, false, strHost);
  const strComposer = document.body.byClass('annotation-composer').at(-1);
  const strAsk = strComposer.byTag('button').find(b => b.textContent === 'Ask now');
  assert.ok(strAsk && strAsk.hidden === false, 'Ask now shown with a string versionSeq');
  strComposer.byTag('textarea')[0].value = 'str question';
  strAsk.dispatch('click');
  await settleA(); await settleA();
  assert.deepEqual(strWrites, [['docs/DOC-STR/asks', {expectedSha256:'sha-str', anchor:null, body:'str question', intent:'question'}, 'POST']]);
  assert.ok(!('versionSeq' in strWrites[0][1]), 'Ask now omits a non-numeric versionSeq');
  // Read-only: no Ask now.
  const roRoot = el('article', el('p', new Text_('ro body')));
  roRoot.isConnected = true;
  annotate(roRoot, {doc_id:'DOC-RO', sha256:'sha-ro', annotations:[]}, async () => {}, async () => {}, true, new Element_('div'));
  const roComposer = document.body.byClass('annotation-composer').at(-1);
  const roAsk = roComposer.byTag('button').find(b => b.textContent === 'Ask now');
  assert.equal(roAsk, undefined, 'no Ask now when readonly');
  // No style attributes anywhere in the ask UI.
  walk(askPanel, n => { if (n.nodeType === 1) assert.equal(n.getAttribute('style'), null); });
  walk(askComposer, n => { if (n.nodeType === 1) assert.equal(n.getAttribute('style'), null); });
  walk(nbComposer, n => { if (n.nodeType === 1) assert.equal(n.getAttribute('style'), null); });
  setLang('mixed');
  console.log('ask cards, Ask now post/toast, editing and readonly hide it, batches-unsupported shows it passed');
}

// ---- Regression: a highlight over text+formula never enters KaTeX --------
// A published annotation (the ask kind wears the same published highlight)
// spanning inline math used to put CSS Highlight ranges on the text nodes
// inside .katex; painting those fragments cut KaTeX's vlist-positioned
// accents (\tilde lost its base letter). The formula must instead keep its
// subtree untouched and carry only a paint class on the .math wrapper,
// while the surrounding text keeps ordinary highlight ranges.
{
  const {splitRangeAroundFormulas} = await import('/research/annotator.js');
  // Production matches() sees every class token; the shim override from the
  // top of this file only matches a lone `math` class, which would stop
  // recognising the wrapper once the highlight class is added to it.
  Element_.prototype.matches = function (selector) {
    return selector.split(',').some(s => s === '.math[data-display]'
      ? (this.getAttribute('class') || '').split(/\s+/).includes('math') && this.hasAttribute?.('data-display')
      : s === this.tagName.toLowerCase());
  };
  const baseGlyph = new Text_('a'), accentGlyph = new Text_('̃');
  const katexSpan = el('span', el('span', el('span', el('span', accentGlyph), el('span', baseGlyph))));
  katexSpan.setAttribute('class', 'katex');
  const formulaEl = el('span', katexSpan);
  formulaEl.setAttribute('class', 'math');
  formulaEl.setAttribute('data-display', '0');
  formulaEl.setAttribute('data-tex', '\\tilde a');
  const beforeText = new Text_('得到 '), afterText = new Text_('，然后');
  const kRoot = el('article', el('p', beforeText, formulaEl, afterText));
  kRoot.isConnected = true;
  const formulaNodesBefore = [];
  walk(formulaEl, n => formulaNodesBefore.push(n));
  const formulaTextsBefore = formulaNodesBefore.filter(n => n.nodeType === 3).map(n => n.data);
  const exactK = '得到 \\tilde a，然后';
  const insideFormula = node => { for (let n = node; n; n = n.parentNode) if (n === formulaEl) return true; return false; };
  // Boundary-order model of kRoot: every (container, offset) boundary gets a
  // monotonically increasing index, so `rangeIntersectsNode` below is a true
  // interval-overlap check (endpoints outside a formula while the range
  // spans one still counts as intersecting it).
  const posIndex = new Map(), posIds = new WeakMap();
  let nextPosId = 1;
  const pidOf = n => { if (!posIds.has(n)) posIds.set(n, nextPosId++); return posIds.get(n); };
  (function visitPos(n) {
    if (n.nodeType === 3) { for (let o = 0; o <= n.data.length; o++) posIndex.set(`${pidOf(n)}:${o}`, posIndex.size); return; }
    posIndex.set(`${pidOf(n)}:0`, posIndex.size);
    n.childNodes.forEach((c, i) => { visitPos(c); posIndex.set(`${pidOf(n)}:${i + 1}`, posIndex.size); });
  })(kRoot);
  const posOf = (c, o) => posIndex.get(`${pidOf(c)}:${o}`);
  const rangeIntersectsNode = (r, node) => {
    const s = posOf(r.startContainer, r.startOffset), e = posOf(r.endContainer, r.endOffset);
    if (s === undefined || e === undefined) return insideFormula(r.startContainer) || insideFormula(r.endContainer);
    return s < posOf(node, node.childNodes.length) && e > posOf(node, 0);
  };
  const katexSpans = [];
  walk(kRoot, n => { if (n.nodeType === 1 && (n.getAttribute('class') || '').split(/\s+/).includes('katex')) katexSpans.push(n); });
  assert.equal(katexSpans.length, 1);
  const assertNoKatexRanges = label => {
    for (const [name, hl] of globalThis.CSS.highlights) {
      for (const r of hl.ranges || []) {
        assert.equal(insideFormula(r.startContainer), false, `${label}: ${name} start inside formula`);
        assert.equal(insideFormula(r.endContainer), false, `${label}: ${name} end inside formula`);
        for (const kx of katexSpans) assert.equal(rangeIntersectsNode(r, kx), false, `${label}: ${name} range intersects .katex`);
      }
    }
  };
  // Split alone: two text ranges flank the formula, none enters it.
  const streamK = readDocumentText(kRoot);
  assert.equal(streamK.text, `${exactK}\n`);
  const fullK = resolveAnchorRange(kRoot, {exact: exactK}, streamK);
  const splitK = splitRangeAroundFormulas(kRoot, fullK, streamK);
  assert.deepEqual(splitK.formulas, [formulaEl]);
  assert.equal(splitK.ranges.length, 2);
  for (const seg of splitK.ranges) {
    assert.equal(insideFormula(seg.startContainer), false);
    assert.equal(insideFormula(seg.endContainer), false);
    assert.equal(rangeIntersectsNode(seg, katexSpan), false, 'split segment must not intersect .katex');
  }
  // The unsplit range has both endpoints outside the formula yet spans it:
  // the interval check must flag it (this is the paint-failure shape).
  assert.equal(rangeIntersectsNode(fullK, katexSpan), true, 'unsplit range spans .katex');
  assert.equal(splitK.ranges[0].startContainer, beforeText);
  assert.equal(splitK.ranges[1].endContainer, afterText);
  // A range covering only (part of) the formula yields no text range at all.
  const atomicK = streamK.chunks.find(c => c.atomic);
  const onlyK = splitRangeAroundFormulas(kRoot, restoreRange(kRoot, atomicK.start + 1, atomicK.end - 1, streamK), streamK);
  assert.deepEqual(onlyK.ranges, []);
  assert.deepEqual(onlyK.formulas, [formulaEl]);
  // Through annotate(): the published highlight is the flanking ranges and
  // the wrapper gains the paint class; the KaTeX subtree is byte-identical.
  const kAnn = {id: 'ANN-K1', kind: 'comment', status: 'open', version: 1, visibility: 'published', origin: 'ui', ask: true, body: 'what is this?', anchor: {exact: exactK}, resolvedAnchor: {exact: exactK}, replies: []};
  const kPanel = annotate(kRoot, {doc_id: 'DOC-K', sha256: 'x', annotations: [kAnn], activeDraftBatch: null, batchActions: []}, async () => {}, async () => {}, false, new Element_('div'));
  const publishedK = globalThis.CSS.highlights.get('expnote-ann-published');
  assert.ok(publishedK.ranges.length >= 2, 'published highlight keeps the non-formula text');
  for (const seg of publishedK.ranges) {
    assert.equal(insideFormula(seg.startContainer), false);
    assert.equal(insideFormula(seg.endContainer), false);
    assert.equal(rangeIntersectsNode(seg, katexSpan), false, 'published range must not intersect .katex');
  }
  assertNoKatexRanges('published');
  // Sabotage self-check: adding the whole unsplit range alongside the split
  // ones (the original paint failure) must trip the sweep; then restore.
  globalThis.CSS.highlights.set('expnote-ann-published', new globalThis.Highlight(...publishedK.ranges, fullK));
  assert.throws(() => assertNoKatexRanges('sabotaged'), /intersects \.katex/, 'sweep catches a whole range added alongside the split ones');
  globalThis.CSS.highlights.set('expnote-ann-published', new globalThis.Highlight(...splitK.ranges));
  assertNoKatexRanges('restored');
  assert.ok((formulaEl.getAttribute('class') || '').split(/\s+/).includes('annotation-formula-published'));
  const formulaNodesAfter = [];
  walk(formulaEl, n => formulaNodesAfter.push(n));
  assert.deepEqual(formulaNodesAfter, formulaNodesBefore, 'formula subtree unchanged by highlighting');
  assert.deepEqual(formulaNodesAfter.filter(n => n.nodeType === 3).map(n => n.data), formulaTextsBefore);
  assert.equal(formulaEl.childNodes.length, 1, 'no wrapper inserted inside the formula');
  // Locate/flash over the same annotation: found, and the pulse highlight
  // likewise stays out of the formula while marking its wrapper.
  const kLocateNote = kPanel.byClass('annotation-locate-note')[0];
  kPanel.byClass('annotation-locate')[0].dispatch('click');
  assert.equal(kLocateNote.textContent, '');
  assert.ok((formulaEl.getAttribute('class') || '').split(/\s+/).includes('annotation-formula-pulse'));
  const pulseK = globalThis.CSS.highlights.get('expnote-ann-pulse');
  for (const seg of pulseK.ranges) {
    assert.equal(insideFormula(seg.startContainer), false);
    assert.equal(insideFormula(seg.endContainer), false);
    assert.equal(rangeIntersectsNode(seg, katexSpan), false, 'pulse range must not intersect .katex');
  }
  assertNoKatexRanges('after locate');
  console.log('annotation highlight over inline KaTeX: no range inside .katex, formula subtree unchanged, locate works');
}

// ---- Pulse ownership + index observer ignoring formula-class toggles ----
// A stale Locate timer must never clear a newer pulse (text ranges and
// formula classes are set/cleared together), unmount must clear pending
// timers, and a class mutation that only toggles annotation-formula-* on a
// .math wrapper must not invalidate the canonical index (each invalidation
// rebuilds it, re-reading computed styles per element) while real class or
// character changes still must.
{
  const makeFormulaP = (before, tex, after) => {
    const glyph = new Text_('glyph');
    const kx = el('span', el('span', glyph));
    kx.setAttribute('class', 'katex');
    const f = el('span', kx);
    f.setAttribute('class', 'math');
    f.setAttribute('data-display', '0');
    f.setAttribute('data-tex', tex);
    const p = el('p', new Text_(before), f, new Text_(after));
    return {p, f, exact: `${before}${tex}${after}`};
  };
  const partA = makeFormulaP('alpha ', 'x^2', ' beta');
  const partB = makeFormulaP('gamma ', 'y^2', ' delta');
  const pRoot = el('article', partA.p, partB.p);
  pRoot.isConnected = true;
  const moInstances = [];
  const RealMO = globalThis.MutationObserver;
  globalThis.MutationObserver = class {
    constructor(cb) { this.cb = cb; moInstances.push(this); }
    observe(target, options) { this.target = target; this.options = options; }
    disconnect() { this.disconnected = true; }
  };
  const realGCS = globalThis.getComputedStyle;
  let styleReads = 0;
  globalThis.getComputedStyle = (...args) => { styleReads++; return realGCS(...args); };
  const realST = globalThis.setTimeout, realCT = globalThis.clearTimeout;
  const timers = new Map();
  let nextTimer = 0;
  globalThis.setTimeout = (cb, ms) => { const id = ++nextTimer; timers.set(id, {cb, ms}); return id; };
  globalThis.clearTimeout = id => { timers.delete(id); };
  try {
    const annA = {id: 'ANN-PA', kind: 'comment', status: 'open', version: 1, visibility: 'published', origin: 'ui', body: 'a', anchor: {exact: partA.exact}, resolvedAnchor: {exact: partA.exact}, replies: []};
    const annB = {id: 'ANN-PB', kind: 'comment', status: 'open', version: 1, visibility: 'published', origin: 'ui', body: 'b', anchor: {exact: partB.exact}, resolvedAnchor: {exact: partB.exact}, replies: []};
    const pPanel = annotate(pRoot, {doc_id: 'DOC-P', sha256: 'x', annotations: [annA, annB], activeDraftBatch: null, batchActions: []}, async () => {}, async () => {}, false, new Element_('div'));
    const hasCls = (node, cls) => (node.getAttribute('class') || '').split(/\s+/).includes(cls);
    assert.ok(hasCls(partA.f, 'annotation-formula-published') && hasCls(partB.f, 'annotation-formula-published'));
    const indexObs = moInstances.find(i => i.options?.attributes);
    const disconnectObs = moInstances.find(i => i.options?.childList && !i.options?.attributes);
    assert.ok(indexObs && disconnectObs, 'index and disconnect observers installed');
    const cardsP = pPanel.byClass('annotation-card');
    assert.equal(cardsP.length, 2);
    // Only-pulse-class toggle on the wrapper: index must survive.
    partA.f.setAttribute('class', 'math annotation-formula-published annotation-formula-pulse');
    indexObs.cb([{type: 'attributes', attributeName: 'class', target: partA.f, oldValue: 'math annotation-formula-published'}]);
    styleReads = 0;
    cardsP[0].dispatch('pointerenter');
    assert.equal(styleReads, 0, 'formula-only class toggle must not rebuild the index');
    cardsP[0].dispatch('pointerleave');
    // A real class change (non-formula token) must still invalidate.
    partA.f.setAttribute('class', 'math annotation-formula-published something-else');
    indexObs.cb([{type: 'attributes', attributeName: 'class', target: partA.f, oldValue: 'math annotation-formula-published annotation-formula-pulse'}]);
    styleReads = 0;
    cardsP[0].dispatch('pointerenter');
    assert.ok(styleReads > 0, 'non-formula class change rebuilds the index');
    cardsP[0].dispatch('pointerleave');
    partA.f.setAttribute('class', 'math annotation-formula-published');
    // Stale Locate timer: locate A, then B; firing A's timer must not clear B.
    const locateBtns = pPanel.byClass('annotation-locate');
    assert.equal(locateBtns.length, 2);
    locateBtns[0].dispatch('click');
    assert.ok(hasCls(partA.f, 'annotation-formula-pulse'));
    const timerA = [...timers.values()].find(t => t.ms === 1800);
    assert.ok(timerA, 'locate A scheduled a pulse timer');
    locateBtns[1].dispatch('click');
    assert.ok(hasCls(partB.f, 'annotation-formula-pulse'));
    assert.equal(hasCls(partA.f, 'annotation-formula-pulse'), false);
    timerA.cb();
    assert.ok(hasCls(partB.f, 'annotation-formula-pulse'), 'stale timer must not clear newer pulse formula class');
    assert.ok(globalThis.CSS.highlights.get('expnote-ann-pulse').ranges.length >= 2, 'stale timer must not clear newer pulse text ranges');
    // Unmount clears pending timers so a reload cannot split the paint paths.
    pRoot.isConnected = false;
    disconnectObs.cb([]);
    assert.equal([...timers.values()].filter(t => t.ms === 1800).length, 0, 'unmount clears the pulse timer');
    assert.equal([...timers.values()].filter(t => t.ms === 1600).length, 0, 'unmount clears the locate-flash timer');
  } finally {
    globalThis.setTimeout = realST;
    globalThis.clearTimeout = realCT;
    globalThis.getComputedStyle = realGCS;
    globalThis.MutationObserver = RealMO;
    pRoot.isConnected = true;
  }
  console.log('pulse ownership, unmount timer clearing and formula-class observer filtering passed');
}

// ---- splitRangeAroundFormulas must not scan every chunk for every range --
{
  const {splitRangeAroundFormulas: splitPerf} = await import('/research/annotator.js');
  const firstText = new Text_('x');
  const bigRoot = el('article', el('p', firstText));
  for (let i = 0; i < 10000; i++) bigRoot.appendChild(el('p', new Text_('chunk')));
  bigRoot.isConnected = true;
  const bigStream = readDocumentText(bigRoot);
  assert.ok(bigStream.chunks.length >= 10001);
  let visits = 0;
  const proxied = new Proxy(bigStream.chunks, {
    get(t, prop, recv) { if (/^\d+$/.test(String(prop))) visits++; return Reflect.get(t, prop, recv); },
  });
  const plainRange = {startContainer: firstText, startOffset: 0, endContainer: firstText, endOffset: 1};
  visits = 0;
  const plainOut = splitPerf(bigRoot, plainRange, {text: bigStream.text, chunks: proxied, byNode: bigStream.byNode});
  assert.deepEqual(plainOut.formulas, []);
  assert.equal(plainOut.ranges[0], plainRange, 'plain-text range passes through untouched');
  assert.ok(visits < 500, `plain-text split visited ${visits} chunks (must be binary-search/windowed, not a full scan)`);
  console.log(`splitRangeAroundFormulas plain-text chunk visits: ${visits} of ${bigStream.chunks.length}`);
}

// ---- CSS: formula highlight priority pulse > active > draft > published,
//      and highlighted KaTeX glyphs forced to the highlight ink ------------
{
  const {readFileSync} = await import('node:fs');
  const {join} = await import('node:path');
  const cssPath = process.env.RESEARCH_STATIC ? join(process.env.RESEARCH_STATIC, 'research.css') : new URL('../../../expnote/research/static/research.css', import.meta.url).pathname;
  const css = readFileSync(cssPath, 'utf8');
  const wrapIdx = kind => css.indexOf(`.math.annotation-formula-${kind} {`);
  const innerIdx = kind => css.indexOf(`.math.annotation-formula-${kind} :is(.katex`);
  for (const [label, idxOf] of [['wrapper', wrapIdx], ['inner', innerIdx]]) {
    const [pub, dr, act, pul] = ['published', 'draft', 'active', 'pulse'].map(idxOf);
    assert.ok(pub >= 0 && dr >= 0 && act >= 0 && pul >= 0, `${label} formula rules present`);
    assert.ok(pub < dr && dr < act && act < pul, `${label} priority order must be published < draft < active < pulse (got ${pub},${dr},${act},${pul})`);
  }
  const inkRule = css.match(/\.math\.annotation-formula-(?:active|draft|published|pulse)[^{]*\.katex[^{]*\{([^}]*)\}/g) || [];
  assert.ok(inkRule.some(rule => /color:\s*(?:#171717|var\(--ann-hl-ink\))\s*!important/.test(rule)), 'highlighted formula glyphs forced to the dark ink (#171717 by default)');
  assert.ok(!inkRule.some(rule => /font-(size|weight)|margin|padding|letter-spacing|line-height/.test(rule)), 'ink rule must not change layout');
  console.log('formula highlight CSS priority and forced ink passed');
}

// ---- reply send: clear only the sent text, keep later edits, toast early --
{
  const {setLang: setLangReply} = await import('/research/i18n-research.js');
  setLangReply('en', {updateUrl: false, persist: false});
  const settleR = async (n = 4) => { for (let i = 0; i < n; i++) await new Promise(r => setTimeout(r, 0)); };
  const rRoot = el('article', el('p', new Text_('reply fixture body')));
  rRoot.isConnected = true;
  const rHost = new Element_('div');
  document.body.append(rHost, rRoot);
  let resolveWrite, rejectWrite, resolveReload;
  const sentBodies = [];
  const toastsR = [];
  const panelR = annotate(rRoot, {doc_id: 'DOC-REPLY', sha256: 'sha-r', annotations: [
    {id: 'ANN-REPLY1', kind: 'comment', status: 'open', version: 3, visibility: 'published', origin: 'ui', body: 'card body', anchor: {exact: 'reply fixture body'}, replies: []},
  ]}, (path, body) => { sentBodies.push(body?.body); return new Promise((res, rej) => { resolveWrite = res; rejectWrite = rej; }); },
    () => new Promise((res) => { resolveReload = res; }), false, rHost, m => toastsR.push(m), {annotations: {...FULL_ANNOTATIONS, batches: false}});
  const cardR = panelR.byClass('annotation-card')[0];
  const taR = cardR.byTag('textarea')[0];
  const btnR = cardR.byTag('button').find(b => /Reply/.test(b.textContent));
  assert.ok(btnR, 'reply send button present');
  // Send, then edit while the POST is in flight: the edit is new unsent
  // text and must survive the successful write; the toast fires as soon
  // as the write lands, before the (still pending) reload settles.
  taR.value = 'words that were sent';
  btnR.dispatch('click');
  await settleR();
  assert.deepEqual(sentBodies, ['words that were sent'], 'reply body sent');
  taR.value = 'edited after send';
  resolveWrite({ok: true});
  await settleR();
  assert.equal(taR.value, 'edited after send', 'text typed after Send is kept after the write succeeds');
  assert.ok(toastsR.includes('Reply sent'), 'success toast fired before the reload settled: ' + toastsR.join(','));
  resolveReload();
  await settleR();
  // Unchanged box: cleared on success.
  taR.value = 'second reply';
  btnR.dispatch('click');
  await settleR();
  resolveWrite({ok: true});
  await settleR();
  assert.equal(taR.value, '', 'unchanged sent text is cleared');
  assert.equal(toastsR.filter(m => m === 'Reply sent').length, 2, 'toast fired once per successful send');
  resolveReload();
  await settleR();
  // Failure: text kept, no success toast.
  taR.value = 'keep me on failure';
  btnR.dispatch('click');
  await settleR();
  rejectWrite(new Error('boom'));
  await settleR();
  assert.equal(taR.value, 'keep me on failure', 'failed send keeps the reply text');
  assert.equal(toastsR.filter(m => m === 'Reply sent').length, 2, 'no success toast on failure');
  console.log('reply send: conditional clear, failure keeps text, early toast passed');
}
// ---- preserved follow-up: version adopted from the write response -------
// While a preserved draft holds the swap (the reload never settles here),
// a second reply and a status change from the SAME card must send the
// version the previous write returned, not the card's original one; the
// status toast fires right after the write, before the held reload.
{
  const {setLang: setLangV} = await import('/research/i18n-research.js');
  setLangV('en', {updateUrl: false, persist: false});
  const settleV = async (n = 5) => { for (let i = 0; i < n; i++) await new Promise(r => setTimeout(r, 0)); };
  const vRoot = el('article', el('p', new Text_('version fixture body')));
  vRoot.isConnected = true;
  const vHost = new Element_('div');
  document.body.append(vHost, vRoot);
  const vCalls = [];
  const vToasts = [];
  const vAnn = {id: 'ANN-V1', kind: 'comment', status: 'open', version: 2, visibility: 'published', origin: 'ui', body: 'card body', anchor: {exact: 'version fixture body'}, replies: []};
  const vPanel = annotate(vRoot, {doc_id: 'DOC-V', sha256: 'sha-v', annotations: [vAnn]},
    (path, body) => { vCalls.push([path, {...body}]); return Promise.resolve({ok: true, data: {annotation: {version: body.expectedVersion + 1}}}); },
    () => new Promise(() => {}), false, vHost, m => vToasts.push(m), {annotations: {...FULL_ANNOTATIONS, batches: false, decide: false}});
  const vCard = vPanel.byClass('annotation-card')[0];
  const vTa = vCard.byTag('textarea')[0];
  const vBtn = vCard.byTag('button').find(b => /Reply/.test(b.textContent));
  assert.ok(vBtn && vTa, 'version fixture reply controls present');
  vTa.value = 'first follow-up';
  vBtn.dispatch('click');
  await settleV();
  assert.equal(vCalls[0][1].expectedVersion, 2, 'first reply sends the card version');
  assert.ok(vToasts.includes('Reply sent'), 'first reply toast fired while the reload is held');
  vTa.value = 'second follow-up';
  vBtn.dispatch('click');
  await settleV();
  assert.equal(vCalls[1][1].expectedVersion, 3, 'second reply from the same card sends the adopted version (no 409)');
  assert.equal(vToasts.filter(m => m === 'Reply sent').length, 2, 'second reply toast fired');
  const vSel = vCard.byClass('annotation-status-select')[0];
  assert.ok(vSel, 'status select present');
  vSel.value = 'settled';
  vSel.dispatch('change');
  await settleV();
  assert.match(vCalls[2][0], /\/status$/, 'third write is the status write');
  assert.equal(vCalls[2][1].expectedVersion, 4, 'status write sends the version adopted from the replies');
  assert.ok(vToasts.some(m => /Status updated to settled/.test(m)), 'status toast fired right after the write, before the held reload: ' + vToasts.join(','));
  // The toast names the status that was written, even if the select moved
  // again before the response arrived.
  vSel.value = 'answered';
  vSel.dispatch('change');
  vSel.value = 'dismissed';
  await settleV();
  assert.equal(vCalls[3][1].status, 'answered', 'the write sent the status chosen at change time');
  assert.ok(vToasts.some(m => /Status updated to answered/.test(m)) && !vToasts.some(m => /Status updated to dismissed/.test(m)), 'toast names the written status: ' + vToasts.join(','));
  console.log('preserved follow-up: adopted version for successive reply + status, early status toast passed');
}

// ---- Overview composer: publish-on-save, so it sends an intent instead of saving a draft ----
{
  const {setLang} = await import('/research/i18n-research.js');
  const sendDom = installDom();
  const math = el('span', new Text_('x rendered')); math.setAttribute('class', 'math'); math.setAttribute('data-display', '0'); math.dataset = {tex:'x', mathIndex:'0', display:'0'};
  const root = el('article', el('p', new Text_('overview body'), math));
  root.isConnected = true;
  const flush = async () => { for (let i = 0; i < 4; i++) await new Promise(r => setTimeout(r, 0)); };
  // `adapter` is an object, or a function of the page write.
  const mount = (adapter) => {
    const writes = [], toasts = [];
    const write = async (...a) => { writes.push(a); };
    const panel = annotate(root, {sha256:'sha-1', annotations:[]}, write, async () => {}, false,
      new Element_('div'), m => toasts.push(m), typeof adapter === 'function' ? adapter(write) : adapter);
    root.dispatch('dblclick', {target:math});
    return {writes, toasts, panel, composer:sendDom.body.byClass('annotation-composer').at(-1)};
  };
  const overview = write => overviewAdapter(write);
  const labels = box => box.byTag('button').filter(b => !b.hidden).map(b => b.textContent);

  setLang('en');
  const first = mount(overview);
  assert.equal(first.composer.hidden, false, 'composer open');
  assert.doesNotMatch(first.composer.textContent, /null|draft/i);
  assert.deepEqual(labels(first.composer), ['Ask now', 'Save note', 'Cancel']);
  assert.match(first.composer.textContent, /Enter for a new line · send with Ask now or Save note · Esc cancels/);
  assert.match(first.panel.textContent, /Ask now.*save a note/);
  assert.doesNotMatch(first.panel.textContent, /draft|Document annotations complete/i);
  const input = first.composer.byTag('textarea')[0];
  const press = label => first.composer.byTag('button').find(b => b.textContent === label).dispatch('click');
  press('Ask now'); await flush();
  assert.equal(first.writes.length, 0, 'an empty body sends nothing');
  input.value = 'why this value?';
  // Enter is a newline, never a send: neither prevented nor written.
  let prevented = false;
  input.dispatch('keydown', {key:'Enter', preventDefault(){ prevented = true; }});
  input.dispatch('keydown', {key:'Enter', metaKey:true, preventDefault(){ prevented = true; }});
  await flush();
  assert.equal(prevented, false);
  assert.equal(first.writes.length, 0);
  press('Ask now'); press('Ask now'); await flush();
  assert.equal(first.writes.length, 1, 'one send per click burst');
  assert.equal(first.writes[0][0], 'annotations');
  assert.equal(first.writes[0][2], 'POST');
  assert.deepEqual([first.writes[0][1].intent, first.writes[0][1].body, first.writes[0][1].expectedSha256], ['question', 'why this value?', 'sha-1']);
  assert.equal(first.composer.hidden, true, 'composer closes after sending');
  assert.match(first.toasts.join(' '), /Asked/);

  root.dispatch('dblclick', {target:math});
  input.value = 'use seconds';
  first.composer.byClass('annotation-note-type-select')[0].value = 'revision';
  press('Save note'); await flush();
  assert.deepEqual([first.writes[1][1].intent, first.writes[1][1].body], ['revision', 'use seconds']);
  assert.match(first.toasts.join(' '), /Note saved/);
  root.dispatch('dblclick', {target:math});
  input.dispatch('keydown', {key:'Escape', preventDefault(){}});
  assert.equal(first.composer.hidden, true, 'Esc still cancels');

  setLang('zh');
  const zh = mount(overview);
  assert.deepEqual(labels(zh.composer), ['立即提问', '保存笔记', '取消']);
  assert.doesNotMatch(zh.composer.textContent + zh.panel.textContent, /草稿|文档批注完成|null/);

  // The methodology composer saves at once; "Review complete" hands over.
  setLang('en');
  const draft = mount({createPath:'docs/DOC-1/annotations'});
  assert.deepEqual(labels(draft.composer), ['Save', 'Cancel']);
  assert.match(draft.composer.textContent, /Add an annotation/);
  assert.match(draft.composer.textContent, /Enter saves \(agents can see it\)/);
  assert.match(draft.panel.textContent, /Review complete/);
  setLang('mixed');
  console.log('overview composer: intent buttons, no draft wording, no null text passed');
}

// ---- Overview cards: no draft filter where nothing is ever a draft --------------------
{
  const {setLang} = await import('/research/i18n-research.js');
  setLang('en'); installDom();
  const root = el('article', el('p', new Text_('overview body'))); root.isConnected = true;
  const ann = {id:'ANN-1', kind:'comment', status:'open', visibility:'published', version:1, ask:true, intent:'question', body:'q', anchor:{exact:'overview'}, replies:[]};
  const panel = annotate(root, {sha256:'s', annotations:[ann]}, async () => {}, async () => {}, false, new Element_('div'), null,
    overviewAdapter(async () => {}));
  assert.equal(panel.byClass('annotation-filters')[0].byTag('button').length, 3);
  assert.doesNotMatch(panel.textContent, /draft|null/i);
  setLang('mixed');
  console.log('overview panel: no draft filter passed');
}
