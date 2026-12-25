// Shared scaffolding for the components_*.mjs tests: the DOM shim, a catalog stub holding the
// contract section 10 strings, and `makeCtx`, a ctx double that honours contract 9.2 (only
// documented members). Invented data only.
import {Element_, Text_, installDom} from './dom_shim.mjs';

export const dom = installDom();
globalThis.MutationObserver = class { observe() {} disconnect() {} };
globalThis.innerWidth = 1200; globalThis.innerHeight = 800;
Object.defineProperty(Element_.prototype, 'isConnected', {configurable: true, get() { for (let n = this; n; n = n.parentNode) if (n === document.body) return true; return false; }});
Element_.prototype.dispatchEvent = function (event) { this.dispatch(event.type, event); };
const {h, esc, copyText, copyMessage} = {...(await import('/research/ui.js')), ...(await import('/research/runs/api.js'))};
export {h, esc};

const EN = {
  'runs.cmp.empty': 'Nothing recorded.', 'runs.cmp.kv.definitions': 'Definitions',
  'runs.cmp.table.empty': 'No rows.', 'runs.cmp.table.truncated': 'Showing {shown} of {total} rows.',
  'runs.cmp.table.filter': 'Filter', 'runs.cmp.table.tooLarge': 'This table is too large to show.',
  'runs.cmp.media.empty': 'No media attached.', 'runs.cmp.media.missing': 'File not found',
  'runs.cmp.media.outside': 'File is outside the allowed folders', 'runs.cmp.media.remote': 'Open link',
  'runs.cmp.media.openPdf': 'Open PDF', 'runs.cmp.files.empty': 'No files recorded.',
  'runs.cmp.files.copyPath': 'Copy path', 'runs.cmp.files.hashOk': 'Hash matches',
  'runs.cmp.files.hashChanged': 'File changed', 'runs.cmp.files.hashNone': 'No hash recorded',
  'runs.cmp.files.size': '{size}', 'runs.cmp.rig.revision': 'Rig {id} · revision {rev}',
  'runs.cmp.rig.newer': 'A newer revision ({rev}) exists.', 'runs.cmp.rig.missing': 'Rig {id} was not found.',
  'runs.cmp.rig.deleted': 'This rig was deleted.', 'runs.field.ratio.ci': '{method} {level}% CI',
  'runs.field.ratio.noCi': 'CI method not available', 'runs.field.bool.yes': 'yes', 'runs.field.bool.no': 'no',
  'runs.common.tbd': 'TBD', 'runs.run.noMetadata': 'No metadata', 'runs.run.noAnalysis': 'No analysis',
  'runs.wandb.fetch': 'Fetch W&B', 'runs.wandb.hint': 'Fetch to plot', 'runs.wandb.compare': 'Compare',
  'runs.tensorboard.fetch': 'Read TensorBoard', 'runs.tensorboard.hint': 'Read to plot',
  'runs.wandb.fetching': 'Fetching…', 'runs.tensorboard.reading': 'Reading…',
  'runs.wandb.status': '{path}: {count} groups, {samples} samples ({source})',
  'runs.tensorboard.status': '{dir}: {count} groups ({state})',
  'runs.chart.cached': 'cached', 'runs.chart.live': 'live', 'runs.chart.cachedLower': 'cached', 'runs.chart.liveLower': 'live',
};
export const t = (key, params = {}) => (EN[key] ?? key).replace(/\{(\w+)\}/g, (_, name) => String(params[name] ?? ''));

export const label = (value) => {
  if (value === undefined || value === null) return '';
  if (typeof value === 'string') return value.startsWith('@') ? t(value.slice(1)) : value;
  if (Array.isArray(value)) return value[0];
  return value.en ?? Object.values(value)[0];
};

export const settle = async (n = 6) => { for (let i = 0; i < n; i++) await new Promise((r) => setTimeout(r, 0)); };
export const all = (el, pred) => el.query(pred);
export const byClass = (el, name) => el.byClass(name);
export const byTag = (el, tag) => el.byTag(tag);
export const text = (el) => el.childNodes.map((c) => (c.nodeType === 3 ? c.data : text(c))).join('');
export const attached = (el = new Element_('div')) => { document.body.append(el); return el; };
export const nodeText = text;

// `api.get` double: routes is {path: value | (path) => value}; an Error with `.status` rejects.
export function fakeApi(routes = {}) {
  const calls = [];
  return {
    calls,
    get: async (path) => {
      calls.push(path);
      const exact = routes[path] !== undefined ? path : path.split('?')[0];
      if (routes[exact] === undefined) { const err = new Error('not found'); err.status = 404; throw err; }
      const value = typeof routes[exact] === 'function' ? routes[exact](path) : routes[exact];
      if (value instanceof Error) throw value;
      return value;
    },
    url: (path) => path,
  };
}

export const statusError = (status) => Object.assign(new Error(`status ${status}`), {status});

export function makeCtx({run = {}, template = {fields: []}, options = {}, section = {}, ws = null, api = fakeApi(), helpers = {}} = {}) {
  const calls = {fit: [], enhance: [], refit: [], typeset: [], prose: []};
  const value = (key) => (key in run ? run[key] : (run.metadata || {})[key]);
  const ctx = {
    run, template, section, options, ws, readonly: ws !== null && ws !== 'current', api, lang: 'en',
    signal: new AbortController().signal,
    value,
    fieldDef: (key) => template.fields.find((f) => f.key === key) || null,
    t, label,
    format: () => '',
    helpers: {
      esc, h, copyText, copyMessage,
      prose: (html, cls) => { const box = h('div', {class: `prose ${cls || ''}`.trim()}); box.innerHTML = html; calls.prose.push(html); return box; },
      enhanceTables: (root, opts) => calls.enhance.push(opts),
      fitTable: (grid, opts) => { calls.fit.push(opts); const wrap = h('div', {class: 'xt'}); wrap.append(grid); return wrap; },
      refitTable: (wrap) => calls.refit.push(wrap),
      typesetMath: (el) => calls.typeset.push(el),
      ...helpers,
    },
    theme: {palette: () => ({}), onChange: () => () => {}},
    emit: () => {},
  };
  return Object.freeze(Object.assign(ctx, {calls}));
}
export const withOptions = (def, options) => ({...options, ...Object.fromEntries(Object.entries(def.accepts).filter(([k, v]) => v.default !== undefined && options[k] === undefined).map(([k, v]) => [k, v.default]))});

export async function mount(def, ctxInit) {
  const options = withOptions(def, ctxInit.options || {});
  const ctx = makeCtx({...ctxInit, options});
  const el = attached(h('div', {class: 'section-body'}));
  const handle = (await def.render(el, ctx)) || {};
  await settle();
  return {el, ctx, handle, remount: (next) => handle.update?.(makeCtx({...ctxInit, ...next, options: withOptions(def, next.options || options)}))};
}
export {Element_, Text_};
