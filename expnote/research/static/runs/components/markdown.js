// Built-in "markdown" component (contract 9.5): the Analysis (or any `<field>_html`) through
// the shared reader pass, so KaTeX, Mermaid, tables and the image viewer all work.
export default {
  id: "markdown",
  version: 1,
  accepts: { field: { type: "string", required: true } },
  needs: [],
  render(el, ctx) {
    const draw = (c) => {
      const html = (c.run || {})[`${c.options.field}_html`];
      if (html) el.replaceChildren(c.helpers.prose(html, "runs-prose"));
      else el.replaceChildren(c.helpers.h("p", { class: "muted", "data-i18n": "runs.run.noAnalysis" }, c.t("runs.run.noAnalysis")));
    };
    draw(ctx);
    return { update: draw };
  },
};
