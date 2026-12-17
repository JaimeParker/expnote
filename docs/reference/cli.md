(en-reference-cli)=

# Command reference

Every command in the `expnote` CLI, grouped by the capability layer it belongs to.
`expnote methodology` and `expnote discuss` are the same Typer app registered
twice: every `expnote discuss ...` line still parses, the JSON envelope's
`command` field names the group you actually invoked, and only `methodology`
appears in `--help`.

These options recur and are not repeated per command:

| Option | Layers | Meaning |
|---|---|---|
| `--project <id>` | 2, 3, 5, 6 | the project to act on; omitted, the active project is used |
| `--json` | all | print the JSON envelope instead of the human rendering |
| `--apply` | 2, 3, 5, 6 | write the change; without it the command previews and exits `4` |
| `--agent <model>` | 2 | the acting agent, stored as `agent:<model>`; `$EXPNOTE_ACTOR` is the fallback |

Layer 1 selects its target with `--workspace`/`--workspace-dir` instead of
`--project`, and Layer 3 writes take `--authorization "<the user's words>"` where
an act is the user's alone (for example `plan close` and `res review`).

In Layer 2 a user act takes exactly one of `--quote "<the user's sentence,
verbatim>"`, `--choice "<terminal dialog JSON>"` or `--choice-file FILE`; none of
the three is `USER_WORDS_REQUIRED` (exit `7`). See {doc}`JSON envelope <json-envelope>` and
{doc}`Errors and exit codes <errors-and-exit-codes>`.

(en-cli-layer-1)=

## Layer 1 — Run registry and benchmarks

SQLite is the source of truth for topics, runs, artifacts, analysis documents,
collections and benchmarks. All Layer 1 commands take `--workspace <name>` or
`--workspace-dir <path>` instead of `--project`.

| Command | Purpose |
|---|---|
| `expnote init` | create the workspace store (`expnote.sqlite`, `events.jsonl`, `config.toml`) |
| `expnote validate` | read-only counts, stale `running` runs (`--stale-running-days`, default `2`) and missing metadata |
| `expnote workspace use <name>` / `list` | switch or list registered workspaces |
| `expnote topic add TITLE` / `list` / `update` / `delete` | topics; `add` takes `--collection-id` (default `default`), `--summary` and `--template ID`; `update` takes `--template ID` or `--clear-template` |
| `expnote topic set-schema` / `schema` / `history` | the topic's metadata schema and its history |
| `expnote run add` / `create` | record a run: `--run-id`, `--topic` or `--topic-id`, `--purpose`, `--relation`, `--result`, `--analysis` or `--analysis-file`, `--status` (default `running`), `--meta key=value`, `--meta-json key=json`, `--from RUN_ID` |
| `expnote run list` / `status` / `show` / `query` / `stats` / `diff` | read runs |
| `expnote run update` / `refresh` / `rename` / `delete` | change runs; `rename` rewrites foreign keys, literal id mentions and notes |
| `expnote relation add` / `delete` | relations between runs |
| `expnote artifact add` / `list` / `delete` | run artifacts; `add` takes `--kind`, `--note`, `--hash` (record SHA-256 and size of the local file without copying it), `--sha256 HEX` and `--meta-json OBJECT` |
| `expnote artifact verify RUN_ID [--artifact-id ID]` | read-only: each artifact is `ok`, `missing`, `changed`, `no-hash`, `remote` or `unsupported` |
| `expnote run-template list` / `show ID` / `validate [PATH]` | read-only: the templates that resolve (built-in, user, project), one resolved template, or the load problems of every file or of one file (exit 1 on errors) |
| `expnote rig add` / `revise` / `list` / `show` / `history` / `diff` / `delete` | the versioned setup record; every revision is immutable; `run add` and `run update` take `--rig ID[@REV]` |
| `expnote run-media roots` / `add-root PATH` / `remove-root PATH` | user-level folders the Web UI may serve registered images, videos and PDFs from; audit events go to the config home's `events.jsonl` |
| `expnote doc add` / `show` / `list` / `update` / `link` / `unlink` / `delete` | analysis documents; bodies may hold `{{ chart:<id> }}` for Web-only charts under `doc-assets/<doc_id>/charts.*` |
| `expnote collection add` / `list` / `show` / `update` / `delete`, `collection topic add` / `list` | collection records and their topics |
| `expnote benchmark add` / `list` / `show` / `update` / `delete` / `link` / `unlink` / `matrix` | benchmark matrices |
| `expnote benchmark task add` / `list` / `delete`, `benchmark algo add` / `list` / `delete` | a benchmark's axes |
| `expnote markdown sync`, `markdown table add` / `remove` / `update` / `list` / `sections` / `add-topic` / `diff` / `sync` | existing Markdown projections; managed cells only inside `expnote:collection-table` markers under a `##` heading |
| `expnote sync markdown` / `all` / `wandb-status` | legacy projection refresh and W&B status refresh |
| `expnote import rlgarden` | import external metadata through an adapter |

(en-cli-layer-2)=

## Layer 2 — Methodology records, documents and batches

The methodology store holds Rulings, Decisions, Questions, Findings, Risks, source
references, links, working agreements, glossary terms, plan links, batches,
documents and annotations. Every write previews on an in-memory copy of the store
and exits `4` with `"applied": false` unless `--apply` is given. Fields are in
{doc}`JSON envelope <json-envelope>`; the store is in
{doc}`Storage layout <storage-layout>`.

### Reading

| Command | Output |
|---|---|
| `methodology status` | adoption details and counts per record kind, plus `requestedPlans` (user-requested plans no record links yet) |
| `methodology queue` | waiting Blueprint proposals and Ruling texts, open Decisions and Decisions under review (`{count, blueprintProposals, rulingTexts, openDecisions, reviewDecisions, items}`); also in `next --owner user` |
| `methodology inbox [--since N] [--full]` | what waits at the start of a turn, in the slim shape: the user's open asks (`asks`), open batch instructions (each with its `request` or `action`, any `instruction` the user wrote, and the exact command that closes it), `uninstructed` batches, user answers since the cursor, review items, and the user's Blueprint comments (`blueprintComments`); `--full` gives every field of each batch and ask |
| `methodology decisions [--status --decided-by --doc --section --fields]` | rich Decision cards: status, decider, chosen option, options, standing, review marks, `willSupersede`, words, sources, findings, plans, raisedIn, dependsOn, supersedes, topic; `--doc`/`--section` filter by citing document/section |
| `methodology questions [--status --doc --section --fields]`, `risks [--status --fields]`, `agreements [--all --fields]` | the remaining record kinds as rich cards (findings/sources, raisedIn, the user's words) |
| `revision <sha>` | a published revision's `{sha, title, text, files}` by hash |
| `template list`, `template show <kind>` | the template catalog (the Web UI's templates) |
| `note show <stem> [--include-body]` | a note's outline, backlinks, history, `sourceChanged` and `pendingPublication` |
| `methodology ruling list [--all]` | Rulings in force and their pending texts |
| `methodology glossary list [--topic --project-wide --all --format]` | glossary terms |
| `methodology source list <id> [--all]` | a record's sources with their last check state |
| `methodology batch-actions list [--all]` | the publish dialog's options (the reserved `category:read`, `category:dispatch`, `category:revise`, `category:note` and publish `request` actions are fixed in code and never listed) |
| `methodology reply <address> --body-file F [--status answered\|settled]` | reply to a published annotation with Markdown and LaTeX (append-only); an ask (`ask: true`, asked while reading) defaults to `answered` and leaves `asks`; `--status settled` settles it, and a `read` batch closes when all its annotations are settled |
| `methodology show <id> [--version --lines --record]` | any record; old ids and `DOC-` ids work on an adopted project; a document's record view adds `records` (section-anchored Decisions/Questions citing it), topic/document/annotation adds `raised`, an annotation adds `replies` |
| `methodology trace <DSN> [--depth N]` | a Decision's words, sources, Findings for and against, plans that test it, dependents |
| `methodology map [--topic --since-round --format json\|mermaid --with-sources --all]` | the mind map from live links; `--topic`/`--since-round` gives the archived topic map |
| `methodology check [--apply]` | structure and source checks, exit `1` on a `FAIL` |

### Rulings

```bash
# the agent proposes; the user's approval of that exact text puts it in force
expnote methodology ruling propose --set subject --title "…" --text-file ruling.md --topic <topic> --apply --agent <model>
expnote methodology ruling amend RUL-0001 --text-file ruling.md --reason "…" --apply --agent <model>
expnote methodology ruling retire RUL-0001 --reason "…" --apply --agent <model>
expnote methodology ruling withdraw RUL-0001 --apply --agent <model>
# the user's acts
expnote methodology ruling approve RUL-0001 --text-id 2 --quote "<the user's words>" --apply --agent <model>
expnote methodology ruling reject RUL-0001 --text-id 2 --quote "<the user's words>" --apply --agent <model>
```

`--set` is one of `subject`, `constraints`, `main-line`, `evaluation`. The soft
limit in force is 15 per set (`METHOD.RULING_SOFT_LIMIT`, a `WARN`).

### Decisions

```bash
expnote methodology decision new --title "…" --question "…" --option a="text" --option b="text" --apply --agent <model>
expnote methodology decision default DSN-0001 --option a --method-ref "…" --reasons "…" --apply --agent <model>
expnote methodology decision flag DSN-0001 --reason "…" --source FND-0002 --apply --agent <model>
expnote methodology decision keep DSN-0001 --reasons "…" --apply --agent <model>
expnote methodology decision change DSN-0001 --option b --reasons "…" --apply --agent <model>
expnote methodology decision option-add DSN-0001 --option c="text" --apply --agent <model>
# the user's acts
expnote methodology decision answer DSN-0001 --option b --quote "<the user's words>" --apply --agent <model>
expnote methodology decision reopen DSN-0001 --quote "<the user's words>" --apply --agent <model>
expnote methodology decision withdraw DSN-0001 --reason "…" --apply --agent <model>
```

`decision new` needs at least two options (`DECISION_OPTIONS`) unless
`--allow-single`. `decision answer` accepts a `DSN-` id and, before adoption, an
old `DQ-` id.

### Methodology Blueprint

```bash
expnote methodology blueprint show [--version N] [--format markdown|json] [--json]
expnote methodology blueprint export-template [--proposal] [--out FILE] [--json]
expnote methodology blueprint propose FILE [--reason "…"] [--apply] --agent <model> [--json]
expnote methodology blueprint diff [--from V] [--to V] [--json]
expnote methodology blueprint approve --revision N (--quote "…" | --choice J | --choice-file F) [--apply] --agent <model>
expnote methodology blueprint reject --revision N (--quote "…" | --choice J | --choice-file F) [--apply] --agent <model>
expnote methodology decision new … [--step STEP_KEY]
expnote methodology question new … [--step STEP_KEY]
expnote methodology risk add … [--step STEP_KEY]
```

The Blueprint is the project's ordered, user-approved pipeline of steps in a
small phases × parts grid, each step pointing at the live Rulings, Decisions,
Questions and Risks behind it. Step states (`settled`, `settled_unconfirmed`,
`only_in_document`, `open`, `under_review`, `in_conflict`, `missing`,
`postponed`) are computed on every read and never stored; approved versions are
immutable snapshots, and at most one proposal waits for the user at a time.
`show` renders the current approved version (or the waiting proposal, or a
historical approved `--version N`; `--json` carries each step's optional
`shortLabel` and, per phase under `flow`, the steps carried over from an
earlier phase with their states; the Markdown form follows the Web UI's flow
view). A step has an optional one-line `short_label` (at most 40 characters) in
the proposal file, the template and the diff. `export-template` writes valid YAML for the
current version (`--proposal` for the waiting one) to stdout or `--out FILE`,
omitting any withdrawn or otherwise terminal records so the file can be proposed
unchanged and reporting omitted records (`omittedRecords` /
`BLUEPRINT_TEMPLATE_OMITTED_RECORDS`). `propose` validates the YAML file and
prints a short step-by-step semantic diff (pass `--json` for JSON), exiting `4`
without `--apply`; with `--apply` it creates the waiting proposal. `diff`
compares two versions (`V` is an approved version number, `current` or
`proposal`; default is previous approved -> current approved). `approve` and
`reject` are the user's acts: they require `--revision N` matching the waiting
proposal's exact id (`proposal.seq`; refused with `BLUEPRINT_NOT_PROPOSED`
if another proposal replaced it) and the user's own words (`USER_WORDS_REQUIRED`,
exit `7`; with `--choice`, the act must be `approve_blueprint` or
`reject_blueprint` and the dialog must name that exact revision). Approval
assigns the next sequential approved version and never edits another record.
`--step` on `decision new`, `question new` and `risk add` stores a non-mutating
hint (`blueprint_step_hints`): the record stays unplaced and shows on that step
as `newRecords` until a later approved proposal places it.

`methodology inbox` lists the user's comments on Blueprint steps and records
under `blueprintComments` after `--since` (not repeated in `answers`).
`methodology turn check` reports stale step text, unplaced live records and a
waiting proposal in `blueprintWarnings` (`BLUEPRINT_STEP_TEXT_STALE`,
`BLUEPRINT_UNPLACED_RECORDS`, `BLUEPRINT_PROPOSAL_WAITING`); these are
non-blocking and never make `turn check` exit `1`, and a project with no
Blueprint gets none. `METHODOLOGY.md` in the export bundle renders the approved
Blueprint as its first section, before the Rulings; all Blueprint versions,
comments and hints travel in `records.jsonl` and restore byte-identically.

### Questions, Findings, Risks, sources and links

```bash
expnote methodology question new --text "…" --apply --agent <model>
expnote methodology question answer QST-0001 --answer "…" --finding FND-0001 --apply --agent <model>
expnote methodology question convert QST-0001 --to DSN --apply --agent <model>
expnote methodology question drop QST-0001 --quote "<the user's words>" --apply --agent <model>

expnote methodology finding add --plan PLAN-1 --statement "…" --grade toy --source '{"kind": "markdown", "target": "/abs/note.md"}' --supports DSN-0001 --apply --agent <model>
expnote methodology finding no-consequence FND-0001 --reason "…" --apply --agent <model>
expnote methodology finding retract FND-0001 --reason "…" --superseded-by FND-0002 --apply --agent <model>

expnote methodology risk add --statement "…" --fallback "…" --depends-on DSN-0001 --apply --agent <model>
expnote methodology risk set RSK-0001 --status open --note "…" --apply --agent <model>

expnote methodology source add FND-0001 --kind document --target DOC-0001 --version 2 --apply --agent <model>
expnote methodology source refresh 1 --apply --agent <model>
expnote methodology source remove 1 --reason "…" --apply --agent <model>

expnote methodology link add FND-0001 supports DSN-0001 --note "…" --apply --agent <model>
expnote methodology link remove FND-0001 supports DSN-0001 --reason "…" --apply --agent <model>
```

`--grade` is one of `real-training`, `toy`, `derivation`, `literature`.
`question answer` needs a recorded `supports` or `contradicts` Finding
(`QUESTION_NEEDS_FINDING`). Relations are `supports`, `contradicts`, `tests`,
`produced`, `supersedes`, `depends-on`, `raised-in`; links are never deleted, only
marked removed. The `--source` JSON schema is in
{ref}`en-cli-source-json`.

### Agreements and glossary terms

```bash
expnote methodology agreement propose --text "…" --apply --agent <model>
expnote methodology agreement add --text "…" --quote "<the user's words>" --apply --agent <model>
expnote methodology agreement approve WA-0001 --expected-text "…" --quote "<the user's words>" --apply --agent <model>
expnote methodology agreement retire WA-0001 --quote "<the user's words>" --apply --agent <model>
expnote methodology glossary agree TERM-0001 --expected-version 1 --quote "<the user's words>" --apply --agent <model>
expnote methodology glossary retire TERM-0001 --quote "<the user's words>" --apply --agent <model>
```

A proposal is not in force; only the user's agreement is. Retiring a proposed term
rejects it.

### Documents

A document's text lives in the store: `methodology doc new` / `doc publish` /
`publish` store the body in `annotations.sqlite` (`doc_texts`) and create no
Markdown document file on disk. The SQLite store, audit log `events.jsonl`, and
derived backups such as `ops/annotations.jsonl` update normally; readable
Markdown files are written only by explicit `doc export`, `methodology
export`, or user-only `promote`.

```bash
expnote methodology doc new --from draft.md --kind report --slug warmup --title "…" --topic <topic> --apply --agent <model>
expnote methodology doc publish DOC-0001 --from draft-v2.md --note "…" --apply --agent <model>
expnote methodology doc show DOC-0001 [--version 2 --lines]
expnote methodology doc show DOC-0001 --annotations [--all-versions] --json
expnote methodology doc versions DOC-0001
expnote methodology doc diff DOC-0001 --from 1 --to 2
expnote methodology doc export DOC-0001 --dest /abs/path/out.md --apply --agent <model>
expnote methodology doc import-comments DOC-0001 --from commented.md --apply --agent <model>
expnote methodology doc write-revisions --apply --agent <model>
expnote methodology versions DOC-0001
expnote methodology diff DOC-0001 --from 1 --to 2
expnote methodology publish <tracked path> --from draft.md --apply --agent <model>
```

`--kind` is `summary`, `report` or `note`. Number and path are assigned;
`VER_-` / `DOC-` ids are stable. `doc write-revisions` writes `revisions/<sha>.md`
for stored texts that lack one (`DOC_TEXTS_MISSING` blocks old code from reading
them otherwise).

### Topics, rounds and turn hygiene

```bash
expnote methodology topic new 20260101_warmup --title "…" --apply
expnote methodology topic list
expnote methodology topic show <topic>
expnote methodology round list
expnote methodology round open <topic> --mode documents --apply
expnote methodology round close <topic> --quote "<the user's words>" --apply --agent <model>
expnote methodology read --json
expnote methodology brief <topic> --body-file brief.md --apply --agent <model>
expnote methodology turn check --json
expnote methodology find "<words>"
expnote methodology signatures [--set "…"] --apply
expnote methodology root [--set /abs/path --move] [--clear] --apply
expnote methodology promote --round N --apply
```

`promote --apply` is the user's act: it runs only in an interactive terminal or
through the Web UI. `round close` writes the export bundle afterwards; an unset
destination is `WARN EXPORT_DIR_UNSET` and an unwritable one is `WARN
EXPORT_FAILED`, and the close stands either way.

`methodology turn check` carries the Blueprint's non-blocking warnings in
`blueprintWarnings` alongside its blocking `findings`; they never affect the
`clean` flag or exit status.

### Batches and the publish dialog

```bash
expnote methodology batch instruct BAT-0001 --action rewrite --instruction "…" --apply --agent <model>
expnote methodology batch deliver BAT-0001 --records DOC-0001 --note "…" --apply --agent <model>
expnote methodology batch deliver BAT-0001 --ack --note "read both comments" --apply --agent <model>
expnote methodology reply DOC-0042/ANN-1 --body-file reply.md --status settled --apply --agent <model>
expnote methodology doc publish DOC-0002 --from draft-v3.md --for-batch BAT-0001 --apply --agent <model>
expnote methodology batch-actions set rewrite --label "Rewrite this version" --delivers version --needs-text --ordinal 1 --apply --agent <model>
```

On the page a batch is published with a **request**: `POST
…/batches/{id}/publish` with `{expectedVersion, request: {rewrite, research,
note}, counts: {send: 3, notes: 1}}` answers `{batches: [...], settled: [...]}`.
The `send` drafts (every category but `note`) become **one** published batch
instructed with the reserved `request:send` action; its `batch_view.request` is
`{rewrite, research, note}` (the note trimmed) and its `category` is `null`. It
accepts any delivery — a version (`doc publish --for-batch`), a new document
(`doc new --for-batch`), records (`batch deliver --records`) or an
acknowledgement (`batch deliver --ack --note`) — so ticking neither box means
"just read these". The `note` drafts become a batch closed at once as the user's
notes (only that batch when there are no send drafts, and then the request may
not ask anything: `rewrite`, `research` or a non-empty note with no send draft is
`USAGE_BAD_OPTION`, 422). Stale counts are refused
(`BATCH_DRAFTS_CHANGED`; an edit that leaves the counts unchanged is
`CONFLICT`). The page still publishes with `{action, shownActions}` and, from an
older page, `{expectedVersion, byCategory: true, counts: {"read": 2, "revise":
1}}` (one batch per category present).

Each category, like the request, has a fixed action stored under a reserved key
that the dialog never lists: `read` → `category:read` (acknowledged with `batch
deliver --ack`), `dispatch` → `category:dispatch` (any delivery), `revise` →
`category:revise` (a new version), `note` → `category:note` (nothing waits;
closes at publishing). Renaming or changing what a dialog option delivers
affects only batches instructed with that option; it never changes what a
category or a request authorizes. The editable options keep their defaults:
`rewrite` (a new version), `research` (a new document), `free` (one sentence,
any delivery) and `record-only` (nothing waits); the legacy entry points (`batch
instruct`, the `{action, shownActions}` publish and `batch-actions set`) refuse a
reserved key (`category:*`, `request:send`) as an unknown action
(`BATCH_ACTION_UNKNOWN`). `batch_view.category` is `null` for a batch published
with one of these options or with a request (the page shows that option's saved
label).

An **ask** is a question the user asks while reading:
`POST …/docs/{doc}/asks` with `{expectedSha256, anchor, body}` (`versionSeq`,
the stored version asked on, is optional: it pins the ask when the same text is
stored more than once, and a number that is not that text's version is
`CONFLICT`) publishes one
annotation at once (`ask: true`, kind `comment`, status `open`, no batch), on any
version the page can annotate. `methodology inbox` lists the ones awaiting the
agent under `asks`, `doc show DOC --annotations` lists every non-archived ask on
the shown version apart (whatever its status; other versions need
`--all-versions`), and `methodology reply`
answers one (defaulting to `--status answered`) so it leaves that list until the
user replies again.

### Adopting and loading a model

```bash
expnote methodology adopt --quote "<the user's words>" --apply --agent <model>
expnote methodology load file.yaml --apply --agent <model>
```

`adopt` is the one-time, project-wide switch that archives the old records and
becomes read-only. It refuses a second run (`ALREADY_ADOPTED`) and writes a
backup under `backups/adopt-<UTC>/` inside the project's state directory before
the transaction. `load` needs an adopted project (`NOT_ADOPTED`), and a second
`load` on a store that already holds one is `LOAD_ALREADY_DONE`.

### Old-surface commands

`read`, `ack`, `relay`, `respond`, `publish`, `rulings`, `consensus`, `signatures`,
`root`, `promote`, `brief`, `turn check`, `import`, `export-store`,
`restore-store`, `topic …`, `round …`, `summary …`, `diagram …`, `main …`,
`roadmap …`, `review …` and `decision add|rule|answer|reopen|withdraw` exist from
the older model. Most keep working on a project that has not been adopted and
become `RETIRED_COMMAND` afterwards; see
{ref}`en-cli-retired`.

(en-cli-layer-3)=

## Layer 3 — Plan loop, decisions, deviations, TODOs

Source of truth by record family: plans, exec plans, evidence and results are
authored local Markdown files in the research folder (read and indexed by
path, Obsidian optional); methodology documents and records live in
`annotations.sqlite`; execution decisions live in `decisions.sqlite`, with a
derived `ops/decisions.jsonl` backup. These commands keep
the `--apply` / exit `4` contract.

| Group | Commands |
|---|---|
| `expnote plan` | `list`, `next-id`, `show`, `bundle`, `submit`, `checklist`, `condition`, `advance`, `close`, `withdraw`, `reopen`, `adopt` |
| `expnote decision` | `list`, `show`, `new`, `set`, `export`, `restore`, `migrate-scopes` |
| `expnote exec` | `list`, `show`, `freeze`, `advance` |
| `expnote ev` | `list`, `publish`, `register`, `split`, `label show` / `label set` / `label commit` |
| `expnote res` | `list`, `publish`, `submit`, `review` |
| `expnote deviation` | `list`, `show`, `add`, `close` |
| `expnote todo` | `list`, `add`, `edit`, `done`, `drop`, `migrate`, `export`, `restore` |
| `expnote new` | `plan`, `exec`, `ev`, `res`, `decision`, `profile` |

```bash
expnote plan bundle PLAN-1 --json
expnote plan advance PLAN-1 --to running --apply
expnote plan close PLAN-1 --authorization "<the user's words>" --apply
expnote res submit RES-1 --deviation-impact none --apply
expnote res review RES-1 --verdict pass --authorization "<the user's words>" --apply
expnote todo add "…" --owner agent --apply
expnote todo done T-0001 --apply
```

`plan submit` and `plan advance --to approved` refuse a non-exempt plan with no
valid link (`LOOP.PLAN_UNLINKED`, exit `5`). A link comes from
`methodology plan link <plan> --tests DSN-… --prediction "…"` (the agent's
prediction) or `methodology plan request <plan> --quote|--choice` (the user's
request). `plan close` and `plan advance --to closed` refuse while a produced
Finding is unresolved (`LOOP.NO_FINDING`, `LOOP.FINDING_UNRESOLVED`); `--force`
does not skip that gate. A plan that existed at the v14 migration is exempt
(`PLAN_EXEMPT`).

`plan advance` exits `1` with `GATE_FAILED` and lists what is unmet.
`res review --verdict pass` writes review marks with author `system` and moves
linked Decisions from `decided` to `review`; a failure after the commit keeps the
result confirmed and warns `LOOP.REVIEW_MARK_MISSING`.

(en-cli-layer-4)=

## Layer 4 — Web UI and the built-in sample

```bash
expnote web [--workspace <name>] [--host 127.0.0.1] [--port 8765] [--open|--no-open] [--detach] [--restart] [--no-research] [--demo]
expnote demo init   [--dir PATH] [--json]
expnote demo reset  [--dir PATH] [--json]
expnote demo remove [--dir PATH] [--json]
expnote demo open   [--dir PATH] [--host 127.0.0.1] [--port 8765] [--open|--no-open]
```

`expnote web` serves the run registry at `/` and the research GUI at `/research/`.
`--demo` materializes the sample first and serves it.

`--detach` starts the server in the background and remembers its arguments per
port (in `<data home>/web-servers.json`). `--restart` stops the expnote server
on that port, if one is running, and starts a new detached one, reusing the
remembered host, workspace and `--no-research` unless they are given again.

The built-in sample is a synthetic TRPO-to-PPO project with a local Markdown
research folder, a run
workspace, a decision backup and a methodology bundle. It is written under the
data home (`<data home>/demos/trpo-to-ppo`) or under `--dir`, and registers
exactly one project and one workspace.

| Command | Effect |
|---|---|
| `demo init` | write the sample once and register it; an existing complete sample is reported with `alreadyInitialized: true` |
| `demo reset` | `remove`, then `init` again from the package assets |
| `demo remove` | delete the sample root, its project state directory and the workspace under the data home, then unregister both |
| `demo open` | `init` if needed, then serve the Web UI on it |

`demo` writes only inside the sample's own root and the expnote homes; it never
takes anything from a user's project, and it refuses a project id already
registered elsewhere (`PROJECT_ID_TAKEN`).

Page routes, hashes and the user's cards are described in
{doc}`Web UI: runs <../guides/web-ui-runs>` and
{doc}`Web UI: research <../guides/web-ui-research>`.

### Theme recovery

```bash
expnote theme reset [--json]
```

Settings > Theme keeps its state in the config home: `theme-config.json` (preset
and Light/Dark tokens) and `custom.css` (your own CSS, at most 64 KB).
`theme reset` writes the default `cockpit` preset with no tokens, turns custom CSS
off and empties it, and appends one `theme.reset` line to the config home's
`events.jsonl`. `--json` prints `{custom_css_enabled, had_custom_state, preset,
reset}`. When a theme makes the page unusable you can also open it with
`?safe_theme=1` or press `Alt+Shift+T`.

(en-cli-layer-5)=

## Layer 5 — Checks, guides and next steps

| Command | Purpose |
|---|---|
| `expnote check [--project --plan --level --code --compat vault-py --fields --no-refresh --json]` | read-only structure, source and loop checks; exit `1` on a `FAIL`, and `--compat vault-py` hides codes older tooling never printed |
| `expnote doctor [--fix-list --probe-sync --cleanup --apply --no-refresh]` | environment and hygiene checks; `--apply` deletes stale `.expnote.*.tmp` files |
| `expnote next [--owner agent\|user]` | ordered next steps with the exact command to run |
| `expnote guide [agent\|research\|methodology]` | the built-in guide text; the run-registry recipe is `agent`; `methodology` is the methodology/discussion agent guide (adoption boundary, `respond`/`load` schemas, user-words contract, link/source rules) |
| `expnote search QUERY [--type --plan --status --linked-to --backlinks-of --images --all-vault --decision-scope --fields --limit --cursor]` | trigram full-text search of the note index |
| `expnote reindex [--full]` | bring the note index up to date; it never touches the vault |

`check` reads the store as a read-only snapshot and never migrates it.

(en-cli-layer-6)=

## Layer 6 — Migration, layout, storage and packing

```bash
expnote project init --project-dir PATH --images-dir PATH [--id ID] [--vault-root PATH] [--name NAME] --apply
expnote project register|list|show|use|rebind
expnote project migrate-layout|restore-layout|results-in-vault|storage|restore-storage
expnote migrate backup|profile|plan|apply --step N|verify|cleanup
expnote workspace pack ARCHIVE_PATH
expnote workspace unpack ARCHIVE_PATH [--replace] [--no-obsidian]
```

`project init` binds a plain local Markdown research folder as a project (dry
run unless `--apply`; Obsidian is optional and no `.obsidian/` directory is
required). `--vault-root PATH` is optional: its default is the nearest
`.obsidian/` ancestor if one exists, otherwise `--project-dir` itself.
`migrate` is the one-shot vault migration: `backup`, `profile`, `plan`,
`apply --step 1..10`, `verify`, `cleanup`. `workspace pack` / `unpack` move a
run-registry state directory to another device and rewrite local path config.

Storage and backup of the methodology store:

```bash
expnote methodology export-dir [--set DIR] [--clear] --apply
expnote methodology export [--dest DIR --exported-at TS] --apply
expnote methodology export --topic <round> --dest DIR [--include-annotations --include-revisions --force] --apply
expnote methodology restore-export DIR --apply
expnote methodology export-store --apply
expnote methodology restore-store FILE --apply
```

`export` without `--topic` writes the complete bundle; `--topic` with `--dest` is
the old round export. `export-store` and `restore-store` carry the old discussion
tables only and restore with `WARN STORE_RESTORE_PARTIAL`; the complete backup is
the bundle plus `restore-export`. See
{doc}`Backup and restore <../guides/backup-and-restore>` and
{doc}`Upgrade and rollback <../guides/upgrade-and-rollback>`.

(en-cli-retired)=

## Retired commands after adopt

On an adopted project the old write commands, `respond` keys and page endpoints
refuse with `RETIRED_COMMAND` (exit `2`, `details {retired, useInstead}`),
`USAGE_RETIRED_KEY` (exit `2`) and `RETIRED_ENDPOINT` (HTTP `422`). Read commands
read the archive and add `"archived": true` to `data`.

| Retired command | Use instead |
|---|---|
| `decision add`, `ruling add` | `methodology decision new`, `methodology ruling propose` |
| `decision rule` | `methodology ruling propose` |
| `ruling supersede` | `methodology ruling propose --supersedes` |
| `ruling reword` | `methodology ruling amend` |
| `decision answer`, `decision reopen`, `decision withdraw` with a `DQ-` id | the same commands with a `DSN-` id and the user's `--quote`/`--choice` |
| `relay` | the user's words travel with the act (`--quote`/`--choice`) or in `answers:` |
| `ack` | `methodology inbox` |
| `review list`, `review delegate`, `review confirm`, `review flag` | the methodology page; `methodology decision flag` for a flag |
| `main create`, `main edit`, `main assign`, `main unassign`, `main reorder`, `main apply` | `methodology decisions`; main decisions are archived |
| `roadmap apply` | `methodology link`; the roadmap is archived |

Retired `respond` keys: `rulings`, `decisions`, `relayed`, `settle`, `ack`, `map`,
`roadmap`, `replies`, `questions`, `round.basis`, `glossary.basis`. Retired page
endpoints: `map-comment`, `map-rule`, `decision-answer`, `ask-back`,
`main-statement`, `review-delegation`, `review-flag`, `confirm-all`,
`confirmations`, `approve`, `decide`, `comments-approval`, `handled`,
`topic-handled`, `attribute`. A reply is not retired: the annotation's reply
box and `methodology reply` write it.

A write on an adopted project that hits an archived row fails with `ARCHIVED`
(exit `5`) instead of a raw SQLite error, including a reply to an archived
annotation from the page's reply box or `methodology reply`.
