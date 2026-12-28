// Renderers shared by full pages and master-detail previews: decisions, evidence, TODOs, notes.
import { formatUiText, getLang, t as tt, tEnum } from "/research/i18n-research.js";
import { renderMath } from "/research/math.js";
import { reviewReader } from "/research/image-viewer.js";
import { decisionActions, describeError, diffPre, deviationCloseAction, evLabelEditor, planAdoptAction, refresh, toast, todoDoneButton, todoDropAction, todoTick } from "/research/actions.js";
import {
  attachmentsSection,
  chip,
  commandBlock,
  emptyState,
  factRow,
  evRef,
  h,
  icon,
  imageUrl,
  isMaster,
  mutate,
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
  shownPath,
  statusChip,
  statusWord,
  toneOf,
} from "/research/ui.js";

const enc = encodeURIComponent;
export const base = (p) => `/projects/${enc(p)}`;
// Reactive EV label names: a resolver `(lang) => names` that statusChip
// evaluates inside its bind callback on every language switch, so the chips
// never freeze the language that was current at render time. Snapshot
// callers evaluate it once with the current language.
// zh/mixed prefer the project profile's label_cn; en uses the English enum catalog.
export const labels = (display) => (lang) => {
  const current = lang || getLang();
  if (current !== "en" && display && display.label_cn) return display.label_cn;
  const out = {};
  for (const state of ["filled", "partial", "empty", "missing", "na"]) out[state] = tEnum("label", state, { lang: current });
  if (display && display.label_en) Object.assign(out, display.label_en);
  return out;
};

export function projectName(ctx) {
  const found = ctx.state.projects.find((p) => p.id === ctx.project);
  return found ? found.name : ctx.project;
}

export function runRef(ctx, id) {
  return ctx.state.features.runApp
    ? h("a", { href: `/#/run/${enc(id)}`, class: "run-id" }, h("code", null, id))
    : h("code", { class: "run-id" }, id);
}

export const crumbsTo = (ctx, ...extra) => [{ href: route.home(), labelKey: "core.pages.research" }, { href: route.project(ctx.project), label: projectName(ctx) }, ...extra];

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
  if (d.supersededBy) notes.push(h("span", { class: "muted" }, tt("core.detail.supersededBy"), decisionLinks(P, [d.supersededBy])));
  if (d.supersedes && d.supersedes.length) notes.push(h("span", { class: "muted" }, tt("core.detail.supersedes"), decisionLinks(P, d.supersedes)));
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
        d.legacy ? h("span", { class: "muted" }, tt("core.detail.legacy")) : null,
        d.confirmedBy === "agent" ? h("span", { class: "tag-approved by-agent" }, tt("core.detail.byAgent")) : null,
        layer && d.scope === "engineering" ? h("span", { class: "muted" }, tt("core.detail.engineering")) : !d.scope && d.layer ? h("span", { class: "muted" }, d.layer) : null,
        role && d.role && d.role !== "other" ? h("span", { class: "muted" }, tEnum("decisionRole", d.role)) : null,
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
  ["decided", "core.detail.sectionDecided"],
  ["reason", "core.detail.sectionReason"],
  ["options", "core.detail.sectionOptions"],
  ["lands", "core.detail.sectionLands"],
];

// Who did what to the decision and when, oldest first (the store's event log).
function historyBlock(history) {
  const step = (e) => {
    const from = e.before && e.before.status;
    const to = e.after && e.after.status;
    return from && to && from !== to ? tt("core.detail.historyStep", { from: tEnum("decision", from), to: tEnum("decision", to) }) : to ? tEnum("decision", to) : "";
  };
  return h(
    "div",
    { class: "block history", "data-section": "history" },
    h("h3", null, tt("core.detail.historyTitle")),
    h("ol", { class: "history-list" }, history.map((e) => h("li", null, h("span", { class: "date" }, String(e.at || "").replace("T", " ").replace(/Z$/, "")), " ", h("strong", null, e.action), " ", h("span", { class: "muted" }, step(e)), " ", h("span", { class: "muted small" }, tt("core.detail.byActor", { actor: e.actor }))))),
  );
}

export function deliverablesList(deliverables) {
  return h("ul", { class: "related" }, Object.entries(deliverables).map(([id, item]) =>
    h("li", null, h("strong", null, id), " · ", item.question,
      h("div", null, tt("core.detail.filesLine", { files: item.files.join(", ") })),
      h("div", null, `${item.review === "user" ? tt("core.detail.userReviewKind") : tt("core.detail.agentVerification")} · ${item.criteria}`),
      item.condition ? h("div", null, tt("core.detail.conditionLine", { condition: item.condition })) : null),
  ));
}

// Which plan version a page was made under ("not recorded" on a page from before), what
// each later version changed, and the version under which its labels were committed.
export function madeUnderPlan(P, made) {
  if (!made) return null;
  const text = made.version === null ? tt("core.revise.madeUnderUnknown", { plan: made.plan })
    : made.current ? tt("core.revise.madeUnder", { plan: made.plan, version: made.version })
      : tt("core.revise.madeUnderOld", { plan: made.plan, version: made.version, latest: made.latest });
  const notes = [
    ...(made.later || []).map((v) => tt(`core.revise.later.${v.change}`, { version: v.version })),
    made.labelled && made.labelled !== made.version ? tt("core.revise.labelledUnder", { version: made.labelled }) : null,
  ].filter(Boolean);
  return h("span", { class: "made-under muted" }, made.revision ? link(`#/p/${enc(P)}/revision/${enc(made.revision)}`, text) : text, notes.map((note) => ` · ${note}`));
}

export const authorName = (author) => (author === "user" ? tt("core.revise.you") : String(author || "").replace(/^agent:/, ""));

// What the approver of a `plan revise` proposal has to judge: who proposes it and why, what
// it changes, what happens to finished work, and the difference to the approved text.
export function revisionSummary(facts) {
  const changed = facts.changed || {};
  const list = (key, items) => (items?.length ? h("li", null, tt(key), items.map((item, i) => [i ? ", " : "", h("code", null, item)])) : null);
  const lines = (changed.lines || []).map((n) => h("li", null, n.section ? `${n.section}: ` : "", h("code", null, n.before || "–"), " → ", h("code", null, n.after || "–"),
    h("span", { class: "muted small" }, " · ", n.why.map((why, i) => [i ? ", " : "", tt(`core.revise.why.${why}`)]))));
  const names = facts.labels || {};
  const named = (ident) => names[ident] || ident;
  const impact = facts.impact && {
    ...facts.impact,
    exec: Object.fromEntries(Object.entries(facts.impact.exec || {}).map(([id, v]) => [named(id), v])),
    evidence: Object.fromEntries(Object.entries(facts.impact.evidence || {}).map(([id, v]) => [named(id), v])),
  };
  const kept = Object.entries(facts.impact?.unaffected || {});
  return h("div", { class: "revision-summary", "data-kind": facts.kind },
    facts.stale?.length ? h("div", { class: "notice warn" }, icon("alert"), h("div", null, tt("core.revise.stale"), h("ul", null, facts.stale.map((why) => h("li", null, why))))) : null,
    h("p", null, tt(facts.kind === "contract" ? "core.revise.kindContract" : "core.revise.kindText")),
    h("p", null, tt("core.revise.proposedBy", { author: authorName(facts.author) }), " ", facts.reason),
    facts.impactReplaced ? h("div", { class: "notice warn" }, icon("alert"), h("div", null, tt("core.revise.impactReplaced"))) : null,
    facts.pageDrift ? h("div", { class: "notice warn" }, icon("alert"), h("div", null, tt("core.revise.pageDrift"))) : null,
    facts.frontmatterDiff ? h("div", { class: "notice warn" }, icon("alert"), h("div", null, tt("core.revise.frontmatterDrift"), diffPre(facts.frontmatterDiff, tt("core.revise.frontmatterDrift")))) : null,
    facts.flagged ? h("div", { class: "notice warn" }, icon("alert"), h("div", null, tt("core.revise.flagged"),
      h("ul", null, list("core.revise.changedIds", changed.ids), list("core.revise.changedTables", changed.tables), lines))) : null,
    !facts.flagged && changed.sections?.length ? h("ul", null, list("core.revise.changedSections", changed.sections)) : null,
    facts.detected ? h("p", { class: "revision-detected muted" }, tt("core.revise.detectedNone")) : null,
    facts.unaffected ? h("p", { class: "revision-unaffected" }, tt("core.revise.unaffectedSaid"), " ", facts.unaffected) : null,
    impact ? revisionImpact({ impact, runningDetails: facts.runningDetails || {} }) : null,
    kept.length ? h("ul", { class: "related" }, kept.map(([id, why]) => h("li", null, h("code", null, named(id)), " · ", why))) : null,
    facts.deliverables ? section(tt("core.detail.deliverables"), deliverablesList(facts.deliverables), { open: false }) : null,
    section(tt("core.detail.changesFromPlan"), diffPre(facts.diff, tt("core.detail.changesFromPlan"))),
  );
}

function revisionImpact(workflow) {
  const impact = workflow.impact;
  const outcomes = { reuse: "core.detail.outcome.reuse", redo: "core.detail.outcome.redo", history: "core.detail.outcome.history", review: "core.detail.outcome.review", finish: "core.detail.outcome.finish", stop: "core.detail.outcome.stop", "reuse-body": "core.detail.outcome.reuse-body", rewrite: "core.detail.outcome.rewrite" };
  const items = [
    ...Object.entries(impact.exec).map(([id, action]) => [id, action]),
    ...Object.entries(impact.running || {}).map(([id, action]) => [`${id} · ${(workflow.runningDetails[id] || []).join(", ") || tt("core.detail.activeStage")}`, action]),
    ...Object.entries(impact.evidence).map(([id, instruction]) => [id, instruction.action || instruction]),
    ...(impact.result ? [["RES", impact.result]] : []),
  ];
  return items.length ? section(tt("core.detail.revisionImpact"), h("ul", { class: "related" },
    items.map(([id, action]) => h("li", null, h("code", null, id), " · ", outcomes[action] ? tt(outcomes[action]) : action))),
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
  const note = h("p", { class: "small methodology-note" }, tt("core.detail.methodologyNote"), h("a", { href }, topic ? tt("core.detail.backToTopic", { topic }) : tt("core.detail.openMethodologyPage")));
  // Archived by adopt: read-only, shown as its archive record; no review is offered.
  if (info && info.archive) {
    return h("p", { class: "small methodology-note", "data-archive": info.archive }, tt("core.detail.archivedRuling"), h("a", { href: route.methodologyRecord(P, info.archive) }, tt("core.detail.openArchive", { id: info.archive })));
  }
  const r = info && info.review;
  if (!r) return note;
  const send = async (body, done) => {
    try {
      await mutate(ctx, `/projects/${encodeURIComponent(P)}/discussions/confirmations`, { target: r.target, ...body });
      toast(done);
      await refresh();
    } catch (error) {
      toast(describeError(error).message, { tone: "bad" });
    }
  };
  const replacement = h("textarea", { "aria-label": tt("core.detail.correctAria", { target: r.target }), placeholder: tt("core.detail.correctionPh") });
  const correct = h("div", { class: "discuss-correct-box" }, replacement, h("button", { type: "button", class: "btn small", onclick: () => send({ state: "corrected", replacement: replacement.value }, tt("core.detail.correctedToast", { id: r.id })) }, tt("core.detail.saveCorrection")));
  const reject = h("button", { type: "button", class: "btn small ghost", onclick: () => send({ state: "rejected" }, tt("core.detail.rejectedToast", { id: r.id })) }, tt("core.detail.reject"));
  const canWrite = typeof ctx.post === "function" && r.inForce;
  const controls = !canWrite
    ? null
    : r.needsReview
      ? h("div", { class: "methodology-review", "data-review": r.target }, h("div", { class: "row-actions" }, h("button", { type: "button", class: "btn small primary", onclick: () => send({ state: "confirmed" }, tt("core.detail.confirmedToast", { id: r.id })) }, tt("core.detail.confirm")), reject), h("details", { class: "discuss-correct-fold" }, h("summary", null, tt("core.detail.correctSummary")), correct))
      : QUIET_REVIEW.has(r.review)
        ? h("details", { class: "discuss-correct-fold methodology-review", "data-review": r.target }, h("summary", null, tt("core.detail.correctRejectSummary")), correct, h("div", { class: "row-actions" }, reject))
        : null;
  return h(
    "div",
    { class: "methodology-ruling" },
    note,
    h("p", { class: "small" }, h("span", { class: `chip ${r.needsReview ? "warn" : QUIET_REVIEW.has(r.review) ? "info" : "ok"}` }, r.reviewLabel || r.review)),
    (r.needsReview || String(r.review).endsWith("-delegated")) && r.adds ? h("p", { class: "discuss-adds-note small" }, tt("core.detail.agentAdded", { adds: r.adds })) : null,
    r.rewordedAt
      ? h("details", { class: "discuss-reworded" }, h("summary", { class: "small muted" }, tt("core.detail.rewordedBy", { date: String(r.rewordedAt).slice(0, 10) })), (r.previousWording || []).map((w) => h("div", { class: "small" }, h("p", { class: "muted" }, w.why ? tt("core.detail.versionWhy", { version: w.version, why: w.why }) : tt("core.detail.versionPlain", { version: w.version })), w.title ? h("p", null, w.title) : null, w.decided ? h("p", { class: "muted" }, w.decided) : null)))
      : null,
    controls,
  );
}

// The head of a record card: what the record is (`ident`), anything said about it (`note`),
// its title and, when given, its meta line.
const detailHead = ({ ident, note = null, heading = "h2", title, meta }) =>
  h("header", { class: "detail-head" },
    h("div", { class: "detail-ident" }, ident),
    note,
    h(heading, { class: "detail-title" }, title),
    meta ? h("div", { class: "meta-line" }, meta) : null);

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
    : emptyState(tt("core.detail.noNoteCites"));
  const textBlocks = d.sectionsHtml
    ? SECTION_TITLES.filter(([key]) => d.sectionsHtml[key]).map(([key, title]) => h("div", { class: "block", "data-section": key }, h("h3", null, tt(title)), prose(d.sectionsHtml[key])))
    : d.decisionTextHtml
      ? [h("div", { class: "block" }, prose(d.decisionTextHtml)), d.landsTextHtml ? h("div", { class: "block" }, h("h3", null, tt("core.detail.sectionLands")), prose(d.landsTextHtml)) : null]
      : [d.html ? h("div", { class: "block" }, prose(d.html)) : emptyState(tt("core.detail.noDecisionText"))];
  if (data.submission?.revise) {
    textBlocks.unshift(
      revisionSummary(data.submission.revise),
      section(tt("core.detail.submittedPlan"), prose(data.submission.html), { id: "submitted-plan", open: false }),
    );
  } else if (data.submission) {
    textBlocks.unshift(section(tt("core.detail.submittedPlan"), prose(data.submission.html), { id: "submitted-plan" }));
    if (data.submission.workflow) {
      textBlocks.unshift(section(tt("core.detail.deliverables"), deliverablesList(data.submission.workflow.deliverables)), revisionImpact(data.submission.workflow));
    }
    if (data.submission.diff) {
      textBlocks.unshift(section(tt("core.detail.changesFromPlan"), h("pre", null, data.submission.diff), { open: false }));
    }
    if (data.submission.workflow?.reopen) {
      textBlocks.unshift(h("p", { class: "notice" }, tt("core.detail.approvalReopens")));
    }
  }
  if (d.historicalSourceHtml) {
    textBlocks.push(section(tt("core.detail.originalArchive"), prose(d.historicalSourceHtml), { open: false }));
  }
  if (d.history && d.history.length) textBlocks.push(historyBlock(d.history));
  return h(
    "article",
    { class: "detail" },
    detailHead({
      ident: [h("span", { class: "num big" }, `#${d.number}`), h("span", { class: "muted" }, d.id), d.date ? h("span", { class: "date" }, d.date) : null, d.scope === "engineering" ? h("span", { class: "muted" }, tt("core.detail.engineering")) : !d.scope && d.layer ? h("span", { class: "muted" }, d.layer) : null, d.status !== "confirmed" ? statusChip("decision", d.status) : null, d.legacy ? h("span", { class: "muted" }, tt("core.detail.legacy")) : null, d.domain === "methodology" ? h("span", { class: "chip methodology-chip" }, tt("core.detail.methodologyRulingChip")) : null],
      note: d.domain === "methodology" ? methodologyNote(ctx, d.methodology) : null,
      heading,
      title: d.title || d.id,
    }),
    h(
      "div",
      { class: "detail-grid" },
      h("div", { class: "detail-main" }, textBlocks),
      h(
        "div",
        { class: "detail-side" },
        kv([
          [tt("core.pages.plans"), d.plans.length ? planTags(P, d.plans) : null],
          [tt("core.detail.kvSupersedes"), d.supersedes.length ? decisionLinks(P, d.supersedes) : null],
          [tt("core.detail.kvSupersededBy"), d.supersededBy ? decisionLinks(P, [d.supersededBy]) : null],
          [tt("core.detail.kvConfirmedBy"), d.confirmedBy],
          [tt("core.detail.kvConfirmedOn"), d.confirmedOn],
          [tt("core.detail.authorizationKv"), d.authorization],
          [tt("core.detail.kvRawStatus"), d.statusRaw && d.statusRaw !== d.status ? d.statusRaw : null],
          [tt("core.detail.kvReviewBy"), d.reviewBy || null],
          [tt("core.detail.kvRecordedVia"), d.source === "db" ? d.recordedVia : d.path],
          [tt("core.detail.kvVersion"), d.source === "db" ? String(d.version) : null],
        ]),
        h("div", { class: "row-actions", "data-slot": "decision-actions" }, d.methodology && d.methodology.archive ? null : decisionActions(ctx, { ...d, submission: data.submission?.revise?.submission })),
        h("h3", null, tt("core.detail.citedBy"), " ", h("span", { class: "count" }, String(refs.length))),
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
  img.addEventListener("error", () => img.replaceWith(chip(tt("core.detail.imageMissing"), "warn")));
  return h("figure", null, h("a", { href: url, target: "_blank", rel: "noopener", class: "image-trigger" }, img), caption ? h("figcaption", null, name.split("/").pop()) : null);
}

// The evidence detail split into head + sections so the annotatable
// evidence page (pages.js EvidenceDocPage) can mount the same pieces
// around the shared reader body instead of evDetail's own prose: the
// page-text section is the annotator's content there, never a second
// prose mount. evDetail below is exactly these parts plus the attachments (which the
// page's reader places itself) and that section.
export function evDetailParts(ctx, data, { heading = "h1" } = {}) {
  const P = ctx.project;
  const e = data.ev;
  const names = labels(data.display);
  const label = e.labelTable;
  const fm = e.frontmatter || {};
  const figures = e.figures.map((name, index) => figureTile(P, name, { url: e.figureUrls?.[index] || imageUrl(P, name) }));
  const editor = e.reviewRequired === false ? null : evLabelEditor(ctx, data);
  const labelSection = section(
    tt("core.detail.labelsSection"),
    [
      label && !editor ? dataTable(
        { header: label.header, rows: label.rows.map((r) => [r.key, ...r.values]), align: label.align },
        { filledColumn: label.filledColumn ?? label.valueColumns[0] ?? 1, htmlRows: label.rows.map((r) => [r.keyHtml, ...(r.valuesHtml || [])]), htmlHeader: label.headerHtml, title: tt("core.detail.evidenceLabelsTitle") },
      ) : null,
      e.labelNaReason ? h("p", { class: "label-na-reason" }, tt("core.detail.labelsNaReason", { reason: e.labelNaReason })) : null,
      label || e.labelNaReason ? null : emptyState(e.labelState === "missing" ? tt("core.detail.noLabelSection") : tt("core.detail.labelTableEmpty")),
      e.remark ? h("div", { class: "remark" }, h("h4", null, tt("core.detail.remarkTitle")), h("pre", null, e.remark)) : null,
      h("div", { class: "row-actions", "data-slot": "ev-label-actions" }, editor),
      editor || e.labelNaReason || e.reviewRequired === false ? null : h("p", { class: "muted small" }, tt("core.detail.labelsEditableHint")),
    ],
    { id: "labels", tone: toneOf("label", e.labelState), count: names(getLang())[e.labelState] || e.labelState },
  );
  const head = detailHead({
    ident: [e.id ? h("code", null, e.id) : null, statusChip("ev", e.status), statusChip("label", e.labelState, names), fm.date ? h("span", { class: "date" }, fm.date) : null, e.legacy ? h("span", { class: "muted" }, tt("core.detail.legacy")) : null],
    heading,
    title: e.title || e.stem,
    meta: [
      e.plan ? pair(tt("core.detail.planPairLower"), planTag(P, e.plan)) : null,
      e.execPlan ? pair(tt("core.detail.execPairLower"), link(route.note(P, e.execPlan), e.execPlan)) : null,
      e.appendix ? h("span", null, link(route.note(P, evRef(e.appendix)), icon("doc"), tt("core.detail.appendixLink"))) : null,
      e.labelledBy ? pair(tt("core.detail.labelledByPair"), e.labelledBy) : null,
      h("span", { class: "muted" }, tt("core.common.checksum", { sha: short(e.sha256) })),
      madeUnderPlan(P, data.madeUnder),
    ],
  });
  const sections = [
    figures.length
      ? section(tt("core.detail.figuresSection"), h("div", { class: "figures" }, figures), { count: figures.length, id: "figures" })
      : factRow(tt("core.detail.figuresSection"), tt("core.detail.noFigureListed"), { id: "figures" }),
    e.endpointTable
      ? section(tt("core.detail.endpointsTitle"), dataTable(e.endpointTable, { htmlRows: e.endpointTable.rowsHtml, htmlHeader: e.endpointTable.headerHtml, title: tt("core.detail.endpointsTitle") }), { id: "endpoints" })
      : factRow(tt("core.detail.endpointsTitle"), tt("core.detail.noEndpointTable"), { id: "endpoints" }),
    labelSection,
    e.recordedLabelsHtml ? section(tt("core.detail.previouslyConfirmed"), prose(e.recordedLabelsHtml), { open: false, id: "recorded-labels" }) : null,
    e.runs.length ? section(tt("core.detail.runsSection"), h("p", null, e.runs.map((r) => [runRef(ctx, r), " "])), { count: e.runs.length, open: false }) : null,
    e.appendixHtml ? section(tt("core.detail.appendixSection"), prose(e.appendixHtml), { open: false, id: "appendix" }) : null,
    e.sourceChanged ? h("p", { class: "muted small" }, tt("core.detail.sourceDiffers")) : null,
    e.history?.length || e.reviewRevision ? section(tt("core.detail.reviewVersions"), h("ul", { class: "related" },
      [...new Set([e.reviewRevision, ...(e.history || [])].filter(Boolean))].map((sha) =>
        h("li", null, link(`#/p/${encodeURIComponent(P)}/revision/${encodeURIComponent(sha)}`, short(sha)))),
    ), { open: false }) : null,
  ];
  return { head, sections, labelSection };
}

export function evDetail(ctx, data, { heading = "h1" } = {}) {
  const { head, sections, labelSection } = evDetailParts(ctx, data, { heading });
  const article = h(
    "article",
    { class: "detail" },
    head,
    ...sections,
    // After the evidence sections, where the evidence page's reader places them too.
    attachmentsSection(data.attachments),
    section(tt("core.detail.pageText"), prose(data.ev.html), { open: false, id: "text" }),
  );
  return reviewReader(article, { target: labelSection, label: tt("core.detail.goToLabels") });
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
      return route.ev(P, t.pageId || t.ref);
    case "plan-awaiting-approval":
    case "plan-gate-blocked":
    case "legacy-no-final-res":
      return route.plan(P, t.ref);
    case "res-awaiting-review":
      return route.note(P, t.stem || t.ref);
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

// What a group of TODOs of one kind means, in the singular and the plural (catalog plural entries).
const KIND_KEYS = {
  "ev-unmapped": "core.detail.kind.ev-unmapped",
  "ev-unlabelled": "core.detail.kind.ev-unlabelled",
  "deviation-open": "core.detail.kind.deviation-open",
  "decision-proposed": "core.detail.kind.decision-proposed",
  "decision-review-due": "core.detail.kind.decision-review-due",
  "decision-confirmed-not-applied": "core.detail.kind.decision-confirmed-not-applied",
  "plan-awaiting-approval": "core.detail.kind.plan-awaiting-approval",
  "plan-gate-blocked": "core.detail.kind.plan-gate-blocked",
  "legacy-no-final-res": "core.detail.kind.legacy-no-final-res",
  "exec-rules-unconfirmed": "core.detail.kind.exec-rules-unconfirmed",
  "res-awaiting-review": "core.detail.kind.res-awaiting-review",
  "res-returned": "core.detail.kind.res-returned",
  "res-draft": "core.detail.kind.res-draft",
  "stale-running-runs": "core.detail.kind.stale-running-runs",
  "sync-conflict-file": "core.detail.kind.sync-conflict-file",
  "plan-needs-exec": "core.detail.kind.plan-needs-exec",
  "exec-awaiting-freeze": "core.detail.kind.exec-awaiting-freeze",
  "plan-prep-while-rules-pending": "core.detail.kind.plan-prep-while-rules-pending",
  "plan-ready-to-run": "core.detail.kind.plan-ready-to-run",
  "plan-reopen-unmarked": "core.detail.kind.plan-reopen-unmarked",
  "plan-draft-unadopted": "core.detail.kind.plan-draft-unadopted",
  manual: "core.detail.kind.manual",
};

export function kindPhrase(kind, count) {
  const key = KIND_KEYS[kind];
  return key ? tt(key, { count }) : kind;
}

// `href` is where the row's own link goes (a list page passes its selection link); by default the item's page, or its detail page.
export function todoRow(ctx, t, { showKind = false, tickable = false, href = null } = {}) {
  const target = href || todoTarget(ctx, t) || (t.id ? route.todo(ctx.project, t.id) : null);
  const tick = tickable ? todoTick(ctx, t) : null;
  return h(
    "li",
    { class: "todo", "data-owner": t.owner, "data-severity": t.severity },
    h("span", { class: "who", title: t.owner === "user" ? tt("core.detail.ownerUser") : tt("core.detail.ownerAgent") }, tick || icon(t.owner === "user" ? "user" : "bot")),
    h(
      "div",
      { class: "todo-main" },
      target ? h("a", { href: target, class: "row-link todo-msg" }, formatUiText(t, "message")) : h("span", { class: "row-link todo-msg" }, formatUiText(t, "message")),
      h(
        "div",
        { class: "d-meta" },
        showKind ? h("span", { class: "muted" }, t.kind) : null,
        t.plan ? planTag(ctx.project, t.plan) : null,
        t.severity && t.severity !== "info" && t.source !== "manual" ? statusWord(toneOf("severity", t.severity), t.severity) : null,
        t.state === "done" ? statusWord("ok", tt("core.detail.doneWord")) : null,
        t.state === "dropped" ? statusWord("muted", tt("core.detail.droppedWord")) : null,
        t.due ? statusWord("warn", tt("core.detail.dueWord", { due: t.due })) : null,
        t.source === "manual" ? h("span", { class: "muted" }, tt("core.detail.manualWord")) : null,
      ),
    ),
  );
}

const OWNER_TEXT = () => ({ user: tt("core.detail.ownerUser"), agent: tt("core.detail.ownerAgent") });

function decisionBlock(ctx, data) {
  const d = data.decision;
  const text = (d.sectionsHtml && d.sectionsHtml.decided) || d.decisionTextHtml;
  return h(
    "div",
    { class: "block todo-decision" },
    h("h3", null, link(route.decision(ctx.project, d.id), `#${d.number} ${d.title || d.id}`), " ", d.status !== "confirmed" ? statusChip("decision", d.status) : null),
    text ? prose(text) : null,
    data.submission?.revise ? revisionSummary(data.submission.revise) : null,
    h("div", { class: "row-actions", "data-slot": "decision-actions" }, decisionActions(ctx, { ...d, submission: data.submission?.revise?.submission })),
  );
}

// The deviation register row, whole: every column, with the cell text rendered (links, code).
function deviationRow(ctx, dev) {
  const cell = (key) => prose(dev.html[key]);
  return h(
    "div",
    { class: "block deviation-row", "data-section": "deviation" },
    h("h3", null, tt("core.detail.registerRow")),
    kv([
      ["ID", dev.id],
      [tt("core.detail.deviationDate"), dev.date],
      [tt("core.detail.deviationExperiment"), cell("experiment")],
      [tt("core.detail.deviationContent"), cell("content")],
      [tt("core.detail.deviationImpact"), cell("impact")],
      [tt("core.detail.deviationDisposition"), dev.disposition ? cell("disposition") : h("span", { class: "muted" }, tt("core.detail.noneYet"))],
      [tt("core.detail.relatedCards"), dev.cards ? cell("cards") : null],
      [tt("core.detail.statusKv"), statusWord(toneOf("deviation", dev.status), dev.status)],
      [tt("core.detail.foundAt"), dev.found],
    ]),
  );
}

// What the item is about, each as a link where the GUI has a page for it.
function aboutPairs(ctx, t, skipReference) {
  const P = ctx.project;
  const decisions = t.kind === "decision-proposed" || t.kind === "decision-review-due" ? [t.ref] : t.decisions || (t.decision ? [t.decision] : []);
  return [
    [tt("core.pages.colPlan"), t.plan ? planTag(P, t.plan) : null],
    [tt("core.detail.aboutDecision"), decisions.length ? decisions.map((id, i) => [i ? ", " : "", link(route.decision(P, id), id)]) : null],
    [tt("core.detail.aboutExecPlans"), t.execPlans && t.execPlans.length ? t.execPlans.map((e, i) => [i ? ", " : "", link(route.note(P, e.stem), e.id, icon("chevron"))]) : null],
    [tt("core.detail.aboutEvidence"), t.kind.startsWith("ev-") ? link(route.ev(P, t.pageId || t.ref), t.pageId || t.ref, icon("chevron")) : null],
    [tt("core.detail.aboutNote"), t.stem ? link(route.note(P, t.stem), t.stem, icon("chevron")) : null],
    [tt("core.detail.aboutRuns"), t.runs && t.runs.length ? t.runs.map((id) => [runRef(ctx, id), " "]) : null],
    [tt("core.detail.aboutReference"), skipReference ? null : h("code", null, t.ref)],
  ];
}

// Everything a TODO is about and everything that can be done with it, kind by kind.
export function todoDetail(ctx, t, { extras = {}, heading = "h1" } = {}) {
  const { deviation = null, decisions = [] } = extras;
  const title = deviation ? tt("core.detail.deviationTitle", { id: deviation.id, status: deviation.status }) : formatUiText(t, "message");
  const actions = [deviation ? deviationCloseAction(ctx, deviation) : null, planAdoptAction(ctx, t), todoDoneButton(ctx, t), todoDropAction(ctx, t)].filter(Boolean);
  const evLink = t.kind === "ev-unlabelled" ? h("a", { class: "btn primary", href: route.ev(ctx.project, t.pageId || t.ref) }, tt("core.detail.openLabelEditor"), icon("chevron")) : null;
  const reviewLink = t.kind === "res-awaiting-review" ? h("a", { class: "btn primary", href: route.note(ctx.project, t.stem) }, tt("core.detail.openResultReview"), icon("chevron")) : null;
  return h(
    "article",
    { class: "detail todo-detail" },
    detailHead({
      ident: [icon(t.owner === "user" ? "user" : "bot"), h("span", null, OWNER_TEXT()[t.owner] || t.owner), t.source !== "manual" && t.severity ? statusWord(toneOf("severity", t.severity), t.severity) : null, t.due ? statusWord("warn", tt("core.detail.dueWord", { due: t.due })) : null, t.state === "done" ? statusWord("ok", tt("core.detail.doneWord")) : null, t.state === "dropped" ? statusWord("muted", tt("core.detail.droppedWord")) : null],
      heading,
      title,
    }),
    kv([
      [tt("core.detail.kindKv"), [kindPhrase(t.kind, 1), " ", h("code", null, t.kind)]],
      [tt("core.detail.ownerKv"), t.owner],
      [tt("core.detail.levelKv"), t.source === "manual" ? null : t.severity],
      [tt("core.detail.sourceKv"), t.source],
      [tt("core.detail.doneOnKv"), t.state === "done" ? t.doneOn : null],
      [tt("core.detail.droppedKv"), t.state === "dropped" ? [t.droppedOn || "", t.droppedOn ? ": " : "", t.dropReason || ""] : null],
      ...aboutPairs(ctx, t, Boolean(deviation)),
      [tt("core.detail.nextActionKv"), t.action],
    ]),
    deviation ? deviationRow(ctx, deviation) : null,
    decisions.map((data) => decisionBlock(ctx, data)),
    actions.length || evLink || reviewLink ? h("div", { class: "act-bar todo-actions" }, actions, evLink, reviewLink) : null,
    t.command ? h("div", { class: "block" }, h("h3", null, tt("core.detail.commandTitle")), commandBlock(t.command)) : null,
  );
}

// ---- notes and plans in a preview ---------------------------------------------------------------

export function notePreview(ctx, n, { href } = {}) {
  return h(
    "article",
    { class: "detail" },
    detailHead({
      ident: [n.type ? h("span", null, n.type) : null, n.status ? statusWord("muted", n.status) : null],
      title: n.title || n.stem,
      meta: [h("span", { class: "muted" }, shownPath(n))],
    }),
    h("div", { class: "block" }, prose(n.html)),
    href ? h("p", null, link(href, tt("core.detail.openFullPage"), icon("chevron"))) : null,
  );
}

export function planPreview(ctx, data) {
  const info = data.plan;
  return h(
    "article",
    { class: "detail" },
    detailHead({
      ident: [planTag(ctx.project, info.id), statusChip("plan", info.status), info.legacy ? h("span", { class: "muted" }, tt("core.detail.legacy")) : null],
      title: info.title,
      meta: [info.owner ? pair(tt("core.pages.ownerLower"), info.owner) : null],
    }),
    h("div", { class: "block" }, prose(data.html, "plan-prose")),
  );
}
