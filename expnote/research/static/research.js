import { wireSettings } from "/research/settings.js";
import { wireImageViewer } from "/research/image-viewer.js";
import { LANGUAGES, applyDom, bind, getLang, init, onLangChange, setLang, t, withLangHref } from "/research/i18n-research.js";
// expnote research GUI: shell, hash router and API client. Pages live in pages.js.
import { baseOf, nav, parseHash, redirectHash } from "/research/nav.js";
import { PAGES } from "/research/pages.js";
import { RequestTimeout, fetchJson } from "/research/request.js";
import { createRevisitRefresh, hasWorkInProgress } from "/research/revisit.js";
import { clear, errorBox, h, icon, route, setLaneOrder, skeleton } from "/research/ui.js";

const API = "/api/research";

export class ApiError extends Error {
  constructor(error, status) {
    super(error.message || "request failed");
    this.code = error.code || "ERROR";
    this.remediation = error.remediation || null;
    this.details = error.details || {};
    this.retryable = Boolean(error.retryable);
    this.status = status;
  }
}

async function request(url, options = {}) {
  let response, body;
  try {
    ({ response, body } = await fetchJson(url, { ...options, headers: { Accept: "application/json", ...(options.headers || {}) } }));
  } catch (cause) {
    if (cause instanceof RequestTimeout) throw new ApiError({ code: cause.code, message: cause.message, remediation: cause.remediation, details: cause.seconds !== undefined ? { seconds: cause.seconds } : {}, retryable: true }, 0);
    if (cause?.name === "AbortError") throw cause;
    throw new ApiError({ code: "NETWORK", message: "The server did not answer.", remediation: "Is `expnote web` still running?" }, 0);
  }
  if (body === null) throw new ApiError({ code: `HTTP_${response.status}`, message: `The server answered ${response.status} without JSON.` }, response.status);
  if (!body.ok) throw new ApiError(body.error || {}, response.status);
  return body;
}

export async function api(path, params = {}, options = {}) {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== null && value !== undefined && value !== "") query.set(key, String(value));
  }
  return request(`${API}${path}${query.toString() ? `?${query}` : ""}`, options);
}

// The per-process write token is templated into the page as a <meta>; read it when a write happens.
function writeToken() {
  const meta = typeof document.querySelector === "function" ? document.querySelector('meta[name="expnote-token"]') : null;
  return (meta && meta.getAttribute("content")) || "";
}

// A GUI write carries the local token. Project actions can also request a dry run.
export async function post(path, body) {
  return request(`${API}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Expnote-Token": writeToken() },
    body: JSON.stringify(body),
  });
}

export const state = { projects: [], features: {}, project: null };

const main = document.getElementById("main");
const topnav = document.getElementById("topnav");
const switchBox = document.getElementById("projectSwitch");
const searchInput = document.getElementById("searchInput");
let navigation = 0;
let activeAbort = null;

// Language: presentation-only. Switching updates mounted nodes in place via
// bindings/data-i18n; drafts, dialogs, selection and scroll are untouched.
init({ useStorage: !window.__EXPNOTE_DEMO__ });

let titleState = { kind: "raw", title: "expnote research" };
function applyTitle() {
  if (titleState.kind === "notFound") document.title = t("common.title.page", { title: t("common.title.notFound") });
  else if (titleState.kind === "error") document.title = t("common.title.page", { title: t("common.title.error") });
  else if (titleState.kind === "raw") document.title = titleState.title;
  else if (typeof titleState.title === "function") {
    const pageTitle = titleState.title();
    if (pageTitle) document.title = t("common.title.page", { title: pageTitle });
  }
  else if (titleState.title) document.title = t("common.title.page", { title: titleState.title });
}
function setTitle(kind, title) {
  titleState = { kind, title };
  applyTitle();
}

let runsLinkBase = null;
function updateRunsLink() {
  const runs = typeof document.getElementById === "function" ? document.getElementById("runsLink") : null;
  if (!runs) return;
  // Capture the templated href once (the static demo rewrites it to
  // "../runs/index.html") and always derive the language URL from that base.
  if (runsLinkBase === null) runsLinkBase = runs.getAttribute("href") || "/";
  runs.setAttribute("href", withLangHref(runsLinkBase));
}

function wireLanguageSwitch() {
  const select = typeof document.getElementById === "function" ? document.getElementById("langSwitch") : null;
  if (select) {
    for (const lang of LANGUAGES) select.append(h("option", { value: lang.id }, lang.label));
    select.value = getLang();
    select.addEventListener("change", (event) => setLang(event.target.value, { source: "user" }));
  }
  // Static chrome that the shim/demo DOM may not carry data-i18n attributes for.
  const settingsButton = document.getElementById("settingsButton");
  if (settingsButton) bind(settingsButton, "text", (api) => api.t("common.settings.label"));
  const helpButton = document.getElementById("helpButton");
  if (helpButton) {
    bind(helpButton, "title", (api) => api.t("common.help.title"));
    bind(helpButton, "aria-label", (api) => api.t("common.help.label"));
  }
  if (searchInput) bind(searchInput, "placeholder", (api) => api.t("common.search.placeholder"));
  const runsLink = document.getElementById("runsLink");
  if (runsLink) bind(runsLink, "text", (api) => api.t("common.nav.runs"));
  updateRunsLink();
  onLangChange(() => {
    applyTitle();
    updateRunsLink();
    // Live-switch the whole page body when nothing is in flight: a silent
    // refresh re-renders every view in the new language while preserving
    // scroll position and the `?sel=` selection. With work in progress
    // (drafts, dialogs, composers, a typed reason) `main` is left alone and
    // bound nodes update in place via bind()/applyDom instead.
    if (!hasWorkInProgress(main, document) && nav.refresh) {
      const refreshed = nav.refresh({ silent: true });
      if (refreshed && typeof refreshed.catch === "function") refreshed.catch(() => {});
    }
  });
  applyDom(document);
}

// ---- routing ------------------------------------------------------------------------------

export { parseHash };

function resolveRoute({ parts, params }) {
  if (!parts.length) return { kind: "home", page: PAGES.home, ctx: { params } };
  if (parts[0] !== "p" || !parts[1]) return null;
  const project = parts[1];
  const kind = parts[2];
  const arg = parts.slice(3).join("/");
  const ctx = { project, params, arg };
  if (!kind) return { kind: "project", page: PAGES.project, ctx };
  const page = PAGES[kind];
  return page ? { kind, page, ctx } : null;
}

function scrollToAnchor(hash) {
  const id = decodeURIComponent(hash.slice(1));
  const target = document.getElementById(id);
  if (target && target.scrollIntoView) target.scrollIntoView();
}

// After a write: rebuild the current page from fresh data without a loading flash.
async function refreshPage() {
  nav.baseKey = null;
  await show({ silent: true });
}
nav.refresh = refreshPage;

const laneLoaded = new Set();
const laneLoading = new Map();
const NO_LANE_KINDS = new Set(["home", "methodology", "m"]);

// Plan colours follow the plan list order, so fetch lightweight plan IDs once per project.
function ensureLanes(project) {
  if (!project || laneLoaded.has(project)) return Promise.resolve();
  if (laneLoading.has(project)) return laneLoading.get(project);
  const pending = api(`/projects/${encodeURIComponent(project)}/plans`, {
    include_archived: "true",
    ids_only: "true",
  })
    .then((body) => {
      setLaneOrder(body.data.plans.map((p) => p.id));
      laneLoaded.add(project);
    })
    .catch(() => {
      /* colours fall back to a hash of the plan id */
    })
    .finally(() => {
      laneLoading.delete(project);
    });
  laneLoading.set(project, pending);
  return pending;
}

async function show({ silent = false } = {}) {
  // `#section` inside a rendered note is an in-page anchor, not a route.
  let hash = window.location.hash;
  if (hash && !hash.startsWith("#/")) {
    scrollToAnchor(hash);
    return;
  }
  // An old discussion hash is replaced by its methodology page's (spec 6.1).
  const moved = redirectHash(hash);
  if (moved) {
    if (window.history && window.history.replaceState) window.history.replaceState(null, "", moved);
    else window.location.hash = moved;
    hash = moved;
  }
  const parsed = parseHash(hash);
  // Only `?sel=` changed on a master-detail page: move the selection, keep the page.
  if (nav.view && nav.view.select && baseOf(hash) === nav.baseKey) {
    nav.view.select(parsed.params.get("sel") || null);
    return;
  }
  const token = ++navigation;
  if (!silent) {
    activeAbort?.abort();
    nav.view = null;
  }
  const controller = typeof AbortController === "function" ? new AbortController() : null;
  if (!silent) activeAbort = controller;
  const pageApi = controller
    ? (path, params = {}, options = {}) => api(path, params, { signal: controller.signal, ...options })
    : api;
  const match = resolveRoute(parsed);
  state.project = match && match.ctx.project ? match.ctx.project : state.project;
  updateChrome(parsed);
  if (!match) {
    clear(main).append(errorBox({ code: "NOT_FOUND", message: "There is no such page.", remediation: "Use the navigation above." }));
    setTitle("notFound");
    return;
  }
  // A refresh after a write keeps what is on screen until the fresh page is ready.
  const scrolledTo = silent ? window.scrollY || 0 : 0;
  if (!silent) clear(main).append(skeleton(6));
  main.setAttribute("aria-busy", "true");
  try {
    if (match.ctx.project && !NO_LANE_KINDS.has(match.kind)) {
      await ensureLanes(match.ctx.project);
    }
    const view = await match.page({ ...match.ctx, state, api: pageApi, post });
    if (token !== navigation) return;
    clear(main).append(view.node);
    nav.view = view;
    nav.baseKey = baseOf(hash);
    setTitle("page", view.titleFn || view.title);
    if (silent) window.scrollTo(0, scrolledTo);
    else if (!view.keepScroll) window.scrollTo(0, 0);
    const anchor = parsed.params.get("anchor");
    if (anchor) {
      const target = document.getElementById(anchor) ||
        [...main.querySelectorAll("h1,h2,h3,h4,h5,h6")].find((node) => node.textContent.trim() === anchor);
      target?.scrollIntoView();
    }
  } catch (error) {
    if (error?.name === "AbortError" || token !== navigation) return;
    clear(main).append(errorBox(error, () => show()));
    setTitle("error");
  } finally {
    if (token === navigation) main.removeAttribute("aria-busy");
  }
}

// ---- chrome: project switcher, section links, search ----------------------------------------

function renderSwitcher() {
  const label = h("span", { class: "sr-only" }, t("common.project.label"));
  bind(label, "text", (api) => api.t("common.project.label"));
  clear(switchBox).append(label);
  if (!state.projects.length) return;
  if (state.projects.length === 1) {
    const only = state.projects[0];
    const name = h("a", { class: "project-name", href: route.project(only.id) }, only.name);
    switchBox.append(name);
    return;
  }
  const select = h(
    "select",
    { "aria-label": t("common.project.label"), onchange: (e) => (window.location.hash = route.project(e.target.value)) },
    state.projects.map((p) => {
      const opt = h("option", { value: p.id, selected: p.id === state.project ? true : null }, p.vaultOk ? p.name : t("common.project.offline", { name: p.name }));
      if (!p.vaultOk) bind(opt, "text", (api) => api.t("common.project.offline", { name: p.name }));
      return opt;
    }),
  );
  bind(select, "aria-label", (api) => api.t("common.project.label"));
  switchBox.append(select);
}

const SECTIONS = [
  ["common.nav.overview", (p) => route.project(p), []],
  ["common.nav.methodology", (p) => route.methodology(p), ["methodology", "m"]],
  ["common.nav.decisions", (p) => route.decisions(p), ["decisions", "engineering-decisions", "decision"]],
  ["common.nav.evidence", (p) => route.evList(p), ["ev"]],
  ["common.nav.todos", (p) => route.todos(p), ["todos", "todo"]],
  ["common.nav.search", (p) => route.search(p), ["search"]],
  ["common.nav.health", (p) => route.health(p), ["health"]],
];

function updateChrome({ parts }) {
  const project = parts[0] === "p" ? parts[1] : null;
  renderSwitcher();
  clear(topnav);
  if (!project) {
    topnav.setAttribute("hidden", "");
    return;
  }
  topnav.removeAttribute("hidden");
  const current = parts[2] || "";
  let activeLink = null;
  for (const [labelKey, href, kinds] of SECTIONS) {
    const active = kinds.length ? kinds.includes(current) : current === "" || current === "plan";
    const anchor = h("a", { href: href(project), "aria-current": active ? "page" : null }, t(labelKey));
    bind(anchor, "text", (api) => api.t(labelKey));
    if (active) activeLink = anchor;
    topnav.append(anchor);
  }
  // On a narrow screen the tabs scroll: keep the current one in view and fade the cut edge.
  if (typeof requestAnimationFrame === "function") {
    requestAnimationFrame(() => {
      if (activeLink) topnav.scrollLeft = Math.max(0, (activeLink.offsetLeft || 0) - 16);
      markTabOverflow();
    });
  }
}

function markTabOverflow() {
  const more = topnav.scrollWidth - topnav.clientWidth - topnav.scrollLeft > 4;
  if (more) topnav.setAttribute("data-more", "");
  else topnav.removeAttribute("data-more");
}

const KEYS = [
  ["/", "common.help.search"],
  ["j  k", "common.help.nextPrev"],
  ["Enter", "common.help.openSelected"],
  ["Esc", "common.help.closePreview"],
  ["[  ]", "common.help.prevNextTab"],
  ["a  r", "common.help.approveReject"],
  ["?", "common.help.toggle"],
];

function buildHelp() {
  const close = h("button", { type: "button", class: "btn small ghost", onclick: () => toggleHelp(false) }, icon("close"));
  bind(close, "aria-label", (api) => api.t("common.help.closeLabel"));
  const heading = h("h2", null, t("common.help.heading"));
  bind(heading, "text", (api) => api.t("common.help.heading"));
  const entries = KEYS.map(([keys, whatKey]) => {
    const dd = h("dd", null, t(whatKey));
    bind(dd, "text", (api) => api.t(whatKey));
    return [h("dt", null, keys.split("  ").map((k) => h("kbd", null, k))), dd];
  });
  const note = h("p", { class: "muted small" }, t("common.help.note"));
  bind(note, "text", (api) => api.t("common.help.note"));
  const box = h(
    "div",
    { class: "help", role: "dialog", hidden: true },
    h("div", { class: "help-head" }, heading, close),
    h("dl", null, entries),
    note,
  );
  bind(box, "aria-label", (api) => api.t("common.help.label"));
  document.body.append(box);
  return { box, close };
}

let help = null;
function toggleHelp(open) {
  help = help || buildHelp();
  const show = open === undefined ? help.box.hasAttribute("hidden") : open;
  if (show) {
    help.box.removeAttribute("hidden");
    help.close.focus();
  } else {
    help.box.setAttribute("hidden", "");
  }
}

function wireKeys(settings, closeImage) {
  topnav.addEventListener("scroll", markTabOverflow);
  window.addEventListener("resize", markTabOverflow);
  document.getElementById("searchForm").addEventListener("submit", (event) => {
    event.preventDefault();
    const project = state.project || (state.projects[0] && state.projects[0].id);
    const text = searchInput.value.trim();
    if (project) window.location.hash = route.search(project, { q: text });
  });
  const helpButton = document.getElementById("helpButton");
  if (helpButton) helpButton.addEventListener("click", () => toggleHelp());
  document.addEventListener("keydown", (event) => {
    const typing = /^(INPUT|TEXTAREA|SELECT)$/.test((event.target.tagName || "").toUpperCase());
    if (event.isComposing || event.keyCode === 229 || event.defaultPrevented || event.metaKey || event.ctrlKey || event.altKey) return;
    if (settings.isOpen()) {
      if (event.key === "Escape") {
        settings.close();
        event.preventDefault();
      }
      return;
    }
    if (event.key === "Escape") {
      if (help && !help.box.hasAttribute("hidden")) toggleHelp(false);
      else if (event.target === searchInput) {
        if (searchInput.value) searchInput.value = "";
        else searchInput.blur();
      }
      else if (closeImage()) event.preventDefault();
      else if (!typing && nav.view && nav.view.keys && nav.view.keys.Escape && nav.view.keys.Escape()) event.preventDefault();
      return;
    }
    if (typing || event.target.closest?.(".review-dock, .review-divider")) return;
    if (event.key === "/") {
      event.preventDefault();
      searchInput.focus();
      searchInput.select();
    } else if (event.key === "?") {
      event.preventDefault();
      toggleHelp();
    } else if (nav.view && nav.view.keys && nav.view.keys[event.key]) {
      // Enter on a link or button keeps its own meaning, except on a list row link.
      const onControl = event.key === "Enter" && event.target.closest && event.target.closest("a, button, summary") && !event.target.closest(".row-link");
      if (onControl) return;
      if (nav.view.keys[event.key]()) event.preventDefault();
    }
  });
}

async function start() {
  wireLanguageSwitch();
  const settings = wireSettings({
    api, post, currentProject: () => state.project,
    onApply(homeLayout) {
      state.homeLayout = homeLayout;
      nav.view?.setHomeLayout?.(homeLayout);
      markTabOverflow();
    },
  });
  wireKeys(settings, wireImageViewer(main));
  // A tab left open goes stale; refresh it on return unless the user has work in progress.
  document.addEventListener("visibilitychange", createRevisitRefresh({ doc: document, scope: main, refresh: refreshPage }));
  try {
    const [body] = await Promise.all([api("/projects"), settings.load()]);
    state.projects = body.data.projects;
    state.features = body.data.features || {};
    const runs = document.getElementById("runsLink");
    if (state.features.runApp) runs.removeAttribute("hidden");
    updateRunsLink();
    const active = state.projects.find((p) => p.active) || state.projects[0];
    state.project = state.project || (active && active.id) || null;
  } catch (error) {
    clear(main).append(errorBox(error, () => window.location.reload()));
    return;
  }
  window.addEventListener("hashchange", () => {
    show();
    settings.projectChanged();
  });
  if (!window.location.hash) window.location.hash = "#/";
  else await show();
}

start();
