# Plan, exec plan, evidence, result

The four research notes a plan moves through, as schema-3 templates you can copy
into your project's `templates/` folder. Measured numbers belong to evidence; the
plan carries the questions (`Q1`, …) and the read-out rules (`R1`, …), and the
other pages refer to those ids.

| Note | Type | Lives in (profile `folders`) | Written by |
| --- | --- | --- | --- |
| Plan | `plan` | `plans/` | the user, with the agent |
| Exec plan | `exec-plan` | `ops/` | the agent |
| Evidence + appendix | `evidence`, `evidence-appendix` | `evidence/`, `ops/` | the agent, labels included |
| Result | `result` | `results/` | the agent, reviewed by the user (who thereby confirms the labels) |

`expnote new plan|exec|ev|res` fills these from the project profile
(`templates.files.<kind>`), falling back to the built-in skeleton. Text between
the profile's `templates.doc_markers` lines is removed from the generated note, so
a template can explain itself. `aliases` and `record_id` of a template are not
copied. Placeholders: `{{id}}`, `{{title}}`, `{{date}}`,
`{{plan}}`, `{{plan_id}}`, `{{stage}}`, `{{ev}}`, `{{appendix}}`, plus
`{{rules_heading}}`, `{{label_heading}}` and `{{observation_heading}}` from the
profile headings. A section number before a profile heading is ignored:
`## 3. {{rules_heading}}` is still the rules section. When a page has both, a
heading without a number is taken first; `check` reports such a page, `exec freeze`
refuses it and so does a template. After the heading's words only punctuation should
follow (`## 3. {{rules_heading}}: details`).

## Plan

```markdown
---
schema: 3
type: plan
id: "{{id}}"
title: "{{title}}"
status: draft
created: "{{date}}"
owner: ""
---
# {{id}}: {{title}}

## 1. Question

One sentence: what do we want to learn?

## 2. Scope

What is run: tasks, data, budget.

## 3. What to test

- **Q1**: is the score of method A above the baseline?

## 4. Read-out rules

Written before any data exists. The thresholds and the wording of every verdict
stand here and nowhere else.

### 4.1 Rules

| Rule | Question | Quantity and where it is read | Condition | Verdict wording |
|---|---|---|---|---|
| R1 | Q1 | final score, endpoint table | difference ≥ 2.0 | above / not above / inconclusive |

### 4.2 Figure labels

| Label column | Figure | Values | Used for |
|---|---|---|---|
| Trend | 1 | rising, flat, falling | Q1 |

## 5. Alternatives and prior evidence

What else was considered, and which decisions or findings rule it out.
```

Keep `status: draft` until the plan is approved; approval records the decision id
in `approved_decision`, closing records `closed_decision` and `result`.

## Exec plan

One exec plan per stage (`PLAN-001-S1`). It holds the commands, the servers and the
**rules summary**: how each rule of the plan is computed, with no threshold of its
own. `exec freeze` stores a hash of that section in `rules_sha256`, and editing it
afterwards needs a registered deviation.

```markdown
---
schema: 3
type: exec-plan
id: "{{plan_id}}-{{stage}}"
plan: "[[{{plan}}]]"
stage: "{{stage}}"
status: draft
created: "{{date}}"
servers: []
expnote_topic: ""
rules_decision: ""
approved_by: ""
new_rules: false
rules_sha256: ""
frozen_on: ""
---
# Execution plan: {{plan}} {{stage}}

Plan: [[{{plan}}]].

## 1. Setup

What this stage runs: each run, its settings and seeds.

## 2. Materials and commands

The script, the environment, the flags, the output paths.

## Rules summary (needs confirmation)

The rules, thresholds and verdicts are those of the plan, section 4; this section
fixes only how each one is computed.

| Rule | Data source | Window and aggregation | Script |
|---|---|---|---|
| R1 | eval/score | mean of the last 5 evaluations, then over seeds | endpoint.py |

## 3. Risks and resources

What could invalidate the stage, and the fallback for each risk.
```

`approved_by` records who approved the rules (`user`, or the agent when no new
judgement rule was added: `exec freeze --self-approve --no-new-rules`);
`new_rules: true` means the stage introduced rules that needed a decision.

## Evidence page

Four sections, in this order. The endpoint table and the label table are different
things: the first holds numbers, the second how the figures read. The label columns
are the ones the plan declared (section 4.2).

```markdown
---
schema: 3
type: evidence
created: "{{date}}"
plan: "[[{{plan}}]]"
exec_plan: "[[exec--{{plan_id}} {{title}}]]"
question: "Q1"
status: rendered
figures: ["figure-name.svg"]
runs: ["run0001"]
appendix: "[[{{appendix}}]]"
labelled_by: ""
labelled_on: ""
label_authorization: ""
---
# {{ev}}

Answers: Q1 (rule R1) of the plan [[{{plan}}]].

Numbers, run identity and provenance: see the appendix [[{{appendix}}]].

## Figures

![[figure-name.svg]]

## Endpoint table

| Run | Final metric | Secondary metric |
|---|---|---|
| A |  |  |
| B |  |  |

## Figure labels

| Run | Trend |
|---|---|
| A |  |
| B |  |

## Observation
```

`status` moves `rendered` → `labelled`, or `label-na` when no label applies. The
agent fills the labels and the **Observation** (what is seen, not the verdict) and
commits them; `label_authorization` keeps the user's words or the confirmed decision
that delegates labels. The user confirms the labels when reviewing the result, and
may also fill them on the page. The shortest sequence publishes both with the page:

```bash
expnote ev publish <EV> --from-file page.md --expected-sha256 <SHA> --apply
expnote ev register <EV> --exec <EXEC> --from-file outputs.json --apply
expnote ev label commit <EV> --authorization <DECISION_ID> --apply
```

Until the commit, `check` reports `EV.OBSERVATION_BEFORE_LABEL`. After a returned
result, run the same three commands for a changed page, then `res submit`.

When no label applies (an audit, for example), leave the label table empty or remove
it, and record why; such a page may also have no `figures`:

```bash
expnote ev label commit <EV> --not-applicable "<why>" --authorization <DECISION_ID> --apply
```

## Evidence appendix

The twin note that carries numbers and provenance, so the page the user reads
stays short. Its tables mirror the evidence page row for row.

```markdown
---
schema: 3
type: evidence-appendix
created: "{{date}}"
parent: "[[{{ev}}]]"
plan: "[[{{plan}}]]"
runs: ["run0001"]
expnote_snapshot: ""
generated_by: "agent:{{model}}"
---
# {{appendix}}

Evidence page: [[{{ev}}]].

## Run identity

| Run | Method | Seed | Notes |
|---|---|---|---|
| run0001 | A | 1 |  |

## Tables

The full tables, every row and column the figures came from.

## Checks

What was verified: the runs share the task and the seed set, the figures are
copied into the images directory under the profile prefix, nothing was rerun
silently.
```

## Result

One final result per plan (per cycle). It cites its evidence, names any deviation,
gives the verdict of each rule and then interprets it. It states findings, not next
steps.

```markdown
---
schema: 3
type: result
id: "{{id}}"
plan: "[[{{plan}}]]"
status: draft
evidence: ["[[{{ev}}]]"]
decisions: []
reviewed_by: ""
created: "{{date}}"
deviation_impact: none
submitted_on: ""
reviewed_on: ""
review_authorization: ""
---
# RES-{{plan_id}} {{title}}

## 1. Summary

- **Q1**: the answer in one or two sentences (R1).

## 2. Execution and deviations

Every deviation from the frozen rules, and whether it affects a verdict.

## 3. Verdicts by rule

| Rule | Condition | Observed | Verdict | Evidence |
|---|---|---|---|---|
| R1 | difference ≥ 2.0 |  |  |  |

Quote the condition and use the plan's verdict wording; do not restate it loosely.

## 4. Interpretation

What the verdicts mean for each question. Mark your own inference as such.

## 5. Exploratory analysis

What was noticed but was not pre-registered. Say plainly that it is exploratory.

## 6. Scope and limits

What the result does not cover: tasks, seeds, budgets, wall-clock cost.
```

`deviation_impact` is `none | weak | moderate | affects`. The agent submits
(`res submit`, which records it and moves the plan to `read-out` when the gates
pass); the user reads it and passes it (`confirmed`) or returns it with remarks.
Passing it also confirms the evidence labels it relies on; the submission records the
reviewed version of each evidence page. A return appends a `## Review remarks`
section and puts the note back to `draft`.

A profile `names.res` pattern may use `{id}` (`RES-PLAN-001`, then
`RES-PLAN-001-cycle2` after `plan reopen`), so the pages of two cycles never collide.

## How the four notes link

- The plan names the decisions that approved it and, when closed, its result.
- The exec plan links its plan and the decision that froze its rules.
- The evidence page links its plan, its exec plan and its appendix; the appendix
  links back and lists the runs.
- The result links the plan and every evidence page it rests on.

The methodology side of the same loop — what the plan tests, the Findings its
result produced, and the review marks a confirmed result writes — is described in
{doc}`../guides/agent-protocol`.

## Checklist before you submit

- Each question is one sentence and the rules were written before the data.
- Every number in the evidence page is in the appendix too, row for row.
- The labels are committed, citing the user's words or the decision that delegates
  them, or the page is marked not applicable with a reason.
- The result gives a verdict for every rule id, and every deviation is listed with
  its impact.
- `expnote check` reports no `FAIL` on these notes.

## See also

- The lifecycle and gates: {doc}`../concepts/state-machines`.
- The evidence and result pages: {doc}`../guides/web-ui-research`.
- A finished run record to pair with them: {doc}`training-record-example`.
