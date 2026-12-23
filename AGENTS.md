# expnote Agent Instructions

## Project Shape

- `expnote` is a generic experiment-record CLI.
- SQLite is the source of truth.
- Browse run records, analysis documents, and benchmarks in the Web UI.
- `Purpose`, `Relation`, `Result`, `Metadata`, and `Analysis` belong in SQLite.
- The research vault holds authored plans, evidence, and results.
- Framework integrations and lab-specific behavior belong in adapters or
  projection code, not in the core schema by default.

## Development Rules

- Make surgical changes that trace directly to the requested behavior.
- Prefer the smallest implementation that passes focused tests.
- Do not add future-facing abstractions, configuration, or integrations unless
  they are required by the task.
- For legacy workspaces, preserve user-authored Markdown outside expnote managed
  blocks. Import Analysis edits only when explicitly requested. Manage collection
  tables only inside `expnote:collection-table` markers under `##` headings. Old
  `expnote:moc-table` blocks are still read, and are converted in place on the
  next explicit sync.
- Keep command output deterministic, especially for `--json`.
- Mutating CLI commands should write audit events to the configured
  `events.jsonl`.
- Keep run workspace state outside the research vault.
- Agents that use `expnote methodology` (the same commands as `expnote
  discuss`) follow `docs/guides/discussion-agent-guide.md`; update it with the
  command surface.
- A project's discussions may live outside the vault (`methodology root`); keep
  every discussion path going through `document_dir(..., "discuss")`,
  `file_key`/`file_path` and `vault_rel`, which know that root.
- `expnote methodology promote --apply` (also `expnote discuss promote`) is the
  user's act (interactive terminal or Web UI only); agents never run it or work
  around that check.

## Testing

- Add or update tests before changing behavior when fixing bugs or expanding CLI
  guarantees.
- Use `CliRunner` tests for CLI behavior and temporary directories for workspaces.
- Tests run with temporary config and data homes (`tests/conftest.py`); under
  test, `config_home()` and `data_home()` raise `RealHomeUnderTest` for a home
  outside the temporary directory. Do not bypass this, and give test projects
  synthetic ids (the fixture project is `mockid`).
- Verify soft-deleted records are hidden from normal list/query/projection flows.
- Run focused tests while iterating, then run the full suite:

```bash
PYTHONPATH=. PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 pytest -q
```

- The full suite takes about 15 minutes in one process. `tests/conftest.py`
  keeps it there: it builds the CLI's click command once per app (typer
  otherwise rebuilds all commands on every `CliRunner.invoke`), and test
  processes skip disk syncing (`os.fsync` is a no-op, SQLite runs with
  `synchronous=OFF`). Keep both; a test that checks fsync patches it itself.
- `PYTEST_TIME_SUMMARY=10` prints the slowest files and functions at the end
  of a run. After a full run, a file or function new near the top needs a
  reason.
- A check repeated for every entry (every command, document kind, endpoint)
  must be cheap per case. Run an expensive path (a web page render, a Node
  DOM run, a subprocess) once per group or on named representatives, unless
  the behaviour really differs per entry.

Run lint before handoff:

```bash
RUFF_CACHE_DIR=/tmp/expnote-ruff-cache ruff check .
```
