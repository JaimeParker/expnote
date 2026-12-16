# Methodology

A rendering of this project's methodology store. Ids and statuses are
the store's own. A blockquote under a record is the user's words as the
store keeps them; a **Migrated** standing is what the old records said
about a Decision, not a sentence the user wrote today.

# Blueprint

Version 1 — 2026-12-10T12:00:00+00:00 — Initial blueprint for the TRPO to PPO-clip comparison

Version to build first: 3 of 6 steps settled (3 settled, 1 open, 1 under review, 1 only in a document).

## Where we are

| Part | Frame the comparison | Run the comparison | Tune and follow up |
|---|---|---|---|
| objective | ● | ↻ | – |
| evidence | ● | ● ◇ | – |
| tuning | – | – | ○ ◷ |

## Pipeline

### 1 Frame the comparison

**Evidence**

- evidence ● One plan per comparison — Both arms sit in one pre-registered plan, so the comparison is read from a single record. RUL-0001
**Objective**

- objective ● State the KL target first — The trust-region target is written in the plan before any run starts. RUL-0002

### 2 Run the comparison

**Objective**

- objective ↻ Clipped surrogate against the TRPO step — The first comparison runs the clipped surrogate as one arm and the KL-constrained TRPO step as the other. DSN-0001 RSK-0001 RUL-0002 ! RSK-0001
**Evidence**

- evidence ● Check the trust region on the toy task — Confirm on the toy task that the clipped arm stays inside the trust-region target. QST-0001
- evidence ◇ Report the seed spread — Every comparison reports the seed spread next to the mean return; the wording lives in the update-rule document.

### 3 Tune and follow up

**Tuning**

- tuning ○ Choose the next arm — Pick between an epsilon sweep and the adaptive KL-penalty variant for the follow-up run. DSN-0002

## Later

- tuning ◷ Adaptive KL-penalty variant — Try the adaptive KL-penalty variant once the next arm is chosen. QST-0002 (extends next-arm)

## Needs attention

- next-arm: ○ Choose the next arm (open)

## All records

### Defines a step now (6)

- DSN-0001 Update rule: clip vs trpo [update-rule]
- DSN-0002 Epsilon sweep or KL penalty [next-arm]
- QST-0001 Does the clipped objective stay inside the trust region on the toy task? [toy-check]
- RSK-0001 Fixed clip range drifts on long runs [update-rule]
- RUL-0001 One plan per comparison [one-plan]
- RUL-0002 State the KL target first [update-rule, kl-target]

### Later stage (1)

- QST-0002 Does an epsilon sweep or the KL-penalty variant keep the clipped objective inside the trust region with less tuning? [klpen-variant]

### Principle (1)

- RUL-0003 No new second-order solver — A standing limit on every comparison, not tied to one step.

## Proposed version waiting

Revision 2 by agent:demo-agent: Add the write-up step and a later longer-runs step, and tighten the update-rule wording
Diff: 2 added, 0 removed, 0 moved, 1 reworded, 0 state changed, 0 records changed.

Symbols: ● settled  ◐ not confirmed  ◇ only in a document  ○ open  ↻ under review  ≠ in conflict  ✕ missing  ◷ postponed

## Rulings

### Research subject

Nothing recorded in this set.

### Hard constraints

#### RUL-0003 No new second-order solver

- **State:** proposed
- **Pending proposal (create, agent:demo-agent):** The epsilon and KL-penalty comparison reuses the existing first-order update; no new second-order solver is added.
- **Proposed because:** The next comparison tests a first-order knob, not a new optimizer.

### Main line and rejected routes

#### RUL-0001 One plan per comparison

- **State:** in-force
- **Text:** Each method comparison is one pre-registered plan with both arms in it.
- **Why:** The round's user words settle it.
- **The user's approval:**
  > Both arms should sit in one plan, not two.

### Evaluation principles

#### RUL-0002 State the KL target first

- **State:** in-force
- **Text:** The KL target is written in the plan before the run.
- **Why:** The round's user words settle it.
- **The user's approval:**
  > State the KL target before the run.

## Decisions

### Open

#### DSN-0002 Which arm does the next comparison run?

- **Status:** open
- **Title:** Next arm: eps3 sweep or klpen
- **Options:** eps3: An epsilon sweep over three clip ranges (recommended); klpen: The adaptive KL-penalty variant
- **Links:** raised-in → 20260119_clip-vs-kl, depends-on → DSN-0001

### Under review

#### DSN-0001 Which update rule does the first comparison test?

- **Status:** review (by user)
- **Title:** Update rule: clip vs trpo
- **Options:** clip: A clipped surrogate with a trust-region target (recommended) — **chosen**; trpo: A KL-constrained trust region step
- **Chosen:** clip
- **To re-examine:** Result analysis RES-PLAN-001 for plan PLAN-001 was confirmed. (marked by system)
- **The user's words (decided):**
  > Use the clipped surrogate for the first comparison, with TRPO as the other arm.
- **Links:** raised-in → 20260105_trpo-to-ppo

### Decided by the user

No Decision here.

### Decided (migrated; not the user's words here)

No Decision here.

### Decided by the agent under a published method

No Decision here.

### Superseded

No Decision here.

### Withdrawn

No Decision here.

## Questions

#### QST-0001

- **Status:** answered
- **Question:** Does the clipped objective stay inside the trust region on the toy task?
- **Answer:** Yes: on the toy task the clipped objective stays below the trust-region target while its return stays inside the TRPO seed spread.
- **Closed by:** agent:demo-agent
- **Links:** raised-in → DOC-0001, raised-in → 20260105_trpo-to-ppo

#### QST-0002

- **Status:** open
- **Question:** Does an epsilon sweep or the KL-penalty variant keep the clipped objective inside the trust region with less tuning?
- **Sources:** document DOC-0003 v1 anchor §2 PPO-clip “TRPO and PPO-clip: literature notes”
- **Links:** raised-in → DOC-0003, raised-in → 20260119_clip-vs-kl

## Risks

#### RSK-0001 A fixed clip range drifts away from the trust region on longer runs.

- **Status:** open
- **Fallback:** Fall back to the KL-penalty variant.
- **Links:** depends-on → DSN-0001

## Working agreements

#### WA-0001 (proposed)

- **Agreement:** Run the two-arm comparison before widening to a third arm.
- **Proposed by:** agent:demo-agent

## Glossary

#### TERM-0001 trust-region target (proposed)

- **Definition:** The mean KL divergence the update is not meant to exceed.

## Plans

### PLAN-001

- Origin: methodology
- Prediction: PPO-clip final mean return is within the seed spread of TRPO while its mean KL stays below the trust-region target.
- Tests: DSN-0001
- Produced: FND-0001, FND-0002

### PLAN-002

- Origin: methodology
- Prediction: One of the two arms keeps the mean KL below the trust-region target with a single setting.
- Tests: DSN-0002
