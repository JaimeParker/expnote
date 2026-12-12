import {h,clear} from '/research/ui.js';
import {t,bind} from '/research/i18n-research.js';
function bindText(el,key,params){ bind(el,'text',()=>t(key, typeof params==='function'?params():params)); return el; }
// Memoized diff payloads, keyed by project/doc/from/to. Only the fetched *data*
// is cached — never the DOM output: every load rebuilds its nodes, so bound
// labels localize live and unified/split layout is always the current choice.
// The payload itself is authored content (language/layout independent), which
// is what makes caching it safe. Failures are not cached.
//
// Adapter contract (Track T6 supplies this via DocPage.diffAdapter(env)):
//   diffView(ctx, doc, parent, adapter?)
//   adapter = {
//     fetchDiff(from, to, doc, ctx) -> Promise resolving the diff payload
//       ({unified, split} at least; `split` is kept for the split layout). `to`
//       may be the string 'current' for the unrecorded current body.
//     hrefForVersion(seq, doc) -> hash href for a version row; seq may be
//       'current' for the unrecorded body. Default: the legacy
//       methodology/doc href (byte-identical to the pre-adapter behaviour).
//     cacheKey: string | ((doc) => string) — isolates the memo from other
//       kinds/docs that reuse the same version numbers. Default: the doc id.
//     currentSha: string — shown-body sha folded into the cache key when
//       `to === 'current'` (doc.sha256 / doc.currentSha256 is used otherwise),
//       so a changed current body can never reuse a stale "-> current" diff.
//   }
// With no adapter the behaviour is exactly the legacy one: GET discussions
// docs/{doc_id}/diff through ctx.api, version hrefs under methodology/doc.
const diffCache = new Map();
const DIFF_CACHE_MAX = 8;
export const versionSeqOf = (v) => v?.version_seq ?? v?.versionSeq ?? v?.seq;
function cacheKeyOf(ctx, doc, adapter, from, to) {
  const base = typeof adapter?.cacheKey === 'function' ? adapter.cacheKey(doc)
    : adapter?.cacheKey ?? doc.cacheKey ?? doc.doc_id ?? doc.docId ?? '';
  const parts = [ctx.project, String(base), from, to];
  if (to === 'current') parts.push(adapter?.currentSha ?? doc.sha256 ?? doc.currentSha256 ?? doc.current_sha256 ?? doc.sha ?? '');
  return JSON.stringify(parts);
}
function diffData(ctx, doc, adapter, from, to) {
  const key = cacheKeyOf(ctx, doc, adapter, from, to);
  const hit = diffCache.get(key);
  if (hit) { diffCache.delete(key); diffCache.set(key, hit); return hit; }
  const pending = (async () => {
    if (adapter?.fetchDiff) return adapter.fetchDiff(from, to, doc, ctx);
    return (await ctx.api(`/projects/${encodeURIComponent(ctx.project)}/discussions/docs/${encodeURIComponent(doc.doc_id ?? doc.docId)}/diff`,{from,to})).data;
  })();
  diffCache.set(key, pending);
  while (diffCache.size > DIFF_CACHE_MAX) diffCache.delete(diffCache.keys().next().value);
  pending.catch(() => { if (diffCache.get(key) === pending) diffCache.delete(key); });
  return pending;
}
export async function diffView(ctx,doc,parent,adapter=null) {
  const box=h('section',{class:'panel discussion-diff'}),output=h('div',{class:'panel-body'}),versions=doc.versions||[];
  let layout='unified',generation=0,destroyed=false,removalObserver=null;
  const seqs=versions.map(versionSeqOf).filter(s=>s!==null&&s!==undefined);
  // The unrecorded current body is offered as a `to` (never a `from`) target
  // only when the caller says the shown body matches no recorded version.
  const offerCurrent = adapter?.offerCurrent ?? doc.currentRecorded === false;
  const shownSeq = doc.versionSeq ?? doc.version_seq;
  const optionLabel=(seq)=> seq==='current'
    ? {text:t('core.doc.currentNotRecorded'), bind:()=>t('core.doc.currentNotRecorded')}
    : {text:t('disc.diff.option',{version:seq,count:(versions.find(v=>String(versionSeqOf(v))===String(seq))?.annotation_count||0)}), bind:()=>t('disc.diff.option',{version:seq,count:(versions.find(v=>String(versionSeqOf(v))===String(seq))?.annotation_count||0)})};
  const select=(key,{includeCurrent=false}={})=>{
    const values=includeCurrent?[...seqs,'current']:seqs;
    const s=h('select',{onchange:load},values.map(seq=>{
      const label=optionLabel(seq);
      const o=h('option',{value:seq},label.text);
      bind(o,'text',label.bind);
      return o;
    }));
    bind(s,'aria-label',()=>t(key));
    return s;
  };
  const from=select('disc.diff.fromAria'),to=select('disc.diff.toAria',{includeCurrent:offerCurrent});
  const buttons=['unified','split'].map(value=>{ const b=h('button',{class:'btn',type:'button','aria-pressed':value===layout,onclick:()=>{layout=value;for(const [i,button] of buttons.entries())button.setAttribute('aria-pressed',['unified','split'][i]===layout);load();}},t(value==='unified'?'disc.diff.unified':'disc.diff.split')); bindText(b,value==='unified'?'disc.diff.unified':'disc.diff.split'); return b; });
  from.value=String(shownSeq!=null?Math.max(1,Number(shownSeq)-1):(seqs.length?seqs[seqs.length-1]:1));
  const requestedFrom = Number(ctx.params?.get?.('from'));
  if (ctx.params?.get?.('diff') === '1' && requestedFrom > 0 && requestedFrom < Number(shownSeq)
      && seqs.some(seq => Number(seq) === requestedFrom)) from.value = String(requestedFrom);
  to.value=offerCurrent&&shownSeq==null?'current':String(shownSeq??seqs[seqs.length-1]??'current');
  const layoutBox=h('div',{class:'segmented'},buttons);
  bind(layoutBox,'aria-label',()=>t('disc.diff.layoutAria'));
  box.append(h('header',{class:'panel-head'},bindText(h('h2',null),'disc.diff.title'),h('label',null,bindText(h('span',null),'disc.diff.fromLabel'),from),h('label',null,bindText(h('span',null),'disc.diff.toLabel'),to),layoutBox,bindText(h('button',{class:'btn',onclick:()=>{box.destroy?.();box.remove();}}),'disc.diff.close')),output);parent.append(box);
  box.destroy=()=>{ if(destroyed)return; destroyed=true; generation++; removalObserver?.disconnect(); removalObserver=null; };
  if (typeof MutationObserver === 'function' && document.body) {
    removalObserver=new MutationObserver(()=>{ if(!box.isConnected) box.destroy?.(); });
    removalObserver.observe(document.body,{childList:true,subtree:true});
  }
  const hrefForVersion=(seq)=>{
    if (adapter?.hrefForVersion) return adapter.hrefForVersion(seq, doc);
    if (seq==='current') return `#/p/${encodeURIComponent(ctx.project)}/methodology/doc/${encodeURIComponent(doc.doc_id ?? doc.docId)}`;
    return `#/p/${encodeURIComponent(ctx.project)}/methodology/doc/${encodeURIComponent(doc.doc_id ?? doc.docId)}?v=${seq}`;
  };
  async function load(){
    const token=++generation;
    try{
      const d=await diffData(ctx,doc,adapter,from.value,to.value);
      if(token!==generation||destroyed)return;
      clear(output);
      output.append(h('div',{class:'actions'},[from.value,to.value].map(seq=>{
        const label=seq==='current'?t('core.doc.currentNotRecorded'):t('disc.diff.openVersion',{version:seq});
        const a=h('a',{href:hrefForVersion(seq)},label);
        bindText(a,seq==='current'?'core.doc.currentNotRecorded':'disc.diff.openVersion',seq==='current'?undefined:{version:seq});
        return a;
      })));
      if(layout==='unified')output.append(h('pre',{class:'diff'},(d.unified||'').split('\n').map(line=>h('span',{class:line.startsWith('+')?'add':line.startsWith('-')?'del':line.startsWith('@@')?'hunk':''},line))));
      else for(const group of d.split||[])for(const row of group)output.append(h('div',{class:'diff-split','data-tag':row.tag},h('pre',null,row.oldLines.join('')),h('pre',null,row.newLines.join(''))));
    }catch(e){if(token===generation){clear(output);output.append(h('p',{role:'alert'},e.message||String(e)));}}
  }
  await load();
}
