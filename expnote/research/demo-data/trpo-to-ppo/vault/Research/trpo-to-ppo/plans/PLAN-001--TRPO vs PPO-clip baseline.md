---
schema: 3
type: plan
id: "PLAN-001"
title: "TRPO vs PPO-clip baseline"
status: closed
created: "2026-12-01"
owner: "demo"
approved_decision: "PPO-DEC-0001"
result: "[[RES--PLAN-001 Two-arm readout]]"
closed_decision: "PPO-DEC-0003"
---
# PLAN-001: TRPO vs PPO-clip baseline

## 1. Question

Does a clipped importance-ratio objective (PPO-clip, Schulman et al. 2017) match a
KL-constrained trust region (TRPO, Schulman et al. 2015) on the same toy
locomotion task, with the same update budget, while staying simpler to tune?

## 2. Scope and non-goals

In scope: one synthetic task, two seeds per arm, a single learning-rate setting
per arm and the same number of policy updates. The numbers are synthetic: they
are generated from the textbook shape of the two algorithms, not from a real
training run.

Non-goals: no hyperparameter sweep, no new second-order solver, no claim about
wall-clock cost, and no claim that either method wins in general.

## 3. What to test

Two arms share the task, the network and the seed set:

- **TRPO**: a trust region on the mean KL divergence, with a backtracking line
  search on the surrogate objective.
- **PPO-clip**: the clipped surrogate with clip range 0.2 and several epochs per
  batch, early-stopped when the mean KL passes the trust-region target.

Each arm runs on two seeds. The readout compares final mean return and mean KL.

## 4. How to read the results

The pre-registered verdicts are: TRPO is better if its final mean return exceeds
PPO-clip by more than the seed spread; PPO-clip is not worse if its final mean
return is within the seed spread of TRPO while its mean KL stays below the trust
region target. Anything else is inconclusive and is reported as such.

The endpoint table is labelled by the user before the observation is written.

## 5. Alternatives and prior evidence

The update-rule decision (DSN-0001) records the choice between the two textbook
objectives. The literature notes in DOC-0003 cover the KL-penalty variant that
PLAN-002 proposes to test next.
