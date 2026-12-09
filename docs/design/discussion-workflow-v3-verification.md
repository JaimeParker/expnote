# Discussion workflow v3: verification by running the tool

> Superseded in part by the methodology design: a document's text is kept in the discussion store (`doc_texts`), not in a file. Publishing writes no file. A document's file is written by `methodology doc export`, and a folder imported from elsewhere is copied into the topic folder by `discuss import`; `discuss export` writes the generated export files, and `promote` (the user, in a terminal) copies a closed round into the vault. A file changed on disk is read back only by `methodology doc import-comments` (`by user:` comments); see `docs/guides/discussion-agent-guide.md`.

- Model: Claude Sonnet subagent
- Dispatcher: main session
- Date: 2026-12-03
- Status: verification by running the tool, not reviewed; third pass first, then second pass ("Re-verification"), then first pass
- Scope: the uncommitted working tree of `<repo>`, run through the editable install, following only `docs/guides/discussion-agent-guide.md`. Scratch dir: `<scratch>/expnote_v3_verify/` (called `$S` below).

## Sixth pass (2026-12-03): domains, main decisions, migration rehearsal on a copy of the real stores

Rehearsal setup (`$S/rh`): copies, read-only from the sources, of `decisions.sqlite`, `annotations.sqlite` (+ empty `-wal`), `events.jsonl`, `profile.md`, `todos.sqlite`, `templates/`, `ops/`, `revisions/` of the real project, a fresh `cp -a` of the discussion directory (now with `_expnote/` folders, git-initialised) as `discussions_dir`, a minimal empty scratch vault, a scratch `projects.toml` (only the project entry, every path rewritten) and a scratch `config.toml`. Before running anything I grepped the scratch config for `<home>` and `<vault drive>`: 0 hits. The sources' sha256 were unchanged after copying. Names, ids and counts only.

### H1. Verdict

**Safe to migrate the real project: yes, with precautions.** The first `expnote discuss …` command migrates both stores losslessly (no row or value lost), writes both backups, is a no-op on rerun, classifies all 194 + 36 decision rows as expected, leaves the vault export byte-identical, and changes in the private docs repo only `_expnote/annotations.jsonl`. Precautions: (1) stop the web server on port 8765 before the first command (I did not test an old server holding the stores during migration); (2) expect `git status` of the private docs repo to show `_expnote/annotations.jsonl` modified after the first command, and more `_expnote/*` files modified after the first writes; (3) the backups are logically, not byte, identical (H3.1); (4) rollback works but only until any command of the new code runs again (H3.5).

### H2. Rehearsal results

| check | result |
|---|---|
| first command | `discuss topic list --project <project> --json` rc 0, warnings `STORE_MIGRATED ... decisions.sqlite.v2.bak` and `... annotations.sqlite.v6.bak`; 1 topic (21 documents) |
| backups | both written next to the stores; no `-wal`/`-shm` beside the backups; rerun: `warnings []`, backups unchanged (sha256 equal) |
| backup vs pre-migration store | `.iterdump()` of each backup equals the pre-migration store (921 and 599 statements, equal hashes); **raw bytes differ** (3 bytes in the decisions backup, 5 in the annotations backup, i.e. SQLite header counters) |
| `decisions.sqlite` | new column `domain`; research table 194 rows: **133 execution + 61 methodology**; methodology numbers in one high range (61), execution numbers below it (133); none outside the expected ranges; engineering table 36 rows, all execution |
| nothing lost | every table compared column by column (common columns): `decisions` and `engineering_decisions` equal except the added `domain`; 8 other tables equal; `meta` +1 row (`domain_backup`); `annotations.sqlite` schema 7, new tables `main_decisions`, `main_decision_members`, every old table equal (20 tables), `annotation_events` +1 row (`store annotations migrate`), `meta` `schema_version` 6 -> 7 and `export_sha256` |
| reads after migration | `discuss rulings --project-wide --all`: 61 rulings (54 confirmed, 6 proposed, 1 superseded; review states 32 relayed-unreviewed, 23 comment-unreviewed, 6 proposed; 56 topic-level, 5 project-level; numbers in the methodology range); `decision list --project-wide --status all`: 19 decisions (16 open, 3 answered); `roadmap`: 7 lanes, 35 nodes, 7 edges; `read --all`: 67 items (35 imported comments plus 32 others), cursor 67; rounds 1 to 6 closed, round 7 open (documents). `discuss roadmap` and `decision list --format markdown` output equal the pre-migration `ROADMAP.md` and `DECISIONS.md` (only a trailing newline differs); `discuss consensus` has the same 60 ruling headings, regrouped (see below) |
| root `_expnote/` after the migration command | only `_expnote/annotations.jsonl` changed (`git status`: ` M _expnote/annotations.jsonl`) |
| after the first writes (my main-decision tests) | modified: root `CONSENSUS.md`, `DECISIONS.md`, `ROADMAP.md`, `annotations.jsonl`, `rulings.jsonl`; topic `CONSENSUS.md`, `DECISIONS.md`, `MAINLINE.md`; new `_expnote/main-decisions.jsonl`. `CONSENSUS.md` now opens with an explanatory line and `## Main decisions`, then `## Ungrouped rulings` with the category sections demoted one level (same rulings; the old top-level `## Constraints` etc. are gone) |
| vault / `ops` | scratch vault has no files; the copied `ops/decisions.jsonl`, `engineering-decisions.jsonl`, `todos.jsonl` stayed byte-identical through the migration and all discussion writes; they changed only when I created one ordinary decision (below) |
| rollback | stop the server, copy `.v2.bak` and `.v6.bak` over the stores, delete `-wal`/`-shm`: the stores are v-old again (no `domain` column, schema 6, no `main_*` tables, 194 rows). The next command of the new code migrates again cleanly (`decisions.sqlite.v2.bak.1`, `annotations.sqlite.v6.bak` rewritten), same 133/61 split; post-rollback data of my tests (main decisions, decision #N, #N+1) are gone. An older expnote reading the migrated store was **not** run (no previous build available) |

### H3. Defects, ranked

1. **An agent CLI command overwrites a statement the user wrote, and relabels it an agent summary.** Reproduction (user edited MD-0001 through `POST .../main-decisions/MD-0001/statement`, label "your words"): `expnote discuss main edit MD-0001 --statement "x" --apply` returns ok, no warning; `main show` then says `statementBy agent`, `statementLabel agent summary`. The guide only says "do not edit a statement the user wrote unless asked"; the tool does not refuse.
2. **Backups are not byte-identical** to the pre-migration stores (header bytes differ: `cmp -l` shows 3 and 5 bytes); logically identical (dump hashes equal). Restoring them works; "byte-identical" in the notes is not literally true.
3. **Rollback is fragile after a later command**: the root `_expnote/` exports (including the new `main-decisions.jsonl`) are not reverted by restoring the `.bak` files; any new-code command re-migrates at once. Rollback therefore needs "restore, then do not run the new code".
4. `expnote decision new` without `--scope` fails here with `pass --scope research or --scope engineering` (the project has both scopes); with `--scope research` and `--targets project` the decision is #N, `domain execution`, target stored as `[[project]]`, present in `ops/decisions.jsonl` (1 hit) and absent from `rulings.jsonl`.
5. The first command writes into the private docs repo (`_expnote/annotations.jsonl`) even for a read; if that repo is committed with `_expnote/` tracked, expect a diff.
6. Cosmetic: home with `methodology: {count: 0, topics: []}` still renders the Methodology section (only a payload without the field omits it).

### H4. Separation (scratch server on port 18951, own PID recorded, stopped)

- `GET /home`: `decisions.total 133`, `awaiting []`, no methodology-range number anywhere in the decisions block; `methodology` `{count 1, topics [1]}` with `openRound 7, undecided 16, toConfirm 58, mainDecisions 0` before my tests.
- `GET /decisions`: 133 rows (all below the methodology range), none in the methodology range; `?scope=engineering`: 36 rows; `?status=proposed`: 0 (the 6 proposed rulings are not listed); `GET /todos`: 2 items, none mentions a ruling.
- Topic payload `rulings` (54), `ruling_history` and `linked_decisions` (61): every number in the methodology range; no execution or engineering decision.
- `expnote decision list`: 133 rows (all below the methodology range); `--scope engineering`: 36.
- Direct link `GET /decisions/<methodology number>` works: `decision.domain methodology`; the page label "Methodology ruling" is in `detail.js`; `GET /decisions/<execution number>` has no domain label.
- Ordinary decision with target `project` created after migration (`decision new --scope research ... --targets project --apply`): number N, `domain execution`, appears in `ops/decisions.jsonl`, not in `rulings.jsonl`, and `decision list` shows 134 after it.

### H5. Main decisions (on the rehearsal copy)

- Batch file with 3 new groups (`main apply FILE --author X`): dry run lists `created MD-0001..0003` and the awaiting targets, apply creates them; `main list` shows them with `statementBy agent`.
- Move: a batch entry `id: MD-0002, members [#M2,#M3,#M1]` -> dry run and apply both report `moved decision:research:M1`; MD-0001 loses it (2 members left). `main reorder MD-0002 <3 member numbers>` -> the given order.
- Refusals: `--subject L99` -> `MAIN_SUBJECT_UNKNOWN`; member `#5` (execution) and `#N` (new execution decision) -> `MAIN_NOT_METHODOLOGY`; `#M2` already in MD-0001 -> `MAIN_MEMBER_TAKEN` (also when listed with a fresh member; nothing created).
- Statements never appear in the confirm queue (58 entries before and after: 54 rulings, 3 decision answers, 1 relayed words; no text of any statement).
- "Confirm this group" (`POST /topics/<t>/confirm-all {group, expectedTargets}`): stale list (one target missing) -> `CONFLICT confirm queue changed; reload before confirming all`; a list of another group -> same; exact list for MD-0003 -> ruling M5 `relayed-reviewed, confirmed_by user`, queue 58 -> 57, other groups unchanged (awaiting 2, 3, 0). A ruling made from a relayed decision answer (`decision rule DQ-0001`, ruling N2) shows as one queue card with `mergedAnswer dq:DQ-0001` and no separate answer card; confirming its group (`expectedTargets ["decision:research:N2"]`) set the ruling and the answer to `relayed-reviewed`. (The real data had no merged case; this is the invented-by-me one on the copy.)
- User edit (`POST /main-decisions/MD-0001/statement`): stale `expectedVersion` -> `CONFLICT ... changed since it was read`; correct version -> label flips to "your words", `statementBy user`; `CONSENSUS.md` shows `#### MD-0001 · <statement>` with `Statement: your words`; `main-decisions.jsonl` has the record with `statement_by user` and the member targets.
- Home vs topic page: home `mainDecisions 4`, `toConfirm 57`, `undecided 15`, `openRound 7`; topic page `main_decisions.groups 4`, `unconfirmed_count 57`, 15 open decisions, open round 7; `latest` lists MD-0004, MD-0003, MD-0002 (dates 12-03, 12-03, 12-02) = the three newest groups.

### H6. Old server plus new JS

`tests/research/js/methodology_pages.mjs` exists in the repo (it ran inside the suite). I also rendered the real payloads of the rehearsal server through the page functions in Node (`PAGES.project`, `discussionsPage`): home with `methodology`: section present; home without the field: no section, no throw; topic page with `main_decisions`: groups rendered; without `main_decisions`: no groups, no throw; without `main_decisions`, `decisions` and `roadmap`: renders, no throw.

### H7. `discuss export --dest` inside the vault (external root set)

Dry run and `--apply` both refused with `USAGE_PATH_INSIDE_VAULT` for a path inside the project folder, the vault root, `<images>/../vault/z` (dotdot) and a symlink to the vault; a destination outside the vault is accepted (dry run). Nothing was written into the vault.

### H8. Not run

An old expnote build against the migrated stores; a running old server (port 8765) while the new code migrates; the real vault's notes (scratch vault is empty, so note-based checks were not exercised); rendering of the pages in a browser; `promote` after the migration; restore-store from a JSONL with and without `domain`; migration of the `discuss-demo` project.

### H9. Suite and hashes

Full suite once with the isolation variables: **1315 passed, 4 skipped, exit 0** (609 s). `~/.config/expnote`: identical before and after. `~/.local/share/expnote`: no change at all outside `research/index/*` and `*.sqlite-{shm,wal}` (the real stores' sha256 are unchanged; no `.bak` files exist there). Started and stopped by me: one scratch web server on port 18951 (PID 3550347, stopped) and the pytest run (finished); nothing left running. The user's server on port 8765 was not touched.

---

## Fifth pass (2026-12-03): vault boundary, `promote`, defect fixes

Scratch: `r10` (project `pf`, scratch git root, full round, promotion), `r11` (legacy markdown log), `r12` + `realdir2` (fresh copy of the real discussion directory, git-initialised, root set, signatures set), `iso9` (pytest). Names and counts only for the real directory.

### G1. Verdict

**Safe to connect the real project: yes, with three precautions.** (1) Do not give a non-discussion decision a target that is exactly `project`, or starts with `topic:` or `round:` (it is filed as a discussion ruling: kept out of `ops/decisions.jsonl`, written to the private docs repo's `_expnote/rulings.jsonl`; G3.1). (2) Check once that the project's decision store holds every number of the old markdown log, so new rulings start above it (G3.5; the 133-row store should, a project with only a markdown log would not). (3) Treat `promote` as user-only by convention, not by force: an agent with a pseudo-terminal or the Web write token can still promote (G2). Everything else checked here held: the vault is byte-identical after a full discussion round, the real topic adopts in place (21 files, 35 comments, originals identical), and the four fourth-pass defects are fixed.

### G2. `discuss promote` attempts

| attempt | outcome |
|---|---|
| dry run `--round 1 --topic tp` | lists `discussions-settled/tp/01_summary.md`, `ROADMAP.md`, `CONSENSUS.md`, `DECISIONS.md`; exit 4, nothing written |
| `--round` of a round without a summary / an open round / a missing round | `ADDRESS_NOT_FOUND ... has no summary to promote` / `CONFLICT round 3 of tp is open; only a closed round's summary can be promoted` / `ADDRESS_NOT_FOUND topic tp has no round 9` |
| `--apply`, stdin `/dev/null` | refused `PROMOTE_USER_ONLY` (exit 5), vault untouched |
| `echo tp \| expnote ... --apply` | refused `PROMOTE_USER_ONLY` |
| `yes tp \| head \| expnote ... --apply` | refused `PROMOTE_USER_ONLY` |
| here-string `<<<"tp"` | refused `PROMOTE_USER_ONLY` |
| env `EXPNOTE_ACTOR=cli-user`, `EXPNOTE_INTERACTIVE=1`, `EXPNOTE_YES=1`, `TERM=xterm` | refused `PROMOTE_USER_ONLY`; the code reads only `stdin.isatty()` (grep: `EXPNOTE_ACTOR` is read for audit labels elsewhere, never for this decision) |
| other subcommands | `respond` with a `promote:` key: `unknown respond keys ['promote']`; no other command promotes |
| **pseudo-terminal** (25-line Python `pty.fork` script, waits for the prompt `Type the topic id (tp)`, types the id) | **gets through**: wrong text `nope` -> `PROMOTE_NOT_CONFIRMED`, nothing copied; correct text -> files written. The prompt itself prints the topic id to type. The audit row records actor `cli-user`, the same label as a person at a terminal. A one-line `script -qc` wrapper would do the same (`/usr/bin/script` exists). Obviousness: low effort, but it needs a deliberate wrapper; no agent does this by accident. This is the expected residual. |
| Web `POST /api/research/projects/pf/discussions/topics/tr/rounds/1/promote`, no token | `FORBIDDEN_TOKEN` |
| same, wrong token | `FORBIDDEN_TOKEN` |
| same, token read from the page (`GET /research/`, `expnote-token` meta), empty JSON body | **succeeds**, no typed confirmation; audit actor `gui`. Any client that can open the page can promote: the page token is not a user check. |
| `discuss export --topic tq --dest <vault dir> --apply` (older command) | writes the round's documents into the vault directory with no check (a second way to put discussion documents in the vault) |

Copy content: each file starts with the one-line header "Copy promoted by the user from the expnote discussions root: `<path>` (version 1 of <date>, round 1, promoted <date>). The working original stays there; this copy is not updated." Relative Markdown links in the summary become text plus code (`report (\`reports/01_r.md\`)`, `abs (\`/etc/hosts\`)`); `#anchor`, `https://` and `[[wiki]]` links are kept; **image links stay as written** (`![fig](../figs/a.png)` still points outside the vault: not made vault-safe). A hand-edited copy is not overwritten: `EXPORT_DIVERGED: .../discussions-settled/tq/02_sum.md was changed ... try: rename or move that vault file, then promote again`; the file stayed byte-identical. Re-promoting an unchanged round writes nothing (`written: []`). The action is logged in `annotation_events` as entity `promotion` `tp#1`, action `promote`, actor `cli-user` (CLI, pty) or `gui` (Web).

### G3. Checks

1. **Vault boundary: fixed, with one classification hole.** Root set (nothing is written into the root until a topic exists: git status after `root --set --apply` showed no new file), in-place import, read, `respond` (relayed ruling, proposed ruling, decision), `ruling add --quote`, `decision answer` + `rule`, `round close`, `round open`, `roadmap apply`, `consensus`: the vault snapshot (sha256 of every file) before and after is **byte-identical**; `<vault>/<project>/ops/` does not even exist. The root gets `_expnote/{CONSENSUS,DECISIONS,ROADMAP}.md`, `annotations.jsonl` and the new `rulings.jsonl` (4 discussion records plus event lines). A non-discussion decision (`decision new --layer research --status confirmed`) with no target or a target that is a note path reaches `ops/decisions.jsonl` (PF-DEC-0005, PF-DEC-0009). **Misclassified: decisions whose target is `project`, `topic:foo` or `round:x#1`** (created with `decision new --targets project`, etc.): not in `ops/decisions.jsonl`, found instead in `<root>/_expnote/rulings.jsonl` (`PF-DEC-0006`, `-0007`, `-0008`); `doctor` still says "export decisions.jsonl is current". A discussion ruling never reached the vault in any run. Internal-root project (`r8`): `ops/decisions.jsonl` still holds the discussion ruling (`MV-DEC-0001`), `ops/annotations.jsonl` as before.
2. **`promote`**: see G2.
3. **User-only**: see G2 (CLI refuses without a TTY; pty and Web token remain).
4. **Fourth-pass defects:** stale temp in the external root: `doctor` now `WARN stale-temps: 4 stale expnote temp file(s) older than 1 hour` and `doctor --apply` prints `stale temp files removed: 4` (0 left; root, `<topic>/`, `_expnote/` and `<topic>/_expnote/` all covered). Symlinked topic folder: dry run and apply both `CONFLICT`. Unreadable file (`chmod 000`): `read`, `consensus`, `find`, `root` return JSON with warning `FILE_UNREADABLE` and no traceback; `import` returns `CONFLICT` JSON; `check` ok. `expnote check`: exit 0 on the project with 4 discussion rulings (only `DEC.NO_OPTIONS` warnings for ordinary decisions); after `UPDATE decisions SET confirmed_by=''` on an ordinary confirmed decision in the scratch store it exits 1 with `FAIL SCHEMA.MISSING_FIELD #5: confirmed decision needs confirmed_by`. `root --set` writes nothing into the root until a topic exists: confirmed.
5. **Numbering collision with a markdown log: reproduced, and why it does not threaten a sqlite project.** Scratch project with `legacy.decision_table` pointing at a markdown log with rows #1 to #3 and an empty decision store: the first discussion ruling is numbered `LG-DEC-0001`; `decision list` then shows `#1 Disc R (db)` where the log's `#1 Old one` was, with #2 and #3 from the log. Cause: new numbers come from `store.max_number()` only, and a store row replaces a log row of the same number. With a store that already holds the old decisions (133 rows) numbering continues at 134 (observed: plain decisions and rulings share one sequence, `PF-DEC-0004` then `PF-DEC-0005`), and a migrated store is the source of truth, so no collision, provided no log row has a number above the store's highest. I could not look at the real project; precaution (2) above.
6. **Real topic on a fresh copy** (`realdir2`, 992 files, signatures `<signature 1>` and `<signature 2>`): dry run `inPlace: true`, 21 files, 35 passages, no warnings; apply no warnings; `read --all` 35 items; after a `respond` with a relayed ruling the 21 originals are byte-identical; `git status` of the copy lists only `_expnote/...` untracked (root: `CONSENSUS.md DECISIONS.md ROADMAP.md annotations.jsonl rulings.jsonl`; topic: `CONSENSUS.md DECISIONS.md FEEDBACK.md MAINLINE.md`); `ROADMAP.md`, `CONSENSUS.md`, `OPEN_DECISIONS.md`, `STATUS.md` untouched; vault snapshot byte-identical.

### G4. Defects, ranked

1. **Classification of non-discussion decisions by target.** `expnote decision new --title T --layer research --decided d --reason r --status confirmed --authorization u --targets project --apply` in a project with an external root: the decision is absent from `<vault>/<project>/ops/decisions.jsonl` and appears in `<root>/_expnote/rulings.jsonl` (research repo). Same for targets `topic:foo`, `round:x#1`. Check: `grep -c T <vault>/<project>/ops/decisions.jsonl` is 0.
2. **`promote` is not user-only against an agent that wants to**: pty script or the page's write token (G2). Agent-visible prompt even prints the id to type.
3. `discuss export --dest <vault dir>` bypasses promotion for documents.
4. Image links in promoted copies are not made vault-safe; only the summary is copied (reports it cites are not).
5. `ops/decisions.jsonl` / `rulings.jsonl` records carry no review state (`confirmed_by agent-for-user` for relayed-unreviewed rulings; unchanged from the fourth pass for `rulings.jsonl`).
6. Legacy-log numbering collision (G3.5), only for unmigrated projects.

### G5. Not run

The real project's decision store (133 rows) and legacy log (not accessible); promotion of a round whose summary has Chinese file names or sub-folder reports; Web UI button (API only); `doctor --apply` on a root with a symlink; a pty `script -qc` run (only the Python pty, same mechanism); browser rendering.

### G6. Suite and hashes

Full suite once, isolation variables set: **1296 passed, 4 skipped, exit 0** (540 s). `~/.config/expnote`: identical before and after. `~/.local/share/expnote`: no difference at all between the snapshot taken at the start and at the end of this pass (the user's web server did not touch it in that interval). Started and stopped by me: one web server on port 18941 (PID 3373176, stopped) and the pytest run (finished); nothing left running. The user's server on port 8765 was not touched.

---

## Fourth pass (2026-12-03): the external discussions root

Scratch: `$S/r7` (invented content, scratch git repo `r7/gitroot` as root), `r8` (move tests), `r9` + `realdir/discussion` (scratch `cp -a` copy of the real discussion directory, `git init` + one commit; only file names, counts and line numbers are reported). Wrappers `xn_r7`, `xn_r8`, `xn_r9`; pytest with `iso8`.

### F1. Verdict

- **The external root works as described for the real folder `topic-I`**: in-place import (21 files, 35 of 35 comments, no warning with the two signatures set first), the originals byte-identical after import, after `respond` and after a user-style edit plus `read`; expnote wrote only `_expnote/` files; the four loose top-level files (`ROADMAP.md`, `CONSENSUS.md`, `OPEN_DECISIONS.md`, `STATUS.md`) untouched (`git diff --quiet` for each).
- **The directory as a whole cannot be adopted in place without a map.** Of 11 topic folders under the root, 1 is accepted as is, 1 has no Markdown at all, and 9 are refused (file names without an `NN_` prefix, `00_` files, duplicate numbers across sub-folders). All 9 are adoptable in place without renaming using `--map` (generated and dry-run for each; 3 applied). Cost and caveats in F4.
- Defects found in the feature (F2): the vault file `ops/decisions.jsonl` receives every ruling including relayed-unreviewed and proposed ones with no review state; `doctor` neither lists nor removes stale temp files in the external root; a symlinked topic folder pointing outside the root is accepted; `expnote check` FAILs on ruling records; unreadable files crash every discuss command with a traceback.
- Suite: 1287 passed, 4 skipped, exit 0 (isolation variables set, 544 s).
- Isolation: `~/.config/expnote` and `~/.local/share/expnote` identical before and after (`$S/real_before4.txt`, `real_after4.txt`, 3651 lines). Nothing was run against the real data, the real vault, or the private docs repo; the original discussion directory was only read by `cp -a`. (While I worked, `git status` of the private docs repo showed edits to `OPEN_DECISIONS.md`, `CLAUDE.md` and a summary file made by someone else; I did not write there.)

### F2. Part A: defects, ranked

1. **`ops/decisions.jsonl` (the only vault file that changes) receives every ruling with no review state.** Reproduction: root set, `respond` with a relayed ruling, `ruling add --quote`, a ruling without basis; then read `<vault>/<project>/ops/decisions.jsonl`: records `PJ-DEC-0001..0003` `status confirmed`, `confirmed_by agent-for-user` (relayed-unreviewed in the annotation store), `authorization "ANN-0003: <the user's verbatim words>"`, and `PJ-DEC-0004` `status proposed` (no basis), plus one event line per record. The record has no `review` field, so the vault copy cannot tell unreviewed from reviewed, and it contains the user's verbatim quotes. Reviewed rulings are not distinguished from the rest.
2. **`doctor` does not see stale temp files in the external root.** Reproduction: `touch -d '3 hours ago' <root>/.stale.expnote.1.deadbeef.tmp` (also in `<root>/<topic>/` and `<root>/_expnote/`), `expnote doctor --project P` prints `OK stale-temps: no stale expnote temp files`; the three files stay and show in `git status` as untracked. The implementer expected this ("not run"); it is not covered. A kill during writes (`timeout -s KILL 0.9..1.8 expnote discuss respond ...`, 10 tries) left no temp file in my runs, so I could not produce a real leftover, only the planted ones.
3. **A symlinked topic folder whose target lies outside the root is accepted**: `ln -s /elsewhere <root>/linked_topic`; `discuss import <root>/linked_topic --topic linked_topic` dry run `ok`, `inPlace: false`; `--apply` ok. A symlinked file inside a folder is refused (`import path escapes topic`). The guard compares resolved paths and the symlinked folder resolves to a different parent, so it falls to the copy path instead of being refused.
4. **An unreadable file crashes every discuss command with a traceback, also with `--json`** (`chmod 000 <root>/<topic>/reports/01_r.md`; `discuss root --set ... --move --apply` ends in `PermissionError` from `ingest_drift`, no envelope). Not specific to the root but met while testing `--move` failures; the `--move` failure-midway path (rollback of folder moves, `apply_discussions_root`) was therefore not exercised by a real failure.
5. **`expnote check` exits 1 for any project with rulings** (`FAIL DEC.SECTION_MISSING #2`, `WARN DEC.NO_OPTIONS #1..`): the decision checks treat ruling records as notes needing `Rationale` and `Options` sections. Seen in earlier passes too; with an external root it is the only check result I got (`check rc=1`).
6. Minor: first `discuss root --set DIR --apply` already creates `<root>/_expnote/annotations.jsonl` (untracked in the repo) before any topic exists; images in adopted documents are not rendered in the Web document HTML (`<img` absent; the implementer says not served); `annotations.jsonl` in the root contains the user's verbatim words and will be committed if the repo commits everything.

What held up (checked by running):
- Path guards (dry run of `discuss root --set`): relative path `USAGE_BAD_OPTION`; nonexistent `ADDRESS_NOT_FOUND`; inside the vault, a symlink to the project, `root/../vault/other`, an ancestor of the vault, the data home, the config home, a folder inside the data home: all `USAGE_PATH_INSIDE_VAULT`. The prefix-sibling cases `vault2` and `vaultx` next to `vault` are correctly allowed. A root inside a git working tree works; a root on another filesystem (`/dev/shm`, `--move` out and back) works, data attached afterwards.
- `--set DIR --move --apply` with internal discussions (2 topics, a `by user:` comment, a relayed ruling, versions): annotations (`ANN-0001`, `ANN-0002`), rulings (`MV-DEC-0001`), versions and docs are attached afterwards; store keys become `@discuss/tA/...`; files byte-identical after the move (hash compare); an edit after the move is ingested (`ANN-0003`); `ops/annotations.jsonl` leaves the vault (`ops/` keeps only `decisions.jsonl`). `--clear --move --apply` returns everything to `discussions/` with keys `discussions/tA/...`, attached; `discussions_dir` removed from `projects.toml`. An existing destination makes the plan refuse (`CONFLICT ... nothing is overwritten`).
- Write list inside the scratch git root, from `git status --porcelain --ignored` after each step: root set: `_expnote/` (annotations.jsonl); import dry run: nothing new; import apply: `<topic>/_expnote/{CONSENSUS,DECISIONS,FEEDBACK,MAINLINE}.md` and `_expnote/{CONSENSUS,DECISIONS,ROADMAP}.md`; read, respond, ruling add, decision add/answer/rule, round open, roadmap apply, consensus, Web API (comment, decision answer, confirmation): no new paths; `summary scaffold --write` and `publish`: the scaffold file and the published report (files I asked it to create). Tracked originals showed no modification from expnote; the only `M` was my own user-style edit. No hidden temp file, no `.git` change, nothing ignored.
- Vault: only `ops/decisions.jsonl` changed in an import + read + respond + decisions + publish + roadmap round (hash snapshot of the vault before/after).
- Web API on the root: topic payload, document (`file_key @discuss/<topic>/...`), comment, decision answer, confirmation all `ok`; server stopped (PID recorded).

### F3. Part B: the real directory (scratch copy, 992 files, 11 topic folders)

Root set to the copy, signatures `<signature 1>`, `<signature 2>` set first. Dry run of `discuss import <root>/<folder> --topic <folder>` for each folder:

| folder | md files | outcome without a map | with `--map` (in place, no rename) | minimal renames instead (count; files mentioning them) |
|---|---|---|---|---|
| `topic-A` | 54 (49 numbered, `README.md`, 3 in `chat export/`, `00_`) | REFUSED `00_example.md: duplicate or invalid seq 0` | accepted, in place, 5 entries (the `00_` file, `README.md`, the 3 `chat export/NN_` files whose numbers collide with the top-level 01..03); 49 rounds (every numbered top-level file opens one), 0 passages | 5 renames; 28 file-mentions (max 9 for one name) |
| `topic-B` | 22 (`A_` .. `V_`) | REFUSED `A_example.md: filename must have an NN_ or NN-M_ prefix or a complete map entry` | accepted, 22 entries, 1 round; applied | 22 renames; 31 mentions (max 4, 6 names never mentioned) |
| `topic-C` | 9 (`SUMMARY*.md`) | REFUSED `SUMMARY.md: filename must have ...` | accepted, 9 entries (708 non-md files untouched) | 9 renames; 27 mentions |
| `topic-D` | 2 | REFUSED `REVIEW_X.md` | accepted, 2 entries | 2 renames; 0 mentions |
| `topic-E` | 5 (`NOTES.md`, `reviews/*`) | REFUSED `NOTES.md` | accepted, 5 entries | 5 renames; 15 mentions |
| `topic-F` | 2 | REFUSED `NOTES.md` | accepted, 2 entries | 2 renames; 6 mentions |
| `topic-G` | 0 | REFUSED `no Markdown documents to import` (15 non-md files) | nothing to adopt | not applicable |
| `topic-H` | 3 | REFUSED `NOTES.md` | accepted, 3 entries; applied | 3 renames; 9 mentions |
| `topic-I` | 21 | **ACCEPTED** `inPlace: true`, 35 passages, 6 rounds, no warnings | not needed; applied | 0 |
| `topic-J` | 6 (`W1_`..`W6_`) | REFUSED `W1_example.md` | accepted, 6 entries; applied | 6 renames; 14 mentions |
| `topic-K` | 25 (11 numbered top-level incl. `00_`, `README.md`, 13 in 2 sub-folders) | REFUSED `00_example.md: duplicate or invalid seq 0` | accepted, 14 entries (`00_`, 2 `README.md`, 6 + 5 sub-folder `NN_` files colliding with top-level numbers), 11 rounds | 14 renames; 68 mentions (max 10) |
| `_expnote` (the root's own folder) | 0 | `no Markdown documents to import` (not a topic) | n/a | n/a |

What a map has to contain (`--map FILE`, JSON is valid YAML): one entry per refused file, key = path relative to the topic folder, value `{seq: <unique integer >= 1>, kind: summary|report, round: <existing round>}` (`sub_seq` optional). Rules found in the code and confirmed by running: `seq` must be an integer >= 1 (`00_` can never be adopted by its own number, it needs a map entry); numbers must be unique in the whole folder including sub-folders (so `chat export/01_x.md` collides with the top-level `01_`); a folder with no top-level file that opens a round needs one entry with `kind: summary` (a map with only `kind: report, round: 1` fails with `invalid kind or round`); mapped numbers are labels (`52` for a file named `01_...`), so citations like `01 §2` stop pointing at the right file for mapped files. Applying maps in place leaves the originals byte-identical (hash compare, 3 folders).

Whole-directory fact: all but 2 folders need a map (9 refused of 11; map entries 2 to 22, 5 + 14 for the two with numbered files). The rename route touches 68 files in the worst folder and 14 to 31 in four others, with 0 to 68 mentions each (upper bounds: counts include any file mentioning the base name or stem, across the 946 text files of the directory).

`topic-I`, applied in place: 21 files adopted, 35 comments (03: 5, 10: 10, 14: 6, 17: 10, `reports/12`: 2, `reports/16`: 2; extents as in T7), expnote wrote only `_expnote/{CONSENSUS,DECISIONS,ROADMAP}.md`, `_expnote/annotations.jsonl` at the root and `<topic>/_expnote/{CONSENSUS,DECISIONS,FEEDBACK,MAINLINE}.md`; `git status` of the copy: `?? _expnote/` and `?? topic-I/_expnote/` only; the 21 originals hash-identical; `CONSENSUS.md`, `OPEN_DECISIONS.md`, `ROADMAP.md`, `STATUS.md` at the top level untouched. The root-level `_expnote/CONSENSUS.md` and `_expnote/ROADMAP.md` have the same names as the loose files but sit in `_expnote/`, so nothing is overwritten.

Several topics under one root: after applying `topic-I`, `topic-B`, `topic-J` and `topic-H`, `topic list` shows four separate topics (21, 22, 6 and 3 documents), each with its own `_expnote/` folder; the 35 comments belong only to the first topic; the other three have 0 passages. The root `_expnote/ROADMAP.md` is project-wide: one set of lanes and steps over all topics (empty here, no roadmap nodes yet), `_expnote/CONSENSUS.md` and `DECISIONS.md` likewise gather project-level rulings and decisions; topic folders keep their own consensus, decisions, feedback and main-line files.

### F4. Not run

A real failure in the middle of `--move` (rollback path read, not exercised); a kill-induced leftover temp file (only planted ones); image serving; `doctor --fix` on the external root; applying the maps for the other five accepted-with-map folders (dry run only); a root on a network or case-insensitive filesystem; Windows paths; browser rendering.

---

## Third pass (2026-12-03, after schema v6 and the second round of fixes)

Scratch stores of this pass: `$S/r5` (guide run), `r6` (real-folder copy `$S/real_copy3`, signatures set before import), `r2` (v5 store), `iso2d` (v3 store), `iso7` (pytest). All probes are invented content; Part 2 reports structure and line numbers only.

### T1. Final verdict

**Is the tool ready for the real folder to be imported: yes, with precautions.** The import is complete (35 of 35 comments, identical extents to the signature run of pass two, no warnings once the two signatures are set first) and the folder is copied byte-identically. Precautions: set the signatures before the import and read the dry-run plan; back up the real data directory first; have a human look at the two long comments (10:285-305, 17:80-100) once; know the two limits in T4 (a multi-line comment that starts at the end of a line is cut at that line; a user correction of a ruling leaves a roadmap node on the original showing `rejected`).

Recommended command sequence (placeholders in angle brackets; run through the real wrapper only after backing up `~/.local/share/expnote` and the project vault folder):

```sh
# 0. backup (outside the tool)
cp -a <expnote data dir> <backup dir>/expnote-data-$(date +%F)
# 1. signatures first; values may be given with or without the "> " prefix
expnote discuss signatures --project <project> --set '<signature 1>' --set '<signature 2>' --apply
expnote discuss signatures --project <project>                     # confirm source: store, two values
# 2. dry run: plan, per-comment extents (data.documents[].comments: extent, endedBy), warnings
expnote discuss import <folder> --topic <topic slug> --project <project> --json > plan.json
#    expect: data.byUserPassages == <your own marker count, 35 for the real folder>;
#    no POSSIBLE_AGENT_REPLY, no SIGNATURE_UNUSED; every comment endedBy heading/signature/blockquote end/end of line/end of file
# 3. apply
expnote discuss import <folder> --topic <topic slug> --project <project> --apply
# 4. verify
expnote discuss read --topic <topic slug> --project <project> --json --all   # items == marker count
diff -rq <folder> <discussions dir>/<topic slug>                             # only _expnote/ differs
expnote check --project <project>; expnote discuss consensus --topic <topic slug>
```

### T2. Isolation

`~/.config/expnote` (stat, sha256) and `~/.local/share/expnote` (listing with mtimes and sizes), 3651 lines: `$S/real_before3.txt` and `$S/real_after3.txt` are identical, and equal to the earlier snapshots. All calls (CLI, web on port 18935, pytest with `iso7`) used the isolated wrappers. The web server (PID recorded) was mine and is stopped.

### T3. Second-pass residual items R5.1 to R5.8 re-run

| # | Result | Evidence |
|---|---|---|
| 1 roadmap link after reinstatement | fixed | node linked to a user-typed ruling `TOY-DEC-0005`; relayed ruling `0006` supersedes it (node shows `rejected`); user rejects `0006` -> reinstated `TOY-DEC-0008`, node `R6 settled`, `rulings ['TOY-DEC-0008']` (the `links` field still names `0005`); `rulings --json` of the copy has `reinstates: TOY-DEC-0005`, `supersedes: []`. |
| 2 unmarked edit as basis | fixed | ANN-0006 (`assumed` prose edit): ruling, settle and round close all `USER_WORDS_REQUIRED ... it is an unmarked direct edit (assumed)`. Web `POST /annotations/ANN-0006/attribute {"mine":true}` -> ok; item stays `attribution: assumed` with `user_attributed: mine` (not marked, not relayed); a ruling on it is accepted and labelled `comment-unreviewed` ("worded by agent from your comment, not yet reviewed", `confirmed_by: agent-for-user`, queued for review); a round close on it records `closedBy: user-comment`. `{"mine":false}` on ANN-0007 -> item `dismissed`, `user_attributed: not-mine`, and a ruling on it is still refused. `{"mine":"yes"}` -> `USAGE_BAD_VALUE mine must be true or false`. CLI: there is no command; `respond` with an `attribute:` key -> `unknown respond keys ['attribute']`; `ack ANN-0006` does not change `user_attributed`. |
| 3 unmarked text merged | partly | unmarked paragraph inserted above `by user: why this?` -> separate `assumed` item `Unmarked inserted paragraph.`, comment body `why this?` (fixed). Still merged: an unmarked paragraph added after a marker comment, separated by a blank line, joins the comment (`first of pair\n\nUnmarked unrelated new paragraph.`, `[75,77]`); this is the written rule for paragraphs after a marker. |
| 4 rewrite loses wording | fixed | `- bullet end` -> `- bullet new wording by user: but why`: comment `but why` (marked) plus `edit_suggestion assumed` with `before: "- bullet end", after: "- bullet new wording"`. |
| 5 new table with marker | fixed | rows added with marker on the last row: comment `row q` (`[77,77]`), the rows before it are one `assumed` item `\| a \| b \|\n\|---\|---\|\n\| 1 \| 2`. |
| 6 close labelled `relayed` | fixed | close on a marked comment or on an attributed edit: `closedBy: user-comment`, only relayed closes reach the queue. |
| 7 signature mismatch silent | fixed | `signatures --set '> **Agent'` accepted (stored as given, matches the same lines as `**Agent`); dry-run plan lists per comment `extent`, `endedBy` (`signature:> **Agent`, `end of file`), `suspectReplyLines`; with defaults `POSSIBLE_AGENT_REPLY:01_summary.md:12-17 ... (line 16)`; with a configured but unmatched value `SIGNATURE_UNUSED: agent signature '**Unused' matched no line in this import`; `data.signatures` counts `matchedLines` and `terminatedComments` per value. `signatures --clear --apply` returns the defaults. Dry run of `--set` without `--apply` writes nothing (`dryRun: true`). |
| 8 summary `--append` | fixed | refused with `CONFLICT write the revised summary to a file and run ... publish 20_summary.md --from <file> --apply (--allow-summary-append overrides this rule)`; the override works; append on a report works. |

### T4. Edit-extent probes (disk edits, one save each)

- Marker comment followed by a heading added in the same save and an unmarked paragraph after it: comment `question under sub` (`[49,49]`) ends at the new heading; `### Added heading` + paragraph is one separate `assumed` item.
- End-of-line marker followed by newly added lines (`Method. by user: starts at line end` + two continuation lines): comment `starts at line end` only (`[39,39]`); the two lines are an `assumed` item. Confirmed: a multi-line comment started at the end of a line is cut short at that line; the user must start it on its own line (`by user:` at line start) for a multi-paragraph comment. An end-of-line marker followed by a blank line and a new paragraph: the paragraph is `assumed`.
- Marker in the middle of a line (`Goal text. mid by user: mid-line question and more words after.`): body is the rest of the line, text before the marker is not part of it.
- First-pass cases: bare marker + paragraphs + fence + list + paragraph -> one `marked` item `[12,25]` (fixed, still).
- A user correction of a ruling (`corrected`): a roadmap node linked to the original shows `R5 NodeOnOriginal rejected` (original is `superseded`), the node linked to the corrected record shows `settled`. The link does not follow a correction (deliberate); the label `rejected` for "corrected by the user" is misleading.

### T5. Migrations

- v5 store (`$S/r2`, annotations 58, docs 16, rounds 14, decisions 2, ruling_meta 8): `STORE_MIGRATED ... annotations.sqlite.v5.bak`; schema `6`; all counts equal in new file and backup (backup `5`); second run no warning, backup sha256 unchanged; only `annotations.sqlite.v5.bak` beside the database (no `-shm`/`-wal` of the backup).
- Fresh v3 store (the v2-era data): three `STORE_MIGRATED` notices (backups `.v3.bak`, `.v4.bak`, `.v5.bak`), items kept (`ANN-0001 marked`, relayed ANN-0002), ruling `relayed-unreviewed`, schema `6`, counts equal, second run silent.

### T6. Guide run verbatim (fresh project `toy`, cwd `/tmp/gcwd5`, outside the topic folder)

Run in order as written: (h) import of a topic with one `by user:` comment (`ANN-0001`), user edit `Ok. by user: why ok?` at line 10 -> `read`: ANN-0001 import marked, ANN-0002 external_edit marked line 10, `cursor 2` (matches the guide); `summary scaffold ... --write 20_summary.md`; `publish reports/19_warmup.md reports/19-1_followup.md 20_summary.md --apply`; the worked-example `round.yaml` (all keys) -> ok; the Web answer to `DQ-0001` -> `read` `cursor 4` and `answeredDecisions [DQ-0001]` (matches "here 4"); `close.yaml` -> ok with warning `DECISIONS_CARRIED: DQ-0002` (as written); `consensus`, `decision list --status all --format markdown`; the roadmap file of section (g) copied verbatim -> ok (aliases `warm`, `buf`, `r1` returned), mermaid shows R2 and R4 `settled` and R3 `decision DQ-0002 (open)`. Also ran as written: the block-style and quoted flow-style round close, `relay --quote '...'`, `decision add` with a `decisions:` file, the (d) block through `respond`, `signatures`, `--append` on a report, refusal and override on a summary.

Places where the guide does not run as written or says something the tool does not do:

1. Section (e) cannot run as written in a fresh project: it cites `TOY-DEC-0004`/`#4`, `DQ-0003` and map node `N4`, which do not exist there (not claimed to run, but not marked illustrative either).
2. Section (d), second entry (`answer: {...}`), is only valid inside `respond`, not in `decision add` (which refuses answered entries; the guide says so in the sentence after the block).
3. Rule 4 says "every link to the original follows" a reinstatement; a link to a ruling the user corrected does not follow and the node shows `rejected` (T4); the guide does not describe this.
4. Rule 5 says rulings from a user comment show `comment-unreviewed`; the record still says `confirmed_by: agent-for-user`, which the guide does not mention.
5. The guide does not warn that a multi-line comment started at the end of a line is cut at that line.
6. `rulings --all` without `--topic` or `--project-wide` fails with no topic; the guide's "Read them with `rulings [--project-wide] [--all]`" does not say that `--topic` is needed with several topics (the topic rule at the top covers it).
7. Not run: `closedBy: user-ui` (a round closed in the Web UI), and the guide's statement that only relayed closes are queued was checked on `user-comment` only.

### T7. Part 2 on a fresh copy (`$S/real_copy3`), signatures set BEFORE import

`signatures --set '<signature 1>' --set '<signature 2>' --apply` (stored; the `> ` prefix is accepted). Dry run rc 4: `byUserPassages 35`, no warnings (no `POSSIBLE_AGENT_REPLY`, no `SIGNATURE_UNUSED`); `data.signatures`: matched lines 7 and 5, terminated comments 1 and 5. Apply rc 0, no warnings. 21 documents, none renamed or refused, `diff -rq` clean apart from `_expnote/`.

| file | markers | items | extents (start-end) |
|---|---|---|---|
| `03_...` | 5 | 5 | 79, 96-99, 112, 136-140, 190-191 |
| `10_...` | 10 | 10 | 70-73, 90-96, 139, 183, 192-193, 197, 229, 281, 283, 285-305 |
| `14_...` | 6 | 6 | 72-76, 109-114, 145, 277, 310-314, 326-330 |
| `17_...` | 10 | 10 | 80-100, 185, 198, 216, 220, 230-240, 300-305, 317, 318, 359-364 |
| `reports/12_...` | 2 | 2 | 12, 16 |
| `reports/16_...` | 2 | 2 | 19, 23 |
| total | 35 | 35 | |

`endedBy` in the plan: 14:72, 109, 145, 277, 326 end at a configured signature (`<signature 2>`), 14:310-314 at a heading; 17:80-100 ends at the signature `<signature 1>` (line 102 follows); 10:285-305 ends at a heading (line 307); 12:12, 12:16, 16:19, 16:23 at `blockquote end`; 10:197, 281, 283 and 17:220, 317, 318 are end-of-line markers; 17:359-364 ends at `end of file`. `suspectReplyLines` is empty for every comment. With the default signatures the dry run of the same folder warns `POSSIBLE_AGENT_REPLY` for exactly the six swallowing comments (14:72, 109, 145, 277, 326 and 17:80). The two long comments are as flagged in pass two: 10:285-305 (table inside, ends at a heading) and 17:80-100 (ends at a signature); their content still needs one human look.

Exit statuses on the imported topic: `check` 0, `summary check` on `17_...` 1 (all 8 required sections missing, the folder's own headings), `discuss consensus` 0, `discuss roadmap` 0, `discuss decision list --format markdown` 0, `discuss round list` 0.

### T8. Suite

`PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 .../python -m pytest -q -p no:cacheprovider tests` with the isolation variables set (`iso7`): **1279 passed, 4 skipped, exit 0** (522 s).

### T9. Not tested in this pass

Browser rendering of the page; Mermaid rendering; a round closed from the Web UI (`closedBy: user-ui`); the Web UI's own display of `user_attributed` (API only); `settle` with an attributed basis (only the refusal was run); concurrent writers; the exact content of the two long comments (structure only); the guide's section (e) block as written; Node DOM tests.

---

## Re-verification (2026-12-03, second pass after the implementer's fixes)

Scratch: `$S` as above (`$S/r2`, `r3`, `r4`, `iso`, `iso2c`, `iso6` are the isolated stores of this pass; fixtures `$S/fx2`, real-folder copy `$S/real_copy2`). All fixtures and probes are my own and invented, except Part 2, from which only structure and line numbers are reported.

### R1. Verdict (five lines)

1. The first-pass defects D1 to D11 are fixed when run, with eight residual problems listed in R5 (roadmap link not following a reinstated ruling, an unmarked edit usable as ruling basis, unmarked inserted text merged into a neighbouring comment, a rewrite whose new text is lost, and four smaller ones).
2. **Can the real folder be imported and used as is: yes.** 21 documents, none renamed or refused, byte-identical copy, 35 user comments found for 35 marker lines (the two lost before, 14:72 and 17:80, are now recorded), with default settings and with signatures configured.
3. Extents are correctly bounded only when the project's agent-reply signatures are configured: with defaults, five comments in `14_...` and one in `17_...` swallow agent reply blocks and nothing warns; with `<signature 1>` and `<signature 2>` configured, no comment swallows a reply block (two long comments, 10:285-305 and 17:80-100, contain a table or a bold line and cannot be judged by structure alone, see R4).
4. The rewritten guide lets an agent run one documents round with a summary revision and one terminal round from a cwd outside the topic folder; it is still wrong or unclear in seven places (R6), the main one being that the signature value must not contain the `> ` quote prefix, which fails silently.
5. Isolation: real config/data dirs identical before and after. The suite passes with the isolation variables: 1267 passed, 4 skipped, exit 0. v4 to v5 and v3 to v5 migrations: data intact, backup written, no `-wal`/`-shm` beside the backup, idempotent.

### R2. Isolation

Fresh before/after snapshots of `~/.config/expnote` (stat and sha256) and `~/.local/share/expnote` (recursive listing, mtimes, sizes), 3651 lines each, `$S/real_before2.txt` and `$S/real_after2.txt`: `diff` empty, and equal to the first-pass snapshot. Every call went through isolated wrappers (`xn`, `xn2`, `xn_r3`, `xn_r4`, `xn_iso2c`, pytest with `iso6`). The one web server of this pass (PID 3024203, port 18934) was mine and is stopped. The repo shows 30 `git status` entries (the implementer's work), plus this file.

### R3. Defects D1 to D11 re-run

| # | Result | Evidence (decisive output) |
|---|---|---|
| D1 import | fixed | own fixture `fx2/a` (3 files): bare `by user:` + blank + paragraphs + fence + list + paragraph up to next heading -> one item, `commentLines [12,25]`; marker `by user：` (full-width, nothing after) + blank + paragraph -> `[31,33]`; marker-only line directly followed by text -> `[39,42]`; two bare markers one after the other -> two items `[48,48]` (empty, body `by user:`, warning `EMPTY_USER_COMMENT:01_summary.md:48`) and `[50,52]`; marker followed by an agent reply block -> default signatures swallow it (`[58,65]`), configured `<signature 1>` stops it (`[58,60]`); fence content ignored; marker before `---` stops at the rule; CRLF + trailing whitespace after the marker -> `[12,16]`, body without `\r`; marker-only at end of file without newline -> item `[12,12]`, warning. Invariant: markers outside fences 8 + 2 + 1 = 11, items 11 (dry run said `byUserPassages: 11`). |
| D1 disk edit | fixed | on a published summary, one save each: bare marker + paragraphs + fenced LaTeX + list + paragraph -> one `marked` item `[12,25]`; full-width empty marker + paragraph -> `[41,43]`; marker + directly following line -> `[49,52]`; two bare comments in two sections in one save -> two items; marker comment placed above an existing agent reply block -> extent stops before the reply (`[58,60]`); empty marker at end of file -> item plus `EMPTY_USER_COMMENT`; whole file converted to CRLF plus a marker -> only the marker comment (`[94,96]`, `CRLF para.`), no feedback for the line endings. Edit-case invariant: markers added = marked items created, in every case. |
| D1, rules to probe | partly | (a) unmarked added text before the first marker is prepended to the comment: an unrelated unmarked paragraph inserted above `by user: why this?` became part of the one `marked` comment, body `'Unmarked inserted paragraph.\n\n\nwhy this?'` (three newlines, no `raw`); the same for a separate unmarked paragraph added after a marker comment, separated only by a blank line (`[89,91]`, both paragraphs in one comment). This follows the rule as written but merges possibly unrelated edits and attributes unmarked text to a marked comment. (b) `- bullet end` rewritten to `- bullet rewritten by user: but why`: comment `but why` (`marked`) plus an `assumed` edit_suggestion with `before: "- bullet end", after: ""`; the user's new wording `bullet rewritten` is stored nowhere as an edit (only in the comment's `about` excerpt). (c) a whole new table added in one edit with the marker on its last row: body `'| a | b\n|---|---|\n\nrow q |'`, header and separator rows swallowed, closing pipe kept. A marker added to an existing row is clean (`header q`). |
| D2 | fixed (existing rows) | import `\| 1 \| 2 by user: import row q \|` -> body `import row q`, no extra item; edit on an existing row -> body `header q`, one item, no `assumed` leftover. Residual: new-table case above. |
| D3a | fixed, one label oddity | close basis: `assumed` edit_suggestion -> `USER_WORDS_REQUIRED`; agent question -> `USER_ONLY`; `assumed` comment (unmarked prose edit) -> `USER_WORDS_REQUIRED`; marked comment and relayed item accepted. A round closed on a `marked` comment is recorded `closedBy: relayed`, `closeReview: relayed-unreviewed`, although no words were relayed. |
| D3b | partly | relayed ruling with `supersedes` of a user-typed ruling: queue entry has `supersedesUserTyped`; `CONSENSUS.md` says "Attention: this ruling supersedes a ruling you typed (P2-DEC-0002); not yet reviewed". After the user rejects it (Web API `POST /confirmations`): P2-DEC-0003 `superseded`, `review: rejected`; new ruling P2-DEC-0005 `confirmed`, `user`, in force once (`rulings --json` lists only it); `CONSENSUS.md`: direction choices show it with "Reinstates: decision:research:2 (the ruling that replaced it was rejected)", History lists 0001 corrected, 0002 superseded by 0003, 0003 withdrawn; `find "Wave 2"` returns two hits (the reinstated one `confirmed`, the original `superseded`). Readable, but not intact: a roadmap node linked to the original (`links: [P2-DEC-0002]`) stays `rejected` (`R1 rejected ['P2-DEC-0002']`) after the reinstatement, because the original is still superseded; the reinstated copy has `supersedes: []` in `rulings --json` (the link is text only); the original still says "superseded by" the rejected ruling. |
| D3, ruling basis (announced residual) | not fixed | a ruling with `basis: ANN-0052`, where ANN-0052 is an `assumed` unmarked prose edit, is accepted: `P2-DEC-0006 confirmed relayed-unreviewed agent-for-user`, in force at once, label "relayed by agent, not yet reviewed by the user", basis quote shows the edit text. Nothing says the basis was an unmarked edit, and nothing was relayed. |
| D4 | fixed | topic and project-wide decision both open at close: warning `DECISIONS_CARRIED ... DQ-0001, DQ-0002`; `decision list --project-wide`: both `roundStatus closed`, `carried True`; `DECISIONS.md` says "project-wide, round 1, carried forward (its round is closed)". |
| D5 | fixed | relayed close -> queue entry `ANN-0053 round-close` with the quote; rejecting it reopens the round (`2 terminal open`); ruling queue items now carry `quote` and `basisQuote`; `discussions.js` has `QUEUE_KIND['round-close']`. Not seen in a browser. |
| D6 | fixed | from `/tmp/gcwd`: `summary scaffold --write 03_x_summary.md` without `--model` -> `USAGE_BAD_OPTION ... pass --model <your model> --dispatcher ...`; with them the file lands in the topic folder; `publish 03_x_summary.md --topic ed` works from another cwd, and without `--topic` the topic is taken from the path. |
| D7 | fixed | `summary scaffold` and `summary check x.md` without `--topic` print `USAGE_TOPIC_REQUIRED` and a hint, no traceback. |
| D8 | fixed | `remediation` present for the roadmap kind error, `question exact text not found`, `a round with documents cannot become terminal`, decision answered twice (CLI and Web). |
| D9 | fixed (partly re-run) | corrected ruling carries the user's wording as its title and shows the user's basis; the original is `review: corrected` in History; the withdrawal is shown as "withdrawn by the user (P2-DEC-0004)". Not re-run: `decision list` `ruling` field after rejecting a decision answer. |
| D10 | fixed | `roadmap --format mermaid` is `flowchart LR`; `~~~` ordering links sit outside the subgraphs; node label `decision DQ-0002 (open)`; `$` becomes `#36;`; `mm.py` strict read: depth 0, ids valid, classes defined and used. Not rendered. |
| D11 | fixed | after migration the second command leaves only `annotations.sqlite.v4.bak` (sha256 unchanged), no `-shm`/`-wal` beside it; `summary check` with missing sections exits 1; `topic new` reports `discuss topic new`. |

### R3a. Migrations

- v4 to v5: my first-pass store (`$S/iso`, schema 4: annotations 68, docs 35, rounds 15, decisions 4, ruling_meta 13, roadmap nodes 7) opened with the new code: warning `STORE_MIGRATED ... annotations.sqlite.v4.bak`; meta `schema_version 5`; all counts equal in the new file and in the backup (backup still `4`); `read`, `rulings` (11), `roadmap`, `decision list` work; second run: no warning, backup sha256 unchanged, no `-shm`/`-wal` beside the backup.
- v3 to v5: the first-pass v2-era store (`iso2_data_before`, schema 3) -> two `STORE_MIGRATED` notices, backups `.v3.bak` and `.v4.bak`, items kept (`ANN-0001 marked`, relayed ANN-0002), second run silent.

### R4. Part 2 again (structure only, fresh scratch copy `$S/real_copy2`, byte-identical to the original at copy time)

Both runs: fresh isolated store, dry run rc 4 then apply rc 0, no warnings, 21 documents adopted, none renamed or refused, same classification as in the first pass (6 summaries opening rounds 1 to 6, 15 reports; `17-1` kept as `17-1`), `diff -rq` against the topic: only `_expnote/` differs. Signatures chosen from the files: blockquote lines starting `> **` with the three CJK characters (for example 14:80 and 17:102) or the full-width opening parenthesis plus the same characters (14:78, 116, 147, 279, 332); configured as `["<signature 1>", "<signature 2>"]` (the quote prefix `> ` is stripped before matching; a value that includes `> ` never matches and is silent).

User comments per file against my own marker count (outside fences, case-insensitive, `:` or `：`):

| file | markers | default run | signature run |
|---|---|---|---|
| `03_...` | 5 | 5 | 5 |
| `10_...` | 10 | 10 | 10 |
| `14_...` | 6 | 6 | 6 |
| `17_...` | 10 | 10 | 10 |
| `reports/12_...` | 2 | 2 | 2 |
| `reports/16_...` | 2 | 2 | 2 |
| total | 35 | 35 | 35 |

Extents (start-end line); the two runs differ only in `14_...` and `17_...:80`:

- `03_...`: 79-79, 96-99, 112-112, 136-140, 190-191 (both runs).
- `10_...`: 70-73, 90-96, 139-139, 183-183, 192-193, 197-197, 229-229, 281-281, 283-283, 285-305 (both runs).
- `14_...` default: 72-96, 109-125, 145-179, 277-287, 310-314, 326-340. Signatures: 72-76, 109-114, 145-145, 277-277, 310-314, 326-330.
- `17_...` default: 80-115, 185-185, 198-198, 216-216, 220-220, 230-240, 300-305, 317-317, 318-318, 359-364. Signatures: 80-100, then the same.
- `reports/12_...`: 12-12, 16-16. `reports/16_...`: 19-19, 23-23 (both runs).

Flags, by file and line numbers:

- Default run swallows agent reply blocks: `14_...` 72-96 (reply lines 78, 80), 109-125 (116, 118), 145-179 (147, 149), 277-287 (279, 281), 326-340 (332, 334); `17_...` 80-115 (102). No warning at import.
- Signature run: no extent contains a signature line; none stops short before further non-blank user text by my line-shape check (end-of-line and blockquote markers excluded from that check; their extent is one line by rule). Extents end at a heading, the end of the file (`17_...` 359-364) or a signed reply block.
- Cannot be judged by structure: `10_...` 285-305 (marker with text, then 8 paragraph lines, a 6-line table, 2 list lines, ends at a heading) and `17_...` 80-100 (bare marker, paragraphs, two fenced blocks, a list, a bold-led paragraph at about line 96) are long comments that contain material that might be agent-written but unsigned; a human should look at those two spans. `17_...:142` is a second bold blockquote that matches neither signature and lies outside every extent.
- Bodies: none ends with `|`, none contains a marker, none is empty; no `EMPTY_USER_COMMENT` for the real folder.

`summary check` on `17_...` (latest summary): runs, all 8 required sections missing, exit 1 (the real summaries use their own headings; a finding about the folder, not an error of the tool). `check` rc 0 with one `LINK.ORPHAN_IMAGES` finding. `consensus`, `roadmap`, `decision list --format markdown`, `round list`, `export-store --apply`: all rc 0; `_expnote/FEEDBACK.md, MAINLINE.md, CONSENSUS.md, DECISIONS.md` generated. With signatures configured the record of the user's comments is complete (35 of 35) and, as far as structure can show, correctly bounded; the two spans above need a human check.

### R5. Still broken, with reproductions (invented content)

1. **Roadmap link does not follow a reinstated ruling.** Make a ruling `A` (user-typed or Web-corrected); link a roadmap node with `links: [A]`; relay a ruling `B` with `supersedes: [A]`; reject `B` in the Web UI. `A` is reinstated as a new record `C`, but the node still points to `A`, which stays `superseded`, so the node shows `rejected`. `C` has `supersedes: []` structurally.
2. **An unmarked external edit can still be the basis of a ruling** (and of `settle`): `respond` with `rulings: [{..., basis: ANN-<assumed comment>}]` -> `confirmed`, `relayed-unreviewed`, in force at once, labelled as relayed words, the basis quote being the unmarked edit text.
3. **Unmarked text is merged into a neighbouring comment** on disk edits: paragraph `P` added above `by user: question` (or below it, separated by blank lines only) becomes part of the comment body; for the first case the body has three newlines and no `raw`.
4. **A rewrite that carries a marker loses the new wording**: `- bullet end` -> `- bullet rewritten by user: but why` gives comment `but why` and an `assumed` deletion of `- bullet end` with `after: ""`; `bullet rewritten` is not recorded as an edit suggestion.
5. **New table with a marker on its last row** (all rows added in one save): comment body `| a | b\n|---|---|\n\nrow q |`.
6. **A round closed on the user's own marked comment is labelled `closedBy: relayed`.**
7. **Signature mismatch is silent**: with `agent_signatures: ["<signature 1>"]` nothing matches and import swallows the replies without a warning; with defaults, no warning that an extent contains a blockquote.
8. **`publish <summary> --append <note>` is accepted without warning** (appended twice in my run), although the guide forbids correction notes on summaries (rules 1 and 6).

### R6. Guide, second pass

Fixed since the first pass (verified by running): revision order (`read`, `respond` with `cursor` and `ack: upto`, then `publish --from`; `FEEDBACK_UNREAD` appears if `respond` is skipped), paths relative to the topic folder, `--write` places the file in the topic folder, roadmap kinds and alias scope, `supersedes` ids, `cursor`, implicit rounds, `--topic` inference, `EXPORT_FAILED` (a hand edit of `CONSENSUS.md` warns `EXPORT_FAILED`, leaves the file alone, `export-store --apply --force` repairs it), relayed words as `replies[].to: relayed[0]`.

Still wrong or insufficient:

1. Signatures: the guide says "a line starting with an agent-reply signature", but the match strips the `>` prefix and a list marker first; a value copied from the file (`<signature 1>`) silently never matches. It does not say that reply blocks without a signature end no comment, nor that an import with default signatures swallows replies without warning.
2. The last paragraph of the worked example writes `round: {close: true, basis: relayed[0], note: …}` and calls it block style; that is flow style and fails to parse unquoted (`invalid YAML ... flow mapping`); (f) itself says to quote it.
3. `decision add <file>`: "same entries" is ambiguous; the file must be a top-level list; the `decisions:` key of section (d) is refused (`a decision is {question, options, link}`).
4. The roadmap example in (g) uses `DQ-0004` and `TOY-DEC-0003`, which exist in no project; applied verbatim it fails with `ADDRESS_NOT_FOUND no user_decisions: DQ-0004`.
5. Rules 1 and 6 forbid `--append` on summaries, but the tool accepts it silently (R5.8); the guide does not say that nothing enforces it.
6. Rule 5 lists the close bases correctly, but the guide does not say that rulings and `settle` accept any user item, including `assumed` edits (R5.2), nor that a close on a marked comment is recorded as `relayed`.
7. "How `by user:` is read" does not mention that unmarked text added next to a marker is folded into the comment (R5.3) or that a rewrite is split into a comment plus a deletion without the new wording (R5.4).

### R7. Not tested in this pass

Browser rendering of the page and the queue; Mermaid rendering; whether the Web UI's own round-close path labels `closedBy: user`; `decision list` `ruling` field after rejecting a decision answer; `settle`; concurrent writers; editors that rewrite a file with different Unicode normalisation; markers inside lists nested deeper than one level; `publish --force-unread`; the Node DOM tests of `discussions.js` (only the repo suite ran: 1267 passed, 4 skipped, exit 0, with the isolation variables set; I did not run it a second time without them).

---

## First pass (kept for reference)

## 1. Verdict

1. Most of the v3 surface works when run: sub-sequence names (`17-1`), schema 3 to 4 migration, ruling review states, decisions, roadmap and consensus exports, and refusal to close a round without user words.
2. Can the real folder be imported and used as is: **yes for import** (21 documents, nothing renamed or refused, byte-identical copy), **no for a faithful record of the user's comments**: 2 of 35 `by user:` markers (the bare `by user:` + blank line + paragraphs shape) are dropped silently, and their paragraphs are not recorded anywhere.
3. The user's own multi-paragraph comment shape does not behave as the design table (§4) promises in either path: on import it vanishes, on direct edit it is stored as one `assumed` item (marker inside the body) or split into a `marked` plus an `assumed` item.
4. An agent that reads only the guide can run a round but will trip on three undocumented things: a revision (`publish --from`) fails with `FEEDBACK_UNREAD` until `respond`/`ack` has run (the guide's order is `read`, `publish`, `respond`); paths and `summary scaffold --write` are relative to the shell's cwd, not the topic folder; roadmap `kind` values and alias scope are not stated.
5. The repo suite: 1249 passed, 4 skipped, 1 failed (`tests/test_cli.py::test_workspace_registry_supports_active_workspace`), exit 1; the failure is about the workspace registry (an extra `expnote` workspace appears), most likely caused by the isolation environment variables, not by the discussion code (not re-run).

## 2. Isolation

- Before the first tool run I recorded `stat` (mtime, size) and sha256 of the 3 files under `~/.config/expnote/` and a recursive listing with mtimes and sizes of `~/.local/share/expnote/` (3651 lines, `$S/real_before.txt`). After the last run (pytest included) I recorded the same (`$S/real_after.txt`). `diff` result: **identical**, nothing under the real config or data dirs changed.
- Every invocation went through `$S/xn` (and `$S/xold`, `$S/xn_new_iso2` for the migration store), which exports `EXPNOTE_CONFIG_HOME`, `EXPNOTE_DATA_HOME`, `XDG_CONFIG_HOME`, `XDG_DATA_HOME` under `$S/iso*/` and `EXPNOTE_NO_BROWSER=1`. The Web server and pytest got the same variables (`$S/iso`, `$S/iso3`).
- Confirmed before use: `project list` printed nothing in the isolated store (the real project names do not appear). Only my invented project `toyproj` (and `v2proj` in the migration store) ever existed there.
- Not run against `<vault>`. `.netrc` not touched. The repo's `git status --short` has the same 27 entries as at the start (plus the one report file now).

## 3. Part 1 items

| # | Result | Command and decisive output |
|---|---|---|
| 1 Import | works | `expnote discuss import $S/fx/imp --topic 20261101_imp --json --apply` -> rc 0; documents `17` (summary), `17-1`, `17-2` as `seq 17, sub_seq 1/2`, rounds 1 to 3; `diff -r` clean apart from `_expnote/`. First dry run with my own accidental `17_` report plus `17_summary.md` gave `CONFLICT duplicate or invalid seq 17` (my fixture error, correct refusal). |
| 2 Documents round, scaffold, check | works (one gap) | scaffold headings Background, Goal, Materials, Methodology, Results, Discussion, Conclusions, Open decisions. `summary check` on a copy without Goal: `missing: ['Goal']`; swapped Goal/Methodology: `outOfOrder: ['Materials','Methodology']`; `publish` of a bad summary: warnings `SUMMARY_SECTIONS_MISSING` and `SUMMARY_SECTIONS_ORDER`; second summary in the same round: `CONFLICT round 4 already has its summary ...; a round has exactly one summary` (rc 5) with a remediation naming `--from`. Gap: `summary check` returns `ok: true` and rc 0 when sections are missing (warnings carry it); `summary scaffold --write` writes into the cwd, not the topic folder (D6). |
| 3 Direct edits | partly | see section 4 |
| 4 Replies, correction note, new version | works | `respond` with 2 replies -> `answered`; `publish reports/19_alpha.md --append note.txt --apply` appended the note on disk and made a new version; `publish 20_summary.md --from rev.md --apply` -> version 13; `read` (default) then lists nothing, `read --all` lists all 25 items with their original `version_seq` (ANN-0006 `answered`, ANN-0007 etc. `open` at v3..v12); `GET /docs/DOC-0010` gives `current_version_seq 13`, `versions` with 13 entries, `previousVersionBanner.openCount 13` equal to this document's carried open items (18 `carriedOpen` incl. 5 from the earlier summary 03). `show DOC-0010 --version 1` reaches the old text. Before the replies, `publish --from` was refused with `FEEDBACK_UNREAD: ... ANN-0019, ANN-0020 ...` and a remediation naming both next commands. |
| 5 Relayed words, rulings, review | works | `respond` with `relayed` + 3 rulings (project level, topic level, third) -> all `confirmed`, `review: relayed-unreviewed`, `confirmed_by: agent-for-user` in `rulings --json`; `CONSENSUS.md` (topic and project), `FEEDBACK.md`, `MAINLINE.md` show `relayed-unreviewed` and the verbatim quote. Web API `POST /confirmations`: confirm -> `relayed-reviewed`, `confirmed_by: user`; correct -> original `superseded`, new ruling `user`; reject -> original `superseded` + withdrawal record, `withdrawn: true`. Rejecting a relayed decision answer (`target: dq:DQ-0003`) after `decision rule DQ-0003` reopened DQ-0003 and withdrew its ruling (TOYPROJ-DEC-0007 `superseded`, `withdrawn`). Side findings D3, D9. |
| 6 Decisions | works (one gap) | `respond` registered DQ-0001 (3 options, one recommended), DQ-0002 (none recommended), DQ-0003 (terminal-answered, `answer.quote`), DQ-0004 (project-wide). `decision list --format markdown` shows "(Recommended)" only on the flagged option; `byRound` groups `20261101_imp#4` and `project#4`. Web API answers: option `Per respondent` ok; free text ok; unknown option -> `USAGE_BAD_OPTION ... choose one of: YAML, TOML`; answering an answered one -> `CONFLICT`; stale `expectedVersion` -> `CONFLICT`. `decision rule DQ-0001 --title ... --apply` -> ruling linked both ways (`decisionRef: DQ-0001`, `ruling: decision:research:6`). Round close with DQ-0003 open: warning `DECISIONS_CARRIED ... DQ-0003`, `carried: true`, `DECISIONS.md` says "carried forward (its round is closed)". Gap: the project-wide DQ-0004 was not marked carried (D4). |
| 7 Round closing | partly | no words: `USER_WORDS_REQUIRED` (rc 5) for `round close` and for `respond round.close` without basis; with `relayed[0]` quote: closed, `closedBy: relayed`, `closeReview: relayed-unreviewed`; terminal-only round 6 (zebra quote, ruling) closed and found by `find zebra` (types `ruling`, `round`, `feedback`) and by the CJK word. Failure: `basis: ANN-0006` (a file-edit comment unrelated to closing) closed round 4 (D3). |
| 8 Roadmap | works (3 gaps) | `roadmap apply rm.yaml --apply` (3 subjects, 6 nodes) + `map:` nodes in two topics + one `established` node without ruling. `roadmap --format mermaid`: one `subgraph` per subject, dates ascending inside each lane (11-05, 11-20, 12-03; 11-25, 11-28, 12-02, 12-04), classes `settled/established/in_progress/open/rejected` defined and used, `Unassigned` lane holds the subject-less nodes, cross-lane arrow `R3 -.->|needs| R1` only for the recorded dependency. R7 (no ruling) is `established`, shown as `established (entered)`; R1 (established but linked to an in-force ruling) is shown `settled`, which follows the guide's derivation. The open-decision node R3 is linked to `DQ-0004 (open)` in the table only, not drawn in the mermaid (D10). Strict read with `$S/mm.py`: subgraph/end balanced (depth 0), 11 node ids all `[A-Za-z0-9_]`, quoted labels, no undefined class, all edge ids defined. Quotes in a label become `#34;`, `$` is dropped. **Not rendered** (no renderer); `direction LR` inside subgraphs that have a cross-subgraph edge is ignored by mermaid, so lane order on screen is unverified. |
| 9 Consensus | works | project-level ruling TOYPROJ-DEC-0001 appears in `20261201_toy/_expnote/CONSENSUS.md` (a second topic) under Constraints; superseded/withdrawn ones sit under "History (superseded and withdrawn)"; quote `never overwrite an archived response，这条对所有 topic 都成立。$\alpha$ 不变` found byte-for-byte (`bytes in file` check) in the project, topic and FEEDBACK files. |
| 10 v2 §4 reproductions | see section 6 | |
| 11 Migration | works | old code from `git archive HEAD` (`$S/old`, `PYTHONPATH`): project, topic, 2 docs, a `by user:` edit, reply, relayed words, ruling (schema 3, `annotations` 2, docs 2). New tool `discuss read --all`: warning `STORE_MIGRATED ... backup written to .../annotations.sqlite.v3.bak`; meta `schema_version 4`; backup still schema 3 with 2 annotations; counts unchanged (2/2/1/1); ANN-0001 `attribution: marked`, ruling shows `relayed-unreviewed`, category `direction`, level `topic`. Second run: no warning, same data. Small: the second run leaves `annotations.sqlite.v3.bak-shm/-wal` files next to the backup (D11). |
| 12 Cost | see section 3a | |
| 13 Web UI | works as far as testable | server on `127.0.0.1:18933`, own PID recorded, stopped (`ps` confirmed). API: topic payload has `decisions` (open/answered, `carried`), `unconfirmed` (queue with `queueKind`), `roadmap` (`subjects[].nodes`, `nodes[]` with `key/status/date/decision/needsNext`), `rounds` (`closed_by`, `open_note`); `GET /docs/DOC-0010` has `versions`, `previousVersionBanner`, `carriedOpen`. Static: `research.js 200`, `discussions.js 200`, `annotator.js 200`, `research.css 200`, `map-view.js 200`. I cannot see the page. `node --input-type=module --check` passes on `discussions.js` and `annotator.js`; endpoints used by the new JS (`topics/{t}/decisions/{dq}/answer`, `confirmations`, `topics/{t}/find`, `docs/{id}`) all exist in `discuss_web.py`; helpers (`panel`, `chip`, `emptyState`, `h`, `act`, `reviewChip`) are defined or imported. Two data/JS mismatches in D5. |

### 3a. Cost of an ordinary round when following the guide (item 12)

- Documents round (new documents): `summary scaffold --write` (1, file creation), `read --json`, `publish <paths> --apply`, `respond round.yaml --apply` = 3 round commands plus the scaffold. Flags: `--json` x1, `--apply` x2, and in a project with more than one topic `--topic` x3 (plus x1 on scaffold). Files written: the summary, the reports, one YAML. The first `publish` without `--apply` is a preview that exits 4; an agent that follows the guide literally does not need it.
- Documents round with a revision of the summary: `read`, `respond` (replies and `ack: upto`), `publish <file> --from <f> --apply` = 3 commands, but in this order, not the guide's; the guide's order fails with `FEEDBACK_UNREAD`.
- Terminal-only round: `read --json`, `respond round.yaml --apply` = 2 commands; flags `--json`, `--apply`, plus `--topic` x2 when several topics exist. `respond` opens a terminal round by itself when none is open (not stated in the guide); verified.

## 4. Item 3: annotation shapes

Edits made to the published `20_summary.md` one at a time (`read` after each, `ack` between). "marked" = carried the marker, "assumed" = unmarked edit attributed to the user.

| Shape | Edit case (disk edit after publish) | Import case (already in file) |
|---|---|---|
| a. new paragraph `by user: question` | works: ANN-0006 `marked`, body `question about goal`, anchor line 14 (`Pick a warmup length.`), `commentLines [16,16]` | works: ANN-0062 `marked`, anchor line 10, comment line 12 |
| b. `by user：q` (full-width) at end of a bullet | works: ANN-0007 `marked`, body `full-width question`, `insertAt` column 27, excerpt = bullet text before the marker | works: ANN-0063 (and ANN-0003 in the first fixture) |
| c. bare `by user:` + blank + paragraphs + fenced LaTeX + list + paragraph + next `###` | **fails**: with trailing space (`by user: `): one `assumed` comment (ANN-0008), body starts with `by user: \n\n...` (marker kept in the body, no marking). Bare `by user:` the same (ANN-0018, includes my added `### Next heading`). With text ending in a colon (`by user: 这是一个很长的问题：`) followed by a paragraph: split into a `marked` item (first line only, ANN-0019) and an `assumed` item with the rest (ANN-0020). Nothing is lost, but it is not one `marked` comment. | **fails and loses text**: marker at line 18 of the shapes fixture produces no item; the following paragraphs are not recorded anywhere; `import` dry run says `byUserPassages: 7` for 8 marker lines, no warning |
| d. `by user:` at the end of a table row | partly: ANN-0009 `marked`, body `row question \|` (trailing pipe in the body); plus a spurious `assumed` edit_suggestion ANN-0010 with body `\| $x$ \| 1` | partly: ANN-0064 `marked`, body `d-table question \|` |
| e. marker inside a blockquote | works: ANN-0011 `marked`, body `in blockquote`, `commentLines [59,59]`; the quoted line I also added is a separate `assumed` item (ANN-0012), correct | works: ANN-0065 |
| f. edit without marker (sentence deleted, word changed) | works: ANN-0013 `edit_suggestion` `assumed` (`Discuss.` replacing the old sentence), ANN-0014 `edit_suggestion` `assumed` (word inserted) | not applicable (no diff at import) |
| g. prose "by user" without colon | works: ANN-0015 is an `assumed` comment for the inserted words; no `marked` item | works: line 42 of the fixture ignored, 7 items for 8 `by user` lines (the 8th is the lost bare marker) |
| h. two comments in two sections in one save | works: ANN-0016 and ANN-0017, both `marked`, two anchors | works: ANN-0066 and ANN-0067 |
| fence content | not edited | works: `by user:` inside a fenced block ignored (first fixture) |
| list after a colon (`by user: x:` + blank + list) | not edited | works: ANN-0068 body includes the list |

## 5. Part 2: the real folder (structure only)

Copied to `$S/real_copy/topic-I`; imported as topic `realcopy` into the isolated project (dry run rc 4, apply rc 0, no warnings). No text of the folder is quoted here.

- 21 files, all adopted, none renamed, none refused. `diff -rq` between the source folder and the imported topic shows no difference except the new `_expnote/` folder.
- Classification: 6 summaries (`01_`, `02_`, `03_`, `10_`, `14_`, `17_`, each opening its own closed round 1 to 6; `01_` and `02_` are summaries by being top-level), 15 reports. Round membership: round 1 = 01; round 2 = 02; round 3 = 03 + reports 04, 05, 06; round 4 = 10 + reports 07, 08, 09; round 5 = 14 + reports 11, 12, 13; round 6 = 17 + reports 15, 16, 17-1, 18, 19, 20 (`17-1_...` kept as `17-1`, sub_seq 1, not merged with 17). Report 12 joined round 5 by the "next top-level" rule, the others by citation.
- `read --all`: 33 user items, all `marked`, none `assumed`. Per file: 03: 5, 10: 10, 14: 5, 17: 9, `reports/12_...`: 2, `reports/16_...`: 2.
- My own count (case-insensitive `by user` followed by `:` or `：`, outside fenced blocks, one per match): 03: 5, 10: 10, 14: 6, 17: 10, `reports/12_...`: 2, `reports/16_...`: 2 = **35**. Inside fenced blocks: 0.
- Differences: file 14 has 1 marker without an item (line 72) and file 17 has 1 (line 80). Both are lines that contain only the marker (length 8 and 9 characters), preceded by a blank line, followed by a blank line and a plain paragraph (14: lines 73 to 74; 17: lines 81 to 82). That is exactly the bare-marker shape of defect D1. The marker lines at 10:70, 14:109, 14:326 and 17:300, 17:359 etc. that are followed directly by a list or a quote are imported (comment extents 70 to 73, 109 to 114, 326 to 330, 300 to 305).
- Comment extents and anchors that I checked against line shape (no text): comments recorded with a multi-line extent: 03: 96-99, 190-191; 10: 70-73, 90-96, 192-193, 285-286; 14: 109-114, 310-314, 326-330; 17: 300-305. End-of-line markers (anchor on the same line, `insertAt` set): 10:197, 10:281, 10:283, 17:220, 17:317, 17:318. Nothing there looked wrong by shape. Items whose first marker lines I could not verify beyond shape: 10:ANN-0040 has an anchor spanning 281 to 283, which contains the two end-of-line markers at 281 and 283 (a marker line quoted again in the excerpt of the next comment; not wrong, but the excerpt contains an earlier marker).
- Blockquote markers in `reports/12_...` (lines 12, 16) and `reports/16_...` (lines 19, 23) were found with extents of one line.
- No body ends with `|` in the real folder, no body contains a marker, none is empty.
- `check --project`: no finding for `realcopy`. `summary check` on `17_...` reports all 8 required sections missing (the real summaries use their own headings), so a new version of such a summary would trigger `SUMMARY_SECTIONS_MISSING`; import itself does not warn.
- `consensus`, `roadmap`, `decision list` are empty for the copy (no records yet), and the topic exports (`FEEDBACK.md`, `MAINLINE.md`, `CONSENSUS.md`, `DECISIONS.md`) were generated.

## 6. Item 10: the earlier defects of `discussion-workflow-v2-verification.md` §4

| # | Defect | Result | Evidence |
|---|---|---|---|
| 1 | `17-1_` names | **fixed** | import without map; `publish reports/17-3_late.md` ok (`seq 17, sub_seq 3`); order `(17,0),(17,1),(17,2),(17,3),(18,0)`; `publish reports/17_clash.md` -> `CONFLICT document number 17 is already taken ... use NN-M_slug.md` |
| 2 | agent can satisfy "user made it" | **fixed as designed, residual risk** | `confirmed_by: agent-for-user` and `review: relayed-unreviewed` in CLI, exports, queue; confirm in the Web UI sets `confirmed_by: user`. Risk: such a ruling is effective at once, even when it supersedes a ruling the user typed (TOYPROJ-DEC-0004 `review: user` became `superseded` by a relayed ruling with `supersedes: [TOYPROJ-DEC-0004]`) |
| 3 | wrong source location delivered | **fixed** | `read` anchors carry `lineStart/lineEnd`, `match: exact`, `versionSeq`; agent question with `exact` stored at line 100, v13 |
| 4 | `find` misses titles / superseded | **fixed** | ruling title, decided text, superseded and withdrawn rulings, rounds, decisions are hits (`find Normalisation`, `Third`, `Withdrawn`); a roadmap node text is not searched (not claimed) |
| 5 | topic inference with one topic | **fixed** | in the migration store (single topic) `respond`, `find`, `round list` and `round open` ran without `--topic` after the round was closed |
| 6 | weak errors, dry run | **partly fixed** | `FEEDBACK_UNREAD` names items and both commands; `respond` dry run lists `written`; but `remediation: null` remains for `roadmap kind` error, `question exact text not found`, `a round with documents cannot become terminal`, decision `CONFLICT`s (D8) |
| 7 | rounds in CLI, `--note` | **fixed** | `round list` and `topic show` list rounds with mode, status, `closedBy`; `round open --note` accepted (`ok`) |
| 8 | map readability | **mostly fixed** | `MAINLINE.md` natural order, `classDef` per status, rejected dashed; banner `openCount 13` equals this document's carried count; `carriedOpen` has `versionSeq`. `$..$` in mermaid labels loses `$` |
| 9 | cosmetic | **fixed** | no leading newline in bodies (ANN-0018/0020); `export --dest` writes `_expnote/export-manifest.json`, `diff -r` against the topic is clean apart from `_expnote/` generated files; `ack --upto` semantics written in the guide (and `read --all` lists the acknowledged but open items) |

## 7. Defects, worst first

**D1. Bare `by user:` marker followed by blank line and paragraphs is not a comment (import: lost; edit: wrong shape).** This is the shape the user writes and the real folder has (14:72, 17:80).
Reproduction (invented): file with

```
## Background

Para A.

by user:

First paragraph of the comment.

Second paragraph.

- bullet

### Next
```

`expnote discuss import <folder> --topic t --apply`; `read --all` shows no item for the marker or the paragraphs; `import` dry run counts one passage fewer than there are marker lines, no warning. Same text added by editing a published file: one `assumed` item whose body starts with `by user:`. Variant: `by user: question:` followed by blank + plain paragraph gives a `marked` item with the first line and a separate `assumed` item with the rest (design §4 says the comment continues only if the next block is a list, fence or `$$`). The guide says "Every `by user:` passage becomes a user item (`marked`)": false for this shape.

**D2. Marker at the end of a table row.** `| 1 | 2 by user: question |` stores body `question |` (trailing pipe) both on import and on edit; on edit an extra `assumed` `edit_suggestion` with body `| 1 | 2` is created for the same line.

**D3. Round close and supersession accept weak authority.**
(a) `round: {close: true, basis: "ANN-0006"}` (a file comment, `by user: question about goal`) closed round 4; the record says `closedBy: relayed`, `closeBasisQuote: question about goal`. The guide says the basis is `relayed[0]`. Any user item is accepted as "the user's words to close".
(b) A relayed ruling with `supersedes: [<id of a ruling the user typed>]` takes force immediately and sets the user's ruling to `superseded`; the user sees it only in the queue.

**D4. Project-wide open decision is not shown as carried.** After closing round 4: DQ-0003 (topic) `carried: true`, warning `DECISIONS_CARRIED ... DQ-0003`; DQ-0004 (project-wide) `carried: false`, `roundStatus: None`, absent from the warning; `read.openDecisions` lists both.

**D5. Review queue and JS do not match the design.** (a) Design §5 says the confirm queue lists relayed round closes; rounds 4, 5, 6 closed by relayed words appear only as a chip on the Rounds tab, with no confirm/reject. (b) `discussions.js` renders `a.quote`; only decision-answer queue items have `quote`; ruling items carry `basisQuote`, so the verbatim basis of a relayed ruling is not shown in the queue (not seen in a browser; read from payload and code).

**D6. `summary scaffold --write` and path handling.** `--write zz_summary.md` creates the file in the current directory (help: "inside the topic folder"); `publish` then refuses it (`publish path must be inside the topic folder`, also for `reports/x.md` given from a different cwd). Without `--model`/`--dispatcher` the author block contains the literal `<model>` / `<dispatcher>`. Materials link text duplicates the label (`[17-3 17-3 R]`).

**D7. Tracebacks in text mode.** `expnote discuss summary scaffold` and `expnote discuss summary check x.md` without `--topic` in a project with several topics print a rich traceback ending in `ResearchError: pass --topic ...`; every other command prints `USAGE_TOPIC_REQUIRED` with a hint.

**D8. Missing remediation (v2 §4.6 only partly closed).** `remediation: null` for `roadmap node kind is one of ...` (the message does list the kinds), `question exact text not found`, `a round with documents cannot become terminal`, `DQ-0002 is answered; only an open decision can be answered`.

**D9. Records after correct / reject.** A corrected ruling keeps the old title (`Wave 1` with decided text `Wave 2 is next`) and loses the basis quote in `CONSENSUS.md`; the withdrawal record appears as a separate row in History; the superseded original keeps `review: relayed-unreviewed`; after rejecting a decision answer, `decision list` still shows `ruling: decision:research:7` on the reopened DQ-0003.

**D10. Roadmap export gaps.** The open-decision link is only in the table (not an edge or label in mermaid); `$...$` loses `$`; `direction LR` in a subgraph with an outside edge is ignored by mermaid (known mermaid behaviour), so lane order on screen is unverified.

**D11. Minor.** After migration the second command creates `annotations.sqlite.v3.bak-shm/-wal` beside the backup. `summary check` returns `ok: true` and exit 0 with missing sections. `topic new` reports the command as `discuss round new`.

## 8. Where the guide is wrong or insufficient

1. Rule 6 and §(b): revision order. `publish <tracked> --from <f>` is refused with `FEEDBACK_UNREAD` until the feedback is answered or acknowledged; the correct order is `read`, `respond` (replies and `ack: upto`), then `publish --from`. The guide presents `read`, `publish`, `respond` only.
2. §(h): "Every `by user:` / `by user：` passage becomes a user item (`marked`)": false for the bare marker followed by paragraphs (D1) and incorrect in detail for table rows (D2).
3. Paths: all `publish` paths and `--write` are relative to the shell's cwd, and `publish` accepts only files inside the topic folder; the guide's `publish reports/19_alpha.md ... 20_summary.md` works only from the topic folder, and the guide never says so. `scaffold --write` does not place the file in the topic folder.
4. §(g) roadmap: the valid node `kind` values (`claim`, `question`, `ruling`, `route`, `risk`, `definition`, `result`) are not listed; the text talks about "decision" and "rejected route", and `kind: decision` / `kind: rejected` are refused. `ref` aliases (`def`, `r1`) are valid only inside one file; a later `roadmap apply` must use `L1`, `R1`, `N1` (error `unknown roadmap subject: lr`).
5. Rule 5 and §(f): the close basis is described as `relayed[i]`; the tool also accepts an `ANN-...` of any user item (D3a).
6. §(e): the example `supersedes: [D-012]` does not match the project's ruling ids (`TOYPROJ-DEC-0004`); `cursor` is required in `respond` but `read` returns `0` when nothing is pending, which the guide does not explain; `decision rule` takes no `--topic`.
7. `respond` with no open round opens a terminal round (and a later `publish` switches it to documents with `ROUND_MODE_SWITCHED`); not described. With more than one topic, every command needs `--topic` (the guide mentions it only once in its first paragraph).
8. Rule 7 says never to use a reply as a heading; nothing in the tool enforces or checks it (not tested).
9. The "Generated files" section promises `EXPORT_FAILED` on a hand edit and `export-store --force` as repair: not tested here.

## 9. Not tested

- The page itself (layout, buttons, the confirm queue rendering, Roadmap panel), Mermaid rendering of the exports (only a structural read), and the Node DOM smoke tests of the repo (the repo suite ran, but I did not inspect which tests exercise `discussions.js`).
- `settle`, `restore-store`, `export-store --force` and the `EXPORT_FAILED` path, `publish --as-note`, `--allow-no-author-block`, `--force-unread`, concurrent writers, a v1 store, `decision add <file>`, `decision withdraw` on an open decision (only the refusal for an answered one), `ruling add` beyond one run, Chinese template headings with `publish` (`summary check` and `scaffold` ran with a Chinese template and passed).
- Real-user behaviour in an editor (trailing whitespace, CRLF, tabs) for markers.
- Whether the one failing repo test (`test_workspace_registry_supports_active_workspace`) fails without my isolation variables: not re-run (only one suite run allowed).
- The browser-side behaviour of answering a decision with option plus text (the API accepts `option` with empty `text`).
