// The Settings page without a project (a workspace-only server, or nothing registered),
// and the route helpers. No server: the API is stubbed.
import assert from 'node:assert/strict';
import {installDom} from './dom_shim.mjs';

const dom = installDom();
window.matchMedia = () => ({matches: false, addEventListener() {}});
const {GROUPS, settingsRoute, wireSettings} = await import('/research/settings.js');
const {resetViewState, rowsNode, shortPath} = await import('/research/settings-info.js');

assert.deepEqual(GROUPS.map(g => g.id), ['personal', 'project', 'integrations', 'advanced']);
assert.deepEqual(settingsRoute(['settings']), {group: 'personal', section: 'general', canonical: false});
assert.deepEqual(settingsRoute(['settings', 'project', 'agents']), {group: 'project', section: 'agents', canonical: true});
assert.deepEqual(settingsRoute(['settings', 'project', 'general']), {group: 'project', section: 'overview', canonical: false});

const calls = [];
const api = async (path) => {
  calls.push(path);
  if (path === '/layout') return {data: {settings: {}, defaults: {}}};
  if (path === '/theme') throw new Error('not needed here');
  if (path === '/settings-info') return {data: {project: null, agents: null, sources: {rows: [{id: 'mediaRoots', value: [], change: {command: 'expnote run-media add-root <dir>'}}]}, semantic: {rows: []}, about: {rows: []}, storage: {}}};
  if (path === '/backup') throw Object.assign(new Error('backup.toml is not valid TOML'), {code: 'CONFIG_INVALID'});
  return {data: {kinds: []}};
};
const settings = wireSettings({api, post: api, put: api, onApply() {}});
await settings.load();
const view = await settings.view({parts: ['settings', 'project', 'documents'], project: null});
const page = view.node;
const nav = page.byTag('nav')[0];
const section = id => page.query(n => n.getAttribute('id') === `settings-${id}`)[0];
const links = () => nav.byTag('a').map(a => a.getAttribute('data-section'));
assert.ok(!links().some(id => ['overview', 'documents', 'templates', 'agents', 'sources'].includes(id)), 'no project links');
assert.ok(nav.textContent.includes('Open a project to see its settings.'), 'the group says why');
assert.ok(!section('documents').hasAttribute('hidden'), 'a project deep link still shows its section');
assert.ok(section('documents').textContent.includes('Open a project to see its settings.'));
assert.ok(!calls.some(path => path.startsWith('/projects/')), 'nothing is asked of a project');
for (let i = 0; i < 20; i++) await new Promise(r => setTimeout(r, 0));
assert.ok(section('sources').textContent.includes('expnote run-media add-root'), 'user-wide roots still show');
assert.equal(view.navigate({parts: ['settings', 'integrations', 'backup'], project: null}), true);
for (let i = 0; i < 20; i++) await new Promise(r => setTimeout(r, 0));
assert.ok(section('backup').textContent.includes('CONFIG_INVALID'), 'an unreadable config is named by its code');
assert.equal(view.navigate({parts: ['settings', 'advanced', 'about'], project: null}), true);
assert.equal(nav.byTag('a').filter(a => a.getAttribute('aria-current') === 'page')[0].getAttribute('data-section'), 'about');
assert.equal(view.isDirty(), false);
assert.equal(view.canLeave(), true);
// The close button: home when Settings was opened directly, else the page it was opened from.
const close = page.query(n => n.getAttribute('id') === 'settingsClose')[0];
assert.ok(close.getAttribute('aria-label').includes('Close settings'));
window.location.hash = '#/settings/advanced/about';
close.dispatch('click');
assert.equal(window.location.hash, '#/');
window.location.hash = '#/settings/advanced/about';
dom.fireWindow('hashchange', {oldURL: 'http://127.0.0.1/research/#/p/mockid/plans', newURL: 'http://127.0.0.1/research/#/settings/advanced/about'});
dom.fireWindow('hashchange', {oldURL: 'http://127.0.0.1/research/#/settings/advanced/about', newURL: 'http://127.0.0.1/research/#/settings/personal/general'});
close.dispatch('click');
assert.equal(window.location.hash, '#/p/mockid/plans');

const stored = new Map([['expnote.lang', 'zh'], ['expnote.research.planTab', '1'], ['expnote:benchmarkColWidths:x', '[]']]);
const storage = {key: i => [...stored.keys()][i] ?? null, get length() { return stored.size; }, removeItem: k => stored.delete(k)};
assert.equal(resetViewState(storage), 2);
assert.deepEqual([...stored.keys()], ['expnote.lang']);
// A remembered fold (ui.js rememberOpen): its default until the viewer chooses, then the
// choice, under fold.<key>; a forced open (a filter) is never recorded as a choice.
{
  const {h, rememberOpen, section} = await import('/research/ui.js');
  const key = (k) => `expnote.research.fold.${k}`;
  const toggle = (d, open) => { if (open) d.setAttribute('open', ''); else d.removeAttribute('open'); d.dispatch('toggle'); };
  const a = rememberOpen(h('details'), 'test.a', {open: false});
  assert.equal(a.hasAttribute('open'), false);
  a.dispatch('toggle'); // the browser's toggle for the state set above
  assert.equal(localStorage.getItem(key('test.a')), null, 'the default is not a choice');
  toggle(a, true);
  assert.equal(localStorage.getItem(key('test.a')), 'true');
  assert.equal(rememberOpen(h('details'), 'test.a', {open: false}).hasAttribute('open'), true, 'the choice wins over the default');
  // A choice kept under an earlier key is read once and moved.
  localStorage.setItem('expnote.research.old.d', 'true');
  assert.equal(rememberOpen(h('details'), 'test.d', {open: false, was: 'expnote.research.old.d'}).hasAttribute('open'), true, 'the earlier choice stays');
  assert.equal(localStorage.getItem(key('test.d')), 'true');
  assert.equal(localStorage.getItem('expnote.research.old.d'), null);
  const forced = rememberOpen(h('details'), 'test.b', {open: false, force: true});
  assert.equal(forced.hasAttribute('open'), true);
  forced.dispatch('toggle');
  assert.equal(localStorage.getItem(key('test.b')), null, 'a forced open is not a choice');
  toggle(forced, false);
  assert.equal(localStorage.getItem(key('test.b')), 'false');
  const fold = section('Title', h('p', null, 'body'), {foldKey: 'test.c', open: true});
  assert.equal(fold.hasAttribute('open'), true);
  toggle(fold, false);
  assert.equal(localStorage.getItem(key('test.c')), 'false');
  assert.equal(section('Title', h('p'), {foldKey: 'test.c'}).hasAttribute('open'), false);
  for (const k of ['test.a', 'test.b', 'test.c']) localStorage.removeItem(key(k));
}
// Paths under home are abbreviated for reading; the title keeps the full one. A file the
// section header already names is only named; a Copy button goes with commands alone.
assert.equal(shortPath('/home/u/.config/expnote/projects.toml', '/home/u'), '~/.config/expnote/projects.toml');
assert.equal(shortPath('/home/user2/x', '/home/u'), '/home/user2/x');
assert.equal(shortPath('lab: /home/u/data (raw)', '/home/u'), 'lab: ~/data (raw)');
const host = document.createElement('div');
host.append(...rowsNode({rows: [
  {id: 'name', value: 'Demo', change: {file: '/home/u/.config/expnote/projects.toml'}},
  {id: 'profileNote', value: '/home/u/vault/profile.md', change: {file: '/home/u/vault/profile.md'}},
  {id: 'vaultRoot', value: '/home/u/vault', change: {command: 'expnote project rebind x --vault-root <path>'}},
]}, {home: '/home/u', own: ['/home/u/.config/expnote/projects.toml']}));
const byRow = id => host.query(n => n.getAttribute('data-row') === id)[0];
assert.ok(byRow('name').textContent.includes('in projects.toml') && !byRow('name').textContent.includes('.config'));
assert.equal(byRow('name').query(n => n.getAttribute('title') === '/home/u/.config/expnote/projects.toml').length, 1);
assert.ok(byRow('profileNote').textContent.includes('~/vault/profile.md') && !byRow('profileNote').textContent.includes('/home/u'));
assert.equal(byRow('profileNote').query(n => n.getAttribute('title') === '/home/u/vault/profile.md').length, 2);
assert.deepEqual(['name', 'profileNote', 'vaultRoot'].map(id => byRow(id).byTag('button').length), [0, 0, 1]);
// The Copy button goes through ui.js copyText and says how it went.
{
  const {copyMessage} = await import('/research/ui.js');
  const {t} = await import('/research/i18n-research.js');
  const copy = byRow('vaultRoot').byTag('button')[0];
  const copied = [];
  navigator.clipboard.writeText = async (text) => { copied.push(text); };
  copy.dispatch('click');
  await new Promise(resolve => setTimeout(resolve, 0));
  assert.deepEqual(copied, ['expnote project rebind x --vault-root <path>']);
  assert.equal(copy.textContent, t('common.settings.copied'));
  navigator.clipboard.writeText = async () => { throw new Error('denied'); };
  copy.dispatch('click');
  await new Promise(resolve => setTimeout(resolve, 0));
  assert.ok([copyMessage('selected'), copyMessage('failed')].includes(copy.textContent), copy.textContent);
  navigator.clipboard.writeText = async () => {};
}
view.dispose();
console.log('ok');
