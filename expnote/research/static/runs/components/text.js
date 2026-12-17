// Built-in "text" component (contract 9.5): one base text field (purpose, relation, result) as
// the server-rendered `<field>_html` paragraph, math typeset like every Runs text cell today.
export default {
  id: "text",
  version: 1,
  accepts: { field: { type: "string", required: true } },
  needs: [],
  render(el, ctx) {
    const draw = (c) => {
      const field = c.options.field;
      const run = c.run || {};
      const p = c.helpers.h("p", { "data-math-text": true });
      const html = run[`${field}_html`];
      if (html) p.innerHTML = html; // server-sanitised Markdown/KaTeX source, the same as the page did
      else p.textContent = run[field] || c.t("runs.common.tbd");
      el.replaceChildren(p);
      c.helpers.typesetMath?.(p);
    };
    draw(ctx);
    return { update: draw };
  },
};
