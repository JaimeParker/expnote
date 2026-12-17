// The only file that lists built-in components (contract 9.3): one import and one `define`
// per component, plus the stylesheet they share. Adding a built-in = components/<id>.js + a line here.
import * as registry from "/research/runs/registry.js";
import docs from "/research/runs/components/docs.js";
import files from "/research/runs/components/files.js";
import kv from "/research/runs/components/kv.js";
import markdown from "/research/runs/components/markdown.js";
import media from "/research/runs/components/media.js";
import metadata from "/research/runs/components/metadata.js";
import metrics from "/research/runs/components/metrics.js";
import rigCard from "/research/runs/components/rig-card.js";
import table from "/research/runs/components/table.js";
import text from "/research/runs/components/text.js";

export const BUILTIN_COMPONENTS = [text, markdown, metadata, metrics, kv, table, media, files, rigCard, docs];

const STYLESHEET = "/research/runs/components/components.css";

// Component rules live in `@layer runs`, like runs.css; the link is added once.
function ensureStyles() {
  const head = typeof document !== "undefined" ? document.head : null;
  if (!head || head.querySelector?.("link[data-runs-components]")) return;
  const link = document.createElement("link");
  link.setAttribute("rel", "stylesheet");
  link.setAttribute("href", STYLESHEET);
  link.setAttribute("data-runs-components", "1");
  head.append(link);
}

for (const def of BUILTIN_COMPONENTS) registry.define(def);
ensureStyles();
