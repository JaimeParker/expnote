(en-concept-blueprint)=

# Blueprint
A Blueprint is the one map of a whole study. It gives you a view of what the
study is trying to accomplish, what work has settled, what is still open and
what comes later.

Meet a Blueprint before creating the first Plan. It grows from the Ruling,
Decision, Question and Risk records that belong to the study, and each row
shows what evidence or action belongs in that part of the plan.

Keep one for every study. It is not a second task tracker: its phase and step
statuses update from the linked Methodology records. When a Decision is
answered or goes under review, or a Ruling becomes in force, the Blueprint
shows the new state automatically.

## Versions and proposals

An approved Blueprint version is a readable snapshot: later work does not
rewrite it. Editing approved structure creates a proposal rather than changing
the approved version. expnote can keep one waiting proposal at a time. If the
agent proposes a replacement while one is waiting, both proposals remain in
history, but only the newest is waiting for your decision. Only you approve or
reject it. Approval creates the next approved version and never silently edits
the linked RUL, DSN, QST or RSK record.

The built-in `ppo` sample has approved v1 and a waiting v2 proposal. Use
`methodology blueprint show --version 1` to read v1 and `blueprint show` to
inspect the current approved version or waiting proposal.

## CLI

The CLI is useful for exporting and reviewing a map outside the Web UI.
Read the approved or waiting structure first, edit a template copy, and let
the propose command validate the file before it changes the project.

```bash
expnote methodology blueprint show [--version N] [--format markdown|json] [--json]
expnote methodology blueprint export-template [--proposal] [--out FILE] [--json]
expnote methodology blueprint propose FILE [--reason "…"] [--apply] --agent <model> [--json]
expnote methodology blueprint approve --revision N --agent <model> --quote "…" --apply
expnote methodology blueprint reject --revision N --agent <model> --quote "…" --apply
expnote methodology blueprint diff [--from V] [--to V] [--json]
```

`export-template` writes a proposal-shaped file for the approved or waiting
version. `propose` previews a semantic diff without `--apply`; with `--apply`
it stores the waiting proposal. `approve` and `reject` require the exact waiting
revision and the user's own words. They are **your** acts: you approve or
reject on the Web page. The CLI form exists for an agent relaying what you
said, so it names the agent (`--agent <model>`) and carries your words
verbatim (`--quote`, `--choice` or `--choice-file`); see
{doc}`authorship`.

## Start a Blueprint for a new study

Use this numbered sequence.

1. **Export the template.** Run
   `expnote methodology blueprint export-template --out blueprint.yml`.
   With no Blueprint, this creates a starting structure. Without `--apply`,
   proposal-style commands remain previews.
2. **Edit the file.** Keep the phases in study order. Add parts and steps, and
   place RUL, DSN, QST or RSK ids in the links for each step. Write short
   titles and summaries that another reader can understand.
3. **Preview the proposal.** Run
   `expnote methodology blueprint propose blueprint.yml --agent <model> --reason "Initial study map"`.
   This prints a step-by-step diff. Without `--apply`, it does not change the
   project.
4. **Apply the proposal.** Add `--apply` once the preview is correct:
   `expnote methodology blueprint propose blueprint.yml --agent <model> --reason "Initial study map" --apply`.
   The proposal waits for you.
5. **Approve it (you).** In `#/p/<project>/methodology/blueprint`, review the
   diff and choose **Approve** or **Reject**. If you tell an agent instead,
   it relays your words:
   `expnote methodology blueprint approve --revision N --agent <model> --quote "Approve this Blueprint" --apply`
   (or `blueprint reject` with the same flags).

## Web page

Open `#/p/<project>/methodology/blueprint`. The page shows the phases × parts
view, the pipeline outline, the waiting proposal diff, and all live records
sorted by whether they belong to a step. Editing a step starts a proposal or
updates the waiting proposal. **Approve** and **Reject** are user actions.

## Where we are in the sample

The `ppo` sample uses three phases and three parts:

```text
                         Frame the comparison  Run the comparison  Tune and follow up
Objective                ● State KL target     ↻ Update rule        –
Evidence                 ● One plan            ● Toy check  ◇ Seed  –
                                                      spread
Tuning                   –                     –                    ○ Choose next arm
                                                                    ◷ Adaptive KL-penalty variant (later)
```

The grid is a compact view of `METHODOLOGY.md`: in the first phase, both
objective and evidence have settled steps; the first comparison is under
review; the next-arm decision is open; and the adaptive KL-penalty variant is
a later step shown postponed until that decision is made.

## Status legend

The following symbols are computed by `methodology_blueprint.py` each time the
page is read. The first applicable state in the attention-first list controls
the step's main symbol.

| Symbol | State | What makes it apply |
| --- | --- | --- |
| ● | Settled | A linked Ruling is in force, a Decision was chosen by the user, or a Question is answered or converted. |
| ◐ | Settled but unconfirmed | A linked Decision was chosen by an agent-default method or came from the migrated decision store; it may need user confirmation. |
| ↻ | Under review | A linked Decision is in the review state, or a reopened Decision is open again. |
| ○ | Open | The step has an open Decision or Question, or a proposed Ruling that has not become in force. |
| ≠ | In conflict | The approved or proposed step text contains a disagreement. |
| ✕ | Missing | The step has no live record and no document that explains it. |
| ◇ | Only in a document | The step has a linked document but not yet a settling Methodology record. |
| ◷ | Postponed | The step is in a `later` scope, regardless of its other record state. |
| – | No step | The phase and part intersection is empty. |

The check order is in-conflict, under review, open, settled-but-unconfirmed,
settled, only in a document, then missing. A later step is always displayed as
postponed.

## How a result revises the Blueprint

After a Plan closes, a confirmed Result may change a tested DSN, produce new
Findings, or reveal a missing or postponed part. The agent proposes a
Blueprint revision that records that outcome and the next phases or steps.
The user reviews and approves or rejects the proposal before it becomes an
approved version. The next Methodology round can open at that revision, and a
new Plan can test the changed Decision or Question.
