// Mounting a diagram card must not change the text stream annotation anchors are computed
// from: the fence's <pre> keeps its text, the card is skipped.
import assert from 'node:assert/strict';
import {Element_, Text_, installDom} from './dom_shim.mjs';

installDom();
Element_.prototype.before = function(...nodes) { nodes.forEach(node => this.parentNode.insertBefore(node, this)); };
Object.defineProperty(Element_.prototype, 'parentElement', {get() { return this.parentNode; }});
// The browser supplies `matches`; this narrow version covers the selectors the stream walk uses.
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
// Layout is the browser's; in a browser the clipped <pre> is neither display:none, hidden
// nor user-select:none (research.css is linted for that in test_gui.py).
globalThis.getComputedStyle = () => ({display:'block', visibility:'visible', userSelect:'auto'});
globalThis.document.createElement = tag => new Element_(tag);
const {readDocumentText, resolveAnchorRange} = await import('/research/annotator.js');
const {mountMarkdownMermaid} = await import('/research/mermaid-view.js');

const el = (tag, attrs, ...children) => {
  const node = new Element_(tag);
  for (const [key, value] of Object.entries(attrs || {})) node.setAttribute(key, value);
  node.append(...children);
  return node;
};
const source = 'flowchart LR\n  A[One] --> B[Two]\n';
const root = el('article', {},
  el('p', {'data-block-idx':'0'}, new Text_('Before text.')),
  el('pre', {'data-block-idx':'1', 'data-section-path':'["S"]'}, el('code', {class:'language-mermaid'}, new Text_(source))),
  el('p', {'data-block-idx':'2'}, new Text_('After text with the anchor target.')),
);
const before = readDocumentText(root);
assert.equal(before.text, `Before text.\n${source}\nAfter text with the anchor target.\n`);
const target = 'anchor target';
const start = before.text.indexOf(target);
const anchor = {startOffset:start, endOffset:start + target.length, exact:target, prefix:'After text with the ', suffix:'.'};
const rangeBefore = resolveAnchorRange(root, anchor, before);
assert.equal(rangeBefore.startContainer.data, 'After text with the anchor target.');

const pre = root.children[1];
const panels = mountMarkdownMermaid(root, {loadMermaid:async () => { throw new Error('not rendered here'); }, loadPanzoom:async () => { throw new Error('no panzoom'); }});
assert.equal(panels.length, 1);
assert.equal(root.children[1], panels[0], 'the card sits before the fence');
assert.equal(root.children[2], pre, 'the fence stays where it was');
assert.equal(pre.getAttribute('data-block-idx'), '1');
assert.equal(pre.getAttribute('data-section-path'), '["S"]');

const after = readDocumentText(root);
assert.equal(after.text, before.text, 'the canonical text is byte-identical with the card mounted');
const rangeAfter = resolveAnchorRange(root, anchor, after);
assert.equal(rangeAfter.startContainer.data, 'After text with the anchor target.');
assert.equal(rangeAfter.startOffset, rangeBefore.startOffset);
assert.equal(rangeAfter.endOffset, rangeBefore.endOffset);
// Without data-annotate-skip the card's own labels would leak into the stream.
panels[0].removeAttribute('data-annotate-skip');
assert.notEqual(readDocumentText(root).text, before.text);
panels[0].setAttribute('data-annotate-skip', '');
panels[0].destroy();
console.log('diagram card keeps the annotation text stream identical passed');
