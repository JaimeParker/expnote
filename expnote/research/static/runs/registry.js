// Component registry (contract 9.3): the one place a template's `component` id is resolved.
// Built-ins and user components go through the same `define`; `mount` never throws, so one
// broken or missing component costs its own section and nothing else.
import { h } from "/research/ui.js";
import { defineComponent } from "/research/runs/component.js";
import { tr } from "/research/runs/template-api.js";

const defs = new Map();

const BUILTIN_ID = /^[a-z][a-z0-9-]*$/;
const USER_ID = /^[a-z][a-z0-9-]*(\.[a-z][a-z0-9-]*)+$/; // third parties carry a dot: "acme.heatmap"
const OPTION_TYPES = new Set(["string", "number", "boolean", "enum", "string[]", "object[]"]);

const isPlain = (value) => value !== null && typeof value === "object" && !Array.isArray(value);
const enumValues = (spec) => (spec.values || []).map((v) => (isPlain(v) ? v.id : v));

function checkType(spec, value) {
  switch (spec.type) {
    case "string": return typeof value === "string";
    case "number": return typeof value === "number" && Number.isFinite(value);
    case "boolean": return typeof value === "boolean";
    case "enum": return enumValues(spec).includes(value);
    case "string[]": return Array.isArray(value) && value.every((v) => typeof v === "string");
    case "object[]": return Array.isArray(value) && value.every(isPlain);
    default: return false;
  }
}

// `accepts` is the JSON-schema subset of 9.2: { name: { type, required?, default?, values? } }.
function checkAccepts(id, accepts) {
  if (!isPlain(accepts)) throw new Error(`component "${id}": accepts must be an object`);
  for (const [name, spec] of Object.entries(accepts)) {
    if (!isPlain(spec) || !OPTION_TYPES.has(spec.type)) throw new Error(`component "${id}": option "${name}" has an unknown type`);
    if (spec.type === "enum" && !(Array.isArray(spec.values) && spec.values.length)) throw new Error(`component "${id}": enum option "${name}" needs values`);
    if (spec.default !== undefined && !checkType(spec, spec.default)) throw new Error(`component "${id}": the default of option "${name}" is not a ${spec.type}`);
  }
}

// Register a component. A duplicate id throws unless `replace`. The definition is stored as
// given (same object), so a caller can compare `get(id) === def`.
export function define(input, { replace = false } = {}) {
  const def = defineComponent(input);
  if (!def || typeof def !== "object") throw new Error("a component definition is required");
  const { id } = def;
  const user = def.origin === "user";
  if (typeof id !== "string" || !(user ? USER_ID : BUILTIN_ID).test(id)) {
    throw new Error(user ? `user component id "${id}" must look like "vendor.name"` : `component id "${id}" must match ${BUILTIN_ID}`);
  }
  if (!Number.isInteger(def.version) || def.version < 1) throw new Error(`component "${id}": version must be an integer >= 1`);
  if (typeof def.render !== "function") throw new Error(`component "${id}": render must be a function`);
  if (def.needs !== undefined && !(Array.isArray(def.needs) && def.needs.every((n) => typeof n === "string"))) throw new Error(`component "${id}": needs must be a list of strings`);
  checkAccepts(id, def.accepts === undefined ? {} : def.accepts);
  if (defs.has(id) && !replace) throw new Error(`component "${id}" is already defined`);
  if (defs.has(id) && user && defs.get(id).origin !== "user") throw new Error(`component "${id}" is built in`);
  defs.set(id, def);
  return def;
}

export function get(id) {
  return defs.get(id) || null;
}

export function list() {
  return [...defs.values()].map((d) => ({
    id: d.id, version: d.version, origin: d.origin || "builtin", accepts: d.accepts || {}, needs: d.needs || [],
  }));
}

// ---- options ---------------------------------------------------------------------------

// Defaults applied, types and required checked: `{ options, problems }`. Options the
// component does not declare pass through untouched (a newer template on an older build).
export function resolveOptions(def, given) {
  const accepts = def.accepts || {};
  const options = { ...(given || {}) };
  const problems = [];
  for (const [name, spec] of Object.entries(accepts)) {
    if (options[name] === undefined || options[name] === null) {
      delete options[name];
      if (spec.default !== undefined) options[name] = spec.default;
      else if (spec.required) problems.push(`option "${name}" is required`);
      continue;
    }
    if (!checkType(spec, options[name])) problems.push(`option "${name}" must be ${spec.type === "enum" ? `one of ${enumValues(spec).join(", ")}` : `a ${spec.type}`}`);
  }
  return { options, problems };
}

// ---- mounting --------------------------------------------------------------------------

// A section whose component needs the live (current, writable) workspace has no place in a
// linked read-only one: the page leaves it out entirely.
export function isHidden(section, ctx) {
  const def = defs.get(section.component);
  return Boolean(def && ctx.readonly && (def.needs || []).includes("live"));
}

function card(ctx, state, key, params) {
  return h("div", { class: "run-unavailable", "data-state": state, role: state === "error" ? "alert" : "status" }, tr(key, params, ctx.t));
}

// The section's own ctx: the page ctx plus `section`, defaulted `options` and an `emit` bound
// to this section's element. Frozen, like the page ctx.
function sectionCtx(page, section, options, el, offs) {
  const theme = page.theme || {};
  return Object.freeze({
    ...page,
    section,
    options: Object.freeze({ ...options }),
    theme: {
      palette: (...args) => theme.palette?.(...args),
      onChange: (callback) => {
        const off = theme.onChange?.(callback) || (() => {});
        offs.push(off);
        return off;
      },
    },
    emit: (name, detail) => {
      if (typeof CustomEvent === "function") el.dispatchEvent(new CustomEvent(name, { detail, bubbles: true }));
    },
  });
}

// Mount `section` into `el` and resolve `{ destroy, update, refit }`. Never throws.
//   unknown component      -> a `.run-unavailable` card (runs.tpl.unavailable)
//   version mismatch       -> a card (runs.tpl.unavailableVersion)
//   bad options, a throw   -> a card (runs.tpl.componentError); the rest of the page is untouched
//   needs "live" + a read-only workspace -> nothing is mounted (`skipped: true`)
export async function mount(section, el, ctx) {
  const id = section.component;
  const def = defs.get(id);
  const noop = { destroy() {}, update() {}, refit() {} };
  const placeholder = (state, key, params) => {
    const draw = (c) => el.replaceChildren(card(c, state, key, params));
    draw(ctx);
    return { ...noop, update: draw };
  };
  if (!def) return placeholder("unavailable", "runs.tpl.unavailable", { id });
  if (section.v !== undefined && section.v !== null && section.v !== def.version) {
    return placeholder("version", "runs.tpl.unavailableVersion", { id, v: section.v });
  }
  if (ctx.readonly && (def.needs || []).includes("live")) return { ...noop, skipped: true };

  const failed = (c, error) => {
    const message = (error && error.message) || String(error);
    el.replaceChildren(card(c, "error", "runs.tpl.componentError", { id, message }));
  };
  const { options, problems } = resolveOptions(def, section.options);
  if (problems.length) {
    failed(ctx, new Error(problems.join("; ")));
    return noop;
  }

  const offs = [];
  let inner = {};
  let broken = false;
  let current = sectionCtx(ctx, section, options, el, offs);
  const guard = (name, ...args) => {
    if (broken || typeof inner[name] !== "function") return;
    try {
      const out = inner[name](...args);
      // An async update that fails is isolated the same way.
      if (out && typeof out.then === "function") out.catch((error) => { broken = true; failed(current, error); });
    } catch (error) {
      broken = true;
      failed(current, error);
    }
  };
  try {
    el.replaceChildren();
    inner = (await def.render(el, current)) || {};
  } catch (error) {
    broken = true;
    failed(current, error);
  }
  return {
    update(next) {
      current = sectionCtx(next, section, options, el, offs);
      guard("update", current);
    },
    refit: () => guard("refit"),
    destroy() {
      for (const off of offs.splice(0)) { try { off(); } catch { /* a bad unsubscribe must not block teardown */ } }
      guard("destroy");
      broken = true;
    },
  };
}
