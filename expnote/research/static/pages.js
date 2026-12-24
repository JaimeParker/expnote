import { annotationSourceLinks } from "/research/annotation-activity.js";
import { bind, formatUiText, has, parts, t as tt } from "/research/i18n-research.js";
import { discussionsPage } from "/research/discussions.js";
import { blueprintPage } from "/research/methodology-blueprint.js";
import { mapPage } from "/research/methodology-map.js";
import { methodologyPage, queueCounts, recordPage as methodologyRecordPage, sourcePage } from "/research/methodology.js";
// Page renderers. Each takes ctx {project, params, arg, state, api} and returns
// Promise<{node, title, keepScroll?, select?, keys?}>. Content from the vault is shown as-is.
// Master-detail list pages (decisions, evidence, TODOs, search) live in lists.js.
import {
  authorName,
  base,
  crumbsTo,
  decisionDetail,
  decisionHref,
  decisionRow,
  deliverablesList,
  evDetailParts,
  kindPhrase,
  labels,
  madeUnderPlan,
  projectName,
  revisionSummary,
  runRef,
  todoRow,
} from "/research/detail.js";
import { decisionActions, diffPre, openDecisionAction, planCloseAction, resReviewPanel, todoAddForm, toast } from "/research/actions.js";
import { AnnotatableDocPage, DocumentReaderPage, makeWrite, topicDocHref } from "/research/doc-page.js";
import { withEditing } from "/research/editable-doc-page.js";
import { reviewReader } from "/research/image-viewer.js";
import { planLanes, lanesLegend } from "/research/lanes.js";
import { LISTS } from "/research/lists.js";
import { overviewPage } from "/research/overview.js";
import { storageControl } from "/research/storage.js";
import {
  attachmentsSection,
  append,
  chip,
  clear,
  commandBlock,
  documentHref,
  emptyState,
  evRef,
  h,
  icon,
  led,
  kv,
  laneOf,
  link,
  annunciator,
  jumpTo,
  pageHead,
  pair,
  panel,
  planTag,
  plural,
  prose,
  relTime,
  route,
  section,
  short,
  shownPath,
  statusChip,
  statusWord,
  store,
  table,
  toneOf,
  dayLabel,
} from "/research/ui.js";

const enc = encodeURIComponent;

// "PLAN-900A：title" -> "title": the id is shown on its own.
const plainTitle = (info) => (info.title || "").replace(new RegExp(`^${info.id}\\s*[：:—–-]*\\s*`), "").trim() || info.title || info.id;

// Lane-aware pages await ctx.lanesReady alongside their own fetches (started in parallel
// by the shell), never before them, so plan colours still follow the fetched plan order.
const withLanes = (ctx, promise) => (ctx.lanesReady ? Promise.all([promise, ctx.lanesReady]).then(([value]) => value) : promise);

function healthSentence(home) {
  const f = home.findings;
  const parts = [f.fail ? tt("core.pages.healthFailing", { count: f.fail }) : tt("core.pages.healthClean")];
  if (f.warn) parts.push(tt("core.pages.healthWarning", { count: f.warn }));
  const index = home.index;
  if (!index || !index.built) parts.push(tt("core.pages.healthIndexNotBuilt"));
  else if (index.ageSeconds !== null && index.ageSeconds !== undefined && index.ageSeconds > 3600) parts.push(tt("core.pages.healthIndexAge", { age: relTime(index.builtAt) }));
  else parts.push(tt("core.pages.healthIndexFresh"));
  const sentence = parts.join(", ");
  return sentence.charAt(0).toUpperCase() + sentence.slice(1);
}

function flagList(flags) {
  if (!flags.length) return h("p", { class: "muted small ok-line" }, icon("check"), ` ${tt("core.pages.noEnvWarnings")}`);
  return h(
    "ul",
    { class: "flags" },
    flags.map((f) =>
      h(
        "li",
        { "data-tone": f.status === "fail" ? "bad" : "warn" },
        h("div", null, statusChip("doctor", f.status), " ", h("strong", null, f.id), " ", formatUiText(f, "message")),
        f.remediation ? h("div", { class: "muted small" }, ...parts("core.common.tryLabel", { value: h("code", null, formatUiText(f, "remediation", f.remediation)) })) : null,
      ),
    ),
  );
}

// ---- PROJECTS INDEX ---------------------------------------------------------------------------

function projectSummary(ctx, project, home) {
  const P = project.id;
  const awaiting = home.decisions.awaiting;
  const statusCounts = Object.entries(home.plans.byStatus).map(([status, n]) => h("a", { class: "status-count", href: route.plans(P, { status }) }, statusChip("plan", status), " ", h("b", null, String(n))));
  const runs = home.runs.recent;
  return h(
    "article",
    { class: "panel project-summary" },
    h("header", { class: "panel-head" }, h("h2", null, h("a", { href: route.project(P) }, project.name)), h("a", { class: "health-line", href: route.health(P) }, healthSentence(home))),
    h(
      "div",
      { class: "summary-grid" },
      h(
        "div",
        null,
        h("h3", null, tt("core.pages.plans"), " ", h("span", { class: "count" }, String(home.plans.total))),
        statusCounts.length ? h("div", { class: "status-counts" }, statusCounts) : emptyState(tt("core.pages.noPlansYet")),
        h("h3", null, tt("core.pages.waitingOnYou"), " ", h("span", { class: "count", "data-tone": awaiting.length ? "warn" : "muted" }, String(awaiting.length))),
        awaiting.length
          ? h("ul", { class: "drows" }, awaiting.slice(0, 5).map((d) => decisionRow(ctx, { ...d, status: "proposed" }, { href: route.decision(P, d.id) })))
          : h("p", { class: "muted ok-line" }, icon("check"), ` ${tt("core.pages.nothingWaits")}`),
        h("p", { class: "small" }, pair(tt("core.pages.agentQueue"), tt("core.pages.agentQueueItems", { count: home.todos.agent })), " ", link(route.project(P), tt("core.pages.openOverview"), icon("chevron"))),
      ),
      h(
        "div",
        null,
        h("h3", null, tt("core.pages.recentRuns")),
        runs.length
          ? table([tt("core.pages.colRun"), tt("core.pages.colTopic"), tt("core.pages.colStatus")], runs.slice(0, 5).map((r) => [runRef(ctx, r.id), h("span", { class: "clip" }, r.topic), statusChip("run", r.status)]))
          : h("p", { class: "muted small" }, home.runs.workspaces.length ? tt("core.pages.noRunsLinked") : tt("core.pages.noWorkspaceLinked")),
      ),
      h("div", null, h("h3", null, tt("core.pages.environment")), flagList(home.doctor.flags)),
    ),
  );
}

async function indexPage(ctx) {
  const { state, api } = ctx;
  const grid = h("div", { class: "project-grid" });
  const node = h("div", { class: "page" }, pageHead({ title: tt("core.pages.research"), meta: [pair(tt("core.pages.projects"), String(state.projects.length))] }), grid);
  if (!state.projects.length) {
    grid.append(
      emptyState(tt("core.pages.noProjects"), tt("core.pages.registerHint")),
      commandBlock("expnote project register --vault-root <vault> --project-dir <dir> --images-dir <dir> --profile-note <file>"),
      commandBlock("expnote demo init"),
      commandBlock("expnote web --demo"),
    );
  }
  for (const project of state.projects) {
    const slot = h("div", { class: "project-slot" }, h("div", { class: "panel skeleton-card" }, h("h2", null, project.name), h("div", { class: "skeleton", role: "status" }, h("div", { class: "skeleton-line", "data-w": "1" }), h("div", { class: "skeleton-line", "data-w": "2" }), h("div", { class: "skeleton-line", "data-w": "0" }))));
    grid.append(slot);
    api(`${base(project.id)}/home`)
      .then((body) => slot.replaceChildren(projectSummary(ctx, project, body.data)))
      .catch((error) => {
        slot.replaceChildren(
          h("article", { class: "panel" }, h("h2", null, project.name), h("div", { class: "error-box", role: "alert" }, h("strong", null, error.code), h("p", null, formatUiText(error, "message")), error.remediation ? h("p", { class: "remediation" }, ...parts("core.common.tryLabel", { value: h("code", null, formatUiText(error, "remediation", error.remediation)) })) : null)),
        );
      });
  }
  return { node, title: tt("core.pages.research"), titleFn: () => tt("core.pages.research") };
}

// ---- PLANS DASHBOARD -------------------------------------------------------------------------------
// `#/p/<project>/plans`: what waits for the user, the plans, the methodology queue, the runs,
// the decisions feed and the plan lanes. The project Overview (`#/p/<project>`) is overview.js.

const ACTIVE_ORDER = ["awaiting-approval", "running", "approved", "read-out", "draft"];

// Marks a note of a plan's finished cycle (before it was reopened).
function cycleTag(item) {
  return item.earlierCycle ? h("span", { class: "tag-earlier" }, tt("core.pages.earlierCycle")) : null;
}

// Who approved an exec-plan's rules: the agent (no new judgement rules) or the user.
function approvedTag(item) {
  return item.approvedBy ? h("span", { class: `tag-approved by-${item.approvedBy}` }, tt("core.pages.approvedBy", { who: item.approvedBy })) : null;
}

function planRow(ctx, p) {
  const P = ctx.project;
  return h(
    "li",
    { class: "plan-row" },
    h("div", { class: "plan-name" }, planTag(P, p.id), h("span", { class: "plan-title" }, plainTitle(p)), p.openItems ? h("span", { class: "open-count" }, tt("core.pages.openItemsCount", { count: p.openItems })) : null),
    h("span", { class: "plan-status" }, statusChip("plan", p.status)),
    h("span", { class: "plan-result" }, p.resStatus ? statusChip("res", p.resStatus) : h("span", { class: "muted" }, tt("core.common.none"))),
    h("span", { class: "n", "data-label": "EV" }, String(p.evCount)),
    h("span", { class: "n", "data-label": tt("core.pages.decisions") }, String(p.decisionCount)),
  );
}

// Closed and replaced plans, the latest closed first (the closing decision's date, then
// its number). Only the latest CLOSED_SHOWN show until the button opens the rest; every
// visit starts folded.
const CLOSED_SHOWN = 3;
function finishedRows(ctx, finished, fold) {
  const key = (p) => [String(p.closedOn || ""), String(p.closedDecision || ""), String(p.id)];
  const newest = [...finished].sort((a, b) => {
    const [x, y] = [key(a), key(b)];
    return y[0].localeCompare(x[0]) || y[1].localeCompare(x[1], undefined, { numeric: true }) || y[2].localeCompare(x[2]);
  });
  const rows = newest.map((p) => planRow(ctx, p));
  const list = h("ul", { class: "plan-rows" }, rows);
  if (!fold || rows.length <= CLOSED_SHOWN) return list;
  const extra = rows.slice(CLOSED_SHOWN);
  const button = h("button", { type: "button", class: "btn small plan-rows-more", "aria-expanded": "false" });
  const draw = (open) => {
    for (const row of extra) row.hidden = !open;
    button.setAttribute("aria-expanded", String(open));
    button.textContent = open ? tt("core.pages.showLatestClosed", { count: CLOSED_SHOWN }) : tt("core.pages.showAllClosed", { count: rows.length });
  };
  button.addEventListener("click", () => draw(button.getAttribute("aria-expanded") !== "true"));
  draw(false);
  return [list, h("p", { class: "plan-rows-foot" }, button)];
}

function plansPanel(ctx, plans, wanted) {
  const P = ctx.project;
  const active = ACTIVE_ORDER.flatMap((status) => plans.filter((p) => p.status === status));
  const finished = plans.filter((p) => !ACTIVE_ORDER.includes(p.status));
  const head = h("div", { class: "plan-row head" }, h("span", null, tt("core.pages.colPlan")), h("span", null, tt("core.pages.colStatus")), h("span", null, tt("core.pages.colResult")), h("span", { class: "n" }, "EV"), h("span", { class: "n" }, tt("core.pages.decisions")));
  const note = wanted ? h("p", { class: "small filter-note" }, ...parts("core.pages.showingPlans", { status: statusChip("plan", wanted) }), link(route.plans(P), tt("core.pages.showAll"))) : null;
  return panel(
    tt("core.pages.plans"),
    [
      note,
      head,
      active.length ? h("ul", { class: "plan-rows" }, active.map((p) => planRow(ctx, p))) : plans.length ? h("p", { class: "muted small pad" }, tt("core.pages.noPlanRunning")) : emptyState(tt("core.pages.noPlanMatches")),
      finished.length ? section(tt("core.pages.closedOrReplaced"), finishedRows(ctx, finished, !wanted), { count: finished.length, id: "finished" }) : null,
    ],
    { count: plans.length, className: "plans-panel" },
  );
}

// The Methodology section: the user's queue as three counts with links (spec 6.4). A
// server older than the queue sends one entry per topic instead, shown as before; one
// older still sends no `methodology` and gets no section.
function methodologyPanel(ctx, methodology) {
  if (methodology && methodology.queue) {
    const queue = methodology.queue;
    return panel(tt("core.pages.methodology"), queueCounts(ctx.project, queue), { count: tt("core.pages.forYouCount", { count: queue.count || 0 }), tone: queue.count ? "warn" : undefined, className: "methodology-panel" });
  }
  if (!methodology || !Array.isArray(methodology.topics)) return null;
  const P = ctx.project;
  const topics = methodology.topics;
  const topicHref = (id) => route.methodologyTopic(P, id);
  const entry = (t) =>
    h(
      "li",
      { class: "method-topic" },
      h("div", { class: "method-head" }, h("a", { class: "method-title", href: topicHref(t.id) }, t.title || t.id), h("span", { class: "muted small" }, t.openRound ? tt("core.pages.roundOpen", { round: t.openRound }) : tt("core.pages.noOpenRound"))),
      // The main decision is the unit counted; ungrouped rulings come second.
      t.countLabel ? h("p", { class: "method-count small" }, t.countLabel) : null,
      // One line per topic: the latest brief's date and what needs the user now (a server
      // older than this page sends neither field and gets no line).
      "latestBrief" in t || "needsYou" in t
        ? h(
            "p",
            { class: "method-brief small", "data-needs-you": String(t.needsYou || 0) },
            t.latestBrief ? tt("core.pages.latestFromAgent", { date: dayLabel(t.latestBrief.at) }) : tt("core.pages.noBriefYet"),
            " · ",
            h("b", null, tt("core.pages.needsYou", { count: t.needsYou || 0 })),
          )
        : null,
      t.undecided || t.toConfirm
        ? h("p", { class: "method-waiting small" }, tt("core.pages.waitingForYou"), h("b", null, tt("core.pages.undecidedCount", { count: t.undecided || 0 })), ", ", h("b", null, tt("core.pages.toConfirmCount", { count: t.toConfirm || 0 })))
        : h("p", { class: "muted small" }, tt("core.pages.nothingWaitsYou")),
      t.waitingForAgent ? h("p", { class: "method-agent muted small" }, tt("core.pages.waitingForAgent", { count: t.waitingForAgent })) : null,
      (t.latest || []).length
        ? [
            h("h3", { class: "method-sub" }, (t.latest || [])[0].kind === "main" ? tt("core.pages.latestDecisionsLower") : tt("core.pages.latestRulings")),
            h("ul", { class: "method-latest" }, t.latest.map((x) => h("li", null, h("span", { class: "date" }, dayLabel(x.date)), " ", h("span", { class: "method-text" }, x.text)))),
          ]
        : h("p", { class: "muted small" }, tt("core.pages.noDecisionYet")),
      h("div", { class: "method-foot" }, h("a", { class: "btn small", href: topicHref(t.id) }, tt("core.pages.openDiscussion")), t.updated ? h("span", { class: "muted small" }, tt("core.pages.updatedOn", { date: dayLabel(t.updated) })) : null),
    );
  return panel(
    tt("core.pages.methodology"),
    topics.length ? h("ul", { class: "method-topics" }, topics.map(entry)) : emptyState(tt("core.pages.noDiscussionYet"), tt("core.pages.topicsHint")),
    { count: tt("core.pages.topicCount", { count: topics.length }), className: "methodology-panel" },
  );
}

function feedPanel(ctx, decisions, total) {
  const P = ctx.project;
  const newest = decisions.slice(-15).reverse();
  const days = [];
  for (const d of newest) {
    const last = days[days.length - 1];
    if (last && last.date === d.date) last.rows.push(d);
    else days.push({ date: d.date, rows: [d] });
  }
  return panel(
    tt("core.pages.latestDecisions"),
    [
      days.map((day) => h("div", { class: "day-group" }, h("h3", { class: "day" }, day.date ? dayLabel(day.date) : tt("core.pages.undated"), h("span", { class: "count" }, String(day.rows.length))), h("ul", { class: "drows" }, day.rows.map((d) => decisionRow(ctx, d, { date: false }))))),
      h("p", { class: "small more-link" }, link(route.decisions(P), tt("core.pages.allDecisions", { total }), icon("chevron"))),
    ],
    { className: "feed-panel" },
  );
}

function runsPanel(ctx, home) {
  const runs = home.runs.recent;
  const linked = home.runs.workspaces.length > 0;
  return panel(
    tt("core.pages.recentRuns"),
    runs.length
      ? h(
          "ul",
          { class: "run-rows" },
          runs.map((r) =>
            h(
              "li",
              { class: "run-row" },
              h("div", { class: "run-top" }, runRef(ctx, r.id), statusChip("run", r.status), h("span", { class: "date" }, relTime(r.updatedAt))),
              h("div", { class: "run-topic" }, r.topic),
              r.result ? h("div", { class: "muted small clamp" }, r.result) : null,
            ),
          ),
        )
      : emptyState(linked ? tt("core.pages.noRunYet") : tt("core.pages.noWorkspaceLinked"), linked ? tt("core.pages.runsAppearHint") : tt("core.pages.linkWorkspaceHint")),
    { count: runs.length || null, className: "runs-panel" },
  );
}

function waitingPanel(ctx, home, userTodos, manual) {
  const awaiting = home.decisions.awaiting;
  const empty = !awaiting.length && !userTodos.length;
  const addForm = todoAddForm(ctx, manual);
  return panel(
    tt("core.pages.waitingOnYou"),
    [
      empty
        ? emptyState(tt("core.pages.nothingWaits"), tt("core.pages.nothingWaitsHint"))
        : [
            awaiting.length ? [h("h3", null, tt("core.pages.decisionsToApprove")), h("ul", { class: "drows" }, awaiting.map((d) => decisionRow(ctx, { ...d, status: "proposed" })))] : null,
            userTodos.length ? [h("h3", null, tt("core.pages.yourTodos")), h("ul", { class: "todos" }, userTodos.map((t) => todoRow(ctx, t, { showKind: true, tickable: true })))] : null,
          ],
      addForm,
    ],
    { count: awaiting.length + userTodos.length, tone: empty ? "muted" : "warn", className: "waiting-panel" },
  );
}

function queueGroup(ctx, kind, items) {
  const many = items.length > 5;
  const shown = items.slice(0, 12);
  const body = [h("ul", { class: "todos" }, shown.map((t) => todoRow(ctx, t))), items.length > shown.length ? h("p", { class: "small more-link" }, link(route.todos(ctx.project, { kind }), tt("core.pages.allInTodos", { count: items.length }), icon("chevron"))) : link(route.todos(ctx.project, { kind }), tt("core.pages.openInTodos"), icon("chevron"))];
  const open = store.get(`fold.queue.${kind}`, !many);
  const details = h(
    "details",
    { class: "queue-group", open: open ? true : null },
    h("summary", null, h("b", { class: "n" }, String(items.length)), " ", kindPhrase(kind, items.length)),
    h("div", { class: "queue-body" }, body),
  );
  details.addEventListener("toggle", () => store.set(`fold.queue.${kind}`, details.hasAttribute("open")));
  return details;
}

function queuePanel(ctx, home, agentTodos) {
  const groups = new Map();
  for (const t of agentTodos) {
    if (!groups.has(t.kind)) groups.set(t.kind, []);
    groups.get(t.kind).push(t);
  }
  const ordered = [...groups.entries()].sort(([, a], [, b]) => Number(b.some((t) => t.severity !== "info")) - Number(a.some((t) => t.severity !== "info")) || a.length - b.length);
  return panel(
    tt("core.pages.agentQueue"),
    [
      ordered.length ? ordered.map(([kind, items]) => queueGroup(ctx, kind, items)) : h("p", { class: "muted ok-line" }, icon("check"), ` ${tt("core.pages.agentsNothingQueued")}`),
      home.doctor.flags.length ? section(tt("core.pages.environment"), flagList(home.doctor.flags), { count: home.doctor.flags.length, tone: "warn", open: false, foldKey: "home.flags" }) : null,
    ],
    { count: agentTodos.length, className: "queue-panel" },
  );
}

async function projectPage(ctx) {
  const { api, params } = ctx;
  const P = ctx.project;
  const wanted = params.get("status");
  const requests = [
    api(`${base(P)}/home`),
    api(`${base(P)}/plans`),
    api(`${base(P)}/decisions`),
    api(`${base(P)}/todos`),
  ];
  if (ctx.lanesReady) requests.push(ctx.lanesReady);
  const [home, plansBody, decisionsBody, todosBody] = await Promise.all(requests);
  const data = home.data;
  const allPlans = plansBody.data.plans;
  const plans = wanted ? allPlans.filter((p) => p.status === wanted) : allPlans;
  const decisions = decisionsBody.data.decisions;
  const todos = todosBody.data.todos;
  const userTodos = todos.filter((t) => t.owner === "user");
  const agentTodos = todos.filter((t) => t.owner !== "user");
  const waiting = waitingPanel(ctx, data, userTodos, todosBody.data.manual);
  const planPanel = plansPanel(ctx, plans, wanted);
  const methodology = methodologyPanel(ctx, data.methodology);
  const feed = feedPanel(ctx, decisions, data.decisions.total);
  const runs = runsPanel(ctx, data);
  const queue = queuePanel(ctx, data, agentTodos);
  const lanes = h("section", { class: "panel lanes-panel" },
    h("header", { class: "panel-head" }, h("h2", null, tt("core.pages.lanesTitle")), lanesLegend()),
    planLanes({ project: P, plans: allPlans, decisions, today: data.today }),
  );
  const grid = h("div", null);
  const left = h("div", { class: "col-left" });
  const center = h("div", { class: "col-mid" });
  const right = h("div", { class: "col-right" });
  const primary = h("div", { class: "overview-primary" });
  const secondary = h("div", { class: "overview-secondary" });

  function setHomeLayout(layout) {
    const previous = grid.getAttribute("data-home-layout");
    if (previous === layout) return;
    grid.setAttribute("data-home-layout", layout);
    if (previous && previous !== "default" && layout !== "default") return;
    // Reparent the existing panels so previewing a layout keeps live inputs and folds.
    if (layout === "default") {
      grid.setAttribute("class", "overview-grid");
      left.append(waiting, queue);
      center.append(...[planPanel, methodology, runs].filter(Boolean));
      right.append(feed);
      grid.replaceChildren(left, lanes, center, right);
    } else {
      grid.setAttribute("class", "overview-sections");
      primary.append(...[waiting, planPanel, methodology, feed].filter(Boolean));
      secondary.append(runs, queue);
      grid.replaceChildren(primary, lanes, secondary);
    }
  }

  setHomeLayout(ctx.state.homeLayout || "default");
  const node = h(
    "div",
    { class: "page overview" },
    h(
      "div",
      { class: "overview-head" },
      h("h1", null, projectName(ctx)),
      h("p", { class: "health-line" }, h("a", { href: route.health(P) }, healthSentence(data)), "."),
      h("div", { class: "meta-line" }, pair(tt("core.pages.plans"), String(data.plans.total)), pair(tt("core.pages.decisions"), String(data.decisions.total)), pair(tt("core.lists.todosTitle"), String(data.todos.total))),
      h("div", { class: "actions", "data-slot": "page-actions" }, storageControl(ctx)),
    ),
    grid,
  );
  return { node, title: projectName(ctx), setHomeLayout };
}

// ---- PLAN ------------------------------------------------------------------------------------------

const STEPS = ["draft", "approved", "running", "read-out", "confirmed", "closed"];

// The lifecycle as a rail: each reached stage names the decision that moved the plan and its date.
function lifecycleRail(ctx, shown, bundle) {
  const P = ctx.project;
  const info = shown.plan;
  const gates = shown.gates;
  const status = info.status === "awaiting-approval" ? "draft" : info.status;
  if (!gates.known || !STEPS.includes(status)) return null;
  const at = STEPS.indexOf(status);
  const byId = new Map(bundle.decisions.map((d) => [d.id, d]));
  const rulesDecision = bundle.decisions.find((d) => d.role === "rules");
  const resultDecision = bundle.results.map((r) => r.confirmedDecision).find(Boolean);
  const moved = {
    approved: info.approvedDecision,
    running: rulesDecision && rulesDecision.id,
    confirmed: resultDecision,
    closed: info.closedDecision,
  };
  return h(
    "ol",
    { class: "lifecycle", "aria-label": tt("core.pages.lifecycleAria") },
    STEPS.map((step, i) => {
      const decision = moved[step] && byId.get(moved[step]);
      const reached = i <= at;
      const label = step === "draft" && info.status === "awaiting-approval" ? tt("core.pages.awaitingApproval") : (has(`core.pages.step.${step}`) ? tt(`core.pages.step.${step}`) : step);
      return h(
        "li",
        { "data-state": i < at ? "done" : i === at ? "current" : "todo", "aria-current": i === at ? "step" : null },
        h("span", { class: "dot" }),
        h("span", { class: "stage" }, label),
        reached && decision ? h("span", { class: "stage-meta" }, link(decisionHref(P, decision), `#${decision.number}`), " ", h("span", { class: "date" }, dayLabel(decision.date))) : null,
        reached && !decision && step === "draft" && shown.frontmatter.created ? h("span", { class: "stage-meta" }, h("span", { class: "date" }, dayLabel(String(shown.frontmatter.created)))) : null,
        reached && !decision && moved[step] ? h("span", { class: "stage-meta" }, link(route.decision(P, moved[step]), moved[step].replace(/^[A-Z0-9]+-DEC-0*/, "#"))) : null,
      );
    }),
  );
}

function nextStep(ctx, gates, failCount, showIssues) {
  const forward = gates.next.filter((n) => !["superseded", "withdrawn"].includes(n.to));
  const side = gates.next.filter((n) => ["superseded", "withdrawn"].includes(n.to));
  const row = (n) => {
    const tone = n.ok ? (failCount ? "warn" : "ok") : "warn";
    return h(
      "div",
      { class: "gate", "data-tone": tone },
      h("div", { class: "gate-head" }, led(tone), h("strong", null, tt("core.pages.toState", { state: has(`core.pages.step.${n.to}`) ? tt(`core.pages.step.${n.to}`) : n.to })), statusWord(tone, n.ok ? (failCount ? tt("core.pages.readyBut", { checks: tt("core.pages.healthFailing", { count: failCount }) }) : tt("core.pages.ready")) : tt("core.pages.blockedBy", { count: n.unmet.length }))),
      n.unmet.length ? h("ul", null, n.unmet.map((u) => h("li", null, h("code", null, u.code), " ", formatUiText(u, "message")))) : null,
    );
  };
  return h(
    "div",
    { class: "next-step" },
    h("h2", null, tt("core.pages.nextStep")),
    gates.currentUnmet.length
      ? h("div", { class: "notice bad" }, icon("alert"), h("div", null, h("strong", null, tt("core.pages.pastGate")), h("ul", null, gates.currentUnmet.map((u) => h("li", null, h("code", null, u.code), " ", formatUiText(u, "message"))))))
      : null,
    failCount
      ? h("div", { class: "notice warn" }, icon("alert"), h("div", null, tt("core.pages.failingFix", { checks: tt("core.pages.healthFailing", { count: failCount }) }), h("button", { type: "button", class: "btn small ghost", onclick: showIssues }, tt("core.pages.showInIssues"))))
      : null,
    forward.length ? forward.map(row) : h("p", { class: "muted small" }, tt("core.pages.noForwardStep")),
    side.length ? h("details", { class: "subtle" }, h("summary", null, tt("core.pages.otherTransitions")), side.map(row)) : null,
  );
}

function figureThumb(P, name) {
  if (!name) return h("span", { class: "thumb empty", "aria-hidden": "true" }, icon("image"));
  return h("img", { class: "thumb", src: `/api/research/projects/${enc(P)}/image/${enc(name)}`, alt: "", loading: "lazy" });
}

function relatedList(ctx, rows) {
  if (!rows.length) return emptyState(tt("core.pages.noRelatedNote"));
  const groups = new Map();
  for (const r of rows) {
    const key = r.type || "note";
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(r);
  }
  return [...groups.entries()].map(([type, list]) =>
    h(
      "div",
      { class: "related-group" },
      h("h4", null, type, " ", h("span", { class: "count" }, String(list.length))),
      h("ul", { class: "related" }, list.map((r) => h("li", null, link(route.note(ctx.project, r.stem), r.title || r.stem), r.status ? h("span", { class: "muted small" }, ` ${r.status}`) : null, h("div", { class: "muted small" }, r.oneLine)))),
    ),
  );
}

// Tab definitions: [key, label, count, tone, render]
function railTabs(ctx, shown, b) {
  const P = ctx.project;
  const display = shown.display;
  const names = labels(display);
  const issues = b.openItems.length + b.deviations.length + b.findings.items.length;
  const evidence = b.evidence.map((e) =>
    h(
      "li",
      { class: e.earlierCycle ? "ev-row earlier-cycle" : "ev-row" },
      figureThumb(P, e.figures[0]),
      h("div", { class: "ev-main" }, link(route.ev(P, evRef(e)), e.id ? h("code", null, e.id) : null, e.id ? " " : null, e.stem), h("div", { class: "d-meta" }, statusChip("ev", e.status), e.labelState !== "na" ? statusChip("label", e.labelState, names) : null, e.figures.length ? h("span", { class: "muted" }, tt("core.pages.figuresCount", { count: e.figures.length })) : null, e.appendix ? link(route.note(P, evRef(e.appendix)), tt("core.pages.appendix")) : null, cycleTag(e))),
    ),
  );
  return [
    ["decisions", tt("core.pages.decisions"), b.decisions.length, null, () => (b.decisions.length ? h("ul", { class: "drows" }, b.decisions.slice().reverse().map((d) => decisionRow(ctx, d, { plans: false, role: true }))) : emptyState(tt("core.pages.noDecisionYet")))],
    ["evidence", tt("core.pages.tabEvidence"), b.evidence.length, null, () => (evidence.length ? h("ul", { class: "ev-rows" }, evidence) : emptyState(tt("core.pages.noEvidencePage")))],
    [
      "results",
      tt("core.pages.tabResults"),
      b.results.length,
      null,
      () =>
        b.results.length
          ? h("ul", { class: "plain-rows" }, b.results.map((r) => h("li", { class: r.earlierCycle ? "earlier-cycle" : "" }, h("div", null, link(route.note(P, r.stem), r.id || r.stem)), h("div", { class: "d-meta" }, cycleTag(r), statusChip("res", r.status), r.confirmedDecision ? pair(tt("core.pages.confirmedByPair"), link(route.decision(P, r.confirmedDecision), r.confirmedDecision.replace(/^[A-Z0-9]+-DEC-0*/, "#"))) : null, r.deviationImpact ? pair(tt("core.pages.deviationImpactPair"), r.deviationImpact) : null))))
          : emptyState(tt("core.pages.noResultCard")),
    ],
    [
      "exec",
      tt("core.pages.tabExec"),
      b.execPlans.length,
      null,
      () =>
        b.execPlans.length
          ? h(
              "details",
              { class: "exec-fold" },
              h("summary", null, tt("core.pages.showExecDoubleCheck", { count: b.execPlans.length })),
              h("ul", { class: "plain-rows" }, b.execPlans.map((e) => h("li", { class: e.earlierCycle ? "earlier-cycle" : "" }, h("div", null, link(route.note(P, e.stem), e.id || e.stem)), e.stage ? h("div", { class: "muted small" }, e.stage) : null, h("div", { class: "d-meta" }, cycleTag(e), statusChip("exec", e.status), approvedTag(e), e.frozenOn ? h("span", { class: "date" }, tt("core.pages.frozenOn", { date: e.frozenOn })) : e.frozen ? h("span", { class: "muted" }, tt("core.pages.frozen")) : null, e.rulesShaMatches === false ? statusWord("bad", tt("core.pages.rulesChanged")) : null, e.rulesDecision ? link(route.decision(P, e.rulesDecision), e.rulesDecision.replace(/^[A-Z0-9]+-DEC-0*/, "#")) : null)))),
            )
          : emptyState(tt("core.pages.noExecPlan")),
    ],
    [
      "runs",
      tt("core.pages.tabRuns"),
      b.runs.length + b.analysisDocs.length,
      null,
      () => [
        b.runs.length ? h("ul", { class: "plain-rows" }, b.runs.map((r) => h("li", null, h("div", null, runRef(ctx, r.id), " ", r.topic), h("div", { class: "d-meta" }, statusChip("run", r.status), pair(tt("core.pages.citedByPair"), String(r.citedBy.length))), h("div", { class: "muted small clamp" }, r.result)))) : emptyState(tt("core.pages.noRunCited")),
        b.analysisDocs.length ? [h("h3", null, tt("core.pages.analysisDocs")), h("ul", { class: "plain-rows" }, b.analysisDocs.map((d) => h("li", null, h("strong", null, d.title), h("div", { class: "muted small" }, d.oneLine), h("div", { class: "small" }, d.linkedRuns.map((r) => [runRef(ctx, r), " "])))))] : null,
      ],
    ],
    ["related", tt("core.pages.tabRelated"), b.related.length, null, () => relatedList(ctx, b.related)],
    [
      "issues",
      tt("core.pages.tabIssues"),
      issues,
      issues ? "warn" : null,
      () => [
        b.openItems.length ? [h("h3", null, tt("core.pages.openItems")), h("ul", { class: "todos" }, b.openItems.map((t) => todoRow(ctx, { ...t, plan: null, source: t.kind === "manual" ? "manual" : "derived" }, { showKind: true })))] : null,
        b.deviations.length ? [h("h3", null, tt("core.pages.deviations")), h("ul", { class: "plain-rows" }, b.deviations.map((d) => h("li", null, h("div", null, h("b", null, d.id), " ", h("span", { class: "date" }, d.date), " ", statusChip("deviation", d.status)), h("div", { class: "muted small" }, d.found ? tt("core.pages.foundOn", { date: d.found }) : "", d.summary))))] : null,
        b.findings.items.length ? [h("h3", null, tt("core.pages.checksTitle")), h("ul", { class: "findings" }, b.findings.items.map((f) => h("li", null, statusChip("level", f.level), " ", h("code", null, f.code), " ", formatUiText(f, "message"))))] : null,
        !issues ? h("p", { class: "muted ok-line" }, icon("check"), ` ${tt("core.pages.nothingOpen")}`) : null,
      ],
    ],
  ];
}

// The plan's open items that are the user's to do; same rows (and ticks) as the Issues tab.
function waitingOnYou(ctx, b) {
  const mine = b.openItems.filter((t) => t.owner === "user");
  if (!mine.length) return null;
  return panel(
    tt("core.pages.waitingOnYou"),
    h("ul", { class: "todos" }, mine.map((t) => todoRow(ctx, { ...t, plan: null, source: t.kind === "manual" ? "manual" : "derived" }, { showKind: true, tickable: true }))),
    { count: mine.length, tone: "warn", className: "rail-waiting" },
  );
}

function contextRail(ctx, shown, b, keyState) {
  const tabs = railTabs(ctx, shown, b);
  const saved = store.get("planTab", "decisions");
  keyState.index = Math.max(0, tabs.findIndex(([key]) => key === saved));
  const bodyBox = h("div", { class: "rail-body", role: "tabpanel" });
  const strip = h("div", { class: "tab-strip", role: "tablist", "aria-label": tt("core.pages.planContextAria") });
  const buttons = tabs.map(([key, label, count, tone], i) =>
    h(
      "button",
      { type: "button", class: "tab", role: "tab", id: `tab-${key}`, onclick: () => activate(i) },
      label,
      " ",
      h("span", { class: "count", "data-tone": tone || "muted" }, String(count)),
    ),
  );
  buttons.forEach((b) => strip.append(b));
  function activate(i) {
    keyState.index = i;
    store.set("planTab", tabs[i][0]);
    buttons.forEach((b, j) => {
      b.setAttribute("aria-selected", j === i ? "true" : "false");
      b.setAttribute("tabindex", j === i ? "0" : "-1");
    });
    bodyBox.setAttribute("aria-labelledby", `tab-${tabs[i][0]}`);
    append(clear(bodyBox), [tabs[i][4]()]);
  }
  keyState.step = (delta) => activate((keyState.index + delta + tabs.length) % tabs.length);
  activate(keyState.index);
  const failCount = b.findings.items.filter((f) => f.level === "FAIL").length;
  const warnCount = b.findings.items.filter((f) => f.level === "WARN").length;
  const mine = b.openItems.filter((t) => t.owner === "user");
  const issuesCount = b.openItems.length + b.deviations.length;
  const forward = shown.gates.next.find((n) => !["superseded", "withdrawn"].includes(n.to));
  const rail = h("aside", { class: "rail", "aria-label": tt("core.pages.planStatusAria") });
  // A light leads to what it sums up, and keyboard focus goes with it.
  const scrollTo = (selector) => () => jumpTo(rail.querySelector(selector), "nearest");
  const showIssues = () => {
    activate(issuesAt);
    jumpTo(buttons[issuesAt], "nearest");
  };
  const liveLabel = (key) => {
    const span = h("span", null);
    bind(span, "text", (api) => api.t(key));
    return span;
  };
  const issuesAt = tabs.findIndex(([key]) => key === "issues");
  const lights = annunciator([
    { key: "waiting", label: liveLabel("core.pages.lights.waiting"), count: mine.length, tone: mine.length ? "warn" : "off", onSelect: mine.length ? scrollTo(".rail-waiting") : null },
    {
      key: "gate",
      label: liveLabel("core.pages.lights.gate"),
      count: shown.gates.currentUnmet.length ? shown.gates.currentUnmet.length : forward && !forward.ok ? forward.unmet.length : 0,
      // As the gate row: a met gate with failing checks is "ready, but" (warn).
      tone: shown.gates.currentUnmet.length ? "bad" : !forward ? "off" : forward.ok ? (failCount ? "warn" : "ok") : "warn",
      onSelect: scrollTo(".next-step"),
    },
    // Every failing and warning check (the Issues tab lists them all); the worst sets the tone.
    { key: "checks", label: liveLabel("core.pages.lights.checks"), count: failCount + warnCount, tone: failCount ? "bad" : warnCount ? "warn" : "off", onSelect: issuesAt >= 0 ? showIssues : null },
    { key: "issues", label: liveLabel("core.pages.lights.issues"), count: issuesCount, tone: issuesCount ? "info" : "off", onSelect: issuesAt >= 0 ? showIssues : null },
  ], { className: "plan-lights" });
  lights.setAttribute("aria-label", tt("core.pages.lights.aria"));
  bind(lights, "aria-label", (api) => api.t("core.pages.lights.aria"));
  // `append` writes null as the text "null": leave out a block that has nothing to show.
  rail.append(...[lights, waitingOnYou(ctx, b), nextStep(ctx, shown.gates, failCount, () => activate(issuesAt)), strip, bodyBox].filter(Boolean));
  return rail;
}

function outlineOf(prosebox, project, plan) {
  const items = [];
  if (!prosebox.querySelectorAll) return items;
  for (const el of prosebox.querySelectorAll("h2, h3")) {
    if (!el.id) continue;
    items.push({ id: el.id, text: el.textContent, level: el.tagName === "H3" ? 3 : 2, el });
  }
  return items;
}

function outlineLinks(items, here) {
  return h(
    "ul",
    { class: "outline" },
    items.map((o) =>
      h("li", { "data-level": o.level }, h("a", { href: here, "data-target": o.id, onclick: (e) => { e.preventDefault(); o.el.scrollIntoView(); } }, o.text)),
    ),
  );
}

function executionChecklist(P, workflow) {
  if (!workflow) return null;
  const stages = Object.entries(workflow.checklist);
  return section(tt("core.pages.executionChecklist"), [
    stages.length ? h("ul", { class: "related" }, stages.map(([id, step]) =>
      h("li", null, link(`#/p/${enc(P)}/record/${enc(id)}`, id), " ",
        statusChip("exec", step.status), ` · ${step.deliverables.join(", ")}`,
        step.after.length ? h("span", { class: "muted" }, tt("core.pages.afterDeps", { deps: step.after.join(", ") })) : null),
    )) : h("p", { class: "muted" }, tt("core.pages.waitingFreezeChecklist")),
    Object.entries(workflow.conditions).map(([id, decision]) =>
      h("p", null, h("strong", null, id), ` · ${decision.reason}`)),
    Object.entries(workflow.running).map(([id, action]) =>
      h("p", null, h("code", null, id), action === "stop" ? tt("core.pages.stopOldRun") : tt("core.pages.finishOldVersion"))),
    workflow.blockers.length ? h("ul", { class: "gate-list" }, workflow.blockers.map((gate) => h("li", null, gate.message))) : null,
    section(tt("core.pages.approvedDeliverables"), deliverablesList(workflow.deliverables), { open: false }),
  ]);
}

// ---- annotatable Overview leaves (PlanDocPage/EvidenceDocPage/ResultDocPage/AnalysisDocPage) ----
// Thin subclasses of the shared AnnotatableDocPage: each leaf fetches its
// existing route with ?annotations=1[&version=N], writes creates and
// record-version to /projects/{p}/documents/{kind}/{ident}/… (follow-ups
// stay on the discussions routes), and diffs through the documents diff
// route. The shared base owns the single prose mount, outline/scroll-spy,
// the version selector (incl. the unrecorded-current entry and the
// Record-this-version button) and the annotator attach.
function annotationParams(ctx) {
  const params = { annotations: "1" };
  const v = ctx.params?.get?.("v");
  if (v) params.version = v;
  return params;
}

// Wrap the shared reader in the review-reader shell (image viewer dock +
// shortcut). reviewReader moves the reader into the wrapper, so capture
// the reader's slot first and insert the wrapper there.
function wrapInReviewReader(reader, shortcut) {
  const parent = reader.parentNode;
  const next = reader.nextSibling;
  const wrapped = reviewReader(reader, shortcut);
  if (parent) parent.insertBefore(wrapped, next);
  return wrapped;
}

class OverviewDocPage extends withEditing(AnnotatableDocPage) {
  static docKind = "";
  kindOf() { return this.constructor.docKind; }
  identOf() { return this.ctx.arg; }
  writeBase() { return `/projects/${enc(this.ctx.project)}/documents/${enc(this.kindOf())}/${enc(this.identOf())}`; }
  // ---- editing the body (the user's `edit` switch; the server re-checks every lock) ----
  canEdit(env) { return this.capabilitiesOf(env).edit === true; }
  editFields() { return [{ name: "body", labelKey: "core.doc.editBody", kind: "textarea", rows: 28 }]; }
  // The form starts from the stored text, which the page payload does not carry.
  async loadEditSource() {
    const res = await this.ctx.api(`${this.writeBase()}/body`, {}, { cacheMode: "bypass" });
    return res?.data ?? res;
  }
  savePayload(source, fields) { return { expectedSha256: source.sha256, body: fields.body }; }
  async save(payload) { return this.makeWrite()("body", payload, "PUT"); }
  // The response is not a page payload: leave the form, then fetch the page again.
  finishSave() { return this._leaveEdit(this.env, { reload: true }); }
  errorText(error) { return error?.remediation ? `${error.message} ${error.remediation}` : String(error?.message || error); }
  editLabelKey() { return "core.doc.edit"; }
  // The Edit button rides in the version toolbar, next to "Record this version"; when the
  // document cannot be edited the toolbar says why (a switch, a status, an old version).
  toolbarExtra(env) {
    const record = super.toolbarExtra(env);
    const caps = this.capabilitiesOf(env);
    let edit = null;
    if (this.canEdit(env)) {
      edit = h("button", { type: "button", class: "btn small doc-edit", onclick: () => this.beginEdit() }, tt(this.editLabelKey(env)));
      bind(edit, "text", (api) => api.t(this.editLabelKey(env)));
    } else if (caps.edit === false) {
      // An approved plan whose switch is off could be edited (as a revision) but for the switch.
      const lock = caps.revise === false ? null : caps.editLock;
      const key = `core.doc.editOff.${lock || "switch"}`;
      // A switch can be changed, so the notice links to where; a lock cannot.
      const attrs = lock ? { class: "doc-edit-off small muted" }
        : { class: "doc-edit-off small muted", href: `#/settings/project/documents?project=${enc(this.ctx.project)}` };
      edit = h(lock ? "span" : "a", attrs, tt(key));
      bind(edit, "text", (api) => api.t(key));
    }
    if (!edit) return record;
    return h("span", { class: "doc-edit-slot" }, record, edit);
  }
  createPath() { return "annotations"; }
  createBodyExtra() { return { kind: "comment" }; }
  // Annotations here are published at once (no draft batches), so there is no
  // separate "Ask now" route (the discussions asks route refuses Overview
  // docs): the composer sends the intent with the annotation itself.
  askPath() { return null; }
  annotatorAdapter(env) { return { ...super.annotatorAdapter(env), sendsIntent: true }; }
  hrefBase(env) { return "#"; } // eslint-disable-line no-unused-vars
  hrefForVersion(seq, env) {
    const baseHref = this.hrefBase(env);
    return seq === "current" ? baseHref : `${baseHref}?v=${enc(seq)}`;
  }
  diffAdapter(env) {
    const ann = this.annotationOf(env);
    const kind = this.kindOf(), ident = this.identOf();
    return {
      cacheKey: `${kind}/${ident}`,
      offerCurrent: this.currentRecordedOf(env) === false,
      currentSha: ann.sha256 || env?.sha256 || "",
      hrefForVersion: (seq) => (seq === "current" ? this.hrefForVersion("current", env) : this.hrefForVersion(Number(seq), env)),
      fetchDiff: async (from, to) => {
        const params = { from, to };
        if (to === "current") params.sha = ann.sha256 || env?.sha256 || "";
        return (await this.ctx.api(`/projects/${enc(this.ctx.project)}/documents/${enc(kind)}/${enc(ident)}/diff`, params)).data;
      },
    };
  }
  annotatorHrefFor(ref, env) { return topicDocHref(this, ref, env); }
  // Fetch the leaf route once (annotations=1); a seed env from the notePage
  // type probe is consumed by the first non-bypass load only, so reloads
  // after writes always refetch.
  async fetchVia(path, cacheMode) {
    if (this.opts.seedEnv && !this._seedUsed && cacheMode !== "bypass") {
      this._seedUsed = true;
      return this.opts.seedEnv;
    }
    const res = await this.ctx.api(path, annotationParams(this.ctx), { cacheMode });
    return res?.data ?? res;
  }
}

// The approved versions of a plan, newest first; each names what it changed on request.
function planVersions(ctx, plan, versions) {
  if (!versions || versions.length < 2) return null;
  const P = ctx.project;
  const row = (item, i) => {
    const slot = h("div", { class: "version-diff" });
    const compare = async () => {
      if (slot.childNodes.length) { slot.replaceChildren(); return; }
      try {
        const res = await ctx.api(`${base(P)}/plans/${enc(plan)}/versions`, { from: String(versions[i - 1].version), to: String(item.version) });
        slot.replaceChildren(diffPre((res?.data ?? res).diff.text, tt("core.revise.compare")));
      } catch (error) {
        toast(String(error?.message || error));
      }
    };
    return h("li", { "data-version": String(item.version) },
      link(`#/p/${enc(P)}/revision/${enc(item.revision)}`, tt("core.revise.version", { version: item.version })),
      item.current ? h("strong", null, " ", tt("core.revise.current")) : null,
      " · ", h("span", { class: "date" }, String(item.confirmedOn || item.at || "").slice(0, 10)),
      item.decision ? [" · ", link(route.decision(P, item.decision), item.decision)] : null,
      item.author ? [" · ", tt("core.revise.proposedBy", { author: authorName(item.author) })] : null,
      item.kind && item.reason ? [" ", item.reason] : null,
      i ? [" ", h("button", { type: "button", class: "btn small version-compare", onclick: compare }, tt("core.revise.compare"))] : null,
      slot,
    );
  };
  return section(tt("core.revise.versions"), h("ul", { class: "related plan-versions" }, versions.map(row).reverse()), { count: versions.length, open: false, id: "plan-versions" });
}

export class PlanDocPage extends OverviewDocPage {
  static docKind = "plan";
  constructor(ctx, opts = {}) {
    super(ctx, opts);
    this.keyState = { index: 0, step: () => {} };
    this.bundle = null;
    this.bundleWarnings = [];
  }
  hrefBase(env) { return route.plan(this.ctx.project, env?.plan?.id || this.ctx.arg); }
  titleOf(env) { return env?.plan?.id || this.ctx.arg; }
  pageClass() { return "plan-page"; }
  proseClass() { return "plan-prose"; }
  hereHref(env) { return this.hrefBase(env); }
  // The fetched bundle is staged against this load's generation and only
  // committed to this.bundle at swap time (see extraPanels): a superseded
  // load finishing late must not overwrite the fresh page's bundle.
  _bundleOf() {
    const s = this._fetchStage;
    return s && s.gen === this.generation ? s.bundle : this.bundle;
  }
  _bundleWarningsOf() {
    const s = this._fetchStage;
    return s && s.gen === this.generation ? s.warnings : this.bundleWarnings;
  }
  async fetch(cacheMode) {
    const P = this.ctx.project, plan = this.ctx.arg;
    const gen = this.generation;
    const shownPromise = this.fetchVia(`${base(P)}/plans/${enc(plan)}`, cacheMode);
    const bundlePromise = this.ctx.api(`${base(P)}/plans/${enc(plan)}/bundle`, {}, { cacheMode });
    const [shown, bundle] = await withLanes(this.ctx, Promise.all([shownPromise, bundlePromise]));
    if (gen === this.generation) {
      this._fetchStage = { gen, bundle: bundle.data, warnings: bundle.warnings || [] };
    }
    return shown;
  }
  // ---- an approved plan is edited as a revision: a proposal the user approves here ----
  revises(env) { return this.capabilitiesOf(env).revise === true && (env.submissions || []).every((item) => item.revise); }
  canEdit(env) { return super.canEdit(env) || this.revises(env); }
  editLabelKey(env) { return this.revises(env) ? "core.revise.edit" : super.editLabelKey(env); }
  editFields(env) {
    if (!this.revises(env)) return super.editFields(env);
    return [
      ...super.editFields(env),
      { name: "reason", labelKey: "core.revise.reason", kind: "input" },
      { name: "unaffected", labelKey: "core.revise.unaffected", kind: "input" },
    ];
  }
  // A pending revision is edited further; one that no longer fits the plan is not a start.
  async loadEditSource(env) {
    const source = await super.loadEditSource(env);
    const pending = this.revises(env) ? env.submissions?.[0] : null;
    if (!pending) return source;
    const facts = pending.revise;
    const text = facts.stale.length ? {} : { body: facts.body };
    // The claim was made for the pending text: it goes with it, and only while it stands.
    const claim = facts.stale.length ? "" : facts.unaffected || "";
    return { ...source, ...text, reason: facts.reason, unaffected: claim, decision: pending.decision };
  }
  async _renderEdit(env, token) {
    await super._renderEdit(env, token);
    const { body, unaffected } = this._fields;
    if (!body || !unaffected) return;
    const claim = unaffected.value;
    body.addEventListener("input", () => {
      if (claim && unaffected.value === claim && body.value !== this._baseline.body) unaffected.value = "";
    });
  }
  savePayload(source, fields) {
    if (!("reason" in fields)) return super.savePayload(source, fields);
    const payload = { ...super.savePayload(source, fields), reason: fields.reason };
    if (fields.unaffected.trim()) payload.unaffected = fields.unaffected;
    if (source.decision) payload.decision = source.decision;
    return payload;
  }
  async save(payload) {
    if (!("reason" in payload)) return super.save(payload);
    const saved = await makeWrite(this.ctx, `${base(this.ctx.project)}/plans/${enc(this.identOf())}`)("revise", payload);
    this.notify(tt("core.revise.proposed"));
    return saved;
  }
  // Nothing to decide or to compare above the form: that would leave the draft.
  editHeader(env) { return this.header(env)[0]; }
  header(env) {
    const P = this.ctx.project;
    const info = env.plan;
    const warnings = (this._bundleWarningsOf() || []).map((w) => h("div", { class: "notice warn" }, icon("alert"), h("div", null, h("code", null, w.code), " ", w.message)));
    const bundle = this._bundleOf();
    return [
      h(
        "div",
        { class: "plan-head" },
        h("nav", { class: "crumbs", "aria-label": tt("core.pages.breadcrumbAria") }, link(route.home(), tt("core.pages.research")), h("span", { class: "sep", "aria-hidden": "true" }, "/"), link(route.plans(P), projectName(this.ctx))),
        h("h1", { class: "plan-h1", "data-lane": laneAttr(info.id) }, h("span", { class: "tick", "aria-hidden": "true" }), h("span", { class: "pid" }, info.id), " ", h("span", { class: "ptitle" }, plainTitle(info))),
        h(
          "div",
          { class: "meta-line" },
          h("span", { class: "pair" }, statusChip("plan", info.status)),
          info.owner ? pair(tt("core.pages.ownerPair"), info.owner) : null,
          info.reopenedOn ? h("span", { class: "pair reopened" }, tt("core.pages.reopenedOn", { date: info.reopenedOn })) : null,
          h("span", { class: "muted", title: shownPath(info) }, tt("core.common.checksum", { sha: short(info.sha256) })),
          info.legacy ? h("span", { class: "muted" }, tt("core.pages.legacyPage")) : null,
        ),
        annotationSourceLinks(P, env.annotation?.annotationSources),
        bundle ? lifecycleRail(this.ctx, env, bundle) : null,
        h("div", { class: "actions", "data-slot": "page-actions" }, planCloseAction(this.ctx, info)),
      ),
      warnings,
      env.approvedRevision ? h("p", { class: "muted" },
        link(`#/p/${enc(P)}/revision/${enc(env.approvedRevision)}`,
          env.revisionOrigin === "imported-baseline" ? tt("core.pages.importedBaseline") : tt("core.pages.approvedRevision")),
        env.sourceChanged ? tt("core.pages.obsidianChanges") : null,
      ) : null,
      (env.submissions || []).map((item) => item.revise ? section(
        tt("core.revise.pending"),
        h("div", { class: "pending-revision" }, link(route.decision(P, item.decision), item.decision),
          revisionSummary(item.revise), decisionActions(this.ctx, item.decisionRow)),
        { id: "pending-revision" },
      ) : section(
        tt("core.pages.submittedRevision", { rev: short(item.revision) }),
        h("div", null, link(route.decision(P, item.decision), item.decision), prose(item.html)),
        { open: false },
      )),
      planVersions(this.ctx, info.id, env.versions),
      executionChecklist(P, info.workflow),
    ].flat(); // the reader takes nodes, not lists of nodes
  }
  extraPanels(env, { reader, main }) {
    const bundle = this._bundleOf();
    if (!bundle) return attachmentsSection(env.attachments);
    // Build into locals: contextRail rewires keyState.step onto its own
    // rail, and a superseded render must never point the live page's
    // keyboard tab switching at a detached rail. The staged fields commit
    // onto keyState/bundle only through the swap-commit path, and only
    // when this render is still current.
    const keyState = { index: this.keyState?.index || 0, step: () => {} };
    const rail = contextRail(this.ctx, env, bundle, keyState);
    this._stagedKeyState = keyState;
    this._stagedBundle = bundle;
    this._stagedBundleWarnings = this._bundleWarningsOf();
    const files = attachmentsSection(env.attachments);
    if (files) main.append(files);
    reader.append(rail);
    return null;
  }
}

async function planPage(ctx) {
  const page = new PlanDocPage(ctx, { onToast: (m, o) => toast(m, o) });
  const { node, title } = await page.start();
  return { node, title, keys: { "[": () => (page.keyState.step(-1), true), "]": () => (page.keyState.step(1), true) }, page, dispose: () => page.destroy() };
}

export class EvidenceDocPage extends OverviewDocPage {
  static docKind = "evidence";
  hrefBase(env) { return route.ev(this.ctx.project, evRef(env?.ev) || this.ctx.arg); }
  htmlOf(env) { return env?.ev?.html || ""; }
  titleOf(env) { return env?.ev?.stem || this.ctx.arg; }
  pageClass() { return "full-detail ev-page"; }
  hereHref(env) { return this.hrefBase(env); }
  async fetch(cacheMode) {
    return this.fetchVia(`${base(this.ctx.project)}/ev/${enc(this.ctx.arg)}`, cacheMode);
  }
  partsOf(env) {
    if (!this._evParts || this._evPartsEnv !== env) {
      this._evParts = evDetailParts(this.ctx, env);
      this._evPartsEnv = env;
    }
    return this._evParts;
  }
  header(env) {
    const P = this.ctx.project;
    return [
      h("nav", { class: "crumbs", "aria-label": tt("core.pages.breadcrumbAria") }, link(route.home(), tt("core.pages.research")), h("span", { class: "sep", "aria-hidden": "true" }, "/"), link(route.project(P), projectName(this.ctx)), h("span", { class: "sep", "aria-hidden": "true" }, "/"), link(route.evList(P, { sel: evRef(env.ev) }), tt("core.pages.tabEvidence"))),
      this.partsOf(env).head,
    ];
  }
  extraPanels(env, { reader, main }) {
    const { sections, labelSection } = this.partsOf(env);
    for (const s of sections) if (s) main.append(s);
    wrapInReviewReader(reader, { target: labelSection, label: tt("core.detail.goToLabels") });
    return null;
  }
}

const laneAttr = (id) => String(laneOf(id));

// Highlight the section being read in the side outline.
function wireOutline(node, items) {
  if (typeof IntersectionObserver !== "function" || !items.length || !node.querySelectorAll) return;
  const links = new Map();
  for (const a of node.querySelectorAll(".outline-side a")) links.set(a.getAttribute("data-target"), a);
  const visible = new Set();
  const observer = new IntersectionObserver(
    (entries) => {
      for (const entry of entries) (entry.isIntersecting ? visible.add(entry.target.id) : visible.delete(entry.target.id));
      const first = items.find((o) => visible.has(o.id));
      if (!first) return;
      for (const [id, a] of links) (id === first.id ? a.setAttribute("aria-current", "location") : a.removeAttribute("aria-current"));
    },
    { rootMargin: "-72px 0px -65% 0px" },
  );
  for (const o of items) observer.observe(o.el);
}

// ---- DECISION / EVIDENCE (full pages share the preview renderers) --------------------------------------

// A methodology ruling an adopted project archived is shown as its archive record
// (`#/p/<p>/m/<id>`, spec 6.1): the address is replaced and that page shown.
async function decisionPage(ctx) {
  const P = ctx.project;
  const body = await withLanes(ctx, ctx.api(`${base(P)}/decisions/${enc(ctx.arg)}`));
  const d = body.data.decision;
  const archived = d.domain === "methodology" && d.methodology && d.methodology.archive;
  if (archived) {
    const moved = route.methodologyRecord(P, archived);
    if (window.history && window.history.replaceState) window.history.replaceState(null, "", moved);
    return methodologyRecordPage({ ...ctx, arg: archived });
  }
  const engineering = d.scope === "engineering";
  const listRoute = engineering ? route.engineeringDecisions : route.decisions;
  const node = h("div", { class: "page full-detail" }, h("nav", { class: "crumbs", "aria-label": tt("core.pages.breadcrumbAria") }, link(route.home(), tt("core.pages.research")), h("span", { class: "sep", "aria-hidden": "true" }, "/"), link(route.project(P), projectName(ctx)), h("span", { class: "sep", "aria-hidden": "true" }, "/"), link(listRoute(P, { sel: d.id }), engineering ? tt("core.pages.engDecisions") : tt("core.pages.decisions"))), decisionDetail(ctx, body.data));
  const keys = { a: () => openDecisionAction("approve", d.id), r: () => openDecisionAction("reject", d.id) };
  return { node, title: `#${d.number} ${d.title || d.id}`, keys };
}

async function evPage(ctx) {
  const page = new EvidenceDocPage(ctx, { onToast: (m, o) => toast(m, o) });
  const { node, title } = await page.start();
  return { node, title, page, dispose: () => page.destroy() };
}

// ---- NOTE ------------------------------------------------------------------------------------------------

// Who reviewed a result and when (the remarks themselves are the "Review remarks" section of the note).
function resReviewRecord(fm) {
  const rows = [
    [tt("core.pages.reviewSubmitted"), fm.submitted_on],
    [tt("core.pages.reviewReturned"), fm.returned_on],
    [tt("core.pages.reviewedBy"), fm.reviewed_by],
    [tt("core.pages.reviewedOn"), fm.reviewed_on],
    [tt("core.pages.deviationImpactKv"), fm.deviation_impact],
    [tt("core.pages.authorizationKv"), fm.review_authorization],
  ];
  return rows.some(([, v]) => v) ? kv(rows) : null;
}

// ---- annotatable notes (result / analysis) --------------------------------------------------

// The note header and aside are shared by the annotatable leaf (NoteDocPage) and the plain
// reader (PlainNotePage), so a note looks the same whichever class mounts it.
function noteHeader(page, env, { review = false } = {}) {
  const n = env.note;
  const here = page.hereHref(env);
  return [
    pageHead({
      crumbs: crumbsTo(page.ctx),
      title: n.title || n.stem,
      chips: [n.type ? chip(n.type, "muted") : null, n.status ? statusWord("muted", n.status) : null],
      meta: [h("span", { class: "muted" }, shownPath(n)), h("span", { class: "muted" }, tt("core.common.checksum", { sha: short(n.sha256) }))],
    }),
    env.revisionHtml ? h("div", { class: "meta-line" },
      review ? tt("core.pages.submittedVersion") : tt("core.pages.obsidianSource"),
      link(review ? here : here + "?review=1", review ? tt("core.pages.currentSource") : tt("core.pages.reviewVersion")),
      env.sourceChanged ? chip(tt("core.pages.sourceChangedChip"), "warn") : null,
    ) : null,
    env.pendingPublication ? h("p", { class: "notice warn" }, tt("core.pages.pendingPublication")) : null,
    env.entityHref ? h("div", { class: "notice info" }, icon("branch"), h("div", null, tt("core.pages.ownPageNote"), link(env.entityHref, tt("core.pages.openStructuredView")))) : null,
  ];
}

function noteAside(page, env) {
  const P = page.ctx.project;
  const n = env.note;
  const reviewRecord = n.type === "result" ? resReviewRecord(n.frontmatter || {}) : null;
  return h("aside", { class: "note-aside overview-doc-aside" },
    reviewRecord ? section(tt("core.pages.reviewSection"), reviewRecord, { id: "review-record" }) : null,
    env.history?.length ? section(tt("core.pages.previousRevisions"), env.history.map((revision) =>
      h("p", null, link(`#/p/${enc(P)}/revision/${enc(revision)}`, short(revision))))) : null,
    env.madeUnder ? section(tt("core.revise.planVersion"), madeUnderPlan(P, env.madeUnder)) : null,
    n.planRevision && n.type === "exec-plan" ? section(tt("core.pages.approvedPlanFreeze"),
      link(`#/p/${enc(P)}/revision/${enc(n.planRevision)}`, short(n.planRevision))) : null,
    attachmentsSection(env.attachments),
    section(tt("core.pages.linkedFrom"), env.backlinks?.length ? h("ul", { class: "related" }, env.backlinks.map((b2) => h("li", null, b2.href ? link(b2.href, b2.stem) : b2.stem, b2.type ? h("span", { class: "muted small" }, ` ${b2.type}`) : null))) : emptyState(tt("core.pages.nothingLinksHere")), { count: env.backlinks?.length || 0, open: false }),
    section(tt("core.pages.frontmatter"), Object.keys(n.frontmatter || {}).length ? kv(Object.entries(n.frontmatter).map(([k, v]) => [k, Array.isArray(v) ? v.join(", ") : String(v)])) : emptyState(tt("core.pages.noFrontmatter")), { open: false }),
  );
}

class NoteDocPage extends OverviewDocPage {
  htmlOf(env) { return env?.html || ""; }
  titleOf(env) { return env?.note?.title || env?.note?.stem || this.ctx.arg; }
  pageClass() { return "note-page"; }
  hereHref(env) { return route.note(this.ctx.project, env?.note?.stem || this.ctx.arg); }
  hrefBase(env) { return this.hereHref(env); }
  async fetch(cacheMode) {
    return this.fetchVia(`${base(this.ctx.project)}/note/${enc(this.ctx.arg)}`, cacheMode);
  }
  header(env) { return noteHeader(this, env); }
  extraPanels(env, { reader }) {
    const n = env.note;
    const aside = noteAside(this, env);
    if (this.kindOf() === "result") {
      let shortcut = null;
      if (this._reviewPanel) shortcut = { target: this._reviewPanel, label: tt("core.pages.goToReview") };
      else if (env.revisionHtml && n.status === "first-read") shortcut = { href: this.hereHref(env) + "?review=1", label: tt("core.pages.reviewVersion") };
      wrapInReviewReader(reader, shortcut);
    }
    return aside;
  }
}

export class ResultDocPage extends NoteDocPage {
  static docKind = "result";
  placeCards(env) {
    const panel = !env.revisionHtml ? resReviewPanel(this.ctx, env.note) : null;
    this._reviewPanel = panel;
    return panel;
  }
}

export class AnalysisDocPage extends NoteDocPage {
  static docKind = "analysis";
}

const isAnnotatableNote = (data) => ["result", "research-analysis", "research-guide"].includes(data?.note?.type);

// A plain note (no annotation block), and a result's read-only ?review=1 view of the
// submitted revision: the shared reader, with the note header and aside.
export class PlainNotePage extends DocumentReaderPage {
  constructor(ctx, opts = {}) {
    super(ctx, opts);
    this.review = Boolean(ctx.params?.has?.("review"));
    this._reviewPanel = null;
  }
  async fetch(cacheMode) {
    if (this.opts.seedEnv && !this._seedUsed && cacheMode !== "bypass") {
      this._seedUsed = true;
      return this.opts.seedEnv;
    }
    const res = await this.ctx.api(`${base(this.ctx.project)}/note/${enc(this.ctx.arg)}`, {}, { cacheMode });
    return res?.data ?? res;
  }
  showingReview(env) { return this.review && Boolean(env?.revisionHtml); }
  htmlOf(env) { return (this.showingReview(env) ? env.revisionHtml : env?.html) || ""; }
  titleOf(env) { return env?.note?.title || env?.note?.stem || this.ctx.arg; }
  pageClass() { return "note-page"; }
  hereHref(env) { return route.note(this.ctx.project, env?.note?.stem || this.ctx.arg); }
  header(env) { return noteHeader(this, env, { review: this.showingReview(env) }); }
  placeCards(env) {
    const show = !env.revisionHtml || this.showingReview(env);
    this._reviewPanel = show ? resReviewPanel(this.ctx, env.note) : null;
    return this._reviewPanel;
  }
  extraPanels(env, { reader }) {
    const n = env.note;
    if (["result", "evidence"].includes(n.type)) {
      let shortcut = null;
      if (this._reviewPanel) shortcut = { target: this._reviewPanel, label: tt("core.pages.goToReview") };
      else if (!this.showingReview(env) && env.revisionHtml && n.status === "first-read") {
        shortcut = { href: this.hereHref(env) + "?review=1", label: tt("core.pages.reviewVersion") };
      }
      wrapInReviewReader(reader, shortcut);
    }
    return noteAside(this, env);
  }
}

async function notePage(ctx) {
  const P = ctx.project;
  const onToast = (m, o) => toast(m, o);
  if (ctx.params?.has?.("review")) {
    // The review view is read-only (D6): fetch without annotations=1. Only
    // when there is no submitted revision to show does the annotatable
    // source view take over.
    const body = await ctx.api(`${base(P)}/note/${enc(ctx.arg)}`);
    const data = body.data;
    const plain = data.revisionHtml || !isAnnotatableNote(data);
    const Leaf = plain ? PlainNotePage : data.note.type === "result" ? ResultDocPage : AnalysisDocPage;
    // The plain reader reuses this payload; an annotatable leaf fetches its own (annotations=1).
    const page = new Leaf(ctx, plain ? { onToast, seedEnv: data } : { onToast });
    const { node, title } = await page.start();
    return { node, title, page, dispose: () => page.destroy() };
  }
  // Probe with annotations=1: an annotatable note (result/analysis) mounts
  // its leaf class on this same payload; a plain note carries no annotation
  // block and renders exactly as before.
  const body = await ctx.api(`${base(P)}/note/${enc(ctx.arg)}`, { annotations: "1" });
  const data = body.data;
  if (data?.annotation && isAnnotatableNote(data)) {
    const PageClass = data.note.type === "result" ? ResultDocPage : AnalysisDocPage;
    const page = new PageClass(ctx, { onToast, seedEnv: data });
    const { node, title } = await page.start();
    return { node, title, page, dispose: () => page.destroy() };
  }
  const page = new PlainNotePage(ctx, { onToast, seedEnv: data });
  const { node, title } = await page.start();
  return { node, title, page, dispose: () => page.destroy() };
}

async function revisionPage(ctx) {
  const body = await ctx.api(`${base(ctx.project)}/revision/${enc(ctx.arg)}`);
  const data = body.data;
  return {
    node: h("div", { class: "page" },
      pageHead({ crumbs: crumbsTo(ctx), title: data.title, meta: [short(data.revision)] }),
      reviewReader(prose(data.html)),
      Object.keys(data.files || {}).length ? section(tt("core.pages.archivedEvidenceFiles"), h("ul", { class: "related" },
        Object.entries(data.files).map(([name, sha]) => h("li", null,
          h("a", { href: `${base(ctx.project)}/revision-file/${enc(sha)}` }, name))),
      )) : null,
    ),
    title: data.title,
  };
}

async function recordPage(ctx) {
  const result = await ctx.api(`${base(ctx.project)}/record/${enc(ctx.arg)}`);
  const { page, arg } = result.data;
  return PAGES[page]({ ...ctx, arg });
}

// ---- HEALTH --------------------------------------------------------------------------------------------------

async function healthPage(ctx) {
  const { api, params } = ctx;
  const P = ctx.project;
  const level = params.get("level") || "FAIL,WARN";
  const [check, doctor] = await Promise.all([api(`${base(P)}/check`, { level }), api(`${base(P)}/doctor`)]);
  const c = check.data;
  const rows = [...c.findings, ...c.newCodes].map((f) => [statusChip("level", f.level), h("code", null, f.code), h("span", { class: "clip" }, f.whereLabel || f.where), formatUiText(f, "message")]);
  const node = h(
    "div",
    { class: "page health-page" },
    pageHead({
      crumbs: crumbsTo(ctx),
      title: tt("core.pages.healthTitle"),
      meta: [pair(tt("core.pages.failuresPair"), statusWord(c.summary.fail ? "bad" : "ok", String(c.summary.fail))), pair(tt("core.pages.warningsPair"), statusWord(c.summary.warn ? "warn" : "muted", String(c.summary.warn))), pair(tt("core.pages.notesPair"), String(c.summary.info))],
    }),
    h(
      "form",
      { class: "filters inline", onsubmit: (e) => e.preventDefault() },
      h(
        "label",
        { class: "field" },
        h("span", null, tt("core.pages.showLabel")),
        h("select", { onchange: (e) => (window.location.hash = `${route.health(P)}?level=${enc(e.target.value)}`) }, [["FAIL,WARN", "core.pages.levelFailWarn"], ["FAIL", "core.pages.levelFailOnly"], ["FAIL,WARN,INFO", "core.pages.levelEverything"]].map(([v, labelKey]) => h("option", { value: v, selected: v === level ? true : null }, tt(labelKey)))),
      ),
    ),
    h("div", { class: "health-grid" },
      panel(tt("core.pages.contentChecks"), table([tt("core.pages.colLevel"), tt("core.pages.colCode"), tt("core.pages.colWhere"), tt("core.pages.colMessage")], rows, { empty: tt("core.pages.noFindingLevel") }), { count: rows.length, tone: c.summary.fail ? "bad" : "muted" }),
      panel(
        tt("core.pages.envHygiene"),
        h(
          "ul",
          { class: "flags all" },
          doctor.data.checks.map((d) =>
            h(
              "li",
              { "data-tone": toneOf("doctor", d.status) },
              h("div", null, statusChip("doctor", d.status), " ", h("strong", null, d.id), " ", formatUiText(d, "message")),
              d.remediation && d.status !== "ok" ? h("div", { class: "muted small" }, ...parts("core.common.tryLabel", { value: h("code", null, formatUiText(d, "remediation", d.remediation)) })) : null,
              d.items.length ? h("details", { class: "subtle" }, h("summary", null, tt("core.pages.itemsCount", { count: d.count })), h("ul", null, d.items.map((i) => h("li", null, h("code", null, i))))) : null,
            ),
          ),
        ),
        { count: doctor.data.checks.length },
      ),
    ),
  );
  return { node, title: tt("core.pages.healthTitle"), titleFn: () => tt("core.pages.healthTitle") };
}

// `#/p/<p>/methodology[/topic/<topic>|/doc/<DOC>|/source/<ref>]` (spec 6.1).
function methodologyRoute(ctx) {
  const [part, ...rest] = String(ctx.arg || "").split("/");
  const arg = rest.join("/");
  if (part === "topic" && arg) return discussionsPage({ ...ctx, kind: "round", arg });
  if (part === "doc" && arg) return discussionsPage({ ...ctx, kind: "document", arg });
  if (part === "source" && arg) return sourcePage({ ...ctx, arg });
  if (part === "blueprint" && !arg) return blueprintPage(ctx);
  if (part === "map" && !arg) return mapPage(ctx);
  return methodologyPage(ctx);
}

// A doc-scoped Overview annotation's record page hands its reader to the
// annotation's document page: replaceState to the kind-aware doc href the
// record view resolved, then render that page (plan/ev/note/methodology
// doc) with the same ctx. Any other record renders as before.
function pageForDocHref(ctx, href) {
  const raw = String(href).split("#").pop();
  const [pathPart, query = ""] = raw.split("?");
  const parts = pathPart.split("/").filter(Boolean).map((part) => {
    try { return decodeURIComponent(part); } catch { return part; }
  });
  const params = new URLSearchParams(query);
  const kind = parts[2];
  const arg = parts.slice(3).join("/");
  const subCtx = { ...ctx, params, arg };
  if (kind === "plan") return planPage(subCtx);
  if (kind === "ev") return evPage(subCtx);
  if (kind === "note") return notePage(subCtx);
  if (kind === "methodology" && parts[3] === "doc") return discussionsPage({ ...subCtx, kind: "document", arg: parts.slice(4).join("/") });
  return null;
}

async function methodologyRecordRoute(ctx) {
  const view = await methodologyRecordPage(ctx);
  const href = view?.docHref;
  if (!href) return view;
  try { window.history?.replaceState?.(null, "", href); } catch { /* headless */ }
  const target = pageForDocHref(ctx, href);
  if (!target) return view;
  try { return await target; } catch { return view; }
}

export const PAGES = {
  methodology: methodologyRoute,
  m: methodologyRecordRoute,
  record: recordPage,
  revision: revisionPage,
  home: indexPage,
  // `#/p/<project>` is the Overview; the plans dashboard (waiting panel, plans, methodology,
  // runs, decisions feed, lanes) is `#/p/<project>/plans`.
  overview: overviewPage,
  plans: projectPage,
  plan: planPage,
  decision: decisionPage,
  ev: (ctx) => (ctx.arg ? evPage(ctx) : LISTS.ev(ctx)),
  decisions: LISTS.decisions,
  "engineering-decisions": LISTS["engineering-decisions"],
  todos: LISTS.todos,
  todo: LISTS.todo,
  search: LISTS.search,
  note: notePage,
  health: healthPage,
};
