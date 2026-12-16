import {h, chip} from '/research/ui.js';
import {t, bind, onLangChange} from '/research/i18n-research.js';
import {onThemeChange, readThemePalette} from '/research/theme-runtime.js';
function bindText(el,key,params){ bind(el,'text',()=>t(key, typeof params==='function'?params():params)); return el; }

const MERMAID_URL = '/research/mermaid/mermaid.min.js';
const SAFE_PRESENTATION = new Set([
  'fill', 'stroke', 'stroke-width', 'stroke-dasharray', 'stroke-linecap',
  'stroke-linejoin', 'opacity', 'fill-opacity', 'stroke-opacity', 'font-size',
  'font-weight', 'font-family', 'text-anchor', 'dominant-baseline', 'visibility',
  'display',
]);
let renderSequence = 0;
let mermaidLoad;

// Rendered SVG text by (source, palette): switching theme back and forth, or reopening a
// diagram, does not run Mermaid again. Oldest entry goes first once 32 are held.
const CACHE_LIMIT = 32;
const THEME_DEBOUNCE_MS = 180;
const renderCache = new Map();

function hashText(text) {
  let a = 0xdeadbeef;
  let b = 0x41c6ce57;
  for (let i = 0; i < text.length; i++) {
    const code = text.charCodeAt(i);
    a = Math.imul(a ^ code, 2654435761);
    b = Math.imul(b ^ code, 1597334677);
  }
  a = Math.imul(a ^ (a >>> 16), 2246822507) ^ Math.imul(b ^ (b >>> 13), 3266489909);
  b = Math.imul(b ^ (b >>> 16), 2246822507) ^ Math.imul(a ^ (a >>> 13), 3266489909);
  return `${(4294967296 * (2097151 & b) + (a >>> 0)).toString(36)}:${text.length}`;
}

function cacheGet(key) {
  if (!renderCache.has(key)) return undefined;
  const value = renderCache.get(key);
  renderCache.delete(key);
  renderCache.set(key, value);
  return value;
}

function cacheSet(key, value) {
  renderCache.set(key, value);
  while (renderCache.size > CACHE_LIMIT) renderCache.delete(renderCache.keys().next().value);
}

export function clearMermaidCache() {
  renderCache.clear();
}

// Palette -> Mermaid `base` theme variables.
export function mapPaletteToMermaid(palette) {
  return {
    darkMode: palette.mode === 'dark',
    background: palette.panel,
    fontFamily: palette.fontBody,
    primaryColor: palette.tint || palette.panel,
    primaryTextColor: palette.ink,
    primaryBorderColor: palette.accent,
    secondaryColor: palette.panel,
    secondaryTextColor: palette.ink,
    secondaryBorderColor: palette.rule,
    tertiaryColor: palette.bg,
    tertiaryTextColor: palette.ink,
    tertiaryBorderColor: palette.rule,
    lineColor: palette.muted,
    textColor: palette.ink,
    mainBkg: palette.tint || palette.panel,
    nodeBorder: palette.accent,
    clusterBkg: palette.panel,
    clusterBorder: palette.rule,
    edgeLabelBackground: palette.panel,
    titleColor: palette.ink,
    noteBkgColor: palette.panel,
    noteTextColor: palette.ink,
    noteBorderColor: palette.rule,
  };
}

// The configuration object handed to `mermaid.initialize`. With the built-in cockpit look in
// light mode (no preset, tokens or CSS of the user's) it is exactly the historical object; any
// other appearance adds the `base` theme and the palette. The two security options are fixed.
export function mermaidConfig(palette = readThemePalette()) {
  const config = {
    startOnLoad:false,
    securityLevel:'strict',
    htmlLabels:false,
    flowchart:{
      htmlLabels:false,
      useMaxWidth:false,
      subGraphTitleMargin:{top:8, bottom:20},
    },
  };
  if (palette && !palette.isDefault) {
    config.theme = 'base';
    if (palette.bg) config.themeVariables = mapPaletteToMermaid(palette);
  }
  return config;
}

function setClass(element, name, on) {
  if (element.classList) {
    element.classList.toggle(name, Boolean(on));
    return;
  }
  const classes = new Set((element.getAttribute('class') || '').split(/\s+/).filter(Boolean));
  if (on) classes.add(name);
  else classes.delete(name);
  element.setAttribute('class', [...classes].join(' '));
}

function setHidden(element, hidden) {
  element.hidden = Boolean(hidden);
  if (hidden) element.setAttribute('hidden', '');
  else element.removeAttribute('hidden');
}

function loadVendoredMermaid() {
  if (globalThis.mermaid) return Promise.resolve(globalThis.mermaid);
  if (mermaidLoad) return mermaidLoad;
  mermaidLoad = new Promise((resolve, reject) => {
    const script = document.createElement('script');
    script.src = MERMAID_URL;
    script.async = true;
    script.onload = () => {
      if (globalThis.mermaid) resolve(globalThis.mermaid);
      else reject(new Error('Mermaid runtime did not initialize.'));
    };
    script.onerror = () => reject(new Error('Unable to load the offline Mermaid runtime.'));
    (document.head || document.body).append(script);
  });
  return mermaidLoad;
}

function protectedSource(source) {
  let text = String(source || '');
  const directive = /^\s*%%\{init:[\s\S]*?\}%%\s*/i;
  const frontmatter = /^\s*---\s*\n([\s\S]*?)\n---\s*(?:\n|$)/;
  let changed = true;
  while (changed) {
    changed = false;
    const config = text.match(directive);
    if (config && /htmlLabels|securityLevel/i.test(config[0])) {
      text = text.slice(config[0].length);
      changed = true;
      continue;
    }
    const metadata = text.match(frontmatter);
    if (metadata && /htmlLabels|securityLevel/i.test(metadata[1])) {
      text = text.slice(metadata[0].length);
      changed = true;
    }
  }
  return text;
}

function safeStylesheet(text) {
  return String(text || '')
    .replace(/@import\b[^;]*;?/gi, '')
    .replace(/url\s*\([^)]*\)/gi, '')
    .replace(/expression\s*\([^)]*\)/gi, '');
}

function copySafeDeclarations(element) {
  const declarations = (element.getAttribute('style') || '').split(';');
  for (const declaration of declarations) {
    const separator = declaration.indexOf(':');
    if (separator < 1) continue;
    const property = declaration.slice(0, separator).trim().toLowerCase();
    const value = declaration.slice(separator + 1).trim();
    if (!value || /url\s*\(|expression\s*\(|@import/i.test(value)) continue;
    if (SAFE_PRESENTATION.has(property)) element.setAttribute(property, value);
    if (
      property === 'color' &&
      ['text', 'tspan'].includes(element.localName?.toLowerCase())
    ) {
      element.setAttribute('fill', value);
    }
  }
  element.removeAttribute('style');
}

function removeUnsafeAttributes(element) {
  for (const name of element.getAttributeNames?.() || []) {
    const lower = name.toLowerCase();
    const value = element.getAttribute(name) || '';
    if (lower.startsWith('on')) element.removeAttribute(name);
    if (
      lower !== 'style' &&
      /url\s*\(\s*['"]?(?:https?:|\/\/|data:|javascript:)/i.test(value)
    ) {
      element.removeAttribute(name);
    }
    if (
      ['href', 'xlink:href'].includes(lower) &&
      value.trim() &&
      !value.trim().startsWith('#')
    ) {
      element.removeAttribute(name);
    }
  }
}

function cleanSvg(svgText) {
  const parsed = new DOMParser().parseFromString(svgText, 'image/svg+xml');
  if (parsed.querySelector('parsererror')) throw new Error('Mermaid returned invalid SVG.');
  const svg = parsed.documentElement;
  if (!svg || svg.localName?.toLowerCase() !== 'svg') {
    throw new Error('Mermaid did not return an SVG diagram.');
  }
  const styles = [...parsed.querySelectorAll('style')].map((element) =>
    safeStylesheet(element.textContent),
  );
  parsed.querySelectorAll('style').forEach((element) => element.remove());
  for (const tag of ['script', 'foreignObject']) {
    parsed.querySelectorAll(tag).forEach((element) => element.remove());
  }

  const width = Number.parseFloat(svg.getAttribute('width') || '');
  const height = Number.parseFloat(svg.getAttribute('height') || '');
  if (!svg.hasAttribute('viewBox') && width > 0 && height > 0) {
    svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
  }
  svg.removeAttribute('style');
  svg.removeAttribute('width');
  svg.removeAttribute('height');
  svg.setAttribute('preserveAspectRatio', 'xMidYMid meet');
  removeUnsafeAttributes(svg);
  for (const element of [...svg.querySelectorAll('*')]) {
    removeUnsafeAttributes(element);
    if (element.hasAttribute('style')) copySafeDeclarations(element);
  }
  const bounds = (svg.getAttribute('viewBox') || '')
    .trim()
    .split(/[\s,]+/)
    .map(Number);
  const natural = bounds.length === 4 && bounds.every(Number.isFinite)
    ? {x:bounds[0], y:bounds[1], w:bounds[2], h:bounds[3]}
    : {x:0, y:0, w:0, h:0};
  return {svg, styles, natural};
}

function sourceWithoutUnsafeConfig(source) {
  return protectedSource(source);
}

export function renderMermaidPanel({
  diagrams = [],
  state = {},
  onCopyMermaid,
  onToast,
  loadMermaid = loadVendoredMermaid,
  // Defer loading/rendering until the panel is actually visible (e.g. opened out
  // of a closed <details>): an IntersectionObserver, the details' open state as
  // seen by the mutation observer below, or an explicit root.startRendering().
  lazy = false,
  // A bare card (no title row, selector or summary) for a ```mermaid fence in prose.
  compact = false,
} = {}) {
  const rows = Array.isArray(diagrams) ? diagrams : [];
  const mem = state || {};
  const root = h('div', {class:'mermaid-view'});
  const status = h('p', {class:'mermaid-status-note muted small', role:'status'});
  const canvas = h('div', {class:'mermaid-canvas'});
  bind(canvas,'aria-label',()=>t('disc.mermaid.canvasAria'));
  const host = h('div', {class:'mermaid-stage'});
  const sourcePanel = h('details', {class:'mermaid-source-panel'});
  const sourceCode = h('code');
  const sourcePre = h('pre', null, sourceCode);
  const sourceToggle = h('button', {
    type:'button',
    class:'btn small ghost',
    'aria-pressed': String(Boolean(mem.sourceOpen)),
  }, t('disc.mermaid.source'));
  bind(sourceToggle,'text',()=>t('disc.mermaid.source'));
  const zoomLabel = h('span', {class:'map-zoom-label num'}, '100%');
  const source = h('p', {class:'mermaid-empty muted small'});
  const toolbar = h('div', {class:'mermaid-toolbar'});
  const header = h('div', {class:'mermaid-header'});
  const tools = h('div', {class:'map-control-group mermaid-tools'});
  const selector = rows.length > 1 && !compact ? h('select', {
    class:'mermaid-selector',
  }, rows.map((row, index) => h('option', {
    value:row.diagram_id,
    selected:row.diagram_id === mem.selectedId || (!mem.selectedId && index === 0),
  }, row.title))) : null;
  if (selector) bind(selector,'aria-label',()=>t('disc.mermaid.selectAria'));
  let selectedId = rows.some((row) => row.diagram_id === mem.selectedId)
    ? mem.selectedId
    : rows[0]?.diagram_id;
  let current = rows.find((row) => row.diagram_id === selectedId);
  let natural = {x:0, y:0, w:640, h:360};
  let fitBox = {...natural};
  let viewport = {...fitBox};
  let isFitted = true;
  let hasVisibleSize = false;
  let fullscreen = Boolean(mem.fullscreen);
  let observer = null;
  let disconnectObserver = null;
  let shadow = null;
  let activeSvg = null;
  let mermaid = null;
  let renderId = 0;
  let pan = null;
  let fullscreenButton;
  let unsubscribeLang = null;
  let started = !lazy;
  let destroyed = false;
  let visibilityObserver = null;
  let themeVisible = true;
  let themeObserver = null;
  let themeDirty = false;
  let themeTimer = null;
  let unsubscribeTheme = null;
  let restoreView = null;

  function viewportSize() {
    const rect = canvas.getBoundingClientRect?.();
    return {
      width: canvas.clientWidth || rect?.width || 0,
      height: canvas.clientHeight || rect?.height || 0,
    };
  }

  function computeFitBox() {
    const {width, height} = viewportSize();
    if (width <= 0 || height <= 0 || natural.w <= 0 || natural.h <= 0) {
      return {...natural};
    }
    const scale = Math.min(width / natural.w, height / natural.h);
    const boxWidth = width / scale;
    const boxHeight = height / scale;
    return {
      x:natural.x - (boxWidth - natural.w) / 2,
      y:natural.y - (boxHeight - natural.h) / 2,
      w:boxWidth,
      h:boxHeight,
    };
  }

  function updateViewport() {
    if (!activeSvg) return;
    activeSvg.setAttribute(
      'viewBox',
      `${viewport.x.toFixed(2)} ${viewport.y.toFixed(2)} ${viewport.w.toFixed(2)} ${viewport.h.toFixed(2)}`,
    );
    zoomLabel.textContent = `${Math.round((fitBox.w / Math.max(1, viewport.w)) * 100)}%`;
  }

  function fit() {
    fitBox = computeFitBox();
    viewport = {...fitBox};
    isFitted = true;
    updateViewport();
  }

  function zoomBy(factor, xRatio = 0.5, yRatio = 0.5) {
    if (!activeSvg) return;
    const minWidth = Math.min(fitBox.w, natural.w) * 0.12;
    const maxWidth = Math.max(fitBox.w, natural.w) * 2.5;
    const nextWidth = Math.max(minWidth, Math.min(maxWidth, viewport.w * factor));
    const ratio = nextWidth / viewport.w;
    const nextHeight = viewport.h * ratio;
    viewport.x += (viewport.w - nextWidth) * xRatio;
    viewport.y += (viewport.h - nextHeight) * yRatio;
    viewport.w = nextWidth;
    viewport.h = nextHeight;
    isFitted = false;
    updateViewport();
  }

  function actualSize() {
    const {width, height} = viewportSize();
    const boxWidth = width || natural.w;
    const boxHeight = height || natural.h;
    viewport = {
      x:natural.x + (natural.w - boxWidth) / 2,
      y:natural.y + (natural.h - boxHeight) / 2,
      w:boxWidth,
      h:boxHeight,
    };
    isFitted = false;
    updateViewport();
  }

  function setFullscreen(value) {
    fullscreen = Boolean(value);
    mem.fullscreen = fullscreen;
    setClass(root, 'is-fullscreen', fullscreen);
    if (fullscreenButton) {
      fullscreenButton.setAttribute('aria-pressed', String(fullscreen));
      fullscreenButton.textContent = t(fullscreen ? 'disc.mermaid.exitFullscreen' : 'disc.mermaid.fullscreen');
    }
  }

  root.setFullscreen = setFullscreen;
  root.isFullscreen = () => fullscreen;
  root.destroy = () => {
    if (destroyed) return;
    destroyed = true;
    renderId++;
    unsubscribeLang?.();
    unsubscribeLang = null;
    unsubscribeTheme?.();
    unsubscribeTheme = null;
    themeObserver?.disconnect();
    clearTimeout(themeTimer);
    observer?.disconnect();
    disconnectObserver?.disconnect();
    visibilityObserver?.disconnect();
    visibilityObserver = null;
  };
  // Start the deferred first render (a no-op once started or destroyed).
  root.startRendering = () => {
    if (destroyed || started) return;
    started = true;
    visibilityObserver?.disconnect();
    visibilityObserver = null;
    renderDiagram();
  };
  root.renderNow = root.startRendering;

  function ensureShadow() {
    if (!shadow) {
      shadow = host.attachShadow?.({mode:'open'}) || host;
    }
    return shadow;
  }

  function mountSvg(svg, styles) {
    const target = ensureShadow();
    target.replaceChildren(svg);
    activeSvg = svg;
    const rules = [
      ':host { display: block; width: 100%; height: 100%; }',
      'svg { display: block; width: 100%; height: 100%; }',
      ...styles,
    ].join('\n');
    if (typeof CSSStyleSheet === 'function' && 'adoptedStyleSheets' in target) {
      const sheet = new CSSStyleSheet();
      sheet.replaceSync(rules);
      target.adoptedStyleSheets = [sheet];
    }
    fitBox = computeFitBox();
    viewport = {...fitBox};
    isFitted = true;
    const keep = restoreView;
    restoreView = null;
    if (keep && !keep.isFitted && keep.natural.w === natural.w && keep.natural.h === natural.h) {
      viewport = keep.viewport;
      isFitted = false;
    }
    updateViewport();
  }

  function selectedSource() {
    return current?.mermaid || '';
  }

  function setSourcePanel(open) {
    mem.sourceOpen = Boolean(open);
    sourceToggle.setAttribute('aria-pressed', String(Boolean(open)));
    setHidden(sourcePanel, !open);
    if (open) sourcePanel.open = true;
    else sourcePanel.open = false;
  }

  async function renderDiagram() {
    if (destroyed) return;
    const thisRender = ++renderId;
    current = rows.find((row) => row.diagram_id === selectedId);
    mem.selectedId = selectedId;
    sourceCode.textContent = selectedSource();
    const roundChip = current && !compact ? chip(t('disc.mermaid.roundChip',{round:current.round_no ?? '—'})) : null;
    if (roundChip) bind(roundChip,'text',()=>t('disc.mermaid.roundChip',{round:current.round_no ?? '—'}));
    header.replaceChildren(
      ...(compact ? [] : [
        current ? h('h3', {class:'mermaid-title'}, current.title) : null,
        roundChip,
        current ? chip(`v${current.version}`) : null,
      ]).filter(Boolean),
    );
    source.textContent = '';
    status.textContent = '';
    if (!current) return;
    try {
      const palette = readThemePalette();
      const key = hashText(`${palette.fingerprint}\n${selectedSource()}`);
      let svgText = cacheGet(key);
      if (svgText === undefined) {
        mermaid = mermaid || await loadMermaid();
        if (thisRender !== renderId || destroyed) return;
        mermaid.initialize(mermaidConfig(palette));
        const result = await mermaid.render(
          `expnote-mermaid-${++renderSequence}`,
          sourceWithoutUnsafeConfig(selectedSource()),
        );
        if (thisRender !== renderId || destroyed) return;
        svgText = result.svg;
        cacheSet(key, svgText);
      }
      themeDirty = false;
      const cleaned = cleanSvg(svgText);
      natural = cleaned.natural.w > 0 && cleaned.natural.h > 0
        ? cleaned.natural
        : {x:0, y:0, w:640, h:360};
      mountSvg(cleaned.svg, cleaned.styles);
    } catch (error) {
      if (destroyed) return;
      activeSvg = null;
      ensureShadow().replaceChildren();
      status.textContent = t('disc.mermaid.unable',{error:error.message || error});
    }
  }

  function onPointerDown(event) {
    if (!activeSvg || event.button > 0) return;
    pan = {x:event.clientX, y:event.clientY, viewX:viewport.x, viewY:viewport.y};
    canvas.setPointerCapture?.(event.pointerId);
    setClass(canvas, 'is-panning', true);
  }

  function onPointerMove(event) {
    if (!pan) return;
    const {width, height} = viewportSize();
    if (width <= 0 || height <= 0) return;
    viewport.x = pan.viewX - (event.clientX - pan.x) * viewport.w / width;
    viewport.y = pan.viewY - (event.clientY - pan.y) * viewport.h / height;
    isFitted = false;
    updateViewport();
  }

  function endPan(event) {
    if (!pan) return;
    pan = null;
    setClass(canvas, 'is-panning', false);
    if (canvas.hasPointerCapture?.(event.pointerId)) {
      canvas.releasePointerCapture?.(event.pointerId);
    }
  }

  function onWheel(event) {
    if (!fullscreen && !event.ctrlKey && !event.metaKey) {
      return;
    }
    event.preventDefault();
    const rect = canvas.getBoundingClientRect?.() || {left:0, top:0, width:0, height:0};
    const xRatio = rect.width ? (event.clientX - rect.left) / rect.width : 0.5;
    const yRatio = rect.height ? (event.clientY - rect.top) / rect.height : 0.5;
    zoomBy(event.deltaY < 0 ? 0.9 : 1.1, xRatio, yRatio);
  }

  function onResize() {
    const {width, height} = viewportSize();
    if (width <= 0 || height <= 0) return;
    if (!hasVisibleSize || isFitted) {
      hasVisibleSize = true;
      fit();
      return;
    }
    hasVisibleSize = true;
    const centerX = viewport.x + viewport.w / 2;
    const centerY = viewport.y + viewport.h / 2;
    const zoom = fitBox.w / Math.max(1, viewport.w);
    fitBox = computeFitBox();
    viewport.w = fitBox.w / zoom;
    viewport.h = viewport.w * (fitBox.h / Math.max(1, fitBox.w));
    viewport.x = centerX - viewport.w / 2;
    viewport.y = centerY - viewport.h / 2;
    updateViewport();
  }

  if (rows.length === 0) {
    setFullscreen(false);
    source.textContent = t('disc.mermaid.empty');
    bind(source,'text',()=>t('disc.mermaid.empty'));
    root.append(source, status);
    return root;
  }

  const minus = h('button', {
    type:'button', class:'btn small',
    onclick:() => zoomBy(1.2),
  }, '−');
  bind(minus,'aria-label',()=>t('disc.mermaid.zoomOut')); bind(minus,'title',()=>t('disc.mermaid.zoomOut'));
  const plus = h('button', {
    type:'button', class:'btn small',
    onclick:() => zoomBy(0.83),
  }, '+');
  bind(plus,'aria-label',()=>t('disc.mermaid.zoomIn')); bind(plus,'title',()=>t('disc.mermaid.zoomIn'));
  const fitButton = bindText(h('button', {type:'button', class:'btn small', onclick:fit}),'disc.mermaid.fit');
  const actualButton = h('button', {type:'button', class:'btn small', onclick:actualSize}, '100%');
  fullscreenButton = h('button', {
    type:'button',
    class:'btn small',
    'aria-pressed':String(fullscreen),
    onclick:() => setFullscreen(!fullscreen),
  }, t(fullscreen ? 'disc.mermaid.exitFullscreen' : 'disc.mermaid.fullscreen'));
  sourceToggle.addEventListener('click', () => setSourcePanel(!mem.sourceOpen));
  const copyButton = h('button', {
    type:'button',
    class:'btn small ghost',
    onclick:async () => {
      try {
        if (onCopyMermaid) await onCopyMermaid(selectedSource());
        else await navigator.clipboard.writeText(selectedSource());
        status.textContent = t('disc.mermaid.copiedStatus');
        onToast?.(t('disc.mermaid.copiedToast'));
      } catch {
        status.textContent = t('disc.mermaid.clipboardUnavailable');
      }
    },
  }, t('disc.mermaid.copy'));
  bind(copyButton,'text',()=>t('disc.mermaid.copy'));
  tools.append(minus, zoomLabel, plus, fitButton, actualButton, fullscreenButton, sourceToggle, copyButton);
  toolbar.append(...[selector, header, tools].filter(Boolean));
  if (current?.summary && !compact) {
    const summary = h('p', {class:'mermaid-summary muted small'}, current.summary);
    toolbar.append(summary);
  }
  canvas.append(host);
  sourcePanel.append(bindText(h('summary', null),'disc.mermaid.sourceSummary'), sourcePre);
  root.append(toolbar, canvas, status, sourcePanel);
  if (selector) {
    selector.value = selectedId;
    selector.addEventListener('change', () => {
      selectedId = selector.value;
      const next = rows.find((row) => row.diagram_id === selectedId);
      const previousSummary = root.querySelector?.('.mermaid-summary');
      previousSummary?.remove();
      if (next?.summary) toolbar.append(h('p', {class:'mermaid-summary muted small'}, next.summary));
      if (!started && !destroyed) {
        // Still deferred: only the pending selection/source change, nothing renders.
        current = next;
        mem.selectedId = selectedId;
        sourceCode.textContent = selectedSource();
        return;
      }
      renderDiagram();
    });
  }
  canvas.addEventListener('pointerdown', onPointerDown);
  canvas.addEventListener('pointermove', onPointerMove);
  canvas.addEventListener('pointerup', endPan);
  canvas.addEventListener('pointercancel', endPan);
  canvas.addEventListener('lostpointercapture', endPan);
  canvas.addEventListener('pointerleave', endPan);
  canvas.addEventListener('wheel', onWheel, {passive:false});
  if (typeof ResizeObserver === 'function') {
    observer = new ResizeObserver(onResize);
    observer.observe(canvas);
  }
  if (typeof MutationObserver === 'function' && document.body) {
    disconnectObserver = new MutationObserver(() => {
      if (!root.isConnected) { root.destroy(); return; }
      if (!started && !destroyed) maybeStartWhenOpen();
    });
    disconnectObserver.observe(document.body, {childList:true, subtree:true, attributes:true, attributeFilter:['open']});
  }
  // A theme change re-renders what is on screen once (debounced); a diagram scrolled out of
  // view is only marked stale and redrawn when it comes back. Pan, zoom and fullscreen stay.
  function themeChanged() {
    clearTimeout(themeTimer);
    themeTimer = setTimeout(() => {
      if (destroyed || !started || !root.isConnected) return;
      if (!themeVisible) { themeDirty = true; return; }
      restoreView = {viewport:{...viewport}, isFitted, natural:{...natural}};
      renderDiagram();
    }, THEME_DEBOUNCE_MS);
  }
  unsubscribeTheme = onThemeChange(themeChanged);
  if (typeof IntersectionObserver === 'function') {
    try {
      themeObserver = new IntersectionObserver((entries) => {
        themeVisible = entries.some((entry) => entry.isIntersecting);
        if (themeVisible && themeDirty && started && !destroyed) themeChanged();
      });
      themeObserver.observe(root);
    } catch { themeObserver = null; }
  }
  // A lazy panel inside a closed <details> must not load Mermaid until the fold
  // opens: start on intersection, on the details opening, or explicitly.
  function maybeStartWhenOpen() {
    let details = null;
    try { details = root.closest?.('details'); } catch { details = null; }
    if (!details || details.open || details.hasAttribute?.('open')) root.startRendering();
  }
  if (lazy && !destroyed) {
    sourceCode.textContent = selectedSource();
    if (typeof IntersectionObserver === 'function') {
      try {
        visibilityObserver = new IntersectionObserver((entries) => {
          if (entries.some((entry) => entry.isIntersecting)) root.startRendering();
        });
        visibilityObserver.observe(root);
      } catch { visibilityObserver = null; }
    }
    if (!visibilityObserver && !disconnectObserver) root.startRendering();
    else if (root.isConnected) maybeStartWhenOpen();
  }
  setClass(root, 'is-fullscreen', fullscreen);
  setSourcePanel(Boolean(mem.sourceOpen));
  // Live switch: chrome labels only — never rebuild the authored SVG or reset pan/zoom.
  unsubscribeLang = onLangChange(() => {
    if (fullscreenButton) fullscreenButton.textContent = t(fullscreen ? 'disc.mermaid.exitFullscreen' : 'disc.mermaid.fullscreen');
  });
  if (started) renderDiagram();
  return root;
}

// The `<pre><code class="language-mermaid">` blocks of a rendered Markdown tree.
export function mermaidFences(container) {
  return [...(container.querySelectorAll?.('code') || [])].filter((code) =>
    code.parentNode?.tagName === 'PRE'
    && (code.getAttribute('class') || '').split(/\s+/).includes('language-mermaid'));
}

// Markdown prose: every ```mermaid fence becomes a compact, zoomable diagram card. Only the
// text of the fence reaches Mermaid (through `protectedSource`), rendered lazily when visible.
export function mountMarkdownMermaid(container, options = {}) {
  const blocks = mermaidFences(container);
  const panels = [];
  blocks.forEach((code, index) => {
    const pre = code.parentNode;
    if (!pre?.parentNode) return;
    const panel = renderMermaidPanel({
      ...options,
      diagrams:[{diagram_id:`md-${index}`, title:'', mermaid:code.textContent || '', version:1}],
      lazy:true,
      compact:true,
    });
    setClass(panel, 'markdown-mermaid', true);
    pre.replaceWith(panel);
    panels.push(panel);
  });
  return panels;
}
