(en-reference-env-vars)=

# Environment variables

expnote reads only a small set of variables. Everything else is an option, and an
option wins over the environment.

## Homes

| Variable | Effect |
|---|---|
| `EXPNOTE_CONFIG_HOME` | the base of the config home; `expnote` is appended, so `.../expnote/config.toml` and `.../expnote/projects.toml` |
| `EXPNOTE_DATA_HOME` | the base of the data home; `expnote` is appended, so `.../expnote/research/...` and `.../expnote/workspaces/...` |
| `XDG_CONFIG_HOME` | the fallback for the config home when `EXPNOTE_CONFIG_HOME` is unset |
| `XDG_DATA_HOME` | the fallback for the data home when `EXPNOTE_DATA_HOME` is unset |

The defaults are `~/.config/expnote` and `~/.local/share/expnote`. The
`EXPNOTE_*` variables take precedence over the `XDG_*` ones, which take precedence
over the home directory.

```bash
EXPNOTE_CONFIG_HOME=/tmp/scratch/config EXPNOTE_DATA_HOME=/tmp/scratch/data expnote project list --json
```

Both roots are resolved before any file is opened, so a bad value fails before
anything is created. Use them in scripts and in test harnesses that must not touch
a real home.

## The acting agent

| Variable | Effect |
|---|---|
| `EXPNOTE_ACTOR` | the actor written to the audit log, and the fallback agent name for a methodology write |
| `EXPNOTE_AGENT_PRODUCT` | the agent program's slug (`codex`, `pi`, ...), the default of `--product`; without it `CLAUDECODE=1` and `GEMINI_CLI=1` are detected |

For a methodology write the value must read `agent:<model>`; `--agent <model>` is
the preferred form and wins over the variable. A malformed value, or a reserved
name (`user`, `web`, `system` and look-alikes), is `USAGE_BAD_ACTOR` (exit `2`).
An act reserved to the user never accepts this variable as a substitute for the
user's words.

## WebDAV backup

| Variable | Effect |
|---|---|
| `EXPNOTE_WEBDAV_PASSWORD` | the WebDAV password for `expnote backup`; read in memory only, never written, printed or audited. It goes before the password saved in Settings, `~/.netrc` and the optional keyring |

## The browser

| Variable | Effect |
|---|---|
| `EXPNOTE_NO_BROWSER=1` | `expnote web` and `expnote demo open` start the server but do not open a browser |

`--no-open` does the same for a single invocation.

## Test isolation

| Variable | Effect |
|---|---|
| `EXPNOTE_TEST_MODE=1` | turn on the home guard |

Under the guard, `config_home()` and `data_home()` raise `RealHomeUnderTest` (a
`RuntimeError`, not a `ResearchError`) for the default `~/.config/expnote` or
`~/.local/share/expnote`, and for any home outside `tempfile.gettempdir()`
(`TMPDIR` counts). The guard is also on when pytest or `PYTEST_CURRENT_TEST` is
present.

The guard exists so a test can never write into a real home. The CLI and the web
server never import pytest, so **setting this variable on a real machine only
makes real commands fail** — do not put it in a shell profile.

`RealHomeUnderTest` is deliberately not a `ResearchError`: it carries no error
code and no exit-code mapping, so it surfaces as a traceback instead of a tidy
envelope.

## Parity checks (tests only)

| Variable | Effect |
|---|---|
| `EXPNOTE_PARITY_VAULT` | a frozen vault copy to compare the index against |
| `EXPNOTE_PARITY_PROJECT` | the project folder inside that copy |
| `EXPNOTE_PARITY_IMAGES` | the images folder inside that copy |

These exist so the paused parity tests can run against a snapshot. They are not
part of the user surface, they change nothing in normal use, and a command never
reads them. Treat them as internal.

## `EXPNOTE_WORKSPACE` — not a supported variable

There is no `$EXPNOTE_WORKSPACE`. A run-registry command finds its workspace in
this order:

1. `--workspace <name>` or `--workspace-dir <path>` on the command line;
2. the `active_workspace` key in `~/.config/expnote/config.toml`, which
   `expnote workspace use <name>` sets;
3. otherwise the command fails and asks for `expnote init --workspace <name>` or
   `expnote workspace use <name>`.

A methodology or plan command finds its project the same way: `--project <id>`,
then `active_project` in `projects.toml`, then `expnote project use <id>`. Setting
an environment variable has no effect, so a script that needs a specific workspace
should pass `--workspace` rather than rely on the active one.

## Internal variables

Two more names appear in the code and are not for scripts:

| Variable | Effect |
|---|---|
| `EXPNOTE_READER` | the reader identity used to compute a document's unread feedback |
| `EXPNOTE_WEB_DETACHED_CHILD=1` | set by `expnote web --detach` on the child it spawns, so the child does not spawn another |
