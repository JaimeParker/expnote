(en-research-loop)=

# The research loop: from question to the next round

A research SOP is a way to keep a study answerable. It records not only the
numbers, but also the question, the rules used to produce the numbers, the
user's reading of the result and the consequences for the next attempt.

Follow the loop when you begin a study or start a follow-up cycle. The sample
TRPO-to-PPO study shows the complete first cycle and leaves a draft for cycle
two.

```text
0 Blueprint ──► 1 Question/topic ──► 2 Methodology round ──► 3 Plan
                                                           │
                                                           v
4 EXEC + Runs ──► 5 EV + RES ──► 6 Findings/Analysis
        ▲                                  │
        │                                  v
        └────────── 7 Next round ◄─────────┘
             │
             ├──► 2 new Methodology round
             └──► 0 Blueprint revision
```

The tables below are a command map, not the full state model. See
{doc}`/concepts/state-machines` for every state and transition. In the CLI an
agent names itself on every write (`--agent <model>`); a user act relayed by an
agent carries the user's words verbatim (`--quote` or `--choice` for
methodology acts, `--authorization` for workflow acts such as `ev label`,
`decision set`, `res review` and `plan close`). The user's own route is the
Web UI.

## 0. Start with a Blueprint

**Why this step exists:** a new study can generate many decisions before it
produces one result. A Blueprint is a simple progress map of the whole study,
so the team can see what is settled, what is open and what is still later.
It is recommended first because it changes with the linked records instead of
becoming an unrelated checklist.

This step produces and reads the following objects:

| Produce | Acts | CLI | Web UI |
| --- | --- | --- | --- |
| Blueprint v1 (approved) | the agent (or you) proposes; you approve | `expnote methodology blueprint show`, `export-template`, `propose`, `approve`, `reject` | `#/p/ppo/methodology/blueprint` |

A Blueprint maps ordered phases and parts of steps to RUL, DSN, QST and RSK
records. Step status is computed, not stored. In the built-in sample, v1 is
approved and a proposed v2 is waiting. See {doc}`/concepts/blueprint`.

## 1. Define or discover the question

**Why this step exists:** a topic, a document or a conversation should not
silently become the question. A `QST-` record gives the open problem a stable
name, while a dated Methodology topic gives that problem a place for discussion.
Keeping the two distinct lets later decisions point to the question itself.

Use this table to distinguish the Question record from the discussion topic:

| Produce | Acts | CLI | Web UI |
| --- | --- | --- | --- |
| QST-0001, or a dated Methodology topic | agent or user raises a question; user may answer/drop | `expnote methodology question new --text "..." --apply` | `#/p/ppo/methodology` |
| Topic `20260105_trpo-to-ppo` | agent creates; user checkpoints | `expnote methodology topic new 20260105_trpo-to-ppo --title "TRPO vs PPO"` | `#/p/ppo/methodology/topic/20260105_trpo-to-ppo` |

The topic is a dated conversation container, not the question record.

## 2. Discuss in Methodology

**Why this step exists:** discussion turns unstructured reading and feedback
into reusable Methodology records. Rulings state principles, Decisions settle
design points, Questions preserve open problems, Risks name failures and
Findings summarize evidence. Documents and annotations keep the exact words
and the version they referred to.

The following table identifies the outputs of discussion and who can change
them:

| Produce | Acts | CLI | Web UI |
| --- | --- | --- | --- |
| RUL-0001, DSN-0001, TERM-0001, QST-0002, RSK-0001, FND-0001 | agent proposes/records; **you approve, answer or agree** | `expnote methodology round open|close`, `ruling`, `decision`, `glossary`, `finding`, `question` | `#/p/ppo/methodology/topic/20260105_trpo-to-ppo` |
| DOC-0001 and versions; BAT-0001 annotations | you annotate and publish; agent replies | `expnote methodology doc new|publish|show`; `reply`; `confirm-delivered` | Methodology document page |

Documents, versions and section-anchored annotations preserve the exact words
and target version. See {doc}`/concepts/documents-and-rounds` and
{doc}`/concepts/annotations`.

## 3. Make and approve a Plan

**Why this step exists:** a Plan is pre-registration. Before data exists, it
states the question, scope, predictions, measurements and verdicts. This makes
it possible to distinguish a planned readout from an after-the-fact story.

**The approval link gate:** a Plan must say what Methodology Decision or
Question it tests, or it must record that you directly requested it. The
`methodology plan link` command gives the Plan a test link and written
prediction. Without such a link or request, approval refuses to continue.

The Plan and approval acts are:

| Produce | Acts | CLI | Web UI |
| --- | --- | --- | --- |
| PLAN-001, linked to DSN-0001 or QST-0001 | agent drafts; **you approve** | `expnote new plan --id PLAN-001 --title "..." --apply`; `expnote methodology plan link PLAN-001 --tests DSN-0001 --prediction "..." --agent <model> --apply` | `#/p/ppo/plan/PLAN-001` |

Approval is gated: the plan must test a live DSN or QST or contain a recorded
user request. The built-in sample's `PLAN-001` tests `DSN-0001`.
`expnote methodology plan request` records a direct user request instead.

## 4. Execute and register Runs

**Why this step exists:** the training or experiment can happen outside
expnote, but the study must record which Run Registry runs belong to it.
The EXEC stage freezes the rules first, so later changes cannot silently
rewrite the method.

Execution has two linked parts: freeze an EXEC stage, then bind existing Runs:

| Produce | Acts | CLI | Web UI |
| --- | --- | --- | --- |
| PLAN-001-S1, frozen rules hash | agent prepares; user rules are confirmed | `expnote new exec --plan PLAN-001 --stage S1 --title "Two-arm comparison" --apply`; `expnote exec freeze PLAN-001-S1 --rules-decision PPO-DEC-0002 --apply` | `#/p/ppo/plan/PLAN-001` |
| Registered Run rows `t2p-trpo-s1`, bound to EXEC | the agent registers/finishes Runs; user approves no rule changes | `expnote run add`, `expnote run update`; `expnote exec advance <EXEC> --to running --run t2p-trpo-s1 --apply` | Run Registry `#/run/t2p-trpo-s1` |

The EXEC freeze pins a rules hash before runs start. A rules change requires a
deviation and re-freeze. Run registration is separate: `exec advance --run`
binds an existing Run record; it does not create or launch training.

## 5. Render Evidence and write the Result

**Why this step exists:** a reader can be pulled toward a desired answer once
they see a result. Evidence labels record how the figures read before the full
readout, in columns the Plan declared before any data existed.

**The close gate:** a Result alone is not enough to close a Plan. You review
and confirm the verdict, and every Finding produced by the Plan must be resolved
or given an explicit no-consequence reason.

Evidence and Result use separate actors and gates:

| Produce | Acts | CLI | Web UI |
| --- | --- | --- | --- |
| EV--PLAN-001 Two-arm comparison, rendered then labelled | agent renders and labels, citing your words or a confirmed decision | `expnote new ev --plan PLAN-001 --exec PLAN-001-S1 --title "Two-arm comparison" --apply`; `expnote ev label ...` | `#/p/ppo/ev/EV--PLAN-001 Two-arm comparison` |
| RES-PLAN-001, confirmed | agent submits; **you review and confirm or return** | `expnote new res --plan PLAN-001 --title "..." --apply`; `expnote res submit`; `expnote res review --verdict pass --authorization "..." --apply` | `#/p/ppo/note/RES--PLAN-001 Two-arm readout` |

EV is per EXEC stage and may cite only Runs bound to that stage. RES is one
per Plan cycle and states the verdict against the prediction. Confirming the
Result is the user's act, and it confirms the labels too. See {doc}`/concepts/evidence-result-analysis`.

## 6. Record Findings and decide on Analysis

**Why this step exists:** a verdict is not yet a consequence for the method.
Findings separate specific claims from the result and connect them to Rulings,
Decisions, Questions or Risks. An Analysis is an optional larger synthesis
across Results; you decide whether that synthesis is needed.

The outputs and acts in this stage are:

| Produce | Acts | CLI | Web UI |
| --- | --- | --- | --- |
| FND-0001 / FND-0002 linked to PLAN-001 and DSN-0001 | agent proposes; user resolves consequences | `expnote methodology finding add ... --apply`; `finding no-consequence` | `#/p/ppo/methodology` |
| Optional research Analysis | **you decide whether to write it**; agent drafts | `expnote new analysis --title "..." --results RES-A --results RES-B --apply` | `#/p/ppo/methodology/doc/<DOC-id>` |

The Analysis command is new and intentionally refuses unconfirmed Results.
Every Plan cycle still has one final Result. Findings differ from both Evidence
and Analysis: a Finding is a sourced claim or interpretation linked into
Methodology.

## 7. Feed back and start the next round

**Why this step exists:** the loop is useful only if it changes the next
study. Confirmed Results move Decisions to review, Findings can create or
answer Methodology records, and a Blueprint proposal can revise the whole
plan of work. A new round or Plan turns those consequences into a next test.

The feedback side can produce several linked changes:

| Produce | Acts | CLI | Web UI |
| --- | --- | --- | --- |
| DSN under review, new RUL/QST/RSK, Findings | agent prepares; **you keep/change decisions** | `expnote methodology trace DSN-0001`; `expnote methodology round open|close` | Methodology index/topic page |
| Blueprint revision proposal v2 | agent proposes; **you approve or reject** | `expnote methodology blueprint propose FILE --agent <model> --apply`; `expnote methodology blueprint approve --revision N --agent <model> --quote "..." --apply` | `#/p/ppo/methodology/blueprint` |
| PLAN-002 and a new round | agent drafts; user approves the new plan | `expnote new plan --id PLAN-002 --title "..." --apply` | `#/p/ppo/plan/PLAN-002` |

The close gate requires a confirmed Result and resolution of every Finding
produced by the Plan. `expnote plan close ... --authorization "..." --apply`
cannot bypass unresolved Findings with `--force`.

## The loop in the sample

The built-in `ppo` project is standalone (`layout: managed`, `carrier: sqlite`);
its documents are SQLite-carried, each shown by its own id (`PLAN-001`). It begins
at Methodology topic `20260105_trpo-to-ppo`. Round 1 is a documents round and
contains `DOC-0001` ("Update rule"), whose first version was reviewed and
rewritten as v2, and `DOC-0002`, which sums up the round.

Publishing `BAT-0001` attached two user annotations to the exact document:
"Both arms should sit in one plan, not two." became `RUL-0001`,
and "State the KL target before the run." became `RUL-0002`. The agent delivered
`DOC-0001` v2, and the two annotations are settled. `RUL-0001` and `RUL-0002`
were approved as in-force rulings.

The discussion also produced `DSN-0001`, "Which update rule does the first
comparison test?" The user chose `clip`, with the words "Use the clipped
surrogate for the first comparison, with TRPO as the other arm."

The user-approved chain then becomes `PLAN-001`. It was submitted with a
strict-workflow contract for one `comparison` deliverable (`review: user`,
files `curve`, criteria final mean return and mean KL) and approved by the
confirmed research decision `PPO-DEC-0001` (`confirmedBy: agent-for-user`, with
the synthetic authorization "Approve PLAN-001 and run the baseline as written.").
The Plan tests `DSN-0001` and pre-registers that PPO-clip is not worse when its
return stays inside the TRPO seed spread and its mean KL stays below the target.

Before execution, `PLAN-001-S1` is frozen under the confirmed engineering
decision `PPO-DEC-0002` (`confirmedBy: agent-for-user`; authorization "Confirm
the rules summary for the first stage; freeze it."). Its stored and computed
rules hashes match, and it is bound to four existing Run Registry records in
workspace `ppo-runs`, topic "Two-arm baseline": `t2p-trpo-s1`, `t2p-trpo-s2`,
`t2p-ppo-s1` and `t2p-ppo-s2`. The runs are `finished` and tagged
`metadata.synthetic: true`.

Evidence note `EV--PLAN-001 Two-arm comparison` (`DOC-0006`, appendix
`DOC-0007`) is registered from `evidence/curve.json` and presents the endpoint
table and `trpo-vs-ppo.svg`; the agent labelled it for the user (`labelledBy: agent-for-user`): TRPO is the reference arm and PPO-clip is not worse within the
seed spread.

`RES-PLAN-001` (`DOC-0008`) confirms the pre-registered verdict for the
synthetic toy task. The user reviewed and confirmed it (`reviewed_by: agent-for-user`; authorization "Pass the two-arm readout; the pre-registered
verdicts hold."). Two Findings follow: `FND-0001` says the clipped arm matches
TRPO within the seed spread, and `FND-0002` says seed variance explains the gap.
FND-0002 is marked no-consequence because it changes no method choice.
`PPO-DEC-0003` (`confirmedBy: agent-for-user`; authorization "Close the baseline
plan; the readout is confirmed.") closed `PLAN-001`.

The second topic `20260119_clip-vs-kl` ("Epsilon or KL-penalty") has an open
round with `DOC-0003`, the open question `QST-0002`, the risk `RSK-0001`, the
findings `FND-0003` and `FND-0004`, and the proposed constraint `RUL-0003`.

The confirmed Result puts `DSN-0001` under review. A separate Decision,
`DSN-0002`, is open: "Which arm does the next comparison run?" Its options are
an epsilon sweep or an adaptive KL-penalty variant. `PLAN-002`, named "Clip
epsilon ablation", is a draft that tests DSN-0002, and the workflow decision
`PPO-DEC-0004`, "Choose the next arm for PLAN-002", is proposed. The Blueprint's
v2 proposal is waiting for you to approve or reject it; it adds a write-up step
and a later longer-runs step. The working agreement `WA-0001`, the proposed
ruling `RUL-0003` and the three glossary terms are also waiting for the user.

## Deviations

Anything outside the frozen EXEC rules goes in the deviation register with an
impact: `none`, `weak`, `moderate` or `affects`. Carry the impact into the
Result so later readers can judge a compromised readout.

## Next

- {doc}`/concepts/evidence-result-analysis`
- {doc}`/concepts/methodology-records`
- {doc}`/concepts/state-machines`
- {doc}`/tutorials/research`
