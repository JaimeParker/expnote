// Shared document-page hierarchy (Track T5). See the contract notes at the
// head of each class. Leaves are wired by Track T6; this module must not
// import pages.js/discussions.js.
//
//   DocPage -> VersionedDocPage -> AnnotatableDocPage
//
// ctx: router context {project, arg, kind, params.get(), api(path, params?,
// options?) -> envelope (.data payload), invalidateProject?, onToast?}.
// env: fetched payload; Overview payloads carry the annotation block at
// env.annotation, methodology payloads are the block (annotationOf hides it).
import { h, prose, clear, store, invalidateProject } from '/research/ui.js';
import { annotate } from '/research/annotator.js';
import { diffView, versionSeqOf } from '/research/diff-view.js';
import { fetchJson } from '/research/request.js';
import { t, bind } from '/research/i18n-research.js';

const enc = encodeURIComponent;
function bindText(el, key, params) {
  bind(el, 'text', () => t(key, typeof params === 'function' ? params() : params));
  return el;
}
function appendNodes(parent, value) {
  if (!value) return;
  for (const node of Array.isArray(value) ? value : [value]) {
    if (node) parent.append(node);
  }
}
export function findById(root, id) {
  if (!root || id === null || id === undefined) return null;
  const stack = [root];
  while (stack.length) {
    const node = stack.pop();
    if (node.nodeType === 1 && (node.getAttribute?.('id') === String(id) || node.id === String(id))) return node;
    for (const child of node.childNodes || []) stack.push(child);
  }
  return null;
}
export function annotationOf(env) {
  if (!env) return {};
  return env.annotation || env;
}
// Resolve a ?ann= reference (canonical address, in-scope label, or legacy
// internal id) against payload rows. Rows carry id (internal, DOM id),
// address (canonical), label (in-scope display), legacyId (= id).
export function resolveAnnotationRow(rows, ref) {
  const list = rows || [];
  const wanted = String(ref ?? '');
  if (!wanted) return null;
  let hit = list.find(a => a.address === wanted || a.label === wanted || a.id === wanted || a.legacyId === wanted);
  if (hit) return hit;
  if (/^ANN-\d+$/.test(wanted)) {
    const suffix = list.filter(a => String(a.address || '').endsWith(`/${wanted}`));
    if (suffix.length === 1) hit = suffix[0];
  }
  return hit || null;
}
export function writeToken() {
  try {
    const meta = document.querySelector('meta[name="expnote-token"]');
    const value = meta?.content || meta?.getAttribute?.('content');
    if (value) return value;
    const legacy = document.querySelector('meta[name="expnote-write-token"]');
    return legacy?.content || legacy?.getAttribute?.('content') || '';
  } catch { return ''; }
}
// makeWrite(ctx, base) -> async write(path, body, method='POST').
// `base` is the API base without the /api/research prefix and without a
// trailing slash, e.g. `/projects/{p}/discussions`. Sends the write-token
// header exactly like discussions.js write(), and on a successful non-dry-run
// write invalidates the project's cached data. Reloading (with cacheMode
// 'bypass') is the caller's reload fn (AnnotatableDocPage.reload), because
// the annotator's save flow already calls reload() after write() — reloading
// inside write() would fetch twice.
export function makeWrite(ctx, base) {
  const root = String(typeof base === 'function' ? base(ctx) : base).replace(/\/$/, '');
  return async (path, body, method = 'POST') => {
    const { response, body: result } = await fetchJson(`/api/research${root}/${String(path).replace(/^\//, '')}`, {
      method,
      headers: { 'Content-Type': 'application/json', 'X-Expnote-Token': writeToken() },
      body: JSON.stringify(body),
    });
    if (!response.ok || result === null) {
      const error = new Error(result?.error?.message || (result === null ? t('disc.error.serverWithoutJson', { status: response.status }) : t('disc.error.writeFailed')));
      error.code = result?.error?.code || null;
      error.ui = result?.error?.ui || null;
      error.remediation = result?.error?.remediation || '';
      error.details = result?.error?.details || {};
      error.status = response.status;
      throw error;
    }
    if (body?.dryRun !== true) await invalidateProject(ctx);
    return result;
  };
}

export class DocPage {
  // opts (all optional, subclass methods win): {node, onToast, fetchPath,
  // fetchParams, pageClass, proseClass, outlineStoreKey}
  constructor(ctx, opts = {}) {
    this.ctx = ctx;
    this.opts = opts;
    this.node = opts.node || h('div', { class: 'page doc-page' });
    this.generation = 0;
    this.destroyed = false;
    this.env = null;
    this.titleText = '';
    this._observers = new Set();
    this._removalObserver = null;
    this._outlineItems = [];
    this._reader = null;
    this._content = null;
  }
  // --- hooks subclasses override -------------------------------------------
  async fetch(cacheMode) { // eslint-disable-line no-unused-vars
    const path = typeof this.fetchPath === 'function' ? this.fetchPath() : this.opts.fetchPath;
    if (!path) throw new Error('DocPage.fetch: subclass must override fetch() or fetchPath()');
    const params = typeof this.fetchParams === 'function' ? this.fetchParams() : (this.opts.fetchParams || {});
    const res = await this.ctx.api(path, params, { cacheMode });
    return res?.data ?? res;
  }
  header(env) { return null; } // eslint-disable-line no-unused-vars
  extraPanels(env, slots) { return null; } // eslint-disable-line no-unused-vars
  placeCards(env, content) { return null; } // eslint-disable-line no-unused-vars
  mount(env, content, token) { return null; } // eslint-disable-line no-unused-vars
  afterMount(env, content) { return null; } // eslint-disable-line no-unused-vars
  versionToolbar(env) { return null; } // eslint-disable-line no-unused-vars
  pageClass(env) { return this.opts.pageClass || this.constructor.pageClass || ''; } // eslint-disable-line no-unused-vars
  proseClass(env) { return this.opts.proseClass || this.constructor.proseClass || ''; } // eslint-disable-line no-unused-vars
  htmlOf(env) { return env?.html ?? env?.data?.html ?? ''; }
  titleOf(env) { return env?.title || env?.doc?.title || ''; }
  anchorLayoutOf(env) { const a = annotationOf(env); return env?.anchorLayout ?? a.anchorLayout ?? 0; }
  hereHref(env) { return this.opts.hereHref || '#'; } // eslint-disable-line no-unused-vars
  outlineStoreKey() {
    if (typeof this.opts.outlineStoreKey === 'function') return this.opts.outlineStoreKey();
    if (this.opts.outlineStoreKey) return this.opts.outlineStoreKey;
    if (this.constructor.outlineStoreKey) return this.constructor.outlineStoreKey;
    const kind = this.constructor.docKind || this.constructor.name.replace(/DocPage$/, '').toLowerCase() || 'doc';
    return `doc.outlineHidden.${kind}`;
  }
  outlineToggleEnabled(env) { return true; } // eslint-disable-line no-unused-vars
  notify(msg, opts2) {
    const fn = this.opts.onToast || this.ctx?.onToast;
    if (typeof fn === 'function') fn(msg, opts2);
    this.lastToast = msg;
  }
  // --- lifecycle ------------------------------------------------------------
  async load({ cacheMode = 'miss' } = {}) {
    if (this.destroyed) return null;
    const token = ++this.generation;
    this._cleanupObservers();
    const env = await this.fetch(cacheMode);
    if (token !== this.generation || this.destroyed) return null; // stale load: discard
    this.env = env;
    this.titleText = this.titleOf(env);
    await this.render(env, token);
    return env;
  }
  reload() { return this.load({ cacheMode: 'bypass' }); }
  async start() { await this.load(); return { node: this.node, title: this.titleText, page: this }; }
  destroy() {
    if (this.destroyed) return;
    this.destroyed = true;
    this.generation++;
    this._cleanupObservers();
  }
  unmount() { this.destroy(); }
  _cleanupObservers() {
    for (const obs of this._observers) { try { obs.disconnect(); } catch { /* already gone */ } }
    this._observers.clear();
    this._removalObserver?.disconnect?.();
    this._removalObserver = null;
  }
  _track(observer) { this._observers.add(observer); return observer; }
  // Outline entries from the mounted prose. Headings keep their server id;
  // missing ids get `doc-h-{n}` names that cannot collide with existing ids
  // on the page or with each other.
  outlineOf(content) {
    const items = [];
    if (!content?.querySelectorAll) return items;
    const used = new Set();
    const collect = (root) => {
      if (!root) return;
      if (root.nodeType === 1 && root.getAttribute?.('id')) used.add(root.getAttribute('id'));
      for (const child of root.childNodes || []) collect(child);
    };
    collect(content);
    collect(this.node);
    let n = 0;
    for (const el of content.querySelectorAll('h2, h3')) {
      const existing = el.id || el.getAttribute?.('id');
      if (existing) el.id = existing;
      if (!existing) {
        let candidate;
        do { candidate = `doc-h-${++n}`; } while (used.has(candidate));
        el.id = candidate;
        el.setAttribute?.('id', candidate);
      }
      used.add(el.id);
      items.push({ id: el.id, text: el.textContent, level: String(el.tagName).toUpperCase() === 'H3' ? 3 : 2, el });
    }
    this._outlineItems = items;
    return items;
  }
  outlineLinks(items, href) {
    return h('ul', { class: 'outline' }, items.map(o =>
      h('li', { 'data-level': o.level }, h('a', { href, 'data-target': o.id, onclick: (e) => { e.preventDefault(); o.el.scrollIntoView?.({ behavior: 'smooth', block: 'start' }); } }, o.text))));
  }
  wireOutline(items, sideNav) {
    if (typeof IntersectionObserver !== 'function' || !items.length || !sideNav?.querySelectorAll) return null;
    const links = new Map();
    for (const a of sideNav.querySelectorAll('a')) links.set(a.getAttribute('data-target'), a);
    const visible = new Set();
    const observer = new IntersectionObserver((entries) => {
      for (const entry of entries) (entry.isIntersecting ? visible.add(entry.target.id) : visible.delete(entry.target.id));
      const first = items.find(o => visible.has(o.id));
      if (!first) return;
      for (const [id, a] of links) (id === first.id ? a.setAttribute('aria-current', 'location') : a.removeAttribute('aria-current'));
    }, { rootMargin: '-72px 0px -65% 0px' });
    for (const o of items) observer.observe(o.el);
    return this._track(observer);
  }
  async render(env, token) {
    this._cleanupObservers();
    clear(this.node);
    if (this.pageClass(env)) this.node.setAttribute('class', `page doc-page ${this.pageClass(env)}`.trim());
    appendNodes(this.node, await this.header(env));
    appendNodes(this.node, await this.versionToolbar(env));
    // Exactly one prose() mount per load: chunked KaTeX sees a single tree.
    const content = prose(this.htmlOf(env), this.proseClass(env));
    this._content = content;
    const layout = this.anchorLayoutOf(env);
    if (layout) { content.setAttribute?.('data-anchor-layout', String(layout)); if (content.dataset) content.dataset.anchorLayout = String(layout); }
    const items = this.outlineOf(content);
    const topCards = await this.placeCards(env, content);
    const here = this.hereHref(env);
    const key = this.outlineStoreKey();
    let outlineHidden = items.length ? Boolean(store.get(key, false)) : false;
    const sideOutline = items.length
      ? h('nav', { class: 'outline-side' }, bindText(h('h2', null), 'core.doc.contents'), this.outlineLinks(items, here))
      : h('div', { class: 'outline-side' });
    bind(sideOutline, 'aria-label', () => t('core.doc.contentsAria'));
    const foldOutline = items.length
      ? h('details', { class: 'outline-fold' }, bindText(h('summary', null), 'core.doc.contents'), ' ', h('span', { class: 'count' }, String(items.length)), this.outlineLinks(items, here))
      : null;
    const main = h('article', { class: 'discussion-main doc-main' }, foldOutline, topCards || null, content);
    const reader = h('div', { class: `discussion-reader doc-reader${outlineHidden ? ' is-outline-hidden' : ''}` }, sideOutline, main);
    this._reader = reader;
    this._main = main;
    let outlineToggle = null;
    if (items.length && this.outlineToggleEnabled(env)) {
      outlineToggle = h('button', {
        type: 'button', class: 'btn small ghost doc-outline-toggle', 'aria-pressed': String(!outlineHidden),
        onclick: () => {
          outlineHidden = !outlineHidden;
          store.set(key, outlineHidden);
          reader.setAttribute('class', `discussion-reader doc-reader${outlineHidden ? ' is-outline-hidden' : ''}`);
          outlineToggle.setAttribute('aria-pressed', String(!outlineHidden));
          outlineToggle.textContent = t(outlineHidden ? 'core.doc.showContents' : 'core.doc.hideContents');
        },
      }, t(outlineHidden ? 'core.doc.showContents' : 'core.doc.hideContents'));
      bind(outlineToggle, 'text', () => t(outlineHidden ? 'core.doc.showContents' : 'core.doc.hideContents'));
      reader.insertBefore ? reader.insertBefore(outlineToggle, reader.firstChild) : main.append(outlineToggle);
    }
    this.node.append(reader);
    appendNodes(this.node, await this.extraPanels(env, { content, reader, main, node: this.node }));
    if (items.length) this.wireOutline(items, sideOutline);
    if (typeof MutationObserver === 'function' && document.body) {
      this._removalObserver = new MutationObserver(() => { if (!this.node.isConnected) this._cleanupObservers(); });
      try { this._removalObserver.observe(document.body, { childList: true, subtree: true }); this._track(this._removalObserver); } catch { this._removalObserver = null; }
    }
    if (token !== this.generation || this.destroyed) return;
    await this.afterMount(env, content);
    await this.mount(env, content, token);
  }
}

export class VersionedDocPage extends DocPage {
  annotationOf(env) { return annotationOf(env); }
  versionsOf(env) {
    const ann = this.annotationOf(env);
    return ann.versions || env?.versions || [];
  }
  versionSeqOfEnv(env) {
    const ann = this.annotationOf(env);
    return ann.versionSeq ?? ann.version_seq ?? env?.versionSeq ?? env?.version_seq ?? null;
  }
  // Is the shown body one of the recorded versions? Absent means the legacy
  // methodology payload, where the shown version is always recorded.
  currentRecordedOf(env) {
    const ann = this.annotationOf(env);
    if (typeof ann.currentRecorded === 'boolean') return ann.currentRecorded;
    return true;
  }
  latestSeqOf(env) {
    const seqs = this.versionsOf(env).map(v => versionSeqOf(v)).filter(s => s !== null && s !== undefined);
    return seqs.length ? seqs[seqs.length - 1] : null;
  }
  // Override point: label for one version row {version_seq}. seq may also be
  // the string 'current' (handled by the selector, not here).
  versionLabel(v, env) {
    const seq = versionSeqOf(v);
    const count = v.annotation_count || 0;
    if (v.source === 'external_edit') return t('core.doc.versionExternal', { seq, count });
    const base = seq === this.versionSeqOfEnv(env)
      ? t('core.doc.versionCurrent', { seq })
      : t('core.doc.versionHistorical', { seq });
    return base + (count ? t('core.doc.versionAnnotations', { count }) : '');
  }
  // Override point: hash href showing version `seq` (number) or the
  // unrecorded current body ('current'). Default: current hash minus its
  // query, plus ?v={seq} (no v for 'current' — the plain page is current).
  hrefForVersion(seq, env) { // eslint-disable-line no-unused-vars
    let base = '';
    try { base = String(globalThis.location?.hash || '').split('?')[0]; } catch { base = ''; }
    if (!base.startsWith('#')) base = '#';
    return seq === 'current' ? base : `${base}?v=${enc(seq)}`;
  }
  // Override point: hash href to one annotation (prefer its own version).
  hrefForAnnotation(ann, env) {
    const seq = ann.version_seq ?? ann.versionSeq ?? this.versionSeqOfEnv(env) ?? 'current';
    let base;
    try { base = String(this.hrefForVersion(seq, env)).split('?')[0]; } catch { base = '#'; }
    const ref = ann.address || ann.label || ann.id;
    return `${base}?ann=${enc(ref)}`;
  }
  // Override point: diff adapter for diff-view.js. Default reproduces the
  // legacy discussions diff when a doc id is known; Overview leaves supply
  // the documents/{kind}/{ident}/diff endpoint instead.
  diffAdapter(env) {
    const ann = this.annotationOf(env);
    const docId = ann.docId || ann.doc_id || env?.doc_id || env?.docId;
    if (!docId) return null;
    return {
      cacheKey: String(docId),
      offerCurrent: this.currentRecordedOf(env) === false,
      currentSha: ann.sha256 || env?.sha256 || '',
      hrefForVersion: (seq) => seq === 'current' ? this.hrefForVersionForDiff('current', env) : this.hrefForVersionForDiff(Number(seq), env),
      fetchDiff: async (from, to) => (await this.ctx.api(`/projects/${enc(this.ctx.project)}/discussions/docs/${enc(docId)}/diff`, { from, to })).data,
    };
  }
  hrefForVersionForDiff(seq, env) { return this.hrefForVersion(seq, env); }
  toolbarExtra(env) { return null; } // eslint-disable-line no-unused-vars
  versionToolbar(env) {
    const ann = this.annotationOf(env);
    const versions = this.versionsOf(env);
    const recorded = this.currentRecordedOf(env);
    if (!versions.length && recorded) return null;
    const shown = this.versionSeqOfEnv(env);
    const wrap = h('div', { class: 'doc-version-toolbar' });
    const entries = versions.map(v => ({ value: String(versionSeqOf(v)), label: () => this.versionLabel(v, env) }));
    if (!recorded) entries.push({ value: 'current', label: () => t('core.doc.currentNotRecorded') });
    const select = h('select', {
      onchange: (e) => {
        const value = e.target.value;
        const href = value === 'current' ? this.hrefForVersion('current', env) : this.hrefForVersion(Number(value), env);
        try { globalThis.location.hash = href; } catch { /* headless */ }
      },
    }, entries.map(entry => {
      const selected = shown !== null && shown !== undefined ? entry.value === String(shown) : entry.value === 'current';
      const opt = h('option', { value: entry.value, ...(selected ? { selected: true } : {}) }, entry.label());
      bind(opt, 'text', entry.label);
      return opt;
    }));
    bind(select, 'aria-label', () => t('core.doc.versionAria'));
    const diffSlot = h('div', { class: 'doc-diff-slot' });
    const diffError = h('p', { class: 'doc-diff-error', role: 'alert' });
    this._diffSlot = diffSlot;
    this._diffError = diffError;
    const toggleDiff = () => {
      const existing = diffSlot.querySelector?.('.discussion-diff');
      if (existing) { existing.destroy?.(); existing.remove(); return; }
      const docLike = {
        versions, versionSeq: shown ?? this.latestSeqOf(env),
        doc_id: ann.docId || ann.doc_id || env?.doc_id, docId: ann.docId || ann.doc_id || env?.doc_id,
        sha256: ann.sha256 || env?.sha256 || '', currentRecorded: recorded,
      };
      const adapter = this.diffAdapter(env);
      diffView(this.ctx, docLike, diffSlot, adapter).catch(e => { diffError.textContent = e.message || String(e); });
    };
    this._toggleDiff = toggleDiff;
    const canDiff = versions.length >= 2 || (!recorded && versions.length >= 1);
    const diffBtn = canDiff ? bindText(h('button', { type: 'button', class: 'btn small', onclick: toggleDiff }), 'core.doc.diffButton') : null;
    const elsewhere = versions.filter(v => versionSeqOf(v) !== shown && v.source !== 'external_edit' && (v.annotation_count || 0) > 0);
    const note = elsewhere.length ? h('p', { class: 'doc-version-notes small muted' },
      bindText(h('span', null), 'core.doc.annotationsStayOnVersion'),
      elsewhere.map((v, i) => {
        const seq = versionSeqOf(v);
        const a = h('a', { href: this.hrefForVersion(seq, env) }, t('core.doc.versionWithAnnotations', { seq, count: v.annotation_count }));
        bind(a, 'text', () => t('core.doc.versionWithAnnotations', { seq, count: v.annotation_count }));
        return [i ? ' · ' : null, a];
      })) : null;
    const extra = this.toolbarExtra(env);
    wrap.append(...[
      h('label', null, bindText(h('span', null), 'core.doc.versionLabel'), select),
      diffBtn,
      extra,
      diffError,
      note,
      diffSlot,
    ].filter(Boolean));
    this._versionWrap = wrap;
    return wrap;
  }
  afterMount(env, content) { // eslint-disable-line no-unused-vars
    if (this.ctx?.params?.get?.('diff') === '1' && this._toggleDiff) this._toggleDiff();
  }
}

export class AnnotatableDocPage extends VersionedDocPage {
  capabilitiesOf(env) {
    const ann = this.annotationOf(env);
    return ann.capabilities || env?.capabilities || {};
  }
  readonlyOf(env) {
    const caps = this.capabilitiesOf(env);
    return caps.annotate === false || caps.readonly === true;
  }
  // --- override points ------------------------------------------------------
  writeBase() { return `/projects/${enc(this.ctx.project)}/discussions`; }
  followupWriteBase() { return `/projects/${enc(this.ctx.project)}/discussions`; }
  createPath(env) { // eslint-disable-line no-unused-vars
    const ann = this.annotationOf(env);
    return `docs/${ann.docId || ann.doc_id}/drafts`;
  }
  createBodyExtra(body, env) { return {}; } // eslint-disable-line no-unused-vars
  annPath(ann, action, env) { return `annotations/${ann.id}${action ? `/${action}` : ''}`; } // eslint-disable-line no-unused-vars
  labelFor(ann, env) { return ann.label || ann.id; } // eslint-disable-line no-unused-vars
  annotatorHrefFor(ref, env) { return null; } // eslint-disable-line no-unused-vars
  annotatorWrite(ann, action, env) { return makeWrite(this.ctx, this.followupWriteBase()); } // eslint-disable-line no-unused-vars
  recordVersionPath(env) { return 'versions'; } // eslint-disable-line no-unused-vars
  recordVersionBody(env) {
    const ann = this.annotationOf(env);
    return { expectedSha256: ann.sha256 || env?.sha256 || undefined };
  }
  makeWrite() { return makeWrite(this.ctx, this.writeBase()); }
  annotatorData(env) {
    const ann = this.annotationOf(env);
    return {
      ...ann,
      annotations: ann.annotations || env?.annotations || [],
      doc_id: ann.docId || ann.doc_id || env?.doc_id || env?.docId || null,
      sha256: ann.sha256 || env?.sha256 || null,
      versionSeq: this.versionSeqOfEnv(env),
      project_id: ann.project_id || env?.project_id || this.ctx.project,
      topic_docs: ann.topic_docs || env?.topic_docs || [],
      activeDraftBatch: ann.activeDraftBatch ?? env?.activeDraftBatch ?? null,
      batchActions: ann.batchActions || env?.batchActions || [],
      batches: ann.batches || env?.batches || [],
      capabilities: this.capabilitiesOf(env),
    };
  }
  annotatorAdapter(env) {
    return {
      labelFor: (ann) => this.labelFor(ann, env),
      domIdFor: (ann) => ann.id,
      hrefFor: (ref) => this.annotatorHrefFor(ref, env),
      annPath: (ann, action) => this.annPath(ann, action, env),
      createPath: this.createPath(env),
      createBodyExtra: (body) => this.createBodyExtra(body, env),
      writeFor: (ann, action) => this.annotatorWrite(ann, action, env),
      capabilities: this.capabilitiesOf(env),
    };
  }
  versionToolbar(env) {
    const node = super.versionToolbar(env);
    if (node || !this.capabilitiesOf(env).recordVersion) return node;
    // No versions to select, but recording is offered: a toolbar with just
    // the record button.
    const wrap = h('div', { class: 'doc-version-toolbar' });
    const extra = this.toolbarExtra(env);
    if (extra) wrap.append(extra);
    this._versionWrap = wrap;
    return wrap;
  }
  toolbarExtra(env) {
    const caps = this.capabilitiesOf(env);
    if (!caps.recordVersion) return null;
    const error = h('p', { class: 'doc-record-error', role: 'alert' });
    const button = bindText(h('button', {
      type: 'button', class: 'btn small doc-record-version',
      onclick: async () => {
        error.textContent = '';
        try {
          await this.makeWrite()(this.recordVersionPath(env), this.recordVersionBody(env));
          await this.reload();
        } catch (e) { error.textContent = e.message || String(e); }
      },
    }), 'core.doc.recordVersion');
    this._recordError = error;
    return h('span', { class: 'doc-record-version-slot' }, button, error);
  }
  annotationRowsOf(env) {
    const ann = this.annotationOf(env);
    return [...(ann.annotations || env?.annotations || []), ...(ann.carriedOpen || [])];
  }
  resolveAnnotation(ref, env) { return resolveAnnotationRow(this.annotationRowsOf(env), ref); }
  // Scroll to the card for `ref` (address or legacy internal id); the card's
  // DOM id is the internal id. Returns the element or null.
  scrollToAnnotation(ref, env) {
    const row = this.resolveAnnotation(ref, env);
    const el = findById(this.node, row?.id ?? ref);
    if (!el) return null;
    el.scrollIntoView?.({ behavior: 'smooth', block: 'center' });
    if (el.classList) {
      el.classList.remove('annotation-card-flash');
      el.classList.add('annotation-card-flash');
    }
    return el;
  }
  mount(env, content, token) {
    const generation = token ?? this.generation;
    setTimeout(() => {
      if (this.destroyed || generation !== this.generation || !content.isConnected) return;
      const data = this.annotatorData(env);
      const panel = annotate(content, data, this.makeWrite(), () => this.reload(), this.readonlyOf(env), this._reader, (m, o) => this.notify(m, o), this.annotatorAdapter(env));
      this.annotatorPanel = panel;
      const ann = this.ctx?.params?.get?.('ann');
      if (ann) this.scrollToAnnotation(ann, env);
    }, 0);
  }
}
