// Built-in "metadata" component (contract 9.5): the run's metadata object as a key list.
// `exclude_prefixes` hides keys a template shows elsewhere (robotics fields); `only_prefixes`
// keeps just those. A `wandb_url` stays a link, now only when it really is http(s).
import { isHttpUrl } from "/research/runs/components/shared.js";

const showValue = (c, key, value) => {
  const h = c.helpers.h;
  if (key === "wandb_url" && value && isHttpUrl(value)) return h("a", { href: String(value), target: "_blank", rel: "noreferrer" }, String(value));
  return typeof value === "string" ? value : JSON.stringify(value);
};

export default {
  id: "metadata",
  version: 1,
  accepts: { exclude_prefixes: { type: "string[]" }, only_prefixes: { type: "string[]" } },
  needs: [],
  render(el, ctx) {
    const draw = (c) => {
      const { exclude_prefixes: exclude = [], only_prefixes: only = [] } = c.options;
      const h = c.helpers.h;
      const entries = Object.entries((c.run || {}).metadata || {})
        .filter(([key]) => !exclude.some((p) => key.startsWith(p)))
        .filter(([key]) => !only.length || only.some((p) => key.startsWith(p)));
      if (!entries.length) {
        el.replaceChildren(h("span", { class: "muted", "data-i18n": "runs.run.noMetadata" }, c.t("runs.run.noMetadata")));
        return;
      }
      el.replaceChildren(h("ul", { class: "metadata-list" }, ...entries.map(([key, value]) => h("li", null, h("code", null, key), ": ", showValue(c, key, value)))));
    };
    draw(ctx);
    return { update: draw };
  },
};
