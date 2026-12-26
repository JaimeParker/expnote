// Annotations follow an amendment of the version they are on: the page renders
// the revision each was made on (revisionHtml), finds the anchor there, carries
// it to the text shown, and the card says what changed ("X → Y") or that the
// passage was removed. Draft anchor edits send the sha of the text the anchor
// was taken on, and the version selector reads "fixed N×".
// usage: RESEARCH_STATIC=<static> node --import ./register.mjs amend_anchors.mjs
import assert from 'node:assert/strict';
import {Element_, Text_, installDom} from './dom_shim.mjs';
installDom();
Object.defineProperty(Element_.prototype, 'parentElement', {configurable: true, get() { return this.parentNode; }});
Object.defineProperty(Text_.prototype, 'parentElement', {configurable: true, get() { return this.parentNode; }});
Element_.prototype.before = function(...nodes) { nodes.forEach(node => this.parentNode.insertBefore(node, this)); };
globalThis.MutationObserver = class { observe() {} disconnect() {} };
globalThis.getComputedStyle = () => ({display: 'block', visibility: 'visible', userSelect: 'auto'});
document.compatMode = 'CSS1Compat';
globalThis.innerWidth = 1200; globalThis.innerHeight = 800;
// The selectors the canonical text walk uses (as in doc_mermaid_anchor.mjs).
Element_.prototype.matches = function(selector) {
  return selector.split(',').some(part => {
    part = part.trim();
    const attr = part.match(/^(?:(\w+)|\.([\w-]+))?\[([\w-]+)(?:="([^"]*)")?\]$/);
    if (attr) {
      const [, tag, cls, name, value] = attr;
      if (tag && tag !== this.localName) return false;
      if (cls && !(this.getAttribute('class') || '').split(/\s+/).includes(cls)) return false;
      return value === undefined ? this.hasAttribute(name) : this.getAttribute(name) === value;
    }
    return part === this.localName;
  });
};
// Just enough of an HTML parser for the rendered revisions below.
Object.defineProperty(Element_.prototype, 'innerHTML', {configurable: true, get() { return ''; }, set(html) {
  this.replaceChildren();
  const stack = [this];
  for (const [, close, tag, attrs, text] of String(html).matchAll(/<(\/?)(\w+)([^>]*)>|([^<]+)/g)) {
    if (text !== undefined) { stack.at(-1).append(new Text_(text)); continue; }
    if (close) { stack.pop(); continue; }
    const el = new Element_(tag);
    for (const [, k, v] of attrs.matchAll(/([\w-]+)="([^"]*)"/g)) el.setAttribute(k, v);
    stack.at(-1).append(el);
    stack.push(el);
  }
}});
const {prose} = await import('/research/ui.js');
const {readDocumentText, amendmentNote} = await import('/research/annotator.js');
const {followAmendments} = await import('/research/amend-anchors.js');
const {AnnotatableDocPage} = await import('/research/doc-page.js');
const {setLang} = await import('/research/i18n-research.js');
const settle = async () => { for (let i = 0; i < 6; i++) await new Promise(r => setTimeout(r, 0)); };

const math = (tex) => `<span class="math" data-display="0" data-tex="${tex}">$${tex}$</span>`;
// Revision 0, as published, and revision 1, the text shown after one fix.
const rev0 = `<h2>Setup</h2><p>We train for ten epochs with a fixed seed.</p><p>The loss is ${math('L_1')} on the held-out split.</p><p>This paragraph is removed by the fix.</p><p>Results follow below.</p>`;
const rev1 = `<h2>Setup and data</h2><p>We train for twelve epochs with a fixed seed.</p><p>The loss is ${math('L_2')} on the held-out split.</p><p>Results follow below.</p>`;
const textOf = (html) => readDocumentText(prose(html)).text;
const old = textOf(rev0);
const anchorOn = (text, exact) => { const start = text.indexOf(exact); assert.ok(start >= 0, exact); return {exact, startOffset: start, endOffset: start + exact.length, prefix: text.slice(Math.max(0, start - 32), start), suffix: text.slice(start + exact.length, start + exact.length + 32), anchorLayout: 2}; };
const row = (id, anchor, extra = {}) => ({id, label: id, kind: 'comment', status: 'open', version: 1, visibility: 'published', origin: 'ui', author_type: 'user', body: `note ${id}`, replies: [], anchorRev: 0, anchor, ...extra});
const rows = () => [
  row('ANN-1', anchorOn(old, 'ten epochs')),
  row('ANN-2', anchorOn(old, 'The loss is L_1')),
  row('ANN-3', anchorOn(old, 'removed by the fix')),
  row('ANN-4', anchorOn(old, 'Results follow')),
  // Made on the text shown: left alone.
  row('ANN-5', anchorOn(textOf(rev1), 'held-out split'), {anchorRev: 1, visibility: 'draft', status: 'draft'}),
  // Made on rev 0 but edited as a draft: its anchor edit sends rev 0's sha.
  row('ANN-6', anchorOn(old, 'fixed seed'), {visibility: 'draft', status: 'draft'}),
];
const block = () => ({
  docId: 'doc-a', sha256: 'sha-rev1', versionSeq: 3, amendRev: 1,
  amends: [{rev: 1, sha256: 'sha-rev1', parentSha256: 'sha-rev0', authorType: 'agent', note: 'typo', createdAt: '2026-12-01T00:00:00Z'}],
  revisionHtml: {'0': rev0},
  versions: [{version_seq: 3, sha256: 'sha-rev1', original_sha256: 'sha-rev0', amendRev: 1, amends: [], annotation_count: 6}],
  annotations: rows(), capabilities: {},
});

// ---- followAmendments: one render per revision, the fields it produces ----
{
  let renders = 0;
  const shownText = textOf(rev1);
  const input = rows();
  const out = followAmendments(input, {amendRev: 1, revisionHtml: {'0': rev0}, shownText: () => shownText, textOf: (html) => { renders++; return textOf(html); }});
  assert.equal(renders, 1, 'the old revision renders once, not once per annotation');
  const by = Object.fromEntries(out.map(a => [a.id, a]));
  const at = (a) => shownText.slice(a.resolvedAnchor.startOffset, a.resolvedAnchor.endOffset);
  assert.equal(at(by['ANN-1']), 'twelve epochs');
  assert.deepEqual(by['ANN-1'].quoteChange, {before: 'ten epochs', after: 'twelve epochs'});
  assert.equal(by['ANN-1'].resolvedAnchor.exact, 'twelve epochs');
  // The canonical text reads a formula's data-tex, typeset or not.
  assert.deepEqual(by['ANN-2'].quoteChange, {before: 'The loss is L_1', after: 'The loss is L_2'});
  assert.equal(by['ANN-3'].passageRemoved, true);
  assert.equal(by['ANN-3'].resolvedAnchor.startOffset, by['ANN-3'].resolvedAnchor.endOffset, 'collapsed where it was');
  assert.equal(shownText.slice(by['ANN-3'].resolvedAnchor.startOffset).startsWith('Results'), true);
  assert.equal(at(by['ANN-4']), 'Results follow', 'unchanged text shifts');
  assert.equal(by['ANN-4'].quoteChange, null);
  assert.equal(by['ANN-4'].passageRemoved, false);
  assert.equal(by['ANN-5'], input[4], 'an annotation on the shown revision is the same row');
  assert.equal(by['ANN-5'].resolvedAnchor, undefined);
  // Nothing to do without an amendment or without the old text.
  const same = rows();
  assert.equal(followAmendments(same, {amendRev: 0, revisionHtml: {'0': rev0}, shownText: () => '', textOf}), same);
  assert.equal(followAmendments(same, {amendRev: 1, revisionHtml: {}, shownText: () => shownText, textOf})[0], same[0]);
}

// ---- the card: "X → Y" and "passage removed" ----
setLang('en');
{
  const changed = amendmentNote({quoteChange: {before: 'ten epochs', after: 'twelve epochs'}});
  assert.equal(changed.getAttribute('data-amend'), 'changed');
  assert.equal(changed.byClass('annotation-amend-before')[0].textContent, 'ten epochs');
  assert.equal(changed.byClass('annotation-amend-after')[0].textContent, 'twelve epochs');
  assert.equal(changed.textContent, 'ten epochs → twelve epochs');
  assert.equal(changed.getAttribute('aria-label'), 'The text was fixed: “ten epochs” is now “twelve epochs”');
  const removed = amendmentNote({passageRemoved: true, anchor: {exact: 'removed by the fix'}});
  assert.equal(removed.getAttribute('data-amend'), 'removed');
  assert.match(removed.textContent, /^Passage removed/);
  assert.equal(removed.byClass('annotation-amend-before')[0].textContent, 'removed by the fix');
  document.body.append(removed);
  setLang('zh');
  assert.match(removed.textContent, /^原段落已删除/);
  setLang('mixed');
  assert.match(removed.textContent, /^原段落已删除/);
  removed.remove();
  setLang('en');
  assert.equal(amendmentNote({anchor: {exact: 'x'}}), null);
  assert.match(amendmentNote({quoteChange: {before: 'a'.repeat(200), after: 'b'}}).byClass('annotation-amend-before')[0].textContent, /^a{80}…$/);
}

// ---- end to end: the page mounts its annotator with the carried anchors ----
{
  const page = new AnnotatableDocPage({project: 'mockid', params: new URLSearchParams(), api: async () => ({})});
  const env = {annotation: block()};
  const host = new Element_('div');
  const content = prose(rev1);
  document.body.append(content, host);
  page._reader = host;
  page._content = content;
  page.generation = 1;
  const writes = [];
  page.makeWrite = () => async (...a) => { writes.push(a); return {}; };
  page.annotatorWrite = () => async (...a) => { writes.push(a); return {}; };
  // The old revision is read where the page's CSS applies, as the shown text is.
  const styleOf = globalThis.getComputedStyle;
  let detached = 0;
  globalThis.getComputedStyle = (el) => { if (!el.isConnected) detached++; return styleOf(el); };
  page.mount(env, content, 1);
  await settle();
  globalThis.getComputedStyle = styleOf;
  assert.equal(detached, 0, 'no text is read outside the document');
  assert.equal(host.parentNode.children.filter(c => c !== content && c !== host && (c.getAttribute?.('class') || '').includes('prose')).length, 0, 'the measuring box is gone');
  const panel = page.annotatorPanel;
  assert.ok(panel, 'the annotator mounted');
  const card = (id) => panel.byClass('annotation-card').find(c => c.getAttribute('data-ann-id') === id);
  assert.equal(card('ANN-1').byClass('annotation-amend')[0].textContent, 'ten epochs → twelve epochs');
  assert.equal(card('ANN-2').byClass('annotation-amend-after')[0].textContent, 'The loss is L_2');
  assert.equal(card('ANN-3').byClass('annotation-amend')[0].getAttribute('data-amend'), 'removed');
  assert.equal(card('ANN-4').byClass('annotation-amend').length, 0, 'unchanged text shows no change');
  assert.equal(card('ANN-5').byClass('annotation-amend').length, 0);

  // Locate on a removed passage goes to where it stood, never "not found".
  const scrolled = [];
  Element_.prototype.scrollIntoView = function () { scrolled.push(this); };
  const locateBtn = card('ANN-3').byTag('button').find(b => (b.getAttribute('class') || '').includes('annotation-locate'));
  assert.ok(locateBtn, 'the removed passage keeps Locate');
  locateBtn.dispatch('click');
  assert.equal(card('ANN-3').byClass('annotation-locate-note').map(n => n.textContent).join(''), '', 'no "not found"');
  assert.ok(scrolled.some(el => el.textContent.startsWith('Results')), 'the block where it stood is scrolled to');
  delete Element_.prototype.scrollIntoView;

  // Editing a draft made on rev 0 without a new selection: its anchor stays,
  // and the sha says which text it was taken on.
  card('ANN-6').byClass('annotation-edit')[0].dispatch('click');
  const composer = document.body.byClass('annotation-composer').at(-1);
  composer.byTag('textarea')[0].value = 'edited';
  composer.byTag('button').find(b => b.textContent === 'Save note').dispatch('click');
  await settle();
  const patch = writes.find(w => w[2] === 'PATCH');
  assert.ok(patch, 'the draft edit PATCHes');
  assert.equal(patch[1].expectedSha256, 'sha-rev0');
  assert.equal(patch[1].anchor.exact, 'fixed seed');

  // The version selector: "fixed N×" in every language.
  const v = {version_seq: 3, amendRev: 2};
  assert.equal(page.versionLabel(v, env), 'v3 (current) · fixed 2×');
  setLang('zh');
  assert.equal(page.versionLabel(v, env), 'v3（当前） · 已修改 2 次');
  setLang('mixed');
  assert.equal(page.versionLabel(v, env), 'v3 (当前) · 已修改 2 次');
  setLang('en');
  assert.equal(page.versionLabel({version_seq: 3}, env), 'v3 (current)');
}
console.log('amend anchors passed');
