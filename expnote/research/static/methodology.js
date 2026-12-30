// The methodology pages (spec 6.1-6.4): the project's methodology page, a record's own
// page (`#/p/<p>/m/<id>`) and a registered markdown source, read from
// `/api/research/projects/{p}/methodology`. Every act on a card sends what the card
// showed (`shown`); when the server finds the card stale (409) the page says so and
// reloads its data. Nothing is ever sent again on its own.
import {h, annunciator, asSection, chip, clear, docLabel, documentHref, emptyState, gauge, holdCard, jumpTo, led, liveChip, liveLabel, mutate, pageHead, panel, pfd, pressedButton, prose, route, sectionShell, table} from '/research/ui.js';
import {mathNodes, renderMath} from '/research/math.js';
import {toast} from '/research/actions.js';
import {t, bind, tEnum, formatError} from '/research/i18n-research.js';
import {annotationSourceLinks} from '/research/annotation-activity.js';

// A span whose text follows the current language live (presentation only; the span
// holds no data that is ever sent back). `tx` formats a done/flash message for the
// language in force at the moment of the act.
const tx = (key, params) => t(key, params);
const chipEnum = (domain, value, tone, attrs) => { const c = chip(tx('meth.record.titleRecord'), tone, attrs); if (c) bind(c, 'text', api => api.tEnum(domain, value)); return c; };
const enumLab = (domain, value) => { const sp = h('span', null); bind(sp, 'text', api => api.tEnum(domain, value)); return sp; };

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

// Kept as the mixed-locale literals for compatibility with older importers; rendering
// below always goes through the catalog (meth.set.*) so live switching works.
export const SET_TITLES = {subject: 'Subject · 研究对象', constraints: 'Constraints · 约束', 'main-line': 'Main line · 主线', evaluation: 'Evaluation · 评估'};
const setTitleKey = key => ({subject: 'meth.set.subject', constraints: 'meth.set.constraints', 'main-line': 'meth.set.mainLine', evaluation: 'meth.set.evaluation'})[key];
const SOURCE_KINDS = {'plan-material': 'meth.source.kind.planMaterial', document: 'meth.source.kind.document', markdown: 'meth.source.kind.markdown', zotero: 'meth.source.kind.zotero', obsidian: 'meth.source.kind.obsidian', file: 'meth.source.kind.file', uri: 'meth.source.kind.uri'};
const sourceStateKey = state => ({changed: 'meth.source.state.changed', missing: 'meth.source.state.missing'})[state];
const TEXT_ACTIONS = {create: '提议', amend: '提议改为', retire: '提议停用'};
const textActionKey = action => ({create: 'meth.textAction.create', amend: 'meth.textAction.amend', retire: 'meth.textAction.retire'})[action] || 'meth.textAction.fallback';

// An id, or a linked record as the trace gives it ({id, kind, status}).
export const idLink = (project, ref) => {
  const id = ref && typeof ref === 'object' ? ref.id : ref;
  return id ? h('a', {class: 'num m-id', href: route.methodologyRecord(project, id)}, id) : null;
};
const idLinks = (project, ids) => (ids || []).map((id, i) => [i ? '、' : null, idLink(project, id)]);

// ---- shared pieces --------------------------------------------------------------------------

// The link a source opens (3.8): a markdown source opens in this page's viewer; every
// other kind keeps the link the server gives (a page route or zotero:/obsidian:).
const URI_SCHEMES = ['https:', 'http:', 'notion:', 'obsidian:', 'zotero:'];
const safeUri = url => URI_SCHEMES.some(scheme => url.toLowerCase().startsWith(scheme));
export function sourceHref(project, source) {
  const url = String(source.url || '');
  const markdown = /\/methodology\/sources\/([0-9]+)\/view$/.exec(url);
  if ((source.kind === 'markdown' || source.kind === 'file') && markdown) return route.methodologySource(project, markdown[1]);
  // A uri source is a link to the outside: only an allowed scheme is ever an href.
  if (source.kind === 'uri') return safeUri(url) ? url : null;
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
      chip(s.kind === 'plan-material' && s.planPart ? tx('meth.source.planPart', {part: s.planPart}) : (SOURCE_KINDS[s.kind] ? tx(SOURCE_KINDS[s.kind]) : s.kind), 'info'), ' ',
      href ? h('a', {href, rel: 'noopener noreferrer'}, words(label)) : h('span', null, words(label)),
      s.kind === 'document' && s.version ? h('span', {class: 'muted small'}, ` v${s.version}`) : null,
      s.kind === 'uri' && s.provider ? h('span', {class: 'muted small'}, ` · ${s.provider}`) : null,
      (s.kind === 'file' || s.kind === 'uri') && s.location ? h('span', {class: 'muted small'}, ` · ${s.location}`) : null,
      s.anchor ? h('span', {class: 'muted small'}, ` § ${s.anchor}`) : null,
      s.citation ? h('span', {class: 'muted small'}, ` · ${s.citation}`) : null,
      sourceStateKey(s.state) ? [' ', liveChip(sourceStateKey(s.state), 'warn', undefined, {'data-state': s.state})] : null,
      s.unrooted ? [' ', liveChip('meth.source.unrooted', 'warn', undefined, {'data-unrooted': 'true'})] : null,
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
    head ? h('p', {class: 'small muted m-migrated-head'}, liveLabel('meth.migrated.head')) : null,
    para(w?.standing ?? standing ?? '', 'm-standing'),
    ref ? h('p', {class: 'small m-migrated-ref'}, liveLabel('meth.migrated.oldRecord'), idLink(project, ref)) : null,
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
      h('p', {class: 'small muted'}, {page: 'meth.words.kind.page', quote: 'meth.words.kind.quote', choice: 'meth.words.kind.choice'}[w.kind] ? liveLabel({page: 'meth.words.kind.page', quote: 'meth.words.kind.quote', choice: 'meth.words.kind.choice'}[w.kind]) : (w.kind || liveLabel('meth.words.kind.fallback')), w.saidAt || w.recordedAt ? liveLabel('meth.words.dateSuffix', {date: day(w.saidAt || w.recordedAt)}) : ''),
      w.quote ? h('blockquote', {class: 'discussion-verbatim'}, words(w.quote)) : null,
      w.question ? para(w.question, 'small') : null,
      w.description ? para(w.description, 'small muted') : null,
      shown.length && (w.kind !== 'page' || picked.size)
        ? h('ul', {class: 'm-words-shown small'}, shown.map(o => h('li', {class: picked.has(o.label) ? 'is-picked' : o.act === 'typed' ? 'is-typed' : null},
            picked.has(o.label) ? '✓ ' : '', h('strong', null, words(o.label)), o.description ? [' — ', words(o.description)] : null,
            o.act === 'typed' && typeof o.text === 'string' ? [liveLabel('meth.words.youEntered'), h('q', {class: 'm-typed'}, words(o.text))] : null)))
        : null,
    );
  }));
}

export function findingView(project, f) {
  return h('article', {class: 'm-finding', 'data-record': f.id},
    h('div', {class: 'chips'}, idLink(project, f.id), f.rel === 'supports' ? liveChip('meth.finding.supports', 'ok') : f.rel === 'contradicts' ? liveChip('meth.finding.contradicts', 'warn') : f.rel ? chip(f.rel, 'ok') : null, chip(f.grade), f.status && f.status !== 'active' ? chip(f.status, 'muted') : null),
    para(f.statement, 'm-statement'),
    f.noConsequence ? h('p', {class: 'small m-no-consequence'}, liveLabel('meth.finding.noConsequence', {text: f.noConsequence})) : null,
    raisedLine(project, f.raisedIn),
    sourceList(project, f.sources),
  );
}

function raisedLine(project, ids) {
  return Array.isArray(ids) && ids.length ? h('p', {class: 'small muted m-raised'}, liveLabel('meth.raised.prefix'), idLinks(project, ids)) : null;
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
      await mutate(ctx, `${base}/${path}`, body);
      flash.set({tone: 'ok', text: done});
      notify(done);
    } catch (error) {
      // Presentation only: a structured `ui` message (or a known code) is localized;
      // the raw server text is kept in mixed mode and whenever no translation applies.
      const formatted = error && (error.message || error.code) ? formatError({code: error.code, message: error.message, remediation: error.remediation, ui: error.ui, details: error.details}) : null;
      const text = formatted?.message || error?.message || String(error);
      const stale = error?.status === 409;
      flash.set({tone: 'bad', code: error?.code, text, remediation: formatted?.remediation || error?.remediation, stale});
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
      current.stale ? liveLabel('meth.flash.staleSuffix') : null,
    ));
    if (current.remediation) box.append(h('p', {class: 'small muted'}, current.remediation));
  };
  return {node: box, set(value) { current = value; show(); }, clear() { current = null; show(); }};
}

// An optional sentence typed with an act (`words`), sent only when something was typed.
function wordsField(id, summaryKey) {
  const area = h('textarea', {'aria-label': tx('meth.words.forId', {id}), placeholder: tx('meth.words.placeholder')});
  bind(area, 'placeholder', api => api.t('meth.words.placeholder'));
  bind(area, 'aria-label', api => api.t('meth.words.forId', {id}));
  const fold = h('details', {class: 'm-words-field'}, h('summary', {class: 'small'}, liveLabel(summaryKey)), area);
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
  const field = p && !p.mergedInto ? wordsField(r.id, 'meth.words.summary.optional') : null;
  const pending = p
    ? h('div', {class: 'm-pending', 'data-text': String(p.textId), 'data-action': p.action},
        h('p', null, h('strong', null, liveLabel(`meth.ruling.actionLine.${p.action in TEXT_ACTIONS ? p.action : 'fallback'}`)), words(p.body)),
        p.reason ? h('p', {class: 'small muted'}, liveLabel('meth.label.reason'), words(p.reason)) : null,
        p.proposedIn ? h('p', {class: 'small muted'}, liveLabel('meth.raised.prefix'), idLink(project, p.proposedIn), p.proposedBy ? tx('meth.record.bySuffix', {by: p.proposedBy}) : null) : null,
        (p.merges || []).length ? h('p', {class: 'small m-merges'}, liveLabel('meth.ruling.mergesLine'), idLinks(project, p.merges)) : null,
        p.mergedInto
          ? h('p', {class: 'small m-merged-into', role: 'note'}, liveLabel('meth.ruling.mergedInto', {id: p.mergedInto}))
          : h('div', {class: 'm-actions'},
              h('button', {type: 'button', class: 'btn small primary', 'data-act': 'approve', onclick: () => act(`rulings/${enc(r.id)}/approve`, withWords({shown: rulingShown(r)}, field), tx(`meth.ruling.done.approve.${p.action in TEXT_ACTIONS ? p.action : 'fallback'}`, {name: r.label || r.id}))}, liveLabel('meth.action.approveRuling')),
              h('button', {type: 'button', class: 'btn small ghost', 'data-act': 'reject', onclick: () => act(`rulings/${enc(r.id)}/reject`, withWords({shown: rulingShown(r)}, field), tx(`meth.ruling.done.reject.${p.action in TEXT_ACTIONS ? p.action : 'fallback'}`, {name: r.label || r.id}))}, liveLabel('meth.action.reject')),
            ),
        field ? field.node : null,
      )
    : null;
  return h('article', {class: `m-ruling${r.draft ? ' is-draft' : ''}${p ? ' has-pending' : ''}`, id: r.id, 'data-ruling': r.id},
    h('div', {class: 'm-ruling-head'},
      h('span', {class: 'num m-label'}, r.label || ''), ' ',
      h('span', {class: 'm-title'}, h('strong', null, words(r.title)), r.draft ? [' ', liveChip('meth.ruling.draftChip', 'muted')] : null), ' ',
      idLink(project, r.id),
    ),
    r.text !== null && r.text !== undefined ? para(r.text, 'm-ruling-text') : null,
    pending,
  );
}

// `setEls` (optional) collects each set's section by key, for the page index.
function rulingsPanel(project, rulings, act, setEls = {}) {
  const sets = rulings?.sets || [];
  return panel(liveLabel('meth.ruling.heading'),
    h('div', {class: 'm-rulings'},
      sets.map((set, i) => (setEls[set.key] = h('section', {class: 'm-ruling-set', id: `m-set-${set.key}`, 'data-set': set.key, 'data-lane': String(i % 8)},
        h('header', {class: 'm-set-head'},
          h('span', {class: 'm-set-badge num', 'aria-hidden': 'true'}, String(set.letter || '').toUpperCase()),
          h('h3', null, `${set.letter} · `, setTitleKey(set.key) ? liveLabel(setTitleKey(set.key)) : set.key),
          h('span', {class: 'm-set-count num'}, liveLabel('meth.ruling.setCount', {count: inForce(set)}))),
        (set.rulings || []).length ? set.rulings.map(r => rulingCard(project, r, act)) : h('p', {class: 'muted small'}, liveLabel('meth.common.noneYet')),
      ))),
    ),
    {count: rulings?.inForce ?? undefined, className: 'm-rulings-panel'},
  );
}

// The rulings of a set that are in force (a draft is not yet).
const inForce = set => (set.rulings || []).filter(r => !r.draft).length;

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

// An option whose text only repeats its label is said once.
const optionLine = o => [h('strong', null, words(o.label)), o.text && plainText(o.text) !== plainText(o.label) ? [' — ', words(o.text)] : null];

function optionList(d) {
  return h('ol', {class: 'm-options'}, (d.options || []).map(o => h('li', {'data-option': o.label, class: d.chosen?.label === o.label ? 'is-chosen' : null},
    optionLine(o),
    o.recommended ? [' ', liveChip('meth.decision.recommendedChip', 'info')] : null,
    o.description ? para(o.description, 'small muted') : null,
  )));
}

function supersedeLine(project, d) {
  return (d.willSupersede || []).length
    ? h('p', {class: 'm-will-supersede', role: 'note'}, liveLabel('meth.decision.supersedeLine'), idLinks(project, d.willSupersede))
    : null;
}

function decisionContext(project, d) {
  return [
    (d.findings || []).length ? h('div', {class: 'm-findings'}, d.findings.map(f => findingView(project, f))) : null,
    (d.plans || []).length ? h('p', {class: 'small'}, liveLabel('meth.decision.plansLine'), d.plans.map((pl, i) => [i ? '、' : null, h('a', {href: route.plan(project, pl.id)}, pl.id)])) : null,
    raisedLine(project, d.raisedIn),
    sourceList(project, d.sources),
  ];
}

function decisionHead(project, d, extra) {
  return h('div', {class: 'm-decision-head'}, led('warn'), idLink(project, d.id), ' ', h('strong', null, words(d.title)), extra || null);
}

export function openDecision(project, d, act, options = {}) {
  const domId = options.domId === undefined ? d.id : options.domId;
  const field = wordsField(d.id, 'meth.words.summary.beforeChoose');
  const answer = o => act(`decisions/${enc(d.id)}/answer`, withWords({option: o.label, shown: decisionShown(d)}, field), tx('meth.decision.done.answer', {id: d.id, label: o.label}));
  const hint = h('p', {class: 'small muted', role: 'status', hidden: true}, liveLabel('meth.decision.optionFeedbackRequired'));
  field.node.append(hint);
  const requestOptions = () => {
    const typed = field.value();
    if (typed === null) {
      field.node.setAttribute('open', '');
      hint.removeAttribute('hidden');
      field.area.focus?.();
      return;
    }
    hint.setAttribute('hidden', '');
    field.area.blur?.();
    return act(`decisions/${enc(d.id)}/request-options`, {shown: decisionShown(d), words: typed}, tx('meth.decision.done.requestOptions', {id: d.id}));
  };
  return h('article', {class: 'm-decision is-open', id: domId || null, 'data-decision': d.id},
    decisionHead(project, d),
    para(d.question, 'm-question'),
    optionList(d),
    d.optionFeedback ? h('div', {class: 'm-words-item'},
      h('p', {class: 'small muted'}, liveLabel('meth.decision.optionFeedback')),
      h('blockquote', {class: 'discussion-verbatim'}, words(d.optionFeedback)),
    ) : null,
    supersedeLine(project, d),
    decisionContext(project, d),
    h('div', {class: 'm-actions'},
      (d.options || []).map(o => h('button', {type: 'button', class: `btn small${o.recommended ? ' primary' : ''}`, 'data-act': 'answer', 'data-option': o.label, onclick: () => answer(o)}, liveLabel('meth.decision.answerBtn', {label: o.label}))),
      h('button', {type: 'button', class: 'btn small ghost', 'data-act': 'request-options', onclick: requestOptions}, liveLabel('meth.decision.requestOptions')),
    ),
    field.node,
  );
}

export function reviewDecision(project, d, act, options = {}) {
  const domId = options.domId === undefined ? d.id : options.domId;
  const field = wordsField(d.id, 'meth.words.summary.optional');
  const shown = () => decisionShown(d);
  const others = (d.options || []).filter(o => o.label !== d.chosen?.label);
  return h('article', {class: 'm-decision is-review', id: domId || null, 'data-decision': d.id},
    decisionHead(project, d, d.decidedBy === 'agent-default' ? liveChip('meth.decision.agentDecidedChip', 'muted') : null),
    para(d.question, 'm-question'),
    d.chosen ? h('p', {class: 'm-chosen'}, liveLabel('meth.decision.originalChoice'), optionLine(d.chosen)) : null,
    (d.reviewMarks || []).map(m => h('p', {class: 'm-review-mark small', role: 'note'}, liveLabel('meth.decision.reviewReason'), words(m.reason), m.source ? [' · ', idLink(project, m.source)] : null)),
    supersedeLine(project, d),
    decisionContext(project, d),
    h('div', {class: 'm-actions'},
      h('button', {type: 'button', class: 'btn small primary', 'data-act': 'keep', onclick: () => act(`decisions/${enc(d.id)}/keep`, withWords({shown: shown()}, field), tx('meth.decision.done.keep', {id: d.id}))}, liveLabel('meth.action.keep')),
      h('details', {class: 'm-change'}, h('summary', {class: 'btn small'}, liveLabel('meth.decision.changeSummary')),
        h('div', {class: 'm-actions'}, others.map(o => h('button', {type: 'button', class: 'btn small', 'data-act': 'change', 'data-option': o.label, onclick: () => act(`decisions/${enc(d.id)}/change`, withWords({option: o.label, shown: shown()}, field), tx('meth.decision.done.change', {id: d.id, label: o.label}))}, liveLabel('meth.decision.changeBtn', {label: o.label})))),
      ),
      h('button', {type: 'button', class: 'btn small ghost', 'data-act': 'reopen', onclick: () => act(`decisions/${enc(d.id)}/reopen`, withWords({shown: shown()}, field), tx('meth.decision.done.reopen', {id: d.id}))}, liveLabel('meth.action.reopen')),
    ),
    field.node,
  );
}

function decidedDecision(project, d, act) {
  const field = wordsField(d.id, 'meth.words.summary.optional');
  return h('details', {class: 'm-decision is-decided', id: d.id, 'data-decision': d.id},
    h('summary', null, led(d.decidedBy === 'agent-default' ? 'off' : 'ok'), idLink(project, d.id), ' ', words(d.title), ' → ', d.chosen ? optionLine(d.chosen) : '—', d.decidedBy === 'agent-default' ? [' ', liveChip('meth.decision.agentDecidedChip', 'muted')] : null),
    h('div', {class: 'm-decided-body'},
      para(d.question, 'm-question small'),
      d.methodRef ? h('p', {class: 'small'}, liveLabel('meth.decision.methodRef'), words(d.methodRef)) : null,
      d.reasons ? h('p', {class: 'small'}, liveLabel('meth.label.reason'), words(d.reasons)) : null,
      d.standing && !(d.words || []).some(w => w.kind === 'migrated') ? migratedView(project, null, {standing: d.standing}) : null,
      wordsView(d.words, project),
      decisionContext(project, d),
      h('div', {class: 'm-actions'}, h('button', {type: 'button', class: 'btn small ghost', 'data-act': 'reopen', onclick: () => act(`decisions/${enc(d.id)}/reopen`, withWords({shown: decisionShown(d)}, field), tx('meth.decision.done.reopen', {id: d.id}))}, liveLabel('meth.action.reopen'))),
      field.node,
    ),
  );
}

function decisionsPanel(project, decisions, act) {
  const parts = decisions || {};
  const open = parts.open || [], review = parts.review || [], decided = parts.decided || [], agent = parts.agentDefault || [];
  const decidedCount = decided.reduce((n, g) => n + (g.decisions || []).length, 0);
  return panel(liveLabel('meth.decision.heading'),
    h('div', {class: 'm-decisions'},
      h('section', {class: 'm-decisions-open'}, h('h3', null, liveLabel('meth.decisions.openHead', {count: open.length})),
        open.length ? open.map(d => openDecision(project, d, act)) : h('p', {class: 'muted small'}, liveLabel('meth.decisions.openEmpty'))),
      h('section', {class: 'm-decisions-review'}, h('h3', null, liveLabel('meth.decisions.reviewHead', {count: review.length})),
        review.length ? review.map(d => reviewDecision(project, d, act)) : h('p', {class: 'muted small'}, liveLabel('meth.decisions.reviewEmpty'))),
      h('section', {class: 'm-decisions-decided'}, h('h3', null, liveLabel('meth.decisions.decidedHead', {count: decidedCount})),
        decided.length
          ? decided.map(g => h('details', {class: 'm-decided-group', 'data-topic': g.topic || ''},
              h('summary', null, g.topic ? [words(g.title || g.topic), ' ', h('span', {class: 'muted small'}, g.topic)] : liveLabel('meth.decisions.noTopic'), ' ', chip(String((g.decisions || []).length))),
              (g.decisions || []).map(d => decidedDecision(project, d, act))))
          : h('p', {class: 'muted small'}, liveLabel('meth.common.noneYet'))),
      h('section', {class: 'm-decisions-agent'}, h('h3', null, liveLabel('meth.decisions.agentHead', {count: agent.length})),
        agent.length ? agent.map(d => decidedDecision(project, d, act)) : h('p', {class: 'muted small'}, liveLabel('meth.common.noneYet'))),
    ),
    {count: open.length + review.length || undefined, tone: open.length + review.length ? 'warn' : undefined, className: 'm-decisions-panel'},
  );
}

// ---- Questions, Risks -------------------------------------------------------------------------

export function questionItem(project, q) {
  return h('li', {id: q.id, 'data-question': q.id},
    led('info'), idLink(project, q.id), ' ', words(q.text),
    raisedLine(project, q.raisedIn),
    (q.findings || []).length ? h('div', {class: 'm-findings'}, q.findings.map(f => findingView(project, f))) : null,
    sourceList(project, q.sources),
  );
}

function questionsPanel(project, questions) {
  return panel(liveLabel('meth.questions.heading'),
    questions.length
      ? h('ul', {class: 'm-questions'}, questions.map(q => questionItem(project, q)))
      : h('p', {class: 'muted small'}, liveLabel('meth.questions.empty')),
    {count: questions.length, className: 'm-questions-panel'},
  );
}

function risksPanel(project, risks) {
  return panel(liveLabel('meth.risks.heading'),
    risks.length
      ? h('ul', {class: 'm-risks'}, risks.map(r => h('li', {id: r.id, 'data-risk': r.id},
          h('div', {class: 'chips'}, led(r.status === 'realized' ? 'bad' : 'info'), idLink(project, r.id), r.status === 'realized' ? liveChip('meth.risks.realizedChip', 'warn') : liveChip('meth.risks.openChip', 'info')),
          para(r.statement, 'm-statement'),
          r.fallback ? h('p', {class: 'small'}, liveLabel('meth.risks.fallbackLabel'), words(r.fallback)) : null,
          r.statusNote ? h('p', {class: 'small muted'}, words(r.statusNote)) : null,
          (r.dependsOn || []).length ? h('p', {class: 'small muted'}, liveLabel('meth.risks.dependsOn'), idLinks(project, r.dependsOn)) : null,
          raisedLine(project, r.raisedIn),
          sourceList(project, r.sources),
        )))
      : h('p', {class: 'muted small'}, liveLabel('meth.risks.empty')),
    {count: risks.length, className: 'm-risks-panel'},
  );
}

// Plans the user asked for that no record tests or produced yet: they are no node of the map
// and sit on no other list. The request is the user's words as stored; a prediction, if
// there is one, is the agent's and says so. Read-only: no button, no act.
function requestedPlansPanel(project, plans) {
  if (!Array.isArray(plans) || !plans.length) return null;
  return panel(liveLabel('meth.requestedPlans.heading'),
    h('ul', {class: 'm-requested-plans'}, plans.map(p => h('li', {id: p.id, 'data-plan': p.id},
      h('div', {class: 'chips'}, idLink(project, p.id), p.recordedAt ? h('span', {class: 'muted small'}, ` ${day(p.recordedAt)}`) : null),
      para(p.title || p.id, 'm-statement'),
      wordsView(p.words, project),
      p.prediction
        ? h('div', {class: 'm-plan-prediction'},
            h('p', {class: 'small muted'}, p.predictionBy ? liveLabel('meth.requestedPlans.predictionBy', {by: p.predictionBy}) : liveLabel('meth.requestedPlans.prediction')),
            para(p.prediction, 'small'))
        : null,
    ))),
    {count: plans.length, className: 'm-requested-plans-panel'},
  );
}

function topicsPanel(project, topics) {
  return panel(liveLabel('meth.topics.heading'),
    table([liveLabel('meth.topics.colTopic'), liveLabel('meth.topics.colTitle'), liveLabel('meth.topics.colRounds'), liveLabel('meth.topics.colDocuments'), liveLabel('meth.topics.colOpenBatches'), liveLabel('meth.topics.colUpdated')], topics.map(t => [
      h('a', {class: 'num', href: route.methodologyTopic(project, t.id)}, t.id),
      h('a', {href: route.methodologyTopic(project, t.id)}, words(t.title || t.id)),
      h('span', {class: 'num'}, `${t.rounds ?? 0}`, t.openRound ? liveLabel('meth.topics.openRound', {round: t.openRound}) : ''),
      h('span', {class: 'num'}, String(t.documents ?? 0)),
      h('span', {class: 'num'}, String(t.openBatches ?? 0), t.uninstructedBatches ? h('span', {class: 'muted small'}, liveLabel('meth.topics.uninstructed', {count: t.uninstructedBatches})) : null),
      h('span', {class: 'date'}, day(t.updated) || '—'),
    ]), {className: 'm-topics-table', empty: tx('meth.topics.empty'), cols: ['id', 'text', 'num', 'num', 'num', 'num']}),
    {count: topics.length, className: 'm-topics-panel'},
  );
}

// ---- Working agreements and the glossary (spec 6.2 item 7, 15 A12) -----------------------

const PROPOSED_MARK = () => liveChip('meth.proposed.mark', 'warn', undefined, {'data-mark': 'proposed'});

function agreementItem(project, a, act) {
  const shown = {status: a.status, text: a.text, note: a.note ?? ''};
  const proposed = a.status === 'proposed';
  return h('li', {class: `m-agreement${proposed ? ' is-proposed' : ''}`, 'data-agreement': a.id},
    h('div', {class: 'chips'}, h('span', {class: 'num'}, a.id), proposed ? PROPOSED_MARK() : liveChip('meth.inForce.chip', 'ok')),
    para(a.text),
    a.note ? h('p', {class: 'small muted'}, words(a.note)) : null,
    wordsView(a.words, project),
    h('div', {class: 'm-actions'}, proposed
      ? [
          h('button', {type: 'button', class: 'btn small primary', 'data-act': 'approve', onclick: () => act(`agreements/${enc(a.id)}/approve`, {shown}, tx('meth.agreement.doneApprove', {id: a.id}))}, liveLabel('meth.action.agree')),
          h('button', {type: 'button', class: 'btn small ghost', 'data-act': 'reject', onclick: () => act(`agreements/${enc(a.id)}/retire`, {shown}, tx('meth.agreement.doneReject', {id: a.id}))}, liveLabel('meth.action.reject')),
        ]
      : h('button', {type: 'button', class: 'btn small ghost', 'data-act': 'retire', onclick: () => act(`agreements/${enc(a.id)}/retire`, {shown}, tx('meth.agreement.doneRetire', {id: a.id}))}, liveLabel('meth.action.retire'))),
  );
}

function termItem(project, t, act) {
  const shown = {version: t.version, status: t.status, term: t.term, definition: t.definition};
  const proposed = t.status === 'proposed';
  const edited = h('textarea', {'aria-label': tx('meth.term.definitionAria', {term: t.term})}, t.definition || '');
  bind(edited, 'aria-label', api => api.t('meth.term.definitionAria', {term: t.term}));
  return h('li', {class: `m-term${proposed ? ' is-proposed' : ''}`, 'data-term': t.id},
    h('div', {class: 'chips'}, h('span', {class: 'num'}, t.id), proposed ? PROPOSED_MARK() : liveChip('meth.inForce.chip', 'ok')),
    h('p', null, h('strong', null, words(t.term)), ' — ', words(t.definition)),
    (t.aliases || []).length ? h('p', {class: 'small muted'}, liveLabel('meth.term.aliasesLabel'), t.aliases.join('、')) : null,
    t.note ? h('p', {class: 'small muted'}, words(t.note)) : null,
    wordsView(t.words, project),
    proposed
      ? [
          h('div', {class: 'm-actions'},
            h('button', {type: 'button', class: 'btn small primary', 'data-act': 'agree', onclick: () => act(`glossary/${enc(t.id)}/agree`, {shown}, tx('meth.term.doneAgree', {term: t.term}))}, liveLabel('meth.action.agree')),
            h('button', {type: 'button', class: 'btn small ghost', 'data-act': 'reject', onclick: () => act(`glossary/${enc(t.id)}/retire`, {shown}, tx('meth.term.doneReject', {term: t.term}))}, liveLabel('meth.action.reject')),
          ),
          h('details', {class: 'm-edit-agree'}, h('summary', {class: 'small'}, liveLabel('meth.term.editSummary')),
            edited,
            h('button', {type: 'button', class: 'btn small', 'data-act': 'edit-agree', onclick: () => {
              // Only a definition the user changed is sent: an unchanged one is a plain agree (ruling 83).
              const changed = plainText(fieldValue(edited)) !== plainText(t.definition);
              return act(`glossary/${enc(t.id)}/agree`, changed ? {shown, definition: fieldValue(edited)} : {shown}, changed ? tx('meth.term.doneEditAgree', {term: t.term}) : tx('meth.term.doneAgree', {term: t.term}));
            }}, liveLabel('meth.term.editAgreeBtn')),
          ),
        ]
      : h('div', {class: 'm-actions'}, h('button', {type: 'button', class: 'btn small ghost', 'data-act': 'retire', onclick: () => act(`glossary/${enc(t.id)}/retire`, {shown}, tx('meth.term.doneRetire', {term: t.term}))}, liveLabel('meth.action.retire'))),
  );
}

function footer(project, d, act) {
  const agreements = d.agreements || [], terms = d.glossary || [];
  const proposed = list => list.filter(x => x.status === 'proposed').length;
  const fold = (cls, titleKey, list, item, emptyKey) => asSection(h('details', {class: `m-fold ${cls}`},
    h('summary', null, liveLabel(titleKey), ' ', chip(String(list.length)), proposed(list) ? [' ', liveChip('meth.footer.proposedCount', 'warn', {count: proposed(list)}, null)] : null),
    list.length ? h('ul', {class: 'm-fold-list'}, list.map(x => item(project, x, act))) : h('p', {class: 'muted small'}, liveLabel(emptyKey))), cls.slice(2));
  const parts = {
    agreements: Array.isArray(d.agreements) ? fold('m-agreements', 'meth.footer.agreementsTitle', agreements, agreementItem, 'meth.footer.agreementsEmpty') : null,
    glossary: Array.isArray(d.glossary) ? fold('m-glossary', 'meth.footer.glossaryTitle', terms, termItem, 'meth.footer.glossaryEmpty') : null,
  };
  return {node: h('section', {class: 'm-footer'}, parts.agreements, parts.glossary), ...parts};
}

// ---- the queue (6.4) --------------------------------------------------------------------------

const QUEUE_KINDS = {'blueprint-proposal': 'meth.queue.kind.blueprintProposal', 'ruling-text': 'meth.queue.kind.rulingText', 'decision-open': 'meth.queue.kind.decisionOpen', 'decision-review': 'meth.queue.kind.decisionReview'};

function queuePanel(project, queue) {
  const items = queue.items || [];
  const jump = id => e => {
    const target = typeof document.getElementById === 'function' ? document.getElementById(id) : null;
    if (target) { e.preventDefault?.(); jumpTo(target, 'center'); }
  };
  const itemLink = i => i.queueKind === 'blueprint-proposal'
    ? h('a', {href: route.methodologyBlueprint(project)}, liveLabel('meth.queue.item.blueprint', {revision: i.revision ?? ''}))
    : h('a', {href: route.methodologyRecord(project, i.id), onclick: jump(i.id)}, i.label ? `${i.label} ` : '', i.id);
  const itemTitle = i => i.queueKind === 'blueprint-proposal' ? (i.reason || '') : (i.title || '');
  return panel(liveLabel('meth.queue.heading'),
    items.length
      ? h('ul', {class: 'm-queue'}, items.map(i => h('li', {'data-queue': i.queueKind, 'data-id': i.id},
          QUEUE_KINDS[i.queueKind] ? liveChip(QUEUE_KINDS[i.queueKind], 'warn') : chip(i.queueKind, 'warn'), ' ',
          itemLink(i),
          ' ', words(itemTitle(i)),
        )))
      : h('p', {class: 'muted small'}, liveLabel('meth.queue.empty')),
    {count: queue.count ?? items.length, tone: (queue.count ?? items.length) ? 'warn' : undefined, className: 'm-queue-panel'},
  );
}

// ---- the page ---------------------------------------------------------------------------------

// How many decisions sit in each state; `agentDefault` and the user's `decided` groups are
// disjoint lists.
function decisionCounts(decisions) {
  const p = decisions || {};
  const open = (p.open || []).length, review = (p.review || []).length, agent = (p.agentDefault || []).length;
  const decided = (p.decided || []).reduce((n, g) => n + (g.decisions || []).length, 0);
  return {open, review, decided, agent, closed: decided + agent, total: open + review + decided + agent};
}

// The instruments of the page head: what is closed, how the rulings spread over the sets, how
// many topics are in a round. Each reads only counts the payload carries.
function instruments(d, rulings, counts) {
  const sets = rulings.sets || [];
  const topics = d.topics || [];
  const active = topics.filter(t => t.openRound).length;
  const batches = topics.reduce((n, t) => n + (Number(t.openBatches) || 0), 0);
  return [
    gauge({label: liveLabel('meth.inst.decisionsClosed'), value: counts.closed, of: counts.total, share: counts.total ? counts.closed / counts.total : 0, className: 'm-gauge-closed'}),
    gauge({label: liveLabel('meth.inst.rulingsBySet'), value: rulings.inForce ?? sets.reduce((n, set) => n + inForce(set), 0),
      segments: sets.map((set, i) => ({key: set.key, lane: String(i % 8), weight: inForce(set)})), className: 'm-gauge-sets'}),
    gauge({label: liveLabel('meth.inst.topicsActive'), value: active, of: topics.length,
      note: batches ? liveLabel('meth.inst.openBatches', {count: batches}) : null, className: 'm-gauge-topics'}),
  ];
}

// The page's sections in reading order, with the key the index and the lights use.
const SECTION_LABELS = {
  queue: 'meth.queue.heading', topics: 'meth.topics.heading', rulings: 'meth.ruling.heading',
  decisions: 'meth.decision.heading', questions: 'meth.questions.heading', risks: 'meth.risks.heading',
  requestedPlans: 'meth.index.requestedPlans', agreements: 'meth.footer.agreementsTitle', glossary: 'meth.footer.glossaryTitle',
};

export async function methodologyPage(ctx) {
  const project = ctx.project, base = apiBase(project);
  const node = h('div', {class: 'methodology-page'});
  const flash = flashBox();
  let spy = null;
  const reload = async () => {
    const d = (await ctx.api(base)).data;
    build(d);
  };
  const act = actor(ctx, base, reload, flash);
  function build(d) {
    spy?.disconnect?.();
    clear(node);
    const queue = d.queue || null;
    const rulings = d.rulings || {sets: []};
    const sets = rulings.sets || [];
    const counts = decisionCounts(d.decisions);
    const questions = d.questions || [], risks = d.risks || [];
    const plans = Array.isArray(d.requestedPlans) ? d.requestedPlans : null;
    const waiting = queue ? (queue.count ?? (queue.items || []).length) : 0;
    const inForceCount = rulings.inForce ?? sets.reduce((n, set) => n + inForce(set), 0);
    // The page is one reading column beside a sticky index: the primary display (title and
    // instruments) and the status lights on top, then every section in order. The working
    // agreements and the glossary close the column as folds.
    const foot = footer(project, d, act);
    const setEls = {};
    const proposedOf = list => (Array.isArray(list) ? list.filter(x => x.status === 'proposed').length : 0);
    const entries = [
      {key: 'queue', el: queue ? asSection(queuePanel(project, queue), 'queue') : null, count: waiting},
      {key: 'topics', el: asSection(topicsPanel(project, d.topics || []), 'topics'), count: (d.topics || []).length},
      {key: 'rulings', el: asSection(rulingsPanel(project, rulings, act, setEls), 'rulings'), count: inForceCount,
        subs: sets.map((set, i) => ({key: set.key, lane: String(i % 8), count: inForce(set), el: setEls[set.key],
          label: h('span', null, `${set.letter} · `, setTitleKey(set.key) ? liveLabel(setTitleKey(set.key)) : set.key)}))},
      {key: 'decisions', el: asSection(decisionsPanel(project, d.decisions, act), 'decisions'), count: counts.total},
      {key: 'questions', el: asSection(questionsPanel(project, questions), 'questions'), count: questions.length},
      {key: 'risks', el: asSection(risksPanel(project, risks), 'risks'), count: risks.length},
      {key: 'requestedPlans', el: asSection(requestedPlansPanel(project, plans), 'requestedPlans'), count: (plans || []).length},
      {key: 'agreements', el: foot.agreements, count: (d.agreements || []).length},
      {key: 'glossary', el: foot.glossary, count: (d.glossary || []).length},
    ].filter(e => e.el).map(e => ({...e, label: liveLabel(SECTION_LABELS[e.key])}));
    // A light takes the reader to its section, and only when the section is on the page.
    const to = key => {
      const el = entries.find(e => e.key === key)?.el;
      return el ? () => jumpTo(el) : null;
    };
    const proposed = proposedOf(d.agreements) + proposedOf(d.glossary);
    const lit = (n, tone) => (n ? tone : 'off');
    const lights = annunciator([
      queue ? {key: 'waiting', label: liveLabel('meth.ann.waiting'), count: waiting, tone: lit(waiting, 'warn'), onSelect: to('queue')} : null,
      Array.isArray(d.agreements) || Array.isArray(d.glossary)
        ? {key: 'proposed', label: liveLabel('meth.ann.proposed'), count: proposed, tone: lit(proposed, 'warn'), onSelect: to(proposedOf(d.agreements) || !Array.isArray(d.glossary) ? 'agreements' : 'glossary')}
        : null,
      {key: 'risks', label: liveLabel('meth.ann.risks'), count: risks.length, tone: risks.some(r => r.status === 'realized') ? 'bad' : lit(risks.length, 'info'), onSelect: to('risks')},
      {key: 'questions', label: liveLabel('meth.ann.questions'), count: questions.length, tone: lit(questions.length, 'info'), onSelect: to('questions')},
      plans ? {key: 'requestedPlans', label: liveLabel('meth.ann.requestedPlans'), count: plans.length, tone: lit(plans.length, 'info'), onSelect: to('requestedPlans')} : null,
      {key: 'rulings', label: liveLabel('meth.ann.rulings'), count: inForceCount, tone: rulings.overLimit ? 'warn' : lit(inForceCount, 'ok'), onSelect: to('rulings')},
      {key: 'decisions', label: liveLabel('meth.ann.decisions'), count: counts.total, tone: counts.open + counts.review ? 'warn' : lit(counts.total, 'ok'), onSelect: to('decisions')},
    ], {className: 'm-lights'});
    lights.setAttribute('aria-label', tx('meth.ann.aria'));
    bind(lights, 'aria-label', api => api.t('meth.ann.aria'));
    const shell = sectionShell(entries, [entries.filter(e => !['agreements', 'glossary'].includes(e.key)).map(e => e.el), foot.node], {ariaKey: 'meth.index.aria'});
    node.append(...[
      pfd(
        pageHead({
          crumbs: [{label: liveLabel('meth.page.title')}],
          title: liveLabel('meth.page.title'),
          chips: [queue ? liveChip('meth.page.waitingChip', queue.count ? 'warn' : 'ok', {count: queue.count}, null) : null, d.adopted === false ? liveChip('meth.page.notAdoptedChip', 'muted') : null],
          meta: [
            h('span', {class: 'm-summary'}, liveLabel('meth.page.summary', {count: inForceCount, sets: sets.length})),
            h('span', {class: 'm-blueprint-link'}, h('a', {href: route.methodologyBlueprint(project)}, liveLabel('meth.page.blueprintLink'))),
          ],
        }),
        instruments(d, rulings, counts)),
      lights,
      flash.node,
      rulings.overLimit ? h('p', {class: 'm-over-limit', role: 'note'}, liveLabel('meth.page.overLimit', {count: rulings.inForce, limit: rulings.softLimit})) : null,
      shell.node,
    ].filter(Boolean));
    spy = shell.follow();
    renderMath(node)?.catch?.(() => {});
  }
  await reload();
  return {node, title: tx('meth.page.title'), titleFn: () => tx('meth.page.title'), dispose: () => spy?.disconnect?.()};
}

// ---- a record's own page ----------------------------------------------------------------------

const SCALAR = value => value === null || ['string', 'number', 'boolean'].includes(typeof value);
const HIDDEN_FIELDS = new Set(['id', 'kind', 'title', 'via', 'shadowed']);

function recordBody(project, r, d) {
  const parts = [];
  if (r.kind === 'decision') {
    parts.push(para(r.question, 'm-question'), optionList(r));
    if (r.reasons) parts.push(h('p', {class: 'small'}, liveLabel('meth.label.reason'), words(r.reasons)));
    if (r.methodRef) parts.push(h('p', {class: 'small'}, liveLabel('meth.decision.methodRef'), words(r.methodRef)));
  } else if (r.kind === 'annotation' && !d?.archive) {
    parts.push(annotationView(project, r, d?.replies));
  } else if (r.kind === 'ruling') {
    if (r.text !== null && r.text !== undefined) parts.push(para(r.text, 'm-ruling-text'));
    if ((r.texts || []).length) {
      parts.push(table([liveLabel('meth.texts.colSeq'), liveLabel('meth.texts.colAction'), liveLabel('meth.texts.colText'), liveLabel('meth.texts.colReason'), liveLabel('meth.texts.colStatus'), liveLabel('meth.texts.colBy')], r.texts.map(t => [
        String(t.seq ?? ''), TEXT_ACTIONS[t.action] ? tx(textActionKey(t.action)) : t.action, words(t.body), words(t.reason || ''), t.status, idLink(project, t.proposedIn),
      ]), {className: 'm-texts'}));
    }
  } else if (r.kind === 'finding') {
    parts.push(findingView(project, r));
  } else if (r.kind === 'question') {
    parts.push(para(r.text, 'm-statement'));
    if (r.answer) parts.push(h('p', {class: 'small'}, liveLabel('meth.record.answerLabel'), words(r.answer)));
    parts.push(raisedLine(project, r.raisedIn));
  } else if (r.kind === 'risk') {
    parts.push(para(r.statement, 'm-statement'));
    if (r.fallback) parts.push(h('p', {class: 'small'}, liveLabel('meth.risks.fallbackLabel'), words(r.fallback)));
    parts.push(raisedLine(project, r.raisedIn));
  } else if (r.kind === 'topic') {
    parts.push(h('p', null, h('a', {class: 'btn small', href: route.methodologyTopic(project, r.id)}, liveLabel('meth.record.topicOpenBtn'))));
  } else if (r.kind === 'document') {
    parts.push(h('p', null, h('a', {class: 'btn small', href: documentHref(project, {...r, pageTarget: d?.pageTarget})}, liveLabel('meth.record.documentOpenBtn'))));
  } else if (typeof r.text === 'string') {
    parts.push(para(r.text, 'm-statement'));
  } else if (typeof r.term === 'string') {
    parts.push(h('p', null, h('strong', null, words(r.term)), ' — ', words(r.definition || '')));
  }
  const fields = scalarFields(r, 'meth.record.fieldsTitle', HIDDEN_FIELDS);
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
  const at = row.doc_id ? documentHref(project, row, {version: row.version_seq, ann: row.address || row.id}) : null;
  return h('div', {class: 'm-annotation', 'data-annotation': row.id || ''},
    h('div', {class: 'chips'}, chip(row.status || '—', row.status === 'settled' ? 'ok' : 'info'), row.kind ? chip(row.kind) : null,
      row.author_type ? chip(row.author_type === 'agent' ? (row.author_model ? tx('meth.annotation.agentWithModel', {model: row.author_model}) : tx('meth.annotation.agent')) : (row.origin === 'relayed' ? tx('meth.annotation.relayed') : row.author_type), 'muted') : null),
    at ? h('p', {class: 'small'}, h('a', {href: at}, `${docLabel(row.doc_id)} v${row.version_seq}`), row.published_at || row.created_at ? h('span', {class: 'muted'}, ` · ${dateTime(row.published_at || row.created_at)}`) : null) : null,
    anchor.exact ? h('blockquote', {class: 'm-anchor-quote'}, words(anchor.exact)) : null,
    row.body ? para(row.body, 'm-annotation-body') : null,
    (replies || []).length
      ? h('ul', {class: 'm-replies'}, replies.map(x => h('li', {'data-reply': String(x.reply_id ?? '')},
          h('p', {class: 'small muted'}, x.author_type === 'agent' ? (x.author_model ? tx('meth.annotation.agentWithModel', {model: x.author_model}) : tx('meth.annotation.agent')) : (x.author_type || ''), x.created_at ? ` · ${dateTime(x.created_at)}` : ''),
          para(x.body))))
      : h('p', {class: 'small muted'}, liveLabel('meth.annotation.noReplies')),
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
          h('strong', null, words(o.label ?? '')), o.description ? [' — ', words(o.description)] : null, o.recommended ? [' ', liveChip('meth.old.recommendedChip', 'info')] : null)))
      : null,
    answered
      ? h('div', {class: 'm-old-answer'},
          h('p', {class: 'small muted'}, liveLabel('meth.old.answeredBy', {by: row.answered_by || '—'}), row.answered_at ? liveLabel('meth.old.answeredDate', {date: dateTime(row.answered_at)}) : '', row.answer_review && row.answer_review !== 'n/a' ? liveLabel('meth.old.reviewSuffix', {review: row.answer_review}) : ''),
          row.answer_option ? h('p', null, liveLabel('meth.old.optionLabel'), h('strong', null, words(row.answer_option))) : null,
          row.answer_text ? para(row.answer_text) : null,
          row.answer_quote ? h('p', {class: 'small'}, liveLabel('meth.old.answerQuoteLabel'), words(row.answer_quote)) : null)
      : h('p', {class: 'small muted'}, liveLabel('meth.old.noAnswer')),
    row.withdrawn_reason ? h('p', {class: 'm-withdrawn small'}, liveLabel('meth.old.withdrawnReason'), words(row.withdrawn_reason)) : null,
  );
}

// An old ruling of decisions.sqlite: its title, text, reason and status.
function oldRulingView(row) {
  return h('div', {class: 'm-old-ruling'},
    row.title ? h('p', null, h('strong', null, words(row.title))) : null,
    row.decided ? para(row.decided, 'm-ruling-text') : null,
    row.reason ? h('p', {class: 'small'}, liveLabel('meth.label.reason'), words(row.reason)) : null,
    h('p', {class: 'small muted'}, [row.status, row.date, row.confirmed_by ? tx('meth.oldRuling.confirmedBy', {by: row.confirmed_by}) : null].filter(Boolean).join(' · ')),
  );
}

export function scalarFields(row, title, hidden = new Set()) {
  const fields = Object.entries(row || {}).filter(([key, value]) => !hidden.has(key) && SCALAR(value) && value !== '' && value !== null);
  return fields.length
    ? h('details', {class: 'm-fields'}, h('summary', {class: 'small'}, title.startsWith('meth.') ? liveLabel(title) : title),
        h('dl', {class: 'm-field-list small'}, fields.map(([key, value]) => [h('dt', null, key), h('dd', null, words(String(value)))])))
    : null;
}

// `recordFields`: the record's own fields, shown only when the old row is gone (the old row's
// fields are what the record's own repeat).
function archivePanel(project, d, recordFields) {
  const a = d.archive;
  if (!a) return null;
  const row = a.row;
  const view = !row ? h('p', {class: 'muted small'}, liveLabel('meth.archive.emptyRow'))
    : a.table === 'user_decisions' ? oldQuestionView(row)
    : a.table === 'annotations' ? annotationView(project, row, d.replies)
    : a.table === 'decisions' ? oldRulingView(row)
    : para(row.statement ?? row.title ?? row.decided ?? '', 'm-statement');
  return panel(liveLabel('meth.archive.heading'),
    h('div', {class: 'm-archive', 'data-table': a.table || ''},
      h('p', {class: 'small muted'}, liveChip('meth.archive.chip', 'muted'), ` ${a.table || ''}${a.key ? ` · ${a.key}` : ''}`),
      view,
      row ? scalarFields(row, 'meth.record.oldFieldsTitle') : recordFields,
    ),
    {className: 'm-archive-panel'},
  );
}

// What replaced an archive record: the records that supersede it, the working agreements
// that replace it and the terms resting on it; said plainly when nothing does.
export function successorsPanel(project, s) {
  const items = [
    ...(s?.supersedes || []).map(x => h('li', {'data-successor': x.id}, idLink(project, x.id), x.kind ? h('span', {class: 'muted small'}, ` ${x.kind}`) : null, h('span', {class: 'muted small'}, liveLabel('meth.successors.supersedesSuffix')))),
    ...(s?.agreements || []).map(x => h('li', {'data-successor': x.id}, idLink(project, x.id), x.status ? [' ', chip(x.status)] : null, ' ', words(x.text || ''), h('span', {class: 'muted small'}, liveLabel('meth.successors.agreementSuffix')))),
    ...(s?.terms || []).map(x => h('li', {'data-successor': x.id}, idLink(project, x.id), ' ', words(x.term || ''), h('span', {class: 'muted small'}, liveLabel('meth.successors.termSuffix')))),
  ];
  return panel(liveLabel('meth.successors.heading'),
    items.length ? h('ul', {class: 'm-successors'}, items) : h('p', {class: 'm-no-successor'}, liveLabel('meth.successors.empty')),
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
    h('span', {class: 'small muted'}, by ? liveLabel('meth.prediction.labelBy', {by}) : liveLabel('meth.prediction.label')),
    words(text));
}

function tracePanel(project, trace) {
  if (!trace) return null;
  const item = x => h('li', null, idLink(project, x.id), x.kind ? h('span', {class: 'muted small'}, ` ${x.kind}`) : null, x.status ? [' ', chip(x.status)] : null, x.depth > 1 ? h('span', {class: 'muted small'}, liveLabel('meth.trace.depthSuffix', {depth: x.depth})) : null);
  const list = (title, items) => (items || []).length ? h('section', null, h('h3', null, title), h('ul', null, items.map(item))) : null;
  return panel(liveLabel('meth.trace.heading'),
    h('div', {class: 'm-trace'},
      (trace.findings || []).length ? h('section', null, h('h3', null, liveLabel('meth.trace.findings')), trace.findings.map(f => findingView(project, f))) : null,
      (trace.plans || []).length ? h('section', null, h('h3', null, liveLabel('meth.trace.plans')), h('ul', null, trace.plans.map(pl => h('li', null, h('a', {href: route.plan(project, pl.id)}, pl.id), pl.prediction ? [' · ', predictionView(pl.prediction, pl.recordedBy)] : null, (pl.produced || []).length ? [' → ', idLinks(project, pl.produced)] : null)))) : null,
      list(liveLabel('meth.trace.dependents'), trace.dependents),
      list(liveLabel('meth.trace.dependsOn'), trace.dependsOn),
      list(liveLabel('meth.trace.supersedes'), trace.supersedes),
      list(liveLabel('meth.trace.raisedIn'), trace.raisedIn),
    ),
    {className: 'm-trace-panel'},
  );
}

// Where an Overview doc-scoped annotation's record page sends the reader:
// its document's own page (plan/ev/note), opening the annotation there.
// Only an Overview doc (kind/pageTarget in the record payload) redirects;
// a discussion-doc annotation keeps its record page, and an archived
// annotation keeps its archive panel.
export function annotationDocTarget(project, r, d) {
  if (!r || r.kind !== 'annotation' || d?.archive) return null;
  const docId = r.doc_id || r.docId || r.scope_id;
  if (!docId) return null;
  const target = r.pageTarget || d?.pageTarget || null;
  const kind = r.docKind || r.doc_kind || target?.docKind;
  if (!['plan', 'evidence', 'result', 'analysis'].includes(kind)) return null;
  const localNo = r.local_no ?? r.localNo;
  const annRef = r.address || (localNo ? `${docId}/ANN-${localNo}` : r.id);
  return documentHref(project, {...r, pageTarget: target}, {version: r.version_seq ?? r.versionSeq, ann: annRef});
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
  // An Overview doc-scoped annotation lives on its document page: the
  // record payload's pageTarget gives the kind-aware href, which the shell
  // wrapper in pages.js replaceStates to and renders.
  const docHref = annotationDocTarget(project, r, d);
  // A migrated standing is not the user's words: it has a panel of its own.
  const migrated = (d.words || []).filter(w => w.kind === 'migrated');
  const userWords = (d.words || []).filter(w => w.kind !== 'migrated');
  const body = recordBody(project, r, d);
  const node = h('div', {class: 'methodology-record'},
    pageHead({
      crumbs: [{label: liveLabel('meth.page.title'), href: route.methodology(project)}, {label: r.id}],
      title: h('span', null, words(r.title || r.id)),
      chips: [r.kind ? chipEnum('kind', r.kind, 'info') : null, status ? chipEnum('status', status) : null, r.via === 'alias' ? liveChip('meth.record.aliasChip', 'muted', {id: r.id}, null) : null],
      meta: [r.createdAt ? liveLabel('meth.record.createdMeta', {date: day(r.createdAt)}) : null, r.createdBy ? liveLabel('meth.record.bySuffix', {by: r.createdBy}) : null],
    }),
    annotationSourceLinks(project, d.annotationSources),
    (d.supersededBy || []).length ? h('p', {class: 'm-superseded', role: 'note'}, liveLabel('meth.record.supersededBy'), idLinks(project, d.supersededBy.map(x => x.id))) : null,
    // An archive record whose own body is empty has its content in the Archive panel: no panel
    // that would hold only a folded Fields list.
    d.archive && !body.parts.length ? null : panel(r.kind === 'decision' ? liveLabel('meth.record.titleDecision') : (r.kind ? enumLab('kind', r.kind) : liveLabel('meth.record.titleRecord')), h('div', {class: 'm-record-body'}, body.parts, body.fields)),
    archivePanel(project, d, body.fields),
    d.archive ? successorsPanel(project, d.successors) : null,
    (d.sources || []).length ? panel(liveLabel('meth.record.sourcesHeading'), sourceList(project, d.sources), {count: d.sources.length}) : null,
    migrated.length || r.standing
      ? panel(liveLabel('meth.migrated.head'), h('div', {class: 'm-words'}, migrated.length ? migrated.map(w => migratedView(project, w, {head: false})) : migratedView(project, null, {standing: r.standing, head: false})), {count: migrated.length || undefined, className: 'm-migrated-panel'})
      : null,
    userWords.length ? panel(liveLabel('meth.record.wordsHeading'), wordsView(userWords, project), {count: userWords.length, className: 'm-words-panel'}) : null,
    linkList(project, d.links) ? panel(liveLabel('meth.record.linksHeading'), linkList(project, d.links)) : null,
    tracePanel(project, trace),
    (d.history || []).length
      ? panel(liveLabel('meth.record.historyHeading'), table([liveLabel('meth.texts.colSeq'), liveLabel('meth.record.historyColAction'), liveLabel('meth.record.historyColActor'), liveLabel('meth.record.historyColAt')], d.history.map(e => [String(e.seq ?? ''), e.action, e.actor, h('span', {class: 'date'}, String(e.at || '').slice(0, 16).replace('T', ' '))]), {className: 'm-history'}), {count: d.history.length})
      : null,
  );
  renderMath(node)?.catch?.(() => {});
  return {node, title: r.id, docHref};
}

// ---- a markdown source (3.8) ------------------------------------------------------------------

export async function sourcePage(ctx) {
  const project = ctx.project, ref = ctx.arg;
  const d = (await ctx.api(`${apiBase(project)}/sources/${enc(ref)}/view`)).data;
  const node = h('div', {class: 'methodology-source'},
    pageHead({
      crumbs: [{label: liveLabel('meth.page.title'), href: route.methodology(project)}, d.rec ? {label: d.rec, href: route.methodologyRecord(project, d.rec)} : null, {label: liveLabel('meth.source.crumbSource', {ref: d.ref})}].filter(Boolean),
      title: h('span', null, words(d.title || d.path || tx('meth.source.crumbSource', {ref: d.ref}))),
      chips: [chip(d.kind || 'markdown', 'info'), sourceStateKey(d.state) ? liveChip(sourceStateKey(d.state), 'warn', undefined, {'data-state': d.state}) : null],
      meta: [h('code', null, d.path || ''), d.anchor ? ` § ${d.anchor}` : null],
    }),
    prose(d.html || '', 'm-source-prose'),
  );
  return {node, title: tx('meth.source.crumbSource', {ref: d.ref}), titleFn: () => tx('meth.source.crumbSource', {ref: d.ref})};
}

// The project's home: the user's queue as four counts with links (6.4).
export function queueCounts(project, queue) {
  const link = route.methodology(project);
  const line = (n, key) => h('li', {class: n ? 'has-items' : null}, h('a', {href: link}, h('b', {class: 'num'}, String(n || 0)), ' ', liveLabel(key)));
  return h('div', {class: 'm-home-queue', 'data-count': String(queue.count || 0)},
    h('ul', {class: 'm-home-counts'},
      line(queue.blueprintProposals, 'meth.queueCount.blueprintProposals'),
      line(queue.rulingTexts, 'meth.queueCount.rulingTexts'),
      line(queue.openDecisions, 'meth.queueCount.openDecisions'),
      line(queue.reviewDecisions, 'meth.queueCount.reviewDecisions'),
    ),
    h('a', {class: 'btn small', href: link}, liveLabel('meth.queueCount.openPageBtn')),
  );
}
