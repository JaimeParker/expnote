# Upgrade note: document links and backlinks

An analysis document can now point at other things in the same workspace with a
`[[...]]` link, and every document shows **who links to it**. The links live in the
workspace's own SQLite file, `expnote.sqlite`, so they need no research project, no
vault and no Markdown projection. This page says what you can write, what the
database stores, what happens to an existing workspace the first time it is opened
(schema 7 becomes 8) and how to query it.

## What you can write

In the body of a document (`doc add --body`, `doc update --body`, the Web UI editor):

| You write | It points at |
| --- | --- |
| `[[doc_id]]` | a document by id |
| `[[Document title]]`, `[[文档标题]]` | the one live document with that title (case does not matter) |
| `[[run_id]]` | a run |
| `[[benchmark_id]]` | a benchmark |
| `[[collection_id]]` | a collection |
| `[[target#Section]]`, `[[target\|label]]`, `[[target#Section\|label]]` | the same target, with the section and the label kept |

Links in code spans and fenced code blocks are text, not links, and so are
attachments such as `![[figure.png]]`. Inside a Markdown table write the pipe as
`\|`.

An id is tried first; a title only when no id matches. A link is stored with one of
four resolutions:

| `resolution` | Meaning | Shown in the Web UI as |
| --- | --- | --- |
| `ok` | the id of a live doc, run, benchmark or collection | a link |
| `title` | no id matched and exactly one live doc has that title | a link |
| `ambiguous` | several live docs share the title, or one id belongs to several kinds | not a link: a marked word listing how many candidates; expnote never picks one |
| `missing` | nothing in this workspace | plain text |

A link is **forward-safe**: write `[[Next steps]]` before that document exists and
it resolves by itself when the document is created. The same happens when a target
is renamed, soft-deleted or restored: the links to it follow in the same
transaction. A soft-deleted document stops counting as a source of backlinks.

A link that carries a workspace prefix (`[[w2:abcd1234]]`) or names a plan, a
decision or another research record is not stored as a workspace link: it stays
`missing` here and is resolved by the research layer when it reads or searches
(`expnote search`, `expnote links`). `[[ws:id]]` for the workspace being shown also
renders as a link on the page.

## Where you see it

- **Web UI** (`/`, with or without a research project): the document page renders
  the links above, and a **Links** card under *Related Runs* lists the links in the
  document and *Referenced by* (backlinks), each with its line. `GET
  /api/docs/<doc_id>` returns the same data as `links` and `backlinks`; so does
  the response of `PATCH /api/docs/<doc_id>`.
- **CLI**: `expnote doc links DOC_ID [--workspace WS] [--json]` prints both lists
  straight from `expnote.sqlite`.
- **Search**: the research cross-search index takes the links of a workspace
  document from `doc_links`, so `expnote links` and `expnote backlinks` agree with
  the page.

## What happens to an existing workspace

The database migrates itself the first time **any** command, or the web server,
opens a schema-7 workspace. This includes read-only commands such as `run list` or
`expnote web`. In order:

1. Before anything is changed the database is copied, through the SQLite backup API,
   to `expnote.pre-v8-<UTC yyyymmddTHHMMSSZ>.sqlite` **next to** `expnote.sqlite`
   (written under a temporary name and moved into place, so a backup that exists is
   complete). It is taken once per migration and never overwritten.
2. One transaction adds the table `doc_links`, three indexes and the view
   `v_active_doc_links`, fills them from every live document, and sets
   `meta.schema_version` to 8. Nothing that exists is changed or removed; if the
   step fails nothing of it is left.
3. One audit event `schema.migrate` (`from: 7`, `to: 8`, `backup: <path>`) is
   appended to the workspace's `events.jsonl`.

A second open of a schema-8 workspace changes nothing: no second backup, no second
event. A fresh workspace is created at schema 8 with no backup and no event. A
schema-6 workspace takes both steps in one open, with the single
`expnote.pre-collection-<UTC>.sqlite` backup ({doc}`collection-rename`).

If the file is not writable, a read still works: the links of a document are read
from its body on the fly until a writable open upgrades the file.

**Research read-only reads never upgrade.** `expnote project brief`, `search`,
`read`, `links` and the other read paths open every linked workspace read-only and
leave a schema-7 file byte for byte as it is (no backup, no event, no write); its
documents are then read from their bodies instead of `doc_links`. Open that
workspace once with any ordinary command (for example `expnote run list`) to
upgrade it.

## Do not use an older expnote on a migrated workspace

Code from before this version refuses a schema-8 database with *"has schema version
8, newer than the 7 this expnote understands. Upgrade expnote."* and does nothing.
That refusal is deliberate: it stops an older version from writing documents without
keeping their links. The newer code applies the same rule to a schema it does not
know yet (a schema-9 file is refused even by a read-only research read). If you must
go back:

1. stop `expnote web` and every other expnote process on the workspace;
2. move `expnote.sqlite` (and its `-wal` and `-shm` files) aside;
3. copy `expnote.pre-v8-<stamp>.sqlite` to `expnote.sqlite`;
4. start the older version.

Everything written after the migration is lost with that copy; `events.jsonl` keeps
the audit trail. The next open by this version migrates again (with a new backup).

## Querying the links

The tables are plain SQLite, so you can ask your own questions (open the file
read-only):

```sql
-- every link that cannot be followed
SELECT s.id, s.title, l.raw, l.resolution
FROM v_active_doc_links l JOIN docs s ON s.id = l.src_doc_id
WHERE l.resolution IN ('missing', 'ambiguous')
ORDER BY s.id, l.line_no, l.position;

-- who links to one document (its backlinks)
SELECT s.id, s.title, l.line_no, l.raw
FROM v_active_doc_links l JOIN docs s ON s.id = l.src_doc_id
WHERE l.target_kind = 'doc' AND l.target_id = 'two-arms' AND s.id != 'two-arms';

-- documents that cite a run
SELECT DISTINCT src_doc_id FROM v_active_doc_links
WHERE target_kind = 'run' AND target_id = 'wandb123';
```

`doc_links` has one row per link: `src_doc_id` (the document that contains it),
`raw` (the text between the brackets), `target_raw`, `section`, `label`, `line_no`
and `position` (reading order), `target_kind` (`doc`, `run`, `benchmark` or
`collection`; empty unless resolved), `target_id` and `resolution`.
`v_active_doc_links` is the same table without the links of soft-deleted documents.

The table is kept by expnote's own writes (`doc add`, `doc update`, `doc delete`,
`run add`, `run delete`, `run rename`, `collection add` / `delete`, `benchmark add` /
`delete`, and the Web UI edits). Rows you change with raw SQL are not tracked; the
next `doc update` of that document rebuilds its links.

## See also

- The model: {doc}`../concepts/run-registry`.
- Every flag: {doc}`../reference/cli`.
- Storage and the audit file: {doc}`../reference/storage-layout`.
- The previous one-time migration (the collection rename): {doc}`collection-rename`.
- Backups of a run workspace: {doc}`backup-and-restore`.
