---
schema: 3
type: result
id: "RES-PLAN-001"
plan: "[[PLAN-001--TRPO vs PPO-clip baseline]]"
status: confirmed
evidence: ["[[EV--PLAN-001 Two-arm comparison]]"]
decisions: []
reviewed_by: agent-for-user
created: "2026-12-03"
deviation_impact: none
submitted_on: 2026-12-09
reviewed_on: 2026-12-09
review_authorization: "Pass the two-arm readout; the pre-registered verdicts hold."
---
# RES--PLAN-001 Two-arm readout

## 1. Question and summary

Does a clipped importance-ratio objective match a KL-constrained trust region on
the toy task? On the synthetic two-arm comparison, PPO-clip matches TRPO's final
mean return inside the seed spread while its mean KL stays below the
trust-region target. The pre-registered "not worse" verdict holds.

## 2. Pre-registered verdicts

TRPO was the reference arm. PPO-clip counted as not worse when its final mean
return stayed inside the TRPO seed spread and its mean KL stayed below the
trust-region target. Both conditions hold on the toy task.

## 3. Exploratory analysis

The clipped arm's KL rises faster early and flattens below the target; the TRPO
arm holds a tighter region from the first updates. The return curves differ by
less than the seed spread after the warm-up phase.

## 4. Scope and limits

The data is synthetic: the curves follow the textbook shape of the two
algorithms and are not training output. One toy task and two seeds are enough to
exercise the workflow, not to claim a general result. Wall-clock cost is out of
scope.

## 5. Deviations

No deviations from the frozen rules. The evidence endpoint table is mirrored in
the appendix.
