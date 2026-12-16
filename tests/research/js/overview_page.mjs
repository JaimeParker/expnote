// The project Overview's counts: a proposed decision is also a derived user TODO and is
// listed and counted once; `/home` caps its TODO items, so the lights count the server's
// totals and a capped list ends with a link to the whole TODO list. The Runs card links to
// the Runs app only when the header's Runs link is shown.
import assert from 'node:assert/strict';
import {installDom, walk} from './dom_shim.mjs';

const dom = installDom();
const {overviewPage} = await import('/research/overview.js');

const todo = (id, owner, kind = 'note', ref = id) => ({id, owner, kind, ref, source: 'derived', severity: 'action', message: `${id} message`, plan: null});
function payloads({items, user, agent}) {
  return {
    '/projects/mockid/home': {data: {
      project: {name: 'Mock'}, today: '2026-12-11',
      todos: {items, total: user + agent, user, agent},
      decisions: {awaiting: [{id: 'D-7', number: 7, title: 'Proposed one'}], total: 1},
      findings: {fail: 0, warn: 0}, index: {built: true, ageSeconds: 60}, runs: {recent: []},
    }},
    '/projects/mockid/plans': {data: {plans: [{id: 'PLAN-001', status: 'closed'}]}},
    '/projects/mockid/decisions': {data: {decisions: []}},
    '/projects/mockid/ev': {data: {ev: []}},
  };
}
const render = async (data) => (await overviewPage({project: 'mockid', api: async (path) => data[path]})).node;
const cell = (node, key) => node.byClass('ann-cell').find((c) => c.getAttribute('data-key') === key);
const count = (node, key) => cell(node, key).byClass('ann-count')[0].textContent;

// One proposed decision: awaiting D-7 and its derived TODO; plus one manual user TODO.
let node = await render(payloads({items: [todo('T-1', 'user', 'decision-proposed', 'D-7'), todo('T-2', 'user'), todo('A-1', 'agent')], user: 2, agent: 1}));
const waitingIds = node.byClass('ov-waiting')[0].byClass('ov-row-id').map((e) => e.textContent);
assert.deepEqual(waitingIds.sort(), ['D-7', 'T-2'], 'the decision is listed once');
assert.equal(count(node, 'waiting'), '2');
assert.equal(count(node, 'agentTodos'), '1');
assert.equal(node.byClass('ov-more').length, 0, 'nothing capped');

// Capped: the first 12 items are the user's; the agent's 3 are not in the list.
const twelve = Array.from({length: 12}, (_, i) => todo(`U-${i}`, 'user'));
node = await render(payloads({items: twelve, user: 15, agent: 3}));
assert.equal(count(node, 'waiting'), '15');
assert.equal(count(node, 'agentTodos'), '3');
const agentCard = node.byClass('ov-agent')[0];
assert.equal(agentCard.byClass('ov-empty').length, 0, 'not "the agent has nothing open"');
const agentMore = agentCard.byClass('ov-more')[0].byTag('a')[0];
assert.match(agentMore.getAttribute('href'), /\/todos\?owner=agent$/);
assert.match(node.byClass('ov-waiting')[0].byClass('ov-more')[0].byTag('a')[0].getAttribute('href'), /\/todos\?owner=user$/);

// The Runs card: no link while the header's Runs link is hidden; its href when shown.
const runsGo = (n) => n.byClass('ov-sys-runs')[0].byClass('ov-go');
dom.ids.runsLink.setAttribute('hidden', '');
assert.equal(runsGo(await render(payloads({items: [], user: 0, agent: 0}))).length, 0);
dom.ids.runsLink.removeAttribute('hidden');
dom.ids.runsLink.setAttribute('href', '../runs/index.html?lang=zh');
assert.equal(runsGo(await render(payloads({items: [], user: 0, agent: 0})))[0].getAttribute('href'), '../runs/index.html?lang=zh');

// A waiting blueprint proposal in the methodology queue links to the Blueprint page.
const blueprintData = payloads({items: [], user: 0, agent: 0});
blueprintData['/projects/mockid/home'].data.methodology = {
  count: 1, topics: [],
  queue: {count: 1, blueprintProposals: 1, rulingTexts: 0, openDecisions: 0, reviewDecisions: 0},
};
blueprintData['/projects/mockid/methodology'] = {data: {queue: {items: [
  {queueKind: 'blueprint-proposal', id: 'blueprint', title: 'Invented waiting blueprint.',
    revision: 2, versionId: 9, proposedBy: 'agent:test-model', reason: 'Invented waiting blueprint.'},
]}}};
node = await render(blueprintData);
const blueprintRow = node.byClass('ov-waiting')[0].byClass('ov-row').find((r) => r.textContent.includes('Blueprint'));
assert.ok(blueprintRow, 'the waiting blueprint proposal is listed on the overview');
const blueprintLink = blueprintRow.byClass('ov-row-id')[0].byTag('a')[0];
assert.equal(blueprintLink.getAttribute('href'), '#/p/mockid/methodology/blueprint');
assert.ok(blueprintLink.textContent.includes('2'));
assert.ok(blueprintRow.textContent.includes('Invented waiting blueprint.'));
assert.equal(count(node, 'waiting'), '1');

// The CSP refuses style attributes.
walk(node, (n) => { if (n.nodeType === 1) assert.equal(n.getAttribute('style'), null); });
console.log('ok');
