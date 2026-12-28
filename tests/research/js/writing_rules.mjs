// Settings → Templates → Writing rules: empty at first; add, edit, remove; a refusal keeps the text.
// usage: RESEARCH_STATIC=<static> node --import ./register.mjs writing_rules.mjs
import assert from 'node:assert/strict';
import {Element_, installDom} from './dom_shim.mjs';
installDom();
window.confirm = () => true;
const {wireWritingRules} = await import('/research/writing-rules.js');
const {setLang} = await import('/research/i18n-research.js');
setLang('en');
const settle = async () => { for (let i = 0; i < 4; i++) await new Promise(r => setTimeout(r, 0)); };

let rules = [], refuse = false;
const posts = [];
const api = async path => { assert.equal(path, '/projects/mockid/writing-rules'); return {data: {rules}}; };
const post = async (path, body) => {
  posts.push([path, body]);
  if (refuse) throw new Error('not now');
  const id = Number(path.split('/')[4] || 0);
  if (path.endsWith('/remove')) rules = rules.filter(r => r.id !== id);
  else if (id) rules = rules.map(r => r.id === id ? {...r, text: body.text, version: r.version + 1} : r);
  else rules = [...rules, {id: rules.length + 1, text: body.text, source: '', version: 1}];
  return {data: {rules}};
};
const panel = new Element_('div'); document.body.append(panel);
const view = wireWritingRules({panel, api, post});
const click = label => panel.byTag('button').find(b => b.textContent === label).dispatch('click');
const add = async text => {
  panel.byClass('writing-rule-new')[0].byTag('textarea')[0].value = text;
  panel.byClass('writing-rule-new')[0].dispatch('submit'); await settle();
};
view.open('mockid'); await settle();
assert.match(panel.textContent, /No rules yet/);
assert.equal(view.dirty(), false);

await add('   ');
assert.equal(posts.length, 0, 'an empty rule is not sent');
await add('State the conclusion first.');
assert.deepEqual(posts.pop(), ['/projects/mockid/writing-rules', {text: 'State the conclusion first.'}]);
assert.equal(panel.byClass('writing-rule').length, 1);
assert.equal(view.dirty(), false, 'the saved text leaves the form');

refuse = true;
await add('Define symbols.');
assert.match(panel.textContent, /not now/);
assert.equal(panel.byClass('writing-rule-new')[0].byTag('textarea')[0].value, 'Define symbols.', 'a refusal keeps the text');
assert.equal(view.dirty(), true);
refuse = false;

click('Edit');
const field = panel.byClass('writing-rule')[0].byTag('textarea')[0];
assert.equal(field.value, 'State the conclusion first.');
field.value = 'Conclusion first.';
click('Save'); await settle();
assert.deepEqual(posts.pop(), ['/projects/mockid/writing-rules/1', {text: 'Conclusion first.', version: 1}]);
assert.match(panel.byClass('writing-rule')[0].textContent, /Conclusion first\./);
assert.equal(panel.byClass('writing-rule-new')[0].byTag('textarea')[0].value, 'Define symbols.', 'the other draft stays');

click('Remove'); await settle();
assert.deepEqual(posts.pop(), ['/projects/mockid/writing-rules/1/remove', {version: 2}]);
assert.equal(panel.byClass('writing-rule').length, 0);
view.reset();
assert.equal(view.dirty(), false);
console.log('writing rules passed');
