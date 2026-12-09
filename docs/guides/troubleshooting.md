# Troubleshooting

Four commands tell you what is wrong, and each reads a different layer. Run them
in this order; the first two never write.

| Command | Layer | Writes | Signal |
| --- | --- | --- | --- |
| `expnote validate` | run registry workspace | no | counts, stale `running` runs, missing required metadata, projection conflicts |
| `expnote check` | research notes (vault or project folder) | no | `FAIL` / `WARN` / `INFO` findings with codes |
| `expnote methodology check` | methodology store | only with `--apply` | structure, sources and loop findings; exit 1 on a FAIL |
| `expnote doctor` | environment and hygiene | only with `--apply` | `OK` / `INFO` / `WARN` / `FAIL` flags with a remediation |

## Read the envelope first

Almost every refusal already tells you what to do. With `--json` the error object
carries `code`, `message`, `remediation` and `details`:

```bash
expnote methodology plan link PLAN-001 --tests DSN-0001 --agent model-name --json
```

Without `--json` the same text is printed. `details` is where the actionable part
usually is: the Findings that block a close, the tables an adopt would archive, the
record a stale page was looking at.

Exit codes narrow the search:

| Exit | Read it as | First thing to check |
| --- | --- | --- |
| 2 | usage, or a rule refused the request | the flag you typed; `--help` |
| 3 | not found | the id, and whether the project is the one you think |
| 4 | dry run, nothing written | expected on a preview — add `--apply` |
| 5 | gate, stale store, archived row, conflict | the remediation line names the command |
| 6 | environment | `expnote doctor`, the vault path, installed extras |
| 7 | the user's words are missing or wrong | you are relaying an act only the user may perform |

## `expnote validate`

The run registry's own check. It reports `ok: false` for a stale `running` run
(`--stale-running-days`, default 2, `0` disables), a run missing required metadata
(declared per topic with `expnote topic set-schema`), and projection conflicts.

```bash
expnote validate --workspace ppo-runs --json
expnote validate --workspace ppo-runs --stale-running-days 7 --json
```

A stale `running` run is not an error the tool can fix: `status` is manual. Update
it once you know the outcome:

```bash
expnote run update t2p-trpo-s1 --workspace ppo-runs --status finished \
  --result "Synthetic final mean return" --json
```

Missing metadata is a schema declaration problem, not a lost value: the topic
declares required keys, and `run add` / `run update --meta` supplies them.

## `expnote check`

Content checks over the research notes: frontmatter, links, lifecycle gates,
workspace references, and — on a project with methodology records — the
`METHOD.*` and `LOOP.*` codes. It reads the store as a read-only snapshot and
refreshes the note index unless you pass `--no-refresh`.

```bash
expnote check --project example --json
expnote check --project example --level FAIL --code LOOP.NO_FINDING --json
expnote check --project example --plan PLAN-001 --json
expnote check --project example --compat vault-py --json   # hide the new codes
```

Exit 1 means at least one `FAIL`. Warnings alone exit 0. `--fields` narrows the
printed keys when you are reading many findings.

`DEC.NOT_CONFIRMED` is a `FAIL` finding, not a command error: a plan cites a
decision that is not confirmed. Confirm it on the Decisions page, or record the
confirmation on the user's words.

## `expnote methodology check`

The methodology store's structural and source checks: a Finding with no source
(`METHOD.FINDING_NO_SOURCE`), a document version with no stored text
(`DOC.TEXT_MISSING`), a plan link pointing at no plan (`METHOD.PLAN_DANGLING`), a
methodology plan with no `tests` link (`LOOP.PLAN_UNTESTED`), missing review marks
(`LOOP.REVIEW_MARK_MISSING`), and the warnings `METHOD.DECISION_NO_FINDING`,
`METHOD.QUESTION_STALE`, `METHOD.RISK_NO_LINK`, `METHOD.ORPHAN`,
`METHOD.RULING_SOFT_LIMIT`, `LOOP.REVIEW_OPEN`, `LOOP.USER_PLAN_REMINDER`,
`LOOP.PLAN_UNLINKED`, `LOOP.EXEMPTION_EMPTY`, `SOURCE.CHANGED`,
`SOURCE.MISSING`, `SOURCE.UNREADABLE`, plus `INFO SOURCE.NEWER_VERSION`.

```bash
expnote methodology check --json
expnote methodology check --apply --agent model-name     # also records each source state
```

Without `--apply` it is read only. With it, each source's state is recorded
(`missing` for a target that is no longer a regular file, `unchecked` for one it
cannot read), which needs an agent name.

## `expnote doctor`

Environment and hygiene only — never content. It reports sync-conflict files,
leftover `_expnote/` exports inside topic folders
(`DISCUSS_TOPIC_EXPORT_LEFTOVER`), stale `.expnote.*.tmp` files from a crashed
write, unreadable paths and the installed optional extras.

```bash
expnote doctor --project example --json
expnote doctor --project example --fix-list --json
expnote doctor --project example --cleanup --probe-sync --apply   # sync probe, then remove it
```

`--apply` deletes stale temp files. `--probe-sync` writes a dot-prefixed file and
an ordinary file into the project folder to test your sync client, and
`--cleanup --probe-sync --apply` removes the probe.

## The refusals you will actually hit

### `LOOP.PLAN_UNLINKED` (exit 5)

A non-exempt plan reached `plan submit` / `plan advance --to approved` / close
without a methodology link record. Record what the plan tests, or that the user
asked for it:

```bash
expnote methodology plan link PLAN-001 --tests DSN-0001 --prediction "…" \
  --agent model-name --apply
expnote methodology plan request PLAN-002 --quote "<the words the user typed>" \
  --agent model-name --apply
```

`PLAN_EXEMPT` on those two commands is the opposite case: the plan was exempted at
the schema-14 migration and keeps its old workflow.

### `LOOP.NO_FINDING` (exit 5)

The plan has a live `tests` link and no Finding from its result analysis. Record
one, citing the result note or a linked analysis:

```bash
expnote methodology finding add --plan PLAN-001 --statement "…" --grade toy \
  --source "{\"kind\": \"plan-material\", \"planPart\": \"result\", \"target\": \"RES-PLAN-001\"}" \
  --supports DSN-0001 --agent model-name --apply
```

If the run taught nothing about the method, record one Finding and mark it
`finding no-consequence --reason`.

### `LOOP.FINDING_UNRESOLVED` (exit 5)

A produced Finding is linked to nothing. Link it to the method (`supports`,
`contradicts`, `link add`, or a `raised-in` Decision/Question/Risk) or mark it no
consequence — `details.findings` names the ones that block the close. `--force`
does not lift this gate.

### `LOOP.REVIEW_MARK_MISSING` (exit 5, or FAIL in the checks)

`res review --verdict pass` writes review marks after the result commits, and a
crash between the two steps leaves them missing. Repair:

```bash
expnote methodology review --sync --json          # preview: exit 4, even when the list is empty
expnote methodology review --sync --apply --agent model-name
```

`plan close` and `plan advance --to closed` run the same repair before the close
gate.

### `USER_WORDS_REQUIRED` (exit 7)

You called a user act without the user's words. Answering a Decision, approving or
rejecting a Ruling text, agreeing or retiring a term or agreement, dropping a
Question, closing a round and `adopt` all need exactly one of `--quote`,
`--choice`, `--choice-file`. Do not invent the sentence: ask the user, show a
dialog, or let them click the page.

### `CHOICE_MISMATCH` / `CHOICE_TEXT_MISMATCH` (exit 7)

The dialog you passed does not match the act. `CHOICE_MISMATCH` means the selected
label was not one of the options `shown`, or the option's `act` is a different act
than the command performs. `CHOICE_TEXT_MISMATCH` means the dialog never named the
record (by id, or by its text when that text is at least 12 characters) or the
pending text you act on is not there whole. Show the id, keep `label`,
`description` and `act` exactly as the dialog showed them, and retry.

### `PAGE_STALE` (HTTP 409, exit 5 from a command)

A page act carries what the page showed — a round number, a term version, a
dialog's option set — and the store has moved since. Nothing is written. Reload
the page and repeat; do not resend the same body. The CLI equivalents name the
version instead: `ruling approve --text-id`, `glossary agree --expected-version`,
`agreement approve --expected-text`, `todo edit --expected-version`.

### `ENV_MISSING_DEPENDENCY` (exit 6)

An optional extra is not installed. The research layer's YAML work needs PyYAML:

```bash
python -m pip install "expnote[research]"
```

Charting adds `wandb` and `tensorboard`; the Web UI's W&B and TensorBoard panels
report their own reasons (`tensorboard_not_installed`) instead of failing the
page. `numpy` is needed only for `.npz` chart sources.

### `VAULT_UNAVAILABLE` (exit 6)

The project's registered local Markdown root cannot be reached — a moved folder,
an unmounted drive, another machine. (The historical term is `vault`:
`--vault-root`, `vaultRoot`; Obsidian is optional and no `.obsidian/` directory
is required.) The error lists every path it tried and the rebind command:

```bash
expnote project show example --json
expnote project rebind example --vault-root /new/path/to/vault
```

### `RealHomeUnderTest`

This is a `RuntimeError`, not a research error, so it has no envelope code. Test
code (or anything that imported the test helpers, or a shell with
`EXPNOTE_TEST_MODE=1`) resolved a config or data home outside the temporary
directory. Point both at a temp directory:

```bash
export EXPNOTE_TEST_MODE=1
export EXPNOTE_CONFIG_HOME=/tmp/expnote-drill/config
export EXPNOTE_DATA_HOME=/tmp/expnote-drill/data
```

Setting `EXPNOTE_TEST_MODE=1` on a real machine makes real commands fail by
design. Unset it when you leave the drill.

## Other common situations

- **`STORE_MIGRATED` on the first command** is a warning, not a failure: the store
  was migrated in place and a `.vN.bak` was written. See
  {doc}`upgrade-and-rollback`.
- **`EXPORT_DIR_UNSET` after a round close** means the close stands but no bundle
  was written. Set the directory once:
  `methodology export-dir --set DIR --apply`.
- **`STORE_RESTORE_PARTIAL`** is expected from `restore-store`: the JSONL form
  never carried methodology records or document texts. Use the bundle.
- **`RESTORE_NEEDS_BUNDLE`** means `restore-store --replace` met a store that holds
  methodology records; restore the bundle into an empty store instead.
- **`ARCHIVED`** means the project is adopted and you wrote to a row adoption
  froze. Record a new methodology record, or restore the adopt backup.
- **`HISTORICAL` batch states** (`BATCH_HISTORICAL`, `已发布于选项对话框之前`) mean the
  batch was published before the publish dialog existed: it asks for nothing, and
  there is nothing to deliver.
- **A run page's chart panel is empty** while `validate` is clean: the chart
  dependency, the `wandb_url`, or the `tensorboard_dir` path is the problem, not
  the record. See {doc}`web-ui-runs`.

## See also

- Every error code: {doc}`../reference/errors-and-exit-codes`.
- Environment variables: {doc}`../reference/env-vars`.
- The agent side of these gates: {doc}`agent-protocol`.
