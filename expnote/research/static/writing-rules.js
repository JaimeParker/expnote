// The user's writing rules of one project (Settings → Templates): a list that starts
// empty; each rule is added, edited and removed here. Agents get them before they write.
import { bind, formatError, t } from "/research/i18n-research.js";
import { clear, errorBox, h, liveLabel } from "/research/ui.js";

export function wireWritingRules({ panel, api, post }) {
  let path = null;
  let rules = [];
  let editing = null; // the id of the rule being edited
  let field = null; // the edited rule's text
  let draft = null; // the new rule's text
  let busy = false;
  let loadId = 0;

  const button = (key, cls, onclick, type = "button") => h("button", { class: `btn small ${cls}`, type, onclick }, liveLabel(key));
  const textarea = (value, labelKey) => {
    const node = h("textarea", { rows: 2 });
    node.value = value;
    bind(node, "aria-label", (api) => api.t(labelKey));
    return node;
  };
  const edited = () => editing !== null && field.value !== rules.find((rule) => rule.id === editing).text;
  const dirty = () => Boolean(edited() || draft?.value.trim());
  const canDiscard = () => !dirty() || window.confirm(t("core.writingRules.discardConfirm"));

  function reset() {
    loadId += 1;
    path = editing = field = draft = null;
    rules = [];
    clear(panel);
  }

  async function load(requestPath) {
    path = requestPath;
    const request = ++loadId;
    clear(panel).append(h("p", { role: "status", class: "muted" }, t("common.loading")));
    try {
      const { data } = await api(requestPath);
      if (request !== loadId) return;
      rules = data.rules;
      editing = field = draft = null;
      render();
    } catch (error) {
      if (request === loadId) clear(panel).append(errorBox(error, () => load(requestPath)));
    }
  }

  function open(project) {
    // Rules are also added from an annotation: read them again unless something is being typed.
    if (project && !dirty()) load(`/projects/${encodeURIComponent(project)}/writing-rules`);
  }

  function item(rule) {
    if (rule.id === editing) {
      field = textarea(field?.value ?? rule.text, "core.writingRules.text");
      return h("li", { class: "writing-rule" }, field,
        h("div", { class: "writing-rule-actions" },
          button("core.writingRules.cancel", "ghost", () => { editing = field = null; render(); }),
          button("core.writingRules.save", "primary", () => change(`/${rule.id}`, { text: field.value, version: rule.version }, true))));
    }
    return h("li", { class: "writing-rule" },
      h("div", { class: "writing-rule-text" }, rule.text,
        rule.source ? h("span", { class: "muted small" }, rule.source) : null),
      h("div", { class: "writing-rule-actions" },
        button("core.writingRules.edit", "ghost", () => {
          if (edited() && !window.confirm(t("core.writingRules.discardConfirm"))) return;
          editing = rule.id; field = null; render(); field.focus?.();
        }),
        button("core.writingRules.remove", "ghost", () => {
          if (window.confirm(t("core.writingRules.removeConfirm"))) change(`/${rule.id}/remove`, { version: rule.version });
        })));
  }

  function render(failure = null) {
    draft = textarea(draft?.value ?? "", "core.writingRules.new");
    bind(draft, "placeholder", (api) => api.t("core.writingRules.placeholder"));
    clear(panel).append(
      h("p", { class: "settings-note small" }, liveLabel("core.writingRules.hint")),
      rules.length ? h("ol", { class: "writing-rules" }, rules.map(item)) : h("p", { class: "muted" }, liveLabel("core.writingRules.empty")),
      h("form", { class: "writing-rule-new", onsubmit(event) { event.preventDefault(); change("", { text: draft.value }); } },
        draft, button("core.writingRules.add", "primary", null, "submit")),
      h("p", { class: "appearance-warning small", role: "alert", hidden: !failure }, failure));
  }

  // `wasEdit`: the change saved the open edit; any other change keeps it open.
  async function change(suffix, body, wasEdit = false) {
    if (busy || (body.text !== undefined && !body.text.trim())) return;
    busy = true;
    try {
      const { data } = await post(path + suffix, body);
      rules = data.rules;
      if (!suffix) draft = null;
      if (wasEdit || !rules.some((rule) => rule.id === editing)) editing = field = null;
      render();
    } catch (error) {
      render(formatError(error).message || error.message);
    } finally { busy = false; }
  }

  return { open, reset, dirty, canDiscard };
}
