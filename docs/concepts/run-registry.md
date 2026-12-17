(en-run-registry)=

# Run registry

The run registry answers one question well: *what did we try, and how did it
compare?* It is a SQLite database with a small, fixed shape.

## The shape

```text
workspace
└── collection     a named group of topics ("Control experiments")
    └── topic      one experimental question ("Pendulum reproduction")
        └── run    one execution: a seed, a config, a result ("sac00001")
            ├── artifact    a file produced by the run
            ├── relation    "compare with [[sac00001]]"
            └── metadata    algo=sac, env_id=Pendulum-v1, seed=1

workspace
├── analysis doc   a write-up over several runs, with charts
└── benchmark      tasks (rows) × algorithms (columns) of linked runs
```

A run belongs to exactly one topic, and a topic to one collection. That is the whole
hierarchy, on purpose: deeper nesting tends to encode a folder tree into a
database that then cannot be browsed from another angle.

## A run's fields

| Field | What belongs there | Example |
| --- | --- | --- |
| `Purpose` | the specific question this run answers | "Check whether SAC reaches the target on Pendulum-v1" |
| `Relation` | what it is compared to, with `[[run_id]]` links | "Baseline for [[ppo00001]]" |
| `Result` | the headline number **and** the evaluation scope | "Mean return -168 over 10 evaluation episodes" |
| `Analysis` | your observations, appended over time | "Synthetic example; matched protocol for PPO." |
| `Metadata` | machine-readable keys you will query on | `algo=sac`, `env_id=Pendulum-v1`, `seed=1` |
| `Status` | `running`, `finished` or `failed` | `finished` |

Give each run a stable id you can type: a training-tracker id works well when
you use one (`expnote run add --run-id …`). Keep seeds as separate runs and
summarise across seeds in an analysis document, not by editing one record.

The square-bracket form `[[sac00001]]` is rendered as a link to that run in the
Web UI, which makes the relation column a navigation aid rather than prose.

```bash
expnote run add --workspace my-runs --collection-id main --topic "Pendulum reproduction" \
  --run-id sac00001 --purpose "Check whether SAC reaches the target on Pendulum-v1" \
  --status running --meta algo=sac --meta env_id=Pendulum-v1 --meta-json seed=1

expnote run update sac00001 --workspace my-runs --status finished \
  --result "Mean return -168 over 10 evaluation episodes" \
  --append-analysis "Same evaluation setup for both arms."

expnote run query --workspace my-runs --status finished \
  --where "metadata.env_id = 'Pendulum-v1'" --json
```

`run query` filters on status, topic, collection and metadata; `run stats` summarises;
`run diff` compares two records field by field. `run refresh` re-reads the state
of a run tracked in a training tracker, and `run delete` hides a run without
destroying its row: deleted runs disappear from lists, queries, benchmark
matrices and projections.

## Templates: the same record, a different domain

Every topic may name a **run template** (`expnote topic add … --template ID`). The
record above does not change; a template adds typed metadata fields, chooses the
sections the run page shows, and relabels words. A topic without one uses the
default, `ml-rl`, which is today's page. A robotics evaluation, for instance,
records a success rate as `k/n` with a confidence interval, control metrics with
their definitions, and a versioned rig. See {doc}`../guides/run-templates`.

## Analysis documents

An analysis document is a cross-run write-up stored in the registry: Markdown
body, linked runs, and **charts defined as data** rather than as images.

```bash
expnote doc add --workspace my-runs --doc-id two-arms --collection-id main \
  --title "Two-arm analysis" --run-id sac00001 --run-id ppo00001 \
  --body-file body.md
```

In the body, `{{ chart:returns }}` marks where a chart is drawn. The chart is
declared in the workspace's `doc-assets/<doc-id>/charts.json`:

```json
[
  {
    "id": "returns",
    "title": "Episode return",
    "type": "series",
    "source": "returns.csv",
    "x": "step",
    "y": ["sac", "ppo"]
  }
]
```

`series` reads a CSV file from the same folder. Because the chart is data, the
numbers behind a figure are versioned with the document, and rendering never
requires a plotting library. `expnote demo init` ships an example: document
`t2p-analysis` with `returns.csv` and `kl.csv`.

## Benchmarks

A benchmark is a matrix: **tasks are rows, algorithms are columns**, and each
populated cell links one run.

```bash
expnote benchmark add --workspace my-runs --benchmark-id suite --title "Control suite"
expnote benchmark task add suite --workspace my-runs --title Pendulum-v1
expnote benchmark algo add suite --workspace my-runs --title SAC
expnote benchmark link suite sac00001 --workspace my-runs \
  --task Pendulum-v1 --algo SAC
expnote benchmark matrix suite --workspace my-runs
```

Two behaviours are worth knowing:

- One run per cell. Linking a second run to the same cell **replaces** the link,
  so a cell always holds the run you mean it to.
- An empty cell is information: it is the comparison you have not run yet. The
  built-in sample shows this with its empty `Adaptive-KL` column.

## Workspaces

A workspace is one registry: a database, an audit log, and its document assets,
in `~/.local/share/expnote/workspaces/<name>/`. Use one per project or per
machine-scale concern; a research project can link to several workspaces by
name.

```bash
expnote workspace list
expnote workspace use my-runs        # the default for later commands
expnote run list                     # no --workspace needed now
expnote workspace pack my-runs.tar.gz    # move it to another machine
```

`--workspace <name>` and `--workspace-dir <path>` override the active workspace
on any command, which is what scripts should do rather than relying on state.

## The Web UI

`expnote web` serves this store at `/`: run lists and filters, one page per run,
document pages with their charts, and the benchmark matrices with clickable
cells. It is a view over the same rows — every action it offers has a command
behind it, and `--json` output is the same data in text form.

## Next

- {doc}`../tutorials/experiments` — build this from scratch in one sitting.
- {doc}`records-and-stores` — how the registry meets the vault.
- {doc}`../guides/web-ui-runs` — the runs UI tour.
