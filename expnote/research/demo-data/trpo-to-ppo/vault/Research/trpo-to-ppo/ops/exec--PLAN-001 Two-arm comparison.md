---
schema: 3
type: exec-plan
id: "PLAN-001-S1"
plan: "[[PLAN-001--TRPO vs PPO-clip baseline]]"
stage: "S1"
status: done
created: "2026-12-02"
servers: []
expnote_topic: ""
rules_decision: "PPO-DEC-0002"
approved_by: user
new_rules: true
rules_sha256: 9042cbe1fae074f4b93943180982c50a5e9292521c76711faf4f330fda94217d
frozen_on: 2026-12-09
---
# Execution plan: PLAN-001 Two-arm comparison

Plan: [[PLAN-001--TRPO vs PPO-clip baseline]].

## 1. Stages

One stage: run both arms on the toy task with the shared seed set, then render a
single evidence page and its appendix.

## 2. Materials and commands

The two arms run from the same environment. Figures are copied into the project
images directory and registered runs are linked from the evidence page.

## Rules summary (needs confirmation)

- **Arms**: TRPO with a KL-constrained trust region, and PPO-clip with clip
  range 0.2.
- **Seeds**: two seeds per arm, the same two for both arms.
- **Budget**: the same number of policy updates for both arms.
- **Verdict**: PPO-clip is not worse when its final mean return is inside the
  TRPO seed spread and its mean KL stays below the trust-region target of 0.015.
- **Deviation impact**: a broken run is reported as a deviation before the
  labels are read.

## 3. Risks and resources

The clip range may need one more comparison if the mean KL crosses the target;
that comparison is PLAN-002, not this stage.
