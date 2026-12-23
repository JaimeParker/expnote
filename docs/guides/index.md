# Guides

Operational guides. Each one covers a single job end to end: browsing a Web UI,
relaying the user's words, taking a backup, upgrading the store, or finding out
why a command refused.

Read {doc}`../tutorials/index` first if expnote is new; these pages assume you
already know what a run record, a methodology record and a document are
({doc}`../concepts/records-and-stores`).

## The guides

| Guide | Answers |
| --- | --- |
| {doc}`web-ui-runs` | How do I read and edit the Run Registry at `/`? Collections, runs, docs, benchmarks, charts. |
| {doc}`web-ui-research` | How do I read and use the Research Web UI at `/research/`? Overview, Methodology, records, the publish dialog. |
| {doc}`settings` | Where is each setting, whom does it apply to, what saves at once, and which ones are changed from the command line? |
| {doc}`run-templates` | How do I choose a template for a topic, record a robot evaluation, attach video and logs, and keep a versioned rig? |
| {doc}`run-templates-extending` | How do I write my own template, field type or page component? |
| {doc}`agent-protocol` | What is an agent allowed to do, with which flags, and in which order during a turn? |
| {doc}`backup-and-restore` | Which backup is complete, which is partial, and how do I restore each one? |
| {doc}`upgrade-and-rollback` | How does the store migrate, and how do I go back to older code safely? |
| {doc}`collection-rename` | MOC is now Collection: what was renamed, what the automatic migration does, and what to restart or update? |
| {doc}`doc-links` | How do `[[doc]]` and `[[title]]` links and backlinks work, and what does the schema 7 to 8 migration do to my workspace? |
| {doc}`troubleshooting` | Why did `validate`, `check`, `methodology check` or `doctor` complain, and what do I run next? |

The first two are for the person using the browser; the run-template guides cover
what a topic records and how to extend it. `agent-protocol` is for the
model running `expnote methodology`. The last four are for whoever keeps a
project alive over months.

## How the guides fit together

The user works in a browser, the agent works in a terminal, and both write to the
same SQLite stores:

- The Run Registry (`/`) reads the run workspace: collections, topics, runs, analysis
  documents and benchmark matrices.
- The Research Web UI (`/research/`) reads the research project: plans, exec
  plans, evidence, results, execution decisions, TODOs, and the methodology page
  where the user answers Decisions, approves Ruling texts and closes rounds.
- The agent records the user's words in the methodology store; the pages show
  them. Nothing on a page waits for a later confirmation.

{doc}`web-ui-runs` and {doc}`web-ui-research` describe what each page shows.
{doc}`agent-protocol` describes the terminal side of the same loop.

## Templates

Two pages are reusable starting points rather than narratives:

- {doc}`../templates/training-record-example` — a finished run record: purpose,
  relation, result, metadata and analysis, plus one cross-run document with a
  chart.
- {doc}`../templates/plan-exec-evidence-result` — the four research notes a plan
  moves through (plan, exec plan, evidence with its appendix, result), aligned
  with schema 3.

Copy them, replace the ids and the numbers, and delete the parts you do not need.

## Conventions used in every guide

- `expnote` reads `--project`, `--workspace` or the active project when a command
  needs one; a command typed in a guide is meant to be run as written.
- Every write previews: without `--apply` it prints what it would change and
  exits **4**. `--apply` commits, writes the audit event to `events.jsonl`, and
  exits 0.
- Add `--json` when you parse output. The envelope is the same for every command:
  see {doc}`../reference/json-envelope`.
- Exit codes are stable: 0 ok, 1 findings, 2 usage, 3 not found, 4 dry run with
  pending changes, 5 conflict or refused, 6 environment, 7 the user's words are
  missing or wrong ({doc}`../reference/errors-and-exit-codes`).
- Every error carries a `remediation` line. Follow it before reading further into
  this guide; most refusals name the exact command that clears them.

:::{note}
`docs/guides/discussion-agent-guide.md` is the long-form protocol reference for
`expnote methodology`, including the pre-adoption (`discuss`) model, the
`respond` file in full and the legacy ruling commands. These guides are the
task-oriented short form; where the two differ, the guide you are reading is the
newer description of the current model.
:::

## Where to go next

- First run through the loop with synthetic data: {doc}`../tutorials/index`.
- Every flag of every command: {doc}`../reference/cli`.
- Unknown ids, codes and terms: {doc}`../reference/glossary`.

```{toctree}
:maxdepth: 1
:hidden:

agent-protocol
backup-and-restore
upgrade-and-rollback
collection-rename
doc-links
troubleshooting
```
