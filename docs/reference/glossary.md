(en-reference-glossary)=

# Glossary

The identifiers and terms this documentation uses in one fixed sense. Where two
terms are easily confused, the entry says what distinguishes them.

## Places

**Project**
: A plain local folder bound to an expnote project id through `projects.toml`. It
has a profile note and, usually, a linked run-registry workspace.
`--project <id>` selects one. See **Research folder (`vault`)** below.

**Research folder (`vault`)**
: An ordinary local folder holding plain Markdown files and figures, editable in
  any text or Markdown editor. The historical CLI/config term `vault`
  (`--vault-root`, `--layout vault`, `vaultRoot`) refers to this plain local
  Markdown root; see {doc}`/start/faq` for the folder and Obsidian details.

**Workspace**
: A run-registry store: one `expnote.sqlite`, one `events.jsonl`, one
  `config.toml`, under the data home. It holds topics, runs, artifacts, analysis
  documents, collections and benchmarks. `--workspace <name>` selects one. A workspace is
  not a project; a project may link one.

**Collection**
: A named group of topics in the run registry. It is the first level of
  organisation, and topics belong to a collection. `expnote collection`.

**Topic**
: Two different things share this name. A **Runs topic** groups runs inside one
  Run Registry collection ({doc}`../concepts/run-registry`). A **Methodology
  topic** (discussion topic) is a dated `YYYYMMDD_<slug>` container for rounds,
  documents and annotations inside a research project
  ({doc}`../concepts/documents-and-rounds`). They never share IDs or tables.

**Run template**
: A JSON file that tells the Run Registry which typed fields, sections, list
  columns and statuses a topic's runs use. `topic add --template ID`; the default
  is `ml-rl`. `expnote run-template`; see {doc}`../guides/run-templates`.

**Rig**
: A versioned, immutable setup record (platform, sensors, firmware, calibration)
  that runs reference as id plus revision. `expnote rig`.

**`vault` layout**
: The default project placement in which authored research-loop notes
  (`PLAN`, `exec`, `EV`, `RES`) live under the project folder inside the
  research folder.

**`split` layout**
: The project placement in which drafts live in a shared folder while
  `expnote` publishes reviewed copies into the project folder; heavy evidence
  and results may also live in that external material directory, as the
  per-kind placement flags decide.

**Discussions root**
: The directory holding a project's discussion topic folders. By default
  `<project>/discussions/`; a project may point it elsewhere with
  `methodology root --set`. Every discussion path goes through it.

**`_expnote/`**
: The generated files under the discussions root: `FEEDBACK.md` and `GLOSSARY.md`
  stay live, while `ROADMAP.md`, `CONSENSUS.md`, `DECISIONS.md` and
  `main-decisions.jsonl` freeze at adoption.

**Export bundle**
: The complete, checksummed backup written by `methodology export`: `MANIFEST.json`,
  `METHODOLOGY.md`, `records.jsonl`, every topic's documents and annotations, and
  `archive/archive.jsonl`. It is restored by `methodology restore-export` and is
  the backup a rollback relies on. Distinct from the **JSONL backup**
  (`export-store`/`restore-store`: the `annotations/` directory, one file per
  document), which carries the old discussion tables only.

## Notes in the research folder

**Plan**
: A user-authored methodology note that drives one experiment. It needs a link to
  a Decision or Question before approval. It may record Findings; they are optional.

**Exempt plan**
: A plan that existed when the store migrated to schema v14. It is exempt from the
  link requirement and from the close gate, so an inherited plan keeps working
  without backfilling records.

**Execution plan (exec-plan)**
: The frozen description of one stage of a plan: its steps and its rules hash.
  `expnote exec`.

**Evidence page**
: A planned evidence record with a figure and labels, filling a template the plan
  declares.

**Result (RES)**
: One final read-out per plan. It moves `draft` → `first-read` → `confirmed`; only
  the user reviews it.

**Deviation**
: A recorded departure from an approved plan, with its disposition. `expnote
  deviation`.

**TODO**
: A manual or derived task in the project's TODO store. `expnote todo`.

## Methodology records

Ids carry a kind prefix. `methodology show <id>` accepts any of them, including old
ids on an adopted project.

**Methodology Decision (`DSN-`)**
: One design point of the methodology: a question, two or more options, the chosen
  option and the reasons. Its states are `open`, `decided`, `review`, `withdrawn`,
  `superseded`. The user's answer decides it; an agent may decide a minor point
  through a published method (`decision default`), which is listed apart as an
  agent default and can be reopened.

**Execution Decision (`<PROJ>-DEC-`)**
: A plan-loop decision in `decisions.sqlite` (the decision log that authorizes
  plan steps), using the project's own decision prefix (for example
  `<PROJ>-DEC-0004`); engineering-scope decisions use `ED-`. These are the *how
  to run it* decisions, not the methodology point. The two are different
  records in different stores: a `DSN-` is a Methodology Decision in
  `annotations.sqlite`, a `<PROJ>-DEC-` is a plan-loop Execution Decision. After
  adoption, a `DQ-…` id is an archived Decision and a `DSN-` id is the live one.

**Ruling (`RUL-`)**
: Project-wide consensus in one of four sets: `subject`, `constraints`,
  `main-line`, `evaluation`. An agent only proposes, amends or retires; a text is
  in force only after the user approves that exact text. The soft limit is 15 in
  force per set.

**Question (`QST-`)**
: An open problem that Findings answer. Anyone may raise it; it is answered from
  recorded Findings, converted to a Decision, or dropped by the user.

**Finding (`FND-`)**
: A statement with a grade (`real-training`, `toy`, `derivation`, `literature`)
  and at least one source. A Finding can be marked *no consequence* with a reason,
  or retracted. Findings are optional: a plan closes without one.

**Risk (`RSK-`)**
: A known risk and its fallback. Realizing a risk puts the Decisions that hang on
  it under review.

**Working Agreement (`WA-`)**
: How the user and the agents will work together. An agent's proposal is not in
  force; only the user's agreement is.

**Glossary Term (`TERM-`)**
: A Methodology record: a term and its definition, with optional aliases
  (project- or topic-scoped). Proposed by an agent, agreed, reworded or
  rejected by the user with `methodology glossary list|agree|retire`. It is not
  this documentation glossary; see {doc}`../concepts/glossary-terms`.

**Source reference**
: A read-only pointer a Finding, Decision, Question or Risk cites. The kinds are
  `plan-material` (a plan, evidence, result or analysis), `document` (a version,
  optionally anchored), `markdown` (an absolute `.md` path), `zotero` (an item key,
  never read) and `obsidian` (a research-folder-relative note; an optional source
  kind alongside `markdown`, used only when the folder happens to be an Obsidian
  vault). Sources are removed, never rewritten.

**Link**
: A typed edge between records: `supports`, `contradicts`, `tests`, `produced`,
  `supersedes`, `depends-on`, `raised-in`. Links are never deleted, only marked
  removed, and the mind map and `trace` are generated from the live ones.

**Batch (`BAT-`)**
: A published set of annotations that carries the user's instruction chosen in the
  publish dialog: `rewrite`, `research`, `free` or `record-only`. A batch published
  without an instruction is `uninstructed` and the agent asks for one.

**Document (`DOC-`)**
: A stored document with numbered, immutable versions. Its text is a row in
  SQLite; publishing creates no Markdown document file on disk, and only an
  explicit `doc export` writes a readable file out. Only methodology documents
  have a `DOC-` number; see {ref}`en-document-ids` for the others.

**Round**
: A numbered discussion packet (`<topic>#<n>`) inside a Methodology topic,
  grouping the documents, annotations and batches between two user
  checkpoints. Open or close it with `expnote methodology round open|close`; it
  is not a Question (`QST-`). See {doc}`../concepts/documents-and-rounds`.

**Blueprint**
: The whole method of a research project as ordered steps over phases and
  parts. Approved versions are immutable; an edit creates a proposal that only
  the user approves. Step states are computed from linked Rulings, Decisions,
  Questions and Risks, never stored. `expnote methodology blueprint`; see
  {doc}`../concepts/blueprint`.

**Analysis**
: Three distinct things: (1) the per-run `Analysis` field on a Run Registry
  row; (2) a Run Registry **analysis document** (a collection-level write-up
  with charts); (3) a research summary **Analysis** overview document in the
  Research SOP, written across Results. See
  {doc}`../concepts/evidence-result-analysis`.

**Publish**
: `methodology doc new` / `doc publish` / `publish` stores the document body in
  `annotations.sqlite` (`doc_texts`) and creates no Markdown document file on
  disk; see {doc}`/start/faq` for the derived backups and the explicit export
  commands.

**Annotation (`ANN-`)**
: A comment on one document version, written by the user or the agent, with a
  thread of replies. Across new versions it stays on the version it was written
  on; a fix of that version (an amendment) keeps it on the page, moved to where
  its passage is now.

**Annotation address**
: The canonical name of an annotation: `DOC-0042/ANN-1` for a document-scoped
  annotation, `topic:<topic_id>/ANN-3` for one scoped to its topic (no
  document: a round, map, decision-question or topic target). The number after
  the slash is the per-scope **local number**; a short `ANN-1` resolves only
  inside a context scope (`--doc DOC-0042`), else `ADDRESS_NEEDS_SCOPE`
  (exit 3). The bare **legacy id** `ANN-0171` is the internal primary key
  (unchanged) and still resolves everywhere; `--json` annotation objects
  append `address`, `label`, `scope`, `localNo`, `legacyId`.

**Overview document**
: A plan, evidence, result or analysis page, registered as a document
  under its own id (`PLAN-001`, `EV-PLAN-001-1`) when first annotated or recorded. Its versions are recorded only
  on write (`doc record`, or creating an annotation records the current body;
  publish-on-save, no drafts or batches). Agents annotate it with
  `methodology doc annotate` and read its annotations with
  `methodology doc show <ref> --annotations`; `decide` is refused on its
  annotations.

**Archive record**
: A pre-adoption record (old Ruling, `DQ-` Decision, topic map, roadmap, main
  decision) kept read-only after adoption. Read commands show it with
  `"archived": true`; writing it is `ARCHIVED`.

## Acts and actors

**Agent**
: An actor named `agent:<model>`, given by `--agent` or `EXPNOTE_ACTOR`. The
  reserved names `user`, `web` and `system` are refused, so an agent act can never
  be mistaken for the user's.

**User words**
: What the user said or clicked, stored with the act: a `quote` (the sentence
  verbatim), a `choice` (a terminal dialog: question, selection, what was shown) or
  a `page` click (the buttons and card the page showed). A user act settles at
  once; there is no confirm-later queue.

**Adoption**
: The one-time, project-wide switch (`methodology adopt`) that archives the old
  records, turns the old write commands and `respond` keys into refusals, and
  makes the methodology records authoritative.

**Dry run**
: The default of every mutating research command: the action runs on an in-memory
  copy, `data.applied` is `false` and the exit code is `4`. `--apply` writes.

**Envelope**
: The single JSON object `--json` prints. See
  {doc}`JSON envelope <json-envelope>`.

**Mind map**
: The node-and-edge view generated from live methodology links
  (`methodology map`, and the map on the methodology page). It is not the archived
  topic map.

**Trace**
: The chain around one Decision: its words and sources, the Findings for and
  against it, the plans that test it, what depends on it, what it supersedes and
  where it was raised.

**Check level**
: `FAIL`, `WARN` or `INFO`, as printed by `expnote check` and `methodology check`.
  Only a `FAIL` changes the exit code, to `1`.
