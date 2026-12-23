# Upgrade and rollback

The methodology store (`annotations.sqlite`) carries a schema version. Current
code reads and writes **v14**; earlier releases wrote v12 and v13. Migration is
automatic and additive; going back to older code is a manual procedure with a real
loss window. This page covers both, and where adoption (`methodology adopt`) sits
relative to them.

## What the versions are

| Version | What it added |
| --- | --- |
| v12 | the old "research discussion" model: topics, rounds, annotations, batches, briefs |
| v13 | methodology records, links, user words, batches, document texts, archive tables, guards |
| v14 | `plan_links`, `plan_exemptions` seeded from the sibling decision store, four projection triggers recreated |

The steps are additive on purpose: older code still reads a newer store, but a
write by older code to a row adoption archived is refused (`ARCHIVED`) instead of
failing as a raw SQLite error.

## Migration is automatic

The first command that opens the store for writing — or calls `prepare_store` —
migrates it in place, under the project write lock. In practice that means:

- every `methodology` (and `discuss`) command, read commands included, except
  `check`;
- `GET …/discussions/docs/{id}` and the draft/publish `POST`s of the Research Web
  UI, and any page write.

A migration writes:

- the store itself;
- `annotations.sqlite.v12.bak` and/or `annotations.sqlite.v13.bak` beside it, one
  per step, through the SQLite backup API, **never overwritten** if one for that
  version already exists;
- one `STORE_MIGRATED` warning per step, so a v12 store opened once prints two;
- one audit line (`discuss migrate`) in `events.jsonl`;
- an update of `<discussion root>/_expnote/annotations/`.

It never writes the decision store and never writes the vault. The migration
cannot migrate the decision store's `workflow` table into anything; it only reads
it.

### Commands that preview instead of migrating

These read the store as it is and do their work in memory, so they are safe on a
store you have not decided to upgrade yet:

```bash
expnote check
expnote methodology check
expnote plan list
expnote doctor
```

The methodology page's read endpoints (`GET …/methodology`,
`…/methodology/records`, `…/methodology/trace`, `…/methodology/map`) also preview
in memory rather than migrating. A page write does migrate.

### `plan_exemptions`

The v13 → v14 step freezes the exemption set: every id in the sibling decision
store's `workflow` table becomes a `plan_exemptions` row, and that set is what
plan approval and close consult. Plans in it keep their pre-methodology workflow
and refuse `plan link` / `plan request` with `PLAN_EXEMPT`.

If the decision store had no workflow ids to exempt, the migration warns
`LOOP.EXEMPTION_EMPTY` — once, so it does not repeat on every command. It means no
plan was exempted, which is normal for a fresh project and worth a look on an old
one.

Before the store has been moved to v14, plan approval and close read the decision
store's `workflow` set directly as the exemption set and write nothing.

### Upgrading a real project, in order

```bash
# 1. stop the web server and every expnote process on this project
expnote methodology status --project example --json      # exit 0; expect STORE_MIGRATED
# 2. read the envelope: schema_version is 14, plan_exemptions is the count you expect
expnote check --project example --json
expnote methodology check --project example --json
# 3. start the server again
expnote web
```

`status` reports the adoption details and the counts; `schema_version` and
`plan_exemptions` in the same envelope confirm the migration landed.

A store whose document versions lack stored text warns
`STORE_MIGRATION_INCOMPLETE`; `methodology doc write-revisions --apply` writes the
missing `revisions/<sha>.md` files. `check` reports the same versions as FAIL
`DOC.TEXT_MISSING`, and adoption stops on them with `DOC_TEXTS_MISSING` (exit 5)
until they are written.

## Adoption is a separate switch

Migration changes the schema. `methodology adopt` changes the **model**: it
archives the old rulings, `DQ-` decisions, topic maps, roadmap and main decisions
as read-only.

```bash
expnote methodology adopt --quote "adopt this project into the new model" --apply
expnote methodology status --json
```

- It is the user's act; without their words it is `USER_WORDS_REQUIRED` (exit 7).
- It writes a backup first (`backups/adopt-<UTC>/`, see
  {doc}`backup-and-restore`), then one transaction across both stores.
- Running it again is `ALREADY_ADOPTED` (exit 5) and writes nothing; the error
  carries the first run's counts.
- A document version with no stored text stops it: `DOC_TEXTS_MISSING`; run
  `methodology doc write-revisions --apply` first.
- After adoption the old write commands answer `RETIRED_COMMAND` (exit 2, with
  `useInstead`), the old `respond` keys are `USAGE_RETIRED_KEY` (2), the old page
  endpoints answer `RETIRED_ENDPOINT` (422), and `restore-store --replace` is
  `RESTORE_NEEDS_BUNDLE` (5).
- The generated `ROADMAP.md`, `CONSENSUS.md`, `DECISIONS.md` and
  `main-decisions.jsonl` keep the content they had at adoption; the new records go
  to the export bundle instead.

### Loading records after adoption

`methodology load FILE.yaml` builds Rulings (always as proposals), decided
Decisions with their standing, Questions, Risks, agreements, terms and links.

```bash
expnote methodology load recut.yaml --agent model-name --json     # dry run, exit 4
expnote methodology load recut.yaml --agent model-name --apply
```

- Before adoption it is `NOT_ADOPTED` (exit 5): `supersedes`, `replaces`, `basis`
  and `words.migrated` point at archive rows.
- The same file again is a no-op that returns the same ids with `created` all
  zero; another file on a store that already holds a load is
  `LOAD_ALREADY_DONE` (5) unless you pass `--allow-second-load`.
- The whole file is checked before a row is written; one bad item writes nothing.
- A cancelled or failed adoption leaves `RECOVERY_UNPROVEN` (5) when an
  interrupted two-store commit cannot read its decision store: restore the
  decision store from the `adopt` backup, then open the project again.

## Rollback to older code

There is no restore-backup command. The procedure is manual and it is exact:

```bash
# 1. stop: the web server, and every expnote command still running on the project
# 2. park the current store with its sidecars
mv <state-dir>/annotations.sqlite      <state-dir>/annotations.sqlite.v14-aside
mv <state-dir>/annotations.sqlite-wal  <state-dir>/annotations.sqlite.v14-aside-wal
mv <state-dir>/annotations.sqlite-shm  <state-dir>/annotations.sqlite.v14-aside-shm
# 3. put the last step backup back (.v13.bak undoes v13 to v14,
#    .v12.bak undoes the first step and is only needed to return to v12)
cp <state-dir>/annotations.sqlite.v13.bak <state-dir>/annotations.sqlite
# 4. with the OLD code, resync the JSONL export
expnote discuss export-store --apply --force
```

Why step 4 matters: the export on disk was written by the newer code, and has to
match the restored store again. Code that writes a single `annotations.jsonl`
creates that file and leaves the `annotations/` directory as it is. The newer
code, run again, deletes an unedited single file, and reports
`DISCUSS_EXPORT_DIVERGED` if the directory does not match the store: delete the
directory or run `export-store --apply --force`.

**What is lost.** Everything written after the backup was taken: page acts,
methodology records, plan links, review marks, and any document version published
after it. The decision store, the vault and `events.jsonl` keep the newer code's
changes, so a rolled-back project can show plan decisions whose methodology links
no longer exist.

**Document versions.** A version published after the document-text change has its
text only in SQLite (`doc_texts`). Old code reads versions from
`revisions/<sha>.md`, so run this **before** rolling back:

```bash
expnote methodology doc write-revisions --apply
```

Otherwise old code cannot read those versions; re-running the command with new code
later fixes it, but the rollback window will show missing text.

### Rollback checklist

1. Take a fresh bundle with the new code (`methodology export --apply`) — the
   `.vN.bak` files are older than your last session, the bundle is not.
2. `doc write-revisions --apply`.
3. Stop every process, including the web server.
4. Park the store and its `-wal`/`-shm`, restore the `.bak` you need.
5. Run `discuss export-store --apply --force` with the old code.
6. `expnote check` and `expnote methodology status`: `STORE_MIGRATED` reappears
   the moment the old store is opened for writing again, which is expected.
7. Tell the user what was lost, and that adoption (if it ran) cannot be undone by
   the `.bak` alone: adoption archived rows in **both** stores, so a full retreat
   also needs `backups/adopt-<UTC>/`.

## See also

- What each backup carries: {doc}`backup-and-restore`.
- `STORE_MIGRATED`, `ALREADY_ADOPTED`, `LOAD_ALREADY_DONE` in context:
  {doc}`troubleshooting`.
- The adopt command surface: {doc}`agent-protocol`.
- The run registry's own one-time migration (MOC → Collection): {doc}`collection-rename`.
