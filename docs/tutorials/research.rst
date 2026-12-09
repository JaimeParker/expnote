Run a research project
======================

Use expnote Research to define a comparison, record a decision, and take the
result through review. The example uses two short, synthetic loss traces. You'll
use the CLI for proposals and the Research Web UI for the review steps.

Set up a research project
-------------------------

Use Python 3.11 or later and Bash. From a checkout of the
`expnote repository <https://github.com/JaimeParker/expnote>`_, install the
Research and plotting extras in a virtual environment.

.. code-block:: bash

   python -m venv .venv
   . .venv/bin/activate
   python -m pip install -e '.[research,charts]'

Run the rest of the CLI blocks in the same shell. The vault holds authored
plans, execution plans, evidence, and result notes as Markdown. The linked
workspace holds run records in SQLite. Research keeps its decision database
and index outside the vault and exports a decision backup to ``ops/decisions.jsonl``.

.. literalinclude:: ../examples/research.sh
   :language: bash
   :start-after: # start project
   :end-before: # end project

Start the Web UI in the background using the same shell. Open
``http://localhost:8765/research/`` and select **Warmup study**. Use an alternate
``--port`` and update the URL if 8765 is already in use.

.. code-block:: bash

   expnote web --workspace warmup-runs --detach --no-open

Methodology Discussions & Annotation Feedback
--------------------------------------------

Before Plan, follow **Methodology / Discussion → Decision → Plan → Exec →
Evidence → Result**. The hierarchy is **Topic → Round (terminal | documents) →
Document**: at most one summary per round; none is required. Feedback and reader
cursors live in SQLite outside the vault. Markdown remains readable on its own.

Create a topic and inspect it:

.. code-block:: bash

   expnote discuss topic new 20261207_warmup-method --title 'Warmup methodology' --apply
   expnote discuss topic list --json
   expnote discuss topic show 20261207_warmup-method --json
   expnote discuss round open --topic 20261207_warmup-method --mode documents --apply

Opening is optional: the first publish, response or relay can open a round.
Use ``--topic`` when inference is ambiguous. New numbered Markdown files include
an author block (Model, Dispatcher, Date, Status; Chinese labels are accepted).
``reports/NN_name.md`` is a report; a top-level file is a summary (``--as-note``
selects a note). ``publish`` reads title and provenance from the file.

.. literalinclude:: ../examples/research.sh
   :language: bash
   :start-after: # start discussion
   :end-before: # end discussion

The documents round uses four commands, then a check that the page is up to date:

.. code-block:: bash

   expnote discuss read --json
   expnote discuss publish reports/07_analysis.md 08_summary.md --apply
   expnote discuss respond response.yaml --apply
   expnote discuss ack --upto 42 --apply
   expnote discuss turn check

Use the actual ``cursor`` returned by ``read`` instead of 42. ``read`` does not
acknowledge feedback; it can ingest direct file edits as user feedback. Sub-agents
run ``discuss read`` read-only and **never ack**. The main reader acknowledges
only processed items. ``respond`` acknowledges replied items in the response.
Never edit an already tracked file in place: write a separate replacement, then
use ``expnote discuss publish TRACKED-PATH --from replacement.md --apply``.
Open feedback on older versions remains visible and keeps its original anchor.

A response YAML can combine replies, questions, relayed words and rulings:

.. code-block:: yaml

   round: {mode: documents, close: true}
   replies:
     - to: ANN-0001
       status: answered
       refs: ["08 §2", "reports/07_analysis.md §1"]
       body: "The derivation is in 07 §1."
   questions:
     - at: "08 §2"
       exact: "the condition"
       body: "Which condition do you mean?"
   relayed:
     - quote: "Use peak loss."
       about: topic
   rulings:
     - title: Readout rule
       decided: Use peak loss.
       reason: The user selected this criterion.
       basis: relayed[0]
   brief:
     model: example-model
     body: |
       Report 07 compares the two criteria; 08 sums it up. The readout rule
       is recorded.
   ack: upto

A turn ends on the page: the user reads the Web UI, not the terminal. ``brief``
stores what the turn found (at most 2000 characters, never edited; the newest is
shown first on the topic page); ``expnote discuss brief --body-file brief.md
--model M --apply`` stores one on its own. ``replies[].to`` also takes a list of
ids, a decision ``DQ-0003`` (the reply goes under the decision) and ``round:2`` or
``round:2-4`` (every user item of those rounds still without a reply). An answer
that is really a question is reopened with ``expnote discuss decision reopen
DQ-0003 --reason '...' --reply '...' --apply``; the answer stays in the
decision's thread as the user's words. ``expnote discuss turn check`` (read-only,
exit 1 with findings) reports unpublished documents in the topic folder, answers
without a ruling or a reply, the user's items without a reply and the absence of
a brief since the user last acted; ``read`` and ``respond`` report the same
findings as warnings.

Only include ``relayed`` quotes actually spoken by the user. Alternatively use
``expnote discuss relay --quote 'USER_WORDS' --apply``. These records await user
confirmation. Rulings without ``basis`` remain proposed; an agent cannot settle
or dismiss feedback without a user-origin ``basis``. Do not invent authorization.

A terminal round needs no document: run ``read --json``, optionally
``discuss find 'TERMS'``, then ``discuss respond - --apply`` with stdin YAML:

.. code-block:: yaml

   round: {mode: terminal, close: true}
   ack: upto

Add replies or relayed words as needed. A round can also close explicitly with
``expnote discuss round close --topic 20261207_warmup-method --apply``.

Review in Discussions
~~~~~~~~~~~~~~~~~~~~~

Open a Topic in the Web UI. **Latest from the agent**, at the top, shows the
newest brief, the documents published since the previous one and what needs the
user now; older briefs are folded, and what waits for the agent is listed as the
agent's, never counted as the user's work. **Undecided** lists one row per open
decision: its id, its one-line summary (or the first line of the question) and a
link to the document section it belongs to. Following the link opens the
document with the decision's card right after that section's heading (at the top
of the document, with a note, when the link names no section or the heading is
gone): the question, the options and a free-text answer, answered there with the
document's context. A decision linked to no document keeps its card folded under
its row. **Ask back** on a
decision sends the text as a question instead of an answer: the decision stays
open, waits for the agent and shows the agent's reply in its thread. **Glossary**
shows the project's terms and the topic's: terms an agent proposed come first,
each with **Agree**, **Edit and agree** (your own wording) and **Reject**; agreed
terms are in a folded table, each with **Retire**. In the
feedback tab, **Mark as handled** (on one of the user's items, or on all of a
round's items still waiting for the agent) takes items the user considers done
out of every waiting count; **Reopen** reverses it. The **Confirm Queue** lets the user confirm or correct
relayed words and rulings recorded on their behalf (**Confirm all** confirms the
whole queue). **Confirmed for you by the agent** holds the project's
delegated-confirmation switch, off by default: while it is on, items an agent
records with an ``adds`` note are confirmed for the user under that standing
permission instead of entering the queue, and are listed there, newest first,
with the user's words and the note, each with **Reject** (as from the queue),
**Flag for my review** (back to the queue) and **Confirm**. Switching it on
leaves the items already in the queue where they are. **Current Rulings** shows the
active methodology decisions. **Carried-Forward Open Feedback** keeps unresolved
items from earlier documents and versions visible. The **Rounds Timeline** shows
round modes, documents and replies with source references. Use the **Find Box**
to search prior discussion. Topic comments and approvals need no document.
Document review supports draft annotations followed by batch publishing, source
anchors, version history and diffs; drafts are not delivered until published.

Find prior answers and inspect their source:

.. code-block:: bash

   expnote discuss find 'peak loss' --topic 20261207_warmup-method --json
   expnote discuss rulings --topic 20261207_warmup-method --json
   expnote discuss show DOC-ID --version 1 --lines 1:20

Import and export
~~~~~~~~~~~~~~~~~

.. code-block:: bash

   expnote discuss import ./existing-topic --topic imported --json
   expnote discuss import ./existing-topic --topic imported --apply
   expnote discuss export --topic imported --dest ./discussion-export \
     --include-annotations --include-revisions --apply

Import plans and validates the whole folder before applying atomically. It keeps
file names and bytes, assigns rounds, and imports ``by user:`` passages as user
feedback. Use ``--map mapping.yaml`` for explicit assignments, including files
without numbered prefixes. ``_expnote/`` is excluded from document import.
Export preserves relative file names for a round trip; optional flags include
annotation records and revision snapshots. Generated ``_expnote/FEEDBACK.md``
contains verbatim feedback, source excerpts, threads and statuses. Do not edit
this generated projection. ``export-store`` and ``restore-store`` manage the
separate ``ops/annotations.jsonl`` backup. Writes preview with exit 4 until
``--apply``.

Propose and approve a plan
--------------------------

The plan defines the question, the two arms, and the criterion used to read
the results. ``new plan`` first previews the write. Exit status 4 means a
write is pending. The second command applies it. The shell block fills in
the note body and preserves the generated frontmatter.

.. literalinclude:: ../examples/research.sh
   :language: bash
   :start-after: # start plan
   :end-before: # end plan

Open the **Approve the warmup study** decision under **Waiting on you** in the
Research UI. Read the plan and select **Approve**, then confirm the preview.
The decision is ``WARMUP-DEC-0001`` in this new project.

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

Open **Peak loss** in the Research UI. Inspect the figure and enter ``1.20``
for **No warmup** and ``0.67`` for **Linear warmup** in **Value**. Select
**Save and mark labelled**, then confirm the preview. The evidence status
becomes ``labelled``. If the UI reports a quiet window after a file edit,
wait for the indicated interval and retry.

Submit and close the study
--------------------------

Write the result around the pre-registered criterion. Cite the evidence and
state the scope of the finding. Submitting the result moves it to
``first-read`` and advances the plan to ``read-out`` once its gates pass.

.. literalinclude:: ../examples/research.sh
   :language: bash
   :start-after: # start result
   :end-before: # end result

Open the result from **Waiting on you**. Check the cited evidence, select
**Pass review**, and confirm the preview. The result becomes ``confirmed``.

.. literalinclude:: ../examples/research.sh
   :language: bash
   :start-after: # start close
   :end-before: # end close

Open the plan in Research and use **Close plan** to record the closure reason,
review the preview and confirm. Run ``expnote check`` once more. The project
should report zero failures and the plan should show ``closed``. When done, stop the background Web UI with ``kill PID``, using the process
ID printed at startup.

For project profiles, deviations, and backup, see :doc:`/research-vault`.
For the CLI workflow that agents can consult, run ``expnote guide research``.

Read map changes with ``expnote discuss map --since-round N --format json|mermaid``.
Use ``respond.map`` to add nodes, link evidence, and update own statuses.
The discussions root's generated ``_expnote/ROADMAP.md`` contains each topic's map
and ``_expnote/CONSENSUS.md`` the rulings in force; ``_expnote/GLOSSARY.md`` the
agreed terms (project-level, then per topic) and the proposals not yet agreed;
the topic Web UI offers a Main-Line Map and per-round change summaries.
