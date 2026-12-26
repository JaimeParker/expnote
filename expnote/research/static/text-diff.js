// A character diff of two texts and the mapping of offsets through it: where
// a range of the old text sits in the new one. Pure functions, no DOM.
//
// diffTexts(oldText, newText) -> runs [{eq, a0, a1, b0, b1}]: consecutive,
//   covering both texts; `eq` runs are identical, the others replace
//   old[a0, a1) by new[b0, b1) (either side may be empty).
// mapThrough(runs, start, end) / mapRange(oldText, newText, start, end)
//   -> {start, end, removed}.
//
// The texts are canonical page texts (up to ~50k chars) and the edits small:
// the common lines at both ends are cut first, the rest is diffed by line,
// the lines of each changed block are paired by likeness, and only a pair is
// diffed by character (Myers' O(ND) diff), so letters never match by chance
// across lines: a deleted paragraph reads as deleted. reanchor.py does the
// same in Markdown source space.

// Above these the diff gives up on detail and keeps one coarse replacement.
const CHAR_LIMIT = 4000; // old + new chars diffed character by character
const MAX_EDITS = 2000; // edit distance a Myers pass follows
const PAIR_LIMIT = 2500; // old lines x new lines a changed block pairs by likeness
const LIKE = 0.5; // likeness two changed lines need to be diffed by character
const CHANCE = 8; // equal chars in a row that two different texts may share by chance

// Myers' diff of two sequences (strings or arrays, compared with ===):
// ['=', '-', '+'] per element in order, or null past `maxD` edits.
function myers(a, b, maxD) {
  const n = a.length, m = b.length, max = Math.min(n + m, maxD);
  const off = max + 1;
  const v = new Int32Array(2 * max + 3);
  const trace = [];
  let found = -1;
  for (let d = 0; d <= max && found < 0; d++) {
    trace.push(v.slice(off - d - 1, off + d + 2)); // v before step d, k in [-d-1, d+1]
    for (let k = -d; k <= d; k += 2) {
      let x = (k === -d || (k !== d && v[off + k - 1] < v[off + k + 1])) ? v[off + k + 1] : v[off + k - 1] + 1;
      let y = x - k;
      while (x < n && y < m && a[x] === b[y]) { x++; y++; }
      v[off + k] = x;
      if (x >= n && y >= m) { found = d; break; }
    }
  }
  if (found < 0) return null;
  const ops = [];
  let x = n, y = m;
  for (let d = found; d >= 0; d--) {
    const prev = trace[d], at = (k) => prev[k + d + 1];
    const k = x - y;
    const prevK = (k === -d || (k !== d && at(k - 1) < at(k + 1))) ? k + 1 : k - 1;
    const prevX = d === 0 ? 0 : at(prevK), prevY = d === 0 ? 0 : prevX - prevK;
    while (x > prevX && y > prevY) { ops.push('='); x--; y--; }
    if (d > 0) { if (x === prevX) { ops.push('+'); y--; } else { ops.push('-'); x--; } }
  }
  return ops.reverse();
}

// Runs from per-element ops, with old/new element sizes (1 for chars, the
// line length for lines) and starting offsets.
function runsOf(ops, aSize, bSize, a0 = 0, b0 = 0) {
  const runs = [];
  let i = 0, j = 0, x = a0, y = b0;
  for (const op of ops) {
    const eq = op === '=';
    let last = runs[runs.length - 1];
    if (!last || last.eq !== eq) { last = {eq, a0: x, a1: x, b0: y, b1: y}; runs.push(last); }
    if (op !== '+') { x += aSize(i++); last.a1 = x; }
    if (op !== '-') { y += bSize(j++); last.b1 = y; }
  }
  return runs;
}

function changeRun(a0, a1, b0, b1) { return {eq: false, a0, a1, b0, b1}; }

// The lengths [p, s] of the common prefix and suffix of `a` and `b` (not
// overlapping); with `lines`, cut back to whole lines.
function commonEnds(a, b, lines = false) {
  const limit = Math.min(a.length, b.length);
  let p = 0;
  while (p < limit && a.charCodeAt(p) === b.charCodeAt(p)) p++;
  let s = 0;
  while (s < limit - p && a.charCodeAt(a.length - 1 - s) === b.charCodeAt(b.length - 1 - s)) s++;
  if (lines) {
    p = a.lastIndexOf('\n', p - 1) + 1;
    const lineStart = (t, i) => i === 0 || t[i - 1] === '\n';
    while (s > 0 && !(lineStart(a, a.length - s) && lineStart(b, b.length - s))) s--;
  }
  return [p, s];
}

// Runs of a[...] -> b[...] (at offsets a0, b0): the common ends equal, the
// middle from `inner(middleA, middleB, a0, b0)`.
function trimmedRuns(a, b, a0, b0, inner, lines = false) {
  const [p, s] = commonEnds(a, b, lines);
  const runs = [{eq: true, a0, a1: a0 + p, b0, b1: b0 + p}];
  if (a.length - s > p || b.length - s > p) runs.push(...inner(a.slice(p, a.length - s), b.slice(p, b.length - s), a0 + p, b0 + p));
  runs.push({eq: true, a0: a0 + a.length - s, a1: a0 + a.length, b0: b0 + b.length - s, b1: b0 + b.length});
  return runs;
}

// One changed pair of lines, by character.
function charRuns(a, b, a0, b0) {
  return trimmedRuns(a, b, a0, b0, (x, y, x0, y0) => {
    const coarse = [changeRun(x0, x0 + x.length, y0, y0 + y.length)];
    if (!x.length || !y.length || x.length + y.length > CHAR_LIMIT) return coarse;
    const ops = myers(x, y, MAX_EDITS);
    return ops ? runsOf(ops, () => 1, () => 1, x0, y0) : coarse;
  });
}

const linesOf = (text) => text.match(/[^\n]*\n|[^\n]+/g) || [];

// Dice coefficient of two lines' character bigrams.
function bigrams(line) {
  const text = line.replace(/\r?\n$/, ''), grams = new Map();
  for (let i = 0; i < text.length - 1; i++) {
    const gram = text.slice(i, i + 2);
    grams.set(gram, (grams.get(gram) || 0) + 1);
  }
  return grams;
}
function likeness(x, y) {
  let total = 0, both = 0;
  for (const n of x.values()) total += n;
  for (const n of y.values()) total += n;
  for (const [gram, n] of x) both += Math.min(n, y.get(gram) || 0);
  return total ? (2 * both) / total : 0;
}

// A changed block of lines cut into [i1, i2, j1, j2] pieces, in order: one old
// and one new line alike enough to diff by character, lines on one side only
// (pure deletions and insertions), and leftovers too unlike to pair. The most
// alike pair is taken first, then each side of it (difflib's fancy replace).
function pairs(la, lb) {
  const n = la.length, m = lb.length;
  if (n * m > PAIR_LIMIT) return n === m ? la.map((_, i) => [i, i + 1, i, i + 1]) : [[0, n, 0, m]];
  const gb = lb.map(bigrams);
  const like = la.map((line) => { const ga = bigrams(line); return gb.map((g) => likeness(ga, g)); });
  const out = [];
  const split = (i1, i2, j1, j2) => {
    if (i1 === i2 || j1 === j2 || (i2 - i1 === 1 && j2 - j1 === 1)) {
      if (i1 < i2 || j1 < j2) out.push([i1, i2, j1, j2]);
      return;
    }
    let best = LIKE, at = null;
    for (let i = i1; i < i2; i++) for (let j = j1; j < j2; j++) if (like[i][j] > best) { best = like[i][j]; at = [i, j]; }
    if (!at) { out.push([i1, i2, j1, j2]); return; }
    const [i, j] = at;
    split(i1, i, j1, j);
    out.push([i, i + 1, j, j + 1]);
    split(i + 1, i2, j + 1, j2);
  };
  split(0, n, 0, m);
  return out;
}

// The middle (no common lines at the ends) by line, then each changed block
// by its pairs of lines.
function lineRuns(a, b, a0, b0) {
  const la = linesOf(a), lb = linesOf(b);
  const ops = myers(la, lb, MAX_EDITS);
  if (!ops) return [changeRun(a0, a0 + a.length, b0, b0 + b.length)];
  const startsOf = (lines, at) => { const s = [at]; for (const line of lines) s.push(at += line.length); return s; };
  const sa = startsOf(la, a0), sb = startsOf(lb, b0);
  const runs = [];
  let i = 0, j = 0;
  for (const run of runsOf(ops, (x) => la[x].length, (y) => lb[y].length, a0, b0)) {
    const i1 = i, j1 = j;
    while (sa[i] < run.a1) i++;
    while (sb[j] < run.b1) j++;
    if (run.eq) { runs.push(run); continue; }
    for (const [x1, x2, y1, y2] of pairs(la.slice(i1, i), lb.slice(j1, j))) {
      const [p0, p1, q0, q1] = [sa[i1 + x1], sa[i1 + x2], sb[j1 + y1], sb[j1 + y2]];
      if (x2 - x1 === 1 && y2 - y1 === 1) runs.push(...charRuns(a.slice(p0 - a0, p1 - a0), b.slice(q0 - b0, q1 - b0), p0, q0));
      else runs.push(changeRun(p0, p1, q0, q1));
    }
  }
  return runs;
}

// Drop empty runs and join neighbouring equal ones, and fold a short equality
// between two changes into them (a word rewritten shares letters by chance
// with the old one; those letters are not "the same text"). The rule is
// diff-match-patch's: an equality shorter than the changes on both sides goes.
// But only one that can be chance: a longer one, or one with a line break in it
// (letters are matched inside a pair of lines only), is text that was kept,
// however much was written before and after it.
// Neighbouring changes stay apart: a deleted line next to an edited one is
// still a deletion of its own.
function joined(runs) {
  const out = [];
  for (const run of runs) {
    if (run.a1 <= run.a0 && run.b1 <= run.b0) continue;
    const last = out[out.length - 1];
    if (last && last.eq && run.eq) { last.a1 = run.a1; last.b1 = run.b1; }
    else out.push({...run});
  }
  return out;
}
function tidy(runs, a) {
  const out = joined(runs);
  const size = (r) => Math.max(r.a1 - r.a0, r.b1 - r.b0);
  const chance = (r) => size(r) < CHANCE && !a.slice(r.a0, r.a1).includes('\n');
  for (let i = 1; i < out.length - 1; i++) {
    const [left, mid, right] = [out[i - 1], out[i], out[i + 1]];
    if (mid.eq && !left.eq && !right.eq && chance(mid) && size(mid) < size(left) && size(mid) < size(right)) {
      out.splice(i - 1, 3, changeRun(left.a0, right.a1, left.b0, right.b1));
      i = Math.max(0, i - 3); // look again at the equality before it
    }
  }
  return out;
}

// How well an edit edge at `pos` of `text` sits: at a line start best, then
// at a word edge (diff-match-patch's semantic alignment, simplified).
function edgeScore(text, pos) {
  if (pos <= 0 || pos >= text.length) return 3;
  if (text[pos - 1] === '\n') return 2;
  return /\s/.test(text[pos - 1]) || /\s/.test(text[pos]) ? 1 : 0;
}
// Slide each pure insertion or deletion between equal runs along them to
// where its edges score best: a deleted paragraph is "line\n" from its start,
// not ".\nline" from the previous sentence's full stop.
function align(runs, a, b) {
  for (let i = 0; i < runs.length; i++) {
    const run = runs[i], left = runs[i - 1], right = runs[i + 1];
    const del = run.b0 === run.b1, ins = run.a0 === run.a1;
    if (run.eq || del === ins || (left && !left.eq) || (right && !right.eq)) continue;
    const text = del ? a : b;
    const lo = del ? (left ? left.a0 : run.a0) : (left ? left.b0 : run.b0);
    const hi = del ? (right ? right.a1 : run.a1) : (right ? right.b1 : run.b1);
    let x0 = del ? run.a0 : run.b0, x1 = del ? run.a1 : run.b1;
    while (x0 > lo && text[x0 - 1] === text[x1 - 1]) { x0--; x1--; }
    let best = x0, bestScore = -1;
    for (;;) {
      const score = edgeScore(text, x0) + edgeScore(text, x1);
      if (score > bestScore) { best = x0; bestScore = score; }
      if (x1 >= hi || text[x0] !== text[x1]) break;
      x0++; x1++;
    }
    const delta = best - (del ? run.a0 : run.b0);
    if (!delta) continue;
    if (left) { left.a1 += delta; left.b1 += delta; }
    run.a0 += delta; run.a1 += delta; run.b0 += delta; run.b1 += delta;
    if (right) { right.a0 += delta; right.b0 += delta; }
  }
  return joined(runs);
}

export function diffTexts(oldText, newText) {
  const a = String(oldText ?? ''), b = String(newText ?? '');
  return align(tidy(trimmedRuns(a, b, 0, 0, lineRuns, true), a), a, b);
}

// The run holding old character `i` (runs with old text partition it).
function runAt(runs, i) {
  let lo = 0, hi = runs.length - 1;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (runs[mid].a1 <= i) lo = mid + 1; else hi = mid;
  }
  return runs[lo];
}

// A start offset: where the character at `p` went (an equal run shifts it, a
// replaced one maps to the start of its replacement).
function mapStart(runs, p) {
  const last = runs[runs.length - 1];
  if (!last || p >= last.a1) return last ? last.b1 : 0;
  const run = runAt(runs, p);
  return run.eq ? run.b0 + (p - run.a0) : run.b0;
}

// An end offset: where the character before `p` went (the end of the
// replacement when it was replaced).
function mapEnd(runs, p) {
  if (p <= 0) return 0;
  const run = runAt(runs, p - 1);
  return run.eq ? run.b0 + (p - run.a0) : run.b1;
}

// Map [start, end) of the old text into the new one. A range nothing of which
// survives (wholly inside a deleted run) collapses to the deletion point and
// reads `removed: true`.
export function mapThrough(runs, start, end) {
  const s = mapStart(runs, start), e = mapEnd(runs, end);
  return e > s ? {start: s, end: e, removed: false} : {start: s, end: s, removed: true};
}

export function mapRange(oldText, newText, start, end) {
  return mapThrough(diffTexts(oldText, newText), start, end);
}
