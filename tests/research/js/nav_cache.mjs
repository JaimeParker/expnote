// Navigation cache checks (static/request.js): bounded raw-JSON store, in-flight
// coalescing with abort safety, stale-while-revalidate, scoped mutation generation,
// cross-tab invalidation, and fencing of superseded / pre-mutation responses.
// Runs directly under Node: `node --import ./register.mjs nav_cache.mjs`
// (RESEARCH_STATIC must point at expnote/research/static, as in test_gui_js.py.)
import assert from "node:assert/strict";

const {
  fetchJsonCached,
  prefetchNavJson,
  invalidateProject,
  clearNavCache,
  onNavCacheMessage,
  navCacheStats,
  isNavCacheable,
  NAV_CACHE_MAX_ENTRIES,
  NAV_CACHE_FRESH_MS,
  NAV_CACHE_STALE_MS,
} = await import("/research/request.js");
const { createRevisitRefresh } = await import("/research/revisit.js");

// --- fake fetch layer ---------------------------------------------------------
const calls = [];
function abortError() {
  const error = new Error("The operation was aborted");
  error.name = "AbortError";
  return error;
}
globalThis.fetch = (url, options = {}) =>
  new Promise((resolve, reject) => {
    const call = {
      url: String(url),
      options,
      settled: false,
      respond(body, { ok = true, status = 200 } = {}) {
        if (call.settled) return;
        call.settled = true;
        resolve({ ok, status, json: async () => body });
      },
      fail(error) {
        if (call.settled) return;
        call.settled = true;
        reject(error);
      },
    };
    const signal = options.signal;
    if (signal) {
      if (signal.aborted) call.fail(abortError());
      else signal.addEventListener("abort", () => call.fail(abortError()), { once: true });
    }
    calls.push(call);
  });

const clock = { t: 1_000_000 };
const now = () => clock.t;
const tick = () => new Promise((resolve) => setTimeout(resolve, 0));
const cached = (url, options = {}) => fetchJsonCached(url, options, { now });
const lastCall = () => calls.at(-1);
const getCalls = (url) => calls.filter((c) => c.url === url && String(c.options.method || "GET").toUpperCase() === "GET").length;
function reset() {
  clearNavCache();
  calls.length = 0;
  clock.t = 1_000_000;
}
async function fetchOk(url, body, options = {}) {
  const pending = cached(url, options);
  lastCall().respond(body);
  return pending;
}
const DECISIONS = "/api/research/projects/mockid/decisions";
const TODOS = "/api/research/projects/mockid/todos";

// --- narrow eligibility ---------------------------------------------------------
assert.equal(isNavCacheable(DECISIONS), true);
assert.equal(isNavCacheable("/api/research/projects/mockid/plans/PLAN-1/bundle"), true);
assert.equal(isNavCacheable("/api/research/projects/mockid/methodology/map"), true);
assert.equal(isNavCacheable("/api/research/projects/mockid/methodology/blueprint"), true);
assert.equal(isNavCacheable("/api/research/projects/mockid/methodology/blueprint/versions/2"), true);
assert.equal(isNavCacheable("/api/research/projects/mockid/methodology/blueprint/diff"), true);
assert.equal(isNavCacheable("/api/research/projects/mockid/methodology/blueprint/versions/x"), false);
assert.equal(isNavCacheable("/api/research/projects/mockid/methodology/blueprint/approve", "POST"), false);
assert.equal(isNavCacheable("/api/research/projects/mockid/discussions/topics/T1"), true);
assert.equal(isNavCacheable("/api/research/projects/mockid/discussions/topics/T1/find"), false, "in-topic search is not a navigation read");
assert.equal(isNavCacheable("/api/research/projects/mockid/search"), false);
assert.equal(isNavCacheable("/api/research/projects/mockid/check"), false);
assert.equal(isNavCacheable("/api/research/projects/mockid/doctor"), false);
assert.equal(isNavCacheable("/api/research/projects/mockid/storage"), false);
assert.equal(isNavCacheable("/api/research/layout"), false);
assert.equal(isNavCacheable(DECISIONS, "POST"), false, "writes are never cached");

// --- basic hit, clone isolation, back/forward, SWR revalidation ------------------
{
  reset();
  const first = await fetchOk(DECISIONS, { ok: true, data: { v: 1 } });
  assert.equal(first.body.data.v, 1);
  first.body.data.v = "mutated by the view";
  const second = await cached(DECISIONS);
  assert.equal(getCalls(DECISIONS), 1, "second navigation is a cache hit");
  assert.equal(second.cached, true);
  assert.equal(second.body.data.v, 1, "hits are fresh parses, isolated from view mutation");

  await fetchOk(TODOS, { ok: true, data: { v: "todos" } });
  const back = await cached(DECISIONS);
  assert.equal(back.body.data.v, 1, "back/forward returns to the cached page");
  assert.equal(getCalls(DECISIONS), 1);

  // Past the fresh window but inside the stale window: serve stale at once and
  // revalidate in the background. The mounted (stale) body object must not change.
  clock.t += NAV_CACHE_FRESH_MS + 1;
  const stale = await cached(DECISIONS);
  assert.equal(stale.stale, true);
  assert.equal(stale.body.data.v, 1);
  assert.equal(getCalls(DECISIONS), 2, "one background revalidation started");
  lastCall().respond({ ok: true, data: { v: 2 } });
  await tick();
  await tick();
  assert.equal(stale.body.data.v, 1, "revalidation never repaints/mutates the mounted body");
  const refreshed = await cached(DECISIONS);
  assert.equal(refreshed.body.data.v, 2, "next navigation sees the revalidated body");
  assert.equal(getCalls(DECISIONS), 2);

  // Past the stale window the entry is a miss again (bounded freshness).
  clock.t += NAV_CACHE_STALE_MS + 1;
  const expiredPending = cached(DECISIONS);
  assert.equal(getCalls(DECISIONS), 3, "expired entries are refetched, not served");
  lastCall().respond({ ok: true, data: { v: 3 } });
  assert.equal((await expiredPending).body.data.v, 3);
}

// --- in-flight coalescing + abort safety -----------------------------------------
{
  reset();
  const url = "/api/research/projects/mockid/plans";
  const c1 = new AbortController();
  const c2 = new AbortController();
  const p1 = cached(url, { signal: c1.signal });
  const p2 = cached(url, { signal: c2.signal });
  assert.equal(calls.length, 1, "rapid duplicate navigation coalesces to one fetch");
  c1.abort();
  await assert.rejects(p1, (e) => e.name === "AbortError");
  assert.equal(lastCall().settled, false, "aborting one awaiter does not abort the shared fetch");
  lastCall().respond({ ok: true, data: { v: 1 } });
  assert.equal((await p2).body.data.v, 1);
  const hit = await cached(url);
  assert.equal(hit.cached, true);
  assert.equal(calls.length, 1);
}
{
  reset();
  const url = "/api/research/projects/mockid/ev";
  const controller = new AbortController();
  const pending = cached(url, { signal: controller.signal });
  const call = lastCall();
  controller.abort();
  const retry = cached(url);
  await assert.rejects(pending, (e) => e.name === "AbortError");
  assert.equal(call.settled, true, "sole awaiter aborting cancels the underlying fetch");
  assert.equal(getCalls(url), 2, "an immediate retry does not join the aborted fetch");
  lastCall().respond({ ok: true, data: { v: 2 } });
  assert.equal((await retry).body.data.v, 2);
}

// --- mutation generation fences old in-flight responses ---------------------------
{
  reset();
  const pending = cached(DECISIONS);
  const preMutation = lastCall();
  const write = cached(DECISIONS, { method: "POST", body: "{}" });
  assert.equal(calls.length, 2, "writes go straight to the network");
  lastCall().respond({ ok: true, data: { done: true } });
  await write;
  const after = cached(DECISIONS);
  assert.equal(getCalls(DECISIONS), 2, "a post-write navigation starts its own request");
  lastCall().respond({ ok: true, data: { v: "fresh" } });
  assert.equal((await after).body.data.v, "fresh");
  preMutation.respond({ ok: true, data: { v: "stale-pre-mutation" } });
  assert.equal((await pending).body.data.v, "stale-pre-mutation", "the original awaiter still gets its answer");
  assert.equal((await cached(DECISIONS)).body.data.v, "fresh");
}
{
  // Explicit invalidation fences the same way, without any write.
  reset();
  const pending = cached(DECISIONS);
  const stale = lastCall();
  invalidateProject("mockid");
  stale.respond({ ok: true, data: { v: "stale" } });
  await pending;
  const again = cached(DECISIONS);
  assert.equal(getCalls(DECISIONS), 2, "invalidateProject fences in-flight stores");
  lastCall().respond({ ok: true, data: { v: "fresh" } });
  await again;
}

// --- a superseded (bypass) fetch fences the older one ------------------------------
{
  reset();
  const url = "/api/research/projects/mockid/note/N1";
  const older = cached(url);
  const olderCall = lastCall();
  const newer = cached(url, { cacheMode: "bypass" });
  const newerCall = lastCall();
  assert.notEqual(newerCall, olderCall);
  newerCall.respond({ ok: true, data: { v: 2 } });
  assert.equal((await newer).body.data.v, 2);
  olderCall.respond({ ok: true, data: { v: 1 } });
  assert.equal((await older).body.data.v, 1, "superseded awaiter gets its own answer");
  const hit = await cached(url);
  assert.equal(hit.body.data.v, 2, "the older response did not overwrite the newer entry");
  assert.equal(getCalls(url), 2);
}

// --- "miss" mode (forward navigations) and dry-run writes ---------------------------
{
  reset();
  await fetchOk(DECISIONS, { ok: true, data: { v: 1 } });
  const miss = cached(DECISIONS, { cacheMode: "miss" });
  assert.equal(getCalls(DECISIONS), 2, "miss mode skips the stored entry");
  lastCall().respond({ ok: true, data: { v: 2 } });
  assert.equal((await miss).body.data.v, 2);
  assert.equal((await cached(DECISIONS)).body.data.v, 2, "miss refreshed the store");
  assert.equal(getCalls(DECISIONS), 2);
  // ...but a miss still joins an in-flight fetch instead of starting a second one.
  reset();
  const first = cached(DECISIONS);
  const joined = cached(DECISIONS, { cacheMode: "miss" });
  assert.equal(getCalls(DECISIONS), 1, "miss mode coalesces with in-flight");
  lastCall().respond({ ok: true, data: { v: 1 } });
  assert.equal((await first).body.data.v, 1);
  assert.equal((await joined).body.data.v, 1);
}
{
  reset();
  await fetchOk(DECISIONS, { ok: true, data: { v: 1 } });
  const dry = cached(DECISIONS, { method: "POST", body: JSON.stringify({ dryRun: true }) });
  lastCall().respond({ ok: true, data: { preview: true } });
  await dry;
  assert.equal((await cached(DECISIONS)).cached, true, "a dry run does not fence the entry");
  const real = cached(DECISIONS, { method: "POST", body: JSON.stringify({}) });
  lastCall().respond({ ok: true, data: { done: true } });
  await real;
  const after = cached(DECISIONS);
  assert.equal(getCalls(DECISIONS), 2, "a real write fences the entry");
  lastCall().respond({ ok: true, data: { v: 2 } });
  await after;
}

// --- scoped invalidation ------------------------------------------------------------
{
  reset();
  const other = "/api/research/projects/otherid/decisions";
  const index = "/api/research/projects";
  await fetchOk(DECISIONS, { ok: true, data: { v: 1 } });
  await fetchOk(other, { ok: true, data: { v: 1 } });
  await fetchOk(index, { ok: true, data: { projects: [] } });
  invalidateProject("mockid");
  assert.equal((await cached(other)).cached, true, "other projects keep their entries");
  assert.equal(getCalls(other), 1);
  const refetch = cached(DECISIONS);
  assert.equal(getCalls(DECISIONS), 2, "the invalidated project refetches");
  lastCall().respond({ ok: true, data: { v: 2 } });
  await refetch;
  const indexRefetch = cached(index);
  assert.equal(getCalls(index), 2, "the project index is invalidated with a project");
  lastCall().respond({ ok: true, data: { projects: [] } });
  await indexRefetch;
}

// --- ineligible and error responses are never stored --------------------------------
{
  reset();
  for (const [url, options] of [
    [TODOS, { method: "POST", body: "{}" }],
    ["/api/research/projects/mockid/search", {}],
    ["/api/research/layout", {}],
    ["/api/research/projects/mockid/check", {}],
  ]) {
    for (let i = 0; i < 2; i++) {
      const pending = cached(url, options);
      lastCall().respond({ ok: true, data: { i } });
      await pending;
    }
    assert.equal(calls.filter((c) => c.url === url).length, 2, `${url} is fetched every time`);
  }
  const failing = cached(DECISIONS);
  lastCall().respond({ ok: false, error: { code: "E", message: "no" } }, { ok: false, status: 500 });
  assert.equal((await failing).body.ok, false);
  const retry = cached(DECISIONS);
  assert.equal(getCalls(DECISIONS), 2, "error envelopes are not stored");
  lastCall().respond({ ok: true, data: { v: 1 } });
  await retry;
  assert.equal((await cached(DECISIONS)).cached, true);
}

// --- bounded store -------------------------------------------------------------------
{
  reset();
  for (let i = 0; i < NAV_CACHE_MAX_ENTRIES + 6; i++) {
    await fetchOk(`/api/research/projects/mockid/note/n${i}`, { ok: true, data: { i } });
  }
  const stats = navCacheStats();
  assert.ok(stats.entries <= NAV_CACHE_MAX_ENTRIES, `store is bounded (${stats.entries})`);
  const evicted = cached("/api/research/projects/mockid/note/n0");
  assert.equal(calls.at(-1).url.endsWith("/note/n0"), true, "the oldest entry was evicted");
  lastCall().respond({ ok: true, data: { i: 0 } });
  await evicted;
}

// --- cross-tab invalidation ------------------------------------------------------------
{
  reset();
  await fetchOk(DECISIONS, { ok: true, data: { v: 1 } });
  assert.equal(onNavCacheMessage({ type: "bogus", project: "mockid", source: "other-tab" }), false);
  assert.equal(onNavCacheMessage({ type: "invalidate", project: "mockid", source: "other-tab" }), true);
  const refetch = cached(DECISIONS);
  assert.equal(getCalls(DECISIONS), 2, "a cross-tab invalidation drops the entry");
  lastCall().respond({ ok: true, data: { v: 2 } });
  await refetch;
}

// --- prefetch warms without throwing or storing failures --------------------------------
{
  reset();
  const warming = prefetchNavJson(DECISIONS, {}, { now });
  lastCall().respond({ ok: true, data: { v: 1 } });
  assert.equal(await warming, true);
  assert.equal((await cached(DECISIONS)).cached, true, "prefetched URL is a hit");
  assert.equal(getCalls(DECISIONS), 1);
  const failing = prefetchNavJson(TODOS, {}, { now });
  lastCall().fail(new Error("down"));
  assert.equal(await failing, false, "prefetch failures are swallowed");
  const retry = cached(TODOS);
  assert.equal(getCalls(TODOS), 2, "a failed prefetch stores nothing");
  lastCall().respond({ ok: true, data: { v: 1 } });
  await retry;
}

// --- revisit refresh invalidates before refreshing --------------------------------------
{
  let invalidated = 0;
  let refreshed = 0;
  const scope = { querySelector: () => null, querySelectorAll: () => [] };
  const doc = {
    visibilityState: "visible",
    querySelector: () => null,
    querySelectorAll: () => [],
    getSelection: () => ({ toString: () => "" }),
  };
  const onVisibility = createRevisitRefresh({
    doc,
    scope,
    now: () => clock.t,
    invalidate: () => { invalidated += 1; },
    refresh: () => { refreshed += 1; },
  });
  assert.equal(onVisibility(), true);
  assert.equal(invalidated, 1);
  assert.equal(refreshed, 1);
  assert.equal(onVisibility(), false, "throttled revisit does not invalidate again");
  assert.equal(invalidated, 1);
}

// --- the Runs hashes of the old MOC name redirect to the Collection ones (bookmarks) ---
{
  const { redirectHash } = await import("/research/nav.js");
  assert.equal(redirectHash("#/mocs"), "#/collections");
  assert.equal(redirectHash("#/mocs?q=a"), "#/collections?q=a");
  assert.equal(redirectHash("#/moc/default"), "#/collection/default");
  assert.equal(redirectHash("#/moc/baseline-moc?sel=3"), "#/collection/baseline-moc?sel=3", "query and id kept");
  assert.equal(redirectHash("#/moc/a%20b#top"), "#/collection/a%20b#top", "encoding and fragment kept");
  for (const kept of ["#/collections", "#/collection/default", "#/moccasin", "#/mocsx", "#/topic/moc", "#/runs?q=moc", "#/p/mockid/plans", "#/"]) {
    assert.equal(redirectHash(kept), null, kept);
  }
}

// --- the storage-event fallback writes its message through the view store -------------
{
  const saved = new Map();
  const previous = globalThis.window;
  globalThis.window = { localStorage: { getItem: (k) => saved.get(k) ?? null, setItem: (k, v) => saved.set(k, v), removeItem: (k) => saved.delete(k) } };
  try {
    invalidateProject("mockid");
    const message = JSON.parse(saved.get("expnote.research.navCache.invalidate"));
    assert.deepEqual([message.type, message.project], ["invalidate", "mockid"]);
  } finally {
    globalThis.window = previous;
  }
}

console.log("ok");
