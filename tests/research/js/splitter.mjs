// The shared separator (splitter.js) and its two non-reader users: the image-review
// divider and the benchmark column handles. The reader columns: reader_resize.mjs.
// usage: RESEARCH_STATIC=<static dir> node --import ./register.mjs splitter.mjs
import assert from 'node:assert/strict';
import {Element_, installDom} from './dom_shim.mjs';
const dom = installDom();
const {splitter} = await import('/research/splitter.js');
const {paneDivider} = await import('/research/image-viewer.js');
const {BenchmarkPage} = await import('/research/runs/benchmark-page.js');
const {setLang} = await import('/research/i18n-research.js');
setLang('en');
const aria = (node) => ['aria-valuemin', 'aria-valuemax', 'aria-valuenow'].map((name) => node.getAttribute(name));
const classes = (node) => (node.getAttribute('class') || '').split(/\s+/);

// ---- the handle: role, keys, drag saved at its end, reset, inert when disabled ----
{
  let width = 200, saves = 0, on = true;
  const drags = [];
  const node = new Element_('div');
  const handle = splitter(node, {
    value: () => width, set: (v) => { width = Math.max(100, Math.min(400, Math.round(v))); },
    min: 100, max: () => 400, sign: -1, step: 10, shiftStep: 30,
    save: () => { saves += 1; }, reset: () => 250, enabled: () => on, onDrag: (d) => drags.push(d),
  });
  assert.deepEqual(['role', 'tabindex', 'aria-orientation'].map((a) => node.getAttribute(a)), ['separator', '0', 'vertical']);
  handle.sync();
  assert.deepEqual(aria(node), ['100', '400', '200']);
  // sign -1: Left grows the value, Right shrinks it; Shift takes the bigger step.
  node.dispatch('keydown', {key: 'ArrowLeft'});
  assert.equal(width, 210);
  node.dispatch('keydown', {key: 'ArrowRight', shiftKey: true});
  assert.equal(width, 180);
  assert.equal(node.getAttribute('aria-valuenow'), '180', 'a key syncs aria');
  node.dispatch('keydown', {key: 'PageUp'});
  assert.equal(width, 180, 'no pageStep: Page keys do nothing');
  node.dispatch('keydown', {key: 'End'});
  assert.equal(width, 400);
  node.dispatch('keydown', {key: 'Home'});
  assert.equal(width, 100);
  assert.equal(saves, 4, 'each key that moved saves');
  // A drag moves on every pointer move and saves once, at its end.
  node.dispatch('pointerdown', {button: 0, pointerId: 3, clientX: 500});
  assert.ok(node.pointerCaptures.has(3) && classes(node).includes('is-dragging'));
  node.dispatch('pointermove', {clientX: 450});
  node.dispatch('pointermove', {clientX: 420});
  assert.equal(width, 180, 'sign -1: dragging left grows');
  assert.equal(saves, 4, 'no save while dragging');
  node.dispatch('pointerup', {pointerId: 3});
  assert.equal(saves, 5);
  assert.ok(!node.pointerCaptures.has(3) && !classes(node).includes('is-dragging'));
  assert.deepEqual(drags, [true, false]);
  // A press without a move, or a secondary button, saves nothing.
  node.dispatch('pointerdown', {button: 0, pointerId: 4, clientX: 500});
  node.dispatch('pointerup', {pointerId: 4});
  node.dispatch('pointerdown', {button: 2, pointerId: 5, clientX: 500});
  node.dispatch('pointermove', {clientX: 300});
  assert.equal(saves, 5);
  assert.equal(width, 180);
  // A page that is hidden ends the drag and saves it.
  node.dispatch('pointerdown', {button: 0, pointerId: 6, clientX: 500});
  node.dispatch('pointermove', {clientX: 490});
  document.hidden = true;
  dom.fireDocument('visibilitychange');
  document.hidden = false;
  assert.equal(saves, 6);
  node.dispatch('pointermove', {clientX: 300});
  assert.equal(width, 190, 'no movement after the drag ended');
  node.dispatch('dblclick');
  assert.equal(width, 250);
  // Disabled (a replaced or hidden handle): keys, presses and double-clicks do nothing.
  on = false;
  node.dispatch('keydown', {key: 'Home'});
  node.dispatch('dblclick');
  node.dispatch('pointerdown', {button: 0, pointerId: 7, clientX: 500});
  node.dispatch('pointermove', {clientX: 300});
  assert.equal(width, 250);
  console.log('splitter: keys, drag saved at its end, reset, disabled passed');
}

// ---- image review: the image pane keeps 35-65% of the layout ----------------------
{
  const layout = new Element_('div');
  layout.getBoundingClientRect = () => ({left: 0, right: 1000, width: 1000, top: 0, bottom: 600, height: 600});
  const divider = paneDivider(layout);
  assert.equal(divider.getAttribute('aria-label'), 'Image pane width');
  assert.deepEqual(aria(divider), ['35', '65', '50']);
  divider.dispatch('keydown', {key: 'ArrowLeft'});
  assert.equal(layout.style.getPropertyValue('--image-share'), '54%', 'Left widens the image pane');
  divider.dispatch('keydown', {key: 'End'});
  assert.equal(divider.getAttribute('aria-valuenow'), '65');
  divider.dispatch('pointerdown', {button: 0, pointerId: 1, clientX: 500});
  divider.dispatch('pointermove', {clientX: 600});
  assert.equal(layout.style.getPropertyValue('--image-share'), '40%', 'the image pane is the room right of the pointer');
  divider.dispatch('pointermove', {clientX: 900});
  assert.equal(divider.getAttribute('aria-valuenow'), '35', 'never below 35%');
  divider.dispatch('pointerup', {pointerId: 1});
  console.log('image review divider: 35-65% by key and drag passed');
}

// ---- benchmark columns: keyboard and drag, stored once a change is over -------------
{
  const page = Object.create(BenchmarkPage.prototype);
  Object.assign(page, {widths: {task: null, algo: {}}, algos: [{id: 'a'}], applyWidths() {}, resizers: []});
  const task = new Element_('span'); task.setAttribute('data-col', 'task');
  const algo = new Element_('span'); algo.setAttribute('data-col', 'algo'); algo.setAttribute('data-algo-id', 'a');
  const resizers = [task, algo].map((handle) => page.columnResizer(handle, 'BM-1'));
  const saved = () => JSON.parse(dom.localStorage.getItem('expnote.research.benchmark.colWidths.BM-1'));
  assert.deepEqual(aria(task), ['100', null, '220'], 'no maximum: no aria-valuemax');
  task.dispatch('keydown', {key: 'ArrowRight'});
  assert.equal(page.widths.task, 236);
  assert.deepEqual(saved(), {task: 236, algo: {}});
  algo.dispatch('pointerdown', {button: 0, pointerId: 2, clientX: 300});
  algo.dispatch('pointermove', {clientX: 200});
  assert.equal(page.widths.algo.a, 60, 'never below the minimum');
  assert.deepEqual(saved().algo, {}, 'a drag stores nothing until it ends');
  algo.dispatch('pointerup', {pointerId: 2});
  assert.deepEqual(saved(), {task: 236, algo: {a: 60}});
  // Teardown mid-drag ends it.
  page.resizers = resizers;
  task.dispatch('pointerdown', {button: 0, pointerId: 8, clientX: 0});
  page.endDrags();
  assert.ok(!classes(task).includes('is-dragging'));
  console.log('benchmark columns: keys and drag stored at the end passed');
}
// ---- benchmark widths an older build saved are read once, then live in the view store ----
{
  const {loadWidths} = await import('/research/runs/benchmark-page.js');
  dom.localStorage.setItem('expnote:benchmarkColWidths:BM-2', JSON.stringify({task: 300, algo: {a: 90}}));
  assert.deepEqual(loadWidths('BM-2'), {task: 300, algo: {a: 90}});
  assert.equal(dom.localStorage.getItem('expnote:benchmarkColWidths:BM-2'), null, 'the old key goes');
  assert.deepEqual(JSON.parse(dom.localStorage.getItem('expnote.research.benchmark.colWidths.BM-2')), {task: 300, algo: {a: 90}});
  assert.deepEqual(loadWidths('BM-3'), {task: null, algo: {}});
  console.log('benchmark widths: the old key is read once passed');
}
console.log('ok');
