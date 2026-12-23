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

// The General (home layout), Appearance and Typography sections write
// research-layout.toml: a change applies at once and is saved by itself (a slider
// previews while it moves and saves on release). A section's Restore defaults
// resets and saves only that section's keys. Formulas always keep KaTeX's own
// LaTeX fonts, so they have no setting here.
// `alert` is one page-level node for save errors, so a failure stays in view
// whichever Settings section is showing.
export function wireAppearance({ panes, alert, api, post, onApply }) {
  const root = document.documentElement;
  const system = window.matchMedia("(prefers-color-scheme: dark)");
  let defaults = DEFAULTS;
  let saved = DEFAULTS;
  let pending = {}; // changed keys the server has not confirmed yet
  let writes = Promise.resolve();
  let saving = 0;
  let savedTimer = null;
  const shown = () => ({ ...saved, ...pending });

  function applyTheme() {
    const theme = shown().theme;
    root.setAttribute("data-theme", theme === "system" ? (system.matches ? "dark" : "light") : theme);
  }

  function apply() {
    const settings = shown();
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
      oninput: () => preview({ [name]: Number(input.value) }),
      onchange: () => change({ [name]: Number(input.value) }),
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
    const input = h("select", { id, name, onchange: () => change({ [name]: input.value }) }, optionEls);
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
    general: ["home_layout"],
    appearance: ["theme", "density"],
    typography: ["ui_font", "code_font", "ui_font_size", "prose_font_size"],
  };
  const NOTES = { typography: ["common.appearance.fontOnly", "common.appearance.fontNote", "common.appearance.mathNote"] };

  const warnings = [];
  const statuses = {}; // by section: the brief "Saved"
  const failures = [alert];
  for (const [pane, keys] of Object.entries(PANE_KEYS)) {
    const warning = h("p", { class: "appearance-warning small", role: "status", hidden: true });
    const restoreButton = h("button", { type: "button", class: "btn small ghost", onclick: () => restoreDefaults(keys) }, t("common.appearance.restoreDefaults"));
    bind(restoreButton, "text", (api) => api.t("common.appearance.restoreDefaults"));
    const status = h("span", { class: "settings-saved small", role: "status" });
    panes[pane].append(warning, h("div", { class: "appearance-controls", "data-pane": pane },
      keys.map((key) => controls[key].row),
      (NOTES[pane] || []).map(note),
      h("div", { class: "appearance-actions" }, restoreButton, status),
    ));
    statuses[pane] = status;
    warnings.push(warning);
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

  function markSaved(panesShown) {
    clearTimeout(savedTimer);
    for (const [pane, status] of Object.entries(statuses)) {
      status.textContent = panesShown.includes(pane) ? t("common.settings.saved") : "";
    }
    if (panesShown.length) savedTimer = setTimeout(() => markSaved([]), 2000);
    savedTimer?.unref?.();
  }

  function refresh() {
    const settings = shown();
    for (const [name, control] of Object.entries(controls)) control.set(settings[name]);
    apply();
  }

  // Show a value without saving it (a slider still moving).
  function preview(values) {
    Object.assign(pending, values);
    refresh();
  }

  function change(values) {
    markSaved([]);
    message(failures, "");
    preview(values);
    saving += 1;
    writes = writes.then(() => write(values));
  }

  // Writes are in order, each with every key: the saved values plus this change.
  async function write(values) {
    const sent = Object.entries(values);
    const settled = () => {
      // A newer change to the same key stays pending: its own write is queued.
      for (const [name, value] of sent) if (pending[name] === value) delete pending[name];
    };
    try {
      const { data } = await post("/layout", { ...saved, ...values });
      saved = { ...DEFAULTS, ...data.settings };
      settled();
      message(warnings, "");
      markSaved(Object.keys(PANE_KEYS).filter((pane) => PANE_KEYS[pane].some((key) => key in values)));
    } catch (error) {
      settled();
      message(failures, formatError(error).message || t("common.appearance.couldNotSave", { file: FILE }));
    } finally {
      saving -= 1;
      refresh();
    }
  }

  function restoreDefaults(keys) {
    change(Object.fromEntries(keys.map((key) => [key, defaults[key]])));
  }

  apply();
  system.addEventListener?.("change", applyTheme);

  return {
    isSaving: () => saving > 0,
    // Show what is saved (or on its way there) each time a section opens.
    open() {
      message(failures, "");
      markSaved([]);
      refresh();
    },
    // Leaving the page: a slider preview that was never released is dropped.
    cancel() {
      if (saving) return;
      pending = {};
      apply();
    },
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
