// Settings > Backup: the WebDAV account, the automatic upload and "back up now". This
// page only ever uploads; taking a backup back is a command in the terminal. The
// password goes to the server once and never comes back: the page only knows where it
// is kept.
import { bind, formatError, onLangChange, t } from "/research/i18n-research.js";
import { timeText } from "/research/thread-ui.js";
import { h } from "/research/ui.js";

const FIELDS = ["url", "username", "password", "prefix"];
const HOURS = [6, 12, 24, 72, 168];
const POLL_MS = 2000;

export const BACKUP_KEYS = [...FIELDS, "auto", "every", "keep", "now"].map((id) => `common.backup.${id}`);

export function wireBackupSettings({ panel, api, put, post, wait = (fn) => setTimeout(fn, POLL_MS) }) {
  let state = null; // what the server last said
  let saving = false;
  let visit = 0; // a new number on every opening and closing: late answers are dropped

  const text = (tag, attrs, key) => {
    const node = h(tag, attrs, t(key));
    bind(node, "text", (lang) => lang.t(key));
    return node;
  };

  // ---- the form --------------------------------------------------------------------------

  const inputs = {};
  const field = (id, attrs, note) => {
    inputs[id] = h("input", { id: `backup-${id}`, name: `backup-${id}`, spellcheck: "false", autocomplete: "off", ...attrs });
    return h("div", { class: "backup-field" },
      text("label", { for: `backup-${id}` }, `common.backup.${id}`), inputs[id], note || null);
  };
  const passwordNote = h("p", { class: "settings-note small" });
  const forget = text("button", { type: "button", class: "btn small ghost", hidden: true, onclick: () => save({ forgetPassword: true }) }, "common.backup.forget");
  inputs.auto = h("input", { id: "backup-auto", type: "checkbox" });
  inputs.every = h("select", { id: "backup-every" });
  const saveButton = text("button", { type: "submit", class: "btn primary" }, "common.backup.save");
  const runButton = text("button", { type: "button", class: "btn", onclick: runNow }, "common.backup.now");
  const message = h("p", { class: "settings-note small", role: "status" });
  const status = h("div", { class: "backup-status" });
  const form = h("form", { class: "backup-form", onsubmit: (event) => { event.preventDefault(); save(); } },
    field("url", { type: "url", required: true, placeholder: "https://dav.jianguoyun.com/dav/" }),
    field("username", { type: "text", required: true }),
    field("password", { type: "password", autocomplete: "new-password" }, h("div", { class: "backup-password-note" }, passwordNote, forget)),
    field("prefix", { type: "text", placeholder: "expnote" }),
    h("div", { class: "backup-check" }, inputs.auto, text("label", { for: "backup-auto" }, "common.backup.auto")),
    h("div", { class: "backup-field" }, text("label", { for: "backup-every" }, "common.backup.every"), inputs.every),
    field("keep", { type: "number", min: "1", max: "100", required: true }),
    h("div", { class: "backup-actions" }, saveButton, runButton),
    message);

  const everyLabel = (hours) => (hours % 24 ? t("common.backup.hours", { count: hours })
    : hours === 24 ? t("common.backup.daily") : t("common.backup.days", { count: hours / 24 }));

  function drawEvery(value) {
    const all = HOURS.includes(value) ? HOURS : [...HOURS, value].sort((a, b) => a - b);
    inputs.every.replaceChildren(...all.map((hours) => h("option", { value: String(hours) }, everyLabel(hours))));
    inputs.every.value = String(value);
  }

  const formOf = (data) => ({
    url: data.url, username: data.username, password: "", prefix: data.prefix,
    auto: data.auto, everyHours: data.everyHours, keep: data.keep,
  });
  const readForm = () => ({
    url: inputs.url.value.trim(), username: inputs.username.value.trim(), password: inputs.password.value,
    prefix: inputs.prefix.value.trim(), auto: Boolean(inputs.auto.checked),
    everyHours: Number(inputs.every.value), keep: Number(inputs.keep.value),
  });

  function fill() {
    for (const id of FIELDS) inputs[id].value = formOf(state)[id];
    inputs.auto.checked = state.auto;
    inputs.keep.value = String(state.keep);
    drawEvery(state.everyHours);
  }

  function dirty() {
    if (!state) return false;
    const saved = formOf(state);
    return Object.entries(readForm()).some(([key, value]) => value !== saved[key]);
  }

  // ---- what happened and what comes next ---------------------------------------------------

  const show = (node, on) => (on ? node.removeAttribute("hidden") : node.setAttribute("hidden", ""));

  function lines() {
    if (!state.configured) return [h("p", null, t("common.backup.notConfigured"))];
    const out = [];
    const add = (key, params, attrs = null) => out.push(h("p", attrs, t(key, params)));
    if (state.running) add("common.backup.running");
    if (state.lastSyncedAt) add("common.backup.lastUpload", { time: timeText(state.lastSyncedAt), revision: state.lastSyncedRevision });
    else add("common.backup.never");
    const last = state.last;
    if (last && !last.ok) {
      const { message: why, remediation } = formatError(last.error);
      add("common.backup.failed", { time: timeText(last.at), why }, { class: "appearance-warning" });
      if (remediation) out.push(h("p", { class: "small muted" }, remediation));
    } else if (last?.unchanged) add("common.backup.unchanged", { time: timeText(last.at) });
    for (const warning of (last?.ok && last.warnings) || []) {
      out.push(h("p", { class: "small muted" }, `${t("common.backup.warning")} ${warning.message}`));
    }
    if (!state.auto) add("common.backup.autoOff");
    else if (new Date(state.nextAt) <= new Date()) add("common.backup.nextSoon");
    else add("common.backup.next", { time: timeText(state.nextAt) });
    return out;
  }

  function draw() {
    if (!state) return;
    status.replaceChildren(...lines());
    passwordNote.textContent = t(`common.backup.password.${state.passwordSource}`);
    show(forget, state.passwordSource === "file");
    for (const button of [saveButton, forget]) button.disabled = saving;
    runButton.disabled = saving || state.running || !state.configured;
  }

  function say(content, error = false) {
    message.setAttribute("class", error ? "appearance-warning small" : "settings-note small");
    message.textContent = content;
  }

  const reason = (error) => {
    const { message: why, remediation } = formatError(error);
    return [why || t("common.error.generic"), remediation].filter(Boolean).join(" ");
  };

  // ---- talking to the server -----------------------------------------------------------------

  async function follow(mine) {
    while (mine === visit && state?.running) {
      await new Promise((resolve) => wait(resolve));
      if (mine !== visit) return;
      try {
        const { data } = await api("/backup", {}, { cacheMode: "bypass" });
        if (mine !== visit) return;
        state = data;
      } catch { /* the server is busy or restarting: ask again */ }
      draw();
    }
  }

  async function save(extra = {}) {
    if (saving || !state) return;
    const mine = visit;
    saving = true;
    say(t("common.backup.testing"));
    draw();
    let saved = false;
    try {
      const { data } = await put("/backup", { ...readForm(), ...extra });
      saved = true;
      if (mine === visit) { state = data; fill(); }
      if (extra.forgetPassword) say(t("common.settings.saved"));
      else {
        await post("/backup/test", {});
        say(t("common.backup.works"));
      }
    } catch (error) {
      say(saved ? t("common.backup.savedButFails", { why: reason(error) }) : reason(error), true);
    } finally {
      saving = false;
      if (mine === visit) draw();
    }
  }

  async function runNow() {
    if (dirty()) return say(t("common.backup.saveFirst"), true);
    const mine = visit;
    say("");
    try {
      const { data } = await post("/backup/run", {});
      if (mine !== visit) return;
      state = data;
      draw();
      await follow(mine);
    } catch (error) {
      say(reason(error), true);
    }
  }

  onLangChange(() => {
    if (!state || !panel.childNodes?.length) return;
    drawEvery(Number(inputs.every.value));
    say("");
    draw();
  });

  return {
    async open() {
      const mine = ++visit;
      say("");
      try {
        const { data } = await api("/backup", {}, { cacheMode: "bypass" });
        if (mine !== visit) return;
        state = data;
      } catch (error) {
        if (mine === visit) panel.replaceChildren(h("p", { class: "appearance-warning small", role: "alert" }, `${error.code ? `${error.code}: ` : ""}${reason(error)}`));
        return;
      }
      fill();
      draw();
      panel.replaceChildren(
        text("p", { class: "settings-note small" }, "common.backup.intro"), status, form,
        text("p", { class: "settings-note small" }, "common.backup.privacy"),
        h("p", { class: "settings-note small" }, text("span", null, "common.backup.restore"), " ", h("code", null, "expnote backup pull --apply")));
      await follow(mine);
    },
    reset() {
      visit += 1;
      state = null;
      inputs.password.value = "";
      panel.replaceChildren();
    },
    dirty,
    isSaving: () => saving,
  };
}
