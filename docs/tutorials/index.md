(en-tutorials-index)=

# Tutorials

These four tutorials are hands-on. Each one runs on the **built-in sample
project**, so you never need real data, a GPU, or a server: `expnote demo init`
writes a synthetic TRPO-to-PPO study (four toy runs, a benchmark matrix, one
analysis document, a methodology store with one closed round) into your own
data directory.

Every number in the sample is synthetic. The curves follow the textbook shape of
the two update rules; they are not training output, and the figures and tables
say so in their own titles.

```{list-table}
:header-rows: 1

* - Tutorial
  - You will
  - Audience
  - Time
* - {doc}`experiments`
  - Register four runs, build a task × algorithm benchmark, read a cross-run
    analysis document with CSV-backed charts, query, diff, validate, pack.
  - Anyone recording experiments; agents that log runs
  - 10–15 min
* - {doc}`research`
  - Explore one closed methodology loop, then take the three live items the
    sample leaves for you in the Web UI.
  - Researchers running plans; agents that write the records
  - 15 min
* - {doc}`agent-round`
  - Run one complete Human–Agent collaboration turn: inbox, documents,
    `respond` YAML, dry run, apply, turn check, hand back.
  - Agents; researchers who work with them
  - 10–15 min
* - {doc}`migrate-from-obsidian`
  - Bring an existing Obsidian vault or an old discussion folder into the
    current schema and model, with a backup first.
  - Users with an existing vault
  - 5–10 min
```

## Before you start

Use Python 3.11 or later and a Bash shell. From a checkout of the
[expnote repository](https://github.com/JaimeParker/expnote), install the
research and chart extras:

```bash
python -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[research,charts]'
```

Run every command below in that shell. The sample writes only inside your
`EXPNOTE_DATA_HOME`, never into a vault you already have.

```{tip}
`expnote demo init` refuses to overwrite anything: if the project id `ppo` is
already registered for another folder it stops with `PROJECT_ID_TAKEN`, and it
never makes the sample your active project or workspace.
```

When you finish, `expnote demo remove` deletes the sample, its state, and its
registrations. `expnote demo reset` rebuilds it from the package assets after
you have changed things.

New to expnote? Read {doc}`../start/mental-model` first, then come back.

```{toctree}
:hidden:

experiments
research
agent-round
migrate-from-obsidian
```
