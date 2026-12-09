# Methodology

A rendering of this project's methodology store. Ids and statuses are
the store's own. A blockquote under a record is the user's words as the
store keeps them; a **Migrated** standing is what the old records said
about a Decision, not a sentence the user wrote today.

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
