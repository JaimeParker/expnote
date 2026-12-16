// Lazy KaTeX rendering for server- and client-emitted math spans.
// katex.render builds DOM and sets styles through CSSOM, which the CSP allows; never use innerHTML.
const KATEX_JS = "/research/katex/katex.mjs";
const KATEX_CSS = "/research/katex/katex.min.css";

// Match the prose delimiters in render.py. Keep code and escaped backslashes
// ahead of dollar handling, and require an entire run of opening backticks.
const FENCE = /^(\x60{3}|~~~).*?^\1[^\n]*$/gms;
const MATH = new RegExp([
  String.raw`(?<![\\\x60])(\x60+)(?!\x60)(?:(?!\n[ \t]*\n).)+?(?<!\x60)\1(?!\x60)`,
  String.raw`\\\\`,
  String.raw`(?<escapedDollar>\\\$)`,
  String.raw`\$\$(?<block>(?:\\.|[^$\\]|\$(?!\$))+?)\$\$`,
  String.raw`(?<!\$)\$(?=[^\p{White_Space}\x1c-\x1f$])(?<inline>(?:\\.|[^$\\\n]|\n(?![ \t]*\n))+?)(?<![\p{White_Space}\x1c-\x1f])\$(?!\p{Nd})`,
].join("|"), "gsu");

export function tokenizeMath(text) {
  const source = String(text ?? "");
  const tokens = [];
  let plain = [];
  const flushText = () => {
    const text = plain.join("");
    if (text) tokens.push({ text });
    plain = [];
  };
  const scan = (prose) => {
    let end = 0;
    for (const match of prose.matchAll(MATH)) {
      const { escapedDollar, block, inline } = match.groups;
      const tex = block === undefined ? inline : block.trim();
      plain.push(prose.slice(end, match.index));
      if (tex) {
        flushText();
        tokens.push({ text: match[0], tex, display: block !== undefined });
      } else {
        plain.push(escapedDollar ? "$" : match[0]);
      }
      end = match.index + match[0].length;
    }
    plain.push(prose.slice(end));
  };
  let end = 0;
  for (const fence of source.matchAll(FENCE)) {
    scan(source.slice(end, fence.index));
    plain.push(fence[0]);
    end = fence.index + fence[0].length;
  }
  scan(source.slice(end));
  flushText();
  return tokens;
}

export function mathSpan(tex, display, source) {
  const span = document.createElement("span");
  const mark = display ? "$$" : "$";
  span.setAttribute("class", "math");
  span.setAttribute("data-tex", tex);
  span.setAttribute("data-display", display ? "1" : "0");
  span.textContent = source ?? mark + tex + mark;
  return span;
}

export function mathNodes(text) {
  return tokenizeMath(text).map(({ text, tex, display }) =>
    tex === undefined ? document.createTextNode(text) : mathSpan(tex, display, text),
  );
}

// Server-escaped HTML fields (run purpose/result, notes) carry `$...$` as plain text.
// Inside every `[data-math-text]` element, text nodes become math spans through
// mathNodes, so the page-level pass draws them. Code and finished formulas are left
// alone, and a second call finds nothing left to change.
const MATH_TEXT_SKIP = new Set(["CODE", "PRE", "SCRIPT", "STYLE", "TEXTAREA"]);
export function mathifyText(root) {
  const texts = [];
  const collect = (node, active) => {
    for (const child of [...(node.childNodes || [])]) {
      if (child.nodeType === 3) {
        if (active && child.data.includes("$")) texts.push(child);
      } else if (child.nodeType === 1) {
        const tag = String(child.tagName || "").toUpperCase();
        const cls = ` ${child.getAttribute?.("class") || ""} `;
        if (MATH_TEXT_SKIP.has(tag) || cls.includes(" math ")) continue;
        collect(child, active || child.hasAttribute?.("data-math-text"));
      }
    }
  };
  if (root) collect(root, root.hasAttribute?.("data-math-text") === true);
  for (const text of texts) {
    const nodes = mathNodes(text.data);
    if (nodes.some((node) => node.nodeType === 1)) text.replaceWith(...nodes);
  }
  return root;
}

let katexPromise = null;
let translatePromise = null;

// Lazy like KaTeX: a statically imported i18n manifest would break renderMath's
// degrade-gracefully contract when the catalogs are absent (bare test static
// dir), so fall back to the raw KaTeX error text there.
function loadTranslate() {
  if (!translatePromise) {
    translatePromise = import("/research/i18n-research.js")
      .then((mod) => mod.t || ((key, params) => (params && params.message) || key))
      .catch(() => (key, params) => (params && params.message) || key);
  }
  return translatePromise;
}

function loadKatex() {
  if (!katexPromise) {
    katexPromise = (async () => {
      const mod = await import(KATEX_JS);
      try {
        const link = document.createElement("link");
        link.rel = "stylesheet";
        link.href = KATEX_CSS;
        document.head.appendChild(link);
      } catch {
        // stylesheet is cosmetic; rendering still works without it
      }
      return mod.default || mod;
    })().catch(() => null);
  }
  return katexPromise;
}

// Above this many pending formulas a document is "large": visible formulas render
// first and the rest follow in yielded slices instead of one long synchronous pass.
// At or below it the historical single-pass behaviour is unchanged.
export const LARGE_MATH_THRESHOLD = 36;
export const MATH_SLICE_SIZE = 12;

function yieldTurn(schedule) {
  if (typeof schedule === "function") return schedule();
  if (typeof globalThis.requestIdleCallback === "function") {
    return new Promise((resolve) => globalThis.requestIdleCallback(() => resolve(), { timeout: 50 }));
  }
  return new Promise((resolve) => setTimeout(resolve, 0));
}

// 0 for formulas in (or near) the viewport, then by distance below/above it, so
// the reader sees the formulas it is looking at rendered first. Elements without
// layout (headless fakes, detached fragments) keep their document order.
function viewportOrder(els) {
  const viewportH = globalThis.innerHeight || document?.documentElement?.clientHeight || 800;
  const scored = els.map((el, index) => {
    let score = 2;
    try {
      const rect = el.getBoundingClientRect?.();
      if (rect && Number.isFinite(rect.top) && Number.isFinite(rect.bottom)) {
        if (rect.bottom >= -viewportH && rect.top <= viewportH * 2) score = 0;
        else if (rect.top > viewportH * 2) score = 1 + (rect.top - viewportH * 2);
        else score = 1 + (-viewportH - rect.bottom);
      }
    } catch { /* keep document order */ }
    return { el, index, score };
  });
  scored.sort((a, b) => a.score - b.score || a.index - b.index);
  return scored.map(({ el }) => el);
}

export async function renderMath(root, options = {}) {
  try {
    const read = (el, key, attr) => el.dataset?.[key] ?? el.getAttribute?.("data-" + attr);
    const set = (el, key, attr, value) => {
      if (el.dataset) el.dataset[key] = value;
      else el.setAttribute("data-" + attr, value);
    };
    const pending = [...(root?.querySelectorAll?.(".math[data-display]") || [])]
      .filter((el) => !read(el, "mathDone", "math-done"));
    if (!pending.length) return;
    for (const el of pending) set(el, "mathDone", "math-done", "pending");
    // Detachment is only meaningful for elements that were connected when the
    // pass began: a not-yet-mounted prose box (ui.prose renders before insertion)
    // must still render. Remember who was connected; if such an element (or the
    // root) is gone at its turn, cancel it and clear the pending mark so a later
    // pass over a re-attached node can still render it.
    const wasConnected = new Map(pending.map((el) => [el, el.isConnected === true]));
    let rootWasConnected = root?.isConnected === true;
    const isDetached = (el) => {
      if (rootWasConnected && root.isConnected !== true) return true;
      if (wasConnected.get(el) && el.isConnected !== true) return true;
      if (rootWasConnected && typeof root.contains === "function" && !root.contains(el)) return true;
      return false;
    };
    const resetPending = (el) => {
      if (read(el, "mathDone", "math-done") === "pending") set(el, "mathDone", "math-done", "");
    };
    const katex = await loadKatex();
    const t = await loadTranslate();
    rootWasConnected ||= root?.isConnected === true;
    const renderOne = (el, { checkDetached = false } = {}) => {
      if (read(el, "mathDone", "math-done") !== "pending") return true;
      if (checkDetached && isDetached(el)) { resetPending(el); return false; }
      const source = el.textContent;
      // data-tex is the canonical text the annotator indexes by; pin it before
      // KaTeX replaces the children so partial rendering never changes offsets.
      const tex = read(el, "tex", "tex") ?? source;
      set(el, "tex", "tex", tex);
      set(el, "mathDone", "math-done", "1");
      if (!katex) return true; // sources stay visible as plain text
      const display = read(el, "display", "display") === "1";
      try {
        katex.render(tex, el, {
          displayMode: display,
          throwOnError: true,
          strict: "ignore",
          trust: false,
          maxSize: 50,
          output: "htmlAndMathml",
        });
      } catch (err) {
        const mark = display ? "$$" : "$";
        el.textContent = source === tex ? mark + tex + mark : source;
        if (el.classList) el.classList.add("math-error");
        else el.setAttribute?.("class", (el.getAttribute?.("class") || "math") + " math-error");
        el.title = t("core.math.error", { message: String((err && err.message) || err) });
      }
      return true;
    };
    const threshold = options.largeThreshold ?? LARGE_MATH_THRESHOLD;
    if (pending.length <= threshold) {
      for (const el of pending) renderOne(el);
      return;
    }
    // Large document: viewport-first, sliced. An IntersectionObserver pulls a
    // formula in as soon as it scrolls into view; the sliced loop yields between
    // slices so painting/scrolling stays responsive, and always disconnects the
    // observer when the queue drains or the pass is cancelled by detachment.
    const remaining = new Set(viewportOrder(pending));
    const priority = new Set();
    const sliceSize = Math.max(1, options.sliceSize ?? MATH_SLICE_SIZE);
    let observer = null;
    try {
      if (typeof globalThis.IntersectionObserver === "function") {
        try {
          observer = new globalThis.IntersectionObserver((entries) => {
            for (const entry of entries) {
              if (entry.isIntersecting && remaining.has(entry.target)) priority.add(entry.target);
            }
          });
          for (const el of remaining) observer.observe(el);
        } catch {
          observer?.disconnect?.();
          observer = null;
        }
      }
      while (remaining.size) {
        if (rootWasConnected && root.isConnected !== true) break;
        rootWasConnected ||= root?.isConnected === true;
        const start = performance.now();
        for (let count = 0; count < sliceSize && remaining.size; count++) {
          if (count && performance.now() - start >= 8) break;
          const el = (priority.size ? priority : remaining).values().next().value;
          priority.delete(el);
          remaining.delete(el);
          observer?.unobserve?.(el);
          renderOne(el, { checkDetached: true });
        }
        if (remaining.size) await yieldTurn(options.schedule);
      }
    } finally {
      observer?.disconnect?.();
      for (const el of remaining) resetPending(el);
    }
  } catch {
    // fire-and-forget: never surface rendering problems to callers
  }
}
