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
- **Close** refuses while any Finding the plan produced is unresolved
  (`LOOP.NO_FINDING`, `LOOP.FINDING_UNRESOLVED`), and `--force` does not skip
  that gate.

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
| `rendered` | the page exists and needs labels | `ev label set`, `ev label commit` (user acts) |
| `labelled` | the user labelled the figures and the endpoint table | terminal |
| `label-na` | labelling does not apply, recorded as such | terminal |

The label steps need the user's authorization; `ev label show` prints the table
and the sha256 to pass as the compare-and-swap base.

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

| State | Means | Moved on by |
| --- | --- | --- |
| published, uninstructed | the user published but no instruction was recorded | `batch instruct` |
| instructed | the batch carries the user's chosen option | `batch deliver` |
| delivered | the agent delivered the matching kind of record | terminal |
| historical | published before the dialog existed | terminal, asks for nothing |

## Runs (the registry)

| State | Moved on by |
| --- | --- |
| `running` → `finished` / `failed` | `run update --status …`, `run refresh`, or `sync wandb-status --apply` |
| any → deleted | `run delete` sets a deletion timestamp; the row stays, the lists and matrices stop showing it |

## Where to look next

- {doc}`research-loop` — these states in the order you meet them.
- {doc}`methodology-records` — what each record means.
- {doc}`../reference/errors-and-exit-codes` — the codes each refusal returns.
