// Settings > Backup: the form, saving with a test of the connection, and "back up now".
import assert from 'node:assert/strict';
import {installDom} from './dom_shim.mjs';

installDom();
const {setLang} = await import('/research/i18n-research.js');
setLang('en', {source: 'user'});
const {wireBackupSettings} = await import('/research/backup-settings.js');

const base = {
  configured: true, url: 'https://dav.example.com/dav/', username: 'me', prefix: 'expnote', passwordSource: 'file',
  auto: true, everyHours: 24, keep: 3, running: false, lastSyncedAt: '2026-01-02T03:04:05Z', lastSyncedRevision: 4,
  last: null, nextAt: '2099-01-01T00:00:00Z',
};
let server = {...base};
const sent = [];
let testFails = null;
const api = async () => ({data: server});
const put = async (path, body) => { sent.push([path, body]); server = {...server, ...body, password: undefined}; return {data: server}; };
const post = async (path, body) => {
  sent.push([path, body]);
  if (path === '/backup/test' && testFails) throw testFails;
  if (path === '/backup/run') server = {...server, running: true};
  return {data: server};
};
const waiting = [];
const panel = document.createElement('div');
const page = wireBackupSettings({panel, api, put, post, wait: fn => waiting.push(fn)});
const settle = async () => { for (let i = 0; i < 20; i++) await new Promise(r => setTimeout(r, 0)); };
const byId = id => panel.query(n => n.getAttribute('id') === `backup-${id}`)[0];
const button = label => panel.byTag('button').find(b => b.textContent === label);
const submit = async () => { panel.byTag('form')[0].dispatch('submit'); await settle(); };

await page.open();
assert.equal(byId('url').value, base.url);
assert.equal(byId('password').value, '', 'a password never comes back');
assert.equal(byId('every').value, '24');
assert.ok(panel.textContent.includes('revision 4') && panel.textContent.includes('Next automatic upload'));
assert.equal(page.dirty(), false);

// Saving sends the form once, tests the connection, and empties the password.
byId('password').value = 'app-password';
assert.equal(page.dirty(), true);
button('Back up now').dispatch('click');
await settle();
assert.equal(sent.length, 0, 'unsaved changes come first');
await submit();
assert.deepEqual(sent.map(([path]) => path), ['/backup', '/backup/test']);
assert.deepEqual(sent[0][1], {url: base.url, username: 'me', password: 'app-password', prefix: 'expnote', auto: true, everyHours: 24, keep: 3});
assert.equal(byId('password').value, '');
assert.ok(panel.textContent.includes('The connection works'));
assert.equal(page.dirty(), false);
testFails = Object.assign(new Error('401'), {code: 'WEBDAV_AUTH_FAILED'});
await submit();
assert.ok(panel.textContent.includes('Saved, but the connection does not work: The server refused the account or password.'));

// Back up now: followed until it is done; a failure is said with what to do.
sent.length = 0;
button('Back up now').dispatch('click');
await settle();
assert.deepEqual(sent.map(([path]) => path), ['/backup/run']);
assert.ok(panel.textContent.includes('Uploading…') && button('Back up now').disabled);
server = {...server, running: false, last: {ok: false, at: '2026-01-03T03:04:05Z', error: {code: 'SYNC_REMOTE_CHANGED', message: 'raw'}}};
waiting.shift()();
await settle();
assert.ok(panel.textContent.includes('newer backup from another computer'));
assert.ok(!panel.textContent.includes('Uploading…'));
assert.equal(waiting.length, 0, 'it stops asking');

// Closing drops the draft and the page's state.
byId('prefix').value = 'other';
page.reset();
assert.equal(page.dirty(), false);
assert.equal(panel.childNodes.length, 0);

// Not set up yet: the form starts with a daily upload that keeps three.
server = {...base, configured: false, url: '', username: '', prefix: '', passwordSource: 'none', lastSyncedAt: null, nextAt: null};
await page.open();
assert.ok(panel.textContent.includes('not set up yet') && button('Back up now').disabled);
assert.equal(byId('auto').checked, true);
assert.equal(byId('keep').value, '3');
console.log('ok');
