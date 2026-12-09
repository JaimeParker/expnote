---
schema: 3
type: plan
id: "PLAN-002"
title: "Clip epsilon ablation"
status: draft
created: "2026-12-08"
owner: "demo"
---
# PLAN-002: Clip epsilon ablation

## 1. Question

Does an epsilon sweep (several clip ranges) or a KL-penalty variant keep the
clipped objective inside the trust region with less tuning on the same toy task?

## 2. Scope and non-goals

In scope: one toy task, an epsilon sweep and the KL-penalty variant as two arms.
Non-goals: no new second-order solver, no real training run, and no claim beyond
the toy setting.

## 3. What to test

Each arm uses the same seeds and update budget as the baseline. The sweep varies
the clip range; the KL-penalty arm adapts its penalty instead of clipping.

## 4. How to read the results

The readout compares mean return and mean KL against the trust-region target and
reports where each arm crosses it.

## 5. Alternatives and prior evidence

The baseline readout is RES-PLAN-001. The literature notes in DOC-0003 cover the
KL-penalty variant; the open decision DSN-0002 asks the user to choose the arm.
