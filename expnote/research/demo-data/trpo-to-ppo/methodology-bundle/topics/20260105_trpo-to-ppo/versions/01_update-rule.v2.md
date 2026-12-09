# Update rule: TRPO or PPO-clip

> - Model: demo-agent
> - Dispatcher: main
> - Date: 2026-12-05
> - Status: done

## 1 Question

Which update rule should the first training comparison use: a KL-constrained
trust region (TRPO) or a clipped surrogate (PPO-clip)?

## 2 Options

TRPO keeps a hard trust region on the mean KL divergence and needs a
second-order step plus a line search. PPO-clip keeps the same trust-region
intent with a clipped ratio and several epochs per batch; it needs no
second-order solver.

## 3 Recommendation

For a first two-arm baseline, run both arms and compare them on one task with a
shared seed set. PPO-clip is the cheaper arm to run and the easier one to
explain; TRPO stays the reference for the trust-region behaviour.

## 4 What would change the answer

If the clipped arm drifts far from the trust region on the toy task, the
comparison needs the KL-penalty variant before any conclusion. The remarks on
the first version asked for both arms in the same plan, and for the KL target to
be stated before the run.
