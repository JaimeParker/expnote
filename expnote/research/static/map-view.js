import {h,s,clear,chip,prose,mdInline,mdBlock} from '/research/ui.js';
import {mathNodes,renderMath} from '/research/math.js';

export const NODE_W=264, NODE_H=104, COL_GAP=136, ROW_GAP=48;
const states=['open','unconfirmed','supported','ruled','rejected','parked','superseded'];
const folded=new Set(['rejected','parked','superseded']);
const enc=encodeURIComponent;

function setClass(el, name, on) {
  if (!el) return;
  if (el.classList) { el.classList.toggle(name, Boolean(on)); return; }
  const parts = new Set((el.getAttribute('class') || '').split(/\s+/).filter(Boolean));
  if (on) parts.add(name); else parts.delete(name);
  el.setAttribute('class', [...parts].join(' '));
}

function wrapStatement(text, maxUnits = 24, maxLines = 3) {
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

const naturalId = (a, b) => a.node_id.localeCompare(b.node_id, 'en', {numeric:true});

// Connected nodes use Kahn layers; visible isolates use a compact natural-ID grid.
export function layoutMap(nodes, edges) {
  const ordered = [...nodes].sort(naturalId), ids = new Set(ordered.map(n => n.node_id));
  const active = edges.filter(e => e.removed_round == null && e.src !== e.dst && ids.has(e.src) && ids.has(e.dst));
  const connectedIds = new Set(active.flatMap(e => [e.src, e.dst]));
  const connected = ordered.filter(n => connectedIds.has(n.node_id));
  const isolated = ordered.filter(n => !connectedIds.has(n.node_id));
  const pending = new Set(connected.map(n => n.node_id)), layers = new Map();
  while (pending.size) {
    const id = [...pending].find(id => !active.some(e => e.dst === id && pending.has(e.src))) || pending.values().next().value;
    const parents = active.filter(e => e.dst === id && layers.has(e.src)).map(e => layers.get(e.src) + 1);
    layers.set(id, Math.max(0, ...parents));
    pending.delete(id);
  }
  const rows = new Map();
  const layout = connected.map(n => {
    const layer = layers.get(n.node_id), row = rows.get(layer) || 0;
    rows.set(layer, row + 1);
    return {...n, x:28 + layer * (NODE_W + COL_GAP), y:28 + row * (NODE_H + ROW_GAP), width:NODE_W, height:NODE_H};
  });
  const top = layout.length ? Math.max(...layout.map(n => n.y + NODE_H)) + ROW_GAP : 28;
  return layout.concat(isolated.map((n, i) => ({...n,
    x:28 + (i % 3) * (NODE_W + COL_GAP), y:top + Math.floor(i / 3) * (NODE_H + ROW_GAP), width:NODE_W, height:NODE_H,
  })));
}

export function renderMapView({project,topicId,mapData={},docs=[],write,reload,onCopyMermaid,onPeek,onToast,state}) {
  const mem = state || {};
  let all = Boolean(mem.all);
  let expandedFold = Boolean(mem.expandedFold);
  let selectedId = mem.selectedId || null;
  let hoveredId = null;
  const expanded = mem.expanded instanceof Set ? mem.expanded : new Set();
  const enabled = mem.enabled instanceof Set ? mem.enabled : new Set(states);
  mem.expanded = expanded;
  mem.enabled = enabled;

  const root = h('div', {class:'map-view'});
  const controls = h('div', {class:'map-controls'});
  const canvas = h('div', {class:'map-canvas'});
  const detail = h('aside', {class:'map-detail', 'aria-label':'Node details'});
  const message = h('p', {class:'map-status-note muted small', role:'status'});
  const nodes = mapData.nodes || [], edges = mapData.edges || [];
  const status = n => n.status || n.own_status || 'open';
  const diagnostics = mapData.diagnostics || {warnings:[], reminders:[], nodeFlags:{}};
  const count = nodes.filter(n => folded.has(status(n))).length;

  let naturalW = 640, naturalH = 220;
  let fitBox = { x: 0, y: 0, w: naturalW, h: naturalH };
  let vb = {...fitBox};
  let isFitted = true;
  let fullscreen = Boolean(mem.fullscreen);
  let activeSvg = null;
  let fullscreenBtn = null;
  const zoomLabel = h('span', {class:'map-zoom-label num'}, '100%');

  function viewportSize() {
    const rect = canvas.getBoundingClientRect?.();
    return {
      cw: canvas.clientWidth || rect?.width || 0,
      ch: canvas.clientHeight || rect?.height || 0,
    };
  }

  function computeFitBox() {
    const {cw, ch} = viewportSize();
    if (cw <= 0 || ch <= 0) return {x:0, y:0, w:naturalW, h:naturalH};
    const scale = Math.min(cw / naturalW, ch / naturalH);
    const fitW = cw / scale, fitH = ch / scale;
    return {
      x: (naturalW - fitW) / 2,
      y: (naturalH - fitH) / 2,
      w: fitW,
      h: fitH,
    };
  }

  function syncViewBox() {
    if (!activeSvg) return;
    activeSvg.setAttribute('viewBox', `${vb.x.toFixed(1)} ${vb.y.toFixed(1)} ${vb.w.toFixed(1)} ${vb.h.toFixed(1)}`);
    const pct = isFitted ? 100 : Math.round((fitBox.w / Math.max(1, vb.w)) * 100);
    zoomLabel.textContent = `${pct}%`;
  }

  function resetView() {
    fitBox = computeFitBox();
    vb = {...fitBox};
    isFitted = true;
    syncViewBox();
  }

  function zoomBy(factor, cxRatio = 0.5, cyRatio = 0.5) {
    const minW = Math.min(fitBox.w, naturalW) * 0.15;
    const maxW = Math.max(fitBox.w, naturalW) * 2.5;
    const nextW = Math.max(minW, Math.min(maxW, vb.w * factor));
    const scale = nextW / vb.w;
    const nextH = vb.h * scale;
    vb.x += (vb.w - nextW) * cxRatio;
    vb.y += (vb.h - nextH) * cyRatio;
    vb.w = nextW;
    vb.h = nextH;
    isFitted = false;
    syncViewBox();
  }

  function setFullscreen(value) {
    fullscreen = Boolean(value);
    mem.fullscreen = fullscreen;
    setClass(root, 'is-fullscreen', fullscreen);
    fullscreenBtn.setAttribute('aria-pressed', String(fullscreen));
    fullscreenBtn.setAttribute('aria-label', fullscreen ? 'Exit fullscreen map' : 'Expand map fullscreen');
    fullscreenBtn.setAttribute('title', fullscreen ? 'Exit fullscreen' : 'Fullscreen');
    fullscreenBtn.textContent = fullscreen ? 'Exit fullscreen' : 'Fullscreen';
  }

  root.setFullscreen = setFullscreen;
  root.isFullscreen = () => fullscreen;

  const mode = h('button', {
    type:'button',
    class:'btn small map-mode-btn',
    'aria-pressed': String(all),
    onclick: () => {
      all = !all;
      mem.all = all;
      mode.textContent = all ? 'Main line' : 'Show all';
      mode.setAttribute('aria-pressed', String(all));
      draw();
    },
  }, all ? 'Main line' : 'Show all');

  const collapse = h('button', {
    type:'button',
    class:'btn small map-collapsed',
    'aria-pressed': String(expandedFold),
    onclick: () => {
      expandedFold = !expandedFold;
      mem.expandedFold = expandedFold;
      collapse.setAttribute('aria-pressed', String(expandedFold));
      draw();
    },
  }, `${count} rejected / parked / superseded`);

  const modeGroup = h('div', {class:'map-control-group'}, mode, collapse);
  const filterGroup = h('div', {class:'map-control-group map-filter-group'});
  for (const st of states) {
    const on = enabled.has(st);
    const btn = h('button', {
      type:'button',
      class:`btn small map-filter map-status-${st}`,
      'aria-pressed': String(on),
      onclick: () => {
        enabled.has(st) ? enabled.delete(st) : enabled.add(st);
        btn.setAttribute('aria-pressed', String(enabled.has(st)));
        draw();
      },
    }, h('span', {class:`map-dot map-status-${st}`, 'aria-hidden':'true'}), st);
    filterGroup.append(btn);
  }

  fullscreenBtn = h('button', {
    type:'button',
    class:'btn small map-fullscreen-btn',
    'aria-pressed': String(fullscreen),
    'aria-label': fullscreen ? 'Exit fullscreen map' : 'Expand map fullscreen',
    title: fullscreen ? 'Exit fullscreen' : 'Fullscreen',
    onclick: () => setFullscreen(!fullscreen),
  }, fullscreen ? 'Exit fullscreen' : 'Fullscreen');
  setClass(root, 'is-fullscreen', fullscreen);

  const viewportGroup = h('div', {class:'map-control-group map-viewport-tools'},
    h('button', {type:'button', class:'btn small', 'aria-label':'Zoom out', title:'Zoom out', onclick: () => zoomBy(1.22)}, '−'),
    zoomLabel,
    h('button', {type:'button', class:'btn small', 'aria-label':'Zoom in', title:'Zoom in', onclick: () => zoomBy(0.82)}, '+'),
    h('button', {type:'button', class:'btn small', title:'Fit graph to view', onclick: resetView}, 'Fit'),
    fullscreenBtn,
    h('button', {type:'button', class:'btn small ghost', onclick: async () => {
      try {
        if (onCopyMermaid) await onCopyMermaid(mapData.mermaid || '');
        else await navigator.clipboard.writeText(mapData.mermaid || '');
        message.textContent = 'Mermaid copied.';
        onToast?.('Mermaid 已复制');
      } catch {
        message.textContent = 'Clipboard unavailable. Copy the Mermaid text below.';
        message.append(h('pre', null, mapData.mermaid || ''));
      }
    }}, 'Copy mermaid'),
  );
  controls.append(modeGroup, filterGroup, viewportGroup);

  const nodeEls = new Map();
  const edgeEls = [];

  function applyFocus() {
    if (!activeSvg) return;
    const focusId = hoveredId || selectedId;
    setClass(activeSvg, 'has-focus', Boolean(focusId));
    const neighbors = new Set();
    if (focusId) neighbors.add(focusId);
    for (const item of edgeEls) {
      const hit = Boolean(focusId && (item.src === focusId || item.dst === focusId));
      if (hit) { neighbors.add(item.src); neighbors.add(item.dst); }
      for (const el of item.els) setClass(el, 'is-neighbor', hit);
    }
    for (const [id, el] of nodeEls) {
      setClass(el, 'is-neighbor', neighbors.has(id));
      setClass(el, 'is-selected', id === selectedId);
    }
  }

  function jumpTo(id) {
    const target = nodes.find(n => n.node_id === id);
    if (!target) {
      show(null);
      detail.append(h('p', {class:'muted small'}, `${id} is outside this map's round filter. Open the full topic map to inspect it.`));
      return;
    }
    enabled.add(status(target));
    for (const btn of filterGroup.children) {
      if (btn.classList?.contains(`map-status-${status(target)}`)
          || (btn.getAttribute('class') || '').split(' ').includes(`map-status-${status(target)}`)) {
        btn.setAttribute('aria-pressed', 'true');
      }
    }
    // Show all also reveals non-main-line nodes and any nested or folded parent.
    all = true;
    mem.all = true;
    mode.textContent = 'Main line';
    mode.setAttribute('aria-pressed', 'true');
    draw();
    show(target);
    nodeEls.get(id)?.focus?.();
    detail.scrollIntoView?.({block:'nearest'});
  }

  const nodeChip = id => h('button', {type:'button', class:'chip map-node-chip', onclick:() => jumpTo(id)}, id);
  const notices = h('div', {class:'map-diagnostics'});
  for (const warning of diagnostics.warnings || []) {
    notices.append(h('div', {class:'map-warning-bar', role:'status'},
      h('span', null, warning.message),
      h('span', {class:'chips'}, (warning.nodeIds || []).map(nodeChip)),
    ));
  }
  for (const reminder of diagnostics.reminders || []) {
    notices.append(h('div', {class:'map-pending-note small', role:'note'},
      h('span', null, reminder.message),
      h('span', {class:'chips'}, (reminder.nodeIds || []).map(nodeChip)),
    ));
  }

  function show(n) {
    selectedId = n ? n.node_id : null;
    mem.selectedId = selectedId;
    clear(detail);
    applyFocus();
    if (!n) return;
    const st = status(n);
    const reason = n.statusReason;
    const decision = String(reason || '').match(/(\d+)$/);
    const closeBtn = h('button', {
      type:'button',
      class:'btn small ghost map-detail-close',
      'aria-label':'Close node details',
      onclick: () => show(null),
    }, '×');

    const head = h('header', {class:'map-detail-head'},
      h('div', {class:'map-detail-title'},
        h('h3', {class:'num'}, n.node_id),
        chip(n.kind),
        chip(st, st === 'ruled' || st === 'supported' ? 'ok' : st === 'rejected' ? 'bad' : st === 'unconfirmed' || st === 'parked' ? 'warn' : st === 'open' ? 'info' : 'muted'),
      ),
      closeBtn,
    );

    const decisionLink = decision
      ? h('a', {
          class:'chip',
          href: `#/p/${enc(project)}/decision/${Number(decision[1])}`,
          onclick: onPeek ? e => { e.preventDefault(); onPeek({kind:'decision', number:Number(decision[1]), label:`Decision #${Number(decision[1])}`}); } : null,
        }, `Decision #${Number(decision[1])}`)
      : null;

    const statusLine = h('p', {class:'map-detail-reason muted small'},
      mdInline(n.statusReasonHtml,reason || 'Own status'),
      decisionLink ? ' · ' : null,
      decisionLink,
    );

    const childrenCount = nodes.filter(child => child.parent_node === n.node_id).length;
    const childBtn = childrenCount
      ? h('button', {
          type:'button',
          class:'btn small',
          onclick: () => {
            expanded.has(n.node_id) ? expanded.delete(n.node_id) : expanded.add(n.node_id);
            draw();
            show(n);
          },
        }, expanded.has(n.node_id) ? 'Collapse children' : 'Expand children')
      : null;

    const evidenceItems = (n.evidence || []).map(ev => {
      const doc = docs.find(d => Number(d.seq) === Number(ev.seq));
      const seqLabel = String(ev.seq).padStart(2, '0');
      const label = ev.section ? `${seqLabel} §${ev.section}` : seqLabel;
      const href = `#/p/${enc(project)}/discuss-doc/${enc(doc?.doc_id || '')}${ev.section ? `?section=${enc(ev.section)}` : ''}`;
      if (!doc) return h('li', null, h('span', {class:'chip', 'data-tone':'muted'}, mathNodes(label)));
      return h('li', null,
        h('a', {
          class:'chip map-evidence-chip',
          href,
          onclick: onPeek ? e => {
            e.preventDefault();
            onPeek({kind:'doc', docId:doc.doc_id, section:ev.section || '', label, href});
          } : null,
        }, mathNodes(label)),
      );
    });

    const historyItems = (mapData.changes || [])
      .filter(c => c.target === n.node_id || c.target?.split(':').includes(n.node_id))
      .map(c => h('li', null, `Round ${c.round_no}: ${c.op} · ${c.actor || c.actor_type || ''}`));

    const connections = h('div', {class:'map-detail-block map-connections'}, h('h4', null, 'Connections'));
    for (const [label, direction, other] of [['Incoming', 'dst', 'src'], ['Outgoing', 'src', 'dst']]) {
      const linked = edges.filter(e => e.removed_round == null && e[direction] === n.node_id);
      connections.append(h('h5', null, label), linked.length
        ? h('ul', null, linked.map(e => {
          const neighbor = nodes.find(item => item.node_id === e[other]);
          const flags = diagnostics.nodeFlags?.[e[other]];
          const reason = e.src === e.dst ? 'self-loop; does not count toward connectivity'
            : flags?.activeMainLine === false || (neighbor && (!neighbor.main_line || folded.has(status(neighbor))))
              ? 'non-main-line or terminal/folded; does not count toward active main-line connectivity'
              : !neighbor ? 'outside this round filter; open the full topic map' : '';
          return h('li', null, `${e.rel} `, nodeChip(e[other]), reason ? h('span', {class:'muted small'}, ` · ${reason}`) : null);
        }))
        : h('p', {class:'muted small'}, 'None'));
    }
    const gaps = h('div', {class:'map-detail-block map-missing-links'});
    for (const [key, html, label] of [
      ['missing_upstream', 'missingUpstreamHtml', 'Missing upstream'],
      ['missing_downstream', 'missingDownstreamHtml', 'Missing downstream'],
      ['needs_next', 'needsNextHtml', 'Needs next'],
    ]) {
      if (n[key]) gaps.append(h('h4', null, label), mdBlock(n[html], n[key]));
    }
    if (diagnostics.nodeFlags?.[n.node_id]?.unlinked) {
      gaps.append(h('p', {class:'map-warning-bar'}, '未连接：link this node to the active main line or declare missing upstream / downstream.'));
    }
    const error = h('p', {class:'map-form-error', role:'alert'});

    function foldForm(title, fields, action, openByDefault = false) {
      const inputs = Object.entries(fields).map(([name, type]) => [
        name,
        type === 'select'
          ? h('select', {name, 'aria-label':name}, ['ruled', 'rejected', 'parked'].map(v => h('option', {value:v}, v)))
          : h(type, {name, 'aria-label':name, required:true, placeholder:`Enter ${name}…`}),
      ]);
      const formEl = h('form', {
        class:'map-node-form',
        onsubmit: async e => {
          e.preventDefault();
          try {
            error.textContent = '';
            const payload = Object.fromEntries(inputs.map(([key, input]) => [key, input.value || (key === 'effect' ? 'ruled' : '')]));
            await write(`topics/${enc(topicId)}/map/${enc(n.node_id)}/${action}`, payload);
            onToast?.(action === 'rule' ? `已对 ${n.node_id} 记录裁定` : `已评论节点 ${n.node_id}`);
            await reload?.();
          } catch (err) {
            error.textContent = err.message || String(err);
          }
        },
      },
      inputs.map(([name, input]) => h('label', {class:'field'}, h('span', null, name), input)),
      h('button', {class:'btn primary small', type:'submit'}, title));
      return h('details', {class:'map-form-fold', open: openByDefault ? true : null},
        h('summary', null, title),
        formEl,
      );
    }

    detail.append(
      ...[
        head,
        n.statementHtml == null
          ? h('p', {class:'discussion-verbatim map-detail-statement'}, mathNodes(n.statement))
          : prose(n.statementHtml, 'discuss-md map-detail-statement'),
        statusLine,
        connections,
        gaps,
        childBtn ? h('div', {class:'map-detail-actions'}, childBtn) : null,
        h('div', {class:'map-detail-block'},
          h('h4', null, 'Evidence'),
          evidenceItems.length ? h('ul', {class:'chips map-evidence-list'}, evidenceItems) : h('p', {class:'muted small'}, '无关联证据引用。'),
        ),
        h('details', {class:'map-form-fold', open: historyItems.length && historyItems.length <= 4 ? true : null},
          h('summary', null, `Change history (${historyItems.length})`),
          historyItems.length ? h('ul', {class:'map-history-list'}, historyItems) : h('p', {class:'muted small'}, '尚无变更记录。'),
        ),
        foldForm('Comment on this node', {body:'textarea'}, 'comment', false),
        foldForm('Rule on this node', {effect:'select', title:'input', decided:'textarea', reason:'textarea'}, 'rule', false),
        error,
      ].filter(Boolean),
    );
    renderMath(detail);
  }

  function draw() {
    clear(canvas);
    nodeEls.clear();
    edgeEls.length = 0;
    const visible = nodes.filter(n => enabled.has(status(n)) && (all || ((!folded.has(status(n)) || expandedFold) && (!n.parent_node ? !!n.main_line : expanded.has(n.parent_node)))));
    const layout = layoutMap(visible, edges), byId = new Map(layout.map(n => [n.node_id, n]));
    naturalW = Math.max(640, ...layout.map(n => n.x + NODE_W + 28));
    naturalH = Math.max(220, ...layout.map(n => n.y + NODE_H + 28));
    fitBox = computeFitBox();
    vb = {...fitBox};
    isFitted = true;

    const svg = s('svg', {
      class:'map-svg',
      viewBox: `0 0 ${naturalW} ${naturalH}`,
      preserveAspectRatio:'xMidYMid meet',
      role:'group',
      'aria-label':'Main-Line Map',
    });
    activeSvg = svg;

    for (const e of edges) {
      const a = byId.get(e.src), b = byId.get(e.dst);
      if (!a || !b || e.removed_round != null || e.src === e.dst) continue;
      const x = a.x + NODE_W, y = a.y + NODE_H / 2, tx = b.x, ty = b.y + NODE_H / 2, m = (x + tx) / 2;
      const t = y === ty ? 0.5 : 0.34, u = 1 - t;
      const lx = u * u * u * x + 3 * u * u * t * m + 3 * u * t * t * m + t * t * t * tx;
      const ly = y + (3 * t * t - 2 * t * t * t) * (ty - y) - 9;
      const pathEl = s('path', {class:`map-edge map-rel-${e.rel}`, d:`M ${x} ${y} C ${m} ${y}, ${m} ${ty}, ${tx} ${ty}`});
      const arrowEl = s('path', {class:'map-arrow', d:`M ${tx - 8} ${ty - 5} L ${tx} ${ty} L ${tx - 8} ${ty + 5}`});
      const labelEl = s('text', {class:'map-edge-label', x:lx, y:ly}, e.rel);
      svg.append(pathEl, arrowEl, labelEl);
      edgeEls.push({src:e.src, dst:e.dst, els:[pathEl, arrowEl, labelEl]});
    }

    for (const n of layout) {
      const st = status(n);
      const flags = diagnostics.nodeFlags?.[n.node_id] || {};
      const group = s('g', {
        class:`map-node map-status-${st}${flags.unlinked ? ' is-unlinked' : ''}${flags.pending ? ' is-pending-links' : ''}`,
        tabindex: 0,
        role:'button',
        'aria-label':`${n.node_id}: ${n.statement}`,
        'data-node-id': n.node_id,
      });
      group.addEventListener('click', () => show(n));
      group.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); show(n); } });
      group.addEventListener('pointerenter', () => { hoveredId = n.node_id; applyFocus(); });
      group.addEventListener('pointerleave', () => { if (hoveredId === n.node_id) { hoveredId = null; applyFocus(); } });

      // Single <rect> per node keeps SVG geometry clean and box-checkable.
      group.append(
        s('rect', {class:'map-node-card', x:n.x, y:n.y, width:NODE_W, height:NODE_H, rx:10}),
        s('line', {class:'map-node-accent', x1:n.x + 2, y1:n.y + 8, x2:n.x + 2, y2:n.y + NODE_H - 8}),
        s('title', null, n.statement),
        s('text', {class:'map-node-meta', x:n.x + 14, y:n.y + 23}, `${n.node_id} · ${n.kind} · ${st}`),
      );
      const bodyText = s('text', {class:'map-node-body', x:n.x + 14, y:n.y + 46});
      const lines = wrapStatement(n.statement, 24, 3);
      for (let i = 0; i < lines.length; i++) {
        bodyText.append(s('tspan', {x:n.x + 14, dy: i ? 18 : 0}, lines[i]));
      }
      group.append(bodyText);
      if (flags.unlinked || flags.pending) {
        const label = flags.pending
          ? flags.missingUpstream && flags.missingDownstream ? '缺前后置' : flags.missingUpstream ? '缺前序' : '缺后续'
          : '未连接';
        group.append(s('text', {class:'map-link-badge', x:n.x + NODE_W - 12, y:n.y + NODE_H - 8, 'text-anchor':'end'}, label));
      }

      const childCount = nodes.filter(c => c.parent_node === n.node_id).length;
      if (childCount > 0) {
        const isExp = expanded.has(n.node_id);
        const badge = s('g', {
          class:'map-child-badge',
          role:'button',
          'aria-label': isExp ? `Collapse ${childCount} children` : `Expand ${childCount} children`,
        },
        s('circle', {cx:n.x + NODE_W - 18, cy:n.y + 18, r:11}),
        s('text', {x:n.x + NODE_W - 18, y:n.y + 22}, isExp ? `−${childCount}` : `+${childCount}`));
        badge.addEventListener('click', e => {
          e.stopPropagation?.();
          expanded.has(n.node_id) ? expanded.delete(n.node_id) : expanded.add(n.node_id);
          draw();
          if (selectedId === n.node_id) show(n);
        });
        group.append(badge);
      }
      svg.append(group);
      nodeEls.set(n.node_id, group);
    }

    // Pure-SVG drag pan and modifier-wheel zoom (zero inline styles).
    let panning = false, pointerId = null, captured = false;
    let startX = 0, startY = 0, origX = 0, origY = 0;
    svg.addEventListener('pointerdown', e => {
      if (e.target && e.target !== svg) return;
      panning = true;
      pointerId = e.pointerId;
      startX = e.clientX || 0;
      startY = e.clientY || 0;
      origX = vb.x;
      origY = vb.y;
      svg.setPointerCapture?.(pointerId);
      captured = typeof svg.setPointerCapture === 'function'
        && (typeof svg.hasPointerCapture !== 'function' || svg.hasPointerCapture(pointerId));
      setClass(canvas, 'is-panning', true);
    });
    svg.addEventListener('pointermove', e => {
      if (!panning || (pointerId != null && e.pointerId !== pointerId)) return;
      const rect = canvas.getBoundingClientRect?.();
      const scaleX = rect && rect.width ? vb.w / rect.width : 1;
      const scaleY = rect && rect.height ? vb.h / rect.height : 1;
      const dx = (e.clientX || 0) - startX, dy = (e.clientY || 0) - startY;
      if (dx || dy) isFitted = false;
      vb.x = origX - dx * scaleX;
      vb.y = origY - dy * scaleY;
      syncViewBox();
    });
    const endPan = e => {
      if (!panning || (e?.pointerId != null && pointerId != null && e.pointerId !== pointerId)) return;
      const activePointer = pointerId;
      panning = false;
      pointerId = null;
      setClass(canvas, 'is-panning', false);
      if (captured && e?.type !== 'lostpointercapture'
          && (typeof svg.hasPointerCapture !== 'function' || svg.hasPointerCapture(activePointer))) {
        svg.releasePointerCapture?.(activePointer);
      }
      captured = false;
    };
    svg.addEventListener('pointerup', endPan);
    svg.addEventListener('pointercancel', endPan);
    svg.addEventListener('lostpointercapture', e => endPan(e));
    svg.addEventListener('pointerleave', e => { if (!captured) endPan(e); });
    svg.addEventListener('wheel', e => {
      if (!fullscreen && !e.ctrlKey && !e.metaKey) return;
      e.preventDefault();
      const rect = canvas.getBoundingClientRect?.();
      const rx = rect && rect.width ? Math.max(0, Math.min(1, ((e.clientX || 0) - rect.left) / rect.width)) : 0.5;
      const ry = rect && rect.height ? Math.max(0, Math.min(1, ((e.clientY || 0) - rect.top) / rect.height)) : 0.5;
      zoomBy((e.deltaY || 0) > 0 ? 1.12 : 0.89, rx, ry);
    });

    canvas.append(svg);
    resetView();
    applyFocus();
  }

  root.append(controls, message, notices, h('div', {class:'map-workspace'}, canvas, detail));
  draw();
  if (selectedId) {
    const existing = nodes.find(n => n.node_id === selectedId);
    if (existing) show(existing);
  }

  let resizeObserver = null, disconnectObserver = null;
  root.destroy = () => {
    resizeObserver?.disconnect();
    disconnectObserver?.disconnect();
  };
  if (typeof ResizeObserver === 'function') {
    resizeObserver = new ResizeObserver(() => {
      const {cw, ch} = viewportSize();
      if (cw <= 0 || ch <= 0) return;
      const previousFitW = fitBox.w;
      const centerX = vb.x + vb.w / 2, centerY = vb.y + vb.h / 2;
      const zoom = previousFitW / Math.max(1, vb.w);
      fitBox = computeFitBox();
      if (isFitted) {
        vb = {...fitBox};
      } else {
        vb.w = fitBox.w / zoom;
        vb.h = vb.w * (fitBox.h / fitBox.w);
        vb.x = centerX - vb.w / 2;
        vb.y = centerY - vb.h / 2;
      }
      syncViewBox();
    });
    resizeObserver.observe(canvas);
  }
  if (typeof MutationObserver === 'function' && document.body) {
    disconnectObserver = new MutationObserver(() => {
      if (!root.isConnected) root.destroy();
    });
    disconnectObserver.observe(document.body, {childList:true, subtree:true});
  }
  return root;
}

export function renderMapDiff(changes=[]) {
  if(!changes.length)return null;
  const added=changes.filter(c=>c.op==='add').length, links=changes.filter(c=>c.op==='link').length;
  const statuses=changes.filter(c=>c.op==='rule'||(c.op==='set'&&c.before?.own_status!==c.after?.own_status)).length;
  return h('details',{class:'map-diff'},
    h('summary',null,`+${added} nodes, +${links} edges, ${statuses} status changes`),
    h('ul',null,changes.map(c=>h('li',null,`${c.op} ${c.target}`,c.after?.statement?[': ',mdInline(c.after.statementHtml,c.after.statement)]:null))),
  );
}
