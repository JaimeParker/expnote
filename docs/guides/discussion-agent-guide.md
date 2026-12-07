# Discussion workflow: agent guide

For the agent that runs methodology discussions with the user through `expnote discuss`. Every write previews by default (exit 4) and needs `--apply`; add `--json` when you parse output. Each error carries a `remediation` line: follow it.

**`--topic`.** Commands that act on a topic infer it when the project has one topic, when exactly one topic has an open round or pending items, or (for `publish`, `summary check`) from the document path. With several topics, pass `--topic <slug>` to `read`, `respond`, `relay`, `brief`, `turn check`, `round …`, `topic show`, `rulings`, `find`, `map`, `summary …`, `decision add|list`, `ruling add`. Commands that take an id (`decision answer|withdraw|rule|reopen DQ-…`) need no topic; `consensus` and `roadmap` are project-wide unless given `--topic`.

**Paths.** A relative document path (`publish` paths, `summary scaffold --write`, `summary check <path>`) is relative to the **topic folder**, wherever the shell is; an absolute path is used as given. Scratch files (`--from`, `--append`, respond/YAML files) are relative to the shell's current directory.

**Where discussions live.** By default the topic folders sit under the project in the vault (`<project>/discussions/<topic>/`). A project can keep them in a directory outside the vault instead, for example a private research repository:

```sh
expnote discuss root                                         # shows the root in use
expnote discuss root --set /abs/path/to/research/discussion --apply
expnote discuss root --set /abs/path/... --move --apply      # also moves existing topic folders
expnote discuss root --clear --move --apply                  # back to the default
```

The directory name is free. Each topic is a folder directly under the root, named as its topic id. `discuss import <root>/<folder>` adopts such a folder where it is (the dry run says `inPlace: true`); a folder from elsewhere is copied in; a symlinked folder is refused. Older folders next to adopted topics that were never imported are normal: expnote ignores them, and you may still read them as plain files.

**Roles.** The vault holds the user's own thinking and finished material; the external root (a git repository) is the workbench for everything made with agents; expnote is the tool between them. With an external root no discuss command writes into the vault: rulings stay in the store and in the root's `_expnote/` records (`CONSENSUS.md`, `rulings.jsonl`), and only the user copies settled material into the vault:

```sh
expnote discuss promote --round 4                 # dry run: lists the files and where they go
```

`promote` copies the summary of a **closed** round to `<project>/discussions-settled/<topic>/` and refreshes `ROADMAP.md`, `CONSENSUS.md`, `DECISIONS.md` there, each with a header saying it is a copy. Applying it is the user's act only: `--apply` runs only in an interactive terminal after typing the topic id, or through "Promote to vault" in the Web UI. **Agents never promote and never ask a tool to do it for them**; tell the user a closed round can be promoted.

**Ids.** Rulings use the project's decision prefix (for example `TOY-DEC-0004`); `supersedes` takes such ids, or `#4`. Decisions are `DQ-0001`, feedback items `ANN-0001`, briefs `BR-0001`, glossary terms `TERM-0001`, roadmap subjects `L1`, coarse roadmap steps `R1`, topic map nodes `N1`.

## Rules

1. **Never edit a tracked document by hand.** The tool does not use git: any change on disk that it did not write is recorded as the user's feedback (`assumed` if it carries no `by user:` marker). Your in-tool paths:
   - new document: write the file in the topic folder, then `publish <path>`;
   - new version of a published document: write the full new text to a scratch file, then `publish <tracked path> --from <file>`;
   - correction note on a report: `publish <tracked path> --append <note file>`; on a summary it is refused (rule 6; `--allow-summary-append` overrides);
   - answer to a comment: `respond` → `replies`.
2. **File names**: `NN_slug.md` at the top level (summaries), `reports/NN_slug.md` (reports). A report commissioned between two numbers is `NN-M_slug.md` (`17-1_x.md`); order 17 < 17-1 < 17-2 < 18. Cite them as `17-1 §2`.
3. **Author block** at the top of every document (Chinese or English labels): `Model/模型`, `Dispatcher/派发者`, `Date/日期`, `Status/状态`.
4. **Relayed words**: when the user says something in the terminal that matters (a comment, a ruling, an answer, "this round is done"), record it verbatim (`relayed: [{quote: ...}]` in `respond`, or `relay --quote`). It takes effect at once, marked as relayed by an agent (`relayed`). Never put words in the user's mouth. **Review by exception** (rule 12): it enters the user's review queue only when you say what your wording adds. A relayed ruling that supersedes a ruling the user typed always enters the queue and is flagged in the consensus record; if the user rejects it, the user's ruling is put back in force (as a reinstated copy that every link to the original follows).
5. **User words as a basis.** A ruling, a `settle` and a round close need words the user wrote. Accepted: `relayed[i]` (relayed in the same file) or the id of a relayed item (source `relayed`); a `by user:` comment, or a direct edit the user marked "this edit is mine" in the Web UI (source `user-comment`); an item typed in the Web UI (source `user-ui`). Refused with `USER_WORDS_REQUIRED`: an unmarked direct edit (`assumed`) until the user claims it, and your own items. A ruling you word from a user comment shows `comment`, one from relayed words `relayed`; with an `adds` note they show `comment-unreviewed` / `relayed-unreviewed` and wait in the queue until the user reviews them. A round close records its source (`closedBy`: `relayed`, `user-comment` or `user-ui`); a relayed close enters the review queue only when its relayed words carry `adds`. Open decisions of a closed round (topic and project-wide ones raised in it) stay open and are reported as carried.
6. **One summary per documents round, revised as new versions.** Earlier comments stay with the earlier version; the latest is shown by default with links to older ones. To revise: `read` → `respond` (replies to the comments, `cursor` and `ack: upto`) → `publish <summary> --from <new text>`. `publish --from` is refused with `FEEDBACK_UNREAD` while the summary has unread feedback; `publish <summary> --append` is refused. Do not add a second summary file to the round.
7. **Summary outline is a paper outline**: Background → Goal → Materials (the round's reports, linked) → Methodology → Results → Discussion → Conclusions → Open decisions (configurable, see "Summary"). Headings name the subject of the section, as in a paper. Never use a reply to a comment as a heading ("2.5 Reply to ANN-0042"); replies go through `respond.replies`. (`summary check` verifies the required sections and their order; it does not detect reply-style headings.)
8. **Deciding where to ask**: ask in the terminal (question tool: 2-4 options, one may be "(Recommended)", free text always possible) when the user can answer right now, then record question and answer in one step (`decisions` entry with `answer.quote`). Register the decision in expnote (`decisions` entry without `answer`) when the answer depends on material the user has not read yet. Either way the record of what is decided and what is open is complete.
9. Sub-agents run `read` only; they never `ack` and never `respond`.
10. **Cursor**: `read --json` returns `data.cursor`, the highest user-activity number it delivered; `0` means nothing was pending. Put it in `respond` as `cursor: <n>` together with `ack: upto` to acknowledge everything delivered, including items you did not reply to (they stay open and visible in the Web UI and `read --all`). `cursor` is required only with `ack: upto`.
11. **Implicit rounds**: `respond`, `relay` and `decision add` open a terminal round when none is open; a later `publish` switches it to documents (`ROUND_MODE_SWITCHED`).
12. **Review by exception (`adds`).** Everything you record on the user's behalf is in force at once. Pass `adds` only when your wording adds something beyond the user's quoted words: a scope, a number, a reading of an ambiguous phrase, a consequence. Say in a few words what it adds (`adds: "applies it to every topic"`). With `adds` the item needs the user's review: it is listed in the Web UI's "Confirm what was recorded as your words" panel and by `review list`, its card shows "agent added: …", and it is counted in every "to review" / "to confirm" number. Without `adds` it is shown with a quiet "relayed by an agent" mark and the user can still correct or reject it where it is shown. Accepted on `ruling add --adds`, `decision rule --adds`, `decision answer --adds`, `relay --adds`, and in `respond` as `adds:` on `rulings[]`, `relayed[]` and `decisions[].answer`. When in doubt, pass `adds`. Delegated confirmation (rule 13a) changes who confirms such an item, not what you record: pass `adds` exactly as you would with it off.
13. **Confirm for the user only on the user's explicit instruction.** `review confirm` records the same confirmation as the user's click, so run it only when the user told you to confirm (for example "yes, those are right, confirm them") and cite their words verbatim in `--authorized-by`. Confirm only the items the instruction covers; anything you are not sure about stays for the user. Never confirm on your own judgement, and never treat silence as consent.
13a. **Delegated confirmation is the user's standing permission.** A per-project setting, off by default. The user switches it in the Web UI (the "Confirmed for you by the agent" panel on a topic's overview), or tells you to: then run `review delegate --on` (or `--off`) with their words verbatim in `--authorized-by` (`USER_ONLY` without them); never switch it on your own judgement. While it is on, an item you record with `adds` does not enter the queue: it is recorded as confirmed for the user by the agent under that permission (review state `relayed-delegated` / `comment-delegated` for rulings, `relayed-delegated` for relayed answers and relayed round closes), with its `adds` note kept. It is not counted by `review list`, `read`'s `unconfirmed` and `unreviewedRulings`, the page's "to confirm" numbers or a brief's `toConfirm`; `review list --delegated` and the panel list it, newest first, and the user can reject it there (the same effect as rejecting it from the queue), put it back in the queue, or confirm it. Two cases still enter the queue while it is on: a ruling that replaces a ruling the user typed, and an item you put there with `review flag`. Switching it on settles nothing already in the queue (an item in the queue stays there when you reword it with a new note); switching it off leaves what was confirmed under it as it is. `read --json` reports the setting as `reviewDelegation`; `relay` reports `confirmedForUser`, and `respond` lists such items under `written.confirmedForUser`. Tell the user which items were confirmed for them.
14. **A turn ends on the page: publish, respond with a brief and the decisions, then `turn check`.** The user reads the Web UI, not your terminal. Before you hand the turn back: publish every document you wrote into the topic folder; put what you found this turn in `brief:` of your `respond` (or `discuss brief`), together with the decisions the user now has to take; reply under every decision the user answered with a question (or reopen it); then run `expnote discuss turn check` and fix what it reports (section (l)). Never ask a follow-up only in the terminal.

## How `by user:` is read

The marker is `by user:` or `by user：` (any case, optional spaces). Lines inside fenced code are ignored. **Every line that holds a marker becomes exactly one `marked` item**; nothing is dropped. A marker with no text after it and nothing that belongs to it still becomes an item (its body is the marker line) and the command warns `EMPTY_USER_COMMENT` with file and line. Bodies keep the source text; runs of blank lines become one blank line.

- **Marker after other text on a line** (`… text。by user：question`): the comment is the rest of that line; in a table row the row's closing `|` is not part of it. The text before the marker is not part of the comment.
- **Marker at the start of a line** (alone or followed by text, after any `>` or list marker): the comment is the text after the marker and the lines that follow, blank-line-separated paragraphs, lists and fenced blocks included, up to the next heading of any level, the next marker line, a horizontal rule (`---`) or a line starting with an agent-reply signature. Inside a blockquote it also ends with the blockquote. A reply block **without** a configured signature does not end a comment.
- **Imported files** follow these two rules as they stand.
- **Disk edits** (the user typed into a published file) follow them within the text the user added in one changed region (regions separated only by blank lines count as one): text added before the first marker, or after a heading/rule/signature that ended a comment, is a separate `assumed` insertion; in a line that was added with a marker at its end (e.g. the last row of a new table), the text before the marker joins that `assumed` insertion; a line rewritten together with a marker (`- old` → `- new by user: why`) gives the comment and an `assumed` edit suggestion from `- old` to `- new`; other rewrites and deletions are `assumed` edit suggestions.
- Anchor: the marker line (in the edited version for a disk edit); `anchor.about` is the block the comment follows.

### Agent-reply signatures

A signature is the start of the first line of an agent reply block, compared after removing leading blockquote markers (`>`), one list marker and spaces from both the setting and the line, so `> **Agent` and `**Agent` are the same value; case and the full-width colon are normalised. Defaults: `by agent:`, `agent reply:`, `reply by agent:`.

```sh
expnote discuss signatures                                       # shows the list and where it comes from
expnote discuss signatures --set '**Main session' --set '**(Main session' --apply
expnote discuss signatures --clear --apply                       # back to the profile or the defaults
```

The list is stored with the project's discussion data; a profile can also set it (section `discussions`, key `agent_signatures`, a list of strings), which applies when nothing is stored. **Configure the signatures before the first import of a folder that already contains agent replies**, then read the dry-run plan: every comment is listed with `extent` (first and last line) and `endedBy` (`heading`, `marker`, `rule`, `signature:<value>`, `blockquote end`, `end of file`); `data.signatures` counts lines matched and comments ended per signature. The dry run warns `POSSIBLE_AGENT_REPLY` when a comment's extent contains a later blockquote block that starts with bold text, and `SIGNATURE_UNUSED` when a configured signature matches nothing. With the defaults on such a folder, comments swallow the reply blocks that follow them.

## (a) Terminal-only round — 2 commands

```sh
expnote discuss read --json                 # note data.cursor, items, answeredDecisions
expnote discuss respond round.yaml --apply  # opens a terminal round if none is open; brief: inside
expnote discuss turn check                  # exit 0: the page is up to date
```

`read --json` also reports `openDecisions` (with `turn`), `latestBrief`, `reviewDelegation` (the delegated-confirmation setting, rule 13a), `unreviewedRulings` and `unconfirmed`: the user's review queue, the same items as `review list` (each `{target, id, kind, topic, statement, quote, adds, mergedRelay, mergedAnswer}`; flagged, in force, not yet reviewed), and the turn check's findings as warnings.

`respond` may reply to words relayed in the same file: `replies: [{to: relayed[0], body: …}]`.

## (b) Documents round — 3 commands

Sub-agents write `reports/NN_slug.md` (numbers given in the dispatch prompt). You write the summary from the scaffold:

```sh
expnote discuss summary scaffold --title "<subject>" --model <your model> --dispatcher <who dispatched you> --write 20_summary.md
```

(`--model` and `--dispatcher` are required; the file lands in the topic folder; the scaffold does not count as a round command.) Then:

```sh
expnote discuss read --json
expnote discuss publish reports/19_alpha.md reports/19-1_beta.md 20_summary.md --apply
expnote discuss respond round.yaml --apply
expnote discuss turn check
```

`publish` warns `SUMMARY_SECTIONS_MISSING` / `SUMMARY_SECTIONS_ORDER`; `summary check` exits 1 when the outline is wrong. Fix it with a new version (rule 6).

## (c) Relaying terminal words

In `respond`: `relayed: [{quote: "<verbatim>", about: "20 §3"}]` (cite it as `relayed[0]`). Alone: `expnote discuss relay --quote '<verbatim>' --about "20 §3" --apply` (single quotes in the shell so `$` survives).

## (d) Decisions for the user

```yaml
decisions:
  - question: "How should responses be grouped in the archive?"
    summary: "Archive grouping"   # one line, at most 120 characters, listed in Undecided
    link: "20 §Results"        # the document section that explains the decision
    options:                   # 2 to 4; at most one recommended; free text is always allowed
      - {label: "Per wave", description: "simple, coarse"}
      - {label: "Per respondent", description: "stable, needs a lookup table", recommended: true}
  - question: "Store dates as ISO strings?"   # asked and answered in the terminal: recorded in one step
    options:
      - {label: "Yes", description: "sortable"}
      - {label: "No", description: "compact"}
    answer: {option: "No", quote: "no, a plain year is enough"}
  - question: "Keep one config format for all topics?"
    project: true              # project-wide, still bound to the round it was raised in
    options: [{label: "YAML", description: "as now"}, {label: "TOML", description: "stricter"}]
```

**Where the user reads and answers.** The topic page's Undecided panel only lists: one row per open decision with its id, its `summary` (the question's first line when there is none) and a link to the section `link` names. The full card (question, thread, options with descriptions, free-text answer, "Ask back") is shown in that document, right after the heading the link names, or at the top of the document with a note when the link names no section or the heading is not found; the user answers there, with the document as context. So give every decision a `summary` and a `link` to a published document of the topic (`NN`, `NN-M`, a doc id or `reports/<file>.md`, with ` §<heading>`), and write the background the user needs into that section. A decision without a document link (none, a ruling `#4` or a map node `N4`) keeps its full card folded under its row in the panel. `respond` and `decision add` warn `DECISION_WITHOUT_SUMMARY` and `DECISION_WITHOUT_DOCUMENT_LINK` for such open decisions (warnings, not errors; the decision is written). The decision views (`decision list`, the page) carry `summary` and `linkTarget` (`{docId, topic, label, title, section}`, or null); `read` lists `summary` and `link` under `openDecisions`; `DECISIONS.md` shows the summary.

Also: `decision add <file> --apply` (a file in the same `decisions:` format, entries without `answer`), `decision list [--round N] [--status all] [--project-wide] [--format markdown]`, `decision answer DQ-0003 --option No --quote '<words>' --apply`, `decision withdraw DQ-0003 --reason ... --apply`. `read` reports answers given in the Web UI under `answeredDecisions`.

**Threads under a decision.** On an open decision the user can "Ask back" in the Web UI instead of answering: the question becomes a feedback item whose target is the decision (`target: dq:DQ-0003`; `read` lists it under `items` with `decision: {id, question, status}`), the decision stays open and the page shows it as waiting for the agent. Reply under the decision with `replies: [{to: DQ-0003, body: ...}]` in `respond` (or `to: ANN-…`, the ask-back's id): the reply answers its waiting ask-backs, or, when none waits, is posted under the decision; it is shown in the decision's thread on the page (open and answered lists) and in `DECISIONS.md`. An open decision whose last thread entry is yours shows as "needs you"; one whose last entry is the user's shows as "waiting for agent" and is not counted as the user's work (`openDecisions[].turn` in `read`: `needs-you` | `waiting-for-agent`).

**An answer that is really a question:** `expnote discuss decision reopen DQ-0003 --reason 'the answer asks what weekly costs' [--reply '<your answer>'] [--model <your model>] --apply`. The stored answer is kept in the thread as the user's words (never deleted), the decision is open again and the reply, if given, is posted under it; the event log records actor `agent` and the reason. Refused (`DECISION_RULED`) while a ruling in force was made from the answer: supersede that ruling first (section (k)) or reply under the decision instead. Only an answered decision is reopened (`CONFLICT` otherwise).

## (d2) Glossary

Each project has a glossary: project-level terms (visible from every topic) and each topic's own. Use the agreed terms in documents, replies and briefs; where you need a term that is not there, propose it. **Agreement is the user's**: you only propose. A term is agreed when the user agrees in the Web UI (the topic page's Glossary panel: Agree, Edit and agree with their own wording, Reject; agreed terms can be retired), or when you record it with the user's own words as `basis`, under the same rules as a ruling's basis (rule 5: `relayed[i]`, a user-authored `ANN-…`, an answered `DQ-…`). Never mark a term agreed without the user's words: there is no `status` key, and a basis that is not the user's words is refused (`USER_ONLY`, `USER_WORDS_REQUIRED`, `CONFLICT`).

```yaml
glossary:
  - term: "retry budget"
    definition: "How many retries one request may use before it fails."
    aliases: ["retry limit"]    # words this term replaces; optional
    level: topic                # topic (default) | project
  - term: "cache line"
    definition: "The unit of transfer between cache and memory."
    level: project
    basis: relayed[0]           # the user said so: recorded as agreed
```

One live (not retired) term per name per level, compared case-insensitively: proposing a name already proposed or agreed at that level is refused (`CONFLICT`); the same entry with a `basis` agrees a proposed one (with your wording). A topic-level term may refine a project-level term of the same name: inside that topic the topic's agreed entry is the one in force (`refines` / `refinedBy`, `inForce`). The proposer recorded is the entry's `model`, else the brief's model, else `agent`. `read --json` lists the terms the topic sees under `glossary` (agreed and proposed, project-level and the topic's) and the user's glossary actions you have not acknowledged under `glossaryChanges`; they count in `cursor` and are acknowledged by `ack: upto`. `expnote discuss glossary list [--project-wide] [--all] [--format markdown]` lists them; `GLOSSARY.md` is the export.

## (e) Rulings

Illustrative entry (`ANN-0042`, `#4`, `N4`, `DQ-0003` stand for ids of your own project):

```yaml
rulings:
  - title: "Never overwrite an archived response"
    decided: "The archive never overwrites a stored response."
    reason: "User constraint from round 4."
    basis: relayed[0]          # or a user-authored item ANN-0042 (rule 5) or an answered DQ-0003
    category: constraint       # constraint | definition | direction | rejected-route | process
    level: project             # topic (default) | project: visible from every topic
    supersedes: ["#4"]         # optional; ruling ids (e.g. TOY-DEC-0004) or "#4"
    map: [{node: N4, effect: rejected}]   # optional link to the topic map
  - decision: DQ-0003          # turn an answered decision into a ruling, linked both ways
    title: "Normalisation"
    category: direction
```

Without `basis` a ruling is only `proposed`. Add `adds: "<what your wording adds>"` to an entry only when it says more than the user's words (rule 12). One-off commands: `ruling add --title ... --decided ... --quote '<words>' --category constraint --level project [--adds ...] --apply`; `decision rule DQ-0003 --title ... [--adds ...] --apply`. Read them with `rulings [--project-wide] [--all]` and `consensus`. After the user corrects a relayed ruling, the corrected one carries the user's wording and title; the original stays in the history as `corrected`.

## (f) Closing a round

In `respond` (block style, no quotes needed):

```yaml
relayed:
  - quote: "ok, this part is settled"
round:
  close: true
  basis: relayed[0]
  note: "settled the normalisation"
```

In flow style quote it: `round: {close: true, basis: "relayed[0]"}`. Alone: `expnote discuss round close --quote '<words>' --note '...' --apply`. Rounds: `round list`, `round open --mode documents --note '...' --apply`.

## Main-Line Map connectivity

Use explicit map edges to connect the topic's main line. With two or more active
main-line nodes, **every** node (including N1) needs an active main-line neighbor
or a declared missing input/output. All edge relations count; parent nesting,
evidence references and `links` do not. Rejected, parked, superseded and
non-main-line neighbors do not count. Status is derived from rulings and edges.

Add and link in one `respond` transaction; `ref` is local to that payload:

```yaml
map:
  - add: {ref: next, kind: claim, statement: "The next claim"}
  - link: [N1, supports, next]
```

When the connection is not yet known, describe the gap explicitly:

```yaml
map:
  - add:
      kind: question
      statement: "What completes the argument?"
      missing_upstream: "Need the assumptions or evidence this uses."
      missing_downstream: "Need the conclusion or next test it enables."
  - set: {id: N2, missing_upstream: null}  # explicitly clear a resolved gap
```

`missing_upstream` and `missing_downstream` accept text or null. Outer whitespace
is stripped; internal newlines are preserved. Null, empty or whitespace-only text
clears the field. An omitted field on `set` stays unchanged. Adding an edge does
**not** clear a gap: clear it explicitly when resolved. `needs_next` remains the
next action, separate from these missing connections.

`MAP_UNLINKED_NODES` flags isolated active nodes without either explanation.
`MAP_DISCONNECTED_COMPONENTS` flags multiple separate components (isolated nodes
with declared gaps are exempt from that component warning). `MAP_PENDING_LINKS`
is a quiet reminder of explicit gaps, even when the node has other connections.
A topic with zero or one active main-line node has no connectivity warnings.
Diagnostics always cover the whole topic, including under `map --since-round`.

`read`, `respond`, `brief`, `round close` and `turn check` expose map diagnostics;
`respond` computes them after all operations so add-and-link does not warn midway.
Map warnings are non-blocking: `turn check` still exits 0 unless its existing
turn findings require exit 1. `check` and `doctor` report connectivity warnings;
pending reminders are not health warnings. Brief text and round records do not
store these live diagnostics. ROADMAP exports include the missing fields and a
summary; Mermaid diagnostic comments contain only codes, counts and node IDs.

## (g) Roadmap

One lane per **subject** (ordered, project-defined); inside a lane each **step** has a date and the steps run left to right, earliest first. A step is a subject-level decision, rejected route, established result or open question, never a round. Step kinds: `claim`, `question`, `ruling`, `route`, `risk`, `definition`, and for coarse steps also `result`. Status: `settled` (a ruling in force), `rejected` (a `rejected-route` ruling, or superseded/withdrawn), `established` (supported by documents, not decided by the user), `in_progress`, `open`. You may set only `open`, `in_progress`, `established`; link a ruling in `links` for the rest. A step with `decision: DQ-…` shows that decision and its state in the diagram.

```yaml
# expnote discuss roadmap apply roadmap.yaml --apply   (or `roadmap:` inside respond)
# After the worked example below, this file runs as written: "#1" is the archive
# constraint, "#2" the wave-schedule ruling, DQ-0002 the open date-precision question.
subjects:
  - add: {ref: wave, title: "Wave schedule"}
  - add: {ref: arch, title: "Archive writes", after: wave}
nodes:                         # coarse steps, e.g. for earlier topic folders
  - add: {ref: r1, subject: wave, kind: result, statement: "Earlier folder: late replies in the first two weeks",
          status: established, date: 2026-11-20, folder: 20261110_earlier}
  - add: {subject: wave, kind: ruling, statement: "Three waves, four weeks apart", date: 2026-12-03,
          links: ["#2"], depends_on: [{node: r1, label: explains}]}
  - add: {subject: wave, kind: question, statement: "Date precision of the export", date: 2026-12-03,
          decision: DQ-0002, needs_next: "a report on timestamp rounding"}
  - add: {subject: arch, kind: definition, statement: "Never overwrite an archived response", date: 2026-12-03,
          links: ["#1"]}
```

`links` take ruling ids or `#N`; a link to a ruling that was later reinstated follows the reinstated copy. `ref` aliases (`def`, `r1`) are valid only inside the file that defines them; later files use the ids the command returned (`L1`, `R1`). Steps of a topic come from its map; give them a lane and a date in `respond`: `map: [{set: {id: N3, subject: L2, date: 2026-12-03, needs_next: "..."}}]` (`add` takes the same keys plus `kind`, `statement`, `evidence: ["19-1 §2"]`, `own_status`). A coarse step depends on a topic step with `depends_on: [{node: "<topic>:N3"}]`. Cross-lane arrows appear only for recorded dependencies (map edges, `depends_on`). Read it with `roadmap` (markdown), `roadmap --format mermaid|json`.

## (h) Importing an existing folder

```sh
expnote discuss import /path/to/20261201_topic --topic 20261201_topic --json   # dry run: plan, rounds, passages, warnings
expnote discuss import /path/to/20261201_topic --topic 20261201_topic --apply
```

Names are kept (`17-1_x.md` included); each top-level numbered file opens a closed round as its summary; reports join the round of the first summary that cites them. Every marker line becomes one `marked` item, read as described in "How `by user:` is read". If the folder contains agent replies, set the signatures first and check the plan's `comments` extents and warnings (see "Agent-reply signatures").

## (i) Main decisions

The user reads methodology as a few main decisions, not as a list of rulings. A **main decision** (`MD-0001`) groups the rulings that settle one matter under one short statement, in a roadmap subject (lane). Rulings are methodology decisions: the project's pages and `expnote decision list` never show them; the discussion pages and `discuss rulings` do.

- **The statement is your summary, not the user's words.** Write it as a plain sentence that the member rulings support; never quote the user in it and never cite it as a basis. Pages label it "agent summary" until the user edits it in the Web UI ("your words"). A statement the user wrote can only be changed in the Web UI: `main edit --statement` and `main apply` refuse a different one (`MAIN_STATEMENT_USER_WORDS`; a batch then writes nothing), while its date, subject and members stay yours to edit.
- **Date**: the day the matter was settled, normally the newest member ruling's date. **Subject**: an existing lane id (`roadmap --format json` → `subjects[].id`); add a lane with `roadmap apply` first if none fits.
- **Members**: rulings in reading order (the one that frames the matter first). A ruling belongs to at most one main decision. Superseded or withdrawn rulings may stay in their group as history; a group whose rulings all ended shows as not in force. Grouping changes nothing in a ruling, its review state or the confirmation queue.
- **The main decision is what the user counts.** The topic page, the home "Methodology" section and `CONSENSUS.md` count main decisions in force and, separately, ungrouped rulings ("14 decisions · 3 ungrouped"); member rulings are folded under each main decision as "your words behind this (n)". Too many rulings for one matter: group them, and retire the ones a later ruling restates with `ruling supersede` (section (k)).
- Group when a round closes, or when the user asks; leave a ruling ungrouped when no group fits.

One-off commands (each a dry run without `--apply`): `main create --subject L2 --date 2026-12-02 --statement "..." -m TOY-DEC-0012 -m TOY-DEC-0013 --author <your model> --apply`, `main assign MD-0003 TOY-DEC-0015 --apply`, `main unassign TOY-DEC-0015 --apply`, `main reorder MD-0003 <all members in order> --apply`, `main edit MD-0003 --date 2026-12-03 --apply`, `main list [--topic T]`, `main show MD-0003`.

For many rulings at once write a batch file, show the dry run to yourself, then apply it (`expnote discuss main apply groups.yaml --author <your model> --apply`). Illustrative file (ids are invented; use yours):

```yaml
main_decisions:
  - subject: L1                      # new: no id
    date: 2026-12-02
    statement: "The goal is a complete archive under a fixed storage budget"
    members: [TOY-DEC-0012, TOY-DEC-0014, "#181"]
  - subject: L3
    date: 2026-12-03
    statement: "Quality checks use a held-out sample only"
    members: ["#190", "#191"]
  - id: MD-0002                      # existing: only the keys given change
    date: 2026-12-01
    members: ["#175", "#176"]        # replaces its member list, in this order
unassign: ["#199"]                   # back to Ungrouped
```

A ruling listed under a different main decision moves there (the dry run lists it under `moved`). Errors: `MAIN_SUBJECT_UNKNOWN` (not a lane), `MAIN_NOT_METHODOLOGY` (an execution decision), `MAIN_MEMBER_TAKEN` (already grouped; unassign it or list it in a batch file).

## (j) The review queue

```sh
expnote discuss review list [--topic T] --json      # target, statement, the user's words, the adds note
expnote discuss review confirm TOY-DEC-0012 dq:DQ-0003 --authorized-by '<the user's words>' --apply
expnote discuss review confirm --file targets.yaml --authorized-by '<the user's words>' --apply
expnote discuss review flag TOY-DEC-0014 --adds "reads 'soon' as within a week" --apply
expnote discuss review delegate --on --authorized-by '<the user's words>' --apply   # or --off
expnote discuss review list --delegated [--topic T] --json   # confirmed for the user under the setting
```

Targets: relayed words `ANN-0007`; a relayed answer `DQ-0003` or `dq:DQ-0003`; a ruling by id (`TOY-DEC-0012`), `#12`, its number, or `decision:research:12`. `review confirm` accepts any item recorded on the user's behalf that is in force and not yet reviewed, flagged or not; it refuses one that is not in force or already confirmed, corrected or rejected (`REVIEW_NOT_PENDING`) and runs only with `--authorized-by` (`USER_ONLY`). The event log records the confirmation with actor `agent-for-user` and the user's words, so it never reads as the user's own click; `rulings` shows `reviewedBy: agent-for-user`. A ruling card that stands for its relayed words or relayed answer settles them too (`alsoSettled`). `--file` takes a YAML list of targets (or `targets: [...]`). `review flag` puts an item in the queue with a note, or replaces the note; it also takes an item confirmed for the user under delegated confirmation back to the queue. Only the user corrects or rejects (Web UI). `review delegate` turns delegated confirmation on or off (rule 13a) on the user's words only; the setting row records who set it (`user-ui` or `agent-for-user`), when, and the words. `review list --delegated` lists what was confirmed for the user under it and can still be reviewed, each with `at`, `authorizedBy` and `setBy`.

## (k) Rewording and retiring your rulings

```sh
expnote discuss ruling reword TOY-DEC-0012 --decided "<closer to the user's words>" --why "drop the added scope" --clear-flag --apply
expnote discuss ruling reword --file reword.yaml --apply
expnote discuss ruling supersede TOY-DEC-0009 --by TOY-DEC-0012 --reason "0012 says it again" --authorized-by '<the user's words>' --apply
```

`reword` changes the title, decided text or reason of a ruling **you** worded that the user has not confirmed, corrected or rejected (`relayed`, `comment` and the `-unreviewed` states); same id and number, its version goes up, the previous wording stays in the decision store's event log (actor `agent`, with `--why`) and the Web UI shows "reworded by agent on <date>" with the previous wording folded. Any other ruling is refused (`RULING_NOT_REWORDABLE`): you never rewrite what the user signed off. The flag is kept unless you pass `--clear-flag` (drops the flag and its note: use it when the reword removes exactly what the note said was added) or `--adds` (sets or replaces the note); not both. `--file` takes a list (or `reword: [...]`) of `{target, title?, decided?, reason?, why, clear_flag?, adds?}`, applied all or nothing. A main decision's statement is never changed by a member reword.

`supersede` retires a ruling in force that a later ruling in force restates, on the user's instruction (`--authorized-by`): OLD becomes superseded by NEW, leaves the rulings in force and the review queue, and moves to History in the consensus record. A ruling has one basis quote, so OLD's stays reachable from NEW (`restatedFrom` in `rulings`, "Restates …" in `CONSENSUS.md`, the predecessor card in the Web UI). When NEW is in no main decision it takes OLD's place in OLD's main decision; OLD stays listed there as history. Refused: OLD or NEW not in force (`RULING_NOT_IN_FORCE`), OLD = NEW (`RULING_SUPERSEDE_SELF`), an execution decision or a different scope (`RULING_DOMAIN_MISMATCH`).

## (l) The end of a turn: briefs, items marked as handled, `turn check`

The user works in the Web UI, tells you "done, your turn", and comes back to the page. When they return, the page must already show what you found this turn and what they now have to do.

```sh
expnote discuss brief --body-file brief.md --model <your model> [--topic T] --apply   # or brief: in respond
expnote discuss turn check [--topic T] [--json]                                       # read-only; exit 0 clean, 1 with findings
```

**Brief.** Short markdown (at most 2000 characters): what you found, what changed, what the user should look at. Stored with the round, author model recorded, never edited; many per round, the newest is the latest. When it is stored it records the documents published in the topic since the previous brief and the decisions open at that moment (each marked `needs-you` or `waiting-for-agent`) and the items in the user's review queue. The topic page shows it first, above everything else, as "Latest from the agent (date) · the brief · New documents · Needs you", older briefs folded; the project home shows one line per topic with the date of the latest brief and the "needs you" count; `FEEDBACK.md` lists the briefs under the topic's section; `read` reports the latest under `latestBrief`.

**"Needs you" counts the user's work only:** open decisions whose turn is the user's, items to confirm (the review queue) and your open questions to the user. Decisions waiting for your reply to an ask-back and feedback items waiting for you are shown as yours ("waiting for the agent"), never in a "needs you", "undecided" or "to confirm" number.

**Items marked as handled.** In the Web UI the user can mark their own feedback item, or all of a round's items that wait for you, as handled ("Mark as handled"); such an item waits for nobody: `read` no longer delivers it, it leaves every awaiting count and the turn check, and the user can reopen it ("Reopen"), which delivers it again. Only the user marks or reopens; for many items you answer elsewhere, reply once with `replies: [{to: round:2-5, body: ...}]`.

**`turn check`** (also reported as warnings by `read` and in the result of `respond`); each finding carries `items` and a `remediation`:

| Code | When |
|---|---|
| `UNPUBLISHED_DOCUMENTS` | files in the topic folder named like documents (`NN_slug.md`, `NN-M_slug.md`, `reports/…`) that are not tracked: publish them, or move scratch files out of the folder |
| `ANSWER_NEEDS_FOLLOW_UP` | decisions the user answered (in the Web UI) since your last `respond` with neither a ruling made from the answer nor your reply under the decision; an answer written as a question should be reopened or replied to |
| `USER_ITEMS_UNREPLIED` | the user's items of the open round that wait for you and have no reply from you |
| `NO_BRIEF_SINCE_USER_ACTIVITY` | the user did something in the topic (answer, comment, ask-back, confirm, correct, mark as handled, a direct edit) or a document was published after the latest brief |

## `respond` file reference

Keys: `round {mode, note, close, basis}`, `cursor`, `replies [{to, body, status, refs}]`, `brief {model, body}`, `questions [{at, exact, body}]`, `relayed [{quote, about, kind, adds}]`, `decisions [{question, summary, options, link, project, answer}]` (`answer {option, text, quote, adds}`), `rulings [...]` (each may carry `adds`), `glossary [{term, definition, aliases, level, basis, model}]` (section (d2)), `settle [{id, status, basis}]`, `map [...]`, `roadmap {subjects, nodes}`, `ack` (`upto` or a list of ids). The whole file is validated first and applied in one transaction; the dry run (no `--apply`) lists what would be written under `data.written` (`data.written.glossary`: each term's id and status).

- `replies[].to`: one value or a list of values: `ANN-…` (a feedback item, an ask-back included), `relayed[i]` (words relayed in the same file), `DQ-…` (under that decision; see section (d)), `round:N` or `round:N-M` (every user item of those rounds of the topic that waits for the agent and has no agent reply; relayed words are not included). One body and optional `refs` for all; each item gets its own reply record; everything is applied or nothing is. `data.written.replies` lists every item touched, with `via` (the value that named it); a selector that names no item is refused (`ADDRESS_NOT_FOUND`). `expected_rev` is accepted only on a reply to one item; `cursor` guards a reply to several.
- `brief: {model: <your model>, body: |…}`: what you found this turn, in markdown, at most 2000 characters (`BRIEF_TOO_LONG`); math is written as in documents (`$x$`). It is stored with the round after everything else in the file, so it records the documents published since the previous brief and the decisions open at that moment. A brief is never edited: a new one becomes the latest, older ones stay listed.
- The result carries the turn check's findings as warnings (section (l)). In YAML, double-quoted strings treat backslashes as escapes (`"\times"` becomes a tab and `imes`): write LaTeX in single quotes or in a block scalar (`|`). `round.note` is the close note when `close: true`, otherwise the round's topic note.

## Generated files (do not edit; rewritten after every write)

One set per project, all in `<root>/_expnote/` (nothing is generated inside a topic folder): `ROADMAP.md` (the lanes, then "Topic maps": each topic's map with its nodes, edges and mermaid), `CONSENSUS.md` (rulings, each naming its topic or "project-wide"; headline "In force: n decisions · m ungrouped"), `DECISIONS.md` (questions, each naming its topic), `GLOSSARY.md` (once a term exists: the project-level terms, then one section per topic; agreed terms as a table of term, definition and the words it replaces, proposals listed apart as not agreed), `FEEDBACK.md` (one section per topic: its briefs, latest first, then its feedback items); with an external root also `<root>/_expnote/annotations.jsonl` (the store backup, otherwise `<project>/ops/annotations.jsonl`) `<root>/_expnote/rulings.jsonl` (methodology rulings, which then stay out of the vault's decision log) and `<root>/_expnote/main-decisions.jsonl` (the main decisions and their members). The store backup carries every table, briefs (`discussion_briefs`) and decision threads (`decision_thread`) included, so `export-store` / `restore-store` round-trip them. `DECISIONS.md` shows each decision's thread. `CONSENSUS.md` lists the main decisions by subject, each with its rulings, then the ungrouped rulings. A hand edit makes the next write warn `EXPORT_FAILED` and leaves the file alone; repair with `expnote discuss export-store --apply --force`. Files older versions generated inside topic folders (`<topic>/_expnote/FEEDBACK.md`, `MAINLINE.md`, `CONSENSUS.md`, `DECISIONS.md`) are removed by the next export when they are expnote's own (they start with the title expnote wrote, or still match what it wrote), and an emptied `<topic>/_expnote/` with them; anything else there is left alone. `doctor` lists such leftovers as `DISCUSS_TOPIC_EXPORT_LEFTOVER`.

## Summary

`expnote discuss summary template --apply` writes the editable template `discussion-summary.md` into the project's template folder (it shows up under "Project references" in the Web UI's template settings). Its `##` headings are the required sections, in order; write them in Chinese if the user does (`## 背景`, `## 目标`, …); numbering prefixes such as `1.` or `一、` are ignored when checking. Placeholders: `{{title}} {{model}} {{dispatcher}} {{date}} {{topic}} {{round}} {{reports}} {{decisions}}`.

## Worked example (invented content)

Topic `20261201_toy` was imported (one `by user:` comment, `ANN-0001`); the user has read summary 18 and typed `by user: why ok?` at the end of its line `Ok.`.

```sh
expnote discuss read --json
# items: ANN-0001 (import, marked) and ANN-0002 "why ok?" (external_edit, marked, 18_summary.md line 10); cursor 2
```

The user says in the terminal: "never overwrite an archived response, that holds for every topic." You dispatch two reports (19, 19-1), scaffold and write the summary, and publish:

```sh
expnote discuss summary scaffold --title "Wave schedule" --model claude-opus --dispatcher main --write 20_summary.md
expnote discuss publish reports/19_waves.md reports/19-1_followup.md 20_summary.md --apply
```

`round.yaml` (the `cursor` is the one your `read` returned):

```yaml
cursor: 2
ack: upto
relayed:
  - quote: "never overwrite an archived response, that holds for every topic"
replies:
  - to: ANN-0001
    status: answered
    refs: ["19 §2"]
    body: "The bound is derived in 19 §2."
  - to: ANN-0002
    status: answered
    refs: ["20 §Results"]
    body: "Because the bound in 19 §2 holds; see 20 §Results."
rulings:
  - title: "Never overwrite an archived response"
    decided: "No archive in this project overwrites a stored response."
    reason: "User constraint."
    basis: relayed[0]
    category: constraint
    level: project
decisions:
  - question: "Wave interval for the next survey round?"
    summary: "Wave interval"
    link: "20 §Results"
    options:
      - {label: "2 weeks", description: "matches report 19"}
      - {label: "4 weeks", description: "safer for large panels", recommended: true}
  - question: "Store timestamps with a time zone?"
    summary: "Time zones in timestamps"
    link: "20 §Results"
    options:
      - {label: "Yes", description: "sortable"}
      - {label: "No", description: "compact"}
glossary:
  - term: "wave"
    definition: "One survey round sent to the whole panel at once."
    aliases: ["batch"]
brief:
  model: claude-opus
  body: |
    Report 19 bounds late replies; 20 sums it up. Two questions for you: the
    wave interval and time zones.
```

```sh
expnote discuss respond round.yaml --apply
expnote discuss turn check          # exit 0: published, briefed, nothing unreplied
```

The user opens the page, answers `DQ-0002` by typing "does a time zone change the sort order?" and leaves. `read` lists it under `answeredDecisions`; `turn check` reports `ANSWER_NEEDS_FOLLOW_UP`. The answer is a question:

```sh
expnote discuss decision reopen DQ-0002 --reason "the answer is a question" \
  --reply "No: timestamps are sorted in UTC; the zone only changes how they are shown." --apply
```

Later the user answers `DQ-0001` in the Web UI and says "good, this round is done". `read` lists `answeredDecisions: [DQ-0001 …]` and a new cursor (here 4). `close.yaml`:

```yaml
cursor: 4
ack: upto
relayed:
  - quote: "good, this round is done"
rulings:
  - decision: DQ-0001
    title: "Wave schedule"
    category: direction
round:
  close: true
  basis: relayed[0]
  note: "wave schedule settled"
```

```sh
expnote discuss respond close.yaml --apply   # warns DECISIONS_CARRIED: DQ-0002 stays open
expnote discuss consensus
expnote discuss decision list --status all --format markdown
expnote discuss roadmap apply roadmap.yaml --apply   # the file of section (g)
expnote discuss roadmap
```

## Algorithm flow diagrams

Store topic-scoped Mermaid sources in SQLite and browse them in the topic's
Map tab. Diagram slugs are safe identifiers unique within a topic; the stable
primary key is `<topic-id>:<slug>`. Updates increment `version`, and archive
and restore are soft-delete operations. Each mutation is recorded in the
discussion event log. Active diagrams are exported to
`<discussions-root>/_expnote/DIAGRAMS.md`, including when the discussions root
is external to the vault.

```sh
expnote discuss diagram list [--topic <topic>] [--include-archived] --json
expnote discuss diagram show <slug> [--topic <topic>] --json
expnote discuss diagram set <slug> --title "Algorithm flow" \
  --file flow.mmd [--summary "..."] [--round 2] [--topic <topic>]
expnote discuss diagram set <slug> --title "Algorithm flow" --stdin --apply
expnote discuss diagram set <slug> --title "Algorithm flow" \
  --mermaid 'flowchart TD; A[Start] --> B[End]' --apply
expnote discuss diagram archive <slug> [--topic <topic>] --apply
expnote discuss diagram restore <slug> [--topic <topic>] --apply
```

`set` requires exactly one source option (`--file`, `--stdin`, or `--mermaid`).
Writes preview by default; `--apply` persists the SQLite change, audit event,
and generated Markdown export.
