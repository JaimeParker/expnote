(en-run-registry)=

# Run registry

The Run Registry answers one question well: *what did we try, and how did it
compare?* It is a SQLite database with a small, fixed shape, and it works on
its own — no research project, methodology store or vault is required.

## The shape: an ER diagram

```text
Workspace (one expnote.sqlite)
├── Collection 1 ──< Topic 1 ──< Run
│   │                   │
│   │                   └── 0..1 Run template (default: ml-rl)
│   └──< Analysis doc ── cites 0..* Run (of the same Collection)
└── Benchmark (workspace-level, no collection)
    ├── Task        (rows)
    ├── Algorithm   (columns)
    └── Cell        (one Task × one Algorithm) ──0..1 Run (finished or failed)
```

## Cardinality and scope

| Relationship | Cardinality | Where the rule is enforced |
| --- | --- | --- |
| Workspace → Collection | one to zero-or-many | collections live in one workspace database |
| Collection → Topic | one to zero-or-many | each topic has one `collection_id` foreign key |
| Topic → Run | one to zero-or-many | each run has one `topic_id` foreign key; a run inherits its collection through its topic |
| Run → Collection | many to one (through its topic) | there is no separate collection membership for runs |
| Topic → Run template | zero-or-one per topic (default `ml-rl`) | template selection on the topic |
| Analysis doc → Collection | many to one (each doc belongs to exactly one collection) | `docs.collection_id`; `expnote doc add` needs `--collection-id` |
| Analysis doc ↔ Run | many-to-many, restricted to the doc's collection | `doc_runs` join (`UNIQUE(doc_id, run_id)`); the CLI refuses a cited run from another collection |
| Benchmark → Task / Algorithm | one benchmark has many rows and many columns | benchmarks are workspace-level and have no `collection_id` |
| Cell → Run | each `(benchmark, task, algorithm)` cell holds at most one run; linking another replaces the link | `benchmark_cells` has `UNIQUE(benchmark_id, task_id, algo_id)` and the CLI accepts only `finished` or `failed` runs |
| Run ↔ Cell | one run may appear in more than one cell | the schema does not prohibit it |

An **empty cell** is information: it is the comparison you have not run yet.
A **run belongs to exactly one topic**, and **a topic to exactly one
collection**; deeper nesting is deliberately absent.

## A run's five fields

`Purpose`, `Relation`, `Result`, `Analysis` and `Metadata` are columns or JSON
on the run row in `expnote.sqlite`. `Status` (`running`, `finished`, `failed`)
is a separate column. Methodology's Plan/Evidence/Result workflow does not fill
these fields automatically.

| Field | Where it lives | Who writes it |
| --- | --- | --- |
| `Purpose` | `runs.purpose` in SQLite | whoever records or edits the run via `expnote run add/update` (user or agent) or edits the run page in the Web UI |
| `Relation` | `runs.relation` | same; `[[run_id]]` references render as links to that run |
| `Result` | `runs.result` | same; one headline metric plus its evaluation scope |
| `Analysis` | `runs.analysis` | same; per-run observations, appended over time with `--append-analysis` |
| `Metadata` | `runs.metadata_json` | same; typed JSON via `--meta key=value` or `--meta-json`; templates validate and display it |

Example:

```bash
expnote run add --workspace my-runs --collection-id main \
  --topic "Pendulum reproduction" --run-id sac00001 \
  --purpose "Check whether SAC reaches the target on Pendulum-v1" \
  --relation "Baseline for the PPO run" --status running \
  --meta arm=sac --meta env_id=Pendulum-v1 --meta seed=1

expnote run update sac00001 --workspace my-runs --status finished \
  --result "Mean return -168 over 10 evaluation episodes" \
  --append-analysis "Same evaluation setup for PPO."
```

`run query` filters on status, topic, collection and metadata; `run stats`
summarises; `run diff` compares two records field by field. `run delete` is a
soft delete: the record disappears from lists, queries, benchmarks and
projections while the row stays for the audit trail.

## Analysis documents and charts

An **analysis document** is a cross-run write-up stored in the registry. It
belongs to **one collection** and may cite zero or more runs **of that same
collection**; the same run may be cited by several documents.

```bash
expnote doc add --workspace my-runs --doc-id two-arms --collection-id main \
  --title "Two-arm analysis" --run-id sac00001 --run-id ppo00001 \
  --body-file body.md
```

The Markdown body is stored in SQLite. Chart placeholders in it use
`{{ chart:<id> }}`, while the chart definition and data live next to the
document under the workspace directory:

```text
<workspace-dir>/doc-assets/<doc-id>/
  charts.json
  returns.csv
  kl.csv
```

`charts.json` is a JSON array of chart objects. A `series` chart reads a `.csv`
or `.npz` source and names `x` and the `y` columns; the data is rendered by the
Web UI (CSV series need no plotting library; `.npz` needs numpy). The built-in
sample ships `t2p-analysis`, a collection-level document citing its four toy
runs and drawing charts from `returns.csv` and `kl.csv`.

## Benchmarks

A **benchmark** is a workspace-level matrix: **tasks are rows, algorithms are
columns**, and each populated cell links one run.

```bash
expnote benchmark add --workspace my-runs --benchmark-id suite --title "Control suite"
expnote benchmark task add suite --workspace my-runs --title Pendulum-v1
expnote benchmark algo add suite --workspace my-runs --title SAC
expnote benchmark link suite sac00001 --workspace my-runs \
  --task Pendulum-v1 --algo SAC
expnote benchmark matrix suite --workspace my-runs
```

- A cell accepts only a `finished` or `failed` run.
- Linking another run to the same cell **replaces** the link, so a cell always
  holds the run you mean it to.
- An empty cell means "not run yet". The built-in sample's `trpo-vs-ppo` is two
  tasks × three algorithms, with two cells filled and four left open.

A benchmark has no collection: it is scoped to the whole workspace. A document,
by contrast, belongs to one collection.

## Run templates

A topic may select a **run template** (`expnote topic add ... --template ID`;
the default is `ml-rl`). A template changes typed metadata validation and which
sections, list columns and status labels the run page shows; it does not change
the five base fields of a run. The sample's second topic applies
`robotics-policy-eval` to its two robotics runs. See
{doc}`../guides/run-templates` for choosing one and
{doc}`../guides/run-templates-extending` for authoring one.

:::{note}
**Two kinds of topic.** A **Runs topic** (this page) is a grouping of runs
inside one collection, stored in the run workspace. A **Methodology topic**
(discussion topic) is a dated container (`YYYYMMDD_<slug>`) inside a research
project, holding rounds, documents and annotations in the methodology store.
They never share IDs or tables. See {doc}`documents-and-rounds`.
:::

:::{note}
**Three things called Analysis.** (1) The per-run `Analysis` field on a run row
(commentary about that execution). (2) A **Runs analysis document** — the
collection-level write-up with charts described above. (3) A research summary
**Analysis** — a project-level Overview document in the Research SOP that
synthesises across Results. See {doc}`evidence-result-analysis`.
:::

## Workspaces

A workspace is one registry: `expnote.sqlite`, `events.jsonl`, and its document
assets under `~/.local/share/expnote/workspaces/<name>/`.

```bash
expnote init --workspace my-runs
expnote workspace list
expnote workspace use my-runs        # the default for later commands
expnote run list                     # no --workspace needed now
expnote workspace pack my-runs.tar.gz    # move it to another machine
expnote workspace unpack my-runs.tar.gz
```

`--workspace <name>` and `--workspace-dir <path>` override the active workspace
on any command, which is what scripts should do rather than relying on state.
The workspace needs nothing else: a research project can link it by name later
via `expnote project init --workspace my-runs`, without moving any run record.
The SOP's execution step binds existing runs with
`expnote exec advance EXEC --to running --run RUN_ID`; see
{doc}`../sop/index`.

## The Web UI

`expnote web` serves the registry at `/`: collections, topics, runs, analysis
documents with their charts, and benchmark matrices with clickable cells. It is
a view over the same SQLite rows — every action it offers has a command behind
it, and `--json` prints the same data. The tour is in
{doc}`../guides/web-ui-runs`; where the files live is in
{doc}`../reference/storage-layout`.

## Next

- {doc}`../tutorials/experiments` — record a small study from scratch, then
  compare it with the sample.
- {doc}`../runs/index` — the function-1 hub.
- {doc}`records-and-stores` — how the registry meets the research stores.
- {doc}`../guides/run-templates` — templates, rigs and media.
