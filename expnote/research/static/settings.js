import { wireAppearance } from "/research/appearance.js";
import { wireAvatarSettings } from "/research/avatar-settings.js";
import { wireDocumentSettings } from "/research/documents-settings.js";
import { LANGUAGES, bind, getLang, onLangChange, setLang, t } from "/research/i18n-research.js";
import { wireTemplates } from "/research/templates.js";
import { wireThemeEditor } from "/research/theme-editor.js";
import { h, icon } from "/research/ui.js";

const TAB_KEYS = {
  General: "common.settings.tab.general",
  Appearance: "common.settings.tab.appearance",
  Typography: "common.settings.tab.typography",
  Theme: "common.settings.tab.theme",
  Documents: "common.settings.tab.documents",
  Avatars: "common.settings.tab.avatars",
  Templates: "common.settings.tab.templates",
};

export function wireSettings({ api, post, put, onApply, currentProject }) {
  const toggle = document.getElementById("settingsButton");
  const container = document.getElementById("settingsControls");
  const tabs = {};
  const panes = {};
  const names = Object.keys(TAB_KEYS);
  let category = names[0];
  let project = null;

  const tablist = h("div", { class: "settings-tabs", role: "tablist" });
  // The tabs stand in a column from 40rem up (research.css) and in a row below.
  const wide = window.matchMedia?.("(min-width: 40rem)");
  const orient = () => tablist.setAttribute("aria-orientation", wide?.matches === false ? "horizontal" : "vertical");
  orient();
  wide?.addEventListener?.("change", orient);
  bind(tablist, "aria-label", (api) => api.t("common.settings.categories"));
  for (const name of names) {
    const key = name.toLowerCase();
    panes[name] = h("section", {
      id: `settings-${key}`, class: "settings-pane", role: "tabpanel", "aria-labelledby": `tab-${key}`, hidden: true,
    });
    tabs[name] = h("button", {
      class: "settings-tab", type: "button", role: "tab", id: `tab-${key}`,
      "aria-controls": `settings-${key}`, onclick: () => select(name),
      onkeydown(event) {
        const at = names.indexOf(name);
        const step = { ArrowUp: -1, ArrowLeft: -1, ArrowDown: 1, ArrowRight: 1 }[event.key];
        const target = step ? names[(at + step + names.length) % names.length]
          : { Home: names[0], End: names.at(-1) }[event.key];
        if (!target) return;
        event.preventDefault();
        select(target);
      },
    }, t(TAB_KEYS[name]));
    bind(tabs[name], "text", (api) => api.t(TAB_KEYS[name]));
    tablist.append(tabs[name]);
  }

  // General: the interface language. It applies at once and is remembered in
  // this browser (the same store as the top-bar switch, kept in step both ways).
  const languageId = "settings-language";
  const language = h("select", {
    id: languageId, name: "language",
    onchange: () => setLang(language.value, { source: "user" }),
  }, LANGUAGES.map((lang) => h("option", { value: lang.id }, lang.label)));
  language.value = getLang();
  onLangChange(() => { language.value = getLang(); });
  const languageLabel = h("label", { for: languageId }, t("common.settings.language"));
  bind(languageLabel, "text", (api) => api.t("common.settings.language"));
  const languageNote = h("p", { class: "settings-note small" }, t("common.settings.languageNote"));
  bind(languageNote, "text", (api) => api.t("common.settings.languageNote"));
  panes.General.append(h("div", { class: "appearance-field" }, languageLabel, language), languageNote);

  const settingsTitle = h("h2", { id: "settingsTitle" }, t("common.settings.label"));
  bind(settingsTitle, "text", (api) => api.t("common.settings.label"));
  const closeButton = h("button", { type: "button", class: "btn small ghost", onclick: close }, icon("close"));
  bind(closeButton, "aria-label", (api) => api.t("common.settings.closeLabel"));
  const saveAlert = h("p", { class: "appearance-warning small", role: "alert", hidden: true });
  const panel = h("section", {
    id: "settingsPanel", class: "settings-panel", role: "dialog",
    "aria-labelledby": "settingsTitle", hidden: true,
  },
    h("div", { class: "settings-head" }, settingsTitle, closeButton),
    h("div", { class: "settings-body" }, tablist, Object.values(panes)),
    saveAlert,
  );

  const templates = wireTemplates({ panel: panes.Templates, api, post });
  const documents = wireDocumentSettings({ panel: panes.Documents, api, put });
  const avatars = wireAvatarSettings({ panel: panes.Avatars });
  const appearance = wireAppearance({
    panes: { appearance: panes.Appearance, typography: panes.Typography }, alert: saveAlert, api, post, onApply,
    onDone() {
      if (!templates.dirty()) close();
    },
  });

  const theme = wireThemeEditor({
    pane: panes.Theme, api, post, alert: saveAlert,
    onDone() {
      if (!templates.dirty()) close();
    },
  });

  function select(name) {
    category = name;
    panel.setAttribute("data-category", name.toLowerCase());
    for (const tab of names) {
      const selected = tab === name;
      tabs[tab].setAttribute("aria-selected", String(selected));
      tabs[tab].setAttribute("tabindex", selected ? "0" : "-1");
      if (selected) panes[tab].removeAttribute("hidden");
      else panes[tab].setAttribute("hidden", "");
    }
    if (name === "Templates") templates.open(project);
    else if (name === "Documents") documents.open(project);
    else if (name === "Appearance" || name === "Typography") appearance.open();
    else if (name === "Theme") theme.open();
    else if (name === "Avatars") avatars.open();
    tabs[name].focus();
  }

  function isOpen() {
    return !panel.hasAttribute("hidden");
  }

  function close() {
    if (!isOpen() || appearance.isSaving() || theme.isSaving() || templates.isSaving() || documents.isSaving() || !templates.canDiscard()) return;
    templates.reset();
    documents.reset();
    appearance.cancel();
    theme.cancel();
    panel.setAttribute("hidden", "");
    toggle.setAttribute("aria-expanded", "false");
    toggle.focus();
  }

  toggle.addEventListener("click", () => {
    if (isOpen()) {
      close();
      return;
    }
    project = currentProject();
    panel.removeAttribute("hidden");
    toggle.setAttribute("aria-expanded", "true");
    select(category);
  });
  container.append(panel);

  // The Alt+Shift+T escape hatch: show Settings on the Theme tab.
  function openTheme() {
    if (!isOpen()) {
      project = currentProject();
      panel.removeAttribute("hidden");
      toggle.setAttribute("aria-expanded", "true");
    }
    select("Theme");
  }

  return {
    isOpen, close, openTheme,
    projectChanged() {
      if (isOpen() && project !== currentProject()) close();
    },
    async load() {
      // The Settings button stays disabled until the saved appearance has been applied,
      // so starting a draft from the defaults can never clobber the saved settings. The
      // route does not wait for this (see start() in research.js); enabling the button
      // in `finally` keeps that true even if the load itself fails unexpectedly.
      try {
        await Promise.all([appearance.load(), theme.load()]);
      } finally {
        toggle.removeAttribute("disabled");
      }
    },
  };
}
