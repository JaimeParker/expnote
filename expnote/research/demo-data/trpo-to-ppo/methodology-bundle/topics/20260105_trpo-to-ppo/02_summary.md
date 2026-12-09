# Round summary: update rule

> - Model: demo-agent
> - Dispatcher: main
> - Date: 2026-12-05
> - Status: done

## 1 What this round settled

The first comparison runs two arms on one toy task: TRPO as the trust-region
reference and PPO-clip as the clipped surrogate. The round settled that both
arms go into one pre-registered plan.

## 2 Decisions and rulings

The update-rule decision (DSN-0001) carries the user's answer. The main-line
ruling (RUL-0001) keeps one plan per comparison; the evaluation ruling
(RUL-0002) keeps the KL target in the plan.

## 3 Open threads

The clip range choice and the KL-penalty variant remain open for the next
round.
