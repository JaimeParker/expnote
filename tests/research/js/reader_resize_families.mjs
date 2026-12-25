// Resizable reader columns per page family: each family's `static readerResize`
// declares its store key, breakpoints and column numbers, and the handles, the
// clamp and the stored widths follow them.
// usage: RESEARCH_STATIC=<static dir> node --import ./register.mjs reader_resize_families.mjs
import assert from 'node:assert/strict';
import {Element_, Text_, installDom} from './dom_shim.mjs';
const dom = installDom();
Object.defineProperty(Element_.prototype, 'parentElement', {configurable: true, get() { return this.parentNode; }});
Object.defineProperty(Text_.prototype, 'parentElement', {configurable: true, get() { return this.parentNode; }});
globalThis.MutationObserver = class { observe() {} disconnect() {} };
globalThis.IntersectionObserver = class { observe() {} disconnect() {} };
globalThis.getComputedStyle = () => ({display: 'block', visibility: 'visible', userSelect: 'auto'});
globalThis.innerWidth = 1400; globalThis.innerHeight = 900;
document.compatMode = 'CSS1Compat';

const {DocPage, DOCUMENT_READER_RESIZE, clampReaderWidths} = await import('/research/doc-page.js');
const {MethodologyDocPage} = await import('/research/discussions.js');
const {PlanDocPage, ResultDocPage} = await import('/research/pages.js');
const {SqliteDocPage} = await import('/research/runs/doc-page.js');
const {setLang} = await import('/research/i18n-research.js');
setLang('en');

const ctx = {project: 'mockid', arg: 'X-1', params: new URLSearchParams()};
const stored = (key) => JSON.parse(dom.localStorage.getItem(`expnote.research.${key}`));
// A page of `Page` with its two handles mounted on a reader `readerWidth` wide,
// in a viewport `viewport` wide.
function mounted(Page, {viewport, readerWidth, hasOutline = true}) {
  globalThis.innerWidth = viewport;
  const reader = new Element_('div');
  reader.clientWidth = readerWidth;
  const page = Object.assign(Object.create(Page.prototype), {
    ctx, opts: {}, destroyed: false, _reader: reader, _readerHasOutline: hasOutline,
    _outlineHidden: false, _readerHandles: {}, _readerWidths: null,
  });
  const handles = {};
  const outline = page._makeReaderResizeHandle('outline', handles);
  const side = page._makeReaderResizeHandle('annotations', handles);
  reader.append(outline, side);
  page._readerHandles = handles;
  page._readerWidths = page._readerWidthsFromStore();
  page._syncReaderResize();
  return {page, reader, outline, side};
}
const widthKeys = () => [...Array(dom.localStorage.length).keys()]
  .map((i) => dom.localStorage.key(i)).filter((k) => k.endsWith('readerWidths'));
const shown = (el) => !el.hidden && !el.hasAttribute('hidden');

// ---- the document family keeps today's numbers --------------------------
{
  assert.deepEqual(
    {...DOCUMENT_READER_RESIZE},
    {
      outlineMinViewport: 1180, sideMinViewport: 0,
      defaults: {outline: 210, annotations: 368},
      min: {outline: 160, annotations: 280, main: 420},
      max: {outline: 480, annotations: 640},
      sideLabelKey: 'core.doc.resizeAnnotations',
    },
  );
  assert.equal(MethodologyDocPage.readerResize.storeKey, 'methodology.readerWidths');
  assert.equal(ResultDocPage.readerResize.storeKey, 'overview.readerWidths');
  for (const Page of [MethodologyDocPage, ResultDocPage]) {
    const {storeKey, ...numbers} = Page.readerResize;
    assert.ok(storeKey);
    assert.deepEqual(numbers, {...DOCUMENT_READER_RESIZE});
  }
  console.log('document family numbers unchanged passed');
}
// ---- the clamp takes the family's numbers --------------------------------
const NARROW = Object.freeze({
  outlineMinViewport: 1500, sideMinViewport: 1300,
  defaults: {outline: 150, annotations: 300}, min: {outline: 100, annotations: 200, main: 500},
  max: {outline: 250, annotations: 400}, sideLabelKey: 'core.doc.resizeAnnotations',
});
{
  assert.deepEqual(clampReaderWidths({}, Infinity, true, true, NARROW), {outline: 150, annotations: 300});
  assert.deepEqual(clampReaderWidths({outline: 1, annotations: 9999}, Infinity, true, true, NARROW), {outline: 100, annotations: 400});
  // 1000 - main 500 - two 12px tracks = 476 for both columns: the side shrinks first.
  assert.deepEqual(clampReaderWidths({outline: 250, annotations: 400}, 1000, true, true, NARROW), {outline: 250, annotations: 226});
  // The side column under the document is not budgeted: the outline keeps its width.
  assert.deepEqual(clampReaderWidths({outline: 250, annotations: 400}, 800, true, false, NARROW), {outline: 250, annotations: 400});
  // Without arguments the document family's numbers apply, as before.
  assert.deepEqual(clampReaderWidths({}, Infinity, true), {outline: 210, annotations: 368});
  console.log('clamp per family passed');
}
// ---- a family's handles follow its numbers and breakpoints ----------------
{
  class NarrowPage extends DocPage { static readerResize = {...NARROW, storeKey: 'test.narrow'}; }
  const below = mounted(NarrowPage, {viewport: 1200, readerWidth: 1000});
  assert.equal(shown(below.outline), false, 'outline handle hidden below outlineMinViewport');
  assert.equal(shown(below.side), false, 'side handle hidden below sideMinViewport');
  assert.equal(below.outline.getAttribute('aria-valuemin'), '100');
  assert.equal(below.side.getAttribute('aria-valuemin'), '200');
  const mid = mounted(NarrowPage, {viewport: 1400, readerWidth: 1000});
  assert.equal(shown(mid.outline), false);
  assert.equal(shown(mid.side), true, 'side handle shown from sideMinViewport');
  // 1000 - 500 - one track = 488, capped at the family max 400.
  assert.equal(mid.side.getAttribute('aria-valuemax'), '400');
  const wide = mounted(NarrowPage, {viewport: 1600, readerWidth: 1000});
  assert.equal(shown(wide.outline), true);
  wide.side.dispatch('dblclick');
  assert.equal(wide.side.getAttribute('aria-valuenow'), '300', 'reset goes to the family default');
  assert.deepEqual(stored('test.narrow'), {outline: 150, annotations: 300});
  console.log('family handles: breakpoints, min, max, reset passed');
}
// ---- plan: the right column (rail and annotations) and an outline from 1800 ----
{
  assert.deepEqual(PlanDocPage.readerResize, {
    storeKey: 'plan.readerWidths', outlineMinViewport: 1800, sideMinViewport: 1100,
    defaults: {outline: 210, annotations: 480}, min: {outline: 160, annotations: 360, main: 420},
    max: {outline: 480, annotations: 720}, sideLabelKey: 'core.doc.resizeSide',
  });
  dom.localStorage.clear();
  const mid = mounted(PlanDocPage, {viewport: 1400, readerWidth: 1337});
  assert.equal(shown(mid.outline), false, 'plan outline handle hidden at 1400 (the outline is a fold)');
  assert.equal(shown(mid.side), true);
  assert.equal(mid.side.getAttribute('aria-label'), 'Resize side column');
  assert.equal(mid.side.getAttribute('aria-valuenow'), '480');
  const wide = mounted(PlanDocPage, {viewport: 1800, readerWidth: 1737});
  assert.equal(shown(wide.outline), true, 'plan outline handle shown at 1800');
  assert.equal(wide.outline.getAttribute('aria-valuenow'), '210');
  // 1037 - main 420 - one 12px track = 605, under the 720 cap.
  const tight = mounted(PlanDocPage, {viewport: 1100, readerWidth: 1037});
  assert.equal(tight.side.getAttribute('aria-valuemax'), '605');
  tight.side.dispatch('keydown', {key: 'End'});
  assert.equal(tight.side.getAttribute('aria-valuenow'), '605');
  const below = mounted(PlanDocPage, {viewport: 1000, readerWidth: 937});
  assert.equal(shown(below.side), false, 'one column below 1100: no side handle');
  console.log('plan handles: breakpoints, side label, 605 max passed');
}
{
  // Widths saved on a wide screen are clamped, never rewritten, on a narrow one.
  dom.localStorage.clear();
  dom.localStorage.setItem('expnote.research.plan.readerWidths', JSON.stringify({outline: 300, annotations: 700}));
  const narrow = mounted(PlanDocPage, {viewport: 1100, readerWidth: 1037});
  assert.equal(narrow.reader.style.getPropertyValue('--reader-annotations-w'), '605px');
  narrow.page._syncReaderResize();
  assert.deepEqual(stored('plan.readerWidths'), {outline: 300, annotations: 700});
  globalThis.innerWidth = 1920;
  narrow.reader.clientWidth = 1857;
  narrow.page._syncReaderResize();
  assert.equal(narrow.reader.style.getPropertyValue('--reader-outline-w'), '300px');
  assert.equal(narrow.reader.style.getPropertyValue('--reader-annotations-w'), '700px');
  assert.equal(shown(narrow.outline), true);
  assert.deepEqual(stored('plan.readerWidths'), {outline: 300, annotations: 700});
  console.log('plan widths survive narrow to wide passed');
}
// ---- Runs doc: the reader is the viewport less the 331px Runs sidebar ------
const runsReader = (viewport) => viewport - 331;
{
  assert.deepEqual(SqliteDocPage.readerResize, {
    storeKey: 'runs.readerWidths', outlineMinViewport: 1081, sideMinViewport: 1400,
    defaults: {outline: 200, annotations: 340}, min: {outline: 160, annotations: 280, main: 420},
    max: {outline: 360, annotations: 560}, sideLabelKey: 'core.doc.resizeAnnotations',
  });
  dom.localStorage.clear();
  const narrow = mounted(SqliteDocPage, {viewport: 1000, readerWidth: runsReader(1000)});
  assert.equal(shown(narrow.outline), false, 'one column below 1081: no handles');
  assert.equal(shown(narrow.side), false);
  const atOutline = mounted(SqliteDocPage, {viewport: 1081, readerWidth: runsReader(1081)});
  assert.equal(shown(atOutline.outline), true, 'outline handle from 1081');
  assert.equal(shown(atOutline.side), false, 'annotations under the document below 1400');
  // 750 - main 420 - one track = 318: the annotations under the document take no budget.
  assert.equal(atOutline.outline.getAttribute('aria-valuenow'), '200');
  assert.equal(atOutline.outline.getAttribute('aria-valuemax'), '318');
  const beside = mounted(SqliteDocPage, {viewport: 1400, readerWidth: runsReader(1400)});
  assert.equal(shown(beside.outline), true);
  assert.equal(shown(beside.side), true, 'annotations beside the document from 1400');
  // 1069 - 420 - two tracks = 625: outline 200 leaves the annotations 425 (cap 560).
  assert.equal(beside.side.getAttribute('aria-valuenow'), '340');
  assert.equal(beside.side.getAttribute('aria-valuemax'), '425');
  beside.side.dispatch('keydown', {key: 'End'});
  assert.equal(beside.side.getAttribute('aria-valuenow'), '425');
  assert.deepEqual(stored('runs.readerWidths'), {outline: 200, annotations: 425});
  // Too narrow for both preferences: the annotations shrink first, to their minimum.
  dom.localStorage.setItem('expnote.research.runs.readerWidths', JSON.stringify({outline: 360, annotations: 560}));
  const tight = mounted(SqliteDocPage, {viewport: 1400, readerWidth: runsReader(1400)});
  assert.equal(tight.reader.style.getPropertyValue('--reader-annotations-w'), '280px');
  assert.equal(tight.reader.style.getPropertyValue('--reader-outline-w'), '345px');
  assert.deepEqual(stored('runs.readerWidths'), {outline: 360, annotations: 560});
  console.log('runs handles: breakpoints, reader = viewport - 331 clamp passed');
}
// ---- each family writes only its own key ----------------------------------
{
  const families = {methodology: MethodologyDocPage, result: ResultDocPage, plan: PlanDocPage, runs: SqliteDocPage};
  for (const [name, Page] of Object.entries(families)) {
    dom.localStorage.clear();
    const {side} = mounted(Page, {viewport: 1900, readerWidth: 1800});
    side.dispatch('keydown', {key: 'ArrowLeft'});
    assert.deepEqual(widthKeys(), [`expnote.research.${Page.readerResize.storeKey}`], name);
  }
  console.log('key isolation passed');
}
globalThis.innerWidth = 1400;
console.log('ok');
