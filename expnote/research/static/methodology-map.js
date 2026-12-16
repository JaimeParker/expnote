// The generated mind map page, `#/p/<p>/methodology/map` (spec 9): nodes and edges from
// GET .../methodology/map, laid out by record kind in bands (inside a band, by set or topic).
// Nothing is stored or edited. Edges run in the gaps between rows and columns, never behind a
// node. The older hand-made topic maps and the roadmap are listed read only in an archive area.
import {h, s, chip, clear, emptyState, pageHead, panel, route, table} from '/research/ui.js';
import {t, bind} from '/research/i18n-research.js';
import {mathNodes} from '/research/math.js';

// Live-localized label helpers (presentation only; geometry and authored statements
// on the map never change with the language).
const lab = (key, params) => { const sp = h('span', null); bind(sp, 'text', api => api.t(key, params)); return sp; };
const tx = (key, params) => t(key, params);
const chipLab = (key, tone, params) => { const c = chip(tx(key, params), tone); if (c) bind(c, 'text', api => api.t(key, params)); return c; };
const slab = (key, params, attrs) => { const el = s('text', attrs || {}); bind(el, 'text', api => api.t(key, params)); return el; };
const composeLab = read => { const sp = h('span', null); bind(sp, 'text', api => read(api)); return sp; };

const enc = encodeURIComponent;
export const NODE_W = 264, NODE_H = 104;
export const LAYERS = ['ruling', 'decision', 'question', 'risk', 'plan', 'finding'];
const LAYER_TITLES = {ruling: 'Rulings', decision: 'Decisions', question: 'Questions', risk: 'Risks', plan: 'Plans', finding: 'Findings'};
const layerTitleKey = kind => ({ruling: 'meth.map.layer.ruling', decision: 'meth.map.layer.decision', question: 'meth.map.layer.question', risk: 'meth.map.layer.risk', plan: 'meth.map.layer.plan', finding: 'meth.map.layer.finding'})[kind];
export const COLUMNS = 4, GAP_X = 72, GAP_Y = 64, MARGIN = 32, TOP = 30, BAND_HEAD = 22, GROUP_HEAD = 20, LEAF_H = 15, LEAVES = 3;
const LANE_STEP = 6, PORT_STEP = 16, CORNER = 7;
const recordHref = (project, id) => `#/p/${enc(project)}/m/${enc(id)}`;

// A statement wrapped to at most `maxLines` lines of about `maxUnits` characters (a CJK
// character counts as 1.85), ending in an ellipsis when it was cut.
export function wrapStatement(text, maxUnits = 24, maxLines = 3) {
  const chars = Array.from(String(text || '').replace(/\s+/g, ' ').trim());
  const lines = [];
  let line = '', units = 0, idx = 0;
  for (; idx < chars.length; idx++) {
    const ch = chars[idx];
    const w = ch.charCodeAt(0) > 255 ? 1.85 : 1;
    if (units + w > maxUnits && line) {
      lines.push(line.trimEnd());
      if (lines.length === maxLines) break;
      line = ch === ' ' ? '' : ch;
      units = ch === ' ' ? 0 : w;
    } else {
      line += ch;
      units += w;
    }
  }
  if (lines.length < maxLines && line) lines.push(line.trimEnd());
  if (idx < chars.length && lines.length === maxLines) {
    lines[maxLines - 1] = lines[maxLines - 1].replace(/\s+$/, '').slice(0, -1) + '…';
  }
  return lines;
}

// Positions from the data alone: one band per kind; inside a band the nodes of one `group`
// (a Ruling's set, otherwise the topic a record was raised in) sit together, COLUMNS to a row,
// each group on rows of its own under a small label. With sources shown a row leaves room
// under it for up to LEAVES leaf lines. `hidden` is a set of node ids not drawn. The result
// also holds the horizontal channels between rows (`chan`, a y per gap) edges run in.
export function layoutBands(nodes, {sources = false, hidden = new Set()} = {}) {
  const placed = [], rows = [], bands = [];
  const leafRoom = sources ? LEAF_H * (LEAVES + 1) : 0;
  let y = TOP;
  for (const kind of LAYERS) {
    const members = nodes.filter(n => n.kind === kind && !hidden.has(n.id));
    if (!members.length) continue;
    const band = {kind, y, head: y};
    bands.push(band);
    y += BAND_HEAD;
    const names = [...new Set(members.map(n => n.group ?? ''))].sort((a, b) => (a === '' ? 1 : b === '' ? -1 : a.localeCompare(b)));
    for (const name of names) {
      const own = members.filter(n => (n.group ?? '') === name);
      if (names.length > 1 || name !== '') {
        (band.groups ||= []).push({name, y});
        y += GROUP_HEAD;
      }
      own.forEach((n, i) => {
        const row = Math.floor(i / COLUMNS), col = i % COLUMNS;
        const top = y + row * (NODE_H + leafRoom + GAP_Y);
        if (!rows.some(r => r.top === top)) rows.push({top, bottom: top + NODE_H + leafRoom});
        placed.push({...n, x: MARGIN + col * (NODE_W + GAP_X), y: top, width: NODE_W, height: NODE_H, leaves: sources ? Math.min(LEAVES + 1, (n.sources || []).length) : 0, band});
      });
      y += Math.ceil(own.length / COLUMNS) * (NODE_H + leafRoom + GAP_Y);
    }
  }
  const chan = [TOP / 2, ...rows.map(r => r.bottom + GAP_Y / 2)];
  return {nodes: placed, rows, chan, bands, width: MARGIN * 2 + COLUMNS * NODE_W + (COLUMNS - 1) * GAP_X, height: rows.length ? chan[chan.length - 1] + GAP_Y / 2 : y};
}

const gapX = g => g === 0 ? MARGIN / 2
  : g === COLUMNS ? MARGIN + COLUMNS * NODE_W + (COLUMNS - 1) * GAP_X + MARGIN / 2
  : MARGIN + g * NODE_W + (g - 1) * GAP_X + GAP_X / 2;

// Offsets (px) that spread `count` parallel lines over the room a channel has.
const spread = (index, count, step, room) => count < 2 ? 0 : (index - (count - 1) / 2) * Math.min(step, room / (count - 1));

// Lanes by interval colouring: segments of a channel that overlap get different lanes.
function assignLanes(segments) {
  const lanes = [];
  for (const seg of [...segments].sort((a, b) => a.from - b.from || a.to - b.to)) {
    let lane = lanes.findIndex(end => end < seg.from - 3);
    if (lane < 0) lane = lanes.length;
    lanes[lane] = seg.to;
    seg.lane = lane;
  }
  for (const seg of segments) seg.count = lanes.length;
}

// The route of each edge as a list of points: out of the node's top or bottom, along the
// channel between two rows, down a gap between two columns, along the channel above or below
// the target's row, into the target. Every segment lies in a gap, so none crosses a node.
export function routeEdges(layout, edges) {
  const byId = new Map(layout.nodes.map(n => [n.id, n]));
  const rowOf = n => layout.rows.findIndex(r => r.top === n.y);
  const items = [];
  for (const e of edges) {
    const a = byId.get(e.src), b = byId.get(e.dst);
    if (!a || !b || a === b) continue;
    const ra = rowOf(a), rb = rowOf(b);
    const down = rb >= ra;
    const item = {edge: e, a, b};
    item.exit = down ? 'bottom' : 'top';
    item.enter = ra === rb ? 'bottom' : down ? 'top' : 'bottom';
    item.chanA = down ? ra + 1 : ra;
    item.chanB = ra === rb ? ra + 1 : down ? rb : rb + 1;
    const mid = (a.x + b.x + NODE_W) / 2;
    let best = 0;
    for (let g = 0; g <= COLUMNS; g++) if (Math.abs(gapX(g) - mid) < Math.abs(gapX(best) - mid)) best = g;
    item.gap = best;
    items.push(item);
  }
  // Ports: edges that leave or enter the same side of a node are spread along it.
  const ports = new Map();
  const port = (node, side, item, key, other) => {
    const k = `${node.id}/${side}`;
    (ports.get(k) || ports.set(k, []).get(k)).push({item, key, other});
  };
  for (const it of items) {
    port(it.a, it.exit, it, 'x1', it.b);
    port(it.b, it.enter, it, 'x2', it.a);
  }
  for (const list of ports.values()) {
    list.sort((p, q) => p.other.x - q.other.x || p.item.edge.id - q.item.edge.id);
    list.forEach((p, i) => { p.item[p.key] = list.length > 1 ? (i - (list.length - 1) / 2) * Math.min(PORT_STEP, (NODE_W - 40) / (list.length - 1)) : 0; });
  }
  for (const it of items) {
    it.x1 = it.a.x + NODE_W / 2 + (it.x1 || 0);
    it.x2 = it.b.x + NODE_W / 2 + (it.x2 || 0);
  }
  // Lanes: segments sharing a horizontal channel or a vertical gap are kept apart.
  const horizontal = new Map(), vertical = new Map();
  const add = (map, key, seg) => (map.get(key) || map.set(key, []).get(key)).push(seg);
  for (const it of items) {
    const shared = it.chanA === it.chanB;
    it.segA = {from: Math.min(it.x1, shared ? it.x2 : gapX(it.gap)), to: Math.max(it.x1, shared ? it.x2 : gapX(it.gap))};
    add(horizontal, it.chanA, it.segA);
    if (!shared) {
      it.segB = {from: Math.min(it.x2, gapX(it.gap)), to: Math.max(it.x2, gapX(it.gap))};
      add(horizontal, it.chanB, it.segB);
      const ya = layout.chan[it.chanA], yb = layout.chan[it.chanB];
      it.segV = {from: Math.min(ya, yb), to: Math.max(ya, yb)};
      add(vertical, it.gap, it.segV);
    }
  }
  for (const map of [horizontal, vertical]) for (const segments of map.values()) assignLanes(segments);
  const yAt = (chanIndex, seg) => layout.chan[chanIndex] + spread(seg.lane, seg.count, LANE_STEP, GAP_Y - 28);
  return items.map(it => {
    const y1 = it.exit === 'bottom' ? it.a.y + NODE_H : it.a.y, y2 = it.enter === 'bottom' ? it.b.y + NODE_H : it.b.y;
    const ya = yAt(it.chanA, it.segA);
    const points = [[it.x1, y1], [it.x1, ya]];
    if (it.chanA === it.chanB) points.push([it.x2, ya]);
    else {
      const vx = gapX(it.gap) + spread(it.segV.lane, it.segV.count, LANE_STEP, GAP_X - 12);
      points.push([vx, ya], [vx, yAt(it.chanB, it.segB)], [it.x2, yAt(it.chanB, it.segB)]);
    }
    points.push([it.x2, y2]);
    return {edge: it.edge, points};
  });
}

// A polyline as a path with rounded corners.
export function roundedPath(points) {
  const pts = points.filter((p, i) => i === 0 || p[0] !== points[i - 1][0] || p[1] !== points[i - 1][1]);
  let d = `M${pts[0][0]} ${pts[0][1]}`;
  for (let i = 1; i < pts.length - 1; i++) {
    const [px, py] = pts[i - 1], [cx, cy] = pts[i], [nx, ny] = pts[i + 1];
    const l1 = Math.hypot(cx - px, cy - py), l2 = Math.hypot(nx - cx, ny - cy);
    const r = Math.min(CORNER, l1 / 2, l2 / 2);
    d += ` L${cx - (cx - px) / l1 * r} ${cy - (cy - py) / l1 * r} Q${cx} ${cy} ${cx + (nx - cx) / l2 * r} ${cy + (ny - cy) / l2 * r}`;
  }
  return `${d} L${pts[pts.length - 1][0]} ${pts[pts.length - 1][1]}`;
}

// Details of one node, shown beside the map for the node hovered or focused (spec 9.1):
// its state, group, the number of sources it cites and where it was raised.
export function nodeDetail(project, n) {
  const raised = n.raisedIn || [];
  return [
    h('p', null, h('a', {href: recordHref(project, n.id)}, h('strong', null, n.id)), ' ', chip(n.kind, 'muted'), ' ', chip(n.state)),
    h('p', null, mathNodes(String(n.title ?? ''))),
    n.group ? h('p', {class: 'small muted', 'data-detail': 'group'}, lab(n.kind === 'ruling' ? 'meth.map.detail.groupRuling' : 'meth.map.detail.groupTopic', {group: n.group})) : null,
    h('p', {class: 'small', 'data-detail': 'sources'}, lab('meth.map.detail.sourcesCount', {count: n.sourceCount ?? (n.sources || []).length})),
    h('p', {class: 'small', 'data-detail': 'raised'}, lab('meth.raised.prefix'), raised.length ? raised.map((id, i) => [i ? ', ' : null, h('a', {href: recordHref(project, id)}, id)]) : h('span', {class: 'muted'}, '—')),
  ];
}

export function mapSvg(project, data, {sources = false, onFocus = null} = {}) {
  const layout = layoutBands(data.nodes, {sources, hidden: new Set(data.hidden || [])});
  const svg = s('svg', {class: 'gmap-svg', viewBox: `0 0 ${layout.width} ${Math.max(layout.height, 60)}`, width: layout.width, height: Math.max(layout.height, 60), role: 'img', 'aria-label': tx('meth.map.ariaLabel')});
  bind(svg, 'aria-label', api => api.t('meth.map.ariaLabel'));
  svg.append(s('defs', null, s('marker', {id: 'gmap-arrow', viewBox: '0 0 10 10', refX: 9, refY: 5, markerWidth: 7, markerHeight: 7, orient: 'auto-start-reverse'}, s('path', {d: 'M0 0 L10 5 L0 10 z', class: 'gmap-arrow'}))));
  for (const band of layout.bands) {
    svg.append(layerTitleKey(band.kind) ? slab(layerTitleKey(band.kind), null, {class: 'gmap-band', x: MARGIN, y: band.head + 14}) : s('text', {class: 'gmap-band', x: MARGIN, y: band.head + 14}, LAYER_TITLES[band.kind] || band.kind));
    for (const group of band.groups || []) svg.append(s('text', {class: 'gmap-group', x: MARGIN + 6, y: group.y + 13}, group.name || '—'));
  }
  const nodeLayer = s('g', {class: 'gmap-nodes'});
  const edgeLayer = s('g', {class: 'gmap-edges'});
  svg.append(nodeLayer, edgeLayer);
  const edges = [];
  for (const {edge: e, points} of routeEdges(layout, data.edges)) {
    const path = s('path', {class: 'gmap-edge', 'data-rel': e.rel, 'data-src': e.src, 'data-dst': e.dst, d: roundedPath(points), 'marker-end': 'url(#gmap-arrow)'}, s('title', null, `${e.src} ${e.label} ${e.dst}`));
    edgeLayer.append(path);
    edges.push(path);
  }
  const links = new Map();
  const setClass = (el, name, on) => {
    const cls = (el.getAttribute('class') || '').split(/\s+/).filter(c => c && c !== name);
    if (on) cls.push(name);
    el.setAttribute('class', cls.join(' '));
  };
  // The hovered or focused node: its edges are drawn strong and the rest fade, as do the
  // nodes that are not its neighbours.
  let current = null;
  const mark = id => {
    if (id === current) return;
    current = id;
    const near = new Set([id]);
    for (const p of edges) {
      const hit = Boolean(id) && (p.getAttribute('data-src') === id || p.getAttribute('data-dst') === id);
      if (hit) { near.add(p.getAttribute('data-src')); near.add(p.getAttribute('data-dst')); }
      setClass(p, 'is-hot', hit);
    }
    setClass(svg, 'has-focus', Boolean(id));
    for (const [nid, link] of links) setClass(link, 'is-neighbor', Boolean(id) && near.has(nid));
    if (onFocus) onFocus(id ? layout.nodes.find(n => n.id === id) : null);
  };
  for (const n of layout.nodes) {
    const lines = wrapStatement(n.title, 30, 3);
    const link = s('a', {class: 'gmap-node', 'data-id': n.id, 'data-kind': n.kind, 'data-state': n.state, href: recordHref(project, n.id)},
      s('title', null, `${n.id}: ${n.title} (${n.state})`),
      s('rect', {x: n.x, y: n.y, width: n.width, height: n.height, rx: 8}),
      s('text', {class: 'gmap-id', x: n.x + 10, y: n.y + 18}, n.id),
      s('text', {class: 'gmap-state', x: n.x + n.width - 10, y: n.y + 18, 'text-anchor': 'end'}, n.state),
      ...lines.map((line, i) => s('text', {class: 'gmap-title', x: n.x + 10, y: n.y + 40 + i * 17}, line)),
    );
    if (n.folded) link.append(slab('meth.map.folded', {count: n.folded}, {class: 'gmap-fold', x: n.x + 10, y: n.y + n.height - 8}));
    link.addEventListener('mouseenter', () => mark(n.id));
    link.addEventListener('mouseleave', () => mark(null));
    link.addEventListener('focus', () => mark(n.id));
    link.addEventListener('blur', () => mark(null));
    links.set(n.id, link);
    nodeLayer.append(link);
    if (sources) {
      (n.sources || []).slice(0, LEAVES).forEach((src, i) => nodeLayer.append(
        s('text', {class: 'gmap-leaf', 'data-source': src.ref, x: n.x + 14, y: n.y + n.height + 13 + i * LEAF_H}, `◦ ${src.kind}: ${src.title}`.slice(0, 44)),
      ));
      if ((n.sources || []).length > LEAVES) nodeLayer.append(slab('meth.map.leafMore', {count: n.sources.length - LEAVES}, {class: 'gmap-leaf', x: n.x + 14, y: n.y + n.height + 13 + LEAVES * LEAF_H}));
    }
  }
  return svg;
}

// Findings are folded into a count on the records they are linked to unless shown. A Finding
// with no edge to another kind of record has nothing to fold into and stays drawn. `folded`
// counts findings, not edges; `hidden` lists the findings the map leaves out.
export function foldFindings(data) {
  const kinds = new Map(data.nodes.map(n => [n.id, n.kind]));
  const into = new Map();
  for (const e of data.edges) {
    for (const [f, other] of [[e.src, e.dst], [e.dst, e.src]]) {
      if (kinds.get(f) === 'finding' && kinds.has(other) && kinds.get(other) !== 'finding') {
        (into.get(other) || into.set(other, new Set()).get(other)).add(f);
      }
    }
  }
  const hidden = new Set([...into.values()].flatMap(set => [...set]));
  return {...data, hidden: [...hidden], nodes: data.nodes.map(n => into.has(n.id) ? {...n, folded: into.get(n.id).size} : n)};
}

function orphanPanel(project, data) {
  const byId = new Map(data.nodes.map(n => [n.id, n]));
  const items = data.orphans.map(id => byId.get(id)).filter(Boolean);
  return panel(lab('meth.map.orphans.heading'), items.length
    ? h('ul', {class: 'gmap-orphans'}, items.map(n => h('li', {'data-orphan': n.id}, h('a', {href: recordHref(project, n.id)}, n.id), ' ', chip(n.kind, 'muted'), ' ', n.title)))
    : h('p', {class: 'muted small'}, lab('meth.map.orphans.empty')),
  {count: items.length, tone: items.length ? 'bad' : 'ok', className: 'gmap-orphan-panel'});
}

// The archive area, shown on an adopted project: its older maps and roadmap, read only.
function archivePanel(archive) {
  const topics = (archive && archive.topics) || [];
  const roadmap = (archive && archive.roadmap) || {subjects: [], nodes: []};
  const body = [h('p', {class: 'muted small'}, lab('meth.map.archive.intro'))];
  for (const t of topics) {
    body.push(h('details', {class: 'gmap-archive-topic', 'data-topic': t.topic},
      h('summary', null, composeLab(api => `${api.t('meth.map.archive.topicOpen', {title: t.title || t.topic})}${api.t('meth.map.archive.nodesCount', {count: t.nodes.length})}${api.t('meth.map.archive.summarySep')}${api.t('meth.map.archive.edgesCount', {count: t.edges.length})})${api.t('meth.map.archive.close')}`)),
      table([lab('meth.map.archive.colNode'), lab('meth.map.archive.colKind'), lab('meth.map.archive.colState'), lab('meth.map.archive.colStatement')], t.nodes.map(n => [n.id, n.kind, n.state, n.statement])),
      t.edges.length ? table([lab('meth.map.archive.colFrom'), lab('meth.map.archive.colRelation'), lab('meth.map.archive.colTo')], t.edges.map(e => [e.src, e.rel, e.dst])) : null));
  }
  if (roadmap.nodes.length) {
    const subjects = new Map(roadmap.subjects.map(x => [x.id, x.title]));
    body.push(h('details', {class: 'gmap-archive-roadmap'},
      h('summary', null, composeLab(api => `${api.t('meth.map.archive.roadmapOpen')}${api.t('meth.map.archive.nodesCount', {count: roadmap.nodes.length})}${api.t('meth.map.archive.roadmapIn')}${api.t('meth.map.archive.subjectsCount', {count: roadmap.subjects.length})})${api.t('meth.map.archive.close')}`)),
      table([lab('meth.map.archive.colNode'), lab('meth.map.archive.colSubject'), lab('meth.map.archive.colKind'), lab('meth.map.archive.colState'), lab('meth.map.archive.colDate'), lab('meth.map.archive.colStatement'), lab('meth.map.archive.colDependsOn')], roadmap.nodes.map(n => [n.id, subjects.get(n.subject) || n.subject || '', n.kind, n.state, n.date || '', n.statement, (n.deps || []).join(', ')]))));
  }
  if (body.length === 1) body.push(emptyState(lab('meth.map.archive.empty')));
  return panel(lab('meth.map.archive.heading'), body, {className: 'gmap-archive'});
}

export async function mapPage(ctx) {
  const project = ctx.project;
  const base = `/projects/${enc(project)}/methodology/map`;
  const options = {sources: false, findings: false, all: false};
  const node = h('div', {class: 'methodology-page gmap-page'});
  let data = null;
  const fetchMap = async () => (await ctx.api(base, {with_sources: options.sources ? 'true' : 'false', include_all: options.all ? 'true' : 'false'})).data;
  function toggle(labelKey, key, refetch) {
    const input = h('input', {type: 'checkbox', 'data-option': key, checked: options[key] ? true : null});
    input.addEventListener('change', async () => {
      options[key] = Boolean(input.checked);
      if (refetch) data = await fetchMap();
      build();
    });
    return h('label', {class: 'gmap-option'}, input, ' ', lab(labelKey));
  }
  function build() {
    clear(node);
    const shown = options.findings ? data : foldFindings(data);
    const canvas = h('div', {class: 'gmap-canvas'});
    const detail = h('div', {class: 'gmap-detail', 'aria-live': 'polite'});
    const idle = () => detail.append(h('p', {class: 'muted small'}, lab('meth.map.idleDetail')));
    idle();
    const onFocus = n => {
      clear(detail);
      if (n) nodeDetail(project, n).forEach(part => part && detail.append(part));
      else idle();
    };
    if (data.nodes.length) canvas.append(mapSvg(project, shown, {sources: options.sources, onFocus}));
    else canvas.append(emptyState(lab('meth.map.emptyRecords')));
    node.append(
      pageHead({
        crumbs: [{label: lab('meth.page.title'), href: route.methodology(project)}, {label: lab('meth.blueprint.title'), href: route.methodologyBlueprint(project)}, {label: lab('meth.map.crumbMap')}],
        title: lab('meth.map.title'),
        chips: [chipLab('meth.map.chipNodes', 'muted', {count: data.nodes.length}), chipLab('meth.map.chipEdges', 'muted', {count: data.edges.length}), chipLab('meth.map.chipOrphans', data.orphans.length ? 'bad' : 'ok', {count: data.orphans.length})],
        actions: h('a', {class: 'btn small gmap-back-blueprint', href: route.methodologyBlueprint(project)}, lab('meth.blueprint.backToBlueprint')),
      }),
      h('div', {class: 'gmap-controls'}, toggle('meth.map.controls.showFindings', 'findings', false), toggle('meth.map.controls.showSources', 'sources', true), toggle('meth.map.controls.includeAll', 'all', true)),
      h('div', {class: 'gmap-layout'}, canvas, h('div', {class: 'gmap-side'}, panel(lab('meth.map.nodePanelHeading'), detail, {className: 'gmap-detail-panel'}), orphanPanel(project, data))),
      data.adopted ? archivePanel(data.archive) : null,
    );
  }
  data = await fetchMap();
  build();
  return {node, title: tx('meth.map.title'), titleFn: () => tx('meth.map.title')};
}
