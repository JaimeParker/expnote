---
schema: 3
type: evidence-appendix
created: "2026-12-03"
parent: "[[EV--PLAN-001 Two-arm comparison]]"
plan: "[[PLAN-001--TRPO vs PPO-clip baseline]]"
runs: ["t2p-trpo-s1", "t2p-trpo-s2", "t2p-ppo-s1", "t2p-ppo-s2"]
expnote_snapshot: ""
generated_by: "agent:demo-agent"
---
# appendix--EV--PLAN-001 Two-arm comparison

Evidence page: [[EV--PLAN-001 Two-arm comparison]].

## Run identity

| Run | Arm | Seed | Synthetic |
|---|---|---|---|
| t2p-trpo-s1 | TRPO | 1 | true |
| t2p-trpo-s2 | TRPO | 2 | true |
| t2p-ppo-s1 | PPO-clip | 1 | true |
| t2p-ppo-s2 | PPO-clip | 2 | true |

## Tables

| Arm | Final mean return | Mean KL |
|---|---|---|
| TRPO | 3.75 | 0.007 |
| PPO-clip | 3.72 | 0.012 |

## Checks

The two arms share the task, the network and the seed set. Figures live in the
project images directory as `trpo-vs-ppo.svg`; both are synthetic.
