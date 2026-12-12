(en-documents-and-rounds)=

# Documents and rounds

A methodology document is where the agent writes at length and the user marks it
up. It is not a file: publishing (`methodology doc new` / `doc publish` /
`publish`) stores the document body in the project's store
(`annotations.sqlite`, `doc_texts`), in versions, and creates no Markdown
document file on disk; a readable file appears only on explicit `doc export`,
`methodology export`, or user-only `promote`.

## A document

A document has a number (`DOC-0001`), a kind (`summary`, `report` or `note`), a
slug, a title, a topic, a round, and an author block. Its versions are immutable:
`v1` is what the agent first wrote, `v2` is a rewrite, and both stay readable and
citable.

```bash
expnote methodology doc new --project ppo --agent analyst-model \
  --from notes/update-rule.md --kind summary --slug update-rule \
  --title "Update rule" --topic 20260105_trpo-to-ppo --apply

expnote methodology doc publish DOC-0001 --project ppo --agent analyst-model \
  --from notes/update-rule-v2.md --note "Rewrite for both arms" --apply
```

| Command | Effect |
| --- | --- |
| `doc new` | store a new document (assigns the number and path) |
| `doc publish` | store a new version of an existing document |
| `doc show DOC --version N --lines` | read one version with line numbers |
| `versions DOC`, `diff DOC --from 1 --to 2` | list versions, compare two |
| `doc export DOC --dest DIR` | the **only** command that writes a document file |
| `doc import-comments DOC --from FILE` | turn the user's `by user:` comments in a file into feedback |
| `doc write-revisions` | write `revisions/<sha>.md` for stored texts that lack one |

What does **not** happen: publishing stores the text in `annotations.sqlite`
(`doc_texts`) and creates no Markdown document file on disk (the SQLite store,
audit log `events.jsonl`, and derived backups such as `ops/annotations.jsonl`
update normally), and a file edited
on disk does not become a version or a feedback item. If a file differs from
what expnote last wrote, `doc read` and `turn check` report
`DISCUSS_EXTERNAL_EDIT`.

## Annotations and batches

While reading a document, the user highlights a phrase and writes a note. Each
such note is an annotation (`ANN-`), anchored to the version it was written on —
annotations are history, not a moving overlay.

An annotation's canonical name is its **address**: `DOC-0042/ANN-1` on a
document, `topic:<topic_id>/ANN-3` when it has no document (its topic scope).
The number is a per-scope local counter; the bare legacy id (`ANN-0171`) is
the internal key and still resolves. Overview pages (plan, evidence, result,
analysis) follow the same rule: they are registered as documents and their
current body version is recorded on write — an annotation created from the
page (`methodology doc annotate`, publish-on-save) or an explicit
`methodology doc record` — never by reading. Agents read their annotations
with `methodology doc show <ref> --annotations`; `decide` is refused there.

Each annotation carries a **category** that says what it asks of the agent:
`read` (default: read it), `dispatch` (its body is work for the agent),
`revise` (revise this document), or `note` (the user's own note). The category
never changes after publishing.

When the user publishes their annotations, the page counts them by category and
publishes **one batch per category present**, with that category's fixed action:

| Category | Action key | What it asks the agent to deliver |
| --- | --- | --- |
| `read` | `category:read` | reading it; acknowledge with `batch deliver BAT --ack --note` |
| `dispatch` | `category:dispatch` | the work the annotation describes: a version, a new document or records |
| `revise` | `category:revise` | a new version of the same document |
| `note` | `category:note` | nothing: keep the user's notes, deliver nothing |

The category action keys are reserved and fixed in code; the publish dialog's
options are separate data for batches instructed with one of them.

- The chosen option, with the user's words, becomes the batch's **instruction**
  (`BAT-0001`). `research` and `free` remain available to `batch instruct` for a
  batch that arrived without an instruction.
- The options are the project's own data: `methodology batch-actions list`
  prints them, `batch-actions set` (a user act) changes the labels, order or
  whether an option needs text, and `batch-actions set` is refused with
  `BATCH_ACTION_IN_USE` while instructed batches still use an option. Changing
  an option never changes what a category authorizes.
- A batch published before the dialog existed is history
  (`BATCH_HISTORICAL`): it asks for nothing, and its `category` is `null` so the
  page shows the saved option label.
- A batch published with no instruction is listed as `uninstructed`; the agent
  asks the user and records the answer with `batch instruct BAT-0001 --action
  rewrite --instruction "…"`. Delivering before that is refused
  (`BATCH_UNINSTRUCTED`).

```bash
expnote methodology inbox --project ppo            # open instructions, uninstructed batches
expnote methodology batch instruct BAT-0002 --project ppo --agent analyst-model \
  --action rewrite --quote "Rewrite it for both arms." --apply
expnote methodology batch deliver BAT-0002 --project ppo --agent analyst-model \
  --records DOC-0001 --note "Rewritten in v2." --apply
```

## Rounds

A round groups the work done between two user checkpoints on a topic.

```bash
expnote methodology round open --project ppo --topic 20260105_trpo-to-ppo \
  --note "Baseline comparison"
expnote methodology round list --project ppo
expnote methodology round close --project ppo --agent analyst-model \
  --quote "Close this round; both arms go into one plan." --apply
```

- Opening a round records its mode and note; a document created without
  `--round` lands in the open one.
- Closing a round **requires the user's words** (exit 7 without them: after
  adoption the code is `USER_WORDS_REQUIRED`). The close is stored as the user's
  words, with who said it and when.
- After the close commits, expnote writes the export bundle. If the export
  directory is unset or the write fails, the close still stands and you get
  `EXPORT_DIR_UNSET` or `EXPORT_FAILED` as a warning — a failed export never
  undoes a decision.
- `methodology summary` scaffolds and checks the round's summary note.

## The export bundle

`methodology export-dir --set DIR --apply` chooses a directory **outside** the
research folder (and outside expnote's own homes; `USAGE_PATH_PROTECTED` refuses those,
even with `--force`). The bundle is written there after every round close and on
demand:

```text
DIR/
├── MANIFEST.json                       # schema version, counts, sha256 of every file
├── METHODOLOGY.md                      # a readable rendering of the store
├── records.jsonl
├── topics/<topic>/<NN>_<slug>.md       # the exported documents
├── topics/<topic>/versions/<NN>_<slug>.v<k>.md
├── topics/<topic>/annotations.jsonl
└── archive/archive.jsonl
```

- `methodology export --apply` writes the whole bundle; `export --topic R
  --dest DIR` is the older form that exports one round's documents.
- `methodology restore-export DIR --apply` verifies the manifest and every
  checksum first, then loads the bundle into an **empty** store
  (`RESTORE_NEEDS_BUNDLE` if the store already holds records).
- expnote never commits anything. The bundle is written so that *you* can commit
  it, diff it, or copy it to a backup.

`METHODOLOGY.md` renders the records in a fixed order: Rulings, Decisions by
state (open, under review, decided by the user, migrated, agent-default,
superseded, withdrawn), Questions, Risks, agreements, glossary, then the plans
with their links. Quoted text under a record is the user's words as the store
keeps them.

## Promoting a round into the research folder

`methodology promote` copies a closed round's summary and records into the research folder
as ordinary notes. It is a **user** act: an interactive terminal or the Web UI,
never an agent, and never something an agent may work around. If you want the
round in the research folder, run it yourself; if you want the bundle, `export` is enough
and needs no user act.

## Next

- {doc}`methodology-records` — the records a document is raised from and linked
  to.
- {doc}`authorship` — why the publish dialog's choice is the user's act.
- {doc}`../guides/web-ui-research` — the document page, annotation flow and
  methodology page.
