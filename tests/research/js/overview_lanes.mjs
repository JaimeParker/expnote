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
// Closed plans: the latest closed (by the closing decision's date, then its number) come
// first; only three show until the button opens the rest, and a status filter shows all.
{
  const row = (id, status, closedOn, closedDecision) => ({ ...plans[0], id, title: id, status, path: `p/${id}.md`, closedOn, closedDecision });
  const many = [
    row('PLAN-2', 'running', null, null),
    row('PLAN-3', 'closed', '2026-03-01', 'DEC-0003'),
    row('PLAN-4', 'closed', '2026-05-01', 'DEC-0009'),
    row('PLAN-5', 'superseded', '2026-05-01', 'DEC-0010'),
    row('PLAN-6', 'closed', '2026-04-01', 'DEC-0005'),
    row('PLAN-7', 'closed', '2026-01-01', 'DEC-0001'),
    row('PLAN-8', 'confirmed', null, null), // its result is confirmed; it is not closed yet
  ];
  payloads['/projects/mockid/plans'] = { data: { plans: many } };
  payloads['/projects/mockid/decisions'] = { data: { decisions: [
    { ...decisions[0], id: 'DEC-2', number: 2, date: '2026-05-01', plans: ['PLAN-2', 'PLAN-4'] },
    { ...decisions[0], id: 'DEC-3', number: 3, date: '2025-11-01', plans: ['PLAN-7'] },
  ] } };
  const ids = (rows) => rows.map((r) => r.byClass('plan-tag')[0]?.textContent || r.textContent.split(/\s/)[0]);
  const { node } = await PAGES.plans({ project: 'mockid', params: new URLSearchParams(), api: fakeApi([]), state });
  const finished = node.byTag('details').find((d) => d.getAttribute('id') === 'finished');
  const rows = finished.byClass('plan-row');
  assert.ok(ids(rows)[0].includes('PLAN-5') && ids(rows)[1].includes('PLAN-4') && ids(rows)[2].includes('PLAN-6'), ids(rows).join());
  assert.deepEqual(rows.map((r) => !!r.hidden), [false, false, false, true, true]);
  const more = finished.byClass('plan-rows-more')[0];
  assert.equal(more.textContent, 'Show all 5');
  assert.equal(more.getAttribute('aria-expanded'), 'false');
  more.dispatch('click');
  assert.deepEqual(rows.map((r) => !!r.hidden), [false, false, false, false, false]);
  assert.equal(more.textContent, 'Show only the latest 3');
  more.dispatch('click');
  assert.equal(rows[3].hidden, true);
  const running = node.byClass('plans-panel')[0].byClass('plan-rows')[0].byClass('plan-row');
  assert.equal(running.length, 2, 'every open plan shows');

  // The decisions chart names the same plans: every open one and the latest three finished.
  const chart = node.byClass('lanes-panel')[0];
  const lanes = () => {
    const holder = chart.byClass('lanes-scroll')[0];
    holder.clientWidth = 900;
    dom.resize(holder);
    return holder.byClass('lane-label').map((el) => el.textContent).sort();
  };
  const everyPlan = ['PLAN-2', 'PLAN-3', 'PLAN-4', 'PLAN-5', 'PLAN-6', 'PLAN-7', 'PLAN-8'];
  const labels = () => chart.byClass('axis-label').map((el) => el.textContent).join(' ');
  assert.deepEqual(lanes(), ['PLAN-2', 'PLAN-4', 'PLAN-5', 'PLAN-6', 'PLAN-8']);
  assert.doesNotMatch(labels(), /2025/, 'the dates are those of the lanes shown');
  const all = chart.byClass('plan-rows-more')[0];
  assert.equal(all.textContent, 'Show all 7 plans');
  assert.equal(all.getAttribute('aria-expanded'), 'false');
  all.dispatch('click');
  assert.deepEqual(lanes(), everyPlan);
  assert.match(labels(), /2025/);
  assert.equal(all.textContent, 'Hide earlier closed plans');
  all.dispatch('click');
  assert.equal(lanes().length, 5);

  const filtered = (await PAGES.plans({ project: 'mockid', params: new URLSearchParams('status=closed'), api: fakeApi([]), state })).node;
  const listed = filtered.byTag('details').find((d) => d.getAttribute('id') === 'finished');
  assert.equal(listed.byClass('plan-rows-more').length, 0, 'a status filter shows every plan');
  assert.ok(listed.byClass('plan-row').every((r) => !r.hidden));
  payloads['/projects/mockid/plans'] = { data: { plans } };
  payloads['/projects/mockid/decisions'] = { data: { decisions } };
  const few = (await PAGES.plans({ project: 'mockid', params: new URLSearchParams(), api: fakeApi([]), state })).node;
  assert.equal(few.byClass('plan-rows-more').length, 0, 'nothing to hide, no button');
}
console.log('ok');
