# Run Registry Web UI

The Run Registry is the page expnote serves at `/`: the SQLite records of a run
workspace (collections, topics, runs, analysis documents, benchmark matrices) with edit
controls and charts. The Research Web UI lives beside it at `/research/`
({doc}`web-ui-research`).

```bash
expnote web --workspace ppo-runs              # opens a browser at /
expnote web --workspace ppo-runs --no-open    # print the address only
expnote web --workspace ppo-runs --detach --no-open
expnote web --restart                        # stop this port's server, start it again
```

The server binds `127.0.0.1:8765` unless you pass `--host` or `--port`. A page
reads SQLite; nothing is projected into Markdown while you browse.

A detached start remembers its arguments per port. `--restart` stops the
expnote server on `--port` and starts it again with the remembered workspace,
host and `--no-research`; arguments you pass win.

:::{note}
Every location named below is a hash route. Changing the hash does
not reload the page, so the address bar is a reliable way to share a location
with yourself: `/` then `#/run/t2p-trpo-s1` is the run page for that run.
:::

## The shell

Two regions stay visible on every page.

**Sidebar.** `Workspace` lists the four registry-level views: *Overview*,
*All runs*, *All docs*, *All benchmarks*. `Collections` lists one button per
collection, with the collection id printed under its title; the button marks the route you are on.

**Toolbar.** *Back* (browser history), the four view buttons again, a search box
and a status filter. The search box filters the run list and the document list;
the status filter (`running`, `finished`, `failed`) applies to the run list. Both
re-run when you press Enter or leave the field.

```{figure} ../_static/img/ui-runs.svg
:alt: Schematic of the Run Registry page at /: the sidebar with the four workspace views, the overview counts, the all-runs table with t2p-trpo-s1 and t2p-ppo-s1, the trpo-vs-ppo benchmark matrix with TRPO and PPO-clip filled and an empty Adaptive-KL cell, and the t2p-analysis chart card.
:width: 100%

The sample workspace `ppo-runs` as the page draws it: overview counts, the run
table, a benchmark matrix with one column still empty, and a document chart.
```

## `#/` — Overview

The landing page answers "what is in this workspace":

- counts: how many collections, how many benchmarks, and one card per run status;
- the size of the local W&B chart cache, with a **Clear W&B cache** button (it
  only deletes cached chart payloads, never records);
- a *New runs per week* bar list, built from run creation dates;
- one card per collection (title, id, summary) and one card per benchmark.

Clicking a collection card opens `#/collection/<id>`, clicking a benchmark card opens
`#/benchmark/<id>`.

## `#/runs` — all runs

One table for every active run, with the search box and the status filter
applied. Columns are `run`, `status`, `purpose`, `relation`, `result`. A run id
is a link to its detail page; `purpose`, `relation` and `result` are rendered as
inline Markdown, so `[[other_run]]` becomes a link and inline code keeps its
formatting.

The columns above are the default template's. A topic that uses another template
({doc}`run-templates`) brings its own columns, status labels and benchmark
headings. When every run in a list uses the same template, the list uses that
template's columns; a list that mixes templates (for example *All runs*) keeps
the default columns above, and each status badge still follows its own run's
template.

## `#/docs` — all analysis documents

`doc`, `collection`, `updated`. The search box filters by title and body. Clicking a row
opens `#/doc/<id>`.

## `#/benchmarks` and `#/benchmark/<id>`

The list shows every matrix with its update time. A benchmark page is the matrix
itself: one row per task, one column per algorithm, and a cell holds the linked
run id or an em dash when the cell is still empty. Clicking a cell opens that
run. Column widths can be dragged; the widths are remembered in the browser, per
benchmark, so a wide matrix stays readable between visits.

## `#/collection/<id>` — one collection

The collection header repeats the id and summary, then a *Topics* grid (one card per
topic) and a *Docs* table for the collection-level analysis documents.

## `#/topic/<id>` — one topic

The topic page is a run table scoped to the topic, with the topic title and its
collection in the header. It is the page to open when you want "every run of this idea",
without the workspace-wide search.

## `#/run/<id>` — one run

The sections below are the default `ml-rl` page. A topic with a different
template ({doc}`run-templates`) shows the sections that template lists instead:
the robotics presets, for example, add *Platform / hardware* (the pinned rig
revision), *Protocol*, *Per-trial outcomes*, *Success* with a confidence
interval, *Control metrics*, *Media* and *Data and logs*, and call Purpose
*Question*. The Purpose, Relation, Result and Analysis text areas of the edit
form and the save/409 behaviour are the same for every template. A page that
names a template which cannot be loaded shows the default page with a note.

Sections, in order for `ml-rl`:

| Section | Content |
| --- | --- |
| Purpose | what the run is for; clickable `[[run_id]]` references |
| Relation | how it relates to other runs, same link rules |
| Result | one headline metric with its evaluation scope |
| Metadata | every key/value, `wandb_url` shown as a link |
| W&B Charts | only when `metadata.wandb_url` is set |
| TensorBoard Charts | only when `metadata.tensorboard_dir` is set |
| Analysis | interpretation, comparisons and next steps |
| Related Docs | every analysis document that links this run |

Linked documents appear with their `role` and `note` columns when the document
recorded one, so a run page shows *why* a document cites it.

### Edit → Save

**Edit** turns Purpose, Relation, Result and Analysis into text areas; **Cancel**
returns to the read view. **Save** sends a `PATCH` to `/api/runs/<id>` carrying
the record's `updated_at` as `expected_updated_at`:

- success writes SQLite, appends a `run.update` audit event to `events.jsonl`,
  re-renders the page and drops any chart payload it had loaded;
- a conflict (the record changed after the page loaded it) answers
  `409 Record changed since it was loaded. Refresh before saving.`; the message
  appears next to the button and nothing is written. Reload the page, re-apply
  your edit, save again.

Metadata, template fields, status and run identity are not edited on this page.
Use the CLI:

```bash
expnote run update t2p-trpo-s1 --workspace ppo-runs --status finished \
  --result "Synthetic final mean return" --meta seed=1 --json
```

## `#/doc/<id>` — one analysis document

Two parts: a *Related Runs* table (with `role` and `note` when present) and the
document *Body*, rendered as Markdown with chart placeholders resolved into
interactive figures. **Edit** exposes the title and the raw body; saving uses
the same optimistic lock as a run, so a body edited in the CLI meanwhile gives the
409 above instead of overwriting it. A document with a recorded version offers
**Fix this version** and **Save as new version** in place of **Save**; see
{doc}`web-ui-research`.

## Charts in a document body

A document body carries a placeholder `{{ chart:<chart_id> }}` where the figure
belongs:

```markdown
## Return curve

{{ chart:returns }}

## Trust-region behaviour

{{ chart:kl }}
```

The placeholder is Web-only; it renders in `expnote web`. Chart definitions and
their data live next to the document, under the workspace directory:

```text
<workspace-dir>/doc-assets/<doc_id>/
  charts.json
  returns.csv
  kl.csv
```

`charts.json` is a list of chart objects. A `series` chart reads a `.csv` or
`.npz` source and needs `x` and `y`; `max_points` keeps very long series fast by
sampling (the figure prints "N of M points shown"):

```json
[
  {
    "id": "returns",
    "title": "Synthetic data: episode return",
    "type": "series",
    "source": "returns.csv",
    "x": "step",
    "y": ["trpo", "ppo_clip"],
    "max_points": 2000
  }
]
```

A `python` chart is the escape hatch: it names a `script`, a `png` and a `plotly`
file; the script runs in the asset directory, must write both outputs, and has a
time limit (`timeout_seconds`). Only a `python` chart shows a **Refresh** button,
because only re-running a script can change its output; a `series` chart is
re-read from its CSV each time the page loads.

The chart files are plain files you write yourself; the `doc` commands only carry
the body, so add the placeholder with `expnote doc update <doc_id> --append-body
"{{ chart:returns }}"` once the manifest reads the way you want.

## W&B charts on a run page

Set the run's `metadata.wandb_url` and the run page gains a **W&B Charts** panel:

```bash
expnote run update t2p-ppo-s1 --workspace ppo-runs \
  --meta wandb_url=https://wandb.ai/<entity>/<project>/runs/<run_id> --json
```

- The panel loads from the local cache when one exists and shows a `cached`
  badge; **Fetch live W&B charts** re-reads the run from W&B, replaces the cache,
  and reports how many metric groups and sampled history rows it received.
- Metric groups are drawn as split metric charts; a run with many metrics gets
  one small chart per group rather than one crowded plot.
- **Compare runs** appears once charts are loaded and opens a comparison of the
  runs you pick, from their W&B histories.
- The cache size and a **Clear W&B cache** button sit on `#/`.
- Charting needs the optional `wandb` dependency and a `wandb_url` that your
  machine can reach; an unreachable run reports the reason instead of a figure.

`expnote sync wandb-status` compares the stored status with W&B and can write the
suggested status back with `--apply`.

## TensorBoard charts on a run page

If a run's metrics only exist as local TensorBoard event files, point
`metadata.tensorboard_dir` at the log directory:

```bash
expnote run update t2p-trpo-s1 --workspace ppo-runs \
  --meta tensorboard_dir=/data/logs/t2p-trpo-s1 --json
expnote run update t2p-trpo-s1 --workspace ppo-runs \
  --unset-meta tensorboard_dir --json
```

- The path must be readable by the machine running `expnote web`; a log directory
  on another host has to be mounted or copied first.
- A flat directory (event files inside it) and a directory of per-phase
  subdirectories both work. If the parent holds a child directory named exactly
  like the run id, that child is read instead of every run in the batch.
- **Fetch TensorBoard charts** re-reads scalar points from disk each time; there
  is no cache, unlike W&B. For very large logs the API accepts a scalar cap,
  `?samples=50000`; `samples=0` means no sampling limit.
- `hparam/*` scalars and single-point scalars are not drawn as curves.
- The `tensorboard` package must be installed in the server's environment;
  without it a fetch reports `tensorboard_not_installed`.
- A run may have both `wandb_url` and `tensorboard_dir`; the two panels render
  independently.

## Walk through the sample workspace

The built-in sample writes a synthetic run workspace called `ppo-runs`:

```bash
expnote demo init
expnote web --demo          # or: expnote demo open
```

In `ppo-runs` you can see, on real (synthetic) objects:

- Collection `default` with two topics: *Two-arm baseline* (four toy runs) and
  *Arm policy evaluation (robotics)*, which uses the `robotics-policy-eval`
  template for `rt-eval-a` and `rt-eval-b` and pins rig `demo-arm` revisions 1
  and 2;
- six finished runs — `t2p-trpo-s1`, `t2p-trpo-s2`, `t2p-ppo-s1`, `t2p-ppo-s2`
  (each with a purpose, a relation to the other arm, a synthetic result and
  `arm`/`seed` metadata), plus `rt-eval-a` and `rt-eval-b` (success `k/n`,
  failure counts and the template's robotics sections);
- analysis document `t2p-analysis` ("Two-arm analysis"), linked to the four toy
  runs, whose body carries two `series` charts (`returns`, `kl`) over
  `returns.csv` and `kl.csv`;
- benchmark `trpo-vs-ppo`: two task rows (*Toy locomotion*, *Adaptive-KL*) ×
  three algorithm columns (TRPO, PPO-clip, Adaptive-KL). Only the *Toy
  locomotion* cells for TRPO and PPO-clip are filled (`t2p-trpo-s2`,
  `t2p-ppo-s2`); the other four cells are left open, shown as an em dash.

Every number in the sample is synthetic. `expnote demo reset` rebuilds it,
`expnote demo remove` deletes it.

## Media and files on a run page

A run's artifacts are registered paths, never copies. When the template has a
*Media* or *Data and logs* section, images and videos play from the registered
file, a PDF opens in a new tab, and everything else (bags, logs, datasets) is a
file chip with its path, size and hash state. A file outside the workspace shows
only when its folder is a media root (`expnote run-media add-root`). How to
register files, hash them and verify them: {doc}`run-templates`.

## What the page does not do

- It does not create runs, documents or benchmarks; use the `run`, `doc`,
  `benchmark` and `collection` commands, or edit the sample.
- It does not soft-delete anything.
- It does not touch the research vault. A run page and the Research Web UI are
  separate applications served by one process.

## See also

- Every registry command: {doc}`../reference/cli`.
- Where the files live: {doc}`../reference/storage-layout`.
- Research pages: {doc}`web-ui-research`.
- Templates, rigs and media: {doc}`run-templates`; writing your own:
  {doc}`run-templates-extending`.
