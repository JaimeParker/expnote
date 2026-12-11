// Plans lanes start: the plans dashboard (PAGES.plans) with a deferred
// ctx.lanesReady starts its four API calls before lanesReady resolves, and a
// legacy ctx without lanesReady works identically. planLanes draws once at the real width when
// ResizeObserver exists, and falls back to the 1200 draw when it does not.
import assert from 'node:assert/strict';
const dom = (await import('./dom_shim.mjs')).installDom();
const { PAGES } = await import('/research/pages.js');
const { planLanes } = await import('/research/lanes.js');
const settle = () => new Promise((r) => setTimeout(r, 0));

const plans = [
  { id: 'PLAN-1', title: 'Plan One', status: 'draft', legacy: false, archived: false, path: 'p/PLAN-1.md', openItems: 0, decisionCount: 1, evCount: 0, resStatus: null },
];
const decisions = [
  { id: 'DEC-1', number: 1, title: 'A decision', date: '2026-05-01', status: 'confirmed', layer: 'research', plans: ['PLAN-1'], path: 'd/DEC-1.md' },
];
const payloads = {
  '/projects/mockid/home': {
    data: {
      plans: { total: 1, byStatus: { draft: 1 }, groups: [], hidden: { archived: 0, noPlanId: 0 } },
      decisions: { awaiting: [], total: 1 },
      todos: { items: [], total: 0, user: 0, agent: 0, derived: 0, manual: 0 },
      findings: { fail: 0, warn: 0, info: 0 },
      index: { built: '2026-05-01T00:00:00+00:00', ageSeconds: 0 },
      doctor: { summary: { ok: 1, warn: 0, fail: 0, info: 0 }, flags: [] },
      runs: { workspaces: [], recent: [] },
      methodology: { count: 0, topics: [], queue: { count: 0, rulingTexts: 0, openDecisions: 0, reviewDecisions: 0 } },
      today: '2026-06-01',
    },
  },
  '/projects/mockid/plans': { data: { plans } },
  '/projects/mockid/decisions': { data: { decisions } },
  '/projects/mockid/todos': { data: { todos: [], manual: { backend: 'store', writable: true, migrateCommand: null } } },
};
function fakeApi(calls) {
  return async (path) => {
    calls.push(path);
    const body = payloads[path.split('?')[0]];
    assert.ok(body, `unexpected request ${path}`);
    return body;
  };
}
const state = { homeLayout: 'default', projects: [{ id: 'mockid', name: 'Proj' }] };

// Deferred lanesReady: the API calls start before it resolves, and the page
// still waits for it (plan colours follow the plan list order).
{
  const calls = [];
  let resolveLanes;
  const lanesReady = new Promise((r) => { resolveLanes = r; });
  const ctx = { project: 'mockid', params: new URLSearchParams(), api: fakeApi(calls), state, lanesReady };
  let settled = false;
  const pending = PAGES.plans(ctx).then((view) => { settled = true; return view; });
  await settle();
  assert.deepEqual(calls, [
    '/projects/mockid/home',
    '/projects/mockid/plans',
    '/projects/mockid/decisions',
    '/projects/mockid/todos',
  ], 'APIs start before lanesReady resolves');
  assert.equal(settled, false, 'page waits for lanesReady');
  resolveLanes();
  const { node } = await pending;
  assert.equal(settled, true);
  const holder = node.byClass('lanes-scroll')[0];
  assert.ok(holder, 'lanes holder rendered');
  assert.equal(holder.byTag('svg').length, 0, 'no synchronous 1200 draw');
  holder.clientWidth = 900;
  dom.resize(holder);
  assert.equal(holder.byTag('svg').length, 1, 'ResizeObserver draws at real width');
}

// Legacy ctx without lanesReady: identical page, no waiting.
{
  const calls = [];
  const ctx = { project: 'mockid', params: new URLSearchParams(), api: fakeApi(calls), state };
  const { node } = await PAGES.plans(ctx);
  assert.equal(calls.length, 4);
  assert.ok(node.byClass('lanes-scroll')[0]);
  assert.ok(node.byClass('plans-panel')[0]);
}

// No ResizeObserver: the fallback draw still happens at once.
{
  const saved = globalThis.ResizeObserver;
  delete globalThis.ResizeObserver;
  try {
    const holder = planLanes({ project: 'mockid', plans, decisions, today: '2026-06-01' });
    assert.equal(holder.byTag('svg').length, 1, 'fallback draw without ResizeObserver');
  } finally {
    globalThis.ResizeObserver = saved;
  }
  const holder = planLanes({ project: 'mockid', plans, decisions, today: '2026-06-01' });
  assert.equal(holder.byTag('svg').length, 0, 'single draw deferred to the observer');
  holder.clientWidth = 800;
  dom.resize(holder);
  assert.equal(holder.byTag('svg').length, 1, 'observer draws once at real width');
}
console.log('ok');
