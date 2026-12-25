// The shared choice controls of ui.js: `segmented` (a group of pressed buttons) and `tabs`
// (panel tabs with arrow keys).
// usage: RESEARCH_STATIC=<static dir> node --import ./register.mjs ui_controls.mjs
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {join} from 'node:path';
import {installDom} from './dom_shim.mjs';

const dom = installDom();
const {h, segmented, store, tabs} = await import('/research/ui.js');

const pressedOf = (node) => node.byTag('button').map((b) => b.getAttribute('aria-pressed'));

// ---- segmented ----------------------------------------------------------------------------------
{
  const chosen = [];
  const control = segmented(
    [{key: 'a', label: () => 'Alpha', 'data-n': '1'}, {key: 'b', content: ['Be', h('i', null, 'ta')]}],
    {label: () => 'Pick', value: 'a', storeKey: 'pick', itemClass: 'btn', onSelect: (key) => { chosen.push(key); return key !== 'b' || chosen.length > 1; }},
  );
  const [a, b] = control.node.byTag('button');
  assert.equal(control.node.getAttribute('class'), 'segmented');
  assert.equal(control.node.getAttribute('role'), 'group');
  assert.equal(control.node.getAttribute('aria-label'), 'Pick');
  assert.deepEqual([a.textContent, b.textContent], ['Alpha', 'Beta']);
  assert.deepEqual([a.getAttribute('type'), a.getAttribute('class'), a.getAttribute('data-n')], ['button', 'btn', '1']);
  assert.deepEqual(pressedOf(control.node), ['true', 'false'], 'both states are written as words');
  assert.ok(!a.hasAttribute('tabindex') && !b.hasAttribute('tabindex'), 'every button stays tabbable');
  b.dispatch('click');
  assert.deepEqual(pressedOf(control.node), ['true', 'false'], 'a refused choice keeps the selection');
  assert.equal(store.get('pick'), null, 'a refused choice is not remembered');
  b.dispatch('click');
  assert.deepEqual(pressedOf(control.node), ['false', 'true']);
  assert.equal(dom.localStorage.getItem(store.keyOf('pick')), '"b"', 'stored as JSON');
  control.set('a');
  assert.deepEqual(pressedOf(control.node), ['true', 'false']);
  assert.equal(store.get('pick'), 'b', 'set() shows a choice without remembering it');
  assert.deepEqual(pressedOf(segmented([{key: 'a'}, {key: 'b'}], {value: null}).node), ['false', 'false'], 'nothing chosen');
  assert.equal(segmented([{key: 'a'}], {value: 'a', className: 'act-tabs'}).node.getAttribute('class'), 'act-tabs');
}

// ---- tabs ---------------------------------------------------------------------------------------
{
  const selected = [];
  const focused = [];
  const make = () => tabs(
    ['one', 'two', 'three'].map((key) => ({key, content: key, render: () => h('p', null, `body ${key}`)})),
    {label: () => 'Views', storeKey: 'viewTab', fallback: 'two', onSelect: (key, index) => selected.push([key, index])},
  );
  const control = make();
  const buttons = control.strip.byTag('button');
  for (const b of buttons) b.focus = () => focused.push(b.getAttribute('id'));
  const state = () => ({selected: buttons.map((b) => b.getAttribute('aria-selected')), tabindex: buttons.map((b) => b.getAttribute('tabindex'))});
  const at = (i) => ({selected: buttons.map((_, j) => String(i === j)), tabindex: buttons.map((_, j) => (i === j ? '0' : '-1'))});

  assert.equal(control.strip.getAttribute('role'), 'tablist');
  assert.equal(control.strip.getAttribute('aria-label'), 'Views');
  assert.equal(control.panel.getAttribute('role'), 'tabpanel');
  for (const b of buttons) {
    assert.equal(b.getAttribute('role'), 'tab');
    assert.equal(b.getAttribute('aria-controls'), control.panel.getAttribute('id'));
  }
  assert.deepEqual(state(), at(1), 'the fallback tab opens first');
  assert.equal(control.index, 1);
  assert.equal(control.panel.getAttribute('aria-labelledby'), 'tab-two');
  assert.equal(control.panel.textContent, 'body two');
  assert.equal(control.button('three'), buttons[2]);

  let prevented = 0;
  const press = (key) => control.strip.dispatch('keydown', {key, preventDefault: () => { prevented += 1; }});
  press('ArrowRight');
  assert.deepEqual(state(), at(2));
  press('ArrowRight');
  assert.deepEqual(state(), at(0), 'wraps to the first');
  press('ArrowLeft');
  assert.deepEqual(state(), at(2), 'wraps to the last');
  press('Home');
  assert.deepEqual(state(), at(0));
  press('End');
  assert.deepEqual(state(), at(2));
  assert.equal(prevented, 5);
  assert.deepEqual(focused, ['tab-three', 'tab-one', 'tab-three', 'tab-one', 'tab-three'], 'the keys carry focus');
  press('a');
  assert.equal(prevented, 5, 'other keys pass');

  focused.length = 0;
  control.step(1);
  assert.equal(control.index, 0);
  control.select('two');
  assert.deepEqual(state(), at(1));
  assert.deepEqual(focused, [], 'step() and select() leave focus where it is');
  assert.equal(store.get('viewTab'), 'two');
  assert.deepEqual(selected.at(-1), ['two', 1]);
  buttons[2].dispatch('click');
  assert.equal(control.panel.textContent, 'body three');

  const again = make();
  assert.equal(again.index, 2, 'the stored tab is restored');
  assert.notEqual(again.panel.getAttribute('id'), control.panel.getAttribute('id'));
}

// ---- the evidence List / Figures switch follows the language without a re-render ------------------
{
  const {setLang, t} = await import('/research/i18n-research.js');
  const {LISTS} = await import('/research/lists.js');
  setLang('en', {updateUrl: false, persist: false});
  const api = async () => ({ok: true, data: {ev: [], display: {}}});
  const page = await LISTS.ev({project: 'mockid', api, params: new URLSearchParams()});
  document.body.append(page.node);
  const buttons = page.node.byClass('segmented')[0].byTag('button');
  const says = (...words) => buttons.every((b, i) => b.textContent.endsWith(words[i]));
  assert.ok(says('List', 'Figures'));
  setLang('zh', {updateUrl: false, persist: false});
  assert.ok(says(t('core.lists.listView'), t('core.lists.figuresView')), 'the words switch with the language');
  setLang('en', {updateUrl: false, persist: false});
}

// ---- words that follow the language: bindText, liveLabel, liveChip --------------------------------
{
  const {setLang, t} = await import('/research/i18n-research.js');
  const {bindText, liveChip, liveLabel} = await import('/research/ui.js');
  setLang('en', {updateUrl: false, persist: false});
  let n = 1;
  const plain = liveLabel('core.lists.listView');
  const counted = liveLabel('core.attachments.title', () => ({n}), {class: 'x'});
  const free = bindText(h('p', null), () => `words ${n}`);
  const tagged = liveChip('core.lists.figuresView', 'ok', null, {'data-k': '1'});
  assert.equal(plain.textContent, 'List', 'written at once');
  document.body.append(plain, counted, free, tagged);
  assert.equal(counted.getAttribute('class'), 'x');
  assert.deepEqual([tagged.getAttribute('class'), tagged.getAttribute('data-tone'), tagged.getAttribute('data-k')], ['chip', 'ok', '1']);
  assert.equal(liveChip('core.lists.figuresView').getAttribute('data-tone'), 'muted', 'tone defaults as chip');
  n = 2;
  setLang('zh', {updateUrl: false, persist: false});
  assert.equal(plain.textContent, t('core.lists.listView'));
  assert.equal(tagged.textContent, t('core.lists.figuresView'));
  assert.equal(counted.textContent, t('core.attachments.title', {n: 2}), 'params read again');
  assert.equal(free.textContent, 'words 2', 'a function key is read again');
  setLang('en', {updateUrl: false, persist: false});
  assert.equal(liveChip(() => ''), null, 'no chip for empty words');
}

// ---- the selection is visible -------------------------------------------------------------------
const css = readFileSync(join(process.env.RESEARCH_STATIC, 'research.css'), 'utf8');
assert.ok(css.includes('.segmented button[aria-pressed="true"]'));
assert.ok(css.includes('.tab[aria-selected="true"]'));
console.log('ok');
