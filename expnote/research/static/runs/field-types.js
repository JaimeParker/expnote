// JS twin of expnote/run_templates/fields.py (contract section 4): the same type table, the
// same `validate` / `format` pair per type. Types validate and format; they never rewrite a
// stored value (`seed=1` stays the string "1" and is only *shown* as a number).
//
//   validate(value, def)       -> [problem text]            [] = ok
//   format(value, def, lang)   -> plain text (en | zh | mixed), what a projection or test sees
//
// `def` is the template's FieldDef (or a column of a kv/table). Rich rendering (chips, links,
// the CI split into parts) is the components' job; they call these for the text.
import { resolveLabel } from "/research/runs/template-api.js";

export const fieldTypes = new Map();

const TYPE_ID = /^[a-z][a-z0-9-]*$/;

export function registerFieldType(type) {
  if (!type || !TYPE_ID.test(String(type.id))) throw new Error(`field type id "${type && type.id}" must match ${TYPE_ID}`);
  if (typeof type.validate !== "function" || typeof type.format !== "function") throw new Error(`field type "${type.id}" needs validate and format`);
  if (fieldTypes.has(type.id)) throw new Error(`field type "${type.id}" is already registered`);
  fieldTypes.set(type.id, Object.freeze({ ...type }));
}

// An unknown id is the `json` type (the contract's escape hatch), never an error here.
export const getFieldType = (id) => fieldTypes.get(id) || fieldTypes.get("json");
export const listFieldTypes = () => [...fieldTypes.values()];

// ---- helpers -------------------------------------------------------------------------
//
// The text a type gives is the contract: `expnote/run_templates/fields.py` produces the same
// bytes for the same value (tests/fixtures/run_field_format_cases.json is asserted by both).
// The components (`components/shared.js`) take every number, CI and boolean from here.

const isPlain = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
const has = (obj, name) => Object.prototype.hasOwnProperty.call(obj, name);
const NUMBER_TEXT = /^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$/;
const key = (def) => (def && def.key) || "value";

// A number, or a numeric string (accepted, shown as a number, never rewritten); else null.
// Twin of Python `_number`: a bool is not a number, "0x10" is not either.
export function numberOf(v) {
  if (typeof v === "number") return Number.isFinite(v) ? v : null;
  if (typeof v === "string") {
    const text = v.trim();
    if (NUMBER_TEXT.test(text)) {
      const n = Number(text);
      return Number.isFinite(n) ? n : null;
    }
  }
  return null;
}

// Python's repr of a float that is not a whole number: the shortest digits that round-trip,
// fixed notation for decimal exponents -4..15, otherwise `1e-05` / `1.5e+16`.
function pyRepr(n) {
  const [mantissa, exponent] = n.toExponential().split("e");
  const e = Number(exponent);
  const digits = mantissa.replace("-", "").replace(".", "");
  const sign = n < 0 ? "-" : "";
  if (e < -4 || e >= 16) {
    const head = digits.length > 1 ? `${digits[0]}.${digits.slice(1)}` : digits;
    return `${sign}${head}e${e < 0 ? "-" : "+"}${String(Math.abs(e)).padStart(2, "0")}`;
  }
  if (e < 0) return `${sign}0.${"0".repeat(-e - 1)}${digits}`;
  const frac = digits.slice(e + 1);
  return `${sign}${digits.padEnd(e + 1, "0").slice(0, e + 1)}${frac ? `.${frac}` : ""}`;
}

// Twin of Python `format_number`: 3 -> "3", 3.0 -> "3", 0.1 -> "0.1", no trailing ".0".
export function formatNumber(n) {
  if (Number.isInteger(n)) return Math.abs(n) < 1e21 ? String(n === 0 ? 0 : n) : pyRepr(n);
  return pyRepr(n);
}

// Twin of `json.dumps(v, ensure_ascii=False, sort_keys=True)`: ", " and ": " separators.
export function jsonText(v) {
  if (v === null || v === undefined) return "null";
  if (typeof v === "boolean") return v ? "true" : "false";
  if (typeof v === "number") return Number.isFinite(v) ? formatNumber(v) : Number.isNaN(v) ? "NaN" : v > 0 ? "Infinity" : "-Infinity";
  if (typeof v === "string") return JSON.stringify(v);
  if (Array.isArray(v)) return `[${v.map(jsonText).join(", ")}]`;
  return `{${Object.keys(v).sort().map((k) => `${JSON.stringify(k)}: ${jsonText(v[k])}`).join(", ")}}`;
}

// Twin of Python `_plain`: how a value reads when its type cannot format it.
export function plain(v) {
  if (typeof v === "boolean") return v ? "true" : "false";
  if (typeof v === "string") return v;
  return jsonText(v);
}

// One decimal, ties to even like Python's `f"{x:.1f}"` (toFixed rounds an exact tie up, so
// 100/16 = 6.25 would read 6.3 here and 6.2 there).
export function fixed1(x) {
  const digits = x.toFixed(30); // the exact binary value, written out
  const dot = digits.indexOf(".");
  const rest = digits.slice(dot + 2);
  if (/^50*$/.test(rest)) {
    const down = Math.trunc(x * 10) / 10;
    const lastDigit = Math.abs(Math.round(down * 10)) % 10;
    return (lastDigit % 2 === 0 ? down : down + Math.sign(x || 1) * 0.1).toFixed(1);
  }
  return x.toFixed(1);
}

// `100 * x` as a percentage with one decimal (CI bounds and the rate itself).
export const pct = (x) => fixed1(100 * x);

const Z = { 0.9: 1.644854, 0.95: 1.959964, 0.99: 2.575829 };
const LEVELS = new Set([0.9, 0.95, 0.99]);

// Wilson score interval (4.1): closed form, so this and the Python twin agree to the byte.
export function wilson(k, n, level = 0.95) {
  const z = Z[level];
  if (!z || !(n > 0) || k < 0 || k > n) return null;
  const p = k / n;
  const d = 1 + (z * z) / n;
  const centre = (p + (z * z) / (2 * n)) / d;
  const half = (z * Math.sqrt((p * (1 - p)) / n + (z * z) / (4 * n * n))) / d;
  return { p, lo: Math.max(0, centre - half), hi: Math.min(1, centre + half), level };
}

// What a `ratio` value shows, following Python `_ratio_format`, or null when the value is not
// a valid {k, n} (then it reads as plain text of the whole value):
//   { k, n, head: "k/n", ci: { p, lo, hi, level } | null, noCi: boolean }
// `noCi` is set when a method or level this build does not compute was asked for (the value
// then shows as plain `k/n`; renderers may say so).
export function ratioInfo(value) {
  if (!isPlain(value)) return null;
  const { k, n } = value;
  if (!Number.isInteger(k) || !Number.isInteger(n) || k < 0 || k > n) return null;
  const head = `${k}/${n}`;
  if (n === 0) return { k, n, head, ci: null, noCi: false };
  const method = has(value, "ci_method") ? value.ci_method : "wilson";
  const level = has(value, "ci_level") ? value.ci_level : 0.95;
  if (method !== "wilson" || typeof level !== "number" || !LEVELS.has(level)) return { k, n, head, ci: null, noCi: true };
  return { k, n, head, ci: wilson(k, n, level), noCi: false };
}

// "14/20 = 70.0% (Wilson 95% CI 48.1–85.5%)"; "0/0" for n = 0; plain "k/n" when the method
// is not one the renderer computes (stored, never shown with a made-up interval).
export function ratioText(value) {
  const info = ratioInfo(value);
  if (!info) return plain(value);
  if (!info.ci) return info.head;
  const { p, lo, hi, level } = info.ci;
  return `${info.head} = ${pct(p)}% (Wilson ${Math.round(level * 100)}% CI ${pct(lo)}–${pct(hi)}%)`;
}

const enumIds = (def) => (def.values || []).map((v) => (isPlain(v) ? String(v.id) : String(v)));

// A label as the formatter shows it (Python `resolve_label`; `@catalog.key` labels are
// looked up here, where a catalog exists).
const labelText = (column, name, lang) => resolveLabel(has(column, "label") ? column.label : name, lang);

function enumText(value, def, lang) {
  for (const entry of (def && def.values) || []) if (isPlain(entry) && entry.id === value) return resolveLabel(has(entry, "label") ? entry.label : value, lang);
  return String(value);
}

const cellText = (value, def, lang) => getFieldType((def && def.type) || "json").format(value, def || {}, lang);

// `key: text` pairs: the declared columns that are set, then the extra keys, sorted.
function pairs(value, def, lang) {
  const columns = Array.isArray(def.columns) ? def.columns : [];
  const known = new Set(columns.filter((c) => has(c, "key")).map((c) => c.key));
  const out = [];
  for (const column of columns) {
    const name = column.key;
    if (has(value, name) && value[name] !== null) out.push(`${labelText(column, name, lang)}: ${cellText(value[name], has(column, "type") ? column : { ...column, type: "json" }, lang)}`);
  }
  for (const name of Object.keys(value).filter((k) => !known.has(k)).sort()) out.push(`${name}: ${plain(value[name])}`);
  return out;
}

const withUnit = (text, def) => (def && def.unit && text ? `${text} ${def.unit}` : text);

const runId = (v) => {
  if (typeof v !== "string") return null;
  let text = v.trim();
  if (text.startsWith("[[") && text.endsWith("]]")) text = text.slice(2, -2).trim();
  return text || null;
};

const validRig = (v) => isPlain(v) && typeof v.id === "string" && v.id !== "" && Number.isInteger(v.rev) && v.rev >= 1;

const BOOL_TEXT = { en: ["yes", "no"], zh: ["是", "否"] };

// ---- the table of 4 -------------------------------------------------------------------

const text = (id) => ({
  id,
  validate: (v, def) => (typeof v === "string" ? [] : [`${key(def)}: expected text`]),
  format: (v) => plain(v),
});

const numberFormat = (v, def) => {
  const n = numberOf(v);
  return n === null ? plain(v) : withUnit(formatNumber(n), def);
};

const BUILTIN = [
  { id: "scalar", validate: () => [], format: (v) => plain(v) },
  text("text"),
  text("longtext"),
  {
    id: "int",
    validate: (v, def) => {
      const n = numberOf(v);
      return n !== null && Number.isInteger(n) ? [] : [`${key(def)}: expected an integer`];
    },
    format: numberFormat,
  },
  {
    id: "float",
    validate: (v, def) => (numberOf(v) !== null ? [] : [`${key(def)}: expected a number`]),
    format: numberFormat,
  },
  {
    id: "bool",
    validate: (v, def) => (typeof v === "boolean" ? [] : [`${key(def)}: expected true or false`]),
    format: (v, def, lang) => (typeof v === "boolean" ? (BOOL_TEXT[lang] || BOOL_TEXT.en)[v ? 0 : 1] : plain(v)),
  },
  {
    id: "enum",
    validate: (v, def) => (enumIds(def || {}).includes(v) ? [] : [`${key(def)}: unknown value ${JSON.stringify(v)}`]),
    format: (v, def, lang) => (typeof v === "string" ? enumText(v, def, lang) : plain(v)),
  },
  {
    id: "date",
    validate: (v, def) => (typeof v === "string" && /^\d{4}-\d{2}-\d{2}(?:[T ].*)?$/.test(v) && !Number.isNaN(Date.parse(v)) ? [] : [`${key(def)}: expected YYYY-MM-DD or ISO-8601`]),
    format: (v) => plain(v),
  },
  {
    id: "url",
    validate: (v, def) => (typeof v === "string" && /^https?:\/\/\S+$/i.test(v) ? [] : [`${key(def)}: expected an http(s) URL`]),
    format: (v) => plain(v),
  },
  text("path"),
  {
    id: "qty",
    validate: (v, def) => (isPlain(v) && typeof v.value === "number" && Number.isFinite(v.value) && typeof v.unit === "string" ? [] : [`${key(def)}: expected {"value": number, "unit": text}`]),
    format: (v) => {
      const n = isPlain(v) ? numberOf(v.value) : null;
      if (n === null) return plain(v);
      return typeof v.unit === "string" && v.unit ? `${formatNumber(n)} ${v.unit}` : formatNumber(n);
    },
  },
  {
    id: "ratio",
    validate: (v, def) => {
      if (!isPlain(v) || !Number.isInteger(v.k) || !Number.isInteger(v.n)) return [`${key(def)}: expected {"k": int, "n": int}`];
      const problems = [];
      if (v.k < 0 || v.n < 0 || v.k > v.n) problems.push(`${key(def)}: k must be between 0 and n`);
      if (v.ci_level !== undefined && v.ci_level !== null && !LEVELS.has(Number(v.ci_level))) problems.push(`${key(def)}: ci_level must be 0.90, 0.95 or 0.99`);
      return problems;
    },
    format: (v) => ratioText(v),
  },
  {
    id: "list",
    validate: (v, def) => {
      if (!Array.isArray(v)) return [`${key(def)}: expected a list`];
      const item = getFieldType((def && def.item) || "json");
      return v.flatMap((entry) => item.validate(entry, { ...(def || {}), type: item.id }));
    },
    format: (v, def, lang) => (Array.isArray(v) ? v.map((entry) => cellText(entry, { type: (def && def.item) || "json" }, lang)).join(", ") : plain(v)),
  },
  {
    id: "kv",
    validate: (v, def) => {
      if (!isPlain(v)) return [`${key(def)}: expected an object`];
      return (def.columns || []).flatMap((c) => (v[c.key] === undefined || v[c.key] === null ? [] : getFieldType(c.type).validate(v[c.key], c).map((p) => `${key(def)}.${p}`)));
    },
    format: (v, def, lang) => (isPlain(v) ? pairs(v, def || {}, lang).join("; ") : plain(v)),
  },
  {
    id: "table",
    validate: (v, def) => {
      if (!Array.isArray(v) || !v.every(isPlain)) return [`${key(def)}: expected a list of rows`];
      return v.flatMap((row, i) => (def.columns || []).flatMap((c) => (row[c.key] === undefined || row[c.key] === null ? [] : getFieldType(c.type).validate(row[c.key], c).map((p) => `${key(def)}[${i}].${p}`))));
    },
    format: (v, def, lang) => (Array.isArray(v) ? v.map((row) => (isPlain(row) ? pairs(row, def || {}, lang).join(", ") : plain(row))).join("\n") : plain(v)),
  },
  {
    id: "ref-rig",
    validate: (v, def) => (isPlain(v) && typeof v.id === "string" && v.id !== "" && Number.isInteger(v.rev) && v.rev >= 1 ? [] : [`${key(def)}: expected {"id": text, "rev": int >= 1}`]),
    format: (v) => (validRig(v) ? `${v.id}@${v.rev}` : plain(v)),
  },
  {
    id: "ref-run",
    validate: (v, def) => (typeof v === "string" && v.trim() !== "" ? [] : [`${key(def)}: expected a run id`]),
    format: (v) => runId(v) || plain(v),
  },
  { id: "json", validate: () => [], format: (v) => jsonText(v) },
];

for (const type of BUILTIN) registerFieldType(type);
