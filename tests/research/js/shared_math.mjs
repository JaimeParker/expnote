// One shared math pass: every page typesets its whole tree after render, after
// cards are placed late and after in-place updates; plain-text user spots go
// through mathNodes so that pass renders them. Idempotent (data-math-done).
// usage: RESEARCH_STATIC=<static dir> node --import ./register.mjs shared_math.mjs
import assert from 'node:assert/strict';
import {Element_, Text_, installDom} from './dom_shim.mjs';
const dom = installDom();
const settle = async (n = 4) => { for (let i = 0; i < n; i++) await new Promise(r => setTimeout(r, 0)); };
Object.defineProperty(Element_.prototype, 'parentElement', {configurable: true, get() { return this.parentNode; }});
Object.defineProperty(Text_.prototype, 'parentElement', {configurable: true, get() { return this.parentNode; }});
function matchesPart(el, part) {
  if (part === '.math[data-display]') return (el.getAttribute('class') || '').split(/\s+/).includes('math') && el.hasAttribute('data-display');
  if (part.startsWith('.')) return (el.getAttribute('class') || '').split(/\s+/).includes(part.slice(1));
  if (part.startsWith('#')) return el.getAttribute('id') === part.slice(1);
  if (part.startsWith('[')) { const inner = part.slice(1, -1), eq = inner.indexOf('='); return eq === -1 ? el.hasAttribute(inner) : el.getAttribute(inner.slice(0, eq)) === inner.slice(eq + 1).replace(/^"|"$/g, ''); }
  return el.tagName.toLowerCase() === part.toLowerCase();
}
Element_.prototype.matches = function (selector) { return selector.split(',').some(p => matchesPart(this, p.trim())); };
Element_.prototype.closest = function (selector) { for (let n = this; n; n = n.parentElement) if (n.matches?.(selector)) return n; return null; };
Element_.prototype.querySelectorAll = function (selector) { return this.query(el => selector.split(',').some(p => matchesPart(el, p.trim()))); };
Element_.prototype.querySelector = function (selector) { return this.querySelectorAll(selector)[0] || null; };
Element_.prototype.scrollIntoView = function () {};
Object.defineProperty(Element_.prototype, 'innerHTML', {configurable: true, set(html) { this.replaceChildren(); const stack = [this]; for (const part of html.match(/<[^>]+>|[^<]+/g) || []) { const parent = stack.at(-1); if (part.startsWith('</')) stack.pop(); else if (part.startsWith('<')) { const [, tag] = part.match(/^<(\w+)/); const el = document.createElement(tag); for (const [, name, value] of part.matchAll(/([\w-]+)="([^"]*)"/g)) el.setAttribute(name, value); for (const [, name] of part.replace(/"[^"]*"/g, '').matchAll(/\s([\w-]+)(?=[\s>\/])/g)) if (!el.hasAttribute(name)) el.setAttribute(name, ''); parent.append(el); if (!/\/>$/.test(part)) stack.push(el); } else parent.append(document.createTextNode(part)); } }, get() { return this.raw ?? ''; }});
globalThis.IntersectionObserver = class { observe() {} unobserve() {} disconnect() {} };
const observers = [];
globalThis.MutationObserver = class {
  constructor(cb) { this.callback = cb; this.disconnected = false; this.targets = []; observers.push(this); }
  observe(target) { this.targets.push(target); }
  disconnect() { this.disconnected = true; }
};
globalThis.getComputedStyle = () => ({display: 'block', visibility: 'visible', userSelect: 'auto', overflow: 'visible', overflowX: 'visible', overflowY: 'visible'});
globalThis.requestAnimationFrame = (fn) => setTimeout(fn, 0);
globalThis.innerWidth = 1200; globalThis.innerHeight = 800;
document.compatMode = 'CSS1Compat';
document.head = document.head || document.createElement('head');

const {DocPage} = await import('/research/doc-page.js');
const {PageView} = await import('/research/page-view.js');
const {mathNodes, mathifyText} = await import('/research/math.js');
const {h} = await import('/research/ui.js');

const mathSpans = root => root.query(el => (el.getAttribute('class') || '').split(/\s+/).includes('math'));
const done = el => el.getAttribute('data-math-done');
const sigma = String.raw`\sigma`;

// ---- a card placed after prose() ran is typeset by the shared page pass -----
{
  class CardPage extends DocPage {
    fetch() { return Promise.resolve({title: 'Card', html: '<h2>Section</h2><p>body $x$ text</p>'}); }
    placeCards(env, content) {
      this.cardIn = h('div', {class: 'card-in'}, mathNodes(`in $${sigma}$`));
      content.append(this.cardIn);
      this.cardTop = h('div', {class: 'card-top'}, mathNodes(`top $${sigma}$`));
      return this.cardTop;
    }
  }
  const page = new CardPage({project: 'mockid', params: new URLSearchParams()});
  dom.body.append(page.node);
  await page.load();
  await settle();
  for (const card of [page.cardIn, page.cardTop]) {
    const spans = mathSpans(card);
    assert.equal(spans.length, 1);
    assert.equal(done(spans[0]), '1', 'a card placed after prose() is typeset');
  }
  // idempotence: a finished formula is never typeset a second time
  const [span] = mathSpans(page.cardTop);
  span.textContent = 'ONCE';
  await page.typesetMath();
  await page.typesetMath(page.node);
  assert.equal(span.textContent, 'ONCE', 'typesetMath is idempotent (data-math-done)');
  console.log('card placed after prose typeset; idempotent');

  // in-place update: a card swapped in later is picked up by the page observer
  const observer = observers.find(o => o.targets.includes(page.node) && !o.disconnected);
  assert.ok(observer, 'the page watches its own tree for late math');
  const late = h('div', {class: 'late'}, mathNodes(`late $${sigma}$`));
  page.node.append(late);
  observer.callback([{addedNodes: [late]}]);
  await settle();
  assert.equal(done(mathSpans(late)[0]), '1', 'an in-place update is typeset');
  // KaTeX's own mutations (no new unrendered math) do not start another pass
  let passes = 0;
  const original = page.typesetMath.bind(page);
  page.typesetMath = (...args) => { passes += 1; return original(...args); };
  observer.callback([{addedNodes: [h('span', {class: 'katex'}, 'x')]}]);
  await settle();
  assert.equal(passes, 0, 'a rendered formula does not retrigger the pass');
  page.destroy();
  assert.equal(observer.disconnected, true, 'the observer goes with the page');
  console.log('in-place update typeset; observer cleaned on destroy');
}

// ---- the base class covers pages that never touch math themselves ------------
{
  class Plain extends PageView {
    async fetch() { return {title: 'Plain'}; }
    async render() { this.node.append(h('p', null, mathNodes(`plain $${sigma}$`))); }
  }
  const page = new Plain({});
  dom.body.append(page.node);
  await page.load();
  await settle();
  assert.equal(done(mathSpans(page.node)[0]), '1', 'PageView.load runs the pass after render');
  page.node.replaceChildren(h('p', null, mathNodes('again $y$')));
  await page.renderFrom({title: 'Plain'});
  await settle();
  assert.ok(mathSpans(page.node).every(s => done(s) === '1'), 'renderFrom too');
  page.destroy();
  console.log('PageView base typesets after load and renderFrom');
}

// ---- plain-text user spots go through mathNodes ------------------------------
const inSpots = (root) => mathSpans(root).map(s => s.getAttribute('data-tex'));
{
  const {annotationActivityPanel} = await import('/research/annotation-activity.js');
  const item = {id: 'ANN-1', address: 'DOC-1/ANN-1', label: 'ANN-1', docId: 'DOC-1', versionSeq: 3, title: `Title $${sigma}$`, preview: 'Is $a_i$ small?', unreadCount: 1};
  const panel = annotationActivityPanel({project: 'mockid', activity: {unread: [item]}});
  assert.deepEqual(inSpots(panel), [sigma, 'a_i'], 'activity title and preview');
  console.log('activity rows passed');
}
{
  const {supplementList} = await import('/research/doc-supplements.js');
  const list = supplementList('mockid', {id: 'DOC-1'}, [{slot: 1, docId: 'DOC-2', title: `Note on $${sigma}$`, versionSeq: 1}]);
  assert.deepEqual(inSpots(list), [sigma], 'supplement title');
  console.log('supplement titles passed');
}
{
  const {nodeDetail} = await import('/research/methodology-map.js');
  const parts = nodeDetail('mockid', {id: 'DSN-0001', kind: 'decision', state: 'open', title: `Scale $${sigma}$`, raisedIn: []});
  assert.deepEqual(inSpots(h('div', null, parts)), [sigma], 'link-map node detail title');
  console.log('map detail passed');
}
{
  const {commentList} = await import('/research/methodology-blueprint.js');
  const list = commentList([{commentId: 1, body: `check $${sigma}$ here`}]);
  assert.deepEqual(inSpots(list), [sigma], 'blueprint comment body');
  assert.equal(list.textContent.includes(`check $${sigma}$ here`), true, 'source text kept verbatim until typeset');
  console.log('blueprint comments passed');
}
{
  const {foldPreviewNodes} = await import('/research/annotator.js');
  assert.deepEqual(inSpots(h('span', null, foldPreviewNodes({body: `first $${sigma}$ line`}))), [sigma], 'annotation fold preview');
  console.log('annotation preview passed');
}
{
  const {scalarFields} = await import('/research/methodology.js');
  const fields = scalarFields({note: `has $${sigma}$`, n: 3}, 'Fields');
  assert.deepEqual(inSpots(fields), [sigma], 'record scalar fields');
  console.log('scalar fields passed');
}

// ---- Runs: server-escaped HTML fields get math through mathifyText ------------
{
  const root = h('div');
  root.innerHTML = `<p data-math-text>goal $${sigma}$ and <a href="#/run/R-1">R-1</a> then $b$</p><p>no $c$ here</p><code data-math-text>$d$</code>`;
  mathifyText(root);
  assert.deepEqual(inSpots(root), [sigma, 'b'], 'only marked text, never code');
  assert.equal(root.textContent, `goal $${sigma}$ and R-1 then $b$no $c$ here$d$`, 'text is preserved around the links');
  mathifyText(root);
  assert.equal(mathSpans(root).length, 2, 'mathifyText is idempotent');
  const {topicRunTable, docRunTable, paint} = await import('/research/runs/layout.js');
  const target = h('div');
  paint(target, topicRunTable([{id: 'R-1', status: 'finished', purpose_html: 'p $a$', relation_html: 'r $b$', result_html: 'x $c$'}], null));
  assert.deepEqual(inSpots(target), ['a', 'b', 'c'], 'run purpose/relation/result in a table');
  const docTarget = h('div');
  paint(docTarget, docRunTable([{run_id: 'R-1', status: 'finished', role_html: 'o $a$', note_html: 'n $b$', purpose_html: 'p $c$', result_html: 'x $d$', role: 'o', note: 'n'}], null));
  assert.deepEqual(inSpots(docTarget), ['a', 'b', 'c', 'd'], 'doc related-runs table');
  console.log('run fields passed');
}
console.log('ok');
process.exit(0);
