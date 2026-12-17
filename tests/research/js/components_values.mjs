// Field-type formatting shared by the components: the Wilson reference table of contract 4.1,
// the typed value renderer, and the link safety rules. Invented data only.
// usage: RESEARCH_STATIC=<static dir> node --import ./register.mjs components_values.mjs
import assert from 'node:assert/strict';
import {h, makeCtx, nodeText, byClass, byTag, all} from './components_kit.mjs';
const S = await import('/research/runs/components/shared.js');
const ctx = makeCtx();

// ---- Wilson 95% CI: the six reference values of the contract --------------------------------
{
  const table = [[14, 20, '48.1', '85.5'], [11, 20, '34.2', '74.2'], [0, 10, '0.0', '27.8'], [10, 10, '72.2', '100.0'], [5, 5, '56.6', '100.0'], [45, 50, '78.6', '95.7']];
  for (const [k, n, lo, hi] of table) {
    const text = S.ratioText(ctx, {k, n});
    assert.equal(text, `${k}/${n} = ${(100 * k / n).toFixed(1)}% (Wilson 95% CI ${lo}–${hi}%)`, `${k}/${n}`);
  }
  assert.equal(S.ratioText(ctx, {k: 0, n: 0}), '0/0', 'n = 0 renders 0/0');
  assert.equal(S.ratioText(ctx, {k: 7, n: 5}), '{"k": 7, "n": 5}', 'k > n is a validation problem, shown as JSON like the Python formatter does');
  assert.match(S.ratioText(ctx, {k: 14, n: 20, ci_level: 0.99}), /Wilson 99% CI/);
  assert.match(S.ratioText(ctx, {k: 14, n: 20, ci_level: 0.9}), /Wilson 90% CI 5[0-9]\.\d–8[0-9]\.\d%/);
  const wide = S.wilson(14, 20, 0.99), narrow = S.wilson(14, 20, 0.9);
  assert.ok(wide.lo < narrow.lo && wide.hi > narrow.hi, 'higher level, wider interval');
  // Clopper-Pearson is accepted in storage but not rendered in v1: plain k/n plus a note.
  assert.equal(S.ratioText(ctx, {k: 14, n: 20, ci_method: 'clopper-pearson'}), '14/20 CI method not available');
  assert.equal(S.ratioText(ctx, {k: '3', n: '4'}), '{"k": "3", "n": "4"}', 'k and n are integers (the Python formatter shows anything else as JSON)');
  assert.equal(S.ratioText(ctx, 'nope'), 'nope');
}

// ---- typed values -------------------------------------------------------------------------------
{
  const render = (def, value) => S.renderValue(ctx, def, value);
  assert.equal(nodeText(render({type: 'qty'}, {value: 12, unit: 'N'})), '12 N');
  assert.equal(nodeText(render({type: 'qty'}, {value: 3.5})), '3.5');
  assert.equal(nodeText(render({type: 'bool'}, true)), 'yes');
  assert.equal(nodeText(render({type: 'bool'}, false)), 'no');
  assert.equal(nodeText(render({type: 'int'}, '3')), '3', 'a numeric string is shown as a number');
  assert.equal(nodeText(render({type: 'float', unit: 'mm'}, 1.25)), '1.25 mm');
  const status = render({type: 'enum', values: ['a', {id: 'success', label: ['Succeeded', '成功']}]}, 'success');
  assert.equal(nodeText(status), 'Succeeded');
  assert.equal(status.getAttribute('data-tone'), 'ok');
  assert.equal(render({type: 'enum', values: ['x']}, 'zzz').getAttribute('data-tone'), null);
  assert.equal(nodeText(render({type: 'enum', values: ['x']}, 'zzz')), 'zzz', 'an unknown enum value is still shown');
  const list = render({type: 'list', item: 'int'}, [1, 2, 3]);
  assert.equal(byClass(list, 'kv-chip').length, 3);
  assert.equal(nodeText(render({type: 'longtext'}, 'a\nb')), 'a\nb');
  assert.equal(render({type: 'path'}, '/data/a.bag').tagName, 'CODE');
  // ref-run: the id or [[id]] becomes a hash link; a linked workspace keeps its prefix.
  const run = render({type: 'ref-run'}, '[[run-b]]');
  assert.equal(run.getAttribute('href'), '#/run/run-b');
  assert.equal(S.renderValue(makeCtx({ws: 'w1'}), {type: 'ref-run'}, 'run-b').getAttribute('href'), '#/w/w1/run/run-b');
  assert.equal(nodeText(render({type: 'ref-rig'}, {id: 'rig-a', rev: 3})), 'Rig rig-a · revision 3');
  // kv: known columns first (in column order), unknown keys after, empty ones skipped.
  const kv = render({type: 'kv', columns: [{key: 'b', type: 'text', label: 'B'}, {key: 'a', type: 'int', label: 'A'}]}, {a: 1, z: 'extra', b: 'two', skip: ''});
  assert.deepEqual(all(kv, (e) => e.tagName === 'DT').map(nodeText), ['B', 'A', 'z']);
  // table: goes through the shared table component (fitTable) and keeps column order.
  const calls = ctx.calls.fit.length;
  const tbl = render({type: 'table', key: 'k', columns: [{key: 'n', type: 'text', label: 'Name'}, {key: 'v', type: 'float', label: 'Value'}]}, [{n: 'kp', v: 1.5}, {n: 'kd', v: 0.2}]);
  assert.equal(ctx.calls.fit.length, calls + 1);
  assert.deepEqual(all(tbl, (e) => e.tagName === 'TH').map(nodeText), ['Name', 'Value']);
  assert.equal(byTag(tbl, 'tr').length, 3);
  assert.equal(all(tbl, (e) => e.tagName === 'TH')[1].getAttribute('data-col'), 'fit');
  // json: escape hatch as text, never markup.
  const json = render({type: 'json'}, {a: '<img onerror=x>'});
  assert.equal(json.tagName, 'PRE');
  assert.equal(byTag(json, 'img').length, 0);
  assert.equal(render({type: 'no-such-type'}, 5).tagName, 'PRE', 'an unknown type falls back to json');
}

// ---- links: http(s) only for url fields; viewer links may also be foxglove:// --------------------
{
  const a = S.renderValue(ctx, {type: 'url'}, 'https://example.org/x');
  assert.equal(a.tagName, 'A');
  assert.equal(a.getAttribute('rel'), 'noreferrer noopener');
  for (const bad of ['javascript:alert(1)', 'data:text/html,x', 'foxglove://open?x=1', 'ftp://x', 'http:', '//evil']) {
    assert.equal(S.renderValue(ctx, {type: 'url'}, bad).tagName, 'SPAN', bad);
  }
  assert.equal(S.link(ctx, 'foxglove://open?ds=1', 'fox', {schemes: 'viewer'}).tagName, 'A');
  assert.equal(S.link(ctx, 'javascript:alert(1)', 'x', {schemes: 'viewer'}).tagName, 'SPAN');
  assert.equal(S.isViewerUrl('rerun+http://x'), false);
}

// ---- small helpers -----------------------------------------------------------------------------------
{
  assert.equal(S.formatBytes(512), '512 B');
  assert.equal(S.formatBytes(2048), '2.0 KB');
  assert.equal(S.formatBytes(5 * 1024 * 1024), '5.0 MB');
  assert.equal(S.baseName('/data/run/clip.mp4?x=1'), 'clip.mp4');
  assert.equal(S.baseName('logs/'), 'logs');
  assert.equal(S.apiPath('/api/runs/r/artifacts/a/file?path=x&ws=w1'), '/api/runs/r/artifacts/a/file?path=x');
  assert.equal(S.apiPath('/api/runs/r/artifacts/a/file?ws=w1'), '/api/runs/r/artifacts/a/file');
  assert.equal(S.present(0), true); assert.equal(S.present(false), true);
  assert.equal(S.present(''), false); assert.equal(S.present([]), false); assert.equal(S.present({}), false);
  assert.equal(S.artifactsOf(makeCtx({run: {artifacts: [{id: 'a', kind: 'video'}, {id: 'b', kind: 'log'}, {id: 'c', kind: 'video', deleted_at: 'x'}]}}), ['video']).length, 1);
}
console.log('ok');
