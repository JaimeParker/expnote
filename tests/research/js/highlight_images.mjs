// A highlighted passage that spans a figure: the browser paints a ::highlight
// background over an <img> and hides it, so no highlight range may hold one.
// usage: RESEARCH_STATIC=<static> node --import ./register.mjs highlight_images.mjs
import assert from 'node:assert/strict';
import {Element_, Text_, installDom} from './dom_shim.mjs';
installDom();
Object.defineProperty(Element_.prototype, 'parentElement', {configurable: true, get() { return this.parentNode; }});
Object.defineProperty(Text_.prototype, 'parentElement', {configurable: true, get() { return this.parentNode; }});
Element_.prototype.matches = function(selector) { return selector.split(',').some(part => part.trim() === this.localName); };
Object.defineProperty(Element_.prototype, 'isConnected', {configurable: true, get() { return true; }});
globalThis.MutationObserver = class { observe() {} disconnect() {} };
globalThis.getComputedStyle = () => ({display: 'block', visibility: 'visible', userSelect: 'auto'});

const el = (tag, ...children) => { const n = new Element_(tag); n.append(...children); return n; };
const one = new Text_('Figure 1 scores.'), two = new Text_('Figure 2 finals.');
const imgA = el('img'), imgB = el('img'), imgC = el('img');
const root = el('article', el('p', imgA), el('p', one), el('p', imgB), el('p', two), el('p', imgC));

// Ranges with the browser's boundary order: each boundary is its path from the root.
const pathOf = (node, offset) => { const path = [offset]; for (let n = node; n !== root; n = n.parentNode) path.unshift([...n.parentNode.childNodes].indexOf(n)); return path; };
const compare = (p, q) => { for (let i = 0; i < Math.max(p.length, q.length); i++) { if (p[i] === undefined) return -1; if (q[i] === undefined) return 1; if (p[i] !== q[i]) return p[i] - q[i]; } return 0; };
const indexOf = (node) => [...node.parentNode.childNodes].indexOf(node);
class Range {
  setStart(node, offset) { this.startContainer = node; this.startOffset = offset; }
  setEnd(node, offset) { this.endContainer = node; this.endOffset = offset; }
  setStartBefore(node) { this.setStart(node.parentNode, indexOf(node)); }
  setStartAfter(node) { this.setStart(node.parentNode, indexOf(node) + 1); }
  setEndBefore(node) { this.setEnd(node.parentNode, indexOf(node)); }
  setEndAfter(node) { this.setEnd(node.parentNode, indexOf(node) + 1); }
  intersectsNode(node) {
    const at = indexOf(node);
    return compare(pathOf(node.parentNode, at), pathOf(this.endContainer, this.endOffset)) < 0
      && compare(pathOf(node.parentNode, at + 1), pathOf(this.startContainer, this.startOffset)) > 0;
  }
}
document.createRange = () => new Range();
globalThis.Highlight = class { constructor(...ranges) { this.ranges = ranges; } };
globalThis.CSS = {highlights: new Map()};

const {annotate} = await import('/research/annotator.js');
const row = (id, exact) => ({id, kind: 'comment', status: 'open', version: 1, visibility: 'published', origin: 'ui', ask: true, body: id, anchor: {exact}, replies: []});
const shown = (exact) => {
  annotate(root, {doc_id: 'DOC-1', sha256: 'x', annotations: [row('ANN-1', exact)], activeDraftBatch: null, batchActions: []}, async () => {}, async () => {}, false, new Element_('div'));
  return CSS.highlights.get('expnote-ann-published').ranges;
};

// Across figure 2: the text on both sides is highlighted, the image is not.
const across = shown('scores.\n\nFigure 2');
assert.equal(across.length, 2);
for (const range of across) for (const img of [imgA, imgB, imgC]) assert.equal(range.intersectsNode(img), false);
assert.deepEqual([across[0].startContainer, across[0].startOffset], [one, 'Figure 1 '.length]);
assert.deepEqual([across[1].endContainer, across[1].endOffset], [two, 'Figure 2'.length]);

// Beside the figures only: one range, as before.
const beside = shown('Figure 2 finals.');
assert.equal(beside.length, 1);
assert.equal(beside[0].startContainer, two);

console.log('highlight_images ok');
