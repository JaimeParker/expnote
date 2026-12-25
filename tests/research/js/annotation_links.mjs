// Frontend D3 of the annotation workflow v2 (docs/design/annotation-workflow-v2.md §D):
// research-object actions on a published methodology card — create/link a
// pending DSN, create/link a plan, request a revision/research — each
// behind an editable preview carrying quote/version/source, confirming
// explicitly, retrying with the same requestId, and never touching the
// original thread. Localized in en / zh / mixed.
import assert from 'node:assert/strict';
import {Element_, installDom} from './dom_shim.mjs';

const dom = installDom();
globalThis.MutationObserver = class { observe() {} disconnect() {} };
const settle = async (n = 8) => { for (let i = 0; i < n; i++) await new Promise(r => setTimeout(r, 0)); };
const {setLang} = await import('/research/i18n-research.js');
const {mountAnnotationLinks, linkActionsFor, linkedTargets, sourcePreviewText} =
  await import('/research/annotation-links.js');

const ann = (over = {}) => ({
  id: 'ANN-1', label: 'ANN-1', kind: 'comment', status: 'open', version: 4,
  visibility: 'published', origin: 'ui', body: 'Does this hold under large noise?',
  doc_id: 'DOC-1', version_seq: 2, category: 'read', intent: 'question',
  anchor: {exact: 'the quoted bound', sectionPath: ['Results', '§2']},
  replies: [], outcomes: [], ...over,
});
const adapter = {
  features: {batches: true},
  annPath: (a, action) => `annotations/${a.id}/${action}`,
};
function mount(over = {}, {writeImpl = null, onToast = null} = {}) {
  const writes = [];
  const card = new Element_('section');
  dom.body.append(card);
  const write = writeImpl || (async (path, body, method) => { writes.push([path, body, method]); return {data: {decisionId: 'DSN-0007', planId: 'PLAN-1'}}; });
  let reloads = 0;
  const node = mountAnnotationLinks({
    ann: ann(over), card, data: {doc_id: 'DOC-1', versionSeq: 2, project_id: 'p'},
    adapter, write, reload: async () => { reloads += 1; }, onToast,
  });
  return {node, card, writes, reloads: () => reloads};
}
const button = (root, cls) => root.byClass(cls)[0];
const click = (el) => el.dispatch('click');

// ---- which controls a card offers, and only those --------------------------
{
  setLang('en');
  assert.deepEqual(linkActionsFor(ann(), adapter), [
    'create-decision', 'link-decision', 'create-plan', 'link-plan',
    'request-revision', 'request-research',
  ]);
  assert.deepEqual(linkActionsFor(ann({visibility: 'draft'}), adapter), [], 'no actions on a draft');
  assert.deepEqual(linkActionsFor(ann({archived: true}), adapter), [], 'no actions on archived history');
  assert.deepEqual(linkActionsFor(ann({status: 'settled'}), adapter), [], 'a settled thread offers no actions');
  assert.deepEqual(linkActionsFor(ann({category: 'note'}), adapter), []);
  assert.deepEqual(linkActionsFor(ann({doc_id: null}), adapter), []);
  assert.ok(sourcePreviewText(ann()).includes('the quoted bound'), 'preview carries the quote');
  assert.ok(sourcePreviewText(ann()).includes('DOC-1 v2'), 'preview carries document and version');
  assert.ok(sourcePreviewText(ann()).includes('Results › §2'), 'preview carries the section source');
  const owned = sourcePreviewText(ann(), {pageLabel: 'EV-PLAN-9A-1'});
  assert.ok(owned.includes('EV-PLAN-9A-1 v2') && !owned.includes('DOC-'), 'a page of a plan is named by its own id');
  assert.deepEqual(linkedTargets(ann({outcomes: [
    {kind: 'linked', target: {recordId: 'DSN-0001'}},
    {kind: 'answered', target: {recordId: 'DSN-0009'}},
    {kind: 'linked', target: {planId: 'PLAN-1'}},
    {kind: 'linked', target: {recordId: 'DSN-0001'}},
  ]})), [{key: 'recordId', value: 'DSN-0001'}, {key: 'planId', value: 'PLAN-1'}]);

  const {node, card} = mount();
  assert.ok(node, 'mounts on a published open card');
  assert.equal(button(node, 'annotation-links-create-decision').textContent, 'New pending DSN');
  assert.equal(button(node, 'annotation-links-request-research').textContent, 'Request research');
  // Grouped, not piled: pending DSN / Plan / hand-to-agent each get a
  // labelled group with a one-line explanation; the buttons keep their
  // classes but live in separate groups.
  {
    const groups = node.byClass('annotation-links-group');
    assert.deepEqual(groups.map(g => g.getAttribute('data-group')), ['pending-decision', 'plan', 'agent'], 'link actions grouped DSN/Plan/agent');
    const [pending, plan, agent] = groups;
    assert.ok(pending.byClass('annotation-links-create-decision').length === 1 && pending.byClass('annotation-links-link-decision').length === 1, 'pending DSN group carries create + link');
    assert.ok(plan.byClass('annotation-links-create-plan').length === 1 && plan.byClass('annotation-links-link-plan').length === 1, 'Plan group carries create + link');
    assert.ok(agent.byClass('annotation-links-request-revision').length === 1 && agent.byClass('annotation-links-request-research').length === 1, 'agent group carries revision + research');
    assert.ok(!pending.byClass('annotation-links-request-revision').length, 'agent actions are not piled into the DSN group');
    for (const g of groups) {
      assert.ok(g.byClass('annotation-links-group-title')[0]?.textContent.length > 0, 'each group is labelled');
      assert.ok(g.byClass('annotation-links-group-hint')[0]?.textContent.length > 0, 'each group explains itself');
    }
    assert.match(pending.textContent, /undecided|later/i, 'pending group says it is not a conclusion');
  }
  // Mounting twice on the same card is a no-op.
  assert.equal(mountAnnotationLinks({ann: ann(), card, data: {}, adapter, write: async () => {}}), node);
  setLang('mixed');
  console.log('applicable controls and source preview passed');
}

// ---- create-decision: editable preview, one confirmed write -----------------
{
  setLang('en');
  const toasts = [];
  const {node, writes} = mount({}, {onToast: (m) => toasts.push(m)});
  click(button(node, 'annotation-links-create-decision'));
  await settle();
  const preview = button(node, 'annotation-links-preview');
  assert.equal(preview.hidden, false, 'the preview opens');
  assert.ok(preview.textContent.includes('the quoted bound'), 'preview shows the quote');
  assert.ok(preview.textContent.includes('DOC-1 v2'), 'preview shows version/source');
  const inputs = preview.byClass('annotation-links-input');
  assert.equal(inputs.length, 5, 'title, question, two options and note are editable');
  assert.equal(inputs[0].value, 'Does this hold under large noise?');
  inputs[0].value = 'Noise bound?';
  inputs[1].value = 'Does the bound hold at large noise?';
  inputs[2].value = 'Yes, it holds.';
  inputs[3].value = 'No, it needs a caveat.';
  // Confirming twice while in flight writes once, with one requestId.
  const confirmBtn = button(preview, 'annotation-links-confirm');
  click(confirmBtn);
  click(confirmBtn);
  await settle();
  assert.equal(writes.length, 1, 'a double confirm writes once');
  const [path, body, method] = writes[0];
  assert.equal(path, 'annotations/ANN-1/link');
  assert.equal(method, 'POST');
  assert.equal(body.action, 'create-decision');
  assert.match(body.requestId, /^[A-Za-z0-9][A-Za-z0-9._-]{7,63}$/);
  assert.equal(body.expectedVersion, 4);
  assert.equal(body.title, 'Noise bound?');
  assert.deepEqual(body.options, [
    {label: 'A', text: 'Yes, it holds.'},
    {label: 'B', text: 'No, it needs a caveat.'},
  ]);
  assert.deepEqual(toasts, ['Created DSN-0007'], 'toast fires after the write lands');
  assert.equal(preview.hidden, true, 'the preview closes on success');
  setLang('mixed');
  console.log('create-decision preview and single-flight confirm passed');
}

// ---- request-revision: default text carries the source; failure retries -----
{
  setLang('en');
  const writes = [];
  let fail = true;
  const {node} = mount({}, {writeImpl: async (path, body, method) => {
    writes.push([path, body, method]);
    if (fail) throw new Error('timed out');
    return {data: {requestAnnotationId: 'ANN-9'}};
  }});
  click(button(node, 'annotation-links-request-revision'));
  await settle();
  const preview = button(node, 'annotation-links-preview');
  const bodyInput = preview.byClass('annotation-links-input')[0];
  assert.match(bodyInput.value, /revise the quoted passage/);
  assert.ok(bodyInput.value.includes('the quoted bound'), 'request text carries the quote');
  assert.ok(bodyInput.value.includes('DOC-1 v2'), 'request text carries the version');
  const confirmBtn = button(preview, 'annotation-links-confirm');
  click(confirmBtn);
  await settle();
  assert.equal(writes.length, 1);
  assert.equal(writes[0][1].action, 'request-revision');
  assert.equal(preview.hidden, false, 'a failed confirm keeps the preview open');
  assert.ok(button(preview, 'annotation-links-error').textContent.includes('timed out'),
    'the failure is shown in the preview');
  const firstRequestId = writes[0][1].requestId;
  fail = false;
  click(confirmBtn);
  await settle();
  assert.equal(writes.length, 2, 'the retry writes again');
  assert.equal(writes[1][1].requestId, firstRequestId,
    'a retry of the same confirmation keeps its requestId (server dedupes)');
  setLang('mixed');
  console.log('request-revision preview, failure state and retry identity passed');
}

// ---- link-plan fields; zh and mixed labels ----------------------------------
{
  setLang('zh');
  const {node, writes} = mount();
  assert.equal(button(node, 'annotation-links-link-plan').textContent, '关联 Plan');
  assert.equal(button(node, 'annotation-links-request-revision').textContent, '请求改写');
  click(button(node, 'annotation-links-link-plan'));
  await settle();
  const preview = button(node, 'annotation-links-preview');
  const planInput = preview.byClass('annotation-links-input')[0];
  planInput.value = 'PLAN-1';
  click(button(preview, 'annotation-links-confirm'));
  await settle();
  assert.equal(writes[0][1].action, 'link-plan');
  assert.equal(writes[0][1].planId, 'PLAN-1');

  setLang('mixed');
  const second = mount();
  assert.equal(button(second.node, 'annotation-links-create-plan').textContent, 'New Plan');
  assert.equal(button(second.node, 'annotation-links-request-research').textContent, 'Request 调研');
  setLang('en');
  console.log('link-plan payload and zh/mixed labels passed');
}

// ---- published cards mount the actions inside the annotator's More panel --
{
  setLang('en');
  const slot = new Element_('div');
  slot.setAttribute('class', 'annotation-more-links');
  const morePanel = new Element_('div');
  morePanel.setAttribute('class', 'annotation-card-actions annotation-card-more');
  morePanel.setAttribute('hidden', '');
  morePanel.append(slot);
  const threadBody = new Element_('div');
  threadBody.setAttribute('class', 'annotation-thread-body');
  const card = new Element_('section');
  card.append(morePanel, threadBody);
  dom.body.append(card);
  const node = mountAnnotationLinks({
    ann: ann(), card, data: {doc_id: 'DOC-1', versionSeq: 2, project_id: 'p'},
    adapter, write: async () => ({data: {}}), reload: async () => {}, onToast: () => {},
  });
  assert.ok(node);
  assert.equal(node.parentNode, slot, 'link actions live in the More panel slot, not the folded thread');
  assert.equal(threadBody.byClass('annotation-links').length, 0);
  click(button(node, 'annotation-links-create-plan'));
  assert.equal(button(node, 'annotation-links-preview').hidden, false, 'the preview opens inside More');
  console.log('link actions mount inside the More panel passed');
}

// ---- settled threads show backlinks only ------------------------------------
{
  setLang('en');
  const {node} = mount({
    status: 'settled',
    outcomes: [{kind: 'linked', target: {recordId: 'DSN-0003'}}],
  });
  assert.ok(button(node, 'annotation-links-backlink'), 'backlink is shown');
  assert.equal(button(node, 'annotation-links-backlink').textContent, 'DSN-0003');
  assert.equal(node.byClass('annotation-links-action').length, 0, 'no actions on a settled thread');
  const bare = mount({status: 'settled', outcomes: []});
  assert.equal(bare.node, null, 'a settled thread with no links mounts nothing');
  const draft = mount({visibility: 'draft'});
  assert.equal(draft.node, null, 'a draft mounts nothing');
  console.log('settled backlinks-only and empty mounts passed');
}

{
  const body = 'Current version question: why is the noise bound still informal here?';
  const {node, writes} = mount({body});
  click(button(node, 'annotation-links-create-plan'));
  const preview = button(node, 'annotation-links-preview');
  const [id, title] = preview.byClass('annotation-links-input');
  assert.equal(title.value, 'Current version question why is the noise bound still informal here');
  assert.ok(preview.textContent.includes(body));
  id.value = 'PLAN-903A';
  click(button(preview, 'annotation-links-confirm'));
  await settle();
  assert.equal(writes[0][1].planTitle, title.value);
}
for (const body of ['?/#[]:*', '研究方向'.repeat(50)]) {
  const {node} = mount({body});
  click(button(node, 'annotation-links-create-plan'));
  const title = node.byClass('annotation-links-input')[1].value;
  assert.ok(title && !/[?/#:*]/.test(title));
  assert.ok(Buffer.byteLength(title) <= 180);
}
