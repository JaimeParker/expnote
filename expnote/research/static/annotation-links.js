// Annotation workflow v2, phase D (docs/design/annotation-workflow-v2.md §D):
// research-object actions from a published methodology thread.
//
// `mountAnnotationLinks({ann, card, data, adapter, write, reload, onToast})`
// is called once per published card (by annotation-activity.js, which
// tolerates this module's absence). It mounts compact controls outside
// the folded thread body: create or link a pending decision (DSN-...),
// create or link a plan, and request a revision or research through the
// existing per-item batch mechanism. Every action first shows an
// editable preview carrying the original quote, document version and
// source; only the explicit Confirm button writes. The write records one
// `linked` outcome on the original annotation (POST
// `annotations/{id}/link`, see annotation_links.perform) and never
// changes the thread's status or settles it.
//
// Each confirmation carries a requestId generated when its preview
// opens and kept across retries of that same confirmation, so a double
// click or a timeout retry creates nothing twice (the server dedupes by
// it). Strings are local to this module (en / zh / mixed) so no shared
// catalog has to change for D3.
import { docLabel, h } from '/research/ui.js';
import { formatError, getLang, onLangChange } from '/research/i18n-research.js';

const STRINGS = {
  en: {
    createDecision: 'New pending DSN',
    linkDecision: 'Link existing DSN',
    createPlan: 'New plan',
    linkPlan: 'Link plan',
    requestRevision: 'Request revision',
    requestResearch: 'Request research',
    linked: 'Linked',
    title: 'Title',
    question: 'Question',
    optionA: 'Option A',
    optionB: 'Option B',
    optionADefault: 'Proceed as described',
    optionBDefault: 'Do not proceed yet',
    targetId: 'Decision id (DSN-...)',
    planId: 'Plan id (PLAN-...)',
    planTitle: 'Plan title',
    body: 'Request text',
    note: 'Note (optional)',
    confirm: 'Confirm',
    cancel: 'Cancel',
    hint: 'The original thread stays open; this only records the link.',
    quote: 'Quote',
    document: 'Document',
    section: 'Section',
    thread: 'Thread',
    createdDecision: 'Created {id}',
    linkedDecision: 'Linked {id}',
    createdPlan: 'Created and linked {id}',
    linkedPlan: 'Linked {id}',
    requestedRevision: 'Revision requested — in the agent inbox',
    requestedResearch: 'Research requested — in the agent inbox',
    reviseText: 'Please revise the quoted passage.\n\n{source}',
    researchText: 'Please research the quoted passage.\n\n{source}',
    pendingDecisionGroup: 'Pending decision (DSN)',
    pendingDecisionHint: 'Save a question for a later choice. This thread stays open.',
    planGroup: 'Plan',
    planHint: 'Create a new plan or link an existing one for follow-up work.',
    agentGroup: 'Hand to the agent',
    agentHint: 'Asks the agent to revise or research this passage. The original thread stays open.',
  },
  zh: {
    createDecision: '新建待决 DSN',
    linkDecision: '关联已有 DSN',
    createPlan: '新建 Plan',
    linkPlan: '关联 Plan',
    requestRevision: '请求改写',
    requestResearch: '请求调研',
    linked: '已关联',
    title: '标题',
    question: '问题',
    optionA: '选项 A',
    optionB: '选项 B',
    optionADefault: '按所述进行',
    optionBDefault: '暂不进行',
    targetId: '决策编号（DSN-…）',
    planId: 'Plan 编号（PLAN-…）',
    planTitle: 'Plan 标题',
    body: '请求文字',
    note: '备注（可选）',
    confirm: '确认',
    cancel: '取消',
    hint: '原线程保持打开；此处仅记录关联，不结清原问题。',
    quote: '引文',
    document: '文档',
    section: '章节',
    thread: '原批注',
    createdDecision: '已创建 {id}',
    linkedDecision: '已关联 {id}',
    createdPlan: '已创建并关联 {id}',
    linkedPlan: '已关联 {id}',
    requestedRevision: '已请求改写——已送入 agent 收件箱',
    requestedResearch: '已请求调研——已送入 agent 收件箱',
    reviseText: '请改写下面的引文段落。\n\n{source}',
    researchText: '请调研下面的引文内容。\n\n{source}',
    pendingDecisionGroup: '待决决策（DSN）',
    pendingDecisionHint: '保留问题和选项，稍后再决定。原批注保持打开。',
    planGroup: 'Plan',
    planHint: '新建 Plan 或关联已有 Plan，以便后续工作。',
    agentGroup: '交给 agent',
    agentHint: '请 agent 改写或调研这段内容；原线程保持打开。',
  },
  mixed: {
    createDecision: 'New 待决 DSN',
    linkDecision: 'Link 待决 DSN',
    createPlan: 'New Plan',
    linkPlan: 'Link Plan',
    requestRevision: 'Request 改写',
    requestResearch: 'Request 调研',
    linked: 'Linked 已关联',
    title: '标题 Title',
    question: '问题 Question',
    optionA: 'Option A 选项',
    optionB: 'Option B 选项',
    optionADefault: 'Proceed 按所述进行',
    optionBDefault: 'Not yet 暂不进行',
    targetId: 'Decision id 决策编号 (DSN-...)',
    planId: 'Plan id 编号 (PLAN-...)',
    planTitle: 'Plan title 标题',
    body: 'Request text 请求文字',
    note: 'Note 备注 (optional 可选)',
    confirm: 'Confirm 确认',
    cancel: 'Cancel 取消',
    hint: '原线程保持打开；this only records the link 只记录关联。',
    quote: 'Quote 引文',
    document: 'Document 文档',
    section: 'Section 章节',
    thread: 'Thread 原批注',
    createdDecision: 'Created 已创建 {id}',
    linkedDecision: 'Linked 已关联 {id}',
    createdPlan: 'Created and linked 已创建并关联 {id}',
    linkedPlan: 'Linked 已关联 {id}',
    requestedRevision: 'Revision requested 已请求改写 — in the agent inbox',
    requestedResearch: 'Research requested 已请求调研 — in the agent inbox',
    reviseText: 'Please revise 改写 the quoted passage 引文段落.\n\n{source}',
    researchText: 'Please research 调研 the quoted passage 引文内容.\n\n{source}',
    pendingDecisionGroup: 'Pending 待决 DSN',
    pendingDecisionHint: '保留问题和选项，稍后再决定。原批注保持打开。',
    planGroup: 'Plan',
    planHint: 'New or link a Plan 新建或关联 Plan。',
    agentGroup: 'Hand to agent 交给 agent',
    agentHint: '请 agent 改写或调研；原线程保持打开。',
  },
};

function lang() {
  try {
    const value = typeof getLang === 'function' ? getLang() : null;
    if (value && STRINGS[value]) return value;
  } catch { /* headless: fall through to en */ }
  return 'en';
}
function L(key, params = {}) {
  const table = STRINGS[lang()] || STRINGS.en;
  let text = table[key] ?? STRINGS.en[key] ?? key;
  for (const [name, value] of Object.entries(params || {})) {
    text = text.split(`{${name}}`).join(String(value ?? ''));
  }
  return text;
}

// ---- pure helpers (the contract the tests pin) ------------------------------

const SETTLED = ['settled', 'dismissed'];
export function isSettledStatus(ann) {
  return SETTLED.includes(ann?.status);
}
// The actions a card offers (server mirrors this in annotation_links):
// published and unarchived only; a settled thread keeps only its
// backlinks; revision/research need a document and are never offered
// for a record-only note or where batches are unsupported.
export function linkActionsFor(ann, adapter = null, data = null) {
  if (!ann?.doc_id || ann.category === 'note' || ann.visibility !== 'published' || ann.archived) return [];
  const actions = [];
  if (!isSettledStatus(ann)) actions.push('create-decision', 'link-decision', 'create-plan', 'link-plan');
  const batches = adapter?.features?.batches ?? data?.capabilities?.batches;
  if (!isSettledStatus(ann) && ann.doc_id && ann.category !== 'note' && batches !== false) {
    actions.push('request-revision', 'request-research');
  }
  return actions;
}
export function linkedTargets(ann) {
  const seen = new Set();
  const targets = [];
  for (const outcome of Array.isArray(ann?.outcomes) ? ann.outcomes : []) {
    if (!outcome || outcome.kind !== 'linked') continue;
    for (const key of ['recordId', 'planId']) {
      const value = outcome.target?.[key];
      if (value && !seen.has(`${key}:${value}`)) {
        seen.add(`${key}:${value}`);
        targets.push({ key, value });
      }
    }
  }
  return targets;
}
function oneLine(text, limit = 500) {
  const flat = String(text ?? '').replace(/\s+/g, ' ').trim();
  return flat.length > limit ? `${flat.slice(0, limit).trimEnd()}…` : flat;
}
export function sourcePreviewText(ann, data = null) {
  const anchor = ann?.anchor || {};
  const section = Array.isArray(anchor.sectionPath) ? anchor.sectionPath.join(' › ') : '';
  const lines = [];
  const quote = oneLine(anchor.exact || anchor.text || '');
  if (quote) lines.push(`${L('quote')}: ${quote}`);
  // A page of a plan is named by its own id, never by its stored DOC number.
  const docId = data?.pageLabel || docLabel(ann?.doc_id || data?.doc_id);
  const version = ann?.version_seq ?? ann?.versionSeq ?? data?.versionSeq ?? null;
  if (docId) lines.push(`${L('document')}: ${docId}${version !== null && version !== undefined ? ` v${version}` : ''}`);
  if (section) lines.push(`${L('section')}: ${section}`);
  lines.push(`${L('thread')}: ${(data?.pageLabel ? null : ann?.address) || ann?.label || ann?.id || ''} — ${oneLine(ann?.body || '')}`);
  return lines.join('\n');
}
export function defaultRequestText(ann, data = null, intent = 'revision') {
  const template = intent === 'research' ? L('researchText') : L('reviseText');
  return template.replace('{source}', sourcePreviewText(ann, data));
}
// Match newnote.BAD_NAME_CHARS for the suggested filename only. Leave
// room for the plan id and template, even when the title is multibyte.
function suggestedPlanTitle(body) {
  const clean = oneLine(body.replace(/[/\\:*?"<>|#^\[\]\x00-\x1f]/g, ' '), 120);
  const encoder = new TextEncoder();
  let title = '';
  for (const char of clean) {
    if (encoder.encode(title + char).length > 180) break;
    title += char;
  }
  return title.trim() || 'Plan';
}
function newRequestId() {
  try {
    if (typeof globalThis.crypto?.randomUUID === 'function') return globalThis.crypto.randomUUID();
  } catch { /* fall through */ }
  return `link-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
}
function supportsHidden(el) {
  return el && typeof el === 'object';
}

// ---- the mount --------------------------------------------------------------

const ACTION_LABEL = {
  'create-decision': 'createDecision',
  'link-decision': 'linkDecision',
  'create-plan': 'createPlan',
  'link-plan': 'linkPlan',
  'request-revision': 'requestRevision',
  'request-research': 'requestResearch',
};
// Actions are grouped by intent, never piled into one row: a pending
// DSN leaves a question open (it records no conclusion — that is the
// annotator's Decide), a Plan is follow-up work, and revision/research
// hand the passage to the agent. The preview hint repeats the group's
// explanation for the chosen action.
const LINK_GROUPS = [
  ['pending-decision', ['create-decision', 'link-decision'], 'pendingDecisionGroup', 'pendingDecisionHint'],
  ['plan', ['create-plan', 'link-plan'], 'planGroup', 'planHint'],
  ['agent', ['request-revision', 'request-research'], 'agentGroup', 'agentHint'],
];
const HINT_FOR = {
  'create-decision': 'pendingDecisionHint',
  'link-decision': 'pendingDecisionHint',
  'create-plan': 'planHint',
  'link-plan': 'planHint',
  'request-revision': 'agentHint',
  'request-research': 'agentHint',
};
const TOAST_FOR = {
  'create-decision': (r) => L('createdDecision', { id: r?.decisionId || r?.outcome?.target?.recordId || '' }),
  'link-decision': (r) => L('linkedDecision', { id: r?.decisionId || r?.outcome?.target?.recordId || '' }),
  'create-plan': (r) => L('createdPlan', { id: r?.planId || r?.outcome?.target?.planId || '' }),
  'link-plan': (r) => L('linkedPlan', { id: r?.planId || r?.outcome?.target?.planId || '' }),
  'request-revision': () => L('requestedRevision'),
  'request-research': () => L('requestedResearch'),
};

export function mountAnnotationLinks(ctx) {
  const { ann, card, data, adapter, write, reload, onToast } = ctx || {};
  if (!ann || !card || typeof write !== 'function') return null;
  const existing = typeof card.querySelectorAll === 'function'
    ? [...card.querySelectorAll('.annotation-links')][0]
    : (typeof card.byClass === 'function' ? card.byClass('annotation-links')[0] : null);
  if (existing) return existing;
  const actions = linkActionsFor(ann, adapter, data);
  const targets = linkedTargets(ann);
  if (!actions.length && !targets.length) return null;

  const updaters = [];
  const label = (el, key, params = {}, prop = 'text') => {
    const apply = () => {
      const value = L(key, params);
      if (prop === 'text') el.textContent = value;
      else el.setAttribute?.(prop, value);
    };
    apply();
    updaters.push(apply);
    return el;
  };
  if (ctx.signal && typeof onLangChange === 'function') {
    const dispose = onLangChange(() => updaters.forEach((fn) => fn()));
    ctx.signal.addEventListener('abort', dispose, { once: true });
  }

  const node = h('div', { class: 'annotation-links', 'data-ann-id': ann.id || null });
  if (targets.length) {
    const row = h('p', { class: 'annotation-links-backlinks small' });
    const linkedLabel = h('span', { class: 'annotation-links-linked-label' });
    label(linkedLabel, 'linked');
    row.append(linkedLabel);
    row.append(document.createTextNode ? document.createTextNode(': ') : ': ');
    for (const target of targets) {
      row.append(h('span', { class: 'chip num annotation-links-backlink', 'data-target': target.value }, target.value));
    }
    node.append(row);
  }

  const preview = h('div', { class: 'annotation-links-preview', hidden: true });
  const errorLine = h('p', { class: 'annotation-links-error small', role: 'alert', hidden: true });
  let current = null;
  const setHidden = (el, hide) => {
    if (!supportsHidden(el)) return;
    el.hidden = Boolean(hide);
    if (hide) el.setAttribute?.('hidden', '');
    else el.removeAttribute?.('hidden');
  };
  const showError = (error) => {
    let message = '';
    try { message = formatError(error)?.message || error?.message || String(error); }
    catch { message = error?.message || String(error); }
    errorLine.textContent = message;
    setHidden(errorLine, false);
  };

  const field = (key, { textarea = false, value = '', placeholderKey = null } = {}) => {
    const input = h(textarea ? 'textarea' : 'input', { class: 'annotation-links-input' });
    input.value = value;
    if (placeholderKey) label(input, placeholderKey, {}, 'placeholder');
    const wrap = h('label', { class: 'field annotation-links-field' });
    const caption = h('span', null);
    label(caption, key);
    wrap.append(caption, input);
    return { wrap, input };
  };

  const openPreview = (action) => {
    // One preview at a time; a fresh requestId per opening, kept across
    // retries of this confirmation until it lands.
    if (current?.busy) return;
    preview.textContent = '';
    setHidden(errorLine, true);
    const heading = h('h4', { class: 'annotation-links-preview-heading' });
    label(heading, ACTION_LABEL[action]);
    const source = h('p', { class: 'annotation-links-source small' }, sourcePreviewText(ann, data));
    const hint = h('p', { class: 'annotation-links-hint muted small' });
    label(hint, HINT_FOR[action] || 'hint');
    preview.append(heading, source, hint);
    const fields = {};
    const add = (name, spec) => { fields[name] = field(...spec); preview.append(fields[name].wrap); };
    const firstLine = oneLine(ann.body || '', 120);
    if (action === 'create-decision') {
      add('title', ['title', { value: firstLine }]);
      add('question', ['question', { textarea: true, value: String(ann.body || '') }]);
      add('optionA', ['optionA', { value: L('optionADefault') }]);
      add('optionB', ['optionB', { value: L('optionBDefault') }]);
    } else if (action === 'link-decision') {
      add('targetId', ['targetId', { placeholderKey: 'targetId' }]);
    } else if (action === 'create-plan') {
      add('planId', ['planId', { placeholderKey: 'planId' }]);
      add('planTitle', ['planTitle', { value: suggestedPlanTitle(String(ann.body || '')) }]);
    } else if (action === 'link-plan') {
      add('planId', ['planId', { placeholderKey: 'planId' }]);
    } else {
      const intent = action === 'request-research' ? 'research' : 'revision';
      add('body', ['body', { textarea: true, value: defaultRequestText(ann, data, intent) }]);
    }
    add('note', ['note', { placeholderKey: 'note' }]);

    const confirmBtn = h('button', { type: 'button', class: 'btn primary small annotation-links-confirm' });
    label(confirmBtn, 'confirm');
    const cancelBtn = h('button', { type: 'button', class: 'btn small annotation-links-cancel' });
    label(cancelBtn, 'cancel');
    cancelBtn.addEventListener?.('click', () => {
      if (current?.busy) return;
      current = null;
      setHidden(preview, true);
    });
    confirmBtn.addEventListener?.('click', () => { void confirm(); });
    preview.append(errorLine,
      h('div', { class: 'actions annotation-links-preview-actions' }, confirmBtn, cancelBtn));
    setHidden(preview, false);
    current = { action, requestId: newRequestId(), fields, confirmBtn, busy: false };
  };

  for (const [groupKey, groupActions, groupTitleKey, groupHintKey] of LINK_GROUPS) {
    const inGroup = actions.filter(action => groupActions.includes(action));
    if (!inGroup.length) continue;
    const groupEl = h('div', { class: 'annotation-links-group', 'data-group': groupKey });
    const groupTitle = h('span', { class: 'annotation-links-group-title' });
    label(groupTitle, groupTitleKey);
    const groupHint = h('p', { class: 'annotation-links-group-hint muted small' });
    label(groupHint, groupHintKey);
    const row = h('div', { class: 'annotation-links-actions' });
    for (const action of inGroup) {
      const btn = h('button', {
        type: 'button',
        class: `btn small ghost annotation-links-action annotation-links-${action}`,
        'data-action': action,
      });
      label(btn, ACTION_LABEL[action]);
      btn.addEventListener?.('click', () => openPreview(action));
      row.append(btn);
    }
    groupEl.append(groupTitle, groupHint, row);
    node.append(groupEl);
  }
  node.append(preview);

  const payloadFor = (pending) => {
    const { action, requestId, fields } = pending;
    const value = (name) => String(fields[name]?.input?.value ?? '').trim();
    const payload = { action, requestId };
    if (typeof ann.version === 'number') payload.expectedVersion = ann.version;
    if (value('note')) payload.note = value('note');
    if (action === 'create-decision') {
      payload.title = value('title');
      payload.question = value('question');
      payload.options = [
        { label: 'A', text: value('optionA') },
        { label: 'B', text: value('optionB') },
      ];
    } else if (action === 'link-decision') {
      payload.targetId = value('targetId');
    } else if (action === 'create-plan') {
      payload.planId = value('planId');
      payload.planTitle = value('planTitle');
    } else if (action === 'link-plan') {
      payload.planId = value('planId');
    } else {
      payload.body = value('body');
    }
    return payload;
  };

  const confirm = async () => {
    if (!current || current.busy) return;
    const pending = current;
    pending.busy = true;
    pending.confirmBtn.setAttribute?.('disabled', '');
    setHidden(errorLine, true);
    let path = `annotations/${ann.id}/link`;
    try {
      if (typeof adapter?.annPath === 'function') path = adapter.annPath(ann, 'link');
    } catch { /* the default path stands */ }
    try {
      const result = await write(path, payloadFor(pending), 'POST');
      const data2 = result?.data ?? result;
      onToast?.(TOAST_FOR[pending.action](data2));
      current = null;
      setHidden(preview, true);
      try { await reload?.(); } catch { /* the write landed; the toast already said so */ }
    } catch (error) {
      showError(error);
    } finally {
      pending.busy = false;
      pending.confirmBtn.removeAttribute?.('disabled');
    }
  };

  // The annotator's published redesign gives the low-frequency link
  // actions a slot inside its More panel; bare cards (and older trees)
  // keep the folded-thread mount.
  const slot = card.querySelector?.('.annotation-more-links')
    || (typeof card.byClass === 'function' ? card.byClass('annotation-more-links')[0] : null)
    || null;
  const thread = card.querySelector?.('.annotation-thread-body');
  (slot || thread || card).append(node);
  return node;
}
