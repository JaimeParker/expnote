import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {Element_, installDom, walk} from './dom_shim.mjs';
import {renderMermaidPanel} from '/research/mermaid-view.js';

const dom = installDom();
let loadCount = 0;
const empty = renderMermaidPanel({
  diagrams:[],
  loadMermaid:async () => { loadCount++; throw new Error('must not load'); },
});
assert.match(empty.textContent, /expnote discuss diagram set/);
assert.equal(loadCount, 0);
assert.equal(empty.isFullscreen(), false);
empty.setFullscreen(false);

let renderSource = '';
let renderedSvg = true;
const mermaid = {
  initialize(config) {
    assert.deepEqual(config, {
      startOnLoad:false,
      securityLevel:'strict',
      htmlLabels:false,
      flowchart:{
        htmlLabels:false,
        useMaxWidth:false,
        subGraphTitleMargin:{top:8, bottom:20},
      },
    });
  },
  async render(_id, source) {
    renderSource = source;
    if (!renderedSvg) throw new Error('bad diagram syntax');
    return {svg:'<svg />'};
  },
};
globalThis.CSSStyleSheet = class {
  replaceSync(text) { this.text = text; globalThis.lastMermaidSheet = this; }
};
globalThis.DOMParser = class {
  parseFromString() {
    const svg = new Element_('svg');
    svg.setAttribute('viewBox', '10 20 800 400');
    svg.setAttribute('width', '800');
    svg.setAttribute('height', '400');
    svg.setAttribute('style', 'fill: black');
    const style = new Element_('style');
    style.textContent = '.node { fill: red; } @import url(https://bad.invalid/x); .edge { stroke: url(http://bad.invalid); }';
    const group = new Element_('g');
    group.setAttribute('style', 'fill: red; stroke: blue; background: url(http://bad.invalid)');
    const label = new Element_('text');
    label.setAttribute('style', 'color: green; font-size: 14px');
    group.append(label);
    svg.append(style, group);
    return {
      documentElement:svg,
      querySelector:() => null,
      querySelectorAll:selector => svg.querySelectorAll(selector),
    };
  }
};

const state = {};
const copied = [];
const toasted = [];
const diagrams = [
  {
    diagram_id:'flow:first', slug:'first', title:'First flow',
    mermaid:'%%{init: {"securityLevel":"loose","flowchart":{"htmlLabels":true}}}%%\nflowchart TD\n  A[Start] --> B[End]\n',
    round_no:1, version:2, summary:'First summary',
  },
  {
    diagram_id:'flow:second', slug:'second', title:'Second flow',
    mermaid:'---\nconfig:\n  securityLevel: loose\n  htmlLabels: true\n---\nflowchart LR\n  A[Start] --> B[End]\n',
    round_no:null, version:1,
  },
];
const view = renderMermaidPanel({
  diagrams,
  state,
  onCopyMermaid:async source => copied.push(source),
  onToast:message => toasted.push(message),
  loadMermaid:async () => { loadCount++; return mermaid; },
});
await new Promise(resolve => setTimeout(resolve, 0));
assert.equal(loadCount, 1);
assert.equal(renderSource, 'flowchart TD\n  A[Start] --> B[End]\n');
assert.equal(view.byClass('mermaid-selector').length, 1);
assert.match(view.textContent, /First flow/);
assert.equal(state.selectedId, 'flow:first');
assert.equal(view.byClass('mermaid-canvas').length, 1);

const host = view.byClass('mermaid-stage')[0];
const shadow = host.shadowRoot;
assert.ok(shadow);
assert.equal(shadow.adoptedStyleSheets.length, 1);
assert.match(globalThis.lastMermaidSheet.text, /:host/);
assert.match(globalThis.lastMermaidSheet.text, /\.node \{ fill: red; \}/);
assert.doesNotMatch(globalThis.lastMermaidSheet.text, /@import|url\(|http:/i);
const svg = shadow.byTag('svg')[0];
assert.equal(svg.getAttribute('width'), null);
assert.equal(svg.getAttribute('height'), null);
assert.equal(svg.getAttribute('style'), null);
const group = shadow.byTag('g')[0];
assert.equal(group.getAttribute('style'), null);
assert.equal(group.getAttribute('fill'), 'red');
assert.equal(group.getAttribute('stroke'), 'blue');
assert.equal(group.getAttribute('background'), null);
assert.equal(shadow.byTag('text')[0].getAttribute('fill'), 'green');
assert.equal(shadow.byTag('text')[0].getAttribute('font-size'), '14px');
walk(shadow, node => {
  if (node.nodeType === 1) assert.equal(node.getAttribute('style'), null);
});
assert.doesNotMatch(renderSource, /htmlLabels|securityLevel/);

const canvas = view.byClass('mermaid-canvas')[0];
canvas.clientWidth = 1000;
canvas.clientHeight = 500;
const resizeObserver = dom.resizeObservers.find(observer => observer.targets.has(canvas));
assert.ok(resizeObserver);
dom.resize(canvas);
const viewBox = () => svg.getAttribute('viewBox').split(/\s+/).map(Number);
let fit = viewBox();
assert.ok(Math.abs(fit[2] / fit[3] - 2) < 0.01);
const buttons = view.byTag('button');
const button = text => buttons.find(item => item.textContent === text);
button('+').dispatch('click');
assert.notEqual(viewBox().join(' '), fit.join(' '));
button('Fit').dispatch('click');
assert.equal(viewBox().join(' '), fit.join(' '));
button('100%').dispatch('click');
assert.equal(viewBox()[2], 1000);
assert.equal(viewBox()[3], 500);
button('Fit').dispatch('click');
fit = viewBox();
let embeddedWheelPrevented = false;
canvas.dispatch('wheel', {deltaY:-10, preventDefault:() => { embeddedWheelPrevented = true; }});
assert.equal(embeddedWheelPrevented, false);
canvas.dispatch('wheel', {deltaY:-10, ctrlKey:true, preventDefault:() => { embeddedWheelPrevented = true; }});
assert.equal(embeddedWheelPrevented, true);
button('Fit').dispatch('click');
fit = viewBox();
canvas.dispatch('pointerdown', {pointerId:1, button:0, clientX:100, clientY:100});
canvas.dispatch('pointermove', {pointerId:1, clientX:120, clientY:130});
canvas.dispatch('pointerup', {pointerId:1});
assert.ok(viewBox()[0] < fit[0]);
assert.ok(viewBox()[1] < fit[1]);
assert.ok(!(canvas.getAttribute('class') || '').includes('is-panning'));
const zoomBeforeResize = viewBox();
const oldCenter = [zoomBeforeResize[0] + zoomBeforeResize[2] / 2, zoomBeforeResize[1] + zoomBeforeResize[3] / 2];
canvas.clientWidth = 800;
canvas.clientHeight = 800;
dom.resize(canvas);
assert.ok(Math.abs(viewBox()[0] + viewBox()[2] / 2 - oldCenter[0]) < 0.01);
assert.ok(Math.abs(viewBox()[1] + viewBox()[3] / 2 - oldCenter[1]) < 0.01);

const sourceButton = button('Source');
sourceButton.dispatch('click');
assert.equal(view.byClass('mermaid-source-panel')[0].hidden, false);
assert.equal(view.byTag('code').at(-1).textContent, diagrams[0].mermaid);
button('Copy Mermaid').dispatch('click');
await new Promise(resolve => setTimeout(resolve, 0));
assert.deepEqual(copied, [diagrams[0].mermaid]);
assert.deepEqual(toasted, ['Mermaid 已复制']);

const selector = view.byClass('mermaid-selector')[0];
selector.value = 'flow:second';
selector.dispatch('change');
await new Promise(resolve => setTimeout(resolve, 0));
assert.equal(state.selectedId, 'flow:second');
assert.equal(renderSource, 'flowchart LR\n  A[Start] --> B[End]\n');
assert.match(view.textContent, /Second flow/);

const fullscreen = button('Fullscreen');
fullscreen.dispatch('click');
assert.equal(view.isFullscreen(), true);
assert.equal(state.fullscreen, true);
let prevented = false;
canvas.dispatch('wheel', {deltaY:-10, preventDefault:() => { prevented = true; }});
assert.equal(prevented, true);
fullscreen.dispatch('click');
assert.equal(view.isFullscreen(), false);
assert.equal(state.fullscreen, false);

renderedSvg = false;
selector.value = 'flow:first';
selector.dispatch('change');
await new Promise(resolve => setTimeout(resolve, 0));
assert.match(view.byClass('mermaid-status-note')[0].textContent, /bad diagram syntax/);
assert.equal(view.byClass('mermaid-source-panel')[0].hidden, false);
view.destroy();
assert.equal(resizeObserver.disconnected, true);

renderedSvg = true;
const attachShadow = Element_.prototype.attachShadow;
Element_.prototype.attachShadow = undefined;
const fallback = renderMermaidPanel({
  diagrams:[diagrams[0]],
  loadMermaid:async () => mermaid,
});
await new Promise(resolve => setTimeout(resolve, 0));
assert.equal(fallback.byClass('mermaid-stage')[0].byTag('svg').length, 1);
fallback.destroy();
Element_.prototype.attachShadow = attachShadow;

const discussionSource = await readFile(
  new URL('../../../expnote/research/static/discussions.js', import.meta.url),
  'utf8',
);
const tabChange = discussionSource.indexOf("if (next !== 'map')");
assert.ok(tabChange >= 0);
assert.ok(discussionSource.indexOf('mapFullscreenControl?.setFullscreen(false)', tabChange)
  < discussionSource.indexOf('mermaidFullscreenControl?.setFullscreen(false)', tabChange));
const escape = discussionSource.indexOf("if (e.key === 'Escape')");
assert.ok(discussionSource.indexOf('if (uiState.peek)', escape)
  < discussionSource.indexOf('mapFullscreenControl?.isFullscreen()', escape));
assert.ok(discussionSource.indexOf('mapFullscreenControl?.isFullscreen()', escape)
  < discussionSource.indexOf('mermaidFullscreenControl?.isFullscreen()', escape));
