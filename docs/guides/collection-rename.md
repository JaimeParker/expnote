# Upgrade note: MOC is now Collection

The run registry's first level of grouping used to be called a **MOC** ("map of
content"). It is now a **collection**: a named group of topics. The record, the
commands, the options, the JSON keys, the web routes and the SQLite schema all
changed name together. This page lists what changed, what happens to an existing
workspace the first time it is opened, and what to do by hand.

It is a **clean break**: the old command, option, JSON key and API names are gone,
with no aliases. Scripts and agent prompts that use them stop working until they
are updated.

## What was renamed

| Old | New |
| --- | --- |
| `expnote moc add` / `list` / `show` / `update` / `delete` | `expnote collection add` / `list` / `show` / `update` / `delete` |
| `expnote moc topic add` / `list` | `expnote collection topic add` / `list` |
| `--moc-id` (every command that takes it) | `--collection-id` |
| `markdown table … --moc-path` (the curated note) | `markdown table … --collection-path` |
| `init --moc-path`, `workspace unpack --moc-path` (the legacy auto-index file) | `--index-path` |
| `config.toml` key `moc_path` (legacy auto-index) | `index_path`; the old key is still read when `index_path` is absent |
| `run query --where moc_id=… / moc_title=…` | `--where collection_id=… / collection_title=…` |
| `--json` keys `moc_id`, `moc_title`, `moc_path`, `curated_moc_sections`, `moc` | `collection_id`, `collection_title`, `collection_path`, `curated_collection_sections`, `collection` |
| capability keys `moc.add` … `moc.topic.list`, `create_moc` | `collection.add` … `collection.topic.list`, `create_collection` |
| `/api/mocs`, `/api/mocs/{id}`, `/api/mocs/{id}/topics` | `/api/collections`, `/api/collections/{id}`, `/api/collections/{id}/topics` |
| query parameter `?moc_id=` on `/api/runs` and `/api/docs` | `?collection_id=` |
| payload keys `moc_id`, `moc_title` | `collection_id`, `collection_title` |
| error `MOC not found` | `Collection not found` |
| web routes `#/mocs`, `#/moc/<id>` | `#/collections`, `#/collection/<id>` |
| SQLite tables `mocs`, `moc_entries`; columns `topics.moc_id`, `docs.moc_id`, `moc_entries.moc_path` | `collections`, `collection_entries`; `collection_id`; `collection_entries.collection_path` |
| Markdown marker `<!-- expnote:moc-table:start/end -->` | `<!-- expnote:collection-table:start/end -->` |
| generated heading `# Experiment MOC` | `# Experiment Collections` |
| doc-note managed line `- moc: <title>` | `- collection: <title>` |
| audit events `moc.add` / `moc.update` / `moc.delete`, payload `moc_id` | `collection.add` / `collection.update` / `collection.delete`, payload `collection_id` |

Three things keep working on purpose, because they are data a user already has:

- the legacy `moc_path` key in an existing `config.toml`;
- the legacy `expnote:moc-table` marker in a Markdown file, which is read as a
  collection table;
- an old `#/mocs` or `#/moc/<id>` bookmark, which redirects to the new route.

Your own ids and titles are not touched: a collection you called `baseline-moc`
keeps that id. New collection ids are generated with a `collection` prefix;
existing ids stay as they are. The seeded `default` collection's summary
`Migrated default MOC.` becomes `Migrated default collection.` (only when it still
has exactly that text).

The research layer's references to your own Obsidian hub notes (`*MOC.md` files,
note type `project-moc`) are a different thing and did not change.

## What happens to an existing workspace

The database migrates itself the first time **any** command, or the web server,
opens the workspace: schema version 6 becomes 7. This includes read-only commands
such as `run list`, `validate` or `expnote web`. In order:

1. The old shape is detected, and before anything is changed the database is
   copied (through the SQLite backup API) to
   `expnote.pre-collection-<UTC yyyymmddTHHMMSSZ>.sqlite` **next to**
   `expnote.sqlite`. It is taken once per migration and never overwritten.
2. The tables and columns are renamed in one transaction. The step can be
   interrupted and run again: each rename is checked against the actual shape.
3. One audit event `schema.migrate` (`from: 6`, `to` the current schema version,
   `backup: <path>`) is appended to the workspace's `events.jsonl`. A later schema
   (8 adds document links, {doc}`doc-links`) is applied in the same open.

A read-only command opens the file for writing just long enough to migrate. If
the file is not writable, the command stops with an error that names the fix.

Nothing is written to the vault or to Markdown by the migration. Markdown changes
only when you run an explicit sync (see below).

## What to do

1. **Restart `expnote web`.** A server started before the upgrade still serves the
   old routes and the old page code. Stop it and start the new one
   (`expnote web --restart`). Reload open browser tabs afterwards.
2. **Update scripts and agent prompts** with the names in the table: commands,
   `--collection-id`, `--where collection_id=…`, and any code that reads
   `moc_id` from `--json` output or from the REST API.
3. **Optional: convert Markdown tables.** The next explicit
   `expnote markdown table sync` (or `sync all`) for a section that still holds an
   `expnote:moc-table` block replaces the two marker lines in place with
   `expnote:collection-table`; it never appends a second block. `expnote markdown
   sync` changes `# Experiment MOC` to `# Experiment Collections` in the
   auto-index and the `- moc:` line to `- collection:` in every doc note (only
   inside the managed block). Nothing converts on read.

## Do not use an older expnote on a migrated workspace

A version before this one does not know schema 7. Opened by older code, a migrated
workspace can get the old `mocs` tables created again beside the new ones, and the
older code writes there. The current version merges rows it finds in such leftover
tables on the next open, but do not rely on that. If you must go back:

1. stop `expnote web` and every other expnote process on the workspace;
2. move `expnote.sqlite` (and its `-wal` and `-shm` files) aside;
3. copy `expnote.pre-collection-<stamp>.sqlite` to `expnote.sqlite`;
4. start the older version.

Everything written after the migration is lost with that copy; the vault and
`events.jsonl` keep it.

## The audit log

`events.jsonl` is append-only and is never rewritten. Lines written before the
upgrade keep the old names (`moc.add`, `moc.update`, `moc.delete` and payload keys
such as `moc_id`); lines written after it use `collection.add`,
`collection.update`, `collection.delete`, `schema.migrate` and
`collection_id`. A reader of the log that cares about both must accept both. The
`markdown.table.*` event names did not change; only their payload key `moc_path`
is now `collection_path`.

## See also

- The model: {doc}`../concepts/run-registry`.
- Storage and the audit file: {doc}`../reference/storage-layout`.
- The methodology store's own migration and rollback: {doc}`upgrade-and-rollback`.
- Backups of a run workspace: {doc}`backup-and-restore`.
