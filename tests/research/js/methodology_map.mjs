// The generated methodology map page (MAP_PAYLOAD from the endpoint): nodes link to their
// record, findings fold into counts until shown, sources are leaves only when asked,
// orphans are listed, the archive area only on an adopted project, and no inline style is used.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const {installDom,walk}=await import('./dom_shim.mjs');
installDom();
const {mapPage,layoutBands,foldFindings,routeEdges,roundedPath,mapSvg,wrapStatement}=await import('/research/methodology-map.js');
const {payloads,ids}=JSON.parse(readFileSync(process.env.MAP_PAYLOAD,'utf8'));
const settle=()=>new Promise((r)=>setTimeout(r,0));
const requests=[];
const api=async(path,params={})=>{
  requests.push([path,params]);
  return params.with_sources==='true'?payloads.sources:params.include_all==='true'?payloads.all:payloads.default;
};
const page=await mapPage({project:'mockid',params:new URLSearchParams(),api});
const root=page.node;
const data=payloads.default.data;

// Every node is a link to its record view; findings are folded by default.
const links=()=>root.byClass('gmap-node');
const nonFinding=data.nodes.filter(n=>n.kind!=='finding');
assert.deepEqual(links().map(a=>a.getAttribute('data-id')).sort(),nonFinding.map(n=>n.id).sort());
for(const a of links())assert.equal(a.getAttribute('href'),`#/p/mockid/m/${a.getAttribute('data-id')}`);
assert.match(root.byClass('gmap-nodes')[0].textContent,/1 findings folded/);
assert.equal(root.byClass('gmap-edge').length,data.edges.filter(e=>e.src!==ids.fnd).length);

// Showing findings draws them and their edge.
const option=(name)=>root.query(e=>e.tagName==='INPUT'&&e.getAttribute('data-option')===name)[0];
option('findings').checked=true;option('findings').dispatch('change');
await settle();
assert.equal(links().length,data.nodes.length);
assert.equal(root.byClass('gmap-edge').length,data.edges.length);
assert.ok(links().some(a=>a.getAttribute('href')===`#/p/mockid/m/${ids.fnd}`));

// Sources are leaves of their record, drawn only on request (a second fetch).
assert.equal(root.byClass('gmap-leaf').length,0);
option('sources').checked=true;option('sources').dispatch('change');
await settle();
assert.ok(requests.some(([,p])=>p.with_sources==='true'));
assert.ok(root.byClass('gmap-leaf').length>=3);
assert.equal(links().length,data.nodes.length);

// Orphans are listed beside the map. The project is not adopted: no archive area.
const orphans=root.byClass('gmap-orphans')[0];
assert.deepEqual(orphans.byTag('li').map(li=>li.getAttribute('data-orphan')).sort(),[...data.orphans].sort());
assert.equal(data.adopted,false);
assert.equal(root.byClass('gmap-archive').length,0);
assert.doesNotMatch(root.textContent,/Read only/);
// On an adopted project the archive area is shown, read only (no form, no button).
const adoptedApi=async()=>({...payloads.default,data:{...data,adopted:true}});
const adopted=(await mapPage({project:'mockid',params:new URLSearchParams(),api:adoptedApi})).node;
assert.equal(adopted.byClass('gmap-archive').length,1);
assert.match(adopted.byClass('gmap-archive')[0].textContent,/Read only/);
for(const r of [root,adopted]){
  assert.equal(r.byTag('form').length,0);
  assert.equal(r.byTag('button').length,0);
}

// Layout is deterministic, wraps four to a row and never overlaps.
const many=Array.from({length:12},(_,i)=>({id:`DSN-${i}`,kind:'decision',title:'t',state:'open'}));
const placed=layoutBands(many).nodes;
assert.deepEqual(layoutBands(many),layoutBands(many));
for(let i=0;i<placed.length;i++)for(let j=i+1;j<placed.length;j++){
  const a=placed[i],b=placed[j];
  assert.ok(a.x+a.width<=b.x||b.x+b.width<=a.x||a.y+a.height<=b.y||b.y+b.height<=a.y,`${i} ${j} overlap`);
}
assert.equal(foldFindings({nodes:[{id:'a',kind:'decision'},{id:'f',kind:'finding'}],edges:[{src:'f',dst:'a'}]}).nodes[0].folded,1);

// ---- P14: the fold counts findings, not edges; P13: an orphan finding is always drawn.
const fold=foldFindings({nodes:[{id:'a',kind:'decision'},{id:'b',kind:'decision'},{id:'f',kind:'finding'},{id:'g',kind:'finding'},{id:'o',kind:'finding'},{id:'p',kind:'finding'},{id:'q',kind:'finding'}],
  edges:[{src:'f',dst:'a'},{src:'a',dst:'f'},{src:'f',dst:'b'},{src:'g',dst:'a'},{src:'p',dst:'q'}]});
assert.equal(fold.nodes.find(n=>n.id==='a').folded,2,'two findings, three edges');
assert.equal(fold.nodes.find(n=>n.id==='b').folded,1);
assert.deepEqual([...fold.hidden].sort(),['f','g'],'orphan o and the finding pair p-q stay drawn');
const foldedLayout=layoutBands(fold.nodes,{hidden:new Set(fold.hidden)});
assert.deepEqual(foldedLayout.nodes.filter(n=>n.kind==='finding').map(n=>n.id).sort(),['o','p','q']);
// On the page: the orphan finding of the payload is drawn although findings are folded.
const orphanFinding=payloads.default.data.nodes.find(n=>n.kind==='finding'&&payloads.default.data.orphans.includes(n.id));
if(orphanFinding)assert.ok(links().some(a=>a.getAttribute('data-id')===orphanFinding.id));

// ---- P10: inside a band the nodes of one group sit together, under a label.
const grouped=[...['b','a','b','a','b'].map((g,i)=>({id:`QST-${i}`,kind:'question',title:'t',state:'open',group:g})),{id:'QST-9',kind:'question',title:'t',state:'open',group:null}];
const gl=layoutBands(grouped);
const rowsOf=(g)=>[...new Set(gl.nodes.filter(n=>n.group===g).map(n=>n.y))];
assert.equal(rowsOf('a').length,1);
assert.ok(rowsOf('a')[0]<rowsOf('b')[0]&&rowsOf('b')[0]<rowsOf(null)[0],'groups in name order, the ungrouped last');
assert.deepEqual(gl.bands[0].groups.map(g=>g.name),['a','b','']);
for(const [g,rows] of [['a',rowsOf('a')],['b',rowsOf('b')]])for(const y of rows)for(const o of gl.nodes.filter(n=>n.group!==g))assert.notEqual(o.y,y,'a row holds one group');
const solo=layoutBands([{id:'QST-1',kind:'question',title:'t',state:'open',group:null}]);
assert.equal((solo.bands[0].groups||[]).length,0,'no label for a band of ungrouped nodes only');

// ---- P9: edges run in the gaps between rows and columns, never behind a node.
const kinds=['ruling','decision','question','risk','plan','finding'];
const bigNodes=[];
for(const k of kinds)for(let j=0;j<(k==='decision'?12:k==='finding'?8:5);j++)bigNodes.push({id:`${k.toUpperCase()}-${j}`,kind:k,title:'Invented title',state:'open',group:j%2?'x':'y'});
const bigEdges=[];
let seed=11;const rnd=()=>(seed=(seed*1103515245+12345)&0x7fffffff)/0x7fffffff;
while(bigEdges.length<34){const a=bigNodes[Math.floor(rnd()*bigNodes.length)],b=bigNodes[Math.floor(rnd()*bigNodes.length)];if(a!==b)bigEdges.push({id:bigEdges.length,src:a.id,dst:b.id,rel:'depends-on',label:'depends-on'});}
assert.ok(bigNodes.length>=40&&bigEdges.length>=30);
for(const withSources of [false,true]){
  const big=layoutBands(bigNodes.map(n=>({...n,sources:withSources?[{ref:1,kind:'markdown',title:'t'},{ref:2,kind:'markdown',title:'t'}]:[]})),{sources:withSources});
  const routes=routeEdges(big,bigEdges);
  assert.equal(routes.length,bigEdges.length);
  for(const {edge,points} of routes){
    for(let i=1;i<points.length;i++){
      const [x1,y1]=points[i-1],[x2,y2]=points[i];
      assert.ok(x1===x2||y1===y2,`edge ${edge.id} is orthogonal`);
      const [x0,x3]=[Math.min(x1,x2),Math.max(x1,x2)],[y0,y3]=[Math.min(y1,y2),Math.max(y1,y2)];
      for(const n of big.nodes)assert.ok(!(x3>n.x&&x0<n.x+n.width&&y3>n.y&&y0<n.y+n.height),`edge ${edge.id} runs behind ${n.id}`);
    }
    assert.ok(points[0][0]>=big.nodes.find(n=>n.id===edge.src).x&&points[0][0]<=big.nodes.find(n=>n.id===edge.src).x+264,'starts on its source');
    assert.ok(points.every(([x,y])=>x>=0&&x<=big.width&&y>=0&&y<=big.height),'inside the canvas');
  }
}
assert.match(roundedPath([[0,0],[0,40],[60,40],[60,80]]),/^M0 0 L0 33 Q0 40 7 40 L53 40 Q60 40 60 47 L60 80$/);
// The drawing: edges are above the nodes, every edge has an arrow, a hovered node strengthens its
// edges and fades the rest, and its details name the group, the source count and where it was raised.
const bigData={nodes:bigNodes.map((n,i)=>({...n,sourceCount:i%3,raisedIn:i%2?['toy','DOC-0001']:[]})),edges:bigEdges,orphans:[]};
let focused=null;
const svg=mapSvg('mockid',bigData,{onFocus:(n)=>{focused=n;}});
assert.equal(svg.byClass('gmap-edge').length,bigEdges.length);
assert.deepEqual(svg.children.filter(c=>c.tagName==='G').map(g=>g.getAttribute('class')),['gmap-nodes','gmap-edges'],'edges are drawn after the nodes');
assert.ok(svg.byClass('gmap-edge').every(p=>p.getAttribute('marker-end')==='url(#gmap-arrow)'&&/^M/.test(p.getAttribute('d'))));
const hub=bigEdges[0].src;
const hubLink=svg.byClass('gmap-node').find(a=>a.getAttribute('data-id')===hub);
hubLink.dispatch('mouseenter');
const hot=svg.byClass('is-hot');
assert.ok(hot.length>=1&&hot.every(p=>p.getAttribute('data-src')===hub||p.getAttribute('data-dst')===hub));
assert.equal(hot.length,bigEdges.filter(e=>e.src===hub||e.dst===hub).length);
assert.match(svg.getAttribute('class'),/has-focus/);
const near=new Set([hub,...bigEdges.filter(e=>e.src===hub||e.dst===hub).flatMap(e=>[e.src,e.dst])]);
assert.deepEqual(svg.byClass('is-neighbor').map(a=>a.getAttribute('data-id')).sort(),[...near].sort());
assert.equal(focused.id,hub);
hubLink.dispatch('mouseleave');
assert.equal(svg.byClass('is-hot').length,0);
assert.doesNotMatch(svg.getAttribute('class'),/has-focus/);
assert.equal(focused,null);
// The page's detail panel (P11): group, source count, `raised-in` targets as links; no edge for them.
const detailApi=async()=>({ok:true,data:{nodes:[{id:'QST-1',kind:'question',title:'Invented?',state:'open',group:'toy',sourceCount:2,raisedIn:['toy','DOC-0001']},{id:'DSN-1',kind:'decision',title:'Invented',state:'open',group:'toy',sourceCount:0,raisedIn:[]}],edges:[{id:1,src:'DSN-1',dst:'QST-1',rel:'depends-on',label:'depends-on'}],orphans:[],adopted:false,archive:null}});
const detailPage=(await mapPage({project:'mockid',params:new URLSearchParams(),api:detailApi})).node;
assert.match(detailPage.byClass('gmap-detail')[0].textContent,/Hover or focus a node/);
detailPage.byClass('gmap-node').find(a=>a.getAttribute('data-id')==='QST-1').dispatch('mouseenter');
const detailText=detailPage.byClass('gmap-detail')[0];
assert.match(detailText.textContent,/QST-1/);
assert.match(detailText.textContent,/Topic: toy/);
assert.match(detailText.textContent,/来源 2 条/);
assert.deepEqual(detailText.query(e=>e.getAttribute&&e.getAttribute('data-detail')==='raised')[0].byTag('a').map(a=>a.getAttribute('href')),['#/p/mockid/m/toy','#/p/mockid/m/DOC-0001']);
assert.equal(detailPage.byClass('gmap-edge').length,1);
assert.equal(wrapStatement('a b c',24,3).length,1);
walk(root,n=>{if(n.nodeType===1)assert.equal(n.getAttribute('style'),null);});

// ---- i18n: localized map labels, plural fold counts, live switching keeps controls
const i18n = await import('/research/i18n-research.js');
assert.equal(i18n.getLang(), 'mixed');
const freshMap = async () => (await mapPage({project: 'mockid', params: new URLSearchParams(), api})).node;
let mapNode = await freshMap();
i18n.setLang('en');
mapNode = await freshMap();
assert.deepEqual(mapNode.byClass('gmap-band').map((t) => t.textContent).slice(0, 2), ['Rulings', 'Decisions']);
assert.match(mapNode.byClass('gmap-nodes')[0].textContent, /1 finding folded/);
assert.equal(mapNode.byClass('gmap-controls')[0].textContent.includes('Show findings'), true);
assert.match(mapNode.byClass('gmap-detail')[0].textContent, /Hover or focus a node/);
assert.equal(mapNode.getAttribute('aria-label'), null);
assert.equal(mapNode.byClass('gmap-svg')[0].getAttribute('aria-label'), 'Methodology mind map');
i18n.setLang('zh');
mapNode = await freshMap();
assert.deepEqual(mapNode.byClass('gmap-band').map((t) => t.textContent).slice(0, 2), ['裁定', '决策']);
assert.match(mapNode.byClass('gmap-nodes')[0].textContent, /已折叠 1 条发现/);
assert.match(mapNode.byClass('gmap-detail')[0].textContent, /悬停或聚焦节点/);
assert.equal(mapNode.byClass('gmap-svg')[0].getAttribute('aria-label'), '方法论导图');
// Plural handling: en distinguishes 1 finding / 3 findings, mixed keeps the legacy form.
const foldSvg = (count) => mapSvg('mockid', {nodes: [{id: 'DSN-1', kind: 'decision', title: 'T', state: 'open', folded: count}], edges: [], orphans: []});
i18n.setLang('en');
assert.equal(foldSvg(1).byClass('gmap-fold')[0].textContent, '1 finding folded');
assert.equal(foldSvg(3).byClass('gmap-fold')[0].textContent, '3 findings folded');
i18n.setLang('mixed');
assert.equal(foldSvg(1).byClass('gmap-fold')[0].textContent, '1 findings folded', 'mixed keeps the legacy plural');
i18n.setLang('zh');
assert.equal(foldSvg(3).byClass('gmap-fold')[0].textContent, '已折叠 3 条发现');
// Node detail in zh: localized group and source-count labels over the raw group name.
const zhDetail = await mapPage({project: 'mockid', params: new URLSearchParams(), api: detailApi});
document.body.appendChild(zhDetail.node);
zhDetail.node.byClass('gmap-node').find((a) => a.getAttribute('data-id') === 'QST-1').dispatch('mouseenter');
assert.match(zhDetail.node.byClass('gmap-detail')[0].textContent, /主题：toy/);
assert.match(zhDetail.node.byClass('gmap-detail')[0].textContent, /2 条来源/);
// Live switching in place: the findings checkbox state and hover detail survive.
const findingsToggle = zhDetail.node.query((e) => e.tagName === 'INPUT' && e.getAttribute('data-option') === 'findings')[0];
findingsToggle.checked = true;
i18n.setLang('en');
assert.equal(findingsToggle.checked, true, 'checkbox state survives zh -> en');
assert.equal(zhDetail.node.byClass('gmap-band')[0].textContent, 'Decisions', 'band label updates in place');
assert.match(zhDetail.node.byClass('gmap-detail')[0].textContent, /Topic: toy/, 'open detail relabels in place');
i18n.setLang('mixed');
assert.equal(zhDetail.node.byClass('gmap-band')[0].textContent, 'Decisions');
zhDetail.node.remove();
// Archive summaries balance their parentheses in every mode: en/mixed close
// with ")" (mixed falls back to en), zh with "）". The payload's own archive
// may be empty, so drive the panel with a synthetic adopted archive.
const archiveApi = async () => ({...payloads.default, data: {...data, adopted: true, archive: {
  topics: [{topic: 'toy', title: 'Toy', nodes: [{id: 'DSN-1', kind: 'decision', state: 'open', statement: 'x'}], edges: [{src: 'DSN-1', rel: 'depends-on', dst: 'DSN-1'}]}],
  roadmap: {subjects: [{id: 's1', title: 'S1'}], nodes: [{id: 'DSN-1', subject: 's1', kind: 'decision', state: 'open', date: '', statement: 'x', deps: []}]},
}}});
for (const [lang, close] of [['en', ')'], ['mixed', ')'], ['zh', '）']]) {
  i18n.setLang(lang);
  const arch = (await mapPage({project:'mockid',params:new URLSearchParams(),api:archiveApi})).node;
  const summaries = [...arch.byClass('gmap-archive-topic'), ...arch.byClass('gmap-archive-roadmap')]
    .flatMap((d) => d.byTag('summary').map((s) => s.textContent));
  assert.ok(summaries.length, `${lang}: archive summaries present`);
  assert.ok(summaries.every((s) => s.endsWith(close)), `${lang}: archive summaries end with ${close}: ${summaries.join(' | ')}`);
}
i18n.setLang('mixed');
console.log('map page ok');
