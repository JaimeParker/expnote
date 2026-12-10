import {h,clear} from '/research/ui.js';
import {t,bind} from '/research/i18n-research.js';
function bindText(el,key,params){ bind(el,'text',()=>t(key, typeof params==='function'?params():params)); return el; }
// Memoized diff payloads, keyed by project/doc/from/to. Only the fetched *data*
// is cached — never the DOM output: every load rebuilds its nodes, so bound
// labels localize live and unified/split layout is always the current choice.
// The payload itself is authored content (language/layout independent), which
// is what makes caching it safe. Failures are not cached.
const diffCache = new Map();
const DIFF_CACHE_MAX = 8;
function diffData(ctx, doc, from, to) {
  const key = JSON.stringify([ctx.project, doc.doc_id, from, to]);
  const hit = diffCache.get(key);
  if (hit) { diffCache.delete(key); diffCache.set(key, hit); return hit; }
  const pending = (async () => (await ctx.api(`/projects/${encodeURIComponent(ctx.project)}/discussions/docs/${encodeURIComponent(doc.doc_id)}/diff`,{from,to})).data)();
  diffCache.set(key, pending);
  while (diffCache.size > DIFF_CACHE_MAX) diffCache.delete(diffCache.keys().next().value);
  pending.catch(() => { if (diffCache.get(key) === pending) diffCache.delete(key); });
  return pending;
}
export async function diffView(ctx,doc,parent) {
  const box=h('section',{class:'panel discussion-diff'}),output=h('div',{class:'panel-body'}),versions=doc.versions;
  let layout='unified',generation=0,destroyed=false,removalObserver=null;
  const select=key=>{ const s=h('select',{onchange:load},versions.map(v=>{ const o=h('option',{value:v.version_seq},t('disc.diff.option',{version:v.version_seq,count:v.annotation_count||0})); bind(o,'text',()=>t('disc.diff.option',{version:v.version_seq,count:v.annotation_count||0})); return o; })); bind(s,'aria-label',()=>t(key)); return s; };
  const from=select('disc.diff.fromAria'),to=select('disc.diff.toAria');
  const buttons=['unified','split'].map(value=>{ const b=h('button',{class:'btn',type:'button','aria-pressed':value===layout,onclick:()=>{layout=value;for(const [i,button] of buttons.entries())button.setAttribute('aria-pressed',['unified','split'][i]===layout);load();}},t(value==='unified'?'disc.diff.unified':'disc.diff.split')); bindText(b,value==='unified'?'disc.diff.unified':'disc.diff.split'); return b; });
  from.value=String(Math.max(1,doc.versionSeq-1));to.value=String(doc.versionSeq);
  const layoutBox=h('div',{class:'segmented'},buttons);
  bind(layoutBox,'aria-label',()=>t('disc.diff.layoutAria'));
  box.append(h('header',{class:'panel-head'},bindText(h('h2',null),'disc.diff.title'),h('label',null,bindText(h('span',null),'disc.diff.fromLabel'),from),h('label',null,bindText(h('span',null),'disc.diff.toLabel'),to),layoutBox,bindText(h('button',{class:'btn',onclick:()=>{box.destroy?.();box.remove();}}),'disc.diff.close')),output);parent.append(box);
  box.destroy=()=>{ if(destroyed)return; destroyed=true; generation++; removalObserver?.disconnect(); removalObserver=null; };
  if (typeof MutationObserver === 'function' && document.body) {
    removalObserver=new MutationObserver(()=>{ if(!box.isConnected) box.destroy?.(); });
    removalObserver.observe(document.body,{childList:true,subtree:true});
  }
  async function load(){
    const token=++generation;
    try{
      const d=await diffData(ctx,doc,from.value,to.value);
      if(token!==generation||destroyed)return;
      clear(output);
      output.append(h('div',{class:'actions'},[from.value,to.value].map(seq=>{ const a=h('a',{href:`#/p/${encodeURIComponent(ctx.project)}/methodology/doc/${encodeURIComponent(doc.doc_id)}?v=${seq}`},t('disc.diff.openVersion',{version:seq})); bindText(a,'disc.diff.openVersion',{version:seq}); return a; })));
      if(layout==='unified')output.append(h('pre',{class:'diff'},d.unified.split('\n').map(line=>h('span',{class:line.startsWith('+')?'add':line.startsWith('-')?'del':line.startsWith('@@')?'hunk':''},line))));
      else for(const group of d.split)for(const row of group)output.append(h('div',{class:'diff-split','data-tag':row.tag},h('pre',null,row.oldLines.join('')),h('pre',null,row.newLines.join(''))));
    }catch(e){if(token===generation){clear(output);output.append(h('p',{role:'alert'},e.message||String(e)));}}
  }
  await load();
}
