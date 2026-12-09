(en-quickstart)=

# Quickstart: the built-in sample

Ten minutes, one command, no data of your own. expnote ships a small research
project — a synthetic TRPO to PPO-clip comparison — with four runs, a benchmark
matrix, a closed plan and a methodology store that has three items waiting for
the user. Every number in it is synthetic and labelled as such.

Run the commands in one shell, from the checkout you installed in
{doc}`install`.

## 1. Materialize the sample

::::{tab-set}

:::{tab-item} Command

```bash
expnote demo init
```

:::

:::{tab-item} Expected output

```text
sample ready: <data home>/expnote/demos/trpo-to-ppo
project: ppo  workspace: ppo-runs
next: expnote check --project ppo ; expnote web --demo
```

:::

::::

This writes the sample under the expnote data home and registers two things:

- research project **`ppo`** ("TRPO to PPO") over the ordinary local
  Markdown folder in `.../demos/trpo-to-ppo/vault` — a plain folder that
  can optionally be opened in Obsidian, with no `.obsidian/` required;
- run-registry workspace **`ppo-runs`** with four runs, one analysis document
  and one benchmark.

It never overwrites an existing project (a registered `ppo` gives
`PROJECT_ID_TAKEN`) and never makes itself your active project or workspace.
`expnote demo init --json` prints the paths and counts with stable keys.
`expnote demo reset` rebuilds it; `expnote demo remove` deletes it.

## 2. Open the two Web UIs

::::{tab-set}

:::{tab-item} Command

```bash
expnote web --demo
```

:::

:::{tab-item} Expected output

```text
expnote demo: <data home>/expnote/demos/trpo-to-ppo
expnote web: http://localhost:8765
```

:::

::::

The command prints `http://127.0.0.1:8765/` and opens it. One server, two
applications:

| Path | What it serves |
| --- | --- |
| `/` | runs and benchmarks: the register of experiments |
| `/research/` | research and methodology: plans, evidence, results, the methodology page |

`expnote demo open` is the same thing. Press **Ctrl+C** when you finish.

Things worth clicking:

- **Runs** — `t2p-trpo-s1`, `t2p-trpo-s2`, `t2p-ppo-s1`, `t2p-ppo-s2`: two arms,
  two seeds each, metadata `synthetic=true`.
- **Benchmarks** — `trpo-vs-ppo`: one task, two algorithms linked, and an
  `Adaptive-KL` column still empty, which is how the UI shows what has not been
  run yet.
- **Analysis document** `t2p-analysis` — a cross-run write-up with two charts
  drawn from the standard-library CSV series `returns.csv` and `kl.csv`.
- **Research project `ppo`** — topic `20260105_trpo-to-ppo` with `DOC-0001`
  (rewritten to v2 after an annotation batch), `PLAN-001` closed, and the
  methodology page: `RUL-0003` proposed, `DSN-0002` open, `DSN-0001` under
  review after the confirmed readout.

## 3. Read the same state from the CLI

Every page has a command behind it. This is the point of expnote: the Web UI is
a view, and the records are the source of truth.

```bash
expnote check --project ppo
expnote methodology status --project ppo
expnote methodology inbox --project ppo
expnote methodology trace DSN-0001 --project ppo
expnote plan list --project ppo
```

`expnote check` checks the project's research notes and cross-record links. `methodology status` prints adoption
details and counts. `methodology inbox` is what an agent reads at the start of a
turn: the user's answers since the last cursor and the records under review.
`methodology trace` follows one Decision — its words, sources, findings for and
against it, the plans that test it, and what depends on it.

Add `--json` to any of them for a stable envelope (`ok`, `command`, `data`,
`warnings`); add `--project ppo` when the project is not the active one.

## 4. Make one change as the user

The user's acts take the user's own words. This is deliberate: an agent may
transcribe a decision, but not invent one. Watch the guard first:

```bash
expnote methodology decision answer DSN-0002 --option eps3 --project ppo \
  --agent demo-agent
```

That is refused with `USER_WORDS_REQUIRED` and exit code 7. Now pass the user's
sentence, and note that the write is still a dry run:

```bash
expnote methodology decision answer DSN-0002 --option eps3 --project ppo \
  --agent demo-agent \
  --quote "Go with the epsilon sweep for the next comparison."
```

Exit code 4, `"applied": false`: the change is previewed, not written. Add
`--apply` to write it, and `methodology show DSN-0002 --project ppo` to read it
back. The same rule covers every user act: `--quote` (one sentence),
`--choice` (the terminal dialog as JSON) or `--choice-file`. See
{doc}`../concepts/authorship`.

## 5. Clean up

```bash
expnote demo remove
```

That deletes the sample's folder, its state and its registrations. Your own
projects and workspaces are untouched.

## Where to go next

| I want to | Start here |
| --- | --- |
| record my own training runs and compare them | {doc}`../tutorials/experiments` |
| run a full plan-to-finding loop with a research project | {doc}`../tutorials/research` |
| understand the pieces before using them | {doc}`mental-model` |
| point an AI agent at the same records | {doc}`../guides/agent-protocol` |
| keep backups and move a workspace to another machine | {doc}`../guides/backup-and-restore` |
