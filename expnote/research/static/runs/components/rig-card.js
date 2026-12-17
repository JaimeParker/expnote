// Built-in "rig-card" component (contract 9.5, 5): the pinned revision of the rig a run used
// (`{id, rev}` under `field`), rendered with the template's `rig.fields`. Says when the rig has
// a newer revision, was deleted, or cannot be found. Read-only.
import { definitionList, emptyNote, inferType, present } from "/research/runs/components/shared.js";

const is404 = (error) => error?.status === 404;

export default {
  id: "rig-card",
  version: 1,
  accepts: { field: { type: "string", default: "robotics.rig" } },
  needs: [],
  render(el, ctx) {
    let current = ctx;
    let dead = false;
    let cache = null; // { key, state }
    let seq = 0;

    const paint = (c, state) => {
      const h = c.helpers.h;
      if (state.error) { el.replaceChildren(h("p", { class: "rig-note rig-missing" }, c.t("runs.cmp.rig.missing", { id: state.id }))); return; }
      const { head, rev, revision } = state;
      const notes = [];
      if (head.deleted) notes.push(h("p", { class: "rig-note rig-deleted" }, c.t("runs.cmp.rig.deleted")));
      if (Number(head.current_rev) > Number(rev)) {
        const href = `/api/rigs/${encodeURIComponent(state.id)}/revisions/${encodeURIComponent(head.current_rev)}`;
        notes.push(h("p", { class: "rig-note rig-newer" }, h("a", { href, target: "_blank", rel: "noopener" }, c.t("runs.cmp.rig.newer", { rev: head.current_rev }))));
      }
      const content = revision.content && typeof revision.content === "object" ? revision.content : {};
      const defs = (c.template?.rig?.fields || []);
      const pairs = defs.filter((def) => present(content[def.key])).map((def) => [def, content[def.key]]);
      for (const key of Object.keys(content)) if (!defs.some((d) => d.key === key) && present(content[key])) pairs.push([{ key, type: inferType(content[key]) }, content[key]]);
      el.replaceChildren(
        h("p", { class: "rig-title" }, h("strong", null, c.t("runs.cmp.rig.revision", { id: state.id, rev })), head.title ? h("span", { class: "muted" }, ` — ${head.title}`) : null),
        ...notes,
        pairs.length ? definitionList(c, pairs) : emptyNote(c, "runs.cmp.empty"));
    };

    const start = async (c) => {
      current = c;
      const ref = c.value(c.options.field || "robotics.rig");
      if (!ref || typeof ref !== "object" || !ref.id) { cache = null; el.replaceChildren(emptyNote(c, "runs.cmp.empty")); return; }
      const key = `${ref.id}@${ref.rev ?? ""}`;
      if (cache && cache.key === key) { paint(c, cache.state); return; }
      const mine = ++seq;
      const id = String(ref.id);
      let state;
      try {
        const head = await c.api.get(`/api/rigs/${encodeURIComponent(id)}`);
        const rev = ref.rev ?? head.current_rev;
        const revision = await c.api.get(`/api/rigs/${encodeURIComponent(id)}/revisions/${encodeURIComponent(rev)}`);
        state = { id, head, rev, revision };
      } catch (error) {
        if (error?.name === "AbortError") return;
        state = { id, error: is404(error) ? "missing" : "failed" };
      }
      if (dead || mine !== seq) return;
      cache = { key, state };
      paint(current, state);
    };
    start(ctx);
    return { update: (c) => { start(c); }, destroy() { dead = true; } };
  },
};
