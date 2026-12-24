(en-mental-model)=

# Overview: the two functions

expnote does two jobs, and you can use either without the other:

1. **Experiment & training logs (Run Registry)** — a queryable SQLite record of
   what you ran, what it scored, and how it compared.
2. **Research SOP (Methodology)** — the paper trail of how a study's method
   evolved: Methodology → Plan → Runs → Evidence/Result → Analysis → back to
   Methodology.

## Function 1: Experiment & training logs

**Use it** whenever you want to remember an experiment or training run: its
purpose, what it was compared against, its headline result, notes, and typed
metadata. Group runs into a topic inside a collection, write cross-run
**analysis documents** whose charts are backed by CSV or NPZ data, and compare
arms in a task × algorithm **benchmark matrix** where an empty cell means "not
run yet".

It works on its own: `expnote init --workspace my-runs`, `run`, `benchmark`,
`doc` and the Web UI at `/` need no research project, no methodology store and
no vault. Plenty of projects stop there.

Details: {doc}`../runs/index` (hub), {doc}`../concepts/run-registry`
(relationships and fields), and {doc}`../tutorials/experiments` (worked
example).

## Function 2: Research SOP

**Use it** when a study needs more than a log: a remembered method, pending
decisions, approvals, and evidence that can be traced to a pre-registered plan.
A research project keeps a **Blueprint** of the whole method, discussion topics
and rounds that turn questions into Decisions and Rulings, **Plans** that state
what they test before running, frozen **execution** steps, labelled **Evidence**
and a confirmed **Result**, then Findings and an optional summary **Analysis**
that feed back into the Methodology for the next round. A project can use its
own local Markdown folder or be standalone (`layout: managed`, documents
carried in SQLite); neither needs a vault.

It lives in the Research Web UI at `/research/` and the `expnote methodology`
command group.

Details: {doc}`../sop/index` (hub), {doc}`../concepts/research-loop` (the
seven-step loop), and {doc}`../tutorials/research` (read a finished cycle).

## How the two connect

```text
Research SOP (research project)                  Run Registry (run workspace)
────────────────────────────────────────         ────────────────────────────
Blueprint → discussion topic → round             collection → topic → run
        ↓                                                 ▲
      Plan (pre-registered, says what it tests)           │
        ↓                                                 │
   EXEC stage ── expnote exec advance EXEC --to running --run RUN_ID
        ↓
   Evidence ── cites only runs bound to that EXEC ──► Result → Finding
        ↓
   optional summary Analysis ──► back to Methodology (next round, Blueprint)
```

The Run Registry stands alone and never needs a research project. A research
project can link one or more run workspaces by name, and the connection is
explicit: an execution step binds existing registry runs with
`expnote exec advance EXEC --to running --run RUN_ID`. Evidence may only cite
runs bound to its execution; the SOP never creates, launches or edits runs.

## Who acts

expnote is built for a person working with an agent, and the split is enforced:

| Who | Does |
| --- | --- |
| **The user (you)** | Settles the acts that carry your judgment: answering a Decision, approving or rejecting a Ruling text or Blueprint revision, agreeing or retiring a term or working agreement, dropping a Question, reviewing/confirming a Result (which confirms its Evidence labels), closing a round or plan, and promoting a round into the research folder. |
| **The agent** | Reads the state (`methodology inbox`, `expnote next`), records what it found, drafts documents, plans, evidence (labels included) and results, proposes Rulings/terms/risks/questions, and links plans to what they test. |

The agent names itself on every write (`--agent <model>`). A user act carries
your own words verbatim (`--quote` or `--choice` for methodology acts;
`--authorization` for workflow acts such as `decision set`, `res review` and
`plan close`; or a Web UI click). Without those words the command is refused
with `USER_WORDS_REQUIRED` (exit code 7). Writes preview by default and need
`--apply`. The full protocol is in {doc}`../concepts/authorship`.

## Two Web apps, one server

`expnote web` serves both applications on `127.0.0.1`:

| Path | What it serves |
| --- | --- |
| `/` | **Run Registry** — runs, analysis documents with charts, and benchmark matrices. |
| `/research/` | **Research SOP** — projects, Overview, Methodology, Blueprint, discussion topics, documents and annotations, plans, evidence and results. |

Both are views over the same local stores: anything a page shows, a command
prints, and anything a command writes, the next page load shows.

## Where the facts live

The Run Registry, the methodology records and the decision store are SQLite
databases. The authored research-loop documents (`PLAN`, `exec`, `EV`, `RES`,
Analysis) live either as Markdown files in a project's local research folder
(`vault` or `split` layout) or, in a standalone `managed` project, as rows in
`annotations.sqlite`, shown by their own ids (`PLAN-001`, `EV-PLAN-001-1`).

The built-in sample project `ppo` is standalone (`layout: managed`,
`carrier: sqlite`): its state is under
`$EXPNOTE_DATA_HOME/expnote/research/projects/ppo` (`profile.md`,
`images/trpo-vs-ppo.svg`, `evidence/curve.json`, `ops/` backups and the SQLite
stores), its workspace is
`$EXPNOTE_DATA_HOME/expnote/workspaces/ppo-runs`, and the demo root
`$EXPNOTE_DATA_HOME/expnote/demos/trpo-to-ppo` holds the marker and the
methodology bundle. No vault folder is involved.

A vault project's research folder is a plain local folder of Markdown —
Obsidian is optional, and the full Obsidian, plain-folder and importer answer
is in {doc}`faq`. For which store holds which fact, the two ID spaces and the
disk layout, see {doc}`../concepts/records-and-stores`.

## Next

- {doc}`quickstart` — ten minutes on the built-in sample.
- {doc}`../runs/index` — start with experiment and training logs.
- {doc}`../sop/index` — start with the research SOP.
- {doc}`../reference/glossary` — short definitions, including the two kinds of
  topic and the three things called Analysis.
