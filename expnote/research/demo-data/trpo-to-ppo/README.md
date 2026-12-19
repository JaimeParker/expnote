# TRPO to PPO: the built-in sample project

This sample shows the whole expnote loop on the textbook comparison between
Trust Region Policy Optimization (TRPO, Schulman et al. 2015) and the clipped
surrogate of Proximal Policy Optimization (PPO-clip, Schulman et al. 2017).

**Every number here is synthetic.** The curves follow the textbook shape of the
two update rules; they are not training output and say nothing about real runs.
The figures, the run results, the endpoint table and the analysis document all
say so in their titles and text.

## What it contains

The sample is a standalone (`layout: managed`, carrier `sqlite`) project: its
documents live in `annotations.sqlite`, its workflow state and decisions live in
`decisions.sqlite`, and only `profile.md` and `images/` are ordinary files.

- **Two plans.** `PLAN-001` (TRPO vs PPO-clip baseline) went through the whole
  strict workflow: submitted with a workflow contract, approved by a confirmed
  decision, frozen and checklist-bound, run against four bound runs, labelled
  by the user, read out and confirmed by a result review, then closed.
  `PLAN-002` (clip epsilon ablation) is still a draft and waits on the user's
  choice between an epsilon sweep and the KL-penalty variant.
- **One frozen stage** (`PLAN-001-S1`) with its rules hash, its evidence page
  and its appendix (the endpoint table is mirrored row for row in both),
  bound to the four synthetic runs `t2p-trpo-s1`, `t2p-trpo-s2`,
  `t2p-ppo-s1`, `t2p-ppo-s2`.
- **A confirmed result** (`RES-PLAN-001`) with the user's review and two
  findings: one answers the open question, one records that seed variance
  alone explains the gap.
- **A methodology store** with a closed round (two documents; the first document
  was rewritten after the user's annotation batch), two rulings in force, one
  proposed ruling, one decided and one open methodology decision, an answered
  and an open question, a risk, literature findings, three proposed glossary
  terms and one proposed working agreement.
- **A Methodology Blueprint** (approved v1 plus a waiting v2 proposal): seven
  steps over three phases and three parts, built from the records above. The
  approval carries a clearly synthetic quote. The bundle's Blueprint rows were
  generated with `expnote methodology blueprint propose/approve` and exported.
- **A run registry workspace** (`ppo-runs`) with six synthetic runs, a
  benchmark matrix of 2 tasks x 3 algorithms (6 cells; 2 linked and 4 open) and a
  cross-run analysis document backed by two standard-library CSV series.
- **A robotics run-template example** in the same workspace: the topic
  "Arm policy evaluation (robotics)" uses the `robotics-policy-eval` template and
  holds two synthetic runs (`rt-eval-a`, `rt-eval-b`) that pin revision 1 and
  2 of the rig `demo-arm`, with success k/n, failure counts, a per-trial `.jsonl`
  artifact and one tiny generated PNG (no video).

## How to use it

```bash
expnote demo init        # write it under the expnote data home and register it
expnote check --project ppo --json
expnote methodology check --project ppo --json
expnote web --demo       # or: expnote demo open
expnote demo reset       # rebuild it from the package assets
expnote demo remove      # delete the sample, its state and its registrations
```

The sample never overwrites an existing project: if a project with id `ppo` is
already registered for another folder, `expnote demo init` refuses with
`PROJECT_ID_TAKEN`. It also never makes itself the active project or the active
workspace when one is already set.

The project state lives under the expnote data home at
`research/projects/ppo/` (profile, images, evidence artifact, SQLite stores and
the `ops/` exports) and the run registry at `workspaces/ppo-runs/`. The sample
root under `demos/trpo-to-ppo/` holds the marker and the restored methodology
bundle copy.

## Layout of these assets

- `assets/profile.md` the sample's managed profile (`images.dir: images`)
- `assets/notes/` the authored note bodies (lifecycle fields stripped; the
  workflow replay writes their state and fields into the stores)
- `images/trpo-vs-ppo.svg` the deterministic SVG figure (no plotting library)
- `evidence/curve.json` the synthetic deliverable registered as evidence
- `methodology-bundle/` a `methodology export` bundle with its manifest and
  checksums
- `workspace.json` the run-registry seed (runs, docs, benchmark matrix)
- `doc-assets/t2p-analysis/` the analysis document body, `charts.json` and the
  two CSV series the charts read
- `demo.json` the paths and ids this materializer reads
