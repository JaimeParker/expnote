// Built-in "docs" component (contract 9.5): the related-docs table of today's run page.
// Rows carry `data-nav` buttons; the Runs frame already delegates those clicks.
import { docTable } from "/research/runs/layout.js";

export default {
  id: "docs",
  version: 1,
  accepts: {},
  needs: [],
  render(el, ctx) {
    let current = ctx;
    const fit = () => current.helpers.enhanceTables?.(el, { layout: "fill", frame: true });
    const draw = (c) => {
      current = c;
      // docTable escapes every cell; the rows are ids and titles of this workspace's docs.
      el.innerHTML = docTable((c.run || {}).docs || [], c.ws && c.ws !== "current" ? c.ws : null);
      fit();
    };
    draw(ctx);
    return { update: draw, refit: fit };
  },
};
