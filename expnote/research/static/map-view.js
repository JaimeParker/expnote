import {h,s,clear,chip} from '/research/ui.js';

export const NODE_W=250, NODE_H=100, COL_GAP=130, ROW_GAP=48;
const states=['open','unconfirmed','supported','ruled','rejected','parked','superseded'];
const folded=new Set(['rejected','parked','superseded']);
const enc=encodeURIComponent;

// Kahn traversal; when a cycle stalls traversal, break it at the first input node.
export function layoutMap(nodes, edges) {
  const pending=new Set(nodes.map(n=>n.node_id)), layers=new Map();
  const active=edges.filter(e=>e.removed_round==null);
  while(pending.size){
    const id=[...pending].find(id=>!active.some(e=>e.dst===id&&pending.has(e.src)))||pending.values().next().value;
    const parents=active.filter(e=>e.dst===id&&layers.has(e.src)).map(e=>layers.get(e.src)+1);
    layers.set(id,Math.max(0,...parents));pending.delete(id);
  }
  const rows=new Map();
  return nodes.map(n=>{const layer=layers.get(n.node_id), row=rows.get(layer)||0;rows.set(layer,row+1);
    return {...n,x:24+layer*(NODE_W+COL_GAP),y:24+row*(NODE_H+ROW_GAP),width:NODE_W,height:NODE_H};});
}

export function renderMapView({project,topicId,mapData={},docs=[],write,reload,onCopyMermaid}) {
  const root=h('div',{class:'map-view'}), controls=h('div',{class:'map-controls'}), canvas=h('div',{class:'map-canvas'}), detail=h('aside',{class:'map-detail','aria-label':'Node details'}), message=h('p',{role:'status'});
  let all=false, expandedFold=false;
  const expanded=new Set(), enabled=new Set(states), nodes=mapData.nodes||[], edges=mapData.edges||[];
  const status=n=>n.status||n.own_status||'open';
  const count=nodes.filter(n=>folded.has(status(n))).length;
  const mode=h('button',{class:'btn','aria-pressed':'false',onclick:()=>{all=!all;mode.textContent=all?'Main line':'Show all';mode.setAttribute('aria-pressed',String(all));draw();}},'Show all');
  const collapse=h('button',{class:'btn map-collapsed','aria-pressed':'false',onclick:()=>{expandedFold=!expandedFold;collapse.setAttribute('aria-pressed',String(expandedFold));draw();}},`${count} rejected / parked / superseded`);
  controls.append(mode,collapse);
  for(const st of states)controls.append(h('button',{class:`btn map-filter map-status-${st}`,'aria-pressed':'true',onclick:e=>{enabled.has(st)?enabled.delete(st):enabled.add(st);e.target.setAttribute('aria-pressed',String(enabled.has(st)));draw();}},st));
  controls.append(h('button',{class:'btn',onclick:async()=>{try{if(onCopyMermaid)await onCopyMermaid(mapData.mermaid||'');else await navigator.clipboard.writeText(mapData.mermaid||'');message.textContent='Mermaid copied.';}catch{message.textContent='Clipboard unavailable. Copy the Mermaid text below.';message.append(h('pre',null,mapData.mermaid||''));}}},'Copy mermaid'));
  function show(n){
    clear(detail);
    const reason=n.statusReason, decision=String(reason||'').match(/(\d+)$/);
    detail.append(h('h3',null,n.node_id),h('p',{class:'discussion-verbatim'},n.statement),chip(n.kind),chip(status(n)),h('p',null,reason||'Own status',decision?h('a',{href:`#/p/${enc(project)}/decision/${Number(decision[1])}`},` Decision #${Number(decision[1])}`):null));
    detail.append(h('h4',null,'Evidence'),h('ul',null,(n.evidence||[]).map(e=>{const doc=docs.find(d=>Number(d.seq)===Number(e.seq));const seqLabel=String(e.seq).padStart(2,'0');const label=e.section?`${seqLabel} §${e.section}`:seqLabel;const href=`#/p/${enc(project)}/discuss-doc/${enc(doc?.doc_id||'')}${e.section?`?section=${enc(e.section)}`:''}`;return h('li',null,doc?h('a',{href},label):label);})),h('h4',null,'Change history'),h('ul',null,(mapData.changes||[]).filter(c=>c.target===n.node_id||c.target?.split(':').includes(n.node_id)).map(c=>h('li',null,`Round ${c.round_no}: ${c.op} · ${c.actor||c.actor_type||''}`))));
    if(nodes.some(child=>child.parent_node===n.node_id))detail.append(h('button',{class:'btn',onclick:()=>{expanded.has(n.node_id)?expanded.delete(n.node_id):expanded.add(n.node_id);draw();}},expanded.has(n.node_id)?'Collapse children':'Expand children'));
    const error=h('p',{role:'alert'});
    function form(title,fields,action){
      const inputs=Object.entries(fields).map(([name,type])=>[name,type==='select'?h('select',{name,'aria-label':name},['ruled','rejected','parked'].map(v=>h('option',{value:v},v))):h(type,{name,'aria-label':name,required:true})]);
      return h('form',{class:'map-node-form',onsubmit:async e=>{e.preventDefault();try{error.textContent='';await write(`topics/${enc(topicId)}/map/${enc(n.node_id)}/${action}`,Object.fromEntries(inputs.map(([key,input])=>[key,input.value||(key==='effect'?'ruled':'')])));await reload?.();}catch(err){error.textContent=err.message||String(err);}}},h('h4',null,title),inputs.map(([name,input])=>h('label',null,name,input)),h('button',{class:'btn primary',type:'submit'},title));
    }
    detail.append(form('Comment on this node',{body:'textarea'},'comment'),form('Rule on this node',{effect:'select',title:'input',decided:'textarea',reason:'textarea'},'rule'),error);
  }
  function draw(){
    clear(canvas);
    const visible=nodes.filter(n=>enabled.has(status(n))&&(all||((!folded.has(status(n))||expandedFold)&&(!n.parent_node?!!n.main_line:expanded.has(n.parent_node)))));
    const layout=layoutMap(visible,edges), byId=new Map(layout.map(n=>[n.node_id,n]));
    const width=Math.max(600,...layout.map(n=>n.x+NODE_W+24)), height=Math.max(180,...layout.map(n=>n.y+NODE_H+24));
    const svg=s('svg',{class:'map-svg',width,height,viewBox:`0 0 ${width} ${height}`,role:'group','aria-label':'Main-Line Map'});
    for(const e of edges){const a=byId.get(e.src),b=byId.get(e.dst);if(!a||!b||e.removed_round!=null)continue;
      const x=a.x+NODE_W,y=a.y+NODE_H/2,tx=b.x,ty=b.y+NODE_H/2,m=(x+tx)/2;
      const t=y===ty?0.5:0.32, u=1-t;
      const lx=u*u*u*x+3*u*u*t*m+3*u*t*t*m+t*t*t*tx, ly=y+(3*t*t-2*t*t*t)*(ty-y)-8;
      svg.append(s('path',{class:'map-edge',d:`M ${x} ${y} C ${m} ${y}, ${m} ${ty}, ${tx} ${ty}`}),s('path',{class:'map-arrow',d:`M ${tx-8} ${ty-5} L ${tx} ${ty} L ${tx-8} ${ty+5}`}),s('text',{class:'map-edge-label',x:lx,y:ly},e.rel));
    }
    for(const n of layout){const group=s('g',{class:`map-node map-status-${status(n)}`,tabindex:0,role:'button','aria-label':`${n.node_id}: ${n.statement}`,'data-node-id':n.node_id});
      group.addEventListener('click',()=>show(n));group.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();show(n);}});
      group.append(s('rect',{x:n.x,y:n.y,width:NODE_W,height:NODE_H,rx:8}),s('title',null,n.statement),s('text',{x:n.x+14,y:n.y+23},`${n.node_id} · ${n.kind} · ${status(n)}`));
      const text=s('text',{x:n.x+14,y:n.y+48});
      const words=Array.from(n.statement||'');for(let i=0;i<3&&i*18<words.length;i++)text.append(s('tspan',{x:n.x+14,dy:i?18:0},words.slice(i*18,(i+1)*18).join('')+(i===2&&words.length>54?'…':'')));
      group.append(text);svg.append(group);
    }
    canvas.append(svg);
  }
  root.append(controls,message,h('div',{class:'map-workspace'},canvas,detail));draw();return root;
}

export function renderMapDiff(changes=[]) {
  if(!changes.length)return null;
  const added=changes.filter(c=>c.op==='add').length, links=changes.filter(c=>c.op==='link').length;
  const statuses=changes.filter(c=>c.op==='rule'||(c.op==='set'&&c.before?.own_status!==c.after?.own_status)).length;
  return h('details',{class:'map-diff'},h('summary',null,`+${added} nodes, +${links} edges, ${statuses} status changes`),h('ul',null,changes.map(c=>h('li',null,`${c.op} ${c.target}${c.after?.statement?': '+c.after.statement:''}`))));
}
