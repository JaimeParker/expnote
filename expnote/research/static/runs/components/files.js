// Built-in "files" component (contract 9.5, 6.1): registered artifacts that are not shown inline
// (bags, datasets, checkpoints, logs, ...) as file chips: kind, path, size, hash state and a
// copy-path button. Nothing is read or copied; the hash is re-checked only when asked (click).
// `viewer-link` artifacts and viewer-link table fields become plain links (http(s), foxglove://).
import { artifactsOf, baseName, definitionList, emptyNote, formatBytes, inferType, isViewerUrl, link, present } from "/research/runs/components/shared.js";

const isViewerTable = (def) => def?.type === "table" && Array.isArray(def.columns) && def.columns.some((c) => c.key === "url") && def.columns.some((c) => c.key === "tool");

function viewerLinks(c, rows) {
  const h = c.helpers.h;
  return h("ul", { class: "files-links" }, ...rows.filter((r) => r && isViewerUrl(r.url)).map((r) => h("li", null,
    h("span", { class: "kv-chip" }, String(r.tool || "other")), " ", link(c, r.url, String(r.label || r.url), { schemes: "viewer", className: "kv-link" }))));
}

function hashChip(c, artifact) {
  const h = c.helpers.h;
  if (!artifact.sha256) return h("span", { class: "file-hash", "data-state": "none" }, c.t("runs.cmp.files.hashNone"));
  const chip = h("button", { class: "file-hash", type: "button", "data-state": "recorded", title: `sha256:${artifact.sha256}` }, `sha256:${String(artifact.sha256).slice(0, 10)}…`);
  chip.addEventListener("click", async () => {
    chip.disabled = true;
    try {
      const url = `/api/runs/${encodeURIComponent(c.run.id)}/artifacts/${encodeURIComponent(artifact.id)}/info?verify=1`;
      const info = await c.api.get(url);
      const state = info?.exists === false ? "missing" : info?.hash_ok === true ? "ok" : info?.hash_ok === false ? "changed" : "none";
      chip.dataset.state = state;
      chip.textContent = c.t(state === "ok" ? "runs.cmp.files.hashOk" : state === "changed" ? "runs.cmp.files.hashChanged" : state === "missing" ? "runs.cmp.media.missing" : "runs.cmp.files.hashNone");
    } catch (error) {
      if (error?.name === "AbortError") return;
      chip.dataset.state = "missing";
      chip.textContent = c.t(error?.status === 404 ? "runs.cmp.media.outside" : "runs.cmp.media.missing");
    }
  });
  return chip;
}

function chip(c, artifact) {
  const h = c.helpers.h;
  const meta = artifact.metadata || {};
  const label = meta.label || artifact.note || "";
  const remote = /^https?:\/\//i.test(String(artifact.uri || ""));
  const copy = h("button", { class: "file-copy", type: "button" }, c.t("runs.cmp.files.copyPath"));
  const path = remote || isViewerUrl(artifact.uri) ? link(c, artifact.uri, String(artifact.uri), { schemes: "viewer", className: "file-path" }) : h("code", { class: "file-path" }, String(artifact.uri));
  // The button says whether the path was copied, or selects it for Ctrl+C.
  copy.addEventListener("click", async () => {
    copy.textContent = c.helpers.copyMessage(await c.helpers.copyText(String(artifact.uri), { fallback: path }));
  });
  return h("li", { class: "file-chip", "data-kind": artifact.kind },
    h("span", { class: "kv-chip file-kind" }, String(artifact.kind)),
    label ? h("span", { class: "file-label" }, String(label)) : h("span", { class: "file-label" }, baseName(artifact.uri)),
    path,
    artifact.size_bytes !== undefined && artifact.size_bytes !== null ? h("span", { class: "muted file-size" }, c.t("runs.cmp.files.size", { size: formatBytes(artifact.size_bytes) })) : null,
    remote ? null : hashChip(c, artifact),
    remote ? null : copy);
}

export default {
  id: "files",
  version: 1,
  accepts: { artifact_kinds: { type: "string[]" }, fields: { type: "string[]" } },
  needs: [],
  render(el, ctx) {
    const draw = (c) => {
      const h = c.helpers.h;
      const items = artifactsOf(c, c.options.artifact_kinds);
      const chips = items.filter((a) => a.kind !== "viewer-link").map((a) => chip(c, a));
      const links = items.filter((a) => a.kind === "viewer-link" && isViewerUrl(a.uri)).map((a) => ({ tool: a.metadata?.tool || "other", label: a.metadata?.label || a.note || a.uri, url: a.uri }));
      const pairs = [];
      for (const key of c.options.fields || []) {
        const value = c.value(key);
        if (!present(value)) continue;
        const def = c.fieldDef(key) || { key, type: inferType(value) };
        if (isViewerTable(def)) links.push(...value.filter((r) => r && typeof r === "object"));
        else pairs.push([def, value]);
      }
      const parts = [];
      if (chips.length) parts.push(h("ul", { class: "files-list" }, ...chips));
      if (links.length) parts.push(viewerLinks(c, links));
      if (pairs.length) parts.push(definitionList(c, pairs));
      el.replaceChildren(...(parts.length ? parts : [emptyNote(c, "runs.cmp.files.empty")]));
    };
    draw(ctx);
    return { update: draw };
  },
};
