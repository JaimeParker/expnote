(en-tutorial-experiments)=

# Record experiments and benchmarks

This tutorial is the worked example for **function 1** of expnote: the
**Run Registry**. You record a small training study from scratch — runs,
an analysis document with CSV-backed charts, and a task × algorithm benchmark
matrix — then query, compare and validate it, and finally compare your
workspace with the built-in sample.

The Run Registry works on its own: it needs no research project, no methodology
store and no vault. You stay in this layer if you want a queryable record of
what you ran.

**Audience:** anyone who records experiments, and agents that log them.
**Time:** 10–15 minutes.

```{note}
The built-in sample is **synthetic**. All six runs are tagged
`"synthetic": "true"` (four toy runs and two robotics runs); the curves follow
the textbook shape of the two update rules. Toy numbers exercise the workflow;
they say nothing about real training.
```

## The pieces

- **Workspace** — one SQLite registry (`expnote.sqlite`), its `events.jsonl`
  audit log and `config.toml`. `--workspace NAME` selects a registered one.
- **Collection** — a named group of topics, the outermost grouping.
- **Topic** — groups the runs that answer one experimental question, for example
  *Pendulum reproduction*.
- **Run** — one training or evaluation record: `Purpose`, `Relation`, `Result`,
  `Analysis`, typed `Metadata` and a status.
- **Analysis document** — a collection-level cross-run write-up whose body is
  stored in SQLite; its charts read CSV or NPZ series from the workspace's
  `doc-assets/` folder.
- **Benchmark** — a workspace-level task × algorithm matrix. Each cell holds at
  most one finished/failed run; an empty cell means "not run yet".

The relationships and cardinality table are in
{doc}`../concepts/run-registry`; which store holds which fact is in
{doc}`../concepts/records-and-stores`.

## Build a small training study from scratch

Use a workspace of your own (`training-demo`) so nothing else is touched. The
study compares SAC and PPO on `Pendulum-v1` with one run per arm.

### 1. Initialize, group into a collection and add a topic

```console
$ expnote init --workspace training-demo
{"workspace": "training-demo", "workspace_dir": "…/workspaces/training-demo", …}

$ expnote collection add --workspace training-demo --collection-id control \
    --title "Control experiments"
{"id": "control", "title": "Control experiments", "summary": "", …}

$ expnote topic add "Pendulum reproduction" --workspace training-demo \
    --collection-id control --summary "SAC and PPO on one protocol"
{"id": "topic_…", "collection_id": "control", "title": "Pendulum reproduction", …}
```

`init` also creates a default collection; here we add a named one (`control`) so
the grouping is explicit. A topic may later select a run template
({doc}`../guides/run-templates`); this one uses the default `ml-rl`.

### 2. Record runs, then update them to finished with a result

Start each run while it is `running`, then record the headline result when it
finishes. Keep each seed a separate run. Put the headline metric in `Result`
and interpretation in `Analysis`.

```console
$ expnote run add --workspace training-demo --collection-id control \
    --topic "Pendulum reproduction" --run-id sac00001 \
    --purpose "Check whether SAC reaches the target on Pendulum-v1" \
    --relation "Baseline for the PPO run" --status running \
    --meta arm=sac --meta env_id=Pendulum-v1 --meta seed=1
{"id": "sac00001", "topic_id": "topic_…", "purpose": "…", "relation": "Baseline for the PPO run", "result": "", "status": "running", "analysis": "", "metadata": {"arm": "sac", "env_id": "Pendulum-v1", "seed": "1"}, …}

$ expnote run add --workspace training-demo --collection-id control \
    --topic "Pendulum reproduction" --run-id ppo00001 \
    --purpose "Evaluate PPO on Pendulum-v1 with the same protocol" \
    --relation "Compare with [[sac00001]]" --status running \
    --meta arm=ppo --meta env_id=Pendulum-v1 --meta seed=1
Warning: this topic already has runs; consider `run add --from sac00001` …
{"id": "ppo00001", "topic_id": "topic_…", "status": "running", …, "metadata": {"arm": "ppo", "env_id": "Pendulum-v1", "seed": "1"}}

$ expnote run update sac00001 --workspace training-demo --status finished \
    --result "Mean return -168 over 10 evaluation episodes" \
    --append-analysis "Same evaluation setup for PPO."
{"id": "sac00001", …, "result": "Mean return -168 over 10 evaluation episodes", "status": "finished", "analysis": "Same evaluation setup for PPO.", …}

$ expnote run update ppo00001 --workspace training-demo --status finished \
    --result "Mean return -202 over 10 evaluation episodes" \
    --append-analysis "Same evaluation setup as SAC."
{"id": "ppo00001", …, "result": "Mean return -202 over 10 evaluation episodes", "status": "finished", "analysis": "Same evaluation setup as SAC.", …}
```

The warning on the second `run add` is advice about copying metadata with
`run add --from sac00001`; it is not an error. `[[sac00001]]` in `Relation`
renders as a link to that run in the Web UI.

### 3. Add an analysis document with CSV-backed charts

Write the Markdown body to a scratch file. The `{{ chart:… }}` lines are
placeholders the Web UI fills at read time.

```bash
cat > /tmp/training-body.md <<'NOTE'
# SAC vs PPO control readout

Both arms share the task and evaluation protocol. Curves are synthetic.

## Return curve

{{ chart:returns }}

## Mean KL

{{ chart:kl }}
NOTE

expnote doc add --workspace training-demo --doc-id control-analysis \
  --collection-id control --title "SAC vs PPO control readout" \
  --run-id sac00001 --run-id ppo00001 \
  --body-file /tmp/training-body.md
```

The output confirms the document, its collection and both cited runs:

```text
{"id": "control-analysis", "collection_id": "control", "title": "SAC vs PPO control readout", …, "runs": [{"run_id": "sac00001", …}, {"run_id": "ppo00001", …}]}
```

An analysis document belongs to **one collection** and may cite only runs from
that collection. The chart data lives outside SQLite, in the workspace
directory under `doc-assets/<doc-id>/`:

```bash
workspace_dir=$(expnote workspace list --json \
  | python -c 'import json,sys; print(next(w["workspace_dir"] for w in json.load(sys.stdin) if w["name"] == "training-demo"))')
assets="$workspace_dir/doc-assets/control-analysis"
mkdir -p "$assets"
printf 'step,sac,ppo\n0,0.00,0.00\n10000,0.35,0.30\n20000,0.92,0.95\n' > "$assets/returns.csv"
printf 'step,sac,ppo\n0,0.0000,0.0000\n10000,0.0120,0.0100\n20000,0.0070,0.0115\n' > "$assets/kl.csv"
cat > "$assets/charts.json" <<'JSON'
[
  {"id": "returns", "title": "Synthetic data: episode return (SAC vs PPO)",
   "type": "series", "source": "returns.csv", "x": "step",
   "y": ["sac", "ppo"]},
  {"id": "kl", "title": "Synthetic data: mean KL (SAC vs PPO)",
   "type": "series", "source": "kl.csv", "x": "step",
   "y": ["sac", "ppo"]}
]
JSON
```

Each chart's `source` is relative to the document's asset folder; `x` and every
column in `y` must be numeric. CSV series charts need no plotting library, and
large series are downsampled. A document shows a chart only where its
`charts.json` defines the matching `{{ chart:<id> }}` placeholder.

### 4. Build a task × algorithm benchmark

Declare two tasks and two algorithms, link the finished runs to their cells,
and print the matrix:

```bash
expnote benchmark add --workspace training-demo \
  --benchmark-id control-suite --title "Control reproduction" \
  --summary "Two tasks, two algorithms, two linked cells"
expnote benchmark task add control-suite --workspace training-demo --title Pendulum-v1
expnote benchmark task add control-suite --workspace training-demo --title MountainCarContinuous-v0
expnote benchmark algo add control-suite --workspace training-demo --title SAC
expnote benchmark algo add control-suite --workspace training-demo --title PPO

expnote benchmark link control-suite sac00001 --workspace training-demo \
  --task Pendulum-v1 --algo SAC
expnote benchmark link control-suite ppo00001 --workspace training-demo \
  --task Pendulum-v1 --algo PPO
expnote benchmark matrix control-suite --workspace training-demo
```

Real output of the final command:

```text
                          SAC       PPO
Pendulum-v1               sac00001  ppo00001
MountainCarContinuous-v0  —         —
```

The two `—` cells are open: that comparison has not been run yet. Linking a
different run to an occupied cell replaces the link, and only `finished` or
`failed` runs can be linked.

### 5. Query, compare and validate

`run query` takes a restricted `--where` clause over run columns and metadata,
plus `--order-by` and `--limit`:

```console
$ expnote run query --workspace training-demo --status finished \
    --where "metadata.env_id = 'Pendulum-v1'" --json
[{"id": "sac00001", …, "status": "finished", "metadata": {"arm": "sac", "env_id": "Pendulum-v1", "seed": "1"}, …}, {"id": "ppo00001", …}]
```

Compare two runs field by field:

```console
$ expnote run diff sac00001 ppo00001 --workspace training-demo
Run A: sac00001
Run B: ppo00001
Fields:
  purpose: 'Check whether SAC reaches the target on Pendulum-v1' -> 'Evaluate PPO on Pendulum-v1 with the same protocol'
  relation: 'Baseline for the PPO run' -> 'Compare with [[sac00001]]'
  result: 'Mean return -168 over 10 evaluation episodes' -> 'Mean return -202 over 10 evaluation episodes'
  analysis: 'Same evaluation setup for PPO.' -> 'Same evaluation setup as SAC.'
Metadata:
  arm: 'sac' -> 'ppo'
```

Counts by status come from `run stats`; `validate` is read-only and checks the
registry shape:

```console
$ expnote run stats --workspace training-demo
group (status)  count
finished  2

$ expnote validate --workspace training-demo
{"ok": true, "counts": {"topics": 1, "runs": 2, "artifacts": 0, "benchmarks": 1}, "projection_conflicts": [], "stale_running_runs": [], "missing_required_metadata": []}
```

An `"ok": true` result with empty lists means the registry is consistent.

### 6. Open it in the Web UI

```bash
expnote web --workspace training-demo --no-open
```

Then open the address it prints (default `http://localhost:8765/`). Useful
locations (append the hash to that URL):

- `#/collection/control` — the collection and its topic *Pendulum reproduction*.
- `#/run/sac00001` — one run page: Purpose, Relation, Result, Analysis and typed
  metadata.
- `#/doc/control-analysis` — the analysis document with the two CSV-backed
  charts.
- `#/benchmarks`, then `#/benchmark/control-suite` — the matrix above; select a
  filled cell to jump to its run.

Press `Ctrl+C` to stop the server. See
{doc}`../reference/storage-layout` for what lives where, and
{doc}`../guides/backup-and-restore` for moving a workspace.

## Compare with the built-in sample

`expnote demo init` writes the sample workspace `ppo-runs` (and the standalone
research project `ppo`, covered in the Research SOP tutorial) under your data
home. Its registry is bigger than our from-scratch study:

```console
$ expnote demo init
sample ready: <data home>/expnote/demos/trpo-to-ppo
project: ppo  workspace: ppo-runs
next: expnote check --project ppo ; expnote web --demo

$ expnote validate --workspace ppo-runs
{"ok": true, "counts": {"topics": 2, "runs": 6, "artifacts": 2, "benchmarks": 1}, "projection_conflicts": [], "stale_running_runs": [], "missing_required_metadata": [], "templates": [{"topic_id": "topic-arm-policy-eval", "template": "robotics-policy-eval", "error": null, "runs": []}]}

$ expnote benchmark matrix trpo-vs-ppo --workspace ppo-runs
                TRPO         PPO-clip    Adaptive-KL
Toy locomotion  t2p-trpo-s2  t2p-ppo-s2  —
Adaptive-KL     —            —           —
```

What the sample adds:

- **Two topics, six finished runs** (not one topic and four runs):
  *Two-arm baseline* with the four `t2p-*` toy runs, and *Arm policy evaluation
  (robotics)* using the `robotics-policy-eval` template with `rt-eval-a` and
  `rt-eval-b` — six runs and two artifacts in all.
- **A two-task × three-algorithm benchmark** (`trpo-vs-ppo`): rows *Toy
  locomotion* and *Adaptive-KL*; columns TRPO, PPO-clip and Adaptive-KL. Only
  the *Toy locomotion* cells for TRPO and PPO-clip are linked; four cells are
  open. Its stored summary is "Synthetic matrix: 2 tasks × 3 algorithms, 4 open
  cells".
- **An analysis document** `t2p-analysis` ("Two-arm analysis") linked to the
  four toy runs, with the same two CSV series (`returns.csv`, `kl.csv`).

The sample's standalone research project is function 2: a Blueprint with
approved v1 plus a waiting v2 proposal, three proposed glossary terms, closed
`PLAN-001` (approved, frozen and bound, labelled evidence, confirmed result)
and draft `PLAN-002`, plus the open round in its second discussion topic. Start
with {doc}`../sop/index` for that side.

`expnote demo reset` rebuilds the sample; `expnote demo remove` deletes it and
its registrations.

## Next steps

- {doc}`../concepts/run-registry` — cardinalities, the five fields, templates
  and the collisions with the research side.
- {doc}`../guides/web-ui-runs` — every Run Registry page, chart and edit
  control.
- {doc}`../guides/run-templates` — choose a template, rigs, media and logs.
- {doc}`../runs/index` — the function-1 hub.
