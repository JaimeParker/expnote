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
is soft-deleted or restored: the links to it follow in the same transaction. A
soft-deleted document stops counting as a source of backlinks. A target that is
**renamed** does not leave its links behind: see the next section.

A link that carries a workspace prefix (`[[w2:abcd1234]]`) or names a plan, a
decision or another research record is not **stored** as a workspace link: the row
stays `missing` in `doc_links` (a research record has no workspace `target_kind`).
It is answered when it is read, by the resolver that renders the page: the
Links card, `GET /api/docs/<doc_id>`, the editor's response and `expnote doc links`
show it as `ok` (with `target_kind` such as `plan` or `decision`, and an `href`
to its page) whenever the page shows it as a link, and the research cross-search
(`expnote links`, `expnote backlinks`) files it the same way. This needs no
rebuild: rows written before this change are answered on the next read.
`[[ws:id]]` for the workspace being shown also renders as a link on the page.
A research project is used only when exactly one registered project links the
workspace; with none (or several) such a link stays `missing`.

## Renaming keeps links working

When you rename something a link can name, expnote rewrites the links that
resolved to it, the way Obsidian does for a renamed note. Only the target text
changes: the `#section`, the `|label` (and the `\|` of a table cell), the `!` of an
embed and every other byte of the body stay as written.

| You do | What changes | What follows |
| --- | --- | --- |
| `expnote run rename OLD NEW` | the run's id | `[[OLD]]`, `[[OLD#Part\|label]]`, `![[OLD]]` in live documents become `[[NEW...]]` |
| `expnote doc update ID --title NEW`, or saving a new title in the Web UI | the document's title | links written by the old title become `[[NEW]]`; links by id are untouched |
| `expnote plan adopt` (a research project) | the draft's file name | links in notes of the vault follow (this existed before); documents of linked workspaces are reported, see below |

Rules:

- Only a link that **actually resolved to the thing** is rewritten. A link with the
  same text that was ambiguous (two documents shared the title), that named
  another kind of thing, or sat in a code span or fence, is left alone. A title
  that only changes case (`Beta` to `beta`) rewrites nothing, because the old text
  still resolves.
- The new text must itself resolve to exactly that thing. A new title that
  another document already has, or that holds a reserved character (`# ^ [ ] |`),
  is not used: the links get the document's id instead (`[[two-arms]]`). A link
  whose new text still could not be unique is left as it is and listed under
  `unresolved`.
- A document written by the same command is not rewritten under its author: when
  `doc update` sends a new body together with the title, the body is exactly what
  was sent. Soft-deleted documents are left as they are.
- The rewrite happens in the same transaction as the rename, so the links, the
  `doc_links` table, the backlinks and the cross-search index (`expnote links`,
  `expnote backlinks`, rebuilt from the changed file on the next read) agree
  afterwards. A rewritten document gets a new `updated_at`, one `doc.update`
  event in `events.jsonl` (with a `link_rewrite` entry naming the cause, the old
  and new name and the number of links) and, in the Web UI, a new version in its
  annotation history when it already had annotations.

The result carries `link_updates` (`--json`; the text mode prints a one-line
summary such as `Updated 3 links in 2 documents.`):

```json
{"cause": "run.rename", "from": "run-old", "to": "run-new", "enabled": true,
 "links": 3, "documents": 2,
 "details": [{"doc_id": "src", "title": "Source", "line": 4,
              "from": "[[run-old#Part|x]]", "to": "[[run-new#Part|x]]"}],
 "unresolved": [], "outside": []}
```

- `run rename --dry-run` lists the rewrites without writing anything.
- `--no-update-links` (on `run rename` and `doc update`; `"updateLinks": false` in the
  JSON of `PATCH /api/docs/<id>` and `PUT .../body`) renames without rewriting; the
  result then has `"enabled": false` and `left`, the number of links that now point
  nowhere, and the command warns about them.
- The Web UI shows `Updated N links in M documents.` beside *Edit* after a save
  that changed the title.

**Notes and documents outside the workspace** are not rewritten from here. A vault
note is written only by the research project's own write layer, and a document of
another store by its own command, so those links are reported in `outside` (and as a
warning): each entry names the note or document and the link, read from the
project's cross-search index as it was last built (run `expnote links` first for an
up-to-date list; a project that does not link the workspace has none). Change them
yourself, or rename in the other order. For `plan adopt` the report is
`workspaceLinks` in the result and the warning `ADOPT_WORKSPACE_LINKS`;
`plan adopt --no-update-links` leaves the links of other notes too and counts them
as `linksLeft`.

Other changes do not touch what a link resolves to, so they rewrite nothing: ids of
documents, benchmarks and collections cannot be changed, and the title of a
benchmark, collection or topic is not a link name.

## Embeds and bare ids

- `![[target]]` on a line of its own embeds the target's text in a marked block
  with a link back to its source: another document of the workspace, or, with a
  research project, a research document or note. `![[target#Section]]` embeds
  only that section. An embed is one level deep (an embed inside an embedded body
  is a plain link), is cut at a size limit with a *Continue reading* link, and
  falls back to the ordinary link when the target is missing, ambiguous, not text
  (a run, benchmark or collection) or has no such section. In the middle of a
  sentence `![[target]]` is the ordinary link.
- A run link renders like every other target (`wl typed run`, with `data-ref`
  and `data-status`), and keeps `data-run-link`.
- A **bare record id** such as `DSN-0033`, `RSK-0002`, `PLAN-001` or `DOC-0007` is a
  link when it names exactly one live record, with or without `[[ ]]`. Code,
  existing links, URLs and math are left alone, and an unknown or ambiguous id
  stays text. `expnote links` and `expnote backlinks` list such a mention
  (kind `bare`) for notes, research documents and workspace documents, so what the
  page links and what the backlinks show agree.

## Image captions

An image on its own line can carry a caption, shown under it as a caption instead of
body text. Write it in one of these ways:

| You write | Caption |
| --- | --- |
| `![[loss.png\|Loss, first 100 updates]]` | the text after the pipe |
| `![[loss.png\|Loss, first 100 updates\|600]]` | the same, with the image 600 pixels wide |
| `![Loss, first 100 updates](loss.png)` | the bracket text |
| the image, and on the **next line** the text | that text, in *emphasis* or not |

Outside a table the pipe is a plain `|`. A caption may hold bold text, links and math.
A blank line ends the image: text after it is body text. A number alone
(`![[loss.png|600]]`) is only a width, and bracket text that is just the file's name or
a default (`image.png`, `image`) is no caption. Several images in one paragraph each
take the text under them. `![[...]]` images are for research documents; a workspace
document shows its assets with `![...](assets/loss.png)`.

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
