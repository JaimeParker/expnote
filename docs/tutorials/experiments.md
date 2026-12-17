(en-tutorial-experiments)=

# Record experiments and benchmarks

This tutorial covers the standalone half of expnote: the **experiment registry**
and its **benchmark matrices**. Runs, topics, analysis documents, and task ×
algorithm tables all live in one SQLite workspace that you can query, compare,
validate, and pack. You stay in this layer if you only want a queryable record of
what you ran.

**Audience:** anyone who records experiments, and agents that log them.
**Time:** 10–15 minutes.

You can explore the finished layer in two minutes, or build the same thing
yourself step by step. Both paths end at the same records.

```{note}
Everything in the built-in sample is **synthetic**. The four runs are tagged
`"synthetic": "true"`, the curves follow the textbook shape of the two update
rules, and the analysis document says so. Toy numbers exercise the workflow;
they say nothing about real training.
```

## The pieces

- **Workspace** — the SQLite database (`expnote.sqlite`), its `events.jsonl`
  audit log, and `config.toml`, in one directory. `--workspace NAME` selects a
  registered one.
- **Collection** — a named group of topics, the outermost grouping. `expnote init`
  creates the collection `default` for you.
- **Topic** — groups the runs that answer one question, for example
  *Two-arm baseline*.
- **Run** — one training or evaluation record: purpose, relation to the other
  runs, one headline result, analysis, typed metadata, and a manual status.
- **Analysis document** — a cross-run note whose body is stored in SQLite; its
  charts read CSV series from the workspace's `doc-assets/` folder.
- **Benchmark** — a task × algorithm matrix. Each cell holds one run; a cell
  with no run is visibly open.

The same data shown here is described record by record in
{doc}`../concepts/records-and-stores` and {doc}`../concepts/run-registry`.

## Fast path: the built-in sample

`expnote demo init` writes the sample under your data home and registers the
project `ppo` with the workspace `ppo-runs`:

```console
$ expnote demo init
sample ready: <data home>/expnote/demos/trpo-to-ppo
project: ppo  workspace: ppo-runs
next: expnote check --project ppo ; expnote web --demo
```

The workspace holds four finished runs and one analysis document:

```console
$ expnote validate --workspace ppo-runs
{"ok": true, "counts": {"topics": 1, "runs": 4, "artifacts": 0, "benchmarks": 1}, "projection_conflicts": [], "stale_running_runs": [], "missing_required_metadata": []}
```

`validate` is read-only. It counts topics, runs, artifacts, and benchmarks, and
reports stale `running` runs, missing required metadata, and legacy projection
conflicts. An `"ok": true` result with empty lists means the registry is
consistent.

Look at one run and at the benchmark matrix:

```console
$ expnote run show t2p-trpo-s2 --workspace ppo-runs
$ expnote benchmark matrix trpo-vs-ppo --workspace ppo-runs
                TRPO         PPO-clip    Adaptive-KL
Toy locomotion  t2p-trpo-s2  t2p-ppo-s2  —
Adaptive-KL     —            —           —
```

The `—` cells are open. TRPO and PPO-clip are linked on the *Toy locomotion*
row; the Adaptive-KL column has no run yet, which is exactly what the matrix is
for: it shows which comparison is still missing.

Finally, open both halves in the Web UI:

```console
$ expnote web --demo
expnote demo: <data home>/expnote/demos/trpo-to-ppo
expnote web: http://localhost:8765
```

Browse these pages (append the hash to the URL the command printed):

- `#/collection/default` — the collection and its topic *Two-arm baseline*.
- `#/run/t2p-ppo-s2` — a run page: purpose, relation, result, analysis, and
  typed metadata (`arm`, `seed`, `synthetic`).
- `#/doc/t2p-analysis` — *Two-arm analysis*, with two charts filled from
  `returns.csv` and `kl.csv`.
- `#/benchmarks`, then `#/benchmark/trpo-vs-ppo` — the matrix above, live; select
  a filled cell to jump to its run.

Press `Ctrl+C` to stop the server. `expnote demo reset` rebuilds the sample;
`expnote demo remove` deletes it and its registrations.

## Build the same workspace from scratch

Use a workspace of your own (`t2p-runs`) so the sample stays untouched. Start it
and add the topic:

```bash
expnote init --workspace t2p-runs
expnote topic add "Two-arm baseline" --workspace t2p-runs --collection-id default \
  --summary "TRPO and PPO-clip on one toy task"
```

`init` also creates the collection `default`; `expnote workspace list` prints the
workspace directory you need later for chart data.

Register one run per arm and seed. Write one headline metric in Result and put
interpretation in Analysis; keep each seed a separate run:

```bash
expnote run add --workspace t2p-runs --collection-id default --topic "Two-arm baseline" \
  --run-id t2p-trpo-s1 --purpose "TRPO arm, seed 1" \
  --relation "Same toy task and update budget as the other arm." \
  --status finished --result "Synthetic final mean return" \
  --analysis "Synthetic data: the return curve follows the textbook shape of the trust-region update." \
  --meta arm=trpo --meta seed=1 --meta synthetic=true
```

Repeat it for `t2p-trpo-s2`, `t2p-ppo-s1`, and `t2p-ppo-s2`, changing `--run-id`,
`--purpose`, `--meta arm`/`--meta seed`, and (for the PPO arm) the analysis
wording. From the second run on, the CLI prints a warning suggesting
`run add --from t2p-trpo-s1`; it is advice about copying metadata, not an error.

Build the matrix: declare the task and the three algorithms, then link the
finished runs to their cells.

```bash
expnote benchmark add --workspace t2p-runs --benchmark-id trpo-vs-ppo \
  --title "TRPO vs PPO-clip" \
  --summary "Synthetic matrix: one task, two algorithms, one open cell"
expnote benchmark task add trpo-vs-ppo --workspace t2p-runs --title "Toy locomotion"
expnote benchmark algo add trpo-vs-ppo --workspace t2p-runs --title TRPO
expnote benchmark algo add trpo-vs-ppo --workspace t2p-runs --title PPO-clip
expnote benchmark algo add trpo-vs-ppo --workspace t2p-runs --title Adaptive-KL
expnote benchmark link trpo-vs-ppo t2p-trpo-s2 --workspace t2p-runs \
  --task "Toy locomotion" --algo TRPO
expnote benchmark link trpo-vs-ppo t2p-ppo-s2 --workspace t2p-runs \
  --task "Toy locomotion" --algo PPO-clip
expnote benchmark matrix trpo-vs-ppo --workspace t2p-runs
```

Now add the cross-run analysis document. Write its body to a scratch file; the
`{{ chart:... }}` lines are placeholders the Web UI fills at read time.

```bash
cat > /tmp/t2p-analysis.md <<'NOTE'
# Two-arm analysis (synthetic)

Both arms share the task, the network, and the seed set. The curves are
synthetic: they follow the textbook shape of each update rule.

## Return curve

{{ chart:returns }}

## Trust-region behaviour

{{ chart:kl }}
NOTE

expnote doc add --workspace t2p-runs --doc-id t2p-analysis --collection-id default \
  --title "Two-arm analysis" --body-file /tmp/t2p-analysis.md \
  --run-id t2p-trpo-s1 --run-id t2p-trpo-s2 \
  --run-id t2p-ppo-s1 --run-id t2p-ppo-s2
```

The chart data lives outside SQLite, in the workspace directory:

```bash
workspace_dir=$(expnote workspace list --json \
  | python -c 'import json,sys; print(next(w["workspace_dir"] for w in json.load(sys.stdin) if w["name"] == "t2p-runs"))')
assets="$workspace_dir/doc-assets/t2p-analysis"
mkdir -p "$assets"
printf 'step,trpo,ppo_clip\n0,0.00,0.00\n10000,0.35,0.30\n20000,0.92,0.95\n' > "$assets/returns.csv"
printf 'step,trpo,ppo_clip\n0,0.0000,0.0000\n10000,0.0120,0.0100\n20000,0.0070,0.0115\n' > "$assets/kl.csv"
cat > "$assets/charts.json" <<'JSON'
[
  {"id": "returns", "title": "Synthetic data: episode return (TRPO vs PPO-clip)",
   "type": "series", "source": "returns.csv", "x": "step",
   "y": ["trpo", "ppo_clip"]},
  {"id": "kl", "title": "Synthetic data: mean KL (TRPO vs PPO-clip)",
   "type": "series", "source": "kl.csv", "x": "step",
   "y": ["trpo", "ppo_clip"]}
]
JSON
```

Each chart's `source` is relative to the document's asset folder; `x` and every
column in `y` must be numeric. Series charts need no plotting library, and large
series are downsampled. A document shows a chart placeholder only where its
`charts.json` defines it.

Check the result, then open the workspace on its own:

```bash
expnote validate --workspace t2p-runs
expnote web --workspace t2p-runs --no-open
```

## Query and compare

`run query` takes a restricted `--where` clause over run columns and metadata,
plus `--order-by` and `--limit`. Relative to the sample:

```bash
expnote run query --workspace ppo-runs --where "metadata.arm = 'trpo'" \
  --order-by "id ASC"
```

That returns the two TRPO records as a JSON array, each with `id`, `purpose`,
`status`, `result`, `analysis`, `topic_title`, and its `metadata` object. The
same filters answer questions such as "every finished run of this arm" or
"runs whose seed is 2".

Compare two runs field by field:

```console
$ expnote run diff t2p-trpo-s2 t2p-ppo-s2 --workspace ppo-runs
Run A: t2p-trpo-s2
Run B: t2p-ppo-s2
Fields:
  purpose: 'TRPO arm, seed 2' -> 'PPO arm, seed 2'
  analysis: 'Synthetic data: the return curve follows the textbook shape of the trust-region update.' -> 'Synthetic data: the return curve follows the textbook shape of the clipped update.'
Metadata:
  arm: 'trpo' -> 'ppo'
```

Counts by status come from `run stats`:

```console
$ expnote run stats --workspace ppo-runs
group (status)  count
finished  4
```

Add `--json` to any read command when a script parses it; the envelope is
described in {doc}`../reference/json-envelope`.

## Move a workspace to another machine

A workspace directory is self-contained. Pack it, copy the archive, and unpack it
where you need it:

```bash
expnote workspace pack /tmp/t2p-runs.tar.gz --workspace t2p-runs
expnote workspace unpack /tmp/t2p-runs.tar.gz --workspace t2p-runs
```

`pack` writes an `expnote.workspace.v1` archive. `unpack` rewrites the local path
config for the new machine, registers the workspace, and makes it the active
workspace. The `--obsidian-root`, `--notes-dir`, and `--docs-dir` options exist
for legacy projections; a web-only workspace needs none of them.
See {doc}`../reference/storage-layout` for what lives where.

## Next steps

- Continue with {doc}`research` to put a plan, evidence, and a confirmed result
  on top of these runs.
- {doc}`../guides/web-ui-runs` describes every run page and chart control.
- {doc}`../concepts/run-registry` explains statuses, soft deletes, and how runs
  are indexed; {doc}`../templates/training-record-example` shows a full record.
