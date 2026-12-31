// Renders every GUI page against a running server and reports failures as JSON.
// usage: RESEARCH_STATIC=<dir> node --import ./register.mjs smoke.mjs <baseUrl> <project>
import { installDom, toHtml, walk } from "./dom_shim.mjs";

const [base, project] = process.argv.slice(2);
const dom = installDom();
const realFetch = globalThis.fetch;
globalThis.fetch = (url, options) => realFetch(new URL(url, base), options);
const problems = [];
process.on("unhandledRejection", (e) => problems.push(`unhandledRejection: ${e && e.stack}`));

const api = async (path) => (await (await fetch(`/api/research${path}`)).json());
const P = `/projects/${encodeURIComponent(project)}`;
const enc = encodeURIComponent;

const plans = (await api(`${P}/plans?include_archived=true`)).data.plans.map((p) => p.id);
const decisions = (await api(`${P}/decisions`)).data.decisions;
const evs = (await api(`${P}/ev`)).data.ev.map((e) => e.stem);
const routes = [
  ["home", "#/"],
  ["overview", `#/p/${enc(project)}`],
  ["plans", `#/p/${enc(project)}/plans`],
  ["plans-filtered", `#/p/${enc(project)}/plans?status=closed`],
  ["decisions", `#/p/${enc(project)}/decisions`],
  ["decisions-layer", `#/p/${enc(project)}/decisions?layer=${enc(decisions[0]?.layer || "")}`],
  ["ev-list", `#/p/${enc(project)}/ev`],
  ["todos", `#/p/${enc(project)}/todos`],
  ["todos-user", `#/p/${enc(project)}/todos?owner=user`],
  ["todos-kind", `#/p/${enc(project)}/todos?kind=ev-unmapped`],
  ["decisions-sel", `#/p/${enc(project)}/decisions?sel=${enc(decisions[decisions.length - 1]?.id || "")}`],
  ["ev-figures", `#/p/${enc(project)}/ev?view=figures`],
  ["ev-sel", `#/p/${enc(project)}/ev?sel=${enc(evs[0] || "")}`],
  ["search", `#/p/${enc(project)}/search?q=${enc(process.env.SEARCH_QUERY || "plan")}`],
  ["search-empty", `#/p/${enc(project)}/search`],
  ["health", `#/p/${enc(project)}/health`],
  ["settings", "#/settings"],
  ["settings-overview", `#/settings/project/overview?project=${enc(project)}`],
  ...[...new Set(plans)].map((id) => [`plan ${id}`, `#/p/${enc(project)}/plan/${enc(id)}`]),
  ...decisions.slice(-6).map((d) => [`decision ${d.id}`, `#/p/${enc(project)}/decision/${enc(d.id)}`]),
  ...evs.map((s) => [`ev ${s}`, `#/p/${enc(project)}/ev/${enc(s)}`]),
  ["bad-route", "#/nonsense"],
];

// Simulate the static demo export, which rewrites the Runs link href; the
// shell must preserve that base (only appending ?lang=) instead of "/".
if (dom.ids.runsLink) dom.ids.runsLink.setAttribute("href", "../runs/index.html");
await import("/research/research.js");
const main = dom.ids.main;
const settle = async () => {
  for (let i = 0; i < 600; i++) {
    await new Promise((r) => setTimeout(r, 10));
    const busy = main.getAttribute("aria-busy") === "true";
    const loading = main.byClass("skeleton").length > 0 || main.byClass("skeleton-card").length > 0;
    if (!busy && !loading && i > 1) return;
  }
  problems.push("timeout waiting for page");
};
await settle();

const results = [];
for (const [name, hash] of routes) {
  dom.location.hash = hash;
  const start = performance.now();
  dom.fireHashChange();
  await settle();
  const errors = main.byClass("error-box").map((e) => e.textContent);
  let nodes = 0;
  walk(main, () => nodes++);
  if (process.env.DUMP && name === process.env.DUMP) process.stderr.write(toHtml(main));
  const previews = main.byClass("preview-enter").length;
  const h1 = main.byTag("h1")[0];
  results.push({ name, hash, ms: Math.round(performance.now() - start), nodes, previews, h1: h1 ? h1.textContent : null, errors, title: document.title });
}
// ---- write actions: panels render, dry-run diffs show as text, errors read in plain words ----------
const checks = [];
const check = (name, ok, detail = "") => checks.push({ name, ok: Boolean(ok), detail: ok ? "" : String(detail).slice(0, 300) });
const html = await (await fetch("/research/")).text();
const token = /name="expnote-token" content="([^"]+)"/.exec(html);
check("page carries the write token", token);
dom.setToken(token ? token[1] : "");
const { PAGES } = await import("/research/pages.js");
check("engineering decisions route is registered", typeof PAGES["engineering-decisions"] === "function");
const { nav } = await import("/research/nav.js");
const actions = await import("/research/actions.js");
const { dataTable } = await import("/research/detail.js");
const buttonLike = (root, text) => root.byTag("button").find((b) => b.textContent.includes(text));
const go = async (hash) => {
  dom.location.hash = hash;
  dom.fireHashChange();
  await settle();
};
const afterFetch = async () => {
  for (let i = 0; i < 200 && main.byClass("skeleton").length; i++) await new Promise((r) => setTimeout(r, 10));
  await new Promise((r) => setTimeout(r, 20));
};

// ---- the project routes: the Overview home, and the plans dashboard at /plans ----------------------
const navLinks = () => dom.ids.topnav.byTag("a");
const navState = () => navLinks().map((a) => `${a.textContent}${a.getAttribute("aria-current") === "page" ? "*" : ""}`).join(",");
check("both project pages are registered: Overview and the plans dashboard", typeof PAGES.overview === "function" && typeof PAGES.plans === "function" && PAGES.project === undefined, Object.keys(PAGES).join(","));
await go(`#/p/${enc(project)}`);
await afterFetch();
check("#/p/<project> renders the Overview", main.byClass("project-overview").length === 1 && main.byClass("plans-panel").length === 0, main.textContent.slice(0, 200));
{
  // The cockpit Overview: the head with three instruments, the status lights, what waits on
  // the user, recent activity, the four systems and the agent's TODOs; no inline style (CSP).
  const ov = main.byClass("project-overview")[0];
  const cells = ov ? ov.byClass("ov-lights")[0]?.byClass("ann-cell") || [] : [];
  const keys = cells.map((c) => c.getAttribute("data-key"));
  check("the Overview has a title and three instruments", ov && ov.byTag("h1").length === 1 && ov.byClass("gauge").length === 3, ov && ov.byClass("gauge").length);
  check("the Overview's lights cover waiting, plans, agent, labels, checks and the index",
    ["waiting", "activePlans", "agentTodos", "toLabel", "checks", "index"].every((k) => keys.includes(k)) && cells.every((c) => c.byClass("led").length === 1), keys.join(","));
  check("the Overview has the waiting, activity and agent cards and the systems",
    ["ov-waiting", "ov-activity", "ov-agent"].every((c) => ov.byClass(c).length === 1) && ov.byClass("ov-systems")[0]?.byClass("ov-card").length >= 3,
    ov && ov.byClass("ov-card").length);
  check("the Overview carries no style attribute", ov && ov.query((n) => n.getAttribute && n.getAttribute("style") !== null).length === 0);
}
check("the top nav is Overview then Plans, and the Overview is current", navLinks().slice(0, 2).map((a) => a.textContent).join(">") === "Overview>Plans" && navState().startsWith("Overview*,Plans,"), navState());
await go(`#/p/${enc(project)}/plans`);
await afterFetch();
check("#/p/<project>/plans renders the plans dashboard", main.byClass("overview-grid").length === 1 && main.byClass("plans-panel").length === 1, main.textContent.slice(0, 200));
check("the plans dashboard marks Plans in the top nav", navState().startsWith("Overview,Plans*,"), navState());
await go(`#/p/${enc(project)}/plans?status=closed`);
await afterFetch();
const showAll = main.byClass("filter-note")[0] ? main.byClass("filter-note")[0].byTag("a")[0] : null;
check("the status filter's Show all link stays on the plans list", showAll && (showAll.getAttribute("href") || "").endsWith(`/p/${enc(project)}/plans`), showAll && showAll.getAttribute("href"));
await go(`#/p/${enc(project)}/plan/${enc(plans[0])}`);
await afterFetch();
check("a plan page marks Plans in the top nav", navState().startsWith("Overview,Plans*,"), navState());

const scientificTable = dataTable({
  header: ["Run", "Score", "Remark", "Baseline"],
  rows: [["r-a12", "0.32", "Longer comments should wrap and grow the row.", "-1.9e-2"], ["r-b13", "—", "See the second figure.", "−2.5%"]],
  align: [null, "center", null, null],
});
const scientificHeader = scientificTable.byTag("th");
check("scientific tables keep native headers and short numeric columns", scientificTable.byTag("table").length === 1 &&
  scientificHeader.every((cell) => cell.getAttribute("scope") === "col") &&
  scientificHeader[0].getAttribute("data-column") === "compact" &&
  scientificHeader[2].getAttribute("data-column") === "text" &&
  scientificHeader[3].getAttribute("data-column") === "numeric");
check("an explicit Markdown alignment precedes numeric alignment", scientificHeader[1].getAttribute("align") === "center");

const proposed = decisions.find((d) => d.status === "proposed");
check("a proposed decision exists", proposed);
if (proposed) {
  await go(`#/p/${enc(project)}/decision/${enc(proposed.id)}`);
  const approve = buttonLike(main, "Approve");
  const reject = buttonLike(main, "Reject");
  check("decision page offers Approve and Reject", approve && reject && main.byClass("note-input").length === 1);
  const evil = `<script>alert("x")</script> & <img src=x onerror=1>`;
  main.byClass("note-input")[0].value = evil;
  approve.dispatch("click");
  await afterFetch();
  const panel = main.byClass("confirm-panel")[0];
  check("confirm panel opens before anything is written", panel && panel.textContent.includes(`Approve decision #${proposed.number}`), panel && panel.textContent);
  const diff = main.byClass("diff")[0];
  const diffText = diff ? diff.textContent : "";
  check("dry-run diff shows the status change", diffText.includes("+status: confirmed") && diffText.includes("+confirmed_by: user"), diffText);
  check("dry-run also shows the export file change", main.byClass("diff-path").some((n) => n.textContent.endsWith("decisions.jsonl")));
  check("note text in the diff is a text node, not markup", diffText.includes("<script>") && diff.byClass("add").every((n) => n.raw === null) && main.byTag("script").length === 0 && toHtml(main).includes("&lt;script&gt;"), diffText);
  check("Apply and Cancel are offered", buttonLike(panel, "Apply") && buttonLike(panel, "Cancel"));
  buttonLike(panel, "Cancel").dispatch("click");
  check("Cancel closes the panel", main.byClass("confirm-panel").length === 0);
  reject.dispatch("click");
  await afterFetch();
  check("Reject opens its own confirm", main.byClass("confirm-panel")[0].textContent.includes("Reject decision"));

  await go(`#/p/${enc(project)}/decisions?sel=${enc(proposed.id)}`);
  await afterFetch();
  check("decision preview carries the actions", main.byClass("decision-actions").length === 1);
  const handled = nav.view.keys.a();
  await afterFetch();
  check("key a opens the confirm and does not apply", handled === true && main.byClass("confirm-panel").length === 1);
  const stored = (await api(`${P}/decisions/${enc(proposed.id)}`)).data.decision;
  await go(`#/p/${enc(project)}/decision/${enc(proposed.id)}`);
  await afterFetch();
  const sections = main.byClass("block").map((n) => n.getAttribute("data-section"));
  check("decision page renders the four sections and the history", ["decided", "reason", "options", "lands", "history"].every((k) => sections.includes(k)) && stored.version === 1, sections.join(","));
  check("history lists the proposal", main.byClass("history-list")[0] && main.byClass("history-list")[0].textContent.includes("propose"));
  const decided = decisions.find((d) => d.status === "confirmed");
  if (decided) {
    await go(`#/p/${enc(project)}/decisions?sel=${enc(decided.id)}`);
    await afterFetch();
    check("a confirmed decision has no actions", main.byClass("decision-actions").length === 0 && nav.view.keys.a() === false);
  }
}

const openPlan = (await api(`${P}/plans`)).data.plans.find((p) => p.id === "PLAN-900C");
check("an open plan exists", openPlan);
if (openPlan) {
  await go(`#/p/${enc(project)}/plan/${enc(openPlan.id)}`);
  await afterFetch();
  const closeButton = buttonLike(main, "Close plan");
  check("plan page offers Close plan", closeButton);
  closeButton.dispatch("click");
  await afterFetch();
  const dialog = main.byClass("confirm-panel")[0];
  // Close can launch a second preview after the first refusal. Wait for its diff.
  const closeDeadline = Date.now() + 5000;
  while (!main.byClass("diff").length && Date.now() < closeDeadline) {
    await new Promise((resolve) => setTimeout(resolve, 20));
  }
  const forcedButton = dialog && buttonLike(dialog, "Close without final RES");
  check("unmet gates switch the button to Close without final RES", forcedButton && dialog.textContent.includes("LIFE.TRANSITION"), dialog && dialog.textContent);
  check("the forced button waits for a reason", forcedButton && forcedButton.hasAttribute("disabled"));
  const reason = dialog.byTag("textarea")[0];
  reason.value = "用户决定直接结项 <b>x</b>";
  reason.dispatch("input");
  check("a reason enables it", forcedButton && !forcedButton.hasAttribute("disabled"));
  const closeDiff = main.byClass("diff").map((n) => n.textContent).join("\n");
  check("the dry-run shows forced_close and the new decision", closeDiff.includes("+forced_close: true") && closeDiff.includes("+status: confirmed"), closeDiff);
  buttonLike(dialog, "Cancel").dispatch("click");
  check("Cancel closes the dialog", main.byClass("confirm-panel").length === 0);
}
// A plan with neither a methodology link nor the user's request is refused at the link gate,
// before the result gates; a forced close skips only the result gates, so none is offered.
const unlinkedPlan = (await api(`${P}/plans`)).data.plans.find((p) => p.id === "PLAN-900E");
check("an unlinked plan exists", unlinkedPlan);
if (unlinkedPlan) {
  await go(`#/p/${enc(project)}/plan/${enc(unlinkedPlan.id)}`);
  await afterFetch();
  const closeUnlinked = buttonLike(main, "Close plan");
  check("an unlinked plan offers Close plan", closeUnlinked);
  closeUnlinked.dispatch("click");
  await afterFetch();
  const refusal = main.byClass("confirm-panel")[0];
  check("an unlinked plan is refused with the link gate and no forced close", refusal && refusal.textContent.includes("LOOP.PLAN_UNLINKED") && !buttonLike(refusal, "Close without final RES"), refusal && refusal.textContent);
  buttonLike(refusal, "Cancel").dispatch("click");
}
const closedPlan = (await api(`${P}/plans`)).data.plans.find((p) => p.status === "closed");
if (closedPlan) {
  await go(`#/p/${enc(project)}/plan/${enc(closedPlan.id)}`);
  await afterFetch();
  check("a closed plan has no Close plan button", !buttonLike(main, "Close plan"));
}

const rendered = (await api(`${P}/ev`)).data.ev.find((e) => e.status === "rendered");
check("a rendered evidence page exists", rendered);
if (rendered) {
  await go(`#/p/${enc(project)}/ev/${enc(rendered.stem)}`);
  const inputs = main.byClass("cell-input");
  check("label table is editable", inputs.length >= 1 && main.byClass("label-editor").length === 1);
  check("evidence detail uses the same reader in full and preview", main.byClass("review-reader").length === 1);
  check("long label fields can wrap without inserting line breaks", inputs[0]?.tagName === "TEXTAREA");
  const markLabelled = buttonLike(main, "Save and mark labelled");
  check("mark-labelled waits for every cell", markLabelled && markLabelled.hasAttribute("disabled"));
  inputs[0].value = "跌落\n<b>严重</b>";
  inputs[0].dispatch("input");
  check("wrapped label inputs keep the existing one-line value", inputs[0].value === "跌落 <b>严重</b>");
  check("mark-labelled enables once filled", !markLabelled.hasAttribute("disabled"));
  buttonLike(main, "Save labels").dispatch("click");
  await afterFetch();
  const text = (main.byClass("diff")[0] || { textContent: "" }).textContent;
  check("label save previews the cell change", text.includes("跌落 <b>严重</b>") && main.byClass("diff")[0].byTag("b").length === 0, text);
}

// ---- result review: the panel on a first-read result --------------------------------------------------------
const { hasWorkInProgress } = await import("/research/revisit.js");
// the shim has no selector engine: a scope that answers the two queries hasWorkInProgress asks
const wip = () => hasWorkInProgress({ querySelector: () => main.byClass("confirm-panel")[0] || null, querySelectorAll: () => ["input", "textarea", "select"].flatMap((t) => main.byTag(t)) });
const reviewable = (await api(`${P}/todos`)).data.todos.find((t) => t.kind === "res-awaiting-review");
check("a first-read result awaits the user's review", reviewable && reviewable.owner === "user");
if (reviewable) {
  await go(`#/p/${enc(project)}/note/${enc(reviewable.stem)}`);
  await afterFetch();
  const pass = buttonLike(main, "Pass review");
  const back = buttonLike(main, "Return for revision");
  check("results use the shared image reader", main.byClass("review-reader").length === 1);
  check("the result page carries the review panel", main.byClass("res-review").length === 1 && pass && back && main.byClass("impact-select").length === 1 && main.byClass("remarks-input").length === 1);
  check("an untouched panel is not work in progress", !wip());
  back.dispatch("click");
  check("returning without remarks asks for them and opens nothing", main.byClass("confirm-panel").length === 0 && main.byClass("res-review")[0].textContent.includes("Say what to revise"));
  main.byClass("remarks-input")[0].value = "补 seed 数 <b>x</b>";
  check("typed remarks count as work in progress", wip());
  back.dispatch("click");
  await afterFetch();
  const returnDiff = (main.byClass("diff")[0] || { textContent: "" }).textContent;
  check("returning previews draft, the mark and the remark as text", returnDiff.includes("+status: draft") && returnDiff.includes("returned_on") && returnDiff.includes("补 seed 数 <b>x</b>") && main.byClass("diff")[0].byTag("b").length === 0, returnDiff);
  buttonLike(main, "Cancel").dispatch("click");
  check("Cancel closes the review confirm", main.byClass("confirm-panel").length === 0);
  pass.dispatch("click");
  await afterFetch();
  const passDiff = (main.byClass("diff")[0] || { textContent: "" }).textContent;
  check("passing previews confirmed and the reviewer", passDiff.includes("+status: confirmed") && passDiff.includes("+reviewed_by: user"), passDiff);
  buttonLike(main, "Cancel").dispatch("click");
}
{
  const noPanel = (fm) => actions.resReviewPanel({ project, post: async () => ({}) }, { type: "result", stem: "s", sha256: "x", frontmatter: fm });
  check("no review panel unless the result is first-read", ["draft", "confirmed", "superseded", "withdrawn"].every((status) => noPanel({ status }) === null) && noPanel({ status: "first-read" }) !== null);
  const withNa = actions.resReviewPanel({ project, post: async () => ({}) }, { type: "result", stem: "s", sha256: "x", frontmatter: { status: "first-read" }, labelsNotApplicable: [{ id: "EV-PLAN-001-2", reason: "no figure to read" }] });
  check("the review panel names evidence without labels and why", withNa.byClass("review-labels-na")[0].textContent.includes("EV-PLAN-001-2 — no figure to read") && noPanel({ status: "first-read" }).byClass("review-labels-na").length === 0);
}

// the optional second user column never gates "mark labelled"; the first one does
{
  const optionalColumnTable = { header: ["臂", "跌落", "恢复/提升"], valueColumns: [1, 2], rows: [{ key: "a", values: ["跌落", ""] }, { key: "b", values: ["未跌落", ""] }] };
  const editor = actions.evLabelEditor({ project, post: async () => ({}) }, { ev: { status: "rendered", stem: "x", sha256: "s", labelTable: optionalColumnTable } });
  const commit = buttonLike(editor, "Save and mark labelled");
  const firstColumn = editor.byClass("cell-input").filter((_, i) => i % 2 === 0);
  check("mark-labelled ignores an empty optional column", commit && !commit.hasAttribute("disabled"));
  firstColumn[1].value = "";
  firstColumn[1].dispatch("input");
  check("mark-labelled waits for an empty first-column cell", commit.hasAttribute("disabled"));
}

{
  const wideTable = { header: ["臂", "a", "b", "c", "d"], valueColumns: [1, 2, 3, 4], filledColumn: 1, rows: [{ key: "a", values: ["x", "", "", ""] }] };
  const editor = actions.evLabelEditor({ project, post: async () => ({}) }, { ev: { status: "rendered", stem: "x", sha256: "s", labelTable: wideTable } });
  const commit = buttonLike(editor, "Save and mark labelled");
  const inputs = editor.byClass("cell-input");
  check("every non-key column of a wide table is an input", inputs.length === 4);
  check("mark-labelled depends only on the filled column", commit && !commit.hasAttribute("disabled"));
  inputs[0].value = "";
  inputs[0].dispatch("input");
  check("mark-labelled waits for the filled column in a wide table", commit.hasAttribute("disabled"));
  inputs[0].value = "y";
  inputs[0].dispatch("input");
  check("mark-labelled ignores empty columns 2-4", !commit.hasAttribute("disabled"));
}

await go(`#/p/${enc(project)}/todos`);
await afterFetch();
check("TODO page has the add form and a tick on manual items", buttonLike(main, "Add TODO") && main.byClass("todo-tick").length >= 1);
buttonLike(main, "Add TODO").dispatch("click");
check("add form opens", !main.byClass("todo-add-form")[0].hasAttribute("hidden"));
{
  // Each kind is a remembered fold (ui.js rememberOpen): five or fewer start open.
  const groups = main.byClass("todo-group");
  check("every TODO kind group is a fold with its head as the summary", groups.length >= 1 &&
    groups.every((g) => g.tagName === "DETAILS" && g.children[0].tagName === "SUMMARY" && g.children[0].getAttribute("class") === "group-head"));
  check("a TODO kind group of five or fewer starts open", groups.filter((g) => g.byClass("todo").length <= 5).every((g) => g.hasAttribute("open")));
}
// ---- TODO detail pane: every kind shows the whole item and only the actions that exist ----------------------------
const todoList = (await api(`${P}/todos`)).data.todos;
const selHash = (t) => `#/p/${enc(project)}/todos?sel=${enc(t.id)}`;
const pane = () => main.byClass("preview-body")[0];
for (const t of todoList) {
  await go(selHash(t));
  await afterFetch();
  const text = pane() ? pane().textContent : "";
  const bare = t.kind === "deviation-open" ? t.ref : t.message;
  check(`TODO ${t.kind} ${t.ref}: pane names owner, kind, level and the message`, text.includes(bare) && text.includes(t.kind) && text.includes(t.owner) && (t.source === "manual" || text.includes(t.severity)), text.slice(0, 200));
  check(`TODO ${t.kind} ${t.ref}: the command is copyable`, !t.command || (pane().byClass("command").length === 1 && pane().byClass("command")[0].textContent.includes(t.command) && pane().byClass("command")[0].byTag("button").length === 1));
  const actionable = t.kind === "deviation-open" || t.source === "manual" || t.kind === "ev-unlabelled" || t.kind === "plan-draft-unadopted" || t.kind === "res-awaiting-review";
  check(`TODO ${t.kind} ${t.ref}: no action bar unless there is an action`, actionable || pane().byClass("todo-actions").length === 0);
  const row = main.byClass("todo").find((r) => r.getAttribute("data-id") === t.id);
  const rowLink = row && row.byClass("row-link")[0];
  check(`TODO ${t.kind} ${t.ref}: the row is a link to its selection`, rowLink && rowLink.tagName === "A" && new URLSearchParams((rowLink.getAttribute("href") || "").split("?")[1]).get("sel") === t.id, rowLink && rowLink.getAttribute("href"));
}
const longDeviation = todoList.find((t) => t.kind === "deviation-open" && t.message.endsWith("…"));
check("a deviation with long content exists", longDeviation);
if (longDeviation) {
  const full = (await api(`${P}/deviations/${enc(longDeviation.ref)}`)).data.deviation;
  await go(selHash(longDeviation));
  await afterFetch();
  const text = pane().textContent;
  const rowBlock = pane().byClass("deviation-row")[0];
  check("deviation pane renders the whole register row, untruncated", rowBlock && text.includes(full.content) && !text.includes("…"), text.slice(0, 300));
  check("deviation row shows id, date, experiment, impact, disposition, cards, status", ["ID", "Date", "Experiment", "Impact", "Disposition", "Related cards", "Status"].every((k) => rowBlock.byTag("dt").some((d) => d.textContent === k)));
  check("related cards are links", rowBlock.byClass("prose").some((n) => n.innerHTML.includes('href="#/p/')));
  const closeButton = buttonLike(pane(), "Close deviation");
  check("deviation pane offers Close deviation", closeButton);
  closeButton.dispatch("click");
  const area = pane().byTag("textarea")[0];
  check("the dialog prefills the current disposition", area && area.value === full.disposition && full.disposition !== "", area && area.value);
  area.value = "已处理 <b>x</b>";
  buttonLike(pane(), "Review change").dispatch("click");
  await afterFetch();
  const diffText = pane().byClass("diff").map((n) => n.textContent).join("\n");
  check("the dry run shows the new disposition as text and the closed marker", diffText.includes("已处理 <b>x</b>") && diffText.includes("关闭") && pane().byTag("b").length === 0, diffText);
  buttonLike(pane().byClass("confirm-panel")[1] || pane(), "Cancel").dispatch("click");
  check("Cancel leaves the dialog editable", !area.hasAttribute("disabled"));
  const copyCalls = [];
  navigator.clipboard.writeText = async (value) => copyCalls.push(value);
  const copyButtonNode = pane().byClass("command")[0].byTag("button")[0];
  copyButtonNode.dispatch("click");
  await new Promise((r) => setTimeout(r, 20));
  check("Copy writes the command to the clipboard", copyCalls[0] === longDeviation.command && copyButtonNode.getAttribute("data-done") === "true", copyCalls.join());
  navigator.clipboard.writeText = async () => { throw new Error("denied"); };
  let selected = null;
  window.getSelection = () => ({ removeAllRanges() {}, addRange(range) { selected = range; } });
  document.createRange = () => ({ selectNodeContents(node) { this.node = node; } });
  copyButtonNode.dispatch("click");
  await new Promise((r) => setTimeout(r, 20));
  check("a refused clipboard falls back to selecting the command", selected && selected.node && selected.node.tagName === "CODE" && copyButtonNode.byClass("copy-word")[0].textContent === "Press Ctrl+C");
  await go(`#/p/${enc(project)}/todo/${enc(longDeviation.id)}`);
  await afterFetch();
  const page = main.byClass("full-detail")[0];
  check("the full page of a TODO renders the same detail under an h1", page && main.byTag("h1")[0].textContent.includes(longDeviation.ref) && main.byClass("deviation-row").length === 1);
  buttonLike(main, "Close deviation").dispatch("click");
  main.byTag("textarea")[0].value = "已处理";
  buttonLike(main, "Review change").dispatch("click");
  await afterFetch();
  const apply = buttonLike(main.byClass("confirm-panel")[1], "Apply");
  check("Apply is offered after the review", apply && !apply.hasAttribute("disabled"));
  apply.dispatch("click");
  await afterFetch();
  await new Promise((r) => setTimeout(r, 100));
  const closed = (await api(`${P}/deviations/${enc(longDeviation.ref)}`)).data.deviation;
  check("applying closes the deviation through the write endpoint", closed.status === "closed" && closed.disposition.includes("已处理"), JSON.stringify(closed));
  check("the page refreshes to say the TODO is gone", main.textContent.includes("This TODO is gone"), main.textContent.slice(0, 200));
}
const draftTodo = todoList.find((t) => t.kind === "plan-draft-unadopted");
check("an unadopted-draft TODO exists", draftTodo);
if (draftTodo) {
  await go(selHash(draftTodo));
  await afterFetch();
  const adoptButton = buttonLike(pane(), "Adopt as plan");
  check("draft TODO offers Adopt as plan and a link to the note", adoptButton && pane().byTag("a").some((a) => (a.getAttribute("href") || "").includes(enc(draftTodo.stem))));
  check("the next free id travels with the TODO", /^[A-Za-z]+-\d+$/.test(draftTodo.suggestedId || "") && draftTodo.suggestedTitle, JSON.stringify(draftTodo));
  adoptButton.dispatch("click");
  const field = (name) => pane().byTag("input").find((i) => i.getAttribute("name") === name);
  const read = (input) => input.value ?? input.getAttribute("value");
  check("the dialog prefills the id and the title", field("id") && read(field("id")) === draftTodo.suggestedId && read(field("title")) === draftTodo.suggestedTitle, pane().textContent);
  field("id").value = "PLAN-950";
  field("title").value = "草稿 <b>x</b>";
  buttonLike(pane(), "Review change").dispatch("click");
  await afterFetch();
  const adoptDiff = pane().byClass("diff").map((n) => n.textContent).join("\n");
  check("the dry run shows the new frontmatter as text", adoptDiff.includes('+id: "PLAN-950"') && adoptDiff.includes("草稿 <b>x</b>") && pane().byTag("b").length === 0, adoptDiff);
  check("the dry run names the move", pane().textContent.includes("Moves") && pane().textContent.includes("PLAN-950--"), pane().textContent);
  check("the dry run lists the template sections the draft lacks", pane().textContent.includes("Sections the plan template has") && pane().textContent.includes("3. What to test"), pane().textContent);
  check("the dry run changed nothing", (await api(`${P}/plans`)).data.plans.every((p) => p.id !== "PLAN-950"));
  buttonLike(pane().byClass("confirm-panel")[1], "Cancel").dispatch("click");
  check("Cancel leaves the dialog editable", !field("id").hasAttribute("disabled"));
  buttonLike(pane(), "Review change").dispatch("click");
  await afterFetch();
  const adoptApply = buttonLike(pane().byClass("confirm-panel")[1], "Apply");
  check("Apply is offered after the review", adoptApply && !adoptApply.hasAttribute("disabled"));
  adoptApply.dispatch("click");
  await afterFetch();
  await new Promise((r) => setTimeout(r, 100));
  const adopted = (await api(`${P}/plans`)).data.plans.find((p) => p.id === "PLAN-950");
  check("applying adopts the draft through the write endpoint", adopted && adopted.title === "草稿 <b>x</b>", JSON.stringify(adopted));
  const left = (await api(`${P}/todos`)).data.todos.filter((t) => t.kind === "plan-draft-unadopted");
  check("the draft TODO is gone afterwards", left.length === 0, JSON.stringify(left));
}
const proposedTodo = todoList.find((t) => t.kind === "decision-proposed");
check("a proposed-decision TODO exists", proposedTodo);
if (proposedTodo) {
  await go(selHash(proposedTodo));
  await afterFetch();
  check("decision TODO offers Approve and Reject and a link to the decision", buttonLike(pane(), "Approve") && buttonLike(pane(), "Reject") && pane().byTag("a").some((a) => (a.getAttribute("href") || "") === `#/p/${enc(project)}/decision/${enc(proposedTodo.ref)}`));
  buttonLike(pane(), "Reject").dispatch("click");
  await afterFetch();
  check("Reject from the TODO pane opens the confirm", pane().byClass("confirm-panel")[0].textContent.includes("Reject decision"));
}
const labelTodo = todoList.find((t) => t.kind === "ev-unlabelled");
if (labelTodo) {
  await go(selHash(labelTodo));
  await afterFetch();
  const editor = pane().byTag("a").find((a) => a.textContent.includes("label editor"));
  check("ev TODO links to the label editor of the page", editor && editor.getAttribute("href") === `#/p/${enc(project)}/ev/${enc(labelTodo.ref)}`);
}
const manualTodo = todoList.find((t) => t.source === "manual");
if (manualTodo) {
  await go(selHash(manualTodo));
  await afterFetch();
  check("manual TODO offers Mark done", buttonLike(pane(), "Mark done"));
  check("a stored manual TODO carries its row version", Number.isInteger(manualTodo.version) && manualTodo.version >= 1, JSON.stringify(manualTodo));
  check("manual TODO offers Drop", buttonLike(pane(), "Drop"));
  buttonLike(pane(), "Drop").dispatch("click");
  const dropReason = pane().byClass("reason-input")[0];
  check("Drop opens a reason box and says it is final", dropReason && pane().textContent.includes("Dropping is final"), pane().textContent);
  buttonLike(pane(), "Review change").dispatch("click");
  check("an empty reason is not sent", pane().byClass("confirm-panel").length === 1 && pane().textContent.includes("Say why it is dropped first"), pane().textContent);
  dropReason.value = "no longer needed <b>x</b>";
  buttonLike(pane(), "Review change").dispatch("click");
  await afterFetch();
  const dropPanel = pane().byClass("confirm-panel")[1];
  check("the dry run names the TODO and shows the reason as text", dropPanel && dropPanel.textContent.includes(`Drop TODO ${manualTodo.id}`) && pane().byClass("diff").map((n) => n.textContent).join("\n").includes("+drop_reason: no longer needed <b>x</b>") && pane().byTag("b").length === 0, pane().textContent);
  const stillOpen = (await api(`${P}/todos`)).data.todos.find((t) => t.id === manualTodo.id);
  check("the dry run changed nothing", stillOpen && stillOpen.state === "open" && stillOpen.version === manualTodo.version, JSON.stringify(stillOpen));
  check("Apply is offered after the review", buttonLike(dropPanel, "Apply") && !buttonLike(dropPanel, "Apply").hasAttribute("disabled"));
  buttonLike(dropPanel, "Cancel").dispatch("click");
  check("Cancel leaves the reason editable", !dropReason.hasAttribute("disabled"));
}
await go(`#/p/${enc(project)}/todos?sel=${enc("derived:deviation-open:D-99")}`);
await afterFetch();
check("a selection that no longer exists falls back instead of showing an error", main.byClass("error-box").length === 0);

await go(`#/p/${enc(project)}/plans`);
await afterFetch();
check("the plans page Waiting panel has Add TODO and ticks", main.byClass("waiting-panel")[0] && buttonLike(main.byClass("waiting-panel")[0], "Add TODO") && main.byClass("waiting-panel")[0].byClass("todo-tick").length >= 1);

// ---- plan rail: tab bodies, "Waiting on you", failing-check notice (the plan payloads are faked) ----
const fakes = { bundle: null, show: null };
const fetchUnfaked = globalThis.fetch;
globalThis.fetch = async (url, options) => {
  const response = await fetchUnfaked(url, options);
  const kind = /\/plans\/[^/?]+\/bundle(\?|$)/.test(String(url)) ? "bundle" : /\/plans\/[^/?]+(\?|$)/.test(String(url)) ? "show" : null;
  if (!kind || !fakes[kind]) return response;
  const body = await response.json();
  fakes[kind](body.data);
  return { ok: true, status: 200, json: async () => body };
};
const railPlan = plans[0];
const readyGates = (data) => {
  data.gates = { next: [{ to: "running", ok: true, unmet: [] }, { to: "withdrawn", ok: true, unmet: [] }], currentUnmet: [] };
};
const userItem = { id: "T-9", kind: "manual", owner: "user", severity: "info", message: "do the user thing", ref: "T-9", action: null, command: null, state: "open", version: 1 };
const agentItem = { id: "d1", kind: "deviation-open", owner: "agent", severity: "warn", message: "agent chore", ref: "D-1", action: null, command: null };
const failFinding = { level: "FAIL", code: "EV.PARSE", where: "evidence/x.md", message: "cannot parse the page" };
const rail = () => main.byClass("rail")[0];
const railText = () => (rail() ? rail().textContent : "");
const loadRail = async (patchBundle, patchShow = readyGates) => {
  fakes.bundle = patchBundle;
  fakes.show = patchShow;
  await go(`#/p/${enc(project)}/plan/${enc(railPlan)}`);
  await afterFetch();
};
const fixtureRailData = {
  openItems: [userItem, agentItem],
  deviations: [],
  findings: { fail: 1, warn: 0, items: [failFinding] },
};
await loadRail((data) => {
  data.runs = [{ id: "RUN-1", topic: "a run topic", status: "done", citedBy: ["x"], result: "r" }];
  data.analysisDocs = [{ title: "An analysis", oneLine: "o", linkedRuns: ["RUN-1"] }];
  data.analyses = [{ id: "AN-0001", stem: "Analysis--Toy", title: "A toy synthesis", status: null, results: ["RES-PLAN-001A"], path: "p" }];
  data.related = [{ type: "note", stem: "rel-note", title: "A related note", status: "ok", oneLine: "l" }];
  Object.assign(data, fixtureRailData);
});
check("the plan rail renders", rail(), main.textContent);
const lightRow = () => rail().byClass("plan-lights")[0];
const lightCells = () => lightRow().byClass("ann-cell");
const lightCell = (key) => lightCells().find((cell) => cell.getAttribute("data-key") === key);
const lightCount = (key) => Number(lightCell(key).byClass("ann-count")[0].textContent);
const fixtureMine = fixtureRailData.openItems.filter((item) => item.owner === "user");
const fixtureFails = fixtureRailData.findings.items.filter((finding) => finding.level === "FAIL");
const fixtureWarns = fixtureRailData.findings.items.filter((finding) => finding.level === "WARN");
const fixtureIssueCount = fixtureRailData.openItems.length + fixtureRailData.deviations.length;
check("plan status lights have the four cells in order", lightCells().map((cell) => cell.getAttribute("data-key")).join(",") === "waiting,gate,checks,issues");
check("plan light tones and counts match the plan data",
  lightCell("waiting").getAttribute("data-tone") === (fixtureMine.length ? "warn" : "off") && lightCount("waiting") === fixtureMine.length &&
  lightCell("gate").getAttribute("data-tone") === (fixtureFails.length ? "warn" : "ok") && lightCount("gate") === 0 &&
  lightCell("checks").getAttribute("data-tone") === (fixtureFails.length ? "bad" : fixtureWarns.length ? "warn" : "off") &&
  lightCount("checks") === fixtureFails.length + fixtureWarns.length &&
  lightCell("issues").getAttribute("data-tone") === (fixtureIssueCount ? "info" : "off") && lightCount("issues") === fixtureIssueCount,
  lightCells().map((cell) => `${cell.getAttribute("data-key")}:${cell.getAttribute("data-tone")}/${cell.byClass("ann-count")[0].textContent}`).join(" "));
check("lights are buttons only when their targets exist",
  lightCell("waiting").tagName === "BUTTON" && lightCell("gate").tagName === "BUTTON" &&
  lightCell("checks").tagName === "BUTTON" && lightCell("issues").tagName === "BUTTON");
lightCell("checks").dispatch("click");
const issuesTab = main.byClass("tab").find((tab) => tab.getAttribute("id") === "tab-issues");
check("the Checks light opens the Issues tab", issuesTab && issuesTab.getAttribute("aria-selected") === "true", issuesTab && issuesTab.getAttribute("aria-selected"));
let railHasInlineStyle = false;
walk(rail(), (node) => { if (node.nodeType === 1 && node.hasAttribute("style")) railHasInlineStyle = true; });
check("the plan rail contains no inline style attributes", !railHasInlineStyle);
const bodies = {};
for (const tab of main.byClass("tab")) {
  tab.dispatch("click");
  bodies[tab.textContent.trim().split(" ")[0]] = main.byClass("rail-body")[0].textContent;
}
check("no rail tab body shows [object", Object.keys(bodies).length >= 6 && Object.values(bodies).every((t) => !t.includes("[object")), JSON.stringify(bodies));
check("Runs, Related and Issues tabs list their rows", bodies.Runs.includes("a run topic") && bodies.Runs.includes("An analysis") && bodies.Related.includes("A related note") && bodies.Issues.includes("agent chore") && bodies.Issues.includes("cannot parse the page"), JSON.stringify(bodies));
check("the Analyses tab follows Results and counts and lists the plan's analyses",
  main.byClass("tab").map((tab) => tab.getAttribute("id")).join(",").includes("tab-results,tab-analyses,tab-exec") &&
  main.byClass("tab").find((tab) => tab.getAttribute("id") === "tab-analyses").textContent.trim() === "Analyses 1" &&
  bodies.Analyses.includes("AN-0001 A toy synthesis") && bodies.Analyses.includes("RES-PLAN-001A"), JSON.stringify(bodies.Analyses));
const waiting = main.byClass("rail-waiting")[0];
check("Waiting on you lists the user's open items only", waiting && waiting.textContent.includes("Waiting on you") && waiting.textContent.includes("do the user thing") && !waiting.textContent.includes("agent chore"), waiting && waiting.textContent);
check("Waiting on you carries a count", waiting && waiting.byClass("count")[0].textContent === "1");
check("a manual item in Waiting on you can be ticked", waiting.byClass("todo-tick").length === 1);
check("Waiting on you sits above Next step", railText().indexOf("Waiting on you") >= 0 && railText().indexOf("Waiting on you") < railText().indexOf("Next step"));
check("a FAIL finding raises a notice", rail().textContent.includes("1 failing check on this plan's notes") && rail().byClass("notice").length >= 1, railText());
check("an ok gate reads ready, but N failing", railText().includes("ready, but 1 failing check") && !/ready(?!,)/.test(railText().replace("ready, but", "")), railText());
const showIssues = buttonLike(rail().byClass("next-step")[0], "Issues");
check("the notice offers a way to the Issues tab", showIssues);
if (showIssues) {
  showIssues.dispatch("click");
  check("it activates the Issues tab", main.byClass("tab").find((t) => t.getAttribute("aria-selected") === "true").textContent.includes("Issues"));
}

await loadRail((data) => {
  data.openItems = [agentItem];
  data.deviations = [];
  data.findings = { fail: 0, warn: 1, items: [{ ...failFinding, level: "WARN" }] };
}, (data) => {
  data.gates = { next: [{ to: "running", ok: true, unmet: [] }, { to: "withdrawn", ok: true, unmet: [] }], currentUnmet: [] };
});
check("no user item: no Waiting on you block", main.byClass("rail-waiting").length === 0 && !railText().includes("Waiting on you"), railText());
check("no user item: the rail shows no stray null", !rail().childNodes.some((n) => n.nodeType === 3 && n.textContent === "null"), railText());
check("a WARN finding is not a failing check", !railText().includes("failing check") && railText().includes("ready") && !railText().includes("ready, but"), railText());
check("empty waiting target is not a button", lightCell("waiting").tagName === "DIV" && lightCell("waiting").getAttribute("data-tone") === "off" && lightCount("waiting") === 0);
await loadRail((data) => {
  data.openItems = [agentItem];
  data.deviations = [];
  data.findings = { fail: 0, warn: 1, items: [{ ...failFinding, level: "WARN" }] };
}, (data) => {
  data.gates = { next: [{ to: "running", ok: false, unmet: [{ code: "LIFE.TRANSITION", message: "blocked" }] }], currentUnmet: [] };
});
check("blocked next gate is amber and counts unmet requirements", lightCell("gate").getAttribute("data-tone") === "warn" && lightCount("gate") === 1);
check("WARN findings make Checks amber", lightCell("checks").getAttribute("data-tone") === "warn" && lightCount("checks") === 1);
await loadRail((data) => {
  data.openItems = [];
  data.deviations = [];
  data.findings = { fail: 0, warn: 0, items: [] };
}, (data) => {
  data.gates = { next: [{ to: "running", ok: true, unmet: [] }], currentUnmet: [{ code: "LIFE.PAST", message: "past gate" }] };
});
check("past-gate unmet requirements make the gate light red", lightCell("gate").getAttribute("data-tone") === "bad" && lightCount("gate") === 1);
await loadRail((data) => {
  data.openItems = [];
  data.deviations = [];
  data.findings = { fail: 0, warn: 0, items: [] };
}, (data) => {
  data.gates = { next: [{ to: "withdrawn", ok: true, unmet: [] }], currentUnmet: [] };
});
check("no forward gate leaves its light off", lightCell("gate").getAttribute("data-tone") === "off" && lightCount("gate") === 0);
fakes.bundle = null;
fakes.show = null;

const words = (code, extra = {}) => actions.errorPanel({ code, message: `m-${code}`, remediation: `r-${code}`, details: {}, ...extra }, { retry() {} }).textContent;
check("CAS_MISMATCH wording", words("CAS_MISMATCH").includes("This note changed since you opened it. Reload to see the new version."));
check("FILE_BUSY wording", words("FILE_BUSY").includes("The file is open in another program (sync client?). Try again in a moment."));
check("GATE_FAILED shows message, remediation and gates", ["m-GATE_FAILED", "r-GATE_FAILED", "EV.X"].every((t) => words("GATE_FAILED", { details: { gates: [{ code: "EV.X", message: "g" }] } }).includes(t)));
check("USER_ONLY shows message and remediation", words("USER_ONLY").includes("m-USER_ONLY") && words("USER_ONLY").includes("r-USER_ONLY"));
const countdown = actions.errorPanel({ code: "RECENTLY_MODIFIED", message: "x", details: { retryAfterMs: 600 } }, { retry() {} });
const retry = buttonLike(countdown, "Retry");
check("RECENTLY_MODIFIED disables Retry with a countdown", retry.hasAttribute("disabled") && countdown.textContent.includes("Retry in"));
await new Promise((r) => setTimeout(r, 900));
check("Retry enables itself after retryAfterMs", !retry.hasAttribute("disabled"));
const shown = actions.toast("Decision #9 approved", { journal: "/data/journal/x.orig" });
check("toast names the action and the journal path", shown.textContent.includes("Decision #9 approved") && shown.textContent.includes("/data/journal/x.orig"));

{
// ---- the Settings page: routes, sidebar, search, and every control in its section ---------------------
// User layout state is shared across tabs and saved through the same local API.
await go(`#/p/${enc(project)}/plans`);
const settingsButton = dom.ids.settingsButton;
settingsButton.dispatch("click");
check("the top-bar button opens Settings at the section last shown", dom.location.hash.startsWith("#/settings/project/overview"), dom.location.hash);
await go("#/settings/personal/general");
const settingsRoot = main.query((n) => n.getAttribute("id") === "settingsPage")[0];
const sectionOf = (id) => settingsRoot.query((n) => n.getAttribute("id") === `settings-${id}`)[0];
const named = (root, name) => root.query((n) => n.getAttribute("name") === name);
const byId = (id) => settingsRoot.query((n) => n.getAttribute("id") === id)[0];
const navEl = () => settingsRoot.byTag("nav")[0];
const links = () => navEl().byTag("a");
const linkIds = () => links().map((a) => a.getAttribute("data-section")).join(",");
const currentLink = () => links().filter((a) => a.getAttribute("aria-current") === "page").map((a) => a.getAttribute("data-section")).join(",");
const shownSections = () => settingsRoot.byClass("settings-section").filter((n) => !n.hasAttribute("hidden")).map((n) => n.getAttribute("data-section")).join(",");
const waitFor = async (predicate) => {
  for (let i = 0; i < 300 && !predicate(); i++) await new Promise((r) => setTimeout(r, 10));
  return predicate();
};
const open = async (group, section, query = "") => { await go(`#/settings/${group}/${section}${query}`); };
const ALL = "general,appearance,typography,avatars,defaults,overview,documents,templates,agents,sources,semantic-search,backup,custom-css,about";
check("the sidebar lists every section in the scope groups", linkIds() === ALL &&
  navEl().byTag("h3").map((n) => n.textContent).join("|") === `个人 Personal|项目 Project — ${(await api("/projects")).data.projects[0].name}|集成 Integrations|高级 / 关于 Advanced / About`,
  `${linkIds()} ${navEl().byTag("h3").map((n) => n.textContent).join("|")}`);
check("only General shows, marked current", shownSections() === "general" && currentLink() === "general" &&
  settingsButton.getAttribute("aria-current") === "page", `${shownSections()} ${currentLink()}`);
check("the page has a heading and each section its own", settingsRoot.byTag("h1").length === 1 &&
  ALL.split(",").every((id) => sectionOf(id).byTag("h2").length === 1 && sectionOf(id).byClass("settings-scope-badge").length >= 1));
await go("#/settings");
check("#/settings is General", dom.location.hash === "#/settings/personal/general" && shownSections() === "general", dom.location.hash);
await go("#/settings/personal/nope");
check("an unknown section falls back to its group's first", dom.location.hash === "#/settings/personal/general", dom.location.hash);
await open("personal", "appearance");
check("a deep link opens its section", shownSections() === "appearance" && currentLink() === "appearance" && byId("settingsPicker").value === "appearance");
const picker = byId("settingsPicker");
check("the narrow-screen picker offers every section", picker.byTag("option").map((o) => o.getAttribute("value")).join(",") === ALL);
picker.value = "backup";
picker.dispatch("change");
check("choosing in the picker navigates", dom.location.hash === "#/settings/integrations/backup", dom.location.hash);
await go(dom.location.hash);

const search = byId("settingsSearch");
const type = (value) => { search.value = value; search.dispatch("input"); };
type("font");
check("search keeps the sections that hold a match", linkIds().split(",").includes("typography") && !linkIds().split(",").includes("backup"), linkIds());
type("密钥");
check("search reads the Chinese strings in the mixed language", linkIds() === "semantic-search", linkIds());
type("zzz-nothing");
check("search says when nothing matches", links().length === 0 && navEl().textContent.includes("No settings match"));
type("");
check("clearing the search restores the sidebar", linkIds() === ALL);

check("General holds the language and the home layout", named(sectionOf("general"), "language").length === 1 && named(sectionOf("general"), "home_layout").length === 1);
check("Appearance holds mode, density and the theme editor", named(sectionOf("appearance"), "theme").length === 1 &&
  named(sectionOf("appearance"), "density").length === 1 && sectionOf("appearance").byClass("theme-preset").length === 7 &&
  sectionOf("appearance").byClass("theme-json").length === 1 && sectionOf("appearance").byClass("theme-css").length === 0);
{
  // Export copies the bundle through ui.js copyText and says that it copied.
  const exported = [];
  navigator.clipboard.writeText = async (value) => { exported.push(value); };
  buttonLike(sectionOf("appearance"), "Export").dispatch("click");
  const status = () => sectionOf("appearance").query((n) => n.getAttribute("role") === "status" && !n.hasAttribute("hidden") && /Exported|导出/.test(n.textContent))[0];
  check("Export copies the theme bundle and says so", await waitFor(() => exported.length === 1 && status()) &&
    JSON.parse(exported[0]).kind === "expnote-theme" && /copied|复制/.test(status().textContent) && !/Ctrl\+C/.test(status().textContent), status()?.textContent);
}
check("Typography is the fonts and sizes", ["ui_font", "code_font", "ui_font_size", "prose_font_size"].every((name) => named(sectionOf("typography"), name).length === 1) &&
  sectionOf("typography").textContent.includes("KaTeX"));
check("Custom CSS holds the CSS editor", sectionOf("custom-css").byClass("theme-css").length === 1 &&
  sectionOf("custom-css").query((n) => n.getAttribute("id") === "theme-css-enabled").length === 1);
await open("personal", "avatars");
check("Avatars lists the user and agent rows", sectionOf("avatars").byClass("avatar-setting").length >= 1 &&
  sectionOf("avatars").query((n) => n.getAttribute("data-avatar-row") === "user").length === 1);
await open("personal", "defaults");
check("Defaults holds the all-project switches and templates", await waitFor(() => sectionOf("defaults").byTag("table").length === 1 && byId("global-template-markdown")) &&
  !byId("global-template-source"), sectionOf("defaults").textContent.slice(0, 200));
await open("project", "documents");
check("Project Documents holds this project's switches", await waitFor(() => sectionOf("documents").byTag("table").length === 1) &&
  sectionOf("documents").byTag("select").length === 10);
await open("project", "overview");
check("a project section keeps the project in its link", links().find((a) => a.getAttribute("data-section") === "overview").getAttribute("href") === `#/settings/project/overview?project=${enc(project)}`);
const row = (section, id) => sectionOf(section).query((n) => n.getAttribute("data-row") === id)[0];
check("Overview shows values with the command that changes them", await waitFor(() => row("overview", "vaultRoot")) &&
  row("overview", "vaultRoot").textContent.includes(`expnote project rebind ${project} --vault-root`) &&
  row("overview", "quietWindowSeconds").textContent.includes("projects.toml") &&
  buttonLike(row("overview", "vaultRoot"), "Copy") !== undefined);
check("every section header says where it is stored", ALL.split(",").filter((id) => !["semantic-search", "about"].includes(id))
  .every((id) => sectionOf(id).byClass("settings-stored")[0].textContent.includes("Stored in:")),
  ALL.split(",").map((id) => `${id}=${sectionOf(id).byClass("settings-stored")[0].textContent}`).join(" ; "));
check("Agents, Sources, Semantic search and About are read-only rows",
  row("agents", "signatures") && row("sources", "mediaRoots") && row("semantic-search", "keyPresent") &&
  row("about", "version") && row("about", "diagnostics").textContent.includes("expnote doctor") &&
  ["agents", "sources", "semantic-search"].every((id) => sectionOf(id).byTag("select").length === 0 && sectionOf(id).byTag("input").length === 0));
await open("integrations", "backup");
check("Backup has its form", await waitFor(() => sectionOf("backup").byTag("form").length === 1));
localStorage.setItem("expnote.research.evView", "\"figures\"");
localStorage.setItem("expnote.lang", "mixed");
await open("advanced", "about");
buttonLike(sectionOf("about"), "Reset view state").dispatch("click");
check("Reset view state clears view keys, not the language", localStorage.getItem("expnote.research.evView") === null && localStorage.getItem("expnote.lang") === "mixed");

// ---- project templates: preview, save, restore, and the unsaved-draft guard ----------------------------
let confirms = [];
const answer = async (value, run) => {
  const before = window.confirm;
  window.confirm = (message) => { confirms.push(message); return value; };
  try { return await run(); } finally { window.confirm = before; }
};
const unloadBlocked = () => {
  let blocked = false;
  dom.fireWindow("beforeunload", { preventDefault() { blocked = true; } });
  return blocked;
};
await open("project", "templates");
const templates = sectionOf("templates");
const templateControl = (id) => templates.query((n) => n.getAttribute("id") === id)[0];
check("Template editor loads Markdown", await waitFor(() => templateControl("template-markdown")) && templateControl("template-source"));
check("Project Templates says which template new documents use, and links to the shared ones",
  templates.byClass("template-inherit")[0].textContent.includes("all projects") &&
  templates.byClass("template-inherit")[0].byTag("a")[0].getAttribute("href") === "#/settings/personal/defaults");
let markdown = templateControl("template-markdown");
const loaded = markdown.value;
markdown.value += "\n## Settings smoke test\n";
markdown.dispatch("input");
buttonLike(templates, "Preview example").dispatch("click");
check("Preview uses the draft and renders Markdown", await waitFor(() =>
  templates.byClass("template-preview")[0]?.textContent.includes("Settings smoke test")));
check("an unsaved template blocks closing the tab", unloadBlocked());
confirms = [];
await answer(false, () => go("#/settings/personal/general"));
check("switching sections with an unsaved template asks, and declining stays", confirms.length === 1 &&
  dom.location.hash.startsWith("#/settings/project/templates") && shownSections() === "templates" &&
  templateControl("template-markdown").value.includes("Settings smoke test"), `${confirms.length} ${dom.location.hash}`);
confirms = [];
await answer(false, () => go(`#/p/${enc(project)}/plans`));
check("leaving the page with an unsaved template asks, and declining stays", confirms.length === 1 &&
  dom.location.hash.startsWith("#/settings/project/templates") &&
  main.query((n) => n.getAttribute("id") === "settingsPage").length === 1, dom.location.hash);
await answer(true, () => go("#/settings/personal/general"));
check("accepting moves on", shownSections() === "general" && !unloadBlocked(), shownSections());
await open("project", "templates");
check("the discarded draft is gone", await waitFor(() => templateControl("template-markdown")?.value === loaded));
markdown = templateControl("template-markdown");
markdown.value += "\n## Settings smoke test\n";
markdown.dispatch("input");
templates.byClass("template-form")[0].dispatch("submit");
check("Save template persists from Settings", await waitFor(() => templates.textContent.includes("Template saved.")));
check("Saved Markdown is editable", templateControl("template-markdown").value.includes("Settings smoke test"));
const firstSave = templateControl("template-markdown").value;
markdown = templateControl("template-markdown");
markdown.value += "\n## Second save\n";
markdown.dispatch("input");
templates.byClass("template-form")[0].dispatch("submit");
check("a second save persists", await waitFor(() => templateControl("template-markdown")?.value.includes("Second save") &&
  buttonLike(templates, "Restore previous").getAttribute("disabled") === null));
buttonLike(templates, "Restore previous").dispatch("click");
check("Restore previous puts the earlier text back", await waitFor(() => templateControl("template-markdown").value === firstSave));

// ---- Appearance, Typography and home layout apply and save at once --------------------------------------
{
  await open("personal", "appearance");
  const input = (name) => named(settingsRoot, name)[0];
  const root = document.documentElement;
  const writes = [];
  const realFetch_ = globalThis.fetch;
  let failWrites = false;
  globalThis.fetch = (url, options) => {
    if (url === "/api/research/layout" && options?.method === "POST") {
      writes.push(JSON.parse(options.body));
      if (failWrites) return Promise.resolve(new Response(JSON.stringify({ ok: false, error: { message: "Test save failed." } }), { status: 503 }));
    }
    return realFetch_(url, options);
  };
  const set = (key, value, type) => {
    const control = input(key);
    control.value = String(value);
    control.dispatch(type || (control.tagName === "SELECT" ? "change" : "change"));
  };
  const current = async () => (await api("/layout")).data.settings;
  const savedAs = async (key, value) => {
    for (let i = 0; i < 200 && (await current())[key] !== value; i++) await new Promise((r) => setTimeout(r, 10));
    await new Promise((r) => setTimeout(r, 30));
    return (await current())[key] === value;
  };
  set("theme", "dark");
  check("Mode applies at once and is saved by itself", root.getAttribute("data-theme") === "dark" &&
    await savedAs("theme", "dark") && writes.length === 1 && writes[0].theme === "dark" && Object.keys(writes[0]).length === 7, JSON.stringify(writes));
  check("a brief Saved shows in its section", sectionOf("appearance").byClass("settings-saved")[0].textContent.endsWith("Saved.") &&
    sectionOf("typography").byClass("settings-saved")[0].textContent === "");
  set("density", "compact");
  check("density is one write", await savedAs("density", "compact") && writes.length === 2 && root.getAttribute("data-density") === "compact");
  check("Appearance has no layout Save button", !sectionOf("appearance").byClass("appearance-controls")[0].byTag("button")
    .some((b) => b.textContent === "Save" || b.textContent === "Cancel"));
  await open("personal", "typography");
  check("Typography says it is the only font control", sectionOf("typography").textContent.includes("唯一的字体设置") &&
    input("ui_font").byTag("option")[0].textContent.startsWith("Theme default") &&
    input("code_font").byTag("option")[0].textContent.startsWith("Theme default"));
  set("ui_font_size", 20, "input");
  check("a moving slider previews without writing", root.style.getPropertyValue("--ui-font-size") === "20px" && writes.length === 2);
  set("ui_font_size", 20, "change");
  check("releasing it writes once", await savedAs("ui_font_size", 20) && writes.length === 3, String(writes.length));
  set("ui_font", "source-han");
  set("code_font", "system");
  check("fonts apply at once, one write each", await savedAs("code_font", "system") && (await current()).ui_font === "source-han" &&
    writes.length === 5 && root.getAttribute("data-ui-font") === "source-han" && root.getAttribute("data-code-font") === "system");
  await open("personal", "general");
  set("home_layout", "single-column");
  check("home layout is saved from General", await savedAs("home_layout", "single-column") && writes.length === 6);
  failWrites = true;
  set("home_layout", "task-first");
  await waitFor(() => settingsRoot.textContent.includes("Test save failed."));
  check("a failed write says so and shows the saved value again", input("home_layout").value === "single-column" &&
    (await current()).home_layout === "single-column");
  await open("personal", "avatars");
  failWrites = false;
  await open("personal", "typography");
  buttonLike(sectionOf("typography"), "Restore defaults").dispatch("click");
  check("Typography's Restore defaults writes its keys once, and no other section's", await savedAs("ui_font_size", 15) &&
    writes.length === 8 && (await current()).ui_font === "default" && (await current()).code_font === "jetbrains" &&
    (await current()).density === "compact" && (await current()).home_layout === "single-column", String(writes.length));
  globalThis.fetch = realFetch_;
  await go(`#/p/${enc(project)}/plans`);
  check("the saved home layout reaches the plans dashboard, without asking",
    main.query((n) => n.hasAttribute("data-home-layout"))[0]?.getAttribute("data-home-layout") === "single-column" &&
    settingsButton.getAttribute("aria-current") === null);

  // ---- Theme: presets, per-mode tokens, saved through POST /theme ----------------------------
  await open("personal", "appearance");
  const themePane = sectionOf("appearance");
  const savedTheme = async () => (await api("/theme")).data;
  check("Theme lists the seven presets with cockpit selected",
    themePane.byClass("theme-preset").map((b) => b.getAttribute("data-preset-id")).join(",") === "cockpit,paper,slate,high-contrast,qinglv,qianjiang,gongbi" &&
    themePane.byClass("theme-preset")[4].byClass("theme-preset-name")[0].textContent === "青绿 qinglv" &&
    themePane.byClass("theme-preset")[0].getAttribute("aria-checked") === "true");
  check("Theme edits Light and Dark tokens separately",
    themePane.byClass("theme-modes")[0].byTag("button").length === 2 && themePane.byClass("theme-row").length >= 30 &&
    themePane.byClass("theme-modes")[0].textContent.includes("Edit colors for:"));
  const modesPressed = () => themePane.byClass("theme-modes")[0].byClass("segmented")[0].byTag("button")
    .map((b) => b.getAttribute("aria-pressed")).join();
  check("the mode being edited shows as selected", ["true,false", "false,true"].includes(modesPressed()));
  check("the theme editor is colors and shape: no font rows", themePane.textContent.includes("Colors and shape") &&
    themePane.query((n) => String(n.getAttribute("data-token")).startsWith("font-")).length === 0);
  themePane.byClass("theme-modes")[0].byTag("button")[1].dispatch("click");
  check("choosing Dark moves the selection", modesPressed() === "false,true", modesPressed());
  themePane.byClass("theme-modes")[0].byTag("button")[0].dispatch("click");
  check("choosing Light moves it back", modesPressed() === "true,false", modesPressed());
  const accent = themePane.query((n) => n.getAttribute("id") === "theme-token-accent")[0];
  accent.value = "#123456";
  accent.dispatch("input");
  check("a token edit is a preview: marked changed, not saved",
    themePane.query((n) => n.getAttribute("data-token") === "accent")[0].getAttribute("data-changed") === "true" &&
    (await savedTheme()).config.tokens.light.accent === undefined && themePane.textContent.includes("unsaved"));
  check("an unsaved color blocks closing the tab", unloadBlocked());
  confirms = [];
  await answer(false, () => go("#/settings/advanced/custom-css"));
  check("switching sections with unsaved colors asks, and declining stays", confirms.length === 1 &&
    shownSections() === "appearance" && accent.value === "#123456", `${confirms.length} ${shownSections()}`);
  confirms = [];
  await answer(false, () => go(`#/p/${enc(project)}/plans`));
  check("leaving with unsaved colors asks too", confirms.length === 1 && dom.location.hash === "#/settings/personal/appearance", dom.location.hash);
  themePane.byClass("theme-preset")[1].dispatch("click");
  check("choosing a preset checks its card", themePane.byClass("theme-preset")[1].getAttribute("aria-checked") === "true" &&
    root.getAttribute("data-preset") === "paper");
  themePane.byTag("form").find((f) => f.byClass("theme-preset").length).dispatch("submit");
  for (let i = 0; i < 200 && (await savedTheme()).config.preset !== "paper"; i++) await new Promise((r) => setTimeout(r, 10));
  const afterSave = await savedTheme();
  check("saved theme has the preset and the light token", afterSave.config.preset === "paper" &&
    afterSave.config.tokens.light.accent === "#123456" && afterSave.hasOverrides === true);
  // Custom CSS has its own Save over the same draft, and keeps the saved colours.
  await open("advanced", "custom-css");
  const css = sectionOf("custom-css").byClass("theme-css")[0];
  css.value = "body { letter-spacing: 0; }";
  css.dispatch("input");
  confirms = [];
  await answer(false, () => go("#/settings/personal/general"));
  check("unsaved CSS asks before a section switch", confirms.length === 1 && shownSections() === "custom-css" && unloadBlocked());
  await answer(true, () => go("#/settings/personal/general"));
  await open("advanced", "custom-css");
  check("accepting drops the CSS draft", css.value === "" && !unloadBlocked(), css.value);
  css.value = "body { letter-spacing: 0; }";
  css.dispatch("input");
  sectionOf("custom-css").byTag("form")[0].dispatch("submit");
  for (let i = 0; i < 200 && !(await savedTheme()).customCss.includes("letter-spacing"); i++) await new Promise((r) => setTimeout(r, 10));
  check("Custom CSS saves without losing the theme", (await savedTheme()).config.preset === "paper" &&
    (await savedTheme()).customCss.includes("letter-spacing"));
  // Alt+Shift+T lands on the Appearance section.
  await go(`#/p/${enc(project)}/plans`);
  dom.fireDocument("keydown", { altKey: true, shiftKey: true, code: "KeyT", key: "T" });
  check("Alt+Shift+T opens the theme section", dom.location.hash === "#/settings/personal/appearance", dom.location.hash);
  await go(dom.location.hash);
  check("the theme section shows", shownSections() === "appearance");
  // put the server back on cockpit so the pages below are unaffected
  buttonLike(sectionOf("appearance"), "Use cockpit (original look)").dispatch("click");
  sectionOf("appearance").byTag("form").find((f) => f.byClass("theme-preset").length).dispatch("submit");
  for (let i = 0; i < 200 && (await savedTheme()).config.preset !== "cockpit"; i++) await new Promise((r) => setTimeout(r, 10));
  check("Use cockpit saves the original look", (await savedTheme()).hasOverrides === false &&
    root.getAttribute("data-preset") === "cockpit");
}

}

// ---- live language switching: presentation-only, updated in place ---------------------------------
{
  await go(`#/p/${enc(project)}`);
  await afterFetch();
  const langSwitch = dom.ids.langSwitch;
  const navLabels = () => dom.ids.topnav.byTag("a").map((a) => a.textContent);
  const switchTo = (value) => {
    langSwitch.value = value;
    langSwitch.dispatch("change");
  };
  check("lang switcher offers the three fixed labels",
    langSwitch.byTag("option").map((o) => `${o.getAttribute("value")}=${o.textContent}`).join(",") === "en=English,zh=简体中文,mixed=中英混杂 · Mixed",
    langSwitch.byTag("option").map((o) => o.textContent).join(","));
  const problemsBefore = problems.length;
  switchTo("en");
  check("live switch to en updates html lang, switcher and nav in place",
    dom.root.getAttribute("lang") === "en" && langSwitch.value === "en" && navLabels()[0] === "Overview" && navLabels()[1] === "Plans" && navLabels().includes("Decisions"),
    `${dom.root.getAttribute("lang")} ${langSwitch.value} ${navLabels().join(",")}`);
  check("the Runs link carries the explicit lang", (dom.ids.runsLink.getAttribute("href") || "").includes("lang=en"), dom.ids.runsLink.getAttribute("href"));
  await go("#/settings/personal/general");
  const settingsLanguage = main.query((n) => n.getAttribute("id") === "settings-language")[0];
  check("Settings > General language follows the top-bar switch", settingsLanguage?.value === "en", settingsLanguage?.value);
  settingsLanguage.value = "zh";
  settingsLanguage.dispatch("change");
  check("changing the language in Settings switches the page and the top bar",
    dom.root.getAttribute("lang") === "zh-CN" && langSwitch.value === "zh", `${dom.root.getAttribute("lang")} ${langSwitch.value}`);
  const settingsNav = () => main.byClass("settings-nav")[0].textContent;
  check("the Settings page follows the language in place", settingsNav().includes("通用") && settingsNav().includes("语义搜索"), settingsNav());
  await go(`#/p/${enc(project)}`);
  await afterFetch();
  switchTo("en");
  switchTo("zh");
  check("live switch to zh updates html lang, nav and settings in place",
    dom.root.getAttribute("lang") === "zh-CN" && langSwitch.value === "zh" && navLabels()[0] === "总览" && navLabels()[1] === "计划" && navLabels().includes("决策") && dom.ids.settingsButton.textContent === "设置",
    `${dom.root.getAttribute("lang")} ${navLabels().join(",")} ${dom.ids.settingsButton.textContent}`);
  switchTo("mixed");
  check("live switch back to mixed restores the overlay labels",
    dom.root.getAttribute("lang") === "en" && langSwitch.value === "mixed" && navLabels()[0] === "Overview" && navLabels()[1] === "Plans" && dom.ids.settingsButton.textContent === "Settings",
    `${dom.root.getAttribute("lang")} ${navLabels().join(",")}`);
  // Full live switch: the page body (and document.title) re-render in the new
  // language without losing the templated Runs-link base.
  await go(`#/p/${enc(project)}/decisions`);
  await afterFetch();
  switchTo("en");
  await afterFetch();
  check("live switch updates the page body and title in en",
    main.byTag("h1")[0] && main.byTag("h1")[0].textContent.includes("Decision") && document.title.includes("Decision"),
    `${main.byTag("h1")[0] && main.byTag("h1")[0].textContent} :: ${document.title}`);
  switchTo("zh");
  await afterFetch();
  for (let i = 0; i < 200 && !(main.byTag("h1")[0] && main.byTag("h1")[0].textContent.includes("决策")); i++) await new Promise((r) => setTimeout(r, 10));
  check("live switch updates the page body and title in zh",
    main.byTag("h1")[0] && main.byTag("h1")[0].textContent.includes("决策") && document.title.includes("决策"),
    `${main.byTag("h1")[0] && main.byTag("h1")[0].textContent} :: ${document.title}`);
  check("live switch preserves the Runs link base across languages",
    (dom.ids.runsLink.getAttribute("href") || "").startsWith("../runs/index.html?"),
    dom.ids.runsLink.getAttribute("href"));
  switchTo("mixed");
  await afterFetch();
  check("live switch preserves the Runs link base back in mixed",
    (dom.ids.runsLink.getAttribute("href") || "").startsWith("../runs/index.html?"),
    dom.ids.runsLink.getAttribute("href"));
  check("live switching raised no uncaught errors", problems.length === problemsBefore, problems.slice(problemsBefore).join(" | "));
}

for (const c of checks.filter((c) => !c.ok)) problems.push(`check failed: ${c.name} ${c.detail}`);
const needsH1 = (name) => name !== "bad-route";
const failures = results.filter((r) => (r.errors.length && r.name !== "bad-route") || (!r.h1 && needsH1(r.name)));
console.log(JSON.stringify({ pages: results.length, failures, problems, checks: checks.length, results }, null, 0));
process.exit(failures.length || problems.length ? 1 : 0);
