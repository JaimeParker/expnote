// The Methodology Blueprint page, static/methodology-blueprint.js, exercised under Node
// against synthetic payloads only (all content is invented): empty state, grid and
// generated line, pipeline outline/detail/formula/inline decision, badges, later switch
// (non-dirty for revisit.js), needs-attention, diff and historical versions, sorted
// records with comments/moves, waiting proposal review and PAGE_STALE, and live i18n.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const {installDom, toHtml, walk} = await import('./dom_shim.mjs');
installDom();

const {blueprintPage} = await import('/research/methodology-blueprint.js');
const {PAGES} = await import('/research/pages.js');
const {route} = await import('/research/ui.js');
const {hasWorkInProgress} = await import('/research/revisit.js');
const i18n = await import('/research/i18n-research.js');

const settle = async () => {
  for (let i = 0; i < 6; i++) await new Promise((r) => setTimeout(r, 0));
};
const clone = (x) => JSON.parse(JSON.stringify(x));
const safe = (node) => assert.doesNotMatch(toHtml(node), /\[object (?:Object|HTMLElement)\]|>undefined<|>null</);
const byClass = (root, name) => root.byClass(name);
const byAttr = (root, name, value) => root.query((e) => e.getAttribute && e.getAttribute(name) === value);
const button = (root, act, option) => root.query((e) => e.tagName === 'BUTTON' && e.getAttribute('data-act') === act && (option === undefined || e.getAttribute('data-option') === option))[0];
const fill = (el, value) => {
  el.value = value;
  el.dispatch('input', {target: el});
};
const optionValue = (o) => (o.value !== undefined && o.value !== null && String(o.value) !== '' ? String(o.value) : String(o.getAttribute('value') ?? ''));

// ---- synthetic payloads (invented content only) --------------------------------------
const PHASES = [
  {key: 'prepare', phase_key: 'prepare', title: 'Preparation', position: 1},
  {key: 'train', phase_key: 'train', title: 'Training', position: 2},
  {key: 'eval', phase_key: 'eval', title: 'Evaluation', position: 3},
];
const PARTS = [
  {key: 'data', part_key: 'data', title: 'Data', position: 1},
  {key: 'model', part_key: 'model', title: 'Model', position: 2},
  {key: 'filter', part_key: 'filter', title: 'Filtering', position: 3},
];

const OPEN_DECISION = {
  id: 'DSN-0002',
  title: 'Which loss?',
  question: 'Which loss should we use?',
  status: 'open',
  version: 2,
  decidedBy: 'agent:test-model',
  chosen: null,
  options: [{label: 'a', text: 'Mean squared error'}, {label: 'b', text: 'Cross-entropy'}],
  willSupersede: [],
  findings: [],
  plans: [],
  raisedIn: ['toy'],
  sources: [],
};
const REVIEW_DECISION = {
  id: 'DSN-0003',
  title: 'Reviewed choice',
  question: 'Which threshold?',
  status: 'review',
  version: 4,
  decidedBy: 'user',
  chosen: {label: 'a', text: 'Keep it'},
  options: [{label: 'a', text: 'Keep it'}, {label: 'b', text: 'Change it'}],
  reviewMarks: [{reason: 'Placeholder review reason.'}],
  willSupersede: [],
  findings: [],
  plans: [],
  raisedIn: [],
  sources: [],
};

function makeStep(overrides) {
  return {
    key: 'step-x',
    step_key: 'step-x',
    title: 'Placeholder step',
    summary: 'Placeholder summary.',
    formula: '',
    phase: 'prepare',
    phaseKey: 'prepare',
    part: 'data',
    partKey: 'data',
    position: 1,
    scope: 'now',
    extends: null,
    appliesAlsoTo: [],
    alsoPhases: [],
    state: 'settled',
    states: ['settled'],
    disagreement: '',
    notNeededBecause: '',
    document: null,
    records: [],
    risks: [],
    riskIds: [],
    stale: false,
    staleReasons: [],
    superseded: [],
    newRecords: [],
    comments: [],
    history: [],
    ...overrides,
  };
}

// The flow the server derives from the steps alone (see `_flow` in methodology_blueprint.py; the
// Python tests check that side against a real store). Here it is rebuilt from the fixture steps.
function flowFor(steps, phases = PHASES, parts = PARTS) {
  const byKey = new Map(steps.map((s) => [s.key, s]));
  const out = {phases: [], later: [], laterOnlyParts: []};
  for (const phase of phases) {
    const own = steps
      .filter((s) => s.scope === 'now' && s.phase === phase.key)
      .sort((a, b) => a.position - b.position || a.key.localeCompare(b.key));
    const carriedOver = [];
    for (const from of phases) {
      for (const s of steps.filter((x) => x.scope === 'now' && x.phase === from.key && (x.appliesAlsoTo || []).includes(phase.key))) {
        carriedOver.push({stepKey: s.key, partKey: s.part, fromPhase: from.key, state: s.state, states: s.states});
      }
    }
    out.phases.push({
      phaseKey: phase.key, title: phase.title, position: phase.position,
      total: own.length, settled: own.filter((s) => s.state === 'settled').length,
      parts: parts
        .map((p) => ({partKey: p.key, title: p.title, stepKeys: own.filter((s) => s.part === p.key).map((s) => s.key)}))
        .filter((g) => g.stepKeys.length),
      carriedOver,
    });
  }
  out.later = steps.filter((s) => s.scope === 'later').map((s) => ({stepKey: s.key, partKey: s.part, extends: s.extends, state: s.state}));
  const nowParts = new Set(steps.filter((s) => s.scope === 'now').map((s) => s.part));
  out.laterOnlyParts = parts.filter((p) => !nowParts.has(p.key) && steps.some((s) => s.scope === 'later' && s.part === p.key)).map((p) => p.key);
  void byKey;
  return out;
}

function basePayload() {
  const steps = [
    makeStep({
      key: 'step-dedup', step_key: 'step-dedup', phase: 'prepare', phaseKey: 'prepare', part: 'data', partKey: 'data', position: 1,
      title: 'Remove duplicates', shortLabel: 'Deduplicate', summary: 'Remove duplicate rows once at loading.',
      formula: '$f(x) = x^2$',
      appliesAlsoTo: ['train'], alsoPhases: ['train'],
      state: 'settled', states: ['settled'],
      records: [
        {
          id: 'DSN-0001', rec_id: 'DSN-0001', kind: 'decision', title: 'Duplicates removed at loading',
          shortTitle: 'Deduplicate at load', status: 'decided', state: 'decided', role: 'settles',
          note: 'Applies at loading.', decidedBy: 'user', choiceMigrated: false,
        },
        {id: 'RSK-0001', rec_id: 'RSK-0001', kind: 'risk', title: 'Huge input is slow', shortTitle: 'Huge input slow', status: 'open', state: 'open', role: 'risk', note: ''},
      ],
      risks: [{id: 'RSK-0001', kind: 'risk', title: 'Huge input is slow', status: 'open'}],
      riskIds: ['RSK-0001'],
      comments: [{commentId: 1, body: 'Check this step.', at: '2026-12-01T10:00:00', version: 1}],
      history: [
        {version: 1, versionId: 1, seq: 1, status: 'approved', approvedAt: '2026-12-01T09:00:00', createdAt: '2026-11-30T09:00:00', title: 'Remove duplicates', summary: 'Old wording.'},
      ],
    }),
    makeStep({
      key: 'step-open', step_key: 'step-open', phase: 'prepare', phaseKey: 'prepare', part: 'model', partKey: 'model', position: 2,
      title: 'Choose loss', summary: 'Pick the loss to start with.',
      state: 'open', states: ['open'],
      records: [
        {
          id: 'DSN-0002', rec_id: 'DSN-0002', kind: 'decision', title: 'Which loss?',
          shortTitle: 'Loss choice', status: 'open', state: 'open', role: 'open', note: '',
          decision: clone(OPEN_DECISION),
        },
      ],
      newRecords: [{id: 'QST-0001', kind: 'question', title: 'What about noisy labels?', status: 'open'}],
    }),
    makeStep({
      key: 'step-review', step_key: 'step-review', phase: 'train', phaseKey: 'train', part: 'filter', partKey: 'filter', position: 1,
      title: 'Score samples', summary: 'Score each sample before filtering.',
      state: 'in_conflict', states: ['in_conflict', 'under_review'],
      disagreement: 'DSN-0003 and QST-0002 say different things.',
      records: [
        {
          id: 'DSN-0003', rec_id: 'DSN-0003', kind: 'decision', title: 'Reviewed choice',
          shortTitle: 'Reviewed rule', status: 'review', state: 'review', role: 'settles', note: '',
          decision: clone(REVIEW_DECISION),
        },
        {id: 'DSN-0004', rec_id: 'DSN-0004', kind: 'decision', title: 'Old threshold', shortTitle: 'Old threshold', status: 'superseded', state: 'superseded', role: 'settles', note: 'Old link.'},
        {id: 'RSK-0002', rec_id: 'RSK-0002', kind: 'risk', title: 'Clearance exceeded', shortTitle: 'Clearance risk', status: 'realized', state: 'realized', role: 'risk', note: ''},
      ],
      risks: [{id: 'RSK-0002', kind: 'risk', title: 'Clearance exceeded', status: 'realized'}],
      riskIds: ['RSK-0002'],
      stale: true,
      staleReasons: [{recordId: 'DSN-0003', change: 'flag', at: '2026-12-05T12:00:00', summary: 'DSN-0003 flag at 2026-12-05T12:00:00'}],
      superseded: [{recordId: 'DSN-0004', supersededBy: ['DSN-0003']}],
      document: {docId: 'DOC-0001', doc_id: 'DOC-0001', version: 2, versionSeq: 2, section: '2.1'},
    }),
    makeStep({
      key: 'step-missing', step_key: 'step-missing', phase: 'eval', phaseKey: 'eval', part: 'data', partKey: 'data', position: 1,
      title: 'Scale target', summary: 'Normalize labels for evaluation.',
      state: 'missing', states: ['missing'],
    }),
    makeStep({
      key: 'step-later', step_key: 'step-later', phase: 'train', phaseKey: 'train', part: 'model', partKey: 'model', position: 1,
      scope: 'later', extends: 'step-open', title: 'Schedule threshold', summary: 'Use a threshold schedule later.',
      state: 'postponed', states: ['postponed', 'open'],
    }),
  ];

  const cell = (partKey, phaseKey, stepKeys, states, sameAs = []) => ({
    partKey, part_key: partKey, phaseKey, phase_key: phaseKey, stepKeys, states, sameAs,
  });
  const grid = {
    phases: ['prepare', 'train', 'eval'],
    parts: ['data', 'model', 'filter'],
    cells: [
      cell('data', 'prepare', ['step-dedup'], ['settled']),
      cell('data', 'train', [], [], ['prepare']),
      cell('data', 'eval', ['step-missing'], ['missing']),
      cell('model', 'prepare', ['step-open'], ['open']),
      cell('model', 'train', ['step-later'], ['postponed']),
      cell('model', 'eval', [], []),
      cell('filter', 'prepare', [], []),
      cell('filter', 'train', ['step-review'], ['in_conflict']),
      cell('filter', 'eval', [], []),
    ],
  };

  const versions = [
    {version: 3, versionId: 13, version_id: 13, approvedAt: '2026-12-10T09:00:00', approvedBy: 'user', reason: 'Third revision'},
    {version: 2, versionId: 12, version_id: 12, approvedAt: '2026-12-05T09:00:00', approvedBy: 'user', reason: 'Second revision'},
    {version: 1, versionId: 11, version_id: 11, approvedAt: '2026-12-01T09:00:00', approvedBy: 'user', reason: 'Initial revision'},
  ];

  const defaultDiff = {
    added: 1, removed: 0, moved: 1, reworded: 1, stateChanged: 0, recordsChanged: 0, unchangedCount: 2,
    fromVersion: 2, toVersion: 3, from: {version: 2}, to: {version: 3},
    changes: [
      {
        stepKey: 'step-dedup', key: 'step-dedup', change: 'reworded', added: false, removed: false, moved: false, reworded: true, stateChanged: false, recordsChanged: false,
        from: {key: 'step-dedup', title: 'Remove duplicates', summary: 'Old wording.', phase: 'prepare', part: 'data', position: 1, scope: 'now', state: 'settled'},
        to: {key: 'step-dedup', title: 'Remove duplicates', summary: 'Remove duplicate rows once at loading.', phase: 'prepare', part: 'data', position: 1, scope: 'now', state: 'settled'},
      },
      {
        stepKey: 'step-open', key: 'step-open', change: 'moved', added: false, removed: false, moved: true, reworded: false, stateChanged: false, recordsChanged: false,
        from: {key: 'step-open', title: 'Choose loss', summary: 'Pick the loss to start with.', phase: 'prepare', part: 'data', position: 2, scope: 'now', state: 'open'},
        to: {key: 'step-open', title: 'Choose loss', summary: 'Pick the loss to start with.', phase: 'prepare', part: 'model', position: 2, scope: 'now', state: 'open'},
      },
    ],
  };

  return {
    exists: true,
    shown: {currentVersion: 3, proposalRevision: null, shownVersion: 3, shownVersionId: 13},
    current: {version: 3, versionId: 13, approvedAt: '2026-12-10T09:00:00', approvedBy: 'user', reason: 'Third revision'},
    proposal: null,
    versions,
    defaultDiff,
    generatedLine: {
      scope: 'now', total: 4, settled: 1, notConfirmed: 0, open: 1, underReview: 0,
      inConflict: 1, onlyInDocument: 0, missing: 1, postponedLater: 1,
    },
    grid,
    flow: flowFor(steps),
    attention: ['step-open', 'step-review', 'step-missing'],
    steps,
    phases: clone(PHASES),
    parts: clone(PARTS),
    allRecords: {
      order: ['not_placed', 'now', 'later', 'parked', 'principle', 'overtaken', 'closed'],
      groups: {
        not_placed: [{id: 'QST-0099', rec_id: 'QST-0099', kind: 'question', title: 'Unsorted placeholder question', shortTitle: 'Unsorted question', status: 'open', state: 'open', stepKeys: [], stepLabels: [], reason: '', comments: []}],
        now: [
          {id: 'DSN-0001', rec_id: 'DSN-0001', kind: 'decision', title: 'Which placeholder?', shortTitle: 'Deduplicate at load', status: 'decided', state: 'decided', stepKeys: ['step-dedup'], stepLabels: ['Remove duplicates'], reason: '', comments: []},
          {id: 'DSN-0002', rec_id: 'DSN-0002', kind: 'decision', title: 'Which loss?', shortTitle: 'Loss choice', status: 'open', state: 'open', stepKeys: ['step-open'], stepLabels: ['Choose loss'], reason: '', comments: [{commentId: 2, body: 'Already discussed.', at: '2026-12-02T10:00:00', version: 2}]},
        ],
        later: [{id: 'QST-0005', rec_id: 'QST-0005', kind: 'question', title: 'Threshold later?', shortTitle: 'Threshold later', status: 'open', state: 'open', stepKeys: ['step-later'], stepLabels: ['Schedule threshold'], reason: '', comments: []}],
        parked: [{id: 'DSN-0006', rec_id: 'DSN-0006', kind: 'decision', title: 'Parked decision', shortTitle: 'Parked decision', status: 'decided', state: 'decided', stepKeys: [], stepLabels: [], reason: 'Wait for more data', comments: []}],
        principle: [{id: 'RUL-0001', rec_id: 'RUL-0001', kind: 'ruling', title: 'Principle title', shortTitle: 'General principle', status: 'in-force', state: 'in-force', stepKeys: [], stepLabels: [], reason: 'Applies everywhere', comments: []}],
        overtaken: [{id: 'DSN-0007', rec_id: 'DSN-0007', kind: 'decision', title: 'Overtaken title', shortTitle: 'Overtaken rec', status: 'decided', state: 'decided', stepKeys: [], stepLabels: [], reason: 'Replaced by DSN-0003', comments: [{commentId: 9, body: 'Old note.', at: '2026-11-01T00:00:00', version: 1}]}],
        closed: [{id: 'DSN-0008', rec_id: 'DSN-0008', kind: 'decision', title: 'Closed decision', shortTitle: 'Closed rec', status: 'superseded', state: 'superseded', stepKeys: [], stepLabels: [], reason: '', comments: []}],
      },
      counts: {not_placed: 1, now: 2, later: 1, parked: 1, principle: 1, overtaken: 1, closed: 1, totalLive: 7, total: 8},
    },
    emptyCommand: 'expnote methodology blueprint propose <file> --agent <model> --apply',
    emptyHint: null,
  };
}

function emptyPayload() {
  return {
    exists: false,
    shown: {currentVersion: null, proposalRevision: null, shownVersion: null, shownVersionId: null},
    current: null,
    proposal: null,
    versions: [],
    defaultDiff: null,
    generatedLine: {scope: 'now', total: 0, settled: 0, notConfirmed: 0, open: 0, underReview: 0, inConflict: 0, onlyInDocument: 0, missing: 0, postponedLater: 0},
    grid: {phases: [], parts: [], cells: []},
    flow: {phases: [], later: [], laterOnlyParts: []},
    attention: [],
    steps: [],
    phases: [],
    parts: [],
    allRecords: {order: ['not_placed', 'now', 'later', 'parked', 'principle', 'overtaken', 'closed'], groups: {not_placed: [], now: [], later: [], parked: [], principle: [], overtaken: [], closed: []}, counts: {not_placed: 0, now: 0, later: 0, parked: 0, principle: 0, overtaken: 0, closed: 0, totalLive: 0, total: 0}},
    emptyCommand: 'expnote methodology blueprint propose <file> --agent <model> --apply',
    emptyHint: 'No blueprint yet. An agent proposes one from a YAML file; you approve it before it becomes current.',
  };
}

function proposalPayload() {
  const p = basePayload();
  const rawSteps = p.steps.map((s) => ({
    key: s.key, step_key: s.key, phase: s.phase, part: s.part, position: s.position,
    title: s.title, summary: s.summary, formula: s.formula, scope: s.scope, extends: s.extends,
    also_phases: s.appliesAlsoTo || [], records: [], document: null,
    disagreement: s.disagreement, not_needed_because: s.notNeededBecause, text_still_right: false,
  }));
  p.proposal = {
    versionId: 14, revision: 4, seq: 4,
    proposedAt: '2026-12-12T08:00:00', proposedBy: 'agent:test-model', author: 'agent:test-model',
    reason: 'Clarify the dedup wording.',
    phases: clone(PHASES), parts: clone(PARTS), steps: rawSteps,
    recordGroups: [], recordTitles: [],
    diff: {
      added: 1, removed: 0, moved: 0, reworded: 1, stateChanged: 0, recordsChanged: 0, unchangedCount: 2,
      changes: [
        {
          stepKey: 'step-dedup', key: 'step-dedup', change: 'reworded', added: false, removed: false, moved: false, reworded: true, stateChanged: false, recordsChanged: false,
          from: {key: 'step-dedup', title: 'Remove duplicates', summary: 'Old wording.', phase: 'prepare', part: 'data', position: 1, scope: 'now', state: 'settled'},
          to: {key: 'step-dedup', title: 'Remove duplicates', summary: 'Remove duplicate rows once at loading.', phase: 'prepare', part: 'data', position: 1, scope: 'now', state: 'settled'},
        },
      ],
    },
  };
  p.shown = {currentVersion: 3, proposalRevision: 4, shownVersion: 3, shownVersionId: 13};
  return p;
}

function makeCtx({resolve, post} = {}) {
  const requests = [];
  const calls = [];
  const posts = [];
  const invalidations = [];
  const ctx = {
    project: 'mockid',
    params: new URLSearchParams(),
    api: async (path, params = {}, options = {}) => {
      requests.push([path, params]);
      calls.push([path, params, options || {}]);
      const payload = resolve ? await resolve(path, params, options) : clone(basePayload());
      return {ok: true, data: clone(payload)};
    },
    post: async (path, body) => {
      posts.push([path, clone(body)]);
      if (post) return post(path, body);
      return {ok: true, data: {}};
    },
    invalidateProject: async (project) => { invalidations.push(project); },
  };
  return {ctx, requests, calls, posts, invalidations};
}

function fakeFields(root) {
  const fields = [];
  walk(root, (n) => {
    if (n.nodeType !== 1) return;
    const tag = n.tagName;
    if (tag === 'INPUT') {
      const type = n.getAttribute('type') || 'text';
      fields.push({
        tagName: 'INPUT',
        type,
        value: n.value ?? n.getAttribute('value') ?? '',
        defaultValue: n.getAttribute('value') ?? '',
        checked: Boolean(n.checked),
        defaultChecked: Boolean(n.defaultChecked),
      });
    } else if (tag === 'TEXTAREA') {
      fields.push({tagName: 'TEXTAREA', value: n.value ?? n.textContent ?? '', defaultValue: n.textContent ?? ''});
    } else if (tag === 'SELECT') {
      const opts = (n.children || []).filter((c) => c.tagName === 'OPTION');
      fields.push({
        tagName: 'SELECT',
        options: opts.map((o) => ({
          selected: o.selected !== undefined ? Boolean(o.selected) : o.getAttribute('selected') !== null,
          defaultSelected: o.defaultSelected !== undefined ? Boolean(o.defaultSelected) : o.getAttribute('selected') !== null,
        })),
      });
    }
  });
  return fields;
}
const fakeScope = (root) => {
  const fields = fakeFields(root);
  return {querySelector: () => null, querySelectorAll: () => fields, ownerDocument: null};
};

// ---- empty state & routes -------------------------------------------------------------
{
  i18n.setLang('en');
  assert.equal(route.methodologyBlueprint('mockid'), '#/p/mockid/methodology/blueprint');
  assert.equal(route.methodologyMap('mockid'), '#/p/mockid/methodology/map');
  const {ctx, requests} = makeCtx({resolve: () => emptyPayload()});
  const view = await blueprintPage(ctx);
  const root = view.node;
  safe(root);
  assert.equal(requests[0][0], '/projects/mockid/methodology/blueprint');
  assert.equal(root.byClass('bp-empty').length, 1);
  assert.match(root.byClass('bp-empty')[0].textContent, /No blueprint yet/);
  assert.match(root.byClass('bp-empty')[0].byTag('code')[0].textContent, /methodology blueprint propose/);
  const links = root.byClass('bp-empty')[0].byTag('a');
  assert.equal(links[0].getAttribute('href'), '#/p/mockid/methodology/map');
  const crumbs = root.byClass('crumbs')[0].byTag('a');
  assert.equal(crumbs[0].getAttribute('href'), '#/p/mockid/methodology');
  assert.equal(root.byClass('bp-link-map')[0].getAttribute('href'), '#/p/mockid/methodology/map');
  assert.equal(root.query((e) => e.getAttribute && e.getAttribute('style') !== null).length, 0);
}
{
  // The methodology route dispatcher sends `blueprint` to the Blueprint page and keeps `map`.
  i18n.setLang('en');
  const {ctx} = makeCtx({resolve: () => emptyPayload()});
  const view = await PAGES.methodology({...ctx, arg: 'blueprint'});
  assert.ok((view.node.getAttribute('class') || '').includes('bp-page'));

  // `map` goes to the Link map page, which links back to the Blueprint.
  const map = makeCtx({resolve: () => ({nodes: [], edges: [], orphans: [], adopted: false})});
  const mapView = await PAGES.methodology({...map.ctx, arg: 'map'});
  assert.equal(map.requests[0][0], '/projects/mockid/methodology/map');
  assert.ok((mapView.node.getAttribute('class') || '').includes('gmap-page'));
  assert.equal(
    mapView.node.byClass('gmap-back-blueprint')[0].getAttribute('href'),
    '#/p/mockid/methodology/blueprint',
  );
}

// ---- full page render ----------------------------------------------------------------
{
  i18n.setLang('en');
  const {ctx, requests, posts} = makeCtx({resolve: () => basePayload()});
  const view = await blueprintPage(ctx);
  const root = view.node;
  safe(root);
  assert.equal(requests.length, 1, 'default diff is embedded: zero extra request');
  assert.equal(requests[0][0], '/projects/mockid/methodology/blueprint');
  // Header: version pill, approved meta, secondary Link map.
  assert.equal(root.byClass('title-row')[0].byClass('chip')[0].textContent, 'v3');
  assert.match(root.byClass('meta-line')[0].textContent, /approved Dec 10 by user/);
  assert.equal(root.byClass('bp-link-map')[0].getAttribute('href'), '#/p/mockid/methodology/map');

  // (1) Where we are: generated line counts only now steps; postponed later is separate.
  const gen = root.byClass('bp-generated-line')[0].textContent;
  assert.match(gen, /Version to build first: 1 of 4 steps settled/);
  assert.match(gen, /1 open/);
  assert.match(gen, /1 in conflict/);
  assert.match(gen, /1 missing/);
  assert.match(gen, /1 postponed for later/);
  assert.doesNotMatch(gen, /of 5/);

  // Flow view first: phases in order, parts that have steps, one line per own step.
  const flowView = byAttr(root, 'data-view', 'flow')[0];
  const tableView = byAttr(root, 'data-view', 'table')[0];
  assert.equal(flowView.hasAttribute('hidden'), false, 'the page opens on the flow view');
  assert.equal(tableView.hasAttribute('hidden'), true);
  const flowPhaseEls = flowView.byClass('bp-flow-phase');
  assert.deepEqual(flowPhaseEls.map((e) => e.getAttribute('data-phase')), ['prepare', 'train', 'eval']);
  const phaseEl = (key) => flowPhaseEls.find((e) => e.getAttribute('data-phase') === key);
  assert.equal(phaseEl('prepare').byClass('bp-flow-progress')[0].textContent, '1 of 2 settled');
  assert.equal(phaseEl('train').byClass('bp-flow-progress')[0].textContent, '0 of 1 settled', 'later steps are not counted');
  assert.equal(phaseEl('eval').byClass('bp-flow-progress')[0].textContent, '0 of 1 settled');
  assert.deepEqual(phaseEl('eval').byClass('bp-flow-group').map((g) => g.getAttribute('data-part')), ['data'], 'a part with no step in a phase is not listed');
  const ownChips = flowView.byClass('bp-chip').filter((c) => !c.getAttribute('data-carried-from'));
  assert.deepEqual(ownChips.map((c) => c.getAttribute('data-step-chip')).sort(), ['step-dedup', 'step-missing', 'step-open', 'step-review'], 'every now step once');
  const flowChip = (key) => flowView.byClass('bp-chip').find((c) => c.getAttribute('data-step-chip') === key && !c.getAttribute('data-carried-from'));
  assert.match(flowChip('step-dedup').textContent, /Deduplicate/, 'the short label is shown');
  assert.doesNotMatch(flowChip('step-dedup').textContent, /Remove duplicates/);
  assert.match(flowChip('step-open').textContent, /Choose loss/, 'without a short label the title is shown');
  assert.match(flowChip('step-review').textContent, /≠.*Score samples.*in conflict/);
  assert.equal(flowChip('step-review').byClass('bp-chip-risk').length, 1, 'an open risk is a small mark on its step');
  assert.equal(flowChip('step-missing').getAttribute('data-attn'), '1');
  assert.equal(flowChip('step-dedup').getAttribute('data-attn'), '0');
  // A step that applies to another phase appears there, marked, with its real state.
  const carriedGroup = phaseEl('train').byClass('is-carried')[0];
  assert.ok(carriedGroup);
  const carriedChip = carriedGroup.byClass('bp-chip')[0];
  assert.equal(carriedChip.getAttribute('data-step-chip'), 'step-dedup');
  assert.equal(carriedChip.getAttribute('data-carried-from'), 'prepare');
  assert.equal(carriedChip.getAttribute('data-state'), 'settled');
  assert.match(carriedChip.textContent, /→.*Deduplicate/);
  assert.doesNotMatch(root.byClass('bp-where')[0].textContent, /nothing here|same as/i);

  // Table view: the same steps, parts by phases; the choice is remembered.
  const tableGrid = tableView.byClass('bp-grid')[0];
  assert.equal(tableGrid.byTag('thead')[0].byTag('th').length, 4, 'part column plus three phases');
  assert.equal(tableGrid.byTag('tbody')[0].byTag('th').length, 3, 'one row header per part');
  const tableChips = (cls = 'bp-chip') => tableView.byClass(cls).map((c) => `${c.getAttribute('data-step-chip')}:${c.getAttribute('data-state')}:${c.getAttribute('data-carried-from') || ''}`).sort();
  const flowChips = flowView.byClass('bp-chip').map((c) => `${c.getAttribute('data-step-chip')}:${c.getAttribute('data-state')}:${c.getAttribute('data-carried-from') || ''}`).sort();
  assert.deepEqual(tableChips(), flowChips, 'both views show the same steps in the same states');
  const tableCell = (part, phase) => tableView.byClass('bp-cell').find((e) => e.getAttribute('data-part') === part && e.getAttribute('data-phase') === phase);
  assert.match(tableCell('data', 'prepare').textContent, /●.*Deduplicate/);
  assert.match(tableCell('data', 'train').textContent, /→.*Deduplicate/, 'the carried-over step is listed in its own cell');
  assert.equal(tableCell('model', 'eval').childNodes.length, 0, 'an empty cell is blank');
  assert.ok(tableCell('model', 'eval').getAttribute('aria-label'), 'an empty cell keeps a label for screen readers');
  const switchTo = (view) => button(root, `view-${view}`);
  assert.equal(switchTo('flow').getAttribute('aria-pressed'), 'true');
  switchTo('table').dispatch('click');
  assert.equal(tableView.hasAttribute('hidden'), false);
  assert.equal(flowView.hasAttribute('hidden'), true);
  assert.equal(switchTo('table').getAttribute('aria-pressed'), 'true');
  const reopened = (await blueprintPage(makeCtx({resolve: () => basePayload()}).ctx)).node;
  assert.equal(byAttr(reopened, 'data-view', 'table')[0].hasAttribute('hidden'), false, 'a reload keeps the chosen view');
  button(reopened, 'view-flow').dispatch('click');
  switchTo('flow').dispatch('click');
  assert.equal(flowView.hasAttribute('hidden'), false);
  assert.equal(root.byClass('bp-legend')[0].byTag('li').length, LEGEND_COUNT());

  // Hover and keyboard focus show one card: title, summary, all states, ids, other phases.
  const card = byAttr(root, 'id', 'bp-card')[0];
  assert.ok(card.hasAttribute('hidden'));
  flowChip('step-dedup').dispatch('mouseenter');
  assert.equal(card.hasAttribute('hidden'), false);
  assert.match(card.textContent, /Remove duplicates/);
  assert.match(card.textContent, /Remove duplicate rows once at loading\./);
  assert.match(card.textContent, /●settled/);
  assert.match(card.textContent, /Records: DSN-0001 RSK-0001/);
  assert.match(card.textContent, /Also in: Training/);
  assert.equal(flowChip('step-dedup').getAttribute('aria-describedby'), 'bp-card');
  flowChip('step-dedup').dispatch('mouseleave');
  assert.ok(card.hasAttribute('hidden'));
  flowChip('step-review').dispatch('focus');
  assert.match(card.textContent, /≠in conflict · ↻under review/, 'all states are listed');
  flowChip('step-review').dispatch('blur');
  assert.ok(card.hasAttribute('hidden'));
  carriedChip.dispatch('focus');
  assert.match(card.textContent, /Carried over from Preparation/);
  carriedChip.dispatch('blur');
  const laterChip = root.byClass('bp-later-band')[0].byClass('bp-chip')[0];
  laterChip.dispatch('mouseenter');
  assert.match(card.textContent, /Schedule threshold/);
  assert.match(card.textContent, /postponed/);
  assert.match(card.textContent, /extends Choose loss/);
  assert.match(card.textContent, /No records/);
  laterChip.dispatch('mouseleave');
  // A touch screen has no hover: the first tap pins the card with a button that opens the step.
  flowChip('step-missing').dispatch('pointerdown', {pointerType: 'touch'});
  flowChip('step-missing').dispatch('click');
  assert.equal(card.hasAttribute('hidden'), false);
  const cardOpen = button(card, 'card-open');
  assert.ok(cardOpen, 'a pinned card holds an open button');
  cardOpen.dispatch('click');
  assert.ok(card.hasAttribute('hidden'));
  assert.ok((byAttr(root, 'data-step', 'step-missing')[0].getAttribute('class') || '').includes('is-open'), 'the button opens exactly that step');
  assert.equal(root.byClass('bp-chip').filter((c) => c.getAttribute('aria-describedby')).length, 0);

  // (2) Pipeline: outline groups by phase then part; steps compact with IDs and badges.
  const pipeline = root.byClass('bp-pipeline')[0];
  assert.equal(pipeline.byClass('bp-phase-head').length, 3);
  const stepRow = (key) => byAttr(root, 'data-step', key)[0];
  const dedup = stepRow('step-dedup');
  assert.ok(dedup);
  assert.equal(dedup.getAttribute('data-state'), 'settled');
  assert.equal(dedup.byTag('a')[0].getAttribute('href'), '#/p/mockid/m/DSN-0001');
  assert.equal(dedup.byClass('bp-risk-badge').length, 1);
  const review = stepRow('step-review');
  assert.equal(review.byClass('bp-state-chip')[0].getAttribute('data-state'), 'under_review');
  assert.ok(review.byClass('bp-stale-badge').length >= 1);
  assert.ok(review.byClass('bp-superseded-badge').length >= 1);
  assert.ok(stepRow('step-open').byClass('bp-new-badge').length >= 1);

  // The later block is visible by default and the single switch is a non-dirty button.
  const later = root.byClass('bp-later')[0];
  assert.ok(later);
  assert.equal(later.hasAttribute('hidden'), false);
  const sw = root.query((e) => e.getAttribute && e.getAttribute('role') === 'switch')[0];
  assert.ok(sw);
  assert.equal(sw.tagName, 'BUTTON', 'switch is a button, not a dirty input');
  assert.equal(sw.getAttribute('aria-checked'), 'false');
  assert.equal(root.query((e) => e.tagName === 'INPUT' && ['checkbox', 'radio'].includes(e.getAttribute('type')) && !root.byClass('bp-step-edit').some((f) => f.contains(e))).length, 0, 'no checkbox outside the edit forms');
  assert.ok(later.byClass('bp-extends')[0].textContent.includes('Choose loss'));
  sw.dispatch('click');
  assert.equal(sw.getAttribute('aria-checked'), 'true');
  assert.equal(later.hasAttribute('hidden'), true);
  assert.equal(hasWorkInProgress(fakeScope(root)), false, 'hiding later steps never marks the page dirty');
  sw.dispatch('click');
  assert.equal(later.hasAttribute('hidden'), false);

  // The band of later steps under the view follows the same switch, and a click on a later step
  // reveals it again if hidden, expanding and highlighting exactly that step.
  const band = root.byClass('bp-later-band')[0];
  assert.equal(band.hasAttribute('hidden'), false);
  const switches = root.query((e) => e.getAttribute && e.getAttribute('role') === 'switch');
  assert.equal(switches.length, 1, 'one switch on the page, with Where we are');
  assert.ok(root.byClass('bp-where')[0].contains(switches[0]), 'the switch sits in Where we are');
  assert.equal(root.byClass('bp-pipeline')[0].query((e) => e.getAttribute && e.getAttribute('role') === 'switch').length, 0, 'The pipeline has no switch of its own');
  switches[0].dispatch('click');
  assert.equal(band.hasAttribute('hidden'), true, 'hiding later steps hides the band too');
  assert.equal(later.hasAttribute('hidden'), true, 'and the pipeline follows the same switch');
  assert.equal(switches[0].getAttribute('aria-checked'), 'true');
  assert.match(root.byClass('bp-generated-line')[0].textContent, /Version to build first: 1 of 4 steps settled/, 'the counts do not change');
  band.byClass('bp-chip')[0].dispatch('click');
  assert.equal(sw.getAttribute('aria-checked'), 'false');
  assert.equal(band.hasAttribute('hidden'), false);
  assert.equal(later.hasAttribute('hidden'), false);
  const laterStep = stepRow('step-later');
  assert.ok((laterStep.getAttribute('class') || '').includes('is-open'));
  assert.equal(laterStep.byClass('bp-step-detail')[0].hasAttribute('hidden'), false);

  // Expand a step directly: aria-expanded, full detail, formula rendered via math span,
  // document link with version/section, linked records, comments, history.
  const dedupToggle = dedup.byTag('button')[0];
  assert.equal(dedupToggle.getAttribute('aria-expanded'), 'false');
  dedupToggle.dispatch('click');
  assert.equal(dedupToggle.getAttribute('aria-expanded'), 'true');
  const dedupDetail = dedup.byClass('bp-step-detail')[0];
  assert.equal(dedupDetail.hasAttribute('hidden'), false);
  assert.equal(dedupDetail.byClass('bp-formula')[0].byClass('math')[0].getAttribute('data-tex'), 'f(x) = x^2');
  assert.match(dedupDetail.byClass('bp-comments')[0].textContent, /Check this step\./);
  assert.equal(dedupDetail.byClass('bp-history')[0].tagName, 'DETAILS');
  assert.match(dedupDetail.byClass('bp-history-list')[0].textContent, /v1/);
  // A comment form is present (empty textarea is not dirty).
  const stepCommentArea = dedupDetail.byClass('bp-comment-form')[0].byTag('textarea')[0];
  fill(stepCommentArea, 'Please keep this wording.');
  button(dedupDetail, 'comment-step').dispatch('click');
  await settle();
  assert.deepEqual(posts.at(-1), [
    '/projects/mockid/methodology/blueprint/steps/step-dedup/comments',
    {shown: basePayload().shown, body: 'Please keep this wording.'},
  ]);

  // Review step detail: disagreement, stale reasons, superseded old -> new, document.
  stepRow('step-review').byTag('button')[0].dispatch('click');
  const reviewDetail = stepRow('step-review').byClass('bp-step-detail')[0];
  assert.match(reviewDetail.byClass('bp-disagreement')[0].textContent, /Disagreement: DSN-0003 and QST-0002 say different things\./);
  assert.equal(reviewDetail.byClass('bp-document')[0].byTag('a')[0].getAttribute('href'), '#/p/mockid/methodology/doc/DOC-0001?v=2');
  assert.match(reviewDetail.byClass('bp-stale')[0].textContent, /Changed since this version was approved/);
  assert.match(reviewDetail.byClass('bp-stale')[0].textContent, /DSN-0003 flag at 2026-12-05T12:00:00/);
  const sup = reviewDetail.byClass('bp-superseded')[0];
  assert.match(sup.textContent, /DSN-0004 was superseded by DSN-0003/);
  assert.equal(sup.byClass('bp-superseded-links')[0].byTag('a').length, 2, 'old and new ids are both links');
  // Inline review Decision card with a unique DOM id (not the bare record id).
  const reviewCard = reviewDetail.query((e) => e.getAttribute && e.getAttribute('data-decision') === 'DSN-0003')[0];
  assert.ok(reviewCard);
  assert.equal(reviewCard.getAttribute('id'), 'bp-dec-step-review-DSN-0003');
  assert.equal(reviewDetail.byClass('bp-risks-heading').length, 0, 'risks use a plain heading');
  assert.match(reviewDetail.byClass('bp-step-risks')[0].textContent, /Clearance exceeded/);

  // Open step: new-record hint and inline open Decision answering.
  stepRow('step-open').byTag('button')[0].dispatch('click');
  const openDetail = stepRow('step-open').byClass('bp-step-detail')[0];
  assert.match(openDetail.byClass('bp-new-records')[0].textContent, /QST-0001/);
  const openCard = openDetail.query((e) => e.getAttribute && e.getAttribute('data-decision') === 'DSN-0002')[0];
  assert.ok(openCard);
  assert.equal(openCard.getAttribute('id'), 'bp-dec-step-open-DSN-0002');
  button(openCard, 'answer', 'b').dispatch('click');
  await settle();
  assert.deepEqual(posts.at(-1), [
    '/projects/mockid/methodology/decisions/DSN-0002/answer',
    {
      option: 'b',
      shown: {
        version: 2, status: 'open', question: 'Which loss should we use?', chosen: null,
        options: [{label: 'a', text: 'Mean squared error'}, {label: 'b', text: 'Cross-entropy'}],
        willSupersede: [],
      },
    },
  ]);

  // Needs attention lists open, conflict and missing steps with jump links.
  const att = root.byClass('bp-attention')[0];
  assert.deepEqual(att.byTag('li').map((li) => li.getAttribute('data-attention')), ['step-open', 'step-review', 'step-missing']);
  att.query((e) => e.getAttribute && e.getAttribute('data-step-link') === 'step-missing')[0].dispatch('click');
  assert.ok((stepRow('step-missing').getAttribute('class') || '').includes('is-open'));

  // (3) What changed: version list and embedded default diff; picker calls /diff and stays non-dirty.
  const changed = root.byClass('bp-changed')[0];
  assert.deepEqual(changed.byClass('bp-version-row').map((r) => r.getAttribute('data-version')), ['3', '2', '1']);
  assert.deepEqual(changed.byClass('bp-diff-chip').map((c) => c.textContent), ['1 added', '1 moved', '1 reworded', '2 unchanged'], 'only the counts that are not zero');
  assert.equal(changed.byClass('bp-diff-item').length, 2);
  const fromSel = changed.query((e) => e.tagName === 'SELECT' && e.getAttribute('data-diff-picker') === 'from')[0];
  const toSel = changed.query((e) => e.tagName === 'SELECT' && e.getAttribute('data-diff-picker') === 'to')[0];
  assert.equal(fromSel.value, '2');
  assert.equal(toSel.value, '3');
  assert.equal(hasWorkInProgress(fakeScope(root)), false, 'initial selects are not dirty');
  // Change From to v1: simulate a browser select change and check defaultSelected is reset.
  fromSel.value = '1';
  for (const opt of fromSel.children.filter((c) => c.tagName === 'OPTION')) opt.selected = optionValue(opt) === '1';
  const diffWithoutV1 = {...basePayload().defaultDiff, changes: [{...basePayload().defaultDiff.changes[0], stepKey: 'step-added', key: 'step-added', change: 'added', added: true, reworded: false, from: null, to: {key: 'step-added', title: 'Brand new step', summary: 'Added in v1.', phase: 'eval', part: 'data', position: 2, scope: 'now', state: 'settled'}}]};
  // Another page with a context that answers /blueprint/diff.
  const diffNetwork = [];
  const {ctx: ctx2} = makeCtx({
    resolve: (path, params) => {
      if (path.endsWith('/blueprint/diff')) {
        diffNetwork.push([path, params]);
        return diffWithoutV1;
      }
      return basePayload();
    },
    post: async () => ({ok: true, data: {}}),
  });
  const view2 = await blueprintPage(ctx2);
  const root2 = view2.node;
  const fromSel2 = root2.query((e) => e.tagName === 'SELECT' && e.getAttribute('data-diff-picker') === 'from')[0];
  fromSel2.value = '1';
  for (const opt of fromSel2.children.filter((c) => c.tagName === 'OPTION')) opt.selected = optionValue(opt) === '1';
  fromSel2.dispatch('change');
  await settle();
  assert.deepEqual(diffNetwork.at(-1), ['/projects/mockid/methodology/blueprint/diff', {from: '1', to: '3'}]);
  assert.match(root2.byClass('bp-diff')[0].textContent, /Brand new step/);
  assert.equal(hasWorkInProgress(fakeScope(root2)), false, 'diff picker resets defaultSelected');

  // Historical version viewer (read-only): fetch /versions/1, banner, no write controls, back.
  const hist = clone(basePayload());
  hist.version = 1;
  hist.current = {version: 1, versionId: 11, approvedAt: '2026-12-01T09:00:00', approvedBy: 'user', reason: 'Initial revision'};
  hist.steps[0].title = 'Remove duplicates (old wording)';
  hist.steps[0].comments = [];
  hist.steps[0].history = [];
  const histRequests = [];
  const {ctx: hctx} = makeCtx({
    resolve: (path) => {
      histRequests.push(path);
      if (path.endsWith('/blueprint/versions/1')) return hist;
      return basePayload();
    },
  });
  // Use a proposal-free payload so historical pages have no proposal anyway.
  const hview = await blueprintPage(hctx);
  const hroot = hview.node;
  hroot.query((e) => e.tagName === 'BUTTON' && e.getAttribute('data-act') === 'view-version' && e.getAttribute('data-version') === '1')[0].dispatch('click');
  await settle();
  assert.ok(histRequests.includes('/projects/mockid/methodology/blueprint/versions/1'));
  assert.equal(hroot.byClass('bp-historical-banner').length, 1);
  assert.match(hroot.byClass('bp-historical-banner')[0].textContent, /Viewing immutable v1 \(read-only\)/);
  assert.match(hroot.byClass('bp-step')[0].textContent, /Remove duplicates \(old wording\)/);
  assert.equal(hroot.byClass('bp-comment-form').length, 0, 'no write controls while inspecting history');
  assert.equal(hroot.byClass('bp-record-move').length, 0);
  assert.equal(hroot.byClass('bp-record-comment').length, 0);
  assert.equal(hroot.query((e) => e.getAttribute && e.getAttribute('data-decision'))[0], undefined, 'no inline decision cards in historical view');
  button(hroot, 'back-to-current').dispatch('click');
  await settle();
  assert.equal(hroot.byClass('bp-historical-banner').length, 0);
  assert.ok(histRequests.every((p) => p.startsWith('/projects/mockid/methodology/blueprint')));

  // (4) All records, sorted: Not placed first, closed folded, comments and links.
  const groups = root.byClass('bp-record-group').map((g) => g.getAttribute('data-group'));
  assert.deepEqual(groups, ['not_placed', 'now', 'later', 'parked', 'principle', 'overtaken', 'closed']);
  const unplaced = root.byClass('bp-group-not_placed')[0];
  assert.ok((unplaced.getAttribute('class') || '').includes('is-unplaced'));
  assert.match(unplaced.textContent, /Nobody has sorted these records yet/);
  assert.match(unplaced.textContent, /QST-0099/);
  // The list is folded by default and its summary carries the counts per group; Not placed stays open.
  const fold = root.byClass('bp-records-fold')[0];
  assert.equal(fold.tagName, 'DETAILS');
  assert.equal(fold.hasAttribute('open'), false, 'All records, sorted is folded by default');
  assert.deepEqual(fold.byClass('bp-records-count').map((e) => e.getAttribute('data-group')), ['not_placed', 'now', 'later', 'parked', 'principle', 'overtaken', 'closed']);
  assert.match(fold.byClass('bp-records-summary')[0].textContent, /Defines a step now\s*2/);
  assert.equal(fold.contains(unplaced), false, 'Not placed is outside the fold');
  assert.equal(fold.contains(root.byClass('bp-group-now')[0]), true);
  const closed = root.byClass('bp-closed')[0];
  assert.equal(closed.tagName, 'DETAILS');
  assert.equal(closed.hasAttribute('open'), false);
  const record = (id) => byAttr(root, 'data-record', id).find((e) => (e.getAttribute('class') || '').includes('bp-record'));
  assert.match(record('DSN-0002').textContent, /Steps:.*Choose loss/);
  assert.match(record('DSN-0002').textContent, /Already discussed\./);
  assert.match(record('DSN-0006').textContent, /Reason:.*Wait for more data/);
  assert.match(record('DSN-0007').textContent, /Old note\./);
  record('DSN-0002').query((e) => e.getAttribute && e.getAttribute('data-step-link') === 'step-open')[0].dispatch('click');
  assert.ok((stepRow('step-open').getAttribute('class') || '').includes('is-open'));

  // Record comment POST.
  const recCommentArea = record('DSN-0001').byClass('bp-record-comment')[0].byTag('textarea')[0];
  fill(recCommentArea, 'Please double-check this record.');
  button(record('DSN-0001'), 'record-comment').dispatch('click');
  await settle();
  assert.deepEqual(posts.at(-1), [
    '/projects/mockid/methodology/blueprint/records/DSN-0001/comments',
    {shown: basePayload().shown, body: 'Please double-check this record.'},
  ]);
}

function LEGEND_COUNT() {
  return 8 + 1 + 1; // 8 states, carried over, risk badge
}

// ---- waiting proposal: review card, edits, moves, approve/reject, PAGE_STALE --------
{
  i18n.setLang('en');
  const {ctx, posts} = makeCtx({resolve: () => proposalPayload()});
  const view = await blueprintPage(ctx);
  const root = view.node;
  safe(root);
  assert.equal(root.byClass('bp-proposal-card').length, 1);
  const card = root.byClass('bp-proposal-card')[0];
  assert.match(card.textContent, /Proposed version waiting for your review/);
  assert.match(card.textContent, /Clarify the dedup wording\./);
  assert.match(card.textContent, /1 reworded/);
  assert.equal(card.byClass('bp-proposal-changes').length, 1);
  assert.equal(card.byClass('bp-proposal-changes')[0].tagName, 'DETAILS');
  assert.ok(root.byClass('title-row')[0].textContent.includes('Proposal waiting'));
  assert.equal(root.byClass('bp-step-edit').length, 5, 'one edit form per proposal step');

  // Approve sends shown plus typed words.
  const words = card.byClass('bp-review-words')[0];
  fill(words, 'Go ahead with this wording.');
  button(card, 'approve-proposal').dispatch('click');
  await settle();
  assert.deepEqual(posts.at(-1), [
    '/projects/mockid/methodology/blueprint/approve',
    {shown: proposalPayload().shown, words: 'Go ahead with this wording.'},
  ]);
  // Reject without typing sends just shown (fresh card after the reload).
  const cardAfterApprove = root.byClass('bp-proposal-card')[0];
  assert.notEqual(cardAfterApprove, card);
  button(cardAfterApprove, 'reject-proposal').dispatch('click');
  await settle();
  assert.deepEqual(posts.at(-1), [
    '/projects/mockid/methodology/blueprint/reject',
    {shown: proposalPayload().shown},
  ]);

  // Edit wording per step: title changes are saved through /blueprint/proposal.
  const edit = root.query((e) => e.getAttribute && e.getAttribute('data-edit-step') === 'step-dedup')[0];
  assert.ok(edit);
  const editInputs = edit.byTag('input');
  const titleInput = editInputs.find((i) => i.getAttribute('type') === 'text');
  fill(titleInput, 'Remove duplicate rows');
  button(edit, 'save-edit').dispatch('click');
  await settle();
  assert.deepEqual(posts.at(-1), [
    '/projects/mockid/methodology/blueprint/proposal',
    {shown: proposalPayload().shown, edits: {'step-dedup': {title: 'Remove duplicate rows'}}},
  ]);

  // `text_still_right` can be saved from the edit form too.
  const edit2 = root.query((e) => e.getAttribute && e.getAttribute('data-edit-step') === 'step-open')[0];
  const check = edit2.query((e) => e.tagName === 'INPUT' && e.getAttribute('type') === 'checkbox')[0];
  check.checked = true;
  button(edit2, 'save-edit').dispatch('click');
  await settle();
  assert.deepEqual(posts.at(-1), [
    '/projects/mockid/methodology/blueprint/proposal',
    {shown: proposalPayload().shown, edits: {'step-open': {text_still_right: true}}},
  ]);

  // Move group action while a proposal is waiting: non-step groups show a reason
  // field (required for parked/overtaken) and send {group, reason}.
  const unplaced = byAttr(root, 'data-record', 'QST-0099').find((e) => (e.getAttribute('class') || '').includes('bp-record'));
  assert.ok(unplaced);
  const moveSel = unplaced.byClass('bp-move-select')[0];
  const moveReasonField = unplaced.byClass('bp-move-reason-field')[0];
  const moveReason = unplaced.byClass('bp-move-reason')[0];
  assert.ok(moveReasonField.hasAttribute('hidden'), 'reason is not shown before picking a group');
  moveSel.value = 'parked';
  moveSel.dispatch('change');
  assert.equal(moveReasonField.hasAttribute('hidden'), false, 'parked shows the reason field');
  assert.equal(button(unplaced, 'move-record').hasAttribute('disabled'), true, 'blank parked reason disables Move');
  const beforeBlankMove = posts.length;
  button(unplaced, 'move-record').dispatch('click');
  await settle();
  assert.equal(posts.length, beforeBlankMove, 'blank required reason posts nothing');
  fill(moveReason, 'Wait for the next experiment batch.');
  assert.equal(button(unplaced, 'move-record').hasAttribute('disabled'), false, 'filled reason enables Move');
  button(unplaced, 'move-record').dispatch('click');
  await settle();
  assert.deepEqual(posts.at(-1), [
    '/projects/mockid/methodology/blueprint/proposal',
    {shown: proposalPayload().shown, moves: {'QST-0099': {group: 'parked', reason: 'Wait for the next experiment batch.'}}},
  ]);
  // Step target is also allowed (`step:<key>`), and closed rows have no move control.
  const nowRec = byAttr(root, 'data-record', 'DSN-0001').find((e) => (e.getAttribute('class') || '').includes('bp-record'));
  const stepMoveSel = nowRec.byClass('bp-move-select')[0];
  stepMoveSel.value = 'step:step-open';
  stepMoveSel.dispatch('change');
  assert.equal(nowRec.byClass('bp-move-reason-field')[0].hasAttribute('hidden'), true, 'step moves need no reason');
  button(nowRec, 'move-record').dispatch('click');
  await settle();
  assert.deepEqual(posts.at(-1)[1].moves, {'DSN-0001': {group: 'step:step-open'}});
  const closedRec = byAttr(root, 'data-record', 'DSN-0008').find((e) => (e.getAttribute('class') || '').includes('bp-record'));
  assert.equal(closedRec.byClass('bp-record-move').length, 0);

  // PAGE_STALE (409): one request, invalidate/bypass nav cache, show the reloaded
  // banner only once the fresh response resolves and renders, and no retry.
  const stalePayload = proposalPayload();
  let loads = 0;
  let releaseFresh = null;
  const freshGate = new Promise((resolve) => { releaseFresh = resolve; });
  const {ctx: sctx, posts: sposts, calls: scalls, invalidations} = makeCtx({
    resolve: async (path) => {
      loads += 1;
      if (loads === 2) await freshGate;
      return stalePayload;
    },
    post: async () => {
      const err = new Error('the proposal changed since the page was loaded');
      err.status = 409;
      err.code = 'PAGE_STALE';
      err.remediation = 'reload the page and act again';
      throw err;
    },
  });
  const sroot = (await blueprintPage(sctx)).node;
  assert.equal(loads, 1);
  button(sroot.byClass('bp-proposal-card')[0], 'approve-proposal').dispatch('click');
  await settle();
  assert.equal(sposts.length, 1, 'sent once');
  assert.equal(loads, 2, 'fresh reload requested after stale');
  assert.deepEqual(invalidations, ['mockid'], 'nav cache invalidated before fresh reload');
  assert.deepEqual(scalls.at(-1), ['/projects/mockid/methodology/blueprint', {}, {cacheMode: 'bypass'}], 'reload bypasses nav cache');
  assert.equal(sroot.byClass('bp-stale-banner').length, 0, 'reloaded notice waits for the fresh response');
  releaseFresh();
  await settle();
  assert.equal(sroot.byClass('bp-stale-banner').length, 1);
  assert.match(sroot.byClass('bp-stale-banner')[0].textContent, /The page was out of date and has been reloaded/);
  assert.match(sroot.byClass('m-flash')[0].textContent, /PAGE_STALE:/);
  assert.match(sroot.byClass('m-flash')[0].textContent, /reloaded with the current data/);

  // If the stale reload itself fails, show that error instead of the reloaded notice.
  let failLoads = 0;
  const {ctx: fctx, posts: fposts} = makeCtx({
    resolve: () => {
      failLoads += 1;
      if (failLoads === 1) return stalePayload;
      const err = new Error('the fresh blueprint could not be loaded');
      err.status = 500;
      err.code = 'RELOAD_FAILED';
      throw err;
    },
    post: async () => {
      const err = new Error('the proposal changed since the page was loaded');
      err.status = 409;
      err.code = 'PAGE_STALE';
      err.remediation = 'reload the page and act again';
      throw err;
    },
  });
  const froot = (await blueprintPage(fctx)).node;
  button(froot.byClass('bp-proposal-card')[0], 'approve-proposal').dispatch('click');
  await settle();
  assert.equal(fposts.length, 1);
  assert.equal(failLoads, 2);
  assert.equal(froot.byClass('bp-stale-banner').length, 0, 'no reloaded notice when reload fails');
  assert.match(froot.byClass('m-flash')[0].textContent, /RELOAD_FAILED:/);

  // Demo mode: proposal card and diff render, write controls do not.
  const {ctx: dctx} = makeCtx({resolve: () => proposalPayload()});
  const dview = await blueprintPage({...dctx, demo: true});
  const droot = dview.node;
  assert.equal(droot.byClass('bp-proposal-card').length, 1);
  assert.equal(button(droot, 'approve-proposal'), undefined);
  assert.equal(droot.byClass('bp-step-edit').length, 0);
  assert.equal(droot.byClass('bp-comment-form').length, 0);
  assert.equal(droot.byClass('bp-record-move').length, 0);
}

// ---- regression tests for audit fixes ------------------------------------------------
{
  // 1/9) Pipeline lists each part once per phase, with steps kept in position order
  // inside their part (even when parts interleave).
  i18n.setLang('en');
  const p = basePayload();
  p.steps.push(makeStep({
    key: 'step-third', step_key: 'step-third', phase: 'prepare', phaseKey: 'prepare',
    part: 'data', partKey: 'data', position: 3,
    title: 'Third data step', summary: 'Another data step after the model step.',
    state: 'settled', states: ['settled'],
  }));
  const {ctx} = makeCtx({resolve: () => p});
  const root = (await blueprintPage(ctx)).node;
  safe(root);
  const phase = root.query((e) => e.getAttribute && e.getAttribute('data-phase') === 'prepare'
    && (e.getAttribute('class') || '').split(/\s+/).includes('bp-phase'))[0];
  assert.ok(phase);
  const partGroups = phase.byClass('bp-part-group');
  assert.deepEqual(partGroups.map((el) => el.getAttribute('data-part')), ['data', 'model'], 'each part appears once per phase');
  const partTitles = phase.byClass('bp-part-title').map((el) => el.textContent);
  assert.deepEqual(partTitles, ['Data', 'Model']);
  const dataGroup = partGroups.find((el) => el.getAttribute('data-part') === 'data');
  const modelGroup = partGroups.find((el) => el.getAttribute('data-part') === 'model');
  assert.deepEqual(dataGroup.byClass('bp-step').map((el) => el.getAttribute('data-step')), ['step-dedup', 'step-third'], 'steps keep their positions inside the part');
  assert.deepEqual(modelGroup.byClass('bp-step').map((el) => el.getAttribute('data-step')), ['step-open']);
}
{
  // 8) All records are one compact line: id, short title, reason and controls;
  // steps, comments and forms stay in closed details until opened.
  i18n.setLang('en');
  const {ctx} = makeCtx({resolve: () => proposalPayload()});
  const root = (await blueprintPage(ctx)).node;
  safe(root);
  const row = (id) => byAttr(root, 'data-record', id).find((e) => (e.getAttribute('class') || '').split(/\s+/).includes('bp-record'));
  const parked = row('DSN-0006');
  const parkedLine = parked.byClass('bp-record-line')[0];
  assert.ok(parkedLine, 'record has one compact line');
  assert.equal(parked.byClass('bp-record-line').length, 1);
  const parkedMore = parkedLine.byClass('bp-record-more')[0];
  assert.equal(parkedMore.tagName, 'DETAILS', 'record line uses native details for disclosure');
  assert.equal(parkedMore.hasAttribute('open'), true, 'wide screen keeps the record line open');
  assert.match(parkedLine.byClass('bp-record-head')[0].textContent, /DSN-0006/);
  assert.match(parkedLine.byClass('bp-record-head')[0].textContent, /Parked decision/);
  assert.match(parkedLine.byClass('bp-record-head')[0].textContent, /Reason:.*Wait for more data/);
  const overtaken = row('DSN-0007');
  const overtakenLine = overtaken.byClass('bp-record-line')[0];
  assert.match(overtakenLine.byClass('bp-record-head')[0].textContent, /Overtaken rec/);
  assert.match(overtakenLine.byClass('bp-record-head')[0].textContent, /Reason:.*Replaced by DSN-0003/);
  const nowLine = row('DSN-0002').byClass('bp-record-line')[0];
  for (const cls of ['bp-record-comment', 'bp-record-move']) {
    const details = nowLine.byClass(cls)[0];
    assert.ok(details, `${cls} stays on the compact line`);
    assert.equal(details.tagName, 'DETAILS', `${cls} is an accessible closed details control`);
    assert.equal(details.hasAttribute('open'), false, `${cls} starts closed`);
    assert.ok(details.byTag('summary')[0], `${cls} has a summary control`);
  }
  assert.match(overtakenLine.byClass('bp-record-comment')[0].textContent, /Old note\./);
  assert.match(nowLine.byClass('bp-record-steps')[0].textContent, /Choose loss/);
  assert.match(row('DSN-0002').byClass('bp-record-comment')[0].textContent, /Already discussed\./);
}
{
  // 8b) Narrow screens collapse each record to one compact summary line with a
  // native ... toggle; opening reveals full text and action controls. Ancillary
  // status/kind chips collapse only under the narrow media query. Read-only
  // demo comments stay present without write controls.
  i18n.setLang('zh');
  const prevMatchMedia = window.matchMedia;
  const listeners = new Set();
  window.matchMedia = () => ({
    matches: false,
    addEventListener(_, fn) { listeners.add(fn); },
    removeEventListener(_, fn) { listeners.delete(fn); },
  });
  try {
    const {ctx} = makeCtx({resolve: () => proposalPayload()});
    const view = await blueprintPage(ctx);
    const root = view.node;
    safe(root);
    const row = (id) => byAttr(root, 'data-record', id).find((e) => (e.getAttribute('class') || '').split(/\s+/).includes('bp-record'));
    const parked = row('DSN-0006');
    const more = parked.byClass('bp-record-more')[0];
    assert.ok(more, 'record has a native disclosure wrapper');
    assert.equal(more.tagName, 'DETAILS');
    assert.equal(more.hasAttribute('open'), false, 'narrow record starts collapsed');
    const summary = more.byTag('summary')[0];
    assert.ok(summary, 'compact summary toggles the record');
    assert.ok((summary.getAttribute('class') || '').split(/\s+/).includes('bp-record-summary'));
    assert.match(summary.textContent, /DSN-0006/);
    assert.match(summary.textContent, /Parked decision/);
    assert.match(summary.textContent, /理由.*Wait for more data/);
    assert.equal(summary.byClass('bp-record-more-dots').length, 1);
    assert.equal(summary.byClass('bp-record-more-dots')[0].textContent, '…');
    assert.ok(summary.byClass('chip').length >= 2, 'status and kind stay in markup for wide screens');
    assert.ok(parked.byClass('bp-record-move')[0], 'action controls stay inside the disclosed record');
    more.setAttribute('open', '');
    assert.equal(more.hasAttribute('open'), true, 'native open reveals full text and actions');
    assert.match(parked.textContent, /理由.*Wait for more data/);

    const now = row('DSN-0002');
    assert.ok(now.byClass('bp-record-comment')[0], 'record comments stay accessible inside disclosure');
    assert.ok(now.byClass('bp-record-steps')[0], 'step links stay accessible inside disclosure');

    view.dispose();
    assert.equal(listeners.size, 0, 'leaving a blueprint detaches the viewport listener');
    const {ctx: dctx} = makeCtx({resolve: () => proposalPayload()});
    const demoRoot = (await blueprintPage({...dctx, demo: true})).node;
    safe(demoRoot);
    const demoRow = (id) => byAttr(demoRoot, 'data-record', id).find((e) => (e.getAttribute('class') || '').split(/\s+/).includes('bp-record'));
    assert.equal(demoRoot.byClass('bp-record-comment').length, 0, 'read-only view has no write controls');
    const demoComments = demoRow('DSN-0007').byClass('bp-record-comments')[0];
    assert.ok(demoComments, 'read-only comments remain rendered');
    assert.match(demoComments.textContent, /Old note\./);
  } finally {
    window.matchMedia = prevMatchMedia;
  }
  const css = readFileSync(new URL('../../../expnote/research/static/research.css', import.meta.url), 'utf8');
  const narrowStart = css.indexOf('@media (max-width: 720px)');
  const narrowEnd = css.indexOf('@media (prefers-reduced-motion', narrowStart);
  assert.ok(narrowStart >= 0 && narrowEnd > narrowStart, 'narrow media block exists');
  const narrowCss = css.slice(narrowStart, narrowEnd);
  assert.match(narrowCss, /\.bp-record-summary\s*\{[^}]*flex-wrap:\s*nowrap/, 'compact summary is one line');
  assert.match(narrowCss, /\.bp-record-summary\s*>\s*\.chip\s*\{[^}]*display:\s*none/, 'status/kind chips collapse narrow only');
  assert.match(narrowCss, /\.bp-record-more-dots\s*\{[^}]*display:\s*inline-block/, 'compact ... summary marker shows narrow');
  assert.match(narrowCss, /\.bp-record-more\[open\][^}]*\.bp-record-summary[^}]*\{[^}]*flex-wrap:\s*wrap/, 'expanded summary reveals full text');
}
{
  // 11) A phase title that already starts with a number is not prefixed again.
  i18n.setLang('en');
  const p = basePayload();
  p.phases[0] = {...p.phases[0], title: '1 Preparation'};
  const {ctx} = makeCtx({resolve: () => p});
  const root = (await blueprintPage(ctx)).node;
  safe(root);
  const phaseHead = (key) => root.byClass('bp-phase').find((el) => el.getAttribute('data-phase') === key).byClass('bp-phase-head')[0];
  const prepareHead = phaseHead('prepare');
  assert.equal(prepareHead.textContent.trim(), '1 Preparation');
  assert.equal(prepareHead.byClass('bp-phase-no').length, 0, 'no duplicate phase number');
  const trainHead = phaseHead('train');
  assert.equal(trainHead.byClass('bp-phase-no')[0].textContent, '2');
  assert.match(trainHead.textContent, /^2\s+Training$/);
}
{
  // 2) Changing diff From/To updates only the diff panel and preserves unsaved drafts.
  i18n.setLang('en');
  const diffPayload = {
    added: 0, removed: 0, moved: 0, reworded: 1, stateChanged: 0, recordsChanged: 0, unchangedCount: 2,
    fromVersion: 1, toVersion: 3, from: {version: 1}, to: {version: 3},
    changes: [{
      stepKey: 'step-dedup', key: 'step-dedup', change: 'reworded', added: false, removed: false, moved: false, reworded: true, stateChanged: false, recordsChanged: false,
      from: {key: 'step-dedup', title: 'Remove duplicates', summary: 'Very old wording.', phase: 'prepare', part: 'data', position: 1, scope: 'now', state: 'settled'},
      to: {key: 'step-dedup', title: 'Remove duplicates', summary: 'Remove duplicate rows once at loading.', phase: 'prepare', part: 'data', position: 1, scope: 'now', state: 'settled'},
    }],
  };
  const {ctx, posts, calls} = makeCtx({
    resolve: (path) => path.endsWith('/blueprint/diff') ? diffPayload : proposalPayload(),
  });
  const root = (await blueprintPage(ctx)).node;
  safe(root);
  const card = root.byClass('bp-proposal-card')[0];
  const wordsArea = card.byClass('bp-review-words')[0];
  const edit = card.query((e) => e.getAttribute && e.getAttribute('data-edit-step') === 'step-dedup')[0];
  const titleInput = edit.query((e) => e.getAttribute && e.getAttribute('data-edit-field') === 'title')[0];
  const stepRow = root.query((e) => e.getAttribute && e.getAttribute('data-step') === 'step-dedup'
    && (e.getAttribute('class') || '').split(/\s+/).includes('bp-step'))[0];
  const stepCommentArea = stepRow.byClass('bp-comment-form')[0].byTag('textarea')[0];
  const recRow = byAttr(root, 'data-record', 'DSN-0001').find((e) => (e.getAttribute('class') || '').split(/\s+/).includes('bp-record'));
  const recCommentArea = recRow.byClass('bp-record-comment')[0].byTag('textarea')[0];
  fill(wordsArea, 'Keep this review note.');
  fill(titleInput, 'Unsaved step title.');
  fill(stepCommentArea, 'Unsaved step comment.');
  fill(recCommentArea, 'Unsaved record comment.');
  const fromSel = root.query((e) => e.tagName === 'SELECT' && e.getAttribute('data-diff-picker') === 'from')[0];
  fromSel.value = '1';
  fromSel.dispatch('change');
  await settle();
  assert.equal(calls.filter((c) => c[0].endsWith('/blueprint/diff')).length, 1);
  assert.equal(root.byClass('bp-proposal-card')[0], card, 'proposal card was not rebuilt');
  assert.equal(wordsArea.value, 'Keep this review note.');
  assert.equal(titleInput.value, 'Unsaved step title.');
  assert.equal(stepCommentArea.value, 'Unsaved step comment.');
  assert.equal(recCommentArea.value, 'Unsaved record comment.');
  assert.match(root.byClass('bp-diff')[0].textContent, /Very old wording\./);
  assert.equal(posts.length, 0);
}
{
  // 3) Approve sends open edits, moves, comments and words in one atomic POST.
  i18n.setLang('en');
  const {ctx, posts} = makeCtx({resolve: () => proposalPayload()});
  const root = (await blueprintPage(ctx)).node;
  safe(root);
  const card = root.byClass('bp-proposal-card')[0];
  fill(card.byClass('bp-review-words')[0], 'Approve with all drafts.');
  const edit = card.query((e) => e.getAttribute && e.getAttribute('data-edit-step') === 'step-dedup')[0];
  fill(edit.query((e) => e.getAttribute && e.getAttribute('data-edit-field') === 'title')[0], 'Remove duplicate rows at load');
  const stepRow = root.query((e) => e.getAttribute && e.getAttribute('data-step') === 'step-dedup'
    && (e.getAttribute('class') || '').split(/\s+/).includes('bp-step'))[0];
  fill(stepRow.byClass('bp-comment-form')[0].byTag('textarea')[0], 'Step note with approval.');
  const recRow = byAttr(root, 'data-record', 'DSN-0001').find((e) => (e.getAttribute('class') || '').split(/\s+/).includes('bp-record'));
  fill(recRow.byClass('bp-record-comment')[0].byTag('textarea')[0], 'Record note with approval.');
  const moveRow = byAttr(root, 'data-record', 'QST-0099').find((e) => (e.getAttribute('class') || '').split(/\s+/).includes('bp-record'));
  const moveSel = moveRow.byClass('bp-move-select')[0];
  moveSel.value = 'parked';
  moveSel.dispatch('change');
  fill(moveRow.byClass('bp-move-reason')[0], 'Hold for the next batch.');
  button(card, 'approve-proposal').dispatch('click');
  await settle();
  assert.equal(posts.length, 1, 'one combined approve request');
  assert.equal(posts[0][0], '/projects/mockid/methodology/blueprint/approve');
  const body = posts[0][1];
  assert.equal(body.words, 'Approve with all drafts.');
  assert.deepEqual(body.edits, {'step-dedup': {title: 'Remove duplicate rows at load'}});
  assert.deepEqual(body.moves, {'QST-0099': {group: 'parked', reason: 'Hold for the next batch.'}});
  assert.deepEqual(body.comments, [
    {targetKind: 'step', targetKey: 'step-dedup', body: 'Step note with approval.'},
    {targetKind: 'record', targetKey: 'DSN-0001', body: 'Record note with approval.'},
  ]);
  assert.deepEqual(body.shown, proposalPayload().shown);
}
{
  // 4) Proposal edit now -> later reveals extends (pre-selected first now step) and
  // sends extends; existing later steps pre-select their extends target.
  i18n.setLang('en');
  const {ctx, posts} = makeCtx({resolve: () => proposalPayload()});
  const root = (await blueprintPage(ctx)).node;
  safe(root);
  const card = root.byClass('bp-proposal-card')[0];
  const edit = card.query((e) => e.getAttribute && e.getAttribute('data-edit-step') === 'step-dedup')[0];
  const scopeSel = edit.query((e) => e.getAttribute && e.getAttribute('data-edit-field') === 'scope')[0];
  const extendsField = edit.byClass('bp-edit-extends-field')[0];
  const extendsSel = edit.query((e) => e.getAttribute && e.getAttribute('data-edit-field') === 'extends')[0];
  assert.equal(scopeSel.value, 'now');
  assert.equal(extendsField.hasAttribute('hidden'), true);
  assert.equal(extendsSel.hasAttribute('disabled'), true);
  scopeSel.value = 'later';
  scopeSel.dispatch('change');
  assert.equal(extendsField.hasAttribute('hidden'), false, 'later reveals extends');
  assert.equal(extendsSel.hasAttribute('disabled'), false, 'later enables extends');
  assert.equal(extendsSel.value, 'step-open', 'first now step is pre-selected');
  extendsSel.value = 'step-review';
  extendsSel.dispatch('change');
  button(edit, 'save-edit').dispatch('click');
  await settle();
  assert.deepEqual(posts.at(-1), [
    '/projects/mockid/methodology/blueprint/proposal',
    {shown: proposalPayload().shown, edits: {'step-dedup': {scope: 'later', extends: 'step-review'}}},
  ]);
  const laterEdit = root.query((e) => e.getAttribute && e.getAttribute('data-edit-step') === 'step-later')[0];
  assert.equal(laterEdit.byClass('bp-edit-extends-field')[0].hasAttribute('hidden'), false);
  assert.equal(laterEdit.query((e) => e.getAttribute && e.getAttribute('data-edit-field') === 'extends')[0].value, 'step-open');

  // Principle shows an optional reason; blank sends just the group.
  const recRow = byAttr(root, 'data-record', 'DSN-0001').find((e) => (e.getAttribute('class') || '').split(/\s+/).includes('bp-record'));
  const moveSel = recRow.byClass('bp-move-select')[0];
  const moveField = recRow.byClass('bp-move-reason-field')[0];
  moveSel.value = 'principle';
  moveSel.dispatch('change');
  assert.equal(moveField.hasAttribute('hidden'), false);
  assert.equal(recRow.query((e) => e.getAttribute && e.getAttribute('data-act') === 'move-record')[0].hasAttribute('disabled'), false);
  button(recRow, 'move-record').dispatch('click');
  await settle();
  assert.deepEqual(posts.at(-1)[1].moves, {'DSN-0001': {group: 'principle', reason: ''}});
}

// ---- i18n: en / zh / mixed rendering and live switching in place ----------------------
{
  i18n.setLang('en');
  const {ctx} = makeCtx({resolve: () => proposalPayload()});
  const view = await blueprintPage(ctx);
  const root = view.node;
  assert.equal(root.byClass('bp-where')[0].byTag('h2')[0].textContent, 'Where we are');
  assert.equal(root.byClass('bp-pipeline')[0].byTag('h2')[0].textContent, 'The pipeline');
  assert.equal(root.byClass('bp-changed')[0].byTag('h2')[0].textContent, 'What changed');
  assert.equal(root.byClass('bp-records')[0].byTag('h2')[0].textContent, 'All records, sorted');
  assert.equal(button(root, 'approve-proposal').textContent, 'Approve');
  assert.equal(root.byClass('bp-step')[0].byClass('bp-state-label')[0].textContent, 'settled');
  assert.equal(root.byClass('bp-risk-badge')[0].textContent, '! RSK');
  assert.equal(root.byClass('bp-review-words')[0].getAttribute('placeholder'), 'Optional: write a sentence to record with this action (saved verbatim)');

  // Switch to Chinese in place: labels update, project text stays as written, open detail survives.
  root.byClass('bp-step')[0].byTag('button')[0].dispatch('click');
  document.body.appendChild(root);
  const typedArea = root.byClass('bp-review-words')[0];
  typedArea.value = 'Keep this sentence.';
  i18n.setLang('zh');
  assert.equal(root.byClass('bp-where')[0].byTag('h2')[0].textContent, '现在在哪里');
  assert.equal(root.byClass('bp-pipeline')[0].byTag('h2')[0].textContent, '流程');
  assert.equal(root.byClass('bp-changed')[0].byTag('h2')[0].textContent, '变更记录');
  assert.equal(root.byClass('bp-records')[0].byTag('h2')[0].textContent, '所有记录（已归类）');
  assert.equal(button(root, 'approve-proposal').textContent, '批准');
  assert.equal(root.byClass('bp-state-label')[0].textContent, '已定');
  assert.equal(root.byClass('bp-risk-badge')[0].textContent, '! 风险');
  assert.equal(root.byClass('bp-switch-label')[0].textContent, '隐藏以后的步骤');
  assert.equal(root.byClass('bp-link-map')[0].textContent.includes('链接图'), true);
  assert.match(root.byClass('bp-generated-line')[0].textContent, /先要构建的版本：4 个步骤中已定 1 个/);
  assert.ok(root.byClass('bp-step')[0].textContent.includes('Remove duplicates'), 'project text is unchanged');
  assert.equal(root.byClass('bp-step')[0].byClass('bp-step-detail')[0].hasAttribute('hidden'), false, 'expanded step survives language switch');
  assert.equal(typedArea.value, 'Keep this sentence.', 'typed review note survives language switch');
  // Record status and kind chips render Chinese labels in zh mode, never raw tokens.
  const recordRow = (id) => byAttr(root, 'data-record', id).find((e) => (e.getAttribute('class') || '').split(/\s+/).includes('bp-record'));
  const decidedRow = recordRow('DSN-0001');
  assert.match(decidedRow.textContent, /已定/);
  assert.doesNotMatch(decidedRow.textContent, /\bdecided\b/);
  assert.match(decidedRow.textContent, /决策/);
  const principleRow = recordRow('RUL-0001');
  assert.match(principleRow.textContent, /生效/);
  assert.doesNotMatch(principleRow.textContent, /in-force/);
  assert.match(principleRow.textContent, /裁定/);
  assert.match(recordRow('DSN-0008').textContent, /已被取代/);
  assert.doesNotMatch(recordRow('DSN-0008').textContent, /\bsuperseded\b/);
  const openRec = recordRow('DSN-0002');
  assert.match(openRec.textContent, /待定/);

  // Mixed uses the bilingual blueprint entries live in place.
  i18n.setLang('mixed');
  assert.equal(root.byClass('bp-where')[0].byTag('h2')[0].textContent, 'Where we are · 现在在哪里');
  assert.equal(button(root, 'approve-proposal').textContent, '批准');
  assert.equal(root.byClass('bp-state-label')[0].textContent, '已定', 'a state name is one word in the track of its column');
  assert.equal(root.byClass('bp-risk-badge')[0].textContent, '! RSK');
  assert.match(decidedRow.textContent, /decided · 已定/);
  assert.match(decidedRow.textContent, /Decision · 决策/);
  assert.match(principleRow.textContent, /in-force · 生效/);
  root.remove();
  i18n.setLang('mixed');
}

// ---- flow view with a crowded group, math in text, edits without a waiting proposal ----------
function crowdedPayload() {
  const p = basePayload();
  const extra = [
    makeStep({
      key: 'step-split', step_key: 'step-split', phase: 'prepare', phaseKey: 'prepare', part: 'data', partKey: 'data', position: 3,
      title: 'Split the data by $\\sigma$ bands', shortLabel: 'Split by $\\sigma$', summary: 'Spread of $\\sigma$ decides the split.',
      state: 'settled_unconfirmed', states: ['settled_unconfirmed'],
      records: [{id: 'DSN-0010', rec_id: 'DSN-0010', kind: 'decision', title: 'Split rule', shortTitle: 'Split rule for $\\sigma$', status: 'decided', state: 'decided', role: 'settles', note: 'Uses $\\sigma$.'}],
    }),
    makeStep({
      key: 'step-sources', step_key: 'step-sources', phase: 'prepare', phaseKey: 'prepare', part: 'data', partKey: 'data', position: 4,
      title: 'Which image sources to use for the whole training corpus, in full', summary: 'Not chosen yet.',
      state: 'missing', states: ['missing'],
    }),
  ];
  p.steps.push(...extra);
  p.flow = flowFor(p.steps);
  p.allRecords.groups.now.push({
    id: 'DSN-0010', rec_id: 'DSN-0010', kind: 'decision', title: 'Split rule', shortTitle: 'Split rule for $\\sigma$', status: 'decided', state: 'decided',
    stepKeys: ['step-dedup', 'step-open', 'step-split', 'step-sources', 'step-review'], stepLabels: [], reason: '', comments: [],
  });
  return p;
}
{
  i18n.setLang('en');
  const {ctx, posts} = makeCtx({resolve: () => crowdedPayload()});
  const root = (await blueprintPage(ctx)).node;
  safe(root);
  const dataGroup = root.byClass('bp-flow-phase').find((e) => e.getAttribute('data-phase') === 'prepare').byClass('bp-flow-group').find((g) => g.getAttribute('data-part') === 'data');
  const chips = dataGroup.byClass('bp-chip');
  assert.deepEqual(chips.map((c) => c.getAttribute('data-step-chip')), ['step-dedup', 'step-split', 'step-sources'], 'steps in their order');
  const row = (key) => byAttr(root, 'data-step', key)[0];
  // Clicking the third (or second) step of a group opens that step, not the first one.
  chips[2].dispatch('click');
  assert.ok((row('step-sources').getAttribute('class') || '').includes('is-open'));
  assert.ok(!(row('step-dedup').getAttribute('class') || '').includes('is-open'));
  chips[1].dispatch('click');
  assert.ok((row('step-split').getAttribute('class') || '').includes('is-open'));
  // The title is cut to fit when there is no short label; the card holds all of it.
  assert.ok(chips[2].byClass('bp-chip-label')[0].textContent.endsWith('…'));
  assert.ok(chips[2].byClass('bp-chip-label')[0].textContent.length <= 36);
  chips[2].dispatch('focus');
  assert.match(byAttr(root, 'id', 'bp-card')[0].textContent, /for the whole training corpus, in full/);
  chips[2].dispatch('blur');
  // Math: the short label, the title, the summary and a record's short title render as math spans.
  const mathOf = (el) => el.byClass('math').map((m) => m.getAttribute('data-tex'));
  assert.deepEqual(mathOf(chips[1].byClass('bp-chip-label')[0]), ['\\sigma']);
  assert.deepEqual(mathOf(row('step-split').byClass('bp-step-title')[0]), ['\\sigma']);
  assert.deepEqual(mathOf(row('step-split').byClass('bp-step-summary')[0]), ['\\sigma']);
  const rec = byAttr(root, 'data-record', 'DSN-0010').find((e) => (e.getAttribute('class') || '').includes('bp-record'));
  assert.deepEqual(mathOf(rec.byClass('bp-record-title')[0]), ['\\sigma']);
  // A record names the steps it stands behind without a click; a long list unfolds.
  const names = rec.byClass('bp-record-steps')[0];
  assert.equal(names.byClass('bp-step-link').length, 5, 'all names are links');
  assert.equal(names.byClass('bp-record-steps-rest')[0].hasAttribute('hidden'), true, 'names past the third are folded');
  const toggle = names.byClass('bp-record-steps-more')[0];
  toggle.dispatch('click');
  assert.equal(names.byClass('bp-record-steps-rest')[0].hasAttribute('hidden'), false);
  assert.equal(toggle.getAttribute('aria-expanded'), 'true');
  // With no proposal waiting the step form starts one: short label and place in the phase.
  const edit = byAttr(root, 'data-edit-step', 'step-sources')[0];
  assert.ok(edit, 'a step can be edited while nothing waits');
  assert.equal(edit.byTag('input').find((i) => i.getAttribute('data-edit-field') === 'position').getAttribute('value'), '4', 'its place within the phase and scope');
  fill(edit.byTag('input').find((i) => i.getAttribute('data-edit-field') === 'shortLabel'), 'Image sources');
  fill(edit.byTag('input').find((i) => i.getAttribute('data-edit-field') === 'position'), '1');
  button(edit, 'save-edit').dispatch('click');
  await settle();
  assert.deepEqual(posts.at(-1), [
    '/projects/mockid/methodology/blueprint/proposal',
    {shown: basePayload().shown, edits: {'step-sources': {short_label: 'Image sources', position: 1}}},
  ]);
  // Read-only demo: no edit forms.
  const demoRoot = (await blueprintPage({...makeCtx({resolve: () => crowdedPayload()}).ctx, demo: true})).node;
  assert.equal(byAttr(demoRoot, 'data-edit-step', 'step-sources').length, 0);
}
{
  // Formulas stay formulas wherever a step is named: the later band, the card, the open step,
  // the step-by-step changes. Only an <option> holds the plain form.
  i18n.setLang('en');
  const p = crowdedPayload();
  p.steps.find((s) => s.key === 'step-later').extends = 'step-split';
  p.flow = flowFor(p.steps);
  p.defaultDiff = {
    ...p.defaultDiff,
    changes: [{
      stepKey: 'step-split', key: 'step-split', change: 'reworded', added: false, removed: false, moved: false, reworded: true, stateChanged: false, recordsChanged: false,
      from: {key: 'step-split', title: 'Split by $\\mu$', shortLabel: 'Split $\\mu$', summary: 'Old $\\mu$ rule.', phase: 'prepare', part: 'data', position: 3, scope: 'now', state: 'settled'},
      to: {key: 'step-split', title: 'Split by $\\sigma$', shortLabel: 'Split $\\sigma$', summary: 'New $\\sigma$ rule.', phase: 'prepare', part: 'data', position: 3, scope: 'now', state: 'settled'},
    }],
  };
  const {ctx} = makeCtx({resolve: () => p});
  const root = (await blueprintPage(ctx)).node;
  safe(root);
  const mathOf = (el) => el.byClass('math').map((m) => m.getAttribute('data-tex'));
  // The text around the formulas: a rendered formula keeps its source only inside its own span.
  const outside = (el) => el.byClass('math').reduce((text, m) => text.replace(m.textContent, ''), el.textContent);
  const band = root.byClass('bp-later-band')[0];
  const extendsLine = band.byClass('bp-chip-extends')[0];
  assert.deepEqual(mathOf(extendsLine), ['\\sigma'], 'the later band renders the formula');
  assert.ok(!/[$\\]/.test(outside(extendsLine)), outside(extendsLine));
  assert.match(extendsLine.textContent, /^extends Split by/);
  const card = byAttr(root, 'id', 'bp-card')[0];
  const laterChip = band.byClass('bp-chip')[0];
  laterChip.dispatch('mouseenter');
  assert.deepEqual(mathOf(card.byClass('bp-card-line').find((l) => /^extends/.test(l.textContent))), ['\\sigma'], 'the card renders it too');
  assert.ok(!/Also in/.test(card.textContent), 'a later step in its own phase names no other phase');
  laterChip.dispatch('mouseleave');
  // The open step shows its short label as a formula.
  const row = byAttr(root, 'data-step', 'step-split')[0];
  const labelLine = row.byClass('bp-short-label')[0];
  assert.deepEqual(mathOf(labelLine), ['\\sigma']);
  assert.match(labelLine.textContent, /^Short label:/);
  // The step-by-step changes show the formulas of "from -> to".
  const item = root.byClass('bp-diff-item').find((e) => e.getAttribute('data-step') === 'step-split');
  assert.deepEqual(mathOf(item.byClass('bp-diff-label')[0]), ['\\mu', '\\sigma']);
  const diffLines = item.byClass('small').map((l) => mathOf(l)).filter((m) => m.length);
  assert.deepEqual(diffLines, [['\\mu', '\\sigma'], ['\\mu', '\\sigma'], ['\\mu', '\\sigma']], 'title, summary and short label');
  assert.ok(item.byClass('small').every((l) => /→/.test(l.textContent)), 'the arrow stays');
  // An <option> cannot hold a formula: it gets the plain form.
  const options = byAttr(root, 'data-step', 'step-later')[0].byTag('option');
  const splitOption = options.find((o) => o.getAttribute('value') === 'step-split');
  assert.ok(splitOption, 'the extends list names the step');
  assert.ok(!splitOption.textContent.includes('$') && !splitOption.textContent.includes('\\'), splitOption.textContent);
}
{
  // A step that applies to another phase says "Also in" only for the other phase.
  i18n.setLang('en');
  const {ctx} = makeCtx({resolve: () => basePayload()});
  const root = (await blueprintPage(ctx)).node;
  const card = byAttr(root, 'id', 'bp-card')[0];
  const own = root.byClass('bp-flow-phase').find((e) => e.getAttribute('data-phase') === 'prepare').byClass('bp-chip').find((c) => c.getAttribute('data-step-chip') === 'step-dedup');
  own.dispatch('mouseenter');
  assert.match(card.textContent, /Also in: Training/);
  assert.ok(!/Also in: Preparation/.test(card.textContent));
  own.dispatch('mouseleave');
}
{
  // A phase title is numbered unless it already starts with a number label ("3. Train", "3) Train",
  // "3 Train"); "3D scans" only starts with a digit and keeps its number.
  i18n.setLang('en');
  for (const [title, numbered] of [['3D scans', true], ['2nd pass', true], ['3. Train', false], ['3) Train', false], ['3 Train', false], ['3', false]]) {
    const p = basePayload();
    p.phases[0] = {...p.phases[0], title};
    p.flow.phases[0] = {...p.flow.phases[0], title};
    const root = (await blueprintPage(makeCtx({resolve: () => p}).ctx)).node;
    const flowHead = root.byClass('bp-flow-phase').find((e) => e.getAttribute('data-phase') === 'prepare').byClass('bp-flow-title')[0];
    const pipeHead = root.byClass('bp-phase').find((e) => e.getAttribute('data-phase') === 'prepare').byClass('bp-phase-head')[0];
    assert.equal(flowHead.byClass('bp-phase-no').length, numbered ? 1 : 0, `flow heading of ${title}`);
    assert.equal(pipeHead.byClass('bp-phase-no').length, numbered ? 1 : 0, `pipeline heading of ${title}`);
    assert.ok(flowHead.textContent.includes(title));
  }
}
{
  // The table view cuts the same steps by part and phase; a part with only later steps has no row.
  i18n.setLang('en');
  const p = basePayload();
  p.steps = p.steps.filter((s) => s.key !== 'step-review');
  p.steps.find((s) => s.key === 'step-later').part = 'filter';
  p.steps.find((s) => s.key === 'step-later').partKey = 'filter';
  p.flow = flowFor(p.steps);
  assert.deepEqual(p.flow.laterOnlyParts, ['filter']);
  const {ctx} = makeCtx({resolve: () => p});
  const root = (await blueprintPage(ctx)).node;
  safe(root);
  assert.deepEqual(root.byClass('bp-grid-part').map((e) => e.textContent), ['Data', 'Model']);
  assert.match(root.byClass('bp-later-parts')[0].textContent, /Filtering/);
}

// ---- follow-ups: comment pill and composer, whole-row toggle, one switch, attention first ----
const stepRowOf = (root, key) => byAttr(root, 'data-step', key).find((e) => (e.getAttribute('class') || '').split(/\s+/).includes('bp-step'));
const labelText = (el) => el.byClass('bp-comment-label').filter((l) => !l.hasAttribute('hidden')).map((l) => l.textContent).join('');
{
  // The step comment control: a short pill on the step line, a composer with a compact send button.
  i18n.setLang('en');
  const {ctx, posts} = makeCtx({resolve: () => basePayload()});
  const root = (await blueprintPage(ctx)).node;
  safe(root);
  const pillOf = (key) => stepRowOf(root, key).byClass('bp-comment-trigger')[0];
  const dedup = stepRowOf(root, 'step-dedup');
  assert.ok(dedup.byClass('bp-step-line')[0].contains(pillOf('step-dedup')), 'the pill is on the step row, not in the detail');
  assert.equal(pillOf('step-dedup').tagName, 'BUTTON');
  assert.equal(labelText(pillOf('step-dedup')), 'Comment');
  assert.equal(pillOf('step-dedup').byClass('bp-comment-count')[0].textContent, '1', 'the number of comments the step has');
  assert.equal(pillOf('step-dedup').getAttribute('data-has-comments'), 'true');
  assert.equal(pillOf('step-open').byClass('bp-comment-count').length, 0, 'no count when there is no comment');
  assert.equal(pillOf('step-open').hasAttribute('data-has-comments'), false);
  assert.match(pillOf('step-dedup').getAttribute('aria-label'), /Comment on step Remove duplicates/);

  // Clicking the pill opens the step and puts the cursor in its composer.
  const area = dedup.byClass('bp-comment-input')[0];
  let focused = null;
  area.focus = () => { focused = area; };
  assert.equal(dedup.byClass('bp-step-detail')[0].hasAttribute('hidden'), true);
  pillOf('step-dedup').dispatch('click');
  assert.equal(dedup.byClass('bp-step-detail')[0].hasAttribute('hidden'), false, 'the step opens');
  assert.equal(dedup.byTag('button')[0].getAttribute('aria-expanded'), 'true');
  assert.equal(focused, area, 'the composer takes focus');
  pillOf('step-dedup').dispatch('click');
  assert.equal(dedup.byClass('bp-step-detail')[0].hasAttribute('hidden'), false, 'a second click keeps it open: the pill never closes the step');

  // Unsent text turns the pill into an amber Draft; clearing it takes the state away.
  assert.equal(pillOf('step-dedup').hasAttribute('data-draft'), false);
  fill(area, 'Not sent yet.');
  assert.equal(pillOf('step-dedup').getAttribute('data-draft'), 'true');
  assert.equal(labelText(pillOf('step-dedup')), 'Draft');
  assert.equal(pillOf('step-dedup').byClass('bp-comment-count')[0].textContent, '1', 'the count stays beside Draft');
  assert.match(pillOf('step-dedup').getAttribute('aria-label'), /unsent draft/);
  fill(area, '   ');
  assert.equal(pillOf('step-dedup').hasAttribute('data-draft'), false, 'blank text is not a draft');
  assert.equal(labelText(pillOf('step-dedup')), 'Comment');

  // The composer: a bar under the textarea, a compact accent send button (never the full width).
  const form = dedup.byClass('bp-comment-form')[0];
  const bar = form.byClass('bp-comment-bar')[0];
  assert.ok(bar, 'the button sits in a bar under the textarea');
  const send = button(form, 'comment-step');
  assert.ok(bar.contains(send));
  assert.ok((send.getAttribute('class') || '').split(/\s+/).includes('bp-comment-submit'));
  assert.equal(send.textContent.includes('Comment'), true);
  assert.equal(form.children.filter((c) => c.tagName === 'BUTTON').length, 0, 'no bare button left for the grid to stretch');
  fill(area, 'Sent with the compact button.');
  assert.equal(pillOf('step-dedup').getAttribute('data-draft'), 'true');
  send.dispatch('click');
  await settle();
  assert.deepEqual(posts.at(-1)[1].body, 'Sent with the compact button.');

  // The record comment: same bar and send button, and the count on its summary.
  const rec = (id) => byAttr(root, 'data-record', id).find((e) => (e.getAttribute('class') || '').split(/\s+/).includes('bp-record'));
  const recComment = rec('DSN-0002').byClass('bp-record-comment')[0];
  assert.equal(recComment.byTag('summary')[0].byClass('bp-comment-count')[0].textContent, '1');
  assert.equal(rec('DSN-0001').byClass('bp-record-comment')[0].byTag('summary')[0].byClass('bp-comment-count').length, 0);
  const recSend = button(rec('DSN-0001'), 'record-comment');
  assert.ok((recSend.getAttribute('class') || '').split(/\s+/).includes('bp-comment-submit'));
  assert.ok(rec('DSN-0001').byClass('bp-comment-bar')[0].contains(recSend));
}
{
  // A draft typed in the composer still goes with Approve (collectPendingComments), pill or no pill.
  i18n.setLang('en');
  const {ctx, posts} = makeCtx({resolve: () => proposalPayload()});
  const root = (await blueprintPage(ctx)).node;
  const dedup = stepRowOf(root, 'step-dedup');
  fill(dedup.byClass('bp-comment-input')[0], 'Draft that rides with the approval.');
  assert.equal(dedup.byClass('bp-comment-trigger')[0].getAttribute('data-draft'), 'true');
  button(root.byClass('bp-proposal-card')[0], 'approve-proposal').dispatch('click');
  await settle();
  assert.deepEqual(posts.at(-1)[1].comments, [{targetKind: 'step', targetKey: 'step-dedup', body: 'Draft that rides with the approval.'}]);
}
{
  // zh and mixed: one short word; read-only views keep the count but have no composer.
  i18n.setLang('zh');
  const {ctx} = makeCtx({resolve: () => basePayload()});
  const root = (await blueprintPage(ctx)).node;
  document.body.appendChild(root);
  const pill = stepRowOf(root, 'step-dedup').byClass('bp-comment-trigger')[0];
  assert.equal(labelText(pill), '评论');
  fill(stepRowOf(root, 'step-dedup').byClass('bp-comment-input')[0], '还没发送');
  assert.equal(labelText(pill), '草稿');
  i18n.setLang('mixed');
  assert.equal(labelText(pill), '草稿');
  fill(stepRowOf(root, 'step-dedup').byClass('bp-comment-input')[0], '');
  assert.equal(labelText(pill), '评论');
  i18n.setLang('en');
  assert.equal(labelText(pill), 'Comment', 'the label follows the language in place');
  root.remove();
  i18n.setLang('mixed');
  const demoRoot = (await blueprintPage({...makeCtx({resolve: () => basePayload()}).ctx, demo: true})).node;
  assert.equal(stepRowOf(demoRoot, 'step-dedup').byClass('bp-comment-trigger')[0].byClass('bp-comment-count')[0].textContent, '1');
  assert.equal(stepRowOf(demoRoot, 'step-open').byClass('bp-comment-trigger').length, 0, 'no pill with nothing to read and nowhere to write');
  stepRowOf(demoRoot, 'step-dedup').byClass('bp-comment-trigger')[0].dispatch('click');
  assert.equal(stepRowOf(demoRoot, 'step-dedup').byClass('bp-step-detail')[0].hasAttribute('hidden'), false);
}
{
  // The whole step line toggles the step; links, chips, buttons and the pill do not.
  i18n.setLang('en');
  const root = (await blueprintPage(makeCtx({resolve: () => basePayload()}).ctx)).node;
  const review = stepRowOf(root, 'step-review');
  const line = review.byClass('bp-step-line')[0];
  const toggle = line.byTag('button')[0];
  assert.equal(toggle.getAttribute('data-step-toggle'), 'step-review', 'the toggle stays a real button');
  assert.equal(toggle.getAttribute('aria-expanded'), 'false');
  const isOpen = () => toggle.getAttribute('aria-expanded') === 'true';
  line.dispatch('click', {target: line.byClass('bp-step-title')[0]});
  assert.equal(isOpen(), true, 'a click on the title opens it');
  assert.equal(review.byClass('bp-step-detail')[0].hasAttribute('hidden'), false);
  assert.ok((review.getAttribute('class') || '').includes('is-open'));
  line.dispatch('click', {target: line.byClass('bp-step-summary')[0]});
  assert.equal(isOpen(), false, 'and closes it again');
  const link = line.byTag('a')[0];
  assert.ok(link, 'the row has a record link');
  line.dispatch('click', {target: link});
  assert.equal(isOpen(), false, 'a record link does not toggle');
  const chipEl = line.byClass('bp-state-chip')[0];
  line.dispatch('click', {target: chipEl});
  line.dispatch('click', {target: chipEl.children[0]});
  assert.equal(isOpen(), false, 'a chip, or what is inside it, does not toggle');
  line.dispatch('click', {target: line.byClass('bp-comment-trigger')[0]});
  line.dispatch('click', {target: line.byClass('bp-comment-trigger')[0].byClass('bp-comment-label')[0]});
  assert.equal(isOpen(), false, 'the comment pill does not toggle the row');
  line.dispatch('click', {target: toggle});
  assert.equal(isOpen(), false, 'the toggle button is left to its own handler (no double toggle)');
  toggle.dispatch('click');
  assert.equal(isOpen(), true, 'the real button still toggles by itself');
  assert.equal(toggle.getAttribute('aria-controls'), review.byClass('bp-step-detail')[0].getAttribute('id'));
  // Dragging over text to copy it is not a click on the row.
  toggle.dispatch('click');
  assert.equal(isOpen(), false);
  const keep = globalThis.window.getSelection;
  globalThis.window.getSelection = () => ({toString: () => 'selected words'});
  line.dispatch('click', {target: line.byClass('bp-step-title')[0]});
  assert.equal(isOpen(), false, 'a text selection does not toggle');
  globalThis.window.getSelection = keep;
  // A single-phase row can be tapped open from anywhere on its line, later steps included.
  const laterLine = stepRowOf(root, 'step-later').byClass('bp-step-line')[0];
  laterLine.dispatch('click', {target: laterLine.byClass('bp-step-text')[0]});
  assert.equal(laterLine.byTag('button')[0].getAttribute('aria-expanded'), 'true');
  // The step ids are links styled as pills.
  assert.ok(line.byClass('bp-step-ids')[0].byTag('a').every((a) => (a.getAttribute('class') || '').split(/\s+/).includes('bp-id-pill')));
}
{
  // Needs attention comes first in The pipeline; the later switch is the one in Where we are.
  i18n.setLang('en');
  const root = (await blueprintPage(makeCtx({resolve: () => basePayload()}).ctx)).node;
  const body = root.byClass('bp-pipeline')[0].byClass('bp-section-body')[0];
  const kids = body.children.map((c) => (c.getAttribute('class') || '').split(/\s+/)[0]);
  assert.equal(kids[0], 'bp-attention', 'Needs attention heads the pipeline');
  assert.ok(kids.indexOf('bp-outline') > 0);
  assert.ok(kids.indexOf('bp-later') > kids.indexOf('bp-outline'));
  assert.equal(body.byClass('bp-controls').length, 0, 'no control row left in the pipeline');
  assert.equal(root.byClass('bp-where')[0].byClass('bp-controls')[0].query((e) => e.getAttribute && e.getAttribute('role') === 'switch').length, 1);
  // An empty attention list still sits first.
  const p = basePayload();
  p.attention = [];
  const calm = (await blueprintPage(makeCtx({resolve: () => p}).ctx)).node;
  assert.equal(calm.byClass('bp-pipeline')[0].byClass('bp-section-body')[0].children[0].getAttribute('class').split(/\s+/)[0], 'bp-attention');
  // No later step: no switch at all.
  const q = basePayload();
  q.steps = q.steps.filter((s) => s.scope !== 'later');
  q.flow = flowFor(q.steps);
  const none = (await blueprintPage(makeCtx({resolve: () => q}).ctx)).node;
  assert.equal(none.query((e) => e.getAttribute && e.getAttribute('role') === 'switch').length, 0);
}
{
  // "View vN" is for the other versions: the current one is already on the page.
  i18n.setLang('en');
  const root = (await blueprintPage(makeCtx({resolve: () => basePayload()}).ctx)).node;
  const viewOf = (v) => root.byClass('bp-version-row').find((r) => r.getAttribute('data-version') === String(v)).query((e) => e.tagName === 'BUTTON' && e.getAttribute('data-act') === 'view-version');
  assert.equal(viewOf(3).length, 0, 'the current version has no View link');
  assert.equal(viewOf(2).length, 1);
  assert.equal(viewOf(1).length, 1);
  assert.match(root.byClass('bp-version-row')[0].textContent, /current/, 'it still says current');
  const one = basePayload();
  one.versions = one.versions.slice(0, 1);
  one.defaultDiff = null;
  const single = (await blueprintPage(makeCtx({resolve: () => one}).ctx)).node;
  assert.equal(single.byClass('bp-view-version').length, 0, 'a single version offers nothing to view');
  assert.match(single.byClass('bp-changed')[0].textContent, /v3/);
}
{
  // Math in the two places that still showed raw $...$.
  i18n.setLang('en');
  const p = proposalPayload();
  const mathOf = (el) => el.byClass('math').map((m) => m.getAttribute('data-tex'));
  p.steps.find((s) => s.key === 'step-open').title = 'Choose $\\sigma$ loss';
  p.proposal.steps.find((s) => s.key === 'step-open').title = 'Choose $\\sigma$ loss';
  const root = (await blueprintPage(makeCtx({resolve: () => p}).ctx)).node;
  safe(root);
  const editSummary = root.byClass('bp-step-edit').find((e) => e.getAttribute('data-edit-step') === 'step-open').byClass('bp-edit-summary')[0];
  assert.deepEqual(mathOf(editSummary), ['\\sigma'], 'the Edit wording list renders the step title');
  assert.ok(!/[$\\]/.test(editSummary.byClass('muted')[0].textContent.replace(editSummary.byClass('math')[0].textContent, '')));
  const laterRow = stepRowOf(root, 'step-later');
  const ext = laterRow.byClass('bp-extends')[0];
  assert.deepEqual(mathOf(ext), ['\\sigma'], 'a later step renders the title of the step it extends');
  assert.match(ext.textContent, /^extends Choose/);
  assert.match(ext.textContent, /loss$/);
  const optionTitles = laterRow.byTag('option').map((o) => o.textContent);
  assert.ok(optionTitles.every((t) => !t.includes('$')), 'an <option> keeps the plain form');
}
{
  // Diff counts: chips for the counts that are not zero, nothing for the zeros.
  i18n.setLang('en');
  const root = (await blueprintPage(makeCtx({resolve: () => proposalPayload()}).ctx)).node;
  const card = root.byClass('bp-proposal-card')[0];
  const chips = card.byClass('bp-diff-counts')[0].byClass('bp-diff-chip');
  assert.deepEqual(chips.map((c) => c.textContent), ['1 added', '1 reworded']);
  assert.doesNotMatch(card.textContent, /\b0 removed|\b0 moved|\b0 state changed/);
  assert.deepEqual(chips.map((c) => c.getAttribute('data-tone')), ['info', 'info']);
  const p = proposalPayload();
  p.proposal.diff = {added: 0, removed: 2, moved: 0, reworded: 0, stateChanged: 1, recordsChanged: 0, unchangedCount: 4, changes: []};
  const other = (await blueprintPage(makeCtx({resolve: () => p}).ctx)).node;
  const counts = other.byClass('bp-proposal-card')[0].byClass('bp-diff-counts')[0];
  assert.deepEqual(counts.byClass('bp-diff-chip').map((c) => [c.textContent, c.getAttribute('data-tone')]), [['2 removed', 'bad'], ['1 state changed', 'warn']]);
  const none = proposalPayload();
  none.proposal.diff = {added: 0, removed: 0, moved: 0, reworded: 0, stateChanged: 0, recordsChanged: 0, unchangedCount: 5, changes: []};
  const quiet = (await blueprintPage(makeCtx({resolve: () => none}).ctx)).node;
  const quietCounts = quiet.byClass('bp-proposal-card')[0].byClass('bp-diff-counts')[0];
  assert.equal(quietCounts.byClass('bp-diff-chip').length, 0);
  assert.match(quietCounts.textContent, /No step changed/);
  i18n.setLang('zh');
  const zh = (await blueprintPage(makeCtx({resolve: () => proposalPayload()}).ctx)).node;
  assert.deepEqual(zh.byClass('bp-proposal-card')[0].byClass('bp-diff-chip').map((c) => c.textContent), ['1 个新增', '1 个改写']);
  i18n.setLang('mixed');
}
{
  // Edit forms sit in a grid: short fields side by side, long ones across; the flow keeps a minimum column.
  i18n.setLang('en');
  const root = (await blueprintPage(makeCtx({resolve: () => proposalPayload()}).ctx)).node;
  const body = byAttr(root, 'data-edit-step', 'step-dedup')[0].byClass('bp-edit-body')[0];
  const field = (name) => body.children.find((c) => c.query((e) => e.getAttribute && e.getAttribute('data-edit-field') === name).length);
  const wide = (el) => (el.getAttribute('class') || '').split(/\s+/).includes('bp-edit-wide');
  for (const name of ['summary', 'formula']) assert.ok(wide(field(name)), `${name} spans the row`);
  for (const name of ['title', 'shortLabel', 'position', 'scope', 'disagreement', 'notNeeded']) assert.ok(!wide(field(name)), `${name} shares a row`);
  assert.ok(wide(body.byClass('bp-edit-check')[0]) && wide(body.byClass('bp-edit-actions')[0]));
  const flow = root.byClass('bp-flow')[0];
  assert.match(flow.style.getPropertyValue('--bp-flow-cols'), /^minmax\(13\.5rem, 1fr\) minmax\(13\.5rem, 1fr\) minmax\(13\.5rem, 1fr\)$/, 'a phase never shrinks below a readable column');
}
{
  // The page head is the cockpit's: title block with the instruments beside it.
  i18n.setLang('en');
  const root = (await blueprintPage(makeCtx({resolve: () => basePayload()}).ctx)).node;
  const head = root.byClass('pfd')[0];
  assert.ok(head, 'the header is a primary flight display');
  assert.ok(head.contains(root.byClass('bp-link-map')[0]));
  const gauge = head.byClass('instruments')[0].byClass('gauge')[0];
  assert.match(gauge.textContent, /1/);
  assert.match(gauge.textContent, /\/4/);
  const empty = (await blueprintPage(makeCtx({resolve: () => emptyPayload()}).ctx)).node;
  assert.equal(empty.byClass('instruments').length, 0, 'no gauge before there is a blueprint');
  assert.equal(empty.byClass('pfd').length, 1);
}
{
  // Mixed mode no longer leaves the Blueprint labels in English only.
  i18n.setLang('mixed');
  const root = (await blueprintPage(makeCtx({resolve: () => proposalPayload()}).ctx)).node;
  const text = root.textContent;
  for (const word of ['Proposal waiting', 'Link map', 'Proposed by', 'Show step-by-step changes', 'Hide later steps', 'Needs attention', 'Approved versions']) {
    assert.ok(!text.includes(word) || /·/.test(text.slice(text.indexOf(word), text.indexOf(word) + word.length + 6)), `${word} has its Chinese half in mixed mode`);
  }
  assert.match(root.byClass('title-row')[0].textContent, /待批准/);
  assert.match(root.byClass('bp-link-map')[0].textContent, /链接图/);
  assert.match(root.byClass('bp-proposal-meta')[0].textContent, /提出/);
  assert.match(root.byClass('bp-switch-label')[0].textContent, /隐藏/);
  assert.match(root.byClass('bp-attention')[0].byTag('h3')[0].textContent, /需要关注/);
  assert.match(root.byClass('bp-changed')[0].byClass('bp-subhead')[0].textContent, /已批准版本/);
  assert.match(root.byClass('bp-version-row')[1].textContent, /查看 v2/);
  assert.match(root.byClass('bp-proposal-changes')[0].byTag('summary')[0].textContent, /展开逐步变更/);
  assert.equal(root.byClass('bp-state-label').filter((e) => /[a-z]/.test(e.textContent)).length, 0, 'every state name has Chinese in mixed mode');
}

console.log('blueprint page ok');
