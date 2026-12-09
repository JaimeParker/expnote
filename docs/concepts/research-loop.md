(en-research-loop)=

# The research loop

A research plan is a pre-registration: it says what will be measured, how the
result will be read, and what would count as a failure — *before* the data
exists. expnote makes that loop explicit and refuses to skip its gates.

```{figure} ../_static/img/plan-loop.svg
:alt: The plan-to-finding loop: methodology, the "what it tests" gate, PLAN moving from draft to approved to running, EXEC freeze, runs and evidence, RES, Finding, and the close gate that returns to the methodology.
:width: 100%

The loop with its two gates: a plan must say what it tests before it is
approved, and a plan cannot close while a Finding it produced is unresolved.
```

```text
PLAN ──► EXEC (freeze rules) ──► EV (label) ──► RES (review) ──► Finding ──► close
  ▲                                                              │
  └──────────────── methodology records: DSN / QST ◄─────────────┘
```

## 1. Plan

A plan is a Markdown note in the research folder (`vault`): a plain local
folder of Markdown files, editable in any text or Markdown editor — Obsidian
is optional and no `.obsidian/` directory is needed. (For the `vault` /
`split` layout terminology, see {doc}`Glossary <../reference/glossary>`.) It
has YAML front matter and a fixed set of
sections: the question, scope and non-goals, what to test, how to read the
results, and alternatives and prior evidence.

```yaml
---
schema: 3
type: plan
id: "PLAN-001"
title: "TRPO vs PPO-clip baseline"
status: draft
created: "2026-12-01"
owner: "demo"
approved_decision: "PPO-DEC-0001"
result: "[[RES--PLAN-001 Two-arm readout]]"
closed_decision: "PPO-DEC-0003"
---
```

The section "how to read the results" is the point of the whole exercise: it
records the verdicts *before* anyone can be tempted by the numbers.

## 2. Approval, and what an approval now requires

`expnote plan submit` binds the note to a proposed `<PROJECT>-DEC-` decision; the
user confirms it, and `expnote plan advance PLAN-001 --to approved` moves the
plan on.

A plan must also say **what it tests**. Before approval, record one of:

- `methodology plan link PLAN-001 --tests DSN-0001 --prediction "…"` — the plan
  tests a methodology Decision (or a Question), with a written prediction;
- `methodology plan request PLAN-001 --quote "<the user's words>"` — the user
  asked for this plan directly.

Without either, approval fails with `LOOP.PLAN_UNLINKED` (exit 5) and the
remediation names the two commands. Plans that existed when a project was
migrated to schema v14 are exempt.

## 3. Execution: freeze the rules

`expnote exec freeze PLAN-001-S1` stores a hash of the stage's rules summary and
marks the stage frozen. From then on, a change to those rules is a deviation, not
an edit.

- `--rules-decision <id>` freezes against a user-confirmed rules decision.
- `--self-approve --no-new-rules` is the agent path for a stage that adds no new
  judgement rules; it records that claim as a decision.

Freezing is what makes "we did not change the scoring after seeing the data"
checkable: the hash is in the note, and `expnote check` compares it.

## 4. Evidence: label before reading

An evidence page collects the figures and the endpoint table of a stage, and
lists the runs behind it.

```yaml
type: evidence
plan: "[[PLAN-001--TRPO vs PPO-clip baseline]]"
exec_plan: "[[exec--PLAN-001 Two-arm comparison]]"
status: labelled
figures: ["trpo-vs-ppo.svg"]
runs: ["t2p-trpo-s1", "t2p-trpo-s2", "t2p-ppo-s1", "t2p-ppo-s2"]
appendix: "[[appendix--EV--PLAN-001 Two-arm comparison]]"
labelled_by: agent-for-user
labelled_on: 2026-12-09
```

The user labels the figures and the endpoint table (`expnote ev label …`) before
the observation is written. The appendix mirrors the numbers row for row, so a
provenance check can compare them. Registering the runs on the evidence page is
what ties the research folder back to the registry.

## 5. Result: draft, first read, review

A result note states the question, the pre-registered verdicts, the exploratory
analysis, the limits of the study, and any deviations.

```text
res publish  → draft
res submit   → first-read          (the agent's read, ready for the user)
res review --verdict pass|return   (the user's act; needs their words)
```

`expnote res review --verdict pass` requires `--authorization` with the user's
own words (exit 7 without it) and, when it confirms the readout, writes review
marks on the methodology records the plan tested and moves those Decisions from
`decided` to `review`. `--verdict return` sends the result back to draft with
remarks.

## 6. Findings: what the plan found

A Finding is a statement, a grade and at least one source. For a plan, the
sources must cite the plan's result or an analysis linked to it:

```bash
expnote methodology finding add --agent analyst-model --project ppo \
  --statement "PPO-clip matches TRPO's return inside the seed spread." \
  --grade toy \
  --source '{"kind": "plan-material", "target": "RES-PLAN-001", "plan_part": "result"}' \
  --supports DSN-0001 --plan PLAN-001 --apply
```

Every produced Finding must then be either linked to the method (`supports`,
`contradicts`, or a `raised-in` Decision, Question or Risk) or explicitly marked
`finding no-consequence --reason "…"`.

## 7. Close, and the close gate

`expnote plan close PLAN-001 --reason "…" --authorization "<the user's words>"`
records a confirmed close decision and settles the plan. The gate refuses while
any produced Finding is unresolved (`LOOP.NO_FINDING`,
`LOOP.FINDING_UNRESOLVED`), and `--force` does not skip it. A plan that the user
requested without `tests` links closes with a reminder instead of a gate.

Closing the plan is not the end of the thread: the Decisions it tested are now
under review, and `methodology trace DSN-0001` shows the words, the result, the
findings for and against, and every dependent record.

## Deviations

Anything that departed from the frozen rules goes in the deviation register
with an impact (`none`, `weak`, `moderate`, `affects`). The impact is carried
into the result note, so a reader can tell a clean readout from a compromised
one without reading the whole history.

## Where things stand

```bash
expnote next --project ppo                 # the agent's ordered next steps
expnote next --project ppo --owner user    # the user's
expnote plan list --project ppo            # status of every plan and its result
expnote plan bundle PLAN-002 --project ppo # all materials in one call
expnote check --project ppo                # structure and consistency checks
```

## Next

- {doc}`methodology-records` — the records a plan is linked to.
- {doc}`state-machines` — every status and the command that moves it.
- {doc}`../tutorials/research` — the loop end to end on the built-in sample.
