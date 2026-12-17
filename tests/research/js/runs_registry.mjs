// Run components, lane C (docs/design/run-templates.md section 9): the registry (define, get,
// list, mount and its placeholder / error-isolation paths), the RunComponent base class, the
// JS field types (section 4) and the opt-in user-components loader (9.6). Invented data only.
// usage: RESEARCH_STATIC=<static dir> node --import ./register.mjs runs_registry.mjs
import assert from 'node:assert/strict';
import {Element_, installDom} from './dom_shim.mjs';

installDom();
globalThis.MutationObserver = class { observe() {} disconnect() {} };
globalThis.innerWidth = 1200; globalThis.innerHeight = 800;
Element_.prototype.dispatchEvent = function (event) { this.dispatch(event.type, event); };
const {setLang} = await import('/research/i18n-research.js');
setLang('en');
const registry = await import('/research/runs/registry.js');
const {RunComponent, defineComponent} = await import('/research/runs/component.js');
const ft = await import('/research/runs/field-types.js');
const {loadUserComponents, userComponentErrors, safeMode} = await import('/research/runs/user-components.js');
const {h} = await import('/research/ui.js');

const settle = async (n = 4) => { for (let i = 0; i < n; i++) await new Promise((r) => setTimeout(r, 0)); };
const text = (el) => el.childNodes.map((c) => (c.nodeType === 3 ? c.data : text(c))).join('');
const throws = (fn, pattern) => assert.throws(fn, pattern);
const base = (extra = {}) => ({id: 'tt-base', version: 1, accepts: {}, needs: [], render() {}, ...extra});

// the page ctx the registry is handed (a real one comes from TemplatePage.makeCtx)
const pageCtx = (extra = {}) => {
  const offs = [];
  return {
    run: {id: 'r1'}, t: (key, params = {}) => key.startsWith('runs.tpl.') ? key : key, readonly: false,
    theme: {palette: () => ({}), onChange: (cb) => { const off = () => offs.push(cb); return off; }},
    offs, ...extra,
  };
};

// ---- define: validation, duplicates, identity -----------------------------------------------
{
  const def = base({id: 'tt-one'});
  assert.equal(registry.define(def), def);
  assert.equal(registry.get('tt-one'), def, 'the stored definition is the given object');
  throws(() => registry.define(base({id: 'tt-one'})), /already defined/);
  const again = base({id: 'tt-one', version: 2});
  registry.define(again, {replace: true});
  assert.equal(registry.get('tt-one').version, 2, 'replace swaps it');
  assert.equal(registry.get('tt-none'), null);

  throws(() => registry.define(base({id: 'Bad Id'})), /must match/);
  throws(() => registry.define(base({id: 'acme.heat'})), /must match/, 'a dotted id is not a built-in id');
  throws(() => registry.define(base({id: 'tt-v', version: 0})), /version/);
  throws(() => registry.define(base({id: 'tt-v', version: 1.5})), /version/);
  throws(() => registry.define(base({id: 'tt-r', render: 'no'})), /render/);
  throws(() => registry.define(base({id: 'tt-n', needs: 'live'})), /needs/);
  throws(() => registry.define(base({id: 'tt-a', accepts: {x: {type: 'date'}}})), /unknown type/);
  throws(() => registry.define(base({id: 'tt-a', accepts: {x: {type: 'enum'}}})), /needs values/);
  throws(() => registry.define(base({id: 'tt-a', accepts: {x: {type: 'string', default: 3}}})), /default/);
  throws(() => registry.define(null), /required/);

  // enum options (the shape lane D's media.layout / metrics.source use), with objects or strings
  registry.define(base({id: 'tt-enum', accepts: {
    layout: {type: 'enum', values: ['grid', 'list'], default: 'grid'},
    mode: {type: 'enum', values: [{id: 'a', label: 'A'}, {id: 'b', label: 'B'}]},
    fields: {type: 'string[]', required: true}, rows: {type: 'object[]'}, n: {type: 'number'}, on: {type: 'boolean'}, s: {type: 'string'},
  }}));

  // user components carry a dot, and may not take a built-in's id
  throws(() => registry.define(base({id: 'plain', origin: 'user'})), /vendor\.name/);
  registry.define(base({id: 'acme.heat', origin: 'user'}));
  const listed = Object.fromEntries(registry.list().map((c) => [c.id, c]));
  assert.equal(listed['acme.heat'].origin, 'user');
  assert.equal(listed['tt-one'].origin, 'builtin');
  assert.deepEqual(listed['tt-one'].needs, []);
  assert.deepEqual(Object.keys(listed['tt-enum'].accepts).sort(), ['fields', 'layout', 'mode', 'n', 'on', 'rows', 's']);
}

// ---- options: defaults, required, types ----------------------------------------------------------
{
  const def = registry.get('tt-enum');
  let r = registry.resolveOptions(def, {fields: ['a']});
  assert.deepEqual(r.problems, []);
  assert.equal(r.options.layout, 'grid', 'default applied');
  r = registry.resolveOptions(def, {});
  assert.deepEqual(r.problems, ['option "fields" is required']);
  r = registry.resolveOptions(def, {fields: 'a', layout: 'wall', mode: 'c', n: 'x', on: 1, rows: [1]});
  assert.equal(r.problems.length, 6);
  assert.ok(r.problems.some((p) => p.includes('layout') && p.includes('grid, list')));
  r = registry.resolveOptions(def, {fields: [], extra: {keep: 1}, mode: 'b'});
  assert.deepEqual(r.problems, []);
  assert.deepEqual(r.options.extra, {keep: 1}, 'an option the component does not declare passes through');
}

// ---- mount: placeholders -------------------------------------------------------------------------------
{
  const el = new Element_('div');
  const missing = await registry.mount({id: 's', component: 'tt-does-not-exist'}, el, pageCtx());
  let card = el.byClass('run-unavailable')[0];
  assert.ok(card, 'unknown component -> placeholder');
  assert.equal(card.getAttribute('data-state'), 'unavailable');
  assert.match(text(card), /Component "tt-does-not-exist" is not available\./, 'English fallback until the catalog has the key');
  assert.equal(typeof missing.destroy, 'function');
  missing.destroy();

  const ver = new Element_('div');
  registry.define(base({id: 'tt-ver', version: 2}));
  await registry.mount({id: 's', component: 'tt-ver', v: 3}, ver, pageCtx());
  card = ver.byClass('run-unavailable')[0];
  assert.equal(card.getAttribute('data-state'), 'version');
  assert.match(text(card), /needs version 3/);
  const okEl = new Element_('div');
  await registry.mount({id: 's', component: 'tt-ver', v: 2}, okEl, pageCtx());
  assert.equal(okEl.byClass('run-unavailable').length, 0, 'matching version mounts');

  // the placeholder follows a language change (update redraws it with the new ctx.t)
  const live = new Element_('div');
  const handle = await registry.mount({id: 's', component: 'tt-nope'}, live, pageCtx());
  handle.update(pageCtx({t: (key, p) => `[zh] ${key} ${p.id}`}));
  assert.match(text(live), /\[zh\] runs\.tpl\.unavailable tt-nope/);
}

// ---- mount: error isolation ------------------------------------------------------------------------------------
{
  registry.define(base({id: 'tt-sync-boom', render() { throw new Error('kaboom'); }}));
  registry.define(base({id: 'tt-async-boom', async render() { throw new Error('later'); }}));
  registry.define(base({id: 'tt-fine', render(el) { el.append(h('p', null, 'fine')); }}));
  const els = [new Element_('div'), new Element_('div'), new Element_('div')];
  const handles = await Promise.all(['tt-sync-boom', 'tt-async-boom', 'tt-fine'].map((c, i) => registry.mount({id: c, component: c}, els[i], pageCtx())));
  assert.equal(els[0].byClass('run-unavailable')[0].getAttribute('data-state'), 'error');
  assert.equal(els[0].byClass('run-unavailable')[0].getAttribute('role'), 'alert');
  assert.match(text(els[0]), /Component "tt-sync-boom" failed: kaboom/);
  assert.match(text(els[1]), /failed: later/);
  assert.equal(text(els[2]), 'fine', 'one failing component does not touch the others');
  for (const handle of handles) { handle.update(pageCtx()); handle.refit(); handle.destroy(); }

  // a half-drawn body is replaced by the error card, not left behind it
  registry.define(base({id: 'tt-half', render(el) { el.append(h('p', null, 'HALFDRAWN')); throw new Error('stop'); }}));
  const half = new Element_('div');
  await registry.mount({id: 's', component: 'tt-half'}, half, pageCtx());
  assert.ok(!text(half).includes('HALFDRAWN'));

  // update / refit / destroy that throw (or reject) are isolated the same way, once
  let calls = 0;
  registry.define(base({id: 'tt-late', render: () => ({update() { calls += 1; throw new Error('u'); }, refit() { throw new Error('r'); }, destroy() { throw new Error('d'); }})}));
  const late = new Element_('div');
  const lateHandle = await registry.mount({id: 's', component: 'tt-late'}, late, pageCtx());
  lateHandle.update(pageCtx());
  assert.match(text(late), /failed: u/);
  lateHandle.update(pageCtx());
  lateHandle.refit();
  assert.equal(calls, 1, 'a failed component is not called again');
  lateHandle.destroy();

  registry.define(base({id: 'tt-rej', render: () => ({update: async () => { throw new Error('async-u'); }})}));
  const rej = new Element_('div');
  const rejHandle = await registry.mount({id: 's', component: 'tt-rej'}, rej, pageCtx());
  rejHandle.update(pageCtx());
  await settle();
  assert.match(text(rej), /failed: async-u/);

  // bad options: an error card, and the component never runs
  let ran = false;
  registry.define(base({id: 'tt-opt', accepts: {field: {type: 'string', required: true}}, render() { ran = true; }}));
  const opt = new Element_('div');
  await registry.mount({id: 's', component: 'tt-opt', options: {field: 4}}, opt, pageCtx());
  assert.equal(ran, false);
  assert.match(text(opt), /option "field" must be a string/);
}

// ---- mount: live components, ctx, handle ---------------------------------------------------------------------------------
{
  let rendered = 0;
  registry.define(base({id: 'tt-live', needs: ['live'], render() { rendered += 1; }}));
  assert.equal(registry.isHidden({component: 'tt-live'}, {readonly: true}), true);
  assert.equal(registry.isHidden({component: 'tt-live'}, {readonly: false}), false);
  assert.equal(registry.isHidden({component: 'tt-missing'}, {readonly: true}), false, 'an unknown component is shown as a placeholder, not hidden');
  const el = new Element_('div');
  const skipped = await registry.mount({id: 's', component: 'tt-live'}, el, pageCtx({readonly: true}));
  assert.equal(skipped.skipped, true);
  assert.equal(rendered, 0, 'a read-only workspace never mounts a live section');
  assert.equal(el.childNodes.length, 0);
  await registry.mount({id: 's', component: 'tt-live'}, new Element_('div'), pageCtx());
  assert.equal(rendered, 1);

  // the section ctx: frozen, page members kept, `section`/`options` added with defaults
  let seen = null;
  const updates = [];
  registry.define(base({
    id: 'tt-ctx', accepts: {size: {type: 'number', default: 7}},
    render(el, ctx) {
      seen = ctx;
      ctx.theme.onChange(() => {});
      return {update: (next) => updates.push(next), refit() { updates.push('refit'); }, destroy() { updates.push('destroy'); }};
    },
  }));
  const el2 = new Element_('div');
  const page = pageCtx({value: (k) => k});
  const section = {id: 'sec', component: 'tt-ctx', options: {extra: true}};
  const handle = await registry.mount(section, el2, page);
  assert.ok(Object.isFrozen(seen) && Object.isFrozen(seen.options));
  assert.equal(seen.section, section);
  assert.deepEqual({...seen.options}, {extra: true, size: 7});
  assert.equal(seen.run.id, 'r1');
  assert.equal(seen.value('x'), 'x');
  // emit bubbles a CustomEvent from the section's element
  globalThis.CustomEvent = class { constructor(type, init) { this.type = type; this.detail = init.detail; this.bubbles = init.bubbles; } };
  const got = [];
  el2.addEventListener('expnote:refit', (e) => got.push(e.detail));
  seen.emit('expnote:refit', {why: 'resize'});
  assert.deepEqual(got, [{why: 'resize'}]);
  handle.update(pageCtx({run: {id: 'r2'}}));
  assert.equal(updates[0].run.id, 'r2', 'update hands over a fresh section ctx');
  assert.equal(updates[0].section, section);
  handle.refit();
  handle.destroy();
  assert.deepEqual(updates.slice(1), ['refit', 'destroy']);
  assert.equal(page.offs.length, 1, 'theme subscriptions are released on destroy');
  handle.update(pageCtx());
  assert.equal(updates.length, 3, 'a destroyed handle ignores update');
}

// ---- the base class -------------------------------------------------------------------------------------------------------
{
  const log = [];
  class Box extends RunComponent {
    static id = 'tt-box';
    static version = 3;
    static accepts = {label: {type: 'string', default: 'x'}};
    static needs = ['live'];
    render(el) { this.el = el; log.push(['render', this.ctx.options.label]); el.append(h('b', null, this.ctx.options.label)); }
    update(ctx) { super.update(ctx); log.push(['update', ctx.options.label]); }
    refit() { log.push(['refit']); }
    destroy() { log.push(['destroy']); }
  }
  const def = defineComponent(Box);
  assert.deepEqual([def.id, def.version, def.needs, typeof def.render], ['tt-box', 3, ['live'], 'function']);
  assert.equal(registry.define(Box).id, 'tt-box', 'define accepts a class directly');
  const el = new Element_('div');
  const handle = await registry.mount({id: 's', component: 'tt-box', options: {label: 'L'}}, el, pageCtx());
  assert.equal(text(el), 'L');
  handle.update(pageCtx());
  handle.refit();
  handle.destroy();
  assert.deepEqual(log.map((e) => e[0]), ['render', 'update', 'refit', 'destroy']);
  assert.equal(log[1][1], 'L');
  // the default hooks are harmless, `update` remembers the ctx
  const plain = new RunComponent({a: 1});
  plain.render(); plain.refit(); plain.destroy(); plain.update({a: 2});
  assert.equal(plain.ctx.a, 2);
  // an async render resolves to the handle once it settles
  class Slow extends RunComponent { static id = 'tt-slow'; async render(el) { await settle(1); el.append(h('i', null, 'done')); } }
  const slowEl = new Element_('div');
  await registry.mount({id: 's', component: registry.define(Slow).id}, slowEl, pageCtx());
  assert.equal(text(slowEl), 'done');
  // a plain definition is returned as it is
  const plainDef = base({id: 'tt-plain-id'});
  assert.equal(defineComponent(plainDef), plainDef);
}

// ---- field types (section 4) -------------------------------------------------------------------------------------------------
{
  const ids = ft.listFieldTypes().map((f) => f.id).sort();
  assert.deepEqual(ids, ['bool', 'date', 'enum', 'float', 'int', 'json', 'kv', 'list', 'longtext', 'path', 'qty', 'ratio', 'ref-rig', 'ref-run', 'scalar', 'table', 'text', 'url']);
  assert.equal(ft.getFieldType('nonesuch'), ft.getFieldType('json'), 'unknown id -> the json type');
  throws(() => ft.registerFieldType({id: 'int', validate() {}, format() {}}), /already registered/);
  throws(() => ft.registerFieldType({id: 'Bad', validate() {}, format() {}}), /must match/);
  throws(() => ft.registerFieldType({id: 'half'}), /needs validate and format/);
  ft.registerFieldType({id: 'tt-temp', validate: () => [], format: (v) => `${v}!`});
  assert.equal(ft.getFieldType('tt-temp').format(1), '1!');

  const fmt = (type, value, def = {}, lang = 'en') => ft.getFieldType(type).format(value, {type, ...def}, lang);
  const ok = (type, value, def = {}) => ft.getFieldType(type).validate(value, {type, key: 'k', ...def});
  // scalars never warn; numbers accept numeric strings and show them as numbers
  assert.deepEqual(ok('scalar', {anything: 1}), []);
  assert.equal(fmt('scalar', 7), '7');
  assert.equal(fmt('int', '3'), '3');
  assert.equal(fmt('int', 3, {unit: 'steps'}), '3 steps');
  assert.equal(fmt('float', ' 2.50 '), '2.5');
  assert.deepEqual(ok('int', '3'), []);
  assert.equal(ok('int', 1.5).length, 1);
  assert.equal(ok('int', 'abc').length, 1);
  assert.deepEqual(ok('float', 1.5), []);
  assert.equal(ok('float', 'x').length, 1);
  assert.equal(fmt('float', 'x'), 'x', 'a bad value is shown, not hidden');
  // text / bool / enum / date / url / path
  assert.deepEqual(ok('text', 'a'), []);
  assert.equal(ok('longtext', 4).length, 1);
  assert.equal(fmt('bool', true), 'yes');
  assert.equal(fmt('bool', false, {}, 'zh'), '否');
  assert.equal(fmt('bool', true, {}, 'mixed'), 'yes');
  assert.equal(ok('bool', 'yes').length, 1);
  const color = {values: ['red', {id: 'g', label: ['Green', '绿色']}]};
  assert.deepEqual(ok('enum', 'red', color), []);
  assert.deepEqual(ok('enum', 'g', color), []);
  assert.match(ok('enum', 'blue', color)[0], /unknown value "blue"/);
  assert.equal(fmt('enum', 'g', color), 'Green');
  assert.equal(fmt('enum', 'g', color, 'zh'), '绿色');
  assert.equal(fmt('enum', 'blue', color), 'blue');
  assert.deepEqual(ok('date', '2026-03-04'), []);
  assert.deepEqual(ok('date', '2026-03-04T10:00:00Z'), []);
  assert.equal(ok('date', '03/04/2026').length, 1);
  assert.equal(ok('date', '2026-13-45').length, 1);
  assert.deepEqual(ok('url', 'https://example.test/x'), []);
  assert.equal(ok('url', 'javascript:alert(1)').length, 1);
  assert.deepEqual(ok('path', 'a/b'), []);
  // qty
  assert.equal(fmt('qty', {value: 2.5, unit: 'kg'}), '2.5 kg');
  assert.deepEqual(ok('qty', {value: 1, unit: 'm'}), []);
  assert.equal(ok('qty', {value: '1', unit: 'm'}).length, 1);
  // ratio: Wilson reference values of contract 4.1 (the same table the Python tests assert)
  const rows = [[14, 20, '70.0%', '48.1–85.5'], [11, 20, '55.0%', '34.2–74.2'], [0, 10, '0.0%', '0.0–27.8'], [10, 10, '100.0%', '72.2–100.0'], [5, 5, '100.0%', '56.6–100.0'], [45, 50, '90.0%', '78.6–95.7']];
  for (const [k, n, p, ci] of rows) assert.equal(fmt('ratio', {k, n}), `${k}/${n} = ${p} (Wilson 95% CI ${ci}%)`);
  assert.equal(fmt('ratio', {k: 0, n: 0}), '0/0');
  assert.equal(fmt('ratio', {k: 7, n: 5}), '{"k": 7, "n": 5}', 'k > n is a validation problem, shown as JSON like the Python formatter does');
  assert.equal(fmt('ratio', {k: 14, n: 20, ci_method: 'clopper-pearson'}), '14/20', 'a method this build does not compute shows k/n only');
  assert.match(fmt('ratio', {k: 14, n: 20, ci_level: 0.99}), /Wilson 99% CI/);
  assert.match(fmt('ratio', {k: 14, n: 20, ci_level: 0.9}), /Wilson 90% CI/);
  assert.deepEqual(ok('ratio', {k: 1, n: 2}), []);
  assert.equal(ok('ratio', {k: 3, n: 2}).length, 1);
  assert.equal(ok('ratio', {k: 1, n: 2, ci_level: 0.8}).length, 1);
  assert.equal(ok('ratio', 'x').length, 1);
  assert.equal(ft.wilson(1, 0), null);
  // ties round half to even like Python's format(): 1/16 = 6.25% -> 6.2, 3/16 = 18.75% -> 18.8
  assert.equal(ft.fixed1(6.25), '6.2');
  assert.equal(ft.fixed1(18.75), '18.8');
  assert.equal(ft.fixed1(5.05), '5.0');
  assert.equal(ft.fixed1(70), '70.0');
  assert.match(fmt('ratio', {k: 1, n: 16}), /^1\/16 = 6\.2%/);
  // list / kv / table
  assert.equal(fmt('list', [1, 2, 3], {item: 'int'}), '1, 2, 3');
  assert.deepEqual(ok('list', ['a', 2], {item: 'int'}).length, 1);
  assert.equal(ok('list', 'x').length, 1);
  const cols = [{key: 'trans', type: 'float', label: ['Translation', '平移'], unit: 'mm'}, {key: 'note', type: 'text', label: 'Note'}];
  assert.equal(fmt('kv', {note: 'ok', trans: 1.5, extra: true}, {columns: cols}), 'Translation: 1.5 mm; Note: ok; extra: true');
  assert.equal(fmt('kv', {trans: 1}, {columns: cols}, 'zh'), '平移: 1 mm');
  assert.deepEqual(ok('kv', {trans: 1}, {columns: cols}), []);
  assert.match(ok('kv', {trans: 'x'}, {columns: cols})[0], /k\.k\.trans|trans/);
  assert.equal(ok('kv', [1], {columns: cols}).length, 1);
  assert.equal(fmt('table', [{trans: 1}, {note: 'b'}], {columns: cols}), 'Translation: 1 mm\nNote: b');
  assert.equal(ok('table', [{trans: 'x'}], {columns: cols}).length, 1);
  assert.equal(ok('table', 'x', {columns: cols}).length, 1);
  // refs and json
  assert.equal(fmt('ref-rig', {id: 'rig-arm-a', rev: 3}), 'rig-arm-a@3');
  assert.deepEqual(ok('ref-rig', {id: 'rig-arm-a', rev: 3}), []);
  assert.equal(ok('ref-rig', {id: 'a', rev: 0}).length, 1);
  assert.equal(fmt('ref-run', '[[mock-run-1]]'), 'mock-run-1');
  assert.equal(fmt('ref-run', 'mock-run-1'), 'mock-run-1');
  assert.deepEqual(ok('ref-run', 'x'), []);
  assert.equal(fmt('json', {b: 1, a: [2, {d: 1, c: 2}]}), '{"a": [2, {"c": 2, "d": 1}], "b": 1}', 'sorted keys: deterministic text');
}

// ---- user components (9.6): off unless opted in -------------------------------------------------------------------------------
{
  const imported = [];
  const importer = async (url) => {
    imported.push(url);
    if (url.endsWith('bad.js')) throw new Error('syntax error');
    if (url.endsWith('wrong.js')) return {default: base({id: 'acme.other'})};
    return {default: base({id: 'acme.good'})};
  };
  const settings = {enabled: true, components: [
    {id: 'acme.good', file: 'good.js', sha256: 'ab'}, {id: 'acme.bad', file: 'bad.js'}, {id: 'acme.x', file: 'wrong.js'}, {id: 'acme.path', file: '../x.js'}, {id: 'acme.nofile'},
  ]};
  assert.deepEqual(await loadUserComponents(), [], 'no settings: nothing is loaded');
  assert.deepEqual(await loadUserComponents({settings: {enabled: false, components: settings.components}, importer}), []);
  assert.deepEqual(await loadUserComponents({settings, safe: true, importer}), [], 'safe mode loads nothing');
  assert.deepEqual(imported, []);
  assert.deepEqual(await loadUserComponents({settings, safe: false, importer}), ['acme.good']);
  assert.deepEqual(imported, ['/research/run-components/good.js', '/research/run-components/bad.js', '/research/run-components/wrong.js']);
  assert.equal(registry.get('acme.good').origin, 'user');
  assert.equal(userComponentErrors().length, 4, 'every failure is recorded, none thrown');
  assert.match(userComponentErrors()[0].message, /syntax error/);
  assert.equal(safeMode('?safe_components=1'), true);
  assert.equal(safeMode('?a=b'), false);
  // a template that names it while the opt-in is off shows the placeholder
  const el = new Element_('div');
  await registry.mount({id: 's', component: 'acme.off'}, el, pageCtx());
  assert.equal(el.byClass('run-unavailable').length, 1);
}

console.log('ok');
