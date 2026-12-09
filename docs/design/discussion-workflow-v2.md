# Discussion workflow v2: topics, rounds, lossless feedback and a main-line map

> Superseded in part by the methodology design: a document's text is kept in the discussion store (`doc_texts`), not in a file. Publishing writes no file. A document's file is written by `methodology doc export`, and a folder imported from elsewhere is copied into the topic folder by `discuss import`; `discuss export` writes the generated export files, and `promote` (the user, in a terminal) copies a closed round into the vault. A file changed on disk is read back only by `methodology doc import-comments` (`by user:` comments); see `docs/guides/discussion-agent-guide.md`.

- Model: Claude Opus sub-agent (`claude-opus-5-5`)
- Dispatcher: Claude Fable 5.2 main session of a research discussion, at the user's request
- Date: 2026-12-02
- Status: design proposal for the expnote owner agent; not yet reviewed by the user
- Inputs: `annotation-feedback.md` (requirements), `methodology-discussions.md` (v1 design), `annotation-feedback-review.md` (review; its findings are the problem list), the uncommitted working tree.
- Marks: `file:line` = read by me in the working tree on 2026-12-02. "per review" = taken from the review without re-checking. I did not run the CLI or the Web UI.

## 1. Purpose and scope

1. Make every piece of user input (UI draft, direct file edit, words said in the terminal) either reach the agent's next read or block the agent's write (P1).
2. Cut an ordinary agent round from about 14 commands and 60 flags (per review §4) to 2-4 commands, taking metadata from the author block (P2).
3. Model the real practice: a *topic* folder holding a numbered chain of summaries and reports, one *round* per feedback cycle; a round may produce no document at all (P4).
4. Give the agent source-locatable anchors (path, version, lines, excerpt) and give both sides one search over a topic.
5. Keep one main-line map per topic plus the currently valid rulings, readable without the tool (P5).

Kept from `methodology-discussions.md`: `annotations.sqlite` as truth with `ops/annotations.jsonl` export; content-addressed `revisions/`; immutable published text and replies; draft-then-publish in the UI; read-only inbox plus explicit ack; Decision reuse; `--apply` dry-run convention; no re-anchoring onto rewritten text; no build step.

Changed:
- the v1 "round" becomes the *topic*; a new *round* (cycle) entity is added; at most one summary per round, none required;
- external edits become user feedback items instead of anonymous `system` versions;
- `publish-report`, `publish-summary`, `reply`, `ask`, `status`, `approve`, `decide`, `link-decision` collapse into `publish` (metadata from the author block) and `respond` (one file per round);
- approvals become topic- or round-level feedback of kind `approval`;
- agents cannot settle or dismiss without a user-origin item; the UI shows author type, not a free-text id;
- new: terminal feedback (`relay`), `find`, current `rulings`, and the per-topic map.

## 2. The model

### 2.1 Entities

| Entity | Table (after migration) | Key | Holds |
|---|---|---|---|
| Topic | `discussion_topics` (renamed from `discussion_rounds`, `annotation_store.py:27-36`) | `topic_id` = folder slug, e.g. `20261201_topic-I` | title, folder, status `open/settled/archived`, `owner_reader` (default `main`) |
| Round | `discussion_rounds` (new) | `(topic_id, round_no)` | `mode` `terminal/documents`, `status` `open/closed`, `opened_by`, `close_note`, times |
| Document | `discussion_docs` | `doc_id` | `seq` (the `NN` of `NN_slug.md`, unique per topic; replaces `report_seq`), `round_no`, kind `summary/report/note`, `file_key` (kept as imported), `current_sha256` (canonical), `disk_sha256` (last observed disk bytes) |
| Version | `doc_versions` | `(doc_id, version_seq)` | sha, `canonical` 0/1, source `publish/import/external_edit/external_snapshot(legacy)/initial`, author block fields incl. `author_status`, `round_no` |
| Feedback item | `annotations` (ids stay `ANN-nnnn`) | `id` | `topic_id`, nullable `doc_id`/`version_seq`, `target` (`doc`, `round:4`, `topic`, `map:N7`), kind `comment/edit_suggestion/agent_question/approval`, `origin` `ui/external_edit/relayed/import/agent`, `confirmation`, body verbatim, `edit_json`, `anchor_json` incl. `source`, `status`, `status_by`, `status_basis`, `user_rev`, `round_no` received in |
| Reply | `annotation_replies` | `reply_id` | body, author type/model, `author_reader`, `refs_json` (e.g. `["08 §5.4","D-014","N7"]`), `round_no` |
| Reader cursor | `reader_cursors` | `(reader_id, annotation_id)` | `acked_user_rev` (replaces `acked_version`, `acked_reply_id`) |
| User confirmation | `user_confirmations` (new) | `target` (`ANN-0042` or `decision:research:14`) | `state` `confirmed/corrected`, `replacement`, time |
| Ruling | existing `decisions.sqlite`, layer `methodology`, `targets` include `topic:<id>` and `round:<id>#<n>` | decision number | unchanged schema |
| Map node / edge / change / ruling link | `map_nodes`, `map_edges`, `map_changes`, `map_rulings` (phase 3) | `(topic_id, node_id)` | §2.9 |

`review_batches` stays as is. `round_approvals` is migrated into `annotations` (kind `approval`) and dropped.

### 2.2 States and who may move them

| Object | Transition | User (UI) | Agent (CLI) | Derived / system |
|---|---|---|---|---|
| Round | (none) → open | – | `round open`, or implicitly by the first `publish`/`respond`/`relay` when the topic has no open round | – |
| Round | mode terminal → documents | – | `round open --mode`, or automatically by the first `publish` into the round (warning `ROUND_MODE_SWITCHED`) | – |
| Round | mode documents → terminal | – | only while the round has no document | – |
| Round | open → closed | yes | `round close` or `respond` with `round.close: true`; legal with zero documents | – |
| Item | draft → open | publish click | – | – |
| Item | (new) open, origin `external_edit` | by editing the file | – | ingestion (§2.5) |
| Item | (new) open, origin `relayed`, `confirmation=unconfirmed` | – | `relay` / `respond.relayed` (verbatim quote required) | – |
| Item | unconfirmed → confirmed / corrected | one click / edit | never | – |
| Item | open ↔ needs_research ↔ answered | yes | yes | user reply on `answered` → `open` and `user_rev+1` |
| Item | → settled / dismissed | yes | only with `status_basis` = a user-origin item (ui, external_edit, relayed, import); DB trigger refuses `status_by='agent'` with null basis | – |
| Item | settled/dismissed → open | yes | no | – |
| Item | origin external_edit → dismissed ("not mine") | yes | no | – |
| Ruling | → proposed | yes | `respond.rulings` without `basis` | – |
| Ruling | → confirmed | yes (`confirmed_by=user`) | with `basis` (user-origin item); stored `agent-for-user`, authorization = `ANN-id: <verbatim>`; listed in the confirm queue | – |
| Ruling | confirmed → superseded | yes | as part of a new ruling with `supersedes` (both rows in one decision-store transaction) | – |
| Map node | open / unconfirmed / supported | yes | yes | – |
| Map node | ruled / rejected / parked | – | never directly | from a confirmed, non-superseded ruling linked in `map_rulings` |
| Map node | superseded | – | – | incoming `supersedes` edge from a node that is not rejected |

### 2.3 Schema changes

Schema v2 (phase 1; one migration covers phases 1 and 2, so immutable tables are rebuilt once):
- Rename `discussion_rounds` → `discussion_topics`, column `round_id` → `topic_id` everywhere; add `owner_reader TEXT NOT NULL DEFAULT 'main'`.
- New `discussion_rounds(topic_id, round_no, mode CHECK IN ('terminal','documents'), status CHECK IN ('open','closed'), opened_by, close_note, opened_at, closed_at, version, PRIMARY KEY(topic_id, round_no))`, `CREATE UNIQUE INDEX one_open_round ON discussion_rounds(topic_id) WHERE status='open'`.
- `discussion_docs`: `report_seq` → `seq NOT NULL`; add `round_no`, `disk_sha256`; replace `idx_one_summary_per_round` (`annotation_store.py:54-56`) by a unique index on `(topic_id, round_no) WHERE doc_kind='summary'`; unique `(topic_id, seq)`.
- `doc_versions` (rebuild; the CHECK at `annotation_store.py:71-74` cannot be altered): add `external_edit` to `source`, `canonical INTEGER NOT NULL DEFAULT 1`, `author_status TEXT`, `round_no INTEGER`.
- `annotations` (rebuild): add `topic_id NOT NULL`, `target TEXT NOT NULL DEFAULT 'doc'`, `origin`, `confirmation CHECK IN ('n/a','unconfirmed','confirmed','corrected')`, `recorded_by`, `corrects`, `edit_json`, `ingest_key TEXT UNIQUE` (`doc_id:base_sha:edited_sha:hunk_no`), `user_rev INTEGER NOT NULL DEFAULT 1`, `status_by CHECK IN ('user','agent')`, `status_basis`, `round_no`; make `doc_id`, `version_seq`, `version_sha256` nullable (CHECK: all null iff `target` not `doc`); extend kind CHECK. Keep the immutability triggers (`annotation_store.py:173-204`) and add `body`-not-empty CHECK and the settle trigger of §2.2.
- `annotation_replies`: add `author_reader`, `refs_json NOT NULL DEFAULT '[]'`, `round_no`, `doc_current_version_seq`; CHECK `length(trim(body))>0`.
- `reader_cursors`: `acked_user_rev` replaces `acked_version` + `acked_reply_id`.
- New `user_confirmations`. Drop `round_approvals` after migrating it.
Schema v3 (phase 3): the map tables of §2.9.

### 2.4 Migration of existing stores

`AnnotationStore.open` (`annotation_store.py:294-308`) creates the schema only when `meta` is missing; there is no upgrade path. Add `MIGRATIONS = {1: to_v2, 2: to_v3}` run in `open()` when `schema_version` is lower:
1. Copy the file with the SQLite backup API to `annotations.sqlite.v<N>.bak` beside it; refuse to continue if the copy fails.
2. In one `BEGIN IMMEDIATE` transaction: create the new tables, copy rows, drop old, rename. For each v1 round: one topic, one round `round_no=1` (status `open`; mode `documents` if it has documents, else `terminal`); docs get `seq` from a `NN_` file-name prefix, else the next free number (files are not renamed); annotations get `origin='ui'` for `author_type='user'`, `'agent'` for `agent_question`, `user_rev = version`; cursors get `acked_user_rev = acked_version` (may re-deliver once, never misses); `round_approvals` rows become `approval` items (`origin='ui'` for `user`, else `relayed` with `authorization` as quote, `confirmation='unconfirmed'`); `external_snapshot` versions stay as they are, labelled legacy.
3. Set `schema_version`, write event `migrate`, re-export `ops/annotations.jsonl`.
`restore-store` accepts a v1 JSONL (detected by `recordType: discussion_rounds` rows carrying `folder_rel`): load into an in-memory v1 store, run the same migration, then restore.
`doctor` reports `DISCUSS_MIGRATION_PENDING` for a store that is opened read-only and not yet migrated.

### 2.5 Ingestion of direct file edits

Run at the start of every `discuss` command (read-only ones included) and of the document GET in the Web UI, for each tracked document of the topics the command touches:
1. Read disk bytes `D`. If `sha(D) == disk_sha256`, stop. Else `B` = bytes of `disk_sha256` (normally the canonical version).
2. Persist `D` as a version with `source='external_edit'`, `canonical=0`, `author_type='user'`; set `disk_sha256 = sha(D)`. The canonical version and the file on disk are left unchanged (user decision 1, §8). `publish` sets `disk_sha256` to the bytes it writes, so the agent's own writes through expnote are never ingested.
3. Diff `B` → `D` by lines with `difflib.SequenceMatcher(autojunk=False)`. Each non-equal opcode is one hunk and one item:
   - `insert` → `comment`, anchored to the source block that ends at the line before the insertion; body = inserted lines verbatim.
   - `replace` where every paired line only gains characters (char-level opcodes are all `insert`, e.g. text appended to a bullet or typed inside a table cell) → `comment`, anchored to that line, `anchor.insertAt = {line, column}`, body = the inserted characters verbatim (several spans joined by `\n`).
   - any other `replace` or `delete` → `edit_suggestion`, `edit_json = {before, after, oldLines:[a,b], newLines:[c,d]}`, body = `after` (empty for a deletion).
4. Items get `origin='external_edit'`, `author_type='user'`, `status='open'`, `ingest_key` for idempotency (a concurrent second ingestion of the same `D` inserts nothing).
`check` and `doctor` do not ingest; they report `DISCUSS_EXTERNAL_EDIT` for a document whose disk differs from `disk_sha256`. Today drift is captured only by `publish` (`discussions.py:155-162`) and the Web UI GET (`discuss_web.py:19-37`), as an anonymous `system` version that is then overwritten (per review 1.2).

### 2.6 Import of an existing folder

1. Plan first, in memory: list `*.md` except `_expnote/`; parse `NN_` prefixes (a file without one is refused unless `--map` names it); detect duplicates; parse author blocks; find `by user:` passages. The dry-run prints the whole plan (rounds, kinds, seq, round of each report and the rule used, passage count). `--apply` writes everything in one store transaction under the vault lock; on any error nothing is written (files are copied only after the plan validates, and removed again if the commit fails).
2. Rounds: each top-level numbered file, in number order, opens one closed round of mode `documents` and is its summary (`--map` may make one a `note` of the previous round). A report joins the round of the first top-level file that cites it (`reports/NN_…` or `NN §`), else the nearest following top-level file, else the last round.
3. Names: `file_key` keeps the relative path; `seq` = the prefix. New documents get `max(seq)+1`.
4. `by user:` passages: a line starting with the marker opens a passage that runs to the next blank line (this covers a marker line followed by a list); a marker after other text on a line is a passage from the marker to the end of that line, with `insertAt`. Each becomes a `comment`, `origin='import'`, `author_type='user'`, anchored like an ingested insertion; the text stays in the file. User text without the marker cannot be told apart from agent text without the history and is not detected.
5. Export writes each document at its `file_key` relative to the topic folder (today the summary is renamed `summary.md`, `discussions.py:337-345`), so import followed by export reproduces the folder.

### 2.7 Source anchors

Today the anchor is built from the rendered DOM (`annotator.js:3-14`, `56-65`) and `AnnotateMetadata` (`render.py:597-630`) emits no source positions; per review 1.7 about half of the long rendered blocks of a real summary are not literal substrings of the source. Add `discussions.source_locate(text, anchor) -> {path, versionSeq, sha256, lineStart, lineEnd, excerpt, match}` run server-side when a batch is published, when an item is ingested and when an agent question is created:
1. Restrict to the lines under `anchor.sectionPath` (heading text compared after stripping inline markup).
2. Normalise both sides (drop `**`, `__`, `*`, `_` emphasis, backticks, `[t](u)` → `t`, `$` delimiters, leading `>`, list markers, table pipes → tab; NFC; collapse whitespace) and search `anchor.exact` in the concatenated normalised lines, mapping back to source lines. Hit → `match='exact'` or `'normalized'`.
3. Else the source block with the same ordinal as `blockIndex` under a scanner that mirrors `AnnotateMetadata` (`match='block'`). Else the heading line (`match='section'`).
`excerpt` = source lines `lineStart..lineEnd`, capped at 800 characters. The agent always receives the `match` level. `discuss show <doc> [--version N] [--lines a:b]` prints a version's text with line numbers and its `file_key`.

### 2.8 Readers

A reader id names a *role*, not a session: resolved from `--reader`, else `EXPNOTE_READER`, else the topic's `owner_reader` (`main`). A new main session after context loss uses the same id and sees exactly the unacknowledged items. An item is pending for reader R when it is published, `awaiting = agent` (no reply yet, or the newest thread entry is user-origin) and `user_rev > acked_user_rev`. `user_rev` increments only on user-origin events (user reply, user status change, correction; a plain confirmation of a relayed record does not), so an agent's own replies, questions and status changes never return to it (fixes per review 1.8). `respond` acks the items it replies to in the same transaction; `relay` and `respond.relayed` ack the new item for the recording reader. Sub-agents run `read` (read-only) and never `ack`; the guide says so. `read --all` and `--since-round N` re-read history.

### 2.9 The main-line map (phase 3)

`map_nodes(topic_id, node_id 'N<k>', kind CHECK IN ('claim','question','ruling','route','risk','definition'), statement, own_status CHECK IN ('open','unconfirmed','supported'), main_line 0/1, parent_node, evidence_json [{seq, section}], decision_ref, created_round, updated_round, version)`; `map_edges(topic_id, src, rel CHECK IN ('supports','depends-on','contradicts','supersedes','answers','raises'), dst, created_round, removed_round)`; `map_rulings(topic_id, node_id, decision_scope, decision_number, effect CHECK IN ('ruled','rejected','parked'))`; `map_changes(seq, topic_id, round_no, actor_type, actor, op, target, before_json, after_json, at)`. Displayed status = effect of the newest confirmed, non-superseded linked ruling, else `superseded` if derived (§2.2), else `own_status`. A `ruling` node's status follows its `decision_ref` (proposed → unconfirmed, confirmed → ruled, superseded → superseded, rejected → rejected).
Export per topic: `<topic>/_expnote/MAINLINE.md` = current rulings table, node table (id, kind, status, statement, evidence, round), edge list and a generated ```` ```mermaid ```` block of main-line nodes (Obsidian renders it). Written through `writeback.py` with the same "sha in store, `EXPORT_DIVERGED` if edited" guard as `annotation_export.plan_export` (`annotation_export.py:123-135`). `_expnote/FEEDBACK.md` lists every published item with its verbatim body, anchor excerpt, thread and status (addresses review 1.9). `_expnote/` is excluded from tracking, import and `DISCUSS_ORPHAN_FILE`.
Size: the main view shows `main_line=1` nodes; children (`parent_node`) collapse into their parent; rejected, parked and superseded nodes collapse into a count chip.

## 3. Workflows

Commands assume the topic is inferred: the topic owning the given paths, else the only topic with an open round or pending items, else `--topic` is required (exit 2).

**3.1 A `documents` round** (real shape: reports 07-09 and summary 10 answering the feedback on 03)
1. `expnote discuss read --json` → pending items (example below), `pendingDrafts`, `ingested` (items created by this call), `unconfirmed` count, `cursor` (highest user-event seq included).
2. The agent discusses in the terminal and dispatches sub-agents; each writes `reports/NN_slug.md` itself with its author block, numbers given in the dispatch prompt.
3. `expnote discuss publish reports/07_a.md reports/08_b.md 10_summary_reply_to_03.md --apply` → adopts the files in place; kind from location (`reports/` → report, top level → summary, `--note` for another top-level file); `seq`/slug from the name; title from the first `#` heading; model, dispatcher, date and status from the author block (Chinese `模型/派发者/日期/状态` or English `Model/Dispatcher/Date/Status`, keys configurable). Opens round 4 in mode `documents` if none is open. Refuses a taken `seq`, a second summary in the round, a missing author block (`--allow-no-author-block` to override).
4. `expnote discuss respond round4.yaml --apply` → replies (with `refs` into 10 and the reports), statuses, questions, rulings, map changes, `round.close: true`; one transaction; acks the replied items.
5. `expnote discuss ack --upto <cursor> --apply` for items processed without a reply (or `ack: upto` inside the respond file).

```json
{"id": "ANN-0042", "topic": "20261201_topic-I", "kind": "comment", "origin": "external_edit",
 "author": {"type": "user", "confirmation": "n/a"}, "status": "open", "awaiting": "agent", "receivedInRound": 3, "userRev": 1,
 "doc": {"docId": "DOC-0004", "seq": 3, "path": "discussions/20261201_topic-I/03_summary_reply_to_02.md",
         "versionSeq": 2, "baseVersionSeq": 1, "sha256": "9f1c…", "canonicalVersionSeq": 1, "superseded": false},
 "anchor": {"sectionPath": ["2. Method", "2.1 Step size"], "lineStart": 41, "lineEnd": 41, "match": "exact",
            "insertAt": {"line": 41, "column": 63},
            "excerpt": "- The step size follows from $\\eta = 1/L$ under the smoothness bound."},
 "body": "by user: this step needs a citation", "edit": null,
 "thread": [], "ruling": null, "createdAt": "2026-12-02T15:20:11+08:00"}
```

For an ingested item `versionSeq` is the `external_edit` version that holds the user's text and `baseVersionSeq` the version the diff was taken against; `lineStart`, `lineEnd`, `insertAt` and `excerpt` refer to the base. For a UI item both are the annotated version. `superseded: true` means the document has a newer canonical version than the one annotated.

**3.2 A `terminal` round** (the answer already exists in an earlier report)
1. `discuss read --json` shows the user's question as an item.
2. `discuss find "<terms>" --json` → hit `reports/08_… §3`, line 120, excerpt, status of that report.
3. The agent answers in the terminal, pointing to 08 §3.
4. `discuss respond - --apply` with `round: {mode: terminal, close: true}` and one reply `{to: ANN-0050, status: answered, refs: ["08 §3"], body: …}`. The round record is the reply, its pointer and any map diff; no document, no `check` warning.

**3.3 The user edits the file directly**
1. The user appends text to a bullet of `03_….md` and adds a paragraph under §4.
2. Any next `discuss` command (or opening the document in the UI) ingests: version v2 `external_edit` (non-canonical) and two items, one `comment` with `insertAt`, one `comment` anchored to the block before the paragraph. The command's `meta.ingested` lists them.
3. The agent's next `read` delivers both, with source excerpts from v1 lines. The UI shows them as cards "from your direct edit" with a "not mine" button.

**3.4 The user speaks in the terminal**
1. The user says a sentence in chat.
2. The agent records it at once: `expnote discuss relay --quote "<verbatim>" [--about "10 §2"] --apply` → item `origin=relayed`, `confirmation=unconfirmed`, `recorded_by=<model>`, target `doc` (if `--about`) or `round:<n>`.
3. In the UI the item sits in "Confirm what was recorded as your words" until the user confirms (one click for all) or corrects (creates a `ui` item with `corrects=ANN-…` and marks the old one `corrected`).

**3.5 The agent rewrites while drafts exist**
1. The user has three drafts on `10_….md` v1. The agent runs `discuss publish 10_….md --from new10.md --apply`.
2. Refused, exit 5, `DRAFTS_PENDING: 3 unpublished drafts on DOC-0011 v1; ask the user to publish or discard them`. Also refused with `EXTERNAL_EDIT_PENDING` if the disk differs from `disk_sha256`, and with `FEEDBACK_UNREAD` if the reader has pending items on this document (`--force-unread` overrides only this last one).
3. If a rewrite still happens (UI race), drafts stay publishable on v1 (`publish_batch` no longer requires the current sha, `annotation_store.py:584-588`) and are carried forward (§5).

**3.6 A new session after context loss**
1. `discuss read --json` with the default reader `main` returns all items not yet acknowledged, with threads; items already answered by the lost session are not returned (`respond` acked them).
2. `discuss topic show --json` gives the open round, its mode, documents, replies so far and `rulings` count; `discuss rulings --json` and `discuss map --since-round <n> --json` restore the main line.

**3.7 Finding an earlier answer**
`discuss find "<terms>" [--versions] --json` → hits typed `ruling | map-node | summary-section | report-section | feedback | reply`, each with doc seq and path, heading path, line, excerpt, status (feedback/ruling/node status; document `author_status`) and `answeredItems` (items whose replies cite that section). Terms are ANDed, matched after `textkit.fold` (substring, so CJK works without a tokenizer). The UI search box on the topic page calls the same function.

**3.8 A ruling that supersedes an earlier one**
1. The user says "drop the old rule, use X instead"; the agent relays it (3.4) → `ANN-0060`.
2. `respond.rulings: [{title, decided, reason, basis: ANN-0060, supersedes: [D-012]}]` → through `writes.plan_decision_new` (`writes.py:474-571`): new D-015 `confirmed`, `agent-for-user`, authorization `ANN-0060: <verbatim>`; in the same decision-store transaction D-012 → `superseded`, `superseded_by=15` (today `insert` does not transition predecessors, `decision_store.py:486-544`).
3. `discuss rulings` lists D-015 and not D-012; the UI panel shows D-015 with "replaces D-012" and D-015 in the confirm queue.

**3.9 A map update and what the user sees** (phase 3)
1. `discuss map --since-round 3 --json` → nodes and edges changed since round 3.
2. `respond.map: [{add: {ref: a, kind: claim, statement: "…", evidence: ["08 §5.4"], main: true}}, {link: [a, supports, N3]}, {set: {id: N7, own_status: supported}}]`.
3. The round page shows the map diff (1 node added, 1 edge, 1 status change); the topic page graph highlights them; `_expnote/MAINLINE.md` is regenerated. Setting `rejected` on N4 is refused (`MAP_STATUS_DERIVED`); the agent proposes a ruling with `map: [{node: N4, effect: rejected}]` instead.

## 4. Command surface after the change

| Command | Flags | State |
|---|---|---|
| `discuss topic new <id>` | `--title --apply` | changed (was `round new`) |
| `discuss topic list` / `topic show [<id>]` | `--json` | changed (was `round list/show`) |
| `discuss round open` / `round close` | `--topic --mode --note --apply` | new (open is optional) |
| `discuss read` | `--topic --reader --all --since-round --json` | changed (was `inbox`; also ingests) |
| `discuss ack [IDS]` | `--upto --reader --apply` | changed |
| `discuss publish <paths…>` | `--from --note --apply --allow-no-author-block --force-unread` | new; replaces `publish-report`, `publish-summary` (removed) |
| `discuss respond <file\|->` | `--apply` | new; replaces `reply`, `ask`, `status`, `approve`, `decide`, `link-decision` (removed) |
| `discuss relay` | `--quote --about --apply` | new |
| `discuss rulings` | `--topic --all --json` | new |
| `discuss find <terms>` | `--topic --versions --json` | new |
| `discuss show <doc>` | `--version --lines --json` | new |
| `discuss map` | `--topic --since-round --format json\|mermaid` | new (phase 3) |
| `discuss versions <doc>` / `diff <doc>` | as today | kept |
| `discuss import <src>` | `--topic --map --apply` | changed (atomic, keeps names, ingests `by user:`) |
| `discuss export` | `--topic --dest --with-feedback --with-revisions --force --apply` | changed (round-trips) |
| `discuss export-store` / `restore-store` | as today | kept (restore accepts v1) |

`respond` file (YAML; JSON is valid YAML; YAML block scalars keep LaTeX backslashes verbatim; `pyyaml` is already needed by the research layer, `frontmatter.py`). Every entry is validated before anything is written, then all of it is applied in one transaction; bodies must be non-empty; the `exact` of a question must be found by `source_locate`; `refs` must resolve to an existing document section, decision or node. Example (synthetic):

```yaml
round: {mode: documents, close: true, note: "answers the feedback on 03"}
replies:
  - to: ANN-0042
    status: answered
    refs: ["06 §2.1", "reports/04_alpha.md §2"]
    body: |
      Cited now in 06 §2.1; the bound $\eta = 1/L$ is derived in 04 §2.
  - to: ANN-0043
    status: needs_research
    body: "Not settled yet; a report is dispatched for the next round."
questions:
  - at: "06 §3"
    exact: "the second condition"
    body: "Do you mean the condition on the wave or on the archive?"
relayed:
  - quote: "<the user's words, verbatim>"
    about: "06 §1"
rulings:
  - title: "Step-size rule"
    decided: "Use the bound from 04 §2."
    reason: "The user accepted the derivation."
    basis: ANN-0044
    supersedes: [D-012]
settle:
  - {id: ANN-0031, status: settled, basis: ANN-0044}
ack: upto
```

Accepted keys: `round` (`mode, close, note`), `replies` (`to, body, status, refs`), `questions` (`at`, optional `exact`, `body`), `relayed` (`quote, about, kind`), `rulings` (`title, decided, reason, basis, supersedes, scope, map`), `settle` (`id, status, basis`), `map` (phase 3, §3.9), `ack` (`upto` or a list of ids). Unknown keys are refused. A ruling or `settle` entry may cite a relayed item created in the same file as `basis: relayed[0]`.
Ordinary round, agent side: before ≈14 commands, ≈60 flags, 7 temporary body files (per review §4). After: `documents` round 4 commands (`read`, `publish`, `respond`, `ack`), 5 flags, 1 file; `terminal` round 2 commands (`read`, `respond` with `ack: upto`), 3 with `find`, 3 flags.

## 5. Web UI, page by page

- **Discussions list** (`discussions.js:75-79`): rows become topics: title, open round `#n` with mode chip, open items awaiting agent, items awaiting user, drafts, unconfirmed records, last ruling date.
- **Topic page** (replaces the round page, `discussions.js:13-24`; route `#/p/<p>/discuss/<topic>`): (1) "Confirm what was recorded as your words": relayed items and `agent-for-user` rulings without a `user_confirmations` row; "confirm all" and per-row "correct". (2) Current rulings (from `discuss rulings`), superseded collapsed under their successor. (3) Map (phase 3). (4) Open feedback across all documents, versions and topic/round targets, grouped by document then status, with "carried from vN" labels and the count shown in the header. (5) Agent questions. (6) Rounds timeline: per round mode, documents, replies with their refs as links, rulings, map diff. (7) Find box. (8) "Comment on the topic" box (topic-level `ui` item, no document needed). Approval is a topic/round-level comment of kind `approval`.
- **Document page** (`discussions.js:25-74`, `annotator.js`): render `author_type`/`origin` (`你`, `你·直接编辑`, `你·由 agent 转述 (未确认)`, `agent · model`), never the free-text `author_id` (`annotator.js:162`); edit suggestions show before/after; "not mine" on `external_edit` items; the banner shows open count over all earlier versions (today it shows `annotationCount` of `seq-1` only, `discussions.js:39`, `discuss_web.py:125-140`); a "carried forward" panel lists open items of earlier versions and earlier documents of the topic; drafts on an older version stay editable and publishable; the version selector labels `external_edit` versions "your direct edit (N items)"; reply refs render as links; status options `settled`/`dismissed` stay user-only (`annotator.js:164`); a user reply on an `answered` item re-opens it.
- **Map view** (phase 3, `static/map-view.js`): layered left-to-right graph of main-line nodes drawn as SVG with `createElementNS` and CSS classes (status colours from existing CSS variables), filter chips by status, "show all / main line", expand a parent to its sub-map, collapsed chip for rejected/parked/superseded. Click a node → side panel: statement, kind, displayed status and why (own or ruling D-n), evidence links to `doc §section`, change history from `map_changes`, a comment box (item with `target=map:N7`) and "rule on this node" (user ruling with effect). "Copy mermaid" button.

## 6. Resolution of the review's findings

| Finding / requirement (review status) | Design element | Section |
|---|---|---|
| 1.1 drafts stranded by rewrite | `DRAFTS_PENDING` refusal; drafts publishable on any version; drafts counted in lists | 3.5, 5 |
| 1.2 direct edit anonymous, overwritten | ingestion into user items; `disk_sha256`; `EXTERNAL_EDIT_PENDING`; `DISCUSS_EXTERNAL_EDIT` | 2.5, 3.3 |
| 1.3 import partial, renames, no round-trip | atomic plan-then-apply import, names kept, rounds from top-level files, export by `file_key` | 2.6 |
| 1.4 old open items hidden | carried-forward panel, topic-wide open list, banner open count | 5 |
| 1.5 agent can settle; `author_id` spoof | settle trigger + `status_basis`; UI renders author type; `--author-id` removed | 2.2, 5 |
| 1.6 no terminal feedback | `relay`, `respond.relayed`, confirm queue | 3.4 |
| 1.7 anchor not source-locatable | `source_locate`, `discuss show` | 2.7 |
| 1.8 empty reply, unvalidated anchor, own items resurface, follow-up not reopening, `--expected-version` meaningless, GUI events as `cli`, help texts, file written inside txn | body CHECK; question `exact` validated; `user_rev`; reopen rule; flag removed, `superseded` flag on items; `actor` param in `_write`; new help; write after commit with pre-image restore on failure | 2.3, 2.8, 4 |
| 1.9 verbatim only in store | `_expnote/FEEDBACK.md` | 2.9 |
| Pain 2, 3 / U2 (P) | ingestion and `import` of `by user:` passages | 2.5, 2.6 |
| Pain 5 (P), A1 (P) | source anchor in every delivered item | 2.7, 3.1 |
| Pain 6 (P), U3 (P) | threads listed on current pages via carry-forward | 5 |
| Pain 9 (P), A4 (P) | verbatim bodies in `read`; FEEDBACK.md | 2.9 |
| Pain 10 (P), U6 (N for agent), S1 (N) | rulings through `writes.plan_decision_new` with `basis`; settle trigger; derived map statuses | 2.2, 3.8 |
| Pain 12 (N), U7 (P), A5 (P) | relayed items incl. kind `approval`; round record without documents | 3.2, 3.4 |
| Pain 13 (P), P1 (P) | author block parsed incl. `status` | 3.1 |
| Pain 14 (number in advance) | `publish` honours the `NN_` prefix chosen in the dispatch prompt; collision refused | 3.1 |
| U4 (P) | topic page open list by status, agent questions, confirm queue | 5 |
| U5a (D) | unchanged policy (no re-anchoring); now visible via carry-forward | 5 |
| A3 (P) | `respond` validation | 4 |
| A9 (D/weak) | `FEEDBACK_UNREAD` guard; `superseded`/`canonicalVersionSeq` in items | 3.5 |
| R1 (D) | one summary per round, none required; annotation → section table built from reply `refs` | 2.3, 3.1 |
| C1 terminal rounds | round mode; zero-document rounds closable; `DISCUSS_MISSING_SUMMARY` removed (`discussions.py:455-462`) | 2.2, 3.2 |
| C2 already answered? | `discuss find` + UI box; reply refs | 3.7 |
| C3 main-line map | map tables, derived statuses, MAINLINE.md, map view | 2.9, 3.9, 5 |

## 7. Phases

Fixture for all phases: `tests/research/fixtures/discussion_topic/` (synthetic, English placeholder text; no research content): `01_question.md` (top level, Chinese author-block labels), `02_recap.md`, `03_summary_reply_to_02.md` (contains a `by user:` paragraph, a `by user:` line followed by a numbered list, and `by user:` appended to the end of a bullet; inline `$x$`, a `$$…$$` block, a table whose cell holds `$a_i$`; cross-references `01 §2` and `02 §1.2`), `reports/04_alpha.md`, `reports/05_beta.md` (English author-block labels), `06_summary_reply_to_03.md` (cites `reports/04_alpha.md §2` and `05 §1.2`). Tests use `writekit.registered_vault` and the CLI runner as `tests/research/test_discussions.py:5-16` does.

### Phase 1: no silent loss, source-usable anchors
Changes: migration framework and schema v2 in `annotation_store.py` (`SCHEMA_SQL`, `open`, new `MIGRATIONS`), store methods `ingest`, `inbox` (user_rev rule) and `status` (basis); `discussions.ingest_drift` (new) called from `discuss_cli._read`/`_write` (`discuss_cli.py:31-82`) and `discuss_web.document` replacing `snapshot` (`discuss_web.py:19-37`, `111`); rewrite guards in `discussions.publish` (`discussions.py:138-178`); `publish_batch` without the current-sha requirement (`annotation_store.py:584-588`); `discussions.source_locate` and `discuss show`; carried-forward payload in `discuss_web.document` (`discuss_web.py:120-140`); author-type rendering and "not mine" in `annotator.js`; `DISCUSS_EXTERNAL_EDIT` in `discussions.health` (`discussions.py:438-513`); `topic` CLI rename (`discuss_cli.py:25-153`); `discuss status` gains `--basis`; `reply` loses `--expected-version` and `--author-id`; `actor` argument for GUI writes. The other v1 commands (`inbox`, `publish-report`, `publish-summary`, `ask`, `approve`, `decide`) stay until phase 2, so phase 1 is usable alone.
Scenarios:
1. Given a v1 store with 1 round, 2 docs, 3 published annotations, 1 approval and cursors, when the store is opened, then schema_version is 2, a `.bak` copy exists, the topic, round 1, items with `origin`, one `approval` item and `acked_user_rev` exist, and `inbox` returns no item the v1 inbox had acknowledged.
2. Given the fixture's `03_…md` published with `publish-summary`, when the user appends `by user: X` to the end of a bullet and the agent runs `discuss inbox`, then one `comment` item with body `by user: X`, `insertAt` on that line and `match=exact` is returned, the file on disk is unchanged, and a second `inbox` creates no new item.
3. Given that edit, when the user also rewrites a sentence and deletes a line, then two `edit_suggestion` items with correct before/after are created, one per hunk.
4. Given three drafts on a document, when the agent publishes a rewrite, then exit 5 `DRAFTS_PENDING` and the file is unchanged; when the drafts are published after a forced UI-side rewrite, they are published on v1 and listed as carried forward on v2.
5. Given an un-ingested disk edit, when `check` runs, then it reports `DISCUSS_EXTERNAL_EDIT` and writes nothing.
6. Given an agent status change to `settled` without basis, then it is refused by the trigger; with `basis` = a `ui` item, then it succeeds and `status_by='agent'`.
7. Given open items on v1 and v2 of a summary at v3, when the v3 page payload is fetched, then `carriedOpen` holds both with their version and the banner open count is 2.
8. Given the agent replied to an item, when the same reader runs `inbox`, then the item is absent; when the user replies in the UI, then it is present with `awaiting=agent` and status `open`.
9. For every block of the fixture rendered by `render_discussion` (paragraph, list item, table cell, heading, inline and display formula, bold and link text), the `itertext()` of that block passed to `source_locate` returns a line range containing the block's source line, with `match` in {exact, normalized}.
10. A reply with an empty body is refused by the CLI and the store.

### Phase 2: light agent surface, round modes, terminal feedback, find, import/export
Changes: `discuss_cli.py` new commands `read`, `ack --upto`, `publish`, `respond`, `relay`, `rulings`, `find`, `round open/close`; removed commands per §4; `discussions.parse_author_block`, `discussions.respond` (validator + single transaction), `discussions.find`; rulings via `writes.plan_decision_new` (`writes.py:474`) plus predecessor transition (`decision_store.py:611`); import rewritten as plan-then-apply (`discuss_cli.py:611-694`) with `--map` override; `export_round` writing by `file_key` (`discussions.py:337-346`) and `_expnote/FEEDBACK.md`; `health` without `DISCUSS_MISSING_SUMMARY`; `next` items (`todos.py:841-860`) for awaiting-agent items, unconfirmed records and proposed rulings; topic page and confirm queue in `discussions.js`; `guide.py:23-37` and `:119-186` rewritten ("at most one summary per round; none is required"; the four-command loop; sub-agents never ack; never write in place to a tracked file).
Scenarios:
1. Given the fixture folder, when `import --apply` runs, then it succeeds atomically, keeps every file name, creates rounds 1-4 for 01, 02, 03, 06, places 04 and 05 in round 4 (cited by 06; rule shown in dry-run), creates one `import` item per `by user:` passage (3), leaves file bytes identical, and `export` reproduces the folder byte-for-byte (`diff -r` empty, ignoring `_expnote/`).
2. Given an import that fails on the last file (a duplicate seq), then no topic, document or file was created.
3. Given an open topic, when the agent runs `respond` with one reply, `round.close: true` and no documents, then the round is closed in mode `terminal`, `check` reports nothing for it, and the reply carries `refs: ["05 §1.2"]`.
4. Given a `terminal` round, when the agent publishes a report, then the mode becomes `documents` with warning `ROUND_MODE_SWITCHED`; a second top-level summary in the same round is refused.
5. Given `publish reports/07_gamma.md` with an author block, then model, dispatcher, date, status, title, seq 7 are stored without flags; with seq 7 already taken, exit 5.
6. Given `relay --quote Q`, then an item with body exactly Q (curly quotes, `$$`, `|` preserved), `origin=relayed`, `confirmation=unconfirmed` appears in `read` and in the UI queue; "confirm all" sets `confirmed`.
7. Given D-012 confirmed, when `respond` records a ruling with `basis` and `supersedes: [D-012]`, then D-012 is `superseded` with `superseded_by` the new number, `rulings` lists only the new one, and without `basis` the new ruling is `proposed`.
8. Given a ruling or a `settle` entry whose `basis` is an agent question or an agent reply, then the whole `respond` file is refused with `USER_ONLY` and nothing is written.
9. Given the fixture, `find` with a term present in `reports/05_beta.md §1.2`, in one feedback body and in one ruling returns three hits with type, path, heading path, line and status, rulings first.
10. A documents round driven by the four commands of §3.1 needs exactly 4 CLI invocations in a test that counts them.

### Phase 3: the map
Changes: schema v3 map tables; `discussions.map_read`, `map_apply` (called by `respond`), `mermaid_text`, `mainline_export`; `discuss map`; derived status in the read; `map-view.js` (new) and topic-page panel; node comment and rule endpoints in `discuss_web.py`; `health` flags evidence whose section no longer exists and `MAINLINE.md` divergence.
Scenarios:
1. Given an empty map, when `respond.map` adds two nodes (one by alias) and an edge, then `map --json` returns them with `created_round`, and `map --since-round` of the next round returns nothing.
2. Given node N4, when the agent sets `rejected`, then `MAP_STATUS_DERIVED`; when a user ruling with effect `rejected` on N4 is confirmed in the UI, then N4 displays `rejected` and collapses in the main view.
3. Given that ruling superseded, then N4 falls back to its own status.
4. Given a map change in round 5, then the round-5 payload contains the diff and `_expnote/MAINLINE.md` contains the node table and a mermaid block that parses as `graph LR` (checked by a line-grammar test, not a mermaid run).
5. Given MAINLINE.md edited by hand, then the next regeneration is refused with `EXPORT_DIVERGED` and `doctor` names the repair command.
6. Given evidence `05 §9` that does not exist, then `check` reports `DISCUSS_MAP_BROKEN_EVIDENCE`.
7. In the Node DOM test (`tests/research/js/`), `map-view.js` renders 30 nodes without overlapping boxes and never sets `innerHTML` or a `style` attribute.

## 8. Decisions that are the user's (defaults to follow unless told otherwise)

1. After a direct edit, the file on disk keeps the user's text; the canonical version stays the agent's text in the store. Alternative: restore the file to the agent's text. Default: keep the user's text on disk.
2. Map in the Web UI: in-house SVG layout (`map-view.js`). Alternative: vendor `mermaid` under `static/mermaid/` like KaTeX (`static/katex/README.md`) and relax the CSP to `style-src 'self' 'unsafe-inline'` (`web_routes.py:80`). Default: in-house.
3. Generated files inside the topic folder (`_expnote/MAINLINE.md`, `_expnote/FEEDBACK.md`). Alternative: only under `ops/`. Default: inside the topic folder.
4. A ruling relayed by an agent with a `basis` is stored `confirmed` (`agent-for-user`) and queued for your confirmation, as `decision new --status confirmed` does today (`writes.py:506-511`). Alternative: stays `proposed` until you click. Default: confirmed and queued.
5. Implicit round opening by `publish`/`respond`/`relay`. Alternative: always an explicit `round open`. Default: implicit.

## 9. Risks, cuts and what was not examined

Risks:
- An agent that writes in place into a tracked file is ingested as user feedback. Mitigations: the guide rule, `publish --from` for rewrites, the "not mine" button. Residual.
- Read-only commands now write (ingestion). They need a writable store; failures are reported, never hidden. Ingestion concurrent with the GUI relies on `ingest_key` uniqueness.
- `source_locate` is heuristic; nested lists and HTML blocks may fall to `block`/`section`. The `match` field makes this visible; phase-1 scenario 9 bounds it on the fixture only.
- The CSP claim behind decision 2 is from mermaid's known output (an inline `<style>` element and `style` attributes), not from running it here.
- Profiles that restrict `decision_layers` may reject `methodology` (`writes.py:516-521`); today `discuss decide` bypasses that check by inserting directly (`discuss_cli.py:837-866`). Check the user's profile before phase 2.
- Decisions and annotations are two SQLite files; a ruling plus its link is not atomic across them (as today, `discuss_cli.py:868-887`).
- Inbox and find scan whole tables (`annotation_store.py:676-704`); fine at the sizes seen, not measured.
- Topic inference is ambiguous when several topics are open; the command then refuses and asks for `--topic` instead of guessing.
Cut: re-anchoring; automatic "related answers" suggestions inside `read` (needs CJK tokenisation); number reservation as a command (file-name numbers suffice); expanding `[[ANN-n]]` into document files; UML; several human users; real-time collaboration.
Not examined: the Web UI and the Node tests were not run; I did not run any CLI command; the review's run results (21 tests passing, the import failure, the 89 of 187 figure, the command count) are per review; `doctor` output shape; behaviour of the existing `snapshot` path under concurrent GUI requests; whether today's uncommitted code has already created stores outside test vaults (the migration assumes it may have).
