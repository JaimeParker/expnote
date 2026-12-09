(en-reference-index)=

# Reference

These pages describe expnote as it is implemented, not as a tutorial presents it.
Read them when you need an exact option name, exit code, error code, JSON field,
environment variable or path.

```{toctree}
:hidden:

cli
json-envelope
errors-and-exit-codes
storage-layout
env-vars
glossary
```

{doc}`Command reference <cli>`
: Every command grouped by the six capability layers, plus the commands that are
  retired once a project is adopted.

{doc}`JSON envelope <json-envelope>`
: The envelope printed by `--json`, the dry-run contract, and the YAML and JSON
  schemas accepted by `respond`, `--choice` and `--source`.

{doc}`Errors and exit codes <errors-and-exit-codes>`
: The eight exit codes, their HTTP mapping, and the error and warning codes by
  category.

{doc}`Storage layout <storage-layout>`
: The config home, data home, per-project SQLite stores, the export bundle and
  the files `_expnote/` holds.

{doc}`Environment variables <env-vars>`
: Variables that relocate homes, name the acting agent or switch off the browser,
  plus the test-only variables.

{doc}`Glossary <glossary>`
: The identifiers and terms used across the CLI, the store and the pages.

The tasks themselves are in {doc}`Quickstart <../start/quickstart>`,
{doc}`Concepts <../concepts/index>`, {doc}`Tutorials <../tutorials/index>` and
{doc}`Guides <../guides/index>`.
