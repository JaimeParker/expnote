# Run templates

A run template decides what a run page, a run list and a status badge look like
for one **topic**. The record itself never changes: every run still has a
Purpose, a Relation, a Result, an Analysis, Metadata and a status, and every
command keeps its flags. A template adds typed fields on top of that record
(stored as flat keys in the run's metadata), picks the sections the page shows,
and relabels words.

A topic without a template uses `ml-rl`, which is exactly the page you had
before templates existed. Nothing changes for an existing workspace until you
attach a template to a topic.

## Pick a template for a topic

```bash
expnote run-template list                              # ids, source, how many topics use each
expnote run-template show robotics-policy-eval --json  # the fully resolved template

expnote topic add "Pick and place" --template robotics-policy-eval
expnote topic update "Pick and place" --template robotics-control-tuning
expnote topic update "Pick and place" --clear-template  # back to ml-rl
```

An unknown id is refused with exit **2** and the message lists the available ids.
`topic list --json` carries a `template` key only for topics that have one.

If a topic names a template that cannot be loaded later (the file was removed or
broken), the run page, the list and the CLI fall back to `ml-rl` and say so; they
never fail because of a template.

The built-in templates:

| Id | For |
| --- | --- |
| `ml-rl` | ML / RL training. Today's page; the default. |
| `robotics-policy-eval` | evaluating a learned policy on a robot: protocol, per-trial outcomes, success rate |
| `robotics-control-tuning` | tuning a controller: step response, tracking error, margins, with their definitions |
| `robotics-field-trial` | a route or mission outdoors or on site: localization, navigation, incidents |

`robotics` itself is an abstract section library; the three presets pick sections
from it. You choose a preset, not the library.

## What the robotics presets record

All three presets share the same record shape. They differ in which sections they
show, in which fields they ask for (a missing one gives a warning, never an
error) and in the words they use. The *Purpose* section is shown as **Question**.
Statuses are `planned`, `running`, `finished`, `failed`, `aborted`; free text is
still accepted.

| Section | What it holds |
| --- | --- |
| Platform / hardware | the **rig** the run used, pinned to a revision (see below), plus the deviations of this run: payload, battery, calibration date and residual, time sync |
| Software and versions | git commit and dirty flag, ROS distro, simulator version, firmware and drivers, seeds |
| Policy under test | model, checkpoint, step, selection rule, the training run (a link), dataset `id@rev` |
| Task and scene | the instruction, the **success criteria written before the trials**, scene, in-distribution or out-of-distribution |
| Protocol | planned trial count, ordering, blinding, reset procedure, how infrastructure faults are counted, time limit, operator |
| Per-trial outcomes | a table read from a `trials` artifact (outcome, progress, failure category, duration, interventions) |
| Success | the success rate as `k/n` with its confidence interval, a progress score, an A/B comparison |
| Control metrics | step response, tracking error, control effort, margins, with the **definitions** they were computed under |
| Localization and navigation | ATE/RPE, SPL, distance, collisions and interventions |
| Media | video, images, plots and PDFs attached to the run |
| Safety and incidents | an incident table, damage and wear, the safety configuration |
| Data and logs | bags, datasets, checkpoints, logs, viewer links |

Preset differences in short:

- **policy_eval** (`robotics-policy-eval`) asks for the rig, git commit, policy,
  task, success criteria, planned trial count, ordering, fault policy, success
  and operator. It shows the protocol and per-trial table.
- **control_tuning** (`robotics-control-tuning`) asks for the controller, its
  parameters, the plant model, the reference signal, the metric definitions, the
  step response and the control effort. Media is limited to plots, images and
  video.
- **field_trial** (`robotics-field-trial`) asks for the rig, route, environment,
  success, navigation and incidents. The per-trial table is titled *Per-leg
  outcomes*.

Fields are flat keys with a prefix, for example `robotics.git_commit`, stored in
the run's metadata like any other key (`run show --json` prints them under
`metadata`). Structured values (tables, key/value blocks, quantities) are JSON
stored under the one key, so write them with `--meta-json`:

```bash
expnote run add --run-id pick-a-001 --topic "Pick and place" \
  --purpose "Does the new checkpoint beat the baseline on the cup task?" \
  --meta robotics.git_commit=3f9a2c1 \
  --meta-json 'robotics.git_dirty=false' \
  --meta-json 'robotics.success={"k": 14, "n": 20}' \
  --meta-json 'robotics.payload={"value": 0.4, "unit": "kg"}' \
  --meta-json 'robotics.policy={"model": "diffusion-small", "step": 120000}'

expnote run update pick-a-001 --status finished \
  --result "14/20 on the cup task, in-distribution"
```

Types validate and format; they never rewrite what you stored. `--meta seed=1`
still stores the text `"1"` and the page shows it as a number. When the topic's
template validates (`validation: "warn"`), `run add` and `run update` print a
`Warning: …` line on **stderr** for a missing required field, a wrong type or a
missing partner field. stdout, `--json` and the exit code do not change.

### Success rate: `k/n` with a Wilson interval

A success rate is stored as the counts, not as a percentage: `{"k": 14, "n": 20}`.
The page computes the interval when it draws it and does not store it:

```text
14/20 = 70.0% (Wilson 95% CI 48.1–85.5%)
```

The method is the Wilson score interval at 95 %; it stays well behaved for small
`n` and for `k = 0` or `k = n`, where the usual normal approximation does not.
`ci_level` may be `0.90`, `0.95` or `0.99`. A `k` larger than `n` is a validation
warning. Another method name is stored as given and shown as plain `k/n` with the
note "CI method not available".

The success rate is **not** derived from the per-trial table; keep the two
consistent when you write them.

### Control metrics and their definitions

A step-response number means nothing without the rule that produced it, so the
definitions are data and are recorded next to the metrics:

```bash
expnote run update tune-007 \
  --meta-json 'robotics.definitions={"rise_low_pct": 10, "rise_high_pct": 90, "settle_band_pct": 2, "sse_window_samples": 50}' \
  --meta-json 'robotics.step_response={"rise_time": {"value": 0.18, "unit": "s"}, "overshoot_pct": 4.2, "settling_time": {"value": 0.62, "unit": "s"}, "sse": {"value": 0.003, "unit": "rad"}}'
```

The page prints the *Definitions* block directly above the metrics. A
`step_response` without `robotics.definitions` gives the `requires` warning.
There are no assumed defaults for the rise-time thresholds.

## Rigs: a versioned setup record

A rig is the physical setup shared by many runs: platform and serial numbers,
end effector, sensors, firmware, calibration files, safety configuration. It has
an id you choose and **revisions**. A revision is immutable; changing anything,
for example recalibrating, creates revision `n+1`, and a change that produces
the same content creates nothing.

```bash
expnote rig add rig-arm-a --title "Arm A bench" --content-file rig-arm-a.json \
  --note "initial record"
expnote rig revise rig-arm-a --set 'calibration=[{"name": "hand-eye", "date": "2026-03-02"}]' \
  --note "recalibrated after the camera swap"
expnote rig list
expnote rig show rig-arm-a --rev 1
expnote rig history rig-arm-a
expnote rig diff rig-arm-a --from 1 --to 2
expnote rig delete rig-arm-a            # soft delete; old revisions stay readable
```

A run points at a rig **and a revision**: `robotics.rig = {"id": "rig-arm-a", "rev": 2}`.

```bash
expnote run add --run-id pick-a-002 --topic "Pick and place" --rig rig-arm-a   # pins the current revision
expnote run update pick-a-002 --rig rig-arm-a@1                                 # pin a specific one
```

The run page shows that revision in the *Platform / hardware* section. If the rig
has since moved on it adds "A newer revision (3) exists." with a link to the
diff, so you can tell whether a result predates a recalibration. A deleted rig
still shows, marked as deleted. `--rig` is refused (exit **2**) when the topic's
template has no rig field.

## Attach media and logs

Large data is never copied into the workspace. You register a **path**, and
optionally its hash, as an artifact of a run:

```bash
expnote artifact add pick-a-001 /data/trials/pick-a-001/overview.mp4 \
  --kind video --hash --meta-json '{"label": "overview camera", "fps": 30}'
expnote artifact add pick-a-001 /data/trials/pick-a-001/trials.jsonl --kind trials --hash
expnote artifact add pick-a-001 /data/bags/pick-a-001.mcap --kind bag --hash
expnote artifact add pick-a-001 https://example.org/viewer/session/42 --kind viewer-link
expnote artifact verify pick-a-001            # ok | missing | changed | no-hash | remote | unsupported
```

- `--hash` streams the local file once and records the SHA-256 and the size;
  `--sha256 HEX` records a digest you already have. The file is not copied.
- `--meta-json` takes an object (label, camera, fps, `t_start`, `t_end`,
  `trial_id`, …) kept with the artifact.
- The artifact kind is free text. The built-in sections use `video`, `image`,
  `plot`, `pdf`, `trials`, `plot-data`, `bag`, `dataset`, `checkpoint`, `log`,
  `calibration`, `viewer-link`, `file`.
- A URI is a local file, a local **directory** (rows or media inside it are
  addressed individually), a `file:///` URL or an `http(s)` URL. An `http(s)` URL
  is shown as a link and never fetched.
- `artifact verify` is read-only. `changed` means the size or the digest differs
  from what was recorded.

What the run page shows:

| Kind of file | On the page |
| --- | --- |
| `.png` `.jpg` `.jpeg` `.webp` `.gif` `.svg` | an image; click to open the image viewer |
| `.mp4` `.m4v` `.webm` `.mov` `.ogv` | a video player (seeking works) |
| `.pdf` | an *Open PDF* link that opens a new tab |
| a `trials` artifact (`.jsonl` / `.csv`) | the per-trial table: sortable, filterable, outcome chips |
| everything else (bags, MCAP, HDF5, logs, CSV) | a file chip: path, size, hash state (*Hash matches* / *File changed* / *No hash recorded*), and *Copy path* |

A file that is registered but not on disk shows *File not found*; one outside the
allowed folders shows *File is outside the allowed folders*.

### Media roots

The page can only serve a registered file that lies under an **allowed root**.
The workspace folders are allowed by themselves. A file anywhere else (a data
disk, a mounted lab share) needs a **user-level root**:

```bash
expnote run-media roots
expnote run-media add-root /data/trials
expnote run-media remove-root /data/trials
```

A root must be an existing absolute directory at least two components deep; your
home directory, `/` and expnote's own config directory are refused. Roots live in
`run-media.json` in the config home and apply to every workspace. A workspace
cannot widen them, so a packed workspace you receive from someone else never gets
read access to your disk. The server follows symbolic links before checking, and
serves only the extensions listed above, with a fixed content type; any failure
answers `404` without naming a path.

Foxglove and Rerun are opened by link: put `http(s)` or `foxglove://` URLs in a
`viewer-link` artifact or in the `robotics.viewer_links` table.

## What changes on the other pages

- **Run list.** When every run in a list uses one template (a topic page, for
  example), the columns come from that template. `ml-rl` keeps `run`, `status`,
  `purpose`, `relation`, `result`; the robotics templates drop `relation`. A list
  that mixes templates, such as *All runs*, keeps the default columns.
- **Status.** The badge and the status filter use the template's statuses and
  tones; a status the template does not list is still shown as plain text.
- **Benchmarks.** The matrix row and column headings come from the template of the
  linked runs when they share one (the robotics presets say *Task* and
  *Controller / policy*), otherwise *Rows* and *Columns*.
- **Run notes and collection Markdown** in the vault are unchanged for every template.

## Your own templates

A template is a small JSON file; no code is needed to add a domain of your own.
See {doc}`run-templates-extending`.

## See also

- Run pages and the edit form: {doc}`web-ui-runs`.
- Every command: {doc}`../reference/cli`.
- Writing a template, a field type or a component: {doc}`run-templates-extending`.
