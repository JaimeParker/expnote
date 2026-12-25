// The theme editor of Settings: preset cards, a Light / Dark token editor and a JSON
// bundle (export / import) in Appearance, the user's own CSS in Custom CSS. One draft. Every edit previews at once
// through theme-runtime.js (constructed stylesheets, nothing inline, nothing saved)
// and only Save writes: tokens through POST /theme, CSS checked again by the server.

import { bind, formatError, t } from "/research/i18n-research.js";
import { applySaved, clearPreview, previewTheme } from "/research/theme-runtime.js";
import { copyText, h } from "/research/ui.js";

const MODES = ["light", "dark"];
const GROUP_KEYS = {
  surface: "common.theme.group.surface",
  text: "common.theme.group.text",
  status: "common.theme.group.status",
  annotation: "common.theme.group.annotation",
  shape: "common.theme.group.shape",
};
const CONTRAST_PAIRS = [
  ["ink", "panel"],
  ["muted", "panel"],
  ["ink", "ground"],
  ["accent-contrast", "accent"],
];

function labelled(node, key) {
  bind(node, "text", (api) => api.t(key));
  return node;
}
const text = (tag, props, key) => labelled(h(tag, props, t(key)), key);

// ---- colour maths (WCAG 2.x relative luminance) -------------------------------------------

export function parseColor(value) {
  const raw = String(value || "").trim();
  let match = /^#([0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})$/i.exec(raw);
  if (match) {
    let hex = match[1];
    if (hex.length <= 4) hex = [...hex].map((c) => c + c).join("");
    const n = (i) => parseInt(hex.slice(i, i + 2), 16);
    return { r: n(0), g: n(2), b: n(4), a: hex.length === 8 ? n(6) / 255 : 1 };
  }
  match = /^rgba?\(\s*([\d.]+)[,\s]+([\d.]+)[,\s]+([\d.]+)(?:\s*[,/]\s*([\d.]+)(%?))?\s*\)$/i.exec(raw);
  if (match) {
    const alpha = match[4] === undefined ? 1 : Number(match[4]) / (match[5] ? 100 : 1);
    return { r: Number(match[1]), g: Number(match[2]), b: Number(match[3]), a: alpha };
  }
  return null;
}

function luminance({ r, g, b }) {
  const channel = (v) => {
    const s = v / 255;
    return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b);
}

export function contrastRatio(foreground, background) {
  const a = parseColor(foreground);
  const b = parseColor(background);
  if (!a || !b) return null;
  const [light, dark] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (light + 0.05) / (dark + 0.05);
}

const hex6 = (value) => (/^#[0-9a-f]{6}$/i.test(String(value || "")) ? value : null);

// ---- the pane ---------------------------------------------------------------------------------

export function wireThemeEditor({ pane, cssPane, api, post, alert }) {
  let schema = { groups: [], presets: [], maxCssBytes: 65536 };
  let saved = null;
  let draft = null;
  let mode = document.documentElement.getAttribute("data-theme") === "dark" ? "dark" : "light";
  let saving = false;
  let loaded = false;
  const rows = new Map();

  const presetBox = h("div", { class: "theme-presets", role: "radiogroup" });
  bind(presetBox, "aria-label", (api) => api.t("common.theme.preset"));
  const modeBar = h("div", { class: "theme-modes", role: "group" });
  const groups = h("div", { class: "theme-groups" });
  const bundleBox = h("textarea", { class: "theme-json", rows: 6, spellcheck: "false", "aria-label": "JSON" });
  const bundleStatus = h("p", { class: "settings-note small", role: "status", hidden: true });
  const cssInput = h("textarea", { class: "theme-css", rows: 10, spellcheck: "false", "aria-label": "CSS" });
  const cssEnabled = h("input", { type: "checkbox", id: "theme-css-enabled" });
  const cssErrors = h("ul", { class: "theme-css-errors", role: "alert", hidden: true });
  const cssCount = h("span", { class: "small muted" });
  const unsaved = [0, 1].map(() => h("p", { class: "settings-note small", role: "status", hidden: true }));
  const fileInput = h("input", { type: "file", accept: "application/json,.json", hidden: true });

  const clone = (value) => JSON.parse(JSON.stringify(value));
  const preset = () => schema.presets.find((p) => p.id === draft.preset) || schema.presets[0];
  const defaultOf = (name) => preset()?.tokens?.[mode]?.[name] || "";
  const effective = (name, forMode = mode) =>
    draft.tokens[forMode][name] || preset()?.tokens?.[forMode]?.[name] || "";
  const kindOf = (name) => schema.groups.find((g) => g.tokens.includes(name))?.kind;

  function dirty() {
    return draft !== null && saved !== null && JSON.stringify(snapshot(draft)) !== JSON.stringify(snapshot(saved));
  }
  // Key order must not count as a change: a token removed and set again moves last.
  const sorted = (tokens) => Object.fromEntries(MODES.map((name) => [name, Object.fromEntries(Object.entries(tokens?.[name] || {}).sort())]));
  const snapshot = (state) => ({
    preset: state.preset, tokens: sorted(state.tokens), enabled: state.enabled, css: state.css,
  });

  function preview() {
    previewTheme({
      preset: draft.preset,
      tokens: draft.tokens,
      customCss: draft.enabled ? draft.css : null,
    });
    note(dirty() ? "common.theme.unsaved" : "");
    refreshRows();
  }

  function note(key) {
    for (const node of unsaved) showMessage(node, key ? t(key) : "");
  }

  function showMessage(node, message) {
    node.textContent = message || "";
    if (message) node.removeAttribute("hidden");
    else node.setAttribute("hidden", "");
  }

  // ---- preset cards ---------------------------------------------------------------------

  function renderPresets() {
    presetBox.replaceChildren(...schema.presets.map((entry) => {
      const colors = entry.tokens[mode];
      const swatches = h("span", { class: "theme-swatches", "aria-hidden": "true" },
        ...["ground", "panel", "accent", "ink"].map((name) => {
          const dot = h("span", { class: "theme-swatch" });
          dot.style.setProperty("--swatch", colors[name]);
          return dot;
        }));
      const button = h("button", {
        type: "button", class: "theme-preset", role: "radio",
        "aria-checked": String(draft.preset === entry.id), "data-preset-id": entry.id,
        onclick: () => {
          draft.preset = entry.id;
          renderPresets();
          preview();
        },
      }, swatches, h("span", { class: "theme-preset-name" }, entry.id === "cockpit" ? `cockpit (${t("common.theme.default")})` : (entry.label || entry.id)));
      return button;
    }));
  }

  function renderModes() {
    modeBar.replaceChildren(text("span", { class: "theme-modes-label small" }, "common.theme.editColors"), ...MODES.map((name) => {
      const key = `common.theme.mode.${name}`;
      const button = h("button", {
        type: "button", class: "btn small", "aria-pressed": String(mode === name),
        onclick: () => { mode = name; renderModes(); renderPresets(); refreshRows(); },
      }, t(key));
      bind(button, "text", (api) => api.t(key));
      return button;
    }));
  }

  // ---- token rows -----------------------------------------------------------------------------

  function buildRows() {
    rows.clear();
    // Fonts are chosen in Typography only. A font an older theme saved is kept in
    // the draft (and written back) until the preset's colors and shape are restored.
    groups.replaceChildren(...schema.groups.filter((group) => group.kind !== "font").map((group) => {
      const legend = text("legend", null, GROUP_KEYS[group.id] || group.id);
      const list = group.tokens.map((name) => buildRow(name, group.kind));
      return h("fieldset", { class: "theme-group" }, legend, ...list);
    }));
  }

  function buildRow(name, kind) {
    const textInput = h("input", {
      type: "text", class: "theme-value", id: `theme-token-${name}`, autocomplete: "off", spellcheck: "false",
      oninput: () => setToken(name, textInput.value.trim()),
    });
    const picker = kind === "color" ? h("input", {
      type: "color", class: "theme-picker", "aria-label": name,
      oninput: () => setToken(name, picker.value),
    }) : null;
    const reset = h("button", {
      type: "button", class: "btn small ghost", "aria-label": `${t("common.theme.resetToken")}: ${name}`,
      onclick: () => setToken(name, ""),
    }, "↺");
    const hint = h("span", { class: "theme-hint small", role: "status" });
    const label = h("label", { for: `theme-token-${name}`, class: "theme-name" }, `--${name}`);
    const row = h("div", { class: "theme-row", "data-token": name }, label, picker, textInput, reset, hint);
    rows.set(name, { row, textInput, picker, reset, hint, kind });
    return row;
  }

  function setToken(name, value) {
    const tokens = draft.tokens[mode];
    if (value === "" || value === defaultOf(name)) delete tokens[name];
    else tokens[name] = value;
    preview();
  }

  function refreshRows() {
    if (!draft) return;
    for (const [name, entry] of rows) {
      const own = draft.tokens[mode][name];
      const value = own || defaultOf(name);
      if (document.activeElement !== entry.textInput) entry.textInput.value = own || "";
      entry.textInput.setAttribute("placeholder", defaultOf(name));
      if (entry.picker) {
        const asHex = hex6(value);
        entry.picker.value = asHex || "#000000";
        entry.picker.disabled = !asHex;
      }
      entry.reset.disabled = !own;
      entry.row.setAttribute("data-changed", String(Boolean(own)));
      entry.textInput.setAttribute("aria-invalid", String(Boolean(own) && entry.kind === "color" && !parseColor(own)));
      entry.hint.textContent = "";
    }
    for (const [front, back] of CONTRAST_PAIRS) {
      const ratio = contrastRatio(effective(front), effective(back));
      const entry = rows.get(front);
      if (!entry || ratio === null) continue;
      const ok = ratio >= 4.5;
      const note = t(ok ? "common.theme.contrastOk" : "common.theme.contrastLow", { ratio: ratio.toFixed(2), against: back });
      entry.hint.textContent = entry.hint.textContent ? `${entry.hint.textContent} · ${note}` : note;
      entry.hint.setAttribute("data-ok", String(ok));
    }
    cssCount.textContent = `${new TextEncoder().encode(cssInput.value).length} / ${schema.maxCssBytes}`;
  }

  // ---- bundle -----------------------------------------------------------------------------------

  const bundleOf = () => ({
    kind: "expnote-theme",
    schema_version: 1,
    preset: draft.preset,
    tokens: draft.tokens,
    custom_css_enabled: draft.enabled,
    custom_css: draft.css,
  });

  async function exportBundle() {
    bundleBox.value = JSON.stringify(bundleOf(), null, 2);
    const outcome = await copyText(bundleBox.value, { fallback: bundleBox });
    showMessage(bundleStatus, t(outcome === "copied" ? "common.theme.exportedCopied" : "common.theme.exportedNotCopied"));
  }

  async function importBundle(source) {
    let bundle;
    try {
      bundle = JSON.parse(source);
    } catch {
      showMessage(bundleStatus, t("common.theme.importBad"));
      return;
    }
    try {
      const { data } = await post("/theme/import", { bundle, apply: false });
      draft.preset = data.config.preset;
      draft.tokens = clone(data.config.tokens);
      draft.enabled = data.config.custom_css_enabled;
      if (typeof data.customCss === "string" && data.customCss) draft.css = data.customCss;
      cssInput.value = draft.css;
      cssEnabled.checked = draft.enabled;
      renderPresets();
      preview();
      showMessage(bundleStatus, t("common.theme.imported"));
    } catch (error) {
      showMessage(bundleStatus, formatError(error).message || t("common.theme.importBad"));
    }
  }

  // ---- custom css ---------------------------------------------------------------------------------

  cssInput.addEventListener("input", () => {
    draft.css = cssInput.value;
    showMessage(cssErrors, "");
    preview();
  });
  cssEnabled.addEventListener("change", () => {
    draft.enabled = cssEnabled.checked;
    preview();
  });

  function showCssErrors(error) {
    const list = error?.details?.errors;
    if (!Array.isArray(list)) return false;
    cssErrors.replaceChildren(...list.map((item) => h("li", null, `${t("common.theme.line", { line: item.line })}: ${item.message}`)));
    cssErrors.removeAttribute("hidden");
    return true;
  }

  // ---- actions --------------------------------------------------------------------------------------

  const restoreButton = text("button", { type: "button", class: "btn small ghost" }, "common.theme.restorePreset");
  restoreButton.addEventListener("click", () => {
    draft.tokens = { light: {}, dark: {} };
    preview();
  });
  const cockpitButton = text("button", { type: "button", class: "btn small ghost" }, "common.theme.useCockpit");
  cockpitButton.addEventListener("click", () => {
    draft.preset = "cockpit";
    draft.tokens = { light: {}, dark: {} };
    draft.enabled = false;
    cssEnabled.checked = false;
    renderPresets();
    preview();
  });
  const exportButton = text("button", { type: "button", class: "btn small" }, "common.theme.export");
  exportButton.addEventListener("click", exportBundle);
  const importButton = text("button", { type: "button", class: "btn small" }, "common.theme.import");
  importButton.addEventListener("click", () => importBundle(bundleBox.value));
  const fileButton = text("button", { type: "button", class: "btn small" }, "common.theme.importFile");
  fileButton.addEventListener("click", () => fileInput.click());
  fileInput.addEventListener("change", async () => {
    const file = fileInput.files?.[0];
    if (file) importBundle(await file.text());
    fileInput.value = "";
  });
  // Each pane has its own form over the one draft; either Save writes all of it.
  function actions() {
    const cancelButton = text("button", { type: "button", class: "btn small" }, "common.actions.cancel");
    cancelButton.addEventListener("click", () => { cancel(); open(); });
    const saveButton = text("button", { type: "submit", class: "btn small primary" }, "common.actions.save");
    return h("div", { class: "appearance-actions" }, cancelButton, saveButton);
  }

  async function save(event) {
    event.preventDefault();
    if (saving || !draft) return;
    saving = true;
    showMessage(alert, "");
    showMessage(cssErrors, "");
    for (const node of [pane, cssPane]) node.setAttribute("aria-busy", "true");
    let ok = false;
    try {
      const body = {
        preset: draft.preset, tokens: draft.tokens, custom_css_enabled: draft.enabled, custom_css: draft.css,
      };
      const { data } = await post("/theme", body);
      adopt(data);
      await applySaved({
        preset: saved.preset,
        hasTokens: data.hasOverrides,
        hasCustom: data.config.custom_css_enabled && data.customCss.trim() !== "",
        version: data.version,
      });
      ok = true;
    } catch (error) {
      if (!showCssErrors(error)) showMessage(alert, formatError(error).message || t("common.theme.couldNotSave"));
    } finally {
      saving = false;
      for (const node of [pane, cssPane]) node.removeAttribute("aria-busy");
    }
    if (ok) { open(); note("common.settings.saved"); }
  }

  const form = h("form", { class: "theme-form", onsubmit: save },
    h("fieldset", null,
      text("h3", { class: "theme-title" }, "common.theme.preset"),
      presetBox,
      text("p", { class: "settings-note small" }, "common.theme.presetNote"),
      text("h3", { class: "theme-title" }, "common.theme.tokens"),
      modeBar,
      groups,
      h("div", { class: "appearance-actions" }, restoreButton, cockpitButton),
      h("details", { class: "theme-bundle" },
        text("summary", null, "common.theme.bundle"),
        bundleBox,
        h("div", { class: "appearance-actions" }, exportButton, importButton, fileButton, fileInput),
        bundleStatus),
      unsaved[0],
      actions()));
  const cssForm = h("form", { class: "theme-form theme-custom", onsubmit: save },
    h("fieldset", null,
      text("p", { class: "settings-note small" }, "common.theme.customNote"),
      h("label", { for: "theme-css-enabled", class: "theme-enable" }, cssEnabled, " ", text("span", null, "common.theme.customEnable")),
      cssInput,
      cssCount,
      cssErrors,
      text("p", { class: "settings-note small" }, "common.theme.escape"),
      unsaved[1],
      actions()));
  pane.append(form);
  cssPane.append(cssForm);

  // ---- lifecycle ----------------------------------------------------------------------------------------

  function adopt(data) {
    schema = data.schema;
    saved = {
      preset: data.config.preset,
      tokens: clone(data.config.tokens),
      enabled: data.config.custom_css_enabled,
      css: data.customCss || "",
    };
    draft = clone(saved);
  }

  function open() {
    if (!loaded) return;
    mode = document.documentElement.getAttribute("data-theme") === "dark" ? "dark" : "light";
    draft = clone(saved);
    cssInput.value = draft.css;
    cssEnabled.checked = draft.enabled;
    showMessage(cssErrors, "");
    showMessage(bundleStatus, "");
    renderModes();
    renderPresets();
    buildRows();
    refreshRows();
    clearPreview(saved.preset);
    note("");
  }

  function cancel() {
    if (saving || draft === null) return;
    draft = clone(saved);
    clearPreview(saved?.preset);
  }

  return {
    open, cancel,
    isSaving: () => saving,
    dirty,
    async load() {
      try {
        const { data } = await api("/theme");
        adopt(data);
        loaded = true;
      } catch {
        showMessage(alert, t("common.theme.couldNotLoad"));
      }
    },
    isLoaded: () => loaded,
  };
}
