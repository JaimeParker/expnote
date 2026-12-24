(en-reference-storage)=

# Storage layout

expnote keeps two roots outside the research folder: a **config home** that holds
which workspaces and projects exist, and a **data home** that holds every SQLite
store, index, backup and audit file. Both can be relocated with environment
variables; see {doc}`env-vars`.

## The two homes

```text
~/.config/expnote/
  config.toml                workspace registry: active_workspace, workspace.<name>.dir
  projects.toml              project registry: active_project, projects.<id>.*
  run-templates/<id>.json    your run templates (every workspace; project files win)
  run-media.json             folders outside a workspace that the Web UI may serve media from
  events.jsonl               audit events for user-level settings (`run-media.root.add` …)

~/.local/share/expnote/
  workspaces/<name>/         one run-registry workspace
  research/index/<index_id>/ rebuildable note index (trigram full text)
  research/<vault_key>/      write lock for the vault
  research/spill/            scratch space for large bundles
  research/projects/<id>/    one project's state: documents, methodology, decisions, profile and assets
  demos/trpo-to-ppo/         the built-in sample: marker and methodology-bundle copy
```

`$XDG_CONFIG_HOME` and `$XDG_DATA_HOME` relocate the two roots; `expnote` is
appended. `$EXPNOTE_CONFIG_HOME` and `$EXPNOTE_DATA_HOME` win over them.

### `projects.toml`

One table per project, keyed by the project id. Each entry records:

| Key | Meaning |
|---|---|
| `vault_root` | the registered root: a plain local folder of Markdown files and figures for `vault`/`split` projects, or the state directory itself for a `managed` project (see {doc}`/start/faq`); `vault_root_alternates` hold former paths, e.g. after a mount change |
| `project_dir` | the project folder inside that root; for a `managed` project it is the same state directory |
| `images_dir` | the figure directory |
| `profile_note` | the profile note: every convention of the project |
| `workspaces` | the run-registry workspaces linked to this project |
| `layout` | `vault`, `split` or `managed` |
| `carrier` | `file` (authored Overview documents on disk) or `sqlite` (`managed` projects: documents in `annotations.sqlite`) |
| `results_in_vault`, `evidence_in_vault` | per-kind placement in a `split` project |
| `discussions_dir` | an external discussions root, or empty for the default |
| `quiet_window_seconds` | the writeback settle window |

The bundle's export directory is **not** here: `methodology export-dir` stores it
in the store's own metadata, so the registry never names a path the store disagrees
with.

## A run-registry workspace

```text
~/.local/share/expnote/workspaces/<name>/
  expnote.sqlite             topics, runs, relations, artifacts, rigs, docs, collections, benchmarks
  events.jsonl               append-only audit log
  config.toml                workspace settings (obsidian_root, projection, folders)
  cache/
  doc-assets/<doc_id>/charts.*  Web-only chart series behind {{ chart:<id> }}
  run-templates/<id>.json    run templates for this workspace only (highest priority)
```

Writes to the collection layer append these audit events to the workspace's
`events.jsonl`: `collection.add`, `collection.update`, `collection.delete`
(payload key `collection_id`), and, once per migration, `schema.migrate` (`from`,
`to`, `backup`). Lines written before the MOC → Collection rename keep the old
names `moc.add` / `moc.update` / `moc.delete` and `moc_id`; the log is never
rewritten. See {doc}`../guides/collection-rename`.

`expnote init` creates this directory; `expnote workspace use <name>` makes it the
default; `expnote workspace pack` and `unpack` move it to another device and
rewrite the local paths in `config.toml`.

## A project's state directory

```text
~/.local/share/expnote/research/projects/<id>/
  annotations.sqlite             the methodology and document store
  annotations.sqlite.v<N>.bak    one backup per automatic schema step, never overwritten
  .annotations.sqlite.txbak      the store image a two-store commit can roll back to
  .two_store_pending.json        the two-store commit marker, removed on a clean commit
  .two_store.lock                the lock held while both stores commit
  decisions.sqlite               workflow and plan-loop decisions
  events.jsonl                   append-only audit log
  journal/                       pre-image journal for writeback
  revisions/<sha256>.md          a document resource, content addressed
  revisions/assets/<sha256>      page attachments and registered figures, content addressed
  backups/adopt-<UTC>/           the backup `methodology adopt` takes before it commits
  profile.md                     (managed projects) the profile note
  images/                        (managed projects) figures
  evidence/                      (managed projects) registered evidence files
  ops/decisions.jsonl            (managed projects) the decision backup expnote writes
  ops/annotations/               (managed projects) the discussion backup
```

The project id is the only key; the directory name replaces `/` with `_`.
`annotations.sqlite` is the source of truth for Rulings, Decisions, Questions,
Findings, Risks, sources, links, agreements, glossary terms, plan links, batches,
documents, document texts and the user's words. `decisions.sqlite` holds the
plan-loop and strict-workflow decisions. A document kept in SQLite has the path
`@docs/<document id>.md` in JSON output, such as `@docs/EV-PLAN-001-1.md`; pages and
human output show the id alone. In a standalone `managed` project the
state directory holds only the profile, figures, evidence files, backups and the two
SQLite stores plus their WAL/lock files; there is no vault folder.

A document's text is a row, not a file. `revisions/<sha256>.md` is a hash-named
copy that `doc write-revisions` writes for older code paths; it is derived, and
`doc export` is the command that writes a document where a human asked for it.

The figures of a SQLite-carried project live in the state directory's `images/`.
`ev publish` and `res publish` copy an image that only the vault holds into it and
never write to the vault. The page itself keeps its files as attachments: the table
`doc_attachments` holds the name, SHA-256, role and the page versions that use the
file, and the bytes are `revisions/assets/<sha256>`, stored once however many pages
use them (`expnote attach verify` checks them). A registered evidence page also keeps
the figures of its registration there. Pages therefore stay complete when image files
move or disappear. See {ref}`en-attachments` for the commands and the lookup order.

## The export bundle

`methodology export-dir --set DIR` points the bundle at a directory outside the
research folder, the project and expnote's own folders. `methodology export` writes it,
replacing the previous contents:

```text
DIR/
  MANIFEST.json                              schema version, export time, counts, sha256 per file
  METHODOLOGY.md                             the readable record: Rulings, Decisions, Questions,
                                             Risks, agreements, glossary, plans
  records.jsonl                              every methodology row, one object per line,
                                             sorted by (table, primary key)
  topics/<topic>/<NN>_<slug>.md              the current version of each document
  topics/<topic>/versions/<NN>_<slug>.v<k>.md every version
  topics/<topic>/annotations.jsonl           the topic's annotations, replies and batches
  archive/archive.jsonl                      the old tables in the pre-adoption shape
```

`.expnote-export.lock` sits beside the bundle and is not part of it; a `.git`
directory is ignored by the inventory, so the bundle can be a Git checkout root.
expnote never runs git — the user commits and pushes.

A bundle is written after a round closes, or by `methodology export --apply`.
`methodology restore-export` verifies the manifest and every checksum first and
requires an empty target store.

## Vault, split and managed layouts

A project has one of three layouts, set at `expnote project init`.

**`managed`** (standalone). `expnote project init NAME` with no `--project-dir`
creates no folder outside expnote's own data home. The project lives entirely
under `research/projects/<id>/` (`layout: managed`, `carrier: sqlite`):
`profile.md` and `images/` are ordinary files, `evidence/` and the `ops/`
exports sit beside them, and the Overview and discussion documents are rows in
`annotations.sqlite`.

**`vault`** (the default for a project pointing at a folder). Every authored
file lives in the project folder inside the research folder. The arrangement
below (`Research/`, `Attachments/`)
is one illustrative example; expnote follows the project profile ({doc}`/start/faq`):

```text
<research folder>/               the registered local Markdown root (vault_root)
  Attachments/<project>/         figures (illustrative arrangement)
  Research/<project>/            (illustrative arrangement)
    profile.md                      the profile note (required)
    plans/                          plans
    ops/                            exec plans, evidence appendices, logs, deviation register
    ops/decisions.jsonl             the decision backup expnote writes
    ops/annotations/                the discussion backup (default root)
    evidence/                       evidence pages
    results/                        one final result per plan
    discussions/<topic>/            discussion topic folders (the default root)
```

**`split`**. The authored material stays in the research folder and the heavy artifacts move
to a directory outside it. `project_dir` remains in the research folder, `material_dir`
becomes the external root, and `results_in_vault` / `evidence_in_vault` decide
each kind separately:

| Kind | `vault` layout | `split` layout |
|---|---|---|
| plans | `<project>/plans/` | `<project>/plans/` |
| evidence | `<project>/evidence/` | `material/evidence/`, or the research folder when `evidence_in_vault` |
| appendices | `<project>/evidence/_appendices/` | `material/evidence/_appendices/` |
| results | `<project>/results/` | `material/results/`, or the research folder when `results_in_vault` |
| discussions | `<project>/discussions/` | `material/discussions/`, or an external root |

A note's key is its path relative to `material_dir`; a note in the research folder that a
split project does not own is cited as `@vault/<path>` (the historical `vault`
prefix for the research folder), and a note under an
external discussions root as `@discuss/<path>`. `expnote project migrate-layout`,
`results-in-vault`, `storage` and `restore-storage` move between the layouts and
keep a verified backup.

After `expnote project detach` the research folder of a `split` project is
`<data home>/research/content/<id>/`, with the same paths below it as in the vault, so
every `@vault/<path>` key stays valid. `former_vault_roots` in `projects.toml` names the
vault it left, and `detach.json` in the project's state directory holds what `--undo`
needs. See {ref}`Leaving the vault <en-cli-leave-vault>`.

## `_expnote/` — live and frozen files

The discussions root holds generated files under `_expnote/`. They are exports,
never the source of truth, and expnote removes the ones earlier versions wrote
into a topic folder.

| File | Status |
|---|---|
| `FEEDBACK.md` | live: one section per topic |
| `GLOSSARY.md` | live, written once a term exists |
| `annotations/` | live, only when the discussions root is external (see below) |
| the diagram exports | live |
| `ROADMAP.md` | frozen after adoption |
| `CONSENSUS.md` | frozen after adoption |
| `DECISIONS.md` | frozen after adoption |
| `main-decisions.jsonl` | frozen after adoption |

"Frozen" means the file keeps the text it had at adoption and is not regenerated;
a new topic or record never rewrites it. Before adoption the same files are
regenerated from the store, and `METHODOLOGY.md` in the export bundle is the
current record either way.

## The discussion backup

`annotations/` (`<discussions root>/_expnote/annotations/` with an external
root, else `ops/annotations/`) holds the discussion tables as JSONL, one row per
line:

```text
annotations/
  docs/<DOC-ID>.jsonl        one per document: its versions, annotations,
                             replies, reads, outcomes, batches and events
  topics/<topic>.jsonl       what belongs to a topic but to no single document:
                             rounds, briefs, decisions, glossary terms, maps
  project.jsonl              project-wide rows: roadmap, main decisions, counters
```

Every row is in exactly one file, so a write changes only the files of the
documents and topics it touched. File names are the ids. An id that cannot name a
file on every system (a separator, `..`, a Windows reserved name, two ids that
differ only in case) stops the export (`EXPORT_UNSAFE_ID`).

## The built-in sample

```text
~/.local/share/expnote/demos/trpo-to-ppo/
  .expnote-demo.json         marker: id, name, version, layout, complete, root,
                             projectDir, workspace, workspaceDir, initializedAt
  methodology-bundle/        the bundle restored into the project's store at init
```

The sample is a standalone (`layout: managed`, `carrier: sqlite`) project
`ppo` with no `vault/` folder. `expnote demo init` writes the marker and the
bundle copy above, and the project state under
`~/.local/share/expnote/research/projects/ppo/`:

```text
~/.local/share/expnote/research/projects/ppo/
  profile.md                 the sample profile (`images.dir: images`)
  images/trpo-vs-ppo.svg     the synthetic figure
  evidence/curve.json        the synthetic deliverable registered as evidence
  annotations.sqlite         DOC-0001..DOC-0009, methodology records, annotations
  decisions.sqlite           PPO-DEC-0001..0004 and workflow state
  events.jsonl               audit log
  ops/decisions.jsonl        decision backup
  ops/annotations/           discussion backup
  revisions/                 derived hash-named revision copies
```

Its run-registry workspace is `~/.local/share/expnote/workspaces/ppo-runs/`
(six runs, the `t2p-analysis` document and its CSV chart assets). The sample
project id and workspace are registered in `projects.toml` and `config.toml`.
`demo remove` deletes the sample root, the project state directory and that
workspace, then unregisters both — and nothing else.
