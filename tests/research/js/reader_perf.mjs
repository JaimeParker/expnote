// Large-document reader performance regressions: viewport-first sliced KaTeX with
// detachment cancellation, the reused canonical annotator index (one computed-style
// read per element, binary-search chunk lookup), Mermaid deferred inside a closed
// fold, diff payload memoization (DOM always rebuilt), observer cleanup, and
// write invalidation that skips dry runs.
// usage: RESEARCH_STATIC=<static dir> node --import ./register.mjs reader_perf.mjs
import assert from 'node:assert/strict';
import {Element_, Text_, Node_, installDom, walk} from './dom_shim.mjs';

const dom = installDom();
const settle = () => new Promise(r => setTimeout(r, 0));

// KaTeX needs the few DOM bits discussion_math.mjs supplies.
document.compatMode = 'CSS1Compat';
document.head = document.createElement('head');
document.createDocumentFragment = () => new Node_(11);
const appendChild = Node_.prototype.appendChild;
Node_.prototype.appendChild = function (child) {
  if (child.nodeType !== 11) return appendChild.call(this, child);
  for (const node of [...child.childNodes]) appendChild.call(this, node);
  return child;
};
const createElement = document.createElement;
document.createElement = tag => Object.assign(createElement(tag), {style:{}});
Object.defineProperty(Element_.prototype, 'className', {
  set(value) { this.setAttribute('class', value); },
});
Object.defineProperty(Element_.prototype, 'parentElement', {
  configurable: true, get() { return this.parentNode; },
});
Object.defineProperty(Text_.prototype, 'parentElement', {
  configurable: true, get() { return this.parentNode; },
});
Element_.prototype.matches = function (selector) {
  return selector.split(',').some(raw => {
    const s = raw.trim();
    if (s === '.math[data-display]') return (this.getAttribute('class') || '').split(/\s+/).includes('math') && this.hasAttribute('data-display');
    if (s.startsWith('[')) {
      const inner = s.slice(1, -1);
      const eq = inner.indexOf('=');
      if (eq === -1) return this.hasAttribute(inner);
      return this.getAttribute(inner.slice(0, eq)) === inner.slice(eq + 1).replace(/^"|"$/g, '');
    }
    if (s.startsWith('.')) return (this.getAttribute('class') || '').split(/\s+/).includes(s.slice(1));
    return this.tagName.toLowerCase() === s;
  });
};
Element_.prototype.closest = function (selector) {
  for (let n = this; n; n = n.parentElement) if (n.matches?.(selector)) return n;
  return null;
};
Element_.prototype.querySelectorAll = function (selector) {
  if (selector === '.math[data-display]') return this.byClass('math').filter(n => n.hasAttribute('data-display'));
  if (selector.includes(',')) {
    const parts = selector.split(',').map(s => s.trim());
    return this.query(el => parts.some(p => el.matches?.(p)));
  }
  return [];
};

// Parse the small server-rendered fragments used below into real shim nodes.
Object.defineProperty(Element_.prototype, 'innerHTML', {
  configurable: true,
  set(html) {
    this.replaceChildren();
    const stack = [this];
    for (const part of html.match(/<[^>]+>|[^<]+/g) || []) {
      const parent = stack.at(-1);
      if (part.startsWith('</')) stack.pop();
      else if (part.startsWith('<')) {
        const [, tag] = part.match(/^<(\w+)/);
        const el = document.createElement(tag);
        for (const [, name, value] of part.matchAll(/([\w-]+)="([^"]*)"/g)) el.setAttribute(name, value);
        parent.append(el);
        stack.push(el);
      } else parent.append(document.createTextNode(part));
    }
  },
  get() { return this.raw ?? ''; },
});

// A fake IntersectionObserver the tests can fire by hand.
const ioInstances = [];
globalThis.IntersectionObserver = class {
  constructor(callback) { this.callback = callback; this.targets = new Set(); this.disconnected = false; ioInstances.push(this); }
  observe(target) { this.targets.add(target); }
  disconnect() { this.disconnected = true; this.targets.clear(); }
  fire(target) { if (!this.disconnected) this.callback([{isIntersecting: true, target}], this); }
};

const {renderMath, LARGE_MATH_THRESHOLD} = await import('/research/math.js');
const {readDocumentText, restoreRange, resolveAnchorRange, captureSelection} = await import('/research/annotator.js');

function mathSpan(tex, rect) {
  const span = document.createElement('span');
  span.setAttribute('class', 'math');
  span.setAttribute('data-display', '0');
  span.setAttribute('data-tex', tex);
  span.textContent = `$${tex}$`;
  if (rect) span.getBoundingClientRect = () => rect;
  return span;
}
const doneTex = root => root.byClass('math').filter(n => n.getAttribute('data-math-done') === '1').map(n => n.getAttribute('data-tex'));

// ---- small documents keep the single-pass behaviour ---------------------------------
{
  const root = document.createElement('div');
  for (let i = 0; i < 3; i++) root.append(mathSpan(`s_${i}`));
  await renderMath(root);
  assert.equal(root.byClass('katex').length, 3, 'small doc renders every formula');
  assert.deepEqual(doneTex(root), ['s_0', 's_1', 's_2']);
}

// ---- large documents: viewport first, sliced, observer cleaned up -------------------
{
  const root = document.createElement('div');
  const total = LARGE_MATH_THRESHOLD + 14;
  for (let i = 0; i < total; i++) {
    const visible = i >= total - 3;
    root.append(mathSpan(`x_${i}`, visible ? {top: 10, bottom: 30, width: 20, height: 20, left: 0, right: 20}
      : {top: 100000, bottom: 100020, width: 20, height: 20, left: 0, right: 20}));
  }
  document.body.append(root);
  const snapshots = [];
  await renderMath(root, {schedule: async () => {
    snapshots.push(doneTex(root));
    if (snapshots.length === 1) {
      const io = ioInstances.at(-1);
      io.callback(root.byClass('math').map(target => ({isIntersecting: true, target})));
      assert.deepEqual(doneTex(root), snapshots[0], 'observer only prioritizes work for the next slice');
    }
  }});
  assert.equal(root.byClass('katex').length, total, 'large doc eventually renders all');
  assert.ok(snapshots.length >= 2, 'rendering was sliced (yields between slices)');
  const firstOffscreen = snapshots.find(rendered => rendered.some(tex => tex === 'x_0'));
  for (const tex of [`x_${total - 1}`, `x_${total - 2}`, `x_${total - 3}`]) {
    assert.ok(firstOffscreen.includes(tex), `viewport formula ${tex} rendered before offscreen work`);
  }
  const io = ioInstances.at(-1);
  assert.equal(io.disconnected, true, 'math IntersectionObserver disconnected when the queue drained');
  root.remove();
}

// ---- detachment cancels the pass and clears pending marks ------------------------------
{
  const root = document.createElement('div');
  const total = LARGE_MATH_THRESHOLD + 14;
  const spans = [];
  for (let i = 0; i < total; i++) { const s = mathSpan(`d_${i}`); spans.push(s); root.append(s); }
  document.body.append(root);
  await renderMath(root, {schedule: async () => { root.remove(); }});
  const stillDone = spans.filter(s => s.getAttribute('data-math-done') === '1');
  const reset = spans.filter(s => s.getAttribute('data-math-done') === '');
  assert.ok(stillDone.length > 0 && stillDone.length < total, `partial render stopped at detachment (${stillDone.length})`);
  assert.equal(reset.length, total - stillDone.length, 'unrendered formulas have their pending mark cleared');
  assert.equal(ioInstances.at(-1).disconnected, true, 'observer disconnected on cancellation');
  // The canonical annotator text is unchanged by the partial render.
  const index = readDocumentText(root);
  assert.equal(index.text, spans.map(s => s.getAttribute('data-tex')).join(''), 'canonical text preserved during partial rendering');
  // Re-attaching and re-rendering finishes the job.
  document.body.append(root);
  await renderMath(root);
  assert.equal(doneTex(root).length, total, 're-attached root renders fully on a later pass');
  root.remove();
}

// ---- canonical index: one style read per element, binary-search restore, reuse -------
{
  let styleCalls = 0;
  globalThis.getComputedStyle = () => { styleCalls++; return {display: 'block', visibility: 'visible', userSelect: 'auto'}; };
  const bold = new Text_('bold');
  const math = mathSpan('y^2');
  const root = document.createElement('article');
  const p = document.createElement('p');
  p.append(new Text_('alpha '), bold, math, new Text_(' omega'));
  root.append(p, document.createElement('p'));
  let elements = 0;
  walk(root, n => { if (n.nodeType === 1) elements++; });
  const index = readDocumentText(root);
  assert.equal(styleCalls, elements, `one computed-style read per element (${styleCalls}/${elements})`);
  assert.equal(index.text, 'alpha boldy^2 omega\n\n');
  // restoreRange via the reused index lands on the same nodes, at both ends.
  const head = restoreRange(root, 6, 10, index);
  assert.equal(head.startContainer, bold); assert.equal(head.startOffset, 0); assert.equal(head.endOffset, 4);
  const tailChunks = index.chunks.filter(c => !c.atomic);
  const lastText = tailChunks.at(-1).node;
  const tail = restoreRange(root, index.text.length - 3, index.text.length - 1, index);
  assert.ok(tail.startContainer === lastText || tail.startContainer === index.chunks.at(-2).node, 'binary search finds the tail chunk');
  assert.equal(resolveAnchorRange(root, {exact: 'bold'}, index).startContainer, bold);
  assert.equal(resolveAnchorRange(root, {exact: 'missing'}, index), null);
  // A formula selection captured against the pre-render index still reads canonical
  // tex after KaTeX has replaced the span's children.
  const before = captureSelection(root, (() => { const r = document.createRange(); r.selectNodeContents(math); return r; })(), index);
  assert.equal(before.exact, 'y^2');
  await renderMath(root);
  assert.equal(math.byClass('katex').length, 1);
  const afterRange = document.createRange(); afterRange.selectNodeContents(math);
  const after = captureSelection(root, afterRange, index);
  assert.equal(after.exact, 'y^2', 'canonical formula text survives rendering, via the reused index');
  assert.equal(after.targetKind, 'formula');
  // captureSelection with an explicit index does not rebuild it: mutating nothing,
  // repeated captures on the same index stay consistent.
  assert.deepEqual(captureSelection(root, afterRange, index), after);
}

// ---- Mermaid deferred inside a closed fold --------------------------------------------
{
  const {renderMermaidPanel} = await import('/research/mermaid-view.js');
  globalThis.CSSStyleSheet = class { replaceSync(text) { this.text = text; } };
  globalThis.DOMParser = class {
    parseFromString() {
      const svg = new Element_('svg');
      svg.setAttribute('viewBox', '0 0 100 50');
      return {documentElement: svg, querySelector: () => null, querySelectorAll: s => svg.querySelectorAll(s)};
    }
  };
  let loads = 0;
  let panzoomLoads = 0;
  const loadPanzoom = async () => {
    panzoomLoads++;
    return () => ({getScale: () => 1, getPan: () => ({x: 0, y: 0}), setOptions() {}, destroy() {}});
  };
  const fakeMermaid = {
    initialize() {},
    async render() { return {svg: '<svg />'}; },
  };
  const panel = renderMermaidPanel({
    diagrams: [{diagram_id: 'a', title: 'A', mermaid: 'flowchart TD\n A-->B', round_no: 1, version: 1}],
    state: {},
    lazy: true,
    loadPanzoom,
    loadMermaid: async () => { loads++; return fakeMermaid; },
  });
  const details = document.createElement('details');
  details.append(panel);
  document.body.append(details);
  await settle();
  assert.equal(loads, 0, 'mermaid not loaded while its details fold is closed');
  assert.equal(panzoomLoads, 0, 'panzoom not loaded either');
  const io = ioInstances.at(-1);
  assert.ok(io && !io.disconnected, 'visibility observer armed');
  details.setAttribute('open', ''); details.open = true;
  io.fire(panel);
  await settle(); await settle();
  assert.equal(loads, 1, 'mermaid loads once the panel becomes visible');
  assert.equal(panzoomLoads, 1, 'panzoom loads with the first rendered diagram');
  assert.equal(io.disconnected, true, 'visibility observer disconnected after start');
  assert.equal(panel.byClass('mermaid-stage')[0].shadowRoot?.byTag('svg').length, 1);
  panel.destroy();
  // Destroying a still-deferred panel disarms its observer and never loads.
  const panel2 = renderMermaidPanel({
    diagrams: [{diagram_id: 'b', title: 'B', mermaid: 'flowchart TD\n A-->B', version: 1}],
    state: {}, lazy: true, loadPanzoom,
    loadMermaid: async () => { loads++; return fakeMermaid; },
  });
  const io2 = ioInstances.at(-1);
  panel2.destroy();
  assert.equal(io2.disconnected, true, 'destroy disconnects the visibility observer');
  io2.fire(panel2);
  await settle();
  assert.equal(loads, 1, 'destroyed deferred panel never loads mermaid');
  assert.equal(panzoomLoads, 1, 'destroyed deferred panel never loads panzoom');
  details.remove();
}

// ---- diff payload memoization: data cached, DOM rebuilt -------------------------------
{
  const {diffView} = await import('/research/diff-view.js');
  let apiCalls = 0;
  const ctx = {
    project: 'perf',
    api: async (path, params) => {
      apiCalls++;
      return {data: {
        unified: `@@ ${params.from}-${params.to} @@\n-old\n+new`,
        split: [[{tag: 'change', oldLines: ['old\n'], newLines: ['new\n']}]],
      }};
    },
  };
  const doc = {doc_id: 'doc1', versionSeq: 2, versions: [{version_seq: 1, annotation_count: 0}, {version_seq: 2, annotation_count: 1}, {version_seq: 3, annotation_count: 0}]};
  const parent = document.createElement('div');
  document.body.append(parent);
  const boxOf = () => parent.byClass('discussion-diff')[0];
  await diffView(ctx, doc, parent);
  assert.equal(apiCalls, 1);
  assert.equal(boxOf().byClass('add').length, 1, 'unified layout first');
  // Toggle to split and back: same payload, rebuilt DOM, no refetch.
  const segmented = () => boxOf().byClass('segmented')[0].byTag('button');
  segmented()[1].dispatch('click');
  await settle();
  assert.equal(apiCalls, 1, 'split reuses the memoized payload');
  assert.equal(boxOf().byClass('diff-split').length, 1, 'split layout rendered from cache');
  segmented()[0].dispatch('click');
  await settle();
  assert.equal(apiCalls, 1, 'back to unified still cached');
  assert.equal(boxOf().byClass('add').length, 1);
  // A different version pair is a different memo entry.
  const selects = boxOf().byTag('select');
  selects[1].value = '3';
  selects[1].dispatch('change');
  await settle();
  assert.equal(apiCalls, 2, 'new from/to fetches once');
  // Closing unsubscribes/cleans up; reopening hits the cache again.
  const firstBox = boxOf();
  firstBox.destroy?.();
  firstBox.remove();
  await diffView(ctx, doc, parent);
  assert.equal(apiCalls, 2, 'reopen with the original pair hits the memoized payload');
  assert.equal(boxOf().byClass('add').length, 1);
  boxOf().destroy?.();
  boxOf().remove();
  ctx.params = new URLSearchParams('diff=1&from=1');
  await diffView(ctx, {...doc, versionSeq: 3}, parent);
  assert.equal(boxOf().byTag('select')[0].value, '1', 'compare with the original annotation version');
  assert.equal(apiCalls, 2, 'v1 to v3 is already cached');
  boxOf().destroy?.();
  parent.remove();
}

// ---- write invalidation: real writes invalidate, dry runs do not ----------------------
{
  const {mutate, invalidateProject} = await import('/research/ui.js');
  const invalidated = [];
  const ctx = {
    project: 'perfproj',
    post: async () => ({ok: true}),
    invalidateProject: async project => { invalidated.push(project); },
  };
  await mutate(ctx, '/x', {body: 'a draft annotation'});
  assert.deepEqual(invalidated, ['perfproj'], 'draft write (a real write) invalidates');
  await mutate(ctx, '/x', {dryRun: true, body: 'preview only'});
  assert.deepEqual(invalidated, ['perfproj'], 'dry run does not invalidate');
  await mutate(ctx, '/x', {body: 'real'});
  assert.deepEqual(invalidated, ['perfproj', 'perfproj']);
  await invalidateProject({}); // no shell hook: tolerated
  // The methodology actor goes through the same helper.
  const {actor, flashBox} = await import('/research/methodology.js');
  const {h} = await import('/research/ui.js');
  const flash = flashBox();
  let reloads = 0;
  const act = actor(ctx, '/base', async () => { reloads++; }, flash);
  await act('cards/1/do', {dryRun: true}, 'done');
  assert.deepEqual(invalidated, ['perfproj', 'perfproj'], 'actor dry run preserved without invalidation');
  await act('cards/1/do', {note: 'typed words'}, 'done');
  assert.equal(invalidated.length, 3, 'actor real write invalidates exactly once');
  assert.equal(reloads, 2);
  void h;
}

// ---- discussions outline observer is cleaned up on unload/reload ----------------------
{
  const {discussionsPage} = await import('/research/discussions.js');
  const mos = [];
  globalThis.MutationObserver = class {
    constructor(callback) { this.callback = callback; this.disconnected = false; mos.push(this); }
    observe() {}
    disconnect() { this.disconnected = true; }
  };
  const frames = [];
  globalThis.window.requestAnimationFrame = (fn) => { frames.push(fn); return frames.length; };
  const ctx = {
    project: 'perf', arg: 'doc1', kind: 'document', params: new URLSearchParams(),
    api: async () => ({data: {
      doc_id: 'doc1', title: 'Doc', versionSeq: 1, current_version_seq: 1,
      versions: [{version_seq: 1}], html: '<h2>Alpha</h2><p>body</p><h2>Beta</h2>',
      annotationIndex: [], decisions: [], records: [],
    }}),
  };
  const {node} = await discussionsPage(ctx);
  await settle();
  assert.ok(frames.length >= 1, 'outline scroll-spy measuring');
  document.body.append(node);
  node.remove();
  for (const mo of mos) if (!mo.disconnected) mo.callback();
  frames.length = 0;
  dom.fireWindow('scroll');
  assert.equal(frames.length, 0, 'outline scroll-spy stopped when the page leaves the document');
  delete globalThis.window.requestAnimationFrame;
}

console.log('reader_perf: sliced viewport KaTeX + detachment, canonical index reuse, lazy mermaid, diff memo, observer cleanup and write invalidation passed');
// Every check above has run. A detached test page keeps retrying its
// annotator mount for 10 s (doc-page.js), so leave instead of waiting.
process.exit(0);
