# Training record example

A run record is five fields, each with one job. This page shows a finished record
and the commands that write it. The metrics are synthetic.

| Field | Answers | Where it goes |
| --- | --- | --- |
| Purpose | what this run is for, in one specific sentence | the run record |
| Relation | how it relates to other runs | the run record, with `[[run_id]]` links |
| Result | one headline metric with its evaluation scope | the run record |
| Metadata | every key/value needed to reproduce it | the run record, typed |
| Analysis | interpretation, comparisons, next steps | the run record, or a cross-run document |

## The record

```bash
expnote init --workspace example-runs
expnote collection add --workspace example-runs \
  --collection-id example --title "Example training"
expnote topic add "Two-arm baseline" --workspace example-runs --collection-id example
```

Create the run when it starts:

```bash
expnote run add --workspace example-runs \
  --collection-id example --topic "Two-arm baseline" --run-id ex000001 \
  --purpose "Train arm A on the toy task, seed 1" \
  --relation "Baseline arm for the arm B comparison" \
  --status running \
  --meta algo=arm-a --meta env_id=toy-task --meta-json seed=1 \
  --json
```

Close it when it ends:

```bash
expnote run update ex000001 --workspace example-runs \
  --status finished \
  --result "Mean return 3.75, 2 seeds, 200k steps" \
  --append-analysis "Return plateaus after roughly 120k steps. Arm B tracked it within the seed spread; the difference is not a result yet. Next: run seed 3 on both arms before reading anything into the gap. [[ex000002]]" \
  --meta-json total_steps=200000 \
  --json
```

The run id never changes across updates. `--append-analysis` adds a paragraph and
keeps the old text; `--analysis` replaces the whole field.

## What makes each field good

- **Purpose** names the configuration under test, not the activity: *"Train arm A
  on the toy task, seed 1"*, not *"training run"*.
- **Relation** places the run in a chain with `[[run_id]]`, so the Web UI can
  follow it: *"Baseline arm for the arm B comparison"*.
- **Result** is one line and the terminal headline metric only: no causes, no
  comparison. *"Mean return 3.75, 2 seeds, 200k steps"* says what was measured and
  over what.
- **Metadata** carries every hyperparameter as a typed key/value, never inside
  prose. `--meta seed=1` stores a number or a string deliberately; use
  `--metadata-json '{"algo":"arm-a","seed":1}'` to merge a whole object.
- **Analysis** carries interpretation, diagnosis, comparisons via `[[run_id]]`
  and next steps. Anything that explains *why* belongs here, never in Result.
- **Status** is set explicitly to `finished` or `failed` when the run concludes.
  `running` is not a resting state for a reported result.

## A cross-run analysis document

When the comparison outgrows one field, write a document:

```bash
expnote doc add --workspace example-runs --collection-id example \
  --doc-id two-arm-summary --title "Two-arm summary" \
  --run-id ex000001 --run-id ex000002 \
  --body "Both arms share the task and the seed set." --json

expnote doc link two-arm-summary ex000001 --workspace example-runs \
  --role baseline --note "arm A, seeds 1 and 2" --json

expnote doc update two-arm-summary --workspace example-runs \
  --append-body "{{ chart:returns }}" --json
```

The body is Markdown; `[[run_id]]` becomes a link, and a `{{ chart:<id> }}`
placeholder renders a Web-only chart. Chart definitions and their CSV data live in
the workspace, next to the document:

```text
<workspace-dir>/doc-assets/two-arm-summary/
  charts.json
  returns.csv
```

```json
[
  {
    "id": "returns",
    "title": "Mean return by step",
    "type": "series",
    "source": "returns.csv",
    "x": "step",
    "y": ["arm_a", "arm_b"],
    "max_points": 2000
  }
]
```

`returns.csv` needs one column per key you name:

```text
step,arm_a,arm_b
0,0.00,0.00
20000,0.90,0.80
120000,3.60,3.55
200000,3.75,3.72
```

## Reading it back

```bash
expnote run show ex000001 --workspace example-runs --field purpose --json
expnote run query --workspace example-runs --status finished \
  --where "metadata.seed = 1" --order-by updated_at DESC --json
expnote run status running --workspace example-runs --json
```

Query SQLite through expnote; do not grep generated Markdown for facts.

## Before handoff

```bash
expnote validate --workspace example-runs --json
```

`ok: false` names the problem: a run left `running`, a topic whose declared
metadata keys a run is missing, or a projection conflict. Fix the record, then
re-run.

## See also

- The pages these fields render on: {doc}`../guides/web-ui-runs`.
- The command set: {doc}`../reference/cli`.
- The research notes beside a run: {doc}`plan-exec-evidence-result`.
