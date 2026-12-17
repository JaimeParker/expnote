// Hash routing state shared by the shell and the pages.
// A selection (`?sel=`) inside a master-detail page is changed in place: no re-render, no lost scroll.

export function parseHash(hash) {
  const [pathPart, query = ""] = hash.replace(/^#\/?/, "").split("?");
  const parts = pathPart.split("/").filter(Boolean).map((p) => {
    try {
      return decodeURIComponent(p);
    } catch {
      return p;
    }
  });
  return { parts, params: new URLSearchParams(query) };
}

// The route without `sel`: two hashes with the same base show the same page.
export function baseOf(hash) {
  const { parts, params } = parseHash(hash);
  params.delete("sel");
  const query = params.toString();
  return parts.join("/") + (query ? `?${query}` : "");
}

export const nav = { baseKey: null, view: null, refresh: null, onWriteHash: null };

// Rewrite the address bar without rendering again. `push` adds a history entry.
export function writeHash(hash, { push = false } = {}) {
  nav.onWriteHash?.(hash);
  nav.baseKey = baseOf(hash);
  const history = window.history;
  if (history && history.pushState && history.replaceState) {
    (push ? history.pushState : history.replaceState).call(history, null, "", hash);
  } else {
    window.location.hash = hash;
  }
}

// The hashes of the discussion pages before the methodology pages (spec 6.1), and the
// new hash each one is shown at: `discussions` is the methodology page, `discuss/<topic>`
// its topic page (`tab` dropped), `discuss-doc/<DOC>` its document page; a document link
// that named a decision (`dq`) opens that record, and a `#ANN-n` fragment (the old link to
// an annotation) opens the annotation's record page. The plans dashboard was the project
// home before the Overview: a project hash with its filter (`?status=`) opens Plans with it.
// The Runs hashes of the old name keep working too (bookmarks): `#/mocs` is `#/collections`
// and `#/moc/<id>[?...]` is `#/collection/<id>[?...]`, the rest of the hash kept as it is.
// Null for any other hash.
export function redirectHash(hash) {
  if (!hash || !hash.startsWith("#/")) return null;
  const legacy = hash.match(/^#\/(mocs?)(?=[/?#]|$)/);
  if (legacy) return `#/${legacy[1] === "mocs" ? "collections" : "collection"}${hash.slice(legacy[0].length)}`;
  const cut = hash.indexOf("#", 1);
  const fragment = cut < 0 ? "" : hash.slice(cut + 1);
  const { parts, params } = parseHash(cut < 0 ? hash : hash.slice(0, cut));
  if (parts[0] !== "p" || !parts[1]) return null;
  const enc = encodeURIComponent;
  const base = `#/p/${enc(parts[1])}`;
  const kind = parts[2];
  const id = parts.slice(3).join("/");
  const query = () => {
    const text = params.toString();
    return text ? `?${text}` : "";
  };
  if (!kind && params.has("status")) return `${base}/plans${query()}`;
  if (kind === "discussions" || (kind === "discuss" && !id)) return `${base}/methodology`;
  const annotation = /^[A-Za-z][A-Za-z0-9_-]*-\d+$/.test(fragment) ? fragment : null;
  if (annotation && (kind === "discuss" || kind === "discuss-doc") && id) return `${base}/m/${enc(annotation)}`;
  if (kind === "discuss") {
    params.delete("tab");
    return `${base}/methodology/topic/${enc(id)}${query()}`;
  }
  if (kind === "discuss-doc") {
    if (!id) return `${base}/methodology`;
    const dq = params.get("dq");
    if (dq) return `${base}/m/${enc(dq)}`;
    return `${base}/methodology/doc/${enc(id)}${query()}`;
  }
  return null;
}
