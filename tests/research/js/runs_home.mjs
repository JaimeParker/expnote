// The Runs home: the week series (gaps and the year boundary), the head gauges, one status light per
// status with the tone of the template that owns most of its runs, the collections and benchmarks
// sections, the weekly chart and the W&B cache action. Invented data only.
// usage: RESEARCH_STATIC=<static dir> node --import ./register.mjs runs_home.mjs
import assert from 'node:assert/strict';
import {Element_, Text_, installDom} from './dom_shim.mjs';

installDom();
Object.defineProperty(Element_.prototype, 'parentElement', {configurable: true, get() { return this.parentNode; }});
Object.defineProperty(Text_.prototype, 'parentElement', {configurable: true, get() { return this.parentNode; }});
function matchesPart(el, part) {
  if (part.startsWith('.')) return (el.getAttribute('class') || '').split(/\s+/).includes(part.slice(1));
  if (part.startsWith('#')) return el.getAttribute('id') === part.slice(1);
  if (part.startsWith('[')) { const inner = part.slice(1, -1), eq = inner.indexOf('='); return eq === -1 ? el.hasAttribute(inner) : el.getAttribute(inner.slice(0, eq)) === inner.slice(eq + 1).replace(/^"|"$/g, ''); }
  const bracket = part.indexOf('[');
  if (bracket > 0) return el.tagName.toLowerCase() === part.slice(0, bracket) && matchesPart(el, part.slice(bracket));
  return el.tagName.toLowerCase() === part.toLowerCase();
}
Element_.prototype.matches = function (selector) { return selector.split(',').some((p) => matchesPart(this, p.trim())); };
Element_.prototype.closest = function (selector) { for (let n = this; n; n = n.parentElement) if (n.matches?.(selector)) return n; return null; };
Element_.prototype.querySelectorAll = function (selector) { return this.query((el) => selector.split(',').some((p) => matchesPart(el, p.trim()))); };
Object.defineProperty(Element_.prototype, 'classList', {configurable: true, get() {
  const el = this;
  const read = () => (el.getAttribute('class') || '').split(/\s+/).filter(Boolean);
  const write = (list) => el.setAttribute('class', list.join(' '));
  return {contains: (n) => read().includes(n), add: (n) => write([...new Set([...read(), n])]), remove: (n) => write(read().filter((x) => x !== n)), toggle: (n, on) => write(on ? [...new Set([...read(), n])] : read().filter((x) => x !== n))};
}});
Object.defineProperty(Element_.prototype, 'innerHTML', {configurable: true, set(html) { this.replaceChildren(); const stack = [this]; for (const part of String(html).match(/<[^>]+>|[^<]+/g) || []) { const parent = stack.at(-1); if (part.startsWith('</')) stack.pop(); else if (part.startsWith('<')) { const [, tag] = part.match(/^<(\w+)/); const el = document.createElement(tag); for (const [, name, value] of part.matchAll(/([\w-]+)="([^"]*)"/g)) el.setAttribute(name, value); parent.append(el); if (!/\/>$/.test(part)) stack.push(el); } else parent.append(document.createTextNode(part)); } }, get() { return this.raw ?? ''; }});
globalThis.MutationObserver = class { observe() {} disconnect() {} };
globalThis.IntersectionObserver = class { observe() {} disconnect() {} };
globalThis.getComputedStyle = () => ({display: 'block', visibility: 'visible', overflow: 'visible'});
globalThis.innerWidth = 1200; globalThis.innerHeight = 800;
document.compatMode = 'CSS1Compat';


// the gauge counts weeks up to now: pin the clock to the Wednesday of the fixture's last week (2026-11-16)
Date.now = () => Date.parse('2026-11-18T12:00:00Z');

const i18n = await import('/research/i18n-research.js');
i18n.setLang('en');
const {weekSeries, homeView} = await import('/research/runs/home.js');
const api = await import('/research/runs/template-api.js');

const text = (el) => el.childNodes.map((c) => (c.nodeType === 3 ? c.data : text(c))).join('');
const attr = (el, name) => el.getAttribute(name);

// ---- weekSeries: every calendar week from the first to the last, zero weeks included ----------------------
assert.deepEqual(weekSeries([]), []);
assert.deepEqual(weekSeries(undefined), []);
assert.deepEqual(weekSeries([{week: null, count: 3}]), []);
// 2026-43 starts Monday 2026-10-26 (SQLite %W: Monday weeks, week 01 starts at the first Monday).
assert.deepEqual(weekSeries([{week: '2026-43', count: 2}, {week: '2026-46', count: 5}]), [
  {week: '2026-10-26', count: 2}, {week: '2026-11-02', count: 0}, {week: '2026-11-09', count: 0}, {week: '2026-11-16', count: 5},
]);
// A year boundary: 2026-52 starts 2026-12-28, and 2027-00 (1-3 January) is the same calendar week.
assert.deepEqual(weekSeries([{week: '2026-51', count: 1}, {week: '2026-52', count: 2}, {week: '2027-00', count: 4}, {week: '2027-02', count: 1}]), [
  {week: '2026-12-21', count: 1}, {week: '2026-12-28', count: 6}, {week: '2027-01-04', count: 0}, {week: '2027-01-11', count: 1},
]);

// ---- homeView ---------------------------------------------------------------------------------------------------
const ROBOTICS = {
  kind: 'expnote-run-template', schema_version: 1, id: 'lab-x', version: 1, label: 'Lab X', namespace: 'lab',
  statuses: [{id: 'running', label: '@enum.run.running', tone: 'info'}, {id: 'planned', label: ['planned', '计划中'], tone: 'neutral'}],
  fields: [], list: {columns: []}, sections: [], benchmark: null,
};
const entry = (resolved) => ({id: resolved.id, version: 1, label: resolved.label, description: null, abstract: false, preset: null, source: 'project', shadows: null, extends: null, topics: 1, problems: [], resolved});
const templates = {schema_version: 1, default: 'ml-rl', templates: [entry({...api.ML_RL}), entry(ROBOTICS)], field_types: [], errors: []};
const stats = {
  by_status: [{status: 'finished', count: 6}, {status: 'running', count: 3}, {status: 'planned', count: 2}, {status: 'failed', count: 1}],
  by_week: [{week: '2026-43', count: 2}, {week: '2026-46', count: 10}],
  topics: 4,
  by_template_status: [
    {template_id: 'ml-rl', status: 'finished', count: 6}, {template_id: 'ml-rl', status: 'running', count: 1}, {template_id: 'lab-x', status: 'running', count: 2},
    {template_id: 'lab-x', status: 'planned', count: 2}, {template_id: 'ml-rl', status: 'failed', count: 1},
  ],
};
const collections = [
  {id: 'a', title: 'Alpha', summary: 'First', topic_count: 3, run_count: 9, updated_at: '2026-01-01T00:00:00+00:00', last_activity_at: '2026-03-02T10:00:00+00:00'},
  {id: 'b', title: 'Beta', summary: '', topic_count: 1, run_count: 3, updated_at: '2026-02-01T00:00:00+00:00', last_activity_at: '2026-02-01T00:00:00+00:00'},
];
const benchmarks = [{id: 'bm', title: 'Bench', summary: 'x'.repeat(300), updated_at: '2026-01-02'}];
let cleared = 0;
const data = {collections, cache: {bytes: 2048}, runStats: stats, benchmarks, templates, clearCache: async () => { cleared += 1; return {bytes: 0}; }};

const node = homeView(data);
assert.ok(node.byClass('pfd').length === 1);
assert.equal(text(node.byClass('crumbs')[0]), 'Runs');
assert.equal(text(node.query((e) => e.tagName === 'H1')[0]), 'Experiment records');
assert.equal(text(node.byClass('runs-summary')[0]), '12 runs in 4 topics across 2 collections · 1 benchmark');
assert.deepEqual(node.byClass('runs-head-links')[0].query((e) => e.tagName === 'A').map((a) => attr(a, 'href')), ['#/runs', '#/docs', '#/benchmarks']);

// three gauges: runs (segments weighted by count), new runs (the last week and a sparkline with zero weeks), cache
const gauges = node.byClass('gauge');
assert.equal(gauges.length, 3);
assert.equal(text(gauges[0].byClass('gauge-value')[0]), '12');
assert.deepEqual(gauges[0].byClass('segments')[0].children.map((i) => [attr(i, 'data-key'), attr(i, 'data-tone'), i.style.getPropertyValue('flex-grow')]),
  [['finished', 'ok', '6'], ['running', 'info', '3'], ['planned', 'off', '2'], ['failed', 'bad', '1']]);
assert.equal(text(gauges[1].byClass('gauge-value')[0]), '10');
assert.match(text(gauges[1].byClass('gauge-label')[0]), /week of 11-16/);
const spark = gauges[1].byClass('runs-spark-bar');
assert.equal(spark.length, 12, 'padded to twelve weeks, zeros in front');
assert.deepEqual(spark.map((b) => attr(b, 'class').includes('is-zero')), [true, true, true, true, true, true, true, true, false, true, true, false]);
assert.equal(spark[11].style.getPropertyValue('--h'), '1.000');
assert.equal(text(gauges[2].byClass('gauge-value')[0]), '2.0 KB');

// one light per status, in the API's order; the tone is the one of the template with most runs
const cells = node.byClass('ann-cell');
assert.deepEqual(cells.map((c) => [attr(c, 'data-key'), attr(c, 'data-tone'), text(c.byClass('ann-count')[0])]),
  [['finished', 'ok', '6'], ['running', 'info', '3'], ['planned', 'off', '2'], ['failed', 'bad', '1']]);
assert.ok(cells.every((c) => c.tagName === 'BUTTON'));
globalThis.window = globalThis.window || globalThis;
let went = null;
Object.defineProperty(globalThis.window, 'location', {configurable: true, value: {get hash() { return went || '#/collections'; }, set hash(v) { went = v; }}});
cells[3].dispatch('click');
assert.equal(went, '#/runs?status=failed');

// sections: heading with a count, collections table, benchmarks table with a clamped summary, weekly chart
const sections = node.byClass('runs-section');
assert.deepEqual(sections.map((s) => [text(s.byClass('runs-section-head')[0].query((e) => e.tagName === 'H2')[0]), s.byClass('count').length ? text(s.byClass('count')[0]) : null]),
  [['Collections', '2'], ['Benchmarks', '1'], ['New runs per week', null]]);
const rowsOf = (section) => section.query((e) => e.tagName === 'TR').slice(1);
const collection = rowsOf(sections[0]).map((r) => r.query((e) => e.tagName === 'TD').map((c) => text(c)));
assert.deepEqual(collection, [['Alpha', 'a', 'First', '3', '9', '2026-03-02'], ['Beta', 'b', 'No summary recorded.', '1', '3', '2026-02-01']]);
assert.ok(sections[0].query((e) => e.tagName === 'BUTTON' && attr(e, 'data-nav') === '#/collection/a').length);
const clamp = sections[1].byClass('clamp-2')[0];
assert.equal(attr(clamp, 'title'), 'x'.repeat(300));
assert.ok(sections[1].query((e) => attr(e, 'data-nav') === '#/benchmark/bm').length);
const cols = sections[2].byClass('runs-week-col');
assert.equal(cols.length, 12, 'padded to twelve weeks, zeros in front');
assert.deepEqual(cols.map((c) => attr(c, 'title')), [...['08-31', '09-07', '09-14', '09-21', '09-28', '10-05', '10-12', '10-19'].map((d) => `Week of 2026-${d}: 0 runs`), 'Week of 2026-10-26: 2 runs', 'Week of 2026-11-02: 0 runs', 'Week of 2026-11-09: 0 runs', 'Week of 2026-11-16: 10 runs']);
assert.match(attr(sections[2].byClass('runs-weeks')[0], 'aria-label'), /from 2026-08-31 to 2026-11-16: 12 runs over 12 weeks, at most 10/);
assert.equal(attr(sections[2].byClass('runs-week-bar')[1], 'class').includes('is-zero'), true);

// clearing the W&B cache: the request, then the new size
const button = node.byClass('cache-clear')[0];
button.dispatch('click');
await new Promise((r) => setTimeout(r, 0));
assert.equal(cleared, 1);
assert.equal(text(node.byClass('gauge')[2].byClass('gauge-value')[0]), '0 B');

// no benchmarks: no section; no runs: no lights, an empty activity box; old server: legacy tones
const bare = homeView({...data, benchmarks: [], runStats: {by_status: [{status: 'running', count: 1}, {status: 'weird', count: 1}], by_week: []}, templates: null, collections: []});
assert.deepEqual(bare.byClass('runs-section').map((s) => { const c = s.byClass('runs-section-head')[0].byClass('count')[0]; return c ? text(c) : null; }), ['0', null]);
assert.deepEqual(bare.byClass('ann-cell').map((c) => attr(c, 'data-tone')), ['warn', 'off']);
assert.ok(bare.byClass('empty').length >= 2);
const none = homeView({...data, runStats: {by_status: [], by_week: []}});
assert.equal(none.byClass('annunciator').length, 0);
assert.equal(text(none.byClass('gauge')[0].byClass('gauge-value')[0]), '0');

console.log('ok');
