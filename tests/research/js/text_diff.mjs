// The character diff and the offset mapping that carries an annotation's
// range from the text it was made on to an amended text.
// usage: RESEARCH_STATIC=<static> node --import ./register.mjs text_diff.mjs
import assert from 'node:assert/strict';

const {diffTexts, mapRange, mapThrough} = await import('/research/text-diff.js');

// The range of `quote` (its `nth` occurrence) in `text`.
function rangeOf(text, quote, nth = 0) {
  let at = -1;
  for (let i = 0; i <= nth; i++) at = text.indexOf(quote, at + 1);
  assert.ok(at >= 0, `"${quote}" is in the text`);
  return [at, at + quote.length];
}
function mapped(oldText, newText, quote, nth = 0) {
  const [start, end] = rangeOf(oldText, quote, nth);
  const m = mapRange(oldText, newText, start, end);
  return {...m, text: newText.slice(m.start, m.end)};
}

// Runs cover both texts, in order, and equal runs are equal.
for (const [a, b] of [['', ''], ['abc', ''], ['', 'abc'], ['same', 'same'], ['kitten', 'sitting'], ['a\nb\nc\n', 'a\nc\nd\n']]) {
  const runs = diffTexts(a, b);
  let x = 0, y = 0;
  for (const run of runs) {
    assert.equal(run.a0, x); assert.equal(run.b0, y);
    if (run.eq) assert.equal(a.slice(run.a0, run.a1), b.slice(run.b0, run.b1));
    x = run.a1; y = run.b1;
  }
  assert.equal(x, a.length); assert.equal(y, b.length);
}

// Text inserted before the quote shifts it.
{
  const old = 'Intro line.\nThe model converges after ten epochs.\n';
  const now = 'Intro line, now longer.\nThe model converges after ten epochs.\n';
  assert.deepEqual(mapped(old, now, 'converges after ten'), {start: 34, end: 53, removed: false, text: 'converges after ten'});
}

// A word replaced inside the quote: the quote keeps its ends, the new word in.
{
  const old = 'We saw the quick brown fox jump.';
  const now = 'We saw the slow brown fox jump.';
  const m = mapped(old, now, 'the quick brown fox');
  assert.equal(m.text, 'the slow brown fox');
  assert.equal(m.removed, false);
}

// The whole quote replaced: it maps to the replacement.
{
  const old = 'Learning rate is 0.001 for all runs.';
  const now = 'Learning rate is 3e-4 for all runs.';
  assert.equal(mapped(old, now, '0.001').text, '3e-4');
  const old2 = 'Before. The red car stops. After.';
  const now2 = 'Before. A blue bus waits. After.';
  assert.equal(mapped(old2, now2, 'The red car stops.').text, 'A blue bus waits.');
}

// A deleted paragraph: the quote collapses to where it was.
{
  const old = 'First paragraph.\nSecond paragraph goes away.\nThird paragraph.\n';
  const now = 'First paragraph.\nThird paragraph.\n';
  const m = mapped(old, now, 'goes away');
  assert.equal(m.removed, true);
  assert.equal(m.start, m.end);
  assert.equal(m.start, 'First paragraph.\n'.length);
  // A quote across the deletion keeps the part that survived.
  const across = mapped(old, now, 'paragraph.\nSecond paragraph goes away.\nThird');
  assert.equal(across.text, 'paragraph.\nThird');
}

// A repeated quote: each occurrence maps to its own place.
{
  const old = 'alpha beta. alpha beta. alpha beta.';
  const now = 'alpha beta. gamma. alpha beta. alpha beta.';
  for (const nth of [0, 1, 2]) {
    const m = mapped(old, now, 'alpha beta', nth);
    assert.equal(m.text, 'alpha beta');
    assert.equal(m.start, rangeOf(now, 'alpha beta', nth === 0 ? 0 : nth)[0], `occurrence ${nth}`);
  }
}

// CJK text.
{
  const old = '我们在第三章讨论学习率的选择。结论见下文。';
  const now = '我们在第四章详细讨论学习率的选择。结论见下文。';
  assert.equal(mapped(old, now, '讨论学习率的选择').text, '讨论学习率的选择');
  assert.equal(mapped(old, now, '第三章').text, '第四章');
  const gone = mapped('甲段。\n乙段将被删除。\n丙段。\n', '甲段。\n丙段。\n', '将被删除');
  assert.equal(gone.removed, true);
}

// Insertion exactly at the quote's ends stays outside it.
{
  const old = 'say hello world now';
  const now = 'say XX hello world YY now';
  assert.equal(mapped(old, now, 'hello world').text, 'hello world');
}

// A large text with a small edit is fast and exact (prefix/suffix cut, line
// diff, then characters inside the changed lines).
{
  const lines = Array.from({length: 1200}, (_, i) => `Line ${i} of the long document with some words.\n`);
  lines[900] = 'A unique paragraph that goes away.\n';
  const old = lines.join('');
  const changed = [...lines];
  changed[600] = 'Line 600 of the long document with other words.\n';
  changed.splice(900, 1);
  changed.splice(100, 0, 'An inserted line.\n');
  const now = changed.join('');
  const t0 = Date.now();
  const runs = diffTexts(old, now);
  assert.ok(Date.now() - t0 < 500, 'diff is fast');
  const m = (q, nth = 0) => { const [s, e] = rangeOf(old, q, nth); const r = mapThrough(runs, s, e); return now.slice(r.start, r.end); };
  assert.equal(m('Line 599 of the long'), 'Line 599 of the long');
  assert.equal(m('Line 600 of the long document with some words'), 'Line 600 of the long document with other words');
  assert.equal(mapThrough(runs, ...rangeOf(old, 'unique paragraph')).removed, true);
  assert.equal(m('Line 1199 of'), 'Line 1199 of');
  // Unrelated texts still map without throwing.
  const r = mapRange('x'.repeat(30000), 'y'.repeat(30000), 10, 20);
  assert.deepEqual(r, {start: 0, end: 30000, removed: false});
}

// A deleted paragraph next to an edited one: the deleted one is removed, and
// the edit stays in its own paragraph (no letters matched across lines).
{
  const old = 'We train on CIFAR.\nSeeds were fixed at 42.\nResults are below.\n';
  const now = 'We train on CIFAR.\nFindings are below.\n';
  const gone = mapped(old, now, 'Seeds were fixed at 42.');
  assert.equal(gone.removed, true);
  assert.equal(gone.start, 'We train on CIFAR.\n'.length);
  assert.equal(mapped(old, now, 'are below').text, 'are below');
  assert.equal(mapped(old, now, 'Results').text, 'Findings');
  // The same above the size where lines are diffed first.
  const pad = Array.from({length: 120}, (_, i) => `Filler line ${i} of the document.\n`).join('');
  const big = mapped(pad + old + pad, pad + now + pad, 'Seeds were fixed at 42.');
  assert.equal(big.removed, true);
}

// Small edits around a long paragraph: the rest of it stays in place.
{
  const para = (n, len) => Array.from({length: len}, (_, i) => `w${n}${i}`).join(' ');
  const paras = Array.from({length: 40}, (_, n) => para(n, n === 30 ? 500 : 8));
  const old = paras.join('\n') + '\n';
  const changed = [...paras];
  changed[3] = changed[3].replace('w30', 'w30x');
  changed[30] = changed[30].replace('w30100 ', 'w30100y ');
  changed[35] = changed[35].replace('w350', 'w350z');
  const now = changed.join('\n') + '\n';
  assert.ok(paras[30].length > 2000);
  const m = mapped(old, now, 'w30300 w30301');
  assert.equal(m.text, 'w30300 w30301');
  assert.equal(mapped(old, now, 'w30100 w30101').text, 'w30100y w30101');
}

// Long text added at the end of two neighbouring paragraphs (two figure
// captions with a figure between them): each quote stays in its own paragraph,
// though the untouched text between the additions is shorter than both.
{
  const more = (n) => ' Conclusion: ' + Array.from({length: 40}, (_, i) => `r${n}x${i}`).join(' ') + '.';
  const one = 'Figure 1 Scores during training.', two = 'Figure 2 Final scores of the six runs.';
  const old = `Intro.\n${one}\n\n\n${two}\n\nTable 1.\n`;
  const now = `Intro.\n${one}${more(1)}\n\n\n${two}${more(2)}\n\nTable 1.\n`;
  assert.ok(two.length < more(1).length);
  assert.equal(mapped(old, now, two).text, two);
  assert.equal(mapped(old, now, one).text, one);
  assert.equal(mapped(old, now, 'six runs').text, 'six runs');
  // The same inside one paragraph: a sentence kept between two additions.
  const line = `Before.${more(1)} ${two}${more(2)}\n`;
  assert.equal(mapped(`Before. ${two}\n`, line, two).text, two);
}

console.log('text_diff ok');
