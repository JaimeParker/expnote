# Review: methodology discussions with annotation feedback (uncommitted implementation)

> Superseded in part by the methodology design: a document's text is kept in the discussion store (`doc_texts`), not in a file. Publishing writes no file. A document's file is written by `methodology doc export`, and a folder imported from elsewhere is copied into the topic folder by `discuss import`; `discuss export` writes the generated export files, and `promote` (the user, in a terminal) copies a closed round into the vault. A file changed on disk is read back only by `methodology doc import-comments` (`by user:` comments); see `docs/guides/discussion-agent-guide.md`.

- Model: Claude Sonnet sub-agent (claude-sonnet-5-5)
- Dispatcher: Claude Fable 5.2 main session of a research discussion
- Date: 2026-12-02
- Status: review, not verified by the user
- Subject: working tree of `<repo>` (uncommitted), against `annotation-feedback.md` (requirements) and `methodology-discussions.md` (design)
- Marks: **run** = I reproduced it in an isolated throwaway vault; **read** = from code reading only. Anything not marked was not checked.

## 0. Verdict

1. The core store works: immutable versions without a commit, published-only inbox, per-reader ack, concurrent report numbering, byte-verbatim bodies, UI-side draft/publish. 21 new tests pass (run).
2. It solves "annotate in the UI and let the agent read it". It does not yet serve the workflow the user actually has: that workflow is "edit the file, agent reads the diff", terminal-only exchanges, and a folder of successive summaries.
3. Three flows lose or hide user input silently: a draft batch is stranded when the agent rewrites the document; a direct file edit becomes an anonymous "system" version that nothing reports and the agent's next rewrite overwrites; unanswered annotations on versions older than the immediate predecessor are not shown on the current page.
4. Import of the real example folder fails half way (partial import), renames reports (so `reports/08_...` references break), and export does not round-trip.
5. S1 (only the user settles) is not enforced: `discuss status --set settled` has no authorization check. There is no way to record the user's terminal words as feedback, no terminal-only round, no search over annotations, no argument map.
6. Weight: an ordinary round costs about 13 to 14 CLI calls and about 60 flags for the agent, against one file edit and one `git diff` today.
7. Recommendation: do not treat as done. Fix findings 1 to 5 in section 1 first; they are small.

## 1. Logic problems, ranked

Each: scenario -> what happens -> why it matters -> evidence -> smallest fix.

### 1.1 (high, run) A user's unpublished drafts are stranded when the agent rewrites the document

- Scenario: user has typed drafts on summary v1 (not yet clicked "complete"); the agent runs `publish-summary` with the correct `--expected-version`.
- What happens: rewrite succeeds with no warning (`exit 0`, `warnings: []`). The batch stays bound to v1. `publish_batch` calls `_doc(doc, batch.version_sha256)` which now raises `CONFLICT "document SHA changed"` (`annotation_store.py:584-587`; web handler repeats the check at `discuss_web.py:247-254`). Drafts exist only as `visibility=draft` on v1.
- Why it matters: the user's typed feedback never reaches the inbox and is not shown anywhere. The v1 view is read-only (`annotator.js`: queue bar is built only when `!readonly`), and the "previous version" banner counts published annotations only (`versions()` counts `visibility == "published"`, `discussions.py:253-258`). This is exactly the "silently disappears" case.
- Evidence: `t4.py`: draft on v1, rewrite -> exit 0, then `publish_batch` -> `ResearchError document SHA changed`; `versions` shows annotation_count 0 for both versions while `ANN-0001` is `draft` on v1.
- Smallest fix: in `discussions.publish`, when the document has a draft batch on the current version, either refuse (CONFLICT "N unpublished drafts; ask the user to publish or discard") or auto-publish nothing but return a warning and keep the batch publishable. Cheapest: refuse unless `--discard-drafts`. Also count drafts in the banner and in `round list`.

### 1.2 (high, run) Direct edit of the markdown file: detected late, anonymous, silently overwritten

- Scenario (the user's current habit): user appends `by user: ...` to `summary.md`; the agent, which holds the old sha, rewrites the summary.
- What happens: (a) `discuss inbox` returns `[]`; `discuss versions` shows one version; `check` and `doctor` report nothing about drift (no drift finding exists; `health()` only lists untracked files). (b) The agent's `publish-summary --expected-version <old sha>` succeeds, because the check compares with the sha stored in SQLite, not with the disk. The edit is captured only now, as an intermediate version `source=external_snapshot, author_type=system` (no author), then the file is overwritten with the agent's bytes. Output has no warning. (c) Detection otherwise happens only when someone opens the doc in the Web UI (`discuss_web.snapshot`).
- Why it matters: the user's feedback is kept as a version but is invisible to the agent unless it runs `discuss diff`; nothing tells it to. The "which text is the user's" problem is solved only for annotations made in the UI; for edits it is worse than `git diff` because the diff is no longer there. Existing `by user:` text is never parsed as feedback.
- Evidence: `s7.py`: inbox `[]`; rewrite exit 0; versions `[(1,publish,agent),(2,external_snapshot,system),(3,publish,agent)]`; final file lacks the `by user:` line; `diff --from 1 --to 2` shows it.
- Smallest fix: (1) in `publish`, if disk sha differs from `current_sha256` and `--expected-version` equals the stored sha, refuse with `CONFLICT "file was edited outside expnote since you read it; run discuss diff"` and print the snapshot version created (capture it, but make the agent re-read). (2) add a drift finding to `health()` (`DISCUSS_EXTERNAL_EDIT`) and a line in `inbox` meta ("doc X has an external edit v2; see `discuss diff`"). (3) optional, cheap and valuable: `discuss ingest-edits <doc>` which turns the added lines of an external snapshot into draft/published annotations with `author_type=user, source=external_edit` and the quoted nearest preceding block as anchor.

### 1.3 (high, run) Import of a real-shaped folder fails half way, renames reports, does not round-trip

- Scenario: `discuss import --round gt --source <copy of topic-I> --apply`.
- What happens: exit 5 `CONFLICT expected document SHA is required and must match`. `01_...md` was already imported as the round's summary; `02_` is the second top-level file and is also typed `summary`, which forces the "rewrite existing summary" path without an expected version. The import is not atomic (round and first file stay). Importing `reports/` alone fails the same way: files directly under the given folder are typed `summary` because the test is `"reports" in path.relative_to(source).parts` (`discuss_cli.py:668-676`). As single files with `--kind note` or `--kind report`: bytes are preserved (run, `cmp` identical, LaTeX/tables intact), but reports are renamed `reports/08_why_...md` -> `reports/01_08_why_...md` (slug = stem, prefix = new seq). Export writes the top summary as `summary.md` and the folder does not equal the source (`diff -rq` shows missing `01_...` and `reports/`).
- The 10 existing `by user:` lines stay in the text, are not turned into annotations, and their author is not known. Cross-references written in text (`reports/04_...md`, `reports/08 §5.4`) break after the rename.
- Why it matters: the real folder is a chain of summaries (01, 02, 03, 10), each answering the previous one. The model "one round = one summary rewritten in place" does not describe it; each of those top-level files is a separate round-level summary in practice. The design's guide text "One iterative summary per round" contradicts the user's habit of one new numbered summary per annotation cycle.
- Evidence: `s4.py`, `s5.py`, `s6.py`; `loc` of renamed files: `DOC-0005 reports/01_08_why_x_...md`.
- Smallest fix: (1) import: keep the original file name (an `--keep-names` default for import), keep the number prefix in `file_key`, make `report_seq` only the allocation for new reports; (2) validate the whole plan first (types, duplicates) in dry-run and apply atomically; (3) top-level extra `.md` files become `kind=note`, or `--summary <file>` names which one is the summary; (4) in dry-run, report the proposed doc kinds and the unparsed `by user:` count; (5) export: write files under their `file_key` relative to the round, not `summary.md`.

### 1.4 (high, read) Unanswered annotations on older versions are hidden from the current page

- Scenario: summary v1 has open annotations; agent publishes v2 (without answering one); later v3.
- What happens: `inbox` keeps them (run: after rewrite, `ANN-0001/0002` both still listed as `open`; `next` also lists open ones, run for the code path). The page of the current version shows only annotations bound to that version (`discuss_web.py:120-124`). The banner exists only for `seq - 1` and only when `annotationCount > 0`; it displays the count of all original annotations, not the open count, although `openCount` is computed (`discuss_web.py:126-140`, `discussions.js` banner uses `annotationCount`). On v3 with annotations only on v1, there is no banner at all.
- Why it matters: the user reading the new summary cannot see which of their earlier annotations are still unanswered and the page offers no list across versions (also section U4: the round page shows only agent questions and a count, not the user's annotations by status).
- Smallest fix: in the doc payload add `carriedOpen`: all published annotations of this doc on earlier versions with status `open|needs_research`, listed in the side panel as "carried from vN" with a link to the old version (no re-anchoring, consistent with the design's non-goal). Round page: list user annotations by status.

### 1.5 (high, run) The user-only ruling is not enforced

- `discuss status ANN-0002 --set settled --apply` by an agent: exit 0, status becomes `settled` (run, `s2.py`). Requirement S1 says an agent command cannot create "settled". The same holds for `dismissed`.
- `approve --approved-by agent-for-user --authorized-by "x"` and `decide --confirm --authorized-by "x"` accept any non-empty string (read, `annotation_store.py:706-712`, `discuss_cli.py:828`). This is the same trust model as the existing `decision set --authorization`, so it is consistent, but nothing ties the authorization to something the user said in the system.
- `reply --author-id user` stores `author_type=agent, author_id=user`; the UI prints only `author_id` in a thread (`annotator.js`, replies list), so an agent reply can render as the user (run `t5.py`: reply stored with `('user','agent')`).
- Smallest fix: `discuss status` for `settled` requires `--authorized-by` (same `require_authorization`) or is GUI only; reject `--author-id` values equal to the user id; render `author_type` and `author_model` in the thread, not `author_id`.

### 1.6 (high for the workflow, read+run) No way to record what the user said in the terminal

- Scenario 4: the user says in chat "this point is wrong, check REDQ". There is no `discuss annotate` / `feedback add` for an agent to record those words. Options today: `discuss ask` (creates an agent question), `reply` (agent author), `approve` (needs an existing published annotation id; zero annotations -> exit 3, run), or a Decision. Using any of them invents the wrong attribution or the wrong kind.
- Smallest fix: `discuss feedback add --doc ... --anchor-exact ... --body-file ... --quoted-from-user "<verbatim words>" --apply` creating a published annotation with `author_type=user`, `source=terminal` and `recorded_by=<agent model>`; it counts as authorization evidence when `decide --authorized-by ANN-xxxx` references it (this also fulfils the existing remediation text "or the id of an earlier confirmed decision"). Marked clearly in the UI as "relayed by agent". Anchor optional (`block` level or round level) so a terminal comment does not need a document (see C1).

### 1.7 (medium, read + approximate run) The anchor does not reliably locate the passage in the markdown source

- The agent receives (run): `doc_id, version_seq, version_sha256, anchor{exact,prefix,suffix,startOffset,endOffset,sectionPath,blockIndex,targetKind,table/formula}`, `body` verbatim, replies, status. It does not receive the file path, the line number, the title, or the text of the old version. There is no CLI to print the text of an old version (`versions` lists sha only; the text sits in `revisions/<sha>.md`; `diff` is the only reader).
- `exact` and offsets come from `readDocumentText` over the rendered DOM (`annotator.js:3-14`): bold, links and inline code lose their markup, list items and cells are joined with `\n`, formulas appear as raw TeX. I rendered the example `10_summary...md` with python-markdown and compared whole blocks: 89 of 187 blocks of length >= 12 are not a literal substring of the source (rough, block-level, not a browser run). So `grep exact` can fail; offsets are meaningless against the file.
- Smallest fix: when publishing a batch (server side, where the markdown source of that version is available) compute `sourceLine` and `sourceExcerpt` by mapping `blockIndex` -> source block (the render already enumerates blocks in order) and include them in the inbox item; add `discuss show <doc> [--version N]` printing the version text and `file_key`.

### 1.8 (medium, run/read) Smaller logic errors

- Empty reply accepted (run): `reply ... --body-file -` with empty stdin stored a reply with body `""` (`s1.py`, seen in `s3.py`: replies `[('', 'agent'), ...]`). The web path validates non-empty, the CLI does not.
- `ask --anchor-exact "THIS TEXT IS NOT IN THE DOCUMENT"` succeeds (run). Anchors from the agent are not validated against the version text.
- The author's own reply or question re-surfaces in its own inbox (run: after ack, own reply with `--author-id user` returned the item to reader A; own `ask` appears in own inbox). Inbox should skip items whose newest change was made by the same reader/author.
- A user follow-up reply on an `answered` annotation does not reopen it (web reply sends status only for agent questions, `annotator.js`); `next` filters on `open|needs_research` (`todos.py` diff), so such a follow-up appears in `inbox` only, not in `next` or the round's open count (read).
- `--expected-version` on `reply` is not a stale check: the annotation is immutable and the value must equal the annotation's own `version_sha256`. Passing the document's current sha, which is what the help text says, gives `CONFLICT "reply target changed or is unpublished"` (run). It protects nothing; `--require-current` is the real check and fails for every annotation on an older version (run). Fix: default the value from the annotation, make the flag optional, and return `doc_current_version_seq` / `superseded: true` in the inbox item so the agent knows its answer addresses an older version.
- `ack` can drop an unanswered item from a reader's inbox (status stays open, so `next` and the UI still show it); acceptable, but `ack --ids` has no check that a reply exists.
- Events from GUI writes use `actor="cli"` except `decide` (`annotation_store.event` default, `discuss_web`), so the audit cannot separate GUI from CLI (read).
- `reply --status` help text is the string for filtering (`discuss_cli.py:459-461`); `round list --status` filters the round status only although its help says annotation statuses (read).
- `publish` writes the file inside the SQLite transaction; a later failure rolls back the DB but leaves the file written (read, `discussions.py:163-178`).

### 1.9 (medium, read) Verbatim quoting survives only in the store, not in the file

The summary cites feedback as `[[ANN-0003]]`; the pill with the verbatim body exists only in the rendered page (`render.AnnotationReference`). Export, Obsidian and `git diff` see only the token. This conflicts with F1 ("plain files readable") for the quote-verbatim rule in the research repo's CLAUDE.md. Fix: `publish-summary --expand-refs` writes the quote as a blockquote under the token, or `export` expands tokens.

## 2. Coverage table (question A)

Status: S solved, P partly, N not solved, D solved differently.

### Pain points (annotation-feedback.md section 2)

| # | Pain | Status | Evidence |
|---|---|---|---|
| 1 | commit needed for baseline | S | run: v1 and v2 kept without git; `diff --from 1 --to 2` (`s7.py`) |
| 2 | what the user wrote only inferable from `git diff` | P | UI annotations carry author/time (run); direct edits become anonymous system versions (run, 1.2) |
| 3 | unmarked annotations | P | UI annotations are marked; legacy inline text stays unmarked and unparsed (run, 1.3) |
| 4 | `git diff` mixes annotations and other edits | S | annotations are rows, not file edits (read) |
| 5 | positional anchoring | P | exact+prefix+suffix, section, cell, formula (read); not source-line locatable (1.7) |
| 6 | no thread | P | replies thread per annotation (run); thread stays on its old version (1.4) |
| 7 | no per-annotation status | S | run: open/answered/settled; `round list` counts |
| 8 | agent questions untracked | S | run: `ask` -> inbox and round count; UI panel (read) |
| 9 | manual verbatim quoting | P | DB verbatim (run); file has only `[[ANN-n]]` (1.9) |
| 10 | rulings hand-carried | P | `decide` creates and links a Decision (read, tests); `settled` unguarded (1.5); not usable without an annotation (1.6) |
| 11 | old versions need a commit | S | run (`revisions`), but a deleted report cited by another is not tracked |
| 12 | terminal decisions leave no trace | N | `approve` needs >= 1 annotation id (run, exit 3); no terminal feedback command (1.6) |
| 13 | conventions by hand | P | author block structured: model, dispatcher, role, note (run); no "status" field; check warns on missing summary (run) |
| 14 | several writers | S | run: 5 parallel `publish-report` got distinct seq 1..5 and files; but the number is allocated at publish, so dispatch prompts cannot cite a report number in advance |
| 15 | read rendered, annotate raw | S (read, not run) | `annotator.js` selection on rendered DOM; not driven in a browser |

### Requirements

| Id | Status | Evidence / gap |
|---|---|---|
| U1 | S (read, not run) | rendered selection, cell dblclick, formula hover (`annotator.js`); tests `test_gui_annotator.py` not run by me |
| U2 | P | UI: author fixed `user`, time (read); direct edits not attributed (1.2) |
| U3 | P | thread per annotation (run); "survives new versions" only as old-version thread (1.4) |
| U4 | P | round page: agent-question panel + counts (read); no list of user annotations by status; no cross-version list |
| U5 | S | run: versions, diff, archived view (read) |
| U5a | D | anchors exact on the archived version; no orphans by design; but hidden from the new version (1.4) |
| U6 | S in UI, N for agent | UI decide (read); `status --set settled` open to agents (run) |
| U7 | P | approvals shown in round page (read); needs an annotation id via CLI (run) |
| U8 | S (read) | `data-tex`, KaTeX atomic units; render tests pass in the diff (not run) |
| A1 | P | run: exact 3 annotations, ids stable; anchor not source-locatable, no file path, no superseded flag |
| A2 | S | run: ack per reader id; second reader sees all; empty context works if the reader id is known |
| A3 | P | reply/status/decide exist (run); empty reply accepted; settled unguarded |
| A4 | P | bodies verbatim in DB and JSON (tests pass, run); file shows token only |
| A5 | P | `approve` exists; zero annotations refused (run) |
| A6 | S | `inbox --all` + `round show` reconstruct state (run); reader id must be remembered |
| A7 | S | run: `ask`, surfaced in inbox; anchor unvalidated |
| A8 | S | run: 5 concurrent publishes; single summary by DB index; duplicate slug refused (read, tests) |
| A9 | D / weak | check is on the annotation's own sha (run, 1.8); real staleness not reported |
| P1 | P | structured per version (run); no "status" field of the author block |
| S1 | N | agent can settle (run) |
| R1 | D | two summaries impossible (unique index); zero summaries -> WARN `DISCUSS_MISSING_SUMMARY` (run); annotation -> section table derived from `[[ANN]]` tokens the agent must write (read) |
| R2 | S (read) | rendering reuses existing KaTeX/tables path |
| F1 | S | run: imported bytes identical to source |
| F2 | S (tests) | `ops/annotations.jsonl`, drafts excluded (read); round-trip covered by passing tests, not re-run by me |

## 3. The three new requirements (question C)

### C1. Rounds that are terminal-only

- Is a round without a summary legal: yes, `round new` alone creates one (run). It is flagged forever: `DISCUSS_MISSING_SUMMARY` WARN in `check` (run, `t1.py`). The guide says "One iterative summary per round" (read, `guide.py`).
- Can it be closed or approved with zero documents: no. There is no close command (rounds stay `open`; `settled`/`archived` are unreachable, grep of the CLI), and `approve` requires existing published annotation ids (run exit 3).
- Durable trace for a terminal ruling: `discuss decide` needs an annotation id. Only the generic `expnote decision new` works, unlinked to any round.
- Verdict: neutral to the first half (the agent is not forced), blocks the second half (no trace without a document).
- Smallest change: (1) `health()` raises DISCUSS_MISSING_SUMMARY only when the round has at least one report or annotation, and the guide text becomes "at most one summary per round; none is required"; (2) `decide --round <id>` (targets `[round_id]`) and `approve --round` with `--annotations` optional; (3) `round close <id> --reason` setting `status=settled`; (4) the `feedback add --quoted-from-user` of 1.6 with no document anchor, so a small confirmation exchange leaves one row.
- Better for the user's concern (main-line pollution): a terminal-only exchange never creates a doc; a `discuss note "<Q> -> answered in reports/08 §3"` row stores a pointer (see C2).

### C2. "Has this already been answered?"

- Existing: `expnote search` indexes the vault markdown by FTS, and discussion files are inside the vault, so they are found: `search rewritten` returned `discussions/r/summary.md:4` (run). Decisions are searchable (read, `search.py:72-93`).
- Missing: annotation bodies, replies and rulings' links are in SQLite and are not indexed (read); hits give path:line, not the heading path or the doc_id/version; no ranking by "answered" status; no cross-round "related" suggestion for the agent before it opens a question.
- Smallest change: `discuss find "<terms>"` returning, per hit: round, doc_id, version, heading path, snippet, and type (`report-section | summary | annotation | reply | decision(status)`), built by (a) running the existing FTS search over discussion paths, (b) a LIKE/FTS over `annotations.body` and `annotation_replies.body`, (c) `decision list --layer methodology` matches. Add the same box to the Discussions page. The guide should tell the agent to run `discuss find` before opening a round for a question.

### C3. Main-line map per topic (proposal)

- Existing: decisions (`layer`, `targets`, `supersedes`, status proposed/confirmed/rejected/superseded; `decision list --layer --status`), plans, TODOs, links index (backlinks, `search --linked-to`). No graph, no Mermaid: grep for `mermaid|graph|dag` in `expnote/` and `docs/` found nothing (run). `render.py` has no diagram support.
- What a map can be generated from today: rulings = confirmed methodology decisions (with supersede chain and `targets=[doc_id, ANN-id]`); open questions = `agent_question` annotations with status open; rejected = decisions with status `rejected`; unconfirmed claims = nothing stored. So rulings and open questions are derivable; claims, rejected routes without a decision, and dependency edges are missing.
- **Proposal (not implemented)**
  - Data: SQLite table `map_nodes(id, topic, kind claim|question|ruling|rejected, status ruled|unconfirmed|open|rejected, title, support_json)` and `map_edges(src, dst, rel depends_on|supports|replaces|contradicts)`, plus export `ops/maps.jsonl` with the same `EXPORT_DIVERGED` pattern as decisions/annotations. `support_json` is a list of `{doc_id, version, heading}` or `{decision}` or `{ann}`.
  - Rule: `ruled` and `rejected` are derived, never set by hand. A node with `decision: D-012` takes its status from that decision (confirmed -> ruled, rejected -> rejected, superseded -> replaced edge from the successor). An agent can only create `unconfirmed` and `open` nodes; that matches the user-only ruling rule.
  - Agent interface: `expnote map show <topic> --json` (nodes, edges, derived statuses) and `--format mermaid` (text); `expnote map node add/set` and `map edge add` with `--apply`; `expnote map check` flags nodes whose supporting heading no longer exists in the current version (reusing `annotation_index`-style heading lookup) and ruled nodes whose decision is superseded.
  - Rendering: server generates Mermaid text; a Topic page in the Web UI renders it with a vendored `mermaid.min.js` under `static/` (same way KaTeX is vendored, no build step), node click opens the supporting doc heading or decision. The same Mermaid text is in the export for Obsidian.
  - Seed: `map seed <topic>` creates ruling nodes from existing methodology decisions and question nodes from open agent questions, so the first map is not empty.

## 4. Workflow weight (question D)

Ordinary round with 2 reports, 1 summary, 6 user annotations (my count, from the CLI definitions; each mutating command has a dry-run default):

| Step | Calls | Flags per call |
|---|---|---|
| `round new` | 1 | `--title --apply` |
| `publish-report` x2 | 2 | `--round --slug --title --model --dispatcher --file --apply` (7) |
| `publish-summary` | 1 | `--round --title --model --dispatcher --file --apply` (6) |
| user annotates and clicks "complete" | 0 for the agent | |
| `inbox` | 1 | `--reader --round --json` |
| `reply` x6 | 6 | `--expected-version --body-file --model --status --apply` plus a temp body file each (5) |
| read doc sha for the rewrite (`round show`) | 1 | |
| `publish-summary` rewrite | 1 | 7 incl. `--expected-version` |
| `ack` | 1 | `--reader --ids --apply` |

About 14 calls, about 60 flags, 7 temporary files; double if the agent runs each dry-run first. Today: edit one file, run `git diff`.

Where it can be cut:
1. `reply`: default `--expected-version` from the annotation; default `--model` from `EXPNOTE_ACTOR`/env; inline `--body "..."`; `--status answered` default; one call for a batch: `reply --from replies.jsonl` (id, body, status).
2. `publish-*`: default `--dispatcher` and `--model` from env once; derive `--title` from the first heading; `--slug` from the file name.
3. `publish-summary` rewrite: take `--expected-version` implicitly when the agent just read it via `inbox` in the same session, or give `round show` the sha in the first line; or `--base-on-latest`.
4. `inbox --ack` (explicit opt-in, still no implicit advance) or have `reply` ack its own item.
5. Make `[[ANN-n]]` insertion automatic: `publish-summary` could append the generated "annotation -> section" table from the answered ids, so the agent does not hand-write tokens.
6. Terminal-only rounds (C1) need 1 to 2 calls, not documents.

The UI side is light (select, Enter, one "complete" click); the user has no need to open a terminal.

## 5. What I ran

Isolation: `EXPNOTE_CONFIG_HOME`, `EXPNOTE_DATA_HOME` and `HOME` pinned to `<scratch>/expnote-review/home`; vault created by the test helper `registered_vault` under `.../expnote-review/work*`. Python: `python` (the base python lacks pyyaml). Nothing was written in the expnote repo except this file, nor in `<private docs repo>` (its `git status` is unchanged). The example was copied to `.../expnote-review/example`.

- `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -m pytest tests/research/test_discussions.py tests/research/test_annotation_store.py tests/research/test_discuss_web.py -q -p no:cacheprovider --basetemp=<scratch>/pt` -> `21 passed in 13.18s`.
- Driver scripts in the scratchpad (`h.py` harness using `typer.testing.CliRunner` on `expnote.cli:app`, the same as the repo's tests):
  - `s1.py`/`s2.py`: 2 reports + 1 summary; two drafts created with the store API (the web handler's own calls) and published; draft inbox empty (0 items); published inbox returns anchor and verbatim body with `$x$` and Chinese; rewrite without `--expected-version` -> exit 5; rewrite -> inbox still lists both; reply with old sha -> 0; reply with new sha -> 5; `--require-current` -> 5; ack per reader; reader B still sees both; agent `status --set settled` -> 0.
  - `s4.py` to `s6.py`: import of the example folder (fails after 1 file), reports folder (fails), per-file imports, export and `diff -rq`, `cmp` of bytes.
  - `s7.py`: direct edit, `inbox`, `check`, `doctor`, stale-sha rewrite, versions, diff.
  - `c1.py`/`c2.py`: 5 parallel `publish-report` processes -> distinct 01..05.
  - `t1.py`: zero-document round, `approve` with empty annotation list (exit 3), `check` shows `DISCUSS_MISSING_SUMMARY`.
  - `t4.py`: draft stranded by rewrite. `t5.py`: `ask` with a nonexistent anchor, own question in own inbox, `--author-id user`.
  - `loc.py`: rough source-locatability test of rendered block text.
  - `search rewritten` found the discussion file (FTS); `discuss --help` lists the available commands (no show/find/feedback/close).

## 6. Not checked

- The Web UI was not driven in a browser: `annotator.js`, `discussions.js`, `diff-view.js` read only. The draft stranding in 1.1 and the banner behaviour in 1.4 are shown at store/handler level and by code reading of the JS, not by clicking.
- The HTTP handlers in `discuss_web.py` were not called; `test_gui_annotator.py` and the Node test `tests/research/js/annotator.mjs` were not run. Selection capture across table cells, formulas and IME input untested.
- `export-store` / `restore-store` round trip and `EXPORT_DIVERGED` recovery were not run (relied on passing tests only).
- `doctor` output was run but my parser failed on its JSON shape; I only confirmed `check` findings. Whether `doctor` shows the missing-summary WARN: not checked.
- The whole test suite and `ruff` were not run (instructed not to). Compatibility with the Python 3.12 or older intended by `pyproject`: not checked (ran on the available interpreter).
- Behaviour with a real multi-user machine, large rounds (the `inbox` implementation loads all annotation and reply rows per call, `annotation_store.py:676-704`), and the `next` ranking among other TODOs: not checked.
- The source-locatability figure (89 of 187) is an approximation with python-markdown, not the project's renderer or the browser's text stream.
- `~/.netrc` and credentials were not touched; no network calls were made.
