import {h, chip} from '/research/ui.js';
import {t, bind, onLangChange} from '/research/i18n-research.js';
import {onThemeChange, readThemePalette} from '/research/theme-runtime.js';
import {createDiagramCanvas, openDiagramDialog, setClass, ZOOM_IN, ZOOM_OUT} from '/research/diagram-canvas.js';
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

// Mermaid's colour parser only knows hex/rgb()/hsl()/names. The browser resolves
// `color-mix()` to `color(srgb r g b)` (or oklch()/lab()), which Mermaid rejects with
// "Unsupported color format" — so every colour is handed over as sRGB `rgb()`.
let colorProbe;
export function toMermaidColor(value) {
  if (typeof value !== 'string') return value;
  const text = value.trim();
  if (!text || /^(#|rgb|hsl)/i.test(text) || /^[a-z]+$/i.test(text)) return text;
  const srgb = text.match(/^color\(\s*srgb\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)(?:\s*\/\s*([\d.]+%?))?\s*\)$/i);
  if (srgb) {
    const [r, g, b] = srgb.slice(1, 4).map((part) => Math.round(Math.min(1, Number(part)) * 255));
    const alpha = srgb[4] === undefined ? 1 : srgb[4].endsWith('%') ? Number.parseFloat(srgb[4]) / 100 : Number(srgb[4]);
    return alpha < 1 ? `rgba(${r}, ${g}, ${b}, ${alpha})` : `rgb(${r}, ${g}, ${b})`;
  }
  try {
    colorProbe = colorProbe || document.createElement('canvas').getContext('2d', {willReadFrequently:true});
    colorProbe.clearRect(0, 0, 1, 1);
    colorProbe.fillStyle = '#000';
    colorProbe.fillStyle = text;
    colorProbe.fillRect(0, 0, 1, 1);
    const [r, g, b, a] = colorProbe.getImageData(0, 0, 1, 1).data;
    return a < 255 ? `rgba(${r}, ${g}, ${b}, ${(a / 255).toFixed(3)})` : `rgb(${r}, ${g}, ${b})`;
  } catch {
    return text;
  }
}

// Palette -> Mermaid `base` theme variables.
export function mapPaletteToMermaid(palette) {
  return normalizeThemeColors({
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
  });
}

function normalizeThemeColors(variables) {
  for (const [key, value] of Object.entries(variables)) {
    if (key !== 'darkMode' && key !== 'fontFamily') variables[key] = toMermaidColor(value);
  }
  return variables;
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

// A rough height (px) the diagram will want, read off its source before Mermaid has run, so
// the card's placeholder is close to the drawn size and the page below barely moves. Only
// shapes whose height follows from the source are guessed (top-down flowcharts: a rank per
// arrow; sequence diagrams: a row per message); anything else keeps the default placeholder.
export function estimateDiagramHeight(source) {
  const text = String(source || '');
  const flow = text.match(/^\s*(?:flowchart|graph)\s+(TB|TD|BT)\b/im);
  if (flow) return Math.min(6000, ((text.match(/-->|---|==>|-\.->|~~~/g) || []).length + 1) * 120);
  if (/^\s*sequenceDiagram\b/m.test(text)) return Math.min(6000, 80 + (text.match(/--?>>|--?[x)]/g) || []).length * 45);
  return 0;
}

// Chrome labels: the topic page's panel keeps its discussion-domain wording; the generic
// card used for Markdown fences speaks the neutral `core.diagram.*` catalog.
const DISC_KEYS = {
  zoomOut:'disc.mermaid.zoomOut', zoomIn:'disc.mermaid.zoomIn', fit:'disc.mermaid.fit',
  source:'disc.mermaid.source', sourceSummary:'disc.mermaid.sourceSummary',
  copy:'disc.mermaid.copy', copied:'disc.mermaid.copiedStatus',
  clipboard:'disc.mermaid.clipboardUnavailable',
};
const CORE_KEYS = {
  zoomOut:'core.diagram.zoomOut', zoomIn:'core.diagram.zoomIn', fit:'core.diagram.fit',
  source:'core.diagram.source', sourceSummary:'core.diagram.sourceSummary',
  copy:'core.diagram.copySource', copied:'core.diagram.copiedStatus',
  clipboard:'core.diagram.clipboardUnavailable',
};

// Mermaid can leave its error drawing (or a measuring node) in <body> after a failed render.
function dropMermaidLeftovers(id) {
  for (const key of [id, `d${id}`]) {
    try { document.getElementById?.(key)?.remove?.(); } catch { /* nothing to clean */ }
  }
}

export function renderMermaidPanel({
  diagrams = [],
  state = {},
  onCopyMermaid,
  onToast,
  loadMermaid = loadVendoredMermaid,
  loadPanzoom,
  // Defer loading/rendering until the panel is actually visible (e.g. opened out
  // of a closed <details>): an IntersectionObserver, the details' open state as
  // seen by the mutation observer below, or an explicit root.startRendering().
  lazy = false,
  // A bare card (no title row, selector or summary) for a ```mermaid fence in prose.
  compact = false,
} = {}) {
  const rows = Array.isArray(diagrams) ? diagrams : [];
  const mem = state || {};
  const K = compact ? CORE_KEYS : DISC_KEYS;
  const root = h('div', {class:'mermaid-view'});
  const status = h('p', {class:'mermaid-status-note muted small', role:'status'});
  const notice = h('p', {class:'mermaid-status-note muted small', role:'status'});
  let fullscreen = Boolean(mem.fullscreen);
  let zoomLabel = null;
  const engine = createDiagramCanvas({
    compact,
    plainWheel: fullscreen,
    labelKey: compact ? 'core.diagram.canvasAria' : 'disc.mermaid.canvasAria',
    loadPanzoom,
    onChange: (scale) => { if (zoomLabel) zoomLabel.textContent = `${Math.round(scale * 100)}%`; },
  });
  const canvas = engine.node;
  if (compact) engine.setEstimate(estimateDiagramHeight(rows[0]?.mermaid));
  const sourcePanel = h('details', {class:'mermaid-source-panel'});
  const sourceCode = h('code');
  const sourcePre = h('pre', null, sourceCode);
  const sourceToggle = h('button', {
    type:'button',
    class:'btn small ghost',
    'aria-pressed': String(Boolean(mem.sourceOpen)),
  }, t(K.source));
  bind(sourceToggle,'text',()=>t(K.source));
  const source = h('p', {class:'mermaid-empty muted small'});
  const toolbar = h('div', {class:'mermaid-toolbar'});
  const header = h('div', {class:'mermaid-header'});
  const tools = compact
    ? h('div', {class:'diagram-tools', role:'toolbar'})
    : h('div', {class:'map-control-group mermaid-tools'});
  if (compact) bind(tools,'aria-label',()=>t('core.diagram.viewerAria'));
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
  let observer = null;
  let disconnectObserver = null;
  let mermaid = null;
  let renderId = 0;
  let fullscreenButton;
  let expandButton = null;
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
  let lastSvgText = '';

  function setFullscreen(value) {
    fullscreen = Boolean(value);
    mem.fullscreen = fullscreen;
    setClass(root, 'is-fullscreen', fullscreen);
    engine.setPlainWheel(fullscreen);
    if (fullscreenButton) {
      fullscreenButton.setAttribute('aria-pressed', String(fullscreen));
      fullscreenButton.textContent = t(fullscreen ? 'disc.mermaid.exitFullscreen' : 'disc.mermaid.fullscreen');
    }
  }

  // Esc leaves full screen and hands focus back to the button that entered it.
  const onEscape = (event) => {
    if (!fullscreen || event.key !== 'Escape' || event.defaultPrevented) return;
    event.preventDefault?.();
    setFullscreen(false);
    fullscreenButton?.focus?.({preventScroll:true});
  };

  root.setFullscreen = setFullscreen;
  root.isFullscreen = () => fullscreen;
  root.destroy = () => {
    if (destroyed) return;
    destroyed = true;
    document.removeEventListener?.('keydown', onEscape);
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
    engine.destroy();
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

  function selectedSource() {
    return current?.mermaid || '';
  }

  // The Source panel follows the user's toggle; a failed render shows it open regardless.
  function setSourcePanel(open) {
    mem.sourceOpen = Boolean(open);
    sourceToggle.setAttribute('aria-pressed', String(Boolean(open)));
    showSourcePanel(Boolean(open));
  }

  function showSourcePanel(open) {
    setHidden(sourcePanel, !open);
    sourcePanel.open = Boolean(open);
  }

  function showError(error) {
    engine.clear();
    lastSvgText = '';
    if (expandButton) expandButton.disabled = true;
    setClass(root, 'is-error', true);
    const message = String(error?.message || error || '');
    status.textContent = t('core.diagram.renderError', {error: message});
    showSourcePanel(true);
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
    notice.textContent = '';
    if (!current) return;
    const id = `expnote-mermaid-${++renderSequence}`;
    try {
      const palette = readThemePalette();
      const key = hashText(`${palette.fingerprint}\n${selectedSource()}`);
      let svgText = cacheGet(key);
      if (svgText === undefined) {
        mermaid = mermaid || await loadMermaid();
        if (thisRender !== renderId || destroyed) return;
        mermaid.initialize(mermaidConfig(palette));
        const result = await mermaid.render(id, sourceWithoutUnsafeConfig(selectedSource()));
        if (thisRender !== renderId || destroyed) return;
        svgText = result.svg;
        cacheSet(key, svgText);
      }
      themeDirty = false;
      const cleaned = cleanSvg(svgText);
      natural = cleaned.natural.w > 0 && cleaned.natural.h > 0
        ? cleaned.natural
        : {x:0, y:0, w:640, h:360};
      const keep = restoreView;
      restoreView = null;
      const view = keep?.view && keep.natural.w === natural.w && keep.natural.h === natural.h
        ? keep.view
        : null;
      lastSvgText = svgText;
      setClass(root, 'is-error', false);
      setSourcePanel(Boolean(mem.sourceOpen));
      if (expandButton) expandButton.disabled = false;
      engine.mount(cleaned.svg, cleaned.styles, natural, {view});
    } catch (error) {
      if (destroyed) return;
      dropMermaidLeftovers(id);
      showError(error);
    }
  }

  if (rows.length === 0) {
    setFullscreen(false);
    source.textContent = t('disc.mermaid.empty');
    bind(source,'text',()=>t('disc.mermaid.empty'));
    root.append(source, status);
    return root;
  }

  const button = (key, text, action, extra = {}) => {
    const el = h('button', {type:'button', class:'btn small', onclick:action, ...extra}, text);
    bind(el,'aria-label',()=>t(key)); bind(el,'title',()=>t(key));
    return el;
  };
  const minus = button(K.zoomOut, '−', () => engine.zoomBy(ZOOM_OUT));
  const plus = button(K.zoomIn, '+', () => engine.zoomBy(ZOOM_IN));
  const fitButton = bindText(h('button', {
    type:'button', class:'btn small', onclick:() => engine.fit(),
  }), K.fit);
  bind(fitButton,'title',()=>t(compact ? 'core.diagram.fitAria' : K.fit));
  if (compact) bind(fitButton,'aria-label',()=>t('core.diagram.fitAria'));
  sourceToggle.addEventListener('click', () => setSourcePanel(!mem.sourceOpen));
  async function copySource() {
    try {
      if (onCopyMermaid) await onCopyMermaid(selectedSource());
      else await navigator.clipboard.writeText(selectedSource());
      notice.textContent = t(K.copied);
      onToast?.(t('disc.mermaid.copiedToast'));
    } catch {
      notice.textContent = t(K.clipboard);
    }
  }
  const copyButton = h('button', {type:'button', class:'btn small ghost', onclick:copySource}, t(K.copy));
  bind(copyButton,'text',()=>t(K.copy));
  if (compact) {
    expandButton = button('core.diagram.expandAria', t('core.diagram.expand'), openExpanded, {disabled:true});
    bind(expandButton,'text',()=>t('core.diagram.expand'));
    const moreButton = button('core.diagram.moreAria', '⋯', () => setMenu(menu.hidden), {
      'aria-haspopup':'true', 'aria-expanded':'false',
    });
    const menu = h('div', {class:'diagram-menu'}, sourceToggle, copyButton);
    setHidden(menu, true);
    function setMenu(open) {
      setHidden(menu, !open);
      moreButton.setAttribute('aria-expanded', String(open));
    }
    menu.addEventListener('click', () => setMenu(false));
    tools.addEventListener('keydown', (event) => {
      if (event.key === 'Escape' && !menu.hidden) { setMenu(false); moreButton.focus?.(); event.stopPropagation(); }
    });
    tools.addEventListener('focusout', (event) => {
      if (!menu.hidden && !tools.contains(event.relatedTarget)) setMenu(false);
    });
    tools.append(minus, plus, fitButton, expandButton, h('span', {class:'diagram-menu-anchor'}, moreButton, menu));
    root.append(tools);
  } else {
    zoomLabel = h('span', {class:'map-zoom-label num'}, '100%');
    const actualButton = h('button', {
      type:'button', class:'btn small', onclick:() => engine.actualSize(),
    }, '100%');
    fullscreenButton = h('button', {
      type:'button',
      class:'btn small',
      'aria-pressed':String(fullscreen),
      onclick:() => setFullscreen(!fullscreen),
    }, t(fullscreen ? 'disc.mermaid.exitFullscreen' : 'disc.mermaid.fullscreen'));
    tools.append(minus, zoomLabel, plus, fitButton, actualButton, fullscreenButton, sourceToggle, copyButton);
    document.addEventListener('keydown', onEscape);
    toolbar.append(...[selector, header, tools].filter(Boolean));
    if (current?.summary) {
      toolbar.append(h('p', {class:'mermaid-summary muted small'}, current.summary));
    }
    root.append(toolbar);
  }
  // An invalid diagram is a card of its own: the message, the source and a Copy button.
  const errorCopy = compact ? h('button', {
    type:'button',
    class:'btn small diagram-error-copy',
    onclick:copySource,
  }, t(K.copy)) : null;
  if (errorCopy) bind(errorCopy,'text',()=>t(K.copy));
  sourcePanel.append(bindText(h('summary', null), compact ? 'core.diagram.sourceSummary' : 'disc.mermaid.sourceSummary'), sourcePre);
  root.append(canvas, engine.hint, status, ...(errorCopy ? [errorCopy] : []), notice, sourcePanel);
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

  // Expand: the same diagram in a modal viewer where a plain wheel zooms.
  function openExpanded() {
    if (!lastSvgText) return;
    const svgText = lastSvgText;
    openDiagramDialog({
      trigger: expandButton,
      loadPanzoom,
      mount: (big) => {
        const cleaned = cleanSvg(svgText);
        big.mount(cleaned.svg, cleaned.styles, cleaned.natural);
      },
    });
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
      restoreView = {view:engine.getView(), natural:{...natural}};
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

function hasClass(element, name) {
  return (element.getAttribute?.('class') || '').split(/\s+/).includes(name);
}

// The `<pre><code class="language-mermaid">` blocks of a rendered Markdown tree that do not
// have a diagram card yet.
export function mermaidFences(container) {
  return [...(container.querySelectorAll?.('code') || [])].filter((code) =>
    code.parentNode?.tagName === 'PRE'
    && hasClass(code, 'language-mermaid')
    && !hasClass(code.parentNode, 'mermaid-source'));
}

// Markdown prose: every ```mermaid fence gets a compact, zoomable diagram card, rendered
// lazily when visible. Only the text of the fence reaches Mermaid (through `protectedSource`).
//
// The fence's own <pre> is never replaced or moved: its text nodes and data attributes stay
// where they were, only visually clipped (`mermaid-source`), so the text a reader selects
// and an annotation anchors to is the same before and after the card appears. The card is
// inserted just before it and marked `data-annotate-skip` so its labels never enter that
// text.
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
    panel.setAttribute('data-annotate-skip', '');
    setClass(pre, 'mermaid-source', true);
    pre.before(panel);
    panels.push(panel);
  });
  return panels;
}
