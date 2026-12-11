# Discussion workflow v3: roadmap, consensus record, decisions, rounds closed by the user

> Superseded in part by the methodology design: a document's text is kept in the discussion store (`doc_texts`), not in a file. Publishing writes no file. A document's file is written by `methodology doc export`, and a folder imported from elsewhere is copied into the topic folder by `discuss import`; `discuss export` writes the generated export files, and `promote` (the user, in a terminal) copies a closed round into the vault. A file changed on disk is read back only by `methodology doc import-comments` (`by user:` comments); see `docs/guides/discussion-agent-guide.md`.

- Model: Claude Opus sub-agent (`claude-opus-5-5`)
- Date: 2026-12-03
- Status: implemented in the working tree (uncommitted); not yet reviewed by the user
- Inputs: `discussion-workflow-v2.md` (the design in force), `discussion-workflow-v2-verification.md` (§4 defects), the user's stated way of working (relayed by the main session; paraphrased here).

## 1. What changes relative to v2

v2 stays the base: topics, rounds, `read`/`publish`/`respond`, relayed words, ingestion of direct edits, `find`, the main-line map. v3 adds four records the user asked for and fixes the verification defects.

1. **Roadmap** (B1), organised by subject and time: an ordered list of *subjects* (lanes); every step has a subject, a date, a status, supporting rulings/documents, an optional decision link and "needs next". A step is a subject-level decision, rejected route, established result or open question, never a round. Topic map nodes take a subject and date; coarse project steps (`R<n>`) stand for earlier topic folders. One project file `discuss/_expnote/ROADMAP.md`: mermaid with one subgraph per subject (time left to right, date in the label, status as class, cross-lane arrows only for recorded dependencies), then one table per subject sorted by date.
2. **Consensus record** (B2): every ruling carries a *category* (`constraint`, `definition`, `direction`, `rejected-route`, `process`) and a *level* (`topic` or `project`); `CONSENSUS.md` is regenerated after every write, rulings in force grouped by category, history (superseded / withdrawn) kept in its own section.
3. **Rounds closed by the user** (B3): the agent can close a round only with the user's words as basis (a relayed quote, marked unreviewed); the Web UI closes as the user. One summary per documents round; a revision of it is a new version of the same document. The summary follows a paper outline: Background, Goal, Materials (the round's reports, linked), Methodology, Results, Discussion, Conclusions, Open decisions; the list and its wording come from an editable template (the existing "Research template settings" project-reference mechanism), so Chinese headings need no code change. `summary check` and `publish` report missing, out-of-order and not-top-level sections.
4. **Decisions** (B4): first-class question objects (`DQ-nnnn`) with 2-4 options, an optional recommended option and a free-text answer, bound to the round in which they were raised, answerable in the Web UI or relayed from the terminal.
5. **Relayed words take effect at once and stay visibly relayed** (user decision 1; review by exception in §10): rulings, decision answers and round closes recorded from relayed words show `relayed` (or `relayed-unreviewed` when flagged for review) in CLI JSON, exports and the Web UI until the user confirms, corrects or rejects them. Confirming sets the decision-store row's `confirmed_by` to `user` (the quote stays in `authorization`). Rejecting withdraws the ruling (a user-confirmed withdrawal record supersedes it; history kept; map links fall back).
6. **Direct edits**: `by user:` / `by user：` annotations are parsed by one rule set (§4); each ingested hunk is `marked` (carried the marker) or `assumed` (unmarked external edit, attributed to the user because the tool does not use git).

## 2. Data model and migration (schema v4)

All changes live in `annotations.sqlite`; `decisions.sqlite` keeps its schema (only `confirmed_by` of a reviewed relayed ruling changes, through a new store method with an event).

| Change | Purpose |
|---|---|
| `discussion_docs.sub_seq INTEGER NOT NULL DEFAULT 0`; unique `(topic_id, seq, sub_seq)` | `17-1_x.md` is `(17, 1)`; label `17-1`; order 17 < 17-1 < 17-2 < 18 |
| `annotations.attribution` (`marked`/`assumed`/NULL) | direct-edit attribution |
| `discussion_rounds.open_note`, `closed_by` (`user`/`relayed`), `close_basis` | round notes; who closed and on what words |
| `map_nodes.subject_id`, `node_date`, `decision_ref`, `needs_next`, `links_json` | roadmap fields on detailed topic nodes |
| `roadmap_subjects(subject_id 'L<n>', ordinal, title, note)` | ordered subject lanes |
| `roadmap_nodes(node_id 'R<n>', subject_id, kind, statement, own_status open/in_progress/established, node_date, round_ref, folder, decision_ref, needs_next, links_json, deps_json)` | coarse project-level steps (e.g. earlier topic folders); `settled`/`rejected` only through a linked ruling |
| `ruling_meta(target 'decision:<scope>:<n>', topic_id, level, category, origin, basis_id, basis_quote, decision_ref, withdrawn_by, …)` | category, level, verbatim basis, review origin, link to a `DQ` |
| `user_decisions(id 'DQ-nnnn', topic_id NULL=project, round_no, question, options_json, link, status, answer_option, answer_text, answered_by, answer_basis, answer_quote, user_rev, ruling_target, …)` | B4 |
| `decision_cursors(reader_id, decision_id, acked_rev)` | `read` reports newly answered decisions once |

Migration `5 → 6` adds `annotations.user_attributed` (the user's "this edit is mine / not mine") and `ruling_meta.basis_source` (relayed, user-comment, user-ui).

Migration `4 → 5` adds `ruling_meta.relation` (withdrawal / correction / reinstatement) and `user_decisions.raised_topic` (the topic whose round a project-wide decision belongs to), additively.

Migration `3 → 4` is version-gated and idempotent (every `ADD COLUMN` / `CREATE TABLE` checks first). Before it runs, `AnnotationStore.open` copies the file with the SQLite backup API to `annotations.sqlite.v3.bak` and the command reports `STORE_MIGRATED` with the backup path in its warnings. The only rebuild is `discussion_docs` (to relax the `(topic_id, seq)` uniqueness), done with foreign keys off inside one transaction followed by `foreign_key_check`; no row or value is dropped. Fresh stores run the same path (v3 DDL, then the v4 step), so there is one schema definition. `restore-store` upgrades v1 and v3 JSONL through the same migrations. Existing external-edit items get `attribution` from their body (marker present → `marked`, else `assumed`); imported `by user:` items get `marked`.

## 3. Command surface (agent side)

| Command | Purpose |
|---|---|
| `discuss read --json` | pending items (now with exact stored source anchors and `attribution`), `answeredDecisions`, `openDecisions` count, unreviewed records, cursor |
| `discuss publish <paths…> [--from F \| --append F] --apply` | adopt or version documents; `NN_` and `NN-M_` names; `--append` adds a correction note as a new version; second summary in a round refused unless it is a new version of the first; `SUMMARY_SECTIONS_MISSING` warning |
| `discuss respond <file\|-> --apply` | one transaction: `replies` (`to` may be `relayed[i]` from the same file), `questions`, `relayed`, `rulings` (+`category`, `level`, `basis: ANN-…\|relayed[i]\|DQ-…`, or `decision: DQ-…`), `decisions` (register, or record a terminal-answered one with `answer.quote`), `settle`, `map` (+`subject`, `date`, `needs_next`, `links`, `decision`), `roadmap` (`subjects`, `nodes`), `round` (`close` needs `basis`), `ack`; dry run lists `written` |
| `discuss relay --quote Q` | relayed words (unchanged) |
| `discuss round list\|open [--note]\|close --quote Q` | rounds with mode, status, notes, who closed; agent close needs the user's words |
| `discuss topic new\|list\|show` | `show` lists rounds and open decisions |
| `discuss decision add F\|list\|answer\|withdraw\|rule` | B4; `list --project-wide` spans topics; `byRound` groups; `--format markdown` |
| `discuss ruling add --quote Q` / `discuss rulings [--project-wide] [--all]` | topic- or project-level rulings with category |
| `discuss consensus`, `discuss roadmap [apply F]`, `discuss decision list --format markdown` | the three exports, also written under `_expnote/` after every write |
| `discuss summary scaffold\|check\|template` | B3 scaffold (reports linked under Evidence), section check, writes the editable template |
| `discuss import`, `find`, `show`, `map`, `export`, `export-store`, `restore-store` | as v2, with the fixes below |
| `discuss brief --body-file F --model M`, `discuss turn check`, `discuss decision reopen DQ-n` | the end of a turn on the page (§11) |

Per-round agent cost stays at 3 commands for a documents round (`read`, `publish`, `respond`) and 2 for a terminal round (`read`, `respond`).

## 4. Inline `by user:` annotations (one parser, used by import and by ingestion)

The rule is stated for agents in the guide ("How `by user:` is read"); in short:
- Every line holding the marker (`by user:` / `by user：`, any case) outside fenced code yields exactly one `marked` item; an empty one keeps its marker line as body and the command warns `EMPTY_USER_COMMENT` (the body column cannot be empty).
- End-of-line marker: the rest of the line; a table row's closing `|` is dropped.
- Start-of-line marker, imported file: from the marker to the next heading, marker line, horizontal rule or agent-reply signature line (profile `discussions.agent_signatures`; default `by agent:`, `agent reply:`, `reply by agent:`), ending also with its blockquote.
- Disk edit: the same two rules applied to the text the user added in one changed region (regions separated only by blank lines count as one). Added text before the first marker, after a terminator, or before an end-of-line marker on an added line is a separate `assumed` insertion; a line rewritten together with a marker gives the comment and an `assumed` edit suggestion old → new text before the marker; base lines that only gained characters are paired with their edited line. Blank-line runs in bodies collapse to one.
- Signatures are compared after removing blockquote/list markers and spaces on both sides; they come from the store (`discuss signatures`), else the profile, else defaults. The import plan lists each comment's extent and what ended it, counts per signature, and warns `POSSIBLE_AGENT_REPLY` / `SIGNATURE_UNUSED`.
- Anchor: the marker line (edited version for disk edits); `anchor.about` is the block before it.

## 5. Web UI changes

Topic page, Overview tab: (1) **Undecided** panel first, mirroring the terminal question tool: every open decision of the topic and project-wide ones, grouped by round ("carried from round N" when that round is closed), each with its options as buttons (label, description, "(Recommended)" only when flagged) and a free-text field; answered ones below with who answered. (2) The confirm queue lists relayed items, relayed rulings, relayed decision answers and relayed round closes, each with confirm / correct / reject (reject withdraws a ruling or reopens a decision). Relayed words that a queued ruling rests on have no card of their own: the ruling's card shows them as its quote, and its review settles them too (confirm confirms them; reject rejects them, withdrawing every ruling on them; correct marks them corrected, the correction standing as the user's ruling). (3) Rulings show category, level and review state. Rounds tab: round notes, who closed, open decisions carried. Map tab: a roadmap panel with one lane per subject and the steps ordered by date (HTML lanes beside the existing SVG topic map; the SVG map itself is not regrouped). Document page: feedback cards show `marked`/`assumed` for direct edits; the previous-version banner count equals the number of carried items of this document. All new API routes are under `/api/research/projects/{p}/discussions/…` with the existing write token.

## 6. Resolution table

| Item | Resolution | Test |
|---|---|---|
| §4.1 `17-1_` names | `sub_seq`; import and publish accept `NN-M_slug.md` without a map; order (seq, sub_seq); refs `17-1 §2` | `test_discussion_v3.py::test_subsequence_import_publish_order` |
| §4.2 agent satisfies "user made it" | user decision 1: effective at once, `relayed-unreviewed` everywhere, Web UI confirm/correct/reject; confirm sets `confirmed_by=user` | `test_relayed_ruling_review_states`, `test_reject_withdraws_ruling` |
| §4.3 wrong anchor delivered | `read` returns the stored source location (`source`, or stored line range) | `test_read_delivers_stored_anchor` |
| §4.4 find misses titles / superseded | ruling title, decided, reason; superseded and withdrawn flagged; round notes; decisions | `test_find_rulings_rounds_decisions` |
| §4.5 inference with one topic | the only topic is chosen | `test_single_topic_inference_and_round_list` |
| §4.6 errors / dry-run | `remediation` on every discussion error raised by the new paths and the common ones; `FEEDBACK_UNREAD` names items; respond dry-run lists planned writes | `test_errors_name_items_and_remediation` |
| §4.7 rounds in CLI, `--note` | `round list`, `topic show` rounds, `round open --note` | `test_single_topic_inference_and_round_list` |
| §4.8 map readability, open-count | natural sort; `classDef` per status; rejected/superseded drawn dashed and listed; banner count = carried items of this document; `versionSeq` on carried items | `test_mainline_natural_sort_and_classes`, `test_banner_count_matches_carried` |
| §4.9 leading newline; export marker; `ack --upto` | body trimmed of blank edge lines; manifest moved to `<dest>/_expnote/export-manifest.json` (excluded like all `_expnote/`); ack semantics documented in the guide | `test_export_roundtrip_has_no_extra_files` |
| A(i) inline annotations | §4 parser | `test_inline_marks_table` (cases: full-width colon, end of line, list after, blockquote, prose without colon, fence, chained colon) |
| A(ii) marked / assumed | `attribution` column, `read`, `FEEDBACK.md`, UI chip | `test_ingest_marked_and_assumed` |
| A(iii) in-tool path for agent writes | `publish --from` (new version), `respond.replies`, `publish --append` (correction note) | `test_publish_append_correction_note` |
| B1 roadmap | subject lanes, dated steps, derived status (established vs settled), needs-next, decision links, unassigned lane, ROADMAP.md | `test_roadmap_export`, `test_unquoted_yaml_dates_in_roadmap` |
| B2 consensus | `ruling_meta`, `ruling add`, `rulings --project`, CONSENSUS.md | `test_consensus_record` |
| B3 rounds and summary | close needs user words; one summary; paper-outline scaffold; check (missing / order / level); template reference file | `test_round_close_requires_user_words`, `test_summary_scaffold_and_check`, `test_terminal_round_reply_to_relayed_and_bad_yaml` |
| B4 decisions | `DQ` objects, per round, carried on close, both channels (registered / terminal-answered) in one record, UI panel, exports, one-step ruling | `test_decisions_cli_flow`, `test_decision_web_answer`, `test_relayed_decision_answer_rejected_reopens` |
| B5 guide | `docs/guides/discussion-agent-guide.md` | read by hand; commands exercised in the acted-out run |
| C migration | v3 → v4 additive, backup and notice | `test_v2_store_fixture_migrates_to_v4` |

## 7. Second verification (`discussion-workflow-v3-verification.md`)

| Defect | Resolution | Test (`test_discussion_v3.py`) |
|---|---|---|
| D1 bare marker + paragraphs | structural extent on import, added-text extent on edit, one item per marker line, empty marker kept with warning | `test_bare_marker_comment_import_and_edit`, `test_inline_marks_table`, `test_every_marker_line_becomes_one_item`, `test_empty_marker_is_kept_with_a_warning` |
| D2 table-row marker | row `|` dropped; extended base lines paired | `test_table_row_marker_edit_has_no_spurious_edit` |
| D3a close basis | relayed / Web UI / marked only | `test_close_basis_must_be_user_authored` |
| D3b relayed over user-typed | flagged in queue and consensus; reject reinstates the user's ruling as a copy | `test_relayed_ruling_over_user_ruling_is_flagged_and_reject_restores` |
| D4 project-wide carried | `raised_topic` | `test_project_decision_is_carried_on_close` |
| D5 queue | `round-close` kind; `quote` on every item; Node contract test | `test_review_queue_contract_with_node` |
| D6 paths, `<model>` | relative document paths resolve against the topic folder; `--model/--dispatcher` required | `test_document_paths_are_relative_to_the_topic_folder` |
| D7 tracebacks | text output through the envelope renderer | `test_usage_errors_have_no_traceback` |
| D8 remediation | catalogue filled for every code raised (AST scan) | `test_every_error_code_has_a_remediation` |
| D9 correction records | title from the correction, quotes kept, history rows, decision unlinked | `test_correction_records`, `test_relayed_decision_answer_rejected_reopens` |
| D10 roadmap mermaid | `flowchart LR`, ordering links, decision in label, `$` as `#36;` | `test_roadmap_export` |
| D11 backup WAL, check exit | checkpoint + rollback-journal backup; `summary check` exits 1 | `test_v2_store_fixture_migrates_to_v4`, `test_summary_scaffold_and_check` |

### Re-verification fixes

| Item | Resolution | Test (`test_discussion_v3.py`) |
|---|---|---|
| 1 reinstated ruling and links | `ruling_meta.relation`/`withdraws` form a chain read both ways (`reinstates`, `reinstatedBy`, `resolvesTo`, `corrects`); roadmap links (ids or `#N`), map links and decision links follow reinstatements at read time; corrections are not followed (existing contract: a correction lifts the map effect) | `test_reinstated_ruling_is_followed_by_links` |
| 2 assumed edit as basis | rulings, settle, close need relayed / marked / Web UI / user-claimed words; Web UI "this edit is mine" (`user_attributed`, schema v6); `basis_source` on rulings; `comment-unreviewed` review state | `test_assumed_edit_is_no_basis_until_the_user_claims_it` |
| 3–5 disk-edit extent | rule above | `test_disk_edit_extent_rule` (6 cases) |
| 6 close source label | `closedBy` = `relayed`, `user-comment`, `user-ui` | `test_assumed_edit_is_no_basis_until_the_user_claims_it`, `test_round_close_requires_user_words` |
| 7 signatures | normalised matching, plan extents, warnings, `discuss signatures` | `test_signatures_setting_plan_and_warnings` |
| 8 `--append` on a summary | refused; `--allow-summary-append` named in the remediation | `test_append_refused_on_summary` |
| `decision add` format | accepts the `decisions:` key of `respond` | `test_decision_add_accepts_the_respond_format` |

## 8. Discussions root outside the vault

- Setting: `discussions_dir` in the project's registry entry (`projects.toml`), an absolute directory outside the vault, the project and expnote's config/data homes. Unset = `<material dir>/discussions`. CLI: `expnote discuss root [--set DIR | --clear] [--move] [--apply]` (dry run by default).
- Paths: `document_dir(..., "discuss")` returns the root; files under it are keyed `@discuss/<rel>` in the store and in audit records (`ResolvedProject.logical_path`/`physical_path`); `vault_rel` accepts the configured root and nothing else outside the vault.
- Import adopts a folder that is a direct child of the root in place (topic id = folder name; `inPlace: true` in the plan); nested folders or a different topic id are refused; folders elsewhere are copied as before.
- Switching the root with tracked documents requires `--move`: whole topic folders, the root's `_expnote/` and the store backup move; `file_key`s are rewritten in the same transaction; annotations, versions and replies stay attached (they key on document ids and content hashes). Without `--move` the switch is refused.
- Written into an external root: topic documents written by `publish`/`import` (copies, `--from`/`--append` versions, scaffolds), `_expnote/{ROADMAP,CONSENSUS,DECISIONS,FEEDBACK}.md` (§10: nothing generated inside a topic folder), `_expnote/annotations.jsonl`, `_expnote/rulings.jsonl`, `_expnote/main-decisions.jsonl`. Locks, journals, revisions, the SQLite stores, backups and two-store markers stay in the data dir. Writes are atomic through a hidden temp file in the same directory that is renamed away; only a crash mid-write can leave one.
- `check` (`DISCUSS_ORPHAN_FILE`) looks only inside tracked topic folders of an external root; `doctor` lists and (`--apply`) removes stale `.…expnote….tmp` files there as in the vault.
- Symlinked topic folders are refused by `import`. An unreadable file is a coded error (`FILE_UNREADABLE`, no traceback); ingestion skips it with a warning and `check` reports `DISCUSS_UNREADABLE`. `expnote check` does not apply decision-note checks (`DEC.SECTION_MISSING`, `DEC.NO_OPTIONS`, prose) to methodology rulings (§9). `_expnote/annotations.jsonl` is created only once a topic exists.

### Vault boundary and promotion

- Roles: the vault holds the user's thinking and finished material; the external root is the agents' workbench; expnote is the tool.
- With an external root no discuss command writes into the vault. Methodology rulings (decisions with `domain = methodology`, §9) are left out of `<project>/ops/decisions.jsonl` and backed up in `<root>/_expnote/rulings.jsonl`; all other decisions are exported as before. Restoring the store from the vault export alone does not bring those rulings back; `rulings.jsonl` holds them.
- With the default internal root nothing changes: rulings stay in `ops/decisions.jsonl`, because the discussion itself already lives in the vault.
- `discuss summary template --apply` still writes its template into the vault templates folder (explicit configuration).
- `discuss promote --round N [--topic T]`: dry run for everyone. It copies, for a closed round only, the round's summary (current version) to `<project>/discussions-settled/<topic>/<file>` and the generated `ROADMAP.md`, `CONSENSUS.md`, `DECISIONS.md` to `<project>/discussions-settled/`. Each copy starts with a header naming the root-relative source, version/date and that it is a copy; links whose targets are not web addresses become plain text references; no `@discuss/` keys or absolute paths remain. Nothing else is copied. A copy edited in the vault is never overwritten (`EXPORT_DIVERGED`).
- Applying it: the Web UI action "Promote to vault" on a closed round (user-ui, needs the page's write token), or `--apply` in an interactive terminal (stdin is a TTY) after typing the topic id; otherwise `PROMOTE_USER_ONLY`. No flag or environment variable bypasses this. The agent guide forbids agents to promote.

| Item | Test (`test_discussion_root.py`) |
|---|---|
| unset root = default | `test_unset_root_is_the_default_under_the_project` |
| setting validation and storage | `test_setting_validates_and_is_stored` |
| in-place adoption, generated files, no transient files, vault untouched | `test_in_place_adoption_and_generated_files` |
| copy from elsewhere; nested / renamed refused | `test_import_from_elsewhere_copies_and_nested_folders_are_refused` |
| guard | `test_guard_allows_the_root_and_nothing_else_outside` |
| internal → external → internal | `test_moving_an_internal_project_to_an_external_root_and_back` |
| Web UI | `test_web_ui_serves_external_documents` |
| every command | `test_every_discussion_command_runs_with_an_external_root` |
| vault byte-identical after a full round | `test_in_place_adoption_and_generated_files` |
| rulings out of the vault, other decisions kept | `test_external_root_keeps_discussion_rulings_out_of_the_vault` |
| internal root unchanged | `test_internal_root_keeps_exporting_rulings_to_the_vault` |
| nothing written before a topic exists | `test_root_setting_writes_nothing_until_a_topic_exists` |
| promotion: user only, closed round, vault-safe copies | `test_promote_is_user_only_and_copies_vault_safe_files`, `test_web_ui_promotes_a_closed_round_only` |
| doctor stale temps in the root | `test_doctor_finds_and_removes_stale_temps_in_the_external_root` |
| symlinked topic folder | `test_symlinked_topic_folder_is_refused` |
| unreadable file | `test_unreadable_file_is_a_coded_error` |
| check with rulings | `test_check_passes_with_discussion_rulings` |

## 9. Domains, main decisions and the home section

### Execution and methodology

- Every decision in `decisions.sqlite` has a stored `domain`: `methodology` for rulings recorded through discuss commands (`ruling add`, `respond.rulings`, `decision rule`, `discuss decide`, the Web UI's decide and map-rule, and the withdrawal, correction and reinstatement copies, which inherit it), `execution` for everything else (`decision new`, plan and result decisions, engineering decisions). Nothing else sets it; there is no command to change it. Numbers stay one shared sequence.
- The project side shows execution only: the home counts and lists ("Decisions", "Latest decisions", "Decisions by plan", "Decisions to approve"), the decisions list page and its peek/detail navigation, `decision list`, plan rows' decision counts and bundles, derived TODOs, and the decision-note checks. A methodology ruling's own page (`#/p/<project>/decision/<n>`) still opens, labelled "Methodology ruling" with a link back to its topic (`methodology: {topic, level}` in the detail payload). Search still finds every decision.
- The discussion side shows methodology only: `ruling_rows` (every rulings list, the topic page, `CONSENSUS.md`, `rulings.jsonl`, the roadmap) and the topic's linked decisions. `expnote next` lists a proposed methodology ruling as `discussion-ruling-proposed` (approve it on its page), not as an execution decision to approve.
- With an external root the vault export leaves out `domain = methodology` rows. An export line carries `domain` only for a methodology ruling or for a decision whose targets look like a ruling's (`topic:`, `round:`, `project`); every other line is byte-identical to before, so the migration leaves the vault's `ops/decisions.jsonl` as it was. Reading a line without `domain` derives it from the targets.

Migration (decision store; additive, idempotent):

- Trigger: the first `expnote discuss ...` command for the project (any subcommand, read or write, dry run included: they all start by ingesting drift), any command that opens the decision store for writing, or, in a Web UI server running this version, opening a discussion document or any write. Reads elsewhere (`read_store`: lists, pages) derive the same domains in memory and write nothing; an older server never migrates.
- Backup: `decisions.sqlite.v<meta schema>.bak` beside the store in the data dir (`.v2.bak` for a scoped store), written before the change; a later free name (`.bak.1`, ...) if one exists. Its path is also in the store's `meta.domain_backup` and in the command's `STORE_MIGRATED` warning.
- Rule, for each row in order: methodology if the discussion store's `ruling_meta` records it as a ruling (`decision_scope`, `decision_number`); else, for the research table only, methodology if a target is `topic:…`, `round:…` or `project` (the rule used before); else execution. Engineering rows are execution unless `ruling_meta` names them.
- Restoring an export written before the change derives `domain` from the targets (the earlier rule; the discussion store is not consulted).
- Rollback: stop expnote processes for the project, copy the `.bak` over `decisions.sqlite` (and remove `decisions.sqlite-wal`/`-shm` if present). An older expnote reads a migrated store unchanged (the extra column is ignored); while it writes, new rows get `execution`.

### Main decisions

- Table `main_decisions` (discussion store schema v7, additive; backup `annotations.sqlite.v6.bak`): `id` (`MD-nnnn`), `statement`, `statement_by` (`agent` | `user`), `subject_id` (a roadmap lane), `settled_on` (the date the matter was settled, given at creation), `author`, `version`. `main_decision_members(target PRIMARY KEY, main_id, ordinal)`: a ruling belongs to at most one main decision; membership changes nothing in the ruling.
- The statement is an agent's summary: labelled "agent summary" everywhere, never queued for confirmation, never a basis. Editing it in the Web UI (`POST …/discussions/main-decisions/{id}/statement` with `expectedVersion`) makes it "your words". The CLI then refuses a different statement for it (`main edit`, `main apply`, dry run included; `MAIN_STATEMENT_USER_WORDS`, the batch writes nothing); repeating it unchanged is accepted, and date, subject and members stay editable. A CLI edit of an agent summary keeps it an agent summary.
- A main decision is not in force when every member visible to the page is superseded, rejected or withdrawn.
- CLI (dry run by default, `--apply`, JSON envelope): `discuss main create --subject L2 --date YYYY-MM-DD --statement … -m <ruling> … [--author <label>]`, `main edit <id> [--statement] [--date] [--subject]`, `main assign <id> <rulings…>`, `main unassign <rulings…>`, `main reorder <id> <all rulings in order>`, `main list [--topic]`, `main show <id>`, `main apply <file>` (batch: `main_decisions: [{id?, subject, date, statement, members}]`, `unassign: [...]`; an entry without `id` is created; `members` replaces the list in that order; a ruling an entry lists leaves its current main decision first, reported as `moved`). Codes: `MAIN_SUBJECT_UNKNOWN`, `MAIN_NOT_METHODOLOGY`, `MAIN_MEMBER_TAKEN`.
- Topic page, "Methodology Decisions" (and "Current Rulings" on the overview): main decisions by subject in lane order, newest first within a subject; each row (folded) shows date, statement, its label, members awaiting review ("n to review"), "not in force" and "Confirm this group (n)" (on the row; posts `confirm-all` with `group` and the exact `expectedTargets`; the server confirms the group's members still in the queue through the confirmations path, merged relayed words included). Expanded: the member ruling cards folded under "your words behind this (n)" (ended members under "history"), and the statement editor. The panel count is `counts.label` ("n decisions · m ungrouped"). Rulings in no main decision (in force or proposed) are listed under "Ungrouped". An older server sends no `main_decisions`; the page then lists linked rulings as before.
- `CONSENSUS.md` (root and topic): "Main decisions" by subject, each followed by its member rulings (`#####` entries), then "Ungrouped rulings" by category, then proposed and history as before. `ROADMAP.md` lists each lane's main decisions by id. With an external root, `<root>/_expnote/main-decisions.jsonl` holds the grouping; both tables are also in `annotations.jsonl`.

### Methodology section on the project home

- Below Plans; one entry per topic, newest activity first. From `GET …/home` (`methodology: {count, topics: [{id, title, openRound, undecided, toConfirm, mainDecisions, ungrouped, countLabel, latest, updated}]}`), built in the same request. `mainDecisions` counts main decisions in force, `ungrouped` the ungrouped rulings in force; `countLabel` is the headline ("14 decisions · 3 ungrouped").
- `openRound`: the open round's number, or none. `undecided`: the topic's open questions for the user (the Undecided panel's count, project-wide ones included). `toConfirm`: the cards in the topic's "Confirm what was recorded as your words" panel, i.e. the flagged items (§10; a ruling card standing for relayed words or a relayed answer counts once). `latest`: the three main decisions in force with the newest dates (date, statement); without any, the three newest rulings in force (date, title). `updated`: the latest timestamp among the topic, its rulings, feedback, rounds, document versions and main decisions.
- A server without this field leaves the section out; an unreadable discussion store gives an empty section and a `METHODOLOGY_UNAVAILABLE` warning.

### Queue merge

- A ruling made from a relayed decision answer (`decision rule`, `respond.rulings[].decision`) and that answer were two cards with the same quote. The ruling's card now stands for both (`mergedAnswer: "dq:<id>"`); confirming, correcting or rejecting it applies the same review to the answer.
- `discuss export --dest` inside the vault is refused (`USAGE_PATH_INSIDE_VAULT`) for a project with an external root.

| Item | Test (`test_methodology_split.py`) |
|---|---|
| backfill on the real store's shape, idempotent, backup, rollback, read before migration | `test_backfill_on_the_real_store_shape` |
| referenced ruling vs. target rule; engineering stays execution | `test_backfill_referenced_wins_over_targets` |
| restore of an old export | `test_restore_of_an_export_without_domain_derives_it` |
| new rulings methodology; `project`-targeted decision execution; lists, home, detail label, checks | `test_new_rulings_are_methodology_and_stay_off_the_project_side` |
| main decision CLI, batch, consensus, roadmap | `test_main_decision_cli_and_batch` |
| Web UI groups, group confirm, statement edit, not in force | `test_main_decisions_in_the_web_ui` |
| home section | `test_home_methodology_section`, `test_home_methodology_without_discussions` |
| merged answer card | `test_relayed_answer_and_its_ruling_share_one_card` |
| export into the vault refused | `test_export_into_the_vault_is_refused_with_an_external_root` |
| grouping backup in the root | `test_grouping_backup_in_the_external_root` |
| pages with new and old payloads (Node) | `test_pages_render_new_and_old_payloads` |

## 10. Review by exception, agent confirmation, reword, one set of generated files

**Flag.** Discussion store schema v8 (backup `annotations.sqlite.v7.bak`, additive): table `review_flags(target PRIMARY KEY, needs_review 0|1, adds, flagged_at, flagged_by, cleared_at)` keyed like the queue (`decision:<scope>:<n>`, `dq:DQ-n`, `ANN-n`), and `user_confirmations.confirmed_by` (`user` | `agent-for-user`, default `user`) and `.authorization`. Migration: every item in the queue before v8 (agent-worded rulings not reviewed, from `ruling_meta` and from the decision store beside it when readable; relayed words not confirmed; relayed answers not reviewed) gets `needs_review=1`, `flagged_by='migration'`; nothing changes for old data until it is confirmed or flagged. New items are flagged only with `adds` (`ruling add|decision rule|decision answer|relay --adds`, `adds:` in `respond`), or when a relayed ruling supersedes one the user typed.

**States.** Unflagged agent-worded items: `relayed` / `comment` (in force, shown with a quiet "relayed by an agent" mark, not counted). Flagged: `relayed-unreviewed` / `comment-unreviewed`. The queue, "Confirm all", each group's "Confirm this group (n)" and `awaitingTargets`, and the home `toConfirm` are one set: flagged, in force, not settled. Confirming, correcting or rejecting clears the flag (`needs_review=0`, the note kept). Every ruling card (topic page, side peek, the ruling's own page) offers Confirm / Correct / Reject when flagged and a folded Correct / Reject when relayed and unflagged; these post to `…/confirmations`, which accepts any reviewable ruling. `rulings`, `CONSENSUS.md` and `rulings.jsonl` (`reviewState`, `needsReview`, `adds`; its `review` key is the decision store's own column) show state, flag and note.

**CLI.** `discuss review list|confirm|flag`: `confirm` calls the Web UI's review path (`discuss_web.apply_review`) with actor `agent-for-user` and the user's words (`--authorized-by`, required: `USER_ONLY`); refused targets: `REVIEW_NOT_PENDING`. `ruling reword` changes title/decided/reason in place for an unreviewed agent-worded ruling (`RULING_NOT_REWORDABLE` otherwise); the decision store's text trigger allows exactly this update (methodology, confirmed, `confirmed_by='agent-for-user'` before and after, version + 1, every other immutable column unchanged) and is replaced on open of an older store (schema only, no backup); the event `reword` keeps the previous wording. `ruling supersede OLD --by NEW --authorized-by` uses the decision store's `confirmed → superseded` transition with `superseded_by=NEW`; NEW lists OLD under `restatedFrom` (one basis per ruling); codes `RULING_NOT_IN_FORCE`, `RULING_SUPERSEDE_SELF`, `RULING_DOMAIN_MISMATCH`.

**Counting.** The main decision is the unit: `main_decisions.counts` = main decisions in force and ungrouped rulings in force; the topic panels, the home section and `CONSENSUS.md` ("In force: …") use it.

**Generated files.** One set per project in `<root>/_expnote/`: `ROADMAP.md` (lanes, then "Topic maps" per topic: nodes, edges, mermaid), `CONSENSUS.md`, `DECISIONS.md`, `FEEDBACK.md` (a section per topic), and with an external root the `.jsonl` backups. No `MAINLINE.md`; nothing in topic folders. The next export removes `<topic>/_expnote/{FEEDBACK,MAINLINE,CONSENSUS,DECISIONS}.md` when the file starts with the title expnote wrote for that topic or matches the digest it recorded, then the emptied `<topic>/_expnote/`; anything else stays. `doctor` reports leftovers as `DISCUSS_TOPIC_EXPORT_LEFTOVER`. The same applies with the default in-vault root; `promote` builds its copies from the same generators.

| Item | Test |
|---|---|
| unflagged in force, flagged queued with note, every recording path | `test_a_restating_ruling_is_in_force_without_review`, `test_a_ruling_with_adds_is_queued_with_its_note`, `test_adds_on_every_recording_path` |
| agent confirmation, event actor, refusals; flag | `test_review_confirm_on_the_users_instruction`, `test_review_flag_puts_an_item_in_the_queue` |
| correct an unflagged ruling where shown | `test_unflagged_ruling_can_be_corrected_where_it_is_shown` |
| v7 → v8 migration keeps the old queue | `test_migration_keeps_the_old_queue` |
| reword allowed, refused, batch | `test_reword_an_unreviewed_ruling_in_place`, `test_reword_is_refused_on_the_users_words_and_reviewed_rulings`, `test_reword_batch_file_is_all_or_nothing` |
| counts; supersede | `test_headline_counts_are_main_decisions`, `test_supersede_retires_a_restated_ruling` (`test_methodology_split.py`) |
| pages (Node) | `test_pages_render_new_and_old_payloads` |
| one set of generated files, clean-up | `test_mainline_natural_sort_and_classes`, `test_consensus_record`, `test_map_rounds_export_and_health` (`test_discuss_map.py`) |

## 11. The end of an agent turn on the page

The user works in the Web UI, hands the turn to the agent in the terminal and comes back to the page. The page then shows what the agent found in that turn and what the user has to do. Four records and one check serve this.

**Decision threads.** An open decision (`DQ-n`) carries a thread. "Ask back" on a decision card (`POST …/topics/{t}/decisions/{dq}/ask-back {text}`) stores the user's text as an ordinary feedback item whose target is `dq:DQ-n` (origin `ui`); the decision stays open and `read` delivers the item like any user item, with `decision: {id, question, status}`. `respond.replies[].to` accepts `DQ-n` (and the ask-back's `ANN-n`): the reply answers each ask-back of the decision that waits for the agent (one reply record each; shown once), or, when none waits, is stored under the decision in `decision_thread`. `discuss decision reopen DQ-n --reason R [--reply T] --apply` reopens an answered decision whose answer was a question: the answer is kept in the thread as the user's words (`previous-answer`, the full answer in `answer_json`), the status returns to open, the reply is posted under it; the event log records actor `agent` with the reason. It is refused with `DECISION_RULED` while a ruling in force was made from the answer (`ruling_target`, or a ruling whose basis or decision reference is the decision). An open decision whose last thread entry is the agent's (or that has none) is `needs-you`; one whose last entry is the user's (an ask-back not marked handled, or a kept answer) is `waiting-for-agent` (`turn` in every decision view). The thread is shown under the card in the open and the answered lists and in `DECISIONS.md`.

**Briefs.** `respond` key `brief: {model, body}` and `discuss brief --body-file F --model M --apply` store a brief `BR-n` with the topic's current round: markdown of at most 2000 characters (`BRIEF_TOO_LONG`), author model required, never edited (an update trigger refuses it). On writing it records the documents published in the topic since the previous brief (from the store's `version` events with source `publish`), the decisions open at that moment with their turn, and the review queue's targets, plus `event_seq`, the store's event counter at that moment. The topic page shows the latest as its first panel, above the tabs: "Latest from the agent (date) · the brief (rendered like agent documents, math included) · New documents · Needs you", the decisions waiting for the agent and the feedback items waiting for it on a separate muted line, older briefs of the topic folded. The project home's Methodology section shows one line per topic: "latest from the agent <date> · n need(s) you" (`latestBrief`, `needsYou`). `FEEDBACK.md` lists the briefs, latest first, under the topic's section. The set of generated files is unchanged.

**Many items at once; items marked as handled.** `replies[].to` takes a list of values and the selectors `round:N` / `round:N-M`: every user item of those rounds (comments and edit suggestions the user wrote; relayed words excluded) that waits for the agent and has no agent reply. One body and `refs`; each item gets its reply record; the whole file is applied or nothing; `written.replies` lists each item with `via`. In the Web UI the user marks one of their own items as handled (`POST …/annotations/{id}/handled {handled}`), or a round's items that wait for the agent (`POST …/topics/{t}/handled {round, handled, expectedIds}`); `annotations.handled_at` / `handled_by` record it, `annotation_awaiting` returns nobody for such an item, and "Reopen" clears it (the item's user revision rises, so `read` delivers it again). Events `handle` / `unhandle`, actor `gui`.

**Counts.** "Needs you" (`needs_you` in the topic payload, `needsYou` on the home) = open decisions whose turn is `needs-you` + the review queue + open agent questions to the user. `undecided` (home) and the Undecided panel count only `needs-you` decisions. The overview tab counts `needs_you.count`, the feedback tab the items that wait for the user. Decisions and items that wait for the agent are listed as the agent's (`waiting_for_agent`, `waitingForAgent`), never counted as the user's work. `expnote next --owner user` leaves out an open decision that waits for the agent (its ask-back is the agent's step, "reply to discussion feedback"); items marked handled are nobody's step.

**Turn check.** `discuss turn check [--topic] [--json]` (read-only; exit 0 clean, 1 with findings); `read` adds the same findings to its warnings and `respond` to its result. Each finding has `code`, `message`, `items` and `remediation`.

| Code | Rule |
|---|---|
| `UNPUBLISHED_DOCUMENTS` | Markdown files directly in the topic folder or in `reports/` whose name matches the document rule (`NN_slug.md`, `NN-M_slug.md`) and that are not tracked |
| `ANSWER_NEEDS_FOLLOW_UP` | decisions answered by the user (Web UI) after the last `respond` (an event `topic respond` recorded by every respond), with no ruling made from the answer and no agent thread entry after the answer |
| `USER_ITEMS_UNREPLIED` | user items of the open round that wait for the agent and have no agent reply |
| `NO_BRIEF_SINCE_USER_ACTIVITY` | events after the latest brief's `event_seq`: Web UI actions (actor `gui`) in the topic, ingested direct edits, published document versions |

**`read` and the review queue.** `read` reports `unconfirmed` as the items of `review list` for the topic (the same set as the Web UI's confirm panel: flagged, in force, not yet reviewed), each `{target, id, kind, topic, statement, quote, adds, mergedRelay, mergedAnswer}`. Relayed words that a queued ruling stands for appear as that ruling's `mergedRelay`, not as an item of their own.

**Store (schema v9).** Migration `8 → 9` is additive and idempotent: tables `decision_thread(number, decision_id, topic_id, entry_kind reply|previous-answer, author_type, body, refs_json, answer_json, reason, author_model, author_reader, round_no, event_seq, created_at)` and `discussion_briefs(number, id 'BR-n', topic_id, round_no, body, author_model, author_reader, documents_json, open_decisions_json, to_confirm_json, event_seq, created_at)`, each with an update-refusing trigger, and columns `annotations.handled_at`, `annotations.handled_by`. Before it runs, `AnnotationStore.open` writes `annotations.sqlite.v8.bak` and reports `STORE_MIGRATED`, as the earlier steps do; no row is rewritten or renumbered. Both tables are part of the store backup (`annotations.jsonl`), so `export-store` / `restore-store` round-trip them; a backup written before v9 restores with empty tables.

| Item | Test (`test_discussion_turn.py`) |
|---|---|
| ask-back, waiting for the agent, reply under the decision, refusal on an answered one | `test_ask_back_keeps_the_decision_open_and_waiting_for_the_agent` |
| reply to an ask-back id; thread under an answered decision; thread immutable | `test_reply_to_an_ask_back_id_and_under_an_answered_decision` |
| reopen: kept answer, reply, event, refusals | `test_reopen_a_decision_answered_with_a_question` |
| briefs: documents, open decisions, math, latest, limits, FEEDBACK.md, file set | `test_briefs_record_documents_and_open_decisions` |
| backup round trip | `test_backup_round_trips_briefs_threads_and_handled_items` |
| lists and round selectors, dry run, all or nothing | `test_reply_to_a_list_and_to_round_selectors` |
| mark as handled, round group, reopen, user items only | `test_mark_as_handled_takes_items_out_of_every_count` |
| counts | `test_counts_never_show_the_agents_work_as_the_users` |
| turn check, read and respond warnings, exit codes | `test_turn_check_findings_and_exit_codes` |
| `read` queue = `review list` | `test_read_reports_the_review_queue_as_review_list` |
| v8 → v9 migration | `test_a_v8_store_migrates_to_v9_in_place` |
| pages (Node) | `test_pages_show_the_turn` (`js/turn_pages.mjs`) |

## 12. Limits

- Attribution stays heuristic for unmarked edits: an agent that edits a tracked file by hand is recorded as `assumed` user feedback. The guide forbids it and gives the in-tool path for every agent write.
- Mermaid output is checked by a line-grammar test, not rendered.
- The Web UI is checked through its JSON API and the Node DOM smoke tests, not in a browser.
- `NO_BRIEF_SINCE_USER_ACTIVITY` counts Web UI actions by the actor recorded on the event (`gui`); a Web UI action on a main decision's statement has no topic and is not counted.
- A reply to `DQ-n` that answers several waiting ask-backs is stored once per ask-back and shown once in the thread (consecutive equal agent replies are merged for display).
- Withdrawing a ruling does not reopen feedback items that were settled with it as reason; they keep their own history.

## 13. Schema v15: doc-scoped annotations and Overview documents (appended)

Appended after the fact; the sections above are unchanged. Schema v15 (Track T1) adds per-scope annotation identity and Overview document registration to `annotations.sqlite`:

- **Internal id unchanged.** `annotations.number`/`id` (`ANN-0171`) remains the only persisted key; no history is rewritten. Each annotation gains `scope_kind` (`doc`|`topic`), `scope_id` and a per-scope `local_no` from forward-only `counters` (`ann:doc:<DOC>`, `ann:topic:<topic_id>`, `doc` — one DOC- namespace, allocated by `allocate_doc_id()`). Annotations with no document are topic-scoped; `topic_id` is NULL only for Overview-doc annotations.
- **Address grammar** lives only in `annotation_address.py`: canonical `DOC-0042/ANN-1` or `topic:<topic_id>/ANN-3`; a bare legacy `ANN-0171` resolves exactly; a short `ANN-1` resolves only in a context scope (else `ADDRESS_NEEDS_SCOPE`, exit 3, `details.candidates`). `<note_uid>/ANN-n` is an alias when the note_uid names exactly one registered doc. Every entry point (CLI argument, respond YAML, review target, HTTP body) resolves once to the internal id.
- **Overview documents** (plan, evidence, result, analysis) register in `discussion_docs` (`doc_kind` widened, `note_uid` a non-unique lookup hint) via `ensure_doc`, and record numbered versions via `ensure_version` — only on write: an annotation created on the current body records it if needed (publish-on-save; no drafts, no batches, no agent delivery), plus the explicit record action. Reads never write. `decide` is refused for Overview annotations.
- **CLI surface (Track T4).** Every ANN argument (`status`, `reply`, `link-decision`, `decide`, `ack`, `review confirm|flag`, `methodology show`) accepts an address, with an optional `--doc DOC-…` context for a short `ANN-1`; `--json` annotation objects append `address`, `label`, `scope`, `localNo`, `legacyId` in that fixed order. `methodology doc show|versions|diff` accept a DOC id, note_uid or path. New: `methodology doc record <ref> [--apply]` (register + record current body version; dry-run exit 4, idempotent) and `methodology doc annotate <ref> --body-file F --anchor-json J --expected-sha S [--kind comment|agent_question] [--as user|agent --model M] [--apply]`; `methodology doc show <ref> --annotations` is the agent read path. Both writes are refused on adopted projects like the other retired writes, and audit through the usual `events.jsonl` line. `promote --apply` remains the user's act.
