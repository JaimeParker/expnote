import {h,clear} from '/research/ui.js';
export async function diffView(ctx,doc,parent) {
  const box=h('section',{class:'panel discussion-diff'}),output=h('div',{class:'panel-body'}),versions=doc.versions;
  let layout='unified',generation=0;
  const select=label=>h('select',{'aria-label':label,onchange:load},versions.map(v=>h('option',{value:v.version_seq},`v${v.version_seq} · ${v.annotation_count||0} annotations`)));
  const from=select('From version'),to=select('To version');
  const buttons=['unified','split'].map(value=>h('button',{class:'btn',type:'button','aria-pressed':value===layout,onclick:()=>{layout=value;for(const [i,button] of buttons.entries())button.setAttribute('aria-pressed',['unified','split'][i]===layout);load();}},value==='unified'?'Unified':'Split'));
  from.value=String(Math.max(1,doc.versionSeq-1));to.value=String(doc.versionSeq);
  box.append(h('header',{class:'panel-head'},h('h2',null,'Version Diff'),h('label',null,'From ',from),h('label',null,'To ',to),h('div',{class:'segmented','aria-label':'Diff layout'},buttons),h('button',{class:'btn',onclick:()=>box.remove()},'关闭')),output);parent.append(box);
  async function load(){
    const token=++generation;
    try{
      const d=(await ctx.api(`/projects/${encodeURIComponent(ctx.project)}/discussions/docs/${encodeURIComponent(doc.doc_id)}/diff`,{from:from.value,to:to.value})).data;
      if(token!==generation)return;
      clear(output);
      output.append(h('div',{class:'actions'},[from.value,to.value].map(seq=>h('a',{href:`#/p/${encodeURIComponent(ctx.project)}/methodology/doc/${encodeURIComponent(doc.doc_id)}?v=${seq}`},`打开 v${seq} 及原批注 →`))));
      if(layout==='unified')output.append(h('pre',{class:'diff'},d.unified.split('\n').map(line=>h('span',{class:line.startsWith('+')?'add':line.startsWith('-')?'del':line.startsWith('@@')?'hunk':''},line))));
      else for(const group of d.split)for(const row of group)output.append(h('div',{class:'diff-split','data-tag':row.tag},h('pre',null,row.oldLines.join('')),h('pre',null,row.newLines.join(''))));
    }catch(e){if(token===generation){clear(output);output.append(h('p',{role:'alert'},e.message||String(e)));}}
  }
  await load();
}
