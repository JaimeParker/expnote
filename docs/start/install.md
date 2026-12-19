(en-install)=

# Install expnote

expnote is a local-first toolkit: a command-line tool that keeps experiment
records, research methodology records and their documents in SQLite, plus a Web
UI that serves the same store on `127.0.0.1`. Nothing runs on a server, and
nothing is sent anywhere.

## Requirements

- Python 3.11 or newer.
- A terminal. The examples below use a Bash-style shell.
- SQLite, which ships with Python: there is no database server to install and
  no migration to run by hand.

No Node.js and no build step: the Web UI is plain static files served by the
CLI.

## Install from a checkout

```bash
git clone https://github.com/JaimeParker/expnote
cd expnote
python -m venv .venv
. .venv/bin/activate
python -m pip install -e ".[research]"
```

`-e` (editable) keeps the checkout linked, so `git pull` is the upgrade and the
`expnote` command always runs the code you have. The `research` extra adds
PyYAML, which the research layer reads: vault front matter, `methodology
respond`, `methodology load`, and the built-in sample.

### Extras

| Extra | Adds | Needed for |
| --- | --- | --- |
| *(none)* | Typer, FastAPI, uvicorn, Markdown, Plotly | the run registry, the Web UI, every run and benchmark command |
| `research` | PyYAML | the research layer and the built-in sample: plans, evidence, results, methodology YAML and `expnote demo init` |
| `charts` | matplotlib, numpy | optional chart helpers: `.npz` series sources and Python chart scripts that use matplotlib; the tutorials' CSV charts need no plotting library |
| `semantic-local` | fastembed | optional local embeddings for `expnote index semantic` |
| `semantic-ann` | numpy, usearch | optional ANN file for large semantic indexes |
| `dev` | pytest, pyyaml, ruff | the test suite and the linter |

A run-registry-only install (`python -m pip install -e .`) is a supported setup:
runs, benchmarks and the Web UI work without the research layer.

Which tutorial needs which: every tutorial (and `expnote demo init`, quickstart
and live demo) needs `research`. `tutorials/experiments` needs only `research`:
its CSV series charts use the standard library, not `charts`. Install `charts`
when you add `.npz` chart sources or a Python chart script that draws with
matplotlib/numpy. No tutorial needs `semantic-local`, `semantic-ann` or `dev`;
those are for semantic search and for developing expnote itself.

## Check the install

```bash
expnote --help
expnote demo init
```

`expnote --help` lists the command groups. `expnote demo init` writes the
built-in TRPO→PPO sample, registers it as project `ppo` with workspace
`ppo-runs`, and prints what it wrote. Both exit 0.

`expnote demo remove` deletes the sample and its registrations again, so this
check leaves nothing behind.

:::{note}
Without the `research` extra the sample stops before it writes anything:
`ENV_MISSING_DEPENDENCY`, exit code 6, and a one-line fix — `pip install
"expnote[research]"`.
:::

## Where expnote keeps its files

| Path | Holds |
| --- | --- |
| `~/.config/expnote/config.toml` | the workspace registry: known workspaces and the active one |
| `~/.config/expnote/projects.toml` | research projects: project id, vault root, project folder, linked workspaces |
| `~/.local/share/expnote/workspaces/<name>/` | one workspace: `expnote.sqlite` (the run registry), `events.jsonl` (the audit log), `analyses/`, `notes/`, `doc-assets/` |
| `~/.local/share/expnote/research/projects/<project>/` | that project's methodology store (`annotations.sqlite`), its decision store (`decisions.sqlite`) and `events.jsonl` |
| `~/.local/share/expnote/research/index/<vault-id>/` | the note index expnote builds from the vault; safe to delete, it is rebuilt |
| the plain local Markdown research folder you chose (Research only) | your Markdown notes: plans, evidence, results, exported documents — never the SQLite stores. Obsidian is optional; see {doc}`faq` |

First, the two expnote homes: the config home (`EXPNOTE_CONFIG_HOME`, holding
the workspace and project registries) and the data home
(`EXPNOTE_DATA_HOME`, holding the SQLite stores, workspaces, and sample).
Only if you use Research do you also choose a plain local Markdown research
folder for your authored notes (the `--vault-root` folder); Obsidian is optional
and no `.obsidian/` is required — see {doc}`faq` for the full Obsidian,
plain-folder and importer answer. expnote writes nothing outside those homes
and that folder unless you explicitly ask for an exported copy
(`methodology export --dest DIR`, `methodology doc export`, `workspace pack`).

## Move the homes

Each home follows one environment variable, and expnote appends `expnote/` to
it, so point them at the *parent* directory you want:

```bash
export EXPNOTE_CONFIG_HOME=/tmp/expnote-check/config
export EXPNOTE_DATA_HOME=/tmp/expnote-check/data
expnote init --workspace scratch
```

`XDG_CONFIG_HOME` and `XDG_DATA_HOME` are read as fallbacks. Prefer the
explicit variables in scripts: a script that sets only the XDG variables shares
a home with the rest of your desktop, and a mistyped run then writes into it.

## Upgrade and uninstall

- **Upgrade:** `git pull` in the checkout. The schema migrates itself on the
  first command that opens an older store, and leaves a `*.vN.bak` copy beside
  it.
- **Back up first:** `workspace pack` for a workspace, `methodology export` for
  a project's records and documents.
- **Uninstall:** `python -m pip uninstall expnote`, then delete the two homes,
  the sample (`expnote demo remove`) and any plain local research folder you
  created.

## Troubleshooting

| Symptom | Cause and fix |
| --- | --- |
| `expnote: command not found` | the virtual environment is not active; run `. .venv/bin/activate` |
| `ENV_MISSING_DEPENDENCY`, exit 6 | PyYAML is missing: `pip install "expnote[research]"` |
| `SQLITE_BUSY`, exit 6 | another expnote process holds the write lock, for example the Web UI; close it or wait |
| `expnote demo init` says `PROJECT_ID_TAKEN` | a project with id `ppo` is already registered for another folder; `expnote project list` shows it |

## Next

- {doc}`quickstart` — ten minutes on the built-in sample, both Web UIs.
- {doc}`mental-model` — the two functions and how they connect.
- {doc}`../concepts/records-and-stores` — the same layout, seen as a design
  decision rather than a table of paths.
