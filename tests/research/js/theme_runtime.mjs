import assert from 'node:assert/strict';
import {installDom, Element_} from './dom_shim.mjs';

const dom = installDom();
const html = document.documentElement;
document.adoptedStyleSheets = [];
globalThis.CSSStyleSheet = class { replaceSync(text) { this.text = text; } };

const {
  applySaved, clearPreview, disableCustomCss, hasPreview, installThemeRuntime, isDefaultAppearance,
  notifyThemeChange, onThemeChange, previewTheme, readThemePalette, setEscapeHandler, tokensCss,
} = await import('/research/theme-runtime.js');
const {contrastRatio, parseColor} = await import('/research/theme-editor.js');

// ---- the saved sheets are plain <link>s; the cockpit default has none ---------------------
assert.equal(isDefaultAppearance(), true);
assert.equal(readThemePalette().preset, 'cockpit');

const tokensLink = new Element_('link');
tokensLink.setAttribute('id', 'expnoteTokensCss');
const customLink = new Element_('link');
customLink.setAttribute('id', 'expnoteCustomCss');
dom.ids.expnoteTokensCss = tokensLink;
dom.ids.expnoteCustomCss = customLink;
assert.equal(isDefaultAppearance(), false, 'a saved sheet means a user look');
delete dom.ids.expnoteTokensCss;
delete dom.ids.expnoteCustomCss;

// ---- tokensCss: per mode, in the same selectors the server writes -----------------------------
assert.equal(
  tokensCss({light: {accent: '#112233'}, dark: {accent: '#ddeeff', panel: '#101010'}}),
  ':root:not([data-theme="dark"]) {\n  --accent: #112233;\n}\n' +
  ':root[data-theme="dark"] {\n  --accent: #ddeeff;\n  --panel: #101010;\n}\n',
);
assert.equal(tokensCss({}), '');

// ---- preview: adopted sheets in the user layers, saved sheets switched off, nothing inline --------
dom.ids.expnoteTokensCss = tokensLink;
dom.ids.expnoteCustomCss = customLink;
const seen = [];
const stop = onThemeChange(palette => seen.push(palette.preset));
previewTheme({preset: 'paper', tokens: {light: {accent: '#abcdef'}}, customCss: '.x { color: red; }'});
assert.equal(html.getAttribute('data-preset'), 'paper');
assert.equal(hasPreview(), true);
assert.equal(document.adoptedStyleSheets.length, 2);
assert.match(document.adoptedStyleSheets[0].text, /^@layer user-tokens \{/);
assert.match(document.adoptedStyleSheets[0].text, /--accent: #abcdef/);
assert.match(document.adoptedStyleSheets[1].text, /^@layer user-css \{/);
assert.equal(tokensLink.disabled, true);
assert.equal(customLink.disabled, true);
assert.equal(html.getAttribute('style'), null, 'no inline style attribute');
previewTheme({preset: 'paper', tokens: {}, customCss: null});
assert.equal(document.adoptedStyleSheets.length, 1, 'custom CSS off: only the token sheet');
await new Promise(resolve => setTimeout(resolve, 30));
assert.ok(seen.includes('paper'));

clearPreview('cockpit');
assert.equal(hasPreview(), false);
assert.equal(document.adoptedStyleSheets.length, 0);
assert.equal(tokensLink.disabled, false);
assert.equal(html.getAttribute('data-preset'), 'cockpit');

// ---- Alt+Shift+T: custom CSS off, previews gone, Settings asked for -----------------------------------
let opened = 0;
setEscapeHandler(() => { opened++; });
installThemeRuntime();
previewTheme({preset: 'slate', tokens: {dark: {ink: '#fff'}}, customCss: 'body { display: none; }'});
let prevented = false;
dom.fireKeyDown({key: 'T', code: 'KeyT', altKey: true, shiftKey: true, preventDefault: () => { prevented = true; }});
assert.equal(prevented, true);
assert.equal(opened, 1);
assert.equal(customLink.disabled, true);
assert.equal(document.adoptedStyleSheets.length, 0);
dom.fireKeyDown({key: 'T', code: 'KeyT', altKey: true, shiftKey: false});
assert.equal(opened, 1, 'Alt+T alone does nothing');
// Opening Settings calls clearPreview(); it must NOT re-enable the escaped custom CSS.
clearPreview('cockpit');
assert.equal(customLink.disabled, true, 'escaped custom CSS stays off until a save');
disableCustomCss();
assert.equal(customLink.disabled, true);
stop();

// ---- a save swaps the links, then drops the preview ---------------------------------------------------------
{
  const head = new Element_('head');
  document.head = head;
  head.append(tokensLink);
  tokensLink.addEventListener = (type, fn) => { if (type === 'load') setTimeout(fn, 0); };
  customLink.addEventListener = tokensLink.addEventListener;
  document.createElement = (tag) => {
    const el = new Element_(tag);
    el.addEventListener = tokensLink.addEventListener;
    return el;
  };
  previewTheme({preset: 'paper', tokens: {light: {accent: '#010101'}}, customCss: null});
  await applySaved({preset: 'paper', hasTokens: true, hasCustom: false, version: 'abc123'});
  assert.equal(tokensLink.getAttribute('href'), '/api/research/theme.css?v=abc123');
  assert.equal(hasPreview(), false);
  assert.equal(html.getAttribute('data-preset'), 'paper');
  delete document.head;
}

// ---- WCAG ---------------------------------------------------------------------------------------------------------
assert.deepEqual(parseColor('#fff'), {r: 255, g: 255, b: 255, a: 1});
assert.deepEqual(parseColor('rgb(28 28 30 / 88%)'), {r: 28, g: 28, b: 30, a: 0.88});
assert.equal(parseColor('red'), null);
assert.ok(Math.abs(contrastRatio('#000000', '#ffffff') - 21) < 0.001);
assert.ok(contrastRatio('#777777', '#808080') < 1.5);
assert.equal(contrastRatio('nope', '#fff'), null);
console.log('ok');
