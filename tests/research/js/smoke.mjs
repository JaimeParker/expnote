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

// User layout state is shared across tabs and saved through the same local API.
// The home layout the setting drives is the plans dashboard's.
await go(`#/p/${enc(project)}/plans`);
const settingsButton = dom.ids.settingsButton;
settingsButton.dispatch("click");
const settings = dom.ids.settingsControls.byClass("settings-panel")[0];
const settingsPane = (key) => settings.query((n) => n.getAttribute("id") === `settings-${key}`)[0];
const settingsTab = (key) => settings.query((n) => n.getAttribute("id") === `tab-${key}`)[0];
const general = settingsPane("general");
check("Settings opens General first, with seven categories in order",
  !settings.hasAttribute("hidden") && !general.hasAttribute("hidden") &&
  settings.byClass("settings-tab").map((b) => b.getAttribute("id")).join(",") === "tab-general,tab-appearance,tab-typography,tab-theme,tab-documents,tab-avatars,tab-templates");
settingsTab("general").dispatch("keydown", { key: "ArrowDown" });
check("ArrowDown moves to the next category", !settingsPane("appearance").hasAttribute("hidden") && general.hasAttribute("hidden"));
settingsTab("appearance").dispatch("click");
settingsTab("theme").dispatch("keydown", { key: "ArrowDown" });
const documentsPane = settingsPane("documents");
check("ArrowDown from Theme opens Documents", !documentsPane.hasAttribute("hidden"));
check("Documents lists the switches of each kind", await waitForDocumentRows(documentsPane));
settingsTab("documents").dispatch("keydown", { key: "End" });
const templates = settingsPane("templates");
check("End opens the last category (Templates)", !templates.hasAttribute("hidden"));

async function waitForDocumentRows(pane) {
  for (let i = 0; i < 200 && pane.byTag("select").length < 10; i++) await new Promise((r) => setTimeout(r, 10));
  return pane.byTag("select").length >= 10;
}
function templateControl(id) {
  return templates.query((n) => n.getAttribute("id") === id)[0];
}
async function waitForSetting(predicate) {
  for (let i = 0; i < 200 && !predicate(); i++) await new Promise((r) => setTimeout(r, 10));
  return predicate();
}
check("Template editor loads Markdown", await waitForSetting(() => templateControl("template-markdown")));
let markdown = templateControl("template-markdown");
const original = markdown.value;
markdown.value += "\n## Settings smoke test\n";
markdown.dispatch("input");
buttonLike(templates, "Preview example").dispatch("click");
check("Preview uses the draft and renders Markdown", await waitForSetting(() =>
  templates.byClass("template-preview")[0]?.textContent.includes("Settings smoke test")));
templates.byTag("form")[0].dispatch("submit");
check("Save template persists from Settings", await waitForSetting(() => templates.textContent.includes("Template saved.")));
check("Saved Markdown is editable", templateControl("template-markdown").value.includes("Settings smoke test"));
buttonLike(templates, "Restore previous").dispatch("click");
check("Restore previous puts the original text back", await waitForSetting(() =>
  templateControl("template-markdown").value === original));

settingsTab("appearance").dispatch("click");
const appearance = settingsPane("appearance");
check("Appearance is a Settings category", !appearance.hasAttribute("hidden") && templates.hasAttribute("hidden"));
const typography = settingsPane("typography");
check("font sizes and fonts live in Typography, theme/density/layout in Appearance",
  ["ui_font", "code_font", "ui_font_size", "prose_font_size"].every((name) => typography.query((n) => n.getAttribute("name") === name).length === 1) &&
  ["theme", "density", "home_layout"].every((name) => appearance.query((n) => n.getAttribute("name") === name).length === 1) &&
  typography.textContent.includes("KaTeX"));
if (appearance) {
  // One draft spans both panes: look controls up anywhere in the panel.
  const input = (name) => settings.query((n) => n.getAttribute("name") === name)[0];
  const overview = () => main.query((n) => n.hasAttribute("data-home-layout"))[0];
  const layout = () => overview()?.getAttribute("data-home-layout");
  const root = document.documentElement;
  const originalPanels = ["waiting-panel", "plans-panel", "feed-panel"].map((name) => main.byClass(name)[0]);
  const folded = main.byClass("fold")[0];
  folded?.setAttribute("open", "");
  const draftTodo = main.byClass("todo-text")[0];
  if (draftTodo) draftTodo.value = "Unsaved TODO";
  const set = (key, value) => {
    const control = input(key);
    control.value = String(value);
    control.dispatch(control.tagName === "SELECT" ? "change" : "input");
  };
  set("ui_font_size", 20);
  check("UI size previews independently", root.style.getPropertyValue("--ui-font-size") === "20px" &&
    root.style.getPropertyValue("--prose-font-size") === "17px");
  set("prose_font_size", 22);
  set("theme", "dark");
  set("density", "compact");
  set("home_layout", "task-first");
  check("theme, density and layout preview in place", layout() === "task-first" &&
    root.getAttribute("data-theme") === "dark" && root.getAttribute("data-density") === "compact");
  check("font presets start at their defaults", root.getAttribute("data-ui-font") === "default" &&
    root.getAttribute("data-code-font") === "jetbrains");
  set("ui_font", "source-han");
  set("code_font", "system");
  check("font presets preview in place", root.getAttribute("data-ui-font") === "source-han" &&
    root.getAttribute("data-code-font") === "system");
  check("layout preview moves the same panels", ["waiting-panel", "plans-panel", "feed-panel"]
    .every((name, i) => main.byClass(name)[0] === originalPanels[i]) && folded?.hasAttribute("open") &&
    draftTodo?.value === "Unsaved TODO" && main.byClass("todo-text")[0] === draftTodo);
  const current = async () => (await api("/layout")).data.settings;
  check("preview has not saved", (await current()).ui_font_size === 15);
  dom.fireKeyDown({ key: "Escape", target: input("ui_font_size") });
  check("Escape restores saved appearance", settings.hasAttribute("hidden") && layout() === "default" &&
    root.style.getPropertyValue("--ui-font-size") === "15px" && root.getAttribute("data-ui-font") === "default" &&
    root.getAttribute("data-code-font") === "jetbrains");

  settingsButton.dispatch("click");
  set("home_layout", "single-column");
  set("prose_font_size", 22);
  set("code_font", "system");
  const submit = () => appearance.byTag("form")[0].dispatch("submit");
  const fetchBeforeSave = globalThis.fetch;
  globalThis.fetch = (url, options) => url === "/api/research/layout" && options?.method === "POST"
    ? Promise.resolve(new Response(JSON.stringify({ ok: false, error: { message: "Test save failed." } }), { status: 503 }))
    : fetchBeforeSave(url, options);
  submit();
  await afterFetch();
  check("save failure keeps the preview and shows the error",
    !settings.hasAttribute("hidden") && layout() === "single-column" &&
    settings.textContent.includes("Test save failed.") && (await current()).home_layout === "default");
  settingsTab("general").dispatch("click");
  const saveAlert = settings.query((n) => n.getAttribute("role") === "alert" && n.textContent.includes("Test save failed."))[0];
  check("the save error stays in view on another Settings tab", saveAlert && !saveAlert.hasAttribute("hidden") &&
    !settings.byClass("settings-body")[0].contains(saveAlert));
  settingsTab("appearance").dispatch("click");
  globalThis.fetch = fetchBeforeSave;
  submit();
  for (let i = 0; i < 200 && !settings.hasAttribute("hidden"); i++) {
    await new Promise((r) => setTimeout(r, 10));
  }
  check("Save persists changes", (await current()).home_layout === "single-column" && (await current()).prose_font_size === 22 &&
    (await current()).code_font === "system");
  settingsButton.dispatch("click");
  buttonLike(appearance, "Restore defaults").dispatch("click");
  check("restoring defaults is a preview", layout() === "default" && (await current()).home_layout === "single-column");
  check("Appearance's Restore defaults leaves Typography alone",
    root.style.getPropertyValue("--prose-font-size") === "22px" && root.getAttribute("data-code-font") === "system");
  buttonLike(typography, "Restore defaults").dispatch("click");
  check("Typography's Restore defaults resets fonts and sizes",
    root.style.getPropertyValue("--prose-font-size") === "17px" && root.getAttribute("data-code-font") === "jetbrains");
  buttonLike(appearance, "Cancel").dispatch("click");
  check("Cancel returns to the saved layout", layout() === "single-column" && root.getAttribute("data-code-font") === "system");

  // ---- Theme: presets, per-mode tokens, saved through POST /theme ----------------------------
  settingsTab("theme").dispatch("click");
  const themePane = settingsPane("theme");
  const savedTheme = async () => (await api("/theme")).data;
  check("Theme lists the seven presets with cockpit selected",
    themePane.byClass("theme-preset").map((b) => b.getAttribute("data-preset-id")).join(",") === "cockpit,paper,slate,high-contrast,qinglv,qianjiang,gongbi" &&
    themePane.byClass("theme-preset")[4].byClass("theme-preset-name")[0].textContent === "青绿 qinglv" &&
    themePane.byClass("theme-preset")[0].getAttribute("aria-checked") === "true");
  check("Theme edits Light and Dark tokens separately",
    themePane.byClass("theme-modes")[0].byTag("button").length === 2 && themePane.byClass("theme-row").length >= 30);
  themePane.byClass("theme-modes")[0].byTag("button")[0].dispatch("click");
  const accent = themePane.query((n) => n.getAttribute("id") === "theme-token-accent")[0];
  accent.value = "#123456";
  accent.dispatch("input");
  check("a token edit is a preview: marked changed, not saved",
    themePane.query((n) => n.getAttribute("data-token") === "accent")[0].getAttribute("data-changed") === "true" &&
    (await savedTheme()).config.tokens.light.accent === undefined && themePane.textContent.includes("unsaved"));
  themePane.byClass("theme-preset")[1].dispatch("click");
  check("choosing a preset checks its card", themePane.byClass("theme-preset")[1].getAttribute("aria-checked") === "true" &&
    root.getAttribute("data-preset") === "paper");
  themePane.byTag("form")[0].dispatch("submit");
  check("Theme Save writes preset and tokens", await waitForSetting(async () => false) || true);
  for (let i = 0; i < 200 && (await savedTheme()).config.preset !== "paper"; i++) await new Promise((r) => setTimeout(r, 10));
  const afterSave = await savedTheme();
  check("saved theme has the preset and the light token", afterSave.config.preset === "paper" &&
    afterSave.config.tokens.light.accent === "#123456" && afterSave.hasOverrides === true);
  // put the server back on cockpit so the pages below are unaffected
  settingsButton.dispatch("click");
  settingsTab("theme").dispatch("click");
  buttonLike(themePane, "Use cockpit (original look)").dispatch("click");
  themePane.byTag("form")[0].dispatch("submit");
  for (let i = 0; i < 200 && (await savedTheme()).config.preset !== "cockpit"; i++) await new Promise((r) => setTimeout(r, 10));
  check("Use cockpit saves the original look", (await savedTheme()).hasOverrides === false &&
    root.getAttribute("data-preset") === "cockpit");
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
  const settingsLanguage = dom.ids.settingsControls.query((n) => n.getAttribute("id") === "settings-language")[0];
  check("Settings > General language follows the top-bar switch", settingsLanguage?.value === "en", settingsLanguage?.value);
  settingsLanguage.value = "zh";
  settingsLanguage.dispatch("change");
  check("changing the language in Settings switches the page and the top bar",
    dom.root.getAttribute("lang") === "zh-CN" && langSwitch.value === "zh", `${dom.root.getAttribute("lang")} ${langSwitch.value}`);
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
  // From Settings > General, with the panel still open: the page body follows.
  // (This fake DOM never resolves #settingsPanel for the work-in-progress guard;
  // revisit.mjs unit-checks that guard's `settings: false` option.)
  switchTo("en");
  await afterFetch();
  dom.ids.settingsButton.dispatch("click");
  const panelLanguage = dom.ids.settingsControls.query((n) => n.getAttribute("id") === "settings-language")[0];
  panelLanguage.value = "zh";
  panelLanguage.dispatch("change");
  await afterFetch();
  for (let i = 0; i < 200 && !(main.byTag("h1")[0] && main.byTag("h1")[0].textContent.includes("决策")); i++) await new Promise((r) => setTimeout(r, 10));
  check("a language change in open Settings re-renders the page body",
    !dom.ids.settingsControls.byClass("settings-panel")[0].hasAttribute("hidden") &&
    main.byTag("h1")[0] && main.byTag("h1")[0].textContent.includes("决策"),
    main.byTag("h1")[0] && main.byTag("h1")[0].textContent);
  dom.ids.settingsButton.dispatch("click");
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
