(en-tutorials-index)=

# Tutorials

These tutorials are hands-on and grouped by expnote's two functions. They run
on the **built-in sample** or on a fresh workspace you create yourself, so you
never need real data, a GPU or a server: `expnote demo init` writes a synthetic
TRPO-to-PPO study — six runs in two topics (four toy runs and two robotics
evaluation runs), a two-task × three-algorithm benchmark, an analysis document,
and a methodology store with three proposed glossary terms and a Blueprint
whose approved v1 has a waiting v2 proposal.

Every number in the sample is synthetic. The curves follow the textbook shape
of the two update rules; they are not training output, and the figures and
tables say so in their own titles.

## Function 1 — Experiment & training logs

```{list-table}
:header-rows: 1

* - Tutorial
  - You will
  - Audience
  - Time
* - {doc}`experiments`
  - Record a small training study from scratch (init, collection, topic, runs,
    analysis document with CSV charts, benchmark matrix), query/diff/validate
    it, and compare it with the sample.
  - Anyone recording experiments; agents that log runs
  - 10–15 min
```

## Function 2 — Research SOP

Start with `research` to read one finished research loop, then run the next
cycle yourself in `research-next-cycle`. `agent-round` is one complete
human–agent turn.

```{list-table}
:header-rows: 1

* - Tutorial
  - You will
  - Audience
  - Time
* - {doc}`research`
  - Read a finished loop on the sample — Blueprint, discussion round,
    PLAN-001, evidence, confirmed result, findings, and the three items waiting
    for the user (a proposed Ruling, an open Decision, a draft Plan).
  - Researchers running plans; agents that write the records
  - 15 min
* - {doc}`research-next-cycle`
  - Run the next cycle yourself on the sample — answer `DSN-0002`, revise
    the Blueprint, create `PLAN-002`, record runs, label evidence, review the
    result, and write the optional summary Analysis.
  - Researchers; agents working with them
  - 20–30 min
* - {doc}`agent-round`
  - Run one complete human–agent collaboration turn: inbox, documents,
    `respond` YAML, dry run, apply, turn check, hand back.
  - Agents; researchers who work with them
  - 10–15 min
```

## Optional migration

```{list-table}
:header-rows: 1

* - Tutorial
  - You will
  - Audience
  - Time
* - {doc}`migrate-from-obsidian`
  - Optional: migrate existing Obsidian notes / legacy expnote vaults into the
    current schema and model, with a backup first. Brand-new projects: start
    with the Function 1 or Function 2 tutorials instead — a plain local folder
    needs no Obsidian ({doc}`../start/faq`).
  - Users with an existing vault
  - 5–10 min
```

## Before you start

Use Python 3.11 or later and a Bash shell. From a checkout of the
[expnote repository](https://github.com/JaimeParker/expnote), install the
research extra (needed by the built-in sample and every tutorial):

```bash
python -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[research]'
```

The `tutorials/experiments` CSV charts need no plotting library; add the
`charts` extra only if a tutorial step uses a Python chart script or `.npz`
chart source. The full extras table is in {doc}`../start/install`.

Run every command in that shell. The sample's bundled files and SQLite state are
written only inside your `EXPNOTE_DATA_HOME`; registering the sample project and
workspace writes their registrations in `EXPNOTE_CONFIG_HOME`. It never writes
into a vault or local folder you already have.

```{tip}
`expnote demo init` refuses to overwrite anything: if the project id `ppo` is
already registered for another folder it stops with `PROJECT_ID_TAKEN`. It
never makes itself your active project or workspace when one is already set.
```

When you finish, `expnote demo remove` deletes the sample, its state, and its
registrations. `expnote demo reset` rebuilds it from the package assets after
you have changed things.

New to expnote? Read {doc}`../start/mental-model` first, then come back.

```{toctree}
:hidden:

migrate-from-obsidian
```
