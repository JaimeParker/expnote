// Resizable methodology reader columns + annotation-panel shrink CSS.
// usage: RESEARCH_STATIC=<static dir> node --import ./register.mjs reader_resize.mjs
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {join} from 'node:path';
import {Element_, Text_, installDom, toHtml} from './dom_shim.mjs';
const dom = installDom();
const settle = async (n = 3) => { for (let i = 0; i < n; i++) await new Promise(r => setTimeout(r, 0)); };
Object.defineProperty(Element_.prototype, 'parentElement', {configurable: true, get() { return this.parentNode; }});
Object.defineProperty(Text_.prototype, 'parentElement', {configurable: true, get() { return this.parentNode; }});
function matchesPart(el, part) {
  if (part.startsWith('.')) return (el.getAttribute('class') || '').split(/\s+/).includes(part.slice(1));
  if (part.startsWith('#')) return el.getAttribute('id') === part.slice(1);
  if (part.startsWith('[')) { const inner = part.slice(1, -1), eq = inner.indexOf('='); return eq === -1 ? el.hasAttribute(inner) : el.getAttribute(inner.slice(0, eq)) === inner.slice(eq + 1).replace(/^"|"$/g, ''); }
  return el.tagName.toLowerCase() === part.toLowerCase();
}
Element_.prototype.matches = function (selector) { return selector.split(',').some(p => matchesPart(this, p.trim())); };
Element_.prototype.closest = function (selector) { for (let n = this; n; n = n.parentElement) if (n.matches?.(selector)) return n; return null; };
Element_.prototype.querySelectorAll = function (selector) { return this.query(el => selector.split(',').some(p => matchesPart(el, p.trim()))); };
Element_.prototype.scrollIntoView = function () { this.scrolledIntoView = true; };
Object.defineProperty(Element_.prototype, 'innerHTML', {configurable: true, set(html) { this.replaceChildren(); const stack = [this]; for (const part of html.match(/<[^>]+>|[^<]+/g) || []) { const parent = stack.at(-1); if (part.startsWith('</')) stack.pop(); else if (part.startsWith('<')) { const [, tag] = part.match(/^<(\w+)/); const el = document.createElement(tag); for (const [, name, value] of part.matchAll(/([\w-]+)="([^"]*)"/g)) el.setAttribute(name, value); parent.append(el); if (!/\/>$/.test(part)) stack.push(el); } else parent.append(document.createTextNode(part)); } }, get() { return this.raw ?? ''; }});
globalThis.IntersectionObserver = class { observe() {} disconnect() {} };
globalThis.MutationObserver = class { observe() {} disconnect() {} };
globalThis.getComputedStyle = () => ({display: 'block', visibility: 'visible', userSelect: 'auto', overflow: 'visible', overflowX: 'visible', overflowY: 'visible'});
globalThis.innerWidth = 1400; globalThis.innerHeight = 900;
document.compatMode = 'CSS1Compat';
const {DocPage, clampReaderWidths} = await import('/research/doc-page.js');
const {MethodologyDocPage} = await import('/research/discussions.js');
const STORE_KEY = 'expnote.research.methodology.readerWidths';
const stored = () => JSON.parse(dom.localStorage.getItem(STORE_KEY));
// ---- a plain shared page: no handles, no is-resizable ----------------------
class PlainPage extends DocPage {
  async fetch() { return {title: 'Plain', html: '<h2 id="s1">Section</h2><p>body</p>'}; }
}
{
  const page = new PlainPage({project: 'ppo', params: new URLSearchParams()});
  document.body.append(page.node);
  await page.load();
  await settle();
  assert.equal(page.node.byClass('reader-resize-handle').length, 0, 'plain DocPage has no resize handles');
  assert.doesNotMatch(page.node.byClass('doc-reader')[0].getAttribute('class'), /is-resizable/);
  page.destroy();
  console.log('plain doc page: no handles passed');
}
// ---- methodology doc page: handles, a11y, clamp, keyboard, drag, reset ----
function methodologyEnv() {
  return {
    title: 'Trust Region', doc_id: 'DOC-0003', round_id: 'TOPIC-1', doc_kind: 'summary',
    versionSeq: 1, current_version_seq: 1,
    html: '<h2 id="s1">Section</h2><p>Trust Region body text</p>',
    docId: 'DOC-0003', sha256: 'abc123', annotations: [], capabilities: {annotate: true},
    decisions: [], records: [], previousVersionBanner: null, annotationIndex: [],
  };
}
{
  // Restored values from a wider screen are clamped to this 1400px viewport:
  // outline max 480, annotations shrink to keep the 420px main column.
  dom.localStorage.setItem(STORE_KEY, JSON.stringify({outline: 9999, annotations: 9999}));
  const ctx = {project: 'ppo', arg: 'DOC-0003', params: new URLSearchParams(), api: async () => ({data: methodologyEnv()})};
  const page = new MethodologyDocPage(ctx);
  document.body.append(page.node);
  await page.load();
  await settle(6);
  const reader = page.node.byClass('doc-reader')[0];
  assert.ok(reader, 'reader exists');
  assert.match(reader.getAttribute('class'), /is-resizable/, 'methodology reader is resizable');
  const handles = page.node.byClass('reader-resize-handle');
  assert.equal(handles.length, 2, 'two handles');
  const [outlineHandle, annotationsHandle] = handles;
  assert.equal(outlineHandle.getAttribute('data-resize-target'), 'outline');
  assert.equal(annotationsHandle.getAttribute('data-resize-target'), 'annotations');
  for (const [handle, min] of [[outlineHandle, '160'], [annotationsHandle, '280']]) {
    assert.equal(handle.getAttribute('role'), 'separator');
    assert.equal(handle.getAttribute('tabindex'), '0');
    assert.equal(handle.getAttribute('aria-orientation'), 'vertical');
    assert.ok(handle.getAttribute('aria-label'), 'localized aria-label');
    assert.equal(handle.getAttribute('aria-valuemin'), min);
    const now = Number(handle.getAttribute('aria-valuenow'));
    const max = Number(handle.getAttribute('aria-valuemax'));
    assert.ok(now >= Number(min) && now <= max, `aria-valuenow ${now} within [${min}, ${max}]`);
  }
  // Clamped restored values drive the custom properties (CSSOM, no style attr).
  assert.equal(reader.style.getPropertyValue('--reader-outline-w'), '480px');
  assert.equal(reader.style.getPropertyValue('--reader-annotations-w'), '476px');
  assert.equal(outlineHandle.getAttribute('aria-valuemax'), '480');
  assert.equal(annotationsHandle.getAttribute('aria-valuemax'), '476');
  // A load-time clamp does not overwrite the stored wide-screen values.
  assert.deepEqual(stored(), {outline: 9999, annotations: 9999});
  // Home goes to the outline minimum (freeing room for the steps below).
  // The annotations preferred width (640, clamped from 9999) is not
  // overwritten by the load-time viewport clamp (476): moving only the
  // outline persists outline=160 and leaves the other preferred alone.
  outlineHandle.dispatch('keydown', {key: 'Home'});
  assert.equal(outlineHandle.getAttribute('aria-valuenow'), '160');
  assert.equal(reader.style.getPropertyValue('--reader-outline-w'), '160px');
  assert.deepEqual(stored(), {outline: 160, annotations: 640});
  assert.equal(Number(annotationsHandle.getAttribute('aria-valuenow')), 640);
  // Keyboard: ArrowRight widens the outline by one step and persists.
  outlineHandle.dispatch('keydown', {key: 'ArrowRight'});
  assert.equal(Number(outlineHandle.getAttribute('aria-valuenow')), 176);
  assert.equal(stored().outline, 176);
  assert.equal(stored().annotations, 640);
  assert.equal(reader.style.getPropertyValue('--reader-outline-w'), '176px');
  // Keyboard: ArrowLeft on the annotations handle widens annotations (the
  // handle moves left); ArrowRight on it narrows them back. Start from
  // the minimum so there is room to widen (preferred 640 is the max).
  annotationsHandle.dispatch('keydown', {key: 'Home'});
  assert.equal(annotationsHandle.getAttribute('aria-valuenow'), '280');
  annotationsHandle.dispatch('keydown', {key: 'ArrowLeft'});
  assert.equal(Number(annotationsHandle.getAttribute('aria-valuenow')), 296);
  annotationsHandle.dispatch('keydown', {key: 'ArrowRight'});
  assert.equal(Number(annotationsHandle.getAttribute('aria-valuenow')), 280);
  assert.equal(stored().annotations, 280);
  // End goes to the maximum.
  annotationsHandle.dispatch('keydown', {key: 'End'});
  assert.equal(annotationsHandle.getAttribute('aria-valuenow'), annotationsHandle.getAttribute('aria-valuemax'));
  assert.equal(stored().annotations, Number(annotationsHandle.getAttribute('aria-valuemax')));
  // Pointer drag from the annotations minimum: moving the handle left
  // widens the panel by the drag delta.
  annotationsHandle.dispatch('keydown', {key: 'Home'});
  assert.equal(annotationsHandle.getAttribute('aria-valuenow'), '280');
  const annAtDrag = Number(annotationsHandle.getAttribute('aria-valuenow'));
  annotationsHandle.dispatch('pointerdown', {button: 0, pointerId: 7, clientX: 1000, preventDefault() {}});
  assert.match(reader.getAttribute('class'), /is-resizing/, 'dragging class on the reader');
  annotationsHandle.dispatch('pointermove', {clientX: 960});
  assert.equal(Number(annotationsHandle.getAttribute('aria-valuenow')), annAtDrag + 40);
  assert.equal(stored().annotations, annAtDrag, 'a pointer move does not store the width');
  annotationsHandle.dispatch('pointerup', {pointerId: 7});
  assert.doesNotMatch(reader.getAttribute('class'), /is-resizing/);
  assert.equal(stored().annotations, annAtDrag + 40, 'the drag end stores the width');
  // Double-click resets the outline column to its default and persists.
  outlineHandle.dispatch('dblclick');
  assert.equal(outlineHandle.getAttribute('aria-valuenow'), '210');
  assert.equal(reader.style.getPropertyValue('--reader-outline-w'), '210px');
  assert.equal(stored().outline, 210);
  // Hiding the contents hides only the outline handle.
  const toggle = page.node.byClass('doc-outline-toggle')[0];
  toggle.dispatch('click');
  assert.match(reader.getAttribute('class'), /is-outline-hidden/);
  assert.equal(outlineHandle.hidden, true, 'outline handle hidden while contents are hidden');
  assert.ok(outlineHandle.hasAttribute('hidden'));
  assert.notEqual(annotationsHandle.hidden, true);
  toggle.dispatch('click');
  assert.equal(outlineHandle.hidden, false);
  assert.ok(!outlineHandle.hasAttribute('hidden'));
  // No inline style attribute anywhere in the serialized page markup.
  const html = toHtml(page.node);
  assert.doesNotMatch(html, /\sstyle=/, 'no style attribute in serialized markup');
  page.destroy();
  console.log('methodology handles: a11y, clamp, keyboard, drag, dblclick reset, hidden outline passed');
}
// ---- findings 1+2: breakpoint budgets only a shown outline; preferred
// widths survive a narrow opening and are restored on widening ------------
{
  const mqListeners = [];
  globalThis.matchMedia = (query) => ({
    media: query, get matches() { return globalThis.innerWidth >= 1180; },
    addEventListener: (type, fn) => { if (type === 'change') mqListeners.push(fn); },
    removeEventListener: (type, fn) => { const i = mqListeners.indexOf(fn); if (i >= 0) mqListeners.splice(i, 1); },
  });
  const fireMq = () => mqListeners.slice().forEach(fn => fn({matches: globalThis.innerWidth >= 1180}));
  globalThis.innerWidth = 1150;
  dom.localStorage.setItem(STORE_KEY, JSON.stringify({outline: 480, annotations: 640}));
  const ctx = {project: 'ppo', arg: 'DOC-0003', params: new URLSearchParams(), api: async () => ({data: methodologyEnv()})};
  const page = new MethodologyDocPage(ctx);
  document.body.append(page.node);
  await page.load();
  await settle(6);
  const reader = page.node.byClass('doc-reader')[0];
  const [outlineHandle, annotationsHandle] = page.node.byClass('reader-resize-handle');
  // At 1150px the 2-column layout shows no outline track, so the clamp
  // must not budget 480px for it: annotations keep their full 640 max
  // (old code reported max 280 here).
  assert.equal(outlineHandle.hidden, true, 'outline handle hidden below the 1180px breakpoint');
  assert.ok(outlineHandle.hasAttribute('hidden'));
  assert.equal(annotationsHandle.getAttribute('aria-valuemax'), '640', 'annotations max ignores the invisible outline');
  assert.equal(annotationsHandle.getAttribute('aria-valuenow'), '640');
  // Narrow further: the applied width clamps, but the preferred (stored)
  // width is not discarded for this page load.
  globalThis.innerWidth = 1000;
  fireMq();
  page._syncReaderResize();
  assert.equal(annotationsHandle.getAttribute('aria-valuenow'), '568', 'applied width clamps at 1000px');
  assert.deepEqual(stored(), {outline: 480, annotations: 640}, 'relayout does not persist the clamp');
  // Widen past the breakpoint (via the matchMedia listener): the outline
  // track returns and preferred widths are restored without a reload.
  globalThis.innerWidth = 1600;
  fireMq();
  await settle();
  assert.equal(outlineHandle.hidden, false, 'outline handle shown at/above 1180px');
  assert.ok(!outlineHandle.hasAttribute('hidden'));
  assert.equal(outlineHandle.getAttribute('aria-valuenow'), '480');
  assert.equal(annotationsHandle.getAttribute('aria-valuenow'), '640', 'preferred annotations restored on widening');
  assert.deepEqual(stored(), {outline: 480, annotations: 640});
  page.destroy();
  delete globalThis.matchMedia;
  globalThis.innerWidth = 1400;
  console.log('findings 1+2: breakpoint budget + preferred widths survive narrow open passed');
}
// ---- finding 3: a headingless document gets no outline track/handle ------
{
  globalThis.innerWidth = 1440;
  dom.localStorage.setItem(STORE_KEY, JSON.stringify({outline: 480, annotations: 640}));
  const env = {...methodologyEnv(), html: '<p>Just a paragraph, no headings.</p>'};
  const ctx = {project: 'ppo', arg: 'DOC-0003', params: new URLSearchParams(), api: async () => ({data: env})};
  const page = new MethodologyDocPage(ctx);
  document.body.append(page.node);
  await page.load();
  await settle(6);
  const reader = page.node.byClass('doc-reader')[0];
  assert.match(reader.getAttribute('class'), /is-no-outline/, 'headingless reader is marked is-no-outline');
  const handles = page.node.byClass('reader-resize-handle');
  assert.equal(handles.length, 1, 'no outline handle is emitted without an outline');
  assert.equal(handles[0].getAttribute('data-resize-target'), 'annotations');
  assert.equal(handles[0].getAttribute('aria-valuenow'), '640');
  assert.equal(handles[0].getAttribute('aria-valuemax'), '640');
  page.destroy();
  globalThis.innerWidth = 1400;
  console.log('finding 3: headingless document has no outline handle/track passed');
}
// ---- finding 4: a handle never passes its own aria-valuemax, and never
// changes the other column's preferred width -------------------------------
{
  globalThis.innerWidth = 1400;
  dom.localStorage.setItem(STORE_KEY, JSON.stringify({outline: 160, annotations: 600}));
  const ctx = {project: 'ppo', arg: 'DOC-0003', params: new URLSearchParams(), api: async () => ({data: methodologyEnv()})};
  const page = new MethodologyDocPage(ctx);
  document.body.append(page.node);
  await page.load();
  await settle(6);
  const [outlineHandle, annotationsHandle] = page.node.byClass('reader-resize-handle');
  assert.equal(annotationsHandle.getAttribute('aria-valuenow'), '600');
  // budget = 1400-420-24 = 956; outline max = 956-600 = 356.
  assert.equal(outlineHandle.getAttribute('aria-valuemax'), '356');
  outlineHandle.dispatch('keydown', {key: 'End'});
  assert.equal(outlineHandle.getAttribute('aria-valuenow'), '356');
  assert.deepEqual(stored(), {outline: 356, annotations: 600});
  // Right must not widen past 356 by shrinking annotations (old code
  // reached 349-> posted 584 for annotations on a wider budget).
  outlineHandle.dispatch('keydown', {key: 'ArrowRight'});
  assert.equal(outlineHandle.getAttribute('aria-valuenow'), '356', 'outline stays at its announced max');
  assert.equal(annotationsHandle.getAttribute('aria-valuenow'), '600');
  assert.deepEqual(stored(), {outline: 356, annotations: 600}, 'other column preferred unchanged');
  page.destroy();
  console.log('finding 4: handle respects its own max and the other preferred passed');
}
// ---- finding 5: a failed reload leaves the mounted handles consistent ----
{
  globalThis.innerWidth = 1400;
  dom.localStorage.setItem(STORE_KEY, JSON.stringify({outline: 210, annotations: 368}));
  let fail = false;
  const ctx = {project: 'ppo', arg: 'DOC-0003', params: new URLSearchParams(), api: async () => { if (fail) throw new Error('forced reload failure'); return {data: methodologyEnv()}; }};
  const page = new MethodologyDocPage(ctx);
  document.body.append(page.node);
  await page.load();
  await settle(6);
  const reader = page.node.byClass('doc-reader')[0];
  const [outlineHandle] = page.node.byClass('reader-resize-handle');
  fail = true;
  await assert.rejects(page.reload(), /forced reload failure/);
  fail = false;
  // The old handle is still mounted: keys move it and its aria value and
  // the reader CSS var agree (old code moved the CSS var only).
  const before = Number(outlineHandle.getAttribute('aria-valuenow'));
  outlineHandle.dispatch('keydown', {key: 'ArrowRight'});
  assert.equal(Number(outlineHandle.getAttribute('aria-valuenow')), before + 16, 'aria follows the key after a failed reload');
  assert.equal(reader.style.getPropertyValue('--reader-outline-w'), `${before + 16}px`, 'CSS var agrees with aria after a failed reload');
  // Pointer capture still resolves to the mounted handle.
  outlineHandle.dispatch('pointerdown', {button: 0, pointerId: 9, clientX: 500, preventDefault() {}});
  assert.ok(outlineHandle.hasPointerCapture?.(9) || outlineHandle.pointerCaptures?.has(9), 'pointer capture on the mounted handle after a failed reload');
  outlineHandle.dispatch('pointerup', {pointerId: 9});
  // A successful reload replaces the nodes: the old handle is now inert
  // and cannot move the new reader.
  await page.reload();
  await settle(6);
  const [newOutlineHandle] = page.node.byClass('reader-resize-handle');
  assert.notEqual(newOutlineHandle, outlineHandle, 'reload mounted a new handle');
  const newBefore = Number(newOutlineHandle.getAttribute('aria-valuenow'));
  const oldBefore = Number(outlineHandle.getAttribute('aria-valuenow'));
  outlineHandle.dispatch('keydown', {key: 'ArrowRight'});
  assert.equal(Number(newOutlineHandle.getAttribute('aria-valuenow')), newBefore, 'detached handle does not move the new reader');
  assert.equal(Number(outlineHandle.getAttribute('aria-valuenow')), oldBefore, 'detached handle does not move itself');
  page.destroy();
  console.log('finding 5: failed reload keeps handles consistent; replaced handles inert passed');
}
// ---- finding 6: lost capture / blur / hidden page all end the drag -------
{
  globalThis.innerWidth = 1400;
  dom.localStorage.setItem(STORE_KEY, JSON.stringify({outline: 210, annotations: 368}));
  const ctx = {project: 'ppo', arg: 'DOC-0003', params: new URLSearchParams(), api: async () => ({data: methodologyEnv()})};
  const page = new MethodologyDocPage(ctx);
  document.body.append(page.node);
  await page.load();
  await settle(6);
  const reader = page.node.byClass('doc-reader')[0];
  const [, annotationsHandle] = page.node.byClass('reader-resize-handle');
  const startDrag = () => annotationsHandle.dispatch('pointerdown', {button: 0, pointerId: 5, clientX: 1000, preventDefault() {}});
  startDrag();
  assert.match(reader.getAttribute('class'), /is-resizing/);
  annotationsHandle.dispatch('lostpointercapture', {pointerId: 5});
  assert.doesNotMatch(reader.getAttribute('class'), /is-resizing/, 'lostpointercapture ends the drag');
  const frozen = annotationsHandle.getAttribute('aria-valuenow');
  annotationsHandle.dispatch('pointermove', {clientX: 900});
  assert.equal(annotationsHandle.getAttribute('aria-valuenow'), frozen, 'no movement after lost capture');
  startDrag();
  assert.match(reader.getAttribute('class'), /is-resizing/);
  annotationsHandle.dispatch('pointermove', {clientX: 990});
  dom.fireWindow('blur');
  assert.doesNotMatch(reader.getAttribute('class'), /is-resizing/, 'window blur ends the drag');
  assert.equal(stored().annotations, Number(annotationsHandle.getAttribute('aria-valuenow')), 'a drag ended by blur stores its width');
  startDrag();
  assert.match(reader.getAttribute('class'), /is-resizing/);
  document.hidden = true;
  dom.fireDocument('visibilitychange');
  assert.doesNotMatch(reader.getAttribute('class'), /is-resizing/, 'visibilitychange to hidden ends the drag');
  document.hidden = false;
  page.destroy();
  console.log('finding 6: lostpointercapture/blur/visibilitychange end the drag passed');
}
// ---- finding 7: a malformed saved width never throws ----------------------
{
  assert.deepEqual(
    clampReaderWidths({outline: {toString: null}, annotations: 368}, 1400, true),
    {outline: 210, annotations: 368},
    'object width falls back to the default without throwing');
  assert.deepEqual(
    clampReaderWidths({outline: '480', annotations: null}, 1400, true),
    {outline: 210, annotations: 368},
    'non-number widths fall back to the defaults');
  globalThis.innerWidth = 1400;
  dom.localStorage.setItem(STORE_KEY, '{"outline":{"toString":null},"annotations":368}');
  const ctx = {project: 'ppo', arg: 'DOC-0003', params: new URLSearchParams(), api: async () => ({data: methodologyEnv()})};
  const page = new MethodologyDocPage(ctx);
  document.body.append(page.node);
  await page.load();
  await settle(6);
  const reader = page.node.byClass('doc-reader')[0];
  assert.ok(reader, 'document renders with a malformed saved width');
  const [, annotationsHandle] = page.node.byClass('reader-resize-handle');
  assert.equal(annotationsHandle.getAttribute('aria-valuenow'), '368');
  page.destroy();
  console.log('finding 7: malformed saved width is ignored, document renders passed');
}
// ---- the outline state an older build saved under its own key is read once ----
{
  globalThis.innerWidth = 1400;
  dom.localStorage.removeItem('expnote.research.doc.outlineHidden.methodology');
  dom.localStorage.setItem('expnote.research.discuss.doc.outlineHidden', 'true');
  const ctx = {project: 'ppo', arg: 'DOC-0003', params: new URLSearchParams(), api: async () => ({data: methodologyEnv()})};
  const page = new MethodologyDocPage(ctx);
  document.body.append(page.node);
  await page.load();
  await settle(6);
  assert.match(page.node.byClass('doc-reader')[0].getAttribute('class'), /is-outline-hidden/, 'the old key still hides the outline');
  assert.equal(dom.localStorage.getItem('expnote.research.doc.outlineHidden.methodology'), 'true');
  assert.equal(dom.localStorage.getItem('expnote.research.discuss.doc.outlineHidden'), null, 'the old key goes');
  page.destroy();
  console.log('legacy methodology outline key read once passed');
}
// ---- CSS: panel shrink rules and the resizable grid -------------------------
{
  const cssPath = process.env.RESEARCH_STATIC
    ? join(process.env.RESEARCH_STATIC, 'research.css')
    : new URL('../../../expnote/research/static/research.css', import.meta.url).pathname;
  const css = readFileSync(cssPath, 'utf8');
  const shrinkAt = css.indexOf('The panel, its list and its cards are grid items');
  assert.ok(shrinkAt >= 0, 'annotation shrink block present');
  const block = css.slice(shrinkAt, shrinkAt + 1800);
  assert.match(block, /min-width: 0/, 'panel descendants can shrink');
  assert.match(block, /overflow-wrap: anywhere/, 'long words wrap');
  assert.match(css, /\.annotation-panel \.chip \{ white-space: normal;/, 'nowrap chips (reply refs, authors) wrap inside the panel');
  assert.match(block, /:is\(pre, \.katex-display[^}]*overflow-x: auto/, 'wide code/KaTeX scrolls in its own box');
  assert.match(css, /grid-template-columns: var\(--reader-outline-w, 210px\) 12px minmax\(var\(--reader-main-min, 420px\), 1fr\) 12px var\(--reader-annotations-w, 368px\)/, 'outline var drives the 3-column grid');
  assert.match(css, /grid-template-columns: minmax\(var\(--reader-main-min, 420px\), 1fr\) 12px var\(--reader-annotations-w, 368px\)/, 'annotations var drives the 2-column grid');
  assert.match(css, /cursor: col-resize/, 'handles use the col-resize cursor');
  assert.match(css, /\.reader-resize-handle\.is-outline\[hidden\][^}]*display: none|\.doc-reader[^}]*\.reader-resize-handle[^}]*\[hidden\][^}]*display: none/, 'a hidden handle can never display (specificity beats the desktop display:block)');
  assert.match(css, /\.doc-reader\.is-resizable\.is-no-outline[^}]*grid-template-columns: minmax\(var\(--reader-main-min, 420px\), 1fr\) 12px var\(--reader-annotations-w/, 'headingless resizable reader uses the 2-track template');
  console.log('css: shrink rules + resizable grid passed');
}
console.log('ok');
