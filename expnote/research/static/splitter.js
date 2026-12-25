// One draggable separator between two panes: the reader columns (doc-page.js),
// the image-review divider (image-viewer.js) and the benchmark columns
// (runs/benchmark-page.js) all use it.
//
// The caller owns the value. `value()` reads it and `set(v)` clamps and applies it;
// `save()` stores it once a change is over (drag end, a key, a reset), never on
// every pointer move. The handle gives:
//   - pointer drag with capture, so mouse, pen and touch all work; a drag also
//     ends when the pointer is lost, the window blurs or the page is hidden;
//   - the keys: arrows (Shift for the bigger step), PageUp/PageDown when a
//     pageStep is given, Home/End to the bounds;
//   - a double-click reset when `reset()` is given;
//   - role, focus and aria values (`sync()` rewrites min/max/now).
//
// opts:
//   value(), set(v)        read and apply the value
//   min, max               bounds for Home/End and aria (numbers or functions;
//                          no max: End does nothing and no aria-valuemax)
//   sign                   +1 when Right/Up grows the value, -1 when Left grows it
//   step, shiftStep, pageStep   key steps (shiftStep defaults to step)
//   fromDrag(e, start)     the value at pointer event e, from start = {x, value}
//                          (default: start.value + sign * (e.clientX - start.x))
//   save(), reset()        persist; the value a double-click restores
//   enabled()              false makes the handle inert (replaced or hidden)
//   onDrag(dragging)       a drag started (true) or ended (false)
// Returns {node, sync(), end()}: end() stops a drag in progress (page teardown).
const read = (v) => (typeof v === 'function' ? v() : v);

function setClass(node, name, on) {
  const parts = new Set((node.getAttribute('class') || '').split(/\s+/).filter(Boolean));
  if (on) parts.add(name); else parts.delete(name);
  node.setAttribute('class', [...parts].join(' '));
}

export function splitter(node, opts) {
  const {
    value, set, min, max, sign = 1, step = 16, shiftStep = step, pageStep = null,
    save = () => {}, reset = null, enabled = () => true, onDrag = () => {},
  } = opts;
  const fromDrag = opts.fromDrag || ((e, start) => start.value + sign * ((Number(e.clientX) || 0) - start.x));
  let drag = null; // {pointerId, x, value, moved, listeners}

  function sync() {
    node.setAttribute('aria-valuemin', String(read(min)));
    const top = read(max);
    if (top !== undefined && top !== null) node.setAttribute('aria-valuemax', String(top));
    node.setAttribute('aria-valuenow', String(value()));
  }
  function apply(next) { set(next); sync(); }

  function end() {
    const d = drag;
    if (!d) return;
    drag = null;
    for (const [target, type, fn] of d.listeners) {
      try { target.removeEventListener?.(type, fn); } catch { /* headless */ }
    }
    try { node.releasePointerCapture?.(d.pointerId); } catch { /* not captured */ }
    setClass(node, 'is-dragging', false);
    onDrag(false);
    if (d.moved) save();
  }
  // Ends the drag from outside the handle: a pointerup elsewhere, a blurred
  // window, a hidden page.
  function listenForEnd(d) {
    const add = (target, type, fn) => {
      if (typeof target?.addEventListener !== 'function') return;
      try { target.addEventListener(type, fn); d.listeners.push([target, type, fn]); } catch { /* headless */ }
    };
    const stop = () => { if (drag === d) end(); };
    const win = globalThis.window && globalThis.window !== globalThis ? globalThis.window : globalThis;
    add(win, 'pointerup', stop);
    add(win, 'pointercancel', stop);
    add(win, 'blur', stop);
    add(globalThis, 'blur', stop);
    if (typeof document !== 'undefined') {
      add(document, 'visibilitychange', () => {
        try { if (document.hidden || document.visibilityState === 'hidden') stop(); } catch { stop(); }
      });
    }
  }

  node.setAttribute('role', 'separator');
  node.setAttribute('tabindex', '0');
  node.setAttribute('aria-orientation', 'vertical');
  node.addEventListener('pointerdown', (e) => {
    if (typeof e?.button === 'number' && e.button > 0) return;
    if (!enabled()) return;
    e.preventDefault?.();
    end();
    try { node.focus?.(); } catch { /* headless */ }
    try { node.setPointerCapture?.(e.pointerId); } catch { /* headless */ }
    drag = { pointerId: e.pointerId, x: Number(e.clientX) || 0, value: value(), moved: false, listeners: [] };
    listenForEnd(drag);
    setClass(node, 'is-dragging', true);
    onDrag(true);
  });
  node.addEventListener('pointermove', (e) => {
    if (!drag) return;
    if (!enabled()) { end(); return; }
    drag.moved = true;
    apply(fromDrag(e, drag));
  });
  for (const type of ['pointerup', 'pointercancel', 'lostpointercapture']) node.addEventListener(type, end);
  node.addEventListener('keydown', (e) => {
    if (!enabled()) return;
    const key = e?.key;
    const forward = key === 'ArrowRight' || key === 'ArrowUp' || key === 'PageUp';
    let next = null;
    if (key === 'Home') next = read(min);
    else if (key === 'End') next = read(max);
    else if (key?.startsWith?.('Arrow')) next = value() + (forward ? sign : -sign) * (e.shiftKey ? shiftStep : step);
    else if ((key === 'PageUp' || key === 'PageDown') && pageStep) next = value() + (forward ? sign : -sign) * pageStep;
    if (next === null || next === undefined) return;
    e.preventDefault?.();
    apply(next);
    save();
  });
  if (reset) {
    node.addEventListener('dblclick', () => {
      if (!enabled()) return;
      apply(reset());
      save();
    });
  }
  return { node, sync, end };
}
