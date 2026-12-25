# Extending run templates

This page is for people who add a domain, a field type or a page component. The
mechanism the built-in `ml-rl` and `robotics*` templates use is the same one you
use: there is no private API. Read {doc}`run-templates` first for what a template
does for a user.

| You want to… | Do this | Code? |
| --- | --- | --- |
| a new domain that uses the existing components | write `run-templates/<id>.json` with `extends` | no |
| relabel or hide base fields, change list columns or statuses | edit `labels`, `hide`, `list`, `statuses` | no |
| a new field type (in the repository) | `register_field_type(...)` in Python and a twin in `field-types.js` | yes |
| a new built-in component (in the repository) | `components/<id>.js` and one line in `components/index.js` | yes |
| your own component outside the repository | a user JS module (Phase 3, opt-in, below) | yes, trusted |
| a new record kind shared by runs (like rigs) | a table, a CLI group and routes behind the two registration hooks | yes |

The normative description (every key, merge rule and the HTTP shapes) is
`docs/design/run-templates.md`; this page is the how-to.

## 1. Write a template (JSON, no code)

A template is a data file. It is never executed, so a workspace that carries
`run-templates/` is safe to pack and share.

Where it goes, highest priority first:

| Layer | Directory |
| --- | --- |
| project (this workspace only) | `<workspace dir>/run-templates/<id>.json` |
| user (every workspace of this user) | `<config home>/run-templates/<id>.json` (`~/.config/expnote/run-templates/`) |
| built-in | shipped with expnote |

The file name is the template id (`^[a-z][a-z0-9_-]{0,47}$`). Files are read at
call time, so an edit shows up on the next page load or command. A broken file
never breaks a page: it is skipped, listed under `errors` by `GET /api/run-templates`
and by `run-template validate`, and resolution falls to the next layer. A user or
project file may reuse a built-in id; it then **shadows** it (`run-template list`
shows which one wins).

This one extends `ml-rl` for a simulation sweep. It adds two fields, calls the
Relation section *Baseline*, adds a `queued` status and a success-rate column, and
lists the sections it shows:

```json
{
  "kind": "expnote-run-template",
  "schema_version": 1,
  "id": "sim-sweep",
  "version": 1,
  "label": ["Simulation sweep", "仿真扫描"],
  "extends": "ml-rl",
  "validation": "warn",
  "labels": {"relation": ["Baseline", "基线"]},
  "statuses": [
    {"id": "queued", "label": ["queued", "排队中"], "tone": "neutral"},
    {"id": "running", "tone": "info"},
    {"id": "finished", "tone": "ok"},
    {"id": "failed", "tone": "bad"}
  ],
  "fields": [
    {"key": "sweep.grid", "type": "table", "label": ["Grid", "网格"], "columns": [
      {"key": "name", "type": "text", "label": ["Parameter", "参数"]},
      {"key": "values", "type": "text", "label": ["Values", "取值"]}]},
    {"key": "sweep.success", "type": "ratio", "label": ["Success", "成功率"], "required": true}
  ],
  "list": {"columns": [
    {"id": "run", "source": "id", "label": "@runs.table.run", "col": "id", "render": "run-link"},
    {"id": "status", "source": "status", "label": "@runs.table.status", "col": "fit", "render": "status"},
    {"id": "success", "source": "metadata:sweep.success", "label": ["Success", "成功率"], "col": "num", "render": "ratio"},
    {"id": "result", "source": "result", "label": "@runs.table.result", "col": "text", "render": "math-text"}
  ]},
  "sections": [
    {"use": "purpose"}, {"use": "relation"}, {"use": "result"},
    {"id": "sweep", "component": "kv", "title": ["Sweep", "扫描"], "options": {"fields": ["sweep.grid", "sweep.success"]}},
    {"use": "metadata"}, {"use": "analysis"}, {"use": "docs"}
  ]
}
```

```bash
mkdir -p ~/.config/expnote/run-templates
cp sim-sweep.json ~/.config/expnote/run-templates/
expnote run-template validate ~/.config/expnote/run-templates/sim-sweep.json   # exit 1 on errors
expnote topic add "Learning-rate sweep" --template sim-sweep
```

### The rules that matter

- **Labels.** A label is a literal string, `"@runs.run.purpose"` (a catalog key),
  `["English", "中文"]` (the usual form for template-specific words), or
  `{"en": …, "zh": …, "mixed": …}`. Use inline arrays for words that belong to
  your template, and `@keys` only for words the Web UI already translates.
- **Field keys** are flat and dotted, `^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*$`, and
  may not be a base field name (`purpose`, `relation`, `result`, `analysis`,
  `status`, `id`). Give your fields a prefix. Structured values are JSON under the
  one key. Types validate and format; they never rewrite what is stored.
- **`namespace`.** When you set it, every field key of the template, inherited ones
  included, must start with `<namespace>.`. `ml-rl` has no namespace because its
  keys (`seed`, `algo`, …) predate the rule, so a child of `ml-rl` leaves
  `namespace` out and prefixes its own keys by convention, as above.
- **`extends`.** `fields` merge by key (a child overrides properties, new keys are
  appended). `labels` merge by base field, `hide` is a union, `statuses`,
  `list.columns`, `benchmark` and `projection` are replaced when you give them.
  **`sections` are replaced as a whole**: list every section you want, and use
  `{"use": "<parent section id>"}` to take one from the parent (other keys of the
  entry are merged over it; `options` one level deep). A parent section you do not
  mention is dropped. The depth limit is 8; a cycle fails that template only.
  `abstract: true` makes a template usable only through `extends`.
- **`validation`.** `"warn"` (default) prints type, `required` and `requires`
  problems to stderr as `Warning: …` on `run add` and `run update`; they never
  change stdout, `--json` or the exit code. `"off"` silences them.
- **`when`.** A section can be conditional: `{"present": "wandb_url"}`,
  `{"absent": …}`, `{"equals": [key, value]}`, `{"any": […]}`, `{"all": […]}`.
- **Unknown top-level keys are rejected**, except `x-*`, which is reserved for you
  and ignored by expnote.

`run-template show <id> --json` prints the fully resolved result, which is what
the Web UI receives; start there when a section does not appear.

## 2. Add a field type

A field type is a pair of functions, `validate` and `format`, registered under an
id. It exists twice, once in Python and once in JavaScript, and both must give the
same text for the same value.

Python, in `expnote/run_templates/fields.py` (or your own module that imports
`register_field_type`):

```python
from expnote.run_templates.fields import FieldType, register_field_type


def _percent_validate(value, fd):
    ok = isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= 100
    return [] if ok else [f"{fd.key}: expected a number from 0 to 100"]


def _percent_format(value, fd, lang):
    return f"{value:g}%"


register_field_type(FieldType("percent", _percent_validate, _percent_format))
```

JavaScript, in `static/runs/field-types.js`:

```js
registerFieldType({
  id: "percent",
  validate: (value, def) =>
    typeof value === "number" && value >= 0 && value <= 100 ? [] : [`${def.key}: expected a number from 0 to 100`],
  format: (value) => `${Number(value)}%`,
});
```

Rules: ids match `^[a-z][a-z0-9-]*$`; a duplicate id raises; an unknown id in a
template is treated as `json` (shown as code) and reported as a template problem.
`validate` returns human-readable problems (`[]` is fine). `format` returns plain
text for `en`, `zh` or `mixed`. Add the same fixture row to the Python and the JavaScript
tests so the twins cannot drift. Using it is then `"type": "percent"` in any `FieldDef`
or table/kv column.

A third-party entry point (`expnote.run_field_types`) is planned for Phase 2; until
then a field type is added in the repository.

## 3. Write a component

### The layers

If you know C++, the toolbox is built the same way:

| Layer | Analogy | Where |
| --- | --- | --- |
| 1. Static helpers | free functions and a utility namespace | `ui.js` (`h`, `prose`), `table.js` (`enhanceTables`), `image-viewer.js`, `diagram-canvas.js`, `math.js`, `runs/charts.js` (`renderPlot`), `runs/layout.js` (`statusBadge`) |
| 2. Base | the abstract base class and the factory | `component.js` (`RunComponent`, `defineComponent`), `registry.js`, `template-page.js` |
| 3. Concrete | derived classes | `components/*.js` (`kv`, `table`, `media`, `files`, `rig-card`, `text`, `markdown`, `metadata`, `metrics`, `docs`) |
| 4. Declarative | a configured instance, no new class | a section in a template whose `options` configure a built-in |
| 5. User JS | a plug-in loaded at run time | Phase 3, below |

Prefer the lowest layer that works: most needs are a section with `options`
(layer 4). Reach for a new component only when no built-in draws what you need.

### The contract

A component module's default export is a plain definition object:

```js
// expnote/research/static/runs/components/progress.js
export default {
  id: "progress",           // built-in: ^[a-z][a-z0-9-]*$; a third party's id contains a dot
  version: 1,               // integer; a section may pin it with "v"
  accepts: {                // options this component takes (a JSON-schema subset)
    field: { type: "string", required: true },
  },
  needs: [],                // "live" = only in the current, writable workspace
  render(el, ctx) {
    // el is an empty <div class="section-body"> that this component owns
    const { h } = ctx.helpers;
    const draw = (c) => {
      const value = c.value(c.options.field);
      el.replaceChildren(h("p", null, value === undefined ? c.t("runs.cmp.empty") : c.format(c.options.field, value)));
    };
    draw(ctx);
    return { update: draw, refit() {}, destroy() {} };   // all optional, may be a Promise
  },
};
```

Or, for a stateful component, extend the base class; `defineComponent` turns it
into the same object:

```js
import { RunComponent } from "/research/runs/component.js";

export default class Progress extends RunComponent {
  static id = "progress";
  static version = 1;
  static accepts = { field: { type: "string", required: true } };
  render(el) { this.el = el; this.draw(); }
  update(ctx) { super.update(ctx); this.draw(); }
  draw() { /* read this.ctx, write this.el */ }
}
```

`ctx` is frozen and is replaced by `update(ctx)` after a save or a language change:

| Member | Meaning |
| --- | --- |
| `ctx.run` | the run detail object (`GET /api/runs/{id}`) |
| `ctx.template`, `ctx.section`, `ctx.options` | the resolved template, this section, its options with defaults applied |
| `ctx.value(key)`, `ctx.fieldDef(key)` | a base field or flat metadata value; the template's definition of it |
| `ctx.t(key, params)`, `ctx.label(label)`, `ctx.lang` | i18n |
| `ctx.format(key or def, value)` | field-type formatting, the twin of the Python one |
| `ctx.ws`, `ctx.readonly` | linked-workspace key or `null`; read-only flag |
| `ctx.api` | `{get(path, opts), url(path)}`; adds `?ws=` and the abort signal |
| `ctx.signal` | an `AbortSignal` that ends when the page goes away |
| `ctx.helpers` | the layer-1 toolbox: `esc, h, prose, copyText, copyMessage, enhanceTables, fitTable, refitTable, openImage, createDiagramCanvas, openDiagramDialog, typesetMath, renderPlot, statusBadge` |
| `ctx.theme` | `{palette(), onChange(cb)}` |
| `ctx.emit(name, detail)` | bubbles a `CustomEvent` from `el` (`expnote:refit`, `expnote:changed`) |

Rules, enforced by the static-rules test for everything under `static/runs/`:

- No inline `style` or `onclick`, no `eval` or `new Function`, no external URLs.
  Measured sizes go through the CSSOM helper, colours through CSS variables or
  `ctx.theme`.
- Text goes through text nodes or `esc`. Markup that has to follow the language
  uses `data-i18n` or a `bind`; math goes through `typesetMath`.
- Components never write data in Phase 1. They read through `ctx` only.
- Strings you show come from the catalogs, not from literals: add keys under
  `runs.cmp.*` in all three `i18n-runs-*.js` files and keep the placeholders
  identical in English and Chinese.

### Register it

Add the file and one line to `components/index.js`, the only place that lists
built-ins:

```js
import progress from "/research/runs/components/progress.js";
// …
export const BUILTIN_COMPONENTS = [text, markdown, metadata, metrics, kv, table, media, files, rigCard, docs, progress];
```

Component styles go in `components/components.css` inside `@layer runs`, scoped
under `.runs-view`. Then a template uses it by id:

```json
{"id": "coverage", "component": "progress", "title": ["Coverage", "覆盖率"], "options": {"field": "sweep.coverage"}}
```

`registry.mount` never throws: an unknown id shows an "unavailable" card, a `v`
that does not match shows a version card, an exception inside `render` shows an
error card for that section only, and a `live` component is not mounted in a
read-only workspace. Test a component with a Node test and the DOM shim, calling
it through `ctx` as above (see `tests/research/js/components_*.mjs`).

## 4. A new record kind

Rigs are the model to copy: a template-independent record with its own table, a
CLI group (`expnote rig …`) with `--json` and audit events, and read-only routes.
Add the table to `db.py` with `CREATE TABLE IF NOT EXISTS`, put the CLI in
`register(app, groups)` of your module and the routes in `build_router(ctx)`, and
the two registration hooks (`ext_cli.register_extensions`,
`ext_web.mount_extensions`) call them. Every mutating command writes its event to
`events.jsonl`; add every new GET to `_seeds` in `docs/scripts/export_demo_app.py`
so the static demo has it.

## 5. User JS components (Phase 3, not enabled yet)

This is the contract, so that templates you write today keep working; no part of
it is switched on in the current release.

- **Where.** `<config home>/run-components/<file>.js` only. A component is never
  read from a workspace directory, a template or a packed workspace.
- **Opt-in.** `<config home>/run-components.json`:

  ```json
  {"kind": "expnote-run-components", "schema_version": 1, "enabled": false,
   "components": [{"id": "acme.heatmap", "file": "heatmap.js", "sha256": "<hex>"}]}
  ```

  `enabled` is `false` until you turn it on, like the custom CSS switch. The
  server serves `/research/run-components/<file>` only when `enabled` is true, the
  file is listed, and its digest still matches (re-hashed on every request);
  otherwise `404`. The page security policy does not change.
- **CLI and safety.** `run-components list|enable|disable|trust FILE|reset`, each
  with an audit event in the config home; `?safe_components=1` loads the page
  without any user component.
- **The module.** Its default export is the same definition as above, registered
  with `origin: "user"` and an id that contains a dot (`acme.heatmap`). A template
  refers to it like any component: `"component": "acme.heatmap"`. While the opt-in
  is off the section shows the "unavailable" card.
- **Trust.** A user component runs with the full privileges of the page. It is the
  same trust level as `custom.css` and a document chart's `python` script, so only
  enable files you wrote or read.

## See also

- What a template does for the person using it: {doc}`run-templates`.
- The full contract, including every key and HTTP shape: `docs/design/run-templates.md`.
- The command surface for agents: {doc}`agent-protocol` (methodology) and
  `expnote guide`.
