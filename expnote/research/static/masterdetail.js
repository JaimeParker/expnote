// Master-detail: a list on the left, the selected item's full detail in a preview pane on the right.
// Selecting writes `?sel=<id>` so reload and back keep it; below 1100px rows navigate to full pages.
import { clear, errorBox, h, icon, isMaster, skeleton } from "/research/ui.js";
import { writeHash } from "/research/nav.js";
import { bind as bindI18n, t } from "/research/i18n-research.js";
import { getActiveScrollRestoreSnapshot, getScrollRestoration, restoreContainerScroll } from "/research/scroll-restore.js";

// `load(id)` -> Promise<{kind, node}>; `fullHref(id)` is the full page; `hashFor(id|null)` is this page's own hash.
export function masterDetail({ load, fullHref, hashFor, hint }) {
  const rows = new Map();
  let order = [];
  let current = null;
  let token = 0;

  const kindLabel = h("span", { class: "preview-kind" });
  const openLabel = h("span", null, t("core.preview.openPage"));
  const openLink = h("a", { class: "open-full", href: "#/" }, openLabel, icon("external"));
  const closeButton = h("button", { type: "button", class: "btn small ghost", "aria-label": t("core.preview.closeAria"), title: t("core.preview.closeTitle"), onclick: () => select(null) }, icon("close"));
  const body = h("div", { class: "preview-body" });
  const node = h("aside", { class: "preview", "aria-label": t("core.preview.aria"), "data-empty": "true" }, h("header", { class: "preview-head" }, kindLabel, openLink, closeButton), body);

  bindI18n(closeButton, "aria-label", (api) => api.t("core.preview.closeAria"));
  bindI18n(closeButton, "title", (api) => api.t("core.preview.closeTitle"));
  bindI18n(node, "aria-label", (api) => api.t("core.preview.aria"));
  bindI18n(openLabel, "text", (api) => api.t("core.preview.openPage"));
  // The preview kind is supplied per load as a catalog key (kindKey), a
  // resolver function, or a plain string; resolve it live so it follows a
  // language switch even while the preview (and any draft in it) stays mounted.
  let kindState = null;
  bindI18n(kindLabel, "text", (api) => !kindState ? "" : kindState.key ? api.t(kindState.key) : typeof kindState.fn === "function" ? kindState.fn(api) : kindState.text || "");

  function showHint() {
    node.setAttribute("data-empty", "true");
    kindState = null;
    kindLabel.textContent = "";
    clear(body).append(h("div", { class: "preview-hint" }, hint));
  }
  showHint();

  function mark() {
    for (const [id, el] of rows) {
      if (id === current) el.setAttribute("aria-current", "true");
      else el.removeAttribute("aria-current");
    }
  }

  // Keep the scroll controller's route key in sync with pushState/replaceState
  // selection writes (no hashchange/show() fires for them): flush the
  // outgoing selection's capture first, then switch keys.
  function syncScrollRoute(href) {
    try { getScrollRestoration().syncRouteKey(href); } catch { /* restoration is best-effort */ }
  }

  async function select(id, { write = true, push = false } = {}) {
    if (id === null || id === undefined || id === "") {
      current = null;
      token++;
      mark();
      showHint();
      if (write) { const href = hashFor(null); syncScrollRoute(href); writeHash(href); }
      return;
    }
    current = id;
    mark();
    const row = rows.get(id);
    if (row && row.scrollIntoView) row.scrollIntoView({ block: "nearest" });
    if (write) { const href = hashFor(id); syncScrollRoute(href); writeHash(href, { push }); }
    if (!isMaster()) return;
    const mine = ++token;
    node.setAttribute("data-empty", "false");
    openLink.setAttribute("href", fullHref(id));
    clear(body).append(skeleton(6));
    try {
      const loaded = await load(id);
      if (mine !== token) return;
      kindState = loaded.kindKey ? { key: loaded.kindKey } : typeof loaded.kind === "function" ? { fn: loaded.kind } : { text: loaded.kind || "" };
      kindLabel.textContent = kindState.key ? t(kindState.key) : typeof kindState.fn === "function" ? kindState.fn({ t }) : kindState.text;
      clear(body).append(h("div", { class: "preview-enter" }, loaded.node));
      body.scrollTop = 0;
      // Armed reload restore: when the saved snapshot carries this
      // selection's preview/list positions, restore them (clamped)
      // instead of leaving the preview at the top. A mismatched sel
      // keeps the default 0 (handled inside restoreContainerScroll).
      try {
        const sr = getActiveScrollRestoreSnapshot();
        const containers = sr?.containers;
        if (containers?.previewBody) restoreContainerScroll(containers.previewBody, body, { selId: id });
        if (containers?.mdList) {
          const list = node.parentNode?.querySelectorAll?.('.md-list')?.[0] || null;
          if (list) restoreContainerScroll(containers.mdList, list, { selId: id });
        }
      } catch { /* restoration is best-effort */ }
    } catch (error) {
      if (mine !== token) return;
      clear(body).append(errorBox(error));
    }
  }

  function move(delta) {
    if (!order.length) return false;
    const at = order.indexOf(current);
    const next = at < 0 ? (delta > 0 ? 0 : order.length - 1) : Math.max(0, Math.min(order.length - 1, at + delta));
    select(order[next]);
    return true;
  }

  // Wire one list row: a click selects it (wide screens); inner links such as plan tags still navigate.
  function bind(id, row) {
    rows.set(id, row);
    row.setAttribute("data-id", id);
    if (id === current) row.setAttribute("aria-current", "true");
    // Enter on a focused row link selects that row; once it is selected, Enter falls through to "open the page".
    row.addEventListener("keydown", (event) => {
      if (event.key !== "Enter" || id === current || !isMaster()) return;
      const onLink = event.target.closest && event.target.closest(".row-link");
      if (!onLink) return;
      event.preventDefault();
      event.stopPropagation();
      select(id, { push: true });
    });
    row.addEventListener("click", (event) => {
      if (!isMaster() || event.metaKey || event.ctrlKey || event.shiftKey || event.button) return;
      const inner = event.target.closest ? event.target.closest("a, button, input, label, select, textarea") : null;
      if (inner && !inner.classList.contains("row-link")) return;
      event.preventDefault();
      select(id, { push: true });
    });
  }

  return {
    node,
    bind,
    select,
    reset: () => {
      rows.clear();
      order = [];
    },
    setOrder: (ids) => {
      order = ids;
    },
    // First paint: honour `sel`, otherwise open the first row on a wide screen.
    start(sel, { auto = true } = {}) {
      if (sel) select(sel, { write: false });
      else if (auto && isMaster() && order.length) select(order[0], { write: true });
    },
    current: () => current,
    has: (id) => rows.has(id),
    keys: {
      j: () => move(1),
      k: () => move(-1),
      Enter: () => {
        if (current === null) return false;
        window.location.hash = fullHref(current);
        return true;
      },
      Escape: () => {
        if (current === null) return false;
        select(null);
        return true;
      },
    },
  };
}

// A group of mutually exclusive filter buttons ("any" plus the options), each with a count.
// `title` may be a plain string, a catalog key object `{ key, params }`,
// a `{ labelKey }`-style object, or a resolver `(api) => string`; the heading
// is bound so it relocalizes live without re-rendering the list.
export function facet(title, items, current, onPick) {
  const titleKey = title && typeof title === "object" ? title.key || title.labelKey : null;
  const titleParams = title && typeof title === "object" ? title.params : undefined;
  const headingText = h("h3", null, titleKey ? t(titleKey, titleParams) : typeof title === "function" ? title({ t }) : title);
  if (titleKey) bindI18n(headingText, "text", (api) => api.t(titleKey, titleParams));
  else if (typeof title === "function") bindI18n(headingText, "text", (api) => title(api));
  const labelNode = (item) => {
    const key = item.labelKey || (item.label && typeof item.label === "object" && item.label.key ? item.label.key : null);
    if (!key) return item.node || item.label;
    const span = h("span", null, t(key));
    bindI18n(span, "text", (api) => api.t(key));
    return span;
  };
  return h(
    "div",
    { class: "facet" },
    headingText,
    h(
      "ul",
      null,
      items.map((item) =>
        h(
          "li",
          null,
          h(
            "button",
            { type: "button", class: "facet-btn", "aria-pressed": item.value === current ? "true" : "false", onclick: () => onPick(item.value === current ? "" : item.value) },
            h("span", { class: "facet-label" }, labelNode(item)),
            item.count !== undefined ? h("span", { class: "count" }, String(item.count)) : null,
          ),
        ),
      ),
    ),
  );
}
