import assert from 'node:assert/strict';
import {Element_, installDom, walk} from './dom_shim.mjs';
import {
  clearMermaidCache,
  estimateDiagramHeight,
  mapPaletteToMermaid,
  mermaidConfig,
  mountMarkdownMermaid,
  renderMermaidPanel,
  toMermaidColor,
} from '/research/mermaid-view.js';
import {MAX_SCALE, MIN_SCALE, ZOOM_IN, clampShift, contentRect, wheelFactor} from '/research/diagram-canvas.js';
import {notifyThemeChange, onThemeChange, readThemePalette} from '/research/theme-runtime.js';

const dom = installDom();
// The vendored panzoom needs a real layout engine; the panel is tested against a stand-in that
// records what it is asked to do (the library itself is exercised in the browser).
Element_.prototype.before = function(...nodes) {
  const parent = this.parentNode;
  nodes.forEach(node => parent.insertBefore(node, this));
};
Element_.prototype.showModal = function() { this.open = true; };
Element_.prototype.close = function() { this.open = false; this.dispatch('close'); };
const pzInstances = [];
function FakePanzoom(elem, options) {
  const emit = () => elem.dispatch('panzoomchange');
  const instance = {
    elem, options:{...options}, destroyed:false,
    scale:options.startScale ?? 1, x:options.startX ?? 0, y:options.startY ?? 0,
    getScale() { return this.scale; },
    getPan() { return {x:this.x, y:this.y}; },
    setOptions(next) { Object.assign(this.options, next); },
    zoomToPoint(scale) { this.scale = scale; emit(); },
    pan(x, y) { this.x = x; this.y = y; emit(); },
    reset() { this.scale = 1; this.x = 0; this.y = 0; emit(); },
    destroy() { this.destroyed = true; },
  };
  pzInstances.push(instance);
  return instance;
}
const loadPanzoom = async () => FakePanzoom;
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
// Copy goes through ui.js copyText, the one clipboard path.
navigator.clipboard.writeText = async source => { copied.push(source); };
const view = renderMermaidPanel({
  diagrams,
  state,
  onToast:message => toasted.push(message),
  loadMermaid:async () => { loadCount++; return mermaid; },
  loadPanzoom,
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
// The authored SVG keeps its own viewBox: zoom and pan are panzoom transforms on the <svg>.
assert.equal(svg.getAttribute('viewBox'), '10 20 800 400');
assert.equal(pzInstances.length, 1);
let pz = pzInstances[0];
assert.equal(pz.elem, svg);
assert.equal(pz.options.canvas, true);
assert.equal(pz.options.touchAction, 'pan-y');
assert.equal(pz.options.minScale, MIN_SCALE);
assert.equal(pz.options.maxScale, MAX_SCALE);
const buttons = view.byTag('button');
const button = text => buttons.find(item => item.textContent === text);
const viewport = shadow.byClass('dc-viewport')[0];
viewport.clientWidth = 1000;
viewport.clientHeight = 500;
button('+').dispatch('click');
assert.equal(pz.scale, ZOOM_IN);
assert.equal(canvas.getAttribute('class').includes('is-zoomed'), true);
assert.equal(pz.options.touchAction, 'none', 'zoomed: the canvas owns touch');
button('−').dispatch('click');
assert.ok(Math.abs(pz.scale - 1) < 1e-9);
assert.equal(pz.options.touchAction, 'pan-y', 'fitted again: vertical swipes scroll the page');
button('+').dispatch('click');
button('Fit').dispatch('click');
assert.equal(pz.scale, 1);
assert.deepEqual(pz.getPan(), {x:0, y:0});
button('100%').dispatch('click'); // one diagram unit per CSS pixel: 800x400 in a 1000x500 box
assert.ok(Math.abs(pz.scale - 0.8) < 1e-9);
button('Fit').dispatch('click');
// Wheel: a plain wheel scrolls the page and hints once; Ctrl/⌘ (pinch) zooms.
let embeddedWheelPrevented = false;
canvas.dispatch('wheel', {deltaY:-10, preventDefault:() => { embeddedWheelPrevented = true; }});
assert.equal(embeddedWheelPrevented, false);
assert.equal(pz.scale, 1);
const hint = view.byClass('diagram-hint')[0];
assert.match(hint.textContent, /scroll to zoom/);
assert.ok(hint.getAttribute('class').includes('is-shown'));
canvas.dispatch('wheel', {deltaY:-10, ctrlKey:true, preventDefault:() => { embeddedWheelPrevented = true; }});
assert.equal(embeddedWheelPrevented, true);
assert.ok(pz.scale > 1);
button('Fit').dispatch('click');
// Keyboard on the canvas: same keys and steps as the image viewer.
assert.equal(canvas.getAttribute('tabindex'), '0');
assert.equal(canvas.getAttribute('role'), 'group');
assert.ok(canvas.getAttribute('aria-label'));
const key = name => { let stopped = false; canvas.dispatch('keydown', {key:name, stopPropagation:() => { stopped = true; }}); return stopped; };
assert.equal(key('+'), true);
assert.equal(pz.scale, ZOOM_IN);
key('-');
assert.ok(Math.abs(pz.scale - 1) < 1e-9);
key('ArrowLeft');
assert.equal(pz.x, 40);
key('ArrowDown');
assert.equal(pz.y, -40);
key('0');
assert.equal(pz.scale, 1);
assert.equal(pz.x, 0);
assert.equal(key('q'), false, 'other keys are left alone');
// Double click returns to Fit.
key('+'); key('+');
canvas.dispatch('dblclick');
assert.equal(pz.scale, 1);
// Panning shows the grab state (panzoom owns the pointer handling).
svg.dispatch('panzoomstart');
assert.ok(canvas.getAttribute('class').includes('is-panning'));
svg.dispatch('panzoomend');
assert.ok(!canvas.getAttribute('class').includes('is-panning'));

// A diagram can never be dragged out of reach.
assert.deepEqual(clampShift({left:0, right:100, top:0, bottom:100, width:100, height:100}, {left:0, right:400, top:0, bottom:300, width:400, height:300}), {x:0, y:0});
assert.deepEqual(clampShift({left:500, right:700, top:0, bottom:100, width:200, height:100}, {left:0, right:400, top:0, bottom:300, width:400, height:300}), {x:-148, y:0});
assert.deepEqual(clampShift({left:-300, right:-200, top:400, bottom:500, width:100, height:100}, {left:0, right:400, top:0, bottom:300, width:400, height:300}), {x:248, y:-148});
assert.equal(wheelFactor({deltaY:-100}), 1.2);
assert.ok(wheelFactor({deltaY:-4}) > 1 && wheelFactor({deltaY:-4}) < 1.1);
assert.deepEqual(contentRect({left:0, top:0, width:400, height:400}, {w:200, h:100}), {left:0, top:100, width:400, height:200, right:400, bottom:300});

const sourceButton = button('Source');
sourceButton.dispatch('click');
assert.equal(view.byClass('mermaid-source-panel')[0].hidden, false);
assert.equal(view.byTag('code').at(-1).textContent, diagrams[0].mermaid);
button('Copy Mermaid').dispatch('click');
await new Promise(resolve => setTimeout(resolve, 0));
assert.deepEqual(copied, [diagrams[0].mermaid]);
assert.deepEqual(toasted, ['Mermaid 已复制']);
// A refused clipboard is reported, never toasted as copied.
navigator.clipboard.writeText = async () => { throw new Error('denied'); };
button('Copy Mermaid').dispatch('click');
await new Promise(resolve => setTimeout(resolve, 0));
assert.match(view.textContent, /Clipboard unavailable/);
assert.deepEqual(toasted, ['Mermaid 已复制']);
navigator.clipboard.writeText = async source => { copied.push(source); };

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
assert.equal(prevented, true, 'fullscreen: a plain wheel zooms');
fullscreen.dispatch('click');
assert.equal(view.isFullscreen(), false);
assert.equal(state.fullscreen, false);

// A render error is a card: the message, the source (open) and no blank canvas.
clearMermaidCache(); // the same diagram and look would otherwise come from the cache
renderedSvg = false;
selector.value = 'flow:first';
selector.dispatch('change');
await new Promise(resolve => setTimeout(resolve, 0));
assert.match(view.byClass('mermaid-status-note')[0].textContent, /Couldn't render diagram: bad diagram syntax/);
assert.ok(view.getAttribute('class').includes('is-error'));
assert.equal(view.byClass('mermaid-source-panel')[0].hidden, false);
assert.equal(pz.destroyed || pzInstances.at(-1).destroyed, true, 'the dead diagram releases panzoom');
assert.equal(shadow.byTag('svg').length, 0, "Mermaid's own error drawing is never inserted");
renderedSvg = true;
selector.value = 'flow:second';
selector.dispatch('change');
await new Promise(resolve => setTimeout(resolve, 0));
assert.ok(!view.getAttribute('class').includes('is-error'));
assert.equal(shadow.byTag('svg').length, 1);
view.destroy();
assert.equal(pzInstances.at(-1).destroyed, true);

renderedSvg = true;
const attachShadow = Element_.prototype.attachShadow;
Element_.prototype.attachShadow = undefined;
const fallback = renderMermaidPanel({
  diagrams:[diagrams[0]],
  loadMermaid:async () => mermaid,
  loadPanzoom,
});
await new Promise(resolve => setTimeout(resolve, 0));
assert.equal(fallback.byClass('mermaid-stage')[0].byTag('svg').length, 1);
fallback.destroy();
Element_.prototype.attachShadow = attachShadow;

// Esc leaves the topic panel's full screen and focus returns to the Fullscreen button. The
// panel handles this itself: it must not depend on the page that hosts it.
{
  const panel = renderMermaidPanel({diagrams:[diagrams[0]], state:{}, loadMermaid:async () => mermaid, loadPanzoom});
  await new Promise(resolve => setTimeout(resolve, 0));
  const toggle = panel.byTag('button').find(item => item.textContent === 'Fullscreen');
  let focusedToggle = 0;
  toggle.focus = () => { focusedToggle++; };
  const esc = (extra = {}) => {
    let prevented = false;
    dom.fireKeyDown({key:'Escape', defaultPrevented:false, preventDefault:() => { prevented = true; }, ...extra});
    return prevented;
  };
  assert.equal(esc(), false, 'not full screen: Esc is left alone');
  toggle.dispatch('click');
  assert.equal(panel.isFullscreen(), true);
  assert.equal(esc({defaultPrevented:true}), false);
  assert.equal(panel.isFullscreen(), true, 'an Esc another handler already used is not ours');
  assert.equal(esc({key:'a'}), false);
  assert.equal(panel.isFullscreen(), true);
  assert.equal(esc(), true);
  assert.equal(panel.isFullscreen(), false);
  assert.equal(toggle.getAttribute('aria-pressed'), 'false');
  assert.equal(toggle.textContent, 'Fullscreen');
  assert.equal(focusedToggle, 1, 'focus returns to the Fullscreen button');
  toggle.dispatch('click');
  panel.destroy();
  assert.equal(esc(), false, 'a destroyed panel no longer listens');
  assert.equal(panel.isFullscreen(), true);
}

// A card's placeholder is sized from the source; the drawn size replaces it.
assert.equal(estimateDiagramHeight('flowchart TD\n  A --> B --> C'), 360);
assert.equal(estimateDiagramHeight('%%{init: {}}%%\ngraph BT\n A --> B'), 240);
assert.equal(estimateDiagramHeight('flowchart LR\n  A --> B'), 0, 'left-to-right height is not guessable');
assert.equal(estimateDiagramHeight('sequenceDiagram\n  A->>B: hi\n  B-->>A: ok'), 80 + 2 * 45);
assert.equal(estimateDiagramHeight('pie\n "a": 1'), 0);
assert.equal(estimateDiagramHeight('flowchart TD\n' + 'A --> B\n'.repeat(500)), 6000, 'capped');
{
  const box = document.createElement('div');
  const pre = document.createElement('pre');
  const code = document.createElement('code');
  code.setAttribute('class', 'language-mermaid');
  code.textContent = 'flowchart TD\n  A --> B --> C';
  pre.append(code);
  box.append(pre);
  const [card] = mountMarkdownMermaid(box, {loadMermaid:async () => mermaid, loadPanzoom});
  const cardCanvas = card.byClass('mermaid-canvas')[0];
  assert.ok(cardCanvas.getAttribute('class').includes('is-pending'), 'a placeholder until drawn');
  assert.equal(cardCanvas.style.getPropertyValue('--dc-h'), '360px');
  await new Promise(resolve => setTimeout(resolve, 0));
  assert.ok(!cardCanvas.getAttribute('class').includes('is-pending'));
  assert.equal(cardCanvas.style.getPropertyValue('--dc-h'), '424px', 'drawn: 400 + 24 of room');
  assert.equal(cardCanvas.style.getPropertyValue('--dc-ratio'), String(824 / 424));
  // The card is the text width whatever the diagram: no per-card width, and the drawing is
  // never enlarged past its own size, kept in the middle of the card.
  assert.equal(card.style.getPropertyValue('--dc-width'), '');
  const cardSheet = card.byClass('mermaid-stage')[0].shadowRoot;
  assert.ok(cardSheet);
  assert.match(globalThis.lastMermaidSheet.text, /max-width: 800px; max-height: 400px/);
  assert.match(globalThis.lastMermaidSheet.text, /justify-content: center/);
  card.destroy();
}

// ---- i18n: switching language relocalizes the viewer chrome in place — the authored
// SVG node, its pan/zoom viewBox and fullscreen state are untouched ------------------
{
  const i18n = await import('/research/i18n-research.js');
  const view2 = renderMermaidPanel({
    diagrams: [diagrams[0]],
    state: {},
    loadMermaid: async () => mermaid,
    loadPanzoom,
  });
  document.body.append(view2);
  await new Promise(resolve => setTimeout(resolve, 0));
  const host2 = view2.byClass('mermaid-stage')[0];
  const svgBefore = host2.shadowRoot.byTag('svg')[0];
  assert.ok(svgBefore);
  const pz2 = pzInstances.at(-1);
  const btn2 = text => view2.byTag('button').find(item => item.textContent === text);
  btn2('+').dispatch('click');
  const boxBefore = svgBefore.getAttribute('viewBox');
  const zoomBefore = pz2.scale;
  assert.ok(boxBefore && zoomBefore > 1);
  i18n.setLang('zh');
  assert.equal(host2.shadowRoot.byTag('svg')[0], svgBefore, 'authored SVG not rebuilt');
  assert.equal(pz2.scale, zoomBefore, 'pan/zoom not reset');
  assert.equal(pz2.destroyed, false);
  assert.ok(btn2('适中'), 'zh Fit label');
  assert.ok(btn2('全屏'), 'zh fullscreen label');
  assert.ok(btn2('复制 Mermaid 源码'), 'zh copy label');
  assert.equal(btn2('Fit'), undefined);
  btn2('全屏').dispatch('click');
  assert.equal(view2.isFullscreen(), true);
  i18n.setLang('en');
  assert.equal(pz2.scale, zoomBefore);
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
  // Chrome resolves color-mix() to color(srgb ...), which Mermaid cannot parse: hand it rgb().
  assert.equal(toMermaidColor('color(srgb 0.116 0.186235 0.175569)'), 'rgb(30, 47, 45)');
  assert.equal(toMermaidColor('color(srgb 1 0 0 / 0.5)'), 'rgba(255, 0, 0, 0.5)');
  assert.equal(toMermaidColor('rgb(1, 2, 3)'), 'rgb(1, 2, 3)');
  assert.equal(toMermaidColor('#abc'), '#abc');
  const mixed = mapPaletteToMermaid({...palette, tint:'color(srgb 0.2 0.4 0.6)'});
  assert.equal(mixed.primaryColor, 'rgb(51, 102, 153)');
  assert.equal(mixed.fontFamily, 'Georgia');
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
  const live = renderMermaidPanel({diagrams:[diagrams[1]], loadMermaid:async () => themedMermaid, loadPanzoom});
  document.body.append(live);
  await new Promise(resolve => setTimeout(resolve, 10));
  assert.equal(renders, 1);
  const stage = live.byClass('mermaid-stage')[0];
  const zoomIn = live.byTag('button').find(item => item.textContent === '+');
  zoomIn.dispatch('click');
  const livePz = pzInstances.at(-1);
  const zoomed = livePz.scale;
  assert.ok(zoomed > 1);
  html.setAttribute('data-preset', 'slate');
  notifyThemeChange();
  await new Promise(resolve => setTimeout(resolve, 60));
  assert.equal(renders, 1, 'debounced: nothing yet');
  await new Promise(resolve => setTimeout(resolve, 260));
  assert.equal(renders, 2);
  assert.equal(configs.at(-1).theme, 'base');
  assert.equal(pzInstances.at(-1).scale, zoomed, 'zoom survives');
  assert.equal(pzInstances.at(-1).options.startScale, zoomed);
  assert.equal(livePz.destroyed, true, 'the replaced SVG releases its panzoom');
  html.removeAttribute('data-preset');
  notifyThemeChange();
  await new Promise(resolve => setTimeout(resolve, 320));
  assert.equal(renders, 2, 'back to a look already rendered: from the cache');
  assert.equal(seen.at(-1), 'cockpit');
  stop();
  live.destroy();
  console.log('mermaid theme redraw and cache passed');
}

// ---- Markdown fences: ```mermaid gets a compact card beside its own <pre> ------------------
{
  const box = document.createElement('div');
  const pre = document.createElement('pre');
  const code = document.createElement('code');
  code.setAttribute('class', 'language-mermaid');
  code.textContent = 'graph TD; A-->B';
  pre.append(code);
  box.append(document.createElement('p'), pre);
  const panels = mountMarkdownMermaid(box, {loadMermaid:async () => mermaid, loadPanzoom});
  assert.equal(panels.length, 1);
  // The fence is neither replaced nor moved: its text nodes and attributes stay put (annotation
  // anchors read them); only a class clips it visually. The card sits just before it.
  assert.equal(box.childNodes.filter(node => node.tagName === 'PRE').length, 1);
  assert.equal(box.childNodes[2], pre);
  assert.equal(pre.firstChild, code);
  assert.equal(code.textContent, 'graph TD; A-->B');
  assert.ok(pre.getAttribute('class').split(' ').includes('mermaid-source'));
  assert.equal(box.childNodes[1], panels[0]);
  assert.equal(panels[0].getAttribute('data-annotate-skip'), '');
  assert.equal(box.byClass('markdown-mermaid').length, 1);
  assert.equal(panels[0].byClass('mermaid-selector').length, 0);
  assert.equal(panels[0].byClass('mermaid-title').length, 0);
  assert.equal(panels[0].byClass('mermaid-source-panel').length, 1);
  assert.equal(mountMarkdownMermaid(box, {loadMermaid:async () => mermaid, loadPanzoom}).length, 0, 'mounting is idempotent');
  await new Promise(resolve => setTimeout(resolve, 0));
  assert.equal(pzInstances.at(-1).options.touchAction, 'pan-y');
  const tools = panels[0].byClass('diagram-tools')[0];
  const tool = text => tools.byTag('button').find(item => item.textContent === text);
  assert.ok(tool('−') && tool('+') && tool('Fit') && tool('Expand'));
  assert.equal(tool('100%'), undefined);

  // Expand: a modal dialog, plain wheel zooms, Esc/close returns focus to the Expand button.
  let focused = null;
  tool('Expand').focus = () => { focused = 'expand'; };
  tool('Expand').dispatch('click');
  const dialog = document.body.byTag('dialog')[0];
  assert.ok(dialog && dialog.open);
  assert.ok(dialog.getAttribute('class').includes('image-viewer'));
  assert.ok(document.documentElement.getAttribute('class').includes('diagram-dialog-open'), 'body scroll is locked');
  await new Promise(resolve => setTimeout(resolve, 0));
  const bigPz = pzInstances.at(-1);
  assert.equal(bigPz.options.touchAction, 'none');
  let bigPrevented = false;
  dialog.byClass('mermaid-canvas')[0].dispatch('wheel', {deltaY:-120, preventDefault:() => { bigPrevented = true; }});
  assert.equal(bigPrevented, true);
  assert.ok(bigPz.scale > 1);
  dialog.dispatch('click', {target:dialog}); // the backdrop
  assert.equal(document.body.byTag('dialog').length, 0);
  assert.equal(bigPz.destroyed, true);
  assert.equal(focused, 'expand');
  assert.ok(!(document.documentElement.getAttribute('class') || '').includes('diagram-dialog-open'));

  // A broken fence is a card with the message, the source and a Copy button — never blank.
  renderedSvg = false;
  clearMermaidCache();
  const broken = document.createElement('div');
  const brokenPre = document.createElement('pre');
  const brokenCode = document.createElement('code');
  brokenCode.setAttribute('class', 'language-mermaid');
  brokenCode.textContent = 'not a diagram';
  brokenPre.append(brokenCode);
  broken.append(brokenPre);
  const [errorCard] = mountMarkdownMermaid(broken, {loadMermaid:async () => mermaid, loadPanzoom});
  await new Promise(resolve => setTimeout(resolve, 0));
  assert.ok(errorCard.getAttribute('class').includes('is-error'));
  assert.match(errorCard.byClass('mermaid-status-note')[0].textContent, /Couldn't render diagram: bad diagram syntax/);
  assert.equal(errorCard.byClass('mermaid-source-panel')[0].hidden, false);
  assert.equal(errorCard.byClass('mermaid-source-panel')[0].byTag('code')[0].textContent, 'not a diagram');
  assert.ok(errorCard.byClass('diagram-error-copy').length === 1);
  errorCard.destroy();
  renderedSvg = true;
  panels[0].destroy();
  console.log('markdown mermaid card passed');
}
