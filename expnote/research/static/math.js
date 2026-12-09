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
  String.raw`\$\$(?<block>(?:\\.|[^$\\])+?)\$\$`,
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

export async function renderMath(root) {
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
    const katex = await loadKatex();
    const t = await loadTranslate();
    for (const el of pending) {
      if (read(el, "mathDone", "math-done") !== "pending") continue;
      const source = el.textContent;
      const tex = read(el, "tex", "tex") ?? source;
      set(el, "tex", "tex", tex);
      set(el, "mathDone", "math-done", "1");
      if (!katex) continue; // sources stay visible as plain text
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
    }
  } catch {
    // fire-and-forget: never surface rendering problems to callers
  }
}
