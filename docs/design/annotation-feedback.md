# Annotation feedback for iterative discussion: requirements

> Superseded in part by the methodology design: a document's text is kept in the discussion store (`doc_texts`), not in a file. Publishing writes no file. A document's file is written by `methodology doc export`, and a folder imported from elsewhere is copied into the topic folder by `discuss import`; `discuss export` writes the generated export files, and `promote` (the user, in a terminal) copies a closed round into the vault. A file changed on disk is read back only by `methodology doc import-comments` (`by user:` comments); see `docs/guides/discussion-agent-guide.md`.

Status: DRAFT r1, requirements and evidence only. No design, no code. For the agent that owns expnote.
Date: 2026-12-02. Author: Claude Sonnet 5.5 (`claude-sonnet-5-5`), subagent dispatched by the main session at the user's request.
Notation: **[FACT]** read in a file or run output (source given); **[OBSERVED]** seen in the repo state on 2026-12-02; **[NOT VERIFIED]** not checked or not found; **[PROPOSAL]** a requirement written by me, not yet confirmed by the user.

## 0. The request (paraphrased)

> A side feature: expnote should support iterative discussion with annotation feedback. Annotating must be easy for the user and easy for an agent to read; t3code is a suggested reference. Write down what is inconvenient in the current flow and progress (for example: every round needs `git diff` and a commit to keep the original version, and the user must change files through git before the added parts can be seen; annotation in t3code is friendly to the user). The expnote agent will develop it later.

This is a side feature. Goal: expnote supports "iterative discussion + annotation feedback"; annotation is easy for the user to make and easy for an agent to read.

## 1. The current workflow

Lives in a private, markdown-only repository (one branch of it). Its rulebook, section "Output conventions" [FACT]:

- one dated folder per discussion (`discussion/<YYYYMMDD>_<topic>`), files numbered;
- sub-agent research documents go in `reports/` inside the round folder; each round ends with exactly ONE summary document at the top of the folder that answers the user's previous annotations by topic and quotes each annotation verbatim; no separate reply document;
- every file starts with an author block (model, dispatcher, date, status);
- reading user annotations: "the user may edit the file directly; use `git diff` to find the changes; or the user may only speak in the terminal. After replying, first discuss with the user what you plan to do, then research";
- formulas use `$...$` / `$$...$$`; no bare `|` inside table formulas.

One round, as it runs today:

1. The main agent session discusses with the user and dispatches sub-agents (literature research, derivations). Each writes one report into `reports/`.
2. When all reports are back, the main session writes the one summary. It quotes annotations, groups answers by topic, ends with a hand-made table "annotation -> section that answers it". Statements are labelled by hand: settled by the user (quoted) or "未确认" (unconfirmed, the main session's view).
3. The user reads the summary (rendered, with LaTeX and tables) and annotates the raw markdown file: paragraphs starting `by user:` under the passage concerned; in the previous round also free sentences typed into the middle of a paragraph or into table cells, with no marker.
4. The agent runs `git diff`, tells the user in the terminal how it reads each annotation and what it plans to research; the user approves in the terminal; sub-agents are dispatched; back to 1.

Example folder: one dated discussion folder of that repository [OBSERVED]: `01_...md`, `02_recap.md`, `03_summary_reply_to_02.md`, `reports/04..06` committed, `reports/09_...md` untracked (written by a sub-agent of the main session for the round in progress; reports 07 and 08 of the same round were still being written).

## 2. What is inconvenient, with evidence

Each item: the problem, then what was observed.

1. **A commit is needed to keep a baseline.** To make later additions visible the user must commit the agent's documents first. [OBSERVED] `git log` shows a commit made only for this purpose; the reflog shows a second one that was undone (`reset: moving to HEAD~1`) when documents were restructured. The old documents of that undone commit survive only as an unreachable commit.
2. **"What did the user write" is only inferable from `git diff`, and the state is fragile.** [OBSERVED] On 2026-12-02 the user's `by user:` annotations on two documents were already inside one commit, so `git diff` and `git diff --cached` were empty; only the commit diff still separates them, and only for one of the two documents. After one more commit, nothing in the file tells agent text from user text except the hand-typed `by user:`.
3. **Unmarked annotations.** [OBSERVED] In one document the user's additions are plain bullets and sentences (free remarks in Chinese), some appended inside the agent's own sentences in a table cell, one ending a cell without the closing `|`. Without the diff they are indistinguishable from agent text.
4. **`git diff` mixes annotations with unrelated edits.** [OBSERVED] One commit carries the user's edits to the rulebook file in the same diff as the annotations on a document.
5. **Anchoring is positional only.** An annotation is "the paragraph after this one" or text typed into the middle of a line. It cannot name one sentence, one table cell or one formula. Table cells are awkward: [OBSERVED] two user remarks sit at the end of table rows of 02 (§3 table), where a missing `|` breaks the row.
6. **No thread.** The agent's answer to an annotation lands in the NEXT document. [OBSERVED] the answer to the annotation in 02 §4.2 is in 03 §2, and the user's next annotation on it is again in 03; one topic runs 02 -> 03 -> next summary.
7. **No per-annotation status.** Nothing says open / answered / needs research / settled. The agent builds the table "annotation -> section" by hand each round to prove nothing was skipped (03 ends with such a table).
8. **Agent questions to the user are untracked.** [OBSERVED] One document asks twice for an annotation ("if you mean X, please annotate", line 35; "if I misread, please annotate", line 134); no mechanism records whether they were answered. In the following annotations I could find no answer to either.
9. **Verbatim quoting is manual.** Quotes are copied from the diff by hand. [OBSERVED earlier in this round] a quote once drifted between straight and curly quotation marks.
10. **Rulings are hand-carried.** User rulings made through annotations are copied into a separate decided record and a handover file by hand. A misattribution (a proposal recorded as the user's when it was the assistant's) was found later [reported by the main session; not re-verified by me].
11. **Old versions need a commit.** Merging two documents into one: the old ones survive only in the undone commit (item 1), and a research report still cites sections of the deleted document [reported by the main session; not re-verified].
12. **Terminal-side decisions leave no trace.** The plan approval step (workflow step 4) and answers given in the terminal question dialog are not stored next to the documents.
13. **Conventions are enforced by hand.** Author block, numbering, `reports/` layout, status labels. Agent context is compacted in long sessions, so "which annotations are processed" lives only in the agent's memory.
14. **Several sessions write into one round folder with no coordination.** The top-level `01_...md` is a report that a different main session dispatched into this folder; the session running the discussion found it there and had to read and check it before use [reported by the main session]. It also sits at the top level, so the "reports in `reports/`" rule is not uniformly kept [OBSERVED]. Within one session, several sub-agents write reports in parallel: [OBSERVED] `reports/09_...md` existed while 07 and 08 were still being written, and file numbers are assigned by hand in the dispatch prompts.
15. **Read rendered, annotate raw.** The user reads rendered markdown (LaTeX, tables) but must annotate the source text.

## 3. t3code

### 3.1 What it is

- T3 Code, repository `pingdotgg/t3code`: "The open-source control plane for coding agents"; runs Claude Code, Codex, Cursor on the user's machine behind one interface (desktop, web, phone); each thread can use its own git worktree. Source: https://github.com/pingdotgg/t3code (fetched 2026-12-02) [FACT]. The README page does not describe any annotation feature [FACT: fetch result said so].
- It is installed on this machine: a local runtime directory holds the `t3` binary and the web client bundle `client/assets/*.js` (minified). I read the bundle, not source code. All claims in 3.2 come from that bundle and are [FACT: local bundle] unless marked. I did not find a documentation page for the feature; a web search for "t3code diff comments review annotations" returned nothing about it, and a blog on a T3 Code review workflow (https://flaviocopes.com/t3-code-after-alpha.md) says feedback goes as thread messages and does not mention inline comments [FACT]. So the behaviour below is read from the shipped client, not from documentation.
- I did not run the application, so how it LOOKS and feels is inferred from UI strings and class names, not seen.

### 3.2 The annotation features found in the bundle

T3 Code has several distinct "attach context to the next message" kinds in the composer draft: `terminal`, `review-comment`, `preview-annotation` (browser-preview annotation with screenshot and element info), `thread`, `file`, images, and `response` (citation of an assistant reply). Three are relevant:

**(a) Review comments on a diff or a file ("review-comment")**
- Created by: selecting a line or range in the diff panel or the file preview; a comment box opens ("Comment on lines {rangeLabel}", placeholder "Add a comment…", a delete button). Component `DiffCommentAnnotation`; the same `reviewComments` list is used by the diff panel and the file preview panel. A per-pull-request variant exists ("{count} comments pending", "Comment on {pull request}").
- Anchored to: file path plus a range (`filePath`, `startIndex`, `endIndex`, `rangeLabel`) inside a section (`sectionId`, `sectionTitle`), plus a copy of the selected diff/code text (`diff`, `fenceLanguage`).
- Shown: inline under the selected lines, as a block with a left border, styled differently from code; the comment is a pending draft attachment; the composer shows it as a labelled chip (`Review: <file> <range>`).
- Reaches the agent: the pending comments are part of the message sent with the next prompt. In the prompt text the bundle renders each as: `file: <path>`, `range: <label> (<start>-<end>)`, `section: <title>`, `comment:` + text, then a fenced block of the selected code (client function serialising kind `review-comment`; the parser reads `<review_comment filePath=".." sectionId=".." startIndex=".." endIndex=".." rangeLabel="..">` followed by comment text and a fenced block). I did not capture a real sent prompt, so the exact final wire text is [NOT VERIFIED]; the structure above is.
- Comment threads, resolution or replies for these local comments: not found. (Strings "Resolve", "Approve", "Request changes", "Discard this comment" belong to the pull-request review UI against the code host, not to local review comments.) Whether a sent review comment stays visible next to the code afterwards: [NOT VERIFIED].

**(b) Comment on selected text of a response** — strings "Comment on selected text", "Add comment to citation", "Enter to save the citation comment; Command/Ctrl+Enter to save and send; Shift+Enter for a new line." Select text in an assistant reply, add a comment, send it with the next message. This is the closest match to "annotate agent text while reading it". What the cited text and anchor look like on the wire: [NOT VERIFIED].

**(c) Preview annotation** — annotate a rendered browser preview (elements, drawings, screenshot reference, "requested visual changes"). Relevant only as precedent for annotating a rendered view rather than source.

### 3.3 What to take from it

Observed design traits (not decisions): annotate on the view the user already reads; selection -> small comment box -> chip; annotations are structured objects (file, range, quoted text, comment) that become prompt text in a fixed shape; they accumulate as a draft and go out together with the next message.

### 3.4 Open point

The user said "t3code的批注能力". Which of (a), (b), (c) they mean, I cannot tell; (a) and (b) both fit. Listed as question Q1.

## 4. Requirements

Each is observable behaviour with an acceptance check (AC). IDs are stable so the implementing agent can reference them. All [PROPOSAL] until the user confirms.

### 4.1 For the user

- **U1 Annotate on the rendered view.** Select text, a table cell, or a formula in the rendered document in the Web UI; a comment box opens; saving creates an annotation. No git, no editing the raw file. AC: in a document with a paragraph, a table and a `$$...$$` formula, create one annotation on each from the rendered page; each is stored and re-displayed on its target after reload.
- **U2 Own annotations are distinguishable from agent text automatically.** AC: after any number of file commits or edits, the page shows each annotation as the user's, with author and time, without the user typing `by user:`. Document body text is never altered by creating an annotation.
- **U3 The agent's reply sits next to the annotation (thread).** AC: when an agent replies to annotation A, the reply appears under A on the same page; a later user follow-up appears in the same thread; the thread survives new document versions.
- **U4 Open items visible.** AC: a view lists, per round and per document, annotations by status (open / answered / needs research / settled) and agent questions awaiting the user; an unanswered agent question stays listed until answered or dismissed.
- **U5 Earlier versions kept without a commit.** AC: every saved document version is retrievable and viewable (and diffable against the current one) in the UI with no git operation; annotations show which version they were made on and still point at their quoted text after a new version (see U5a).
- **U5a Anchors survive edits.** AC: after the agent rewrites the document, an annotation either still sits on its quoted text, or is marked "orphaned" (with the original quote and the version it was made on) and stays readable. It is never silently dropped or moved to unrelated text.
- **U6 Mark an annotation as a ruling.** AC: the user can flag an annotation as "settled by the user"; it then shows as such, and the agent interface returns it with that flag.
- **U7 Terminal-side approvals recorded.** The user's approval of the agent's reading/plan (workflow step 4) is visible next to the round (see A5). AC: after approval, the round page shows who approved what and when.
- **U8 Rendering.** LaTeX (`$...$`, `$$...$$`) and tables render in the view where annotations are made; annotating a formula or a cell does not require seeing source.

### 4.2 For the agent

Interface consistent with expnote's existing agent interface: CLI, `--json`, deterministic output, mutating commands write audit events (AGENTS.md).

- **A1 List new annotations.** One command returns annotations not yet read by this agent. Each item has: stable `id`; `document` (stable id and version); `anchor` (quoted text verbatim, plus location: section path and character offsets or table row/column or formula index); `author` (user or agent id, with model); `created_at`; `body` verbatim; `thread` (parent id and replies); `status`; `ruling` flag. AC: create 3 annotations in the UI, run the command, get exactly those 3; run again, get none; ids are identical across runs.
- **A2 Read state persists.** "New since last read" is stored by expnote per reader identity, not in the agent's context. AC: after the agent process is restarted with an empty context, the command still returns only unread items; a `--all` or `--since` form returns older ones.
- **A3 Reply, status, ruling.** Commands: reply to an annotation; set its status; (user-side only) set ruling. AC: each writes an audit event and is reflected in the UI within one reload.
- **A4 Verbatim text without copying.** Annotation body and quoted anchor text are retrievable byte-exact (including quotation marks and formulas); the summary document can reference an annotation by id and the UI renders the verbatim body. AC: round-trip comparison of body bytes equals the typed text for a body containing straight and curly quotes, `$$` formulas and a `|`.
- **A5 Record an approval.** A command records "the user approved X on this round" (plan or reading), with reference to the annotations it concerned. AC: appears in the round page and in the JSON listing.
- **A6 Context loss safe.** All state in A1-A5 is queryable from expnote alone. AC: an agent with no memory can reconstruct which annotations are open and which agent questions are unanswered from two commands.
- **A7 Agent-asked questions are first-class.** A command posts a question to the user bound to a document anchor; it has status and appears in U4. AC: posting, answering in the UI, and listing with `--json` round-trips.
- **A8 Several writers, one round.** Several agent sessions write reports into one round without overwriting each other; the one-summary rule can be checked. AC: two concurrent report writes both persist with distinct ids and each records its own author; writing the same id twice is refused with a clear error rather than overwriting.
- **A9 Stale-read safety.** Replies and edits against a document version that has since changed report the version mismatch, so an agent does not answer an annotation using a stale anchor.

### 4.3 Also required

- **P1 Provenance as data.** The author block (model, dispatcher, date, status) is structured fields stored with each document and each version, shown in the UI and returned in JSON; it is not parsed back out of prose.
- **S1 Statement status.** Settled-by-user versus unconfirmed (main session's view) is a per-statement or per-block mark that survives edits and appears in JSON. Minimum: a statement is "settled" only through a user ruling (U6), so the mark cannot be set by an agent alone. AC: an agent command cannot create a "settled" mark; the UI can.
- **R1 Round structure.** A round is a dated folder concept with reports (agent-written, one per dispatch) and exactly one summary. AC: a check reports a round with zero or two summaries, a report outside `reports/`, or a missing author block; the table "annotation -> answering section" can be generated from annotation ids and the summary's references, not typed.
- **R2 Rendering.** Markdown with LaTeX and tables renders as the user reads it today (the discussion files use `$...$`, `$$...$$`, and tables with formulas).
- **F1 Plain files stay.** The documents remain plain markdown on disk, readable and diffable by `git diff`/Obsidian; annotations must not require markup inside the body. If annotations are also exported to disk, it is a derived, deterministic file (compare `ops/decisions.jsonl`).
- **F2 No loss on sync.** Annotation state is backed up the same way other expnote records are (see section 5).

## 5. Relation to what expnote has today (observations, not decisions)

- **Two kinds of storage** [FACT: `AGENTS.md`, `docs/research-vault.md` §1]: SQLite is truth for records; the vault holds authored markdown; run workspace state lives outside the vault. Decisions and manual TODOs are SQLite records with a deterministic JSONL export into the vault (`ops/decisions.jsonl`, `ops/todos.jsonl`) and an `EXPORT_DIVERGED` check. Annotations look like the same kind of record (authored by people, immutable text, status moves, event log).
- **Web UI** [FACT: `docs/research-vault.md`; `docs/design/research-layer.md` non-goals]: the GUI is "read-mostly" with a small write set; "No rich Markdown editor in the GUI. Prose is edited in Obsidian or by agents." Run and doc pages have Edit/Save controls (`docs/agent-quickstart.md`). KaTeX is shipped under `expnote/research/static/katex/`. Rendering already exists, so U1/U8 would add selection and a comment box to an existing rendered page; this reverses nothing in the design doc but the non-goal sentence on editing should be read.
- **Existing inline review precedent** [FACT: commit `71326ac "Improve Research document layout and inline figure review"`]: `expnote/research/static/image-viewer.js` was extended for inline figure review; I did not read how it stores anything.
- **Write layer** [FACT: `docs/design/research-layer.md` §2.3, 8]: tool writes to vault files are compare-and-swap on sha256 and refuse recently modified files because other writers (Obsidian, agents) exist; `check` validates invariants afterwards; there is a pre-image journal for migration deletes (`expnote/research/migrate.py`, `layout.py`). Version history (U5) could reuse this idea; I did not check whether a general per-document revision store exists (`index.py` line 476 lists a `revisions` name among state dirs; `lifecycle.py` has `revisions` of sha values). [NOT VERIFIED] whether these are usable for U5.
- **Agent interface** [FACT: `docs/agent-quickstart.md`, `AGENTS.md`]: `--json` everywhere, deterministic output, audit events to `events.jsonl`, the `{{ chart:... }}` and `[[run_id]]` placeholder conventions in doc bodies, `expnote guide agent --json`. New commands would be expected to follow these, and be added to the guide.
- **Legacy document records** [FACT: README]: `doc add/update/show` keep a body in SQLite; research notes are files in the vault. Annotation targets can be either; whether the discussion rounds are vault notes, doc records or a new entity is open (Q3).
- **Gap** [OBSERVED]: no `annotat`/comment feature exists in the Python or JS code that is about review (grep over `*.py`/`*.js` hits only incidental uses of the word "comment"). No concept of a "round" or a "report/summary" exists.

## 6. Open questions for the user

- Q1. Which t3code feature do you mean: (a) comments on diff lines / file ranges, (b) comment on selected text of an agent reply, or (c) annotation of a rendered preview? Have you used a specific version? (I read the bundle installed here; no public documentation found.)
- Q2. Where should annotations be made: on the rendered Web UI page only, or also from Obsidian / the terminal? Is Web UI-only acceptable if plain files stay readable?
- Q3. Should discussion rounds live inside the research vault (as notes), inside expnote `doc` records, or stay in the separate `<private docs repo>` git repo with expnote reading them? This decides what annotations attach to.
- Q4. Should an annotation be sent to the agent immediately, or collected as a draft and sent together (as t3code does), with an explicit "send round to agent" action?
- Q5. May an agent mark a statement "settled", or only you (this document assumes only you)?
- Q6. Anchor drift: when the agent rewrites a paragraph under your annotation, should the annotation stay on the old text (orphaned, readable), or follow the nearest match?
- Q7. Do you want the old version of a document kept on every agent save, or only on explicit "freeze for annotation"?
- Q8. The two open agent questions in 03 (line 35 and line 134): please answer them in whatever tracking form is chosen; they are the first test data.
- Q9. Should the author block fields be fixed (model, dispatcher, date, status) or extensible?
