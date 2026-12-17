# expnote

`expnote` is a local-first CLI for training runs, experiment records, and
benchmark matrices. It stores structured records in SQLite. Use the local
Web UI to browse runs, compare benchmark cells, and edit analysis.

Research links a run workspace to a local Markdown research folder of plans,
evidence, and results — a plain folder of Markdown files and figures, editable
in any editor. The historical CLI/config term for it is `vault`
(`--vault-root`, `--layout vault`); Obsidian is strictly optional and no
`.obsidian/` directory is required.
Training frameworks and metric trackers can integrate through adapters.

- **Tutorials:** [English](docs/index.rst) · [简体中文](docs/zh/index.rst)
- **Workflows:** [Training and benchmarks](docs/tutorials/experiments.rst) ·
  [Research](docs/tutorials/research.rst)
- **Reference:** [Agent Quickstart](docs/agent-quickstart.md) ·
  [Research folder guide](docs/research-vault.md)
- **Maintainers:** [Build and publish the docs](docs/README.md)

## Methodology: records, documents and plan gates

`expnote methodology` is the command group for a project's research methodology;
`expnote discuss` is the same group under the old name, so every
`expnote discuss ...` line still runs. The methodology lives in SQLite as linked
records: Rulings (`RUL-`, the few project-wide principles in four sets), Decisions
(`DSN-`, one design point: question, options, chosen option, reasons), Questions
(`QST-`), Findings (`FND-`, a statement, a grade and at least one source), Risks
(`RSK-`, with a fallback), working agreements and glossary terms, joined by typed
links (`supports`, `contradicts`, `tests`, `produced`, `supersedes`,
`depends-on`, `raised-in`).

**Authorship is explicit.** Agent acts name the agent (`--agent <model>` or
`EXPNOTE_ACTOR=agent:<model>`); the user's acts (answering a Decision, approving
or rejecting a Ruling text, agreeing an agreement or a term, dropping a Question,
closing a round) take the user's own words verbatim (`--quote`, `--choice`,
`--choice-file`) and are refused without them. Agents only propose Rulings,
agreements and terms; nothing is in force until the user approves that exact
text. An act settles at once: there is no confirmation queue. Every write
previews by default (exit 4) and needs `--apply`.

```bash
expnote methodology inbox --json     # what waits at the start of a turn
expnote methodology status --json    # adoption details and counts
expnote methodology map              # mind map generated from the live links
expnote methodology trace DSN-0001   # words, sources, Findings, plans, dependents
expnote methodology check            # structure and source checks, exit 1 on FAIL
```

**Adoption.** A project keeps the old discussion model until `expnote methodology
adopt` (the user's act, on their words) archives the old rulings, `DQ-` decisions,
topic maps, roadmap and main decisions as read-only and turns the old write
commands, `respond` keys and page endpoints into refusals. Schema migration to
v14 is automatic and separate from adoption: the first `methodology` command
(not `check`) that opens an older store migrates it in place and leaves an
`annotations.sqlite.vN.bak` beside it. `methodology load FILE.yaml` loads a
batch of records after adoption.

**Documents.** A document's text, every version of it, is kept in SQLite:
`methodology doc new --from FILE --kind --slug --title` stores a new document and
`methodology doc publish DOC --from FILE` a new version. Publishing
(`methodology doc new` / `doc publish` / `publish`) stores the body in
`annotations.sqlite` (`doc_texts`) and creates no Markdown document file on
disk; the SQLite store, audit log `events.jsonl`, and derived backups such as
`ops/annotations.jsonl` update normally, and readable Markdown files are
written only by explicit `doc export`, `methodology export`, or user-only
`promote`. `doc import-comments` reads the user's `by user:` comments from one. A
file changed on disk does not become a version or a feedback item. Topic paths
are logical locations for exports or imported/existing files — provisioning a
folder or a Git repository per topic is not required to publish — and an
optional external `methodology root` can be any eligible directory. These are
the methodology documents; the workspace `expnote doc` commands below are a
separate store.

**Plan loop.** Before a plan may be approved, record what it tests, or that the
user asked for it: `methodology plan link PLAN --tests DSN-0001 --prediction
"..." --agent MODEL --apply`, or `methodology plan request PLAN --quote "<the
user's request>" --agent MODEL --apply`. Without that record `expnote plan
submit` and `plan advance --to approved` fail with `LOOP.PLAN_UNLINKED`. When a
result analysis is confirmed (`expnote res review --verdict pass`), expnote
writes review marks on the tested records and moves them under review;
`methodology review --sync --apply` repairs missing marks.
`methodology finding add --plan PLAN --source '<json>'` records what the plan
found, citing its result or a linked analysis, and every produced Finding must be
linked to the method or marked `finding no-consequence` before `plan close` /
`plan advance --to closed` passes; `--force` does not skip that gate. Plans that
existed at the v14 migration stay exempt.

**Web UI.** One methodology page per project at `#/p/<project>/methodology`:
Rulings with their pending texts, Decisions waiting on the user and under review,
open Questions, Risks, the generated mind map and the topics, with working
agreements, glossary and the archive in the folded footer. Record pages are
`#/p/<project>/m/<id>`, for old ids too. Publishing a document's annotations opens
a dialog of options (`methodology batch-actions`: rewrite, research, free,
record-only); the option the user picks, with their words, is the instruction the
agent delivers.

**Export.** `methodology export-dir --set DIR --apply` chooses a directory outside
the research folder and outside protected roots. `methodology export --apply` writes the complete bundle there —
`MANIFEST.json` with counts and checksums, `METHODOLOGY.md`, the records, every
topic's documents and annotations, and the archive — after each round close and on
demand, and `methodology restore-export DIR --apply` verifies it and restores it
into an empty store. `export-store` / `restore-store` remain a partial JSONL
backup of the old tables (`STORE_RESTORE_PARTIAL`), and `restore-store --replace`
refuses once methodology records exist. On an adopted project the generated
record files (`ROADMAP.md`, `CONSENSUS.md`, `DECISIONS.md` and
`main-decisions.jsonl`) keep their adoption content, while `FEEDBACK.md`,
`GLOSSARY.md` and `DIAGRAMS.md` keep being written.

Agents follow [docs/guides/discussion-agent-guide.md](docs/guides/discussion-agent-guide.md)
for the command surface; the [research folder guide](docs/research-vault.md) puts
this beside plans, evidence and results.

## Install for development

From this repository:

```bash
python -m pip install -e ".[dev]"
```

Without installing, run commands with:

```bash
PYTHONPATH=. python -m expnote.cli --help
```

## Quick start

```bash
expnote init --workspace stackcube-demo

expnote collection add \
  --workspace stackcube-demo \
  --collection-id stackcube \
  --title "StackCube training" \
  --json

expnote topic add "260703-StackCube SAC reproduction" \
  --workspace stackcube-demo \
  --collection-id stackcube \
  --json

expnote run add \
  --workspace stackcube-demo \
  --collection-id stackcube \
  --topic "260703-StackCube SAC reproduction" \
  --run-id a7zf90k7 \
  --purpose "Reproduce seed=1 trajectory on current main" \
  --analysis "Initial observation notes" \
  --status running \
  --meta algo=sac \
  --meta env_id=StackCube-v1 \
  --json

expnote web --workspace stackcube-demo --no-open
```

`expnote run create --id ...` is also accepted as an alias for
`expnote run add --run-id ...`.

When a training run is tracked by wandb, prefer using the wandb run id as the
expnote run id. That keeps lookup simple across expnote and wandb.

## Built-in sample project

A readable sample project (a synthetic TRPO vs PPO-clip comparison with its
local Markdown research folder, its methodology bundle and its run registry) ships
with expnote:

```bash
expnote demo init            # write it under the data home and register it
expnote check --project ppo
expnote methodology check --project ppo
expnote web --demo           # or: expnote demo open
expnote demo reset           # rebuild it from the package assets
expnote demo remove          # delete the sample, its state and its registrations
```

Every number in the sample is synthetic and labelled as such. The sample never
overwrites a project and never becomes the active project or workspace when one
is already set.

The same workflow without installing:

```bash
PYTHONPATH=. python -m expnote.cli init --workspace stackcube-demo
```

## Benchmarks

Create a task-by-algorithm matrix, link finished or failed runs, and open the cells in
the Web UI. Follow the [training and benchmarks tutorial](docs/tutorials/experiments.rst).

## Cross-run analysis documents

Use `doc` commands when one analysis document compares or summarizes multiple
runs. SQLite stores the document body and run links. Open the document under
its collection in the Web UI.

```bash
expnote doc add \
  --doc-id calql-baseline-summary \
  --collection-id calql \
  --title "Cal-QL baseline summary" \
  --run-id a7zf90k7 \
  --run-id 53ojw3kc \
  --body "Initial cross-run comparison." \
  --json

expnote doc update calql-baseline-summary \
  --append-body "Seed 1 converged faster than seed 3." \
  --json

expnote doc show calql-baseline-summary --json
```

`--body-file`/`--append-body-file` (and the `run` equivalents
`--analysis-file`/`--append-analysis-file`) accept a file path or `-` for
stdin, avoiding shell substitution like `--body "$(cat notes.md)"`:

```bash
expnote doc update calql-baseline-summary \
  --append-body-file notes.md \
  --json
```

Doc bodies can reference Web-only charts with placeholders:

```markdown
Seed 1 converges faster early on.

{{ chart:eval_return }}

The later plateau suggests the bottleneck is not sample count.
```

Put chart data and configuration in the workspace state directory:

```text
<workspace-dir>/doc-assets/<doc_id>/
  charts.json
  metrics.csv
  plot.py
  curve.png
  curve.plotly.json
```

For the default local workspace layout, `<workspace-dir>` is usually `.expnote`.
Agents should copy or write data files there, write `charts.json`, then add a
matching `{{ chart:<chart_id> }}` placeholder with `expnote doc update`.

For simple CSV/NPZ series charts, use `charts.json`:

```json
[
  {
    "id": "eval_return",
    "title": "Eval Return",
    "type": "series",
    "source": "metrics.csv",
    "x": "step",
    "y": ["eval/return", "eval/success_rate"],
    "max_points": 2000
  }
]
```

For advanced charts, use a Python chart. The Web UI runs the script on demand
from the doc asset directory and expects both a static image and Plotly JSON:

```json
[
  {
    "id": "custom_curve",
    "title": "Custom Curve",
    "type": "python",
    "script": "plot.py",
    "png": "custom_curve.png",
    "plotly": "custom_curve.plotly.json",
    "timeout_seconds": 60
  }
]
```

## Web UI

Start a local Web UI that reads directly from SQLite:

```bash
expnote web --workspace stackcube-demo
```

Run and document detail pages include explicit Edit/Save controls. Saving from
the Web UI writes to SQLite and the audit log.

To start it in the background and return to the shell immediately:

```bash
expnote web --workspace stackcube-demo --detach --no-open
```

A detached start remembers its arguments per port; `expnote web --restart`
stops that server and starts it again with the same arguments.

The Web UI shows collections, topics, runs, benchmark matrices, and collection-level
analysis documents. It defaults to
`127.0.0.1`; pass `--host 0.0.0.0` only when you explicitly want LAN access.

## Agent-friendly output

Most mutating and query commands accept `--json` and return stable JSON.
Agents that cannot read repository files can learn the workflow from the CLI:

```bash
expnote guide agent
expnote guide agent --json
```

Agents that can read files should also read
[docs/agent-quickstart.md](docs/agent-quickstart.md).

```bash
expnote run query \
  --where "status = 'finished' AND topic = 'StackCube ablations'" \
  --order-by started_at desc \
  --json
```

For direct status lookup:

```bash
expnote run status running --json
expnote run query --status running --json
expnote run list --status finished --json
```

`status` is a manual expnote field. When a training job finishes, update it
explicitly:

```bash
expnote run update lu8qk41s --status finished
```

To fetch one field when the run id is known:

```bash
expnote run show lu8qk41s --field purpose
expnote run show lu8qk41s --field status
expnote run show lu8qk41s --field metadata --json
```

Metadata values written with `--meta` are strings. Use `--meta-json` for typed
`key=json` values, `--metadata-json` for a whole JSON object, and `--unset-meta`
to delete a key:

```bash
expnote run update lu8qk41s --meta-json seed=1 --meta-json use_wandb=true
expnote run update lu8qk41s --metadata-json '{"algo":"calql","seed":1}'
expnote run update lu8qk41s --unset-meta seed
```

Use `--append-analysis` to add an observation without replacing existing
Analysis. expnote inserts one blank line between the old and new text:

```bash
expnote run update lu8qk41s --append-analysis "Reward plateaued after 300k steps."
```

Use `--analysis-file`/`--append-analysis-file` to read long analysis text from
a file or `-` for stdin instead of an inline string.

Use `[[run_id]]` to link to a run from another record or from an analysis
document. The Web UI opens the matching run detail.

`run query` uses a restricted SQL-like syntax. `--where` supports simple
comparisons joined by `AND`; `--order-by` supports one whitelisted field plus
optional `ASC` or `DESC`. One-level metadata keys can be queried with
`metadata.<key>`:

```bash
expnote run query --status running --where "metadata.seed = 1" --json
expnote run query --where "metadata.seed = 1" --json
expnote run query --where "metadata.algo = 'sac'" --json
```

`OR`, `LIKE`, functions, nested metadata fields, and subqueries are not
supported yet.

Agent contract:

- Prefer `--json` for automation.
- Use `expnote workspace use <name>` once, or pass `--workspace <name>` on
  follow-up commands.
- Treat non-zero exit status as command failure.
- Update run fields with `expnote run update` and document bodies with
  `expnote doc update`.
- Record a one-line headline metric in `Result`, such as the final return or
  success rate. Put interpretation, comparisons, and next steps in
  `Analysis` or cross-run `doc` records.
- Refer to runs as `[[run_id]]` inside Purpose, Relation, Result, Analysis, and
  doc bodies when you want a clickable reference in the Web UI.
- Run `expnote guide agent --json` and read the `run_record_template` key
  for a full example of a finished record with good Purpose, Relation,
  Result, Analysis, and Metadata content, plus a short checklist.
- Use `expnote validate --json` before handing off long-lived notes.

## Move a workspace

Pack the SQLite workspace on the source machine and unpack it on the
destination.

```bash
expnote workspace pack training.tar.gz --workspace stackcube-demo
expnote workspace unpack training.tar.gz --workspace stackcube-demo --no-obsidian
```

Open the workspace with `expnote web --workspace stackcube-demo`. The
`--no-obsidian` flag is a legacy unpack option: it clears the projection
settings carried by older archives. Obsidian is optional either way — a plain
local folder works with no Obsidian app and no `.obsidian/` directory.

## Validate locally

```bash
PYTHONPATH=. PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 pytest -q
RUFF_CACHE_DIR=/tmp/expnote-ruff-cache ruff check .
```

Tests never touch your own config and data homes. `tests/conftest.py` points
`EXPNOTE_CONFIG_HOME`, `EXPNOTE_DATA_HOME`, `XDG_CONFIG_HOME` and
`XDG_DATA_HOME` at a temporary directory before collection, and every test gets
its own homes under `tmp_path`. While pytest is loaded, or after a helper under
`tests/research/` is imported (which sets `EXPNOTE_TEST_MODE=1`),
`config_home()` and `data_home()` raise `RealHomeUnderTest` for a default home
under `~` or for any home outside `tempfile.gettempdir()`. A script that reuses
the test helpers must set both `EXPNOTE_*` homes to a temporary directory.
