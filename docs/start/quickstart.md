(en-quickstart)=

# Quickstart: the built-in sample

Ten minutes, one command, no data of your own. expnote ships a small research
project — a synthetic TRPO to PPO-clip comparison with six runs across two
topics, a benchmark matrix, a closed plan, a Blueprint with approved v1 plus a
waiting v2 proposal, and a methodology store with three proposed glossary terms
waiting for the user. Every number in it is synthetic and labelled as such.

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

- research project **`ppo`** ("TRPO to PPO"), a standalone (`layout: managed`,
  `carrier: sqlite`) project: its `profile.md`, figure `trpo-vs-ppo.svg`,
  `evidence/curve.json`, `ops/` backups and SQLite stores live under
  `<data home>/expnote/research/projects/ppo`; the sample root
  `.../demos/trpo-to-ppo` holds the marker and the restored methodology-bundle
  copy, with no vault folder;
- run-registry workspace **`ppo-runs`** with six runs, two topics, one analysis
  document and one benchmark under `<data home>/expnote/workspaces/ppo-runs`.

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

The command prints `http://localhost:8765` and opens it. One server, two
applications:

| Path | What it serves |
| --- | --- |
| `/` | runs and benchmarks: the register of experiments |
| `/research/` | research and methodology: plans, evidence, results, the methodology page, Blueprint |

`expnote demo open` is the same thing. Press **Ctrl+C** when you finish.

Things worth clicking:

- **Runs** — six finished runs in two topics: four toy runs
  (`t2p-trpo-s1`, `t2p-trpo-s2`, `t2p-ppo-s1`, `t2p-ppo-s2`, two arms × two
  seeds, metadata `synthetic=true`), and two robotics evaluation runs
  (`rt-eval-a`, `rt-eval-b`) in the topic *Arm policy evaluation (robotics)*,
  which uses the `robotics-policy-eval` template and pins rig `demo-arm`
  revisions 1 and 2.
- **Benchmarks** — `trpo-vs-ppo`: two task rows (*Toy locomotion*,
  *Adaptive-KL*) × three algorithm columns (TRPO, PPO-clip, Adaptive-KL). The
  *Toy locomotion* cells for TRPO and PPO-clip are linked to `t2p-trpo-s2` and
  `t2p-ppo-s2`; the other four cells are empty, which is how the UI shows what
  has not been run yet.
- **Analysis document** `t2p-analysis` — *Two-arm analysis*, linked to the four
  toy runs, with two charts drawn from the standard-library CSV series
  `returns.csv` and `kl.csv`.
- **Research project `ppo`** — topic `20260105_trpo-to-ppo` (closed round with
  `DOC-0001` rewritten to v2 after an annotation batch and `DOC-0002` its round
  summary) plus the open topic *Epsilon or KL-penalty* (`DOC-0003`, literature
  notes). `PLAN-001` is closed: approved by `PPO-DEC-0001`, `PLAN-001-S1`
  frozen under `PPO-DEC-0002` and bound to four finished runs, `EV--PLAN-001`
  registered from `evidence/curve.json` and labelled, `RES-PLAN-001` reviewed
  and confirmed, and `PPO-DEC-0003` closed the plan. `PLAN-002` is draft and
  `PPO-DEC-0004` is proposed for it. The methodology page shows `RUL-0003`
  proposed, `QST-0002` open, `WA-0001` proposed, `DSN-0002` open, `DSN-0001`
  under review, and three proposed glossary terms (`TERM-0001` …
  `TERM-0003`) in the glossary.
- **Blueprint** at `#/p/ppo/methodology/blueprint` — approved v1 (seven steps
  over three phases × three parts) plus a waiting v2 proposal that adds a
  write-up step and a later longer-runs step and tightens the update-rule
  wording. The queue links to it, and approving the proposal is a user act.

## 3. Read the same state from the CLI

Every page has a command behind it. This is the point of expnote: the Web UI is
a view, and the records are the source of truth.

```bash
expnote check --project ppo
expnote methodology status --project ppo
expnote methodology inbox --project ppo
expnote methodology trace DSN-0001 --project ppo
expnote methodology blueprint show --project ppo --format markdown
expnote methodology glossary list --project ppo
expnote plan list --project ppo
```

`expnote check` checks the project's research notes and cross-record links.
`methodology status` prints adoption details and counts. `methodology inbox` is
what an agent reads at the start of a turn: the user's answers since the last
cursor and the records under review. `methodology trace` follows one Decision —
its words, sources, findings for and against it, the plans that test it, and
what depends on it. `methodology blueprint show` prints the approved Blueprint
and records the waiting proposal. `methodology glossary list` shows the three
proposed terms.

Add `--json` to any of them for a stable envelope (`ok`, `command`, `data`,
`warnings`); add `--project ppo` when the project is not the active one.

## 4. Make one change as the user

The user's own route is the Web UI. When an agent relays your words in the
CLI it names itself with `--agent <model>` and carries those words verbatim.
This is deliberate: an agent may transcribe a decision, but not invent one.
Watch the guard first:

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
`--choice` (the terminal dialog as JSON) or `--choice-file`. Workflow acts
such as `decision set`, `res review` and `plan close` take the user's words
with `--authorization`. See {doc}`../concepts/authorship`.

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
| understand the two functions and how they connect | {doc}`mental-model` |
| read a full plan-to-finding loop with a research project | {doc}`../tutorials/research` |
| point an AI agent at the same records | {doc}`../guides/agent-protocol` |
| keep backups and move a workspace to another machine | {doc}`../guides/backup-and-restore` |
