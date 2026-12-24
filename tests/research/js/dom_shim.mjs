// A tiny DOM, just enough to run the research GUI modules under Node (no browser here).
const listeners = new WeakMap();

export class Node_ {
  constructor(type) {
    this.nodeType = type;
    this.childNodes = [];
    this.parentNode = null;
  }
  // As on a real node there is no `parent`: code that reads it gets undefined
  // here too, so a page that only works with it fails its test.
  get parentElement() { return this.parentNode?.nodeType === 1 ? this.parentNode : null; }
  get nextSibling() {
    const siblings = this.parentNode?.childNodes || [];
    return siblings[siblings.indexOf(this) + 1] || null;
  }
  get firstChild() { return this.childNodes[0] || null; }
  get children() { return this.childNodes.filter((c) => c.nodeType === 1); }
  get isConnected() {
    const doc = globalThis.document;
    if (!doc) return true;
    const root = doc.documentElement;
    const body = doc.body;
    let cur = this;
    while (cur) {
      if (cur === root || cur === body) return true;
      cur = cur.parentNode;
    }
    return false;
  }
  contains(node) { for (let n = node; n; n = n.parentNode) if (n === this) return true; return false; }
  appendChild(child) { return this._add(child); }
  insertBefore(child, ref) {
    if (ref == null) return this._add(child);
    if (this.childNodes.indexOf(ref) < 0) {
      const err = new Error('The node before which the new node is to be inserted is not a child of this node.');
      err.name = 'NotFoundError';
      throw err;
    }
    if (child === ref) return child;
    if (child.parentNode) child.parentNode.removeChild(child);
    const i = this.childNodes.indexOf(ref);
    child.parentNode = this;
    this.childNodes.splice(i, 0, child);
    return child;
  }
  _add(child) {
    if (child.parentNode) child.parentNode.removeChild(child);
    child.parentNode = this;
    this.childNodes.push(child);
    return child;
  }
  removeChild(child) {
    const i = this.childNodes.indexOf(child);
    if (i >= 0) this.childNodes.splice(i, 1);
    child.parentNode = null;
    return child;
  }
  replaceWith(...nodes) {
    const parent = this.parentNode;
    if (!parent) return;
    const i = parent.childNodes.indexOf(this);
    this.parentNode = null;
    parent.childNodes.splice(i, 1, ...nodes);
    nodes.forEach((n) => { n.parentNode = parent; });
  }
  querySelectorAll(selector) {
    const matches = (element) => {
      if (selector === '*') return true;
      if (selector.startsWith('[') && selector.endsWith(']')) {
        const attr = selector.slice(1, -1);
        return element.hasAttribute(attr);
      }
      if (selector.startsWith('.')) {
        return (element.getAttribute('class') || '').split(/\s+/).includes(selector.slice(1));
      }
      return element.tagName.toLowerCase() === selector.toLowerCase();
    };
    return this.query(matches);
  }
  querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
}

export class Text_ extends Node_ {
  constructor(text) { super(3); this.data = String(text); }
  get textContent() { return this.data; }
}

export class Range_ {
  constructor() {
    this.startContainer = null;
    this.startOffset = 0;
    this.endContainer = null;
    this.endOffset = 0;
  }
  get commonAncestorContainer() { return this.startContainer; }
  selectNodeContents(node) {
    const texts = [];
    (function walk(n) { if (n.nodeType === 3) texts.push(n); else (n.childNodes || []).forEach(walk); })(node);
    if (!texts.length) { this.startContainer = node; this.endContainer = node; this.startOffset = 0; this.endOffset = node.childNodes.length; return; }
    this.startContainer = texts[0]; this.startOffset = 0;
    this.endContainer = texts[texts.length - 1]; this.endOffset = texts[texts.length - 1].data.length;
  }
  intersectsNode(node) {
    if (node === this.startContainer || node === this.endContainer) return true;
    if (node.nodeType !== 1) return false;
    const texts = [];
    (function walk(n) { if (n.nodeType === 3) texts.push(n); else (n.childNodes || []).forEach(walk); })(node);
    return texts.includes(this.startContainer) || texts.includes(this.endContainer);
  }
  setStartBefore(node) { this.startContainer = node; this.startOffset = 0; }
  setEndAfter(node) { this.endContainer = node; this.endOffset = node.childNodes.length; }
  setStart(node, offset) { this.startContainer = node; this.startOffset = offset; }
  setEnd(node, offset) { this.endContainer = node; this.endOffset = offset; }
  getClientRects() { return [{ left: 100, top: 100, right: 220, bottom: 120, width: 120, height: 20 }]; }
  getBoundingClientRect() { return this.getClientRects()[0]; }
}

export class Element_ extends Node_ {
  constructor(tag) {
    super(1);
    this.tagName = tag.toUpperCase();
    this.localName = tag.toLowerCase();
    this.attrs = {};
    this.raw = null;
    const styleProps = new Map();
    this.style = {
      setProperty: (k, v) => styleProps.set(String(k), String(v)),
      getPropertyValue: (k) => styleProps.get(String(k)) || "",
      removeProperty: (k) => { styleProps.delete(String(k)); return ""; },
    };
    this.hidden = false;
    this.clientWidth = 0;
    this.clientHeight = 0;
    this.pointerCaptures = new Set();
    const attrsRef = this.attrs;
    this.dataset = new Proxy({}, {
      get: (_t, prop) => {
        if (typeof prop !== "string") return undefined;
        const attr = "data-" + prop.replace(/[A-Z]/g, (m) => `-${m.toLowerCase()}`);
        return attr in attrsRef ? attrsRef[attr] : undefined;
      },
      set: (_t, prop, val) => {
        if (typeof prop === "string") {
          const attr = "data-" + prop.replace(/[A-Z]/g, (m) => `-${m.toLowerCase()}`);
          attrsRef[attr] = String(val);
        }
        return true;
      },
      deleteProperty: (_t, prop) => {
        if (typeof prop === "string") {
          const attr = "data-" + prop.replace(/[A-Z]/g, (m) => `-${m.toLowerCase()}`);
          delete attrsRef[attr];
        }
        return true;
      },
    });
  }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  getAttributeNames() { return Object.keys(this.attrs); }
  removeAttribute(k) { delete this.attrs[k]; }
  hasAttribute(k) { return k in this.attrs; }
  remove() { this.parentNode?.removeChild(this); }
  attachShadow() {
    this.shadowRoot = new Element_('shadowroot');
    this.shadowRoot.adoptedStyleSheets = [];
    return this.shadowRoot;
  }
  // Like the browser: anything that is not a Node (an array, null) is appended as its string form.
  append(...nodes) { nodes.forEach((n) => this._add(n instanceof Node_ ? n : new Text_(String(n)))); }
  replaceChildren(...nodes) {
    this.childNodes.forEach((c) => { c.parentNode = null; });
    this.childNodes = [];
    this.raw = null;
    this.append(...nodes);
  }
  set innerHTML(html) { this.replaceChildren(); this.raw = String(html); }
  get innerHTML() { return this.raw ?? ""; }
  set textContent(text) { this.replaceChildren(new Text_(text)); }
  get textContent() { return this.raw ?? this.childNodes.map((c) => c.textContent).join(""); }
  addEventListener(type, fn) {
    const map = listeners.get(this) || {};
    (map[type] ||= []).push(fn);
    listeners.set(this, map);
  }
  dispatch(type, event = {}) { ((listeners.get(this) || {})[type] || []).forEach((fn) => fn({ type, target: this, preventDefault() {}, ...event })); }
  getBoundingClientRect() {
    return {left:0, top:0, right:this.clientWidth, bottom:this.clientHeight, width:this.clientWidth, height:this.clientHeight};
  }
  setPointerCapture(pointerId) { this.pointerCaptures.add(pointerId); }
  hasPointerCapture(pointerId) { return this.pointerCaptures.has(pointerId); }
  releasePointerCapture(pointerId) { this.pointerCaptures.delete(pointerId); }
  focus() {}
  select() {}
  blur() {}
  query(predicate, out = []) {
    for (const child of this.children) {
      if (predicate(child)) out.push(child);
      child.query(predicate, out);
    }
    return out;
  }
  byClass(name) { return this.query((e) => (e.attrs.class || "").split(/\s+/).includes(name)); }
  byTag(tag) { return this.query((e) => e.tagName === tag.toUpperCase()); }
}

export function installDom() {
  const ids = {};
  for (const id of ["main", "topnav", "projectSwitch", "searchInput", "searchForm", "runsLink", "topbar", "helpButton", "settingsButton", "settingsControls", "langSwitch"]) {
    ids[id] = new Element_(id === "searchInput" ? "input" : id === "langSwitch" ? "select" : "div");
  }
  const windowListeners = {};
  const documentListeners = {};
  const root = new Element_("html");
  const values = new Map();
  root.style = {
    setProperty: (key, value) => values.set(key, value),
    getPropertyValue: (key) => values.get(key) || "",
  };
  const location = { pathname: "/research/", search: "", hash: "" };
  const body = new Element_("body");
  root.appendChild(body);
  for (const el of Object.values(ids)) body.appendChild(el);
  const storageMap = new Map();
  const localStorage = {
    getItem: (k) => (storageMap.has(String(k)) ? storageMap.get(String(k)) : null),
    setItem: (k, v) => { storageMap.set(String(k), String(v)); },
    removeItem: (k) => { storageMap.delete(String(k)); },
    clear: () => { storageMap.clear(); },
    key: (i) => [...storageMap.keys()][i] ?? null,
    get length() { return storageMap.size; },
  };
  const history = {
    state: null,
    replaceState(nextState, _title, url) {
      this.state = nextState ?? null;
      if (typeof url === "string") {
        if (url.startsWith("#")) {
          location.hash = url;
        } else {
          const hashIdx = url.indexOf("#");
          const base = hashIdx >= 0 ? url.slice(0, hashIdx) : url;
          location.hash = hashIdx >= 0 ? url.slice(hashIdx) : "";
          const qIdx = base.indexOf("?");
          if (qIdx >= 0) {
            if (qIdx > 0) location.pathname = base.slice(0, qIdx);
            location.search = base.slice(qIdx);
          } else {
            if (base) location.pathname = base;
            location.search = "";
          }
        }
      }
    },
  };
  const resizeObservers = [];
  globalThis.ResizeObserver = class {
    constructor(callback) { this.callback = callback; this.targets = new Set(); this.disconnected = false; resizeObservers.push(this); }
    observe(target) { this.targets.add(target); }
    disconnect() { this.disconnected = true; this.targets.clear(); }
    trigger(target) {
      if (!this.disconnected && this.targets.has(target)) {
        this.callback([{target, contentRect:target.getBoundingClientRect()}], this);
      }
    }
  };
  const token = { value: "" };
  const selection = { value: null };
  globalThis.document = {
    // The write token lives in a <meta> the server templates into the page.
    querySelector: (selector) => (selector.includes("expnote-token") ? { getAttribute: () => token.value } : null),
    createElement: (tag) => new Element_(tag),
    createElementNS: (_ns, tag) => new Element_(tag),
    createTextNode: (t) => new Text_(t),
    createRange: () => new Range_(),
    getElementById: (id) => ids[id],
    addEventListener: (type, fn) => { (documentListeners[type] ||= []).push(fn); },
    removeEventListener: (type, fn) => { documentListeners[type] = (documentListeners[type] || []).filter((item) => item !== fn); },
    documentElement: root,
    body,
    title: "",
  };
  globalThis.localStorage = localStorage;
  globalThis.window = {
    location,
    history,
    localStorage,
    addEventListener: (type, fn) => { (windowListeners[type] ||= []).push(fn); },
    getSelection: () => selection.value,
    scrollTo() {},
    confirm: () => true,
    // Wide screen: master-detail previews render, so the smoke run covers them.
    matchMedia: () => ({ matches: true }),
  };
  Object.defineProperty(globalThis, "navigator", { value: { clipboard: { writeText: async () => {} } }, configurable: true });
  globalThis.FormData = class { constructor(form) { this.form = form; } entries() { return []; } };
  return {
    ids,
    location,
    history,
    localStorage,
    body,
    root,
    resizeObservers,
    resize: target => resizeObservers.forEach(observer => observer.trigger(target)),
    setToken: (value) => { token.value = value; },
    setSelection: (value) => { selection.value = value; },
    fireDocument: (type, event = {}) => (documentListeners[type] || []).forEach((fn) =>
      fn({ type, target: body, preventDefault() {}, ...event })),
    fireWindow: (type, event = {}) => (windowListeners[type] || []).forEach((fn) =>
      fn({ type, target: globalThis.window, preventDefault() {}, ...event })),
    fireKeyDown: (event) => (documentListeners.keydown || []).forEach((fn) =>
      fn({ target: body, preventDefault() {}, ...event })),
    fireHashChange: () => (windowListeners.hashchange || []).forEach((fn) => fn()),
  };
}

export function walk(node, visit) {
  visit(node);
  (node.childNodes || []).forEach((c) => walk(c, visit));
}

const esc = (t) => t.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

export function toHtml(node, depth = 0) {
  const pad = "  ".repeat(depth);
  if (node.nodeType === 3) return `${pad}${esc(node.data)}\n`;
  const attrs = Object.entries(node.attrs).map(([k, v]) => ` ${k}="${esc(v).replace(/"/g, "&quot;")}"`).join("");
  const tag = node.tagName.toLowerCase();
  const inner = node.raw !== null && node.raw !== "" ? `${pad}  <!-- server html -->${node.raw.slice(0, 80)}...\n` : node.childNodes.map((c) => toHtml(c, depth + 1)).join("");
  return `${pad}<${tag}${attrs}>\n${inner}${pad}</${tag}>\n`;
}
