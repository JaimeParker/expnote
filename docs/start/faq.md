(en-faq)=

# FAQ

## Do I need Obsidian?

No. The research folder (`vault`) is an ordinary plain local folder of
Markdown files with YAML front matter; any editor works. `expnote project init`
accepts any plain local directory, with or without `--vault-root`, and expnote
requires no Obsidian plugin and no `.obsidian/` folder. expnote never modifies
`.obsidian/` or its settings; it only checks whether it exists to find a vault
root during optional vault discovery (`project init`), and a legacy migration
backup includes a read-only copy of it. Use Obsidian if you like the
note-taking side (links, graph, mobile capture); expnote's guarantees do not
depend on it.

There is no generic external-channel importer, and there is no fragile two-way
sync:

- **Methodology discussions and documents live directly in SQLite**
  (`annotations.sqlite`, stored document text). Review natively in the Web UI,
  or simply tell the agent your feedback or decision in the terminal so the
  agent records your exact words via `--quote` / `--choice` on supported
  commands. `methodology doc import-comments` only imports explicit
  `by user:` passages from a Markdown copy.
- **Authored research-loop notes** (`PLAN-*`, `exec--*`, `EV--*`, `RES--*`) are
  saved as ordinary Markdown files in the local project directory. expnote
  reads and indexes them by path — convenient for Obsidian or Obsidian MCP
  users if they choose them.
- **One source of truth per fact**: its SQLite row or its Markdown file, never
  both. Editing a file on disk does not create a new document version or
  feedback item, and publishing does not create a document file unless you
  explicitly export it (`doc export`, `methodology export`) or run the
  user-only `methodology promote`.

## Can I use expnote for runs only, with no research project?

Yes, and it is a supported setup, not a cut-down one. `expnote init --workspace
my-runs` plus `run`, `benchmark` and `web` give the full run registry and the
runs/benchmarks UI. Nothing in that path reads the vault or the methodology
store.

## Do I need the Web UI?

No. Every page is a view over the same store, and every write has a command:
`expnote web` is convenient for browsing and for the acts that are easier to
click (answering a Decision, choosing what an annotation batch means), but
`expnote run query`, `methodology show`, `methodology decision answer` and the
rest do the same work from a terminal.

## Where is my data?

Under the two expnote homes and your own vault folder:

| What | Path |
| --- | --- |
| workspace registry, project registry | `~/.config/expnote/config.toml`, `~/.config/expnote/projects.toml` |
| run registry and its audit log | `~/.local/share/expnote/workspaces/<name>/` |
| methodology store, decision store, audit log | `~/.local/share/expnote/research/projects/<project>/` |
| notes you author | the vault folder you chose |

`EXPNOTE_CONFIG_HOME` and `EXPNOTE_DATA_HOME` move the first two groups. For
backups, see {doc}`../guides/backup-and-restore`.

## Nothing was written. Why?

Because expnote previews writes by default. A command without `--apply` is a dry
run: it prints the JSON envelope with `"applied": false` and exits 4. Add
`--apply` to write.

## What do the exit codes mean?

| Code | Meaning |
| --- | --- |
| 0 | success (including "checks found no failures") |
| 1 | checks found a FAIL |
| 2 | usage error: a bad option, a refused actor, a malformed input file |
| 3 | not found: an unknown id, project or file |
| 4 | dry run with pending changes |
| 5 | conflict or refusal: a gate, a stale page, an archived record |
| 6 | environment: a missing dependency, a locked database, a bad path |
| 7 | the user's words are missing or do not match the act |

The envelope's `error.code` names the specific case (`LOOP.PLAN_UNLINKED`,
`USER_WORDS_REQUIRED`, `PAGE_STALE`, …). {doc}`../reference/errors-and-exit-codes`
lists them with their remediations.

## Why does the command want a `--quote`?

Because some acts belong to the user, and expnote will not let an agent invent
the user's intent. Answering a Decision, approving a Ruling text, agreeing a
term, dropping a Question, closing a round and adopting the model all take the
user's words verbatim: `--quote '<the user's sentence>'`, `--choice '<dialog
JSON>'` or `--choice-file FILE`. Without one of them the command is refused with
`USER_WORDS_REQUIRED` (exit 7) and nothing is written.

## How does an agent prove who it is?

`--agent <model>` on each write, or `EXPNOTE_ACTOR=agent:<model>` for a session.
The names `user`, `web` and `system` are reserved and refused with
`USAGE_BAD_ACTOR`; a bare model name without `agent:` is accepted on the command
line and normalized. See {doc}`../concepts/authorship`.

## There are two document commands. Which one?

They belong to different stores:

- `expnote doc add` / `expnote doc update` — **analysis documents** in the run
  registry workspace: cross-run write-ups with charts, browsed at `/`.
- `expnote methodology doc new` / `doc publish` — **methodology documents** in a
  project's store: numbered `DOC-` versions with rounds and annotation batches,
  browsed at `/research/`.

A README-style experiment log usually wants the first; a research summary that
the user annotates wants the second.

## Does publishing a document write a file?

No. Publishing (`methodology doc new` / `doc publish` / `publish`) stores the
document body in SQLite (`annotations.sqlite`, `doc_texts`) and creates no
Markdown document file on disk; the SQLite store, audit log `events.jsonl`, and
derived backups such as `ops/annotations.jsonl` update normally, and readable
Markdown files are written only by explicit export or user-only `promote`.
Where an explicit export lands depends on the command: `doc export DOC`
defaults to the tracked document path (which can be inside the local research
folder, or `--dest` outside protected roots); `methodology export` writes a
standalone bundle outside protected roots; user-only `promote` copies a settled
round into the research folder. A file you edit on disk does not become a new
version or feedback.

## Where do feedback and the research-loop notes live?

The full plain-folder, Obsidian and no-importer explanation is under **Do I
need Obsidian?** above: Methodology discussions and documents live in SQLite
(`annotations.sqlite`), while authored research-loop notes (`PLAN-*`,
`exec--*`, `EV--*`, `RES--*`) are ordinary Markdown files in the local project
folder indexed by path. There is no generic external-channel importer; feedback
arrives through the Web UI or the agent recording your exact words.

## Is `expnote discuss` still supported?

Yes. `expnote methodology` and `expnote discuss` are the same command group
registered twice; every old `expnote discuss ...` line still parses and the JSON
`command` field names the spelling you used. New work should use `methodology`.

## Does expnote call the network or git?

No. expnote never runs `git` and makes no network call of its own. The single
exception is opt-in: `expnote sync wandb-status` fetches the state of runs whose
metadata has a `wandb_url`, and only when you run it.

## Can several machines share a project?

A store is local and single-writer: one process at a time, guarded by a lock —
`SQLITE_BUSY` (exit 6) means someone else has it. Moving between machines is
explicit:

- `expnote workspace pack ARCHIVE` and `expnote workspace unpack ARCHIVE` for a
  run workspace, with local paths rewritten on unpack.
- `methodology export --apply` writes a complete bundle (manifest, checksums,
  records, documents, annotations, archive); `methodology restore-export DIR
  --apply` restores it into an empty store.
- The vault is a normal folder, so any file-sync or version control you already
  trust applies to it. expnote will not do it for you.

## What happens when I upgrade?

The schema migrates itself, in place, under the project write lock, the first
time a command opens an older store. It writes a `annotations.sqlite.vN.bak`
copy beside the store, emits one `STORE_MIGRATED` warning per step, and adds an
audit line. Read-only commands such as `methodology check` preview without
migrating. Old notes and old ids keep working; the old discussion model keeps
working until you run `methodology adopt`.

## How do I delete something?

- Runs, topics, artifacts: `expnote run delete` sets a deletion timestamp. The
  record disappears from list, query, benchmark and projection output, and the
  row stays for the audit trail.
- Methodology records: `finding retract`, `decision withdraw`, `ruling retire`
  or `question drop`. Links are never deleted, only marked removed, so the
  history stays readable.
- Documents: versions are immutable. Publish a new version instead of editing
  an old one.
- A whole sample or workspace: `expnote demo remove`, or delete the workspace
  directory and re-run `expnote init`.

## Is anything sent anywhere?

No. expnote is local-first: the stores are SQLite files in your home directory,
the Web UI binds `127.0.0.1` by default, and the vault is your folder. Nothing
is uploaded, and no telemetry is collected.

## Where do I report a bug or ask for a feature?

The repository is at <https://github.com/JaimeParker/expnote>; open an issue with
the command you ran, the exit code, and the `--json` envelope if you can. The
envelope is stable precisely so that a report fits in one paste.
