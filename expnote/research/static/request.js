// One request with a time limit. The page gives up on a server that does not answer, and says
// so, instead of leaving a pressed button waiting for ever.
//
// `fetchJsonCached` adds the navigation cache used by the SPA shell: a bounded store of raw
// JSON bodies for eligible GETs, in-flight coalescing, stale-while-revalidate within a short
// freshness window, and generation fencing so a response that started before a mutation (or
// before a newer request for the same URL) can never overwrite fresher cached data. Cache
// hits return a fresh parse of the stored text, so a mounted view's objects are never mutated
// by a later revalidation: revalidation/prefetch only warm the store, they never repaint.

import { getLang, t } from "/research/i18n-research.js";
import { store } from "/research/ui.js";

export const REQUEST_TIMEOUT_MS = 30000;

export class RequestTimeout extends Error {
  constructor(ms) {
    const seconds = Math.round(ms / 1000);
    super(t("error.TIMEOUT", { seconds }, { lang: getLang() }));
    this.name = 'RequestTimeout';
    this.code = 'TIMEOUT';
    this.status = 0;
    this.seconds = seconds;
    this.remediation = t("error.TIMEOUT.remediation", { seconds }, { lang: getLang() });
  }
}

function abortError() {
  const error = new Error("The operation was aborted");
  error.name = "AbortError";
  return error;
}

// `{response, body}`: the response and its JSON body (null when the body is not JSON). The limit
// covers waiting for the answer and reading it. A caller's own `signal` still aborts the request
// (an AbortError, not a timeout).
export async function fetchJson(url, options = {}, ms = REQUEST_TIMEOUT_MS) {
  const controller = new AbortController();
  const outer = options.signal;
  const abortWithOuter = () => controller.abort();
  let timedOut = false;
  const timer = setTimeout(() => { timedOut = true; controller.abort(); }, ms);
  if (outer) {
    if (outer.aborted) controller.abort();
    else outer.addEventListener('abort', abortWithOuter, {once: true});
  }
  try {
    const response = await globalThis.fetch(url, {...options, signal: controller.signal});
    let body = null;
    try {
      body = await response.json();
    } catch (cause) {
      if (timedOut || cause?.name === 'AbortError') throw cause;
    }
    noteMutation(url, options, response);
    return {response, body};
  } catch (cause) {
    if (timedOut) throw new RequestTimeout(ms);
    throw cause;
  } finally {
    clearTimeout(timer);
    outer?.removeEventListener?.('abort', abortWithOuter);
  }
}

// ---- navigation cache -----------------------------------------------------------------------------

export const NAV_CACHE_MAX_ENTRIES = 64;
export const NAV_CACHE_MAX_BYTES = 8 * 1024 * 1024;
// A hit younger than this is served without a network round trip; until NAV_CACHE_STALE_MS it
// is served immediately while one background revalidation refreshes the store. Past that the
// entry is treated as a miss, which bounds how long an external edit (CLI, another tool) can
// stay invisible to navigation: at most the stale window, and not at all after a tab revisit
// or a mutation, both of which bypass/invalidate.
export const NAV_CACHE_FRESH_MS = 15000;
export const NAV_CACHE_STALE_MS = 60000;

const entries = new Map(); // key -> {bodyText, scope, gen, freshUntil, staleUntil, size}
const inflight = new Map(); // key -> record
const scopeGen = new Map(); // scope -> generation counter
let cacheBytes = 0;

function genOf(scope) {
  return scopeGen.get(scope) || 0;
}

function bumpGen(scope) {
  scopeGen.set(scope, genOf(scope) + 1);
}

// URL parsing only. The base is never fetched.
const PARSE_BASE = new URL("https:expnote.invalid");

function safeUrl(url) {
  try {
    return new URL(String(url || ""), PARSE_BASE);
  } catch {
    return PARSE_BASE;
  }
}

function parsePath(url) {
  return safeUrl(url).pathname;
}

// The cache scope of a URL: one project, the project index, or a global bucket.
export function navCacheScope(url) {
  const path = parsePath(url);
  if (path === "/api/research/projects") return { scope: "index", project: null };
  const match = /^\/api\/research\/projects\/([^/]+)(?:\/|$)/.exec(path);
  if (match) {
    let project = match[1];
    try { project = decodeURIComponent(project); } catch { /* keep the raw segment */ }
    return { scope: `project:${project}`, project };
  }
  return { scope: "global", project: null };
}

// Narrow eligibility: read-only navigation endpoints only. Diagnostics, search, the layout
// document, storage status and source views are deliberately excluded so they stay as fresh
// as they were before the cache existed.
export function isNavCacheable(url, method) {
  if (String(method || "GET").toUpperCase() !== "GET") return false;
  const parsed = safeUrl(url);
  if (parsed.searchParams.has("refresh")) return false;
  const parts = parsed.pathname.split("/").filter(Boolean); // api, research, projects, ...
  if (parts[0] !== "api" || parts[1] !== "research" || parts[2] !== "projects") return false;
  if (parts.length === 3) return true; // the project index
  if (!parts[3]) return false;
  const rest = parts.slice(4);
  const head = rest[0];
  if (head === "home" || head === "todos") return rest.length === 1;
  if (head === "decisions" || head === "ev") return rest.length === 1 || rest.length === 2;
  if (head === "plans") return rest.length === 1 || rest.length === 2 || (rest.length === 3 && rest[2] === "bundle");
  if (head === "note" || head === "revision" || head === "record") return rest.length === 2;
  if (head === "discussions") {
    if (rest.length === 1) return true;
    // topics/<id> and docs/<id> only; the in-topic find search stays uncached.
    return rest.length === 3 && (rest[1] === "topics" || rest[1] === "docs");
  }
  if (head === "methodology") {
    if (rest.length === 1) return true;
    if (rest.length === 2 && (rest[1] === "map" || rest[1] === "blueprint")) return true;
    if (rest.length === 3 && rest[1] === "blueprint" && rest[2] === "diff") return true;
    if (rest.length === 4 && rest[1] === "blueprint" && rest[2] === "versions" && /^\d+$/.test(rest[3])) return true;
    return rest.length === 3 && (rest[1] === "records" || rest[1] === "trace");
  }
  return false;
}

// ---- cross-tab invalidation ---------------------------------------------------------------------

const NAV_CACHE_CHANNEL = "expnote-nav-cache-v1";
// The storage-event fallback: a message, not a saved value, so an older key has nothing to keep.
const NAV_CACHE_STORE_KEY = "navCache.invalidate";
const tabId = (() => {
  try {
    return globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random()}`;
  } catch {
    return `${Date.now()}-${Math.random()}`;
  }
})();
let channel = null;
let channelReady = false;

function onStorage(event) {
  if (!event || event.key !== store.keyOf(NAV_CACHE_STORE_KEY) || !event.newValue) return;
  try {
    onNavCacheMessage(JSON.parse(event.newValue));
  } catch { /* a malformed message is ignored */ }
}

function ensureCrossTab() {
  if (channelReady) return;
  channelReady = true;
  try {
    if (typeof BroadcastChannel === "function") {
      channel = new BroadcastChannel(NAV_CACHE_CHANNEL);
      if (typeof channel.addEventListener === "function") {
        channel.addEventListener("message", (event) => onNavCacheMessage(event.data));
      } else {
        channel.onmessage = (event) => onNavCacheMessage(event.data);
      }
      try { channel.unref?.(); } catch { /* browsers have no unref */ }
    }
  } catch {
    channel = null;
  }
  try {
    const view = globalThis.window;
    if (view && typeof view.addEventListener === "function") view.addEventListener("storage", onStorage);
  } catch { /* storage events are a fallback, never required */ }
}

function broadcastMessage(message) {
  ensureCrossTab();
  const payload = { ...message, source: tabId, at: Date.now() };
  try { channel?.postMessage(payload); } catch { /* the storage fallback below may still land */ }
  store.set(NAV_CACHE_STORE_KEY, payload);
}

// Receiver for cross-tab messages (also the unit-test entry point). Returns whether the
// message was applied. Messages from this tab are ignored; applying one only drops cached
// entries and fences in-flight stores — it never repaints the mounted view.
export function onNavCacheMessage(message) {
  if (!message || typeof message !== "object" || message.source === tabId) return false;
  if (message.type === "invalidate" && message.project) {
    invalidateProject(message.project, { broadcast: false });
    return true;
  }
  if (message.type === "invalidate-index") {
    bumpGen("index");
    bumpGen("global");
    removeScopeEntries("index");
    removeScopeEntries("global");
    return true;
  }
  if (message.type === "invalidate-all") {
    clearNavCache({ broadcast: false });
    return true;
  }
  return false;
}

// ---- invalidation -------------------------------------------------------------------------------

function removeEntry(key) {
  const entry = entries.get(key);
  if (!entry) return;
  entries.delete(key);
  cacheBytes -= entry.size;
}

function removeScopeEntries(scope) {
  for (const [key, entry] of [...entries]) {
    if (entry.scope === scope) removeEntry(key);
  }
}

// Drop every cached entry for one project (and the project index, whose contents a project
// change can alter), and bump the scoped generations so any still-in-flight response that
// started before this call is fenced out of the store when it lands. Other projects keep
// their entries and generations. With no project, drops the whole cache.
export function invalidateProject(project, { broadcast = true } = {}) {
  if (project === null || project === undefined) {
    clearNavCache({ broadcast });
    return;
  }
  const scope = `project:${String(project)}`;
  bumpGen(scope);
  bumpGen("index");
  removeScopeEntries(scope);
  removeScopeEntries("index");
  if (broadcast) broadcastMessage({ type: "invalidate", project: String(project) });
}

export function clearNavCache({ broadcast = false } = {}) {
  const scopes = new Set([...scopeGen.keys(), "index", "global"]);
  for (const entry of entries.values()) scopes.add(entry.scope);
  for (const record of inflight.values()) scopes.add(record.scope);
  for (const scope of scopes) bumpGen(scope);
  entries.clear();
  cacheBytes = 0;
  if (broadcast) broadcastMessage({ type: "invalidate-all" });
}

export function navCacheStats() {
  return { entries: entries.size, bytes: cacheBytes, inflight: inflight.size };
}

// A successful write through fetchJson fences every scope it touches. Dry-run writes
// change nothing on the server, so they are skipped (the confirm flow posts a dry run
// before the real write; fencing then would only throw away reusable entries).
function noteMutation(url, options, response) {
  try {
    if (!response?.ok) return;
    const method = String(options?.method || "GET").toUpperCase();
    if (method === "GET" || method === "HEAD") return;
    if (!parsePath(url).startsWith("/api/research/")) return;
    try {
      const sent = JSON.parse(options?.body || "");
      if (sent?.dryRun === true) return;
    } catch { /* a non-JSON body cannot be a dry run */ }
    const { project } = navCacheScope(url);
    if (project) invalidateProject(project);
    else {
      onNavCacheMessage({ type: "invalidate-index", source: "local-write" });
      broadcastMessage({ type: "invalidate-index" });
    }
  } catch { /* invalidation must never fail the write that triggered it */ }
}

// ---- cached fetch ---------------------------------------------------------------------------------

function cachedResponse() {
  return { ok: true, status: 200 };
}

function touch(key, entry) {
  entries.delete(key);
  entries.set(key, entry);
}

function evictOverflow() {
  while (entries.size > NAV_CACHE_MAX_ENTRIES || cacheBytes > NAV_CACHE_MAX_BYTES) {
    const oldest = entries.keys().next().value;
    if (oldest === undefined) break;
    removeEntry(oldest);
  }
}

// Store a landed response only if it is still the newest fetch for its key and no mutation
// has bumped its scope generation since it started. A superseded or pre-mutation response
// is still delivered to its own awaiters (the caller's navigation token fences any repaint),
// but it never enters the store.
function maybeStore(record, response, body) {
  if (currentRecord(record.key) !== record) return;
  if (!response?.ok || !body || body.ok !== true) return;
  const text = record.bodyText;
  if (typeof text !== "string" || text.length > NAV_CACHE_MAX_BYTES) return;
  removeEntry(record.key);
  const now = record.now();
  entries.set(record.key, {
    bodyText: text,
    scope: record.scope,
    gen: record.gen,
    freshUntil: now + NAV_CACHE_FRESH_MS,
    staleUntil: now + NAV_CACHE_STALE_MS,
    size: text.length,
  });
  cacheBytes += text.length;
  evictOverflow();
}

function startRecord(key, url, fetchOptions, { background = false, now, fetcher }) {
  const { scope } = navCacheScope(url);
  const record = {
    key,
    scope,
    gen: genOf(scope),
    controller: new AbortController(),
    awaiters: 0,
    background,
    settled: false,
    now,
    bodyText: null,
    promise: null,
  };
  record.promise = (async () => {
    const { response, body } = await fetcher(url, { ...fetchOptions, signal: record.controller.signal });
    if (body !== null && body !== undefined) {
      try { record.bodyText = JSON.stringify(body); } catch { record.bodyText = null; }
    }
    maybeStore(record, response, body);
    return { response, body };
  })();
  record.promise.catch(() => {});
  const settle = () => {
    record.settled = true;
    if (inflight.get(key) === record) inflight.delete(key);
  };
  record.promise.then(settle, settle);
  inflight.set(key, record);
  return record;
}

function cloneBody(record, body) {
  if (record.bodyText === null || record.bodyText === undefined) return body;
  try { return JSON.parse(record.bodyText); } catch { return body; }
}

// Attach one caller to a shared fetch. Aborting the caller rejects only that caller; the
// shared fetch is aborted only when its last awaiter leaves and it is not a background
// revalidation. Every awaiter receives its own parse of the raw body.
function awaitRecord(record, signal) {
  if (signal?.aborted) return Promise.reject(abortError());
  return new Promise((resolve, reject) => {
    let done = false;
    const cleanup = () => {
      try { signal?.removeEventListener?.("abort", onAbort); } catch { /* noop */ }
    };
    const onAbort = () => {
      if (done) return;
      done = true;
      cleanup();
      record.awaiters -= 1;
      if (record.awaiters <= 0 && !record.background && !record.settled) record.controller.abort();
      reject(abortError());
    };
    record.awaiters += 1;
    try { signal?.addEventListener?.("abort", onAbort, { once: true }); } catch { /* a signal without listeners cannot abort */ }
    record.promise.then(
      ({ response, body }) => {
        if (done) return;
        done = true;
        cleanup();
        record.awaiters -= 1;
        resolve({ response, body: cloneBody(record, body), cached: false });
      },
      (error) => {
        if (done) return;
        done = true;
        cleanup();
        record.awaiters -= 1;
        reject(error);
      },
    );
  });
}

function currentRecord(key) {
  const record = inflight.get(key);
  if (record && record.gen === genOf(record.scope) && !record.controller.signal.aborted) {
    return record;
  }
  return null;
}

function kickRevalidation(key, url, fetchOptions, now, fetcher) {
  if (currentRecord(key)) return;
  const { signal, ...rest } = fetchOptions;
  startRecord(key, url, rest, { background: true, now, fetcher });
}

// Cached counterpart of fetchJson. `options.cacheMode` is "off" (never cache), "bypass"
// (always start a new fetch, superseding any in-flight one; used by silent refreshes so a
// write or a tab revisit always sees fresh data), "miss" (skip the stored entry but join
// an in-flight fetch for the same URL; used by forward navigations, which must see the
// server's current answer while still coalescing duplicates and refreshing the store),
// or unset (serve fresh hits, serve stale hits while revalidating in the background,
// await a fetch past the stale window; used by history back/forward restores). Only
// eligible GETs (see isNavCacheable) with ok JSON envelopes are stored.
export async function fetchJsonCached(url, options = {}, { now = Date.now, fetcher = fetchJson } = {}) {
  const { cacheMode, ...fetchOptions } = options || {};
  const method = String(fetchOptions.method || "GET").toUpperCase();
  if (cacheMode === "off" || !isNavCacheable(url, method)) return fetcher(url, fetchOptions);
  if (fetchOptions.signal?.aborted) throw abortError();
  ensureCrossTab();
  const key = `${method} ${String(url)}`;
  const { scope } = navCacheScope(url);
  if (cacheMode !== "bypass" && cacheMode !== "miss") {
    const entry = entries.get(key);
    const at = now();
    if (entry && entry.scope === scope && entry.gen === genOf(scope)) {
      if (at < entry.freshUntil) {
        touch(key, entry);
        return { response: cachedResponse(), body: JSON.parse(entry.bodyText), cached: true };
      }
      if (at < entry.staleUntil) {
        touch(key, entry);
        kickRevalidation(key, url, fetchOptions, now, fetcher);
        return { response: cachedResponse(), body: JSON.parse(entry.bodyText), cached: true, stale: true };
      }
    }
    if (entry) removeEntry(key);
  }
  if (cacheMode !== "bypass") {
    const existing = currentRecord(key);
    if (existing) return awaitRecord(existing, fetchOptions.signal);
  }
  const record = startRecord(key, url, fetchOptions, { background: false, now, fetcher });
  return awaitRecord(record, fetchOptions.signal);
}

// Warm the store for a URL a navigation is likely to need next. Resolves true when a body
// is available (from cache or a completed fetch), false on any failure. Never throws and
// never touches the mounted view: like revalidation, it only writes the store, subject to
// the same request and generation fencing as a real navigation fetch.
export async function prefetchNavJson(url, options = {}, deps = {}) {
  try {
    await fetchJsonCached(url, { ...options, signal: undefined }, deps);
    return true;
  } catch {
    return false;
  }
}
