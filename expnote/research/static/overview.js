// The project Overview (`#/p/<project>`): the project at a glance, cockpit style. What waits
// for the user, what happened lately, and one card per system (plans, methodology, evidence,
// runs) that leads to its own page. The plans dashboard that used to be here is the Plans
// page (`#/p/<project>/plans`). Read-only: nothing on this page writes.
import {h, annunciator, chip, gauge, jumpTo, led, link, liveLabel, pageHead, pfd, route, withStyle} from '/research/ui.js';
import {t, bind} from '/research/i18n-research.js';

const enc = encodeURIComponent;
const day = iso => String(iso || '').slice(0, 10);
const stamp = iso => String(iso || '').slice(0, 16).replace('T', ' ');

// Plan states that are over; every other state is a plan in progress.
const PLAN_DONE = new Set(['closed', 'superseded', 'withdrawn']);
const PLAN_TONE = {closed: 'ok', superseded: 'off', withdrawn: 'off'};

// A card: a caption bar (a light, a title, a count or a link) and its body.
function card(cls, {light, titleKey, aside}, ...body) {
  return h('section', {class: `ov-card ${cls}`},
    h('header', {class: 'ov-card-head'}, light ? led(light) : null, h('h2', null, liveLabel(titleKey)), aside || null),
    ...body);
}
const go = (href, key) => h('a', {class: 'ov-go', href}, liveLabel(key), ' →');
const rows = list => h('ul', {class: 'ov-rows'}, list);
const row = (tone, idNode, text, tag) => h('li', {class: 'ov-row', 'data-tone': tone}, led(tone), h('span', {class: 'ov-row-id num'}, idNode), h('span', {class: 'ov-row-text'}, text), tag || null);

// Decisions by month, the last few months, as a small bar chart (heights through the CSSOM).
function monthBars(decisions, today) {
  const end = String(today || '').slice(0, 7) || day(new Date().toISOString()).slice(0, 7);
  const [y, m] = end.split('-').map(Number);
  const months = [];
  for (let i = 5; i >= 0; i -= 1) {
    const date = new Date(Date.UTC(y, m - 1 - i, 1));
    months.push(date.toISOString().slice(0, 7));
  }
  const counts = months.map(mo => decisions.filter(d => String(d.date || '').startsWith(mo)).length);
  const top = Math.max(1, ...counts);
  return h('div', {class: 'ov-bars', role: 'img', 'aria-label': months.map((mo, i) => `${mo}: ${counts[i]}`).join(', ')},
    months.map((mo, i) => h('span', {class: 'ov-bar-col'},
      withStyle(h('i', {class: counts[i] ? 'ov-bar' : 'ov-bar is-zero'}), '--h', (counts[i] / top).toFixed(3)),
      h('span', {class: 'ov-bar-month num'}, mo.slice(5)))));
}

export async function overviewPage(ctx) {
  const P = ctx.project;
  const base = `/projects/${enc(P)}`;
  const [home, plansBody, decisionsBody, evBody] = await Promise.all([
    ctx.api(`${base}/home`), ctx.api(`${base}/plans`), ctx.api(`${base}/decisions`), ctx.api(`${base}/ev`),
  ]);
  const d = home.data;
  const plans = plansBody.data.plans || [];
  const decisions = decisionsBody.data.decisions || [];
  const ev = evBody.data.ev || [];
  const meth = d.methodology || null;
  // The methodology queue lists its items only on the methodology payload; read it when
  // something is waiting there.
  const queueItems = meth?.queue?.count
    ? ((await ctx.api(`${base}/methodology`)).data?.queue?.items || [])
    : [];

  const name = d.project?.name || P;
  // `/home` sends the first few TODOs (the user's first) with the totals; counts come from the
  // totals, the rows are a preview. A proposed decision is also a derived user TODO
  // (`decision-proposed`): it is listed once, as the decision.
  const todos = d.todos?.items || [];
  const awaiting = d.decisions?.awaiting || [];
  const userTodos = todos.filter(x => x.owner === 'user' && x.kind !== 'decision-proposed');
  const agentTodos = todos.filter(x => x.owner !== 'user');
  const userTotal = d.todos?.user ?? todos.filter(x => x.owner === 'user').length;
  const agentTotal = d.todos?.agent ?? agentTodos.length;
  const active = plans.filter(p => !PLAN_DONE.has(p.status) && !p.archived);
  const byStatus = plans.reduce((m, p) => (m[p.status] = (m[p.status] || 0) + 1, m), {});
  const topics = meth?.topics || [];
  const openRounds = topics.filter(x => x.openRound).length;
  const labelled = ev.filter(x => x.labelState === 'filled').length;
  const noLabel = ev.filter(x => x.labelState === 'na').length;
  const toLabel = ev.filter(x => x.labelState === 'empty' || x.labelState === 'partial').length;
  const findings = d.findings || {fail: 0, warn: 0};
  const index = d.index || {};
  const indexDays = index.built && Number.isFinite(index.ageSeconds) ? Math.floor(index.ageSeconds / 86400) : null;
  const runs = d.runs?.recent || [];

  // ---- what waits for the user: the methodology queue, the user's TODOs, decisions awaiting.
  const kindKey = k => ({'blueprint-proposal': 'meth.queue.kind.blueprintProposal', 'ruling-text': 'meth.queue.kind.rulingText', 'decision-open': 'meth.queue.kind.decisionOpen', 'decision-review': 'meth.queue.kind.decisionReview'})[k];
  const queueHref = i => i.queueKind === 'blueprint-proposal' ? route.methodologyBlueprint(P) : route.methodologyRecord(P, i.id);
  const queueLabel = i => i.queueKind === 'blueprint-proposal' ? liveLabel('meth.queue.item.blueprint', {revision: i.revision ?? ''}) : (i.label ? `${i.label} ${i.id}` : i.id);
  const queueTitle = i => i.queueKind === 'blueprint-proposal' ? (i.reason || '') : (i.title || '');
  const waitingRows = [
    ...queueItems.map(i => row('warn', link(queueHref(i), queueLabel(i)), [queueTitle(i), ' ', h('span', {class: 'muted'}, '· ', liveLabel('core.overview.fromMethodology'))],
      kindKey(i.queueKind) ? chip(t(kindKey(i.queueKind)), 'warn') : null)),
    ...userTodos.map(x => row('warn', link(route.todos(P), x.ref || x.id), x.message || '', chip(t('core.overview.todoTag'), 'warn'))),
    ...awaiting.map(x => row('warn', link(route.decision(P, x.id), x.id), x.title || '', chip(t('core.overview.decisionTag'), 'warn'))),
  ];
  // The user's TODOs already count each proposed decision.
  const waitingCount = (meth?.queue?.count ?? queueItems.length) + userTotal;
  const userShown = userTodos.length + awaiting.length;

  // ---- what happened lately: the topics' latest briefs, decisions and runs, newest first.
  const events = [
    ...topics.filter(x => x.latestBrief?.at).map(x => ({at: x.latestBrief.at, tone: 'info', id: link(route.methodologyTopic(P, x.id), x.latestBrief.id), text: [liveLabel('core.overview.briefOn'), ' ', x.title || x.id]})),
    ...decisions.filter(x => x.date).map(x => ({at: String(x.date), tone: x.status === 'confirmed' ? 'ok' : x.status === 'proposed' ? 'warn' : 'off', id: link(route.decision(P, x.id), `#${x.number ?? x.id}`), text: x.title || ''})),
    ...runs.filter(x => x.updatedAt).map(x => ({at: x.updatedAt, tone: x.status === 'failed' ? 'bad' : x.status === 'finished' ? 'ok' : 'info', id: h('span', null, x.id), text: [liveLabel('core.overview.runLine', {status: x.status || ''}), ' ', x.topic || '']})),
  ].sort((a, b) => String(b.at).localeCompare(String(a.at))).slice(0, 10);
  const activity = [];
  let lastDay = null;
  for (const e of events) {
    if (day(e.at) !== lastDay) {
      lastDay = day(e.at);
      activity.push(h('li', {class: 'ov-day num', 'aria-hidden': 'true'}, lastDay));
    }
    activity.push(row(e.tone, e.id, e.text, h('span', {class: 'ov-row-time num'}, String(e.at).length > 10 ? stamp(e.at).slice(11) : '')));
  }

  // ---- the lights.
  const lit = (n, tone) => (n ? tone : 'off');
  const jump = cls => () => jumpTo(node.querySelector?.(`.${cls}`));
  const lights = annunciator([
    {key: 'waiting', label: liveLabel('core.overview.lights.waiting'), count: waitingCount, tone: lit(waitingCount, 'warn'), onSelect: jump('ov-waiting')},
    {key: 'activePlans', label: liveLabel('core.overview.lights.activePlans'), count: active.length, tone: lit(active.length, 'info'), onSelect: () => { window.location.hash = route.plans(P); }},
    meth ? {key: 'openRounds', label: liveLabel('core.overview.lights.openRounds'), count: openRounds, tone: lit(openRounds, 'info'), onSelect: () => { window.location.hash = route.methodology(P); }} : null,
    {key: 'agentTodos', label: liveLabel('core.overview.lights.agentTodos'), count: agentTotal, tone: lit(agentTotal, 'info'), onSelect: jump('ov-agent')},
    {key: 'toLabel', label: liveLabel('core.overview.lights.toLabel'), count: toLabel, tone: lit(toLabel, 'info'), onSelect: () => { window.location.hash = route.evList(P); }},
    {key: 'checks', label: liveLabel('core.overview.lights.checks'), count: findings.fail || 0, tone: findings.fail ? 'bad' : 'ok', onSelect: () => { window.location.hash = route.health(P); }},
    {key: 'index', label: liveLabel('core.overview.lights.index'), count: indexDays === null ? '—' : `${indexDays}d`, tone: indexDays === null || indexDays >= 1 ? 'warn' : 'ok', onSelect: null},
  ], {className: 'ov-lights'});
  lights.setAttribute('aria-label', t('core.overview.lights.aria'));
  bind(lights, 'aria-label', api => api.t('core.overview.lights.aria'));

  // ---- the head and its instruments.
  const instruments = [
    gauge({label: liveLabel('core.overview.inst.plans'), value: active.length, of: plans.length,
      segments: Object.entries(byStatus).map(([s, n]) => ({key: s, tone: PLAN_TONE[s] || 'info', weight: n})),
      note: liveLabel('core.overview.inst.plansNote', {closed: byStatus.closed || 0, superseded: byStatus.superseded || 0}), className: 'ov-gauge-plans'}),
    gauge({label: liveLabel('core.overview.inst.evidence'), value: labelled, of: ev.length, share: ev.length ? labelled / ev.length : 0,
      note: liveLabel('core.overview.inst.evidenceNote', {count: noLabel}), className: 'ov-gauge-ev'}),
    gauge({label: liveLabel('core.overview.inst.decisions'), value: decisions.length, note: monthBars(decisions, d.today), className: 'ov-gauge-decisions'}),
  ];
  const head = pfd(pageHead({
    title: name,
    chips: [waitingCount ? chip(t('core.overview.waitingChip', {count: waitingCount}), 'warn') : chip(t('core.overview.nothingWaiting'), 'ok')],
    meta: [
      h('span', null, liveLabel('core.overview.summary', {plans: plans.length, decisions: decisions.length, ev: ev.length})),
      h('a', {href: route.health(P)}, liveLabel('core.overview.checksLine', {fail: findings.fail || 0, warn: findings.warn || 0})),
    ],
  }), instruments);

  // ---- the body: what waits and what happened (left); the systems and the agent's queue (right).
  // A list the server capped ends with a link to the whole TODO list.
  const more = (shown, total, owner) => total > shown
    ? h('p', {class: 'ov-more small'}, link(route.todos(P, {owner}), liveLabel('core.overview.allTodos', {count: total})))
    : null;
  const left = h('div', {class: 'ov-col'},
    card('ov-waiting', {light: lit(waitingCount, 'warn'), titleKey: 'core.overview.waitingTitle', aside: h('span', {class: 'ov-count num'}, String(waitingCount))},
      waitingRows.length ? rows(waitingRows) : userTotal ? null : h('p', {class: 'ov-empty muted'}, liveLabel('core.overview.nothingWaitingLong')),
      more(userShown, userTotal, 'user')),
    card('ov-activity', {titleKey: 'core.overview.activityTitle'},
      activity.length ? rows(activity) : h('p', {class: 'ov-empty muted'}, liveLabel('core.overview.noActivity'))),
  );
  const system = (cls, titleKey, href, goKey, big, bigKey, lines) => card(`ov-system ${cls}`, {titleKey, aside: href ? go(href, goKey) : null},
    h('div', {class: 'ov-system-body'},
      h('div', {class: 'ov-big num'}, String(big), ' ', h('small', null, bigKey)),
      lines.filter(Boolean).map(line => h('p', null, line))));
  const lastRun = runs[0];
  // The Runs app is where the header's Runs link goes (language-aware, absent on a
  // Research-only server); the card links there only when that link is shown.
  const runsLink = typeof document !== 'undefined' ? document.getElementById?.('runsLink') : null;
  const runsHref = runsLink && !runsLink.hasAttribute?.('hidden') ? runsLink.getAttribute('href') : null;
  const right = h('div', {class: 'ov-col'},
    h('div', {class: 'ov-systems'},
      system('ov-sys-plans', 'core.overview.plansTitle', route.plans(P), 'core.overview.open', active.length, liveLabel('core.overview.inProgress'),
        active.length
          ? active.slice(0, 3).map(p => h('span', {class: 'ov-line'}, link(route.plan(P, p.id), p.id), ' ', chip(p.status, 'info')))
          : [liveLabel('core.overview.noActivePlan')]),
      meth ? system('ov-sys-meth', 'core.overview.methodologyTitle', route.methodology(P), 'core.overview.open', topics.length, liveLabel('core.overview.topics'),
        topics.map(x => h('span', {class: 'ov-line'}, link(route.methodologyTopic(P, x.id), x.title || x.id), x.openRound ? [' ', chip(t('core.overview.roundOpen', {round: x.openRound}), 'info')] : null))) : null,
      system('ov-sys-ev', 'core.overview.evidenceTitle', route.evList(P), 'core.overview.open', ev.length, liveLabel('core.overview.pages'),
        [liveLabel('core.overview.evidenceLine', {labelled, na: noLabel, waiting: toLabel})]),
      system('ov-sys-runs', 'core.overview.runsTitle', runsHref, 'core.overview.open', runs.length, liveLabel('core.overview.recentRuns'),
        [lastRun ? liveLabel('core.overview.lastRun', {id: lastRun.id, date: day(lastRun.updatedAt), workspace: lastRun.workspace || ''}) : liveLabel('core.overview.noRuns')]),
    ),
    card('ov-agent', {titleKey: 'core.overview.agentTitle', aside: h('span', {class: 'ov-count num'}, String(agentTotal))},
      agentTodos.length
        ? rows(agentTodos.map(x => row('info', link(route.todos(P), x.ref || x.id), x.message || '', x.plan ? link(route.plan(P, x.plan), x.plan) : null)))
        : agentTotal ? null : h('p', {class: 'ov-empty muted'}, liveLabel('core.overview.agentEmpty')),
      more(agentTodos.length, agentTotal, 'agent')),
  );
  const node = h('div', {class: 'page cockpit-page project-overview'}, head, lights, h('div', {class: 'ov-body'}, left, right));
  return {node, title: name};
}
