(en-reference-errors)=

# Errors and exit codes

An error carries a stable `code`, a human `message`, a `remediation` and optional
`details`. In `--json` mode it arrives as the `error` object of the failure
envelope; on a terminal it prints as `CODE: message` plus a `try:` line.

## Exit codes

| Code | Name | Meaning |
|---|---|---|
| `0` | ok | the command succeeded; a dry run that would change nothing also exits `0` |
| `1` | findings | the command ran and reported problems: `check` found a `FAIL`, `plan advance` hit `GATE_FAILED`, a migration gate failed |
| `2` | usage | a malformed option, an unknown or retired key, a bad actor name, a target that is not a regular file, a value of the wrong type |
| `3` | not found | a record, address, project, plan or source target does not exist |
| `4` | dry run | the change is valid and pending; nothing was written (`data.applied` is `false`) |
| `5` | conflict | the store, the page or the user's words contradict the act; nothing was written |
| `6` | environment | a missing dependency, an unreadable vault, a busy store, a held write lock |
| `7` | user words | a user act without the user's words, or words that do not match what was shown |

Exit `4` is not a failure: it is the dry-run contract described in
{ref}`en-dry-run-contract`.

## HTTP status

A page act reuses the same codes. The status is chosen by code first, then by
exit code:

| Exit code | HTTP status |
|---|---|
| `2` | `422` |
| `3` | `404` |
| `5` | `409` |
| `6` | `503` |
| anything else | `400` |

Codes with their own status, regardless of exit code:

| Code | Status |
|---|---|
| `USER_ONLY` | `403` |
| `FORBIDDEN_ORIGIN`, `FORBIDDEN_TOKEN` | `403` |
| `IMAGE_TOO_LARGE` | `413` |
| `AVATAR_TOO_LARGE` | `413` |
| `AVATAR_BAD_TYPE` | `415` |
| `IMAGE_UNSUPPORTED_TYPE` | `415` |
| `ADDRESS_NOT_FOUND`, `GATE_FAILED` | `422` |
| `PAGE_STALE`, `BATCH_ACTIONS_CHANGED`, `MERGE_PENDING` | `409` |
| `AMBIGUOUS*` | `409` |
| `RETIRED_ENDPOINT`, `PAGE_SHOWN_REQUIRED`, `SOURCE_TOO_LARGE`, `USAGE_BAD_VALUE` | `422` |
| `TIMEOUT` | no status — the page gives up after 30 s and says the act may or may not have been recorded |

## User words and acts

| Code | When | Exit / HTTP |
|---|---|---|
| `USER_WORDS_REQUIRED` | a user act without `--quote`/`--choice`, including `adopt`, `plan request` and `round close` | `7` / `400` |
| `CHOICE_MISMATCH` | the selection is not an option the dialog showed, or names a different act than the command performs | `7` / `400` |
| `CHOICE_TEXT_MISMATCH` | `ruling approve --choice` lacks the pending text verbatim; a `plan request` or `load` choice names another plan id | `7` / `400` |
| `SUPERSEDE_NOT_SHOWN` | answering a Decision that supersedes a user-decided one, whose id the user's words do not name | `7` / `400` |
| `USAGE_BAD_ACTOR` | `--agent`/`EXPNOTE_ACTOR` malformed or reserved (`user`, `web`, `system`, look-alikes) | `2` / `422` |
| `USAGE_AGENT_ACT` | the user's words were given to an act only an agent performs | `2` / `422` |
| `USER_ONLY` | an act reserved to the user | `7` / `403` |

## Records, links and sources

| Code | When | Exit |
|---|---|---|
| `ADDRESS_NOT_FOUND` | no record with that id | `3` |
| `DECISION_OPTIONS` | fewer than two options and no `--allow-single` | `2` |
| `LINK_RULE_VIOLATED` | a self-link, or a relation not allowed between those kinds | `2` |
| `LINK_EXISTS` | the link is already live | `5` |
| `FINDING_RETRACTED` | a link to a retracted Finding | `5` |
| `NOT_A_PLAN_FINDING` | `no-consequence` on a Finding the plan did not produce | `5` |
| `CONSTRAINT_VIOLATED` | a store trigger refused the row | `5` |
| `MERGE_PENDING` | a Ruling's retire text belongs to a pending merge | `5` |
| `SOURCE_EXISTS` | the record already cites this source | `5` |
| `FINDING_NEEDS_SOURCE` | removing a Finding's last source | `2` |
| `QUESTION_NEEDS_FINDING` | answering a Question with no recorded Finding | `2` |
| `REVIEW_NEEDS_FINDING` | flagging a user-decided Decision with no recorded Finding | `2` |
| `SOURCE_OWNER` | a source on a kind that cites none | `2` |
| `SOURCE_MISSING` | the target does not exist | `3` / `404` |
| `SOURCE_UNREADABLE` | the target exists but cannot be read | `3` / `404` |
| `SOURCE_NOT_SERVED` | a page asked for a note that is not a registered markdown source | — / `404` |
| `SOURCE_TOO_LARGE` | the page viewer refuses a target over 2 MiB (`details {size, limit}`) | `2` / `422` |
| `SOURCE_NOT_A_FILE` | a symlink, FIFO or directory given as a source target | `2` |
| `USAGE_BAD_REF` | an address that is not a record reference | `2` |
| `USAGE_UNKNOWN_KEY` | an unknown key in a record body | `2` |
| `USAGE_BAD_TEXT` | an empty required text in `load` or `respond` | `2` |
| `USAGE_NOT_A_DIRECTORY` | a directory option points at a file | `2` |
| `ARCHIVED` | a write hit an archived row on an adopted project | `5` |

## Batches and the publish dialog

Exit `5` unless noted.

| Code | When |
|---|---|
| `BATCH_NOT_PUBLISHED` | the batch is still a draft |
| `BATCH_INSTRUCTED` | the batch already carries an instruction |
| `BATCH_HISTORICAL` | the batch was published before the dialog existed and asks for nothing |
| `BATCH_UNINSTRUCTED` | `batch deliver` before the user chose |
| `BATCH_CLOSED` | the batch is closed |
| `BATCH_DELIVERY_MISMATCH` | the delivery's kind or authorship does not fit the instruction |
| `BATCH_ACTION_IN_USE` | changing an option that instructed batches already used |
| `BATCH_ACTIONS_CHANGED` | the dialog's options changed since the page loaded (`409` on the page) |
| `BATCH_ACTION_UNKNOWN` | exit `2`: no such action key |
| `BATCH_ACTION_REQUIRED` | exit `2`: no action chosen |
| `BATCH_INSTRUCTION_REQUIRED` | exit `2`: the chosen action needs text |
| `BATCH_SHOWN_REQUIRED` | exit `2`: the POST carries no `shownActions` |
| `BATCH_DRAFTS_CHANGED` | publishing with counts that differ from the draft batch's (a draft was added, deleted or recategorised) |
| `BATCH_REQUEST_REQUIRED` | exit `2`: the publish's `request` is not an object of `{rewrite, research, note}` (no `request` at all publishes the older `action` way) |
| `USAGE_BAD_VALUE` | exit `2` / `422`: publishing with a `request` or `byCategory` carries no `counts` object (the page always sends one) |
| `USAGE_BAD_OPTION` | exit `2` / `422`: the request names a key beyond `rewrite`, `research` and `note`, gives a flag that is not a boolean, or asks (`rewrite`, `research` or a note) with no `send` annotation to act on |
| `NOTHING_TO_AMEND` | exit `2`: `expnote doc update --amend` of a Runs document that has no recorded version (no recorded version to amend); drop `--amend` |
| `VERSION_CHOICE_REQUIRED` | exit `2` / `422`: a change of a document that has a recorded version names neither `--amend` (fix the current version in place) nor `--new-version` (the Web UI: `mode`); the remediation names both commands |
| `ANNOTATION_CATEGORY_UNKNOWN` | exit `2`: a category that is not `read`, `dispatch`, `revise` or `note` |
| `SETTLE_NEEDS_USER_BASIS` | exit `2`: a reply settles an annotation an agent wrote (an agent settles on the user's own annotation) |
| `AGENT_THREAD_NO_OUTCOME` | exit `5`: a reply in a thread an agent opened names a delivery outcome (it is discussion) |

## Page acts

| Code | When | Exit / HTTP |
|---|---|---|
| `PAGE_SHOWN_REQUIRED` | the POST carries no `shown` or `shownActions` | `2` / `422` |
| `PAGE_STALE` | what the page showed differs from the store now, or the round number differs; nothing is written | `5` / `409` |
| `MERGE_PENDING` | the card belongs to a pending merge | `5` / `409` |
| `RETIRED_ENDPOINT` | the endpoint is retired on an adopted project (`details {retired, useInstead}`) | `2` / `422` |
| `USAGE_BAD_VALUE` | `aliasesText` is inconsistent with `aliases` | `2` / `422` |
| `FORBIDDEN_ORIGIN`, `FORBIDDEN_TOKEN` | the request comes from another origin, or without the page token | `7` / `403` |
| `ATTACHMENT_TOO_LARGE`, `ATTACHMENT_PAGE`, `ATTACHMENT_BYTES_MISSING` | `attach`: a file over 50 MB; a page that expnote does not store; the bytes are missing or damaged on this machine (`expnote attach verify` lists such files; restore them with `expnote backup pull`). As a warning of `backup push`: the snapshot lacks them | `2`, `2`, `5` |
| `IMAGE_TOO_LARGE`, `IMAGE_UNSUPPORTED_TYPE`, `IMAGE_NOT_FOUND` | image upload limits | `2` / `413`, `415`, `404` |
| `AVATAR_TOO_LARGE`, `AVATAR_BAD_TYPE` | an uploaded avatar over 512 KB, or not PNG/JPEG/WebP | `2` / `413`, `415` |
| `TIMEOUT` | the page's request helper gave up after 30 s | — |

## Adoption, loading and documents

Exit `5` unless noted.

| Code | When |
|---|---|
| `ALREADY_ADOPTED` | the project is already adopted; `details` gives the first run's counts |
| `NOT_ADOPTED` | `load` before `adopt` |
| `ADOPT_COUNT_CHANGED`, `ADOPT_ARCHIVE_MISMATCH`, `ADOPT_UNRESOLVED` | post-checks inside the adopt transaction; nothing was written |
| `DOC_TEXTS_MISSING` | a document version has no stored text; run `doc write-revisions --apply` |
| `LOAD_ALREADY_DONE` | a second `load` on a store that already holds one |
| `RECOVERY_UNPROVEN` | an interrupted two-store commit whose decision store cannot be read |
| `EXPORT_OTHER_DOCUMENT` | the target is another document's file (`--force` does not override it) |
| `RETIRED_COMMAND` | exit `2`: the old command after `adopt` (`details {retired, useInstead}`) |
| `USAGE_RETIRED_KEY` | exit `2`: an old `respond` key on an adopted project |
| `USAGE_PATH_PROTECTED` | exit `2`: an export target inside expnote's own data or config home |
| `USAGE_NOT_A_FILE` | exit `2`: a directory, FIFO or device given as a file |
| `USAGE_NOT_UTF8` | exit `2`: input text is not UTF-8 |
| `USAGE_DUPLICATE_KEY` | exit `2`: a YAML mapping repeats a key |
| `USAGE_BAD_VALUE` | exit `2`: `doc publish` on an Overview document (plan, exec-plan, evidence/appendix, result, analysis); the remediation points to `methodology doc edit` or `ev publish` / `res publish` |

## Bundle and restore

Exit `5` unless noted.

| Code | When |
|---|---|
| `BUNDLE_INVALID`, `RESTORE_INVALID`, `MANIFEST_INVALID` | the directory, or its `MANIFEST.json`, is not a bundle expnote can read |
| `RESTORE_NEEDS_BUNDLE` | `restore-store --replace` on a store that holds methodology records |
| `BUNDLE_INCOMPLETE`, `BUNDLE_UNREADABLE`, `BUNDLE_NOT_REGULAR`, `BUNDLE_UNSAFE_NAME` | a manifest entry is missing, unreadable, not a regular file, or escapes the bundle |
| `CHECKSUM_MISMATCH` | a file's sha256 differs from the manifest |
| `EXPORT_DIR_UNSET` | command form: no bundle directory is set |
| `STORE_NOT_EMPTY` | `restore-export` into a store that already holds rows |
| `STORE_BACKUP_UNVERIFIED` | exit `6`: a schema migration finds its `annotations.sqlite.v<N>.bak` already there but unreadable as that version; the file is left untouched and the store is not migrated |

Warnings in this area never undo a committed act:

| Warning | Meaning |
|---|---|
| `EXPORT_DIR_UNSET` | a round closed but no bundle directory is set |
| `EXPORT_FAILED` | a round closed but the bundle could not be written; the close stands |
| `STORE_MIGRATED` | one per automatic schema step, so a v12 store opened once prints two |
| `STORE_MIGRATION_INCOMPLETE` | some versions lack stored text |
| `STORE_RESTORE_PARTIAL` | `restore-store` carried the old tables only |
| `UNMARKED_CHANGES_IGNORED` | `doc import-comments` skipped text without a `by user:` marker |
| `REVISION_UNUSABLE` | an entry in `doc write-revisions` output |
| `DISCUSS_ROOT_UNSET` | documents belong to a discussions folder outside expnote that is not set on this machine: `expnote methodology root --project ID --set DIR --apply` |
| `BACKUP_PACK_LOST` | packs of figures and documents are gone from the backup remote; the push sends again what this machine has |
| `PRUNE_FAILED` | a backup push is complete, but the older snapshots could not be removed; the next push tries again |
| `DISCUSS_EXTERNAL_EDIT` | a document's file differs from what expnote last wrote |
| `ROUND_MODE_SWITCHED` | a `publish` switched an open terminal round to documents |
| `EMPTY_USER_COMMENT` | a `by user:` marker carried no text |

## Plan loop, methodology checks and documents

Exit `5` unless noted.

| Code | When |
|---|---|
| `LOOP.PLAN_UNLINKED` | approval or close of a non-exempt plan with no valid link; the remediation names `plan link` / `plan request` |
| `LOOP.PLAN_UNTESTED` | close of a methodology-origin plan with no live `tests` link |
| `LOOP.FINDING_UNRESOLVED` | close of a plan with an unresolved Finding it produced (`details.findings`); a plan without Findings closes |
| `FINDING_NEEDS_PLAN_SOURCE` | a Finding for a plan has no live result or analysis source |
| `PLAN_EXEMPT` | `plan link` / `plan request` on a plan exempt at the v14 migration |
| `PLAN_ALREADY_APPROVED` | `plan link` / `plan request` on an approved plan that already has a link |
| `LOOP.PLAN_STORE_UNREADABLE` | the store snapshot cannot be read |
| `LOOP.REVIEW_MARK_MISSING` | warning on `res review` and `load`; a `FAIL` in `check` |

`expnote check` reports levels `FAIL`, `WARN` and `INFO`, and exits `1` when a
`FAIL` is present:

| Code | Level | Meaning |
|---|---|---|
| `LOOP.PLAN_UNLINKED` | `WARN` in checks, `FAIL` at close | an approved, running, read-out or confirmed plan has no link |
| `LOOP.PLAN_UNTESTED` | `FAIL` | a methodology-origin plan has no live `tests` link |
| `LOOP.REVIEW_MARK_MISSING` | `FAIL` | a confirmed result lost its review marks |
| `LOOP.EXEMPTION_EMPTY` | `WARN`, once | the v14 migration found an empty exemption set |
| `LOOP.USER_PLAN_REMINDER` | `WARN` | a user-requested plan with no `tests` link closed with an unresolved Finding; reminder only |
| `LOOP.REVIEW_OPEN` | `WARN` | a Decision has been under review for more than 14 days |
| `METHOD.PLAN_DANGLING` | `FAIL` | a link points at a plan that is not in the research index |
| `METHOD.FINDING_NO_SOURCE` | `FAIL` | a Finding cites no source |
| `METHOD.DECISION_NO_FINDING` | `WARN` | a decided Decision has no Finding |
| `METHOD.QUESTION_STALE` | `WARN` | a Question is open for 30 days |
| `METHOD.RISK_NO_LINK` | `WARN` | a Risk hangs on nothing |
| `METHOD.ORPHAN` | `WARN` | a record is in no link |
| `METHOD.RULING_SOFT_LIMIT` | `WARN` | more than 15 Rulings in force in one set |
| `DOC.TEXT_MISSING` | `FAIL` | a document version has no stored text |
| `SOURCE.CHANGED` | `WARN` | the cited target changed since it was recorded |
| `SOURCE.MISSING` | `WARN` | the cited target is gone |
| `SOURCE.UNREADABLE` | `WARN` | the cited target cannot be read |
| `SOURCE.NEWER_VERSION` | `INFO` | a newer document version exists |

`methodology check` reports its results in `data.findings`, each an object
`{level, code, where, message}`, with totals in `data.counts`; it is read only
unless `--apply` is given, which records each source's state. `expnote check`
reports the methodology codes in a separate `data.newCodes` block, totalled in
`data.newCodesSummary`, and `--compat vault-py` suppresses that block.

## Demo commands

| Code | When | Exit |
|---|---|---|
| `DEMO_MARKER_INVALID` | the sample's `.expnote-demo.json` is not readable JSON | `2` |
| `DEMO_PATH_IN_VAULT` | the target lies inside an Obsidian or research vault | `2` |
| `DEMO_DIR_NOT_EMPTY` | the target holds files the sample does not own | `5` |
| `DEMO_NOT_FOUND` | `demo remove` with no sample at the target | `3` |
| `DEMO_MARKER_MISMATCH` | the marker names another sample, or the marker and the registry disagree | `5` |
| `PROJECT_ID_TAKEN` | the sample's project id is registered for a different folder | `5` |
| `USAGE_BAD_PATH` | `--dir` points at something that is not a directory; also a discussion topic folder or `discuss ... --write` path that leaves the topic folder or crosses a symbolic link | `2` |

## Backup and machine switch

| Code | When | Exit |
|---|---|---|
| `BACKUP_NOT_CONFIGURED` | no remote saved yet (`backup remote set`) | `6` |
| `BACKUP_CONFIG_INVALID` | a bad URL, credentials in the URL, plain `http://` without the opt-in | `2` |
| `CONFIG_INVALID` | `backup.toml` or `backup-state.json` is corrupt or holds a secret key (never rewritten) | `6` |
| `WEBDAV_AUTH_FAILED`, `WEBDAV_UNREACHABLE`, `WEBDAV_TLS_ERROR`, `WEBDAV_HTTP_ERROR`, `WEBDAV_NOT_FOUND` | the server refused, could not be reached, failed TLS verification or answered unexpectedly (passwords are redacted) | `6` |
| `WEBDAV_BUSY` | the server is busy or limits how often it may be called (HTTP 429 or 503, also after retries); wait and run the command again | `6` |
| `WEBDAV_REDIRECT_REFUSED`, `WEBDAV_XML_REFUSED`, `WEBDAV_XML_UNSAFE`, `WEBDAV_RESPONSE_TOO_LARGE` | a redirect (never followed), a response that is not valid XML, a DTD/entity/notation in a response (any encoding), an oversized response | `6` |
| `BACKUP_REMOTE_UNSUPPORTED` | the server returns no ETag (see `backup doctor`) | `6` |
| `SYNC_REMOTE_CHANGED` | another machine published since this one last synced, or a conditional write lost the race | `5` |
| `SYNC_LOCAL_DIRTY` | a pull would replace local changes never pushed (`--force` overrides) | `5` |
| `SYNC_SERVER_RUNNING` | a web server (detached, or any foreground `expnote web`) is running, a writer lock is held or a store is mid-transaction (`--force` does not override) | `5` |
| `USER_ONLY`, `BACKUP_NOT_CONFIRMED` | `--apply` outside an interactive terminal, or the typed word did not match | `5` |
| `BACKUP_CORRUPT`, `BACKUP_SCHEMA_TOO_NEW`, `BACKUP_SOURCE_CHANGED` | a bundle, figure or store failed verification; a store is newer than this expnote; a file changed while uploading | `5` |
| `SYNC_REMOTE_EMPTY`, `BACKUP_REV_NOT_FOUND` | the remote holds no backup / no such revision | `3` |
| `BACKUP_PATH_UNSAFE` | a restore or snapshot path is, or sits behind, a symbolic link or special file | `5` |
| `BACKUP_PULL_FAILED` | the swap failed and was rolled back | `6` |

## Environment

| Code | When | Exit |
|---|---|---|
| `ENV_MISSING_DEPENDENCY` | the research extra (PyYAML) or charting extra is not installed | `6` |
| `ENV_WRITE_LOCKED` | another expnote process holds the write lock | `6`, retryable |
| `VAULT_UNAVAILABLE` | the profile note or the vault cannot be read | `6` |
| `CONTENT_UNAVAILABLE` | the files of a detached project are missing from expnote's own storage (restore a backup) | `6` |
| `PROJECT_DETACHED`, `PROJECT_HAS_NO_VAULT`, `DETACH_UNSUPPORTED` | a move between vault and research storage, or a rebind, of a detached project; `project detach` of a standalone project; of one that still keeps pages as files | `2` |
| `DETACH_SERVER_RUNNING`, `DETACH_INTERRUPTED` | `project detach --apply` while a web server runs; an earlier `detach` or `--undo` was interrupted and must be finished first | `5` |
| `VERIFY_OTHER_FOLDER`, `VERIFY_NO_FILES` | `verify-vault`: not the project folder of the old vault (`--any-folder` allows it); a folder without files | `2`, `3` |
| `DETACH_BLOCKED`, `DETACH_COPY_FAILED`, `DETACH_VAULT_GONE`, `DETACH_NO_RECORD`, `PROJECT_NOT_DETACHED` | `project detach`: a blocker of the dry run; a file changed while it was copied; `--undo` without the old folder, or without its record; `verify-vault` before `detach` | `5` |
| `REGISTRY_INVALID` | `projects.toml` cannot be read or parsed | `6` |
| `CONFIG_INVALID` | `semantic.toml` or an `EXPNOTE_EMBEDDING_*` value is corrupt or unsafe, or the key file is group/other readable or not one line (never rewritten) | `6` |
| `ANN_BUILD_FAILED` | (warning) the optional ANN file of the semantic index could not be written; searches use the exact path | `0` |
| `SEMANTIC_UNAVAILABLE` | semantic search is disabled, not built, or its provider failed; `search --mode hybrid` and `auto` only warn | `6` |
| `SQLITE_BUSY`, `SQLITE_LOCKED`, `SQLITE_CANTOPEN`, `SQLITE_READONLY` | SQLite could not open or lock the store | `6` |
| `PROJECT_NOT_REGISTERED`, `PROJECT_NOT_FOUND` | no such project, or not registered | `3` |
| `RESULT_NOT_CONFIRMED` | `new analysis` selected a Result that is not `confirmed` | `5` |
