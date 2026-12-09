# Plan, exec plan, evidence, result

The four research notes a plan moves through, as schema-3 templates you can copy
into your project's `templates/` folder. Numbers belong to evidence; the plan
carries the question and how it will be read.

| Note | Type | Lives in (profile `folders`) | Written by |
| --- | --- | --- | --- |
| Plan | `plan` | `plans/` | the user, with the agent |
| Exec plan | `exec-plan` | `ops/` | the agent |
| Evidence + appendix | `evidence`, `evidence-appendix` | `evidence/`, `ops/` | the agent, labelled by the user |
| Result | `result` | `results/` | the agent, reviewed by the user |

`expnote new plan|exec|ev|res` fills these from the project profile
(`templates.files.<kind>`), falling back to the built-in skeleton. Text between
the profile's `templates.doc_markers` lines is removed from the generated note, so
a template can explain itself. Placeholders: `{{id}}`, `{{title}}`, `{{date}}`,
`{{plan}}`, `{{plan_id}}`, `{{stage}}`, `{{ev}}`, `{{appendix}}`, plus
`{{rules_heading}}`, `{{label_heading}}` and `{{observation_heading}}` from the
profile headings.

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

## 2. Scope and non-goals

What is in scope, and what this plan deliberately does not try to settle.

## 3. What to test

The arms, seeds, budgets, thresholds — but no measured numbers, those belong to
the evidence page.

## 4. How to read the results

The pre-registered verdicts: what counts as better, worse, or inconclusive.
Write this before any data exists.

## 5. Alternatives and prior evidence

What else was considered, and which decisions or findings rule it out.
```

Keep `status: draft` until the plan is approved; approval records the decision id
in `approved_decision`, closing records `closed_decision` and `result`.

## Exec plan

One exec plan per stage (`PLAN-001-S1`). It holds the commands, the servers and the
**rules summary**; once the rules are confirmed in a decision, `exec freeze`
stores a hash of that section in `rules_sha256`, and editing it afterwards needs a
registered deviation.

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
new_rules: true
rules_sha256: ""
frozen_on: ""
---
# Execution plan: {{plan}} {{stage}}

Plan: [[{{plan}}]].

## 1. Stages

What one stage runs, in one paragraph.

## 2. Materials and commands

The script, the environment, the flags, the output paths.

## Rules summary (needs confirmation)

- **Arms**: what each arm changes, and what stays fixed.
- **Seeds**: the seed set, identical across arms.
- **Budget**: the update or step budget both arms get.
- **Verdict**: the threshold that decides better / not worse / inconclusive.
- **Deviation impact**: what a broken run is reported as, and when.

## 3. Risks and resources

What could invalidate the stage, and the fallback for each risk.
```

`approved_by` records who approved the rules (`user`, or the agent when no new
judgement rule was added); `new_rules: true` means the stage introduced rules that
needed a decision.

## Evidence page

Six sections, in this order. The endpoint table and the label table are different
things: the table holds numbers, the labels hold the user's reading of them.

```markdown
---
schema: 3
type: evidence
created: "{{date}}"
plan: "[[{{plan}}]]"
exec_plan: "[[exec--{{plan_id}} {{title}}]]"
question: "One sentence: what this page answers?"
status: rendered
figures: ["figure-name.svg"]
runs: ["run0001"]
appendix: "[[{{appendix}}]]"
labelled_by: ""
labelled_on: ""
label_authorization: ""
---
# {{ev}}

Numbers, run identity and provenance: see the appendix [[{{appendix}}]].

## Figures

![[figure-name.svg]]

## Endpoint table

| Arm | Final metric | Secondary metric |
|---|---|---|
| A |  |  |
| B |  |  |

## Figure labels

| Arm | Verdict |
|---|---|
| A |  |
| B |  |

## Observation
```

`status` moves `rendered` → `labelled` (or `label-na` when a page needs no
labels). Labelling is the user's act: on the page they fill the label table, or
from the CLI the act needs their words. `label_authorization` keeps the sentence
they used. The **Observation** is written after labelling and says what the labels
mean, never what the numbers are.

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

| Run | Arm | Seed | Notes |
|---|---|---|---|
| run0001 | A | 1 |  |

## Tables

The full tables, every row and column the figures came from.

## Checks

What was verified: the arms share the task and the seed set, the figures are
copied into the images directory under the profile prefix, nothing was rerun
silently.
```

## Result

One final result per plan (per cycle). It cites its evidence, restates the
pre-registered verdicts and names any deviation that affects them.

```markdown
---
schema: 3
type: result
id: "RES-{{plan_id}}"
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

## 1. Question and summary

The question from the plan, and the answer in two sentences.

## 2. Pre-registered verdicts

Each verdict rule from the plan, and whether it held. Quote the rule; do not
restate it more loosely.

## 3. Exploratory analysis

What was noticed but was not pre-registered. Say plainly that it is exploratory.

## 4. Scope and limits

What the result does not cover: tasks, seeds, budgets, wall-clock cost.

## 5. Deviations

Every deviation from the frozen rules, and whether it affects the verdict.
```

`deviation_impact` is `none | weak | moderate | affects`. The agent submits
(`res submit`, which records it and moves the plan to `read-out` when the gates
pass); the user reads it and passes it (`confirmed`) or returns it with remarks.
A return appends a `## Review remarks` section and puts the note back to `draft`.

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

- The question is one sentence and the verdict rules were written before the data.
- Every number in the evidence page is in the appendix too, row for row.
- The labels are the user's words, with the sentence they used.
- The result quotes the pre-registered rules, and every deviation is listed with
  its impact.
- `expnote check` reports no `FAIL` on these notes.

## See also

- The lifecycle and gates: {doc}`../concepts/state-machines`.
- The evidence and result pages: {doc}`../guides/web-ui-research`.
- A finished run record to pair with them: {doc}`training-record-example`.
