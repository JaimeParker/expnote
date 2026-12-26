// An image and its caption are drawn as a figure, and the text the annotations count in
// stays the server's. The pages (`{html, text}`) are rendered by test_image_captions.py.
// usage: RESEARCH_STATIC=<static> node --import ./register.mjs image_captions.mjs < pages.json
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {Element_, Text_, installDom} from './dom_shim.mjs';
installDom();
globalThis.getComputedStyle = () => ({display: 'block', visibility: 'visible', userSelect: 'auto'});
const classes = (el) => (el.getAttribute('class') || '').split(/\s+/);
const one = (el, part) => {
  const [, tag, cls, attr, value] = part.trim().match(/^([\w]+)?(?:\.([\w-]+))?(?:\[([\w-]+)(?:="([^"]*)")?\])?$/);
  return (!tag || tag === el.localName) && (!cls || classes(el).includes(cls))
    && (!attr || (value === undefined ? el.hasAttribute(attr) : el.getAttribute(attr) === value));
};
Element_.prototype.matches = function(selector) { return selector.split(',').some((part) => one(this, part)); };
Element_.prototype.closest = function(selector) { for (let n = this; n; n = n.parentElement) if (n.matches(selector)) return n; return null; };
const VOID = new Set(['img', 'br', 'hr']);
const plain = (s) => s.replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&amp;/g, '&');
Object.defineProperty(Element_.prototype, 'innerHTML', {configurable: true, get() { return ''; }, set(html) {
  this.replaceChildren();
  const stack = [this];
  for (const [, close, tag, attrs, text] of String(html).matchAll(/<(\/?)(\w+)([^>]*)>|([^<]+)/g)) {
    if (text !== undefined) { stack.at(-1).append(new Text_(plain(text))); continue; }
    if (close) { stack.pop(); continue; }
    const el = new Element_(tag);
    for (const [, k, v] of attrs.matchAll(/([\w-]+)="([^"]*)"/g)) el.setAttribute(k, plain(v));
    stack.at(-1).append(el);
    if (!VOID.has(el.localName)) stack.push(el);
  }
}});
const {prose} = await import('/research/ui.js');
const {readDocumentText} = await import('/research/annotator.js');

const pages = JSON.parse(readFileSync(0, 'utf8'));
const squash = (s) => s.replace(/\s+/g, ' ').trim();
const draw = (html) => prose(html, '', {math: false});
const captions = (box) => box.byTag('figure').map((f) => { const c = f.byTag('figcaption')[0]; return c ? squash(c.textContent) : null; });

const expected = {
  syntax: ['Loss x'],
  plain: ['Figure 1: mean loss over two lines.'],
  emphasis: ['Figure 1.'],
  sameLineEmphasis: ['Figure 1.'],
  hardBreak: ['Figure 1.'],
  both: ['Loss More.'],
  several: ['first', null, 'third'],
  bare: [null],
  blankLine: [null],
  inSentence: [],
  leadIn: [],
  sameLineText: [],
  list: [],
  displayMath: [],
};
assert.deepEqual(Object.keys(pages).sort(), Object.keys(expected).sort());
for (const [name, {html, text}] of Object.entries(pages)) {
  const box = draw(html);
  assert.deepEqual(captions(box), expected[name], name);
  assert.equal(readDocumentText(box).text, text, `${name}: the canonical text is the server's`);
  for (const image of box.byTag('img')) assert.equal(image.parentNode.getAttribute('class'), 'image-trigger', name);
}
// Body text after a blank line stays a paragraph.
assert.equal(squash(draw(pages.blankLine.html).byTag('p')[0].textContent), 'Body text.');
// The block an annotation names moves to the figure.
const img = '<img alt="a.png" class="embed" src="/api/research/projects/mockid/image/a.png">';
const block = draw(`<p data-block-idx="4" data-section-path="[]">${img}\nCaption.</p>`).children[0];
assert.deepEqual([block.localName, block.getAttribute('data-block-idx'), block.getAttribute('data-section-path')], ['figure', '4', '[]']);
// The server's note on an image (another file has its name) is shown, but is not page text.
const warned = draw(`<p>${img.replace('<img', '<img title="same name"')}</p>`);
assert.deepEqual(captions(warned), ['same name']);
assert.equal(readDocumentText(warned).text, '\n');
// An image from elsewhere is left alone.
assert.equal(draw('<p><img src="https://example.org/a.png">\nText</p>').byTag('figure').length, 0);
console.log('ok');
