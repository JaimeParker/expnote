// Renderers shared by full pages and master-detail previews: decisions, evidence, TODOs, notes.
import { renderMath } from "/research/math.js";
import { reviewReader } from "/research/image-viewer.js";
import { decisionActions, describeError, deviationCloseAction, evLabelEditor, planAdoptAction, refresh, toast, todoDoneButton, todoDropAction, todoTick } from "/research/actions.js";
import {
  chip,
  commandBlock,
  emptyState,
  h,
  icon,
  imageUrl,
  isMaster,
  kv,
  link,
  pair,
  planTag,
  planTags,
  prose,
  readingTable,
  route,
  section,
  short,
  statusChip,
  statusWord,
  toneOf,
} from "/research/ui.js";

const enc = encodeURIComponent;
export const base = (p) => `/projects/${enc(p)}`;
export const labels = (display) => (display && display.label_cn) || {};

export function projectName(ctx) {
  const found = ctx.state.projects.find((p) => p.id === ctx.project);
  return found ? found.name : ctx.project;
}

export function runRef(ctx, id) {
  return ctx.state.features.runApp
    ? h("a", { href: `/#/run/${enc(id)}`, class: "run-id" }, h("code", null, id))
    : h("code", { class: "run-id" }, id);
}

export const crumbsTo = (ctx, ...extra) => [{ href: route.home(), label: "Research" }, { href: route.project(ctx.project), label: projectName(ctx) }, ...extra];

// ---- decisions -------------------------------------------------------------------------------

function decisionLinks(P, ids) {
  return (ids || []).map((id, i) => [i ? ", " : "", link(route.decision(P, id), id.replace(/^[A-Z0-9]+-DEC-0*/, "#"))]);
}

// One decision as a flat row: number, title, then a quiet meta line.
// Status shows only when it is not the usual "confirmed"; the layer only where `layer` is set.
export function decisionHref(P, d) {
  return isMaster() ? route.decisions(P, { sel: d.id }) : route.decision(P, d.id);
}

export function decisionRow(ctx, d, { date = true, layer = false, plans = true, role = false, href } = {}) {
  const P = ctx.project;
  const notes = [];
  if (d.supersededBy) notes.push(h("span", { class: "muted" }, "superseded by ", decisionLinks(P, [d.supersededBy])));
  if (d.supersedes && d.supersedes.length) notes.push(h("span", { class: "muted" }, "supersedes ", decisionLinks(P, d.supersedes)));
  return h(
    "li",
    { class: "drow", "data-status": d.status || "" },
    h("span", { class: "num" }, `#${d.number}`),
    h(
      "div",
      { class: "d-main" },
      h("a", { class: "row-link d-title", href: href || decisionHref(P, d) }, d.title || d.id),
      h(
        "div",
        { class: "d-meta" },
        date && d.date ? h("span", { class: "date" }, d.date) : null,
        plans && d.plans && d.plans.length ? planTags(P, d.plans) : null,
        d.status && d.status !== "confirmed" ? statusChip("decision", d.status) : null,
        d.legacy ? h("span", { class: "muted" }, "legacy") : null,
        d.confirmedBy === "agent" ? h("span", { class: "tag-approved by-agent" }, "by agent") : null,
        layer && d.scope === "engineering" ? h("span", { class: "muted" }, "Engineering") : !d.scope && d.layer ? h("span", { class: "muted" }, d.layer) : null,
        role && d.role && d.role !== "other" ? h("span", { class: "muted" }, d.role) : null,
        notes,
      ),
    ),
  );
}

const groupBy = (rows, keyOf) => {
  const groups = new Map();
  for (const row of rows) {
    const key = keyOf(row);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(row);
  }
  return groups;
};

const SECTION_TITLES = [
  ["decided", "Decision"],
  ["reason", "Reason"],
  ["options", "Options considered"],
  ["lands", "Lands in"],
];

// Who did what to the decision and when, oldest first (the store's event log).
function historyBlock(history) {
  const step = (e) => {
    const from = e.before && e.before.status;
    const to = e.after && e.after.status;
    return from && to && from !== to ? `${from} to ${to}` : to || "";
  };
  return h(
    "div",
    { class: "block history", "data-section": "history" },
    h("h3", null, "History"),
    h("ol", { class: "history-list" }, history.map((e) => h("li", null, h("span", { class: "date" }, String(e.at || "").replace("T", " ").replace(/Z$/, "")), " ", h("strong", null, e.action), " ", h("span", { class: "muted" }, step(e)), " ", h("span", { class: "muted small" }, `by ${e.actor}`)))),
  );
}

export function deliverablesList(deliverables) {
  return h("ul", { class: "related" }, Object.entries(deliverables).map(([id, item]) =>
    h("li", null, h("strong", null, id), " · ", item.question,
      h("div", null, `Files: ${item.files.join(", ")}`),
      h("div", null, `${item.review === "user" ? "User review" : "Agent verification"} · ${item.criteria}`),
      item.condition ? h("div", null, `Condition: ${item.condition}`) : null),
  ));
}

function revisionImpact(workflow) {
  const impact = workflow.impact;
  const outcomes = { reuse: "Carry forward", redo: "Redo", history: "Keep as history", review: "Review again", finish: "Finish on old version", stop: "Stop", "reuse-body": "Reuse draft text and review again", rewrite: "Update draft and review again" };
  const items = [
    ...Object.entries(impact.exec).map(([id, action]) => [id, action]),
    ...Object.entries(impact.running).map(([id, action]) => [`${id} · ${(workflow.runningDetails[id] || []).join(", ") || "active stage"}`, action]),
    ...Object.entries(impact.evidence).map(([id, instruction]) => [id, instruction.action || instruction]),
    ...(impact.result ? [["RES", impact.result]] : []),
  ];
  return items.length ? section("Revision impact", h("ul", { class: "related" },
    items.map(([id, action]) => h("li", null, h("code", null, id), " · ", outcomes[action] || action))),
  ) : null;
}

// A methodology ruling opened from a direct link: it belongs to a discussion, not to the
// project's execution decisions, so say so and link back to its topic. Its review shows
// here too: Confirm / Correct / Reject when it needs your review, a folded Correct /
// Reject when an agent relayed it without flagging it or confirmed it for you under your
// standing permission (the topic page's controls).
const QUIET_REVIEW = new Set(["relayed", "comment", "relayed-delegated", "comment-delegated"]);
function methodologyNote(ctx, info) {
  const P = ctx.project;
  const topic = info && info.topic;
  const href = topic ? route.methodologyTopic(P, topic) : route.methodology(P);
  const note = h("p", { class: "small methodology-note" }, "A methodology ruling from the discussions. ", h("a", { href }, topic ? `Back to ${topic}` : "Open the methodology page"));
  // Archived by adopt: read-only, shown as its archive record; no review is offered.
  if (info && info.archive) {
    return h("p", { class: "small methodology-note", "data-archive": info.archive }, "Archived methodology ruling (read-only). ", h("a", { href: route.methodologyRecord(P, info.archive) }, `Open ${info.archive}`));
  }
  const r = info && info.review;
  if (!r) return note;
  const send = async (body, done) => {
    try {
      await ctx.post(`/projects/${encodeURIComponent(P)}/discussions/confirmations`, { target: r.target, ...body });
      toast(done);
      await refresh();
    } catch (error) {
      toast(describeError(error).message, { tone: "bad" });
    }
  };
  const replacement = h("textarea", { "aria-label": `Correct ${r.target}`, placeholder: "Your words, or the correction" });
  const correct = h("div", { class: "discuss-correct-box" }, replacement, h("button", { type: "button", class: "btn small", onclick: () => send({ state: "corrected", replacement: replacement.value }, `Corrected ${r.id}`) }, "Save correction"));
  const reject = h("button", { type: "button", class: "btn small ghost", onclick: () => send({ state: "rejected" }, `Rejected ${r.id}`) }, "Reject");
  const canWrite = typeof ctx.post === "function" && r.inForce;
  const controls = !canWrite
    ? null
    : r.needsReview
      ? h("div", { class: "methodology-review", "data-review": r.target }, h("div", { class: "row-actions" }, h("button", { type: "button", class: "btn small primary", onclick: () => send({ state: "confirmed" }, `Confirmed ${r.id}`) }, "Confirm"), reject), h("details", { class: "discuss-correct-fold" }, h("summary", null, "Correct"), correct))
      : QUIET_REVIEW.has(r.review)
        ? h("details", { class: "discuss-correct-fold methodology-review", "data-review": r.target }, h("summary", null, "Correct / Reject"), correct, h("div", { class: "row-actions" }, reject))
        : null;
  return h(
    "div",
    { class: "methodology-ruling" },
    note,
    h("p", { class: "small" }, h("span", { class: `chip ${r.needsReview ? "warn" : QUIET_REVIEW.has(r.review) ? "info" : "ok"}` }, r.reviewLabel || r.review)),
    (r.needsReview || String(r.review).endsWith("-delegated")) && r.adds ? h("p", { class: "discuss-adds-note small" }, `agent added: ${r.adds}`) : null,
    r.rewordedAt
      ? h("details", { class: "discuss-reworded" }, h("summary", { class: "small muted" }, `reworded by agent on ${String(r.rewordedAt).slice(0, 10)}`), (r.previousWording || []).map((w) => h("div", { class: "small" }, h("p", { class: "muted" }, `v${w.version}${w.why ? ` · ${w.why}` : ""}`), w.title ? h("p", null, w.title) : null, w.decided ? h("p", { class: "muted" }, w.decided) : null)))
      : null,
    controls,
  );
}

export function decisionDetail(ctx, data, { heading = "h1" } = {}) {
  const P = ctx.project;
  const d = data.decision;
  const refs = data.refsIn;
  const cited = refs.length
    ? [...groupBy(refs, (r) => r.type || "note").entries()].map(([type, list]) =>
        h(
          "div",
          { class: "related-group" },
          h("h4", null, type, " ", h("span", { class: "count" }, String(list.length))),
          h("ul", { class: "related" }, [...new Map(list.map((r) => [r.stem, r])).values()].map((r) => h("li", null, r.href ? h("a", { href: r.href }, r.stem) : r.stem, r.form !== "hub" && r.form ? h("span", { class: "muted small" }, ` ${r.form}`) : null))),
        ),
      )
    : emptyState("No note cites this decision.");
  const textBlocks = d.sectionsHtml
    ? SECTION_TITLES.filter(([key]) => d.sectionsHtml[key]).map(([key, title]) => h("div", { class: "block", "data-section": key }, h("h3", null, title), prose(d.sectionsHtml[key])))
    : d.decisionTextHtml
      ? [h("div", { class: "block" }, prose(d.decisionTextHtml)), d.landsTextHtml ? h("div", { class: "block" }, h("h3", null, "Lands in"), prose(d.landsTextHtml)) : null]
      : [d.html ? h("div", { class: "block" }, prose(d.html)) : emptyState("This decision has no text.")];
  if (data.submission) {
    textBlocks.unshift(section("Submitted plan", prose(data.submission.html), { id: "submitted-plan" }));
    if (data.submission.workflow) {
      textBlocks.unshift(section("Deliverables", deliverablesList(data.submission.workflow.deliverables)), revisionImpact(data.submission.workflow));
    }
    if (data.submission.diff) {
      textBlocks.unshift(section("Changes from approved PLAN", h("pre", null, data.submission.diff), { open: false }));
    }
    if (data.submission.workflow?.reopen) {
      textBlocks.unshift(h("p", { class: "notice" }, "Approval reopens this PLAN."));
    }
  }
  if (d.historicalSourceHtml) {
    textBlocks.push(section("Original archive entry", prose(d.historicalSourceHtml), { open: false }));
  }
  if (d.history && d.history.length) textBlocks.push(historyBlock(d.history));
  return h(
    "article",
    { class: "detail" },
    h(
      "header",
      { class: "detail-head" },
      h("div", { class: "detail-ident" }, h("span", { class: "num big" }, `#${d.number}`), h("span", { class: "muted" }, d.id), d.date ? h("span", { class: "date" }, d.date) : null, d.scope === "engineering" ? h("span", { class: "muted" }, "Engineering") : !d.scope && d.layer ? h("span", { class: "muted" }, d.layer) : null, d.status !== "confirmed" ? statusChip("decision", d.status) : null, d.legacy ? h("span", { class: "muted" }, "legacy") : null, d.domain === "methodology" ? h("span", { class: "chip methodology-chip" }, "Methodology ruling") : null),
      d.domain === "methodology" ? methodologyNote(ctx, d.methodology) : null,
      h(heading, { class: "detail-title" }, d.title || d.id),
    ),
    h(
      "div",
      { class: "detail-grid" },
      h("div", { class: "detail-main" }, textBlocks),
      h(
        "div",
        { class: "detail-side" },
        kv([
          ["Plans", d.plans.length ? planTags(P, d.plans) : null],
          ["Supersedes", d.supersedes.length ? decisionLinks(P, d.supersedes) : null],
          ["Superseded by", d.supersededBy ? decisionLinks(P, [d.supersededBy]) : null],
          ["Confirmed by", d.confirmedBy],
          ["Confirmed on", d.confirmedOn],
          ["Authorization", d.authorization],
          ["Raw status", d.statusRaw && d.statusRaw !== d.status ? d.statusRaw : null],
          ["Review by", d.reviewBy || null],
          ["Recorded via", d.source === "db" ? d.recordedVia : d.path],
          ["Version", d.source === "db" ? String(d.version) : null],
        ]),
        h("div", { class: "row-actions", "data-slot": "decision-actions" }, d.methodology && d.methodology.archive ? null : decisionActions(ctx, d)),
        h("h3", null, "Cited by ", h("span", { class: "count" }, String(refs.length))),
        cited,
      ),
    ),
  );
}

// ---- evidence ----------------------------------------------------------------------------------

// `htmlRows[r][c]` / `htmlHeader[c]` are the server-sanitised inline HTML of a cell (links, code,
// bold, line breaks, math); the raw text stays as the fallback.
export function dataTable(t, { filledColumn, htmlRows, htmlHeader, title } = {}) {
  if (!t) return null;
  const cell = (text, html, column, tag = "td") => {
    const td = h(tag, { align: t.align?.[column] });
    if (html) {
      td.innerHTML = html;
      renderMath(td);
    } else td.textContent = text;
    return td;
  };
  const head = h("thead", null, h("tr", null, t.header.map((text, i) => cell(text, htmlHeader?.[i], i, "th"))));
  const rows = t.rows.map((row, r) => {
    const filled = filledColumn === undefined ? null : String(Boolean(row[filledColumn]?.trim()));
    return h("tr", { "data-filled": filled }, row.map((text, c) => cell(text, htmlRows?.[r]?.[c], c)));
  });
  return readingTable(h("table", null, head, h("tbody", null, rows)), title);
}

export function figureTile(P, name, { caption = true, url = imageUrl(P, name) } = {}) {
  const img = h("img", { src: url, alt: name, loading: "lazy" });
  img.addEventListener("error", () => img.replaceWith(chip("image missing", "warn")));
  return h("figure", null, h("a", { href: url, target: "_blank", rel: "noopener", class: "image-trigger" }, img), caption ? h("figcaption", null, name.split("/").pop()) : null);
}

export function evDetail(ctx, data, { heading = "h1" } = {}) {
  const P = ctx.project;
  const e = data.ev;
  const names = labels(data.display);
  const label = e.labelTable;
  const fm = e.frontmatter || {};
  const figures = e.figures.map((name, index) => figureTile(P, name, { url: e.figureUrls?.[index] || imageUrl(P, name) }));
  const editor = e.reviewRequired === false ? null : evLabelEditor(ctx, data);
  const labelSection = section(
    "Labels",
    [
      label && !editor ? dataTable(
        { header: label.header, rows: label.rows.map((r) => [r.key, ...r.values]), align: label.align },
        { filledColumn: label.filledColumn ?? label.valueColumns[0] ?? 1, htmlRows: label.rows.map((r) => [r.keyHtml, ...(r.valuesHtml || [])]), htmlHeader: label.headerHtml, title: "Evidence labels" },
      ) : null,
      label ? null : emptyState(e.labelState === "missing" ? "This page has no label section." : "The label table is empty."),
      e.remark ? h("div", { class: "remark" }, h("h4", null, "Remark"), h("pre", null, e.remark)) : null,
      h("div", { class: "row-actions", "data-slot": "ev-label-actions" }, editor),
      editor || e.reviewRequired === false ? null : h("p", { class: "muted small" }, "Labels can be edited here while the page is rendered and not yet labelled."),
    ],
    { id: "labels", tone: toneOf("label", e.labelState), count: names[e.labelState] || e.labelState },
  );
  const article = h(
    "article",
    { class: "detail" },
    h(
      "header",
      { class: "detail-head" },
      h("div", { class: "detail-ident" }, statusChip("ev", e.status), statusChip("label", e.labelState, names), fm.date ? h("span", { class: "date" }, fm.date) : null, e.legacy ? h("span", { class: "muted" }, "legacy") : null),
      h(heading, { class: "detail-title" }, e.stem),
      h(
        "div",
        { class: "meta-line" },
        e.plan ? pair("plan", planTag(P, e.plan)) : null,
        e.execPlan ? pair("exec", link(route.note(P, e.execPlan), e.execPlan)) : null,
        e.appendix ? h("span", null, link(route.note(P, e.appendix.stem), icon("doc"), " appendix")) : null,
        e.labelledBy ? pair("labelled by", e.labelledBy) : null,
        h("span", { class: "muted" }, `checksum ${short(e.sha256)}`),
      ),
    ),
    section("Figures", figures.length ? h("div", { class: "figures" }, figures) : emptyState("No figure listed."), { count: figures.length, id: "figures" }),
    section("Endpoints", e.endpointTable ? dataTable(e.endpointTable, { htmlRows: e.endpointTable.rowsHtml, htmlHeader: e.endpointTable.headerHtml, title: "Endpoints" }) : emptyState("No endpoint table on this page."), { id: "endpoints", open: Boolean(e.endpointTable) }),
    labelSection,
    e.recordedLabelsHtml ? section("Previously confirmed labels", prose(e.recordedLabelsHtml), { open: false, id: "recorded-labels" }) : null,
    e.runs.length ? section("Runs", h("p", null, e.runs.map((r) => [runRef(ctx, r), " "])), { count: e.runs.length, open: false }) : null,
    e.appendixHtml ? section("Appendix", prose(e.appendixHtml), { open: false, id: "appendix" }) : null,
    e.sourceChanged ? h("p", { class: "muted small" }, "Current source differs from the reviewed version.") : null,
    e.history?.length || e.reviewRevision ? section("Review versions", h("ul", { class: "related" },
      [...new Set([e.reviewRevision, ...(e.history || [])].filter(Boolean))].map((sha) =>
        h("li", null, link(`#/p/${encodeURIComponent(P)}/revision/${encodeURIComponent(sha)}`, short(sha)))),
    ), { open: false }) : null,
    section("Page text", prose(e.html), { open: false, id: "text" }),
  );
  return reviewReader(article, { target: labelSection, label: "Go to labels" });
}

// ---- TODOs -------------------------------------------------------------------------------------

export function todoTarget(ctx, t) {
  const P = ctx.project;
  switch (t.kind) {
    case "decision-proposed":
    case "decision-review-due":
      return route.decision(P, t.ref);
    case "ev-unlabelled":
    case "ev-unmapped":
      return route.ev(P, t.ref);
    case "plan-awaiting-approval":
    case "plan-gate-blocked":
    case "legacy-no-final-res":
      return route.plan(P, t.ref);
    case "res-awaiting-review":
      return route.note(P, t.stem);
    default:
      return t.plan ? route.plan(P, t.plan) : t.stem ? route.note(P, t.stem) : null;
  }
}

// Kinds whose proposed decision(s) the user settles with Approve / Reject.
const DECIDABLE_KINDS = new Set(["decision-proposed", "plan-awaiting-approval", "exec-rules-unconfirmed"]);

export function todoDecisionIds(t) {
  if (t.owner !== "user" || !DECIDABLE_KINDS.has(t.kind)) return [];
  if (t.kind === "decision-proposed") return [t.ref];
  return t.decisions || (t.decision ? [t.decision] : []);
}

// What a TODO's detail needs beyond the item itself: the deviation row, the proposed decisions. Missing pieces are skipped.
export async function todoExtras(ctx, t) {
  const P = ctx.project;
  const fetched = async (path) => {
    try {
      return (await ctx.api(`${base(P)}${path}`)).data;
    } catch {
      return null;
    }
  };
  const [deviation, decisions] = await Promise.all([t.kind === "deviation-open" ? fetched(`/deviations/${enc(t.ref)}`) : null, Promise.all(todoDecisionIds(t).map((id) => fetched(`/decisions/${enc(id)}`)))]);
  return { deviation: deviation ? deviation.deviation : null, decisions: decisions.filter(Boolean) };
}

// What a group of TODOs of one kind means, in the singular and the plural.
const KIND_TEXT = {
  "ev-unmapped": ["evidence page has no plan", "evidence pages have no plan"],
  "ev-unlabelled": ["evidence page waits for labels", "evidence pages wait for labels"],
  "deviation-open": ["open deviation", "open deviations"],
  "decision-proposed": ["decision waits for approval", "decisions wait for approval"],
  "decision-review-due": ["decision is due for review", "decisions are due for review"],
  "decision-confirmed-not-applied": ["confirmed decision is not applied yet", "confirmed decisions are not applied yet"],
  "plan-awaiting-approval": ["plan awaits approval", "plans await approval"],
  "plan-gate-blocked": ["plan is blocked at a gate", "plans are blocked at a gate"],
  "legacy-no-final-res": ["legacy plan has no final result", "legacy plans have no final result"],
  "exec-rules-unconfirmed": ["exec-plan has unconfirmed rules", "exec-plans have unconfirmed rules"],
  "res-awaiting-review": ["result awaits your review", "results await your review"],
  "res-returned": ["result was returned for revision", "results were returned for revision"],
  "res-draft": ["result is still a draft", "results are still drafts"],
  "stale-running-runs": ["run looks stale", "runs look stale"],
  "sync-conflict-file": ["sync conflict file", "sync conflict files"],
  "plan-needs-exec": ["approved plan has no exec-plan", "approved plans have no exec-plan"],
  "exec-awaiting-freeze": ["exec-plan waits to be frozen", "exec-plans wait to be frozen"],
  "plan-prep-while-rules-pending": ["plan can prepare while its rules are pending", "plans can prepare while their rules are pending"],
  "plan-ready-to-run": ["approved plan is ready to run", "approved plans are ready to run"],
  "plan-reopen-unmarked": ["reopened plan is not marked", "reopened plans are not marked"],
  "plan-draft-unadopted": ["draft in the plans folder is not a plan yet", "drafts in the plans folder are not plans yet"],
  manual: ["manual item", "manual items"],
};

export function kindPhrase(kind, count) {
  const text = KIND_TEXT[kind];
  return text ? text[count === 1 ? 0 : 1] : kind;
}

// `href` is where the row's own link goes (a list page passes its selection link); by default the item's page, or its detail page.
export function todoRow(ctx, t, { showKind = false, tickable = false, href = null } = {}) {
  const target = href || todoTarget(ctx, t) || (t.id ? route.todo(ctx.project, t.id) : null);
  const tick = tickable ? todoTick(ctx, t) : null;
  return h(
    "li",
    { class: "todo", "data-owner": t.owner, "data-severity": t.severity },
    h("span", { class: "who", title: t.owner === "user" ? "Waiting on you" : "Agent work" }, tick || icon(t.owner === "user" ? "user" : "bot")),
    h(
      "div",
      { class: "todo-main" },
      target ? h("a", { href: target, class: "row-link todo-msg" }, t.message) : h("span", { class: "row-link todo-msg" }, t.message),
      h(
        "div",
        { class: "d-meta" },
        showKind ? h("span", { class: "muted" }, t.kind) : null,
        t.plan ? planTag(ctx.project, t.plan) : null,
        t.severity && t.severity !== "info" && t.source !== "manual" ? statusWord(toneOf("severity", t.severity), t.severity) : null,
        t.state === "done" ? statusWord("ok", "done") : null,
        t.state === "dropped" ? statusWord("muted", "dropped") : null,
        t.due ? statusWord("warn", `due ${t.due}`) : null,
        t.source === "manual" ? h("span", { class: "muted" }, "manual") : null,
      ),
    ),
  );
}

const OWNER_TEXT = { user: "Waiting on you", agent: "Agent work" };

function decisionBlock(ctx, data) {
  const d = data.decision;
  const text = (d.sectionsHtml && d.sectionsHtml.decided) || d.decisionTextHtml;
  return h(
    "div",
    { class: "block todo-decision" },
    h("h3", null, link(route.decision(ctx.project, d.id), `#${d.number} ${d.title || d.id}`), " ", d.status !== "confirmed" ? statusChip("decision", d.status) : null),
    text ? prose(text) : null,
    h("div", { class: "row-actions", "data-slot": "decision-actions" }, decisionActions(ctx, d)),
  );
}

// The deviation register row, whole: every column, with the cell text rendered (links, code).
function deviationRow(ctx, dev) {
  const cell = (key) => prose(dev.html[key]);
  return h(
    "div",
    { class: "block deviation-row", "data-section": "deviation" },
    h("h3", null, "Register row"),
    kv([
      ["ID", dev.id],
      ["Date", dev.date],
      ["Experiment", cell("experiment")],
      ["Content", cell("content")],
      ["Impact", cell("impact")],
      ["Disposition", dev.disposition ? cell("disposition") : h("span", { class: "muted" }, "none yet")],
      ["Related cards", dev.cards ? cell("cards") : null],
      ["Status", statusWord(toneOf("deviation", dev.status), dev.status)],
      ["Found at", dev.found],
    ]),
  );
}

// What the item is about, each as a link where the GUI has a page for it.
function aboutPairs(ctx, t, skipReference) {
  const P = ctx.project;
  const decisions = t.kind === "decision-proposed" || t.kind === "decision-review-due" ? [t.ref] : t.decisions || (t.decision ? [t.decision] : []);
  return [
    ["Plan", t.plan ? planTag(P, t.plan) : null],
    ["Decision", decisions.length ? decisions.map((id, i) => [i ? ", " : "", link(route.decision(P, id), id)]) : null],
    ["Exec-plans", t.execPlans && t.execPlans.length ? t.execPlans.map((e, i) => [i ? ", " : "", link(route.note(P, e.stem), e.id, icon("chevron"))]) : null],
    ["Evidence", t.kind.startsWith("ev-") ? link(route.ev(P, t.ref), t.ref, icon("chevron")) : null],
    ["Note", t.stem ? link(route.note(P, t.stem), t.stem, icon("chevron")) : null],
    ["Runs", t.runs && t.runs.length ? t.runs.map((id) => [runRef(ctx, id), " "]) : null],
    ["Reference", skipReference ? null : h("code", null, t.ref)],
  ];
}

// Everything a TODO is about and everything that can be done with it, kind by kind.
export function todoDetail(ctx, t, { extras = {}, heading = "h1" } = {}) {
  const { deviation = null, decisions = [] } = extras;
  const title = deviation ? `Deviation ${deviation.id} is ${deviation.status}` : t.message;
  const actions = [deviation ? deviationCloseAction(ctx, deviation) : null, planAdoptAction(ctx, t), todoDoneButton(ctx, t), todoDropAction(ctx, t)].filter(Boolean);
  const evLink = t.kind === "ev-unlabelled" ? h("a", { class: "btn primary", href: route.ev(ctx.project, t.ref) }, "Open the label editor", icon("chevron")) : null;
  const reviewLink = t.kind === "res-awaiting-review" ? h("a", { class: "btn primary", href: route.note(ctx.project, t.stem) }, "Open the result to review", icon("chevron")) : null;
  return h(
    "article",
    { class: "detail todo-detail" },
    h(
      "header",
      { class: "detail-head" },
      h("div", { class: "detail-ident" }, icon(t.owner === "user" ? "user" : "bot"), h("span", null, OWNER_TEXT[t.owner] || t.owner), t.source !== "manual" && t.severity ? statusWord(toneOf("severity", t.severity), t.severity) : null, t.due ? statusWord("warn", `due ${t.due}`) : null, t.state === "done" ? statusWord("ok", "done") : null, t.state === "dropped" ? statusWord("muted", "dropped") : null),
      h(heading, { class: "detail-title" }, title),
    ),
    kv([
      ["Kind", [kindPhrase(t.kind, 1), " ", h("code", null, t.kind)]],
      ["Owner", t.owner],
      ["Level", t.source === "manual" ? null : t.severity],
      ["Source", t.source],
      ["Done on", t.state === "done" ? t.doneOn : null],
      ["Dropped", t.state === "dropped" ? [t.droppedOn || "", t.droppedOn ? ": " : "", t.dropReason || ""] : null],
      ...aboutPairs(ctx, t, Boolean(deviation)),
      ["Next action", t.action],
    ]),
    deviation ? deviationRow(ctx, deviation) : null,
    decisions.map((data) => decisionBlock(ctx, data)),
    actions.length || evLink || reviewLink ? h("div", { class: "act-bar todo-actions" }, actions, evLink, reviewLink) : null,
    t.command ? h("div", { class: "block" }, h("h3", null, "Command"), commandBlock(t.command)) : null,
  );
}

// ---- notes and plans in a preview ---------------------------------------------------------------

export function notePreview(ctx, n, { href } = {}) {
  return h(
    "article",
    { class: "detail" },
    h("header", { class: "detail-head" }, h("div", { class: "detail-ident" }, n.type ? h("span", null, n.type) : null, n.status ? statusWord("muted", n.status) : null), h("h2", { class: "detail-title" }, n.title || n.stem), h("div", { class: "meta-line" }, h("span", { class: "muted" }, n.path))),
    h("div", { class: "block" }, prose(n.html)),
    href ? h("p", null, link(href, "Open the full page", icon("chevron"))) : null,
  );
}

export function planPreview(ctx, data) {
  const info = data.plan;
  return h(
    "article",
    { class: "detail" },
    h(
      "header",
      { class: "detail-head" },
      h("div", { class: "detail-ident" }, planTag(ctx.project, info.id), statusChip("plan", info.status), info.legacy ? h("span", { class: "muted" }, "legacy") : null),
      h("h2", { class: "detail-title" }, info.title),
      h("div", { class: "meta-line" }, info.owner ? pair("owner", info.owner) : null),
    ),
    h("div", { class: "block" }, prose(data.html, "plan-prose")),
  );
}
