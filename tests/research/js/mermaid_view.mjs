import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {Element_, installDom, walk} from './dom_shim.mjs';
import {
  clearMermaidCache,
  mapPaletteToMermaid,
  mermaidConfig,
  mountMarkdownMermaid,
  renderMermaidPanel,
} from '/research/mermaid-view.js';
import {notifyThemeChange, onThemeChange, readThemePalette} from '/research/theme-runtime.js';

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

clearMermaidCache(); // the same diagram and look would otherwise come from the cache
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
// The topic page has no tabs and no map; Esc leaves the diagram's full screen.
const escape = discussionSource.indexOf("e.key !== 'Escape'");
assert.ok(escape >= 0);
assert.ok(discussionSource.indexOf('mermaidControl?.isFullscreen?.()', escape) > escape);
assert.ok(discussionSource.indexOf('mermaidControl.setFullscreen(false)', escape) > escape);

// ---- i18n: switching language relocalizes the viewer chrome in place — the authored
// SVG node, its pan/zoom viewBox and fullscreen state are untouched ------------------
{
  const i18n = await import('/research/i18n-research.js');
  const view2 = renderMermaidPanel({
    diagrams: [diagrams[0]],
    state: {},
    loadMermaid: async () => mermaid,
  });
  document.body.append(view2);
  await new Promise(resolve => setTimeout(resolve, 0));
  const host2 = view2.byClass('mermaid-stage')[0];
  const svgBefore = host2.shadowRoot.byTag('svg')[0];
  assert.ok(svgBefore);
  const canvas2 = view2.byClass('mermaid-canvas')[0];
  canvas2.clientWidth = 1000; canvas2.clientHeight = 500;
  dom.resize(canvas2);
  const btn2 = text => view2.byTag('button').find(item => item.textContent === text);
  btn2('+').dispatch('click');
  const boxBefore = svgBefore.getAttribute('viewBox');
  assert.ok(boxBefore);
  i18n.setLang('zh');
  assert.equal(host2.shadowRoot.byTag('svg')[0], svgBefore, 'authored SVG not rebuilt');
  assert.equal(svgBefore.getAttribute('viewBox'), boxBefore, 'pan/zoom not reset');
  assert.ok(btn2('适中'), 'zh Fit label');
  assert.ok(btn2('全屏'), 'zh fullscreen label');
  assert.ok(btn2('复制 Mermaid 源码'), 'zh copy label');
  assert.equal(btn2('Fit'), undefined);
  btn2('全屏').dispatch('click');
  assert.equal(view2.isFullscreen(), true);
  i18n.setLang('en');
  assert.equal(svgBefore.getAttribute('viewBox'), boxBefore);
  assert.ok(btn2('Exit fullscreen'), 'en exit-fullscreen label follows state');
  i18n.setLang('mixed');
  assert.ok(btn2('退出全屏') === undefined && btn2('Exit fullscreen'), 'mixed falls back to en chrome');
  view2.destroy();
  console.log('mermaid live language switching preserves SVG and pan/zoom passed');
}

// ---- theme: cockpit + light keeps the historical config; every other look adds the base
// theme and the palette, and the two security options never move -------------------------
{
  const html = document.documentElement;
  assert.equal(readThemePalette().isDefault, true);
  assert.deepEqual(mermaidConfig(), {
    startOnLoad:false, securityLevel:'strict', htmlLabels:false,
    flowchart:{htmlLabels:false, useMaxWidth:false, subGraphTitleMargin:{top:8, bottom:20}},
  });
  const palette = {
    preset:'paper', mode:'dark', isDefault:false, bg:'#111', panel:'#222', rule:'#333', ink:'#eee',
    muted:'#999', accent:'#0af', tint:'rgb(1, 2, 3)', fontBody:'Georgia',
  };
  const themed = mermaidConfig(palette);
  assert.equal(themed.theme, 'base');
  assert.equal(themed.securityLevel, 'strict');
  assert.equal(themed.htmlLabels, false);
  assert.equal(themed.flowchart.htmlLabels, false);
  assert.equal(themed.themeVariables.darkMode, true);
  assert.equal(themed.themeVariables.primaryColor, 'rgb(1, 2, 3)');
  assert.deepEqual(mapPaletteToMermaid(palette), themed.themeVariables);
  html.setAttribute('data-preset', 'paper');
  assert.equal(readThemePalette().isDefault, false);
  assert.equal(mermaidConfig().theme, 'base');
  html.removeAttribute('data-preset');
  html.setAttribute('data-theme', 'dark');
  assert.equal(readThemePalette().mode, 'dark');
  assert.equal(mermaidConfig().theme, 'base');
  html.removeAttribute('data-theme');
  assert.equal(mermaidConfig().theme, undefined);
  console.log('mermaid theme config passed');
}

// ---- cache + live theme change: one render per (source, look); a change redraws once
// after the debounce, keeps the zoom, and an unchanged look is served from the cache --------
{
  clearMermaidCache();
  const html = document.documentElement;
  const configs = [];
  let renders = 0;
  const themedMermaid = {
    initialize(config) { configs.push(config); },
    async render() { renders++; return {svg:'<svg />'}; },
  };
  const seen = [];
  const stop = onThemeChange(palette => seen.push(palette.preset));
  notifyThemeChange();
  await new Promise(resolve => setTimeout(resolve, 20));
  const live = renderMermaidPanel({diagrams:[diagrams[1]], loadMermaid:async () => themedMermaid});
  document.body.append(live);
  await new Promise(resolve => setTimeout(resolve, 10));
  assert.equal(renders, 1);
  const stage = live.byClass('mermaid-stage')[0];
  const liveCanvas = live.byClass('mermaid-canvas')[0];
  liveCanvas.clientWidth = 1000; liveCanvas.clientHeight = 500;
  dom.resize(liveCanvas);
  const zoomIn = live.byTag('button').find(item => item.textContent === '+');
  zoomIn.dispatch('click');
  const zoomed = stage.shadowRoot.byTag('svg')[0].getAttribute('viewBox');
  html.setAttribute('data-preset', 'slate');
  notifyThemeChange();
  await new Promise(resolve => setTimeout(resolve, 60));
  assert.equal(renders, 1, 'debounced: nothing yet');
  await new Promise(resolve => setTimeout(resolve, 260));
  assert.equal(renders, 2);
  assert.equal(configs.at(-1).theme, 'base');
  assert.equal(stage.shadowRoot.byTag('svg')[0].getAttribute('viewBox'), zoomed, 'zoom survives');
  html.removeAttribute('data-preset');
  notifyThemeChange();
  await new Promise(resolve => setTimeout(resolve, 320));
  assert.equal(renders, 2, 'back to a look already rendered: from the cache');
  assert.equal(seen.at(-1), 'cockpit');
  stop();
  live.destroy();
  console.log('mermaid theme redraw and cache passed');
}

// ---- Markdown fences: ```mermaid becomes a compact card ------------------------------------
{
  const box = document.createElement('div');
  const pre = document.createElement('pre');
  const code = document.createElement('code');
  code.setAttribute('class', 'language-mermaid');
  code.textContent = 'graph TD; A-->B';
  pre.append(code);
  box.append(pre);
  const panels = mountMarkdownMermaid(box, {loadMermaid:async () => mermaid});
  assert.equal(panels.length, 1);
  assert.equal(box.childNodes.filter(node => node.tagName === 'PRE').length, 0, 'the fence was replaced');
  assert.equal(box.byClass('markdown-mermaid').length, 1);
  assert.equal(panels[0].byClass('mermaid-selector').length, 0);
  assert.equal(panels[0].byClass('mermaid-title').length, 0);
  assert.equal(panels[0].byClass('mermaid-source-panel').length, 1);
  panels[0].destroy();
  console.log('markdown mermaid card passed');
}
