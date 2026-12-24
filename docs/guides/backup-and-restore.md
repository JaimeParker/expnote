# Backup and restore

An expnote project spreads over four kinds of state, and no single file covers
all of them. This guide orders the backups from complete to partial, says what
each one carries, and gives the restore command for each loss.

| State | Where it lives | Covered by |
| --- | --- | --- |
| Methodology records, document texts, annotations, batches, user words | `annotations.sqlite` in the project's state directory | the export bundle (complete) |
| Execution decisions and their event log | `decisions.sqlite` + `ops/decisions.jsonl` | `decision export` / `decision restore` |
| Run registry: collections, topics, runs, docs, benchmarks | the run workspace (`expnote.sqlite`) | `workspace pack` / `workspace unpack` |
| Authored Markdown: plans, exec plans, evidence, results, TODOs | the vault or research project folder | your own sync or Git |

The audit file `events.jsonl` sits beside the stores; a backup of the state
directory carries it.

## 1. The export bundle — the complete methodology backup

The bundle is the only backup that carries everything the methodology store
holds. Set its directory once, outside the vault:

```bash
expnote methodology export-dir --set /backups/example-methodology --apply
expnote methodology export-dir                          # show the directory
expnote methodology export --apply                      # write the bundle
expnote methodology export --dest /backups/other --apply   # one-off destination
```

`export-dir` is stored in the store, not in the project registry. The directory
must lie outside the vault, the project and expnote's own config and data folders;
anything else is `USAGE_PATH_INSIDE_VAULT` (exit 2). Without a directory, `export`
refuses with `EXPORT_DIR_UNSET` (exit 5) and tells you to pass `--dest` or set one.

The bundle is overwritten whole every time, so it mirrors the store rather than
accumulating versions:

```text
MANIFEST.json                       schema version, export time, counts, sha256 of every file
METHODOLOGY.md                      Rulings, Decisions, Questions, Risks, agreements, glossary, plans
records.jsonl                       every row of the new model, one JSON object per line
topics/<topic>/01_slug.md           the documents of each topic
topics/<topic>/versions/01_slug.v2.md
topics/<topic>/annotations.jsonl    annotations, replies and batches of that topic
archive/archive.jsonl               the old tables, in export-store format
```

Each file is written to a `.tmp` sibling, fsync'd and renamed; files of an earlier
export under `topics/` that this export no longer writes are removed. expnote
never runs git: commit or copy the directory yourself.

**A round close writes it too.** Once `export-dir` is set, closing a round writes
the bundle after the close commits and reports the files written. Without a
directory the close stands and warns `EXPORT_DIR_UNSET`; a bundle that cannot be
written warns `EXPORT_FAILED` and the close still stands. `methodology export
--apply` writes it afterwards.

**Restoring.** `restore-export` needs an empty target store:

```bash
expnote methodology restore-export /backups/example-methodology --json         # dry run
expnote methodology restore-export /backups/example-methodology --apply
```

It verifies `MANIFEST.json` and every checksum before touching SQLite
(`MANIFEST_INVALID`, `BUNDLE_INCOMPLETE`, `CHECKSUM_MISMATCH`), refuses a store
that holds rows (`STORE_NOT_EMPTY`; the `meta` rows any store writes when it is
opened do not count), builds the store in memory, runs `PRAGMA integrity_check`
and `PRAGMA foreign_key_check`, then writes the rows into the target file under
an exclusive lock — no file is swapped. Export, restore into an empty store and
export again gives the same bytes, which is the cheapest way to prove your backup
is real.

## 2. `export-store` / `restore-store` — the partial JSONL backup

```bash
expnote methodology export-store --json              # dry run: what the export would write
expnote methodology export-store --apply             # update ops/annotations/
expnote methodology restore-store --from ops/annotations --apply
```

`export-store` writes a deterministic `ops/annotations/` directory (or
`<discussions root>/_expnote/annotations/` with an external root): one JSONL file
per document, per topic and for the project
({doc}`layout <../reference/storage-layout>`). Every write keeps it up to date.

`restore-store` reads that directory. `--from` takes a directory of this shape or
one JSONL file; without `--from`, a single `annotations.jsonl` beside (or instead
of) the directory is read when it is the only one, and the command refuses when
both are there. Restoring the project's own directory is refused
(`EXPORT_INCOMPLETE`) while files expnote wrote there are missing, and every
`--replace` result lists `droppedDocs`, the documents of the store that the
restored rows do not contain; read it in the dry run.

A project that has the single file `annotations.jsonl` gets the directory on its
first write. The single file is then deleted if it is unedited (a copy goes to the
state directory's `journal/`); an edited one is kept and reported until you remove
it or pass `--force`.

This form carries the **old discussion tables only**: rounds, annotations,
replies, briefs, glossary terms, topic maps and their event log. It does **not**
carry methodology records, user words, batch instructions, plan links or
exemptions, document texts, document supplements (which documents are attached
to which version), `discussion_rounds.close_words` or
`glossary_terms.words_id`.

- `restore-store` prints the warning `STORE_RESTORE_PARTIAL` on both the dry run
  and the apply, so a restored store is visibly incomplete.
- `restore-store --replace` is refused with `RESTORE_NEEDS_BUNDLE` (exit 5) once
  the store holds methodology records, including a Blueprint proposal,
  approved version, comment or step hint. Use the full bundle in that case.
- A published batch restored without an instruction stays history: nobody is
  asked to re-deliver it.
- If a file in `annotations/` was edited by hand, or a file expnote did not write
  is in it (hidden files aside), the next write warns `EXPORT_FAILED` /
  `DISCUSS_EXPORT_DIVERGED`, names the files and writes none of the export;
  repair it with `expnote methodology export-store --apply --force`, which
  overwrites or removes them after copying each to `journal/`.

Use it when you need a diffable line log of the old tables, not as your only
backup.

## 3. Execution decisions — `decision export` / `decision restore`

Every committed write rewrites `ops/decisions.jsonl` in the project folder
(decisions plus their event log, deterministic, only when the bytes change).

```bash
expnote decision export --apply               # normally automatic; prints "no changes needed"
expnote decision restore --from ops/decisions.jsonl --apply
expnote decision restore --from ops/decisions.jsonl --apply --replace   # non-empty store
```

A hand edit makes the tool report `EXPORT_DIVERGED` and leave the file alone until
`decision export --force`. A store rebuilt this way keeps the ids, so links from
plans and evidence still resolve. Split projects export engineering decisions
separately (`ops/engineering-decisions.jsonl`, select it with `--scope
engineering`).

The methodology store is **not** in this file: Rulings, Decisions, Questions,
Findings and Risks live in `annotations.sqlite` and travel in the bundle.

## 4. Run workspaces — `workspace pack` / `workspace unpack`

Runs cannot be rebuilt from Markdown; the SQLite workspace is the record.

```bash
expnote workspace pack /backups/ppo-runs.tar.gz --workspace ppo-runs
expnote workspace unpack /backups/ppo-runs.tar.gz --workspace ppo-runs --apply
expnote workspace unpack /backups/ppo-runs.tar.gz --workspace ppo-runs \
  --workspace-dir /data/ppo-runs --no-obsidian --apply
```

- The archive holds `expnote-pack.json` (format, schema version, workspace name,
  original paths, creation time) plus the state directory under `state/`. The
  database goes in as a consistent snapshot (SQLite online backup), so packing
  is safe while `expnote web` is running; the `-wal`/`-shm` files,
  `*.pre-*.sqlite` pre-migration backups and `*.bak` files are left out. A
  symbolic link, special file or hard link (any file with more than one name,
  even when the other name is outside the state directory) stops the pack,
  because `unpack` would refuse the archive; so does a directory that cannot be
  read, so a pack is never silently incomplete. The destination must be a file
  name, not a directory.
- `unpack` requires `--workspace` or `--workspace-dir`, refuses a non-empty target
  without `--replace`, and rewrites the local path configuration.
- `--no-obsidian` drops the Obsidian projection keys for a web-only workspace and
  cannot be combined with `--obsidian-root`, `--notes-dir`, `--docs-dir` or
  `--index-path`.
- An archive whose `state/config.toml` is missing, or that carries no
  `expnote-pack.json`, is refused before anything is extracted.
- The doc chart assets (`doc-assets/<doc_id>/`) live inside the workspace
  directory and therefore travel with it.
- The first open after the MOC → Collection upgrade leaves
  `expnote.pre-collection-<stamp>.sqlite` beside `expnote.sqlite`; `pack` leaves
  it out (keep it beside the workspace if you want the rollback,
  {doc}`collection-rename`).

## 5. The `adopt` backup

`methodology adopt` writes its own backup before its transaction starts, into the
project's state directory:

```text
backups/adopt-<UTC>/
  annotations.sqlite
  decisions.sqlite
  revisions/
  events.jsonl
  manifest.json          sha256 of every file and the row count of every table
```

Because it is written before the transaction, it is the state adoption began
from. A refused adopt leaves no backup; a failed adopt rolls both stores back and
keeps the backup of that attempt. This is the copy to restore if a project must go
back to the old model, together with the store-level rollback in
{doc}`upgrade-and-rollback`.

## 6. Not backups

These commands write records or change status. They restore nothing, and the
first two reach the network:

- `expnote sync wandb-status --apply` compares each run that has a
  `metadata.wandb_url` with W&B and writes the suggested status back; it appends a
  `run.update` audit event per change.
- `expnote import rlgarden <config.json> --workspace NAME --apply` creates or
  updates a run from an rl-garden resolved config.
- `expnote reindex` rebuilds the derived note index; the index is not source
  state and is never worth backing up.
- The generated files under `_expnote/` (`ROADMAP.md`, `CONSENSUS.md`,
  `DECISIONS.md`, `GLOSSARY.md`, `FEEDBACK.md`, `DIAGRAMS.md`) are exports of the
  store. Restoring them proves nothing; restore the store and they are rewritten.
  After adoption the first four keep the content they had and stop changing.

## A routine that survives a bad week

1. **Once per project:** `export-dir --set <path outside the vault> --apply`.
2. **After every round close:** nothing to do — the close writes the bundle.
   Otherwise `methodology export --apply` daily or before a long refactor.
3. **Weekly:** `decision export`, `workspace pack`, and a copy of the vault by your
   own sync or Git.
4. **Monthly drill:** restore the bundle into a scratch project with
   `restore-export --apply`, export it again and compare the bytes. A backup you
   have never restored is a hope, not a backup.

```bash
mkdir -p /tmp/drill/project /tmp/drill/images
mkdir -p /tmp/drill-config /tmp/drill-data
export EXPNOTE_CONFIG_HOME=/tmp/drill-config
export EXPNOTE_DATA_HOME=/tmp/drill-data
expnote project init --project-dir /tmp/drill/project --vault-root /tmp/drill \
  --images-dir /tmp/drill/images --apply --json
expnote methodology restore-export /backups/example-methodology --apply --json
```

The drill sets its own `EXPNOTE_CONFIG_HOME` and `EXPNOTE_DATA_HOME` above, so
it cannot touch the real ones. Project and figures sit under the same plain
local root (`/tmp/drill`, passed as `--vault-root`); no `.obsidian/` is
created or needed. (If the figures folder lives inside the project folder
instead, `--vault-root` can be omitted.)

## Restore by symptom

| What was lost | What to run |
| --- | --- |
| A document body or an annotation was deleted | restore the bundle into a scratch store, `doc export` the version, re-publish it |
| The methodology store is gone | `restore-export <bundle> --apply` into an empty state directory |
| Only old-model discussion data is wrong | `restore-store --from <annotations dir or file.jsonl> --apply` and accept `STORE_RESTORE_PARTIAL` |
| Execution decisions were lost or edited | `decision restore --from ops/decisions.jsonl --apply` |
| A run workspace was lost | `workspace unpack <archive> --workspace <name> --replace` |
| A bad `adopt` run | restore `backups/adopt-<UTC>/`, see {doc}`upgrade-and-rollback` |
| The vault itself | your sync client or Git; expnote does not write the vault for you |
| The files of a project that left its vault (`project detach`) | `backup pull`; `backup push` carries them unless you pass `--no-assets` |

## See also

- Store files and paths: {doc}`../reference/storage-layout`.
- Migration, backups and the manual rollback: {doc}`upgrade-and-rollback`.
- `EXPORT_FAILED`, `CHECKSUM_MISMATCH`, `EXPORT_DIR_UNSET` in context:
  {doc}`troubleshooting`.
