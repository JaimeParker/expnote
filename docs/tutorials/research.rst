Run a research project
======================

Use expnote Research to record a methodology, define a comparison, take a plan
through execution and review, and close the loop with the Findings the result
supports. The example uses two short, synthetic loss traces. You'll use the CLI
for the agent's records and the Research Web UI for the steps only the user may
take.

Set up a research project
-------------------------

Use Python 3.11 or later and Bash. From a checkout of the
`expnote repository <https://github.com/JaimeParker/expnote>`_, install the
Research and plotting extras in a virtual environment.

.. code-block:: bash

   python -m venv .venv
   . .venv/bin/activate
   python -m pip install -e '.[research,charts]'

Run the rest of the CLI blocks in the same shell. The vault holds the authored
plans, execution plans, evidence, and result notes as Markdown. The linked
workspace holds run records in SQLite. expnote also keeps two stores outside the
vault: the decision store (exported to ``ops/decisions.jsonl``) and, next to
it, the methodology store. The methodology store holds the Rulings, Decisions,
Questions, Findings and Risks, the discussion topics and rounds, and the text of
every document version.

.. literalinclude:: ../examples/research.sh
   :language: bash
   :start-after: # start project
   :end-before: # end project

Start the Web UI in the background using the same shell. Open
``http://localhost:8765/research/`` and select **Warmup study**. Use an alternate
``--port`` and update the URL if 8765 is already in use.

.. code-block:: bash

   expnote web --workspace warmup-runs --detach --no-open

Record the methodology
----------------------

expnote records the project's methodology as linked records. The command group is
``expnote methodology``; ``expnote discuss`` is the same group registered under
its old name, so every ``expnote discuss ...`` line still parses. The JSON
envelope's ``command`` field names the group you invoked.

Every record has an id with a prefix of its kind:

.. list-table::
   :header-rows: 1

   * - Record
     - Id
     - Meaning and who changes it
   * - Ruling
     - ``RUL-``
     - Project-wide consensus in one of four sets (subject, constraints,
       main line, evaluation). An agent only proposes, amends or retires one;
       it is in force only after the user approves that exact text.
   * - Decision
     - ``DSN-``
     - One design point: question, options, chosen option, reasons. The user's
       answer decides it. An agent may decide a minor one under a published
       method (``decision default``), listed apart, which the user can reopen.
   * - Question
     - ``QST-``
     - An open problem. Anyone raises it; a Finding answers it, or the user
       converts it into a Decision or drops it.
   * - Finding
     - ``FND-``
     - One statement with a grade (real-training, toy, derivation, literature)
       and at least one source. An agent records it, and marks it of no
       consequence with a reason when it changes nothing.
   * - Risk
     - ``RSK-``
     - A known risk and its fallback. Realizing it puts the Decisions it hangs
       on under review.
   * - Working agreement
     - ``WA-``
     - How the project works. An agent proposes (not in force); the user
       agrees or adds one directly.
   * - Glossary term
     - ``TERM-``
     - A term and its definition. An agent proposes (not in force); the user
       agrees one on the topic page.
   * - Plan link
     - --
     - What a plan tests (a Decision or Question) and the agent's prediction;
       origin ``methodology`` (``plan link``) or ``user-request``
       (``plan request``).
   * - Batch, document, annotation
     - ``BAT-`` ``DOC-`` ``ANN-``
     - A published set of the user's annotations carries the instruction the
       user chose in the publish dialog; documents are stored versions; an
       annotation is one remark on a version.

Records are joined by typed links (``supports``, ``contradicts``, ``tests``,
``produced``, ``supersedes``, ``depends-on``, ``raised-in``). A link is never
deleted, only marked removed, and the generated mind map and ``trace`` come
from the live links.

The agent and the user act through different options. An agent act names the
model in ``--agent <model>`` (or ``EXPNOTE_ACTOR=agent:<model>``); ``user``,
``web`` and ``system`` are refused. An act only the user may take needs exactly
one of ``--quote '<user sentence verbatim>'``, ``--choice '<terminal dialog
JSON>'`` or ``--choice-file FILE``; without one the command fails with
``USER_WORDS_REQUIRED`` (exit 7). A quote is the user's sentence, byte for byte;
a choice is the dialog you actually showed, with the options, the selection and
the act each option stands for. Every write previews by default (exit 4) and
needs ``--apply``. An act settles at once: there is no queue that waits for a
later confirmation, and ``relay`` and ``ack`` are retired once the project is
adopted (``methodology inbox`` replaces ``ack``).

**Documents are not files.** A document's text and every version of it live in
the methodology store. ``doc new`` and ``doc publish`` store the text and write
no file. ``doc export`` is the command that writes one. A file changed on disk
does not become a version or feedback: ``read`` and ``turn check`` only warn
``DISCUSS_EXTERNAL_EDIT``, and the old ``EXTERNAL_EDIT_PENDING`` error no longer
exists. The user's ``by user:`` comments are taken in only when you run
``doc import-comments`` for them.

A topic groups rounds and documents: a round is ``terminal`` or ``documents``, and
a documents round has at most one summary (none is required) and any number of
reports. Annotations, replies and briefs hang off the round and the version they
belong to.

The first block creates a topic, a report, a Decision the user answers, a
Question, a proposed Ruling, a proposed working agreement, a Risk, and closes
the round on the user's words. Each quote in it is a documented placeholder for
the user's own sentence.

.. literalinclude:: ../examples/research.sh
   :language: bash
   :start-after: # start discussion
   :end-before: # end discussion

The command output shows the ids the rest of the walkthrough uses: ``DOC-0001``
for the report, ``DSN-0001`` for the readout Decision, ``QST-0001`` for the
Question, ``RUL-0001`` still ``proposed``, ``WA-0001`` still out of force, and
``RSK-0001`` open. ``doc export`` writes
``discussions/20261207_warmup-method/reports/01_readout.md``; nothing wrote that
file before. ``methodology status`` counts what is in force and what waits for
the user, and the round close wrote the export bundle because ``export-dir`` was
set first.

A documents round looks like this:

.. code-block:: bash

   expnote methodology read --json
   expnote methodology doc new --from /tmp/report.md --kind report --slug waves \
     --title "Wave schedule" --agent example-agent --apply
   expnote methodology doc publish DOC-0002 --from /tmp/waves-v2.md --agent example-agent --apply
   expnote methodology respond round.yaml --agent example-agent --apply
   expnote methodology turn check

``doc new`` picks the next number and path itself; write the text to a scratch
file anywhere and hand it over with ``--from`` (a regular UTF-8 file, or ``-``
for standard input). ``publish <path> --apply`` still stores files written in the
topic folder under their final names, and writes no file either. A new version of
a published document comes from ``doc publish DOC --from FILE``; never edit a
tracked file in place and expect the store to notice. ``doc show DOC --version N
--lines 1:20`` prints a stored version. The first ``doc new`` or ``respond``
opens a round when none is open, and ``doc new`` switches it to a documents round
(``ROUND_MODE_SWITCHED``).

A response YAML carries what you did this turn. After adoption the old keys
(``relayed``, ``rulings``, ``decisions``, ``replies``, ``questions``, ``settle``,
``ack``, ``map``, ``roadmap`` and ``round.basis``) are refused with
``USAGE_RETIRED_KEY``; the methodology keys are ``records``, ``links``,
``answers`` and ``deliver``:

.. code-block:: yaml

   cursor: 4
   answers:
     - decision: DSN-0002
       option: peak
       quote: "use the peak"
   records:
     - finding:
         statement: "The second arm kept the lower peak."
         grade: toy
         sources:
           - {kind: plan-material, planPart: result, target: RES-PLAN-001}
         supports: QST-0001
   links:
     - [PLAN-001, produced, FND-0001]
   brief:
     model: example-agent
     body: |
       The readout is recorded and the Finding answers the Question. One
       decision is still open: the readout rule.

``answers`` records the user's acts with their words, ``records`` your records,
``links`` the typed links between them, and ``deliver`` the documents or records
that answer a batch instruction. ``replies[].to`` names an ``ANN-`` item, a
pre-adoption ``DQ-`` decision, a ``round:N`` or ``round:N-M`` range, or words
relayed in the same file (``replies`` itself is refused after adoption); the old
``DQ-`` ids are archived after adoption, and ``decision reopen`` takes a
``DSN-`` with the user's words. ``brief`` is what the page shows first; a
turn ends on the page, so publish, respond with a brief, then run ``turn check``
(read-only; exit 1 with findings) and fix what it reports.

Review in the Research UI
~~~~~~~~~~~~~~~~~~~~~~~~~

The user works on the **Methodology** page of a project
(``#/p/warmup/methodology``). Nothing else counts as the user's queue: it holds
the Ruling texts waiting for approval, the open Decisions, and the Decisions
under review. Top to bottom:

- **Rulings**, one block per set, each showing the text in force. A pending text
  shows "proposed: new text" with its reason, the topic, and **Approve** and
  **Reject** buttons; a warning appears once more than 15 are in force.
- **Decisions**: waiting for you (one button per option and an optional
  sentence), under review (keep, change, reopen), decided (grouped by topic and
  folded; reopen), and agent-default (shows the published method it followed;
  reopen).
- Open **Questions**, **Risks**, and the plans the user requested that no record
  links yet (read only; the prediction is labelled as the agent's).
- The generated **mind map**, the topics table, and a folded footer with the
  working agreements and the glossary (**Agree**, **Edit and agree**,
  **Reject**; agreed entries can be retired), plus a searchable archive of the
  old records once the project is adopted.

The project home shows only counts of what awaits the user. Every act stores
what the page showed; a card that changed since it loaded is refused as stale
(``PAGE_STALE``) and the page asks for a reload, and every page write gives up
after 30 seconds (``TIMEOUT``) saying that the act may or may not have been
recorded.

A record has its own page at ``#/p/warmup/m/<id>`` — any id, including ids of
the archived old model. It shows the record's fields, the user's words, its
sources (kind, title, anchor and whether the target changed or is missing), the
Findings for and against it, the plans that test it with their prediction, and
what depends on it.

The topic pages sit under the methodology page. A topic shows the latest brief,
its rounds, its documents, what was raised there (Rulings proposed, Decisions,
Questions, Risks, Findings with their "no consequence" note), its annotation
batches with the instruction the user chose, its glossary, and the algorithm
flow diagrams. The removed panels are gone: there is no Confirm Queue, no
"Confirmed for you", no Current Rulings, no Carried-Forward feedback, no "Mark
as handled" and no round approvals. Ask-back and undecided panels exist only for
the old ``DQ-`` decisions and their endpoints answer ``RETIRED_ENDPOINT`` once
the project is adopted.

On a document page, annotations stay on the version they were written on, and
the version selector and diff compare stored versions. Publishing a batch opens
the publish dialog with the options of ``methodology batch-actions list``:
*rewrite* (a new version), *research* (a new document), *free* (the user's own
sentence, delivered as a version, a document or records) and *record-only*
(kept as the user's notes, waiting for nothing). The chosen option and the typed
text are the user's words. A batch published with no instruction is listed for
the agent as ``uninstructed``, and you ask the user and record it with
``batch instruct``. A 409 on publish means the batch or the dialog options
changed since the page loaded; close the dialog and reload.

Closing a round is the user's act and needs their words: ``round close`` takes
exactly one of ``--quote``, ``--choice`` or ``--choice-file`` (and ``--agent``
names you as the relayer), and the page offers an optional note and an optional
sentence. In ``respond`` the same act is ``round: {close: true, quote: ...}``;
without ``quote`` or ``choice`` it is refused with ``USER_WORDS_REQUIRED`` (exit
7 once the project is adopted), and the old ``round.basis`` key is
``USAGE_RETIRED_KEY``. The close then writes the export bundle and reports the
files written, or ``EXPORT_DIR_UNSET`` / ``EXPORT_FAILED`` without undoing the
close.

Find prior answers and inspect their sources:

.. code-block:: bash

   expnote methodology find 'peak loss' --topic 20261207_warmup-method --json
   expnote methodology ruling list
   expnote methodology show DSN-0001
   expnote methodology trace DSN-0001
   expnote methodology map --format json
   expnote methodology doc show DOC-0001 --version 1 --lines 1:20

``ruling list`` reads the new model. The old ``rulings`` command still runs and
reads the archive once the project is adopted (its data carries
``"archived": true``). ``map`` without a topic is generated from the live links
(``{nodes, edges, orphans}``); ``map --topic`` reads a topic's old main-line map,
which is archived after adoption.

Import, export and backup
~~~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: bash

   expnote methodology import ./existing-topic --topic 20261201_topic --json
   expnote methodology import ./existing-topic --topic 20261201_topic --apply
   expnote methodology export --topic 20261201_topic --dest ./discussion-export \
     --include-annotations --include-revisions --apply

Import plans and validates the whole folder before applying atomically. It keeps
file names and bytes, assigns rounds, and imports ``by user:`` passages as the
user's feedback. Use ``--map mapping.yaml`` for explicit assignments, including
files without numbered prefixes. ``_expnote/`` is excluded from document import.
``export --topic`` is the old round export and keeps relative file names for a
round trip; the optional flags add annotation records and version snapshots.

Without ``--topic`` the same command writes the **export bundle**, which is the
complete backup:

.. code-block:: bash

   expnote methodology export-dir --set /abs/methodology-bundle --apply
   expnote methodology export --apply
   expnote methodology restore-export /abs/methodology-bundle --apply

``export-dir`` stores the bundle's directory in the methodology store (not in
``projects.toml``) and refuses a path inside the vault, the project or
expnote's own folders (``USAGE_PATH_INSIDE_VAULT``). The bundle holds
``MANIFEST.json`` (schema version, time, counts and the sha256 of every file),
``METHODOLOGY.md``, ``records.jsonl``, one Markdown file per document and
version, each topic's ``annotations.jsonl``, and ``archive/archive.jsonl``. It is
overwritten whole on every write; you commit and push it yourself, expnote never
runs ``git``. ``restore-export`` verifies the manifest and every checksum and
requires an empty target store.

``export-store`` and ``restore-store`` still manage the JSONL
``ops/annotations.jsonl`` backup, but that file is **partial** by design: it
carries the old discussion tables only, not the methodology records, the user's
words, the batch instructions, the plan links or the document texts.
``restore-store`` says so with the warning ``STORE_RESTORE_PARTIAL``, and
``restore-store --replace`` is refused with ``RESTORE_NEEDS_BUNDLE`` once the
store holds methodology records — use the bundle and ``restore-export`` for a
complete backup. Writes still preview with exit 4 until ``--apply``.

The generated ``_expnote/FEEDBACK.md`` keeps containing the verbatim feedback,
source excerpts, threads and statuses; do not edit it. The other generated
projection files (``ROADMAP.md``, ``CONSENSUS.md``, ``DECISIONS.md`` and
``main-decisions.jsonl``) keep the content they had at adoption and are no longer
regenerated; the new records go to ``METHODOLOGY.md`` in the bundle.

Adopt the new model
~~~~~~~~~~~~~~~~~~~

A project that predates this model keeps working in the old one until the user
switches it, once, project-wide:

.. code-block:: bash

   expnote methodology adopt --quote 'the user sentence, verbatim' \
     --agent example-agent --apply
   expnote methodology load ./records.yaml --agent example-agent --apply
   expnote methodology status

``adopt`` is the user's act and takes their words; it archives the old Rulings,
the user's ``DQ-`` decisions, the topic maps, the roadmap and the main decisions
as read-only records, writes a backup under the project's state directory in
``backups/adopt-<UTC>/`` (both stores, the revision files, the audit file and a
manifest of sha256 and row counts), then retires the old write commands
(``RETIRED_COMMAND``, exit 2) and the old page writes (``RETIRED_ENDPOINT``).
Nothing is deleted. Running it again is refused with ``ALREADY_ADOPTED`` and the
counts of the first run. Stop the project's Web server first.

After adoption, ``load`` adds a batch of records from one YAML file (Rulings as
proposals, decided Decisions with their standing, Questions, Risks, agreements,
terms and links) and runs only on an adopted project (``NOT_ADOPTED``); the same
file again writes nothing, and another file on a store that already holds a load
is ``LOAD_ALREADY_DONE``.

Schema migration is automatic and separate from adoption. At this version the
store is schema v14 (the previous release was v12), and every ``methodology`` or
``discuss`` command that opens the store (reads included) migrates it under the
project write lock before it runs; ``methodology check`` and ``expnote check`` do
not migrate it. Each step — v12 to v13, then v13 to v14 — writes
``annotations.sqlite.v12.bak`` / ``.v13.bak`` (a backup of that version is never
overwritten), one ``STORE_MIGRATED`` warning per step, and the audit line. To
roll back, stop the Web server and every expnote process on the project, move
``annotations.sqlite`` with its ``-wal`` and ``-shm`` aside, copy
``annotations.sqlite.v13.bak`` (or ``.v12.bak`` for the first step) back, and run
the old code's ``expnote discuss export-store --apply --force``. Everything
written after the backup is lost, while the decision store, the vault and the
audit file keep the new code's changes.

For a real project, stop the server first, then run
``expnote methodology status --project <project> --json`` (exit 0), check for
the ``STORE_MIGRATED`` warning (one per step) and for
``annotations.sqlite.v12.bak`` / ``.v13.bak`` beside the store (no command
prints the store's internal schema version), and start the server again.

Propose and approve a plan
--------------------------

The plan defines the question, the two arms, and the criterion used to read the
results. ``new plan`` first previews the write. Exit status 4 means a
write is pending. The second command applies it. The shell block fills in
the note body and preserves the generated frontmatter.

A non-exempt plan cannot be approved until a link records what it tests and the
agent's prediction, so the block links ``PLAN-001`` to ``QST-0001`` with
``methodology plan link``. Approval without it fails with
``LOOP.PLAN_UNLINKED`` (exit 5), whose remediation names ``plan link`` and
``plan request``. A plan the user asked for is recorded with
``methodology plan request PLAN --quote "<the user's request>" --agent MODEL
--apply`` instead (tests and prediction optional there); plans that already
existed at the schema migration are exempt and keep their old workflow.

.. literalinclude:: ../examples/research.sh
   :language: bash
   :start-after: # start plan
   :end-before: # end plan

The approving decision is ``WARMUP-DEC-0001``. Open it under **Waiting on you**
in the Research UI, read the plan, and select **Approve**, then confirm the
preview. On the command line the same act is user-only and needs the user's
words: ``expnote decision set WARMUP-DEC-0001 --status confirmed
--authorization "<the user's words>" --apply``.

Freeze the execution plan
-------------------------

An execution plan spells out what to run and records the rules used to judge the
result. Here the execution plan repeats the approved criterion, so the example
uses ``--self-approve --no-new-rules``. If you add a new criterion in a real study,
get the user's decision on the new rules and freeze with ``--rules-decision``.
The blocks use ``--no-quiet`` immediately after edits in the disposable vault
so you can run the steps consecutively.

.. literalinclude:: ../examples/research.sh
   :language: bash
   :start-after: # start execution
   :end-before: # end execution

Register runs and prepare evidence
----------------------------------

Register one run per arm in the linked SQLite workspace. Python plots the
synthetic values to a PNG inside the vault. The evidence note presents the
figure and the two peak values. Its appendix gives the run IDs, source
values, and checks.

.. literalinclude:: ../examples/research.sh
   :language: bash
   :start-after: # start runs
   :end-before: # end runs

.. literalinclude:: ../examples/research.sh
   :language: bash
   :start-after: # start evidence
   :end-before: # end evidence

The label table belongs to the user. In the Research UI, open **Peak loss**,
inspect the figure, enter ``1.20`` for **No warmup** and ``0.67`` for
**Linear warmup** in **Value**, then select **Save and mark labelled** and
confirm the preview; the evidence status becomes ``labelled``. The script does
the same from the command line with ``ev label set`` and ``ev label commit``,
which are user-only and take their words in ``--authorization``. If the UI
reports a quiet window after a file edit, wait for the indicated interval and
retry.

Submit and close the study
--------------------------

Write the result around the pre-registered criterion. Cite the evidence and
state the scope of the finding. Submitting the result moves it to
``first-read``.

.. literalinclude:: ../examples/research.sh
   :language: bash
   :start-after: # start result
   :end-before: # end result

Passing the review is the user's act, in the Research UI on the result page or on
the command line with ``res review --verdict pass --authorization ...``. The
pass writes review marks (author ``system``) on the records the plan tests and
moves a linked Decision from ``decided`` to ``review``. If the process stops
between confirming the result and writing those marks, ``expnote check`` and
``methodology check`` report the FAIL ``LOOP.REVIEW_MARK_MISSING`` and
``methodology review --sync --apply`` repairs it; ``plan close`` runs the same
repair before its close gate.

A Finding closes the loop. ``finding add --plan PLAN-001`` records it with its
``produced`` link in one step, and its sources must cite the plan's confirmed
result or one of its analyses (here ``planPart: result`` with
``RES-PLAN-001``). Each Finding is then either linked to the method
(``--supports``/``--contradicts`` a Decision, Ruling, Question or Risk) or marked
with ``finding no-consequence`` and a reason. ``FND-0001`` supports
``QST-0001``; the Question is answered from that Finding. ``FND-0002`` changes
no decision, so its "no consequence" note is what resolves it.

.. literalinclude:: ../examples/research.sh
   :language: bash
   :start-after: # start close
   :end-before: # end close

``plan close`` and ``plan advance --to closed`` run the methodology close gate:
a plan with an active ``tests`` link needs at least one recorded Finding
(``LOOP.NO_FINDING``), and every recorded Finding with an active ``produced``
link must still cite the plan's result or a linked analysis
(``FINDING_NEEDS_PLAN_SOURCE``) and must be linked or marked of no consequence
(``LOOP.FINDING_UNRESOLVED``, whose details name the Findings). ``--force`` skips
the lifecycle gates, not this one, and a refused close may already have written
the review marks (the error says so in ``details.reviewMarksWritten``). A plan
linked with ``plan request`` and no tests may close without a Finding, with the
reminder ``LOOP.USER_PLAN_REMINDER``.

The export bundle is then rewritten by ``methodology export --apply``. ``expnote
methodology check`` reads the records and their sources and exits 1 on a FAIL
(``METHOD.FINDING_NO_SOURCE``, ``DOC.TEXT_MISSING``, ``METHOD.PLAN_DANGLING``,
``LOOP.PLAN_UNTESTED``, ``LOOP.REVIEW_MARK_MISSING``); its WARN lines —
``METHOD.ORPHAN``, ``METHOD.DECISION_NO_FINDING``, ``METHOD.RISK_NO_LINK``,
``METHOD.QUESTION_STALE``, ``LOOP.PLAN_UNLINKED`` (for an approved plan),
``LOOP.REVIEW_OPEN``, ``METHOD.RULING_SOFT_LIMIT``, ``SOURCE.CHANGED`` and the
like — are advice and do not fail the command. ``expnote check`` prints the same
``LOOP.*`` and ``METHOD.*`` codes (``--json`` lists them under ``newCodes``;
``--compat vault-py`` suppresses them) and also exits 0 with warnings only. In this
walkthrough it reports no failures; the WARN lines, such as the unlinked
``DSN-0001``, are expected of a small demonstration.

The plan shows ``closed``. When done, stop the background Web UI with
``kill PID``, using the process ID printed at startup.

For project profiles, deviations, and backup, see :doc:`/research-vault`.
For the CLI workflow that agents can consult, read
:doc:`/guides/discussion-agent-guide` and run ``expnote guide research`` for the
vault layer; its discussion steps predate this model, so follow the agent guide
for the methodology commands.

Read the generated mind map with ``expnote methodology map --format
json|mermaid``; it is rebuilt from the live links on every read and stores
nothing. ``_expnote/ROADMAP.md`` and ``_expnote/CONSENSUS.md`` no longer hold it
after adoption (they are frozen archive), ``_expnote/FEEDBACK.md`` still holds
the feedback, and ``METHODOLOGY.md`` in the export bundle renders the records.
