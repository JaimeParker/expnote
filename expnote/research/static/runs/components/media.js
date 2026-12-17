// Built-in "media" component (contract 9.5, 6.6): registered artifacts that carry `media`
// (set by the server only for allow-listed local files and links). Images open in the shared
// viewer (the trusted-image URL pattern), videos are `<video controls preload="metadata">`
// over the Range-capable route, PDFs open in a new tab, remote URLs are plain links. A file
// that fails to load says whether it is missing or outside the allowed folders.
import { apiPath, artifactsOf, baseName, emptyNote, isHttpUrl } from "/research/runs/components/shared.js";

const kindOf = (media) => {
  const mime = String(media?.mime || "");
  if (mime.startsWith("image/")) return "image";
  if (mime.startsWith("video/")) return "video";
  if (mime === "application/pdf") return "pdf";
  return null;
};

// /info answers 200 `{exists:false}` for a registered file that is gone, and 404 when the path is
// not servable at all (outside every allowed root, wrong scheme, ...).
async function whyUnavailable(c, url) {
  try {
    await c.api.get(apiPath(url).replace(/\/file(\?|$)/, "/info$1"));
    return "runs.cmp.media.missing";
  } catch (error) {
    return error?.status === 404 ? "runs.cmp.media.outside" : "runs.cmp.media.missing";
  }
}

function caption(c, artifact) {
  const h = c.helpers.h;
  const meta = artifact.metadata || {};
  const title = meta.label || artifact.note || baseName(artifact.uri);
  const bits = [meta.trial_id, meta.camera, meta.t_start !== undefined && meta.t_end !== undefined ? `${meta.t_start}–${meta.t_end}` : null]
    .filter((v) => v !== undefined && v !== null && v !== "");
  return h("figcaption", null, h("span", { class: "media-title" }, String(title)), bits.length ? h("span", { class: "muted media-meta" }, ` ${bits.join(" · ")}`) : null);
}

function card(c, artifact) {
  const h = c.helpers.h;
  const media = artifact.media;
  const name = String(artifact.metadata?.label || artifact.note || baseName(artifact.uri));
  const slot = h("div", { class: "media-slot" });
  const fail = async (url) => {
    const key = await whyUnavailable(c, url);
    slot.replaceChildren(h("p", { class: "media-missing" }, c.t(key)));
  };
  const kind = kindOf(media);
  if (media.url && kind === "image") {
    const img = h("img", { src: media.url, alt: name, loading: "lazy" });
    img.addEventListener("error", () => { fail(media.url); });
    slot.append(h("a", { class: "image-trigger", href: media.url, target: "_blank", rel: "noopener" }, img));
  } else if (media.url && kind === "video") {
    const video = h("video", { controls: true, preload: "metadata", src: media.url, playsinline: true });
    video.addEventListener("error", () => { fail(media.url); });
    slot.append(video);
  } else if (media.url && kind === "pdf") {
    slot.append(h("a", { class: "media-link", href: media.url, target: "_blank", rel: "noopener" }, c.t("runs.cmp.media.openPdf")));
  } else if (media.link && isHttpUrl(media.link)) {
    slot.append(h("a", { class: "media-link", href: media.link, target: "_blank", rel: "noreferrer noopener" }, c.t("runs.cmp.media.remote")));
  } else {
    return null;
  }
  return h("figure", { class: "media-card", "data-kind": kind || "link" }, slot, caption(c, artifact));
}

export default {
  id: "media",
  version: 1,
  accepts: {
    artifact_kinds: { type: "string[]" },
    layout: { type: "enum", values: ["grid", "list"], default: "grid" },
  },
  needs: [],
  render(el, ctx) {
    const draw = (c) => {
      const h = c.helpers.h;
      const cards = artifactsOf(c, c.options.artifact_kinds).filter((a) => a.media).map((a) => card(c, a)).filter(Boolean);
      if (!cards.length) { el.replaceChildren(emptyNote(c, "runs.cmp.media.empty")); return; }
      el.replaceChildren(h("div", { class: "media-grid", "data-layout": c.options.layout === "list" ? "list" : "grid" }, ...cards));
    };
    draw(ctx);
    return { update: draw };
  },
};
