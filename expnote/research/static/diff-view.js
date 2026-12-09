import {h,clear} from '/research/ui.js';
import {t,bind,onLangChange} from '/research/i18n-research.js';
function bindText(el,key,params){ bind(el,'text',()=>t(key, typeof params==='function'?params():params)); return el; }
export async function diffView(ctx,doc,parent) {
  const box=h('section',{class:'panel discussion-diff'}),output=h('div',{class:'panel-body'}),versions=doc.versions;
  let layout='unified',generation=0;
  const select=key=>{ const s=h('select',{onchange:load},versions.map(v=>{ const o=h('option',{value:v.version_seq},t('disc.diff.option',{version:v.version_seq,count:v.annotation_count||0})); bind(o,'text',()=>t('disc.diff.option',{version:v.version_seq,count:v.annotation_count||0})); return o; })); bind(s,'aria-label',()=>t(key)); return s; };
  const from=select('disc.diff.fromAria'),to=select('disc.diff.toAria');
  const buttons=['unified','split'].map(value=>{ const b=h('button',{class:'btn',type:'button','aria-pressed':value===layout,onclick:()=>{layout=value;for(const [i,button] of buttons.entries())button.setAttribute('aria-pressed',['unified','split'][i]===layout);load();}},t(value==='unified'?'disc.diff.unified':'disc.diff.split')); bindText(b,value==='unified'?'disc.diff.unified':'disc.diff.split'); return b; });
  from.value=String(Math.max(1,doc.versionSeq-1));to.value=String(doc.versionSeq);
  const layoutBox=h('div',{class:'segmented'},buttons);
  bind(layoutBox,'aria-label',()=>t('disc.diff.layoutAria'));
  box.append(h('header',{class:'panel-head'},bindText(h('h2',null),'disc.diff.title'),h('label',null,bindText(h('span',null),'disc.diff.fromLabel'),from),h('label',null,bindText(h('span',null),'disc.diff.toLabel'),to),layoutBox,bindText(h('button',{class:'btn',onclick:()=>{unsubscribe();box.remove();}}),'disc.diff.close')),output);parent.append(box);
  const unsubscribe=onLangChange(()=>{ /* bound labels/options update in place; the loaded diff itself is authored content */ });
  async function load(){
    const token=++generation;
    try{
      const d=(await ctx.api(`/projects/${encodeURIComponent(ctx.project)}/discussions/docs/${encodeURIComponent(doc.doc_id)}/diff`,{from:from.value,to:to.value})).data;
      if(token!==generation)return;
      clear(output);
      output.append(h('div',{class:'actions'},[from.value,to.value].map(seq=>{ const a=h('a',{href:`#/p/${encodeURIComponent(ctx.project)}/methodology/doc/${encodeURIComponent(doc.doc_id)}?v=${seq}`},t('disc.diff.openVersion',{version:seq})); bindText(a,'disc.diff.openVersion',{version:seq}); return a; })));
      if(layout==='unified')output.append(h('pre',{class:'diff'},d.unified.split('\n').map(line=>h('span',{class:line.startsWith('+')?'add':line.startsWith('-')?'del':line.startsWith('@@')?'hunk':''},line))));
      else for(const group of d.split)for(const row of group)output.append(h('div',{class:'diff-split','data-tag':row.tag},h('pre',null,row.oldLines.join('')),h('pre',null,row.newLines.join(''))));
    }catch(e){if(token===generation){clear(output);output.append(h('p',{role:'alert'},e.message||String(e)));}}
  }
  await load();
}
