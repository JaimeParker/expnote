import { settingsRoute, wireSettings } from "/research/settings.js";
import { wireImageViewer } from "/research/image-viewer.js";
import { LANGUAGES, applyDom, bind, getLang, init, onLangChange, setLang, t, withLangHref } from "/research/i18n-research.js";
// expnote research GUI: shell, hash router and API client. Pages live in pages.js.
import { baseOf, nav, parseHash, redirectHash } from "/research/nav.js";
import { PAGES } from "/research/pages.js";
import { RequestTimeout, fetchJsonCached, invalidateProject as invalidateNavProject, prefetchNavJson } from "/research/request.js";
import { createRevisitRefresh, hasWorkInProgress } from "/research/revisit.js";
import { RUNS_KINDS, readBootstrap, rootIsRuns } from "/research/bootstrap.js";
import { installThemeRuntime, onThemeChange, setEscapeHandler } from "/research/theme-runtime.js";
import { getScrollRestoration, initScrollRestoration, normalizeRouteKey } from "/research/scroll-restore.js";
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
  const { cacheMode, ...fetchOptions } = options;
  let response, body;
  try {
    ({ response, body } = await fetchJsonCached(url, { ...fetchOptions, ...(cacheMode ? { cacheMode } : {}), headers: { Accept: "application/json", ...(fetchOptions.headers || {}) } }));
  } catch (cause) {
    if (cause instanceof RequestTimeout) throw new ApiError({ code: cause.code, message: cause.message, remediation: cause.remediation, details: cause.seconds !== undefined ? { seconds: cause.seconds } : {}, retryable: true }, 0);
    if (cause?.name === "AbortError") throw cause;
    throw new ApiError({ code: "NETWORK", message: "The server did not answer.", remediation: "Is `expnote web` still running?" }, 0);
  }
  if (body === null) throw new ApiError({ code: `HTTP_${response.status}`, message: `The server answered ${response.status} without JSON.` }, response.status);
  if (!body.ok) throw new ApiError(body.error || {}, response.status);
  return body;
}

function apiUrl(path, params = {}) {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== null && value !== undefined && value !== "") query.set(key, String(value));
  }
  return `${API}${path}${query.toString() ? `?${query}` : ""}`;
}

export async function api(path, params = {}, options = {}) {
  return request(apiUrl(path, params), options);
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

// The same, as a PUT (document switches in Settings > Documents).
export async function put(path, body) {
  return request(`${API}${path}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json", "X-Expnote-Token": writeToken() },
    body: JSON.stringify(body),
  });
}

function projectOfPath(path) {
  const match = /^\/projects\/([^/]+)(?:\/|$)/.exec(String(path || ""));
  if (!match) return null;
  try { return decodeURIComponent(match[1]); } catch { return match[1]; }
}

// Drop a project's cached navigation responses (and the project index), fence any
// in-flight response that started before this call, and forget its lane plan order so
// the next navigation refetches both. Other projects are untouched. A cross-tab
// broadcast lets open tabs drop the same entries without repainting their views.
export function invalidateProject(project) {
  invalidateNavProject(project);
  if (project === null || project === undefined) {
    laneEpochs.clear();
    laneLoaded.clear();
    laneLoading.clear();
    return;
  }
  const key = String(project);
  laneEpochs.set(key, (laneEpochs.get(key) || 0) + 1);
  laneLoaded.delete(key);
  laneLoading.delete(key);
}

// Write, then invalidate the owning project's cache scope. `project` defaults to the
// project named by `path`, then to the currently routed project (the route ctx binds
// its own project before calling this). Pages that write through ctx.post directly are
// fenced too: fetchJson bumps the scope generation on every successful write. The
// callback form `mutate(() => post(...))` is accepted for callers that already hold a
// write function.
export async function mutate(path, body, { project } = {}) {
  const result = typeof path === "function" ? await path() : await post(path, body);
  invalidateProject(project || projectOfPath(path) || state.project);
  return result;
}

// Warm the navigation cache for a likely next route without rendering anything.
async function prefetchPath(path, params = {}) {
  return prefetchNavJson(apiUrl(path, params), { headers: { Accept: "application/json" } });
}

export const state = { projects: [], features: {}, project: null };
// What this server can show (Runs views, Research projects) and where the shell was opened.
const boot = readBootstrap();
const runsHome = rootIsRuns(boot);

const main = document.getElementById("main");
const topnav = document.getElementById("topnav");
const switchBox = document.getElementById("projectSwitch");
const searchInput = document.getElementById("searchInput");
let navigation = 0;
let activeAbort = null;
// Set by the popstate listener when a back/forward traversal is about to fire its
// hashchange; consumed by the next show() so history restores may serve the navigation
// cache while forward (link) navigations always fetch the server's current answer.
let historyNav = false;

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

// The Runs <-> Research switch: two same-origin pages of one shell (`/` and `/research/`).
// The hrefs templated into the page are captured once (the static demo rewrites them) and
// the language is re-applied from that base.
const switchBases = new Map();
function updateRunsLink() {
  if (typeof document.getElementById !== "function") return;
  for (const id of ["runsLink", "researchLink"]) {
    const link = document.getElementById(id);
    if (!link) continue;
    if (!switchBases.has(id)) switchBases.set(id, link.getAttribute("href") || (id === "runsLink" ? "/" : "/research/"));
    link.setAttribute("href", withLangHref(switchBases.get(id)));
  }
}

// Show the switch only when both halves exist; mark the half the route is in.
let switchVisible = false;
function markAppSwitch(inRuns) {
  if (typeof document.getElementById !== "function") return;
  const runs = document.getElementById("runsLink");
  const research = document.getElementById("researchLink");
  if (!runs || !research || !switchVisible) return;
  (inRuns ? runs : research).setAttribute("aria-current", "page");
  (inRuns ? research : runs).removeAttribute("aria-current");
}

function showAppSwitch(visible) {
  const box = typeof document.getElementById === "function" ? document.getElementById("appSwitch") : null;
  const runs = typeof document.getElementById === "function" ? document.getElementById("runsLink") : null;
  switchVisible = visible;
  if (box) { if (visible) box.removeAttribute("hidden"); else box.setAttribute("hidden", ""); }
  markAppSwitch(runsHome);
  if (runs && visible && !box) runs.removeAttribute("hidden");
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
  const researchLink = document.getElementById("researchLink");
  if (researchLink) bind(researchLink, "text", (api) => api.t("common.nav.research"));
  updateRunsLink();
  onLangChange(() => {
    applyTitle();
    updateRunsLink();
    // Live-switch the whole page body when nothing is in flight: a silent
    // refresh re-renders every view in the new language while preserving
    // scroll position and the `?sel=` selection. With work in progress
    // (drafts, dialogs, composers, a typed reason) `main` is left alone and
    // bound nodes update in place via bind()/applyDom instead.
    // The Settings page redraws its own text, and a silent refresh leaves it alone.
    if (!hasWorkInProgress(main, document) && nav.refresh) {
      const refreshed = nav.refresh({ silent: true });
      if (refreshed && typeof refreshed.catch === "function") refreshed.catch(() => {});
    }
  });
  applyDom(document);
}

// ---- routing ------------------------------------------------------------------------------

export { parseHash };

// The Runs views load on demand: a Research-only session never fetches them.
const runsPage = async (ctx) => (await import("/research/runs/index.js")).runsPage(ctx);

// Set by start(): the Settings page (one instance for the session).
let settingsPage = null;

// The project Settings shows: `?project=` when it names one, else the one last open.
function settingsContext({ parts, params }) {
  const wanted = params.get("project");
  const project = state.projects.some((p) => p.id === wanted) ? wanted : state.project;
  return { parts, project, projectName: state.projects.find((p) => p.id === project)?.name };
}

function resolveRoute({ parts, params }) {
  if (parts[0] === "settings") {
    const ctx = settingsContext({ parts, params });
    return { kind: "settings", page: settingsPage.view, ctx };
  }
  if (!parts.length) {
    if (runsHome) return { kind: "runs", page: runsPage, ctx: { params, parts: ["collections"] } };
    return { kind: "home", page: PAGES.home, ctx: { params } };
  }
  if (boot.hasWorkspace && RUNS_KINDS.has(parts[0])) return { kind: "runs", page: runsPage, ctx: { params, parts } };
  if (parts[0] !== "p" || !parts[1]) return null;
  const project = parts[1];
  const kind = parts[2];
  const arg = parts.slice(3).join("/");
  const ctx = { project, params, arg };
  if (!kind) return { kind: "project", page: PAGES.overview, ctx };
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
nav.onWriteHash = (nextHash) => {
  try { scrollController.syncRouteKey(nextHash); } catch { /* headless */ }
};

const laneLoaded = new Set();
const laneLoading = new Map();
const laneEpochs = new Map();
const NO_LANE_KINDS = new Set(["home", "methodology", "m", "runs", "settings"]);

// Plan colours follow the plan list order, so fetch lightweight plan IDs once per project.
// The epoch fences a load that was in flight when invalidateProject ran: its (possibly
// pre-mutation) order is neither applied nor remembered.
function ensureLanes(project) {
  if (!project || laneLoaded.has(project)) return Promise.resolve();
  if (laneLoading.has(project)) return laneLoading.get(project);
  const epoch = laneEpochs.get(project) || 0;
  const pending = api(`/projects/${encodeURIComponent(project)}/plans`, {
    include_archived: "true",
    ids_only: "true",
  })
    .then((body) => {
      if ((laneEpochs.get(project) || 0) !== epoch) return;
      setLaneOrder(body.data.plans.map((p) => p.id));
      laneLoaded.add(project);
    })
    .catch(() => {
      /* colours fall back to a hash of the plan id */
    })
    .finally(() => {
      if (laneLoading.get(project) === pending) laneLoading.delete(project);
    });
  laneLoading.set(project, pending);
  return pending;
}

// A view that holds an unsaved draft says so through `isDirty()`; one showing an edit form
// says so through `isEditing()` (a background refresh must not replace it).
const viewOf = (view) => view?.page || view;
const viewDirty = (view) => Boolean(viewOf(view)?.isDirty?.() || view?.isDirty?.());
const viewEditing = (view) => Boolean(viewOf(view)?.isEditing?.() || view?.isEditing?.());
let shownHash = null;

async function show({ silent = false } = {}) {
  if (silent && viewEditing(nav.view)) return;
  const fromHistory = historyNav;
  historyNav = false;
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
  if (parsed.parts[0] === "settings") {
    const route = settingsRoute(parsed.parts);
    if (!route.canonical && window.history?.replaceState) {
      const query = parsed.params.toString();
      hash = `#/settings/${route.group}/${route.section}${query ? `?${query}` : ""}`;
      window.history.replaceState(null, "", hash);
      parsed.parts = ["settings", route.group, route.section];
    }
    // Another section of the page already shown: it moves in place, keeping drafts.
    if (nav.view?.settings) {
      if (silent) return;
      const ctx = settingsContext(parsed);
      if (!nav.view.navigate(ctx)) {
        if (shownHash !== null) window.history?.replaceState?.(null, "", shownHash);
        return;
      }
      ++navigation;
      state.project = ctx.project || state.project;
      updateChrome(parsed);
      nav.baseKey = baseOf(hash);
      shownHash = hash;
      try { getScrollRestoration().syncRouteKey(hash); } catch { /* headless */ }
      window.scrollTo(0, 0);
      return;
    }
  }
  // Only `?sel=` changed on a master-detail page: move the selection, keep the page.
  if (nav.view && nav.view.select && baseOf(hash) === nav.baseKey) {
    // Address-bar-only selection: window.location.hash already carries the
    // new key, so flush the outgoing selection under its key, then switch.
    try { getScrollRestoration().syncRouteKey(window.location.hash); } catch { /* headless */ }
    nav.view.select(parsed.params.get("sel") || null);
    return;
  }
  // Leaving a page with an unsaved draft asks first; declining puts the old hash back.
  // A view with its own `canLeave` (Settings) asks, or refuses while saving, itself.
  if (!silent && nav.view && (nav.view.canLeave
    ? !nav.view.canLeave()
    : viewDirty(nav.view) && !window.confirm(t("common.dirty.leave")))) {
    if (shownHash !== null && window.history && window.history.replaceState) window.history.replaceState(null, "", shownHash);
    return;
  }
  const token = ++navigation;
  // Reload/history scroll restoration: arm only for a true reload on the
  // boot route (or a back/forward traversal) with a live snapshot. The
  // armed snapshot wins for scroll positioning over ?anchor=/?section=
  // deep-link jumps, while param-driven page state still renders. A
  // fresh navigate never arms, so explicit deep links work as before.
  const scrollController = getScrollRestoration();
  const routeKey = normalizeRouteKey(hash);
  // Preserve the outgoing route's last frame under its existing key
  // before resolveForShow switches keys and beginNavigation suppresses.
  // Never flush before a real view has mounted (boot `<main><noscript>`).
  if (!silent && nav.view) { try { scrollController.flushOutgoingRoute(); } catch { /* headless */ } }
  const armed = silent ? null : scrollController.resolveForShow(routeKey, { fromHistory, silent });
  scrollController.setCurrentRoute(routeKey);
  scrollController.beginNavigation(); // also resets contentVersion: no cross-route leak
  if (!silent) {
    activeAbort?.abort();
    nav.view?.dispose?.();
    nav.view = null;
  }
  const controller = typeof AbortController === "function" ? new AbortController() : null;
  if (!silent) activeAbort = controller;
  const pageApi = controller
    ? (path, params = {}, options = {}) => api(path, params, { signal: controller.signal, ...(silent ? { cacheMode: "bypass" } : fromHistory ? {} : { cacheMode: "miss" }), ...options })
    : api;
  const match = resolveRoute(parsed);
  markAppSwitch(match?.kind === "runs");
  state.project = match && match.ctx.project ? match.ctx.project : state.project;
  updateChrome(parsed);
  if (!match) {
    clear(main).append(errorBox({ code: "NOT_FOUND", message: "There is no such page.", remediation: "Use the navigation above." }));
    setTitle("notFound");
    scrollController.endNavigation();
    return;
  }
  // A refresh after a write keeps what is on screen until the fresh page is ready.
  const scrolledTo = silent ? window.scrollY || 0 : 0;
  if (!silent) clear(main).append(skeleton(6));
  main.setAttribute("aria-busy", "true");
  try {
    // Lane colours are started now and awaited by lane-aware pages alongside their own
    // data (see ctx.lanesReady), never before it: the two fetches run in parallel and
    // the page still paints with the fetched plan order.
    const lanesReady = match.ctx.project && !NO_LANE_KINDS.has(match.kind) ? ensureLanes(match.ctx.project) : null;
    const view = await match.page({
      ...match.ctx,
      state,
      signal: controller ? controller.signal : undefined,
      api: pageApi,
      post,
      invalidateProject: (project = match.ctx.project) => invalidateProject(project),
      mutate: (path, body, options = {}) => mutate(path, body, { project: match.ctx.project, ...options }),
      prefetch: (path, params = {}) => prefetchPath(path, params),
      ...(lanesReady ? { lanesReady } : {}),
      ...(armed ? { scrollRestore: {
        snapshot: armed.snapshot, mode: armed.mode, routeKey: armed.routeKey, token: armed.token,
        // Re-run the adaptive restore (token + user-cancellation aware)
        // after the page mounts its annotator panel; doc-page consumes
        // this handle after the first mount so reloads never re-apply it.
        reapply: () => scrollController.reapply(),
        restoreSecondary: (root) => scrollController.restoreActiveSecondary(root, { token: armed.token }),
      } } : {}),
    });
    if (token !== navigation) {
      // Discarded view (a newer navigation won): destroy its page so an
      // abandoned render stops retrying/scrolling instead of lingering.
      view?.dispose?.();
      view?.page?.destroy?.();
      return;
    }
    clear(main).append(view.node);
    // A view may hold listeners on the window; the one it replaces lets go of them.
    if (nav.view && nav.view !== view) nav.view.dispose?.();
    nav.view = view;
    nav.baseKey = baseOf(hash);
    shownHash = hash || "#/";
    setTitle("page", view.titleFn || view.title);
    const restoreVersion = view.page?.scrollRestoreVersionOf?.(view.page.env) ?? view.page?._scrollRestoreVersion ?? view.contentVersion ?? null;
    // Every mounted route reports its content identity (or clears it):
    // armed or not, so T3/T5 guards work and nothing leaks across routes.
    try { scrollController.setContentVersion(restoreVersion ?? null); } catch { /* headless */ }
    if (silent) window.scrollTo(0, scrolledTo);
    else if (armed) {
      // Armed reload/history restore owns the scroll position (the page
      // may already have applied its anchor during render; the adaptive
      // pass + settle window below is authoritative once mounted).
      scrollController.applyRestore({ root: main, snapshot: armed.snapshot, contentVersion: restoreVersion });
    }
    else if (!view.keepScroll) window.scrollTo(0, 0);
    const anchor = parsed.params.get("anchor");
    if (anchor && !armed) {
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
    // Re-enable capture for the mounted route once show() settles (also
    // on the error/discarded paths, where the count must not leak).
    try { getScrollRestoration().endNavigation(); } catch { /* headless */ }
  }
}

// ---- chrome: project switcher, section links, search ----------------------------------------

function renderSwitcher() {
  if (!boot.hasResearch) { clear(switchBox); return; }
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
    {
      "aria-label": t("common.project.label"),
      // On Settings the switcher changes which project the page shows.
      onchange: (e) => (window.location.hash = window.location.hash.startsWith("#/settings")
        ? settingsPage.hrefFor(e.target.value) : route.project(e.target.value)),
    },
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
  // Overview is the bare project route only; the plans dashboard is its own section, and a
  // single plan (`plan/<id>`) belongs to Plans.
  ["common.nav.overview", (p) => route.project(p), []],
  ["common.nav.plans", (p) => route.plans(p), ["plans", "plan"]],
  ["common.nav.methodology", (p) => route.methodology(p), ["methodology", "m"]],
  ["common.nav.decisions", (p) => route.decisions(p), ["decisions", "engineering-decisions", "decision"]],
  ["common.nav.evidence", (p) => route.evList(p), ["ev"]],
  ["common.nav.todos", (p) => route.todos(p), ["todos", "todo"]],
  ["common.nav.search", (p) => route.search(p), ["search"]],
  ["common.nav.health", (p) => route.health(p), ["health"]],
];

function updateChrome({ parts }) {
  const project = parts[0] === "p" ? parts[1] : null;
  const settingsButton = document.getElementById("settingsButton");
  if (parts[0] === "settings") settingsButton?.setAttribute("aria-current", "page");
  else settingsButton?.removeAttribute("aria-current");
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
    const active = kinds.length ? kinds.includes(current) : current === "";
    const anchor = h("a", { href: href(project), "aria-current": active ? "page" : null }, t(labelKey));
    bind(anchor, "text", (api) => api.t(labelKey));
    if (active) activeLink = anchor;
    topnav.append(anchor);
  }
  // On a narrow screen the tabs scroll: keep the current one in view and fade the cut edge.
  if (typeof requestAnimationFrame === "function") {
    requestAnimationFrame(() => {
      // Scroll only as far as needed to show the current tab (offsetLeft counts from the page,
      // not from the nav, so measure against the nav's own box).
      if (activeLink && activeLink.getBoundingClientRect && topnav.getBoundingClientRect) {
        const nav = topnav.getBoundingClientRect(), tab = activeLink.getBoundingClientRect();
        if (tab.left < nav.left || tab.right > nav.right) topnav.scrollLeft += tab.left - nav.left - 16;
      }
      markTabOverflow();
    });
  }
}

function markTabOverflow() {
  const more = topnav.scrollWidth - topnav.clientWidth - topnav.scrollLeft > 4;
  if (more) topnav.setAttribute("data-more", "");
  else topnav.removeAttribute("data-more");
  // Tabs hidden on the left too (scrolled, or the current tab kept in view): fade that edge as well.
  if (topnav.scrollLeft > 4) topnav.setAttribute("data-less", "");
  else topnav.removeAttribute("data-less");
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

function wireKeys(closeImage) {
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
      // The field is squeezed out of a crowded top bar: take the Search page instead.
      const project = state.project || (state.projects[0] && state.projects[0].id);
      if (searchInput.getClientRects().length === 0 && project) {
        window.location.hash = route.search(project, { q: "" });
        return;
      }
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
  try { initScrollRestoration(); } catch { /* headless/shim: restoration is best-effort */ }
  wireLanguageSwitch();
  const settings = wireSettings({
    api, post, put,
    onApply(homeLayout) {
      state.homeLayout = homeLayout;
      nav.view?.setHomeLayout?.(homeLayout);
      markTabOverflow();
    },
  });
  settingsPage = settings;
  installThemeRuntime();
  setEscapeHandler(() => settings.openTheme());
  onThemeChange((palette) => { try { viewOf(nav.view)?.onThemeChange?.(palette); } catch { /* a page that cannot restyle keeps its look */ } });
  // Closing the tab with an unsaved draft asks, like leaving the page does.
  window.addEventListener("beforeunload", (event) => {
    if (!viewDirty(nav.view)) return;
    event.preventDefault();
    event.returnValue = "";
  });
  wireKeys(wireImageViewer(main));
  // A tab left open goes stale; refresh it on return unless the user has work in progress.
  // The revisit first drops the routed project's cached responses, so external edits made
  // while the tab was hidden are never served stale (the silent refresh also bypasses).
  document.addEventListener("visibilitychange", createRevisitRefresh({
    doc: document, scope: main, refresh: refreshPage,
    invalidate: () => { if (state.project) invalidateProject(state.project); },
  }));
  try {
    // The route no longer waits for the layout document: appearance.load() applies the
    // saved theme/fonts/home-layout through onApply when it lands (the overview's
    // setHomeLayout reparents its panels in place, preserving drafts), and the Settings
    // page waits for it (its button stays disabled until then), so no draft can start
    // from the defaults.
    settings.load().catch(() => {});
    if (boot.hasResearch) {
      const body = await api("/projects");
      state.projects = body.data.projects;
      state.features = body.data.features || {};
      const active = state.projects.find((p) => p.active) || state.projects[0];
      state.project = state.project || (active && active.id) || null;
    }
    // A server that declares what it has decides; otherwise (demo, tests) the projects
    // payload does, as it always did.
    showAppSwitch(boot.declared ? boot.hasWorkspace && boot.hasResearch : Boolean(state.features.runApp));
    updateRunsLink();
    if (!boot.hasResearch || (boot.declared && !state.projects.length)) document.getElementById("searchForm")?.setAttribute("hidden", "");
  } catch (error) {
    clear(main).append(errorBox(error, () => window.location.reload()));
    return;
  }
  window.addEventListener("popstate", () => { historyNav = true; });
  window.addEventListener("hashchange", () => {
    show();
  });
  if (!window.location.hash) window.location.hash = "#/";
  else await show();
}

start();
