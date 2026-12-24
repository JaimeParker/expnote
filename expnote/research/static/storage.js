import { bind, formatError, t } from "/research/i18n-research.js";
import { clear, h } from "/research/ui.js";

function details(key, rows, format = String) {
  if (!rows?.length) return null;
  const label = h("span", null, t(key));
  bind(label, "text", (api) => api.t(key));
  return h("details", null,
    h("summary", null, label, ` (${rows.length})`),
    h("ul", { class: "storage-paths" }, rows.map(row => h("li", null, format(row)))),
  );
}

export function storageControl(ctx) {
  const path = `/projects/${encodeURIComponent(ctx.project)}/storage`;
  const section = h("section", { class: "panel storage-panel", hidden: true, "aria-label": t("core.storage.aria") });
  const status = h("p", { class: "muted", role: "status" });
  const toggle = h("button", { class: "btn small", type: "button", "aria-expanded": "false" }, t("core.storage.toggle"));
  bind(toggle, "text", (api) => api.t("core.storage.toggle"));
  bind(section, "aria-label", (api) => api.t("core.storage.aria"));

  function showPanel(open) {
    section.hidden = !open;
    toggle.setAttribute("aria-expanded", String(open));
  }

  function fields(data) {
    const choice = (labelKey, value) => {
      const vaultOption = h("option", { value: "vault" }, t("core.storage.vault"));
      bind(vaultOption, "text", (api) => api.t("core.storage.vault"));
      const researchOption = h("option", { value: "research" }, t("core.storage.researchOption"));
      bind(researchOption, "text", (api) => api.t("core.storage.researchOption"));
      const select = h("select", null, vaultOption, researchOption);
      select.value = value;
      const labelText = h("span", null, t(labelKey));
      bind(labelText, "text", (api) => api.t(labelKey));
      return { select, label: h("label", null, labelText, select) };
    };
    const ev = choice("core.storage.evLabel", data.evidenceLocation);
    const res = choice("core.storage.resLabel", data.resultsLocation);
    const review = h("div", { class: "storage-preview" });
    const preview = h("button", { type: "submit", class: "btn small" }, t("core.storage.previewMigration"));
    bind(preview, "text", (api) => api.t("core.storage.previewMigration"));
    const form = h("form", { class: "storage-fields" }, ev.label, res.label, preview);

    async function request(options, apply) {
      preview.disabled = ev.select.disabled = res.select.disabled = true;
      clear(review);
      status.textContent = apply ? t("core.storage.applying") : t("core.storage.preparing");
      try {
        const result = (await ctx.post(path, { ...options, dryRun: !apply })).data;
        status.textContent = result.applied ? t("core.storage.updated") : "";
        if (result.applied) {
          fields(result);
          status.textContent = t("core.storage.updated");
          return;
        }
        if (!result.planHash) {
          status.textContent = t("core.storage.alreadyInUse");
          return;
        }
        const movement = ({ source, target }) => `${source} → ${target}`;
        const confirm = h("button", { type: "button", class: "btn small primary", disabled: Boolean(result.conflicts.length) },
          t("core.storage.applyMigration"));
        bind(confirm, "text", (api) => api.t("core.storage.applyMigration"));
        confirm.addEventListener("click", () => request({ ...options, expectedPlanHash: result.planHash }, true));
        review.append(
          ...[
            details("core.storage.docsToMove", result.moves, movement),
            details("core.storage.imagesToCopy", result.copyImages, movement),
            details("core.storage.imagesToArchive", result.archiveImages),
            details("core.storage.notesLinks", result.rewrite),
            details("core.storage.imagesUnavailable", result.missingImages),
            details("core.storage.conflicts", result.conflicts),
          ].filter(Boolean),
          confirm,
        );
        if (result.conflicts.length) status.textContent = t("core.storage.resolveConflicts");
      } catch (error) {
        status.textContent = formatError(error).message || t("core.storage.updateFailed");
      } finally {
        preview.disabled = ev.select.disabled = res.select.disabled = false;
      }
    }

    form.addEventListener("submit", event => {
      event.preventDefault();
      request({ ev: ev.select.value, res: res.select.value }, false);
    });
    for (const select of [ev.select, res.select]) {
      select.addEventListener("change", () => {
        clear(review);
        status.textContent = "";
      });
    }
    const title = h("h2", null, t("core.storage.title"));
    bind(title, "text", (api) => api.t("core.storage.title"));
    clear(section).append(
      title,
      form,
      h("p", { class: "small", title: data.absEvidenceAppendixDir }, t("core.storage.evPath", { path: data.absEvidenceDir })),
      h("p", { class: "small" }, t("core.storage.resPath", { path: data.absResultsDir })),
      status,
      review,
    );
  }

  toggle.addEventListener("click", async () => {
    if (!section.hidden) {
      showPanel(false);
      return;
    }
    showPanel(true);
    clear(section).append(status);
    status.textContent = t("core.storage.loading");
    try {
      const { data } = await ctx.api(path);
      if (data.interrupted) {
        status.textContent = t("core.storage.interrupted", { command: `expnote project restore-storage ${ctx.project} --apply` });
      } else if (data.detached) {
        status.textContent = t("core.storage.detached", { path: data.absContentRoot });
      } else if (data.layout === "split") {
        status.textContent = "";
        fields(data);
      } else {
        status.textContent = t("core.storage.vaultLayout", { command: `expnote project migrate-layout ${ctx.project}` });
      }
    } catch (error) {
      status.textContent = formatError(error).message || t("core.storage.loadFailed");
    }
  });

  return h("div", { class: "storage-control" }, toggle, section);
}
