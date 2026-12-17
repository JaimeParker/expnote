// Built-in "kv" component (contract 9.5, 4.2): labelled values of template fields, formatted by
// field type (qty, ratio with Wilson CI, enum, list, kv, table, refs, url). A field that other
// listed fields `requires` (metric definitions) is printed first, in its own captioned group.
import { definitionList, emptyNote, inferType, present } from "/research/runs/components/shared.js";

export default {
  id: "kv",
  version: 1,
  accepts: { fields: { type: "string[]", required: true } },
  needs: [],
  render(el, ctx) {
    const draw = (c) => {
      const h = c.helpers.h;
      const keys = c.options.fields || [];
      const pair = (key) => {
        const value = c.value(key);
        return present(value) ? [c.fieldDef(key) || { key, type: inferType(value) }, value] : null;
      };
      const shown = keys.map(pair).filter(Boolean);
      if (!shown.length) {
        el.replaceChildren(emptyNote(c, "runs.cmp.empty"));
        return;
      }
      const needed = new Set(shown.flatMap(([def]) => def.requires || []));
      const defKeys = [...needed].filter((key) => present(c.value(key)));
      const definitions = defKeys.map(pair).filter(Boolean);
      const rest = shown.filter(([def]) => !defKeys.includes(def.key));
      const parts = [];
      if (definitions.length) {
        parts.push(h("div", { class: "kv-group kv-definitions" }, h("h3", { class: "kv-caption" }, c.t("runs.cmp.kv.definitions")), definitionList(c, definitions)));
      }
      if (rest.length) parts.push(definitionList(c, rest));
      el.replaceChildren(h("div", { class: "kv-body" }, ...parts));
    };
    draw(ctx);
    return { update: draw };
  },
};
