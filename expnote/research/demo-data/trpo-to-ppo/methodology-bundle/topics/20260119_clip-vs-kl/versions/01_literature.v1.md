# TRPO and PPO-clip: literature notes

> - Model: demo-agent
> - Dispatcher: main
> - Date: 2026-12-08
> - Status: done

## 1 TRPO

Trust Region Policy Optimization (Schulman et al., 2015) constrains the mean KL
divergence between the old and the new policy and solves a constrained surrogate
with a second-order approximation and a backtracking line search.

## 2 PPO-clip

Proximal Policy Optimization (Schulman et al., 2017) replaces the hard trust
region with a clipped importance ratio and several epochs per batch, early
stopping when the mean KL passes the trust-region target. The KL-penalty variant
adapts a penalty coefficient instead of clipping.

## 3 What these notes support

The notes support the open question on the next comparison and the risk that a
fixed clip range drifts from the trust region. They do not decide between the
epsilon sweep and the KL-penalty variant; that choice stays with the user.
