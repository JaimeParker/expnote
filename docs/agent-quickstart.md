(en-agent-quickstart-hub)=

# Agent quickstart

This page used to be the long agent quickstart. The agent-facing material now
lives in dedicated pages; this page stays so an older link
(`agent-quickstart.html`) still lands somewhere useful.

If you can only run commands and cannot read this repository, start with the
built-in guide:

```bash
expnote guide agent --json
```

Without an installation, use:

```bash
PYTHONPATH=. python -m expnote.cli guide agent --json
```

## Read these, in this order

{doc}`Agent protocol <guides/agent-protocol>`
: What an agent may do, with which flags, and in which order during a turn. Start
  here.

{doc}`Command reference <reference/cli>`
: Every command and option, grouped by capability layer, including the commands
  retired after adoption.

{doc}`JSON envelope <reference/json-envelope>`
: The envelope `--json` prints, the dry-run contract (`--apply` / exit `4` /
  `applied: false`), and the exact `respond` YAML, `--choice` JSON and `--source`
  JSON schemas.

{doc}`Discussion agent guide <guides/discussion-agent-guide>`
: The long-form guide for the agent that runs methodology discussions with the
  user: rules, review by exception, `by user:` parsing, summaries.

{doc}`Errors and exit codes <reference/errors-and-exit-codes>`
: The eight exit codes and the codes you will actually hit.

{doc}`Quickstart <start/quickstart>`
: The built-in sample; the fastest way to see a correct project.

{doc}`Training record example <templates/training-record-example>`
: A complete run record with good Purpose, Relation, Result, Analysis and
  Metadata.

{doc}`Research tutorial <tutorials/research>`
: A full plan-to-result walkthrough with synthetic data.

## Where each part of the old page went

| Old section | Now |
|---|---|
| Core Rules | {doc}`Agent protocol <guides/agent-protocol>` |
| Methodology Records and Discussions, records and authorship, documents, the respond file, the page and the export bundle | {doc}`Discussion agent guide <guides/discussion-agent-guide>` and {doc}`Methodology records <concepts/methodology-records>` |
| Minimal Workflow | {doc}`Quickstart <start/quickstart>` and {doc}`Experiments tutorial <tutorials/experiments>` |
| TensorBoard Charts in the Web UI | {doc}`Run Registry Web UI <guides/web-ui-runs>` |
| Good Run Record Template | {doc}`Training record example <templates/training-record-example>` |
| Query Records, Cross-run Documents, Benchmarks | {doc}`Run registry <concepts/run-registry>`, plus {doc}`Command reference <reference/cli>` for the exact options |
| Handoff Checklist | {doc}`Agent protocol <guides/agent-protocol>` |

## The rules that matter most

- **SQLite is the source of truth.** Edit `Purpose`, `Relation`, `Result`,
  `Metadata` and `Analysis` through commands, not by rewriting projections.
- **`expnote methodology` is the group.** `expnote discuss` is the same app under
  the old name; every old command line still parses, and the envelope's `command`
  field names the group you invoked.
- **Every write previews.** Without `--apply` the command runs on an in-memory
  copy, exits `4` and reports `"applied": false`. That is not an error.
- **Name your model.** Agent acts need `--agent <model>` (stored as
  `agent:<model>`) or `EXPNOTE_ACTOR=agent:<model>`; `user`, `web` and `system`
  are refused (`USAGE_BAD_ACTOR`).
- **Never write the user's words yourself.** A user act takes exactly one of
  `--quote "<their sentence, verbatim>"`, `--choice "<dialog JSON>"` or
  `--choice-file FILE`, and is refused without one (`USER_WORDS_REQUIRED`, exit
  `7`). Do not complete, translate, shorten or paraphrase their sentence, and
  never treat silence as consent.
- **One turn, one audit line.** Every mutating command appends an event to
  `events.jsonl`.
- **Use `expnote workspace use <name>` once**, or pass `--workspace <name>` on
  follow-up run-registry commands. There is no `$EXPNOTE_WORKSPACE`; see
  {doc}`Environment variables <reference/env-vars>`.

## The shortest useful loop

```bash
expnote methodology inbox --json          # what waits at the start of a turn
expnote methodology status --json         # adoption details and counts
expnote methodology decisions --json      # also questions, risks, agreements, ruling list
expnote methodology show DSN-0001 --record
expnote methodology trace DSN-0001
expnote methodology map --format json
expnote methodology check --json          # exit 1 on a FAIL
```

A plan that is not exempt needs a link before approval, and its produced
Findings must be resolved before it closes:

```bash
expnote methodology plan link PLAN-1 --tests DSN-0001 --prediction "…" --apply --agent <model>
expnote methodology finding add --plan PLAN-1 --statement "…" --grade toy --source '{"kind": "markdown", "target": "/abs/note.md"}' --apply --agent <model>
```

See {doc}`The research loop <concepts/research-loop>` for the full cycle and
{doc}`Agent protocol <guides/agent-protocol>` for the turn order.
