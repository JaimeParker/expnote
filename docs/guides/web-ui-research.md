# Research Web UI

`expnote web` serves two applications from one process: the Run Registry at `/`
({doc}`web-ui-runs`) and the Research Web UI at `/research/`. The Research pages
read a research project registered with expnote: plans, exec plans, evidence,
results, execution decisions, TODOs, and the methodology page the user acts on.

```bash
expnote web                      # http://127.0.0.1:8765/research/
expnote web --demo               # the built-in synthetic sample
```

The Web UI offers three selectable language modes — **English**, **简体中文** and
**中英混杂 · Mixed** — in the language switcher in the toolbar, on both the Run
Registry (`/`) and the Research Web UI (`/research/`). The mode follows the
`?lang=en|zh|mixed` URL parameter when present, is otherwise remembered across
the two apps, and defaults to **中英混杂 · Mixed**, which preserves the original
mixed English/Chinese copy. Switching language updates the mounted page in
place without reloading or losing open forms and drafts; standard terms and
ids (for example `PLAN`, `EV`, `RES`, `SQLite`, `Plotly`) stay
untranslated in every mode. Writes are previewed
by the page and settle when you click; the CLI equivalents live in
{doc}`agent-protocol`.

## `#/` — the projects index

One panel per registered project: name, a health line (failing checks, warnings,
index age), plan counts by status, *Waiting on you*, the agent queue size, recent
runs and environment flags. A project that cannot be read shows its error code
and remediation instead of counts. With no project registered the page prints
the commands that register one or open the built-in sample.

## `#/p/<project>` — project overview

The overview is the status board. Header: project name, one health sentence
(linking to *Health*), counts of plans, decisions and TODOs.

- **Waiting on you** — execution decisions (`<PROJECT>-DEC-0001`, the plan
  decisions) that are proposed and need your approval, plus the TODOs owned by
  you. Each decision row is a link to its card. You can add a manual TODO here.
- **Plans** — every plan as a row: id, title, status, result status, evidence
  count, decision count; closed and replaced plans fold away.
- **Methodology** — the same three counts as the methodology page queue (see
  below), each a link to that page.
- **Decisions by plan** — a lane per plan with its decisions in date order: every
  open plan and the three closed or replaced last. **Show all** adds the others.
- **Latest decisions** — the newest execution decisions, grouped by day.
- **Recent runs** — runs of the linked workspaces.
- **Agent queue** — TODOs owned by the agent, grouped by kind; environment flags
  fold into the same panel.

The overview is read-only apart from TODO ticks, decision links and the
**Storage** control, which previews and then applies a move of evidence or
results between the project's local Markdown folder and split research storage.

### The two queues are not the same queue

This distinction matters, because both pages say "waiting":

| Page | What it counts |
| --- | --- |
| Project overview, *Waiting on you* | **execution** decisions (`…-DEC-…`) proposed by the agent for a plan, and TODOs owned by the user |
| Methodology page, *Your queue* | exactly three things: **Ruling pending texts**, **open Decisions** (`DSN-…`), **Decisions under review** |

An execution decision is approved on its own card (`a` approves, `r` rejects,
after a preview). A methodology Decision is answered on the methodology page or
its record page, never on the overview.

## `#/p/<project>/methodology` — the methodology page

This is where the user does the work only the user may do. The header's first
link opens the **Blueprint** page (`#/p/<project>/methodology/blueprint`, see
below); the generated **Link map** is reached from there. Top to bottom:

```{figure} ../_static/img/ui-methodology.svg
:alt: Schematic of the methodology page: the queue of three items, rulings with RUL-0001 and RUL-0002 in force and RUL-0003 awaiting Approve or Reject, decisions with DSN-0002 waiting and DSN-0001 under review, the generated mind map, and the Review complete dialog.
:width: 100%

The methodology page in the sample project `ppo`: the queue, the rulings with
one proposal waiting for you, the decision groups, the generated mind map and
the Review complete dialog.
```

1. **Your queue** — the count and one row per item, each row linking to the
   record: a Ruling text waiting for approval, an open Decision that is the
   user's turn, a Decision under review. `没有等你做的事。` when it is empty.
2. **Rulings**, in four sets: *subject*, *constraints*, *main-line*,
   *evaluation*. Each card shows the text in force. A pending proposal adds a
   "proposed: new text" block with the reason, the topic and **批准 / 驳回**
   (approve / reject); the act names the text id the page showed, so a text
   changed meanwhile is refused and the page reloads. Above 15 Rulings in force
   the page prints a soft-limit note.
3. **Decisions**, in four groups: *waiting for you* (one button per option, plus
   an optional sentence you can type with the act), *under review* (keep, change,
   reopen), *decided* (grouped by topic, folded, reopen), and *decided by the
   agent under a published method* (the method reference is shown; reopen). The
   project home counts these three kinds only.
4. **Questions** (open, with the Findings that answered them) and **Risks** (with
   their fallback and the Decision they hang on).
5. **Plans you requested** that no record links yet: read only, and the
   prediction is labelled as the agent's, never yours.
6. **Topics** (full width) and a link to the generated mind map.
7. **Footer** (folded): *working agreements* and *glossary*, each item with
   agree / reject while it is a proposal and retire once agreed; a term that
   refines a project-level term is shown with what it refines. See
   {doc}`../concepts/glossary-terms`.
8. **Archive** (folded): old rulings, `DQ-` decisions, topic maps and roadmap
   nodes, searchable by old id. Read only; shown once the project is adopted.

A chip in the header says `尚未 adopt` (not adopted yet) on a project that still
uses the old model; the old write endpoints are refused there
({doc}`upgrade-and-rollback`).

## `#/p/<project>/methodology/blueprint` — the Methodology Blueprint

The **Blueprint** page is the primary whole-picture view of a project's method
(the first link in the Methodology header); see {doc}`../concepts/blueprint`. It shows an ordered pipeline of
steps in a phases × parts grid, each step pointing at the Rulings, Decisions,
Questions and Risks behind it. Step states are always computed live from those
records and never stored; approving or rejecting a version never edits a
record. The generated **Link map** stays available from the Blueprint's
secondary **Link map** button (`#/p/<project>/methodology/map`).

Four sections top to bottom:

1. **Where we are** — the **Version to build first** line (settled / total `now`
   steps; `scope: later` steps are postponed and never counted) and the same
   steps in two views, chosen with the **Flow | Table** switch (Flow is the
   default; the choice is remembered in the browser). Every step is one line:
   its state symbol (`●` settled, `◐` not confirmed, `◇` only in a document,
   `○` open, `↻` under review, `≠` in conflict, `✕` missing, `◷` postponed),
   then its **short label** (the title cut to fit when it has none; inline
   `$…$` math is rendered). Steps needing attention are set in heavier type,
   and a small `!` marks an open Risk on the step. Hovering or focusing a step
   (or tapping it on a touch screen) shows a card with the full title,
   summary, state words, record ids and the other phases it applies to; a click
   opens exactly that step in the pipeline outline, unfolded and scrolled into
   view. A step that applies to several phases appears in each of them, marked
   `→` as carried over, with its real state. *Flow* shows the phases as
   columns joined by arrows, each header saying "n of m settled", with the
   parts that have steps listed once each and a "Carried over" group last;
   crowded phases get a wider or two-column box and the phases stack on a
   narrow screen. *Table* is the parts × phases grid; empty cells stay blank
   and a part holding only `later` steps has no row (one quiet line under the
   table names such parts). `later` steps sit in one compact band. The one
   **Hide later steps** switch on the page lives here; the band and the later
   steps in the pipeline follow it.
2. **The pipeline outline** — phases in order with their steps (title, summary,
   symbols, linked records, open-risk marks, staleness "text may be out of
   date"). An open or under-review Decision on a step can be answered inline on
   its card. **Needs attention** heads the section and lists the steps whose
   state is `open`, `in_conflict` or `missing`. Clicking anywhere on a step's
   row (except its links, chips and buttons) opens or closes it; the row's
   `▸` button does the same from the keyboard. A **Comment** pill on the row
   shows how many comments the step has (an amber **Draft** while text is
   unsent) and opens the step with the cursor in its comment box.
3. **What changed** — a waiting proposal (one at a time) with its reason and a
   step-by-step diff, and **Approve** / **Reject** buttons; the user's own click
   records their words, and the approved version becomes an immutable snapshot.
   Approved versions stay browsable by version (the current one is already
   the page, so it has no *View* button), with a diff between any two.
4. **All records sorted** — every live Ruling, Decision, Question and Risk once.
   The section is folded by default with a count per group; *Not placed* stays
   open whenever it is non-empty. Groups: *Not placed*, *Defines a step now*,
   *Later stage*, *Parked*, *Principle*, *Overtaken* and *Closed*. Each row
   links to its record and names the steps it backs.

When no Blueprint exists yet the page shows the command an agent runs to
propose one. A step or record row accepts the user's comments; they reach the
agent under `blueprintComments` in `methodology inbox`. A proposal never
approves itself: the user reviews, optionally edits, then approves or rejects
it on this page. A step's **Edit this step** form (short label, place within
its phase, summary and the other text fields) works from the waiting proposal,
or starts a new proposal from the approved version when none waits. A page whose versions moved meanwhile is refused with
`PAGE_STALE` (HTTP 409) and reloads, like every other write on the Research
Web UI.

## `#/p/<project>/m/<id>` — a record page

Any id opens: `RUL-`, `DSN-`, `QST-`, `FND-`, `RSK-`, `WA-`, `TERM-`, a `BAT-`
batch, a `DOC-` document, and on an adopted project the old ids (`PRJ-DEC-0103`,
`DQ-0025`, `MD-0001`, `map:<topic>:N4`, `roadmap:R1`, and the short forms `#103`,
`N4`, `D103`). The page shows:

- the record body (a Decision's question and options, the chosen one marked);
- **your words** — what the store kept as the user's, verbatim, with the dialog
  it came from;
- **Migrated standing** — for a record the old model decided, shown as migration
  text and never as a sentence the user wrote;
- **Links** (in and out, with the relation and a note) and **Sources** (kind,
  title, anchor, and a `changed` / `not found` state);
- **Trace** for a Decision: its Findings for and against, the plans that test or
  produced it, dependents, and what it supersedes;
- **Archive** and **Successors** for an old id: the read-only row and what
  replaced it (or `已归档，无接替。`);
- **History**: every event with actor and time.

An ambiguous short id (`N4` in two topics) answers `AMBIGUOUS` with the
candidates instead of guessing.

## `#/p/<project>/methodology/map` — the generated mind map

This is the generated link map, reached from the Blueprint page's secondary
**Link map** button (`#/p/<project>/methodology/map`), with a back link to the
Blueprint. Nothing is stored: the map is built from the live links on each load. Nodes are
laid out in bands by kind (*Rulings*, *Decisions*, *Questions*, *Risks*, *Plans*,
*Findings*), and inside a band by set or by topic. An edge is a live link between
two nodes. Options add each node's sources as leaves, and orphans (nodes with no
edge) are listed rather than drawn. On an adopted project the old topic maps and
the roadmap appear in an archive area, read only.

## `#/p/<project>/methodology/topic/<topic>` — a topic page

Panels, in reading order:

- **Latest from the agent** — the newest brief, above everything else, with the
  documents published since the previous brief and the decisions that need you.
- **Rounds** — one card per round, `#3` and its mode; an open round carries the
  *close this round* control: an optional note, an optional sentence recorded as
  your words, then the close. Open decisions of that round stay open and are
  reported as carried.
- **Documents** — every document of the topic with its kind and number.
- **Raised here** — Rulings proposed in this topic, Decisions, Questions, Risks
  and Findings (a Finding marked "no consequence" says so, with the reason).
- **Annotation batches** — one row per batch and what it asks of the agent
  (`已交给 agent：rewrite`, `已交付：DOC-0004 v2`, `你的笔记`,
  `已发布，尚无指示`).
- **Old-model panels** (an adopted project shows them read only): undecided
  `DQ-`, decision questions, old rulings.
- **Find in topic**, the topic **Glossary** (agree / edit and agree / reject;
  agreed terms fold with retire), and **Algorithm Flow** diagrams stored for the
  topic.

Removed in the current model, so do not look for them: the confirm queue, the
"confirmed for you" panel, current rulings, carried-forward feedback, *mark as
handled*, round approvals and the topic comment form.

## `#/p/<project>/methodology/doc/<DOC>` — a document page

The version selector lists every stored version; the diff view compares two of
them. A version that was fixed in place reads `· fixed N×`. A new version leaves
annotations on the version they were written on — they are history, not carried
forward. A fix of a version keeps them on it (see
[Editing a document](#editing-a-document-fix-this-version-or-save-a-new-one)).

**Saving an annotation shows it to agents at once; Review complete hands it
over.** The fields and delivery rules are in {doc}`../concepts/annotations`.
**Save** (`POST …/docs/{id}/annotations`) publishes the annotation with no batch:
agents read it and may reply, but the document is not revised for it, and a new
version is refused (`DRAFTS_PENDING`). You can edit or delete it (`PATCH` /
`DELETE …/annotations/{id}`) until it has a reply or has been sent. **Review
complete (send N annotations)** then shows the unsent annotations, ticked,
two checkboxes — **rewrite** (the agent gives this document a new version) and
**research** (the agent writes a new document in the topic) — and a **note** for
the agent, and sends `POST …/docs/{id}/review` with
`{versionSeq, request: {rewrite, research, note}, counts: {send: 3, notes: 0},
selection: [{id, expectedVersion, body?, intent?, category?}]}`. Drafts left from
earlier versions of expnote are listed and sent the same way:

- every ticked annotation whose category is not `note` goes into **one**
  published batch, instructed with the request. That batch accepts any delivery,
  so the agent closes it with `doc publish --for-batch` (rewrite), `doc new
  --for-batch` (research), `batch deliver --records`, or `batch deliver --ack`
  — ticking neither box means "just read these";
- ticked legacy `note` drafts become a separate batch, kept as **your notes** and
  closed at once (a note saved now is settled on save and is not listed);
- with only notes, only the notes batch is created, and the dialog's request
  controls are hidden: asking the agent to rewrite or research, or leaving a
  note, with nothing to send is refused (`USAGE_BAD_OPTION`, `422`) since there
  is nothing for the agent to act on.

Each annotation's **category** says what that one annotation asks of the agent
(you can change it until the annotation is answered or sent):

| Category | What it asks for | Wrapped in |
| --- | --- | --- |
| `read` (default) | read it; the agent acknowledges with `batch deliver --ack` | the send batch |
| `dispatch` | do the work the annotation's body describes | the send batch |
| `revise` | a new version of this document | the send batch |
| `note` | nothing: it is kept as your notes and closes at once | a batch of its own |

The publish request, like a category, is a reserved internal key (`request:send`),
fixed in code and never listed in the publish dialog: renaming, disabling or
making a dialog option require text changes only batches published with that
option, never what a request or a category authorizes. An option keyed `read` or
`dispatch` that a store already had keeps working for its own batches, and the
older payloads (`{action, shownActions}`, `{byCategory: true, counts}`) still
publish the way they did.

Counts that no longer match the selection are refused
(`BATCH_DRAFTS_CHANGED`, `409`); an annotation that changed or was sent meanwhile
is refused (`BATCH_SELECTION_CHANGED`). Reload the page and send again. The
response is `{batches: [...], settled: [...]}`, and the batch the request made
carries it (`request: {rewrite, research, note}`; `category` stays `null`). The
click is recorded as your words:
`Publish 3 annotations: rewrite + research; note: …`.

Cancel or Escape closes the dialog without sending. Afterwards each batch
shows `已交给 agent：read` or `已交给 agent：rewrite + research`, then
`已交付：DOC-0004 v2` with a link to the version, or `你的笔记` for the notes batch
(and once a `read` batch is acknowledged). A batch published before the dialog
existed is shown as history.

**Ask now.** Select text and ask a question without publishing anything: the page
posts `…/docs/{id}/asks` with `{expectedSha256, anchor, body}` (and `versionSeq`
when the page knows the version, which keeps the ask on the version it was asked
on even when the same text is stored twice) and stores the
annotation **published at once** with `ask: true` — no draft, no batch, status
`open`. The agent sees it on its next `methodology inbox` under `asks`, answers it
with `methodology reply` (which marks it answered and takes it off that list),
and your own reply in the thread puts it back; settling it closes it. It is
allowed on any version the page lets you annotate, an older one included, and it
is never part of a batch: `doc show --annotations` lists the asks on the shown
version apart under `asks` -- every one, answered or not -- and `methodology
inbox` lists only the ones still waiting for the agent.

The agent answers an annotation in the reply box (Markdown and LaTeX are
rendered), from the CLI with `methodology reply DOC-0042/ANN-1 --body-file F`
recording an `--outcome`, or settles a legacy annotation with `--status
settled` — a `read` batch closes when all its annotations are settled (or
dismissed). On a workflow-v2 annotation a fulfilling reply leaves it `answered`:
it shows as unread until you read it, and then nothing waits for you. You may
follow up or settle it; `methodology confirm-delivered` lets the agent settle it. The option set the categories map to is
fixed in code; the dialog's options are data (`methodology batch-actions set`,
on the user's words) for the legacy publish path, where an option can be
renamed, disabled, or made to require text. A batch published before categories
existed has `category: null`, so the page shows the option's saved label.

Each annotation is a chat-style thread with avatars, and the same page lets you
reply over text that already has a thread, pick among several threads on one
highlight, and edit or delete your own unanswered message; Overview and Runs
pages do the same, without batches. Avatars are set in **Settings → Personal → Avatars**
({doc}`settings` describes the whole page).
See {doc}`../concepts/annotations`.

### Diagrams in documents

A ```` ```mermaid ```` fence renders as a diagram card in every Markdown view —
methodology documents, Plan, Evidence, Result, Analysis, notes — not only in
Runs. The card is always the text column's width, with its controls in a strip
above the canvas, and as tall as the diagram's shape (160 px to 60% of the window);
the diagram is fitted and centred, never enlarged past its own size. Drag to pan; **Ctrl/⌘ + scroll** (or a
trackpad pinch) zooms — a plain scroll still scrolls the page, with a one-line
hint the first time. On the card, `−`/`+`/`Fit` and double-click zoom and reset;
**Expand** opens the diagram in a viewer where a plain wheel zooms (Esc or a click
on the backdrop closes it); `⋯` holds **Source** and **Copy source**. With the
canvas focused: `+`/`−` zoom, `0` fits, arrow keys pan. On touch the page still
scrolls while the diagram is fitted; two fingers pinch. A diagram Mermaid cannot
parse shows "Couldn't render diagram: …" with its source and a Copy button.

The fence's own text stays in the page (visually clipped), so annotations anchored
near a diagram keep their place; the diagram itself cannot be annotated.

## Round close and the export bundle

Closing a round is the user's act. The topic page stores the optional sentence as
the user's words, then writes the export bundle if a directory is set
(`methodology export-dir --set DIR`). The page reports the files written; without
a directory the close stands and reports `EXPORT_DIR_UNSET`, and a bundle that
fails to write reports `EXPORT_FAILED` without undoing the close.

## Stale cards and timeouts

Every page write carries what the page showed. Two refusals matter in daily use:

- **`PAGE_STALE` (HTTP 409)** — the card changed since the page loaded it (a
  round number moved, a dialog's options changed, a term was reworded). Nothing
  is written; the page reloads and asks you to look again.
- **`TIMEOUT`** — a write that took longer than 30 seconds. The page cannot know
  whether the act was recorded; it keeps its state and tells you to reload before
  acting again.

A click on a card with a request still pending sends nothing, so double-clicking
an approve button cannot approve twice.

## Keyboard shortcuts

Press `?` to show the list. Keys do nothing while you type in a field.

| Keys | Action |
| --- | --- |
| `/` | focus the search box |
| `j` `k` | next / previous item in a list |
| `Enter` | open the selected item as a page |
| `Esc` | close the preview or the help, or leave the search box |
| `[` `]` | previous / next tab on a plan |
| `a` `r` | approve / reject the selected proposed decision (a preview comes first) |
| `?` | show or hide the shortcut help |

## Editing a document: fix this version, or save a new one

**Edit** on a Plan, Evidence, Result or Analysis page, and on a Runs document
(`#/doc/<id>`, {doc}`web-ui-runs`), opens the text in a form. Once the document
has a recorded version, the form saves in one of two ways:

- **Fix this version** (the default) amends the current version: for a typo, a
  wrong number or another small correction. The version number stays, and the
  original text of the version is kept.
- **Save as new version** stores the next version: for a substantive rewrite.
  Annotations stay on the version they were written on.

A document with no recorded version has one plain **Save**. To record text that
was changed outside the form, the version bar offers the same two choices (**Record
this version** while nothing is recorded).

After **Fix this version** the annotations follow the edit to where their
passage is now. For an annotation on `converges in 200 steps`:

| | Text of v3 | The card |
|---|---|---|
| Before the fix | The policy converges in 200 steps. | highlights "converges in 200 steps" |
| After the fix | The policy converges in 2000 steps. | highlights the new words and shows "converges in 200 steps → converges in 2000 steps" |

If the whole passage was deleted, the card stays and is marked **Passage
removed**.

## The rest of the project

- **Plans** (`#/p/<p>/plan/<id>`) — the lifecycle rail, the next step with its
  unmet gates, and a tab rail: *Decisions*, *Evidence*, *Results*,
  *Analyses* (analysis pages that belong to the plan), *Exec*, *Runs*,
  *Related*, *Issues* (open items, deviations, check findings).
  *Waiting on you* in the rail lists the plan's open items that are yours.
- **Evidence** (`#/p/<p>/ev`) — one row per evidence page, named by its plan
  (`EV-<plan id>-<n>`), with a figure
  thumbnail, its label state and its appendix. Clicking a figure opens the viewer
  (zoom, drag, `←`/`→` to change the crop) where you read it and,
  if you wish, fill its labels yourself (normally the agent does).
- **Results** — reached from a plan's *Results* tab or the note page: read, then
  *Pass review* or *Return for revision* (a return needs remarks).
- **Decisions** (`#/p/<p>/decisions`) — every execution decision, filterable;
  engineering decisions have their own page. Approve and reject from a card.
- **TODOs** (`#/p/<p>/todos`) — derived items and manual ones, split by owner;
  add, tick and drop.
- **Search** and **Health** — the search page; the health page lists the same
  findings as `expnote check` (failures and warnings by default) beside the
  `doctor` flags with their remediation.

## See also

- The command side of the same loop: {doc}`agent-protocol`.
- Methodology records as a model: {doc}`../concepts/methodology-records`.
- Runs, docs and charts: {doc}`web-ui-runs`.
- Every setting and its scope: {doc}`settings`.
