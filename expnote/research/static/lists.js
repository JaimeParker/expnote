// Master-detail list pages: decisions, evidence, TODOs and search.
// At >= 1100px the selected item opens in a preview pane (?sel=<id>); below that, rows open full pages.
import { getLang, t as tt } from "/research/i18n-research.js";
import { openDecisionAction, todoAddForm } from "/research/actions.js";
import {
  base,
  decisionDetail,
  decisionRow,
  evDetail,
  kindPhrase,
  labels,
  notePreview,
  planPreview,
  projectName,
  todoDetail,
  todoExtras,
  todoRow,
  todoTarget,
} from "/research/detail.js";
import { bind } from "/research/i18n-research.js";
import { facet, masterDetail } from "/research/masterdetail.js";
import { parseHash, writeHash } from "/research/nav.js";
import {
  append,
  clear,
  emptyState,
  evRef,
  h,
  highlight,
  icon,
  imageUrl,
  isMaster,
  link,
  monthLabel,
  planSwatch,
  planTag,
  plural,
  route,
  shownPath,
  statusChip,
  statusWord,
  store,
} from "/research/ui.js";

const enc = encodeURIComponent;

// Lane-aware pages await ctx.lanesReady alongside their own fetches (started in parallel
// by the shell), never before them, so plan colours still follow the fetched plan order.
const withLanes = (ctx, promise) => (ctx.lanesReady ? Promise.all([promise, ctx.lanesReady]).then(([value]) => value) : promise);

function textFilter(labelKey, value, oninput) {
  const label = h("span", { class: "sr-only" }, tt(labelKey));
  const input = h("input", { type: "search", value, placeholder: tt(labelKey), autocomplete: "off", spellcheck: "false", oninput: (e) => oninput(e.target.value) });
  bind(input, "placeholder", (api) => api.t(labelKey));
  bind(label, "text", (api) => api.t(labelKey));
  return h("label", { class: "field find" }, label, input);
}

const countBy = (rows, keyOf) => {
  const counts = new Map();
  for (const row of rows) {
    const key = keyOf(row);
    if (key) counts.set(key, (counts.get(key) || 0) + 1);
  }
  return counts;
};

// ---- DECISIONS ----------------------------------------------------------------------------------

async function decisionsPage(ctx, engineering = false) {
  const { api, params } = ctx;
  const P = ctx.project;
  const body = await withLanes(ctx, api(`${base(P)}/decisions`, engineering ? { scope: "engineering" } : {}));
  const title = engineering ? tt("core.pages.engDecisions") : tt("core.pages.decisions");
  const titleKey = engineering ? "core.pages.engDecisions" : "core.pages.decisions";
  const listRoute = engineering ? route.engineeringDecisions : route.decisions;
  const layers = body.data.scope ? [] : body.data.layers;
  const all = body.data.decisions.slice().reverse();
  const filters = { plan: params.get("plan") || "", layer: params.get("layer") || "", status: params.get("status") || "", q: params.get("q") || "" };
  const hashFor = (id) => listRoute(P, { ...filters, sel: id });
  const md = masterDetail({
    hashFor,
    fullHref: (id) => route.decision(P, id),
    load: async (id) => ({ kind: tt("core.lists.kindDecision"), kindKey: "core.lists.kindDecision", node: decisionDetail(ctx, (await api(`${base(P)}/decisions/${enc(id)}`)).data, { heading: "h2" }) }),
    hint: [h("p", null, tt("core.lists.selectDecisionHint")), h("p", { class: "muted small" }, tt("core.lists.kbdHint"))],
  });
  const matches = (d, f) =>
    (!f.plan || (d.plans || []).includes(f.plan)) &&
    (!f.layer || d.layer === f.layer) &&
    (!f.status || d.status === f.status) &&
    (!f.q || `${d.id} #${d.number} ${d.title} ${d.date}`.toLowerCase().includes(f.q.toLowerCase()));
  const shownRows = () => all.filter((d) => matches(d, filters));
  const facetItems = (key, values, label) => values.map((v) => ({ value: v, node: label ? label(v) : v, count: all.filter((d) => matches(d, { ...filters, [key]: v })).length }));
  const statuses = [...new Set(all.map((d) => d.status).filter(Boolean))].sort();
  const filterBox = h("div", { class: "facets" });
  const heading = h("div", { class: "md-title" });
  const list = h("div", { class: "md-list", role: "list", "aria-label": title });
  bind(list, "aria-label", (api) => api.t(titleKey));
  const setFilter = (key) => (value) => {
    filters[key] = value;
    writeHash(hashFor(md.current()));
    draw();
  };
  function draw() {
    const rows = shownRows();
    clear(heading).append(h("h1", null, title), h("span", { class: "count" }, rows.length === all.length ? String(all.length) : tt("core.lists.ofTotal", { shown: rows.length, total: all.length })));
    append(clear(filterBox), [
      textFilter("core.lists.findByTitleNumber", filters.q, (value) => {
        filters.q = value;
        writeHash(hashFor(md.current()));
        drawList();
        heading.lastChild.textContent = shownRows().length === all.length ? String(all.length) : tt("core.lists.ofTotal", { shown: shownRows().length, total: all.length });
      }),
      facet({ key: "core.lists.planFacet" }, facetItems("plan", body.data.plans, (id) => planSwatch(id)), filters.plan, setFilter("plan")),
      layers.length > 1 ? facet({ key: "core.lists.layerFacet" }, facetItems("layer", layers), filters.layer, setFilter("layer")) : null,
      statuses.length > 1 ? facet({ key: "core.lists.statusFacet" }, facetItems("status", statuses), filters.status, setFilter("status")) : null,
    ]);
    drawList();
  }
  function drawList() {
    const rows = shownRows();
    md.reset();
    md.setOrder(rows.map((d) => d.id));
    clear(list);
    if (!rows.length) {
      list.append(emptyState(tt("core.lists.noDecisionMatches"), tt("core.lists.clearFilterLeft")));
      return;
    }
    let month = null;
    let ul = null;
    for (const d of rows) {
      const m = (d.date || "").slice(0, 7);
      if (m !== month) {
        month = m;
        list.append(h("h2", { class: "month" }, monthLabel(m)));
        ul = h("ul", { class: "drows" });
        list.append(ul);
      }
      const row = decisionRow(ctx, d, { layer: !filters.layer && layers.length > 1, href: route.decision(P, d.id) });
      md.bind(d.id, row);
      ul.append(row);
    }
  }
  draw();
  const otherScope = body.data.scope
    ? h("p", { class: "small" }, engineering
      ? link(route.decisions(P), tt("core.lists.researchDecisions"))
      : link(route.engineeringDecisions(P), tt("core.pages.engDecisions")))
    : null;
  const pending = engineering ? all.filter((d) => d.status === "proposed").length : 0;
  const awaiting = pending
    ? h("p", { class: "small" }, link(listRoute(P, { status: "proposed" }), tt("core.lists.awaitingConfirmation", { count: pending })))
    : null;
  const node = h("div", { class: "page md-page" }, h("div", { class: "md-grid" }, h("div", { class: "md-side" }, heading, otherScope, awaiting, filterBox), list, md.node));
  md.start(params.get("sel"));
  const keys = { ...md.keys, a: () => openDecisionAction("approve", md.current()), r: () => openDecisionAction("reject", md.current()) };
  return { node, title, titleFn: () => tt(titleKey), select: (id) => md.select(id, { write: false }), keys };
}

// ---- EVIDENCE -----------------------------------------------------------------------------------

async function evListPage(ctx) {
  const { api, params } = ctx;
  const P = ctx.project;
  const body = await withLanes(ctx, api(`${base(P)}/ev`));
  const names = labels(body.data.display);
  const all = body.data.ev;
  const filters = { label_state: params.get("label_state") || "", plan: params.get("plan") || "", q: params.get("q") || "" };
  let view = params.get("view") || store.get("evView", "list");
  const hashFor = (id) => route.evList(P, { ...filters, view: view === "list" ? "" : view, sel: id });
  // A selection is keyed like the page's address; `sel` may name a page by its stem too.
  const selKey = (sel) => (sel && evRef(all.find((e) => e.id === sel || e.stem === sel))) || sel;
  const md = masterDetail({
    hashFor,
    fullHref: (id) => route.ev(P, id),
    load: async (id) => ({ kind: tt("core.lists.kindEvidence"), kindKey: "core.lists.kindEvidence", node: evDetail(ctx, (await api(`${base(P)}/ev/${enc(id)}`)).data, { heading: "h2" }) }),
    hint: [h("p", null, tt("core.lists.selectEvHint")), h("p", { class: "muted small" }, tt("core.lists.kbdHint"))],
  });
  const matches = (e, f) => (!f.label_state || e.labelState === f.label_state) && (!f.plan || (f.plan === "none" ? !e.plan : e.plan === f.plan)) && (!f.q || `${e.id || ""} ${e.stem}`.toLowerCase().includes(f.q.toLowerCase()));
  const shownRows = () => all.filter((e) => matches(e, filters));
  const planCounts = (f) => countBy(all.filter((e) => matches(e, { ...f, plan: "" })), (e) => e.plan || "none");
  const heading = h("div", { class: "md-title" });
  const filterBox = h("div", { class: "facets" });
  const list = h("div", { class: "md-list" });
  const toggle = h("div", { class: "segmented", role: "group", "aria-label": tt("core.lists.viewAria") });
  bind(toggle, "aria-label", (api) => api.t("core.lists.viewAria"));
  let pageNode = null;
  const setView = (next) => {
    view = next;
    if (pageNode) pageNode.setAttribute("data-mode", next);
    store.set("evView", next);
    writeHash(hashFor(md.current()));
    draw();
  };
  const setFilter = (key) => (value) => {
    filters[key] = value;
    writeHash(hashFor(md.current()));
    draw();
  };
  function groups(rows) {
    const map = new Map();
    for (const e of rows) {
      const key = e.plan || "";
      if (!map.has(key)) map.set(key, []);
      map.get(key).push(e);
    }
    return [...map.entries()].sort(([a], [b]) => (a === "") - (b === "") || a.localeCompare(b));
  }
  function uniform(rows, keyOf) {
    const values = new Set(rows.map(keyOf));
    return values.size === 1 ? [...values][0] : undefined;
  }
  function listRow(e, cols) {
    const row = h(
      "li",
      { class: "ev-li" },
      h("a", { class: "row-link ev-stem", href: route.ev(P, evRef(e)) }, e.id ? [h("code", null, e.id), " "] : null, e.stem),
      cols.status ? h("span", { class: "cell" }, statusChip("ev", e.status)) : null,
      cols.label ? h("span", { class: "cell" }, statusChip("label", e.labelState, names)) : null,
      cols.figures ? h("span", { class: "cell n" }, e.figures.length ? tt("core.lists.figCount", { count: e.figures.length }) : "") : null,
    );
    md.bind(evRef(e), row);
    return row;
  }
  function tile(e) {
    const first = e.figures[0];
    const row = h(
      "li",
      { class: "tile" },
      h("a", { class: "row-link", href: route.ev(P, evRef(e)) }, first ? h("img", { src: e.thumbnailUrl || imageUrl(P, first), alt: "", loading: "lazy" }) : h("span", { class: "thumb empty", "aria-hidden": "true" }, icon("image")), h("span", { class: "cap" }, e.stem)),
    );
    md.bind(evRef(e), row);
    return row;
  }
  function drawList() {
    const rows = shownRows();
    md.reset();
    const grouped = groups(rows);
    const figuresFirst = (items) => (view === "figures" ? [...items.filter((e) => e.figures.length), ...items.filter((e) => !e.figures.length)] : items);
    md.setOrder(grouped.flatMap(([, g]) => figuresFirst(g).map(evRef)));
    clear(list);
    if (!rows.length) {
      list.append(emptyState(tt("core.lists.noEvidenceMatches"), tt("core.lists.clearFilterLeft")));
      return;
    }
    for (const [plan, items] of grouped) {
      const sameStatus = uniform(items, (e) => e.status);
      const sameLabel = uniform(items, (e) => e.labelState);
      const cols = { status: sameStatus === undefined, label: sameLabel === undefined, figures: view === "list" && uniform(items, (e) => e.figures.length) === undefined };
      const notes = [
        items.length > 1 && sameStatus !== undefined ? h("span", { class: "uniform" }, tt("core.lists.allUniform"), statusChip("ev", sameStatus)) : null,
        items.length > 1 && sameLabel !== undefined ? h("span", { class: "uniform" }, tt("core.lists.labelsUniform"), statusChip("label", sameLabel, names)) : null,
      ];
      list.append(
        h(
          "section",
          { class: "ev-group" },
          h("header", { class: "group-head" }, plan ? planTag(P, plan) : h("span", { class: "no-plan" }, tt("core.lists.noPlan")), h("span", { class: "count" }, tt("core.lists.pageCount", { count: items.length })), notes),
          view === "figures"
            ? [
                items.some((e) => e.figures.length) ? h("ul", { class: "tiles" }, items.filter((e) => e.figures.length).map(tile)) : null,
                items.some((e) => !e.figures.length) ? h("ul", { class: "ev-lis no-figure" }, items.filter((e) => !e.figures.length).map((e) => listRow(e, { status: true, label: true, figures: false }))) : null,
              ]
            : h("ul", { class: "ev-lis" }, items.map((e) => listRow(e, cols))),
        ),
      );
    }
  }
  function draw() {
    const rows = shownRows();
    clear(heading).append(h("h1", null, tt("core.pages.tabEvidence")), h("span", { class: "count" }, rows.length === all.length ? String(all.length) : tt("core.lists.ofTotal", { shown: rows.length, total: all.length })));
    clear(toggle).append(
      h("button", { type: "button", "aria-pressed": String(view === "list"), onclick: () => setView("list") }, icon("list"), tt("core.lists.listView")),
      h("button", { type: "button", "aria-pressed": String(view === "figures"), onclick: () => setView("figures") }, icon("grid"), tt("core.lists.figuresView")),
    );
    const counts = planCounts(filters);
    const planItems = [...counts.entries()].filter(([id]) => id !== "none").sort(([a], [b]) => a.localeCompare(b)).map(([id, n]) => ({ value: id, node: planSwatch(id), count: n }));
    if (counts.has("none")) planItems.push({ value: "none", label: tt("core.lists.noPlan"), count: counts.get("none") });
    const stateItems = ["filled", "partial", "empty", "missing", "na"].map((s) => ({ value: s, label: names(getLang())[s] || s, count: all.filter((e) => matches(e, { ...filters, label_state: s })).length })).filter((i) => i.count || i.value === filters.label_state);
    clear(filterBox).append(
      toggle,
      textFilter("core.lists.findByName", filters.q, (value) => {
        filters.q = value;
        writeHash(hashFor(md.current()));
        drawList();
      }),
      facet({ key: "core.lists.planFacet" }, planItems, filters.plan, setFilter("plan")),
      facet({ key: "core.lists.labelsFacet" }, stateItems, filters.label_state, setFilter("label_state")),
    );
    drawList();
  }
  draw();
  const node = h("div", { class: "page md-page", "data-view": "evidence", "data-mode": view }, h("div", { class: "md-grid" }, h("div", { class: "md-side" }, heading, filterBox), list, md.node));
  pageNode = node;
  md.start(selKey(params.get("sel")));
  return { node, title: tt("core.pages.tabEvidence"), titleFn: () => tt("core.pages.tabEvidence"), select: (id) => md.select(selKey(id), { write: false }), keys: md.keys };
}

// ---- TODOS --------------------------------------------------------------------------------------

async function todosPage(ctx) {
  const { api, params } = ctx;
  const P = ctx.project;
  const includeDone = params.get("include_done") || "";
  const includeDropped = params.get("include_dropped") || "";
  const body = await withLanes(ctx, api(`${base(P)}/todos`, { include_done: includeDone, include_dropped: includeDropped }));
  const all = body.data.todos;
  const filters = { owner: params.get("owner") || "", source: params.get("source") || "", kind: params.get("kind") || "" };
  const hashFor = (id) => route.todos(P, { ...filters, include_done: includeDone, include_dropped: includeDropped, sel: id });
  const byId = new Map(all.map((t) => [t.id, t]));
  const md = masterDetail({
    hashFor,
    fullHref: (id) => (byId.get(id) && todoTarget(ctx, byId.get(id))) || route.todo(P, id),
    load: async (id) => {
      if (!byId.has(id)) throw Object.assign(new Error(tt("core.lists.itemGone")), { code: "NOT_FOUND" });
      const t = byId.get(id);
      return { kind: tt("core.lists.kindTodo"), kindKey: "core.lists.kindTodo", node: todoDetail(ctx, t, { extras: await todoExtras(ctx, t), heading: "h2" }) };
    },
    hint: [h("p", null, tt("core.lists.selectTodoHint")), h("p", { class: "muted small" }, tt("core.lists.kbdHintItem"))],
  });
  const matches = (t, f) => (!f.owner || (f.owner === "user") === (t.owner === "user")) && (!f.source || t.source === f.source) && (!f.kind || t.kind === f.kind);
  const shownRows = () => all.filter((t) => matches(t, filters));
  const heading = h("div", { class: "md-title" });
  const filterBox = h("div", { class: "facets" });
  const list = h("div", { class: "md-list" });
  const addForm = todoAddForm(ctx, body.data.manual);
  const setFilter = (key) => (value) => {
    filters[key] = value;
    writeHash(hashFor(md.current()));
    draw();
  };
  function groupBlock(kind, items) {
    const many = items.length > 5;
    const key = `todos.expanded.${kind}`;
    const expanded = !many || store.get(key, false) || filters.kind === kind;
    const head = h("header", { class: "group-head" }, h("h2", null, h("b", { class: "n" }, String(items.length)), " ", kindPhrase(kind, items.length)));
    const block = h("section", { class: "todo-group" }, head);
    if (!expanded) {
      block.append(
        h(
          "div",
          { class: "summary-row" },
          h("span", { class: "muted" }, tt("core.lists.collapsedNote")),
          h("button", { type: "button", class: "btn small", onclick: () => { store.set(key, true); drawList(); } }, tt("core.lists.showAllCount", { count: items.length })),
        ),
      );
      return block;
    }
    if (many) head.append(h("button", { type: "button", class: "btn small ghost", onclick: () => { store.set(key, false); drawList(); } }, tt("core.lists.collapse")));
    const ul = h("ul", { class: "todos" });
    for (const t of items) {
      // Wide screens select the row in the preview pane; narrow ones open the item's own page.
      const row = todoRow(ctx, t, { tickable: true, href: isMaster() ? hashFor(t.id) : todoTarget(ctx, t) || route.todo(P, t.id) });
      md.bind(t.id, row);
      ul.append(row);
    }
    block.append(ul);
    return block;
  }
  function drawList() {
    const rows = shownRows();
    md.reset();
    clear(list).append(h("div", { class: "row-actions", "data-slot": "todo-add" }, addForm));
    if (!rows.length) {
      list.append(emptyState(tt("core.lists.nothingHere"), all.length ? tt("core.lists.clearFilterLeft") : tt("core.lists.derivedHint")));
      md.setOrder([]);
      return;
    }
    const groups = new Map();
    for (const t of rows) {
      if (!groups.has(t.kind)) groups.set(t.kind, []);
      groups.get(t.kind).push(t);
    }
    const ordered = [...groups.entries()].sort(([, a], [, b]) => Number(b.some((t) => t.owner === "user")) - Number(a.some((t) => t.owner === "user")) || a.length - b.length);
    const visible = [];
    for (const [kind, items] of ordered) {
      const block = groupBlock(kind, items);
      list.append(block);
      visible.push(...items.filter((t) => md.has(t.id)));
    }
    md.setOrder(visible.map((t) => t.id));
  }
  function draw() {
    const rows = shownRows();
    clear(heading).append(h("h1", null, tt("core.lists.todosTitle")), h("span", { class: "count" }, rows.length === all.length ? String(all.length) : tt("core.lists.ofTotal", { shown: rows.length, total: all.length })));
    const kinds = [...countBy(all.filter((t) => matches(t, { ...filters, kind: "" })), (t) => t.kind).entries()];
    append(clear(filterBox), [
      facet({ key: "core.lists.ownerFacet" }, [["user", "core.lists.ownerYours"], ["agent", "core.lists.ownerAgents"]].map(([v, l]) => ({ value: v, labelKey: l, count: all.filter((t) => matches(t, { ...filters, owner: v })).length })), filters.owner, setFilter("owner")),
      facet({ key: "core.lists.kindFacet" }, kinds.map(([k, n]) => ({ value: k, label: kindPhrase(k, 2), count: n })), filters.kind, setFilter("kind")),
      h("label", { class: "field check" }, h("input", { type: "checkbox", checked: includeDone ? true : null, onchange: (e) => (window.location.hash = route.todos(P, { ...filters, include_done: e.target.checked ? "true" : "", include_dropped: includeDropped })) }), h("span", null, tt("core.lists.showTicked"))),
      h("label", { class: "field check" }, h("input", { type: "checkbox", checked: includeDropped ? true : null, onchange: (e) => (window.location.hash = route.todos(P, { ...filters, include_done: includeDone, include_dropped: e.target.checked ? "true" : "" })) }), h("span", null, tt("core.lists.showDropped"))),
    ]);
    drawList();
  }
  draw();
  const node = h("div", { class: "page md-page" }, h("div", { class: "md-grid" }, h("div", { class: "md-side" }, heading, filterBox), list, md.node));
  // After a write the selected item may be gone: fall back to the first row instead of an error.
  md.start(byId.has(params.get("sel")) ? params.get("sel") : null);
  return { node, title: tt("core.lists.todosTitle"), titleFn: () => tt("core.lists.todosTitle"), select: (id) => md.select(byId.has(id) ? id : null, { write: false }), keys: md.keys };
}

// One TODO as a full page: where the rows of a narrow screen lead, and the target of "Open page" for items with no page of their own.
async function todoPage(ctx) {
  const P = ctx.project;
  const body = await withLanes(ctx, ctx.api(`${base(P)}/todos`, { include_done: "true", include_dropped: "true" }));
  const t = body.data.todos.find((item) => item.id === ctx.arg);
  const crumbs = h("nav", { class: "crumbs", "aria-label": tt("core.pages.breadcrumbAria") }, link(route.home(), tt("core.pages.research")), h("span", { class: "sep", "aria-hidden": "true" }, "/"), link(route.project(P), projectName(ctx)), h("span", { class: "sep", "aria-hidden": "true" }, "/"), link(route.todos(P, t ? { sel: t.id } : {}), tt("core.lists.todosTitle")));
  if (!t) return { node: h("div", { class: "page full-detail" }, crumbs, emptyState(tt("core.lists.todoGone"), link(route.todos(P), tt("core.lists.backToTodos")))), title: tt("core.lists.todoTitle"), titleFn: () => tt("core.lists.todoTitle") };
  const detail = todoDetail(ctx, t, { extras: await todoExtras(ctx, t), heading: "h1" });
  return { node: h("div", { class: "page full-detail" }, crumbs, detail), title: tt("core.lists.todoTitle"), titleFn: () => tt("core.lists.todoTitle") };
}

// ---- SEARCH -------------------------------------------------------------------------------------

const MODE_NOTES = { fts: "core.lists.modeFts", like: "core.lists.modeLike", name: "core.lists.modeName", none: "core.lists.modeNone" };

// A hit's own route decides what the preview shows.
async function previewByHref(ctx, href, hit) {
  const { api } = ctx;
  const P = ctx.project;
  if (!href) return { kind: tt("core.lists.kindImage"), kindKey: "core.lists.kindImage", node: h("article", { class: "detail" }, h("h2", { class: "detail-title" }, hit.stem), h("img", { class: "preview-image", src: imageUrl(P, hit.stem), alt: hit.stem })) };
  const { parts } = parseHash(href);
  const kind = parts[2];
  const arg = parts.slice(3).join("/");
  if (kind === "decision") return { kind: tt("core.lists.kindDecision"), kindKey: "core.lists.kindDecision", node: decisionDetail(ctx, (await api(`${base(P)}/decisions/${enc(arg)}`)).data, { heading: "h2" }) };
  if (kind === "ev") return { kind: tt("core.lists.kindEvidence"), kindKey: "core.lists.kindEvidence", node: evDetail(ctx, (await api(`${base(P)}/ev/${enc(arg)}`)).data, { heading: "h2" }) };
  if (kind === "plan") return { kind: tt("core.lists.kindPlan"), kindKey: "core.lists.kindPlan", node: planPreview(ctx, (await api(`${base(P)}/plans/${enc(arg)}`)).data) };
  const note = (await api(`${base(P)}/note/${enc(arg || hit.stem)}`)).data;
  return { kind: tt("core.lists.kindNote"), kindKey: "core.lists.kindNote", node: notePreview(ctx, { ...note.note, html: note.html }, { href }) };
}

async function searchPage(ctx) {
  const { api, params } = ctx;
  const P = ctx.project;
  const current = { q: params.get("q") || "", type: params.get("type") || "", plan: params.get("plan") || "", status: params.get("status") || "" };
  const hits = new Map();
  const hashFor = (id) => route.search(P, { ...current, sel: id });
  const md = masterDetail({
    hashFor,
    fullHref: (id) => hits.get(id)?.href || route.search(P, current),
    load: async (id) => {
      const hit = hits.get(id) || { stem: id.split("|")[0] };
      return previewByHref(ctx, hit.href || (id.startsWith("#/") ? id.split("|")[0] : null), hit);
    },
    hint: [h("p", null, current.q ? tt("core.lists.selectResultHintQ") : tt("core.lists.resultsOpenHint")), h("p", { class: "muted small" }, tt("core.lists.kbdHint"))],
  });
  const results = h("div", { class: "results", "aria-live": "polite" });
  const summary = h("p", { class: "muted small result-summary" });
  const more = h("button", { type: "button", class: "btn", hidden: true }, tt("core.lists.loadMore"));
  const terms = current.q.split(/\s+/);
  let cursor = null;
  const order = [];
  const load = async (append) => {
    const hasQuery = current.q || current.type || current.plan || current.status;
    if (!hasQuery) {
      results.replaceChildren(emptyState(tt("core.lists.typeQueryHint"), tt("core.lists.shortQueryHint")));
      return;
    }
    const found = await api(`${base(P)}/search`, { ...current, cursor: append ? cursor : null });
    if (!append) {
      results.replaceChildren();
      md.reset();
      order.length = 0;
      hits.clear();
    }
    if (!found.data.hits.length && !append) results.append(emptyState(tt("core.lists.noNoteMatches"), tt("core.lists.tryFewerHint")));
    for (const hit of found.data.hits) {
      const id = `${hit.href || hit.path}|${hit.line || 0}`;
      hits.set(id, hit);
      order.push(id);
      const row = h(
        "article",
        { class: "hit" },
        h("div", { class: "hit-head" }, hit.href ? h("a", { href: hit.href, class: "row-link hit-title" }, hit.stem) : h("span", { class: "row-link hit-title" }, hit.stem), hit.type ? h("span", { class: "muted small" }, hit.type) : null, hit.status ? statusWord("muted", hit.status) : null, hit.entityId ? h("code", null, hit.entityId) : null),
        hit.text ? h("p", { class: "snippet" }, highlight(hit.text, terms)) : null,
        h("div", { class: "muted small path" }, `${shownPath(hit)}${hit.line ? ":" + hit.line : ""}`),
      );
      md.bind(id, row);
      results.append(row);
    }
    md.setOrder(order.slice());
    cursor = found.meta.nextCursor;
    more.hidden = !cursor;
    summary.textContent = tt("core.lists.resultSummary", { results: tt("core.lists.resultsCount", { count: found.meta.total }), mode: MODE_NOTES[found.data.matchMode] ? tt(MODE_NOTES[found.data.matchMode]) : found.data.matchMode });
  };
  more.addEventListener("click", () => load(true).catch(() => {}));
  const field = (name, label, props = {}) => h("label", { class: "field" }, h("span", null, label), h("input", { name, value: current[name], autocomplete: "off", ...props }));
  const form = h(
    "form",
    {
      class: "search-form",
      onsubmit: (e) => {
        e.preventDefault();
        const data = new FormData(e.target);
        window.location.hash = route.search(P, Object.fromEntries(data.entries()));
      },
    },
    h("label", { class: "field" }, h("span", null, tt("core.lists.queryLabel")), h("input", { name: "q", type: "search", value: current.q, autocomplete: "off", "aria-label": tt("core.lists.searchQueryAria") })),
    field("type", tt("core.lists.typeLabel"), { list: "note-types", placeholder: tt("core.lists.anyPh") }),
    h("datalist", { id: "note-types" }, ["plan", "exec-plan", "evidence", "evidence-appendix", "result", "decision", "theory", "execution-log"].map((t) => h("option", { value: t }))),
    field("plan", tt("core.lists.planFacet"), { placeholder: tt("core.lists.anyPh") }),
    field("status", tt("core.lists.statusFacet"), { placeholder: tt("core.lists.anyPh") }),
    h("button", { class: "btn primary", type: "submit" }, icon("search"), tt("core.lists.searchButton")),
  );
  await withLanes(ctx, load(false));
  const node = h(
    "div",
    { class: "page md-page" },
    h("div", { class: "md-grid" }, h("div", { class: "md-side" }, h("div", { class: "md-title" }, h("h1", null, tt("core.lists.searchTitle"))), form, summary), h("div", { class: "md-list" }, results, h("div", { class: "more" }, more)), md.node),
  );
  md.start(params.get("sel"), { auto: Boolean(current.q) });
  return { node, title: current.q ? tt("core.lists.searchPageTitle", { q: current.q }) : tt("core.lists.searchTitle"), titleFn: () => current.q ? tt("core.lists.searchPageTitle", { q: current.q }) : tt("core.lists.searchTitle"), select: (id) => md.select(id, { write: false }), keys: md.keys };
}

export const LISTS = { decisions: decisionsPage, "engineering-decisions": (ctx) => decisionsPage(ctx, true), ev: evListPage, todos: todosPage, todo: todoPage, search: searchPage };
