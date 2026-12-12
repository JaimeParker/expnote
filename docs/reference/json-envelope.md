(en-reference-json-envelope)=

# JSON envelope

Every command taking `--json` prints one JSON object on stdout and nothing else;
diagnostics go to stderr. Keys are sorted and text is UTF-8 (`ensure_ascii`
is off), so two runs of a deterministic command print identical bytes.

(en-cli-envelope-success)=

## Success

```json
{
  "ok": true,
  "schemaVersion": 1,
  "command": "methodology decisions",
  "data": {},
  "warnings": [],
  "meta": {}
}
```

| Field | Type | Meaning |
|---|---|---|
| `ok` | boolean | `true` for a success envelope, `false` for a failure envelope |
| `schemaVersion` | integer | envelope format version; currently `1` |
| `command` | string | the command as invoked, including the group name (`methodology …` or `discuss …`) |
| `data` | object | the command's payload |
| `warnings` | array | non-fatal notices; a warning never changes the exit code |
| `meta` | object | pagination (`nextCursor`), project, export directory and similar context |

A warning is an object with at least `code` and `message`; an entry may add
context (`where`, `size`, `limit`, `ok`).

```json
{
  "ok": true,
  "schemaVersion": 1,
  "command": "methodology source refresh",
  "data": {"applied": true, "refreshed": []},
  "warnings": [{"code": "SOURCE.CHANGED", "message": "the target changed since it was cited"}],
  "meta": {"project": "<project>"}
}
```

(en-cli-envelope-failure)=

## Failure

```json
{
  "ok": false,
  "schemaVersion": 1,
  "command": "methodology decision answer",
  "error": {
    "code": "USER_WORDS_REQUIRED",
    "message": "only the user answers a Decision; relay the user's words",
    "remediation": "pass --quote \"<the user's words>\" or --choice \"<dialog JSON>\"",
    "retryable": false,
    "details": {}
  },
  "warnings": []
}
```

A failure envelope has `error` instead of `data` and `meta`. `retryable` is only
`true` for a transient condition such as `ENV_WRITE_LOCKED` or `SQLITE_BUSY`;
`details` carries machine-readable context (for `RETIRED_COMMAND` it is
`{retired, useInstead}`).

The process exit code follows `error`; see
{doc}`Errors and exit codes <errors-and-exit-codes>`.

(en-dry-run-contract)=

(en-cli-envelope-dry-run)=

## The dry-run contract

Every mutating research command is a dry run unless `--apply` is given.

| `--apply` | `data.applied` | exit code | what happened |
|---|---|---|---|
| absent | `false` | `4` | the action ran on an in-memory copy of the store; nothing was written |
| present | `true` | `0` | the change committed, and one audit line was appended |

Exit `4` means *the change is valid and pending*, not that something went wrong.
Not every dry run exits `4`: a command whose preview finds nothing to do — for
example `doc write-revisions` when every text is already stored — exits `0` with
`applied: false`. So a script tests `ok` and `data.applied` rather than the exit
code alone.

A dry run may still carry warnings from the preview (`discuss` dry runs keep them
in `warnings`, never inside `data`).

(en-cli-respond-yaml)=

## `respond` YAML

`expnote methodology respond FILE --apply --agent <model>` applies one YAML file.
The top-level keys are exactly:

`brief`, `round`, `replies`, `questions`, `relayed`, `rulings`, `decisions`,
`settle`, `ack`, `cursor`, `map`, `roadmap`, `glossary`, `records`, `links`,
`answers`, `deliver`.

Anything else is `USAGE_BAD_OPTION` naming the unknown key.

### Records (the agent's acts)

`records` is a list; each item names exactly one kind, plus an optional `key`
(a name of letters, digits, `_` and `-`) that a later item can refer to as
`@<name>`.

| Kind | Fields |
|---|---|
| `decision` | `title`, `question`, `options: [{label, text, description?}]`; optional `recommend`, `depends_on`, `raised_in`, `supersedes`, `allow_single` |
| `question` | `text`; optional `raised_in` |
| `finding` | `statement`, `grade`, `sources: [{kind, target, …}]`; optional `supports`, `contradicts`, `raised_in` |
| `source` | `rec`, `kind`, `target`; optional `planPart`, `version`, `anchor`, `title`, `citation`, `library`, `vaultRoot`, `note` |
| `no_consequence` | `id`, `reason` |
| `risk` | `statement`, `fallback`; optional `depends_on` |
| `ruling` | one of `propose {set, title, text, reason?, supersedes?}`, `amend {id, text, reason}`, `retire {id, reason}` |
| `flag` | `id`, `reason`; optional `source` |
| `default` | `id`, `option`, `method_ref`, `reasons` |

A field of the wrong type is `USAGE_BAD_OPTION` naming the field.

### Links

`links` is a list of either `[SRC, REL, DST]` or `{src, rel, dst, note?}`.
`rel` is one of `supports`, `contradicts`, `tests`, `produced`, `supersedes`,
`depends-on`, `raised-in`.

### Answers (the user's acts)

`answers` is a list; each entry names exactly one act, carries at least one of
`option`, `reasons`, `text_id`, `approve`/`reject`, `expected_text`,
`expected_version`, and exactly one of `quote` or `choice`.

| Act | Fields |
|---|---|
| `decision` | `decision`, `option`, optional `reasons` |
| `ruling` | `ruling`, `text_id`, and `approve: true` or `reject: true` |
| `agreement` | `agreement`, `approve: true`, `expected_text` |
| `glossary` | `glossary`, `agree: true`, `expected_version` |

### Deliveries

`deliver` is a list; each entry is one of:

```yaml
deliver:
  - {batch: BAT-0001, doc: DOC-0002, version: 3, note: "…"}
  - {batch: BAT-0001, records: [FND-0004], note: "…"}
  - {batch: BAT-0007, ack: true, note: "read both comments"}
```

`ack: true` acknowledges an instruction that asks for a reading (`read`, or a
publish request: any delivery kind closes a request, and `ack` is the one that
only says it was read); `note` is the one line that is required with it, and it
is refused with `records` or `doc`.

### Round and cursor

`round` takes `mode`, `note`, `close`, and `quote` or `choice`. `close: true`
without the user's words is `USER_WORDS_REQUIRED` (exit `7` after adoption, `5`
before). `cursor: N` goes with `ack: upto`.

### Retired keys

On an adopted project these keys are refused by their presence with
`USAGE_RETIRED_KEY` (exit `2`, `details {retired, useInstead}`) — `rulings: []`
and `rulings: null` count as the old surface too:

`rulings`, `decisions`, `relayed`, `settle`, `ack`, `map`, `roadmap`, `replies`,
`questions`, `round.basis`, `glossary.basis`.

(en-cli-choice-json)=

## `--choice` dialog JSON

`--choice` (and `--choice-file`) carries what a terminal dialog showed and what
the user picked.

```json
{
  "question": "Which warmup should the evidence compare against?",
  "description": "Two options were shown; the user picked the second.",
  "selected": [{"label": "Linear 5k steps"}],
  "shown": [
    {"label": "Constant 1k steps", "act": "constant"},
    {"label": "Linear 5k steps", "description": "five thousand steps", "act": "linear"}
  ],
  "said_at": "2026-01-01T09:00:00+00:00"
}
```

| Key | Required | Meaning |
|---|---|---|
| `question` | yes | the dialog's question, as shown |
| `selected` | yes | one option or a list: a label, or `{label, description?, act?}` |
| `description` | no | the dialog's own text beside the question |
| `shown` | advised | every option the dialog offered, each with the `act` it stands for |
| `said_at` | no | when the user spoke |

The store checks the selection against what was shown: an option the dialog did
not offer, or an `act` the command does not perform, is `CHOICE_MISMATCH` (exit
`7`); a `ruling approve` whose choice does not contain the pending text verbatim
is `CHOICE_TEXT_MISMATCH` (exit `7`). A page click is the same shape with
`selected` as button names and `shown` as the card's items.

(en-cli-source-json)=

## `--source` JSON

`methodology finding add --source` and the `source` record kind take an object
with `kind` and `target`, plus the keys that kind needs. `kind` is one of:

| `kind` | `target` | Extra keys |
|---|---|---|
| `plan-material` | a plan or note id; `<workspace>:<doc id>` for an analysis | `planPart` (`plan`, `evidence`, `result`, `analysis`) — required |
| `document` | a `DOC-` id | `version` — the version cited |
| `markdown` | an absolute `.md` path | `anchor` |
| `zotero` | an 8-character Zotero item key | `title`, `citation` (required), `library` (`""` or `group:<id>`) |
| `obsidian` | a vault-relative note path | `vaultRoot`, `anchor` |

Optional for every kind: `note`.

```yaml
source:
  - kind: plan-material
    target: PLAN-1
    planPart: result
    anchor: "§3"
  - kind: zotero
    target: ABCD1234
    title: "An item title"
    citation: "Author, Year"
    library: "group:12345"
```

expnote reads a non-Zotero target itself for its title and sha256, so `title` and
`citation` are refused for any other kind (`SOURCE_OWNER`,
`SOURCE_MISSING`, `SOURCE_UNREADABLE`). A `zotero` target is never read.
