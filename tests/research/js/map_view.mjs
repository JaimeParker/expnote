import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {installDom,walk} from './dom_shim.mjs';
import {renderMapView,layoutMap,renderMapDiff} from '/research/map-view.js';
installDom();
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
