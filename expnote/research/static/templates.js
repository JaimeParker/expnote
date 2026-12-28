import { bind, formatError, getLang, onLangChange, t } from "/research/i18n-research.js";
import { clear, errorBox, h, liveLabel, prose } from "/research/ui.js";

const TITLES = {
  plan: () => t("core.templates.title.plan"),
  exec: () => t("core.templates.title.exec"),
  ev: () => t("core.templates.title.ev"),
  appendix: () => t("core.templates.title.appendix"),
  res: () => t("core.templates.title.res"),
  analysis: () => t("core.templates.title.analysis"),
  methodology: () => t("core.templates.title.methodology"),
};
const TITLE_KEYS = { plan: "core.templates.title.plan", exec: "core.templates.title.exec", ev: "core.templates.title.ev", appendix: "core.templates.title.appendix", res: "core.templates.title.res", analysis: "core.templates.title.analysis", methodology: "core.templates.title.methodology" };
const SCOPE_KEYS = { project: "core.templates.scope.project", global: "core.templates.scope.global" };
const SCOPES = {
  project: () => t("core.templates.scope.project"),
  global: () => t("core.templates.scope.global"),
};

// One template editor over one scope: "project" (which source new documents use,
// and the project's own files) or "global" (the templates of all projects).
export function wireTemplates({ panel, api, post, scope, onSaved }) {
  const prefix = scope === "global" ? "global-template" : "template";
  let path = null;
  let catalog = null;
  let selected = null;
  let editor = null;
  let saving = false;
  let loadId = 0;
  let optgroups = [];
  onLangChange(({ lang }) => {
    for (const group of optgroups) group.setAttribute("label", t(group.dataset.i18nKey, undefined, { lang }));
  });

  function entries() {
    return scope === "global" ? catalog.templates : [...catalog.templates, ...catalog.references];
  }

  function current() {
    return entries().find((row) => row.id === selected);
  }

  function dirty() {
    return Boolean(editor && editor.value !== current().files[scope].text);
  }

  function canDiscard() {
    return !dirty() || window.confirm(t("core.templates.discardConfirm"));
  }

  function reset() {
    loadId += 1;
    path = catalog = selected = editor = null;
    clear(panel);
  }

  async function load(requestPath) {
    path = requestPath;
    const request = ++loadId;
    editor = null;
    clear(panel).append(h("p", { role: "status", class: "muted" }, t("core.templates.loading")));
    try {
      const { data } = await api(requestPath);
      if (request !== loadId) return;
      catalog = data;
      selected = entries().some((row) => row.id === selected) ? selected : catalog.templates[0].id;
      render();
    } catch (error) {
      if (request !== loadId) return;
      clear(panel).append(errorBox(error, () => load(requestPath)));
    }
  }

  function open(project) {
    if (path) return;
    if (project) load(`/projects/${encodeURIComponent(project)}/templates`);
    else clear(panel).append(h("p", { class: "muted" }, t("core.templates.selectProject")));
  }

  function picker(id, labelKey, options, value, change) {
    const label = h("span", null, t(labelKey));
    bind(label, "text", (api) => api.t(labelKey));
    const select = h("select", {
      id, onchange() {
        if (!saving) change(select.value);
      },
    }, options);
    select.value = value;
    return {
      control: select,
      field: h("div", { class: "template-field" }, h("label", { for: id }, label), select),
    };
  }

  // Which template new documents of this kind get, and where the shared one is edited.
  function inheritance(row) {
    const line = (key, extra) => {
      return h("p", { class: "settings-note small template-inherit" }, liveLabel(key), " ", extra);
    };
    if (scope === "global") return line("core.templates.inheritDefaults");
    if (!row.source) return null; // a reference file has no shared counterpart
    const link = h("a", { href: "#/settings/personal/defaults" }, t("core.templates.openDefaults"));
    bind(link, "text", (api) => api.t("core.templates.openDefaults"));
    return line(row.effectiveSource === "project" ? "core.templates.usesProject" : "core.templates.usesGlobal", link);
  }

  function scopeOptions(projectDisabled) {
    return Object.entries(SCOPES).map(([value, label]) => {
      const option = h("option", { value, disabled: value === "project" && projectDisabled }, label());
      bind(option, "text", (api) => api.t(SCOPE_KEYS[value]));
      return option;
    });
  }

  function render({ draft, status } = {}) {
    const row = current();
    const file = row.files[scope];
    const generated = Boolean(row.source);
    const message = h("p", { class: "template-message small", role: "status", hidden: !status }, status);
    const failure = h("p", { class: "appearance-warning small", role: "alert", hidden: true });
    const preview = h("section", { class: "template-preview", "aria-label": t("core.templates.renderedExample"), hidden: true });
    bind(preview, "aria-label", (api) => api.t("core.templates.renderedExample"));
    const reload = h("button", {
      class: "btn small", type: "button", hidden: true,
      onclick: () => { if (canDiscard()) load(path); },
    }, t("core.templates.reloadSaved"));
    bind(reload, "text", (api) => api.t("core.templates.reloadSaved"));
    optgroups = [];
    const docGroup = h("optgroup", { label: t("core.templates.docTemplates") },
      catalog.templates.map((item) => {
        const option = h("option", { value: item.id }, TITLES[item.id] ? TITLES[item.id]() : item.id);
        if (TITLE_KEYS[item.id]) bind(option, "text", (api) => api.t(TITLE_KEYS[item.id]));
        return option;
      }));
    docGroup.dataset.i18nKey = "core.templates.docTemplates";
    optgroups.push(docGroup);
    const refGroup = scope === "project" && catalog.references.length ? h("optgroup", { label: t("core.templates.projectRefs") },
      catalog.references.map((item) => h("option", { value: item.id }, item.id))) : null;
    if (refGroup) { refGroup.dataset.i18nKey = "core.templates.projectRefs"; optgroups.push(refGroup); }
    const documentPicker = picker(`${prefix}-document`, "core.templates.document", [docGroup, refGroup], selected, (value) => {
      if (!canDiscard()) {
        documentPicker.control.value = selected;
        return;
      }
      selected = value;
      render();
      panel.querySelector?.(`#${prefix}-document`)?.focus();
    });
    const used = scope === "project" && generated && picker(
      `${prefix}-source`, "core.templates.useForNew", scopeOptions(!row.files.project.saved), row.source,
      (value) => operate("select", value),
    );

    editor = h("textarea", { id: `${prefix}-markdown`, rows: 15, spellcheck: "false", oninput: changed });
    editor.value = draft ?? file.text;
    const save = h("button", { class: "btn small primary", type: "submit" }, t("core.templates.save"));
    bind(save, "text", (api) => api.t("core.templates.save"));
    const restore = h("button", {
      class: "btn small", type: "button", disabled: !file.canRestore,
      onclick: () => { if (canDiscard()) operate("restore"); },
    }, t("core.templates.restore"));
    bind(restore, "text", (api) => api.t("core.templates.restore"));
    const previewButton = h("button", {
      class: "btn small", type: "button", onclick: () => operate("preview"),
    }, t("core.templates.previewExample"));
    bind(previewButton, "text", (api) => api.t("core.templates.previewExample"));

    const editorLabel = generated ? t("core.templates.scopeMd", { scope: SCOPES[scope]() }) : t("core.templates.refMd");
    const editorLabelEl = h("span", null, editorLabel);
    bind(editorLabelEl, "text", (api) => generated ? api.t("core.templates.scopeMd", { scope: api.t(SCOPE_KEYS[scope]) }) : api.t("core.templates.refMd"));
    const fields = h("fieldset", null,
      h("div", { class: "template-fields" }, documentPicker.field, used && used.field),
      used && row.effectiveSource !== row.source
        ? h("p", { class: "appearance-warning small", role: "status" }, t("core.templates.projectMissingGlobal"))
        : null,
      h("p", { class: "template-path small muted" },
        !file.saved && generated ? (scope === "global" ? t("core.templates.builtinStart") : t("core.templates.startFromGlobal")) : null,
        file.path,
      ),
      generated ? h("details", { class: "template-variables small" },
        h("summary", null, (() => { const s = h("span", null, t("core.templates.variables")); bind(s, "text", (api) => api.t("core.templates.variables")); return s; })()),
        row.variables.map((name) => h("code", null, `{{${name}}}`)),
      ) : null,
      h("div", { class: "template-workspace" },
        h("div", { class: "template-field template-editor" }, h("label", { for: `${prefix}-markdown` }, editorLabelEl), editor),
        preview,
      ),
      h("div", { class: "template-actions" }, previewButton, restore, reload, save),
    );
    clear(panel).append(
      scope === "project" ? h("p", { class: "template-project small muted" }, catalog.projectName) : null,
      inheritance(row),
      h("form", { class: "template-form", onsubmit(event) { event.preventDefault(); operate("save"); } }, fields, failure, message),
    );
    setSaveState();

    function setSaveState() {
      if (dirty() || !file.saved) save.removeAttribute("disabled");
      else save.setAttribute("disabled", "");
    }

    function changed() {
      setSaveState();
      message.setAttribute("hidden", "");
      preview.setAttribute("hidden", "");
    }

    async function operate(action, targetScope = scope) {
      if (saving || (action === "save" && save.hasAttribute("disabled"))) return;
      saving = true;
      fields.setAttribute("disabled", "");
      panel.setAttribute("aria-busy", "true");
      failure.setAttribute("hidden", "");
      message.setAttribute("hidden", "");
      reload.setAttribute("hidden", "");
      try {
        const { data } = await post(path, {
          action, id: selected, scope: targetScope,
          expectedVersion: action === "select" ? row.selectionVersion : file.version,
          text: ["save", "preview"].includes(action) ? editor.value : undefined,
        });
        if (action === "preview") {
          const previewHeading = h("h3", null, t("core.templates.renderedExample"));
          bind(previewHeading, "text", (api) => api.t("core.templates.renderedExample"));
          const generatedSummary = h("span", null, t("core.templates.generatedMd"));
          bind(generatedSummary, "text", (api) => api.t("core.templates.generatedMd"));
          clear(preview).append(
            previewHeading, prose(data.html),
            h("details", null, h("summary", null, generatedSummary), h("pre", null, data.text)),
          );
          preview.removeAttribute("hidden");
        } else {
          const input = action === "select" && dirty() ? editor.value : undefined;
          catalog = data;
          if (action !== "select") onSaved?.();
          render({
            draft: input,
            status: action === "select" ? t("core.templates.usingScope", { scope: getLang() === "zh" ? SCOPES[targetScope]() : SCOPES[targetScope]().toLowerCase() })
              : action === "restore" ? t("core.templates.previousRestored") : t("core.templates.saved"),
          });
          panel.querySelector?.(`#${prefix}-markdown`)?.focus();
        }
      } catch (error) {
        if (used) used.control.value = row.source;
        failure.textContent = formatError(error).message || error.message;
        failure.removeAttribute("hidden");
        if (error.code === "CAS_MISMATCH") reload.removeAttribute("hidden");
      } finally {
        saving = false;
        panel.removeAttribute("aria-busy");
        fields.removeAttribute("disabled");
      }
    }
  }

  return { open, reset, canDiscard, dirty, isSaving: () => saving };
}
