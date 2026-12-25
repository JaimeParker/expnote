// The built-in components of contract 9.5 mounted on a ctx double (contract 9.2): text,
// markdown, metadata, docs, kv, table, media, files, rig-card, metrics. Invented data only.
// usage: RESEARCH_STATIC=<static dir> node --import ./register.mjs components_render.mjs
import assert from 'node:assert/strict';
import {h, mount, makeCtx, fakeApi, statusError, settle, nodeText, byClass, byTag, all, attached} from './components_kit.mjs';

const load = async (name) => (await import(`/research/runs/components/${name}.js`)).default;
const isTag = (tag) => (e) => e.tagName === tag.toUpperCase();
const hrefs = (el) => all(el, isTag('a')).map((a) => a.getAttribute('href'));
const click = (el) => el.dispatch('click');

// ---- text -------------------------------------------------------------------------------------------
{
  const text = await load('text');
  const run = {purpose: 'Why', purpose_html: '<em>Why</em> $x$', relation: '', result: 'ok'};
  const m = await mount(text, {run, options: {field: 'purpose'}});
  const p = byTag(m.el, 'p')[0];
  assert.equal(p.hasAttribute('data-math-text'), true);
  assert.equal(p.innerHTML, '<em>Why</em> $x$', 'the server *_html is used as the page did');
  assert.equal(m.ctx.calls.typeset.length, 1, 'math is typeset');
  const empty = await mount(text, {run, options: {field: 'relation'}});
  assert.equal(nodeText(empty.el), 'TBD', 'no text, no html: the TBD placeholder');
  const plain = await mount(text, {run, options: {field: 'result'}});
  assert.equal(nodeText(plain.el), 'ok');
  m.remount({run: {...run, purpose_html: 'again'}, options: {field: 'purpose'}});
  assert.equal(byTag(m.el, 'p')[0].innerHTML, 'again', 'update(ctx) redraws');
}

// ---- markdown ---------------------------------------------------------------------------------------
{
  const markdown = await load('markdown');
  const m = await mount(markdown, {run: {analysis_html: '<h3>A</h3><table></table>'}, options: {field: 'analysis'}});
  assert.deepEqual(m.ctx.calls.prose, ['<h3>A</h3><table></table>']);
  assert.equal(byClass(m.el, 'runs-prose').length, 1);
  const none = await mount(markdown, {run: {analysis: ''}, options: {field: 'analysis'}});
  assert.equal(nodeText(none.el), 'No analysis');
  assert.equal(byTag(none.el, 'p')[0].getAttribute('data-i18n'), 'runs.run.noAnalysis');
}

// ---- metadata -----------------------------------------------------------------------------------------
{
  const metadata = await load('metadata');
  const meta = {seed: 1, algo: 'sac', wandb_url: 'https://wandb.example/e/p/r', 'robotics.git_commit': 'abc', nested: {a: 1}};
  const m = await mount(metadata, {run: {metadata: meta}, options: {}});
  const items = byTag(m.el, 'li');
  assert.equal(items.length, 5);
  assert.equal(nodeText(items[0]), 'seed: 1');
  assert.equal(nodeText(items[1]), 'algo: sac');
  assert.equal(nodeText(items[4]), 'nested: {"a":1}');
  assert.deepEqual(hrefs(m.el), ['https://wandb.example/e/p/r'], 'wandb_url stays a link');
  assert.equal(byClass(m.el, 'metadata-list').length, 1);
  const filtered = await mount(metadata, {run: {metadata: meta}, options: {exclude_prefixes: ['robotics.']}});
  assert.equal(byTag(filtered.el, 'li').length, 4);
  const only = await mount(metadata, {run: {metadata: meta}, options: {only_prefixes: ['robotics.']}});
  assert.deepEqual(byTag(only.el, 'li').map(nodeText), ['robotics.git_commit: abc']);
  const unsafe = await mount(metadata, {run: {metadata: {wandb_url: 'javascript:alert(1)'}}, options: {}});
  assert.deepEqual(hrefs(unsafe.el), [], 'a non-http wandb_url is text, not a link');
  const empty = await mount(metadata, {run: {metadata: {}}, options: {}});
  assert.equal(nodeText(empty.el), 'No metadata');
}

// ---- docs ---------------------------------------------------------------------------------------------
{
  const docs = await load('docs');
  const run = {docs: [{id: 'doc-a', title: 'A <b>doc</b>', collection_title: 'M', updated_at: '2026-01-01'}]};
  const m = await mount(docs, {run, options: {}});
  assert.ok(m.el.innerHTML.includes('<table data-table="docs">'));
  assert.ok(m.el.innerHTML.includes('data-nav="#/doc/doc-a"'));
  assert.ok(!m.el.innerHTML.includes('<b>'), 'titles are escaped');
  assert.equal(m.ctx.calls.enhance.length, 1);
  assert.deepEqual(m.ctx.calls.enhance[0], {layout: 'fill', frame: true});
  const linked = await mount(docs, {run, ws: 'w1', options: {}});
  assert.ok(linked.el.innerHTML.includes('data-nav="#/w/w1/doc/doc-a"'));
  const none = await mount(docs, {run: {docs: []}, options: {}});
  assert.ok(none.el.innerHTML.includes('runs.table.noDocs'));
}

// ---- kv -----------------------------------------------------------------------------------------------
{
  const kv = await load('kv');
  const template = {fields: [
    {key: 'robotics.success', type: 'ratio', label: ['Success rate', '成功率']},
    {key: 'robotics.payload', type: 'qty', label: ['Payload', '负载']},
    {key: 'robotics.definitions', type: 'kv', label: ['Metric definitions', '指标定义'], columns: [{key: 'settle_band_pct', type: 'float', label: ['Settling band', ''], unit: '%'}]},
    {key: 'robotics.step_response', type: 'kv', requires: ['robotics.definitions'], label: ['Step response', ''], columns: [{key: 'overshoot_pct', type: 'float', label: ['Overshoot', ''], unit: '%'}]},
    {key: 'robotics.operator', type: 'text', label: ['Operator', '']},
    {key: 'robotics.seeds', type: 'list', item: 'int', label: ['Seeds', '']},
  ]};
  const metadata = {
    'robotics.success': {k: 14, n: 20}, 'robotics.payload': {value: 2, unit: 'kg'},
    'robotics.definitions': {settle_band_pct: 2}, 'robotics.step_response': {overshoot_pct: 4.5}, 'robotics.seeds': [1, 2],
  };
  const m = await mount(kv, {run: {metadata}, template, options: {fields: ['robotics.success', 'robotics.payload', 'robotics.operator', 'robotics.seeds']}});
  const labels = all(m.el, isTag('dt')).map(nodeText);
  assert.deepEqual(labels, ['Success rate', 'Payload', 'Seeds'], 'a missing field (operator) is skipped');
  assert.ok(nodeText(m.el).includes('14/20 = 70.0% (Wilson 95% CI 48.1–85.5%)'));
  assert.ok(nodeText(m.el).includes('2 kg'));
  assert.equal(byClass(m.el, 'kv-definitions').length, 0, 'no requiring field: no definitions group');
  // control metrics: the definitions it `requires` are printed first, in their own group.
  const ctl = await mount(kv, {run: {metadata}, template, options: {fields: ['robotics.step_response', 'robotics.definitions']}});
  const groups = byClass(ctl.el, 'kv-body')[0].children;
  assert.equal(groups.length, 2);
  assert.equal(groups[0].getAttribute('class'), 'kv-group kv-definitions');
  assert.equal(nodeText(byTag(groups[0], 'h3')[0]), 'Definitions');
  assert.ok(nodeText(groups[0]).includes('Settling band'));
  assert.ok(nodeText(groups[1]).includes('Overshoot') && nodeText(groups[1]).includes('4.5'));
  assert.equal(all(ctl.el, isTag('dt')).map(nodeText).indexOf('Step response') > all(ctl.el, isTag('dt')).map(nodeText).indexOf('Metric definitions'), true);
  // definitions only appear when something requires them
  const alone = await mount(kv, {run: {metadata}, template, options: {fields: ['robotics.definitions']}});
  assert.equal(byClass(alone.el, 'kv-definitions').length, 0);
  const none = await mount(kv, {run: {metadata: {}}, template, options: {fields: ['robotics.success']}});
  assert.equal(nodeText(none.el), 'Nothing recorded.');
  // a field the template does not define still renders (type inferred)
  const loose = await mount(kv, {run: {metadata: {'x.y': 3}}, template, options: {fields: ['x.y']}});
  assert.deepEqual(all(loose.el, isTag('dt')).map(nodeText), ['x.y']);
}

// ---- table: a table field ----------------------------------------------------------------------------------
{
  const table = await load('table');
  const cols = [{key: 'trial_id', type: 'text', label: 'Trial'}, {key: 'outcome', type: 'enum', values: ['success', 'failure', 'partial'], label: 'Outcome'}, {key: 'duration_s', type: 'float', label: 'Duration (s)'}];
  const rows = [
    {trial_id: 't10', outcome: 'failure', duration_s: 30}, {trial_id: 't2', outcome: 'success', duration_s: 12.5},
    {trial_id: 't3', outcome: 'partial', duration_s: 9}, {trial_id: 't4', outcome: 'success', duration_s: 40},
    {trial_id: 't5', outcome: 'success', duration_s: 11}, {trial_id: 't6', outcome: 'failure', duration_s: 22},
  ];
  const template = {fields: [{key: 'robotics.environment', type: 'table', label: 'Env', columns: cols}]};
  const m = await mount(table, {run: {metadata: {'robotics.environment': rows}}, template, options: {field: 'robotics.environment'}});
  assert.equal(byTag(m.el, 'tr').length, 7);
  assert.equal(m.ctx.calls.fit.length, 1, 'rendered through the shared table component');
  const body = byTag(m.el, 'tbody')[0];
  const firstCells = () => body.children.map((tr) => nodeText(tr.children[0]));
  assert.deepEqual(firstCells(), ['t10', 't2', 't3', 't4', 't5', 't6']);
  const chips = byClass(m.el, 'kv-chip');
  assert.deepEqual([chips[0], chips[1], chips[2]].map((c) => c.getAttribute('data-tone')), ['bad', 'ok', 'warn'], 'outcome chips carry a tone');
  // sort by a column: first click ascending (natural order), second descending
  const sortBtn = (key) => all(m.el, (e) => e.tagName === 'BUTTON' && e.getAttribute('data-key') === key)[0];
  click(sortBtn('trial_id'));
  assert.deepEqual(firstCells(), ['t2', 't3', 't4', 't5', 't6', 't10'], 'numeric-aware text sort');
  click(sortBtn('trial_id'));
  assert.deepEqual(firstCells(), ['t10', 't6', 't5', 't4', 't3', 't2']);
  click(sortBtn('duration_s'));
  assert.deepEqual(firstCells(), ['t3', 't5', 't2', 't6', 't10', 't4'], 'numbers sort as numbers');
  assert.equal(all(m.el, isTag('th'))[2].getAttribute('aria-sort'), 'ascending');
  // the filter box appears from six rows and hides non-matching rows
  const filter = byClass(m.el, 'xt-filter')[0];
  assert.ok(filter, 'a filter for >= 6 rows');
  assert.equal(filter.getAttribute('placeholder'), 'Filter');
  filter.value = 'partial';
  filter.dispatch('input');
  assert.deepEqual(body.children.filter((tr) => !tr.hidden).map((tr) => nodeText(tr.children[0])), ['t3']);
  filter.value = '';
  filter.dispatch('input');
  assert.equal(body.children.filter((tr) => tr.hidden).length, 0);
  // a short table has no filter, an empty one says so
  const short = await mount(table, {run: {metadata: {k: rows.slice(0, 2)}}, template: {fields: [{key: 'k', type: 'table', columns: cols}]}, options: {field: 'k'}});
  assert.equal(byClass(short.el, 'xt-filter').length, 0);
  const empty = await mount(table, {run: {metadata: {}}, template, options: {field: 'robotics.environment'}});
  assert.equal(nodeText(empty.el), 'No rows.');
  // explicit columns win over the field definition; sort state survives update(ctx)
  const own = await mount(table, {run: {metadata: {k: rows}}, template: {fields: [{key: 'k', type: 'table', columns: cols}]}, options: {field: 'k', columns: [{key: 'trial_id', type: 'text', label: 'Only'}]}});
  assert.deepEqual(all(own.el, isTag('th')).map(nodeText), ['Only']);
  click(all(m.el, (e) => e.tagName === 'BUTTON' && e.getAttribute('data-key') === 'trial_id')[0]);
  m.remount({run: {metadata: {'robotics.environment': rows}}, template, options: {field: 'robotics.environment'}});
  assert.equal(all(m.el, isTag('th'))[0].getAttribute('aria-sort'), 'ascending', 'sort state is kept across update');
}

// ---- table: the rows of an artifact -------------------------------------------------------------------------------
{
  const table = await load('table');
  const run = {id: 'run-1', artifacts: [{id: 'art_dir', kind: 'dataset', uri: 'clips/'}, {id: 'art_t', kind: 'trials', uri: 'trials.jsonl'}]};
  const cols = [{key: 'trial_id', type: 'text', label: 'Trial'}, {key: 'outcome', type: 'enum', values: ['success'], label: 'Outcome'}, {key: 'clip', type: 'video', label: 'Clip'}, {key: 'frame', type: 'path', label: 'Frame'}];
  const data = [{trial_id: 't1', outcome: 'success', clip: 'c1.mp4', frame: 'f1.png'}, {trial_id: 't2', outcome: 'invalid_infra', clip: null, frame: 'notes.txt'}];
  const api = fakeApi({'/api/runs/run-1/artifacts/art_t/rows': {rows: data, total: 1200}});
  const m = await mount(table, {run, api, ws: 'w1', options: {artifact_kind: 'trials', base_artifact: 'art_dir', columns: cols}});
  assert.deepEqual(api.calls, ['/api/runs/run-1/artifacts/art_t/rows?offset=0&limit=500'], 'the client names the registered artifact id only');
  assert.equal(byTag(m.el, 'tr').length, 3);
  assert.ok(nodeText(m.el).includes('Showing 2 of 1200 rows.'));
  const img = byTag(m.el, 'img')[0];
  assert.equal(img.getAttribute('src'), '/api/runs/run-1/artifacts/art_dir/file?path=f1.png&ws=w1', 'media cell: directory artifact + ?path=');
  assert.deepEqual(hrefs(m.el).filter((u) => u.includes('c1.mp4')), ['/api/runs/run-1/artifacts/art_dir/file?path=c1.mp4&ws=w1']);
  assert.equal(all(m.el, (e) => e.tagName === 'CODE' && nodeText(e) === 'notes.txt').length, 1, 'a non-media path stays text');
  assert.deepEqual(byClass(m.el, 'kv-chip').map((c) => c.getAttribute('data-tone')), ['ok', 'off']);
  // rows may also come as a bare array; the cache is reused after update()
  const bare = fakeApi({'/api/runs/run-1/artifacts/art_t/rows': data});
  const b = await mount(table, {run, api: bare, options: {artifact_kind: 'trials'}});
  assert.equal(byTag(b.el, 'tr').length, 3);
  assert.deepEqual(all(b.el, isTag('th')).map((th) => nodeText(th)), ['trial_id', 'outcome', 'clip', 'frame'], 'columns are inferred');
  b.remount({run, api: bare, options: {artifact_kind: 'trials'}});
  await settle();
  assert.equal(bare.calls.length, 1);
  // failures
  const big = await mount(table, {run, api: fakeApi({'/api/runs/run-1/artifacts/art_t/rows': statusError(413)}), options: {artifact_kind: 'trials'}});
  assert.equal(nodeText(big.el), 'This table is too large to show.');
  const gone = await mount(table, {run, api: fakeApi({}), options: {artifact_kind: 'trials'}});
  assert.equal(nodeText(gone.el), 'File not found');
  const noArtifact = await mount(table, {run: {id: 'run-1', artifacts: []}, api: fakeApi({}), options: {artifact_kind: 'trials'}});
  assert.equal(nodeText(noArtifact.el), 'No rows.');
  // destroy(): a late answer does not paint
  let release;
  const slow = {get: () => new Promise((resolve) => { release = () => resolve(data); }), url: (p) => p};
  const late = await mount(table, {run, api: slow, options: {artifact_kind: 'trials'}});
  late.handle.destroy();
  release();
  await settle();
  assert.equal(byTag(late.el, 'tr').length, 0);
}

// ---- media -----------------------------------------------------------------------------------------------------------
{
  const media = await load('media');
  const run = {id: 'run-1', artifacts: [
    {id: 'a1', kind: 'video', uri: '/data/c.mp4', metadata: {label: 'Front cam', camera: 'front', t_start: 0, t_end: 8}, media: {url: '/api/runs/run-1/artifacts/a1/file?ws=w1', mime: 'video/mp4', kind: 'video'}},
    {id: 'a2', kind: 'image', uri: '/data/s.png', note: 'Setup', media: {url: '/api/runs/run-1/artifacts/a2/file', mime: 'image/png', kind: 'image'}},
    {id: 'a3', kind: 'pdf', uri: '/data/p.pdf', media: {url: '/api/runs/run-1/artifacts/a3/file', mime: 'application/pdf', kind: 'pdf'}},
    {id: 'a4', kind: 'video', uri: 'https://example.org/v', media: {link: 'https://example.org/v'}},
    {id: 'a5', kind: 'video', uri: 'https://example.org/bad', media: {link: 'javascript:alert(1)'}},
    {id: 'a6', kind: 'bag', uri: '/data/x.bag'},
    {id: 'a7', kind: 'plot', uri: '/data/p.png', media: {url: '/api/runs/run-1/artifacts/a7/file', mime: 'image/png', kind: 'image'}},
  ]};
  const info = {'/api/runs/run-1/artifacts/a1/info': {exists: false}, '/api/runs/run-1/artifacts/a2/info': statusError(404)};
  const api = fakeApi(info);
  const m = await mount(media, {run, api, options: {artifact_kinds: ['video', 'image', 'pdf']}});
  const cards = byTag(m.el, 'figure');
  assert.equal(cards.length, 4, 'a5 (unsafe link) and a6/a7 (other kind / not media) are not shown');
  assert.equal(byClass(m.el, 'media-grid')[0].getAttribute('data-layout'), 'grid');
  const video = byTag(m.el, 'video')[0];
  assert.equal(video.getAttribute('src'), '/api/runs/run-1/artifacts/a1/file?ws=w1', 'the server url is used as given (ws included)');
  assert.equal(video.hasAttribute('controls'), true);
  assert.equal(video.getAttribute('preload'), 'metadata');
  assert.equal(nodeText(byTag(cards[0], 'figcaption')[0]), 'Front cam front · 0–8');
  const img = byTag(m.el, 'img')[0];
  assert.equal(img.getAttribute('src'), '/api/runs/run-1/artifacts/a2/file');
  assert.equal(img.parentNode.getAttribute('class'), 'image-trigger', 'wrapped like the figure viewer expects');
  assert.deepEqual(hrefs(m.el).filter((u) => u.includes('a3')), ['/api/runs/run-1/artifacts/a3/file']);
  const pdf = all(m.el, (e) => e.tagName === 'A' && e.getAttribute('href').includes('a3'))[0];
  assert.equal(nodeText(pdf), 'Open PDF');
  assert.equal(pdf.getAttribute('rel'), 'noopener', 'a PDF opens in a new tab and is never embedded');
  assert.equal(byTag(m.el, 'iframe').length + byTag(m.el, 'embed').length + byTag(m.el, 'object').length, 0);
  const remote = all(m.el, (e) => e.tagName === 'A' && e.getAttribute('href') === 'https://example.org/v')[0];
  assert.equal(nodeText(remote), 'Open link');
  assert.equal(remote.getAttribute('rel'), 'noreferrer noopener');
  // a file that fails to load: gone vs. outside the allowed folders (info 200 {exists:false} vs 404)
  video.dispatch('error');
  await settle();
  assert.deepEqual(api.calls, ['/api/runs/run-1/artifacts/a1/info'], 'the info route is asked without ws (ctx.api adds it)');
  assert.equal(nodeText(byClass(cards[0], 'media-slot')[0]), 'File not found');
  img.dispatch('error');
  await settle();
  assert.equal(nodeText(byClass(cards[1], 'media-slot')[0]), 'File is outside the allowed folders');
  // options: kinds filter, list layout, no media
  const listed = await mount(media, {run, options: {artifact_kinds: ['plot'], layout: 'list'}});
  assert.equal(byTag(listed.el, 'figure').length, 1);
  assert.equal(byClass(listed.el, 'media-grid')[0].getAttribute('data-layout'), 'list');
  const none = await mount(media, {run: {id: 'r', artifacts: [{id: 'z', kind: 'bag', uri: '/x'}]}, options: {}});
  assert.equal(nodeText(none.el), 'No media attached.');
}

// ---- files --------------------------------------------------------------------------------------------------------------
{
  const files = await load('files');
  const run = {id: 'run-1', artifacts: [
    {id: 'b1', kind: 'bag', uri: '/data/ep1.mcap', size_bytes: 3 * 1024 * 1024, sha256: 'ab'.repeat(32)},
    {id: 'b2', kind: 'log', uri: 'logs/run.log', note: 'Controller log'},
    {id: 'b3', kind: 'bag', uri: 'https://store.example/ep2.mcap'},
    {id: 'v1', kind: 'viewer-link', uri: 'foxglove://open?ds=1', metadata: {tool: 'foxglove', label: 'Replay'}},
    {id: 'v2', kind: 'viewer-link', uri: 'javascript:alert(1)'},
    {id: 'p1', kind: 'plot', uri: '/data/p.png'},
  ]};
  const template = {fields: [
    {key: 'robotics.viewer_links', type: 'table', columns: [{key: 'tool', type: 'enum'}, {key: 'label', type: 'text'}, {key: 'url', type: 'url'}]},
    {key: 'robotics.data_notes', type: 'longtext', label: ['Data notes', '']},
  ]};
  const metadata = {'robotics.viewer_links': [{tool: 'rerun', label: 'Rerun', url: 'https://rerun.example/x'}, {tool: 'other', label: 'bad', url: 'javascript:alert(1)'}], 'robotics.data_notes': 'Cleaned.'};
  const api = fakeApi({'/api/runs/run-1/artifacts/b1/info': {exists: true, hash_ok: false}});
  const m = await mount(files, {run: {...run, metadata}, template, api, options: {artifact_kinds: ['bag', 'log', 'viewer-link'], fields: ['robotics.viewer_links', 'robotics.data_notes']}});
  const chips = byClass(m.el, 'file-chip');
  assert.equal(chips.length, 3, 'bag, log and the remote bag; the plot is not of a listed kind');
  assert.ok(nodeText(chips[0]).includes('/data/ep1.mcap') && nodeText(chips[0]).includes('3.0 MB'));
  assert.equal(nodeText(chips[1]).includes('Controller log'), true);
  assert.equal(nodeText(byClass(chips[1], 'file-hash')[0]), 'No hash recorded');
  const hash = byClass(chips[0], 'file-hash')[0];
  assert.equal(hash.getAttribute('title'), `sha256:${'ab'.repeat(32)}`);
  assert.ok(nodeText(hash).startsWith('sha256:abababab'));
  click(hash);
  await settle();
  assert.deepEqual(api.calls, ['/api/runs/run-1/artifacts/b1/info?verify=1']);
  assert.equal(nodeText(hash), 'File changed');
  assert.equal(hash.getAttribute('data-state'), 'changed');
  assert.equal(byClass(chips[2], 'file-copy').length, 0, 'a remote uri has no copy-path or hash chip');
  assert.deepEqual(hrefs(chips[2]), ['https://store.example/ep2.mcap']);
  let copied = null;
  Object.defineProperty(globalThis, 'navigator', {value: {clipboard: {writeText: async (v) => { copied = v; }}}, configurable: true});
  const copy = byClass(chips[0], 'file-copy')[0];
  assert.equal(nodeText(copy), 'Copy path');
  click(copy);
  await settle();
  assert.equal(copied, '/data/ep1.mcap');
  assert.equal(nodeText(copy), 'Copied', 'the button says it copied');
  navigator.clipboard.writeText = async () => { throw new Error('denied'); };
  click(copy);
  await settle();
  assert.ok(['Press Ctrl+C', 'Copy failed'].includes(nodeText(copy)), nodeText(copy));
  // viewer links: artifacts and table fields, http(s) and foxglove:// only
  const links = byClass(m.el, 'files-links')[0];
  assert.deepEqual(hrefs(links), ['foxglove://open?ds=1', 'https://rerun.example/x']);
  for (const a of all(links, isTag('a'))) assert.equal(a.getAttribute('rel'), 'noreferrer noopener');
  assert.ok(nodeText(m.el).includes('Cleaned.'), 'other fields render as labelled values');
  const empty = await mount(files, {run: {id: 'r', artifacts: []}, options: {}});
  assert.equal(nodeText(empty.el), 'No files recorded.');
  // verify failures: file gone, outside the roots
  const gone = fakeApi({'/api/runs/run-1/artifacts/b1/info': {exists: false}});
  const g = await mount(files, {run, api: gone, options: {artifact_kinds: ['bag']}});
  click(byClass(g.el, 'file-hash')[0]); await settle();
  assert.equal(nodeText(byClass(g.el, 'file-hash')[0]), 'File not found');
  const out = await mount(files, {run, api: fakeApi({}), options: {artifact_kinds: ['bag']}});
  click(byClass(out.el, 'file-hash')[0]); await settle();
  assert.equal(nodeText(byClass(out.el, 'file-hash')[0]), 'File is outside the allowed folders');
  const ok = await mount(files, {run, api: fakeApi({'/api/runs/run-1/artifacts/b1/info': {exists: true, hash_ok: true}}), options: {artifact_kinds: ['bag']}});
  click(byClass(ok.el, 'file-hash')[0]); await settle();
  assert.equal(nodeText(byClass(ok.el, 'file-hash')[0]), 'Hash matches');
}

// ---- rig-card ----------------------------------------------------------------------------------------------------------------
{
  const rig = await load('rig-card');
  const template = {rig: {fields: [
    {key: 'platform', type: 'kv', label: ['Platform', ''], columns: [{key: 'name', type: 'text', label: ['Name', '']}, {key: 'serial', type: 'text', label: ['Serial', '']}]},
    {key: 'sensors', type: 'table', label: ['Sensors', ''], columns: [{key: 'id', type: 'text', label: ['Id', '']}]},
  ]}};
  const content = {platform: {name: 'arm-a', serial: 'S1'}, sensors: [{id: 'cam0'}], extra_key: 'kept'};
  const routes = {
    '/api/rigs/rig-arm-a': {id: 'rig-arm-a', title: 'Arm A', current_rev: 4, deleted: false, revisions: []},
    '/api/rigs/rig-arm-a/revisions/3': {id: 'rig-arm-a', rev: 3, content},
  };
  const api = fakeApi(routes);
  const run = {id: 'r', metadata: {'robotics.rig': {id: 'rig-arm-a', rev: 3}}};
  const m = await mount(rig, {run, template, api, options: {field: 'robotics.rig'}});
  assert.deepEqual(api.calls, ['/api/rigs/rig-arm-a', '/api/rigs/rig-arm-a/revisions/3']);
  assert.ok(nodeText(m.el).includes('Rig rig-arm-a · revision 3'));
  assert.deepEqual(all(m.el, (e) => e.tagName === 'DT' && e.parentNode.parentNode.getAttribute('class') === 'kv-list').map(nodeText), ['Platform', 'Sensors', 'extra_key'], 'template rig fields in order, then unknown keys');
  assert.ok(nodeText(m.el).includes('arm-a') && nodeText(m.el).includes('kept'));
  assert.equal(byClass(m.el, 'rig-newer').length, 1);
  assert.ok(nodeText(m.el).includes('A newer revision (4) exists.'));
  assert.deepEqual(hrefs(byClass(m.el, 'rig-newer')[0]), ['/api/rigs/rig-arm-a/revisions/4']);
  // update(ctx) with the same pin does not refetch
  m.remount({run, template, api, options: {field: 'robotics.rig'}});
  await settle();
  assert.equal(api.calls.length, 2);
  // current revision, deleted rig
  const cur = await mount(rig, {run: {id: 'r', metadata: {'robotics.rig': {id: 'rig-arm-a', rev: 4}}}, template, options: {field: 'robotics.rig'}, api: fakeApi({
    '/api/rigs/rig-arm-a': {id: 'rig-arm-a', current_rev: 4, deleted: true}, '/api/rigs/rig-arm-a/revisions/4': {rev: 4, content: {}}})});
  assert.equal(byClass(cur.el, 'rig-newer').length, 0);
  assert.equal(byClass(cur.el, 'rig-deleted').length, 1);
  assert.ok(nodeText(cur.el).includes('This rig was deleted.') && nodeText(cur.el).includes('Nothing recorded.'));
  // a pin without rev uses the current one; unknown rig; no pin
  const pinless = await mount(rig, {run: {id: 'r', metadata: {'robotics.rig': {id: 'rig-arm-a'}}}, template, options: {field: 'robotics.rig'}, api: fakeApi({
    '/api/rigs/rig-arm-a': {current_rev: 4}, '/api/rigs/rig-arm-a/revisions/4': {rev: 4, content: {platform: {name: 'n'}}}})});
  assert.ok(nodeText(pinless.el).includes('revision 4'));
  const missing = await mount(rig, {run: {id: 'r', metadata: {'robotics.rig': {id: 'ghost', rev: 1}}}, template, options: {field: 'robotics.rig'}, api: fakeApi({})});
  assert.equal(nodeText(missing.el), 'Rig ghost was not found.');
  const unset = await mount(rig, {run: {id: 'r', metadata: {}}, template, options: {field: 'robotics.rig'}, api: fakeApi({})});
  assert.equal(nodeText(unset.el), 'Nothing recorded.');
}

// ---- metrics (W&B and TensorBoard panels) ------------------------------------------------------------------------------------
{
  const metrics = await load('metrics');
  const plotted = [];
  globalThis.window.Plotly = {newPlot: async (id) => { plotted.push(id); }};
  const realGetElementById = document.getElementById;
  document.getElementById = (id) => realGetElementById(id) || {id};
  const groups = [{name: 'train', charts: [{metric: 'loss', x: [1, 2], y: [1, 0.5]}, {metric: 'reward', x: [1], y: [3]}]}];
  assert.deepEqual(metrics.needs, ['live']);
  const api = fakeApi({
    '/api/runs/run-1/wandb': (path) => (path.includes('cached_only') ? {available: false} : {available: true, cached: false, run_path: 'e/p/r', groups, samples: 12}),
  });
  const run = {id: 'run-1', collection_id: 'collection-1', relation: 'After [[run-0]]', metadata: {wandb_url: 'https://wandb.example/e/p/r'}};
  const m = await mount(metrics, {run, api, options: {source: 'wandb'}});
  assert.equal(api.calls[0], '/api/runs/run-1/wandb?cached_only=true', 'a cached panel is looked up first');
  const byId = (id) => all(m.el, (e) => e.getAttribute('id') === id)[0];
  for (const id of ['wandbFetch', 'wandbCompare', 'wandbCacheBadge', 'wandbStatus', 'wandbCharts', 'wandbCompareResults']) assert.ok(byId(id), id);
  assert.equal(nodeText(byId('wandbStatus')), 'Fetch to plot');
  assert.equal(byId('wandbCompare').hasAttribute('disabled'), true);
  click(byId('wandbFetch'));
  await settle(12);
  assert.ok(api.calls.includes('/api/runs/run-1/wandb?refresh=true'));
  assert.equal(nodeText(byId('wandbStatus')), 'e/p/r: 1 groups, 12 samples (live)');
  assert.equal(byId('wandbStatus').dataset.dynamic, 'wandb');
  assert.equal(byId('wandbCacheBadge').dataset.cached, 'false');
  assert.equal(byId('wandbCompare').disabled, false);
  assert.deepEqual(plotted.sort(), ['wandb-chart-split-0-0', 'wandb-chart-split-0-1']);
  assert.equal(byClass(byId('wandbCharts'), 'wandb-chart-title').map(nodeText).join(), 'loss,reward');
  // a language switch / save redraws from the fetched data without a new request
  const before = api.calls.length;
  m.remount({run, api, options: {source: 'wandb'}});
  assert.equal(api.calls.length, before);
  assert.equal(nodeText(byId('wandbStatus')), 'e/p/r: 1 groups, 12 samples (live)');
  m.handle.destroy();
  // TensorBoard keeps its own ids
  const tb = fakeApi({'/api/runs/run-1/tensorboard': (path) => (path.includes('cached_only') ? {available: true, cached: true, source: '/tb', groups} : {})});
  const t = await mount(metrics, {run: {...run, metadata: {tensorboard_dir: '/tb'}}, api: tb, options: {source: 'tensorboard'}});
  const tid = (id) => all(t.el, (e) => e.getAttribute('id') === id)[0];
  for (const id of ['tensorboardFetch', 'tensorboardCacheBadge', 'tensorboardStatus', 'tensorboardCharts']) assert.ok(tid(id), id);
  assert.equal(nodeText(tid('tensorboardStatus')), '/tb: 1 groups (cached)', 'the cache is shown on load');
  assert.equal(tid('tensorboardCacheBadge').dataset.cached, 'true');
  assert.equal(all(t.el, (e) => e.getAttribute('id') === 'wandbCompare').length, 0, 'no compare button on TensorBoard');
  t.handle.destroy();
  document.getElementById = realGetElementById;
}

console.log('ok');
