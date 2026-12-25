// Annotations follow the amendments of the version they are on. An annotation
// made on revision r of a version that has been fixed in place since (the
// version's amendRev above its anchorRev) is found in the canonical text of
// revision r and carried to the text shown through a character diff:
//   resolvedAnchor  where it sits now (the annotator prefers it to `anchor`);
//   quoteChange     {before, after} when the text there changed;
//   passageRemoved  true when nothing of it is left (resolvedAnchor is then
//                   collapsed at the place it was, and nothing is highlighted).
// The page supplies the texts; this module touches no DOM.
import { resolveAnchorOffsets } from '/research/annotator.js';
import { diffTexts, mapThrough } from '/research/text-diff.js';

const CONTEXT = 32; // prefix/suffix length, as captureSelection takes them

// annotations: the shown version's rows. amendRev: the shown revision.
// revisionHtml: {"<rev>": html} of earlier revisions. shownText(): the shown
// canonical text. textOf(html): the canonical text of a revision's html.
// Returns the rows, the ones that moved as new objects.
export function followAmendments(annotations, { amendRev, revisionHtml, shownText, textOf }) {
  const head = Number(amendRev) || 0;
  const rows = annotations || [];
  if (!head || !revisionHtml || typeof revisionHtml !== 'object') return rows;
  let shown = null;
  const diffs = new Map(); // rev -> {old, runs} | null, once per revision
  const diffFor = (rev) => {
    if (!diffs.has(rev)) {
      const html = revisionHtml[String(rev)];
      if (typeof html !== 'string') diffs.set(rev, null);
      else {
        shown ??= shownText();
        const old = textOf(html);
        diffs.set(rev, { old, runs: diffTexts(old, shown) });
      }
    }
    return diffs.get(rev);
  };
  return rows.map((ann) => {
    const rev = Number(ann?.anchorRev) || 0;
    const anchor = ann?.anchor;
    if (rev >= head || !anchor || anchor.markerOnly) return ann;
    const diff = diffFor(rev);
    if (!diff) return ann;
    const at = resolveAnchorOffsets(null, anchor, { text: diff.old, chunks: [] });
    if (!at) return ann;
    return { ...ann, ...carried(anchor, anchor.exact || diff.old.slice(at.start, at.end), mapThrough(diff.runs, at.start, at.end), shown) };
  });
}

// The anchor at its new place `to` in the shown text; `before` is its quote.
function carried(anchor, before, to, text) {
  const exact = text.slice(to.start, to.end);
  const resolvedAnchor = {
    ...anchor,
    exact,
    startOffset: to.start, endOffset: to.end, start: to.start, end: to.end,
    prefix: text.slice(Math.max(0, to.start - CONTEXT), to.start),
    suffix: text.slice(to.end, to.end + CONTEXT),
  };
  if (to.removed) return { resolvedAnchor, passageRemoved: true, quoteChange: null };
  return { resolvedAnchor, passageRemoved: false, quoteChange: exact === before ? null : { before, after: exact } };
}
