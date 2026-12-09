import { bind, formatError, getLang, t } from "/research/i18n-research.js";
import { h } from "/research/ui.js";

const DEFAULTS = {
  ui_font_size: 15,
  prose_font_size: 17,
  density: "comfortable",
  theme: "system",
  home_layout: "default",
};

const FILE = "research-layout.toml";

export function wireAppearance({ panel, api, post, onApply, onDone }) {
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

  const controls = {
    ui_font_size: range("ui_font_size", "common.appearance.uiFontSize", 13, 20),
    prose_font_size: range("prose_font_size", "common.appearance.proseFontSize", 14, 24),
    density: select("density", "common.appearance.density", [["comfortable", "common.appearance.density.comfortable"], ["compact", "common.appearance.density.compact"]]),
    theme: select("theme", "common.appearance.theme", [["system", "common.appearance.theme.system"], ["light", "common.appearance.theme.light"], ["dark", "common.appearance.theme.dark"]]),
    home_layout: select("home_layout", "common.appearance.homeLayout", [
      ["default", "common.appearance.homeLayout.default"], ["task-first", "common.appearance.homeLayout.taskFirst"], ["single-column", "common.appearance.homeLayout.singleColumn"],
    ]),
  };
  const warning = h("p", { class: "appearance-warning small", role: "status", hidden: true });
  const failure = h("p", { class: "appearance-warning small", role: "alert", hidden: true });
  const restoreButton = h("button", { type: "button", class: "btn small ghost", onclick: restoreDefaults }, t("common.appearance.restoreDefaults"));
  bind(restoreButton, "text", (api) => api.t("common.appearance.restoreDefaults"));
  const cancelButton = h("button", { type: "button", class: "btn small", onclick: () => { cancel(); open(); onDone(); } }, t("common.actions.cancel"));
  bind(cancelButton, "text", (api) => api.t("common.actions.cancel"));
  const saveButton = h("button", { type: "submit", class: "btn small primary" }, t("common.actions.save"));
  bind(saveButton, "text", (api) => api.t("common.actions.save"));
  const fieldset = h("fieldset", null,
    Object.values(controls).map(({ row }) => row),
    h("div", { class: "appearance-actions" }, restoreButton, cancelButton, saveButton),
  );
  panel.append(warning, h("form", { onsubmit: save }, fieldset, failure));

  function localizeWarning(text) {
    if (!text || getLang() === "mixed") return text;
    if (text.startsWith("Could not read ")) return t("common.appearance.couldNotLoad", { file: FILE });
    const m = /^Using defaults for (.+) in research-layout\.toml\.$/.exec(text);
    if (m) return t("common.appearance.usingDefaultsFor", { fields: m[1], file: FILE });
    return text;
  }

  function message(node, text) {
    node.textContent = text || "";
    if (text) node.removeAttribute("hidden");
    else node.setAttribute("hidden", "");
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

  function restoreDefaults() {
    draft = { ...defaults };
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
    message(failure, "");
    preview();
  }

  async function save(event) {
    event.preventDefault();
    if (saving || draft === null) return;
    saving = true;
    fieldset.setAttribute("disabled", "");
    panel.setAttribute("aria-busy", "true");
    message(failure, "");
    let success = false;
    try {
      const { data } = await post("/layout", draft);
      saved = data.settings;
      message(warning, "");
      success = true;
    } catch (error) {
      message(failure, formatError(error).message || t("common.appearance.couldNotSave", { file: FILE }));
    } finally {
      saving = false;
      fieldset.removeAttribute("disabled");
      panel.removeAttribute("aria-busy");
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
        saved = data.settings;
        defaults = data.defaults;
        message(warning, localizeWarning(data.warning));
      } catch {
        message(warning, t("common.appearance.couldNotLoad", { file: FILE }));
      }
      apply();
    },
  };
}
