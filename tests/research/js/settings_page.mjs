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
  if (path === '/settings-info') return {data: {project: null, agents: null, sources: {rows: [{id: 'mediaRoots', value: [], change: {command: 'expnote run-media add-root <dir>'}}]}, semantic: {rows: []}, backup: {rows: [], error: 'CONFIG_INVALID'}, about: {rows: []}, storage: {}}};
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
view.dispose();
console.log('ok');
