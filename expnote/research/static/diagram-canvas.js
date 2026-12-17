// A pan/zoom canvas for a rendered SVG diagram, shared by the Markdown diagram card, the
// expanded diagram dialog and the discussion topic's diagram panel.
//
// The SVG stays inside a shadow root (page CSS cannot leak in, the annotator never walks
// it). The vendored @panzoom/panzoom library drives drag, pinch and transforms on the
// <svg> element; wheel, keyboard, clamping and touch-action policy live here. Everything
// is CSP-safe: only CSSOM writes (panzoom's `style.transform`), classes and custom properties.
import {h} from '/research/ui.js';
import {t, bind} from '/research/i18n-research.js';

const PANZOOM_URL = '/research/panzoom/panzoom.es.js';
export const MIN_SCALE = 0.1;
export const MAX_SCALE = 10;
export const ZOOM_IN = 1.25;
export const ZOOM_OUT = 0.8;
const KEY_PAN_PX = 40;
const MIN_OVERLAP_PX = 48;
const HINT_MS = 1800;

let panzoomLoad;
// The panzoom module is fetched the first time a diagram is mounted, never before.
export function loadVendoredPanzoom() {
  if (!panzoomLoad) {
    panzoomLoad = import(PANZOOM_URL).then((module) => module.default).catch((error) => {
      panzoomLoad = null;
      throw error;
    });
  }
  return panzoomLoad;
}

export function setClass(element, name, on) {
  if (element.classList) {
    element.classList.toggle(name, Boolean(on));
    return;
  }
  const classes = new Set((element.getAttribute('class') || '').split(/\s+/).filter(Boolean));
  if (on) classes.add(name);
  else classes.delete(name);
  element.setAttribute('class', [...classes].join(' '));
}

const clamp = (value, low, high) => Math.max(low, Math.min(high, value));

// The drawn diagram inside the SVG's box: the SVG scales its viewBox to fit (`meet`), so the
// picture is centred and may leave bands on two sides.
export function contentRect(box, natural) {
  if (!(natural?.w > 0) || !(natural?.h > 0) || !(box.width > 0) || !(box.height > 0)) return box;
  const k = Math.min(box.width / natural.w, box.height / natural.h);
  const width = natural.w * k;
  const height = natural.h * k;
  const left = box.left + (box.width - width) / 2;
  const top = box.top + (box.height - height) / 2;
  return {left, top, width, height, right: left + width, bottom: top + height};
}

// Screen-space shift (px) that keeps at least a margin of the diagram inside the viewport,
// so it can never be dragged or zoomed out of reach.
export function clampShift(content, view, margin = MIN_OVERLAP_PX) {
  const mx = Math.min(margin, content.width / 2, view.width / 2);
  const my = Math.min(margin, content.height / 2, view.height / 2);
  let x = 0;
  let y = 0;
  if (content.right < view.left + mx) x = view.left + mx - content.right;
  else if (content.left > view.right - mx) x = view.right - mx - content.left;
  if (content.bottom < view.top + my) y = view.top + my - content.bottom;
  else if (content.top > view.bottom - my) y = view.bottom - my - content.top;
  return {x, y};
}

// Wheel delta -> zoom factor. A mouse-wheel notch (large delta) steps by a fixed ratio; the
// small deltas of a trackpad pinch (delivered as ctrl+wheel) zoom continuously.
export function wheelFactor(event) {
  const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? 400 : 1;
  const delta = (event.deltaY || 0) * unit;
  if (!delta) return 1;
  if (Math.abs(delta) >= 50) return delta < 0 ? 1.2 : 1 / 1.2;
  return Math.exp(clamp(-delta * 0.01, -0.5, 0.5));
}

function usesCommandKey() {
  try {
    return /Mac|iPhone|iPad/i.test(globalThis.navigator?.platform || globalThis.navigator?.userAgent || '');
  } catch {
    return false;
  }
}

// Inline cards leave this much room around the drawing (CARD_PAD in total per axis).
const CARD_PAD = 24;

function shadowStyles(extra, natural = null) {
  // A card is as wide as the text column whatever the diagram's shape. Its drawing is fitted
  // inside but never enlarged past its own size, and sits in the middle.
  const card = natural && natural.w > 0 && natural.h > 0;
  return [
    ':host { display: block; width: 100%; height: 100%; }',
    card
      ? `.dc-viewport { box-sizing: border-box; width: 100%; height: 100%; padding: ${CARD_PAD / 2}px; overflow: hidden; display: flex; align-items: center; justify-content: center; }`
      : '.dc-viewport { width: 100%; height: 100%; overflow: hidden; }',
    card
      ? `svg { display: block; flex: none; width: 100%; height: 100%; max-width: ${natural.w}px; max-height: ${natural.h}px; }`
      : 'svg { display: block; width: 100%; height: 100%; }',
    '@media print { svg { transform: none !important; } }',
    ...extra,
  ].join('\n');
}

export function createDiagramCanvas({
  plainWheel = false,
  compact = false,
  labelKey = 'core.diagram.canvasAria',
  loadPanzoom = loadVendoredPanzoom,
  onChange = null,
} = {}) {
  const node = h('div', {
    // Until a drawing exists a card shows a placeholder whose height is only an estimate.
    class: compact ? 'mermaid-canvas is-pending' : 'mermaid-canvas',
    tabindex: '0', role: 'group', 'aria-label': t(labelKey),
  });
  bind(node, 'aria-label', () => t(labelKey));
  const host = h('div', {class: 'mermaid-stage'});
  const hint = h('p', {class: 'diagram-hint', role: 'status'});
  node.append(host);

  let shadow = null;
  let viewport = null;
  let svg = null;
  let natural = {x: 0, y: 0, w: 0, h: 0};
  let pz = null;
  let generation = 0;
  let destroyed = false;
  let plain = Boolean(plainWheel);
  let zoomed = false;
  let touchLocked = null;
  let hinted = false;
  let hintTimer = null;
  const listeners = [];

  function touchAction() {
    return plain || zoomed ? 'none' : 'pan-y';
  }

  function syncTouchAction() {
    const wanted = touchAction();
    if (!pz || wanted === touchLocked) return;
    touchLocked = wanted;
    pz.setOptions({touchAction: wanted});
  }

  function listen(target, type, handler) {
    target.addEventListener(type, handler);
    listeners.push(() => target.removeEventListener?.(type, handler));
  }

  function teardown() {
    generation++;
    for (const stop of listeners.splice(0)) stop();
    try { pz?.destroy(); } catch { /* the element is going away anyway */ }
    pz = null;
    zoomed = false;
    touchLocked = null;
    setClass(node, 'is-zoomed', false);
  }

  function changed() {
    if (!pz) return;
    clampIntoView();
    const scale = pz.getScale();
    const pan = pz.getPan();
    zoomed = Math.abs(scale - 1) > 0.01 || Math.abs(pan.x) > 0.5 || Math.abs(pan.y) > 0.5;
    setClass(node, 'is-zoomed', zoomed);
    syncTouchAction();
    onChange?.(scale);
  }

  function clampIntoView() {
    if (!pz || !svg?.getBoundingClientRect || !viewport?.getBoundingClientRect) return;
    const shift = clampShift(
      contentRect(svg.getBoundingClientRect(), natural),
      viewport.getBoundingClientRect(),
    );
    if (Math.abs(shift.x) < 0.5 && Math.abs(shift.y) < 0.5) return;
    const scale = pz.getScale();
    const pan = pz.getPan();
    pz.pan(pan.x + shift.x / scale, pan.y + shift.y / scale, {animate: false, force: true});
  }

  function centre() {
    const rect = viewport?.getBoundingClientRect?.() || {left: 0, top: 0, width: 0, height: 0};
    return {clientX: rect.left + rect.width / 2, clientY: rect.top + rect.height / 2};
  }

  function zoomAt(toScale, point = null) {
    if (!pz) return;
    pz.zoomToPoint(clamp(toScale, MIN_SCALE, MAX_SCALE), point || centre(), {animate: false});
  }

  function zoomBy(factor, point = null) {
    if (pz) zoomAt(pz.getScale() * factor, point);
  }

  function fit() {
    pz?.reset({animate: false, startScale: 1, startX: 0, startY: 0});
  }

  // One diagram unit per CSS pixel, centred.
  function actualSize() {
    if (!pz || !viewport || !(natural.w > 0) || !(natural.h > 0)) return;
    const width = viewport.clientWidth || viewport.getBoundingClientRect?.().width || 0;
    const height = viewport.clientHeight || viewport.getBoundingClientRect?.().height || 0;
    if (width <= 0 || height <= 0) return;
    const k = Math.min(width / natural.w, height / natural.h);
    zoomAt(1 / k);
    pz.pan(0, 0, {animate: false, force: true});
  }

  function panBy(dx, dy) {
    if (!pz) return;
    const scale = pz.getScale();
    const pan = pz.getPan();
    pz.pan(pan.x + dx / scale, pan.y + dy / scale, {animate: false, force: true});
  }

  function showHint() {
    if (hinted) return;
    hinted = true;
    hint.textContent = t(usesCommandKey() ? 'core.diagram.hintMeta' : 'core.diagram.hintCtrl');
    setClass(hint, 'is-shown', true);
    clearTimeout(hintTimer);
    hintTimer = setTimeout(() => {
      setClass(hint, 'is-shown', false);
      hint.textContent = '';
    }, HINT_MS);
  }

  function onWheel(event) {
    if (!pz) return;
    // Plain wheel scrolls the page; Ctrl/⌘ (and a trackpad pinch) zooms. Expanded views zoom.
    if (!plain && !event.ctrlKey && !event.metaKey) {
      showHint();
      return;
    }
    event.preventDefault();
    zoomBy(wheelFactor(event), event);
  }

  function onKey(event) {
    if (event.altKey || event.ctrlKey || event.metaKey || !pz) return;
    switch (event.key) {
      case '=': case '+': zoomBy(ZOOM_IN); break;
      case '-': zoomBy(ZOOM_OUT); break;
      case '0': fit(); break;
      case 'ArrowLeft': panBy(KEY_PAN_PX, 0); break;
      case 'ArrowRight': panBy(-KEY_PAN_PX, 0); break;
      case 'ArrowUp': panBy(0, KEY_PAN_PX); break;
      case 'ArrowDown': panBy(0, -KEY_PAN_PX); break;
      default: return;
    }
    event.preventDefault();
    event.stopPropagation();
  }

  node.addEventListener('wheel', onWheel, {passive: false});
  node.addEventListener('keydown', onKey);
  node.addEventListener('dblclick', () => fit());

  async function start(token, view) {
    let Panzoom;
    try {
      Panzoom = await loadPanzoom();
    } catch {
      return;
    }
    if (token !== generation || destroyed || !svg) return;
    try {
      pz = Panzoom(svg, {
        canvas: true,
        cursor: 'grab',
        minScale: MIN_SCALE,
        maxScale: MAX_SCALE,
        touchAction: touchAction(),
        startScale: view?.scale ?? 1,
        startX: view?.x ?? 0,
        startY: view?.y ?? 0,
        // No preventDefault for touch, so a vertical swipe on a fitted diagram still scrolls.
        handleStartEvent: (event) => {
          if (event.pointerType !== 'touch') event.preventDefault?.();
          node.focus?.({preventScroll: true});
        },
      });
    } catch {
      pz = null;
      return;
    }
    touchLocked = touchAction();
    const own = svg;
    listen(own, 'panzoomchange', changed);
    listen(own, 'panzoomstart', () => {
      setClass(node, 'is-panning', true);
      if (viewport?.style) viewport.style.cursor = 'grabbing';
    });
    listen(own, 'panzoomend', () => {
      setClass(node, 'is-panning', false);
      if (viewport?.style) viewport.style.cursor = 'grab';
    });
    if (view) changed();
  }

  // Replace the drawn diagram. `view` ({scale, x, y}) keeps a previous pan/zoom.
  function mount(svgElement, styles = [], size = natural, {view = null} = {}) {
    teardown();
    natural = size;
    shadow = shadow || host.attachShadow?.({mode: 'open'}) || host;
    svg = svgElement;
    viewport = h('div', {class: 'dc-viewport'}, svgElement);
    shadow.replaceChildren(viewport);
    if (typeof CSSStyleSheet === 'function' && 'adoptedStyleSheets' in shadow) {
      const sheet = new CSSStyleSheet();
      sheet.replaceSync(shadowStyles(styles, compact ? natural : null));
      shadow.adoptedStyleSheets = [sheet];
    }
    if (compact && natural.w > 0 && natural.h > 0) {
      // Height follows the picture: its own size when it fits the width, its aspect when it
      // has to shrink; CSS clamps it between 160px and 60dvh.
      setClass(node, 'is-pending', false);
      node.style.setProperty('--dc-h', `${Math.ceil(natural.h + CARD_PAD)}px`);
      node.style.setProperty('--dc-ratio', String((natural.w + CARD_PAD) / (natural.h + CARD_PAD)));
    }
    return start(generation, view);
  }

  function clear() {
    teardown();
    svg = null;
    viewport = null;
    shadow?.replaceChildren();
  }

  return {
    node,
    hint,
    mount,
    clear,
    fit,
    zoomBy,
    actualSize,
    panBy,
    // Placeholder height (px) for a card whose diagram is not drawn yet; 0 keeps the default.
    setEstimate(px) {
      if (px > 0) node.style.setProperty('--dc-h', `${Math.round(px)}px`);
    },
    getView() {
      if (!pz) return null;
      const pan = pz.getPan();
      return {scale: pz.getScale(), x: pan.x, y: pan.y};
    },
    isZoomed: () => zoomed,
    setPlainWheel(on) {
      plain = Boolean(on);
      syncTouchAction();
    },
    destroy() {
      destroyed = true;
      clearTimeout(hintTimer);
      teardown();
    },
  };
}

// The expanded viewer: a modal <dialog> shaped like the image viewer, where a plain wheel
// zooms. `mount(canvas)` draws the diagram into the dialog's own canvas.
export function openDiagramDialog({mount, trigger = null, loadPanzoom = loadVendoredPanzoom} = {}) {
  const canvas = createDiagramCanvas({plainWheel: true, loadPanzoom});
  const button = (key, text, action) => {
    const el = h('button', {
      type: 'button', class: 'btn small', 'aria-label': t(key), title: t(key), onclick: action,
    }, text);
    bind(el, 'aria-label', () => t(key));
    bind(el, 'title', () => t(key));
    return el;
  };
  const fitButton = button('core.diagram.fitAria', t('core.diagram.fit'), () => canvas.fit());
  bind(fitButton, 'text', () => t('core.diagram.fit'));
  const dialog = h('dialog', {class: 'image-viewer diagram-viewer', 'aria-label': t('core.diagram.viewerAria')});
  bind(dialog, 'aria-label', () => t('core.diagram.viewerAria'));
  const closeButton = button('core.diagram.closeEsc', t('core.diagram.close'), () => dialog.close());
  bind(closeButton, 'text', () => t('core.diagram.close'));
  dialog.append(
    h('div', {class: 'image-viewer-tools'},
      button('core.diagram.zoomOut', '−', () => canvas.zoomBy(ZOOM_OUT)),
      fitButton,
      button('core.diagram.zoomIn', '+', () => canvas.zoomBy(ZOOM_IN)),
      closeButton),
    canvas.node,
  );
  const root = document.documentElement;
  dialog.addEventListener('click', (event) => {
    if (event.target === dialog) dialog.close();
  });
  dialog.addEventListener('close', () => {
    setClass(root, 'diagram-dialog-open', false);
    canvas.destroy();
    dialog.remove();
    trigger?.focus?.({preventScroll: true});
  }, {once: true});
  document.body.append(dialog);
  setClass(root, 'diagram-dialog-open', true);
  dialog.showModal();
  canvas.node.focus?.({preventScroll: true});
  mount(canvas);
  return {dialog, canvas};
}
