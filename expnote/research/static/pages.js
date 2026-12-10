import { formatUiText, has, parts, t as tt } from "/research/i18n-research.js";
import { discussionsPage } from "/research/discussions.js";
import { mapPage } from "/research/methodology-map.js";
import { methodologyPage, queueCounts, recordPage as methodologyRecordPage, sourcePage } from "/research/methodology.js";
// Page renderers. Each takes ctx {project, params, arg, state, api} and returns
// Promise<{node, title, keepScroll?, select?, keys?}>. Content from the vault is shown as-is.
// Master-detail list pages (decisions, evidence, TODOs, search) live in lists.js.
import {
  base,
  crumbsTo,
  decisionDetail,
  decisionHref,
  decisionRow,
  deliverablesList,
  evDetail,
  kindPhrase,
  labels,
  projectName,
  runRef,
  todoRow,
} from "/research/detail.js";
import { openDecisionAction, planCloseAction, resReviewPanel, todoAddForm } from "/research/actions.js";
import { reviewReader } from "/research/image-viewer.js";
import { planLanes, lanesLegend } from "/research/lanes.js";
import { LISTS } from "/research/lists.js";
import { storageControl } from "/research/storage.js";
import {
  append,
  chip,
  clear,
  commandBlock,
  emptyState,
  h,
  icon,
  kv,
  laneOf,
  link,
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
  const statusCounts = Object.entries(home.plans.byStatus).map(([status, n]) => h("a", { class: "status-count", href: route.project(P, { status }) }, statusChip("plan", status), " ", h("b", null, String(n))));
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

// ---- PROJECT OVERVIEW -------------------------------------------------------------------------------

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

function plansPanel(ctx, plans, wanted) {
  const P = ctx.project;
  const active = ACTIVE_ORDER.flatMap((status) => plans.filter((p) => p.status === status));
  const finished = plans.filter((p) => !ACTIVE_ORDER.includes(p.status));
  const head = h("div", { class: "plan-row head" }, h("span", null, tt("core.pages.colPlan")), h("span", null, tt("core.pages.colStatus")), h("span", null, tt("core.pages.colResult")), h("span", { class: "n" }, "EV"), h("span", { class: "n" }, tt("core.pages.decisions")));
  const note = wanted ? h("p", { class: "small filter-note" }, ...parts("core.pages.showingPlans", { status: statusChip("plan", wanted) }), link(route.project(P), tt("core.pages.showAll"))) : null;
  return panel(
    tt("core.pages.plans"),
    [
      note,
      head,
      active.length ? h("ul", { class: "plan-rows" }, active.map((p) => planRow(ctx, p))) : plans.length ? h("p", { class: "muted small pad" }, tt("core.pages.noPlanRunning")) : emptyState(tt("core.pages.noPlanMatches")),
      finished.length ? section(tt("core.pages.closedOrReplaced"), h("ul", { class: "plan-rows" }, finished.map((p) => planRow(ctx, p))), { count: finished.length, open: finished.length <= 8, foldKey: "home.finished", id: "finished" }) : null,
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
  const row = (n) =>
    h(
      "div",
      { class: "gate", "data-tone": n.ok ? (failCount ? "warn" : "ok") : "bad" },
      h("div", { class: "gate-head" }, icon(n.ok ? "check" : "gate"), h("strong", null, tt("core.pages.toState", { state: has(`core.pages.step.${n.to}`) ? tt(`core.pages.step.${n.to}`) : n.to })), statusWord(n.ok ? (failCount ? "warn" : "ok") : "bad", n.ok ? (failCount ? tt("core.pages.readyBut", { checks: tt("core.pages.healthFailing", { count: failCount }) }) : tt("core.pages.ready")) : tt("core.pages.blockedBy", { count: n.unmet.length }))),
      n.unmet.length ? h("ul", null, n.unmet.map((u) => h("li", null, h("code", null, u.code), " ", formatUiText(u, "message")))) : null,
    );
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
      h("div", { class: "ev-main" }, link(route.ev(P, e.stem), e.stem), h("div", { class: "d-meta" }, statusChip("ev", e.status), e.labelState !== "na" ? statusChip("label", e.labelState, names) : null, e.figures.length ? h("span", { class: "muted" }, tt("core.pages.figuresCount", { count: e.figures.length })) : null, e.appendix ? link(route.note(P, e.appendix.stem), tt("core.pages.appendix")) : null, cycleTag(e))),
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
  const issuesAt = tabs.findIndex(([key]) => key === "issues");
  return h("aside", { class: "rail", "aria-label": tt("core.pages.planStatusAria") }, waitingOnYou(ctx, b), nextStep(ctx, shown.gates, failCount, () => activate(issuesAt)), strip, bodyBox);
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

async function planPage(ctx) {
  const { api } = ctx;
  const P = ctx.project;
  const plan = ctx.arg;
  const [shown, bundle] = await withLanes(ctx, Promise.all([api(`${base(P)}/plans/${enc(plan)}`), api(`${base(P)}/plans/${enc(plan)}/bundle`)]));
  const s = shown.data;
  const b = bundle.data;
  const info = s.plan;
  const keyState = { index: 0, step: () => {} };
  const proseBox = prose(s.html, "plan-prose");
  const items = outlineOf(proseBox, P, info.id);
  const here = route.plan(P, info.id);
  const warnings = (bundle.warnings || []).map((w) => h("div", { class: "notice warn" }, icon("alert"), h("div", null, h("code", null, w.code), " ", w.message)));
  const sideOutline = items.length ? h("nav", { class: "outline-side", "aria-label": tt("core.pages.contents") }, h("h2", null, tt("core.pages.contents")), outlineLinks(items, here)) : h("div", { class: "outline-side" });
  const foldOutline = items.length ? h("details", { class: "outline-fold" }, h("summary", null, tt("core.pages.contents"), " ", h("span", { class: "count" }, String(items.length))), outlineLinks(items, here)) : null;
  const node = h(
    "div",
    { class: "page plan-page" },
    h(
      "div",
      { class: "plan-head" },
      h("nav", { class: "crumbs", "aria-label": tt("core.pages.breadcrumbAria") }, link(route.home(), tt("core.pages.research")), h("span", { class: "sep", "aria-hidden": "true" }, "/"), link(route.project(P), projectName(ctx))),
      h("h1", { class: "plan-h1", "data-lane": laneAttr(info.id) }, h("span", { class: "tick", "aria-hidden": "true" }), h("span", { class: "pid" }, info.id), " ", h("span", { class: "ptitle" }, plainTitle(info))),
      h(
        "div",
        { class: "meta-line" },
        h("span", { class: "pair" }, statusChip("plan", info.status)),
        info.owner ? pair(tt("core.pages.ownerPair"), info.owner) : null,
        info.reopenedOn ? h("span", { class: "pair reopened" }, tt("core.pages.reopenedOn", { date: info.reopenedOn })) : null,
        h("span", { class: "muted", title: info.path }, tt("core.common.checksum", { sha: short(info.sha256) })),
        info.legacy ? h("span", { class: "muted" }, tt("core.pages.legacyPage")) : null,
      ),
      lifecycleRail(ctx, s, b),
      h("div", { class: "actions", "data-slot": "page-actions" }, planCloseAction(ctx, info)),
    ),
    warnings,
    s.approvedRevision ? h("p", { class: "muted" },
      link(`#/p/${enc(P)}/revision/${enc(s.approvedRevision)}`,
        s.revisionOrigin === "imported-baseline" ? tt("core.pages.importedBaseline") : tt("core.pages.approvedRevision")),
      s.sourceChanged ? tt("core.pages.obsidianChanges") : null,
    ) : null,
    (s.submissions || []).map((item) => section(
      tt("core.pages.submittedRevision", { rev: short(item.revision) }),
      h("div", null, link(route.decision(P, item.decision), item.decision), prose(item.html)),
      { open: false },
    )),
    executionChecklist(P, info.workflow),
    h(
      "div",
      { class: "plan-grid" },
      sideOutline,
      contextRail(ctx, s, b, keyState),
      h("article", { class: "plan-main" }, foldOutline, proseBox),
    ),
  );
  wireOutline(node, items);
  return { node, title: info.id, keys: { "[": () => (keyState.step(-1), true), "]": () => (keyState.step(1), true) } };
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
  const P = ctx.project;
  const body = await withLanes(ctx, ctx.api(`${base(P)}/ev/${enc(ctx.arg)}`));
  const node = h("div", { class: "page full-detail" }, h("nav", { class: "crumbs", "aria-label": tt("core.pages.breadcrumbAria") }, link(route.home(), tt("core.pages.research")), h("span", { class: "sep", "aria-hidden": "true" }, "/"), link(route.project(P), projectName(ctx)), h("span", { class: "sep", "aria-hidden": "true" }, "/"), link(route.evList(P, { sel: body.data.ev.stem }), tt("core.pages.tabEvidence"))), evDetail(ctx, body.data));
  return { node, title: body.data.ev.stem };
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

async function notePage(ctx) {
  const { api } = ctx;
  const P = ctx.project;
  const body = await api(`${base(P)}/note/${enc(ctx.arg)}`);
  const n = body.data.note;
  const showingReview = ctx.params.has("review") && Boolean(body.data.revisionHtml);
  const proseBox = prose(showingReview ? body.data.revisionHtml : body.data.html);
  const items = outlineOf(proseBox, P, n.stem);
  const here = route.note(P, n.stem);
  const reviewPanel = !body.data.revisionHtml || showingReview ? resReviewPanel(ctx, n) : null;
  const reviewRecord = n.type === "result" ? resReviewRecord(n.frontmatter || {}) : null;
  const note = h(
    "div",
    { class: "note-grid" },
    h("article", { class: "note-main" }, reviewPanel, proseBox),
    h(
      "aside",
      { class: "note-aside" },
      reviewRecord ? section(tt("core.pages.reviewSection"), reviewRecord, { id: "review-record" }) : null,
      body.data.history?.length ? section(tt("core.pages.previousRevisions"), body.data.history.map((revision) =>
        h("p", null, link(`#/p/${enc(P)}/revision/${enc(revision)}`, short(revision))))) : null,
      n.planRevision ? section(tt("core.pages.approvedPlanFreeze"),
        link(`#/p/${enc(P)}/revision/${enc(n.planRevision)}`, short(n.planRevision))) : null,
      items.length ? section(tt("core.pages.contents"), outlineLinks(items, here), { count: items.length, open: items.length < 16, foldKey: "note.outline" }) : null,
      section(tt("core.pages.linkedFrom"), body.data.backlinks.length ? h("ul", { class: "related" }, body.data.backlinks.map((b2) => h("li", null, b2.href ? link(b2.href, b2.stem) : b2.stem, b2.type ? h("span", { class: "muted small" }, ` ${b2.type}`) : null))) : emptyState(tt("core.pages.nothingLinksHere")), { count: body.data.backlinks.length, open: false }),
      section(tt("core.pages.frontmatter"), Object.keys(n.frontmatter).length ? kv(Object.entries(n.frontmatter).map(([k, v]) => [k, Array.isArray(v) ? v.join(", ") : String(v)])) : emptyState(tt("core.pages.noFrontmatter")), { open: false }),
    ),
  );
  const reviewHref = here + "?review=1";
  let shortcut = null;
  if (reviewPanel) shortcut = { target: reviewPanel, label: tt("core.pages.goToReview") };
  else if (!showingReview && body.data.revisionHtml && n.status === "first-read") {
    shortcut = { href: reviewHref, label: tt("core.pages.reviewVersion") };
  }
  const node = h(
    "div",
    { class: "page note-page" },
    pageHead({
      crumbs: crumbsTo(ctx),
      title: n.title || n.stem,
      chips: [n.type ? chip(n.type, "muted") : null, n.status ? statusWord("muted", n.status) : null],
      meta: [h("span", { class: "muted" }, n.path), h("span", { class: "muted" }, tt("core.common.checksum", { sha: short(n.sha256) }))],
    }),
    body.data.revisionHtml ? h("div", { class: "meta-line" },
      showingReview ? tt("core.pages.submittedVersion") : tt("core.pages.obsidianSource"),
      link(showingReview ? here : reviewHref, showingReview ? tt("core.pages.currentSource") : tt("core.pages.reviewVersion")),
      body.data.sourceChanged ? chip(tt("core.pages.sourceChangedChip"), "warn") : null,
    ) : null,
    body.data.pendingPublication ? h("p", { class: "notice warn" }, tt("core.pages.pendingPublication")) : null,
    body.data.entityHref ? h("div", { class: "notice info" }, icon("branch"), h("div", null, tt("core.pages.ownPageNote"), link(body.data.entityHref, tt("core.pages.openStructuredView")))) : null,
    ["result", "evidence"].includes(n.type) ? reviewReader(note, shortcut) : note,
  );
  return { node, title: n.title || n.stem };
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
  const rows = [...c.findings, ...c.newCodes].map((f) => [statusChip("level", f.level), h("code", null, f.code), h("span", { class: "clip" }, f.where), formatUiText(f, "message")]);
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
  if (part === "map" && !arg) return mapPage(ctx);
  return methodologyPage(ctx);
}

export const PAGES = {
  methodology: methodologyRoute,
  m: methodologyRecordPage,
  record: recordPage,
  revision: revisionPage,
  home: indexPage,
  project: projectPage,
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
