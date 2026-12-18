// Settings > Documents: which documents can be annotated and which can be edited in the
// Web UI. A switch has a value per layer (this project, all projects, built in) and the
// most specific layer that sets it wins; a document that is locked (not a draft, frozen,
// an old version, a linked workspace) stays locked whatever the switches say.
//
// Writing is the user's act: the PUT carries the page's write token, and the server
// records every change in the audit log.
import { bind, formatError, onLangChange, t } from "/research/i18n-research.js";
import { clear, h } from "/research/ui.js";

const SWITCHES = ["annotate", "edit"];
const KIND_LABELS = {
  plan: "core.docCaps.kind.plan",
  evidence: "core.docCaps.kind.evidence",
  result: "core.docCaps.kind.result",
  analysis: "core.docCaps.kind.analysis",
  runs_doc: "core.docCaps.kind.runsDoc",
  methodology: "core.docCaps.kind.methodology",
};
const SCOPE_LABELS = { project: "core.docCaps.scope.project", global: "core.docCaps.scope.global" };
const SOURCE_LABELS = {
  project: "core.docCaps.source.project",
  global: "core.docCaps.source.global",
  builtin: "core.docCaps.source.builtin",
};

const toValue = (stored) => (stored === true ? "true" : stored === false ? "false" : "inherit");
const fromValue = (text) => (text === "true" ? true : text === "false" ? false : "inherit");

export function wireDocumentSettings({ panel, api, put }) {
  let project = null;
  let scope = "global";
  let state = null; // { global: payload, project: payload|null }
  let saving = false;
  let loadId = 0;
  let status = null;

  const text = (tag, attrs, key, params) => {
    const node = h(tag, attrs, t(key, params));
    bind(node, "text", (lang) => lang.t(key, params));
    return node;
  };

  function say(key, kind = "") {
    if (!status) return;
    status.setAttribute("class", `settings-note small ${kind}`.trim());
    status.textContent = key ? t(key) : "";
    if (key) bind(status, "text", (lang) => lang.t(key));
  }

  function view() {
    return scope === "project" && state?.project ? state.project : state?.global;
  }

  function selectFor(row, name) {
    const id = `doccaps-${scope}-${row.kind}-${name}`;
    const options = [
      ["inherit", "core.docCaps.value.inherit"],
      ["true", "core.docCaps.value.on"],
      ["false", "core.docCaps.value.off"],
    ].map(([value, key]) => text("option", { value }, key));
    const select = h("select", { id, name: `${row.kind}-${name}`, disabled: saving }, options);
    select.value = toValue(row[name][scope]);
    select.addEventListener("change", () => change(row.kind, name, fromValue(select.value)));
    const label = text("label", { for: id, class: "sr-only" }, `core.docCaps.switch.${name}`);
    const effective = row[name];
    const sourceKey = SOURCE_LABELS[effective.source] || SOURCE_LABELS.builtin;
    const note = h("span", { class: "doc-caps-effective small muted" },
      text("span", { class: `doc-caps-state ${effective.value ? "on" : "off"}` },
        effective.value ? "core.docCaps.value.on" : "core.docCaps.value.off"),
      " · ",
      text("span", null, sourceKey));
    return h("td", null, h("div", { class: "doc-caps-cell" }, label, select, note));
  }

  function table(payload) {
    const head = h("tr", null,
      text("th", { scope: "col" }, "core.docCaps.col.kind"),
      ...SWITCHES.map((name) => text("th", { scope: "col" }, `core.docCaps.switch.${name}`)));
    const rows = payload.kinds.map((row) => {
      const label = text("th", { scope: "row" }, KIND_LABELS[row.kind] || KIND_LABELS.plan);
      if (row.fixed) {
        return h("tr", { class: "doc-caps-fixed" }, label,
          text("td", { colspan: String(SWITCHES.length), class: "muted small" }, "core.docCaps.fixed"));
      }
      return h("tr", null, label, ...SWITCHES.map((name) => selectFor(row, name)));
    });
    return h("table", { class: "doc-caps-table" }, h("thead", null, head), h("tbody", null, rows));
  }

  function draw() {
    clear(panel);
    const intro = text("p", { class: "settings-note small" }, "core.docCaps.intro");
    const tabs = h("div", { class: "doc-caps-scope", role: "group" });
    bind(tabs, "aria-label", (lang) => lang.t("core.docCaps.scope.label"));
    for (const name of project ? ["project", "global"] : ["global"]) {
      const button = text("button", {
        type: "button", class: "btn small", "aria-pressed": String(name === scope),
        onclick: () => { scope = name; draw(); },
      }, SCOPE_LABELS[name]);
      tabs.append(button);
    }
    status = h("p", { class: "settings-note small", role: "status" });
    const lock = text("p", { class: "settings-note small muted" }, "core.docCaps.locks");
    panel.append(intro, tabs, table(view()), lock, status);
    const path = state?.global?.path;
    if (scope === "global" && path) panel.append(h("p", { class: "settings-note small muted" }, path));
  }

  async function fetchAll(requestProject) {
    const request = ++loadId;
    clear(panel).append(text("p", { role: "status", class: "muted" }, "core.docCaps.loading"));
    try {
      const globalPayload = (await api("/document-capabilities")).data;
      const projectPayload = requestProject
        ? (await api(`/projects/${encodeURIComponent(requestProject)}/document-capabilities`)).data
        : null;
      if (request !== loadId) return;
      state = { global: globalPayload, project: projectPayload };
      if (!projectPayload) scope = "global";
      draw();
    } catch (error) {
      if (request !== loadId) return;
      clear(panel).append(h("p", { role: "alert", class: "error" }, formatError(error)));
    }
  }

  async function change(kind, name, value) {
    if (saving) return;
    saving = true;
    const url = scope === "project" && project
      ? `/projects/${encodeURIComponent(project)}/document-capabilities`
      : "/document-capabilities";
    try {
      await put(url, { kind, [name]: value });
      saving = false;
      await fetchAll(project);
      say("core.docCaps.saved");
    } catch (error) {
      saving = false;
      draw();
      if (status) {
        status.setAttribute("class", "settings-note small error");
        status.textContent = formatError(error);
      }
    }
  }

  onLangChange(() => { if (state && panel.childNodes?.length) draw(); });

  return {
    open(currentProject) {
      project = currentProject || null;
      scope = project ? "project" : "global";
      return fetchAll(project);
    },
    reset() {
      loadId += 1;
      state = null;
      clear(panel);
    },
    isSaving() { return saving; },
  };
}
