# Methodology Blueprint — Technical Design Specification

- **Status**: Approved Direction / Implementation Contract (`v1.0`)
- **Scope**: `expnote` Research Layer (`expnote/research/`)
- **Audience**: Implementing & reviewing agents working on `expnote`.

This page is the tracked architectural specification for the Methodology
Blueprint. It complements the local, gitignored `reference/methodology/spec.md`
as the checked-in record of the schema, computed semantics and contracts.

---

## 1. Purpose

A **Blueprint** is a project's ordered, user-approved pipeline of steps arranged
in a small grid of **phases** (columns) and **parts** (rows). Each step points
at the live Rulings, Decisions, Questions and Risks behind it, either as a
settler, a constraint, an open carrier or a linked risk.

Two invariants define the feature:

1. **Blueprint snapshots never mutate methodology records.** Approving or
   rejecting a version only records the Blueprint version; every Ruling,
   Decision, Question and Risk keeps its own state.
2. **Step states are never stored.** They are computed on every read from the
   linked records, the step's disagreement note, its document pin, its
   `not_needed_because` reason, or their absence. Editing an answer, reopening
   a Decision or approving a Ruling changes the Blueprint's computed display
   immediately.

## 2. Schema v21 (and v22)

Schema version 21 is **purely additive**: ten new tables, no rebuild of
`records` or `links`, no change to any existing constraint or row.

| Table | Purpose | Key |
| --- | --- | --- |
| `blueprint_versions` | one row per proposal / approved / rejected / replaced version | `version_id`, unique `seq`, unique nullable `approved_version` |
| `blueprint_phases` | ordered phase grid columns of one version | `(version_id, phase_key)`, unique `(version_id, position)` |
| `blueprint_parts` | ordered part grid rows of one version | `(version_id, part_key)`, unique `(version_id, position)` |
| `blueprint_steps` | ordered steps, text and pins | `(version_id, step_key)`, unique `(version_id, scope, phase_key, position)` |
| `blueprint_step_phases` | extra phases a step also applies to (`also_phases`) | `(version_id, step_key, phase_key)` |
| `blueprint_step_records` | roles linking a step to a record | `(version_id, step_key, rec_id)`, `role` in `settles`, `constrains`, `open`, `risk` |
| `blueprint_record_groups` | explicit `parked` / `principle` / `overtaken` placement | `(version_id, rec_id)` |
| `blueprint_record_titles` | optional short plain titles for step-linked records | `(version_id, rec_id)` |
| `blueprint_step_hints` | non-mutating "this new record backs step X" hints | `hint_id`, unique `(rec_id, step_key)` |
| `blueprint_comments` | immutable user comments on a step or record | `comment_id` |

`blueprint_versions` carries `seq` (monotonic across all proposals), nullable
`approved_version` (sequential `1, 2, 3...`, assigned only on approval),
`status` (`proposed`, `approved`, `rejected`, `replaced`), `based_on_version`,
`author`, `reason`, timestamps and `approved_words_id` / `rejected_words_id`
references into `user_words`. A partial unique index
`idx_blueprint_one_proposed` on `blueprint_versions(status) WHERE status='proposed'`
enforces at most one waiting proposal per project.

### 2.1 Immutability triggers

All triggers are `BEFORE UPDATE` / `BEFORE DELETE` only, so a restore that
`INSERT`s rows into an empty store succeeds.

- `blueprint_versions`: no `DELETE`; an `UPDATE` is allowed only while
  `OLD.status = 'proposed'` and only to `approved` / `rejected` / `replaced`,
  never changing `version_id`, `seq`, `based_on_version`, `author`, `reason` or
  `created_at`. A rejected or replaced proposal is history; every edit or new
  proposal creates a new `blueprint_versions` row and marks any prior proposal
  `replaced`.
- The seven snapshot child tables (`blueprint_phases`, `blueprint_parts`,
  `blueprint_steps`, `blueprint_step_phases`, `blueprint_step_records`,
  `blueprint_record_groups`, `blueprint_record_titles`): no `UPDATE` and no
  `DELETE`.
- `blueprint_comments`: no `UPDATE` and no `DELETE`.

### 2.2 Migration v20 -> v21

Fresh stores bootstrap directly at v21. Opening a v20 store copies it to
`annotations.sqlite.v20.bak` (the existing `<store>.v<version>.bak` convention)
before `_migrate_v20_to_v21` runs inside a transaction: it executes the additive
DDL, runs `PRAGMA foreign_key_check`, sets `meta.schema_version = 21` and emits
a `STORE_MIGRATED` event. `AnnotationStore.memory()` also runs the migration so
in-memory stores start at v21.

### 2.3 Migration v21 -> v22: step short label

Schema version 22 adds one column, `blueprint_steps.short_label TEXT NOT NULL
DEFAULT ''` (an optional one-line name of at most 40 characters). The
migration is a guarded `ALTER TABLE ... ADD COLUMN` (additive, idempotent), then
`PRAGMA foreign_key_check`, `meta.schema_version = 22` and a `STORE_MIGRATED`
event. Opening a v21 store first copies it to `annotations.sqlite.v21.bak`.
Existing versions (including a waiting proposal) keep working unchanged: their
steps have an empty label and the views fall back to the cut title. The
immutability triggers are `BEFORE UPDATE/DELETE` only, so the column add and a
restore are unaffected. The export bundle is generic over table columns, so
`short_label` travels in the `blueprint_steps` rows.

## 3. Computed step states

Every step computes `states` (all applicable states in priority order) and
`state = states[0]`. No state is persisted.

### 3.1 Eight states and attention-first precedence

**`postponed`** applies to every step with `scope: later`; its primary state is
`postponed`, and any applicable `settled`, `settled_unconfirmed`, `open`,
`under_review`, `in_conflict`, `only_in_document` or `missing` marks stay in
`states[1:]` for detail and secondary marks. `scope: later` steps are never
counted in the generated `Version to build first` line (which reports `now`
steps only: settled / total with counts).

For `scope: now`, precedence is attention first:

1. **`in_conflict`** — the step has a non-empty `disagreement` note; it
   overrides whatever the linked records say.
2. **`under_review`** — any linked Decision (`settles`, `constrains` or `open`)
   is in `review`.
3. **`open`** — any linked `open` / `settles` record is an open Decision, an
   open Question, or a proposed (not yet in-force) Ruling.
4. **`settled_unconfirmed`** — at least one `settles` or `open` Decision is `decided`
   with `decided_by = 'agent-default'`, or its chosen answer carries a migrated
   unconfirmed standing (`user_words.kind = 'migrated'`), with nothing higher.
5. **`settled`** — a record linked as `settles` or `open` is an in-force Ruling,
   a user-confirmed Decision or an answered, converted or dropped Question.
   A non-empty `not_needed_because` also settles the step.
6. **`only_in_document`** — no settling/open record and no
   `not_needed_because`, but the step pins a document (`document.doc_id`).
7. **`missing`** — none of the above.

**Risk marks are separate.** A linked `risk` record with status `open` or
`realized` is listed on the step as an open risk (`risks`, and `! RSK-…` in
text) and does not change the step's primary state.

### 3.2 Symbols

| State | Symbol | Word |
| --- | --- | --- |
| `settled` | `●` | settled |
| `settled_unconfirmed` | `◐` | not confirmed |
| `only_in_document` | `◇` | only in a document |
| `open` | `○` | open |
| `under_review` | `↻` | under review |
| `in_conflict` | `≠` | in conflict |
| `missing` | `✕` | missing |
| `postponed` | `◷` | postponed |

An empty grid cell is `–`; a step that also applies to another phase is `=` `same`.

## 4. Staleness, superseded records and hints

### 4.1 Staleness watermark

Each step–record pair uses the later of the step's last text confirmation
and the first approval linking that record to that step. Event sequence
numbers distinguish changes within the same second. Adding a new link
preserves earlier warnings from other records. The step is **stale**
(`stale: true`, `text may be out of date`) when any linked record has:

- a state- or content-changing `record_events` row with `at > watermark` whose
  action is one of `answer`, `keep`, `change`, `reopen`, `flag`, `withdraw`,
  `supersede`, `default`, `approve`, `amend`, `retire`, `convert`, `drop`; or
- (for a Ruling) an approved `ruling_texts` row with `decided_at > watermark`.

`staleReasons` carries `{recordId, change, at, summary}` sorted deterministically.
A *proposed* Ruling amendment does not mark text stale until approved. When a
new version is approved with changed step text or `text_still_right: true`, its
`approved_at` / `text_confirmed_at` advances the watermark and clears the mark.

### 4.2 Superseded detection

A linked record whose status is `superseded`, or which has a live `links` row
`src supersedes <rec_id>`, produces a `superseded: [{recordId, supersededBy}]`
entry on the step. The UI shows both the old id and the replacing id(s) and asks
the user/agent to update the link; a replacement is never swapped silently.

### 4.3 Pending hints

`blueprint_step_hints` rows for live records not yet linked on that `step_key`
in the shown version appear on the step as `newRecords: [{id, kind, title,
status}]`. The record remains in `allRecords.groups.not_placed` until a
subsequently approved Blueprint version places it on a step or in a record
group. `--step STEP_KEY` on `decision new`, `question new` and `risk add` adds
such a hint without touching any approved version.

### 4.4 Comments

Users can comment on a step or a record (`blueprint_comments`, with the user's
words in `user_words`). `methodology inbox --since <cursor>` returns them under
`blueprintComments` (not repeated in `answers`).

## 5. Record grouping invariant

Live records are Rulings (`proposed`, `in-force`), Decisions (`open`, `decided`,
`review`), Questions (`open`, `answered`) and Risks (`open`, `realized`).
Terminal records (retired/rejected rulings, superseded/withdrawn decisions,
converted/dropped questions, retired risks) go to the folded `closed` group.

Every live record appears **exactly once** across:

1. `now` — linked on at least one `scope: now` step (lists all its `stepKeys`);
2. `later` — not on any `now` step, linked on at least one `scope: later` step;
3. `parked` / `principle` / `overtaken` — explicit `blueprint_record_groups` row;
4. `not_placed` — any live record in none of the above.

Validation refuses a record that appears both in `blueprint_step_records` and
in `blueprint_record_groups` in the same version (`BLUEPRINT_RECORD_CONFLICT`).
UI/render order is `not_placed` first when non-empty, then `now`, `later`,
`parked`, `principle`, `overtaken`, then folded `closed`.

## 6. CLI contract

```sh
expnote methodology blueprint show [--version N] [--format markdown|json] [--json]
expnote methodology blueprint export-template [--proposal] [--out FILE] [--json]
expnote methodology blueprint propose FILE [--reason TEXT] --agent MODEL [--apply] [--json]
expnote methodology blueprint diff [--from V] [--to V] [--json]
expnote methodology blueprint approve --revision N --agent MODEL (--quote Q | --choice J | --choice-file F) [--apply] [--json]
expnote methodology blueprint reject --revision N --agent MODEL (--quote Q | --choice J | --choice-file F) [--apply] [--json]
```

- `show` returns the current approved version (or the waiting proposal when
  nothing is approved, or a historical approved `--version N` with the exact
  text it had then). Default text is compact Markdown; `--json` is the full
  deterministic payload. `--format json|markdown` selects the rendering.
- `export-template` emits valid YAML for the approved version, the waiting
  proposal with `--proposal`, or an empty starter template for a new project.
  An explicit `--proposal` requires a waiting proposal. Inactive references
  are omitted and listed in `omittedRecords`.
- `propose FILE` accepts YAML or JSON keyed as `reason`, `phases`, `parts`,
  `steps` (`short_label` one line of at most 40 characters, `scope: now|later`,
  `extends`, `also_phases`, `records` with roles,
  `document`, `disagreement`, `not_needed_because`, `text_still_right`),
  `record_groups` and `record_titles`. It validates unknown/terminal record ids,
  duplicate keys, `later` without a valid `now` `extends`, record-in-both-group-
  and-step, unknown `also_phases`, and missing document versions; rejects with
  `BLUEPRINT_INVALID` / `BLUEPRINT_UNKNOWN_RECORD` / `BLUEPRINT_DUPLICATE_RECORD`
  / `BLUEPRINT_DUPLICATE_STEP` / `BLUEPRINT_RECORD_CONFLICT` (exit 2). It
  computes a step-by-step semantic diff (`added`, `removed`, `moved`,
  `reworded` (a changed short label counts, but never marks the step text
  stale), `stateChanged`, `recordsChanged`, `unchangedCount`, `changes`).
  Without `--apply` it previews and exits 4; with `--apply` it creates the
  waiting proposal, marking any prior proposal `replaced`.
- `diff` defaults to previous approved -> current approved (or baseline ->
  proposal), and accepts approved version numbers, `current` or `proposal`.
- `approve` / `reject` carry the user's own words (`USER_WORDS_REQUIRED`, exit
  7 without one; choice acts are `approve_blueprint` / `reject_blueprint`).
  Use the proposal revision shown to the user. A replacement invalidates
  the previous revision. SQLite requires the corresponding user words for
  both approval and rejection. Approval assigns the next `approved_version`
  and sets `approved_at` and `approved_words_id`.
- `--step STEP_KEY` is optional on `decision new`, `question new` and `risk add`;
  it stores a `blueprint_step_hints` row and mutates no Blueprint version.
- `inbox` adds `blueprintComments`; `turn check` adds non-blocking
  `blueprintWarnings` (`BLUEPRINT_STEP_TEXT_STALE`, `BLUEPRINT_UNPLACED_RECORDS`,
  `BLUEPRINT_PROPOSAL_WAITING`), which never affect `clean` or the exit status
  and are empty when the project has no Blueprint.

## 7. Web API contract

Prefix: `/api/research/projects/{project_id}/methodology/blueprint`

| Method & path | Shape / behaviour |
| --- | --- |
| `GET /blueprint` | full payload: `exists`, `shown {currentVersion, proposalRevision}`, `current`, `proposal` (with its `diff`), `versions` (newest first), `defaultDiff` (previous -> current), `generatedLine`, `grid` (cells also list `carriedOver`), `flow`, `attention`, `steps` (each with `shortLabel`), `allRecords`, `phases`, `parts`, `emptyCommand` / `emptyHint` |
| `GET /blueprint/versions/{version}` | immutable historical approved version with the exact text it had then |
| `GET /blueprint/diff?from=A&to=B` | step-by-step diff between versions |
| `POST /blueprint/approve` | `{shown, words?, edits?, moves?, comments?}`; validates the preview, optionally creates an edited revision, then approves with the user's words and returns the refreshed payload; with no waiting proposal it is refused with `BLUEPRINT_NO_PROPOSAL` and writes nothing (a version waits as a proposal before it is approved) |
| `POST /blueprint/reject` | `{shown, words?}`; rejects the waiting proposal with the user's words |
| `POST /blueprint/proposal` | `{shown, edits?, moves?, words?}`; creates a new immutable proposal revision replacing the prior one in history; with no waiting proposal it starts one from the approved version. An edit may set `short_label` and `position` (1-based place within the step's phase and scope) |
| `POST /blueprint/steps/{step_key}/comments` | `{shown, body}`; records a comment + user words |
| `POST /blueprint/records/{record_id}/comments` | `{shown, body}`; same for an All Records row |

All writes validate the `shown` marker: a missing marker is
`PAGE_SHOWN_REQUIRED` (HTTP 422) and a version that moved meanwhile is
`PAGE_STALE` (HTTP 409). Step and record payloads include embedded Decision
cards for open/review Decisions so answering happens inline, stale reasons,
superseded ids, new-record hints and comments.

## 8. Export and restore byte-identity

All ten Blueprint tables travel in the methodology export bundle's
`records.jsonl` via `_record_tables()`, sorted deterministically by primary key.
`RESTORE_ORDER` places them after `records`, `user_words`, `doc_versions` and
`links`, in dependency order:

`blueprint_versions`, `blueprint_phases`, `blueprint_parts`,
`blueprint_steps`, `blueprint_step_phases`, `blueprint_step_records`,
`blueprint_record_groups`, `blueprint_record_titles`, `blueprint_step_hints`,
`blueprint_comments`.

Restore loads each snapshot as a proposal, inserts its children, then
restores its recorded status and user words in one transaction. Deferred
foreign keys allow references between versions. Exporting again produces
identical bytes, including rejected and replaced drafts, comments and hints.

When an approved Blueprint version exists, `METHODOLOGY.md` renders it as its
**first** section, before the Rulings: version summary, generated sentence,
grid, compact pipeline outline, needs-attention list and all records sorted.
When no version is approved the section is omitted cleanly.

## 9. Web UI

- `#/p/<project>/methodology/blueprint` is the primary whole-picture view and
  first link in the Methodology header, replacing the old Map slot.
- `#/p/<project>/methodology/map` remains the generated Link map, reached via a
  secondary **Link map** button on the Blueprint page, with a back link.
- **Where we are** has two views over one payload, a Flow (default) and a
  Table, chosen with a switch remembered in `localStorage`. The server computes
  `flow`: per phase `{phaseKey, title, total, settled, parts[{partKey, title,
  stepKeys}], carriedOver[{stepKey, partKey, fromPhase, state}]}`, plus `later`
  (the compact band) and `laterOnlyParts` (parts with no row in the table). A
  step with `also_phases` appears in each of those phases as carried over, with
  its computed state. A hover/focus card (tap on touch) shows full title,
  summary, states, records and other phases; a click opens that step in the
  pipeline. No layout is stored and no diagram library is used.
- Markdown (`show --format markdown`, `METHODOLOGY.md`) follows the flow: part
  titles in the grid, carried-over steps marked `→`, each part once per
  phase, a blank line before each part line.
- Four sections: **Where we are**, **The pipeline outline** (inline
  Decision answering, **Needs attention** at the top, a **Comment** pill per step
  row; the one **Hide later steps** switch sits in Where we are), **What
  changed** (waiting proposal review/approve/reject + immutable versions and
  diffs), and **All records sorted**.
- All UI chrome keys live under `meth.blueprint.*` in the three i18n catalogs.
