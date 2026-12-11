import { bind, formatError, getLang, t } from "/research/i18n-research.js";
import { h } from "/research/ui.js";

const DEFAULTS = {
  ui_font_size: 15,
  prose_font_size: 17,
  density: "comfortable",
  theme: "system",
  home_layout: "default",
  ui_font: "default",
  code_font: "jetbrains",
};

const FILE = "research-layout.toml";

// The Appearance and Typography panes edit one draft of research-layout.toml:
// each pane previews live, and its Save writes every key; its Restore
// defaults resets only that pane's keys. Formulas always keep KaTeX's own
// LaTeX fonts, so they have no setting here.
// `alert` is one dialog-level node for save errors, so a failure stays in view
// whichever Settings tab is showing.
export function wireAppearance({ panes, alert, api, post, onApply, onDone }) {
  const root = document.documentElement;
  const system = window.matchMedia("(prefers-color-scheme: dark)");
  let defaults = DEFAULTS;
  let saved = DEFAULTS;
  let draft = null;
  let saving = false;

  function applyTheme() {
    const theme = (draft || saved).theme;
    root.setAttribute("data-theme", theme === "system" ? (system.matches ? "dark" : "light") : theme);
  }

  function apply() {
    const settings = draft || saved;
    root.style.setProperty("--ui-font-size", `${settings.ui_font_size}px`);
    root.style.setProperty("--prose-font-size", `${settings.prose_font_size}px`);
    root.setAttribute("data-density", settings.density);
    root.setAttribute("data-ui-font", settings.ui_font);
    root.setAttribute("data-code-font", settings.code_font);
    applyTheme();
    onApply(settings.home_layout);
  }

  function range(name, labelKey, min, max) {
    const id = `appearance-${name}`;
    const output = h("output", { for: id });
    const input = h("input", {
      id, name, type: "range", min, max, step: 1,
      oninput: () => change(name, Number(input.value)),
    });
    const label = h("label", { for: id }, t(labelKey));
    bind(label, "text", (api) => api.t(labelKey));
    return {
      row: h("div", { class: "appearance-field" }, label, output, input),
      set(value) {
        input.value = String(value);
        output.textContent = `${value}px`;
      },
    };
  }

  function select(name, labelKey, options) {
    const id = `appearance-${name}`;
    const optionEls = options.map(([value, textKey]) => {
      const opt = h("option", { value }, t(textKey));
      bind(opt, "text", (api) => api.t(textKey));
      return opt;
    });
    const input = h("select", { id, name, onchange: () => change(name, input.value) }, optionEls);
    const label = h("label", { for: id }, t(labelKey));
    bind(label, "text", (api) => api.t(labelKey));
    return {
      row: h("div", { class: "appearance-field" }, label, input),
      set(value) { input.value = value; },
    };
  }

  function note(key) {
    const node = h("p", { class: "settings-note small" }, t(key));
    bind(node, "text", (api) => api.t(key));
    return node;
  }

  const controls = {
    theme: select("theme", "common.appearance.theme", [["system", "common.appearance.theme.system"], ["light", "common.appearance.theme.light"], ["dark", "common.appearance.theme.dark"]]),
    density: select("density", "common.appearance.density", [["comfortable", "common.appearance.density.comfortable"], ["compact", "common.appearance.density.compact"]]),
    home_layout: select("home_layout", "common.appearance.homeLayout", [
      ["default", "common.appearance.homeLayout.default"], ["task-first", "common.appearance.homeLayout.taskFirst"], ["single-column", "common.appearance.homeLayout.singleColumn"],
    ]),
    ui_font: select("ui_font", "common.appearance.uiFont", [
      ["default", "common.appearance.uiFont.default"], ["system", "common.appearance.uiFont.system"], ["source-han", "common.appearance.uiFont.sourceHan"],
    ]),
    code_font: select("code_font", "common.appearance.codeFont", [
      ["jetbrains", "common.appearance.codeFont.jetbrains"], ["system", "common.appearance.codeFont.system"],
    ]),
    ui_font_size: range("ui_font_size", "common.appearance.uiFontSize", 13, 20),
    prose_font_size: range("prose_font_size", "common.appearance.proseFontSize", 14, 24),
  };
  const PANE_KEYS = {
    appearance: ["theme", "density", "home_layout"],
    typography: ["ui_font", "code_font", "ui_font_size", "prose_font_size"],
  };
  const NOTES = { typography: ["common.appearance.fontNote", "common.appearance.mathNote"] };

  const warnings = [];
  const failures = [alert];
  const fieldsets = [];
  for (const [pane, keys] of Object.entries(PANE_KEYS)) {
    const warning = h("p", { class: "appearance-warning small", role: "status", hidden: true });
    const restoreButton = h("button", { type: "button", class: "btn small ghost", onclick: () => restoreDefaults(keys) }, t("common.appearance.restoreDefaults"));
    bind(restoreButton, "text", (api) => api.t("common.appearance.restoreDefaults"));
    const cancelButton = h("button", { type: "button", class: "btn small", onclick: () => { cancel(); open(); onDone(); } }, t("common.actions.cancel"));
    bind(cancelButton, "text", (api) => api.t("common.actions.cancel"));
    const saveButton = h("button", { type: "submit", class: "btn small primary" }, t("common.actions.save"));
    bind(saveButton, "text", (api) => api.t("common.actions.save"));
    const fieldset = h("fieldset", null,
      keys.map((key) => controls[key].row),
      (NOTES[pane] || []).map(note),
      h("div", { class: "appearance-actions" }, restoreButton, cancelButton, saveButton),
    );
    panes[pane].append(warning, h("form", { onsubmit: save }, fieldset));
    warnings.push(warning);
    fieldsets.push(fieldset);
  }

  function localizeWarning(text) {
    if (!text || getLang() === "mixed") return text;
    if (text.startsWith("Could not read ")) return t("common.appearance.couldNotLoad", { file: FILE });
    const m = /^Using defaults for (.+) in research-layout\.toml\.$/.exec(text);
    if (m) return t("common.appearance.usingDefaultsFor", { fields: m[1], file: FILE });
    return text;
  }

  function message(nodes, text) {
    for (const node of nodes) {
      node.textContent = text || "";
      if (text) node.removeAttribute("hidden");
      else node.setAttribute("hidden", "");
    }
  }

  function preview() {
    for (const [name, control] of Object.entries(controls)) control.set(draft[name]);
    apply();
  }

  function change(name, value) {
    draft[name] = value;
    controls[name].set(value);
    apply();
  }

  function restoreDefaults(keys) {
    for (const key of keys) draft[key] = defaults[key];
    preview();
  }

  function cancel() {
    if (saving || draft === null) return;
    draft = null;
    apply();
  }

  function open() {
    if (draft !== null) return;
    draft = { ...saved };
    message(failures, "");
    preview();
  }

  function busy(on) {
    for (const fieldset of fieldsets) {
      if (on) fieldset.setAttribute("disabled", "");
      else fieldset.removeAttribute("disabled");
    }
    for (const pane of Object.values(panes)) {
      if (on) pane.setAttribute("aria-busy", "true");
      else pane.removeAttribute("aria-busy");
    }
  }

  async function save(event) {
    event.preventDefault();
    if (saving || draft === null) return;
    saving = true;
    busy(true);
    message(failures, "");
    let success = false;
    try {
      const { data } = await post("/layout", draft);
      saved = { ...DEFAULTS, ...data.settings };
      message(warnings, "");
      success = true;
    } catch (error) {
      message(failures, formatError(error).message || t("common.appearance.couldNotSave", { file: FILE }));
    } finally {
      saving = false;
      busy(false);
    }
    if (success) {
      cancel();
      open();
      onDone();
    }
  }

  apply();
  system.addEventListener?.("change", applyTheme);

  return {
    isSaving: () => saving,
    open, cancel,
    async load() {
      try {
        const { data } = await api("/layout");
        // A payload from an older server (or the static demo) may lack the
        // newer keys: fill them from the built-in defaults.
        saved = { ...DEFAULTS, ...data.settings };
        defaults = { ...DEFAULTS, ...data.defaults };
        message(warnings, localizeWarning(data.warning));
      } catch {
        message(warnings, t("common.appearance.couldNotLoad", { file: FILE }));
      }
      apply();
    },
  };
}
