// The Methodology Blueprint page, `#/p/<p>/methodology/blueprint`: where the method stands
// across parts and phases, the ordered pipeline, approved-version changes, and every live
// record under its group. States are never typed here: they come computed from the server
// payload; this module only renders them and sends user acts with what the page showed.
import {h, chip, clear, commandBlock, dayLabel, holdCard, icon, mutate, pageHead, pressedButton, route} from '/research/ui.js';
import {mathNodes, renderMath} from '/research/math.js';
import {t, bind, formatError} from '/research/i18n-research.js';
import {toast} from '/research/actions.js';
import {openDecision, reviewDecision, idLink, flashBox, fieldValue} from '/research/methodology.js';

const enc = encodeURIComponent;

const STATE_SYMBOLS = {
  settled: '●',
  settled_unconfirmed: '◐',
  only_in_document: '◇',
  open: '○',
  under_review: '↻',
  in_conflict: '≠',
  missing: '✕',
  postponed: '◷',
};
const LEGEND_STATES = ['settled', 'settled_unconfirmed', 'only_in_document', 'open', 'under_review', 'in_conflict', 'missing', 'postponed'];
const GROUP_ORDER = ['not_placed', 'now', 'later', 'parked', 'principle', 'overtaken'];
const STATUS_TONE = {
  open: 'warn',
  review: 'warn',
  proposed: 'warn',
  realized: 'bad',
  decided: 'ok',
  'in-force': 'ok',
  answered: 'ok',
  superseded: 'muted',
  withdrawn: 'muted',
  retired: 'muted',
  rejected: 'bad',
  converted: 'muted',
  dropped: 'muted',
};

const lab = (key, params) => {
  const sp = h('span', null);
  bind(sp, 'text', (api) => api.t(key, params));
  return sp;
};
const tx = (key, params) => t(key, params);
const bindAttr = (el, attr, key, params) => {
  bind(el, attr, (api) => api.t(key, params));
  return el;
};
const chipLab = (key, tone, params, attrs) => {
  const c = chip(tx(key, params), tone, attrs);
  if (c) bind(c, 'text', (api) => api.t(key, params));
  return c;
};
const dateLab = (iso) => {
  const sp = h('span', {class: 'date'});
  bind(sp, 'text', () => dayLabel(iso));
  return sp;
};
const addClass = (el, name) => {
  const list = (el.getAttribute('class') || '').split(/\s+/).filter(Boolean);
  if (!list.includes(name)) list.push(name);
  el.setAttribute('class', list.join(' '));
};
const removeClass = (el, name) => {
  const list = (el.getAttribute('class') || '').split(/\s+/).filter(Boolean).filter((c) => c !== name);
  el.setAttribute('class', list.join(' '));
};
const notify = (message, options) => {
  try {
    toast(message, options);
  } catch {
    /* headless test shim */
  }
};
const statusTone = (rec) => STATUS_TONE[rec?.status || rec?.state] || 'muted';
const RECORD_STATUSES = new Set(['open', 'decided', 'review', 'in-force', 'proposed', 'answered', 'realized', 'superseded', 'withdrawn', 'retired', 'rejected', 'converted', 'dropped']);
const RECORD_KINDS = new Set(['ruling', 'decision', 'question', 'risk']);
const VERSION_STATUSES = new Set(['approved', 'proposed', 'rejected', 'replaced']);
const versionStatusText = (api, status) => (VERSION_STATUSES.has(status) ? api.t(`meth.blueprint.versionStatus.${status}`) : String(status || ''));
const versionStatusChip = (status, attrs) => {
  const value = status || '';
  if (!value) return null;
  return VERSION_STATUSES.has(value)
    ? chipLab(`meth.blueprint.versionStatus.${value}`, 'muted', null, attrs)
    : chip(value, 'muted', attrs);
};
const recordStatus = (rec) => rec?.status || rec?.state || '';
const recordStatusChip = (rec, attrs) => {
  const status = recordStatus(rec);
  if (!status) return null;
  return RECORD_STATUSES.has(status)
    ? chipLab(`meth.blueprint.recordStatus.${status}`, statusTone(rec), null, attrs)
    : chip(status, statusTone(rec), attrs);
};
const recordKindChip = (kind, attrs) => {
  const value = kind || '';
  if (!value) return null;
  return RECORD_KINDS.has(value)
    ? chipLab(`meth.blueprint.recordKind.${value}`, 'muted', null, attrs)
    : chip(value, 'muted', attrs);
};
const optValue = (opt) => {
  const prop = opt && opt.value !== undefined && opt.value !== null ? String(opt.value) : '';
  if (prop) return prop;
  const attr = opt && typeof opt.getAttribute === 'function' ? opt.getAttribute('value') : null;
  return attr === null || attr === undefined ? '' : String(attr);
};

function stateLabelNode(state) {
  const key = `meth.blueprint.state.${state}`;
  if (Object.prototype.hasOwnProperty.call(STATE_SYMBOLS, state)) return lab(key);
  return h('span', null, state || '');
}

function stateBadge(state, {compact = false} = {}) {
  const sym = STATE_SYMBOLS[state] || '?';
  return h('span', {class: `bp-state${compact ? ' is-compact' : ''}`, 'data-state': state || ''},
    h('span', {class: 'bp-state-symbol', 'aria-hidden': 'true'}, sym),
    h('span', {class: 'bp-state-label'}, stateLabelNode(state)),
  );
}

function stateChip(state) {
  return h('span', {class: 'chip bp-state-chip', 'data-state': state || ''},
    h('span', {class: 'bp-state-symbol', 'aria-hidden': 'true'}, STATE_SYMBOLS[state] || '?'), ' ',
    stateLabelNode(state),
  );
}

function specialStateBadge(kind, key, params) {
  const sym = kind === 'same' ? '=' : '–';
  return h('span', {class: `bp-state bp-state-${kind}`, 'data-state': kind},
    h('span', {class: 'bp-state-symbol', 'aria-hidden': 'true'}, sym),
    h('span', {class: 'bp-state-label'}, lab(key, params)),
  );
}

function recLink(project, id) {
  const a = idLink(project, id);
  if (!a) return null;
  a.setAttribute('data-record-link', String(id));
  addClass(a, 'bp-record-link');
  return a;
}

function commentList(comments) {
  if (!comments || !comments.length) return h('p', {class: 'muted small'}, lab('meth.blueprint.noComments'));
  return h('ul', {class: 'bp-comments-list'},
    comments.map((c) => h('li', {class: 'bp-comment', 'data-comment': String(c.commentId ?? c.comment_id ?? '')},
      h('p', {class: 'bp-comment-body'}, c.body || ''),
      h('p', {class: 'bp-comment-meta small muted'},
        [c.version !== null && c.version !== undefined ? `v${c.version}` : '', c.at || c.createdAt || ''].filter(Boolean).join(' · '),
      ),
    )),
  );
}

function makeSelect(options, current, attrs = {}) {
  const sel = h('select', attrs);
  const currentText = String(current ?? '');
  for (const opt of options) {
    const value = String(opt.value);
    const isSelected = value === currentText;
    const el = h('option', {value, selected: isSelected ? true : null}, opt.label !== undefined && opt.label !== null ? opt.label : (opt.labelKey ? tx(opt.labelKey, opt.params) : value));
    if (opt.labelKey) bind(el, 'text', (api) => api.t(opt.labelKey, opt.params));
    el.selected = isSelected;
    el.defaultSelected = isSelected;
    sel.append(el);
  }
  sel.value = currentText;
  return sel;
}

function diffCountParams(diff) {
  const d = diff || {};
  return {
    added: d.added || 0,
    removed: d.removed || 0,
    moved: d.moved || 0,
    reworded: d.reworded || 0,
    stateChanged: d.stateChanged || 0,
    recordsChanged: d.recordsChanged || 0,
    unchangedCount: d.unchangedCount || 0,
  };
}

function diffChangeItem(change) {
  const from = change.from || null;
  const to = change.to || null;
  const stepKey = change.stepKey || change.key || '';
  const title = (to && to.title) || (from && from.title) || stepKey;
  const flags = [];
  if (change.added) flags.push(['meth.blueprint.diffAdded', 'info']);
  if (change.removed) flags.push(['meth.blueprint.diffRemoved', 'bad']);
  if (change.moved) flags.push(['meth.blueprint.diffMoved', 'muted']);
  if (change.reworded) flags.push(['meth.blueprint.diffReworded', 'info']);
  if (change.stateChanged) flags.push(['meth.blueprint.diffStateChanged', 'warn']);
  if (change.recordsChanged) flags.push(['meth.blueprint.diffRecordsChanged', 'muted']);
  if (!flags.length) flags.push(['meth.blueprint.diffChanged', 'muted']);
  const item = h('li', {class: 'bp-diff-item', 'data-change': change.change || '', 'data-step': stepKey},
    h('div', {class: 'bp-diff-item-head'},
      h('span', {class: 'bp-diff-key num'}, stepKey), ' ',
      h('strong', null, title), ' ',
      flags.map(([key, tone]) => chipLab(key, tone)),
    ),
  );
  if (change.reworded && from && to) {
    if ((from.title || '') !== (to.title || '')) item.append(h('p', {class: 'small'}, lab('meth.blueprint.diffArrow', {from: from.title || '', to: to.title || ''})));
    if ((from.summary || '') !== (to.summary || '')) item.append(h('p', {class: 'small muted'}, lab('meth.blueprint.diffArrow', {from: from.summary || '', to: to.summary || ''})));
  }
  if (change.moved && from && to) {
    item.append(h('p', {class: 'small muted'}, lab('meth.blueprint.diffArrow', {from: `${from.phase || ''}/${from.part || ''}`, to: `${to.phase || ''}/${to.part || ''}`})));
  }
  if (change.stateChanged && from && to) {
    item.append(h('p', {class: 'small'}, stateBadge(from.state), ' → ', stateBadge(to.state)));
  }
  return item;
}

function diffChangesList(diff) {
  const changes = (diff && diff.changes) || [];
  if (!changes.length) return h('p', {class: 'muted small'}, lab('meth.blueprint.diffNoChanges'));
  return h('ul', {class: 'bp-diff-list'}, changes.map(diffChangeItem));
}

function diffBlock(diff, summaryKey) {
  return h('div', {class: 'bp-diff'},
    h('p', {class: 'bp-diff-counts small'}, lab(summaryKey, diffCountParams(diff))),
    diffChangesList(diff),
  );
}

function formulaBlock(formulaText) {
  const text = String(formulaText || '');
  const nodes = mathNodes(text);
  const hasMathSpan = nodes.some((n) => n && n.nodeType === 1 && typeof n.getAttribute === 'function' && n.getAttribute('class') === 'math');
  const formula = hasMathSpan
    ? h('div', {class: 'bp-formula'}, nodes)
    : h('div', {class: 'bp-formula'}, h('span', {class: 'math', 'data-tex': text, 'data-display': '1'}, text));
  return h('div', {class: 'bp-formula-wrap'},
    h('div', {class: 'bp-detail-label'}, lab('meth.blueprint.formula')),
    formula,
  );
}

function recordDetailItem(project, step, rec, actDecision, readOnly) {
  const id = rec.id || rec.rec_id;
  const item = h('li', {class: 'bp-step-record', 'data-record': id},
    h('div', {class: 'bp-record-head'},
      recLink(project, id), ' ',
      recordKindChip(rec.kind), ' ',
      recordStatusChip(rec), ' ',
      rec.role ? chipLab(`meth.blueprint.role.${rec.role}`, 'muted') : null, ' ',
      h('strong', {class: 'bp-record-title'}, rec.shortTitle || rec.title || id),
    ),
  );
  if (rec.note) item.append(h('p', {class: 'bp-record-note small muted'}, rec.note));
  const decision = rec.decision || null;
  const decisionStatus = (decision && decision.status) || rec.status;
  if (decision && (decisionStatus === 'open' || decisionStatus === 'review') && !readOnly) {
    const card = {...decision, id: decision.id || id, kind: 'decision', status: decisionStatus};
    const domId = `bp-dec-${String(step.key || step.step_key || '').replace(/[^A-Za-z0-9_-]/g, '_')}-${String(id).replace(/[^A-Za-z0-9_-]/g, '_')}`;
    item.append(h('div', {class: 'bp-inline-decision'},
      decisionStatus === 'review'
        ? reviewDecision(project, card, actDecision, {domId})
        : openDecision(project, card, actDecision, {domId}),
    ));
  }
  return item;
}

export async function blueprintPage(ctx) {
  const project = ctx.project;
  const base = `/projects/${enc(project)}/methodology/blueprint`;
  const methodologyBase = `/projects/${enc(project)}/methodology`;
  const node = h('div', {class: 'methodology-page bp-page'});
  const flash = flashBox();
  const state = {
    hideLater: false,
    expanded: new Set(),
    viewingVersion: null,
    diff: null,
    diffFrom: null,
    diffTo: null,
    staleNotice: false,
    draftEdits: new Map(),
    draftMoves: new Map(),
    draftComments: new Map(),
  };
  let data = null;
  let generation = 0;
  let diffSeq = 0;
  let actBlueprint = null;
  let actDecision = null;
  let reload = null;
  let reloadStale = null;
  let paintDiffPanel = null;

  const wideMq = typeof window !== 'undefined' && typeof window.matchMedia === 'function'
    ? window.matchMedia('(min-width: 721px)')
    : null;
  const isWide = () => (wideMq ? wideMq.matches : true);
  const syncRecordDisclosure = () => {
    const wide = isWide();
    for (const details of node.querySelectorAll('.bp-record-more')) {
      if (wide) details.setAttribute('open', '');
      else details.removeAttribute('open');
    }
  };
  const linkInside = (target) => {
    for (let el = target; el; el = el.parentNode || el.parent) {
      if (el.tagName === 'A') return true;
    }
    return false;
  };

  const reportError = (error, {showStaleSuffix = false} = {}) => {
    const formatted = error && (error.message || error.code)
      ? formatError({code: error.code, message: error.message, remediation: error.remediation, ui: error.ui, details: error.details})
      : null;
    const text = formatted?.message || error?.message || String(error);
    const stale = error?.status === 409;
    const payload = {tone: 'bad', code: error?.code, text, remediation: formatted?.remediation || error?.remediation, stale: stale && showStaleSuffix};
    flash.set(payload);
    notify(text, {tone: 'bad'});
    return {stale, payload};
  };

  const load = async (fresh = false) => {
    const path = state.viewingVersion !== null ? `${base}/versions/${enc(state.viewingVersion)}` : base;
    const body = fresh
      ? await ctx.api(path, {}, {cacheMode: 'bypass'})
      : await ctx.api(path);
    return body.data;
  };

  const build = (d) => {
    data = d;
    clear(node);
    state.draftEdits.clear();
    state.draftMoves.clear();
    state.draftComments.clear();
    paintDiffPanel = null;
    const editFormRefs = new Map();
    const commentRefs = [];
    const moveRefs = new Map();
    const readOnly = state.viewingVersion !== null;
    const demo = Boolean(ctx.demo || globalThis.window?.__EXPNOTE_DEMO__);
    const shownVersion = state.viewingVersion !== null ? (d.version ?? state.viewingVersion) : (d.current?.version ?? null);
    const steps = d.steps || [];
    const stepByKey = new Map(steps.map((s) => [s.key || s.step_key, s]));
    const versions = d.versions || [];

    const phaseSources = Array.isArray(d.phases) && d.phases.length
      ? d.phases
      : (d.grid?.phases || []).map((k) => ({key: k, phase_key: k}));
    const phaseOrder = Array.isArray(d.grid?.phases) && d.grid.phases.length
      ? d.grid.phases.slice()
      : phaseSources.map((p) => p.phase_key || p.key);
    const phaseTitleMap = new Map(phaseSources.map((p) => [p.phase_key || p.key, p.title || p.phase_key || p.key]));
    for (const k of phaseOrder) if (!phaseTitleMap.has(k)) phaseTitleMap.set(k, k);
    const partSources = Array.isArray(d.parts) && d.parts.length
      ? d.parts
      : (d.grid?.parts || []).map((k) => ({key: k, part_key: k}));
    const partOrder = Array.isArray(d.grid?.parts) && d.grid.parts.length
      ? d.grid.parts.slice()
      : partSources.map((p) => p.part_key || p.key);
    const partTitleMap = new Map(partSources.map((p) => [p.part_key || p.key, p.title || p.part_key || p.key]));
    for (const k of partOrder) if (!partTitleMap.has(k)) partTitleMap.set(k, k);
    for (const step of steps) {
      const ph = step.phase || step.phaseKey || '';
      const pt = step.part || step.partKey || '';
      if (ph && !phaseTitleMap.has(ph)) { phaseTitleMap.set(ph, ph); phaseOrder.push(ph); }
      if (pt && !partTitleMap.has(pt)) { partTitleMap.set(pt, pt); partOrder.push(pt); }
    }
    const phaseTitle = (k) => phaseTitleMap.get(k) || k;
    const partTitle = (k) => partTitleMap.get(k) || k;
    const stepTitle = (k) => stepByKey.get(k)?.title || k;

    const stepRefs = new Map();
    const laterState = {switchBtn: null, section: null};

    const setStepExpanded = (key, open) => {
      if (open) state.expanded.add(key);
      else state.expanded.delete(key);
      const ref = stepRefs.get(key);
      if (!ref) return;
      ref.toggle.setAttribute('aria-expanded', open ? 'true' : 'false');
      if (open) {
        ref.detail.removeAttribute('hidden');
        addClass(ref.row, 'is-open');
      } else {
        ref.detail.setAttribute('hidden', '');
        removeClass(ref.row, 'is-open');
      }
    };

    function setHideLater(hide) {
      state.hideLater = Boolean(hide);
      if (laterState.switchBtn) laterState.switchBtn.setAttribute('aria-checked', state.hideLater ? 'true' : 'false');
      if (laterState.section) {
        if (state.hideLater) laterState.section.setAttribute('hidden', '');
        else laterState.section.removeAttribute('hidden');
      }
    }

    function jumpToStep(key) {
      const step = stepByKey.get(key);
      if (!step) return;
      if (step.scope === 'later' && state.hideLater) setHideLater(false);
      setStepExpanded(key, true);
      const ref = stepRefs.get(key);
      if (!ref) return;
      for (const other of stepRefs.values()) removeClass(other.row, 'is-highlight');
      addClass(ref.row, 'is-highlight');
      ref.row.scrollIntoView?.({behavior: 'smooth', block: 'center'});
      const timer = setTimeout(() => removeClass(ref.row, 'is-highlight'), 1600);
      timer?.unref?.();
    }

    const pendingCards = new Set();
    const pendingComments = new Set();
    const send = async (basePath, path, body, doneMsg, after) => {
      const cardKey = `${basePath}/${path === 'proposal' ? 'proposal' : path.split('/').slice(0, -1).join('/')}`;
      if (pendingCards.has(cardKey)) return;
      pendingCards.add(cardKey);
      const release = holdCard(pressedButton());
      try {
        await mutate(ctx, `${basePath}/${path}`, body);
        state.staleNotice = false;
        state.diff = null;
        state.diffFrom = null;
        state.diffTo = null;
        if (doneMsg) {
          flash.set({tone: 'ok', text: doneMsg});
          notify(doneMsg);
        }
        if (typeof after === 'function') await after();
        else await reload();
      } catch (error) {
        const {stale, payload} = reportError(error, {showStaleSuffix: false});
        if (stale) await reloadStale?.(payload);
      } finally {
        pendingCards.delete(cardKey);
        release();
      }
    };
    actBlueprint = (path, body, done) => send(base, path, body, done);
    actDecision = (path, body, done) => send(methodologyBase, path, body, done);
    const sendComment = async (tag, path, body) => {
      if (pendingComments.has(tag)) return;
      pendingComments.add(tag);
      try {
        await actBlueprint(path, {shown: data.shown, body}, tx('meth.blueprint.commentDone'));
      } finally {
        pendingComments.delete(tag);
      }
    };

    async function viewVersion(version) {
      try {
        const body = await ctx.api(`${base}/versions/${enc(version)}`);
        state.viewingVersion = Number(version);
        state.diff = null;
        state.diffFrom = null;
        state.diffTo = null;
        build(body.data);
      } catch (error) {
        reportError(error);
        build(data);
      }
    }
    async function backToCurrent() {
      state.viewingVersion = null;
      state.diff = null;
      state.diffFrom = null;
      state.diffTo = null;
      try {
        await reload();
      } catch (error) {
        reportError(error);
        build(data);
      }
    }
    async function fetchDiff(from, to) {
      const seq = ++diffSeq;
      try {
        const body = await ctx.api(`${base}/diff`, {from, to});
        if (seq !== diffSeq) return;
        state.diff = body.data;
        state.diffFrom = String(from);
        state.diffTo = String(to);
        paintDiffPanel?.();
      } catch (error) {
        if (seq !== diffSeq) return;
        reportError(error);
        paintDiffPanel?.();
      }
    }

    // ---- header -----------------------------------------------------------------------
    const headChips = [];
    const headMeta = [];
    if (!d.exists) {
      headChips.push(chipLab('meth.blueprint.notSetUpPill', 'muted'));
    } else if (state.viewingVersion !== null) {
      headChips.push(chipLab('meth.blueprint.versionPill', 'info', {version: shownVersion}));
    } else {
      const current = d.current;
      if (current && current.version !== null && current.version !== undefined) {
        headChips.push(chipLab('meth.blueprint.versionPill', 'ok', {version: current.version}));
        if (current.approvedAt || current.approvedBy) {
          const metaSpan = h('span', null);
          bind(metaSpan, 'text', (api) => {
            const date = current.approvedAt ? dayLabel(current.approvedAt) : '';
            return current.approvedBy
              ? api.t('meth.blueprint.approvedMeta', {date, by: current.approvedBy})
              : api.t('meth.blueprint.approvedDate', {date});
          });
          headMeta.push(metaSpan);
        }
      }
      if (d.proposal) headChips.push(chipLab('meth.blueprint.proposalWaitingPill', 'warn'));
      if (!current && !d.proposal) headChips.push(chipLab('meth.blueprint.notSetUpPill', 'muted'));
    }
    const head = pageHead({
      crumbs: [
        {label: lab('meth.blueprint.backToMethodology'), href: route.methodology(project)},
        {label: lab('meth.blueprint.title')},
      ],
      title: lab('meth.blueprint.title'),
      chips: headChips,
      meta: headMeta,
      actions: h('a', {class: 'btn small bp-link-map', href: route.methodologyMap(project)}, icon('branch'), ' ', lab('meth.blueprint.linkMap')),
    });

    const historicalBanner = state.viewingVersion !== null
      ? h('div', {class: 'notice info bp-historical-banner', role: 'status'},
          h('p', null, lab('meth.blueprint.historicalBanner', {version: shownVersion})),
          h('button', {type: 'button', class: 'btn small', 'data-act': 'back-to-current', onclick: backToCurrent}, lab('meth.blueprint.backToCurrent')),
        )
      : null;
    const staleBanner = state.staleNotice
      ? h('div', {class: 'notice warn bp-stale-banner', role: 'alert'}, lab('meth.blueprint.staleBanner'))
      : null;

    if (!d.exists) {
      const cmd = d.emptyCommand || 'expnote methodology blueprint propose <file> --agent <model> --apply';
      const empty = h('section', {class: 'panel bp-empty'},
        h('h2', null, lab('meth.blueprint.emptyTitle')),
        h('p', null, lab('meth.blueprint.emptyBody')),
        h('p', {class: 'small muted'}, lab('meth.blueprint.emptyCommandHint')),
        commandBlock(cmd),
        h('p', null, h('a', {class: 'btn small', href: route.methodologyMap(project)}, lab('meth.blueprint.linkMap'))),
      );
      node.append(...[head, flash.node, staleBanner, empty].filter(Boolean));
      return;
    }

    // ---- proposal waiting (review card) ------------------------------------------------
    const collectStepEdits = () => {
      const edits = {};
      for (const [key, changes] of state.draftEdits) {
        if (changes && Object.keys(changes).length) edits[key] = {...changes};
      }
      for (const [key, ref] of editFormRefs) {
        const changes = ref.getChanges();
        if (changes && Object.keys(changes).length) edits[key] = {...(edits[key] || {}), ...changes};
      }
      return edits;
    };
    const collectPendingComments = () => {
      const comments = [];
      const seen = new Set();
      for (const entry of commentRefs) {
        const body = fieldValue(entry.area).trim();
        if (!body) continue;
        const tag = `${entry.kind}:${entry.key}`;
        if (seen.has(tag) || pendingComments.has(tag)) continue;
        seen.add(tag);
        comments.push({targetKind: entry.kind, targetKey: String(entry.key), body});
      }
      for (const [tag, entry] of state.draftComments) {
        if (seen.has(tag) || pendingComments.has(tag) || !entry.body) continue;
        seen.add(tag);
        comments.push({targetKind: entry.kind, targetKey: String(entry.key), body: entry.body});
      }
      return comments;
    };
    const collectPendingMoves = () => {
      const moves = {};
      const invalid = [];
      const add = (id, move) => {
        if (!move || !move.group) return;
        const group = String(move.group);
        const reason = String(move.reason || '').trim();
        if ((group === 'parked' || group === 'overtaken') && !reason) {
          invalid.push({id, group});
          return;
        }
        const withReason = group === 'parked' || group === 'principle' || group === 'overtaken';
        moves[id] = withReason ? {group, reason} : {group};
      };
      for (const [id, move] of state.draftMoves) add(id, move);
      for (const [id, ref] of moveRefs) add(id, ref.getMove());
      return {moves, invalid};
    };

    const editFormBody = (ps) => {
      const key = ps.step_key || ps.key;
      const orig = {
        title: ps.title || '',
        summary: ps.summary || '',
        formula: ps.formula || '',
        disagreement: ps.disagreement || '',
        notNeeded: ps.notNeededBecause || ps.not_needed_because || ps.not_needed_reason || '',
        scope: ps.scope || 'now',
        extends: ps.extends || ps.extends_step_key || '',
      };
      const proposalSteps = (d.proposal && d.proposal.steps) || [];
      const nowOptions = proposalSteps
        .filter((s) => (s.step_key || s.key) !== key && (s.scope || 'now') === 'now')
        .map((s) => ({value: s.step_key || s.key, label: s.title || s.step_key || s.key}));
      const extendsDefault = orig.extends && nowOptions.some((o) => String(o.value) === String(orig.extends))
        ? String(orig.extends)
        : (nowOptions[0] ? String(nowOptions[0].value) : '');
      const titleInput = h('input', {type: 'text', value: orig.title, 'data-edit-field': 'title'});
      const summaryArea = h('textarea', {rows: '2', 'data-edit-field': 'summary'}, orig.summary);
      const formulaArea = h('textarea', {rows: '2', 'data-edit-field': 'formula'}, orig.formula);
      const disagreeInput = h('input', {type: 'text', value: orig.disagreement, 'data-edit-field': 'disagreement'});
      const notNeededInput = h('input', {type: 'text', value: orig.notNeeded, 'data-edit-field': 'notNeeded'});
      const scopeSel = makeSelect([
        {value: 'now', labelKey: 'meth.blueprint.scopeNow'},
        {value: 'later', labelKey: 'meth.blueprint.scopeLater'},
      ], orig.scope, {class: 'bp-edit-scope', 'data-edit-field': 'scope'});
      const extendsSel = makeSelect(nowOptions, extendsDefault, {class: 'bp-edit-extends', 'data-edit-field': 'extends'});
      const extendsField = h('label', {class: 'field bp-edit-field bp-edit-extends-field'},
        h('span', null, lab('meth.blueprint.editExtends')), extendsSel);
      const stillRight = h('input', {type: 'checkbox', 'data-edit-field': 'stillRight'});
      const syncExtends = () => {
        const later = fieldValue(scopeSel) === 'later';
        if (later) {
          extendsField.removeAttribute('hidden');
          extendsSel.removeAttribute('disabled');
          if (!fieldValue(extendsSel)) extendsSel.value = extendsDefault;
        } else {
          extendsField.setAttribute('hidden', '');
          extendsSel.setAttribute('disabled', '');
        }
      };
      const collectChanges = () => {
        const changes = {};
        if (fieldValue(titleInput) !== orig.title) changes.title = fieldValue(titleInput);
        if (fieldValue(summaryArea) !== orig.summary) changes.summary = fieldValue(summaryArea);
        if (fieldValue(formulaArea) !== orig.formula) changes.formula = fieldValue(formulaArea);
        if (fieldValue(disagreeInput) !== orig.disagreement) changes.disagreement = fieldValue(disagreeInput);
        if (fieldValue(notNeededInput) !== orig.notNeeded) changes.notNeededBecause = fieldValue(notNeededInput);
        const scope = fieldValue(scopeSel);
        if (scope !== orig.scope) changes.scope = scope;
        if (scope === 'later') {
          const ext = fieldValue(extendsSel);
          if (orig.scope !== 'later' || String(orig.extends || '') !== String(ext)) {
            if (ext) changes.extends = ext;
          }
        } else if (orig.extends && scope !== orig.scope) {
          changes.extends = null;
        }
        if (stillRight.checked) changes.text_still_right = true;
        return changes;
      };
      const syncDraft = () => {
        const changes = collectChanges();
        if (Object.keys(changes).length) state.draftEdits.set(key, changes);
        else state.draftEdits.delete(key);
      };
      for (const el of [titleInput, summaryArea, formulaArea, disagreeInput, notNeededInput]) {
        el.addEventListener('input', syncDraft);
      }
      scopeSel.addEventListener('change', syncExtends);
      scopeSel.addEventListener('change', syncDraft);
      extendsSel.addEventListener('change', syncDraft);
      stillRight.addEventListener('change', syncDraft);
      const resetFields = () => {
        titleInput.value = orig.title;
        summaryArea.value = orig.summary;
        formulaArea.value = orig.formula;
        disagreeInput.value = orig.disagreement;
        notNeededInput.value = orig.notNeeded;
        scopeSel.value = orig.scope;
        extendsSel.value = extendsDefault;
        stillRight.checked = false;
        syncExtends();
        state.draftEdits.delete(key);
      };
      const save = () => {
        const changes = collectChanges();
        if (!Object.keys(changes).length) {
          const done = tx('meth.blueprint.doneEdit', {step: orig.title || key});
          flash.set({tone: 'ok', text: done});
          notify(done);
          return;
        }
        state.draftEdits.delete(key);
        actBlueprint('proposal', {shown: data.shown, edits: {[key]: changes}}, tx('meth.blueprint.doneEdit', {step: orig.title || key}));
      };
      syncExtends();
      editFormRefs.set(key, {getChanges: collectChanges});
      return h('div', {class: 'bp-edit-body'},
        h('label', {class: 'field bp-edit-field'}, h('span', null, lab('meth.blueprint.editTitle')), titleInput),
        h('label', {class: 'field bp-edit-field'}, h('span', null, lab('meth.blueprint.editSummary')), summaryArea),
        h('label', {class: 'field bp-edit-field'}, h('span', null, lab('meth.blueprint.editFormula')), formulaArea),
        h('label', {class: 'field bp-edit-field'}, h('span', null, lab('meth.blueprint.editDisagreement')), disagreeInput),
        h('label', {class: 'field bp-edit-field'}, h('span', null, lab('meth.blueprint.editNotNeeded')), notNeededInput),
        h('label', {class: 'field bp-edit-field'}, h('span', null, lab('meth.blueprint.editScope')), scopeSel),
        extendsField,
        h('label', {class: 'field check bp-edit-check'}, stillRight, ' ', h('span', null, lab('meth.blueprint.editTextStillRight'))),
        h('div', {class: 'm-actions bp-edit-actions'},
          h('button', {type: 'button', class: 'btn small primary', 'data-act': 'save-edit', onclick: save}, lab('meth.blueprint.saveEdit')),
          h('button', {type: 'button', class: 'btn small ghost', 'data-act': 'cancel-edit', onclick: resetFields}, lab('meth.blueprint.cancelEdit')),
        ),
      );
    };

    const proposalCard = (proposal) => {
      const author = proposal.proposedBy || proposal.author || '';
      const date = proposal.proposedAt || proposal.createdAt || '';
      const panelBody = h('div', {class: 'panel-body bp-proposal-body'});
      panelBody.append(
        h('p', {class: 'small muted bp-proposal-meta'}, lab('meth.blueprint.proposalBy', {author, date})),
        proposal.reason ? h('p', {class: 'bp-proposal-reason'}, h('strong', null, lab('meth.label.reason')), ' ', h('span', null, proposal.reason)) : null,
        proposal.diff ? h('p', {class: 'bp-diff-counts small'}, lab('meth.blueprint.proposalDiffSummary', diffCountParams(proposal.diff))) : null,
        proposal.diff ? h('details', {class: 'bp-proposal-changes'},
          h('summary', {class: 'small'}, lab('meth.blueprint.showChanges')),
          diffChangesList(proposal.diff),
        ) : null,
      );
      if (!demo && !readOnly) {
        const wordsArea = h('textarea', {class: 'bp-review-words', rows: '2'});
        bindAttr(wordsArea, 'placeholder', 'meth.words.placeholder');
        bindAttr(wordsArea, 'aria-label', 'meth.blueprint.reviewNote');
        const sendReview = (kind) => {
          if (kind === 'approve' && pendingComments.size > 0) return;
          const payload = {shown: data.shown};
          const typed = fieldValue(wordsArea);
          if (typed && typed.trim()) payload.words = typed;
          if (kind === 'approve') {
            const edits = collectStepEdits();
            if (Object.keys(edits).length) payload.edits = edits;
            const {moves, invalid} = collectPendingMoves();
            if (invalid.length) {
              const first = invalid[0];
              const msg = tx('meth.blueprint.moveReasonRequired', {id: first.id, group: groupLabelText(first.group)});
              flash.set({tone: 'bad', text: msg});
              notify(msg, {tone: 'bad'});
              return;
            }
            if (Object.keys(moves).length) payload.moves = moves;
            const comments = collectPendingComments();
            if (comments.length) payload.comments = comments;
          }
          actBlueprint(kind, payload, tx(kind === 'approve' ? 'meth.blueprint.doneApprove' : 'meth.blueprint.doneReject'));
        };
        const controls = h('div', {class: 'bp-proposal-review'},
          h('label', {class: 'field bp-review-field'},
            h('span', null, lab('meth.blueprint.reviewNote')),
            wordsArea,
          ),
          h('div', {class: 'm-actions bp-review-actions'},
            h('button', {type: 'button', class: 'btn small primary', 'data-act': 'approve-proposal', onclick: () => sendReview('approve')}, lab('meth.blueprint.approve')),
            h('button', {type: 'button', class: 'btn small ghost', 'data-act': 'reject-proposal', onclick: () => sendReview('reject')}, lab('meth.blueprint.reject')),
          ),
        );
        const stepList = (proposal.steps || []).map((ps) => {
          const key = ps.step_key || ps.key;
          return h('details', {class: 'bp-step-edit', 'data-edit-step': key},
            h('summary', {class: 'btn small bp-edit-summary'}, lab('meth.blueprint.editWording'), ' ', h('span', {class: 'muted'}, ps.title || key)),
            editFormBody(ps),
          );
        });
        const edits = h('details', {class: 'bp-proposal-edit-list'},
          h('summary', {class: 'btn small ghost'}, lab('meth.blueprint.editWording')),
          h('div', {class: 'bp-proposal-steps'}, stepList),
        );
        panelBody.append(controls, edits);
      }
      return h('section', {class: 'panel bp-proposal-card', 'data-proposal': String(proposal.versionId ?? proposal.seq ?? '')},
        h('header', {class: 'panel-head'},
          h('h2', null, lab('meth.blueprint.proposalHeading')),
          h('span', {class: 'count', 'data-tone': 'warn'}, lab('meth.blueprint.proposalRevision', {seq: proposal.seq ?? proposal.revision ?? ''})),
        ),
        panelBody,
      );
    };

    // ---- (1) Where we are ----------------------------------------------------------------
    const whereSection = () => {
      const line = d.generatedLine || {};
      const genLine = h('p', {class: 'bp-generated-line'},
        lab('meth.blueprint.generatedStart', {settled: line.settled || 0, total: line.total || 0}),
      );
      const countEntries = [
        ['notConfirmed', 'meth.blueprint.count.notConfirmed'],
        ['open', 'meth.blueprint.count.open'],
        ['underReview', 'meth.blueprint.count.underReview'],
        ['inConflict', 'meth.blueprint.count.inConflict'],
        ['onlyInDocument', 'meth.blueprint.count.onlyInDocument'],
        ['missing', 'meth.blueprint.count.missing'],
      ];
      for (const [field, key] of countEntries) {
        if (line[field]) genLine.append(' · ', lab(key, {count: line[field]}));
      }
      if (line.postponedLater) genLine.append(' · ', lab('meth.blueprint.postponedLater', {count: line.postponedLater}));

      const grid = d.grid || {phases: [], parts: [], cells: []};
      const gridPhases = (grid.phases && grid.phases.length ? grid.phases : phaseOrder).slice();
      const gridParts = (grid.parts && grid.parts.length ? grid.parts : partOrder).slice();
      const cells = new Map();
      for (const cell of grid.cells || []) {
        cells.set(`${cell.partKey ?? cell.part_key}|${cell.phaseKey ?? cell.phase_key}`, cell);
      }
      const table = h('table', {class: 'bp-grid'});
      const thead = h('thead', null, h('tr', null,
        h('th', {scope: 'col', class: 'bp-grid-part-col'}, lab('meth.blueprint.gridPart')),
        gridPhases.map((phaseKey) => h('th', {scope: 'col', 'data-phase': phaseKey}, phaseTitle(phaseKey))),
      ));
      const tbody = h('tbody');
      for (const partKey of gridParts) {
        const row = h('tr', {'data-part': partKey});
        row.append(h('th', {scope: 'row', class: 'bp-grid-part'}, partTitle(partKey)));
        for (const phaseKey of gridPhases) {
          const cell = cells.get(`${partKey}|${phaseKey}`) || {stepKeys: [], states: [], sameAs: []};
          const stepKeys = cell.stepKeys || [];
          const states = cell.states || [];
          const sameAs = cell.sameAs || [];
          const cellSteps = stepKeys.map((k) => stepByKey.get(k)).filter(Boolean);
          const hasRisk = cellSteps.some((s) => (s.risks || []).length || (s.riskIds || []).length);
          let targetKey = stepKeys[0] || null;
          if (!targetKey && sameAs.length) {
            const found = steps.find((s) => (s.part || s.partKey) === partKey && (s.phase || s.phaseKey) === sameAs[0] && ((s.appliesAlsoTo || s.alsoPhases || []).includes(phaseKey)));
            targetKey = found ? (found.key || found.step_key) : null;
          }
          const content = [];
          if (states.length) {
            states.forEach((st) => content.push(stateBadge(st, {compact: true})));
          }
          if (sameAs.length) {
            const sameTitle = sameAs.map((k) => phaseTitle(k)).join(', ');
            content.push(specialStateBadge('same', 'meth.blueprint.sameAsPhase', {phase: sameTitle}));
          }
          if (!states.length && !sameAs.length) content.push(specialStateBadge('empty', 'meth.blueprint.state.empty'));
          if (hasRisk) content.push(h('span', {class: 'bp-risk-badge', 'data-tone': cellSteps.some((s) => (s.risks || []).some((r) => r.status === 'realized')) ? 'bad' : 'warn'}, lab('meth.blueprint.riskBadge')));
          const cellEl = targetKey
            ? h('button', {type: 'button', class: 'bp-cell', 'data-part': partKey, 'data-phase': phaseKey, 'data-step-target': targetKey, onclick: () => jumpToStep(targetKey)}, content)
            : h('div', {class: 'bp-cell is-empty', 'data-part': partKey, 'data-phase': phaseKey}, content);
          row.append(h('td', null, cellEl));
        }
        tbody.append(row);
      }
      table.append(thead, tbody);
      const wrap = h('div', {class: 'bp-grid-wrap', tabindex: '0', role: 'region'}, table);
      bindAttr(wrap, 'aria-label', 'meth.blueprint.gridAria');
      const legend = h('ul', {class: 'bp-legend'},
        LEGEND_STATES.map((st) => h('li', null, stateBadge(st, {compact: true}))),
        h('li', null, specialStateBadge('same', 'meth.blueprint.state.same')),
        h('li', null, specialStateBadge('empty', 'meth.blueprint.state.empty')),
        h('li', null, h('span', {class: 'bp-risk-badge'}, lab('meth.blueprint.riskBadge'))),
      );
      bindAttr(legend, 'aria-label', 'meth.blueprint.legendAria');
      return h('section', {class: 'bp-section bp-where', 'data-bp-section': 'where'},
        h('header', {class: 'bp-section-head'}, h('h2', null, lab('meth.blueprint.whereWeAre'))),
        h('div', {class: 'bp-section-body'},
          genLine,
          h('div', {class: 'bp-grid-box'}, wrap),
          legend,
          h('p', {class: 'small muted bp-legend-note'}, lab('meth.blueprint.riskRule')),
        ),
      );
    };

    // ---- (2) The pipeline ----------------------------------------------------------------
    const renderStep = (step) => {
      const key = step.key || step.step_key;
      const expanded = state.expanded.has(key);
      const detailId = `bp-detail-${String(key).replace(/[^A-Za-z0-9_-]/g, '_')}`;
      const states = step.states && step.states.length ? step.states : [step.state];
      const secondary = states.slice(1);
      const recs = step.records || [];
      const meta = [];
      for (const st of secondary) meta.push(stateChip(st));
      if (recs.length) {
        meta.push(h('span', {class: 'bp-step-ids'}, recs.map((rec, i) => [i ? ' ' : null, recLink(project, rec.id || rec.rec_id)])));
      }
      if ((step.risks || []).length || (step.riskIds || []).length) {
        meta.push(h('span', {class: 'bp-risk-badge', 'data-tone': (step.risks || []).some((r) => r.status === 'realized') ? 'bad' : 'warn'}, lab('meth.blueprint.riskBadge')));
      }
      if (step.stale) meta.push(h('span', {class: 'bp-badge bp-stale-badge', 'data-tone': 'warn'}, lab('meth.blueprint.staleBadge')));
      if ((step.superseded || []).length) meta.push(h('span', {class: 'bp-badge bp-superseded-badge', 'data-tone': 'bad'}, lab('meth.blueprint.supersededBadge')));
      if ((step.newRecords || []).length) meta.push(h('span', {class: 'bp-badge bp-new-badge', 'data-tone': 'info'}, lab('meth.blueprint.newBadge')));
      if (step.scope === 'later' && step.extends) meta.push(h('span', {class: 'bp-extends small muted'}, lab('meth.blueprint.extends', {step: stepTitle(step.extends)})));

      const line = h('div', {class: 'bp-step-line'},
        h('button', {type: 'button', class: 'bp-step-toggle', 'aria-expanded': expanded ? 'true' : 'false', 'aria-controls': detailId, 'data-step-toggle': key}, h('span', {class: 'bp-chevron', 'aria-hidden': 'true'}, '▸')),
        stateBadge(step.state, {compact: true}),
        h('span', {class: 'bp-step-text'},
          h('span', {class: 'bp-step-title'}, step.title || key),
          ' ',
          h('span', {class: 'bp-step-summary'}, step.summary || ''),
        ),
        h('span', {class: 'bp-step-meta'}, meta),
      );

      const detail = [];
      if (step.formula) detail.push(formulaBlock(step.formula));
      if (step.summary) detail.push(h('p', {class: 'bp-full-summary'}, step.summary));
      const also = step.appliesAlsoTo || step.alsoPhases || [];
      if (also.length) detail.push(h('p', {class: 'bp-also small'}, lab('meth.blueprint.alsoPhases', {phases: also.map((k) => phaseTitle(k)).join(', ')})));
      if (step.notNeededBecause) detail.push(h('p', {class: 'bp-not-needed small'}, lab('meth.blueprint.notNeeded', {reason: step.notNeededBecause})));
      if (step.disagreement) detail.push(h('div', {class: 'notice bad bp-disagreement'}, h('p', null, lab('meth.blueprint.disagreement', {text: step.disagreement}))));
      if (step.document) {
        const doc = step.document;
        const docId = doc.docId || doc.doc_id || doc.id;
        const docVer = doc.version ?? doc.versionSeq;
        const docSection = doc.section || '';
        if (docId) {
          const href = route.methodologyDoc(project, docId, docVer !== null && docVer !== undefined ? {v: docVer} : undefined);
          detail.push(h('p', {class: 'bp-document small'},
            h('strong', null, lab('meth.blueprint.documentLabel')),
            h('a', {href, 'data-doc-link': docId}, docId),
            docVer !== null && docVer !== undefined ? [' ', h('span', {class: 'muted'}, lab('meth.blueprint.docVersion', {version: docVer}))] : null,
            docSection ? [' · ', h('span', {class: 'muted'}, docSection)] : null,
          ));
        }
      }
      if (recs.length) {
        detail.push(h('div', {class: 'bp-detail-section'},
          h('h4', {class: 'bp-detail-heading'}, lab('meth.blueprint.recordsHeading')),
          h('ul', {class: 'bp-step-records'}, recs.map((rec) => recordDetailItem(project, step, rec, actDecision, readOnly))),
        ));
      }
      if ((step.risks || []).length) {
        detail.push(h('div', {class: 'bp-detail-section'},
          h('h4', {class: 'bp-detail-heading'}, lab('meth.blueprint.risksHeading')),
          h('ul', {class: 'bp-step-risks'},
            step.risks.map((risk) => h('li', {'data-record': risk.id},
              recLink(project, risk.id), ' ',
              recordStatusChip(risk), ' ',
              h('span', null, risk.title || ''),
            )),
          ),
        ));
      }
      if ((step.superseded || []).length) {
        detail.push(h('div', {class: 'bp-detail-section bp-superseded notice warn'},
          step.superseded.map((s) => {
            const oldId = s.recordId || s.record_id;
            const by = s.supersededBy || s.superseded_by || [];
            const text = by.length
              ? lab('meth.blueprint.supersededWarning', {old: oldId, new: by.join(', ')})
              : lab('meth.blueprint.supersededNoBy', {old: oldId});
            return h('div', {class: 'bp-superseded-item', 'data-superseded': oldId},
              h('p', null, text),
              h('p', {class: 'small bp-superseded-links'}, recLink(project, oldId), by.length ? ' → ' : null, by.map((id, i) => [i ? ', ' : null, recLink(project, id)])),
            );
          }),
        ));
      }
      if ((step.newRecords || []).length) {
        detail.push(h('div', {class: 'bp-detail-section bp-new-records'},
          h('p', {class: 'bp-badge bp-new-badge', 'data-tone': 'info'}, lab('meth.blueprint.newBadge')),
          h('ul', {class: 'bp-new-list'},
            step.newRecords.map((rec) => h('li', {'data-record': rec.id},
              recLink(project, rec.id), ' ',
              recordKindChip(rec.kind), ' ',
              recordStatusChip(rec), ' ',
              h('span', null, rec.title || ''),
            )),
          ),
        ));
      }
      if (step.stale) {
        const reasons = step.staleReasons || [];
        detail.push(h('div', {class: 'bp-detail-section bp-stale notice warn'},
          h('p', {class: 'bp-badge bp-stale-badge', 'data-tone': 'warn'}, lab('meth.blueprint.staleBadge')),
          reasons.length ? h('p', {class: 'small'}, lab('meth.blueprint.staleReasonsHeading')) : null,
          reasons.length ? h('ul', {class: 'bp-stale-reasons'},
            reasons.map((r) => h('li', {'data-record': r.recordId},
              recLink(project, r.recordId), ' ',
              lab('meth.blueprint.staleReasonLine', {change: r.change, at: r.at}),
            )),
          ) : null,
        ));
      }

      // Comments on the step.
      const commentsWrap = h('div', {class: 'bp-detail-section bp-comments', 'data-step-comments': key},
        h('h4', {class: 'bp-detail-heading'}, lab('meth.blueprint.commentsHeading'), ' ', chip(String((step.comments || []).length), 'muted')),
        commentList(step.comments || []),
      );
      if (!demo && !readOnly) {
        const area = h('textarea', {class: 'bp-comment-input', rows: '2'});
        bindAttr(area, 'placeholder', 'meth.blueprint.commentPlaceholder');
        bindAttr(area, 'aria-label', 'meth.blueprint.stepCommentsAria', {step: step.title || key});
        commentRefs.push({kind: 'step', key, area});
        area.addEventListener('input', () => {
          const tag = `step:${key}`;
          const body = fieldValue(area).trim();
          if (body) state.draftComments.set(tag, {kind: 'step', key, body});
          else state.draftComments.delete(tag);
        });
        commentsWrap.append(h('div', {class: 'bp-comment-form'},
          area,
          h('button', {type: 'button', class: 'btn small', 'data-act': 'comment-step', onclick: () => {
            const body = fieldValue(area).trim();
            if (!body) return;
            sendComment(`step:${key}`, `steps/${enc(key)}/comments`, body);
          }}, lab('meth.blueprint.addComment')),
        ));
      }
      detail.push(commentsWrap);

      if ((step.history || []).length) {
        const historyList = h('ul', {class: 'bp-history-list'},
          step.history.map((hrow) => {
            const labelNode = h('span', {class: 'bp-history-version'});
            if (hrow.version !== null && hrow.version !== undefined) {
              bind(labelNode, 'text', (api) => api.t('meth.blueprint.historyVersion', {version: hrow.version}));
            } else {
              bind(labelNode, 'text', (api) => api.t('meth.blueprint.historyProposal', {
                seq: hrow.seq ?? '',
                status: versionStatusText(api, hrow.status || 'proposed'),
              }));
            }
            return h('li', {'data-history-seq': String(hrow.seq ?? '')},
              labelNode, ' ',
              (hrow.approvedAt || hrow.createdAt) ? dateLab(hrow.approvedAt || hrow.createdAt) : null, ' ',
              hrow.status ? versionStatusChip(hrow.status) : null, ' ',
              hrow.title ? h('span', {class: 'bp-history-title'}, hrow.title) : null,
              hrow.summary ? h('p', {class: 'small muted'}, hrow.summary) : null,
            );
          }),
        );
        detail.push(h('details', {class: 'bp-history'},
          h('summary', null, lab('meth.blueprint.historyHeading'), ' ', chip(String(step.history.length), 'muted')),
          historyList,
        ));
      }

      const detailNode = h('div', {class: 'bp-step-detail', id: detailId, hidden: !expanded}, detail);
      const row = h('div', {class: `bp-step${expanded ? ' is-open' : ''}`, 'data-step': key, 'data-state': step.state || '', 'data-scope': step.scope || 'now'}, line, detailNode);
      const toggle = line.children?.[0] || null;
      if (toggle) toggle.addEventListener('click', () => setStepExpanded(key, !state.expanded.has(key)));
      stepRefs.set(key, {row, detail: detailNode, toggle});
      return row;
    };

    const needsAttentionNode = () => {
      const attention = (d.attention || []).map((k) => stepByKey.get(k)).filter(Boolean);
      const list = attention.length
        ? h('ul', {class: 'bp-attention-list'},
            attention.map((step) => {
              const key = step.key || step.step_key;
              return h('li', {'data-attention': key},
                h('a', {class: 'bp-attention-link', href: '#', 'data-step-link': key, onclick: (e) => { e.preventDefault?.(); jumpToStep(key); }},
                  stateBadge(step.state, {compact: true}), ' ',
                  h('span', {class: 'bp-attention-title'}, step.title || key),
                ),
              );
            }),
          )
        : h('p', {class: 'muted small'}, lab('meth.blueprint.attentionEmpty'));
      return h('section', {class: 'bp-attention'},
        h('h3', null, lab('meth.blueprint.attentionHeading')),
        list,
      );
    };

    const pipelineSection = () => {
      const nowSteps = steps.filter((s) => (s.scope || 'now') === 'now');
      const laterSteps = steps.filter((s) => s.scope === 'later');
      const byPhase = new Map();
      for (const step of nowSteps) {
        const ph = step.phase || step.phaseKey || '';
        if (!byPhase.has(ph)) byPhase.set(ph, []);
        byPhase.get(ph).push(step);
      }
      const outline = h('div', {class: 'bp-outline'});
      let phaseNo = 0;
      for (const ph of phaseOrder) {
        const list = byPhase.get(ph);
        if (!list || !list.length) continue;
        phaseNo += 1;
        const sorted = list.slice().sort((a, b) => (a.position || 0) - (b.position || 0)
          || String(a.key || a.step_key || '').localeCompare(String(b.key || b.step_key || '')));
        const titleText = String(phaseTitle(ph));
        const titleHasNumber = /^\s*\d/.test(titleText);
        const phaseEl = h('section', {class: 'bp-phase', 'data-phase': ph},
          h('h3', {class: 'bp-phase-head'},
            titleHasNumber ? null : h('span', {class: 'bp-phase-no num', 'aria-hidden': 'true'}, String(phaseNo)),
            titleHasNumber ? null : ' ',
            h('span', {class: 'bp-phase-title'}, titleText),
          ),
        );
        const byPart = new Map();
        for (const step of sorted) {
          const pt = step.part || step.partKey || '';
          if (!byPart.has(pt)) byPart.set(pt, []);
          byPart.get(pt).push(step);
        }
        for (const [pt, partSteps] of byPart) {
          const partNode = h('div', {class: 'bp-part-group', 'data-part': pt},
            h('h4', {class: 'bp-part-title'}, partTitle(pt)),
          );
          for (const step of partSteps) partNode.append(renderStep(step));
          phaseEl.append(partNode);
        }
        outline.append(phaseEl);
      }
      if (!nowSteps.length) outline.append(h('p', {class: 'muted small'}, lab('meth.blueprint.noNowSteps')));

      const switchBtn = h('button', {
        type: 'button',
        role: 'switch',
        class: 'bp-switch',
        'aria-checked': state.hideLater ? 'true' : 'false',
        'data-act': 'toggle-later',
        onclick: () => setHideLater(!state.hideLater),
      },
        h('span', {class: 'bp-switch-track', 'aria-hidden': 'true'}),
        h('span', {class: 'bp-switch-label'}, lab('meth.blueprint.hideLater')),
      );
      laterState.switchBtn = switchBtn;

      const laterSection = laterSteps.length
        ? h('section', {class: 'bp-later', 'data-scope': 'later', hidden: state.hideLater},
            h('h3', {class: 'bp-later-head'}, lab('meth.blueprint.laterHeading'), ' ', chip(String(laterSteps.length), 'muted')),
            laterSteps.map(renderStep),
          )
        : null;
      laterState.section = laterSection;

      return h('section', {class: 'bp-section bp-pipeline', 'data-bp-section': 'pipeline'},
        h('header', {class: 'bp-section-head'}, h('h2', null, lab('meth.blueprint.pipeline'))),
        h('div', {class: 'bp-section-body'},
          h('div', {class: 'bp-controls'}, switchBtn),
          outline,
          laterSection,
          needsAttentionNode(),
        ),
      );
    };

    // ---- (3) What changed ----------------------------------------------------------------
    const whatChangedSection = () => {
      const latestVersion = versions.length ? versions[0].version : d.current?.version;
      const versionRows = versions.length
        ? h('ul', {class: 'bp-version-list'},
            versions.map((ver) => h('li', {class: 'bp-version-row', 'data-version': ver.version},
              h('div', {class: 'bp-version-main'},
                h('strong', {class: 'bp-version-pill'}, lab('meth.blueprint.versionPill', {version: ver.version})), ' ',
                ver.version === latestVersion ? chipLab('meth.blueprint.currentTag', 'ok') : null, ' ',
                ver.approvedAt ? dateLab(ver.approvedAt) : null,
                ver.approvedBy ? [' ', lab('meth.blueprint.byAuthor', {by: ver.approvedBy})] : null,
                ver.reason ? h('span', {class: 'bp-version-reason muted'}, ` — ${ver.reason}`) : null,
              ),
              h('button', {type: 'button', class: 'btn small bp-view-version', 'data-act': 'view-version', 'data-version': ver.version, onclick: () => viewVersion(ver.version)}, lab('meth.blueprint.viewVersion', {version: ver.version})),
            )),
          )
        : h('p', {class: 'muted small'}, lab('meth.blueprint.noVersions'));

      const diffPanel = h('div', {class: 'bp-diff-panel'});
      if (versions.length >= 2) {
        const versionOptions = versions.map((v) => ({value: v.version, label: `v${v.version}`}));
        const defaultDiff = d.defaultDiff || null;
        const defaultFrom = defaultDiff?.fromVersion ?? defaultDiff?.from?.version ?? versions[1].version;
        const defaultTo = defaultDiff?.toVersion ?? defaultDiff?.to?.version ?? versions[0].version;
        const paint = () => {
          clear(diffPanel);
          const fromVal = state.diffFrom ?? String(defaultFrom);
          const toVal = state.diffTo ?? String(defaultTo);
          const diffShown = state.diff || defaultDiff;
          const fromSel = makeSelect(versionOptions, fromVal, {class: 'bp-version-select', 'data-diff-picker': 'from'});
          bindAttr(fromSel, 'aria-label', 'meth.blueprint.diffFrom');
          const toSel = makeSelect(versionOptions, toVal, {class: 'bp-version-select', 'data-diff-picker': 'to'});
          bindAttr(toSel, 'aria-label', 'meth.blueprint.diffTo');
          const markSelected = (sel, val) => {
            for (const opt of sel.children || []) if (opt.tagName === 'OPTION') opt.defaultSelected = optValue(opt) === val;
          };
          fromSel.addEventListener('change', () => {
            const val = String(fieldValue(fromSel) || optValue(fromSel.children.find((o) => o.selected)));
            markSelected(fromSel, val);
            fetchDiff(val, String(fieldValue(toSel) || toVal));
          });
          toSel.addEventListener('change', () => {
            const val = String(fieldValue(toSel) || optValue(toSel.children.find((o) => o.selected)));
            markSelected(toSel, val);
            fetchDiff(String(fieldValue(fromSel) || fromVal), val);
          });
          diffPanel.append(
            h('div', {class: 'bp-diff-controls'},
              h('label', {class: 'bp-diff-picker'}, h('span', null, lab('meth.blueprint.diffFrom')), ' ', fromSel),
              h('label', {class: 'bp-diff-picker'}, h('span', null, lab('meth.blueprint.diffTo')), ' ', toSel),
            ),
            diffShown ? diffBlock(diffShown, 'meth.blueprint.diffSummaryFull') : h('p', {class: 'muted small'}, lab('meth.blueprint.diffNone')),
          );
        };
        paintDiffPanel = paint;
        paint();
      } else if (versions.length === 1) {
        diffPanel.append(h('p', {class: 'muted small'}, lab('meth.blueprint.diffNone')));
      }

      return h('section', {class: 'bp-section bp-changed', 'data-bp-section': 'changed'},
        h('header', {class: 'bp-section-head'}, h('h2', null, lab('meth.blueprint.whatChanged'))),
        h('div', {class: 'bp-section-body'},
          h('h3', {class: 'bp-subhead'}, lab('meth.blueprint.versionsHeading')),
          versionRows,
          versions.length >= 2 ? h('h3', {class: 'bp-subhead'}, lab('meth.blueprint.diffHeading')) : null,
          diffPanel,
        ),
      );
    };

    // ---- (4) All records, sorted ---------------------------------------------------------
    const groupLabel = (group) => lab(`meth.blueprint.group.${group}`);
    const groupLabelText = (group) => (group === 'not_placed' ? tx('meth.blueprint.group.not_placed') : group.startsWith('step:') ? tx('meth.blueprint.moveStepOption', {step: stepTitle(group.slice(5))}) : tx(`meth.blueprint.group.${group}`));

    const recordRow = (rec, group) => {
      const id = rec.id || rec.rec_id;
      const head = h('summary', {class: 'bp-record-head bp-record-summary', 'data-act': 'record-more'},
        recLink(project, id), ' ',
        recordKindChip(rec.kind), ' ',
        recordStatusChip(rec), ' ',
        h('span', {class: 'bp-record-title'}, rec.shortTitle || rec.title || id),
      );
      if (rec.reason) {
        head.append(h('span', {class: 'small bp-record-reason'},
          h('strong', null, lab('meth.label.reason')), ' ', h('span', null, rec.reason),
        ));
      }
      head.append(h('span', {class: 'bp-record-more-dots', 'aria-hidden': 'true'}, '…'));
      head.addEventListener('click', (event) => {
        if (isWide() && !linkInside(event.target)) event.preventDefault();
      });
      const actions = h('div', {class: 'bp-record-actions'});
      const line = h('div', {class: 'bp-record-line'},
        h('details', {class: 'bp-record-more', open: isWide() ? true : null}, head, actions),
      );
      const stepKeys = rec.stepKeys || [];
      if (stepKeys.length) {
        const labels = rec.stepLabels || [];
        actions.append(h('details', {class: 'bp-record-steps'},
          h('summary', {class: 'btn small ghost', 'data-act': 'record-steps-toggle'}, lab('meth.blueprint.stepsPrefix')),
          h('div', {class: 'bp-record-steps-list small'},
            stepKeys.map((sk, i) => [
              i ? ', ' : null,
              h('a', {class: 'bp-step-link', href: '#', 'data-step-link': sk, onclick: (e) => { e.preventDefault?.(); jumpToStep(sk); }}, labels[i] || stepTitle(sk)),
            ]),
          ),
        ));
      }
      if (!demo && !readOnly) {
        const area = h('textarea', {class: 'bp-comment-input', rows: '2'});
        bindAttr(area, 'placeholder', 'meth.blueprint.commentPlaceholder');
        bindAttr(area, 'aria-label', 'meth.blueprint.recordCommentAria', {id});
        commentRefs.push({kind: 'record', key: id, area});
        area.addEventListener('input', () => {
          const tag = `record:${id}`;
          const body = fieldValue(area).trim();
          if (body) state.draftComments.set(tag, {kind: 'record', key: id, body});
          else state.draftComments.delete(tag);
        });
        actions.append(h('details', {class: 'bp-record-comment'},
          h('summary', {class: 'btn small ghost', 'data-act': 'record-comment-toggle'}, lab('meth.blueprint.addComment')),
          rec.comments && rec.comments.length ? h('div', {class: 'bp-record-comments'}, commentList(rec.comments)) : null,
          h('div', {class: 'bp-comment-form'},
            area,
            h('button', {type: 'button', class: 'btn small', 'data-act': 'record-comment', onclick: () => {
              const body = fieldValue(area).trim();
              if (!body) return;
              sendComment(`record:${id}`, `records/${enc(id)}/comments`, body);
            }}, lab('meth.blueprint.addComment')),
          ),
        ));
      } else if (rec.comments && rec.comments.length) {
        actions.append(h('div', {class: 'bp-record-comments'}, commentList(rec.comments)));
      }
      if (d.proposal && !demo && !readOnly && group !== 'closed') {
        const moveOptions = [
          {value: '', labelKey: 'meth.blueprint.moveChoose'},
          {value: 'not_placed', labelKey: 'meth.blueprint.group.not_placed'},
          {value: 'parked', labelKey: 'meth.blueprint.group.parked'},
          {value: 'principle', labelKey: 'meth.blueprint.group.principle'},
          {value: 'overtaken', labelKey: 'meth.blueprint.group.overtaken'},
          ...((d.proposal.steps || []).map((ps) => ({value: `step:${ps.step_key || ps.key}`, labelKey: 'meth.blueprint.moveStepOption', params: {step: ps.title || ps.step_key || ps.key}}))),
        ];
        const moveSel = makeSelect(moveOptions, '', {class: 'bp-move-select'});
        bindAttr(moveSel, 'aria-label', 'meth.blueprint.moveTargetAria', {id});
        const reasonInput = h('input', {type: 'text', class: 'bp-move-reason', 'data-move-reason': id});
        bindAttr(reasonInput, 'placeholder', 'meth.blueprint.moveReasonPlaceholder');
        bindAttr(reasonInput, 'aria-label', 'meth.blueprint.moveReason');
        const reasonField = h('label', {class: 'field bp-move-reason-field'},
          h('span', null, lab('meth.blueprint.moveReason')),
          reasonInput,
        );
        const moveBtn = h('button', {type: 'button', class: 'btn small', 'data-act': 'move-record', onclick: () => {
          const target = fieldValue(moveSel).trim();
          if (!target) return;
          const reason = fieldValue(reasonInput).trim();
          if ((target === 'parked' || target === 'overtaken') && !reason) {
            const msg = tx('meth.blueprint.moveReasonRequired', {id, group: groupLabelText(target)});
            flash.set({tone: 'bad', text: msg});
            notify(msg, {tone: 'bad'});
            return;
          }
          const withReason = target === 'parked' || target === 'principle' || target === 'overtaken';
          const move = withReason ? {group: target, reason} : {group: target};
          actBlueprint('proposal', {shown: d.shown, moves: {[id]: move}}, tx('meth.blueprint.moveDone', {id, group: groupLabelText(target)}));
        }}, lab('meth.blueprint.moveBtn'));
        const syncMove = () => {
          const target = fieldValue(moveSel).trim();
          const showReason = target === 'parked' || target === 'principle' || target === 'overtaken';
          const needsReason = target === 'parked' || target === 'overtaken';
          if (showReason) {
            reasonField.removeAttribute('hidden');
            reasonInput.removeAttribute('disabled');
          } else {
            reasonField.setAttribute('hidden', '');
            reasonInput.setAttribute('disabled', '');
          }
          if (needsReason && !fieldValue(reasonInput).trim()) moveBtn.setAttribute('disabled', '');
          else moveBtn.removeAttribute('disabled');
          const reason = fieldValue(reasonInput).trim();
          if (target) state.draftMoves.set(id, reason ? {group: target, reason} : {group: target});
          else state.draftMoves.delete(id);
        };
        const getMove = () => {
          const target = fieldValue(moveSel).trim();
          if (!target) return null;
          const reason = fieldValue(reasonInput).trim();
          const withReason = target === 'parked' || target === 'principle' || target === 'overtaken';
          return withReason ? {group: target, reason} : {group: target};
        };
        moveSel.addEventListener('change', syncMove);
        reasonInput.addEventListener('input', syncMove);
        syncMove();
        moveRefs.set(id, {getMove});
        actions.append(h('details', {class: 'bp-record-move'},
          h('summary', {class: 'btn small ghost', 'data-act': 'move-group'}, lab('meth.blueprint.moveGroup')),
          h('div', {class: 'bp-move-form'},
            moveSel,
            reasonField,
            moveBtn,
          ),
        ));
      }
      return h('li', {class: 'bp-record', 'data-record': id, 'data-group': group}, line);
    };

    const allRecordsSection = () => {
      const all = d.allRecords || {groups: {}, counts: {}};
      const groups = all.groups || {};
      const body = [];
      let totalShown = 0;
      for (const group of GROUP_ORDER) {
        const entries = groups[group] || [];
        if (!entries.length) continue;
        totalShown += entries.length;
        const groupNode = h('section', {class: `bp-record-group bp-group-${group}${group === 'not_placed' ? ' is-unplaced' : ''}`, 'data-group': group},
          h('h3', {class: 'bp-group-head'}, groupLabel(group), ' ', chip(String(entries.length), group === 'not_placed' ? 'warn' : 'muted')),
          group === 'not_placed' ? h('p', {class: 'small bp-unplaced-hint'}, lab('meth.blueprint.notPlacedHint')) : null,
          h('ul', {class: 'bp-record-list'}, entries.map((rec) => recordRow(rec, group))),
        );
        body.push(groupNode);
      }
      const closed = groups.closed || [];
      if (closed.length) {
        totalShown += closed.length;
        body.push(h('details', {class: 'bp-record-group bp-closed', 'data-group': 'closed'},
          h('summary', {class: 'bp-group-summary'}, h('span', {class: 'bp-group-title'}, groupLabel('closed')), ' ', chip(String(closed.length), 'muted')),
          h('ul', {class: 'bp-record-list'}, closed.map((rec) => recordRow(rec, 'closed'))),
        ));
      }
      if (!totalShown) body.push(h('p', {class: 'muted small'}, lab('meth.blueprint.noRecords')));
      return h('section', {class: 'bp-section bp-records', 'data-bp-section': 'records'},
        h('header', {class: 'bp-section-head'}, h('h2', null, lab('meth.blueprint.allRecords'))),
        h('div', {class: 'bp-section-body'}, body),
      );
    };

    node.append(...[
      head,
      flash.node,
      historicalBanner,
      staleBanner,
      d.proposal && !readOnly ? proposalCard(d.proposal) : null,
      whereSection(),
      pipelineSection(),
      whatChangedSection(),
      allRecordsSection(),
    ].filter(Boolean));
    syncRecordDisclosure();
    renderMath(node)?.catch?.(() => {});
  };

  reload = async (fresh = false) => {
    const my = ++generation;
    const next = await load(fresh);
    if (my !== generation) return;
    build(next);
  };

  reloadStale = async (staleFlash = null) => {
    const my = ++generation;
    try {
      if (typeof ctx.invalidateProject === 'function') {
        try { await ctx.invalidateProject(project); } catch { /* cache invalidation is best effort */ }
      }
      const next = await load(true);
      if (my !== generation) return;
      state.staleNotice = true;
      build(next);
      if (staleFlash) flash.set({...staleFlash, stale: true});
    } catch (error) {
      if (my !== generation) return;
      state.staleNotice = false;
      reportError(error);
    }
  };

  data = await load();
  build(data);
  wideMq?.addEventListener?.('change', syncRecordDisclosure);
  return {
    node, title: tx('meth.blueprint.title'), titleFn: () => tx('meth.blueprint.title'),
    dispose: () => wideMq?.removeEventListener?.('change', syncRecordDisclosure),
  };
}
