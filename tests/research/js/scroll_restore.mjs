// Reload scroll restoration (scroll-restore.js): adaptive decision
// matrix, reload precedence, settle window + user cancellation,
// poisoning guards, secondary containers, sessionStorage TTL/LRU.
// usage: RESEARCH_STATIC=<static dir> node --import ./register.mjs scroll_restore.mjs
import assert from 'node:assert/strict';
import {Element_, installDom} from './dom_shim.mjs';
const dom = installDom();
const settle = async (ms = 0) => new Promise(r => setTimeout(r, ms));
globalThis.IntersectionObserver = class { observe() {} disconnect() {} };
globalThis.MutationObserver = class { observe() {} disconnect() {} };
globalThis.getComputedStyle = () => ({getPropertyValue: () => ''});
globalThis.innerWidth = 1200; globalThis.innerHeight = 800;
const win = globalThis.window;
win.innerWidth = 1200; win.innerHeight = 800; win.scrollY = 0;
const scrollCalls = [];
win.scrollTo = (arg, y) => {
  const top = typeof arg === 'object' && arg !== null ? arg.top : y;
  scrollCalls.push(top);
  win.scrollY = top;
};
const S = await import('/research/scroll-restore.js');
const {resolveAdaptiveScroll, shouldRestoreOnNav, createScrollRestoration} = S;
const docEl = dom.root;
docEl.scrollHeight = 4800;
const main = dom.ids.main;

function fakeStorage() {
  const map = new Map();
  return {
    map,
    getItem: (k) => (map.has(k) ? map.get(k) : null),
    setItem: (k, v) => { map.set(k, String(v)); },
    removeItem: (k) => { map.delete(k); },
  };
}
function snap(over = {}) {
  return {
    routeKey: '#/p/x/plan/1', ts: 1_000_000, y: 1000, maxScroll: 4000,
    scrollHeight: 4800, viewportW: 1200, viewportH: 800, ratio: 0.25,
    anchor: {y: 1000, top: 100, key: {kind: 'id', value: 's5', fp: 'fp1', pos: 2}},
    contentVersion: 'sha1', containers: {},
    ...over,
  };
}
function metrics(over = {}) {
  return {
    maxScroll: 4000, scrollHeight: 4800, viewportW: 1200, viewportH: 800,
    currentScrollY: 0, barH: 56, contentVersion: 'sha1',
    ...over,
  };
}
function rect(el, top, bottom = top + 100) {
  el.getBoundingClientRect = () => ({top, bottom, left: 0, right: 100, width: 100, height: bottom - top});
  return el;
}
function elBy(tag, text, attrs = {}) {
  const node = document.createElement(tag);
  if (text) node.append(document.createTextNode(text));
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  return node;
}

// ---- 1. pure adaptive decision matrix -------------------------------------
{
  // nearTop / fits-viewport -> top
  assert.deepEqual(resolveAdaptiveScroll(snap({y: 50, ratio: 0.0125}), metrics(), null), {mode: 'top', y: 0});
  assert.deepEqual(resolveAdaptiveScroll(snap({y: 900, ratio: 0.005}), metrics(), null), {mode: 'top', y: 0});
  assert.equal(resolveAdaptiveScroll(snap(), metrics({maxScroll: 0}), null).mode, 'top');
  // T1 exact anchor survives a +2000px height shift
  const t1 = resolveAdaptiveScroll(snap(), metrics({maxScroll: 6000, scrollHeight: 6800}), {tier: 'exact', kind: 'id', alignedY: 3000});
  assert.deepEqual(t1, {mode: 'anchor', y: 3000});
  // T2 fingerprint elsewhere
  assert.deepEqual(
    resolveAdaptiveScroll(snap(), metrics({maxScroll: 6000, scrollHeight: 6800}), {tier: 'fingerprint', kind: 'block', alignedY: 2500}),
    {mode: 'anchor', y: 2500});
  // T3 bare semantic heading key kept even when fingerprint/version changed
  assert.deepEqual(
    resolveAdaptiveScroll(snap(), metrics({contentVersion: 'sha2'}), {tier: 'bare', kind: 'id', alignedY: 1500}),
    {mode: 'anchor', y: 1500});
  // T3 bare sequential data-block-idx: kept when version same + delta <= 50%
  assert.equal(
    resolveAdaptiveScroll(snap(), metrics({maxScroll: 4600, scrollHeight: 5400}), {tier: 'bare', kind: 'block', alignedY: 1100}).mode,
    'anchor');
  // ...rejected on >50% height delta -> falls through to ratio (25%)
  const rejH = resolveAdaptiveScroll(snap(), metrics({maxScroll: 8200, scrollHeight: 9000}), {tier: 'bare', kind: 'block', alignedY: 1100});
  assert.equal(rejH.mode, 'ratio'); assert.equal(rejH.y, 2050);
  // ...and rejected on version change -> T5 top
  assert.deepEqual(
    resolveAdaptiveScroll(snap(), metrics({contentVersion: 'sha2'}), {tier: 'bare', kind: 'block', alignedY: 1100}),
    {mode: 'top', y: 0});
  // T4 section-path fallback: heading survives, intra-section ratio applies
  const t4snap = snap({anchor: {y: 1000, top: 100, key: {kind: 'block', value: '9'}, sectionPath: 's5', sectionRatio: 0.5}});
  assert.deepEqual(
    resolveAdaptiveScroll(t4snap, metrics(), {tier: 'section', sectionAbsY: 2000, sectionHeight: 1000, sectionRatio: 0.5}),
    {mode: 'section', y: 2500});
  // T5 no match + content identity changed -> honest top
  assert.deepEqual(
    resolveAdaptiveScroll(snap(), metrics({contentVersion: 'sha2'}), {tier: 'none'}),
    {mode: 'top', y: 0});
  // at-bottom preservation
  assert.deepEqual(
    resolveAdaptiveScroll(snap({y: 3995, ratio: 3995 / 4000}), metrics({maxScroll: 5000, scrollHeight: 5800}), null),
    {mode: 'bottom', y: 5000});
  // viewport reflow -> proportional ratio (not pixel)
  const reflow = resolveAdaptiveScroll(snap({y: 1200, ratio: 0.25}), metrics({maxScroll: 6000, scrollHeight: 6800, viewportW: 800}), null);
  assert.deepEqual(reflow, {mode: 'ratio', y: 1500});
  // deltaH <= 25% -> clamped pixel; > 25% -> proportional ratio
  assert.deepEqual(
    resolveAdaptiveScroll(snap(), metrics({maxScroll: 4600, scrollHeight: 5400}), null),
    {mode: 'pixel', y: 1000});
  assert.deepEqual(
    resolveAdaptiveScroll(snap(), metrics({maxScroll: 7200, scrollHeight: 8000}), null),
    {mode: 'ratio', y: 1800});
  console.log('adaptive decision matrix passed');
}

// ---- 2. reload precedence ---------------------------------------------------
{
  assert.equal(shouldRestoreOnNav({navType: 'reload', isBootRoute: true, hasSnapshot: true}), 'reload');
  assert.equal(shouldRestoreOnNav({navType: 'navigate', isBootRoute: true, hasSnapshot: true}), null);
  assert.equal(shouldRestoreOnNav({navType: 'navigate', fromHistory: true, hasSnapshot: true}), 'history');
  assert.equal(shouldRestoreOnNav({navType: 'reload', isBootRoute: true, hasSnapshot: true, silent: true}), null);
  assert.equal(shouldRestoreOnNav({navType: 'reload', isBootRoute: true, hasSnapshot: true, bfcache: true}), null);
  assert.equal(shouldRestoreOnNav({navType: 'reload', isBootRoute: false, hasSnapshot: true}), null);

  const storage = fakeStorage();
  const route = '#/p/x/plan/1?section=3.2';
  S.saveSnapshot(snap({routeKey: route, ts: Date.now(), y: 5000}), storage, Date.now());
  win.location.hash = route;
  // F5 on a URL carrying ?section= : reload restore wins for position.
  const reloaded = createScrollRestoration({window: win, document, storage, navType: 'reload'});
  reloaded.init();
  const armed = reloaded.resolveForShow(route, {});
  assert.equal(armed?.mode, 'reload');
  assert.equal(armed.snapshot.y, 5000);
  // Fresh navigate to the same URL: no restore (deep link jumps as before).
  const fresh = createScrollRestoration({window: win, document, storage, navType: 'navigate'});
  fresh.init();
  assert.equal(fresh.resolveForShow(route, {}), null);
  // Back/forward to it: history restore.
  assert.equal(fresh.resolveForShow(route, {fromHistory: true})?.mode, 'history');
  // Silent refresh never arms.
  assert.equal(reloaded.resolveForShow(route, {silent: true}), null);
  // Expired snapshot never arms.
  const staleStorage = fakeStorage();
  S.saveSnapshot(snap({routeKey: route, ts: Date.now() - S.SCROLL_TTL_MS - 1}), staleStorage, Date.now());
  const staleCtl = createScrollRestoration({window: win, document, storage: staleStorage, navType: 'reload'});
  staleCtl.init();
  assert.equal(staleCtl.resolveForShow(route, {}), null);
  console.log('reload precedence passed');
}

// ---- 3. settle window + golden rule of user agency -------------------------
{
  const storage = fakeStorage();
  win.location.hash = '#/p/x/plan/1';
  const ctl = createScrollRestoration({window: win, document, storage, navType: 'reload'});
  ctl.init();
  const root = elBy('div', null);
  const heading = rect(elBy('h2', 'Alpha', {id: 's1'}), 1100, 1200);
  root.append(heading);
  main.replaceChildren(root);
  win.scrollY = 0;
  scrollCalls.length = 0;
  const {fingerprintOf} = await import('/research/scroll-restore.js');
  const snapshot = snap({anchor: {y: 1000, top: 100, key: {kind: 'id', value: 's1', fp: fingerprintOf(heading), pos: 0}}});
  const applied = ctl.applyRestore({root, snapshot, contentVersion: 'sha1'});
  assert.equal(applied.decision.mode, 'anchor');
  assert.equal(scrollCalls.at(-1), 1000); // 0 + (1100 - 100)
  // Layout grows (KaTeX): heading now sits 200px lower in the viewport.
  rect(heading, 300, 400);
  dom.resize(main);
  await settle(280); // quiet window ~200ms
  assert.equal(scrollCalls.at(-1), 1200, 'settle re-aligns after growth: 1000 + (300 - 100)');
  // First user gesture cancels permanently -- even if layout grows again.
  const handle = ctl.state.settle;
  dom.fireWindow('wheel', {});
  assert.equal(handle.cancelled, true);
  rect(heading, 900, 1000);
  const callsBefore = scrollCalls.length;
  dom.resize(main);
  await settle(280);
  assert.equal(scrollCalls.length, callsBefore, 'no restore after user cancellation');
  main.replaceChildren();
  console.log('settle window + user cancellation passed');
}

// ---- 4. poisoning guard ------------------------------------------------------
{
  const storage = fakeStorage();
  win.location.hash = '#/p/x/plan/1';
  docEl.scrollHeight = 4800;
  const ctl = createScrollRestoration({window: win, document, storage, navType: 'navigate'});
  ctl.init();
  const root = elBy('div', null);
  root.append(rect(elBy('h2', 'Alpha', {id: 's1'}), 100, 140));
  main.replaceChildren(root);
  win.scrollY = 3000;
  const saved = ctl.captureNow();
  assert.equal(saved.y, 3000);
  assert.equal(S.loadSnapshot('#/p/x/plan/1', storage, Date.now()).y, 3000);
  // Skeleton / busy main at scroll 0 must never overwrite the real position.
  main.setAttribute('aria-busy', 'true');
  win.scrollY = 0;
  assert.equal(ctl.captureNow(), null);
  assert.equal(ctl.flushCapture(), null);
  assert.equal(S.loadSnapshot('#/p/x/plan/1', storage, Date.now()).y, 3000);
  main.removeAttribute('aria-busy');
  // No mounted view: also suppressed.
  main.replaceChildren();
  assert.equal(ctl.captureNow(), null);
  assert.equal(S.loadSnapshot('#/p/x/plan/1', storage, Date.now()).y, 3000);
  // Navigating suppression.
  root.append(rect(elBy('h2', 'Beta', {id: 's2'}), 100, 140));
  main.replaceChildren(root);
  ctl.beginNavigation();
  win.scrollY = 0;
  assert.equal(ctl.captureNow(), null);
  ctl.endNavigation();
  win.scrollY = 2500;
  assert.equal(ctl.captureNow().y, 2500);
  main.replaceChildren();
  console.log('poisoning guard passed');
}

// ---- 5. enhanced capture/match + secondary containers ------------------------
{
  const root = elBy('div', null);
  const intro = rect(elBy('h2', 'Intro', {id: 'intro'}), 900, 940);
  const section = rect(elBy('div', 'History text', {'data-section': 'history'}), 40, 300);
  const next = rect(elBy('h2', 'Next', {id: 'next'}), 950, 990);
  root.append(intro, section, next);
  win.scrollY = 2000;
  const captured = S.captureScrollAnchor(root, win);
  assert.equal(captured.key.kind, 'section');
  assert.equal(captured.key.value, 'history');
  assert.equal(captured.sectionPath, 'intro');
  // Bare semantic match on the new tree: fingerprint changed, kind/value kept.
  const changed = elBy('div', 'History text rewritten', {'data-section': 'history'});
  rect(changed, 200, 400);
  const root2 = elBy('div', null);
  root2.append(rect(elBy('h2', 'Intro', {id: 'intro'}), 900, 940), changed);
  win.scrollY = 1000;
  const match = S.matchScrollAnchor(captured, root2, win);
  assert.equal(match.tier, 'bare');
  const decision = resolveAdaptiveScroll(snap({y: 2000, anchor: captured}), metrics({currentScrollY: 1000}), match);
  assert.equal(decision.mode, 'anchor');
  assert.equal(decision.y, 1160); // 1000 + (200 - 40)
  // T4 section-path match through the DOM matcher.
  const orphan = {y: 2000, top: 100, key: {kind: 'block', value: '7', fp: 'nope'}, sectionPath: 'intro', sectionRatio: 0.5};
  const match4 = S.matchScrollAnchor(orphan, root, win);
  assert.equal(match4.tier, 'section');
  win.scrollY = 500;
  const decision4 = resolveAdaptiveScroll(snap({y: 2000, anchor: orphan}), metrics({currentScrollY: 500}), match4);
  assert.equal(decision4.mode, 'section');

  // Secondary containers capture + restore.
  const panel = elBy('aside', null, {class: 'annotation-panel'});
  panel.scrollTop = 300; panel.scrollHeight = 2000; panel.clientHeight = 500;
  rect(panel, 0, 500);
  const card = elBy('div', 'note', {'data-ann-id': 'ANN-1'});
  rect(card, 200, 300);
  panel.append(card);
  const preview = elBy('div', null, {class: 'preview-body'});
  preview.scrollTop = 400; preview.scrollHeight = 2000; preview.clientHeight = 500;
  const host = elBy('div', null);
  host.append(panel, preview);
  const containers = S.captureContainers(host, {selId: 'RES-1'});
  assert.equal(containers.annotationPanel.scrollTop, 300);
  assert.equal(containers.annotationPanel.annId, 'ANN-1');
  assert.equal(containers.previewBody.selId, 'RES-1');
  // Annotation panel: restore by card position.
  const panel2 = elBy('aside', null, {class: 'annotation-panel'});
  panel2.scrollTop = 0; panel2.scrollHeight = 2000; panel2.clientHeight = 500;
  rect(panel2, 0, 500);
  const card2 = elBy('div', 'note', {'data-ann-id': 'ANN-1'});
  rect(card2, 800, 900);
  panel2.append(card2);
  assert.equal(S.restoreContainerScroll(containers.annotationPanel, panel2, {annotation: true}), true);
  assert.equal(panel2.scrollTop, 600); // 0 + (800 - 0) - offset(200)
  // Preview body: matching sel restores pixels, mismatched sel keeps 0.
  const preview2 = elBy('div', null, {class: 'preview-body'});
  preview2.scrollTop = 0; preview2.scrollHeight = 2000; preview2.clientHeight = 500;
  assert.equal(S.restoreContainerScroll(containers.previewBody, preview2, {selId: 'OTHER'}), false);
  assert.equal(preview2.scrollTop, 0);
  assert.equal(S.restoreContainerScroll(containers.previewBody, preview2, {selId: 'RES-1'}), true);
  assert.equal(preview2.scrollTop, 400);
  console.log('enhanced capture + secondary containers passed');
}

// ---- 6. sessionStorage TTL / LRU cap / throwing storage -----------------------
{
  const storage = fakeStorage();
  const t0 = 5_000_000;
  for (let i = 0; i < 30; i++) {
    S.saveSnapshot(snap({routeKey: `#/p/x/r${i}`, ts: t0 + i}), storage, t0 + i);
  }
  const entries = S.loadSnapshots(storage, t0 + 100);
  assert.equal(entries.length, 25);
  assert.equal(entries[0].routeKey, '#/p/x/r29');
  assert.equal(S.loadSnapshot('#/p/x/r0', storage, t0 + 100), null, 'oldest evicted by LRU cap');
  assert.ok(S.loadSnapshot('#/p/x/r29', storage, t0 + 100));
  // Re-saving a route refreshes it instead of duplicating.
  S.saveSnapshot(snap({routeKey: '#/p/x/r29', ts: t0 + 200, y: 777}), storage, t0 + 200);
  assert.equal(S.loadSnapshots(storage, t0 + 200).filter(e => e.routeKey === '#/p/x/r29').length, 1);
  assert.equal(S.loadSnapshot('#/p/x/r29', storage, t0 + 200).y, 777);
  // TTL expiry: now - ts > TTL -> gone.
  assert.equal(S.loadSnapshot('#/p/x/r29', storage, t0 + 200 + S.SCROLL_TTL_MS + 1), null);
  // Throwing storage (private mode): graceful no-op everywhere.
  const throwing = {
    getItem() { throw new Error('denied'); },
    setItem() { throw new Error('denied'); },
    removeItem() { throw new Error('denied'); },
  };
  assert.equal(S.saveSnapshot(snap(), throwing, Date.now()), false);
  assert.equal(S.loadSnapshot('#/p/x/plan/1', throwing, Date.now()), null);
  const ctl = createScrollRestoration({window: win, document, storage: throwing, navType: 'navigate'});
  ctl.init();
  const root = elBy('div', null);
  root.append(rect(elBy('h2', 'Alpha', {id: 's1'}), 100, 140));
  main.replaceChildren(root);
  win.scrollY = 1234;
  assert.equal(ctl.captureNow().y, 1234, 'capture still computes; only persistence is a no-op');
  assert.equal(ctl.resolveForShow('#/p/x/plan/1', {fromHistory: true}), null);
  main.replaceChildren();
  console.log('storage TTL/LRU/no-throw passed');
}

// ---- 7. review regressions: one-shot boot, version hygiene, route-key sync,
// last-section T4, pre-swap user agency, consumed ctx.scrollRestore ----------
{
  // (1) 'reload' arming is strictly one-shot: a fresh navigation back to
  // the boot route must NOT re-arm (history still restores).
  const storage = fakeStorage();
  const route = '#/p/x/plan/1';
  S.saveSnapshot(snap({routeKey: route, ts: Date.now(), y: 3000}), storage, Date.now());
  win.location.hash = route;
  const boot = createScrollRestoration({window: win, document, storage, navType: 'reload'});
  boot.init();
  assert.equal(boot.resolveForShow(route, {})?.mode, 'reload');
  assert.equal(boot.resolveForShow('#/p/x/plan/2', {}), null, 'navigated away');
  assert.equal(boot.resolveForShow(route, {}), null, 'fresh click back to boot route does NOT re-arm reload');
  assert.equal(boot.resolveForShow(route, {fromHistory: true})?.mode, 'history', 'back/forward still restores');
  console.log('one-shot reload arming passed');
}
{
  // (2) setContentVersion on non-armed routes + cleared on route switch:
  // T5 fires on the first reload after a doc change; no version leaks.
  const storage = fakeStorage();
  const route = '#/p/x/plan/1';
  win.location.hash = route;
  const ctl = createScrollRestoration({window: win, document, storage, navType: 'navigate'});
  ctl.init();
  const root = elBy('div', null);
  root.append(rect(elBy('h2', 'Alpha', {id: 's1'}), 100, 140));
  main.replaceChildren(root);
  win.scrollY = 900;
  ctl.setContentVersion('shaA');
  assert.equal(ctl.captureNow().contentVersion, 'shaA');
  ctl.setContentVersion(null);
  assert.equal(ctl.state.contentVersion, null, 'null clears');
  assert.equal(ctl.captureNow().contentVersion, undefined, 'cleared version omitted from snapshot');
  assert.equal(S.loadSnapshot(route, storage, Date.now()).contentVersion, undefined);
  ctl.setContentVersion('shaB');
  ctl.beginNavigation();
  assert.equal(ctl.state.contentVersion, null, 'beginNavigation resets: no leak to next route');
  ctl.endNavigation();
  // First reload after the doc changed underneath (version reported by a
  // non-armed mount): no anchor match + changed identity -> honest top.
  ctl.setContentVersion('docB');
  const gone = snap({contentVersion: 'docA', anchor: {y: 1000, top: 100, key: {kind: 'id', value: 'gone', fp: 'x', pos: 0}}});
  const applied = ctl.applyRestore({root, snapshot: gone});
  assert.deepEqual(applied.decision, {mode: 'top', y: 0});
  main.replaceChildren();
  console.log('contentVersion hygiene passed');
}
{
  // (3) syncRouteKey flushes the outgoing key before switching to ?sel=.
  const storage = fakeStorage();
  win.location.hash = '#/p/x/list';
  const ctl = createScrollRestoration({window: win, document, storage, navType: 'navigate'});
  ctl.init();
  const root = elBy('div', null);
  root.append(rect(elBy('h2', 'Alpha', {id: 's1'}), 100, 140));
  main.replaceChildren(root);
  win.scrollY = 1111;
  ctl.syncRouteKey('#/p/x/list?sel=D1');
  assert.equal(S.loadSnapshot('#/p/x/list', storage, Date.now()).y, 1111, 'outgoing key flushed');
  assert.equal(ctl.state.currentRouteKey, '#/p/x/list?sel=D1');
  win.scrollY = 2222;
  ctl.syncRouteKey('#/p/x/list?sel=D2');
  assert.equal(S.loadSnapshot('#/p/x/list?sel=D1', storage, Date.now()).y, 2222);
  assert.equal(S.loadSnapshot('#/p/x/list', storage, Date.now()).y, 1111, 'no cross-route poisoning');
  main.replaceChildren();
  console.log('syncRouteKey passed');
}
{
  // (4) Last-section T4: section runs to the content bottom (4800),
  // not height 0, so the intra-section ratio restores properly.
  const root = elBy('div', null);
  root.append(rect(elBy('h2', 'Last', {id: 'last-sec'}), 300, 340));
  win.scrollY = 1000;
  const orphan = {y: 2000, top: 100, key: {kind: 'block', value: '9', fp: 'nope'}, sectionPath: 'last-sec', sectionRatio: 0.5};
  const m = S.matchScrollAnchor(orphan, root, win);
  assert.equal(m.tier, 'section');
  assert.equal(m.sectionHeight, 3500, '4800 bottom - 1300 absY');
  const d = resolveAdaptiveScroll(snap({y: 2000, anchor: orphan}), metrics({currentScrollY: 1000}), m);
  assert.deepEqual(d, {mode: 'section', y: 3050}, '1300 + 0.5 * 3500');
  console.log('last-section T4 passed');
}
{
  // (5) Pre-swap user gesture cancels the armed restore before
  // applyRestore runs; isTrusted:false never cancels; reapply() works
  // while armed and is a no-op once cancelled.
  const storage = fakeStorage();
  const route = '#/p/x/plan/1';
  S.saveSnapshot(snap({routeKey: route, ts: Date.now(), y: 1000}), storage, Date.now());
  win.location.hash = route;
  const root = elBy('div', null);
  root.append(rect(elBy('h2', 'Alpha', {id: 's1'}), 100, 140));
  main.replaceChildren(root);
  const ctl = createScrollRestoration({window: win, document, storage, navType: 'reload'});
  ctl.init();
  const armed = ctl.resolveForShow(route, {});
  assert.equal(armed?.mode, 'reload');
  scrollCalls.length = 0;
  win.scrollY = 0;
  dom.fireWindow('wheel', {}); // trusted user wheel during the fetch/math wait
  assert.equal(ctl.state.restoreCancelled, true, 'pre-swap gesture cancels permanently');
  assert.equal(ctl.applyRestore({root, snapshot: armed.snapshot}), null, 'cancelled restore never applies');
  assert.equal(scrollCalls.length, 0);
  assert.equal(ctl.reapply(), null, 'reapply is a no-op once cancelled');
  assert.equal(scrollCalls.length, 0);
  // Synthetic untrusted events do not cancel a fresh armed restore.
  const ctl2 = createScrollRestoration({window: win, document, storage, navType: 'reload'});
  ctl2.init();
  const armed2 = ctl2.resolveForShow(route, {});
  assert.equal(armed2?.mode, 'reload');
  dom.fireWindow('wheel', {isTrusted: false});
  assert.equal(ctl2.state.restoreCancelled, false, 'isTrusted:false does NOT cancel');
  const applied2 = ctl2.applyRestore({root, snapshot: armed2.snapshot});
  assert.ok(applied2, 'uncancelled restore applies');
  assert.equal(scrollCalls.at(-1), 1000);
  win.scrollY = 0;
  assert.ok(ctl2.reapply(), 'reapply re-runs while armed and not cancelled');
  assert.equal(scrollCalls.at(-1), 1000);
  ctl2.cancelRestore('test-done');
  main.replaceChildren();
  console.log('pre-swap user agency passed');
}
{
  // (6) Consumed ctx.scrollRestore: the first AnnotatableDocPage mount
  // reapplies via the handle (after annotate(), panel present), consumes
  // the handle, and a later in-place reload never reapplies it.
  Object.defineProperty(Element_.prototype, 'parentElement', {configurable: true, get() { return this.parentNode; }});
  function matchesPart(el, part) {
    if (part === '.math[data-display]') return (el.getAttribute('class') || '').split(/\s+/).includes('math') && el.hasAttribute('data-display');
    if (part.startsWith('.')) return (el.getAttribute('class') || '').split(/\s+/).includes(part.slice(1));
    if (part.startsWith('#')) return el.getAttribute('id') === part.slice(1);
    if (part.startsWith('[')) { const inner = part.slice(1, -1), eq = inner.indexOf('='); return el.hasAttribute(eq >= 0 ? inner.slice(0, eq) : inner) && (eq < 0 || el.getAttribute(inner.slice(0, eq)) === inner.slice(eq + 1).replace(/^"|"$/g, '')); }
    return el.tagName.toLowerCase() === part.toLowerCase();
  }
  Element_.prototype.matches = function (selector) { return selector.split(',').some(p => matchesPart(this, p.trim())); };
  Element_.prototype.closest = function (selector) { for (let n = this; n; n = n.parentElement) if (n.matches?.(selector)) return n; return null; };
  Element_.prototype.querySelectorAll = function (selector) { return this.query(el => selector.split(',').some(p => matchesPart(el, p.trim()))); };
  Element_.prototype.scrollIntoView = function () { this.scrolledIntoView = true; };
Object.defineProperty(Element_.prototype, 'innerHTML', {configurable: true, set(html) { this.replaceChildren(); const stack = [this]; for (const part of html.match(/<[^>]+>|[^<]+/g) || []) { const parent = stack.at(-1); if (part.startsWith('</')) stack.pop(); else if (part.startsWith('<')) { const [, tag] = part.match(/^<(\w+)/); const el = document.createElement(tag); for (const [, name, value] of part.matchAll(/([\w-]+)="([^"]*)"/g)) el.setAttribute(name, value); parent.append(el); if (!/\/>$/.test(part)) stack.push(el); } else parent.append(document.createTextNode(part)); } }, get() { return this.raw ?? ''; }});
  globalThis.getComputedStyle = () => ({display: 'block', visibility: 'visible', userSelect: 'auto', overflow: 'visible', overflowX: 'visible', overflowY: 'visible', getPropertyValue: () => ''});
  const {AnnotatableDocPage} = await import('/research/doc-page.js');
  const calls = {reapply: 0, secondary: 0, panelAtReapply: false};
  const handle = {
    snapshot: snap({y: 1000, containers: {annotationPanel: {scrollTop: 120, maxScroll: 900, ratio: 120 / 900, annId: 'ANN-1', offset: 0}}}),
    mode: 'reload', routeKey: '#/p/x/plan/1', token: 1,
    reapply: () => { calls.reapply++; calls.panelAtReapply = page.node.byClass('annotation-panel').length > 0; },
    restoreSecondary: () => { calls.secondary++; },
  };
  const ctx = {project: 'test', params: new URLSearchParams(), scrollRestore: handle};
  class SRPage extends AnnotatableDocPage {
    async fetch() {
      return {title: 'T', html: '<h2 id="s1">Section</h2><p>body text</p>', annotation: {kind: 'plan', docId: 'DOC-1', sha256: 'sha1', versionSeq: 1, currentRecorded: true, versions: [], annotations: [], capabilities: {annotate: true}}};
    }
  }
  const page = new SRPage(ctx);
  document.body.append(page.node);
  await page.load();
  await settle(30);
  assert.equal(calls.reapply, 1, 'first mount reapplies the armed restore');
  assert.equal(calls.panelAtReapply, true, 'reapply runs after annotate() mounts the panel');
  assert.equal(ctx.scrollRestore, null, 'ctx.scrollRestore consumed after first mount');
  await page.reload();
  await settle(30);
  assert.equal(calls.reapply, 1, 'in-place reload never re-applies the boot snapshot');
  assert.equal(calls.secondary, 1, 'secondary restore also runs exactly once');
  assert.equal(ctx.scrollRestore, null);
  page.destroy();
  console.log('consumed ctx.scrollRestore passed');
}

// 7g. restoreActiveSecondary respects user cancellation and token mismatch
{
  const storage = fakeStorage();
  const route = '#/p/x/methodology/doc/DOC-9';
  const now = Date.now();
  S.saveSnapshot(snap({
    routeKey: route,
    ts: now,
    y: 900,
    containers: { annotationPanel: { scrollTop: 240, maxScroll: 800, ratio: 0.3, annId: null, offset: 0 } },
  }), storage, now);
  win.location.hash = route;
  const panel = document.createElement('div');
  panel.setAttribute('class', 'annotation-panel');
  panel.scrollHeight = 1200; panel.clientHeight = 400; panel.scrollTop = 0;
  main.replaceChildren(panel);
  const ctrl = createScrollRestoration({ window: win, document, storage, navType: 'reload' });
  ctrl.init();
  const armed = ctrl.resolveForShow(route, {});
  assert.ok(armed, 'reload armed');
  assert.equal(ctrl.restoreActiveSecondary(main, { token: armed.token + 99 }), false, 'stale token refuses secondary restore');
  assert.equal(panel.scrollTop, 0);
  assert.equal(ctrl.restoreActiveSecondary(main, { token: armed.token }), true, 'matching active token restores secondary');
  assert.equal(panel.scrollTop, 240);
  panel.scrollTop = 50;
  dom.fireWindow('wheel', {});
  assert.equal(ctrl.restoreActiveSecondary(main, { token: armed.token }), false, 'cancelled restore refuses secondary restore');
  assert.equal(panel.scrollTop, 50, 'panel scroll untouched after user cancellation');
  main.replaceChildren();
  console.log('restoreActiveSecondary cancellation guard passed');
}

// 7h. Boot shell (<main><noscript>...</noscript></main>) and skeleton never poison saved snapshot
{
  const storage = fakeStorage();
  const route = '#/p/off2on/methodology/doc/DOC-0047';
  const now = Date.now();
  S.saveSnapshot(snap({ routeKey: route, ts: now, y: 1600 }), storage, now);
  win.location.hash = route;
  win.scrollY = 0;
  const noscript = document.createElement('noscript');
  noscript.append(document.createElement('p'));
  main.replaceChildren(noscript);
  const ctrl = createScrollRestoration({ window: win, document, storage, navType: 'reload' });
  ctrl.init();
  assert.equal(ctrl.flushOutgoingRoute(), null, 'noscript boot shell must not overwrite saved snapshot');
  assert.equal(ctrl.flushCapture(), null, 'pagehide on noscript boot shell must not overwrite saved snapshot');
  const skel = document.createElement('div');
  skel.setAttribute('class', 'skeleton');
  main.replaceChildren(skel);
  assert.equal(ctrl.flushOutgoingRoute(), null, 'skeleton must not overwrite saved snapshot');
  const armed = ctrl.resolveForShow(route, {});
  assert.equal(armed?.mode, 'reload');
  assert.equal(armed?.snapshot?.y, 1600, 'saved y=1600 survives boot intact');
  main.replaceChildren();
  console.log('noscript/skeleton boot poisoning guard passed');
}

console.log('ok');
