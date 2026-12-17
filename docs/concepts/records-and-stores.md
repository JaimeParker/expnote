(en-records-and-stores)=

# Records and stores

expnote keeps the *records* of an experiment in SQLite and the *notes* about it
in Markdown. The split is deliberate: records need queries, links and
constraints; notes need to be readable in any editor and editable by hand.

```{figure} ../_static/img/three-stores.svg
:alt: Three stores side by side — the run workspace SQLite store under workspaces/<name>/, the research state SQLite store under projects/<project>/ with annotations.sqlite, decisions.sqlite and revisions/ as a legacy compatibility cache, and the plain local Markdown folder (Obsidian optional) with plans/, evidence/, results/ and the derived ops/decisions.jsonl backup — with separate export and backup routes: workspace pack for runs, methodology export for the methodology bundle, and your own copy or Git for authored Markdown notes.
:width: 100%

Three stores, one rule: no SQLite file ever lives inside the research folder, so the notes
stay readable with no expnote installed.
```

## What lives where

| Fact | Store | Authoritative copy | Edited with |
| --- | --- | --- | --- |
| a run, its purpose, result, metadata | run registry (`expnote.sqlite`) | SQLite | `expnote run add/update`, the runs UI |
| a topic, a collection, artifacts, run relations | run registry | SQLite | `expnote topic`, `expnote collection`, `expnote artifact` |
| an analysis document over several runs | run registry | SQLite (body + chart definitions) | `expnote doc add/update`, the document page |
| a benchmark's tasks, algorithms and cells | run registry | SQLite | `expnote benchmark` |
| a plan, exec plan, evidence page, result, deviation | research folder (`vault`; any plain local folder; no `.obsidian/` required) | the Markdown file where it lives on disk | your editor, then `expnote check` |
| an approval, a rules freeze, a close | decision store (`decisions.sqlite`, with a derived `ops/decisions.jsonl` backup) | SQLite, exported on write | `expnote plan`, `expnote exec`, `expnote decision` |
| a Ruling, Decision, Question, Finding, Risk, agreement, term | methodology store (`annotations.sqlite`) | SQLite | `expnote methodology`, the methodology page |
| a methodology document and its versions | methodology store | SQLite | `methodology doc new/publish` |
| what was written, by whom, when | `events.jsonl` next to each store | append-only file | nothing: read it |

Two rules follow, and they answer most "why did that happen?" questions:

1. **A record is not a file.** Editing a run's result through the CLI does not
   touch any note. Editing a plan's front matter by hand is the only way to
   change a plan, because the vault is where plans live.
2. **A methodology document is not a file either.** Publishing (`methodology doc
   new` / `doc publish` / `publish`) stores its text, and every version of it, in
   `annotations.sqlite` (`doc_texts`) and creates no Markdown document file on
   disk. Readable files appear only on explicit `doc export`, `methodology
   export`, or user-only `promote`.
3. **One source of truth per fact, never two-way sync.** Methodology
   discussions and documents live directly in SQLite (`annotations.sqlite`),
   while the authored research-loop notes (`PLAN-*`, `exec--*`, `EV--*`,
   `RES--*`) are saved as ordinary Markdown files in the local project
   directory and expnote reads and indexes them by path — handy for Obsidian
   or Obsidian MCP users who choose them. There is no generic external-channel
   importer: review natively in the Web UI, or tell the agent your feedback or
   decision in the terminal so the agent records your exact words via
   `--quote` / `--choice` on supported commands; `methodology doc
   import-comments` only imports explicit `by user:` passages from a Markdown
   copy. Exporting to Obsidian/Markdown is optional, and no `.obsidian/`
   folder is required.

## The two ID spaces

expnote mints short, readable ids and never reuses one.

| Prefix | Kind | Minted by |
| --- | --- | --- |
| `PLAN-001`, `PLAN-001-S1` | plan, execution stage | `expnote plan next-id`, `expnote new plan` |
| `EV--PLAN-001 …`, `RES-PLAN-001` | evidence page, result | `expnote new ev`, `expnote new res` |
| `<PROJECT>-DEC-0001` | plan-execution decision | `expnote decision new` with the profile's `decisions.id_prefix` |
| `RUL-0001`, `DSN-0001`, `QST-0001`, `FND-0001`, `RSK-0001` | methodology records | the methodology store |
| `WA-0001`, `TERM-0001` | working agreement, glossary term | the methodology store |
| `DOC-0001`, `DOC-0001/ANN-1`, `ANN-0001`, `BAT-0001` | document, annotation address, annotation (legacy id), batch | the methodology store |
| `<topic>#1` | round of a discussion topic | `methodology round open` |
| `run00001`, `t2p-ppo-s1` | run | you, or the workspace |

The `<PROJECT>-DEC-` single space is why {doc}`../start/mental-model` separates
the two kinds of decision: a `DSN-` answers *what the method is*, a
`<PROJECT>-DEC-` records *that a step was authorized*.

## Store layout on disk

```text
~/.config/expnote/
├── config.toml                  # workspaces, active workspace
└── projects.toml                # research projects, vault roots

~/.local/share/expnote/
├── workspaces/<name>/           # one run registry
│   ├── expnote.sqlite
│   ├── events.jsonl
│   ├── analyses/  notes/  doc-assets/
└── research/
    ├── projects/<project>/      # one research project
    │   ├── annotations.sqlite   # methodology store
    │   ├── decisions.sqlite     # decision store
    │   ├── events.jsonl
    │   └── backups/
    └── index/<vault-id>/        # rebuilt note index

<your vault>/
└── Research/<project>/          # the notes: profile, plans, ops, evidence, results
```

The research folder is a normal folder and can be version-controlled or synced with
whatever you already use. expnote never runs `git` and never writes to the store
from a sync of the research folder: it *reads* the research folder and indexes it.

## Authored, generated, exported

| Kind | Example | Who may change it |
| --- | --- | --- |
| authored | `PLAN-001--….md`, the project profile | you; expnote reads it |
| generated in place | `_expnote/FEEDBACK.md`, `GLOSSARY.md`, `DIAGRAMS.md` | expnote; do not hand-edit |
| exported | `METHODOLOGY.md`, `topics/<topic>/…md`, `doc export` output | expnote writes, you commit |

After `methodology adopt`, the older generated files (`ROADMAP.md`,
`CONSENSUS.md`, `DECISIONS.md`, `main-decisions.jsonl`) stop being regenerated
and keep their adoption content.

## Keep the stores out of the vault

No SQLite file ever lives inside the research folder: the stores are in the expnote data
home, and the research folder holds Markdown only. That keeps backups, sync and git
reasonable, and it means a research folder can be opened, read and diffed with no expnote
installed.

## Next

- {doc}`run-registry` — the schema you actually touch, for experiments.
- {doc}`documents-and-rounds` — the one place where "document" means something
  different from "file".
- {doc}`../reference/storage-layout` — the same layout with every file named.
