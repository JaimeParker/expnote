(en-research-vault-hub)=

# Research vault

This page keeps its historical `research-vault` name (and URL) for backwards
compatibility. Here, `vault` means a plain local Markdown research folder: an
ordinary folder of Markdown files and figures, editable in any text or
Markdown editor. Obsidian is strictly optional — expnote works with zero
Obsidian app and zero `.obsidian/` directory — and the historical CLI/config
term `vault` (`--vault-root`, `--layout vault`) refers to that plain local
Markdown root, which *can optionally* be an Obsidian vault.

This page used to be the long research-vault guide. The material now lives in
shorter pages, each with one job; this page stays so an older link
(`research-vault.html`) still lands somewhere useful.

If you are new, read {doc}`Quickstart <start/quickstart>` first. It walks the
built-in sample end to end in about ten minutes.

## Where each part went

| If you came here for | Read |
|---|---|
| what lives in the research folder, what lives in SQLite, and who writes what | {doc}`Records and stores <concepts/records-and-stores>` |
| the plan → exec → evidence → result → review loop, and how a Finding closes it | {doc}`The research loop <concepts/research-loop>` |
| the run-registry side: topics, runs, analysis documents, benchmarks | {doc}`Run registry <concepts/run-registry>` |
| a full walkthrough with synthetic data, plan to confirmed result | {doc}`Research tutorial <tutorials/research>` |
| every command, option and group | {doc}`Command reference <reference/cli>` |
| the JSON printed by `--json`, and what `respond` accepts | {doc}`JSON envelope <reference/json-envelope>` |
| which backup is complete and how to restore it | {doc}`Backup and restore <guides/backup-and-restore>` |
| how the store migrates, and how to go back to older code | {doc}`Upgrade and rollback <guides/upgrade-and-rollback>` |
| where the files and SQLite stores actually are | {doc}`Storage layout <reference/storage-layout>` |
| the plan, exec-plan, evidence and result note shapes | {doc}`Plan, exec, evidence, result <templates/plan-exec-evidence-result>` |
| why a command refused | {doc}`Troubleshooting <guides/troubleshooting>` |
| the agent's side of a turn | {doc}`Agent protocol <guides/agent-protocol>` and {doc}`Discussion agent guide <guides/discussion-agent-guide>` |

## What changed, in one page

The old guide described a research folder where Markdown was the truth for everything a
human wrote, and where discussions were topics and rounds driven by `relay` and
`ack`. Three things moved:

**Records are records.** Rulings, Decisions, Questions, Findings, Risks, sources,
links, working agreements and glossary terms are rows in SQLite with typed ids
(`RUL-`, `DSN-`, `QST-`, `FND-`, `RSK-`, `WA-`, `TERM-`). Read them with
`methodology show`, `methodology decisions`, `methodology trace` and
`methodology map`; never by grepping files.

**Documents are not files.** A document's text, and every version of it,
lives in the store. Publishing (`methodology doc new` / `doc publish` /
`publish`) stores the body in `annotations.sqlite` (`doc_texts`) and creates
no Markdown document file on disk (the SQLite store, audit log `events.jsonl`,
and derived backups such as `ops/annotations.jsonl` update normally); readable
files are written only by explicit `doc export`, `methodology export`, or
user-only `promote`. A file changed on disk does not become a version or a
feedback item. See
{doc}`Documents and rounds <concepts/documents-and-rounds>`.

**`expnote methodology` is the command group.** `expnote discuss` is the same
app registered under the old name, so every old command line still parses. The
JSON envelope's `command` field names the group you invoked.

`methodology adopt` is the one-time, project-wide switch that archives the old
records as read-only, turns the old write commands and `respond` keys into
refusals, and makes the methodology records authoritative. Schema migration
(v12 → v14) is automatic and separate from adoption. Before adoption, the old
model keeps working unchanged.

| After adoption | Becomes |
|---|---|
| `relay`, `ack` | `RETIRED_COMMAND`; use `answers` with the user's words, and `methodology inbox` |
| `rulings`, `decisions` from the old model | archived, shown by `methodology show`; new Rulings are `ruling list` |
| `respond` keys `rulings`, `decisions`, `relayed`, `settle`, `ack`, `map`, `roadmap`, `replies`, `questions` | `USAGE_RETIRED_KEY`; use `records`, `links`, `answers`, `deliver` |
| `_expnote/ROADMAP.md`, `CONSENSUS.md`, `DECISIONS.md`, `main-decisions.jsonl` | frozen; `METHODOLOGY.md` in the export bundle is the current record |
| `decision answer` on a `DQ-` id | a `DSN-` id with the user's `--quote`/`--choice` |

A plan that is not exempt now needs a link before approval
(`methodology plan link` with the agent's prediction, or `methodology plan
request` with the user's request), and its produced Findings must be resolved
before it closes. Plans that existed at the v14 migration are exempt.

## Answers to the questions this page used to answer

**Where do my run records live?** In a run-registry workspace under the data
home, not in the research folder. Cite a run by id in an evidence note and open it in the
Web UI. See {doc}`Storage layout <reference/storage-layout>`.

**Where do decisions live?** Methodology Decisions (`DSN-`) are in the project's
methodology store. Execution decisions (`<PROJ>-DEC-`) are in the older decision
store, next to it, and are read for the plan exemption set. Neither is a note you
edit.

**Which backup should I take?** The export bundle (`methodology export`,
restored by `methodology restore-export`) is complete. The JSONL backup
(`export-store` / `restore-store`) carries the old discussion tables only and
restores with a `STORE_RESTORE_PARTIAL` warning. See
{doc}`Backup and restore <guides/backup-and-restore>`.

**How do I go back to older code?** There is no restore-backup command. Stop
every expnote process, move the current `annotations.sqlite` aside with its
`-wal` and `-shm`, copy `annotations.sqlite.v<N>.bak` over it, then run the old
code. Everything written after that backup is lost. See
{doc}`Upgrade and rollback <guides/upgrade-and-rollback>`.

**Can a project keep its material outside the research folder (`vault`)?** Yes — that is the split
layout, or an external discussions root set with `methodology root --set`. See
{doc}`Storage layout <reference/storage-layout>`.
