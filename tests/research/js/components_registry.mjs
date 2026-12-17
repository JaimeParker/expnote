// components/index.js: the ten built-ins of contract 9.5 are defined against the registry API
// (9.3), each follows the definition shape of 9.2, every option a template section uses is
// declared in `accepts`, and the run-media image URL is a trusted local image (6.6).
// usage: RESEARCH_STATIC=<static dir> node --import ./register.mjs components_registry.mjs
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {Element_, dom} from './components_kit.mjs';

const head = new Element_('head');
head.querySelector = (selector) => (selector.includes('data-runs-components') ? head.query((e) => e.hasAttribute('data-runs-components'))[0] || null : null);
document.head = head;
const registry = await import('/research/runs/registry.js');
const index = await import('/research/runs/components/index.js');

const IDS = ['docs', 'files', 'kv', 'markdown', 'media', 'metadata', 'metrics', 'rig-card', 'table', 'text'];
assert.deepEqual(registry.list().map((c) => c.id).sort(), IDS);
assert.deepEqual(index.BUILTIN_COMPONENTS.map((d) => d.id).sort(), IDS);

const TYPES = new Set(['string', 'number', 'boolean', 'enum', 'string[]', 'object[]']);
for (const def of index.BUILTIN_COMPONENTS) {
  assert.match(def.id, /^[a-z][a-z0-9-]*$/, def.id);
  assert.ok(Number.isInteger(def.version) && def.version >= 1, def.id);
  assert.equal(typeof def.render, 'function', def.id);
  assert.ok(Array.isArray(def.needs), def.id);
  for (const [name, spec] of Object.entries(def.accepts)) {
    assert.ok(TYPES.has(spec.type), `${def.id}.${name}: ${spec.type}`);
    if (spec.type === 'enum') assert.ok(Array.isArray(spec.values) && spec.values.length, `${def.id}.${name}`);
  }
  assert.equal(registry.get(def.id), def);
}
assert.deepEqual(index.BUILTIN_COMPONENTS.filter((d) => d.needs.includes('live')).map((d) => d.id), ['metrics']);
assert.deepEqual(registry.get('metrics').accepts.source.values, ['wandb', 'tensorboard']);

// the stylesheet is linked once
const links = head.query((e) => e.tagName === 'LINK');
assert.equal(links.length, 1);
assert.equal(links[0].getAttribute('href'), '/research/runs/components/components.css');
assert.equal(links[0].getAttribute('rel'), 'stylesheet');

// every option the contract's templates give a section is one the component accepts
const doc = readFileSync(new URL('../../../docs/design/run-templates.md', import.meta.url), 'utf8');
const blocks = [...doc.matchAll(/```json template=([\w-]+)\n([\s\S]*?)\n```/g)].map((m) => JSON.parse(m[2]));
assert.ok(blocks.length >= 4);
let checked = 0;
for (const template of blocks) {
  for (const section of template.sections || []) {
    if (!section.component) continue; // a `use` entry
    const def = registry.get(section.component);
    assert.ok(def, `${template.id}: component ${section.component}`);
    for (const option of Object.keys(section.options || {})) {
      assert.ok(option in def.accepts, `${template.id}/${section.id}: option "${option}" is not in ${section.component}.accepts`);
      checked += 1;
    }
  }
}
assert.ok(checked > 20, `checked ${checked} options`);

// trusted local images: the run artifact route (contract 6.6), with or without ?path= / ws
const {isTrustedLocalImage} = await import('/research/ui.js');
for (const ok of ['/api/runs/run-1/artifacts/art_1/file', '/api/runs/run-1/artifacts/art_1/file?path=a/b.png', '/api/runs/run-1/artifacts/art_1/file?ws=w1', '/api/docs/d1/assets/x.png', '/api/research/p/x.png']) {
  assert.equal(isTrustedLocalImage(ok), true, ok);
}
for (const bad of ['/api/runs/run-1', '/api/runs/run-1/artifacts/art_1/info', '/api/runs//artifacts/a/file', '/api/runs/a/b/artifacts/c/file', 'https://x.example/api/runs/r/artifacts/a/file', '/x/api/runs/r/artifacts/a/file', '']) {
  assert.equal(isTrustedLocalImage(bad), false, bad);
}
void dom;
console.log('ok');
