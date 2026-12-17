// Opt-in user components (contract 9.6). The loading contract is fixed now; Phase 3 turns it on.
//
//   settings   `config_home()/run-components.json` as the server will serve it:
//              { enabled: false, components: [{ id: "acme.heatmap", file: "heatmap.js", sha256 }] }
//   a module   `/research/run-components/<file>`: the default export is a component definition (9.2)
//              with a dotted id, registered with `origin: "user"`
//
// Nothing is loaded unless the settings say `enabled: true` (the default is off, like
// `custom_css_enabled`) and safe mode (`?safe_components=1`) is not asked for. Until a section
// can reach a user component, a template naming it shows the "unavailable" placeholder.
import { define } from "/research/runs/registry.js";

const FILE = /^[A-Za-z0-9][A-Za-z0-9._-]*\.js$/;
const errors = [];

export const userComponentErrors = () => errors.slice();

export function safeMode(search = globalThis.location?.search || "") {
  return new URLSearchParams(search).get("safe_components") === "1";
}

// Import every listed file; one that fails is recorded in `userComponentErrors()` and skipped,
// never thrown. Resolves the ids that were registered.
export async function loadUserComponents({ settings = null, safe = safeMode(), importer = (url) => import(url), register = define } = {}) {
  errors.length = 0;
  if (!settings || settings.enabled !== true || safe) return [];
  const loaded = [];
  for (const entry of settings.components || []) {
    try {
      if (!entry || typeof entry.file !== "string" || !FILE.test(entry.file)) throw new Error("not a plain .js file name");
      const def = (await importer(`/research/run-components/${entry.file}`)).default;
      if (!def || def.id !== entry.id) throw new Error(`the module does not export component "${entry.id}"`);
      register({ ...def, origin: "user" });
      loaded.push(def.id);
    } catch (error) {
      errors.push({ id: entry && entry.id, file: entry && entry.file, message: error.message });
    }
  }
  return loaded;
}
