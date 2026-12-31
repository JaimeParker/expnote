// The Settings page: `#/settings/<group>/<section>`. The groups follow the scope of
// what they change (you, the current project, this computer's integrations). One
// page node lives for the whole session and shows one section at a time, so editors
// keep their drafts while you move between sections.
import { wireAppearance } from "/research/appearance.js";
import { wireAvatarSettings } from "/research/avatar-settings.js";
import { BACKUP_KEYS, wireBackupSettings } from "/research/backup-settings.js";
import { wireDocumentSettings } from "/research/documents-settings.js";
import { LANGUAGES, bind, getLang, onLangChange, setLang, t } from "/research/i18n-research.js";
import { ROW_IDS, SECTION_DATA, rowsNode, shortPath, viewStateControl } from "/research/settings-info.js";
import { wireTemplates } from "/research/templates.js";
import { wireThemeEditor } from "/research/theme-editor.js";
import { h, icon, route } from "/research/ui.js";
import { wireWritingRules } from "/research/writing-rules.js";

export const GROUPS = [
  { id: "personal", sections: ["general", "appearance", "typography", "avatars", "defaults"] },
  { id: "project", sections: ["overview", "documents", "templates", "agents", "sources"] },
  { id: "integrations", sections: ["semantic-search", "backup"] },
  { id: "advanced", sections: ["custom-css", "about"] },
];

const rowKeys = (section) => (ROW_IDS[section] || []).map((id) => `common.settings.row.${id}`);
const DOC_KINDS = ["plan", "evidence", "result", "analysis", "runsDoc"].map((kind) => `core.docCaps.kind.${kind}`);
const SWITCH_KEYS = ["core.docCaps.switch.annotate", "core.docCaps.switch.edit", ...DOC_KINDS];
const TEMPLATE_KEYS = ["plan", "exec", "ev", "appendix", "res", "analysis", "methodology"].map((kind) => `core.templates.title.${kind}`);

// What each section is called and holds: the search reads these in the current language.
const SECTION_META = {
  general: { scopes: ["browser", "user"], keys: ["common.settings.language", "common.appearance.homeLayout", "common.appearance.homeLayout.taskFirst", "common.appearance.homeLayout.singleColumn"] },
  appearance: { scopes: ["user"], keys: ["common.appearance.theme", "common.appearance.theme.light", "common.appearance.theme.dark", "common.appearance.density", "common.theme.preset", "common.theme.tokens", "common.theme.group.surface", "common.theme.group.text", "common.theme.group.status", "common.theme.group.annotation", "common.theme.group.shape", "common.theme.bundle"] },
  typography: { scopes: ["user"], keys: ["common.appearance.uiFont", "common.appearance.codeFont", "common.appearance.uiFontSize", "common.appearance.proseFontSize"] },
  avatars: { scopes: ["user"], keys: ["common.avatars.you", "common.avatars.agents"] },
  defaults: { scopes: ["user"], keys: [...SWITCH_KEYS, "common.settings.researchTemplates", ...TEMPLATE_KEYS] },
  overview: { scopes: ["project"], keys: rowKeys("overview") },
  documents: { scopes: ["project"], keys: SWITCH_KEYS },
  templates: { scopes: ["project"], keys: ["core.writingRules.title", "core.templates.document", "core.templates.useForNew", ...TEMPLATE_KEYS] },
  agents: { scopes: ["project"], keys: rowKeys("agents") },
  sources: { scopes: ["project", "user"], keys: rowKeys("sources") },
  "semantic-search": { scopes: ["user"], keys: rowKeys("semantic-search") },
  backup: { scopes: ["user"], keys: BACKUP_KEYS },
  "custom-css": { scopes: ["user"], keys: ["common.theme.customCss", "common.theme.customEnable"] },
  about: { scopes: ["user", "browser"], keys: [...rowKeys("about"), "common.settings.resetView"] },
};

const PROJECT_SECTIONS = new Set(GROUPS.find((group) => group.id === "project").sections);
const groupOf = (section) => GROUPS.find((group) => group.sections.includes(section));

// `["settings", group, section]` -> the section shown, and whether the address was canonical.
export function settingsRoute(parts) {
  const group = GROUPS.find((g) => g.id === parts[1]) || GROUPS[0];
  const section = group.sections.includes(parts[2]) ? parts[2] : group.sections[0];
  return { group: group.id, section, canonical: parts.length === 3 && parts[1] === group.id && parts[2] === section };
}

const settingsHash = (section, project) => {
  const hash = `#/settings/${groupOf(section).id}/${section}`;
  return PROJECT_SECTIONS.has(section) && project ? `${hash}?project=${encodeURIComponent(project)}` : hash;
};

function bound(tag, attrs, key, params) {
  const node = h(tag, attrs, t(key, params));
  bind(node, "text", (api) => api.t(key, params));
  return node;
}

export function wireSettings({ api, post, put, onApply }) {
  const toggle = document.getElementById("settingsButton");
  let current = null; // { section, project, projectName }
  let last = "general";
  let generation = 0;
  let ready = Promise.resolve();
  let info = null; // the read-only payload of `current.project`
  let infoError = null;
  let infoRequest = 0;
  let returnTo = null; // the last page outside Settings

  // ---- page shell ------------------------------------------------------------------------

  const search = h("input", { id: "settingsSearch", type: "search", autocomplete: "off", spellcheck: "false", oninput: drawNav });
  bind(search, "placeholder", (api) => api.t("common.settings.search"));
  search.setAttribute("placeholder", t("common.settings.search"));
  search.value = "";
  const picker = h("select", {
    id: "settingsPicker", class: "settings-picker",
    onchange: () => { window.location.hash = settingsHash(picker.value, current?.project); },
  });
  const nav = h("nav", { class: "settings-nav" });
  bind(nav, "aria-label", (api) => api.t("common.settings.categories"));
  nav.setAttribute("aria-label", t("common.settings.categories"));
  search.addEventListener("keydown", (event) => {
    if (event.key !== "Enter") return;
    const first = matches()[0];
    if (first) window.location.hash = settingsHash(first.section, current?.project);
  });
  const saveAlert = h("p", { class: "appearance-warning small", role: "alert", hidden: true });

  const sections = {};
  const bodies = {};
  const stored = {};
  for (const group of GROUPS) {
    for (const id of group.sections) {
      const heading = bound("h2", { id: `settings-h-${id}` }, `common.settings.section.${id}`);
      const scope = h("p", { class: "settings-scope small" }, SECTION_META[id].scopes.map((name) =>
        bound("span", { class: "settings-scope-badge", "data-scope": name }, `common.settings.scope.${name}`)));
      stored[id] = h("p", { class: "settings-stored small muted" });
      bodies[id] = h("div", { class: "settings-section-body" });
      sections[id] = h("section", { id: `settings-${id}`, class: "settings-section", "data-section": id, "aria-labelledby": `settings-h-${id}`, hidden: true },
        h("header", { class: "settings-section-head" }, heading, scope, stored[id]), bodies[id]);
    }
  }
  const title = bound("h1", { id: "settingsTitle" }, "common.settings.label");
  // The close button goes back to the page Settings was opened from (else the
  // current project, else home); leaving still asks about unsaved changes.
  const closeButton = h("button", { type: "button", class: "btn ghost settings-close", id: "settingsClose", onclick: () => {
    window.location.hash = returnTo || (current?.project ? route.project(current.project) : route.home());
  } }, icon("close"));
  bind(closeButton, "aria-label", (api) => api.t("common.settings.close"));
  bind(closeButton, "title", (api) => api.t("common.settings.close"));
  closeButton.setAttribute("aria-label", t("common.settings.close"));
  closeButton.setAttribute("title", t("common.settings.close"));
  const page = h("div", { class: "settings-page", id: "settingsPage" },
    h("div", { class: "settings-title" }, title, closeButton),
    h("div", { class: "settings-search" },
      bound("label", { for: "settingsSearch", class: "sr-only" }, "common.settings.search"), search,
      bound("label", { for: "settingsPicker", class: "sr-only" }, "common.settings.picker"), picker),
    h("div", { class: "settings-layout" }, nav,
      h("div", { class: "settings-content" }, saveAlert, Object.values(sections))));

  // ---- the sections' controls ------------------------------------------------------------

  // General: the interface language. It applies at once and is remembered in
  // this browser (the same store as the top-bar switch, kept in step both ways).
  const languageId = "settings-language";
  const language = h("select", {
    id: languageId, name: "language",
    onchange: () => setLang(language.value, { source: "user" }),
  }, LANGUAGES.map((lang) => h("option", { value: lang.id }, lang.label)));
  language.value = getLang();
  onLangChange(() => { language.value = getLang(); });
  bodies.general.append(
    h("div", { class: "appearance-field" }, bound("label", { for: languageId }, "common.settings.language"), language),
    bound("p", { class: "settings-note small" }, "common.settings.languageNote"));

  const appearance = wireAppearance({
    panes: { general: bodies.general, appearance: bodies.appearance, typography: bodies.typography },
    alert: saveAlert, api, post, onApply,
  });
  const theme = wireThemeEditor({ pane: bodies.appearance, cssPane: bodies["custom-css"], api, post, alert: saveAlert });
  const avatars = wireAvatarSettings({ panel: bodies.avatars });

  const backup = wireBackupSettings({ panel: bodies.backup, api, put, post });

  const defaultDocs = h("div", { class: "settings-block" });
  const defaultTemplates = h("div", { class: "settings-block" });
  bodies.defaults.append(defaultDocs, bound("h3", null, "common.settings.researchTemplates"), defaultTemplates);
  const projectDocs = h("div", { class: "settings-block" });
  const projectTemplates = h("div", { class: "settings-block" });
  const noProject = {};
  // Sources also lists the user-wide roots, so it has no "open a project" note.
  for (const id of ["overview", "documents", "templates", "agents"]) {
    noProject[id] = bound("p", { class: "muted", hidden: true }, "common.settings.openProject");
  }
  bodies.documents.append(noProject.documents, projectDocs);
  const projectRules = h("div", { class: "settings-block" });
  bodies.templates.append(noProject.templates,
    bound("h3", null, "core.writingRules.title"), projectRules,
    bound("h3", null, "core.templates.docTemplates"), projectTemplates);
  const writingRules = wireWritingRules({ panel: projectRules, api, post });

  const globalDocuments = wireDocumentSettings({ panel: defaultDocs, api, put, scope: "global" });
  const projectDocuments = wireDocumentSettings({ panel: projectDocs, api, put, scope: "project" });
  // The two template editors share the server's files: a write in one makes the other reload.
  let globalEditor = null;
  const projectEditor = wireTemplates({
    panel: projectTemplates, api, post, scope: "project",
    onSaved: () => { if (!globalEditor.dirty()) globalEditor.reset(); },
  });
  globalEditor = wireTemplates({
    panel: defaultTemplates, api, post, scope: "global",
    onSaved: () => { if (!projectEditor.dirty()) projectEditor.reset(); },
  });

  // Read-only sections keep their own node so a redraw never touches the controls.
  const readOnly = {};
  for (const [section] of Object.entries(SECTION_DATA)) {
    readOnly[section] = h("div", { class: "settings-readonly" });
    if (noProject[section]) bodies[section].append(noProject[section]);
    bodies[section].append(readOnly[section]);
  }
  const viewState = viewStateControl();
  bodies.about.append(viewState);

  // ---- sidebar and search ------------------------------------------------------------------

  const words = (key) => {
    const lang = getLang();
    const langs = lang === "mixed" ? ["mixed", "en", "zh"] : [lang];
    return langs.map((id) => t(key, undefined, { lang: id }));
  };

  function matches() {
    const terms = search.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
    const found = [];
    for (const group of GROUPS) {
      if (group.id === "project" && !current?.project) continue;
      for (const section of group.sections) {
        const own = words(`common.settings.section.${section}`);
        const settings = SECTION_META[section].keys.map(words);
        const all = [...own, ...words(`common.settings.group.${group.id}`), ...settings.flat()].join("\n").toLowerCase();
        if (!terms.every((term) => all.includes(term))) continue;
        const hits = terms.length
          ? SECTION_META[section].keys.filter((key, i) => terms.some((term) => settings[i].join("\n").toLowerCase().includes(term)))
          : [];
        found.push({ group: group.id, section, hits });
      }
    }
    return found;
  }

  function drawNav() {
    const found = matches();
    const filtering = Boolean(search.value.trim());
    const groups = [];
    const options = [];
    for (const group of GROUPS) {
      const shown = found.filter((item) => item.group === group.id);
      const absent = group.id === "project" && !current?.project;
      if (!shown.length && !(absent && !filtering)) continue;
      const label = group.id === "project" && current?.project
        ? t("common.settings.projectGroup", { name: current.projectName || current.project })
        : t(`common.settings.group.${group.id}`);
      groups.push(h("div", { class: "settings-group", "data-group": group.id },
        h("h3", null, label),
        absent ? h("p", { class: "settings-note small" }, t("common.settings.openProject")) : null,
        h("ul", null, shown.map((item) => h("li", null,
          h("a", {
            href: settingsHash(item.section, current?.project), "data-section": item.section,
            "aria-current": item.section === current?.section ? "page" : null,
          }, t(`common.settings.section.${item.section}`)),
          item.hits.length ? h("span", { class: "settings-hits small muted" }, item.hits.map((key) => t(key)).join(" · ")) : null)))));
      if (shown.length) {
        options.push(h("optgroup", { label }, shown.map((item) =>
          h("option", { value: item.section }, t(`common.settings.section.${item.section}`)))));
      }
    }
    if (!found.length) groups.push(h("p", { class: "settings-note small", role: "status" }, t("common.settings.noMatch")));
    nav.replaceChildren(...groups);
    // The picker keeps the current section even while the search hides it.
    if (current && !found.some((item) => item.section === current.section)) {
      options.unshift(h("option", { value: current.section }, t(`common.settings.section.${current.section}`)));
    }
    picker.replaceChildren(...options);
    if (current) picker.value = current.section;
  }

  // ---- read-only sections and storage hints -------------------------------------------------

  const FALLBACK_STORED = {
    general: ["research-layout.toml"], appearance: ["research-layout.toml", "theme-config.json"],
    typography: ["research-layout.toml"], avatars: ["user.sqlite"],
    defaults: ["document-capabilities.toml", "research-templates/"], "custom-css": ["custom.css", "theme-config.json"],
  };

  function storedText(section) {
    const paths = shortPath((info?.storage?.[section] || FALLBACK_STORED[section] || []).join(" · "), info?.home);
    const parts = [];
    if (section === "general" || section === "about") parts.push(t("common.settings.storedBrowser"));
    if (paths) {
      parts.push(section === "documents" || section === "agents" ? t("common.settings.storedDatabase", { path: paths }) : paths);
    }
    return parts.length ? t("common.settings.storedIn", { place: parts.join(" · ") }) : "";
  }

  function drawInfo() {
    for (const [section, node] of Object.entries(stored)) {
      node.textContent = storedText(section);
      const full = (info?.storage?.[section] || []).join(" · ");
      if (full && shortPath(full, info.home) !== full) node.setAttribute("title", full);
      else node.removeAttribute("title");
    }
    for (const [section, part] of Object.entries(SECTION_DATA)) {
      const node = readOnly[section];
      if (infoError) node.replaceChildren(h("p", { class: "appearance-warning small", role: "alert" }, infoError));
      else if (!info) node.replaceChildren(h("p", { class: "muted", role: "status" }, t("common.loading")));
      else if (info[part]) node.replaceChildren(...rowsNode(info[part], { home: info.home, own: info.storage?.[section] || [] }));
      else node.replaceChildren();
    }
  }

  async function loadInfo() {
    const request = ++infoRequest;
    info = null;
    infoError = null;
    drawInfo();
    try {
      const { data } = await api("/settings-info", { project: current.project }, { cacheMode: "bypass" });
      if (request !== infoRequest) return;
      info = data;
    } catch (error) {
      if (request !== infoRequest) return;
      infoError = error.message || t("common.settings.infoFailed");
    }
    drawInfo();
  }

  // ---- showing a section ----------------------------------------------------------------------

  function resetProject() {
    projectEditor.reset();
    writingRules.reset();
    globalEditor.reset();
    projectDocuments.reset();
  }

  function open(section) {
    const project = current.project;
    if (section === "general" || section === "typography") appearance.open();
    else if (section === "appearance") { appearance.open(); if (!theme.dirty()) theme.open(); }
    else if (section === "custom-css") { if (!theme.dirty()) theme.open(); }
    else if (section === "avatars") avatars.open();
    else if (section === "backup") { if (!backup.dirty()) backup.open(); }
    else if (section === "defaults") { globalDocuments.open(); globalEditor.open(project); }
    else if (section === "documents" && project) projectDocuments.open(project);
    else if (section === "templates" && project) { writingRules.open(project); projectEditor.open(project); }
  }

  // ---- unsaved editors ------------------------------------------------------------------------
  // Each section's editor, if it has one: leaving it with unsaved changes asks first.
  const editorOf = (section) => {
    if (section === "appearance" || section === "custom-css") {
      return {
        dirty: () => theme.dirty(),
        canDiscard: () => !theme.dirty() || window.confirm(t("common.settings.discardConfirm")),
        discard: () => theme.cancel(),
      };
    }
    if (section === "templates") {
      return {
        dirty: () => projectEditor.dirty() || writingRules.dirty(),
        canDiscard: () => projectEditor.canDiscard() && writingRules.canDiscard(),
        discard: () => { projectEditor.reset(); writingRules.reset(); },
      };
    }
    if (section === "backup") {
      return {
        dirty: () => backup.dirty(),
        canDiscard: () => !backup.dirty() || window.confirm(t("common.settings.discardConfirm")),
        discard: () => backup.reset(),
      };
    }
    const editor = section === "defaults" ? globalEditor : null;
    return editor && { dirty: () => editor.dirty(), canDiscard: () => editor.canDiscard(), discard: () => editor.reset() };
  };

  // Ask about the shown section's editor, then drop its draft. False keeps the section.
  function release() {
    const editor = current && editorOf(current.section);
    if (!editor) return true;
    const dirty = editor.dirty();
    if (!editor.canDiscard()) return false;
    if (dirty) editor.discard();
    return true;
  }

  function show(section, project, projectName) {
    if (section !== "backup") backup.reset(); // stops asking how the upload goes
    const changed = !current || current.project !== project;
    if (changed && current) resetProject();
    current = { section, project: project || null, projectName };
    last = section;
    for (const [id, node] of Object.entries(sections)) {
      if (id === section) node.removeAttribute("hidden");
      else node.setAttribute("hidden", "");
    }
    for (const node of Object.values(noProject)) {
      if (project) node.setAttribute("hidden", "");
      else node.removeAttribute("hidden");
    }
    for (const node of [projectDocs, projectTemplates]) {
      if (project) node.removeAttribute("hidden");
      else node.setAttribute("hidden", "");
    }
    drawNav();
    if (changed) loadInfo();
    else drawInfo();
    open(section);
  }

  // Instant settings finish by themselves; only an editor's write holds the page.
  const busy = () => theme.isSaving() || projectEditor.isSaving() || globalEditor.isSaving()
    || globalDocuments.isSaving() || projectDocuments.isSaving() || backup.isSaving();

  // Leaving the page drops the drafts (release() asked about them first).
  function leave() {
    resetProject();
    globalDocuments.reset();
    backup.reset();
    appearance.cancel();
    theme.cancel();
    current = null;
    info = null;
    infoRequest += 1;
    search.value = "";
  }

  onLangChange(() => {
    if (!current) return;
    search.setAttribute("placeholder", t("common.settings.search"));
    drawNav();
    drawInfo();
  });

  window.addEventListener("hashchange", (event) => {
    if (!event?.oldURL) return;
    const before = new URL(event.oldURL).hash;
    if (!before.startsWith("#/settings") && window.location.hash.startsWith("#/settings")) returnTo = before || route.home();
  });

  toggle.addEventListener("click", () => {
    window.location.hash = settingsHash(last, current?.project);
  });

  return {
    hrefFor: (project) => settingsHash(current?.section || last, project),
    // The Alt+Shift+T escape hatch: the theme section, with the saved look. A draft
    // already open there stays (its preview is gone, and Cancel drops it).
    openTheme() {
      const target = settingsHash("appearance");
      if (current && window.location.hash === target) {
        if (!theme.dirty()) theme.open();
      } else window.location.hash = target;
    },
    // The route's page function. `ready` holds it until the saved settings are
    // loaded, so a draft can never start from the defaults.
    async view({ parts, project, projectName }) {
      const mine = ++generation;
      await ready;
      if (mine === generation) show(settingsRoute(parts).section, project, projectName);
      return {
        node: page,
        settings: true,
        titleFn: () => t("common.settings.label"),
        isDirty: () => Boolean(current && editorOf(current.section)?.dirty()),
        canLeave: () => !busy() && release(),
        // Another section of this page, without rebuilding it. False keeps the old one.
        navigate({ parts: next, project: wanted, projectName: name }) {
          const { section } = settingsRoute(next);
          if (current && (current.section !== section || current.project !== (wanted || null))
            && (busy() || !release())) return false;
          show(section, wanted, name);
          return true;
        },
        dispose() {
          if (mine === generation) leave();
        },
      };
    },
    load() {
      // The Settings button stays disabled until the saved appearance has been applied,
      // so starting a draft from the defaults can never clobber the saved settings. The
      // other routes do not wait for this (see start() in research.js); enabling the
      // button in `finally` keeps that true even if the load itself fails unexpectedly.
      ready = (async () => {
        try {
          await Promise.all([appearance.load(), theme.load()]);
        } finally {
          toggle.removeAttribute("disabled");
        }
      })();
      return ready;
    },
  };
}
