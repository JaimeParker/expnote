---
schema: 3
type: evidence
created: "2026-12-03"
plan: "[[PLAN-001--TRPO vs PPO-clip baseline]]"
exec_plan: "[[exec--PLAN-001 Two-arm comparison]]"
question: "Does the clipped objective stay inside the trust region on the toy task?"
status: labelled
figures: ["trpo-vs-ppo.svg"]
runs: ["t2p-trpo-s1", "t2p-trpo-s2", "t2p-ppo-s1", "t2p-ppo-s2"]
appendix: "[[appendix--EV--PLAN-001 Two-arm comparison]]"
labelled_by: agent-for-user
labelled_on: 2026-12-09
label_authorization: "These are my labels for the two arms; commit them."
---
# EV--PLAN-001 Two-arm comparison

Numbers, run identity and provenance: see the appendix [[appendix--EV--PLAN-001 Two-arm comparison]].

## Figures

![[trpo-vs-ppo.svg]]

**Synthetic data.** One toy task, two seeds per arm; the curves show the textbook
shape of each update rule, not training output.

## Endpoint table

| Arm | Final mean return | Mean KL |
|---|---|---|
| TRPO | 3.75 | 0.007 |
| PPO-clip | 3.72 | 0.012 |

## Figure labels

| Arm | Verdict |
|---|---|
| TRPO | reference arm |
| PPO-clip | not worse within seed spread |

## Observation

The user labelled the TRPO arm as the reference and PPO-clip as not worse within
the seed spread. On the toy task the clipped arm's mean return stays inside the
TRPO seed spread while its mean KL stays below the trust-region target, so the
pre-registered "not worse" verdict holds. The numbers are synthetic.
