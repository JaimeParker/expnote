(en-state-machines)=

# State machines

Every record kind in expnote has a small state space, a command that moves it,
and a refusal for the moves it does not allow. This page collects them so you can
tell from an id and a status what may happen next.

Two conventions hold everywhere:

- **Writes preview.** A command without `--apply` is a dry run and exits 4.
- **Refusals are errors.** A refused move writes nothing and returns exit 5
  (conflict or gate) unless the table says otherwise.

## Plans

| State | Means | Moved on by |
| --- | --- | --- |
| `draft` | written, not yet approved | `plan submit`, then `plan advance --to approved` |
| `approved` | authorized to run | `plan advance --to running` |
| `running` | data is being produced | `plan advance --to read-out` |
| `read-out` | evidence and result are being written | `plan advance --to confirmed` |
| `confirmed` | the result is confirmed | `plan advance --to closed` or `plan close` |
| `closed` | done | `plan reopen` starts a new cycle |
| `withdrawn` | the user stopped it | terminal |
| `superseded` | another plan replaced it | terminal |

Gates on the way:

- **Approval** needs a methodology link: `methodology plan link … --tests DSN-…`
  or `methodology plan request … --quote …`. Without one:
  `LOOP.PLAN_UNLINKED` (5). Plans present at the v14 migration are exempt.
- **`GATE_FAILED` (exit 1)** means the step is not ready; the output lists what
  is unmet.
- **`confirmed`** needs a confirmed result for the plan.
- **Close** does not need a Finding, but refuses while any Finding the plan
  produced is unresolved (`LOOP.FINDING_UNRESOLVED`), and `--force` does not skip
  that gate.

The text of a plan past `draft` changes only through a revision that the user
approves (`plan revise`, or **Edit as a revision** on the plan page):

| Revision | When | Effect on approval |
| --- | --- | --- |
| text | nothing downstream changes | the page shows the new text; every state stays |
| contract | an impact list says what happens to finished work | the plan is `running`; reused stages keep their checklist; a confirmed result returns to `draft` |

A `closed` plan is reopened first. One revision waits at a time.

## Execution stages

`PLAN-001-S1` is one stage of a plan.

| State | Means | Moved on by |
| --- | --- | --- |
| `draft` | rules summary written | `exec freeze …` |
| `frozen` | rules hash stored; changing them is a deviation | `exec advance --to running` |
| `running` | the stage is executing | `exec advance --to done` |
| `done` | complete | terminal (a new stage gets a new id) |
| `aborted` | stopped early | terminal |

Freezing takes either a user-confirmed rules decision (`--rules-decision`) or,
for a stage that adds no new judgement rules, the agent path
`--self-approve --no-new-rules`. `--amend` re-freezes against a registered
deviation, which is how a rules change stays visible.

## Evidence

| State | Means | Moved on by |
| --- | --- | --- |
| `rendered` | the page exists and needs labels | `ev label set`, `ev label commit` (the agent, with an authorization) |
| `labelled` | the figure labels are filled and committed | terminal; a changed page is registered and committed again |
| `label-na` | no label applies; `label_na_reason` says why (`ev label commit --not-applicable`) | terminal; as above |

The label steps need an authorization: the user's words, or the confirmed decision
that delegates labels to the agent. The user confirms the labels when passing the
result, and may also fill them in the Web UI. `ev label show` prints the table and
the sha256 to pass as the compare-and-swap base.

## Results

| State | Means | Moved on by |
| --- | --- | --- |
| `draft` | the agent's write-up, not yet read | `res submit` |
| `first-read` | ready for the user | `res review --verdict pass` or `--verdict return` |
| `confirmed` | the user confirmed the readout | terminal (plan may close) |
| `superseded` / `withdrawn` | replaced or dropped | terminal |

`res review` is a user act and needs `--authorization` with the user's own words
(exit 7 without it). Confirming writes review marks on the methodology records
the plan tested and moves those Decisions to `review`; if the mark write fails
after the commit, the result stays confirmed and you get
`LOOP.REVIEW_MARK_MISSING` (repair with `methodology review --sync --apply`).

## Methodology Decisions

| State | Means | Moved on by |
| --- | --- | --- |
| `open` | waiting for the user | `decision answer` (user words), or `decision default` (agent, by a published method) |
| `decided` | an option was chosen | `decision flag` (needs a Finding if the user decided it), or a plan's confirmed readout |
| `review` | the choice is being re-examined | `decision keep`, `decision change` |
| `superseded` | another Decision replaced it | terminal |
| `withdrawn` | the user withdrew it | terminal |

Which option is chosen is data, not a state: `decidedBy` records `user` or
`agent-default`, so an agent-decided point is always visible as such and always
reopenable.

## Methodology rounds

Each Methodology discussion topic has numbered rounds (`<topic>#<n>`) with
`status` `open` or `closed`; there is at most one open round per topic.

| State | Means | Moved on by |
| --- | --- | --- |
| `open` | the topic's current round; its documents, annotations and batches belong to it | `round close <topic> --quote "<the user's words>"` (user act) |
| `closed` | finished; documents and annotations stay on the round, and open Decisions are carried past it | terminal; `round open <topic>` starts `<topic>#<n+1>` |

## Blueprint versions and proposals

Approved versions are immutable snapshots with sequential numbers. At most one
proposal waits at a time; a new proposal or step edit marks the waiting one
`replaced` and inserts a fresh `proposed` version.

| State | Means | Moved on by |
| --- | --- | --- |
| `proposed` | the waiting proposal | `blueprint approve --revision N` or `blueprint reject --revision N` (user act), or replaced by a newer proposal |
| `approved` | an immutable approved version | a later proposal is based on it; it is never edited |
| `rejected` | the user rejected the proposal | terminal |
| `replaced` | a newer proposal took its place while waiting | terminal |

Step states (`settled`, `settled_unconfirmed`, `only_in_document`, `open`,
`under_review`, `in_conflict`, `missing`, `postponed`) are computed from the
linked Rulings, Decisions, Questions and Risks on every read and never stored.

## Questions

| State | Moved on by |
| --- | --- |
| `open` → `answered` | `question answer QST-… --answer … --finding FND-…` (needs a recorded Finding) |
| `open` → `converted` | `question convert QST-… --to DSN-…` (the Decision supersedes the Question) |
| `open` → `dropped` | `question drop` — the user's act |

## Risks

| State | Moved on by |
| --- | --- |
| `open` → `realized` | `risk set RSK-… --status realized` (with `--evidence`); every Decision it depends on goes to `review` |
| `open` → `retired` | `risk set … --status retired` (the risk no longer applies) |

## Rulings

| State | Means | Moved on by |
| --- | --- | --- |
| `proposed` | a pending text, not in force | `ruling approve` / `ruling reject` (user) |
| `in force` | the approved text is the project's principle | `ruling amend` (a new text, proposed), `ruling retire --reason` |
| `retired` / `withdrawn` | no longer in force | terminal |

Approval checks the text id the user was shown; a `--choice` whose text differs
is `CHOICE_TEXT_MISMATCH`, and nothing is written.

## Working agreements and glossary terms

| State | Moved on by |
| --- | --- |
| `proposed` → `agreed` | `agreement approve --expected-text …`, `glossary agree --expected-version …` (user) |
| `agreed` → `retired` | `agreement retire`, `glossary retire` |
| `proposed` → `retired` | the same commands; for a term this is recorded as a rejection |

## Findings

| State | Moved on by |
| --- | --- |
| recorded | `finding no-consequence --reason …` marks it as changing nothing |
| recorded | `finding retract --reason … [--superseded-by FND-…]` |

A retracted Finding stays readable; new links to it are refused
(`FINDING_RETRACTED`).

## Annotation batches

A batch is a `review_batches` row with `status` `draft` or `published`; its
instruction (`batch_instructions`) is `open` or `closed`; and each annotation
has `status` `draft`, `open`, `needs_research`, `answered`, `settled` or
`dismissed`.

| Kind / state | Means | Moved on by |
| --- | --- | --- |
| batch `draft` | left from older versions' drafts; not sent yet | Review complete sends it |
| batch `published` | published with the user's instruction or publish request | terminal for the batch row (never reverts) |
| instruction `open` | waiting for the agent | `batch deliver`, `doc publish --for-batch`, `doc new --for-batch`, or `batch instruct` (user's words); a `note` batch closes at publishing |
| instruction `closed` | delivered, or the user's notes closed at once | terminal |
| annotation `open` | saved: agents can read and reply; the document is revised after Review complete | the user saves it (legacy `draft` → `open` when sent) |
| annotation `needs_research` → `answered` | needs investigation, then an agent fulfilment is recorded | a reply or delivery records the outcome; on a workflow-v2 annotation a fulfilling outcome leaves it `answered` (delivered; nobody has to act) |
| annotation `settled` | closed | the user, or optionally `confirm-delivered` (agent basis) after a delivery; terminal unless the user reopens it |
| annotation `dismissed` | set aside with an agent or user basis | terminal unless the user reopens it |

Only the user reopens a `settled` or `dismissed` annotation. A published batch
whose instruction row does not exist yet is shown as `uninstructed` until
`batch instruct` records the user's words.

## Runs (the registry)

| State | Moved on by |
| --- | --- |
| `running` → `finished` / `failed` | `run update --status …`, `run refresh`, or `sync wandb-status --apply` |
| any → deleted | `run delete` sets a deletion timestamp; the row stays, the lists and matrices stop showing it |

## Where to look next

- {doc}`research-loop` — these states in the order you meet them.
- {doc}`methodology-records` — what each record means.
- {doc}`../reference/errors-and-exit-codes` — the codes each refusal returns.
