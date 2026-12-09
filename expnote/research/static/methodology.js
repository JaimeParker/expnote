// The methodology pages (spec 6.1-6.4): the project's methodology page, a record's own
// page (`#/p/<p>/m/<id>`) and a registered markdown source, read from
// `/api/research/projects/{p}/methodology`. Every act on a card sends what the card
// showed (`shown`); when the server finds the card stale (409) the page says so and
// reloads its data. Nothing is ever sent again on its own.
import {h, chip, clear, emptyState, holdCard, pageHead, panel, pressedButton, prose, route, table} from '/research/ui.js';
import {mathNodes, renderMath} from '/research/math.js';
import {toast} from '/research/actions.js';

const enc = encodeURIComponent;
const apiBase = p => `/projects/${enc(p)}/methodology`;
const words = value => mathNodes(String(value ?? ''));
const para = (value, className) => h('p', {class: className || null}, words(value));
const day = iso => (iso ? String(iso).slice(0, 10) : '');
// Text as compared for "did the user change it": line ends as `\n`, outer spaces dropped.
export const plainText = text => String(text ?? '').replace(/\r\n?/g, '\n').trim();
// What a field holds now: its value, else what it was built with (a text area's text).
export const fieldValue = el => String(el.value ?? el.getAttribute?.('value') ?? el.textContent ?? '');

function notify(message, options) {
  try { toast(message, options); } catch { /* headless test shim */ }
}

export const SET_TITLES = {subject: 'Subject · 研究对象', constraints: 'Constraints · 约束', 'main-line': 'Main line · 主线', evaluation: 'Evaluation · 评估'};
const SOURCE_KINDS = {'plan-material': 'plan', document: 'document', markdown: 'markdown', zotero: 'Zotero', obsidian: 'Obsidian'};
const SOURCE_STATES = {changed: '目标已改动', missing: '找不到'};
const TEXT_ACTIONS = {create: '提议', amend: '提议改为', retire: '提议停用'};

// An id, or a linked record as the trace gives it ({id, kind, status}).
export const idLink = (project, ref) => {
  const id = ref && typeof ref === 'object' ? ref.id : ref;
  return id ? h('a', {class: 'num m-id', href: route.methodologyRecord(project, id)}, id) : null;
};
const idLinks = (project, ids) => (ids || []).map((id, i) => [i ? '、' : null, idLink(project, id)]);

// ---- shared pieces --------------------------------------------------------------------------

// The link a source opens (3.8): a markdown source opens in this page's viewer; every
// other kind keeps the link the server gives (a page route or zotero:/obsidian:).
export function sourceHref(project, source) {
  const url = String(source.url || '');
  const markdown = /\/methodology\/sources\/([0-9]+)\/view$/.exec(url);
  if (source.kind === 'markdown' && markdown) return route.methodologySource(project, markdown[1]);
  return url || null;
}

// One line per source: kind, title, anchor, the link; `changed` and `missing` are said,
// `unchecked` (Zotero) and `ok` show no state.
export function sourceList(project, sources) {
  if (!Array.isArray(sources) || !sources.length) return null;
  return h('ul', {class: 'm-sources'}, sources.map(s => {
    const href = sourceHref(project, s);
    const label = s.title || s.target || `#${s.ref}`;
    return h('li', {class: 'm-source', 'data-source': String(s.ref ?? ''), 'data-kind': s.kind || ''},
      chip(s.kind === 'plan-material' && s.planPart ? `plan · ${s.planPart}` : (SOURCE_KINDS[s.kind] || s.kind), 'info'), ' ',
      href ? h('a', {href}, words(label)) : h('span', null, words(label)),
      s.kind === 'document' && s.version ? h('span', {class: 'muted small'}, ` v${s.version}`) : null,
      s.anchor ? h('span', {class: 'muted small'}, ` § ${s.anchor}`) : null,
      s.citation ? h('span', {class: 'muted small'}, ` · ${s.citation}`) : null,
      SOURCE_STATES[s.state] ? [' ', chip(SOURCE_STATES[s.state], 'warn', {'data-state': s.state})] : null,
    );
  }));
}

export const MIGRATED_HEAD = 'Migrated standing · 迁移来的 standing';

// The standing a record had in the old model, as `methodology load` carried it over
// (`user_words` of kind `migrated`, which holds no words of the user): its text as
// stored, under its own heading, never as a quote, with the archive record it points
// at. `standing` stands in when only a record's `standing` field is known.
export function migratedView(project, w, {standing = null, head = true} = {}) {
  const ref = w?.archiveRef;
  return h('div', {class: 'm-words-item m-migrated', 'data-kind': 'migrated', 'data-words': String(w?.wordsId ?? '')},
    head ? h('p', {class: 'small muted m-migrated-head'}, MIGRATED_HEAD) : null,
    para(w?.standing ?? standing ?? '', 'm-standing'),
    ref ? h('p', {class: 'small m-migrated-ref'}, '旧记录：', idLink(project, ref)) : null,
  );
}

// The user's words behind a record: the sentence verbatim, or the dialog as it was shown
// with what was picked, and what the user typed into a field; a migrated standing is
// shown as `migratedView` shows it, never as the user's own.
export function wordsView(list, project) {
  if (!Array.isArray(list) || !list.length) return null;
  return h('div', {class: 'm-words'}, list.map(w => {
    if (w.kind === 'migrated') return migratedView(project, w);
    const picked = new Set(w.selected || []);
    const shown = Array.isArray(w.shown) ? w.shown : [];
    return h('div', {class: 'm-words-item', 'data-words': String(w.wordsId ?? ''), 'data-kind': w.kind || ''},
      h('p', {class: 'small muted'}, {page: '你在页面上', quote: '你的原话', choice: '你在终端的选择'}[w.kind] || w.kind || '你的话', w.saidAt || w.recordedAt ? ` · ${day(w.saidAt || w.recordedAt)}` : ''),
      w.quote ? h('blockquote', {class: 'discussion-verbatim'}, words(w.quote)) : null,
      w.question ? para(w.question, 'small') : null,
      w.description ? para(w.description, 'small muted') : null,
      shown.length && (w.kind !== 'page' || picked.size)
        ? h('ul', {class: 'm-words-shown small'}, shown.map(o => h('li', {class: picked.has(o.label) ? 'is-picked' : o.act === 'typed' ? 'is-typed' : null},
            picked.has(o.label) ? '✓ ' : '', h('strong', null, words(o.label)), o.description ? [' — ', words(o.description)] : null,
            o.act === 'typed' && typeof o.text === 'string' ? [' — 你输入：', h('q', {class: 'm-typed'}, words(o.text))] : null)))
        : null,
    );
  }));
}

export function findingView(project, f) {
  return h('article', {class: 'm-finding', 'data-record': f.id},
    h('div', {class: 'chips'}, idLink(project, f.id), f.rel ? chip(f.rel === 'supports' ? '支持' : f.rel === 'contradicts' ? '反对' : f.rel, f.rel === 'contradicts' ? 'warn' : 'ok') : null, chip(f.grade), f.status && f.status !== 'active' ? chip(f.status, 'muted') : null),
    para(f.statement, 'm-statement'),
    f.noConsequence ? h('p', {class: 'small m-no-consequence'}, `对方法无影响：${f.noConsequence}`) : null,
    raisedLine(project, f.raisedIn),
    sourceList(project, f.sources),
  );
}

function raisedLine(project, ids) {
  return Array.isArray(ids) && ids.length ? h('p', {class: 'small muted m-raised'}, '提出于 ', idLinks(project, ids)) : null;
}

// A card's acts: post, then reload the data. A stale card (409, PAGE_STALE and the like)
// is reloaded with the server's message; any other refusal is shown as the server gave it
// and the card stays as it is.
// A card (the path without its last segment) has one request at a time: a click while
// its request is pending sends nothing.
export function actor(ctx, base, reload, flash) {
  const pending = new Set();
  const send = async (path, body, done) => {
    try {
      await ctx.post(`${base}/${path}`, body);
      flash.set({tone: 'ok', text: done});
      notify(done);
    } catch (error) {
      const text = error?.message || String(error);
      const stale = error?.status === 409;
      flash.set({tone: 'bad', code: error?.code, text, remediation: error?.remediation, stale});
      notify(text, {tone: 'bad'});
      if (!stale) return;
    }
    await reload();
  };
  return async (path, body, done) => {
    const card = path.split('/').slice(0, -1).join('/');
    if (pending.has(card)) return;
    pending.add(card);
    const release = holdCard(pressedButton());
    try {
      await send(path, body, done);
    } finally {
      pending.delete(card);
      release();
    }
  };
}

export function flashBox() {
  const box = h('div', {class: 'm-flash', 'aria-live': 'polite'});
  let current = null;
  const show = () => {
    clear(box);
    if (!current) return;
    box.setAttribute('data-tone', current.tone);
    box.append(h('p', {role: current.tone === 'bad' ? 'alert' : null},
      current.code ? h('strong', null, `${current.code}: `) : null,
      current.text,
      current.stale ? ' 页面已按当前数据重新载入，请再看一遍后再操作。' : null,
    ));
    if (current.remediation) box.append(h('p', {class: 'small muted'}, current.remediation));
  };
  return {node: box, set(value) { current = value; show(); }, clear() { current = null; show(); }};
}

// An optional sentence typed with an act (`words`), sent only when something was typed.
function wordsField(label, summary) {
  const area = h('textarea', {'aria-label': label, placeholder: '可选：写一句话，与这次操作一起记下（原样保存）'});
  const fold = h('details', {class: 'm-words-field'}, h('summary', {class: 'small'}, summary), area);
  return {node: fold, area, value: () => (fieldValue(area).trim() ? fieldValue(area) : null)};
}
const withWords = (body, field) => {
  const typed = field?.value();
  return typed === null || typed === undefined ? body : {...body, words: typed};
};

// ---- Rulings ----------------------------------------------------------------------------------

export function rulingShown(r) {
  const p = r.pending || {};
  return {textId: p.textId, action: p.action, body: p.body, reason: p.reason, proposedIn: p.proposedIn, merges: p.merges || [], text: r.text ?? null};
}

function rulingCard(project, r, act) {
  const p = r.pending;
  const field = p && !p.mergedInto ? wordsField(`Words for ${r.id}`, '写一句（可选）') : null;
  const pending = p
    ? h('div', {class: 'm-pending', 'data-text': String(p.textId), 'data-action': p.action},
        h('p', null, h('strong', null, `${TEXT_ACTIONS[p.action] || '提议'}：`), words(p.body)),
        p.reason ? h('p', {class: 'small muted'}, '理由：', words(p.reason)) : null,
        p.proposedIn ? h('p', {class: 'small muted'}, '提出于 ', idLink(project, p.proposedIn), p.proposedBy ? ` · ${p.proposedBy}` : null) : null,
        (p.merges || []).length ? h('p', {class: 'small m-merges'}, '合并：批准后一并停用 ', idLinks(project, p.merges)) : null,
        p.mergedInto
          ? h('p', {class: 'small m-merged-into', role: 'note'}, `随 ${p.mergedInto} 的合并一起批准`)
          : h('div', {class: 'm-actions'},
              h('button', {type: 'button', class: 'btn small primary', 'data-act': 'approve', onclick: () => act(`rulings/${enc(r.id)}/approve`, withWords({shown: rulingShown(r)}, field), `已批准 ${r.label || r.id} 的${TEXT_ACTIONS[p.action] || '提议'}`)}, '批准'),
              h('button', {type: 'button', class: 'btn small ghost', 'data-act': 'reject', onclick: () => act(`rulings/${enc(r.id)}/reject`, withWords({shown: rulingShown(r)}, field), `已驳回 ${r.label || r.id} 的${TEXT_ACTIONS[p.action] || '提议'}`)}, '驳回'),
            ),
        field ? field.node : null,
      )
    : null;
  return h('article', {class: `m-ruling${r.draft ? ' is-draft' : ''}${p ? ' has-pending' : ''}`, id: r.id, 'data-ruling': r.id},
    h('div', {class: 'm-ruling-head'},
      h('span', {class: 'num m-label'}, r.label || ''), ' ',
      h('strong', null, words(r.title)), ' ',
      idLink(project, r.id),
      r.draft ? chip('草案 · 未生效', 'muted') : null,
    ),
    r.text !== null && r.text !== undefined ? para(r.text, 'm-ruling-text') : null,
    pending,
  );
}

function rulingsPanel(project, rulings, act) {
  const sets = rulings?.sets || [];
  return panel('Rulings · 裁定',
    h('div', {class: 'm-rulings'},
      sets.map(set => h('section', {class: 'm-ruling-set', 'data-set': set.key},
        h('h3', null, `${set.letter} · ${SET_TITLES[set.key] || set.key}`),
        (set.rulings || []).length ? set.rulings.map(r => rulingCard(project, r, act)) : h('p', {class: 'muted small'}, '尚无。'),
      )),
    ),
    {count: rulings?.inForce ?? undefined, className: 'm-rulings-panel'},
  );
}

// ---- Decisions --------------------------------------------------------------------------------

export function decisionShown(d) {
  return {
    version: d.version,
    status: d.status,
    question: d.question,
    chosen: d.chosen ? d.chosen.label : null,
    options: (d.options || []).map(o => ({label: o.label, text: o.text})),
    willSupersede: d.willSupersede || [],
  };
}

const optionLine = o => [h('strong', null, words(o.label)), o.text ? [' — ', words(o.text)] : null];

function optionList(d) {
  return h('ol', {class: 'm-options'}, (d.options || []).map(o => h('li', {'data-option': o.label, class: d.chosen?.label === o.label ? 'is-chosen' : null},
    optionLine(o),
    o.recommended ? [' ', chip('agent 推荐，未确认', 'info')] : null,
    o.description ? para(o.description, 'small muted') : null,
  )));
}

function supersedeLine(project, d) {
  return (d.willSupersede || []).length
    ? h('p', {class: 'm-will-supersede', role: 'note'}, '回答后将取代 ', idLinks(project, d.willSupersede))
    : null;
}

function decisionContext(project, d) {
  return [
    (d.findings || []).length ? h('div', {class: 'm-findings'}, d.findings.map(f => findingView(project, f))) : null,
    (d.plans || []).length ? h('p', {class: 'small'}, '检验它的 plan：', d.plans.map((pl, i) => [i ? '、' : null, h('a', {href: route.plan(project, pl.id)}, pl.id)])) : null,
    raisedLine(project, d.raisedIn),
    sourceList(project, d.sources),
  ];
}

function decisionHead(project, d, extra) {
  return h('div', {class: 'm-decision-head'}, idLink(project, d.id), ' ', h('strong', null, words(d.title)), extra || null);
}

export function openDecision(project, d, act) {
  const field = wordsField(`Words for ${d.id}`, '写一句再选');
  const answer = o => act(`decisions/${enc(d.id)}/answer`, withWords({option: o.label, shown: decisionShown(d)}, field), `已回答 ${d.id}：${o.label}`);
  return h('article', {class: 'm-decision is-open', id: d.id, 'data-decision': d.id},
    decisionHead(project, d),
    para(d.question, 'm-question'),
    optionList(d),
    supersedeLine(project, d),
    decisionContext(project, d),
    h('div', {class: 'm-actions'}, (d.options || []).map(o => h('button', {type: 'button', class: `btn small${o.recommended ? ' primary' : ''}`, 'data-act': 'answer', 'data-option': o.label, onclick: () => answer(o)}, `选 ${o.label}`))),
    field.node,
  );
}

export function reviewDecision(project, d, act) {
  const field = wordsField(`Words for ${d.id}`, '写一句（可选）');
  const shown = () => decisionShown(d);
  const others = (d.options || []).filter(o => o.label !== d.chosen?.label);
  return h('article', {class: 'm-decision is-review', id: d.id, 'data-decision': d.id},
    decisionHead(project, d, d.decidedBy === 'agent-default' ? chip('agent 定案', 'muted') : null),
    para(d.question, 'm-question'),
    d.chosen ? h('p', {class: 'm-chosen'}, '原选项：', optionLine(d.chosen)) : null,
    (d.reviewMarks || []).map(m => h('p', {class: 'm-review-mark small', role: 'note'}, '重看原因：', words(m.reason), m.source ? [' · ', idLink(project, m.source)] : null)),
    supersedeLine(project, d),
    decisionContext(project, d),
    h('div', {class: 'm-actions'},
      h('button', {type: 'button', class: 'btn small primary', 'data-act': 'keep', onclick: () => act(`decisions/${enc(d.id)}/keep`, withWords({shown: shown()}, field), `已维持 ${d.id}`)}, '维持'),
      h('details', {class: 'm-change'}, h('summary', {class: 'btn small'}, '改选'),
        h('div', {class: 'm-actions'}, others.map(o => h('button', {type: 'button', class: 'btn small', 'data-act': 'change', 'data-option': o.label, onclick: () => act(`decisions/${enc(d.id)}/change`, withWords({option: o.label, shown: shown()}, field), `已改选 ${d.id}：${o.label}`)}, `改为 ${o.label}`))),
      ),
      h('button', {type: 'button', class: 'btn small ghost', 'data-act': 'reopen', onclick: () => act(`decisions/${enc(d.id)}/reopen`, withWords({shown: shown()}, field), `已重开 ${d.id}`)}, '重开'),
    ),
    field.node,
  );
}

function decidedDecision(project, d, act) {
  const field = wordsField(`Words for ${d.id}`, '写一句（可选）');
  return h('details', {class: 'm-decision is-decided', id: d.id, 'data-decision': d.id},
    h('summary', null, idLink(project, d.id), ' ', words(d.title), ' → ', d.chosen ? optionLine(d.chosen) : '—', d.decidedBy === 'agent-default' ? [' ', chip('agent 定案', 'muted')] : null),
    h('div', {class: 'm-decided-body'},
      para(d.question, 'm-question small'),
      d.methodRef ? h('p', {class: 'small'}, '依据的方法：', words(d.methodRef)) : null,
      d.reasons ? h('p', {class: 'small'}, '理由：', words(d.reasons)) : null,
      d.standing && !(d.words || []).some(w => w.kind === 'migrated') ? migratedView(project, null, {standing: d.standing}) : null,
      wordsView(d.words, project),
      decisionContext(project, d),
      h('div', {class: 'm-actions'}, h('button', {type: 'button', class: 'btn small ghost', 'data-act': 'reopen', onclick: () => act(`decisions/${enc(d.id)}/reopen`, withWords({shown: decisionShown(d)}, field), `已重开 ${d.id}`)}, '重开')),
      field.node,
    ),
  );
}

function decisionsPanel(project, decisions, act) {
  const parts = decisions || {};
  const open = parts.open || [], review = parts.review || [], decided = parts.decided || [], agent = parts.agentDefault || [];
  const decidedCount = decided.reduce((n, g) => n + (g.decisions || []).length, 0);
  return panel('Decisions · 决定',
    h('div', {class: 'm-decisions'},
      h('section', {class: 'm-decisions-open'}, h('h3', null, `待你决定 (${open.length})`),
        open.length ? open.map(d => openDecision(project, d, act)) : h('p', {class: 'muted small'}, '没有待你决定的 Decision。')),
      h('section', {class: 'm-decisions-review'}, h('h3', null, `待重看 (${review.length})`),
        review.length ? review.map(d => reviewDecision(project, d, act)) : h('p', {class: 'muted small'}, '没有待重看的 Decision。')),
      h('section', {class: 'm-decisions-decided'}, h('h3', null, `已定 (${decidedCount})`),
        decided.length
          ? decided.map(g => h('details', {class: 'm-decided-group', 'data-topic': g.topic || ''},
              h('summary', null, g.topic ? [words(g.title || g.topic), ' ', h('span', {class: 'muted small'}, g.topic)] : '未关联 topic', ' ', chip(String((g.decisions || []).length))),
              (g.decisions || []).map(d => decidedDecision(project, d, act))))
          : h('p', {class: 'muted small'}, '尚无。')),
      h('section', {class: 'm-decisions-agent'}, h('h3', null, `agent 定案（可重开） (${agent.length})`),
        agent.length ? agent.map(d => decidedDecision(project, d, act)) : h('p', {class: 'muted small'}, '尚无。')),
    ),
    {count: open.length + review.length || undefined, tone: open.length + review.length ? 'warn' : undefined, className: 'm-decisions-panel'},
  );
}

// ---- Questions, Risks -------------------------------------------------------------------------

export function questionItem(project, q) {
  return h('li', {id: q.id, 'data-question': q.id},
    idLink(project, q.id), ' ', words(q.text),
    raisedLine(project, q.raisedIn),
    (q.findings || []).length ? h('div', {class: 'm-findings'}, q.findings.map(f => findingView(project, f))) : null,
    sourceList(project, q.sources),
  );
}

function questionsPanel(project, questions) {
  return panel('Questions · 未决问题',
    questions.length
      ? h('ul', {class: 'm-questions'}, questions.map(q => questionItem(project, q)))
      : h('p', {class: 'muted small'}, '没有 open 的 Question。'),
    {count: questions.length, className: 'm-questions-panel'},
  );
}

function risksPanel(project, risks) {
  return panel('Risks · 风险',
    risks.length
      ? h('ul', {class: 'm-risks'}, risks.map(r => h('li', {id: r.id, 'data-risk': r.id},
          h('div', {class: 'chips'}, idLink(project, r.id), chip(r.status === 'realized' ? 'realized · 已发生' : 'open', r.status === 'realized' ? 'warn' : 'info')),
          para(r.statement, 'm-statement'),
          r.fallback ? h('p', {class: 'small'}, 'fallback：', words(r.fallback)) : null,
          r.statusNote ? h('p', {class: 'small muted'}, words(r.statusNote)) : null,
          (r.dependsOn || []).length ? h('p', {class: 'small muted'}, '依赖 ', idLinks(project, r.dependsOn)) : null,
          raisedLine(project, r.raisedIn),
          sourceList(project, r.sources),
        )))
      : h('p', {class: 'muted small'}, '没有 open 或已发生的 Risk。'),
    {count: risks.length, className: 'm-risks-panel'},
  );
}

// Plans the user asked for that no record tests or produced yet: they are no node of the map
// and sit on no other list. The request is the user's words as stored; a prediction, if
// there is one, is the agent's and says so. Read-only: no button, no act.
function requestedPlansPanel(project, plans) {
  if (!Array.isArray(plans) || !plans.length) return null;
  return panel('Plans requested by the user, not yet linked to a record · 你要求的 plan，尚未链接到记录',
    h('ul', {class: 'm-requested-plans'}, plans.map(p => h('li', {id: p.id, 'data-plan': p.id},
      h('div', {class: 'chips'}, idLink(project, p.id), p.recordedAt ? h('span', {class: 'muted small'}, ` ${day(p.recordedAt)}`) : null),
      para(p.title || p.id, 'm-statement'),
      wordsView(p.words, project),
      p.prediction
        ? h('div', {class: 'm-plan-prediction'},
            h('p', {class: 'small muted'}, `agent 记录的预测 · recorded by the agent${p.predictionBy ? ` (${p.predictionBy})` : ''}`),
            para(p.prediction, 'small'))
        : null,
    ))),
    {count: plans.length, className: 'm-requested-plans-panel'},
  );
}

function topicsPanel(project, topics) {
  return panel('Topics',
    table(['Topic', '标题', '轮次', 'Documents', 'Open 批注批次', '最近更新'], topics.map(t => [
      h('a', {class: 'num', href: route.methodologyTopic(project, t.id)}, t.id),
      h('a', {href: route.methodologyTopic(project, t.id)}, words(t.title || t.id)),
      h('span', {class: 'num'}, `${t.rounds ?? 0}${t.openRound ? ` · #${t.openRound} open` : ''}`),
      h('span', {class: 'num'}, String(t.documents ?? 0)),
      h('span', {class: 'num'}, String(t.openBatches ?? 0), t.uninstructedBatches ? h('span', {class: 'muted small'}, ` · ${t.uninstructedBatches} 尚无指示`) : null),
      h('span', {class: 'date'}, day(t.updated) || '—'),
    ]), {className: 'm-topics-table', empty: '尚无 topic。'}),
    {count: topics.length, className: 'm-topics-panel'},
  );
}

// ---- Working agreements and the glossary (spec 6.2 item 7, 15 A12) -----------------------

const PROPOSED_MARK = () => chip('agent 提出，未生效', 'warn', {'data-mark': 'proposed'});

function agreementItem(project, a, act) {
  const shown = {status: a.status, text: a.text, note: a.note ?? ''};
  const proposed = a.status === 'proposed';
  return h('li', {class: `m-agreement${proposed ? ' is-proposed' : ''}`, 'data-agreement': a.id},
    h('div', {class: 'chips'}, h('span', {class: 'num'}, a.id), proposed ? PROPOSED_MARK() : chip('生效', 'ok')),
    para(a.text),
    a.note ? h('p', {class: 'small muted'}, words(a.note)) : null,
    wordsView(a.words, project),
    h('div', {class: 'm-actions'}, proposed
      ? [
          h('button', {type: 'button', class: 'btn small primary', 'data-act': 'approve', onclick: () => act(`agreements/${enc(a.id)}/approve`, {shown}, `已同意 ${a.id}`)}, '同意'),
          h('button', {type: 'button', class: 'btn small ghost', 'data-act': 'reject', onclick: () => act(`agreements/${enc(a.id)}/retire`, {shown}, `已驳回 ${a.id}`)}, '驳回'),
        ]
      : h('button', {type: 'button', class: 'btn small ghost', 'data-act': 'retire', onclick: () => act(`agreements/${enc(a.id)}/retire`, {shown}, `已停用 ${a.id}`)}, '停用')),
  );
}

function termItem(project, t, act) {
  const shown = {version: t.version, status: t.status, term: t.term, definition: t.definition};
  const proposed = t.status === 'proposed';
  const edited = h('textarea', {'aria-label': `Definition of ${t.term}`}, t.definition || '');
  return h('li', {class: `m-term${proposed ? ' is-proposed' : ''}`, 'data-term': t.id},
    h('div', {class: 'chips'}, h('span', {class: 'num'}, t.id), proposed ? PROPOSED_MARK() : chip('生效', 'ok')),
    h('p', null, h('strong', null, words(t.term)), ' — ', words(t.definition)),
    (t.aliases || []).length ? h('p', {class: 'small muted'}, '替换的说法：', t.aliases.join('、')) : null,
    t.note ? h('p', {class: 'small muted'}, words(t.note)) : null,
    wordsView(t.words, project),
    proposed
      ? [
          h('div', {class: 'm-actions'},
            h('button', {type: 'button', class: 'btn small primary', 'data-act': 'agree', onclick: () => act(`glossary/${enc(t.id)}/agree`, {shown}, `已同意术语 ${t.term}`)}, '同意'),
            h('button', {type: 'button', class: 'btn small ghost', 'data-act': 'reject', onclick: () => act(`glossary/${enc(t.id)}/retire`, {shown}, `已驳回术语 ${t.term}`)}, '驳回'),
          ),
          h('details', {class: 'm-edit-agree'}, h('summary', {class: 'small'}, '改写后同意'),
            edited,
            h('button', {type: 'button', class: 'btn small', 'data-act': 'edit-agree', onclick: () => {
              // Only a definition the user changed is sent: an unchanged one is a plain agree (ruling 83).
              const changed = plainText(fieldValue(edited)) !== plainText(t.definition);
              return act(`glossary/${enc(t.id)}/agree`, changed ? {shown, definition: fieldValue(edited)} : {shown}, changed ? `已按你的措辞同意术语 ${t.term}` : `已同意术语 ${t.term}`);
            }}, '保存并同意'),
          ),
        ]
      : h('div', {class: 'm-actions'}, h('button', {type: 'button', class: 'btn small ghost', 'data-act': 'retire', onclick: () => act(`glossary/${enc(t.id)}/retire`, {shown}, `已停用术语 ${t.term}`)}, '停用')),
  );
}

function footer(project, d, act) {
  const agreements = d.agreements || [], terms = d.glossary || [];
  const proposed = list => list.filter(x => x.status === 'proposed').length;
  const fold = (cls, title, list, item, empty) => h('details', {class: `m-fold ${cls}`},
    h('summary', null, title, ' ', chip(String(list.length)), proposed(list) ? [' ', chip(`${proposed(list)} 条 agent 提出，未生效`, 'warn')] : null),
    list.length ? h('ul', {class: 'm-fold-list'}, list.map(x => item(project, x, act))) : h('p', {class: 'muted small'}, empty));
  return h('section', {class: 'm-footer'},
    Array.isArray(d.agreements) ? fold('m-agreements', 'Working agreements · 工作约定', agreements, agreementItem, '尚无工作约定。') : null,
    Array.isArray(d.glossary) ? fold('m-glossary', 'Glossary · 术语表', terms, termItem, '尚无项目级术语。') : null,
  );
}

// ---- the queue (6.4) --------------------------------------------------------------------------

const QUEUE_KINDS = {'ruling-text': '待批文字', 'decision-open': '待你决定', 'decision-review': '待重看'};

function queuePanel(project, queue) {
  const items = queue.items || [];
  const jump = id => e => {
    const target = typeof document.getElementById === 'function' ? document.getElementById(id) : null;
    if (!target) return;
    e.preventDefault?.();
    if (target.tagName === 'DETAILS') target.setAttribute('open', '');
    target.scrollIntoView?.({behavior: 'smooth', block: 'center'});
  };
  return panel('Your queue · 待你处理',
    items.length
      ? h('ul', {class: 'm-queue'}, items.map(i => h('li', {'data-queue': i.queueKind, 'data-id': i.id},
          chip(QUEUE_KINDS[i.queueKind] || i.queueKind, 'warn'), ' ',
          h('a', {href: route.methodologyRecord(project, i.id), onclick: jump(i.id)}, i.label ? `${i.label} ` : '', i.id),
          ' ', words(i.title || ''),
        )))
      : h('p', {class: 'muted small'}, '没有等你做的事。'),
    {count: queue.count ?? items.length, tone: (queue.count ?? items.length) ? 'warn' : undefined, className: 'm-queue-panel'},
  );
}

// ---- the page ---------------------------------------------------------------------------------

export async function methodologyPage(ctx) {
  const project = ctx.project, base = apiBase(project);
  const node = h('div', {class: 'methodology-page'});
  const flash = flashBox();
  const reload = async () => {
    const d = (await ctx.api(base)).data;
    build(d);
  };
  const act = actor(ctx, base, reload, flash);
  function build(d) {
    clear(node);
    const queue = d.queue || null;
    const rulings = d.rulings || {sets: []};
    // The page-level panels sit in columns (m-col-left / m-col-mid / m-col-right) inside
    // `.m-grid`, which the stylesheet lays out by viewport width. Topics sits full width at
    // row 1 of `.m-grid`, above the three columns; below 1100px the columns collapse to one
    // column and the CSS `order` restores the reading order. `.m-footer` (working agreements
    // and the glossary) is a direct child of the page, full width as the bottom band after
    // `.m-grid`.
    const left = h('div', {class: 'm-col-left'},
      queue ? queuePanel(project, queue) : null,
      questionsPanel(project, d.questions || []),
      risksPanel(project, d.risks || []),
      requestedPlansPanel(project, d.requestedPlans),
    );
    const mid = h('div', {class: 'm-col-mid'}, rulingsPanel(project, rulings, act));
    const right = h('div', {class: 'm-col-right'}, decisionsPanel(project, d.decisions, act));
    const grid = h('div', {class: 'm-grid'}, topicsPanel(project, d.topics || []), left, mid, right);
    node.append(...[
      pageHead({
        crumbs: [{label: 'Methodology'}],
        title: 'Methodology',
        chips: [queue ? chip(`${queue.count} 待你处理`, queue.count ? 'warn' : 'ok') : null, d.adopted === false ? chip('尚未 adopt', 'muted') : null],
      }),
      flash.node,
      rulings.overLimit ? h('p', {class: 'm-over-limit', role: 'note'}, `生效 Ruling ${rulings.inForce} 条，超过软上限 ${rulings.softLimit} 条。`) : null,
      h('p', {class: 'm-map-link small'}, h('a', {href: `#/p/${enc(project)}/methodology/map`}, 'Methodology map · 生成的 mind map')),
      grid,
      footer(project, d, act),
    ].filter(Boolean));
    renderMath(node)?.catch?.(() => {});
  }
  await reload();
  return {node, title: 'Methodology'};
}

// ---- a record's own page ----------------------------------------------------------------------

const SCALAR = value => value === null || ['string', 'number', 'boolean'].includes(typeof value);
const HIDDEN_FIELDS = new Set(['id', 'kind', 'title', 'via', 'shadowed']);

function recordBody(project, r, d) {
  const parts = [];
  if (r.kind === 'decision') {
    parts.push(para(r.question, 'm-question'), optionList(r));
    if (r.reasons) parts.push(h('p', {class: 'small'}, '理由：', words(r.reasons)));
    if (r.methodRef) parts.push(h('p', {class: 'small'}, '依据的方法：', words(r.methodRef)));
  } else if (r.kind === 'annotation' && !d?.archive) {
    parts.push(annotationView(project, r, d?.replies));
  } else if (r.kind === 'ruling') {
    if (r.text !== null && r.text !== undefined) parts.push(para(r.text, 'm-ruling-text'));
    if ((r.texts || []).length) {
      parts.push(table(['#', '动作', '文字', '理由', '状态', '提出于'], r.texts.map(t => [
        String(t.seq ?? ''), TEXT_ACTIONS[t.action] || t.action, words(t.body), words(t.reason || ''), t.status, idLink(project, t.proposedIn),
      ]), {className: 'm-texts'}));
    }
  } else if (r.kind === 'finding') {
    parts.push(findingView(project, r));
  } else if (r.kind === 'question') {
    parts.push(para(r.text, 'm-statement'));
    if (r.answer) parts.push(h('p', {class: 'small'}, '回答：', words(r.answer)));
    parts.push(raisedLine(project, r.raisedIn));
  } else if (r.kind === 'risk') {
    parts.push(para(r.statement, 'm-statement'));
    if (r.fallback) parts.push(h('p', {class: 'small'}, 'fallback：', words(r.fallback)));
    parts.push(raisedLine(project, r.raisedIn));
  } else if (r.kind === 'topic') {
    parts.push(h('p', null, h('a', {class: 'btn small', href: route.methodologyTopic(project, r.id)}, '打开 topic 页 →')));
  } else if (r.kind === 'document') {
    parts.push(h('p', null, h('a', {class: 'btn small', href: route.methodologyDoc(project, r.id)}, '打开 document →')));
  } else if (typeof r.text === 'string') {
    parts.push(para(r.text, 'm-statement'));
  } else if (typeof r.term === 'string') {
    parts.push(h('p', null, h('strong', null, words(r.term)), ' — ', words(r.definition || '')));
  }
  const fields = scalarFields(r, 'Fields', HIDDEN_FIELDS);
  return {parts: parts.filter(Boolean), fields};
}

// ---- the archive (3.15): an old record, read-only, and what replaced it -----------------------

const parsed = (text, fallback) => {
  if (typeof text !== 'string') return text ?? fallback;
  try { return JSON.parse(text); } catch { return fallback; }
};
const dateTime = iso => (iso ? String(iso).slice(0, 16).replace('T', ' ') : '');

// An annotation with its anchor quote, text, status and replies; the document version it
// was made on is linked, and it stays on that version.
export function annotationView(project, row, replies) {
  const anchor = parsed(row.anchor_json, {}) || {};
  const at = row.doc_id ? route.methodologyDoc(project, row.doc_id, {v: row.version_seq, ann: row.id}) : null;
  return h('div', {class: 'm-annotation', 'data-annotation': row.id || ''},
    h('div', {class: 'chips'}, chip(row.status || '—', row.status === 'settled' ? 'ok' : 'info'), row.kind ? chip(row.kind) : null,
      row.author_type ? chip(row.author_type === 'agent' ? `agent${row.author_model ? ` · ${row.author_model}` : ''}` : (row.origin === 'relayed' ? 'agent 转述' : row.author_type), 'muted') : null),
    at ? h('p', {class: 'small'}, h('a', {href: at}, `${row.doc_id} v${row.version_seq}`), row.published_at || row.created_at ? h('span', {class: 'muted'}, ` · ${dateTime(row.published_at || row.created_at)}`) : null) : null,
    anchor.exact ? h('blockquote', {class: 'm-anchor-quote'}, words(anchor.exact)) : null,
    row.body ? para(row.body, 'm-annotation-body') : null,
    (replies || []).length
      ? h('ul', {class: 'm-replies'}, replies.map(x => h('li', {'data-reply': String(x.reply_id ?? '')},
          h('p', {class: 'small muted'}, x.author_type === 'agent' ? `agent${x.author_model ? ` · ${x.author_model}` : ''}` : (x.author_type || ''), x.created_at ? ` · ${dateTime(x.created_at)}` : ''),
          para(x.body))))
      : h('p', {class: 'small muted'}, '没有回复。'),
  );
}

// An old decision question (DQ): the question, its options, the answer as recorded and
// who it was recorded as answered by, and the reason it was withdrawn.
function oldQuestionView(row) {
  const options = parsed(row.options_json, []) || [];
  const answered = row.answer_option || row.answer_text || row.answer_quote;
  return h('div', {class: 'm-old-question'},
    row.summary ? h('p', null, h('strong', null, words(row.summary))) : null,
    para(row.question, 'm-question'),
    Array.isArray(options) && options.length
      ? h('ol', {class: 'm-options'}, options.map(o => h('li', {'data-option': o.label ?? '', class: o.label && o.label === row.answer_option ? 'is-chosen' : null},
          h('strong', null, words(o.label ?? '')), o.description ? [' — ', words(o.description)] : null, o.recommended ? [' ', chip('agent 推荐', 'info')] : null)))
      : null,
    answered
      ? h('div', {class: 'm-old-answer'},
          h('p', {class: 'small muted'}, `回答 · answered by ${row.answered_by || '—'}`, row.answered_at ? ` · ${dateTime(row.answered_at)}` : '', row.answer_review && row.answer_review !== 'n/a' ? ` · review: ${row.answer_review}` : ''),
          row.answer_option ? h('p', null, '选项：', h('strong', null, words(row.answer_option))) : null,
          row.answer_text ? para(row.answer_text) : null,
          row.answer_quote ? h('p', {class: 'small'}, 'answer_quote：', words(row.answer_quote)) : null)
      : h('p', {class: 'small muted'}, '没有回答。'),
    row.withdrawn_reason ? h('p', {class: 'm-withdrawn small'}, '撤回理由：', words(row.withdrawn_reason)) : null,
  );
}

// An old ruling of decisions.sqlite: its title, text, reason and status.
function oldRulingView(row) {
  return h('div', {class: 'm-old-ruling'},
    row.title ? h('p', null, h('strong', null, words(row.title))) : null,
    row.decided ? para(row.decided, 'm-ruling-text') : null,
    row.reason ? h('p', {class: 'small'}, '理由：', words(row.reason)) : null,
    h('p', {class: 'small muted'}, [row.status, row.date, row.confirmed_by ? `confirmed by ${row.confirmed_by}` : null].filter(Boolean).join(' · ')),
  );
}

function scalarFields(row, title, hidden = new Set()) {
  const fields = Object.entries(row || {}).filter(([key, value]) => !hidden.has(key) && SCALAR(value) && value !== '' && value !== null);
  return fields.length
    ? h('details', {class: 'm-fields'}, h('summary', {class: 'small'}, title),
        h('dl', {class: 'm-field-list small'}, fields.map(([key, value]) => [h('dt', null, key), h('dd', null, String(value))])))
    : null;
}

// `recordFields`: the record's own fields, shown only when the old row is gone (the old row's
// fields are what the record's own repeat).
function archivePanel(project, d, recordFields) {
  const a = d.archive;
  if (!a) return null;
  const row = a.row;
  const view = !row ? h('p', {class: 'muted small'}, '旧表中已没有这一行。')
    : a.table === 'user_decisions' ? oldQuestionView(row)
    : a.table === 'annotations' ? annotationView(project, row, d.replies)
    : a.table === 'decisions' ? oldRulingView(row)
    : para(row.statement ?? row.title ?? row.decided ?? '', 'm-statement');
  return panel('Archive · 旧模型的记录（只读）',
    h('div', {class: 'm-archive', 'data-table': a.table || ''},
      h('p', {class: 'small muted'}, chip('已归档 · 只读', 'muted'), ` ${a.table || ''}${a.key ? ` · ${a.key}` : ''}`),
      view,
      row ? scalarFields(row, '旧记录的字段') : recordFields,
    ),
    {className: 'm-archive-panel'},
  );
}

// What replaced an archive record: the records that supersede it, the working agreements
// that replace it and the terms resting on it; said plainly when nothing does.
export function successorsPanel(project, s) {
  const items = [
    ...(s?.supersedes || []).map(x => h('li', {'data-successor': x.id}, idLink(project, x.id), x.kind ? h('span', {class: 'muted small'}, ` ${x.kind}`) : null, h('span', {class: 'muted small'}, ' · 取代它'))),
    ...(s?.agreements || []).map(x => h('li', {'data-successor': x.id}, idLink(project, x.id), x.status ? [' ', chip(x.status)] : null, ' ', words(x.text || ''), h('span', {class: 'muted small'}, ' · 接替它的工作约定'))),
    ...(s?.terms || []).map(x => h('li', {'data-successor': x.id}, idLink(project, x.id), ' ', words(x.term || ''), h('span', {class: 'muted small'}, ' · 以它为依据的术语'))),
  ];
  return panel('Successors · 现在由谁接替',
    items.length ? h('ul', {class: 'm-successors'}, items) : h('p', {class: 'm-no-successor'}, '已归档，无接替。'),
    {count: items.length, className: 'm-successors-panel'},
  );
}

function linkList(project, links) {
  const out = links?.out || [], into = links?.in || [];
  if (!out.length && !into.length) return null;
  const line = (l, side) => h('li', {'data-link': String(l.link ?? '')},
    side === 'out' ? ['→ ', h('span', {class: 'muted'}, l.rel), ' ', idLink(project, l.dst)] : ['← ', idLink(project, l.src), ' ', h('span', {class: 'muted'}, l.rel)],
    l.otherKind ? h('span', {class: 'muted small'}, ` (${l.otherKind})`) : null,
    l.note ? h('span', {class: 'muted small'}, ` · ${l.note}`) : null);
  return h('ul', {class: 'm-links'}, out.map(l => line(l, 'out')), into.map(l => line(l, 'in')));
}

// A plan's prediction is the agent's, never the user's: it is labelled with the agent
// that recorded it.
function predictionView(text, by) {
  return h('span', {class: 'm-plan-prediction'},
    h('span', {class: 'small muted'}, `agent 记录的预测 · recorded by the agent${by ? ` (${by})` : ''}: `),
    words(text));
}

function tracePanel(project, trace) {
  if (!trace) return null;
  const item = x => h('li', null, idLink(project, x.id), x.kind ? h('span', {class: 'muted small'}, ` ${x.kind}`) : null, x.status ? [' ', chip(x.status)] : null, x.depth > 1 ? h('span', {class: 'muted small'}, ` · 第 ${x.depth} 层`) : null);
  const list = (title, items) => (items || []).length ? h('section', null, h('h3', null, title), h('ul', null, items.map(item))) : null;
  return panel('Trace',
    h('div', {class: 'm-trace'},
      (trace.findings || []).length ? h('section', null, h('h3', null, 'Findings'), trace.findings.map(f => findingView(project, f))) : null,
      (trace.plans || []).length ? h('section', null, h('h3', null, 'Plans'), h('ul', null, trace.plans.map(pl => h('li', null, h('a', {href: route.plan(project, pl.id)}, pl.id), pl.prediction ? [' · ', predictionView(pl.prediction, pl.recordedBy)] : null, (pl.produced || []).length ? [' → ', idLinks(project, pl.produced)] : null)))) : null,
      list('依赖它的记录', trace.dependents),
      list('它依赖', trace.dependsOn),
      list('它取代', trace.supersedes),
      list('提出于', trace.raisedIn),
    ),
    {className: 'm-trace-panel'},
  );
}

export async function recordPage(ctx) {
  const project = ctx.project, base = apiBase(project), id = ctx.arg;
  const d = (await ctx.api(`${base}/records/${enc(id)}`)).data;
  const r = d.record || {id};
  let trace = null;
  if (r.kind === 'decision') {
    try {
      trace = (await ctx.api(`${base}/trace/${enc(r.id)}`)).data;
    } catch {
      trace = null;
    }
  }
  const status = r.status || r.state;
  // A migrated standing is not the user's words: it has a panel of its own.
  const migrated = (d.words || []).filter(w => w.kind === 'migrated');
  const userWords = (d.words || []).filter(w => w.kind !== 'migrated');
  const body = recordBody(project, r, d);
  const node = h('div', {class: 'methodology-record'},
    pageHead({
      crumbs: [{label: 'Methodology', href: route.methodology(project)}, {label: r.id}],
      title: h('span', null, words(r.title || r.id)),
      chips: [chip(r.kind, 'info'), status ? chip(status) : null, r.via === 'alias' ? chip(`alias of ${r.id}`, 'muted') : null],
      meta: [r.createdAt ? `created ${day(r.createdAt)}` : null, r.createdBy ? ` · ${r.createdBy}` : null],
    }),
    (d.supersededBy || []).length ? h('p', {class: 'm-superseded', role: 'note'}, '已被取代：', idLinks(project, d.supersededBy.map(x => x.id))) : null,
    // An archive record whose own body is empty has its content in the Archive panel: no panel
    // that would hold only a folded Fields list.
    d.archive && !body.parts.length ? null : panel(r.kind === 'decision' ? 'Decision' : (r.kind || 'Record'), h('div', {class: 'm-record-body'}, body.parts, body.fields)),
    archivePanel(project, d, body.fields),
    d.archive ? successorsPanel(project, d.successors) : null,
    (d.sources || []).length ? panel('Sources · 来源', sourceList(project, d.sources), {count: d.sources.length}) : null,
    migrated.length || r.standing
      ? panel(MIGRATED_HEAD, h('div', {class: 'm-words'}, migrated.length ? migrated.map(w => migratedView(project, w, {head: false})) : migratedView(project, null, {standing: r.standing, head: false})), {count: migrated.length || undefined, className: 'm-migrated-panel'})
      : null,
    userWords.length ? panel('Your words · 你的话', wordsView(userWords, project), {count: userWords.length, className: 'm-words-panel'}) : null,
    linkList(project, d.links) ? panel('Links', linkList(project, d.links)) : null,
    tracePanel(project, trace),
    (d.history || []).length
      ? panel('History', table(['#', 'Action', 'Actor', 'At'], d.history.map(e => [String(e.seq ?? ''), e.action, e.actor, h('span', {class: 'date'}, String(e.at || '').slice(0, 16).replace('T', ' '))]), {className: 'm-history'}), {count: d.history.length})
      : null,
  );
  renderMath(node)?.catch?.(() => {});
  return {node, title: r.id};
}

// ---- a markdown source (3.8) ------------------------------------------------------------------

export async function sourcePage(ctx) {
  const project = ctx.project, ref = ctx.arg;
  const d = (await ctx.api(`${apiBase(project)}/sources/${enc(ref)}/view`)).data;
  const node = h('div', {class: 'methodology-source'},
    pageHead({
      crumbs: [{label: 'Methodology', href: route.methodology(project)}, d.rec ? {label: d.rec, href: route.methodologyRecord(project, d.rec)} : null, {label: `source ${d.ref}`}].filter(Boolean),
      title: h('span', null, words(d.title || d.path || `source ${d.ref}`)),
      chips: [chip('markdown', 'info'), SOURCE_STATES[d.state] ? chip(SOURCE_STATES[d.state], 'warn', {'data-state': d.state}) : null],
      meta: [h('code', null, d.path || ''), d.anchor ? ` § ${d.anchor}` : null],
    }),
    prose(d.html || '', 'm-source-prose'),
  );
  return {node, title: `source ${d.ref}`};
}

// The project's home: the user's queue as three counts with links (6.4).
export function queueCounts(project, queue) {
  const link = route.methodology(project);
  const line = (n, label) => h('li', {class: n ? 'has-items' : null}, h('a', {href: link}, h('b', {class: 'num'}, String(n || 0)), ' ', label));
  return h('div', {class: 'm-home-queue', 'data-count': String(queue.count || 0)},
    h('ul', {class: 'm-home-counts'},
      line(queue.rulingTexts, 'Ruling 待批文字'),
      line(queue.openDecisions, '待你决定的 Decision'),
      line(queue.reviewDecisions, '待重看的 Decision'),
    ),
    h('a', {class: 'btn small', href: link}, '打开 Methodology 页 →'),
  );
}
