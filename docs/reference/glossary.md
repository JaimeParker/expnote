(en-reference-glossary)=

# Glossary

The identifiers and terms this documentation uses in one fixed sense. Where two
terms are easily confused, the entry says what distinguishes them.

## Places

**Project**
: A vault folder bound to an expnote project id through `projects.toml`. It has a
  profile note and, usually, a linked run-registry workspace. `--project <id>`
  selects one.

**Workspace**
: A run-registry store: one `expnote.sqlite`, one `events.jsonl`, one
  `config.toml`, under the data home. It holds topics, runs, artifacts, analysis
  documents, MOCs and benchmarks. `--workspace <name>` selects one. A workspace is
  not a project; a project may link one.

**MOC**
: A map-of-content record in the run registry. It is the first level of
  organisation, and topics belong to a MOC. `expnote moc`.

**Vault layout**
: The project layout in which every authored file lives inside the Obsidian vault
  project folder. This is the default.

**Split layout**
: The project layout in which the vault keeps the authored material (plans,
  profile note) and the heavy artifacts (evidence, appendices, results) live in a
  directory outside it. Which kind goes where is set per project.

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
  (`export-store`/`restore-store`), which carries the old discussion tables only.

## Notes in the vault

**Plan**
: A user-authored methodology note that drives one experiment. It needs a link to
  a Decision or Question before approval, and Findings close it.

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
: A decision in the older decision store, using the project's own decision prefix
  (for example `<PROJ>-DEC-0004`); engineering-scope decisions use `ED-`. These are
  the *how to run it* decisions, not the methodology point. The two are different
  records in different stores: a `DSN-` is a methodology Decision, a
  `<PROJ>-DEC-` is an execution decision. After adoption, a `DQ-…` id is an
  archived Decision and a `DSN-` id is the live one.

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
  or retracted. It is what closes a plan's loop.

**Risk (`RSK-`)**
: A known risk and its fallback. Realizing a risk puts the Decisions that hang on
  it under review.

**Working Agreement (`WA-`)**
: How the user and the agents will work together. An agent's proposal is not in
  force; only the user's agreement is.

**Glossary Term (`TERM-`)**
: A term and its definition, with optional aliases. Proposed by an agent, agreed,
  reworded or rejected by the user.

**Source reference**
: A read-only pointer a Finding, Decision, Question or Risk cites. The kinds are
  `plan-material` (a plan, evidence, result or analysis), `document` (a version,
  optionally anchored), `markdown` (an absolute `.md` path), `zotero` (an item key,
  never read) and `obsidian` (a vault-relative note). Sources are removed, never
  rewritten.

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
  SQLite; publishing writes no file, and only `doc export` writes one out.

**Annotation (`ANN-`)**
: A comment on one document version, written by the user or the agent, with a
  thread of replies. Annotations stay on the version they were written on.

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
