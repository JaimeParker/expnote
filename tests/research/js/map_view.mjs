import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {installDom,walk} from './dom_shim.mjs';
import {renderMapView,layoutMap,renderMapDiff} from '/research/map-view.js';
const dom=installDom();
const statuses=['open','unconfirmed','supported','ruled','rejected','parked','superseded'];
const nodes=Array.from({length:30},(_,i)=>({node_id:`N${i+1}`,kind:'claim',statement:`Statement ${i+1}`,status:statuses[i%7],main_line:i<20?1:0,parent_node:i>=20?'N1':null,evidence:[{seq:1,section:'Proof'}],statusReason:i===0?'D-002':null}));
const edges=nodes.slice(1).map((n,i)=>({src:nodes[i].node_id,dst:n.node_id,rel:'supports'}));
edges.push({src:'N30',dst:'N1',rel:'depends-on'});
const changes=[{op:'add',target:'N1',round_no:1,after:nodes[0]},{op:'rule',target:'N1',round_no:2}];
const writes=[];
const view=renderMapView({project:'test',topicId:'topic',mapData:{nodes,edges,changes,mermaid:'graph LR'},docs:[{seq:1,doc_id:'doc'}],write:async(...args)=>writes.push(args)});
const folded=nodes.filter(n=>['rejected','parked','superseded'].includes(n.status)).length;
assert.match(view.byClass('map-collapsed')[0].textContent,new RegExp(`^${folded} `));
assert.equal(view.byTag('rect').length,nodes.filter(n=>n.main_line&&!['rejected','parked','superseded'].includes(n.status)).length);
view.byTag('button').find(n=>n.textContent==='Show all').dispatch('click');
const boxes=view.byTag('rect').map(n=>Object.fromEntries(['x','y','width','height'].map(k=>[k,Number(n.getAttribute(k))])));
assert.equal(boxes.length,30);
for(let i=0;i<boxes.length;i++)for(let j=i+1;j<boxes.length;j++){
 const a=boxes[i],b=boxes[j];assert.ok(a.x+a.width<=b.x||b.x+b.width<=a.x||a.y+a.height<=b.y||b.y+b.height<=a.y,`${i}, ${j} overlap`);
}
assert.deepEqual(layoutMap(nodes,edges),layoutMap(nodes,edges));
view.byClass('map-node')[0].dispatch('click');
const detail=view.byClass('map-detail')[0];
assert.match(detail.textContent,/Statement 1/);assert.match(detail.textContent,/open/);assert.match(detail.textContent,/Decision #2/);
assert.ok(detail.byTag('a').some(a=>a.getAttribute('href')==='#/p/test/discuss-doc/doc?section=Proof'));
assert.equal(detail.byTag('form').length,2);
assert.match(detail.textContent,/Round 1: add/);
for(const input of detail.byTag('textarea'))input.value='User text';
for(const input of detail.byTag('input'))input.value='Title';
for(const form of detail.byTag('form'))form.dispatch('submit');
await new Promise(resolve=>setTimeout(resolve,0));
assert.equal(writes[0][0],'topics/topic/map/N1/comment');assert.equal(writes[1][0],'topics/topic/map/N1/rule');assert.equal(writes[1][1].effect,'ruled');
walk(view,n=>{if(n.nodeType===1)assert.equal(n.getAttribute('style'),null);});

// Viewport fitting, resize preservation, pointer capture, and expanded wheel zoom.
const viewportState={};
const viewportView=renderMapView({
  project:'test',
  topicId:'viewport',
  mapData:{nodes:nodes.slice(0,2).map((n,i)=>({...n,node_id:`V${i+1}`,status:'open',main_line:1,parent_node:null})),edges:[{src:'V1',dst:'V2',rel:'supports'}]},
  state:viewportState,
});
const viewportCanvas=viewportView.byClass('map-canvas')[0];
const viewportSvg=viewportView.byTag('svg')[0];
const readBox=()=>viewportSvg.getAttribute('viewBox').split(/\s+/).map(Number);
const ratio=box=>box[2]/box[3];
viewportCanvas.clientWidth=1000;
viewportCanvas.clientHeight=500;
const viewObserver=dom.resizeObservers.find(item=>item.targets.has(viewportCanvas));
assert.ok(viewObserver);
dom.resize(viewportCanvas);
let fitBox=readBox();
assert.ok(Math.abs(ratio(fitBox)-2)<0.01);
const initialFit=fitBox.join(' ');
viewportView.byTag('button').find(button=>button.getAttribute('aria-label')==='Zoom in').dispatch('click');
let zoomed=readBox();
assert.notEqual(zoomed.join(' '),initialFit);
assert.ok(Math.abs(ratio(zoomed)-2)<0.01);
viewportView.byTag('button').find(button=>button.textContent==='Fit').dispatch('click');
assert.equal(readBox().join(' '),initialFit);
let embeddedWheelPrevented=false;
viewportSvg.dispatch('wheel',{deltaY:-10,preventDefault(){embeddedWheelPrevented=true;}});
assert.equal(embeddedWheelPrevented,false);
assert.equal(readBox().join(' '),initialFit);

fitBox=readBox();
viewportSvg.dispatch('pointerdown',{target:viewportSvg,pointerId:7,clientX:100,clientY:100});
viewportSvg.dispatch('pointermove',{pointerId:7,clientX:120,clientY:120});
viewportSvg.dispatch('pointerup',{pointerId:7});
let panned=readBox();
assert.ok(!(viewportCanvas.getAttribute('class')||'').includes('is-panning'));
assert.ok(panned[0]<fitBox[0]);
assert.ok(panned[1]<fitBox[1]);
assert.ok(Math.abs((panned[0]-fitBox[0])-(panned[1]-fitBox[1]))<0.1);
viewportSvg.dispatch('pointerdown',{target:viewportSvg,pointerId:8,clientX:120,clientY:120});
viewportSvg.dispatch('pointerleave',{pointerId:8});
assert.ok((viewportCanvas.getAttribute('class')||'').includes('is-panning'));
viewportSvg.releasePointerCapture(8);
viewportSvg.dispatch('lostpointercapture',{pointerId:8});
assert.ok(!(viewportCanvas.getAttribute('class')||'').includes('is-panning'));
viewportSvg.dispatch('pointerdown',{target:viewportSvg,pointerId:9,clientX:120,clientY:120});
viewportSvg.dispatch('pointercancel',{pointerId:9});
assert.ok(!(viewportCanvas.getAttribute('class')||'').includes('is-panning'));
const setPointerCapture=viewportSvg.setPointerCapture;
viewportSvg.setPointerCapture=undefined;
viewportSvg.dispatch('pointerdown',{target:viewportSvg,pointerId:10,clientX:120,clientY:120});
viewportSvg.dispatch('pointerleave',{pointerId:10});
assert.ok(!(viewportCanvas.getAttribute('class')||'').includes('is-panning'));
viewportSvg.setPointerCapture=setPointerCapture;
const oldCenter=[panned[0]+panned[2]/2,panned[1]+panned[3]/2];
const oldZoom=fitBox[2]/panned[2];
viewportCanvas.clientWidth=800;
viewportCanvas.clientHeight=800;
dom.resize(viewportCanvas);
const resized=readBox();
assert.ok(Math.abs((resized[0]+resized[2]/2)-oldCenter[0])<0.1);
assert.ok(Math.abs((resized[1]+resized[3]/2)-oldCenter[1])<0.1);
assert.ok(Math.abs((720/resized[2])-oldZoom)<0.01);
assert.ok(Math.abs(ratio(resized)-1)<0.01);

viewportView.byTag('button').find(button=>button.textContent==='Fit').dispatch('click');
viewportCanvas.clientWidth=1000;
viewportCanvas.clientHeight=500;
dom.resize(viewportCanvas);
assert.equal(viewportView.byClass('map-zoom-label')[0].textContent,'100%');
const fullscreenButton=viewportView.byClass('map-fullscreen-btn')[0];
fullscreenButton.dispatch('click');
assert.ok((viewportView.getAttribute('class')||'').includes('is-fullscreen'));
assert.equal(fullscreenButton.getAttribute('aria-pressed'),'true');
assert.equal(viewportState.fullscreen,true);
let wheelPrevented=false;
const beforeWheel=readBox();
viewportSvg.dispatch('wheel',{deltaY:-10,clientX:500,clientY:250,preventDefault(){wheelPrevented=true;}});
assert.ok(wheelPrevented);
assert.notEqual(readBox().join(' '),beforeWheel.join(' '));
fullscreenButton.dispatch('click');
assert.equal(fullscreenButton.getAttribute('aria-pressed'),'false');
assert.equal(viewportState.fullscreen,false);
walk(viewportView,n=>{if(n.nodeType===1)assert.equal(n.getAttribute('style'),null);});
assert.doesNotMatch(await readFile(`${process.env.RESEARCH_STATIC}/map-view.js`,'utf8'),/innerHTML/);
assert.match(renderMapDiff(changes).textContent,/\+1 nodes, \+0 edges, 1 status changes/);
console.log('30-node map layout, CSP, detail and forms passed');

// Folding and filtering remain independent from the mode switch.
view.byTag('button').find(n=>n.textContent==='Main line').dispatch('click');
view.byClass('map-collapsed')[0].dispatch('click');
assert.equal(view.byTag('rect').length,20);
view.byClass('map-node')[0].dispatch('click');
view.byTag('button').find(n=>n.textContent==='Expand children').dispatch('click');
assert.equal(view.byTag('rect').length,30);
view.byClass('map-filter')[0].dispatch('click');
assert.equal(view.byTag('rect').length,30-nodes.filter(n=>n.status==='open').length);
walk(view,n=>{if(n.nodeType===1)assert.equal(n.getAttribute('style'),null);});

// Step 2: pure-SVG viewBox zoom/fit, neighborhood focus classes, and inline +N child badge.
const svg=view.byTag('svg')[0];
const initialVb=svg.getAttribute('viewBox');
view.byTag('button').find(n=>n.getAttribute('aria-label')==='Zoom in').dispatch('click');
assert.notEqual(svg.getAttribute('viewBox'),initialVb);
view.byTag('button').find(n=>n.textContent==='Fit').dispatch('click');
assert.equal(svg.getAttribute('viewBox'),initialVb);
const firstNode=view.byClass('map-node')[0];
firstNode.dispatch('pointerenter');
assert.ok((svg.getAttribute('class')||'').includes('has-focus'));
assert.ok((firstNode.getAttribute('class')||'').includes('is-neighbor'));
firstNode.dispatch('pointerleave');
view.byClass('map-filter')[0].dispatch('click');
const badges=view.byClass('map-child-badge');
assert.ok(badges.length>=1);
walk(view,n=>{if(n.nodeType===1)assert.equal(n.getAttribute('style'),null);});

// Isolates form a deterministic, naturally sorted grid below connected nodes.
const isolated = Array.from({length:12}, (_, i) => ({node_id:`N${i + 1}`}));
const grid = layoutMap([...isolated].reverse(), [
  {src:'N1', dst:'N1'}, {src:'N2', dst:'N3', removed_round:1}, {src:'outside', dst:'N4'},
]);
assert.deepEqual(grid.map(n => n.node_id), isolated.map(n => n.node_id));
assert.deepEqual(grid, layoutMap(isolated, []));
assert.equal(new Set(grid.map(n => n.x)).size, 3);
assert.equal(new Set(grid.map(n => n.y)).size, 4);
const mixed = layoutMap([...isolated].reverse(), [{src:'N1', dst:'N2'}]);
const connectedBottom = Math.max(...mixed.slice(0, 2).map(n => n.y + n.height));
assert.ok(mixed.slice(2).every(n => n.y >= connectedBottom + 48));
for (const boxes of [grid, mixed]) for (const [i, a] of boxes.entries()) for (const b of boxes.slice(i + 1)) {
  assert.ok(a.x + a.width <= b.x || b.x + b.width <= a.x || a.y + a.height <= b.y || b.y + b.height <= a.y);
}
const diagnosticState = {enabled:new Set(['open'])};
const diagnosticView = renderMapView({project:'test', topicId:'topic', state:diagnosticState, mapData:{
  nodes:[
    {node_id:'N1', kind:'claim', statement:'Root', status:'open', main_line:1},
    {node_id:'N2', kind:'claim', statement:'Missing', status:'supported', main_line:1, parent_node:'N1', missing_upstream:'Proof $x$', missing_downstream:'Next', needs_next:'Verify'},
    {node_id:'N3', kind:'claim', statement:'Terminal', status:'parked', main_line:0},
  ],
  edges:[{src:'N2', dst:'N3', rel:'supports'}, {src:'N9', dst:'N2', rel:'answers'}, {src:'N1', dst:'N2', rel:'raises', removed_round:2}],
  diagnostics:{
    warnings:[{code:'MAP_UNLINKED_NODES', message:'Unlinked nodes', nodeIds:['N1', 'N9']}],
    reminders:[{code:'MAP_PENDING_LINKS', message:'Pending links', nodeIds:['N2']}],
    nodeFlags:{N1:{unlinked:true}, N2:{pending:true, missingUpstream:true, missingDownstream:true}, N3:{activeMainLine:false}},
  },
}});
assert.equal(diagnosticView.byClass('map-warning-bar').length, 1);
assert.equal(diagnosticView.byClass('map-pending-note').length, 1);
assert.equal(diagnosticView.byClass('map-link-badge')[0].textContent, '未连接');
diagnosticView.byClass('map-pending-note')[0].byTag('button')[0].dispatch('click');
assert.equal(diagnosticState.selectedId, 'N2');
assert.equal(diagnosticState.enabled.has('supported'), true);
assert.ok(diagnosticView.byClass('map-node').some(n => n.getAttribute('data-node-id') === 'N2'));
assert.ok(diagnosticView.byClass('map-link-badge').some(n => n.textContent === '缺前后置'));
const inspector = diagnosticView.byClass('map-detail')[0];
for (const text of ['Connections','Incoming','Outgoing','answers','supports','non-main-line or terminal/folded','Missing upstream','Proof','Missing downstream','Needs next','Verify']) assert.ok(inspector.textContent.includes(text), text);
assert.ok(!inspector.textContent.includes('raises'));
inspector.byClass('map-node-chip').find(n => n.textContent === 'N3').dispatch('click');
assert.equal(diagnosticState.selectedId, 'N3');
assert.ok(diagnosticView.byClass('map-node').some(n => n.getAttribute('data-node-id') === 'N3'));
diagnosticView.byClass('map-warning-bar')[0].byTag('button').find(n => n.textContent === 'N9').dispatch('click');
assert.match(inspector.textContent, /N9.*round filter/);
assert.equal(diagnosticState.selectedId, null);
diagnosticView.byClass('map-warning-bar')[0].byTag('button')[0].dispatch('click');
assert.match(inspector.textContent, /未连接/);
walk(diagnosticView, n => { if (n.nodeType === 1) assert.equal(n.getAttribute('style'), null); });
assert.equal(diagnosticView.byTag('rect').length, diagnosticView.byClass('map-node').length);
