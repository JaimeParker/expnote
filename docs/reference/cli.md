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
| `expnote run update` / `refresh` / `rename` / `delete` | change runs; `rename OLD NEW [--dry-run] [--no-update-links] [--json]` rewrites foreign keys, literal id mentions and notes, and the `[[OLD]]` / `![[OLD]]` links of documents (keeping `#section`, `\|label` and the embed `!`; result key `link_updates`; `--dry-run` lists them without writing; `--no-update-links` only counts them; see {doc}`../guides/doc-links`) |
| `expnote relation add` / `delete` | relations between runs |
| `expnote artifact add` / `list` / `delete` | run artifacts; `add` takes `--kind`, `--note`, `--hash` (record SHA-256 and size of the local file without copying it), `--sha256 HEX` and `--meta-json OBJECT` |
| `expnote artifact verify RUN_ID [--artifact-id ID]` | read-only: each artifact is `ok`, `missing`, `changed`, `no-hash`, `remote` or `unsupported` |
| `expnote run-template list` / `show ID` / `validate [PATH]` | read-only: the templates that resolve (built-in, user, project), one resolved template, or the load problems of every file or of one file (exit 1 on errors) |
| `expnote rig add` / `revise` / `list` / `show` / `history` / `diff` / `delete` | the versioned setup record; every revision is immutable; `run add` and `run update` take `--rig ID[@REV]` |
| `expnote run-media roots` / `add-root PATH` / `remove-root PATH` | user-level folders the Web UI may serve registered images, videos and PDFs from; audit events go to the config home's `events.jsonl` |
| `expnote doc add` / `show` / `list` / `update` / `link` / `unlink` / `delete` | analysis documents; bodies may hold `{{ chart:<id> }}` for Web-only charts under `doc-assets/<doc_id>/charts.*`; `update --title` also rewrites the `[[Old title]]` links of the other documents (`link_updates` in the result; `--no-update-links` only counts them; see {doc}`../guides/doc-links`) |
| `expnote doc links DOC_ID [--workspace WS] [--json]` | read-only: the `[[...]]` links written in one document (each with its line, target and resolution `ok`, `title`, `ambiguous` or `missing`; ambiguous ones list their candidates; a plan, decision or other research record is `ok` when the one linked research project knows it, as on the page) and the live documents that link to it, from `expnote.sqlite` (schema 8 `doc_links`, see {doc}`../guides/doc-links`) |
| `expnote doc inbox [--workspace WS] [--project P] [--json]` | read-only: the user's open annotations on this workspace's Runs documents (and, with `--project`, on that project's plan, evidence, result and analysis documents), each with its address, document, version, whether it waits for the agent, and the text; methodology rounds are not listed here |
| `expnote doc reply ANNOTATION_ID --body TEXT [--workspace WS] [--status answered\|open\|dismissed] [--agent NAME] [--product SLUG] [--apply] [--json]` | answer a user annotation on a Runs document of this workspace as the agent (`author_type` agent); previews by default (exit 4, nothing written); `--apply` records the reply in the workspace's `annotations.sqlite` and audits it in `events.jsonl`; refused for a linked workspace, an annotation of a deleted document, or when annotations are switched off for Runs documents |
| `expnote doc annotate DOC_ID --body TEXT --anchor-json J [--expected-sha S] [--kind comment\|agent_question] [--workspace WS] [--agent NAME] [--product SLUG] [--apply] [--json]` | open a thread, as the agent, on a Runs document of this workspace; it waits for the user; previews by default (exit 4, prints `sha256`); `--apply` writes it to the workspace's `annotations.sqlite` and audits it |
| `expnote collection add` / `list` / `show` / `update` / `delete`, `collection topic add` / `list` | collection records and their topics |
| `expnote benchmark add` / `list` / `show` / `update` / `delete` / `link` / `unlink` / `matrix` | benchmark matrices |
| `expnote benchmark task add` / `list` / `delete`, `benchmark algo add` / `list` / `delete` | a benchmark's axes |
| `expnote markdown sync`, `markdown table add` / `remove` / `update` / `list` / `sections` / `add-topic` / `diff` / `sync` | existing Markdown projections; managed cells only inside `expnote:collection-table` markers under a `##` heading |
| `expnote sync markdown` / `all` / `wandb-status` | legacy projection refresh and W&B status refresh |
| `expnote import rlgarden` | import external metadata through an adapter |

## Agent product and threads

`--product <slug>` (default `$EXPNOTE_AGENT_PRODUCT`, else detected: `CLAUDECODE=1`
is `claude-code`, `GEMINI_CLI=1` is `gemini-cli`) names the agent program on
`methodology reply`, `respond`, `methodology doc annotate`, `doc annotate` and
`doc reply`. On `methodology inbox` and `doc inbox` it lists only the threads
awaiting that product or any agent (`awaitingAgents`; `@slug` in a message
mentions a product). A name after a known slug (`claude-code-reviewer`) is a
separate agent of that program, for two agents of one product; a message that
mentions its own writer warns `MENTIONS_ITSELF`. `methodology doc annotate --as
agent` also works on a methodology document; the agent it mentions finds the
thread in `methodology inbox` under `agentThreads`. `doc inbox` and the inbox items carry `awaitingAgents`
and `author`.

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
| `methodology source list <id> [--all]` | a record's sources with their last check state (`unrooted: true` on a legacy `markdown` source outside every registered external root) |
| `project mount list` | the registered external roots that `file` sources use (read only) |
| `methodology batch-actions list [--all]` | the publish dialog's options (the reserved `category:read`, `category:dispatch`, `category:revise`, `category:note` and publish `request` actions are fixed in code and never listed) |
| `methodology reply <address> --body-file F [--status answered\|settled] [--outcome KIND] [--outcome-doc DOC --outcome-version N \| --outcome-record ID \| --outcome-plan ID] [--outcome-section HEADING]` | reply to a published annotation with Markdown and LaTeX (append-only); an ask (`ask: true`, asked while reading) defaults to `answered` and leaves `asks`; every reply records an outcome (`ack`, `answered`, `revised`, `researched`, `needs_review`, `linked`; default `answered` or the fulfilling kind when settling) naming its target; `--outcome needs_review` with no `--status` records why it cannot be done; on a workflow-v2 annotation a fulfilling reply marks it `answered` (delivered, not settled), while `--status settled` settles a legacy annotation (`SETTLE_NEEDS_USER_BASIS` for an agent-written one) and a `read` batch closes when all its annotations are settled |
| `methodology confirm-delivered <address> [--apply] --agent M` | optional housekeeping: settle an already-delivered annotation as the agent (nobody has to); it must be `answered` with a fulfilling outcome since the user's last word (a per-item delivery, a fulfilling reply, or an ask-now); the recorded outcome is the audit basis and no new reply is written; it settles with `status_by` agent, never as the user's resolution; previews by default |
| `methodology review [--sync] [--json]` | the methodology records under review; `--sync` finds and repairs missing plan review marks (`LOOP.REVIEW_MARK_MISSING`) and previews an empty repair with exit `4`; the `list`, `delegate`, `confirm` and `flag` subcommands are the legacy review queue |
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
expnote methodology source add FND-0001 --file lab:notes/result.txt --title "…" --note "…" --apply --agent <model>
expnote methodology source add FND-0001 --uri https://example.org/page --title "…" --apply --agent <model>
expnote methodology source check 1 --apply --agent <model>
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
derived backups such as `ops/annotations/` update normally; readable
Markdown files are written only by explicit `doc export`, `methodology
export`, or user-only `promote`.

```bash
expnote methodology doc template        # the outline of a main document, notes on each section, your writing rules
expnote methodology doc new --from draft.md --slug warmup --title "…" --topic <topic> --apply --agent <model>
expnote methodology doc publish DOC-0001 --from draft-v2.md --amend|--new-version --note "…" --apply --agent <model>
expnote methodology doc show DOC-0001 [--version 2 --lines]
expnote methodology doc show DOC-0001 --annotations [--all-versions] --json
expnote methodology doc versions DOC-0001
expnote methodology doc diff DOC-0001 --from 1 --to 2
expnote methodology doc record DOC-0001 [--amend|--new-version] --apply
expnote methodology doc annotate DOC-0001 --body-file note.md --anchor-json '{"exact": "…", "sectionPath": ["…"]}' --expected-sha <sha256> --apply
expnote methodology doc edit DOC-0009 --from body.md --expected-sha256 <sha256> --amend|--new-version --note "…" --apply --agent <model>
expnote methodology doc supplement-add DOC-0001 --version 2 --supplement appendix.md --apply --agent <model>
expnote methodology doc supplement-move DOC-0003 --parent DOC-0001 [--release-number] --agent <model>
expnote methodology doc supplement-move DOC-0003 --parent DOC-0001 --agent <model> --apply --expected-plan-hash HASH
expnote methodology doc export DOC-0001 --dest /abs/path/out.md --apply --agent <model>
expnote methodology doc import-comments DOC-0001 --from commented.md --apply --agent <model>
expnote methodology doc write-revisions --apply --agent <model>
expnote methodology versions DOC-0001
expnote methodology diff DOC-0001 --from 1 --to 2
expnote methodology publish <tracked path> --from draft.md --apply --agent <model>
```

A change of a document that has a recorded version names what it is:
`--amend` fixes the current version in place (a small fix or correction: the
version number stays, its annotations, batches and supplements stay on it, and
the annotations follow the edit to where their passage is now) and
`--new-version` stores the next version (a substantive rewrite). Without
either, `doc publish`, `publish <tracked path>`, `doc edit`, `doc record` (of a
changed body), `ev publish`, `res publish` and the legacy `expnote doc update
--body` of an annotated Runs document are refused with
`VERSION_CHOICE_REQUIRED` (exit `2`), whose remediation names both commands;
giving both is `USAGE_BAD_OPTION`. A first publication needs neither. An
amendment is an insert-only row of its version: `--json` reports
`"version": {"seq": 3, "amendRev": 1}` and `"amended": true`, `doc versions`
lists the version's `amends` (rev, sha256, author, note), and the dry run lists
`annotationsFollow`: each annotation's new lines, with `quoteChange: {before,
after}` or `passageRemoved: true`. `doc show --annotations` reports each
annotation's `anchorRev` (the revision it was made on) and the version's
`amendRev`, and shows an annotation made on an earlier revision where its
passage is now (`anchor.source`; `anchor.sourceAtAnchor` is where it was
made). `--amend` together with `--supplement` is refused. In the Web UI the
save of an annotated document sends `mode: "amend"` or `mode: "new-version"`,
and so does "Record this version" once the document has a recorded version.
Publishing or recording the current text again needs neither flag and records
nothing. `startOffset` / `endOffset` in these payloads count Unicode code
points of the Markdown source (lines split on `\n` only), not bytes or UTF-16
units. `expnote doc update --amend` of a Runs document with no recorded
version is refused with `NOTHING_TO_AMEND` (exit `2`); `--new-version` there
changes the body and reports `"version": null`; under `--json` a refusal is
the standard error envelope. An amend of a Runs document whose body changed
without being recorded amends the current version from its latest recorded
text (the unrecorded text is kept and named in the amendment's note). System
writes of a stored page's metadata amend it: `ev label set` / `ev label
commit`, frontmatter status writes (plan, exec and result transitions) and the
result review; `plan reopen` makes a new version.

A topic holds main documents and their supplements (`--supplement`), any number per
round; `--kind` of earlier versions (`summary`, `report`, `note`) is ignored with the
warning `DOC_KIND_RETIRED`. Number and path are assigned;
`VER_-` / `DOC-` ids are stable. `doc write-revisions` writes `revisions/<sha>.md`
for stored texts that lack one (`DOC_TEXTS_MISSING` blocks old code from reading
them otherwise).

`doc record` registers an Overview document (a plan, evidence, result or
analysis page named by `DOC-` id, `note_uid` or path) and records its current
body as a version; a body already recorded returns its version (`created:
false`). `doc annotate` publishes one annotation on an Overview document's
current body (publish-on-save: no draft, no batch); `--body-file` is required,
`--anchor-json` is a JSON object (`exact`, `sectionPath`; the help also names
`targetKind`), `--expected-sha` is the
body's `sha256` from `doc show --annotations --json` (a stale value is a
`CONFLICT`, exit `5`), `--kind` is `comment` or `agent_question`, `--intent`
(optional) is `question` (answer it), `revision` (revise the document, then
reply), `research` (look into it, then reply with the findings) or `comment`
(feedback), and `--as` is `user` or `agent`. Both stay apart from the methodology records and work on an
adopted project. `doc edit` replaces the body of a SQLite-carried Overview
document (a PLAN, an exec-plan, a result or an Analysis), keeping its
frontmatter byte for byte and writing the next version with `source: edit`;
`REF` is a `DOC-` id, `note_uid`, stem or path resolved as `doc show` does,
`--from` is the body text without frontmatter, `--expected-sha256` is the
`sha256` field of `methodology doc show REF --json` (a stale value is
`CONFLICT`, exit `5`), `--agent` is required, and without `--apply` it is a dry
run (exit `4`, `"applied": false`). It obeys the same edit switches and locks
as the Web editor: a `plan` (including an exec-plan) or `result` is editable
only while `draft` (a submitted, approved or closed plan, a frozen exec-plan
and a confirmed result are `DOC_LOCKED`), `evidence` editing is off by default
(`EDIT_DISABLED`; the user may switch it on), an `analysis` is editable unless
`frozen`, and a document held in a file is locked (`carrier_not_sqlite`).
`doc publish` revises discussion documents only: on an Overview document
(`topic_id` null) it refuses cleanly with `USAGE_BAD_VALUE` (exit `2`) and
points to `methodology doc edit` for a PLAN or Analysis, `ev publish` for an EV
or appendix, and `res publish` for a RES. `doc supplement-add` appends
supplements to one named parent
version (`--version` is required); `--supplement FILE` (repeatable) publishes a
supplement under its parent's number (`DOC-0001/S01`, no `DOC` number of its
own) and binds it to the next slot, and
`--supplements-manifest YAML` takes `supplements: [{title, file} | {doc,
version}, slot?]` with `file` paths relative to the manifest. Existing bindings
are never overwritten, at least one supplement is required, and nothing is
scanned implicitly.

`doc supplement-move` makes a document that was published on its own a supplement of
another document of its topic. It is bound to the next slot of the parent's current
version, and its id changes from `DOC-0003` to `DOC-0001/S<nn>` (stored as
`DOC-0001-S<nn>`). A document that the parent already cites (a `{doc, version}`
entry) keeps the slot it has there. Title, versions, annotations and attachments stay, stored
references follow, and the old id keeps leading to it. The dry run (exit `4`) prints
the new id, the slot, the rows that change per column, the old ids that work
afterwards, the `doc` counter, each text that names the old id (such text is not
changed) and a `planHash`. `--apply` needs `--expected-plan-hash`; it writes a
backup beside the store first (`annotations.sqlite.ids-<hash>.bak`) and makes the
change in one transaction, and says how to put the backup back. By default the
number is not used again, also not by `project ids`.
`--release-number` gives the number back to the next document (only when it is the
last number given out); from then on the old id names that document. Refused
(`DOC_SUPPLEMENT_INVALID`, exit `2`): a document that
already belongs to a main document as a supplement or that has supplements, and a parent that is the same document, is
itself a supplement or is in another topic.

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
expnote methodology promote --round N [--doc DOC-0042] --apply
```

`promote` copies the main document of a closed round, or those named with `--doc`
(needed when it has several). `promote --apply` is the user's act: it runs only in an interactive terminal or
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
expnote methodology batch deliver BAT-0001 --outcome DOC-0042/ANN-1=revised --outcome-note DOC-0042/ANN-1="…" --apply --agent <model>
expnote methodology batch deliver BAT-0001 --outcomes-file outcomes.json --apply --agent <model>
expnote methodology reply DOC-0042/ANN-1 --body-file reply.md --outcome revised --outcome-doc DOC-0042 --outcome-version 2 --apply --agent <model>
expnote methodology reply DOC-0042/ANN-1 --body-file reply.md --status settled --apply --agent <model>
expnote methodology confirm-delivered DOC-0042/ANN-1 --apply --agent <model>
expnote methodology doc publish DOC-0002 --from draft-v3.md --for-batch BAT-0001 --apply --agent <model>
expnote methodology batch-actions set rewrite --label "Rewrite this version" --delivers version --needs-text --ordinal 1 --apply --agent <model>
```

A per-item batch (`request.perItem`) is delivered with one outcome per
annotation: `--outcome <addr>=<kind>` (repeatable; kind `ack`, `answered`,
`revised`, `researched`, `needs_review` or `linked`, an empty kind derives it),
`--outcomes-file FILE` (a JSON list of `{annotation, kind?, note?, target?}`
outcomes) or `--outcome-note <addr>=<text>` to override one note. A bulk ack is
refused, and a question's `answered` needs its own `--outcome-note` or an
existing reply (never the bulk `--note`). A fulfilling outcome marks the
annotation `answered` (delivered, not settled; the user may follow up or settle
it, but does not have to) and takes it out of `followUps`; `needs_review` leaves
it open under `followUps`, for the user to decide. Batch progress
(`batch_view.progress`) counts `delivered` against `userResolved` and
`pendingUserConfirmation` (delivered, not settled). `confirm-delivered` is
optional: it settles an already-answered annotation from its recorded outcome,
counting it as `agentResolved` while `userResolved` stays unchanged.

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
| `expnote plan` | `list`, `next-id`, `show`, `bundle`, `submit`, `checklist`, `condition`, `advance`, `close`, `withdraw`, `reopen`, `adopt` (`adopt --no-update-links` leaves the links of other notes that name the draft's old file name; they are only counted) |
| `expnote methodology plan` | `link <PLAN> --tests DSN-… --prediction "…"` (repeat `--tests`; prediction required) records what the plan tests; `request <PLAN> (--quote \| --choice) [--tests DSN-…] [--prediction "…"]` records the user's request for it |
| `expnote decision` | `list`, `show`, `new`, `set`, `export`, `restore`, `migrate-scopes` |
| `expnote exec` | `list`, `show`, `freeze`, `advance` |
| `expnote ev` | `list`, `publish`, `register`, `split`, `label show` / `label set` / `label commit` (`label commit --not-applicable "<why>"` when no label applies) |
| `expnote res` | `list`, `publish`, `submit`, `review` |
| `expnote analysis` | `set-plan` |
| `expnote deviation` | `list`, `show`, `add`, `close` |
| `expnote todo` | `list`, `add`, `edit`, `done`, `drop`, `migrate`, `export`, `restore` |
| `expnote new` | `plan`, `exec`, `ev`, `res`, `analysis`, `decision`, `profile` |

```bash
expnote methodology plan link PLAN-1 --tests DSN-0001 --prediction "…" --apply --agent <model>
expnote methodology plan request PLAN-2 --quote "<the user's words>" --apply --agent <model>
expnote plan bundle PLAN-1 --json
expnote plan advance PLAN-1 --to running --apply
expnote plan revise PLAN-1 --from-file body.md --expected-sha256 <sha256> --reason "…" --agent <model> --apply
expnote plan versions PLAN-1 --diff 1 2
expnote plan close PLAN-1 --authorization "<the user's words>" --apply
expnote res submit RES-1 --deviation-impact none --apply
expnote res review RES-1 --verdict pass --authorization "<the user's words>" --apply
expnote new analysis --title "Summary" --results RES-1 --results RES-2 --plan PLAN-1 --apply
expnote analysis set-plan AN-0001 --plan PLAN-1 --apply
expnote todo add "…" --owner agent --apply
expnote todo done T-0001 --apply
```

`plan submit` works on split and standalone (managed) projects. `ev register
--from-file` takes `{"<deliverable_id>": {"<declared file>": "<output path>"}}`
(each declared file mapped to its output path). An `EV` argument is the plan-owned
id (`EV-<plan id>-<n>`, appendix `…-A`), the record id or the stem. In a
SQLite-carried project `ev publish` and `res publish` attach the page's images
to it ({ref}`en-attachments`) and copy them into the
project's `images/`, never into the vault. `ev publish --expected-sha256`
takes `publicationBaseSha256` from `ev label show <EV> --json` for an EV page,
or the `sha256` from `methodology doc show <stem> --json` for its appendix;
`res publish --expected-sha256` takes the `sha256` from `methodology doc show
<RES stem> --json`.

`plan submit` and `plan advance --to approved` refuse a non-exempt plan with no
valid link (`LOOP.PLAN_UNLINKED`, exit `5`). A link comes from
`methodology plan link <plan> --tests DSN-… --prediction "…"` (the agent's
prediction) or `methodology plan request <plan> --quote|--choice` (the user's
request). Findings are optional: a plan closes without one. `plan close` and
`plan advance --to closed` refuse while a Finding the plan produced is unresolved
(`LOOP.FINDING_UNRESOLVED`); `--force` does not skip that gate. A plan that existed at the v14 migration is exempt
(`PLAN_EXEMPT`).

`plan revise` proposes a new version of the text of an approved plan (`approved`,
`running`, `read-out` or `confirmed`; split and standalone projects, page stored
in SQLite). `--from-file` is the body without frontmatter, `--expected-sha256`
the `sha256` of `methodology doc show <PLAN> --json`. Nothing changes until the
user approves the proposal's decision: with **Approve** on the plan or decision
page, or with `decision set <DEC> --status confirmed --expected-revision <digest>
--authorization "<the user's words>"`. The approved text is then replaced on the page.

`--expected-revision` is the submission digest of what the user read: it covers the
proposed text, the kind, the reason, the flagged changes, the `--unaffected` claim, the
deliverables and the impact list with its reasons. (It is the sha256 of the UTF-8 JSON
`{"plan": …, "proposal": …, "text": …}` with sorted keys and no spaces.) `plan
revise` prints it (field `submission`, and the whole command in `approveCommand`), and
`plan versions` lists it under `pending`. Without it the approval is refused
(`REVISION_NOT_NAMED`, exit `2`); if the proposal was replaced since, it is a
`CONFLICT` (exit `5`): show the user the new submission and ask again. An authorization
that only cites ids (`per DEC-0001`) is refused, and so is a bare `ok` or `yes`: quote
the question too.

- expnote flags any change to a table, a code line, a paragraph that names a rule or
  question id, and a section that holds rules or a table (a section headed "Questions"
  is not one: only its questions and tables count). Elsewhere it flags a change that
  holds or touches a number, a comparison or formula, a deciding word (negations,
  quantifiers, limits, verdicts), or a comment or strike-through, and a changed name
  (`task-medium-v2`, an acronym, inline code). A change that is not flagged needs no option. Stages, evidence and results
  stay as they are. That nothing was flagged is no judgement of the wording.
- A flagged change to a plan that has frozen stages, evidence or a result is
  refused (`REVISION_IMPACT_REQUIRED`) until you either state with
  `--unaffected "<why>"` that nothing downstream changes, or say with
  `--impact <json>` what happens to each stage, evidence page and result. The
  refusal carries a list to start from (`error.details.suggestedImpact`, also printed
  without `--json`): fill in the reason for each page under its `unaffected`. An evidence
  page may be named by its record id or by the id it shows (`EV-…`).
  `--workflow <json>` also changes the deliverables.
- After an approved `--impact` revision the plan is `running`; reused stages keep
  their checklist, and a confirmed result goes back to `draft` for a new review.
- `--replace --decision <DEC>` updates the pending proposal; `check` reports it as
  `FLOW.REVISION_PENDING`, or `FLOW.REVISION_STALE` when the plan moved since. The
  decision's own text cannot change: it keeps the first reason, the proposal shows the
  new one.
- `check` warns `FLOW.PLAN_PAGE_DRIFT` when a plan page does not hold its approved text
  (an expnote from before `plan revise` can leave that). `plan revise <PLAN>` without
  `--from-file`, or with the approved body, puts the approved text back; that needs no
  new approval. The page's version history records who restored it and why.

`plan versions` lists the approved versions with who proposed and who approved
them; `--diff FROM TO` compares two. Stage, evidence and result pages name the
version they were made under, what each later version changed (for example "wording
only"), and the version under which evidence labels were committed.

`plan advance` exits `1` with `GATE_FAILED` and lists what is unmet.
`res review --verdict pass` writes review marks with author `system` and moves
linked Decisions from `decided` to `review`; a failure after the commit keeps the
result confirmed and warns `LOOP.REVIEW_MARK_MISSING`.

`expnote new analysis --title "<TITLE>" --results RES-A [--results RES-B ...] [--plan PLAN]`
creates a draft `research-analysis` note and dry-runs unless `--apply`. Every
selected Result must exist and be `confirmed`; the note links those Results and
pre-fills a plan/status comparison table. In vault projects it is placed in the
profile's `folders.analysis` directory (default `analyses`); in managed
SQLite-carried projects it is stored in `annotations.sqlite` and appears at
`@docs/<doc-id>.md` as an Overview `analysis` document.

Every `new` command that creates a page answers with `writing`: `template`, the
template's notes on how to write the page (the page leaves them out), and
`rules`, the user's writing rules for the project (none until the user adds one
in the Web UI). `methodology inbox` lists the same rules under `writingRules`,
and `project brief` under `methodology.writingRules`.

An analysis may belong to one plan: `--plan` writes the page's `plan` link, and the
plan page and `plan bundle` (section `analyses`) then list it. `results` may still name
Results of other plans. For an existing page, `expnote analysis set-plan <ANALYSIS>
--plan <PLAN>` sets or replaces the plan and `--clear` removes it; `<ANALYSIS>` is the
document id (`AN-nnnn`), the stem or the path. It previews unless `--apply` (exit `4`)
and changes only the frontmatter, so on a page held in the store it is always an
amendment of the current version: the version number, the text and the annotations stay.
An owned analysis keeps its `AN-nnnn` id and has no effect on the plan's status, gates,
decisions, TODOs or `check --plan`; its own problems show in the project-wide `check`.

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

The theme editors (Settings > Personal > Appearance, and Settings > Advanced /
About > Custom CSS) keep their state in the config home: `theme-config.json` (preset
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
| `expnote search QUERY [--type --plan --status --linked-to --backlinks-of --images --all-vault --decision-scope --scope --ns --kind --workspace --no-expand --mode auto\|lexical\|semantic\|hybrid --fields --limit --cursor]` | trigram full-text search of the note index; `--scope`/`--ns`/`--kind`/`--workspace` search the other stores too, and `--mode` adds optional semantic search (see below) |
| `expnote reindex [--full]` | bring the note index up to date; it never touches the vault |
| `expnote index semantic build [--project --force --dry-run --provider --model --json]` | embed new and changed chunks into the optional semantic index |
| `expnote index semantic stats [--project --json]` | semantic configuration (never the key) and the state of the index |
| `expnote index semantic clear [--project --json]` | remove the semantic index, its ANN file and the query cache (all caches) |
| `expnote index semantic eval --queries FILE.jsonl [--project --k --modes --query-instruction --details --json]` | recall@k, MRR and hit@k of lexical, semantic and hybrid search on your own queries |

### Semantic search (optional)

Semantic search finds notes, records, documents, runs and the like by meaning,
beside the trigram search. It is **off** until you opt in, adds no core
dependency, and sends nothing anywhere before that: `build` refuses while it is
disabled (`build --dry-run` still shows what would be embedded, with no
request).

Configuration is `semantic.toml` in the config home, overridden by the
environment (`EXPNOTE_EMBEDDING_*`, then the generic `EMBEDDING_*`; a flag beats
both):

```toml
enabled = true                  # default false; EXPNOTE_EMBEDDING_ENABLED
provider = "openai_compat"      # openai_compat | qwen | openai | siliconflow |
                                # ollama | local | fastembed | sentence-transformers
model = "text-embedding-3-small"        # EXPNOTE_EMBEDDING_MODEL
base_url = "https://api.openai.com/v1"  # EXPNOTE_EMBEDDING_BASE_URL
api_key_env = "OPENAI_API_KEY"  # the NAME of the variable that holds the key
api_key_file = "semantic.key"   # default: <config home>/semantic.key (see below)
batch_size = 25
timeout_seconds = 30
max_chars = 8000                # text beyond this is not embedded
dimensions = 1024               # optional (Matryoshka truncation, see below)
query_instruction = "..."       # task of the query prefix; "" turns it off
chunk_chars = 2000              # longer sections are cut into windows
chunk_overlap = 200             # characters repeated between windows
ann = "auto"                    # auto | off (see "Large indexes")
ann_min_chunks = 20000          # chunks from which `auto` builds an ANN file
chunk_filter = true             # false: embed every chunk as written (see "Chunk filters")
min_chunk_chars = 40            # letters a filtered chunk must keep to be embedded
```

- `EXPNOTE_EMBEDDING_PROVIDER` (fallback `EMBEDDING_PROVIDER`), `..._MODEL`,
  `..._BASE_URL` and `..._API_KEY` (each with an `EMBEDDING_*` fallback) override
  the file. **The API key** comes from, in this order: `EXPNOTE_EMBEDDING_API_KEY`
  (or `EMBEDDING_API_KEY`), the variable `api_key_env` names (default
  `DASHSCOPE_API_KEY` for `qwen`, `OPENAI_API_KEY` for `openai`,
  `SILICONFLOW_API_KEY` for `siliconflow`), then the **key file**. The key file is
  `api_key_file` (or `EXPNOTE_EMBEDDING_API_KEY_FILE`), default `semantic.key` in
  the config home: one line, the key only, no `KEY=` prefix and no quotes.
  Create it so only you can read it (`install -m 600 /dev/null
  ~/.config/expnote/semantic.key`, then paste the key); a file that group or
  others can read is refused with `CONFIG_INVALID` and `chmod 600 <path>` as the
  remedy, as is a file with more than one line. A missing default file just
  means no key; a missing `api_key_file` that you named is an error. The file is
  not read when an environment key is set. `semantic.toml` itself takes no key,
  and the key is never printed, logged, stored or put in an error or warning
  (`stats` shows `hasApiKey` and `apiKeySource`, `env` or `file`).
- `openai_compat` (the default), `openai`, `qwen` (DashScope compatible mode),
  `siliconflow` and `ollama` (`http://127.0.0.1:11434/v1`, no key) call `POST
  {base_url}/embeddings` with the standard library. An HTTP 429 (rate limit) is
  retried up to four times, waiting for `Retry-After` or 1, 2, 4, 8 seconds
  (at most 60). `base_url` must be
  `http://` or `https://` with a host and no credentials, redirects are not
  followed, a response is capped at 20 MiB, and a key is never sent over plain
  `http://` to a non-local host.
- `local`, `fastembed` and `sentence-transformers` import their package only
  when selected; without one the command fails with `SEMANTIC_UNAVAILABLE`
  (`pip install 'expnote[semantic-local]'`).
- A corrupt `semantic.toml` is `CONFIG_INVALID` (exit `6`) and is never
  rewritten.

**SiliconFlow.** `provider = "siliconflow"` presets `base_url =
"https://api.siliconflow.cn/v1"`, `model = "Qwen/Qwen3-Embedding-8B"`,
`batch_size = 16` (the endpoint takes at most 32 inputs per request),
`timeout_seconds = 60`, `max_chars = 4000`, `chunk_chars = 1200`,
`chunk_overlap = 150` and the key variable `SILICONFLOW_API_KEY`. The text model is the default because it retrieves research text far better than `Qwen/Qwen3-VL-Embedding-8B` (hit@10 0.92 against 0.56 on a real project's query set); set `model` to use another. The model's
native vector has 4096 numbers and supports Matryoshka truncation: `dimensions =
1024` asks the endpoint for the first 1024 (and expnote also cuts and
re-normalises an answer that is longer than `dimensions`, so a provider that
ignores the parameter still gives a consistent index). 1024 needs a quarter of
the disk and memory of 4096; leave `dimensions` out for the full vector. Rate
limits are per account tier (new accounts: 1,000 requests and 40,000 tokens a
minute), so a first `build` of a large project is paced by the 429 retries.

```toml
enabled = true
provider = "siliconflow"
dimensions = 1024
```

with the key alone in `~/.config/expnote/semantic.key` (mode `600`).

**Query instruction.** Qwen3 embedding models are trained to see queries as
`Instruct: <task>\nQuery: <query>` and documents without a prefix. For a model
whose name contains `qwen3` and `embedding` (and so for `siliconflow`'s
default) expnote sends that form for a query, with a default task for notes and
experiment records; `query_instruction = "your task"` changes the task and
`query_instruction = ""` sends the bare query (any other model never gets a
prefix unless you set one). It only affects queries, so changing it does not
re-embed anything; `index semantic eval --query-instruction TASK` compares
settings on your queries. The vector of a query is cached by a hash of
provider, model, width and the text sent (the text is not stored) in
`semantic-queries.sqlite` beside `semantic.sqlite` (the last 500 queries), so
a repeated query makes no request.

**Chunks.** A chunk is a note or document section with the title in front
(`title\n\ntext`). A section longer than `chunk_chars` (default 2000) is cut
at line and sentence ends into windows of at most that size, each repeating up
to `chunk_overlap` characters of the one before and carrying `title — heading`;
a window beyond the first has the section id `§n.m~2`, `~3`, and hits still
point at the whole section. (`max_chars` still truncates what is sent.) Models
that cap a text at 512 tokens want a smaller `chunk_chars`; the `siliconflow`
preset uses 1200 characters, about 400 tokens of English or 800 of Chinese.

**Chunk filters.** Lexical search already finds exact ids, numbers and paths, and
`hybrid` fuses both, so the embedding leg keeps prose meaning only and does not
pay for the rest. With `chunk_filter = true` (the default; `false` embeds every
chunk as written):

- *Numeric tables and dumps.* A Markdown table row is dropped when at least 60 %
  of its cells are numbers, units, `±`, `%`, dashes, `n/a` or empty; the header
  row (and the `---` separator while rows remain) and the text around a table
  stay, so the chunk still says what the table measures. Four or more
  consecutive lines in which half of the tokens are numbers or `key=number`
  (a pasted metric dump) are dropped too; a sentence with numbers in it never
  is. A chunk that was cut this way and keeps fewer than `min_chunk_chars`
  letters is not embedded (an untouched short note always is).
- *Runs.* Each run is one compact chunk instead of one per field: `status`, the
  `purpose`, `relation`, `result` and `analysis` text up to 400 characters, and
  the descriptive metadata (`algorithm: ppo`, `env: ToyReach-v1`, `seed: 3`,
  `tags`, `template`, `notes`, ...). Metadata is dropped when its key names a
  path, file, log, command, url, host, container, image, pid, ip, port, commit,
  hash, digest or time (`started_at`), or its value is a URL, path, command,
  hash, timestamp, IP address, `name-<hex>` job or container name, nested JSON
  over 120 characters, or one 48-character-plus token. A human-written field
  (or metadata value) longer than 400 characters keeps its own chunk(s) under
  its own section, so hits still point at the run.

Chunk text changes, so the first build after turning filters on or off embeds
the chunks they change; the rest are reused by hash. `index semantic build
--dry-run` shows the effect before anything is sent (below).

`index semantic build` reads the vault notes and the cross-store search index,
hashes each chunk and calls the embedder only for new or changed chunks; it
reuses the rest and prunes what vanished. A different provider, model or
dimension count, or `--force`, embeds everything again. A failed build writes
nothing. `--dry-run` prints `{total, toEmbed, reused, toPrune, estimatedChars,
provider, model, byNamespace, filtered}`: `byNamespace` maps each namespace to
`{chunks, chars, toEmbed, estimatedChars, filteredChunks, filteredChars}`
(what the corpus holds, what would be sent and what the filters removed from
it) and `filtered` is `{enabled, chunks, chars}` in total; the text output
lists the same per namespace. A live run prints `{built, provider, model, dimensions,
embedded, reused, pruned, total, path, ann}`. The vectors (unit-length float32)
are in `semantic.sqlite` beside `xsearch.sqlite` under the data home: a
rebuildable cache, outside the project state and never in a backup. `index
semantic stats` reports `enabled`, `provider`, `model`, `baseUrl`, `hasApiKey`,
`apiKeySource`, the chunk counts per namespace, `dimensions`, `builtAt`,
`compatible`, `stale` and `vectorBackend` (which ranking is active; the human
output has a `backend:` line).

### Large indexes: exact first, then an ANN file

A query is a dot product against every vector. The exact path reads the vectors
once per index file and keeps them in memory (a long-lived process such as the
Web UI pays that once; a CLI call pays it each time): with numpy that is a
single matrix product, without numpy a pure-Python loop. On a 4-core laptop
(synthetic clustered vectors) exact search takes 7 ms at 100k vectors of 1024
numbers and 22 ms at 300k, but reading 300k x 1024 vectors takes 3 s and 1.2 GB
of memory before the first answer.

From `ann_min_chunks` chunks (default 20000) `build` also writes an HNSW graph
of float16 vectors, `semantic.<build id>.ann` beside `semantic.sqlite`, with
[usearch](https://github.com/unum-cloud/usearch) (`pip install
'expnote[semantic-ann]'`). It is memory-mapped, so a fresh process answers in
milliseconds with half the memory (300k x 1024: 17 ms to open, 0.36 ms per
query, recall@10 0.98 to 0.997 against exact search). `build` updates it with
the chunks that changed (a full rewrite when more than a quarter changed),
writes it before the new `semantic.sqlite` replaces the old one, and ignores it
when it belongs to another build; a failed graph is only a warning
(`ANN_BUILD_FAILED`) and the exact path answers. It is a derived cache like
`semantic.sqlite`: `clear` removes it, a backup never holds it, and a missing or
unreadable one is rebuilt by the next `build`. A search restricted to a
namespace that is rare among the nearest vectors is ranked exactly over that
namespace. `ann = "off"` keeps the exact path; without usearch or numpy
everything still works, and `stats` says which backend answers.

### Measuring retrieval quality

`index semantic eval --queries queries.jsonl` runs every query in lexical,
semantic and hybrid mode (`--modes` narrows it; semantic modes need a built
index) and prints recall@k, MRR and hit@k per mode (`--k`, default 10;
`--details` adds the rank of each expected item per query). Each line of the
file is `{"query": "...", "expected": ["RUL-0001", "note:Alpha Note"]}`; an
expected item matches a hit by its `ref`, `ns:ref` or vault path. The output
is deterministic (`--json`), nothing is written, and semantic modes embed each
query once (cached).

`search --mode` chooses the legs:

| Mode | Behavior |
|---|---|
| `lexical` | the trigram search only; it never reads `semantic.toml` or calls an embedder |
| `semantic` | the semantic leg only; disabled, not built or a provider failure is `SEMANTIC_UNAVAILABLE` (exit `6`, with the remedy) |
| `hybrid` | the lexical legs and the semantic leg, fused by reciprocal rank fusion (`k = 60`); when semantic search is unusable it warns `SEMANTIC_UNAVAILABLE` and returns the lexical result (exit `0`) |
| `auto` (default) | `hybrid` when semantic search is enabled and built for the configured provider and model, else `lexical`, silently; a provider failure at query time is a warning, a corrupt `semantic.toml` is a `CONFIG_INVALID` warning |

`semantic`, `hybrid` (and `auto` when it uses semantic search) search all stores
unless `--scope` narrows them. `--scope`, `--ns`, `--kind`, `--status`,
`--workspace`, `--decision-scope` and the vault filters apply to semantic hits
exactly as to lexical ones, and every hit has the same fields (`score`, and
`legs` naming `vault`, `xsearch` and `semantic`). `--images` and `--all-vault`
stay lexical. A result's `data.mode` is the mode that ran (`lexical`, `semantic`
or `hybrid`).

`check` reads the store as a read-only snapshot and never migrates it.

### Landmarks export (one way)

| Command | Purpose |
|---|---|
| `expnote export landmarks --dest DIR [--project --pin ID --unpin ID --include-evidence --include-superseded --exported-at ISO --force --apply --json]` | write the project's landmarks as plain Markdown (preview by default, exit `4`) |

`export landmarks` renders, never reads back: SQLite stays the source of truth.
By default it exports PLANs that are `approved`, `running`, `read-out`,
`confirmed` or `closed`, confirmed RES, the settled `Methodology/METHODOLOGY.md`
(in-force Rulings, decided Decisions, answered Questions, agreed working
agreements and glossary terms, recorded Findings and the approved Blueprint; no
drafts, proposals, open Questions or Risks), the pinned Analysis documents and
Runs DOCs, and an `INDEX.md`. `--include-evidence` adds EV notes;
`--include-superseded` adds draft, superseded and archived PLANs and every RES.

```text
<dest>/INDEX.md
<dest>/Plans/<ID>.md   Results/<ID>.md   Evidence/<ID>.md
<dest>/Methodology/METHODOLOGY.md
<dest>/Analysis/<ID>.md
<dest>/_assets/<sha12>-<name>
<dest>/.expnote-export/MANIFEST.json
```

- `--pin ID` / `--unpin ID` (repeatable) store the pinned Analysis documents and
  Runs DOC ids (`<workspace>:<id>` when an id repeats) in the project store;
  they change only with `--apply`, a preview shows the effective set.
- Notes carry `aliases`, `expnote_ns`, `expnote_ref` and `exported_at`
  frontmatter, relative Markdown links and the figures they embed (copied once,
  content addressed under `_assets/`), and no `localhost` URL. The same state
  with the same `--exported-at` writes the same bytes.
- `MANIFEST.json` lists `projectId`, `exportedAt` and, per file, `rel`,
  `sha256`, `sourceNs`, `sourceRef` and `title`: ready for a Notion import. The
  `--json` result carries the same manifest and each file's action
  (`create`, `update`, `unchanged`, `diverged`).
- A file edited at the destination since the last export is skipped with an
  `EXPORT_DIVERGED` warning (listing its path) unless `--force`. Files expnote
  did not write are never touched or removed.
- `--dest` may be a dedicated subfolder of an Obsidian vault. It is refused
  (`EXPORT_DEST_REFUSED`, exit `2`) when it is, contains or lies inside the
  project folder or the figures folder, expnote's config or data home, or is the
  home folder, a symbolic link or a file. A symbolic link anywhere below it is
  refused (`EXPORT_PATH_UNSAFE`, exit `5`).
- `--apply` is allowed for agents; it takes a lock
  (`.expnote-export/.export.lock`), writes each file atomically, and records an
  `export.landmarks` event in `events.jsonl`. Reading never migrates or recovers
  a store (`STORE_RECOVERY_PENDING` when a recovery waits).

### WebDAV backup and the machine switch

| Command | Purpose |
|---|---|
| `expnote backup remote set URL [--username U --prefix P --allow-insecure-http --timeout N --json]` | save the remote in `backup.toml` (mode `0600`, never a password) |
| `expnote backup remote show\|test [--json]` | show the remote and where the password comes from; test login, read and write |
| `expnote backup doctor\|status\|list [--json]` | probe the server; compare this machine with the remote; list snapshots |
| `expnote backup push [--no-assets --force --apply --json]` | publish this machine's state as the next revision (preview by default, exit `4`) |
| `expnote backup pull [--rev N --force --apply --json]` | restore a revision here (preview by default, exit `4`) |
| `expnote backup prune [--keep N --apply --json]` | delete older snapshots and unreferenced figures; keeps 3 unless Settings says otherwise (preview by default, exit `4`) |

One machine works at a time: **push** when you finish, **pull** on the next
machine. The remote `manifest.json` carries a revision counter written with
`If-Match`; a machine whose last synced revision is not the remote's is refused
(`SYNC_REMOTE_CHANGED`, exit `5`). Use only an `https://` URL: `http://` is
refused unless `--allow-insecure-http` opts in (credentials then travel in clear
text; meant for a loopback test server or a trusted LAN). Redirects are never
followed.

The password is never printed, logged, audited or bundled. It is read from
`EXPNOTE_WEBDAV_PASSWORD`, then `webdav.key` in the config home (mode `0600`, written
only by *Settings > Backup* and used only for that host and account), then `~/.netrc`,
then the optional
`keyring` package (service `expnote-webdav`, user `USER@host`);
`backup remote show` names only the source (`env`, `file`, `netrc`, `keyring`, `none`).
`backup.toml` holds the URL, user name, prefix, `device_id`, timeout and schedule; a
corrupt file is `CONFIG_INVALID`, never an empty configuration.

For Nutstore (坚果云), make an app password in its account settings (*Security
options*, *Third-party apps*), create a folder there and use its name as the prefix.
Put the account and the app password in `~/.netrc` (mode `0600`), so that no command
line shows them:

```text
machine dav.jianguoyun.com
login ACCOUNT
password APP-PASSWORD
```

```bash
expnote backup remote set https://dav.jianguoyun.com/dav/ --prefix expnote --timeout 300
expnote backup doctor
```

`--apply` of `push`, `pull` and `prune` is the user's act: it runs only in an
interactive terminal with the word (`push`, `pull`, `prune`) typed back, else
`USER_ONLY` (exit `5`). Agents run the dry runs and the read-only commands.

A running `expnote web` can upload by itself, once a day unless changed: the user turns
this on in *Settings > Backup*, for one remote and account (`backup remote set` with
another one turns it off). It is a `push` without `--force`, skipped when nothing
changed, and never a `pull`. Its last outcome is in `backup-auto.json` in the data
home. Every `push`, by hand or not, then removes the snapshots older than the newest 3
(`keep` in Settings); if that fails, the push stands and `PRUNE_FAILED` says why.

A snapshot is a strict whitelist: per project `annotations.sqlite`,
`decisions.sqlite`, `todos.sqlite` (each a consistent `Connection.backup()` copy
taken under the write locks, integrity-checked, rollback journal), `events.jsonl`,
`profile.md`, `revisions/*.md`, an `image-index.json` and an `asset-index.json`; per linked workspace
`expnote.sqlite`, the sidecar `annotations.sqlite`, `config.toml` and
`doc-assets/**`; the documents a project keeps in its state folder (`ops/`,
`templates/` with `template-sources.toml`, `proposals/`, `protocols/`, `evidence/`,
`results/`, `discussions/` and the folders its profile names), listed in a
`material-index.json`; and a portable `projects-manifest.json` (no host path),
`document-capabilities.toml` and the research-wide `events.jsonl`. Figures
(`images/`), page attachments (`revisions/assets/`) and these documents are stored once
per SHA-256 and shared by every revision; `--no-assets` leaves
them out, and a `pull` keeps the attachments and documents this machine has when the
snapshot lacks them. Anything else in a state folder is named in a
`STATE_NOT_INCLUDED` warning. Nothing is encrypted: whoever runs the server can read
it. Never included: derived indexes,
`*.bak`, `*.pre-*.sqlite`, journals, `migration/`, `backups/`, `spill/`, `template-backups/`,
`-wal`/`-shm`, locks, `web-servers.json`, caches, `backup-state.json`,
`backup.toml`, `external-roots.json`, `run-media.json` and `projects.toml`.

Those files travel in packs of about 32 MB (`packs/<sha>.tar.gz`), because many
services limit how often they may be called (Nutstore: 600 requests per 30 minutes on
a free account). `manifest.json` lists what each pack holds, so a push asks for one
listing and sends only what is new, and a push that broke off does not send its
finished packs again. A pack stays until no kept snapshot needs any file in it, so
`prune` may keep a file that nothing uses any more. A remote written before packs has
one file per content below `blobs/`; it is still read. When the server says it is
called too often, the command stops with `WEBDAV_BUSY`: wait, then run it again.

`pull` refuses before it changes anything when: a web server (detached, or any
foreground `expnote web`, which holds a shared lock on `<data home>/.expnote-web.lock`)
or a writer holds a lock or a write transaction (`SYNC_SERVER_RUNNING`; `--force`
does not override it), local changes were never pushed, checked again after all
locks are held (`SYNC_LOCAL_DIRTY`; `--force` overrides it), a restore target is or
sits behind a symbolic link (`BACKUP_PATH_UNSAFE`), the bundle's SHA-256,
a figure's SHA-256 or any SQLite integrity or foreign-key check fails, or a
member is a link, an absolute or `..` path or off the whitelist
(`BACKUP_CORRUPT`), or a store is newer than this expnote
(`BACKUP_SCHEMA_TOO_NEW`). Replaced files (with their `-wal`/`-shm`), and files the
bundle no longer has (deleted figures, stores, `doc-assets`, revisions), are moved
to `backups/pre-pull-<UTC>-<id>/` in the data home first; its `swap-journal.json`
is written before anything is touched, so a failed or interrupted swap is rolled
back (the next `pull --apply` recovers a crashed one). Vault projects not bound on
this machine stay in every later `push`. Stale derived indexes are dropped and rebuilt. A zero-vault (`managed`)
project is registered in `projects.toml` automatically; a vault-mounted project
is restored in the data home, listed under `rebindRequired` with the
`expnote project register ...` (or `expnote project rebind ID --vault-root PATH`
when it is already registered) command, and its figures wait under
`images-restored/`. A detached project's files travel with the figures, and it is
registered automatically (`CONTENT_MISSING` when the snapshot was made with
`--no-assets`). A discussions folder outside expnote (`methodology root`) is not in
the backup: pages work without it, and a `DISCUSS_ROOT_UNSET` warning gives the
command that sets it. `backup-state.json` in the data home records the last synced
revision and fingerprint; it is never part of a backup.

(en-cli-layer-6)=

## Layer 6 — Migration, layout, storage and packing

```bash
expnote project init --project-dir PATH --images-dir PATH [--id ID] [--vault-root PATH] [--name NAME] --apply
expnote project init NAME [--id ID] --apply
expnote project carrier [--project ID] --to sqlite [--kind plan,ev,res,analysis] [--retire-files] [--expected-plan-hash HASH] [--apply]
expnote project carrier [--project ID] --restore [--backup PATH] --apply
expnote project ids ID [--compact-from DOC-nnnn] [--expected-plan-hash HASH] [--apply]
expnote project detach ID [--undo] [--allow-case-mismatch] [--expected-plan-hash HASH] [--apply]
expnote project verify-vault ID --from FOLDER [--any-folder]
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
`project init NAME` (no `--project-dir`) creates a standalone project with no
vault: its plans, evidence, results and analysis documents live in
`annotations.sqlite` (the SQLite carrier) and none is a file in a vault. The
only files under expnote's state directory are internal state: `profile.md`,
the workflow's revision snapshots (`revisions/`) and staged publication
proposals (`proposals/`).
`project carrier --to sqlite` moves a vault project's Overview documents into
that store: the dry run (exit 4) prints the plan and its `planHash`; `--apply`
is the user's act (an interactive terminal and the project id typed), keeps
document ids, versions and annotations, backs up the store, registry and
sources under the project's `backups/`, and leaves the original files in place
until `--retire-files --apply`. `--restore --apply` undoes it from the backup:
the backup's manifest, its store checksums and the registry copy are verified
before anything is changed, and originals are copied back (the archive is
removed only after the restore is complete), so an interrupted restore or
retirement can be run again. `--retire-files` refuses a backup whose documents
the store no longer carries (for example after an earlier backup was restored).
A project converted with `project migrate-layout` can be migrated (its finished
layout backup does not block it); one whose layout or storage migration was
interrupted cannot, until it is restored.

(en-attachments)=

### Attachments

```bash
expnote attach add PAGE FILE... [--name NAME] [--role figure|script|data|other] [--agent MODEL] [--apply]
expnote attach list PAGE [--all] [--json]
expnote attach export PAGE [--name NAME] --to DIR
expnote attach remove PAGE NAME [--agent MODEL] [--apply]
expnote attach adopt ID [--expected-plan-hash HASH] [--apply]
expnote attach verify ID [--json]
```

expnote keeps the files of a page itself: its pictures, and any script or data file
you add. `PAGE` is a methodology document or supplement, or a plan, execution plan,
evidence, result or analysis page that expnote stores (a page kept as a file has none:
`ATTACHMENT_PAGE`). A file is at most 50 MB.

Publishing attaches pictures: `ev publish`, `res publish`, `methodology doc new|publish`,
supplements and `methodology doc edit --from` attach every image the text embeds that is
found next to the text file, in the project's images folder or in the index. The result
lists them in `data.attachments`; an image that was not found is reported and does not
stop the publication. Add a script or a data file with `attach add`. In the Web UI,
"Attachments" on the page lists the files.

A published file replaces the page's attachment only when it lies next to the text
file, or when you name it with `attach add`. A file with other content that is found
only in the images folder or the vault replaces nothing: the warning `ATTACHMENT_KEPT`
names both SHA-256 values. Files of one name with the same content count as one file.
When they differ and the text does not say which one it means, the first one found (the
shortest path) is attached and the warning `ATTACHMENT_AMBIGUOUS` lists each path with its
SHA-256; a publication that has to pick among the project's figures stops instead
(`IMAGE_AMBIGUOUS`). An earlier version of the page keeps the file it was
published with, and `attach remove` keeps the bytes for it.

An embed shows the attachment recorded for its path; `b/x.png` does not show the file
attached for `a/x.png`. When a page has different files of one file name, the second
keeps its path as its name (`a/x.png`) and the result lists them in
`data.nameCollisions`.

`add` and `remove` are dry runs (exit 4) without `--apply`. `export` never overwrites a
different file (`TARGET_EXISTS`).

An embedded image is looked up in this order, in the Web UI and in exports:

1. the attachment of the page, for the version shown;
2. the figure kept when the evidence was registered or the result submitted;
3. the file in the project's images folder or the vault. When different files have the
   name, the first one is shown and the image's tooltip lists each path with its SHA-256.

For a registered revision, and for an earlier version that was registered, the figure
kept at registration comes first: it is what was reviewed. When the stored bytes of 1 or
2 are missing or damaged, the page shows a broken-attachment mark, never another file.

`attach adopt` attaches the images of pages that were published before pages had
attachments, and the local files these pages link to. It reads every version of every
page as its renderer does, and also the frozen and submitted revisions and the
decisions of a plan (their files go to the page they belong to, with a `place`). The dry
run (exit 4) writes nothing. Read these fields before you apply it, first in
`data.summary`, then in the lists:

| Field | Meaning |
|---|---|
| `unresolved`, `unresolvedInCurrentText` | images that will **not** be held, with `text`, `reason` (`no file`, `remote`, `ambiguous name`, `over the limit`, `removed`, `not a local file`) and `versions`; `ambiguous name` lists the path and the SHA-256 of each file, which differ in content |
| `outsidePages`, `outsidePagesNotFound` | images in texts that belong to no stored page (cited sources, annotations, records, TODOs, revisions without an owner): listed with their `location`, not attached |
| `filePages` | pages kept as files, which have no attachments |
| `unread` | texts that could not be read (`unreadTexts`, `unreadVersions`) |
| `maybeNotOriginal` | attachments taken from today's file for an old version, or whose file differs from the one recorded; `maybeNotOriginalVersions` names the versions |
| `nameCollisions` | file names that stand for different files on one page |
| `linkedFiles`, `linkedFilesNotFound` | local files the pages link to (found ones are attached as `data`, `script` or `other`), and remote ones, which are only listed |
| `attach`, `files`, `bytes`, `alreadyAttached` | what is attached, and what is already there |

`--apply --expected-plan-hash HASH` applies the plan after a copy of the store
(`annotations.sqlite.attach-<hash>.bak`). Page texts, receipts and the original files
stay as they are, and a second run has nothing to do.

`attach verify` hashes every stored file again that an attachment (also a replaced or
removed one) or a registered figure needs. It lists the `missing` and `corrupt` ones
with what uses them, and exits 1 when there is any. `expnote backup push` warns about
the same files (`ATTACHMENT_BYTES_MISSING`), because a snapshot cannot hold them.

(en-document-ids)=

(en-cli-leave-vault)=

### Leaving the vault

`project detach ID` moves a project's files out of its Obsidian vault into expnote's own
storage (`<data home>/research/content/<id>/`). It needs a `split` project whose pages
are in SQLite. The vault is only read, and no id, key, receipt or workflow state changes.

1. Give every page its own pictures: `expnote attach adopt ID` (recommended, not required).
2. Stop the web server and make a backup.
3. Run `expnote project detach ID` and read `data.summary`: the files to copy; the files
   outside the project folder that a page or record uses (`outsideFiles`, copied too, with
   what an outside note embeds); the links of those notes that are not copied;
   references that already lead nowhere (`unresolved`); links and special files
   (`notCopied`); how many vault notes leave the index; the registry entry and stored
   absolute paths before and after; other places that name the old folder and stay as
   they are; `notes`; `blockers`. `caseMismatch` lists stored paths whose name the disk
   spells otherwise (`Fig.png` for `fig.png`): the copy would not find them, so the apply
   is blocked until you pass `--allow-case-mismatch`, which copies the file under both
   names.
4. Apply with the hash it prints. Each copy is checked by SHA-256 before the project is
   bound to it. The apply refuses while a web server runs. After an interruption the
   next dry run says `resuming`, and its `--apply` finishes the job.
5. Run `expnote check`, `expnote doctor` and `expnote attach verify ID`, start the web server and open some pages.
6. Run `expnote project verify-vault ID --from <the old project folder>`. It hashes every
   file there and the file at the same path in expnote's storage. Each is `held`,
   `differs` or `missing`; the exit code is 0 only when every file is held. Empty folders
   are not listed. A folder without files, or one that is not in the project folder of
   the old vault, is refused; `--any-folder` compares another one, such as a copy.
   Delete the folder only after exit 0, and only the folder you verified.

`project detach ID --undo` (dry run, then `--apply` with its hash) binds the project to
the old folder again while that exists. It copies nothing: `differentInVault` lists files
that the old folder lacks, which block it until you copy them there, or has otherwise.
Backups of a carrier migration made before `detach` can be restored only after `--undo`. After the folder is deleted, restore it from
your own copy first, or stay detached. Notes you write in the vault later are not part of
the project; cite one as an `obsidian` source with `vaultRoot`.

A store restored from a backup (one made before `detach`, or on another machine) names
files by the paths of that time; `backup pull` then warns `DETACH_REPAIR_NEEDED`, and
`project detach ID` shows and repairs them. Once a backup holds a detached project, an
older expnote refuses that remote (`BACKUP_SCHEMA_TOO_NEW`).

### Document ids

| Page | Id |
|---|---|
| methodology main document | `DOC-nnnn` |
| its supplement | `<document>/S<nn>` (stored as `<document>-S<nn>`) |
| plan, execution, result | the id in its frontmatter: `PLAN-001`, `PLAN-001-S1`, `RES-PLAN-001` |
| evidence page, its appendix | `EV-<plan id>-<n>`, `EV-<plan id>-<n>-A` (then `-A2`, …) |
| evidence without a plan | `EV-nnnn` |
| analysis or other project page | `AN-nnnn` |
| annotated Runs document | `RDOC-nnnn` |

Earlier versions gave every page a `DOC-` number. `project ids` replaces those
numbers in one project. The dry run (exit 4) changes nothing. It starts with a
summary (`data.summary`): the pages renamed per kind, the methodology documents
moved, every id that another document takes now or a later one will take (what it
named, what it names afterwards, and each text that mentions it), and the number of
blockers and problems. Read that before you apply. Then come every old and new id,
ids that collide or cannot be used as they are, the counters before and after, the
mentions of replaced ids, and the `planHash`. `--apply --expected-plan-hash HASH`
makes the change in one transaction after a copy of the store
(`annotations.sqlite.ids-<hash>.bak`), and rolls back if any reference would be lost.

Texts are not rewritten. Mentions are searched in the current text of registered
documents and in the annotations, records, decisions and TODOs. The dry run names
what it did not search (`data.notScanned`): earlier page versions, histories,
workflow states and receipts, unregistered Markdown files, run records and Runs
documents.

Methodology documents keep their numbers unless you give a floor:
`--compact-from DOC-0108` (or `108`) moves the methodology documents numbered above
the floor down, in order, into the free numbers at or above it. A document at or
below the floor never moves, and free numbers below it stay unused. When a
methodology document has the floor number, it keeps it and the numbers after it are
filled. With or without a floor, the next new document takes the number after the
highest methodology document. A number that `doc supplement-move` kept back is given
to no document.

A replaced id keeps working in commands, links, annotation addresses and page
addresses as long as no other document has the same number; a document that has the
number always wins. Pinned landmarks follow their document. Receipts, workflow
states, events and earlier page versions keep the ids they were written with.
To undo it, stop the web server and put the copy back in place of
`annotations.sqlite` (remove its `-wal` and `-shm` files).
The plan is recomputed under the write lock when you apply, so `--expected-plan-hash`
must still match: any edited note, new version of a registered document, pending
journal, conflict copy or failing `check` since the dry run refuses the apply.
Vault and split layouts are supported; a split project keeps its workflow state in
`decisions.sqlite`, its stored revisions and its roots through the migration, the
retirement and the restore. `--restore` returns the stores and the registry to the
backup's state (a store that did not exist then is removed again); work saved in
them since is discarded. `--retire-files` needs a migrated project, resumes an
interrupted retirement, and is refused on a restored backup.

Mixed-carrier policy: `--kind` migrates only the listed kinds. The project's
carrier stays `file` while an eligible kind is still in Markdown; documents already
moved are served from SQLite at once (and are written there), the rest stay files.
A later `project carrier --to sqlite` for the remaining kinds completes the move
and flips the carrier to `sqlite`. On a standalone project `storage` reports
`sqlite` for evidence and results, and the plan, evidence, result and execution
workflow commands work as on a split project.
Document switches. Which documents can be annotated and which can be edited in the
Web UI is the user's setting, `annotate` and `edit` for each of `plan`, `evidence`,
`result`, `analysis` and `runs_doc` (methodology documents are not switchable). The
built-in default allows annotating all of them and editing `plan`, `result`,
`analysis` and `runs_doc`; a layer overrides it, most specific first: the project
(`annotations.sqlite` meta), then the user's global file (`document-capabilities.toml`
in the config home). A document that is locked stays locked whatever the switches say:
a plan or result past `draft`, a `frozen` document, an earlier version, a document held
in a file, a linked (read-only) workspace.

```bash
expnote project doc-caps show [--project ID] [--json]
expnote project doc-caps set --kind KIND [--annotate on|off|inherit] [--edit on|off|inherit] [--scope project|global] [--project ID] [--apply]
```

`show` lists each kind's value, the layer it came from, and the locks. `set` is a dry
run (exit 4) until `--apply`, and applying is the user's act: an interactive terminal
and the kind typed back. From a script or an agent it is `USER_ONLY` (exit 5). Every
change is written to `events.jsonl`. The Web UI has the same switches in Settings >
Project > Documents (this project) and Settings > Personal > Defaults (all projects),
and writes them through `PUT /api/research/document-capabilities` and
`PUT /api/research/projects/{project}/document-capabilities`.

Annotations on plan, evidence, result and analysis documents stay available after a
project adopts the methodology model: they never join a round, batch, ruling, decision,
settlement or export, and show up only in `inbox` (`documentAnnotations`) and in
`doc inbox`. Annotations on a Runs document live in the workspace's own
`annotations.sqlite`; `expnote.sqlite` is not changed by them.

External source roots and `file` / `uri` sources. A `file` source cites a file under an
*external root*: a directory the user registered in `external-roots.json` in the config
home (a different file from `run-media.json`). A `uri` source cites a link and is never
fetched.

```bash
expnote project mount list [--json]
expnote project mount add ROOT_ID PATH [--label TEXT] [--apply] [--json]
expnote project mount remove ROOT_ID [--apply] [--json]
```

`list` is read only and open to agents. `add` and `remove` are the user's act: a dry
run (exit 4) until `--apply`, and applying needs an interactive terminal and the root id
typed back; from a script or an agent it is `USER_ONLY` (exit 5). Each change is written
to `events.jsonl`. A root id is `[A-Za-z0-9][A-Za-z0-9._-]{0,63}`. The directory must
exist, be at least two path components deep, not be a symbolic link, and be neither the
home directory (or a parent of it) nor inside or around the expnote config or data home.
A missing `external-roots.json` is empty; a corrupt one is `CONFIG_INVALID` (exit 6) and
is never overwritten.

A source is attached with `--file <root-id>:<relpath>` (the relative path stays inside
the root: no `..`, absolute path, NUL byte or symbolic link on the way; the file's
sha256 is snapshotted when it is attached) or `--uri URI` (schemes `https`, `http`,
`notion`, `obsidian` and `zotero` only; `--title` is required; never fetched, so always
`unchecked`), with `--title`, `--note`, `--location` and, for a uri, `--provider`. `--file`
is also an option of `finding add`. `source check REF` (and `check`) compares a file with
its live bytes: `ok`, `changed`, or `missing` (the file or its root is gone, or the path
now crosses a link). The Web UI opens a `file` source in the source viewer (UTF-8 text
up to 2 MiB; `SOURCE_FILE_TOO_LARGE`, HTTP 413, over it; `SOURCE_NOT_TEXT` for binary)
and links a `uri` source only for an allowed scheme, with `rel="noopener noreferrer"`.
Existing `markdown` and `obsidian` sources keep working.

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
expnote methodology restore-store [--from DIR|FILE] --apply
```

`export` without `--topic` writes the complete bundle; `--topic` with `--dest` is
the old round export. `export-store` writes one JSONL file per document, per topic
and for the project under `annotations/`; its `--json` data is `sha256` (over the
file hashes), `files` (their number) and `dryRun`. `restore-store` refuses its own
directory with `EXPORT_INCOMPLETE` when files are missing from it, and with
`--replace` lists the documents it would drop as `droppedDocs`. `export-store` and
`restore-store` carry the old discussion tables only and restore with `WARN STORE_RESTORE_PARTIAL`; the complete backup is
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
