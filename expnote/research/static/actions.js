// The GUI write actions: approve/reject a proposed decision, close a plan, adopt a draft as a plan, close a deviation, save EV labels, review a result, add, tick and drop TODOs.
// Every change is previewed first (the server's dry-run diff) and applied only from an explicit click.
// Text from the vault or the user only ever goes through text nodes here.
import { bind, formatError, formatUiText, parts, t as tt } from "/research/i18n-research.js";
import { nav } from "/research/nav.js";
import { append, clear, copyButton, h, icon, readingTable, shownPath, skeleton } from "/research/ui.js";

const enc = encodeURIComponent;
const projectPath = (p) => `/projects/${enc(p)}`;

// Re-render the current page from fresh data (registered by research.js).
export const refresh = () => (nav.refresh ? nav.refresh() : Promise.resolve());

// ---- toast ------------------------------------------------------------------------------------

let toastHost = null;
const TOAST_MS = 12000;

function host() {
  if (!toastHost) {
    toastHost = h("div", { class: "toasts", role: "status", "aria-live": "polite" });
    document.body.append(toastHost);
  }
  return toastHost;
}

function dismiss(node) {
  try {
    host().removeChild(node);
  } catch {
    /* already gone */
  }
}

// A short confirmation. `journal` is the pre-image path the audit trail points at.
export function toast(message, { journal = null, tone = "ok", action = null } = {}) {
  const close = h("button", { type: "button", class: "btn small ghost", "aria-label": tt("core.actions.dismiss"), onclick: () => dismiss(node) }, icon("close"));
  bind(close, "aria-label", (api) => api.t("core.actions.dismiss"));
  const node = h(
    "div",
    { class: "toast", "data-tone": tone, role: tone === "bad" ? "alert" : null },
    h("div", { class: "toast-msg" }, icon(tone === "bad" ? "alert" : "check"), h("span", null, message), close),
    journal ? h("div", { class: "toast-audit" }, h("span", { class: "muted small" }, tt("core.actions.auditTrail")), h("code", null, journal), copyButton(journal, tt("core.actions.copyPath"))) : null,
    action ? h("button", { type: "button", class: "btn small", onclick: action.run }, action.label) : null,
  );
  host().append(node);
  setTimeout(() => dismiss(node), TOAST_MS);
  return node;
}

// ---- errors in plain words ---------------------------------------------------------------------

export function describeError(error) {
  const details = error.details || {};
  const formatted = formatError(error);
  switch (error.code) {
    case "CAS_MISMATCH":
      return { message: tt("core.actions.errCas"), reload: true };
    case "CONFLICT":
      return { message: tt("core.actions.errConflict"), reload: true };
    case "FORBIDDEN_TOKEN":
      return { message: tt("core.actions.errForbidden"), reload: true };
    case "RECENTLY_MODIFIED":
      return { message: tt("core.actions.errRecent"), retryAfterMs: Number(details.retryAfterMs) || 2000, retry: true };
    case "FILE_BUSY":
      return { message: tt("core.actions.errBusy"), retry: true };
    case "USER_ONLY":
    case "GATE_FAILED":
      return { message: formatted.message || error.message, remediation: formatted.remediation || error.remediation, gates: details.gates || [] };
    case "NETWORK":
      return { message: formatted.message || error.message, remediation: formatted.remediation || error.remediation, retry: true };
    default:
      return { message: formatted.message || error.message || tt("core.actions.errNotMade"), remediation: formatted.remediation || error.remediation, gates: details.gates || [] };
  }
}

// An error block with the right way out: Retry (after a countdown when the server says so) or Reload.
export function errorPanel(error, { retry } = {}) {
  const info = describeError(error);
  const box = h("div", { class: "write-error", role: "alert" }, h("div", { class: "error-title" }, icon("alert"), h("strong", null, error.code || tt("core.actions.errorTitle"))), h("p", null, info.message));
  if (info.remediation) box.append(h("p", { class: "remediation" }, ...parts("core.common.tryLabel", { value: h("code", null, info.remediation) })));
  if (info.gates && info.gates.length) box.append(h("ul", { class: "gate-list" }, info.gates.map((g) => h("li", null, h("code", null, g.code || ""), " ", formatUiText(g, "message")))));
  if (info.reload) {
    box.append(h("button", { type: "button", class: "btn", onclick: () => window.location.reload() }, icon("refresh"), tt("core.actions.reload")));
  } else if (info.retry && retry) {
    const button = h("button", { type: "button", class: "btn", onclick: retry }, icon("refresh"), tt("core.actions.retry"));
    box.append(button);
    if (info.retryAfterMs) countdown(box, button, info.retryAfterMs);
  }
  return box;
}

// Retry stays disabled until `ms` have passed; a visible count says how long is left.
function countdown(box, button, ms) {
  const end = Date.now() + ms;
  const label = h("span", { class: "countdown muted small", role: "timer" });
  button.setAttribute("disabled", "");
  box.append(label);
  const tick = () => {
    const left = end - Date.now();
    if (left <= 0) {
      clear(label).append(tt("core.actions.retryNow"));
      button.removeAttribute("disabled");
      return true;
    }
    clear(label).append(tt("core.actions.retryIn", { seconds: Math.ceil(left / 1000) }));
    return false;
  };
  if (tick()) return;
  const timer = setInterval(() => {
    if (tick()) clearInterval(timer);
  }, 250);
}

// ---- the diff -----------------------------------------------------------------------------------

// A unified diff, coloured by line.
export function diffPre(diff, label) {
  const lines = String(diff || "").split("\n");
  // The file header stands before the first hunk; below it `--- ` is a removed `-- `.
  const hunk = lines.findIndex((line) => line.startsWith("@@"));
  const shown = lines.filter((line, i) => i >= hunk || !(line.startsWith("--- ") || line.startsWith("+++ ")));
  return h(
    "pre",
    { class: "diff", tabindex: "0", "aria-label": label },
    shown.map((line) => h("span", { class: line.startsWith("@@") ? "hunk" : line.startsWith("+") ? "add" : line.startsWith("-") ? "del" : "ctx" }, `${line}\n`)),
  );
}

function diffBlock(change) {
  if (change.op === "rename") {
    return h("div", { class: "diff-file" }, h("p", { class: "small" }, ...parts("core.actions.movesTo", { from: h("code", null, String(change.address || "").replace(/^from:/, "")), to: h("code", { class: "diff-path" }, change.path) })));
  }
  const pre = diffPre(change.unifiedDiff, tt("core.actions.diffAria", { path: shownPath(change) }));
  return h("div", { class: "diff-file" }, h("code", { class: "diff-path" }, shownPath(change)), pre, change.diffTruncated ? h("p", { class: "muted small" }, tt("core.actions.diffTruncated")) : null);
}

// ---- confirm panel: dry-run diff, then Apply / Cancel ----------------------------------------------

// `send(dryRun)` posts the action. `success(data)` names the result for the toast. `details(data)` may add nodes under the diffs.
export function openConfirm(slot, { title, send, success, details = null, onApplied = refresh, onClose = () => {} }) {
  const body = h("div", { class: "confirm-body" });
  const applyButton = h("button", { type: "button", class: "btn primary", disabled: true }, tt("core.actions.apply"));
  const cancelButton = h("button", { type: "button", class: "btn" }, tt("core.actions.cancel"));
  const panel = h("section", { class: "confirm-panel", role: "group", "aria-label": title }, h("h3", null, title), body, h("div", { class: "confirm-buttons" }, applyButton, cancelButton));
  bind(applyButton, "text", (api) => api.t("core.actions.apply"));
  bind(cancelButton, "text", (api) => (cancelButton.dataset.closeLabel ? api.t("core.actions.close") : api.t("core.actions.cancel")));
  let busy = false;

  function close() {
    clear(slot);
    onClose();
  }
  const setBusy = (value) => {
    busy = value;
    for (const button of [applyButton, cancelButton]) (value ? button.setAttribute("disabled", "") : button.removeAttribute("disabled"));
  };

  async function preview() {
    setBusy(true);
    applyButton.setAttribute("disabled", "");
    clear(body).append(skeleton(2));
    try {
      const envelope = await send(true);
      const changes = envelope.data.changes || [];
      clear(body);
      if (!changes.length) {
        body.append(h("p", { class: "muted" }, tt("core.actions.nothingWouldChange")));
        cancelButton.dataset.closeLabel = "1";
        cancelButton.textContent = tt("core.actions.close");
      } else {
        append(body, changes.map(diffBlock));
        if (details) append(body, [details(envelope.data)]);
        applyButton.removeAttribute("disabled");
      }
      for (const w of envelope.warnings || []) body.append(h("p", { class: "muted small" }, `${w.code}: ${w.message}`));
    } catch (error) {
      clear(body).append(errorPanel(error, { retry: preview }));
    }
    cancelButton.removeAttribute("disabled");
    busy = false;
  }

  async function apply() {
    if (busy) return;
    setBusy(true);
    try {
      const envelope = await send(false);
      const first = (envelope.data.changes || [])[0];
      const journal = first ? first.journal || shownPath(first) : null;
      close();
      toast(success(envelope.data), { journal });
      await onApplied(envelope);
    } catch (error) {
      clear(body).append(errorPanel(error, { retry: apply }));
      cancelButton.removeAttribute("disabled");
      busy = false;
    }
  }

  applyButton.addEventListener("click", apply);
  cancelButton.addEventListener("click", close);
  // Escape closes the panel, not the preview pane or whatever the page binds it to.
  panel.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      event.stopPropagation();
      close();
    }
  });
  clear(slot).append(panel);
  preview().then(() => {
    if (!applyButton.hasAttribute("disabled") && applyButton.focus) applyButton.focus();
  });
  return { panel, close, preview };
}

// ---- decisions ------------------------------------------------------------------------------------

const controllers = new Map();

const VERBS = {
  approve: { label: () => tt("core.actions.approve"), pastKey: "core.actions.decisionApproved" },
  reject: { label: () => tt("core.actions.reject"), pastKey: "core.actions.decisionRejected" },
};

// Approve / Reject for a proposed decision of the store. Returns null when there is nothing to do.
export function decisionActions(ctx, d) {
  if (d.status !== "proposed" || !d.version || d.source !== "db") return null;
  const P = ctx.project;
  const note = h("input", { type: "text", class: "note-input", placeholder: tt("core.actions.notePh"), "aria-label": tt("core.actions.noteAria"), maxlength: "300", autocomplete: "off" });
  const confirmSlot = h("div", { class: "confirm-slot" });
  const buttons = {};
  const open = (verb) => {
    const text = (note.value ?? note.getAttribute("value") ?? "").trim();
    const { label, pastKey } = VERBS[verb];
    openConfirm(confirmSlot, {
      title: tt("core.actions.decisionTitle", { verb: label(), number: d.number }),
      send: (dryRun) => ctx.post(`${projectPath(P)}/decisions/${enc(d.id)}/${verb}`, { version: d.version, submission: d.submission, note: text || undefined, dryRun }),
      success: () => tt(pastKey, { number: d.number }),
    });
  };
  buttons.approve = h("button", { type: "button", class: "btn primary", onclick: () => open("approve") }, icon("check"), tt("core.actions.approve"));
  buttons.reject = h("button", { type: "button", class: "btn", onclick: () => open("reject") }, icon("cross"), tt("core.actions.reject"));
  const node = h("div", { class: "decision-actions" }, h("div", { class: "act-bar" }, note, buttons.approve, buttons.reject), confirmSlot);
  controllers.set(d.id, { node, open });
  return node;
}

// Keyboard: `a` / `r` on the selected decision open the confirm panel; they never apply.
export function openDecisionAction(verb, id) {
  const controller = id ? controllers.get(id) : null;
  if (!controller || controller.node.isConnected === false) return false;
  controller.open(verb);
  return true;
}

// ---- close a plan -----------------------------------------------------------------------------------

const OPEN_PLAN_STATES = new Set(["draft", "approved", "running", "read-out", "confirmed"]);
// Recorded verbatim in the audit history: a payload, not presentation text, so it stays byte-identical in every language.
const DEFAULT_CLOSE_REASON = "Closed in the GUI.";

// The "Close plan" button and its dialog. The dialog first asks the server what closing would do (a dry run):
// when every gate passes it shows the change; when a gate fails it lists them, asks for a reason and offers
// "Close without final RES", which the server records as a forced close (check keeps the warnings).
export function planCloseAction(ctx, plan) {
  if (!OPEN_PLAN_STATES.has(plan.status) || !plan.sha256) return null;
  const slot = h("div", { class: "confirm-slot" });
  const url = `${projectPath(ctx.project)}/plans/${enc(plan.id)}/close`;
  const button = !plan.strictWorkflow || plan.workflow?.closeReady
    ? h("button", { type: "button", class: "btn", onclick: () => openPlanClose(slot, ctx, plan, url) }, icon("check"), tt("core.actions.closePlan"))
    : null;
  const withdraw = plan.strictWorkflow ? h("button", { type: "button", class: "btn", onclick: () => openPlanClose(slot, ctx, plan, `${projectPath(ctx.project)}/plans/${enc(plan.id)}/withdraw`, true) }, tt("core.actions.withdrawPlan")) : null;
  return h("div", { class: "plan-close" }, button, withdraw, slot);
}

function openPlanClose(slot, ctx, plan, url, withdraw = false) {
  const verbKey = withdraw ? "core.actions.withdrawPanelTitle" : "core.actions.closePanelTitle";
  const reason = h("textarea", { class: "reason-input", rows: "3", "aria-label": tt(withdraw ? "core.actions.reasonToWithdraw" : "core.actions.reasonToClose"), placeholder: tt("core.actions.reasonPh"), maxlength: "1000" });
  const body = h("div", { class: "confirm-body" });
  const applyButton = h("button", { type: "button", class: "btn primary", disabled: true }, tt(withdraw ? "core.actions.withdrawPlan" : "core.actions.closePlan"));
  const cancelButton = h("button", { type: "button", class: "btn" }, tt("core.actions.cancel"));
  const panel = h("section", { class: "confirm-panel", role: "group", "aria-label": tt(verbKey, { id: plan.id }) }, h("h3", null, tt(verbKey, { id: plan.id })), body, h("label", { class: "reason-label" }, tt("core.actions.reasonLabel"), reason), h("div", { class: "confirm-buttons" }, applyButton, cancelButton));
  let forced = false;
  let busy = false;
  let canApply = false;
  const typed = () => (reason.value ?? reason.getAttribute("value") ?? "").trim();
  const payload = (dryRun) => ({
    expectedSha256: plan.sha256,
    force: forced,
    reason: typed() || (forced || withdraw ? (dryRun ? "(your reason)" : "") : DEFAULT_CLOSE_REASON),
    dryRun,
  });
  const syncApply = () => {
    if (busy) return;
    if (!canApply || ((forced || withdraw) && !typed())) applyButton.setAttribute("disabled", "");
    else applyButton.removeAttribute("disabled");
  };
  function close() {
    clear(slot);
  }
  const setBusy = (value) => {
    busy = value;
    for (const b of [applyButton, cancelButton]) (value ? b.setAttribute("disabled", "") : b.removeAttribute("disabled"));
    if (!value) syncApply();
  };

  async function preview() {
    canApply = false;
    setBusy(true);
    clear(body).append(skeleton(2));
    try {
      const envelope = await ctx.post(url, payload(true));
      clear(body).append(h("p", { class: "ok-line" }, icon("check"), withdraw ? ` ${tt("core.actions.recordWithdrawDecision")}` : ` ${tt("core.actions.everyGatePasses")}`));
      append(body, (envelope.data.changes || []).map(diffBlock));
      append(body, (envelope.warnings || []).map((w) => h("div", { class: "notice warn" }, icon("alert"), h("div", null, w.message))));
      applyButton.textContent = tt(withdraw ? "core.actions.withdrawPlan" : "core.actions.closePlan");
      canApply = true;
    } catch (error) {
      if (error.code !== "GATE_FAILED" || plan.strictWorkflow || withdraw) {
        clear(body).append(errorPanel(error, { retry: preview }));
        setBusy(false);
        return;
      }
      forced = true;
      clear(body).append(
        h("div", { class: "notice warn" }, icon("alert"), h("div", null, h("strong", null, tt("core.actions.closingSkipsGates")), h("ul", { class: "gate-list" }, (error.details.gates || []).map((g) => h("li", null, h("code", null, g.code || ""), " ", formatUiText(g, "message")))))),
        h("p", { class: "muted small" }, tt("core.actions.whyClosingAnyway")),
      );
      applyButton.textContent = tt("core.actions.closeWithoutRes");
      try {
        const envelope = await ctx.post(url, payload(true));
        append(body, (envelope.data.changes || []).map(diffBlock));
        canApply = true;
      } catch (second) {
        body.append(errorPanel(second, { retry: preview }));
      }
    }
    setBusy(false);
  }

  async function apply() {
    if (busy || !canApply) return;
    setBusy(true);
    try {
      const envelope = await ctx.post(url, payload(false));
      close();
      toast(tt(withdraw ? "core.actions.planWithdrawn" : "core.actions.planClosed", { id: plan.id, suffix: forced ? tt("core.actions.gatesSkippedSuffix") : "" }), { journal: ((envelope.data.changes || [])[0] || {}).path });
      await refresh();
    } catch (error) {
      body.append(errorPanel(error, { retry: apply }));
      setBusy(false);
    }
  }

  applyButton.addEventListener("click", apply);
  cancelButton.addEventListener("click", close);
  reason.addEventListener("input", syncApply);
  panel.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      event.stopPropagation();
      close();
    }
  });
  clear(slot).append(panel);
  return preview();
}

// ---- evidence labels ----------------------------------------------------------------------------------

const singleLine = (value) => value.replace(/\r\n?|\n/g, " ");
const cellValue = (input) => singleLine(input.value ?? input.defaultValue).trim();

// An editable label table for a rendered page: every non-key column is editable; `filledColumn` alone gates "mark labelled".
export function evLabelEditor(ctx, data) {
  const e = data.ev;
  const table = e.labelTable;
  if ((e.status !== "rendered" && !e.canReviewChanges) || !table || !e.sha256 || !table.rows.length) return null;
  const P = ctx.project;
  const editable = new Set(table.valueColumns);
  const inputs = [];
  const rows = table.rows.map((row) => {
    const cells = [h("th", { scope: "row", align: table.align?.[0] }, row.key)];
    row.values.forEach((text, i) => {
      const column = i + 1;
      const align = table.align?.[column];
      if (!editable.has(column)) {
        cells.push(h("td", { align }, text));
        return;
      }
      const input = h("textarea", { class: "cell-input", rows: "2", "aria-label": tt("core.actions.cellAria", { column: table.header[column], row: row.key }), autocomplete: "off", maxlength: "300" });
      input.defaultValue = text;
      inputs.push({ input, key: row.key, columnIndex: column, column: table.header[column], original: text.trim() });
      cells.push(h("td", { align }, input));
    });
    return h("tr", null, cells);
  });
  const remarkInput = data.write && data.write.remark ? h("input", { type: "text", class: "note-input", placeholder: tt("core.actions.remarkPh"), "aria-label": tt("core.actions.remarkAria"), maxlength: "300", autocomplete: "off" }) : null;
  const confirmSlot = h("div", { class: "confirm-slot" });
  const hint = h("p", { class: "muted small", "aria-live": "polite" });
  const allFilled = () => inputs.filter((c) => c.columnIndex === (table.filledColumn ?? table.valueColumns[0])).every((c) => cellValue(c.input));
  const commitButton = h("button", { type: "button", class: "btn", onclick: () => save(true) }, icon("check"), tt("core.actions.saveMarkLabelled"));
  const saveButton = h("button", { type: "button", class: "btn primary", onclick: () => save(false) }, tt("core.actions.saveLabels"));

  function syncCommit() {
    if (allFilled()) commitButton.removeAttribute("disabled");
    else commitButton.setAttribute("disabled", "");
  }
  for (const { input } of inputs) {
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.isComposing) event.preventDefault();
    });
    const syncInput = (event) => {
      if (event.isComposing) return;
      const value = singleLine(input.value);
      if (value !== input.value) input.value = value;
      syncCommit();
    };
    input.addEventListener("input", syncInput);
    input.addEventListener("compositionend", syncInput);
  }
  syncCommit();

  function payloadRows(remark) {
    const byRow = new Map();
    for (const c of inputs) {
      const now = cellValue(c.input);
      if (now === c.original) continue;
      if (!byRow.has(c.key)) byRow.set(c.key, {});
      byRow.get(c.key)[c.column] = now;
    }
    const changed = [...byRow.entries()].map(([key, values]) => ({ key, values }));
    if (changed.length || !remark) return changed;
    // A remark rides along with a row; re-send the first row as it is.
    const first = inputs[0];
    return first ? [{ key: first.key, values: Object.fromEntries(inputs.filter((c) => c.key === first.key).map((c) => [c.column, cellValue(c.input)])) }] : [];
  }

  function save(commit) {
    const remark = remarkInput ? (remarkInput.value ?? remarkInput.getAttribute("value") ?? "").trim() : "";
    const sendRows = payloadRows(remark);
    if (!sendRows.length && !commit) {
      clear(hint).append(tt("core.actions.noLabelChanged"));
      return;
    }
    clear(hint);
    openConfirm(confirmSlot, {
      title: commit ? tt("core.actions.saveMarkTitle", { stem: e.stem }) : tt("core.actions.saveLabelsTitle", { stem: e.stem }),
      send: (dryRun) => ctx.post(`${projectPath(P)}/ev/${enc(e.stem)}/labels`, { expectedSha256: e.sha256, rows: sendRows, remark: remark || undefined, commit, dryRun }),
      success: (result) => (result.committed ? tt("core.actions.labelsSavedMarked") : tt("core.actions.labelsSaved")),
    });
  }

  const buttons = [saveButton, commitButton];
  const head = h("thead", null, h("tr", null, table.header.map((c, i) => h("th", { align: table.align?.[i] }, c))));
  return h(
    "div",
    { class: "label-editor" },
    readingTable(h("table", { class: "label-table" }, head, h("tbody", null, rows)), tt("core.detail.evidenceLabelsTitle")),
    remarkInput,
    h("div", { class: "act-bar" }, buttons),
    hint,
    confirmSlot,
  );
}

// ---- result review -------------------------------------------------------------------------------------

const IMPACTS = ["none", "weak", "moderate", "affects"];

// The user's review of a first-read result: check the proposed deviation impact, then pass it or return it with remarks.
// `changed`: the text is no longer the one the agent submitted.
export function resReviewPanel(ctx, n, { changed = false } = {}) {
  const fm = n.frontmatter || {};
  if (n.type !== "result" || fm.status !== "first-read" || !n.sha256) return null;
  const P = ctx.project;
  const ident = fm.id || n.stem;
  const proposed = IMPACTS.includes(fm.deviation_impact) ? fm.deviation_impact : "";
  const select = h("select", { class: "impact-select", "aria-label": tt("core.actions.deviationImpactAria") }, [proposed ? null : h("option", { value: "", selected: true }, tt("core.actions.chooseDots")), IMPACTS.map((v) => h("option", { value: v, selected: v === proposed ? true : null }, tt(`core.actions.impact.${v}`)))]);
  const remarks = h("textarea", { class: "note-input remarks-input", rows: "4", placeholder: tt("core.actions.remarksPh"), "aria-label": tt("core.actions.remarksAria"), maxlength: "2000" });
  const confirmSlot = h("div", { class: "confirm-slot" });
  const hint = h("p", { class: "muted small", "aria-live": "polite" });

  function review(verdict) {
    const impact = select.value ?? proposed;
    const text = (remarks.value ?? "").trim();
    if (verdict === "return" && !text) {
      clear(hint).append(tt("core.actions.needRemarksReturn"));
      return;
    }
    if (verdict === "pass" && !impact) {
      clear(hint).append(tt("core.actions.needImpactPass"));
      return;
    }
    clear(hint);
    openConfirm(confirmSlot, {
      title: verdict === "pass" ? tt("core.actions.passReviewTitle", { id: ident }) : tt("core.actions.returnRevisionTitle", { id: ident }),
      send: (dryRun) => ctx.post(`${projectPath(P)}/res/${enc(ident)}/review`, { expectedSha256: n.sha256, verdict, deviationImpact: impact || undefined, remarks: text || undefined, dryRun }),
      success: () => (verdict === "pass" ? tt("core.actions.resultConfirmed") : tt("core.actions.resultReturned")),
    });
  }

  const unlabelled = n.labelsNotApplicable || [];
  return h(
    "section",
    { class: "res-review", "aria-label": tt("core.actions.reviewThisResult") },
    h("h2", null, tt("core.actions.reviewThisResult")),
    h("p", { class: "muted small" }, tt("core.actions.reviewInstructions")),
    changed ? h("p", { class: "small res-review-changed" }, tt("core.actions.reviewChanged")) : null,
    unlabelled.length ? h("div", { class: "review-labels-na" }, h("p", { class: "small" }, tt("core.actions.reviewLabelsNa")), h("ul", { class: "small" }, unlabelled.map((e) => h("li", null, h("a", { href: `#/p/${enc(P)}/ev/${enc(e.id)}` }, e.id), e.reason ? ` — ${e.reason}` : "")))) : null,
    h("label", { class: "reason-label" }, tt("core.actions.deviationImpactLabel"), select),
    h("label", { class: "reason-label" }, tt("core.actions.remarksLabel"), remarks),
    h("div", { class: "act-bar" }, h("button", { type: "button", class: "btn primary", onclick: () => review("pass") }, icon("check"), tt("core.actions.passReview")), h("button", { type: "button", class: "btn", onclick: () => review("return") }, tt("core.actions.returnForRevision"))),
    hint,
    confirmSlot,
  );
}

// ---- manual TODOs ------------------------------------------------------------------------------------------

// A button that opens the add form. `manual` is the TODO payload's `{backend, writable, migrateCommand}`.
export function todoAddForm(ctx, manual) {
  if (!manual) return null;
  if (!manual.writable) return h("p", { class: "muted small" }, tt("core.actions.manualTodoHintPrefix"), h("code", null, manual.migrateCommand || "expnote todo migrate --apply"), tt("core.actions.manualTodoHintSuffix"));
  const P = ctx.project;
  const text = h("input", { type: "text", name: "text", class: "todo-text", placeholder: tt("core.actions.todoTextPh"), "aria-label": tt("core.actions.todoTextAria"), maxlength: "300", autocomplete: "off", required: true });
  const plan = h("select", { name: "plan", "aria-label": tt("core.actions.planOptionalAria") }, h("option", { value: "" }, tt("core.actions.noPlanOption")));
  const owner = h("select", { name: "owner", "aria-label": tt("core.actions.ownerAria") }, h("option", { value: "user" }, tt("core.actions.mineOption")), h("option", { value: "agent" }, tt("core.actions.agentOption")));
  const feedback = h("div", { class: "form-feedback" });
  const form = h("form", { class: "todo-add-form", hidden: true }, h("label", { class: "field" }, h("span", null, tt("core.actions.todoLabel")), text), h("label", { class: "field" }, h("span", null, tt("core.actions.planLabel")), plan), h("label", { class: "field" }, h("span", null, tt("core.actions.ownerLabel")), owner));
  const submit = h("button", { type: "submit", class: "btn primary" }, tt("core.actions.add"));
  const cancel = h("button", { type: "button", class: "btn" }, tt("core.actions.cancel"));
  form.append(h("div", { class: "act-bar" }, submit, cancel), feedback);
  let loaded = false;

  async function loadPlans() {
    if (loaded) return;
    loaded = true;
    try {
      const body = await ctx.api(`${projectPath(P)}/plans`);
      for (const p of body.data.plans) plan.append(h("option", { value: p.id }, p.id));
    } catch {
      /* the plan stays optional text-free; adding works without it */
    }
  }
  const toggle = (show) => {
    if (show) {
      form.removeAttribute("hidden");
      loadPlans();
      if (text.focus) text.focus();
    } else {
      form.setAttribute("hidden", "");
      clear(feedback);
    }
  };
  const openButton = h("button", { type: "button", class: "btn small", onclick: () => toggle(true) }, icon("list"), tt("core.actions.addTodo"));
  cancel.addEventListener("click", () => toggle(false));

  async function add(event) {
    event.preventDefault();
    const value = (text.value ?? "").trim();
    if (!value) {
      clear(feedback).append(h("p", { class: "muted small" }, tt("core.actions.writeFirst")));
      return;
    }
    submit.setAttribute("disabled", "");
    clear(feedback);
    try {
      const envelope = await ctx.post(`${projectPath(P)}/todos`, { text: value, plan: plan.value || undefined, owner: owner.value || "user" });
      const first = (envelope.data.changes || [])[0];
      toggle(false);
      text.value = "";
      toast(tt("core.actions.todoAdded", { id: envelope.data.id || "" }).replace("  ", " "), { journal: first ? first.journal || shownPath(first) : null });
      await refresh();
    } catch (error) {
      clear(feedback).append(errorPanel(error, { retry: () => add(event) }));
    }
    submit.removeAttribute("disabled");
  }
  form.addEventListener("submit", add);
  return h("div", { class: "todo-add" }, openButton, form);
}

// Mark a manual TODO done (or open again). Throws the API error; the caller says what went wrong.
async function setTodoDone(ctx, t, done) {
  const envelope = await ctx.post(`${projectPath(ctx.project)}/todos/${enc(t.id)}/done`, { done, expectedVersion: t.version });
  const first = (envelope.data.changes || [])[0];
  toast(done ? tt("core.actions.todoTicked") : tt("core.actions.todoReopened"), { journal: first ? first.journal || shownPath(first) : null });
  await refresh();
}

function toastWriteError(error) {
  const info = describeError(error);
  toast(info.message, { tone: "bad", action: info.reload ? { label: tt("core.actions.reload"), run: () => window.location.reload() } : null });
}

// Only a manual TODO in the store (it has a version) can be changed; a dropped one is final.
const changeable = (t) => t.source === "manual" && t.version != null && t.state !== "dropped";

// A checkbox for a manual TODO. A failed write puts the box back and says why.
export function todoTick(ctx, t) {
  if (!changeable(t)) return null;
  const box = h("input", { type: "checkbox", class: "todo-tick", "aria-label": tt("core.actions.markDoneAria", { message: formatUiText(t, "message") }), checked: t.state === "done" ? true : null });
  box.addEventListener("click", (event) => event.stopPropagation());
  box.addEventListener("change", async () => {
    const done = Boolean(box.checked);
    box.setAttribute("disabled", "");
    try {
      await setTodoDone(ctx, t, done);
    } catch (error) {
      box.checked = !done;
      toastWriteError(error);
    }
    box.removeAttribute("disabled");
  });
  return box;
}

// The same action as a button for the detail pane: "Mark done", or "Open again" for a ticked item.
export function todoDoneButton(ctx, t) {
  if (!changeable(t)) return null;
  const done = t.state !== "done";
  const button = h("button", { type: "button", class: done ? "btn primary" : "btn" }, icon("check"), done ? tt("core.actions.markDone") : tt("core.actions.openAgain"));
  button.addEventListener("click", async () => {
    button.setAttribute("disabled", "");
    try {
      await setTodoDone(ctx, t, done);
    } catch (error) {
      toastWriteError(error);
      button.removeAttribute("disabled");
    }
  });
  return button;
}

// ---- close a deviation ---------------------------------------------------------------------------------------

const oneLine = (text) => text.replace(/\s*\n\s*/g, " ").trim();

// "Close deviation": a textarea holding the current disposition, then the server's dry-run diff and Apply.
// `deviation` is the deviation payload of `GET .../deviations/{id}`; there is nothing to do once it is closed.
export function deviationCloseAction(ctx, deviation) {
  if (deviation.status === "closed" || !deviation.registerSha256) return null;
  const slot = h("div", { class: "confirm-slot" });
  const url = `${projectPath(ctx.project)}/deviations/${enc(deviation.id)}/close`;
  const open = () => {
    const disposition = h("textarea", { class: "reason-input", rows: "3", "aria-label": tt("core.actions.dispositionAria"), maxlength: "1000" }, deviation.disposition || "");
    disposition.value = deviation.disposition || "";
    const review = h("button", { type: "button", class: "btn primary" }, tt("core.actions.reviewChange"));
    const cancel = h("button", { type: "button", class: "btn" }, tt("core.actions.cancel"));
    const confirmSlot = h("div", { class: "confirm-slot" });
    const typed = () => oneLine(disposition.value ?? disposition.textContent ?? "");
    const lock = (locked) => {
      for (const control of [disposition, review]) (locked ? control.setAttribute("disabled", "") : control.removeAttribute("disabled"));
    };
    review.addEventListener("click", () => {
      lock(true);
      openConfirm(confirmSlot, {
        title: tt("core.actions.closeDeviationTitle", { id: deviation.id }),
        send: (dryRun) => ctx.post(url, { expectedSha256: deviation.registerSha256, disposition: typed(), dryRun }),
        success: () => tt("core.actions.deviationClosed", { id: deviation.id }),
        onClose: () => {
          lock(false);
          if (disposition.focus) disposition.focus();
        },
      });
    });
    cancel.addEventListener("click", () => clear(slot));
    const panel = h("section", { class: "confirm-panel", role: "group", "aria-label": tt("core.actions.closeDeviationTitle", { id: deviation.id }) }, h("h3", null, tt("core.actions.closeDeviationTitle", { id: deviation.id })), h("label", { class: "reason-label" }, tt("core.actions.dispositionLabel"), disposition), h("div", { class: "confirm-buttons" }, review, cancel), confirmSlot);
    panel.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        event.stopPropagation();
        clear(slot);
      }
    });
    clear(slot).append(panel);
    if (disposition.focus) disposition.focus();
  };
  return h("div", { class: "deviation-close" }, h("button", { type: "button", class: "btn primary", onclick: open }, icon("check"), tt("core.actions.closeDeviation")), slot);
}

// "Drop" for a manual TODO nobody will do: a reason, then the server's dry run and Apply. Dropping is final.
export function todoDropAction(ctx, t) {
  if (!changeable(t)) return null;
  const slot = h("div", { class: "confirm-slot" });
  const url = `${projectPath(ctx.project)}/todos/${enc(t.id)}/drop`;
  const open = () => {
    const reason = h("textarea", { class: "reason-input", rows: "2", "aria-label": tt("core.actions.dropReasonAria"), maxlength: "300" });
    const review = h("button", { type: "button", class: "btn primary" }, tt("core.actions.reviewChange"));
    const cancel = h("button", { type: "button", class: "btn" }, tt("core.actions.cancel"));
    const confirmSlot = h("div", { class: "confirm-slot" });
    const hint = h("p", { class: "muted small" }, tt("core.actions.dropHint"));
    const typed = () => oneLine(reason.value ?? reason.textContent ?? "");
    const lock = (locked) => {
      for (const control of [reason, review]) (locked ? control.setAttribute("disabled", "") : control.removeAttribute("disabled"));
    };
    review.addEventListener("click", () => {
      if (!typed()) {
        clear(hint).append(tt("core.actions.sayWhyDropped"));
        return;
      }
      lock(true);
      openConfirm(confirmSlot, {
        title: tt("core.actions.dropTitle", { id: t.id }),
        send: (dryRun) => ctx.post(url, { reason: typed(), expectedVersion: t.version, dryRun }),
        success: () => tt("core.actions.todoDropped", { id: t.id }),
        onClose: () => {
          lock(false);
          if (reason.focus) reason.focus();
        },
      });
    });
    cancel.addEventListener("click", () => clear(slot));
    const panel = h("section", { class: "confirm-panel", role: "group", "aria-label": tt("core.actions.dropTitle", { id: t.id }) }, h("h3", null, tt("core.actions.dropTitle", { id: t.id })), h("label", { class: "reason-label" }, tt("core.actions.dropWhyLabel"), reason), hint, h("div", { class: "confirm-buttons" }, review, cancel), confirmSlot);
    panel.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        event.stopPropagation();
        clear(slot);
      }
    });
    clear(slot).append(panel);
    if (reason.focus) reason.focus();
  };
  return h("div", { class: "todo-drop" }, h("button", { type: "button", class: "btn", onclick: open }, icon("close"), tt("core.actions.drop")), slot);
}

// ---- adopt a draft as a plan -------------------------------------------------------------------------------------

// What the server says an adoption would do besides the diffs: the move, the links that follow, the template sections the draft lacks.
function adoptSummary(data) {
  if (data.alreadyStandard && !data.moved) return h("p", { class: "muted" }, tt("core.actions.adoptAlready", { path: data.path, id: data.id }));
  const missing = data.missingSections || [];
  return h(
    "div",
    { class: "adopt-summary" },
    data.linkEdits ? h("p", { class: "small" }, tt(`core.actions.adoptLinks${data.linkEdits === 1 ? "1" : "n"}${data.linkFiles === 1 ? "1" : "n"}`, { links: data.linkEdits, files: data.linkFiles })) : null,
    (data.workspaceLinks || []).length ? h("p", { class: "small" }, tt("core.actions.adoptWorkspaceLinks", { links: data.workspaceLinks.length })) : null,
    h("p", { class: "small" }, tt("core.actions.adoptTextUnchanged")),
    missing.length ? h("div", { class: "block" }, h("h3", null, tt("core.actions.adoptMissingSections")), h("ul", { class: "gate-list" }, missing.map((name) => h("li", null, name)))) : h("p", { class: "ok-line" }, icon("check"), ` ${tt("core.actions.adoptHasAll")}`),
  );
}

// "Adopt as plan" for a `plan-draft-unadopted` TODO: id and title, then the server's dry run, then Apply.
export function planAdoptAction(ctx, t) {
  if (t.kind !== "plan-draft-unadopted" || !t.path || !t.sha256) return null;
  const slot = h("div", { class: "confirm-slot" });
  const url = `${projectPath(ctx.project)}/plans/adopt`;
  const open = () => {
    const planId = h("input", { type: "text", name: "id", value: t.suggestedId || "", "aria-label": tt("core.actions.planIdLabel"), placeholder: tt("core.actions.planIdLabel"), maxlength: "80", autocomplete: "off" });
    const title = h("input", { type: "text", name: "title", value: t.suggestedTitle || "", "aria-label": tt("core.actions.planTitleAria"), maxlength: "200", autocomplete: "off" });
    const review = h("button", { type: "button", class: "btn primary" }, tt("core.actions.reviewChange"));
    const cancel = h("button", { type: "button", class: "btn" }, tt("core.actions.cancel"));
    const confirmSlot = h("div", { class: "confirm-slot" });
    const typed = (input) => (input.value ?? input.getAttribute("value") ?? "").trim();
    const lock = (locked) => {
      for (const control of [planId, title, review]) (locked ? control.setAttribute("disabled", "") : control.removeAttribute("disabled"));
    };
    review.addEventListener("click", () => {
      lock(true);
      openConfirm(confirmSlot, {
        title: tt("core.actions.adoptTitle", { stem: t.stem }),
        send: (dryRun) => ctx.post(url, { note: t.path, id: typed(planId), title: typed(title) || undefined, expectedSha256: t.sha256, dryRun }),
        success: (result) => tt("core.actions.adoptedToast", { id: result.id }),
        details: adoptSummary,
        onClose: () => {
          lock(false);
          if (planId.focus) planId.focus();
        },
      });
    });
    cancel.addEventListener("click", () => clear(slot));
    const panel = h(
      "section",
      { class: "confirm-panel", role: "group", "aria-label": tt("core.actions.adoptTitle", { stem: t.stem }) },
      h("h3", null, tt("core.actions.adoptTitle", { stem: t.stem })),
      h("label", { class: "field" }, h("span", null, tt("core.actions.planIdLabel")), planId),
      h("label", { class: "field" }, h("span", null, tt("core.actions.planTitleLabel")), title),
      h("div", { class: "confirm-buttons" }, review, cancel),
      confirmSlot,
    );
    panel.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        event.stopPropagation();
        clear(slot);
      }
    });
    clear(slot).append(panel);
    if (planId.focus) planId.focus();
  };
  return h("div", { class: "plan-adopt" }, h("button", { type: "button", class: "btn primary", onclick: open }, icon("check"), tt("core.actions.adoptAsPlan")), slot);
}
