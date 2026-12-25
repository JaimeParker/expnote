// The read-only Settings sections: what the server reports (GET /settings-info),
// each value with the command or file that changes it, plus the browser-only view
// state this page can clear.
import { t } from "/research/i18n-research.js";
import { copyMessage, copyText, h } from "/research/ui.js";

export const ROW_IDS = {
  overview: ["id", "name", "vaultRoot", "contentRoot", "projectDir", "materialDir", "discussionsRoot", "layout", "carrier", "evidenceStorage", "resultStorage", "profileNote", "workspaces", "quietWindowSeconds"],
  agents: ["signatures"],
  sources: ["discussionsRoot", "exportDir", "externalRoots", "mediaRoots"],
  "semantic-search": ["enabled", "provider", "model", "keyPresent", "indexBuilt", "indexChunks", "indexBuiltAt", "indexCompatible"],
  backup: ["url", "prefix", "lastSyncedAt", "lastSyncedRevision"],
  about: ["version", "configHome", "dataHome", "activeProject", "activeWorkspace", "diagnostics"],
};

// Which part of the payload each read-only section shows.
export const SECTION_DATA = {
  overview: "project",
  agents: "agents",
  sources: "sources",
  "semantic-search": "semantic",
  backup: "backup",
  about: "about",
};

// Only this page's view conveniences (the view store, ui.js `store`, and benchmark
// widths an older build saved and nobody has opened since): the language and every
// saved setting stay.
const VIEW_STATE_PREFIXES = ["expnote.research.", "expnote:benchmarkColWidths:"];

export function resetViewState(storage = globalThis.window?.localStorage) {
  if (!storage) return 0;
  const keys = [];
  for (let i = 0; i < storage.length; i += 1) {
    const key = storage.key(i);
    if (key && VIEW_STATE_PREFIXES.some((prefix) => key.startsWith(prefix))) keys.push(key);
  }
  for (const key of keys) storage.removeItem(key);
  return keys.length;
}

// Paths under the user's home read as `~/...`; the full one stays in the title.
export function shortPath(text, home) {
  const value = String(text);
  if (!home) return value;
  return value.replaceAll(`${home}/`, "~/").replaceAll(`${home}\\`, "~\\");
}

export function pathNode(text, home, tag = "code", attrs = {}) {
  const short = shortPath(text, home);
  return h(tag, short === String(text) ? attrs : { ...attrs, title: String(text) }, short);
}

const baseName = (path) => String(path).split(/[\\/]/).filter(Boolean).at(-1) || String(path);

function valueNode(value, home) {
  if (value === null || value === undefined || value === "") return h("span", { class: "muted" }, t("common.settings.notSet"));
  if (typeof value === "boolean") return h("span", null, t(value ? "common.settings.yes" : "common.settings.no"));
  if (Array.isArray(value)) {
    if (!value.length) return h("span", { class: "muted" }, t("common.settings.none"));
    return h("ul", { class: "settings-values" }, value.map((item) => h("li", null, pathNode(item, home))));
  }
  return pathNode(value, home);
}

// A command can be copied. A file is only named: briefly when the section header
// already shows its path (`own`), else by its path.
function changeNode(change, { home, own }) {
  if (!change) return null;
  if (change.command) {
    const text = change.command;
    const code = h("code", null, text);
    const copy = h("button", {
      type: "button", class: "btn small ghost settings-copy",
      "aria-label": `${t("common.settings.copy")}: ${text}`,
      onclick: async () => {
        const outcome = await copyText(text, { fallback: code });
        copy.textContent = outcome === "copied" ? t("common.settings.copied") : copyMessage(outcome);
      },
    }, t("common.settings.copy"));
    return h("div", { class: "settings-change small" },
      h("span", { class: "muted" }, `${t("common.settings.changeCommand")} `), code, copy);
  }
  const file = change.file;
  if (own.includes(file)) {
    return h("div", { class: "settings-change small muted", title: file }, t("common.settings.inFile", { file: baseName(file) }));
  }
  const labelKey = file.startsWith("$") ? "common.settings.changeEnv" : "common.settings.changeFile";
  return h("div", { class: "settings-change small" },
    h("span", { class: "muted" }, `${t(labelKey)} `), pathNode(file, home));
}

export function rowsNode(part, { home = "", own = [] } = {}) {
  const nodes = [];
  if (part?.error) nodes.push(h("p", { class: "appearance-warning small", role: "status" }, t("common.settings.readError", { code: part.error })));
  nodes.push(h("dl", { class: "settings-rows" }, (part?.rows || []).map((row) =>
    h("div", { class: "settings-row", "data-row": row.id },
      h("dt", null, t(`common.settings.row.${row.id}`)),
      h("dd", null,
        valueNode(row.value, home),
        row.source ? h("span", { class: "settings-source small muted" }, t(`common.settings.signatureSource.${row.source}`)) : null,
        changeNode(row.change, { home, own }))))));
  return nodes;
}

// The reset control under About. Returns the node; the confirm is the user's.
export function viewStateControl() {
  const status = h("p", { class: "settings-note small", role: "status" });
  const button = h("button", {
    type: "button", class: "btn small",
    onclick: () => {
      if (!window.confirm(t("common.settings.resetViewConfirm"))) return;
      status.textContent = t("common.settings.resetViewDone", { count: resetViewState() });
    },
  }, t("common.settings.resetView"));
  return h("div", { class: "settings-reset" },
    h("p", { class: "settings-note small" }, t("common.settings.resetViewNote")), button, status);
}
