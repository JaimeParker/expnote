// One formatter (docs/design/run-templates.md section 4): the JS field types and the Python
// ones (expnote/run_templates/fields.py) give the same text for the same value. The cases are
// the shared fixture tests/fixtures/run_field_format_cases.json, asserted by
// tests/test_run_field_format_parity.py on the Python side. The components' typed rendering
// (components/shared.js) takes its numbers from the same module; checked at the end.
// usage: RESEARCH_STATIC=<static dir> node --import ./register.mjs runs_field_format.mjs
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {installDom} from './dom_shim.mjs';

installDom();
globalThis.MutationObserver = class { observe() {} disconnect() {} };
globalThis.innerWidth = 1200; globalThis.innerHeight = 800;
const {setLang} = await import('/research/i18n-research.js');
setLang('en');
const ft = await import('/research/runs/field-types.js');
const shared = await import('/research/runs/components/shared.js');
const {h} = await import('/research/ui.js');

const fixture = JSON.parse(readFileSync(new URL('../../fixtures/run_field_format_cases.json', import.meta.url), 'utf8'));
assert.ok(fixture.cases.length >= 100, 'the fixture is loaded');

// ---- every case: the same bytes as Python ---------------------------------------------------
for (const c of fixture.cases) {
  const def = {key: 'k', ...c.def};
  assert.equal(ft.getFieldType(def.type).format(c.value, def, c.lang), c.expected, `${c.name} (${def.type}, ${c.lang})`);
}

// ---- the rounding and the numbers the two sides used to disagree on -------------------------
assert.equal(ft.fixed1(100 / 16), '6.2', '1/16 = 6.25% reads 6.2, like Python f"{x:.1f}"');
assert.equal(ft.ratioText({k: 1, n: 16}), '1/16 = 6.2% (Wilson 95% CI 1.1–28.3%)');
assert.equal(ft.formatNumber(3), '3');
assert.equal(ft.formatNumber(0.1), '0.1');
assert.equal(ft.formatNumber(1e-5), '1e-05');
assert.equal(ft.formatNumber(1.5e-7), '1.5e-07');
assert.equal(ft.formatNumber(0.0001), '0.0001');
assert.equal(ft.formatNumber(123456789012.5), '123456789012.5');
assert.equal(ft.jsonText({b: [1, null], a: 'é'}), '{"a": "é", "b": [1, null]}');
assert.equal(ft.numberOf('0x10'), null);
assert.equal(ft.numberOf(true), null);

// ---- components/shared.js lays out what field-types computes --------------------------------
const catalog = {'runs.field.ratio.ci': '{method} {level}% CI', 'runs.field.ratio.noCi': 'CI method not available', 'runs.field.bool.yes': 'yes', 'runs.field.bool.no': 'no'};
const ctx = {
  t: (key, params = {}) => (catalog[key] || key).replace(/\{(\w+)\}/g, (m, name) => (params[name] ?? m)),
  label: (label) => (Array.isArray(label) ? label[0] : String(label)),
  helpers: {h, fitTable: null},
  ws: null,
};
const text = (el) => (el.childNodes || []).map((n) => (n.nodeType === 3 ? n.data : text(n))).join('');
// with the English catalog the component text is the formatter text (a method this build does
// not compute adds the "CI method not available" note after the plain k/n)
for (const c of fixture.cases.filter((x) => x.def.type === 'ratio')) {
  const parts = shared.ratioParts(ctx, c.value);
  if (!parts) continue; // invalid values read as JSON in both
  assert.equal(shared.ratioText(ctx, c.value), parts.noCi ? `${c.expected} ${parts.noCi}` : c.expected, c.name);
}
assert.equal(shared.ratioText(ctx, {k: 1, n: 16}), '1/16 = 6.2% (Wilson 95% CI 1.1–28.3%)', 'the component text and the formatter agree on 1/16');
assert.equal(shared.ratioText(ctx, {k: 5, n: 4}), '{"k": 5, "n": 4}', 'an invalid value reads as JSON, like Python');
assert.equal(shared.ratioText(ctx, {k: 3, n: 4, ci_method: 'clopper-pearson'}), '3/4 CI method not available');
assert.equal(text(shared.renderValue(ctx, {type: 'qty'}, {value: '3.50', unit: 'm'})), '3.5 m');
assert.equal(text(shared.renderValue(ctx, {type: 'float', unit: 'mm'}, 1e-5)), '1e-05 mm');
assert.equal(text(shared.renderValue(ctx, {type: 'bool'}, true)), 'yes');
assert.equal(shared.wilson, ft.wilson, 'one Wilson implementation');

console.log('ok');
