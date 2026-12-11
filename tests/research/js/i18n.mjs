// Core runtime & catalog parity test suite for ExpnoteI18n.
// Runs directly under Node: `node --import ./register.mjs i18n.mjs`
import { readFileSync } from "node:fs";
import assert from "node:assert/strict";

// 1. Pre-DOM import safety: importing the manifest must NOT touch DOM/storage/fetch.
import i18n, {
  LANGUAGES,
  applyDom,
  bind,
  formatError,
  getLang,
  has,
  init,
  onLangChange,
  parts,
  register,
  setLang,
  t,
  tEnum,
  withLangHref,
  _inspect,
} from "/research/i18n-research.js";

// Also load the Runs catalogs to test ALL 5 domains in one pass.
import "/research/i18n-runs-en.js";
import "/research/i18n-runs-zh.js";
import "/research/i18n-runs-mixed.js";
import "/research/plotly-locale-zh-cn.js";

import { installDom } from "./dom_shim.mjs";

// Pre-DOM default must be "mixed"
assert.equal(getLang(), "mixed");
assert.equal(LANGUAGES.length, 3);
assert.equal(t("meth.ruling.heading"), "Rulings · 裁定");
assert.equal(t("meth.ruling.heading", {}, { lang: "en" }), "Rulings");
assert.equal(t("meth.ruling.heading", {}, { lang: "zh" }), "裁定");
assert.equal(t("runs.chart.compareFootnote"), "* 星标为relation中记录的推荐对比实验");
assert.equal(t("runs.chart.compareFootnote", {}, { lang: "en" }), "* Starred runs are recommended comparisons recorded in relation.");
assert.equal(t("runs.chart.compareFootnote", {}, { lang: "zh" }), "* 星标为 relation 中记录的推荐对比实验");

// Mixed overrides whole entry before plural selection; en uses PluralRules; zh uses other
assert.equal(t("meth.map.folded", { count: 1 }, { lang: "en" }), "1 finding folded");
assert.equal(t("meth.map.folded", { count: 3 }, { lang: "en" }), "3 findings folded");
assert.equal(t("meth.map.folded", { count: 1 }, { lang: "zh" }), "已折叠 1 条发现");
assert.equal(t("meth.map.folded", { count: 1 }, { lang: "mixed" }), "1 findings folded");

// Registration guards: duplicate & wrong prefix must throw
assert.throws(() => register("common", "en", {}), /duplicate registration/i);
assert.throws(() => register("unknown", "en", {}), /unknown domain/i);

// Local Plotly zh-CN locale registered cleanly
assert.equal(globalThis.ExpnotePlotlyZhCn?.name, "zh-CN");
assert.equal(globalThis.ExpnotePlotlyZhCn?.dictionary?.Zoom, "缩放");

// 2. DOM, URL precedence, storage sync, live switching, bindings, parts()
const dom = installDom();
dom.location.pathname = "/research/";
dom.location.search = "?lang=zh&foo=1";
dom.location.hash = "#/p/mockid/methodology";
dom.localStorage.setItem("expnote.lang", "en");

// URL ?lang= wins and MUST NOT write back to localStorage
assert.equal(init({ useStorage: true }), "zh");
assert.equal(dom.localStorage.getItem("expnote.lang"), "en");
assert.equal(dom.root.getAttribute("lang"), "zh-CN");
assert.equal(dom.root.getAttribute("data-lang"), "zh");

// While pinned by URL, storage event must NOT override
dom.fireWindow("storage", { key: "expnote.lang", newValue: "mixed" });
assert.equal(getLang(), "zh");

// withLangHref preserves explicit lang and hash
assert.equal(withLangHref("/research/#/p/mockid"), "/research/?lang=zh#/p/mockid");

// Unpinned tab follows storage events without writing back
dom.location.search = "";
dom.localStorage.setItem("expnote.lang", "en");
assert.equal(init({ useStorage: true }), "en");
assert.equal(dom.root.getAttribute("lang"), "en");
const events = [];
const unsub = onLangChange((d) => events.push(d));
dom.fireWindow("storage", { key: "expnote.lang", newValue: "zh" });
assert.equal(getLang(), "zh");
assert.equal(events.length, 1);
assert.equal(events[0].source, "storage");
assert.equal(dom.location.search, ""); // storage event must not rewrite URL

// User switch writes localStorage, updates URL preserving hash & other params, updates DOM & bindings
dom.location.search = "?foo=bar";
dom.location.hash = "#/p/mockid/plans";
const container = document.createElement("div");
const heading = document.createElement("h2");
heading.setAttribute("data-i18n", "meth.ruling.heading");
const input = document.createElement("input");
input.setAttribute("data-i18n-ph", "common.lang.label");
input.setAttribute("data-i18n-attr", "title:common.actions.apply,aria-label:common.actions.cancel");
const bound = document.createElement("span");
container.appendChild(heading);
container.appendChild(input);
container.appendChild(bound);
dom.body.appendChild(container);
bind(bound, "text", (api) => api.t("meth.map.folded", { count: 2 }));
applyDom(container);
assert.equal(heading.textContent, "裁定");
assert.equal(input.getAttribute("placeholder"), "语言");
assert.equal(input.getAttribute("title"), "应用");
assert.equal(input.getAttribute("aria-label"), "取消");
assert.equal(bound.textContent, "已折叠 2 条发现");

setLang("en");
assert.equal(dom.localStorage.getItem("expnote.lang"), "en");
assert.equal(dom.location.search, "?foo=bar&lang=en");
assert.equal(dom.location.hash, "#/p/mockid/plans");
assert.equal(dom.root.getAttribute("lang"), "en");
assert.equal(heading.textContent, "Rulings");
assert.equal(input.getAttribute("placeholder"), "Language");
assert.equal(input.getAttribute("title"), "Apply");
assert.equal(input.getAttribute("aria-label"), "Cancel");
assert.equal(bound.textContent, "2 findings folded");

// Detached bound nodes are skipped/pruned on document update
bound.remove();
const beforeCount = _inspect().bindingCount;
setLang("mixed");
assert.equal(_inspect().bindingCount, beforeCount - 1);
assert.equal(heading.textContent, "Rulings · 裁定");

// parts() returns ordered nodes/strings without HTML parsing
const badge = document.createElement("b");
badge.textContent = "5";
const p = parts("meth.map.folded", { count: badge }, { lang: "zh" });
assert.deepEqual(p, ["已折叠 ", badge, " 条发现"]);

// tEnum fallback when key is absent
assert.equal(tEnum("plan", "unknown-state"), "unknown-state");

// formatError respects ui metadata in pure modes and preserves raw message in mixed
const sampleErr = {
  code: "SAMPLE",
  message: "Raw server error",
  ui: { message: { key: "demo.readonly.toast", params: {} } },
};
assert.equal(formatError(sampleErr, { lang: "mixed" }).message, "Raw server error");
assert.equal(formatError(sampleErr, { lang: "en" }).message, t("demo.readonly.toast", {}, { lang: "en" }));
assert.equal(formatError(sampleErr, { lang: "zh" }).message, t("demo.readonly.toast", {}, { lang: "zh" }));

unsub();

// 3. Automated Catalog Integrity Gate across ALL registered domains
const info = _inspect();
const placeholderSet = (entry) => {
  const texts = typeof entry === "string" ? [entry] : Object.values(entry);
  const vars = new Set();
  for (const s of texts) {
    for (const m of s.matchAll(/\{([A-Za-z0-9_.-]+)\}/g)) vars.add(m[1]);
  }
  return Array.from(vars).sort();
};

const CJK_RE = /[\u3400-\u9fff]/;

for (const domain of info.domains) {
  const enMap = info.domainKeys[domain].en;
  const zhMap = info.domainKeys[domain].zh;
  const mixMap = info.domainKeys[domain].mixed;
  const enKeys = Object.keys(enMap).sort();
  const zhKeys = Object.keys(zhMap).sort();
  const mixKeys = Object.keys(mixMap).sort();

  assert.deepEqual(zhKeys, enKeys, `EN/ZH key mismatch in domain "${domain}"`);

  for (const k of mixKeys) {
    assert.ok(
      Object.prototype.hasOwnProperty.call(enMap, k),
      `mixed key "${k}" in domain "${domain}" has no matching en key`
    );
  }

  for (const k of enKeys) {
    const enVal = enMap[k];
    const zhVal = zhMap[k];
    const enTexts = typeof enVal === "string" ? [enVal] : Object.values(enVal);
    const zhTexts = typeof zhVal === "string" ? [zhVal] : Object.values(zhVal);
    for (const s of enTexts) {
      assert.ok(s.length > 0, `empty en value for "${k}"`);
      assert.ok(!CJK_RE.test(s), `stray CJK in en key "${k}": ${s}`);
    }
    for (const s of zhTexts) {
      assert.ok(s.length > 0, `empty zh value for "${k}"`);
    }
    assert.deepEqual(
      placeholderSet(zhVal),
      placeholderSet(enVal),
      `placeholder mismatch between en and zh for "${k}"`
    );
    if (Object.prototype.hasOwnProperty.call(mixMap, k)) {
      assert.deepEqual(
        placeholderSet(mixMap[k]),
        placeholderSet(enVal),
        `placeholder mismatch between en and mixed for "${k}"`
      );
    }
  }
}

assert.ok(has("common.lang.label", { lang: "en" }));
assert.ok(has("common.lang.label", { lang: "zh" }));
assert.ok(has("common.lang.label", { lang: "mixed" }));
assert.ok(!has("common.nonexistent", { lang: "en" }));

// W1 golden baseline: sparse mixed overrides must match the verbatim 16e06d4 literals.
const golden = JSON.parse(readFileSync(new URL("./i18n-common.golden.json", import.meta.url), "utf8"));
const commonMixed = _inspect().domainKeys.common.mixed;
assert.deepEqual(Object.keys(commonMixed).sort(), Object.keys(golden).sort());
for (const [key, literal] of Object.entries(golden)) {
  assert.equal(commonMixed[key], literal, `mixed golden mismatch for "${key}"`);
  assert.equal(t(key, { seconds: 30 }, { lang: "mixed" }), literal.replaceAll("{seconds}", "30"));
}
assert.equal(tEnum("plan", "draft", { lang: "zh" }), "草案");
assert.equal(tEnum("level", "FAIL", { lang: "en" }), "fail");
assert.equal(tEnum("level", "FAIL", { lang: "zh" }), "失败");

// Core golden baseline: the mixed catalog is locked exactly, like common above.
const coreGolden = JSON.parse(readFileSync(new URL("./i18n-core.golden.json", import.meta.url), "utf8"));
const coreMixed = _inspect().domainKeys.core.mixed;
assert.deepEqual(Object.keys(coreMixed).sort(), Object.keys(coreGolden).sort());
for (const [key, literal] of Object.entries(coreGolden)) {
  assert.equal(coreMixed[key], literal, `core mixed golden mismatch for "${key}"`);
}
assert.equal(t("core.doc.versionExternal", { seq: 2, count: 1 }, { lang: "en" }), "v2 (your direct edit · 1 annotation)");
assert.equal(t("core.doc.versionExternal", { seq: 2, count: 3 }, { lang: "en" }), "v2 (your direct edit · 3 annotations)");
assert.equal(t("core.doc.versionExternal", { seq: 2, count: 3 }, { lang: "zh" }), "v2（你的直接编辑 · 3 条）");
assert.equal(t("core.doc.versionCurrent", { seq: 3 }, { lang: "mixed" }), "v3 (当前)");
assert.equal(t("ann.queue.openLine", { open: 2, total: 3 }, { lang: "mixed" }), "2/3 未闭环");

console.log(
  JSON.stringify({
    ok: true,
    domains: info.domains,
    counts: Object.fromEntries(
      info.domains.map((d) => [
        d,
        {
          en: Object.keys(info.domainKeys[d].en).length,
          zh: Object.keys(info.domainKeys[d].zh).length,
          mixed: Object.keys(info.domainKeys[d].mixed).length,
        },
      ])
    ),
  })
);
