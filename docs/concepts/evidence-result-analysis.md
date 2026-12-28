(en-evidence-result-analysis)=

# Evidence, Result and Analysis: what each is for

Evidence, Result and research Analysis are three kinds of readout with
different purposes. Use Evidence after an execution stage, write a Result for
one Plan cycle, and consider Analysis only when several confirmed Results need
a shared interpretation.

Usually the agent renders or drafts these objects, but you can write any of
them. The required gate is on your side: you review Results, which also confirms
the Evidence labels they rely on, and decide whether an Analysis is needed.

The comparison below separates scope, authorship and the user's required action
for each kind.

| | Evidence (EV) | Result (RES) | Research Analysis |
| --- | --- | --- | --- |
| Scope | One EXEC stage | One Plan cycle | Across several confirmed Results |
| Who writes | The agent renders and registers it | The agent writes and submits it | The agent drafts only when the user decides |
| Required user act | None of its own: you confirm its labels with the Result (you may fill them yourself) | **Review and confirm or return** | **Decide whether to write one at all** |
| State | `rendered` → `labelled` or `label-na` | `draft` → `first-read` → `confirmed` | Overview document state |
| Command that creates it | `expnote new ev --plan PLAN --exec EXEC --title "..." --apply` | `expnote new res --plan PLAN --title "..." --apply` | `expnote new analysis --title "..." --results RES-A --results RES-B [--plan PLAN] [--apply]` |
| What it feeds | Labelled observations for a stage | The Plan's verdict and tested Decisions | Methodology change and the next round |

## Evidence

EV is an observation: rendered figures, tables and other outputs from the Runs
bound to one EXEC stage. Evidence is not a verdict. The agent fills and commits its
labels, citing your words or a confirmed decision that delegates them; a page to
which no label applies is marked `label-na` with a reason.

An evidence page belongs to its Plan and is named after it: `EV-<plan id>-<n>`,
numbered from 1 in the order the pages were stored, and `EV-<plan id>-<n>-A` for
its appendix. Commands and pages show that id, and every EV argument accepts it
as well as the record id and the stem. It is also the page's document id
(`docId`) and the start of its annotation addresses, as in `EV-PLAN-001-1/ANN-2`.
A project written by an earlier version keeps `DOC-` numbers there until
`expnote project ids` replaces them. Evidence kept as a file has no such id and keeps its stem.

The figures of the page are its attachments, kept by expnote with the page; add the
script or data behind a figure with `expnote attach add`. Registration records each
figure by attachment and SHA-256, so the evidence stays registered when the original
image file is moved or deleted, and becomes stale when the attachment changes.

In the sample, `EV--PLAN-001 Two-arm comparison` is `EV-PLAN-001-1` with appendix
`EV-PLAN-001-1-A`. It contains
the four bound runs (`t2p-trpo-s1`, `t2p-trpo-s2`, `t2p-ppo-s1`,
`t2p-ppo-s2`) and `trpo-vs-ppo.svg`. The agent labelled it for the user
(`labelledBy: agent-for-user`; `recordId: record-a1091d879286502fa9e2c6bfbb08e27d`):
TRPO is the reference arm and
PPO-clip is not worse within the seed spread.

## Result

RES is the Plan's verdict against its prediction. It records what the Plan
measured, how the pre-registered decision reads, deviations, limits and the
resulting status. Each Plan cycle has one Result; reopened cycles receive
`-cycleN` ids. The user reviews and confirms it before the Plan can close.

The sample's `RES-PLAN-001` verdict says
PPO-clip matches TRPO's final mean return inside the seed spread while mean KL
stays below the trust-region target. The user reviewed and confirmed it on the
Result page (`reviewed_by: agent-for-user`, `reviewed_on: 2026-12-09`,
`review_authorization: "Pass the two-arm readout; the pre-registered verdicts hold."`);
it is not an automatic consequence of drawing the four curves.

## Analysis

Analysis is an optional synthesis across several confirmed Results. It asks
what changed across cycles or studies and how that conclusion changes
Methodology. The user decides that the synthesis is needed; the agent creates
the Overview document only after the user chooses to proceed.

The command refuses unconfirmed Results. It previews without `--apply` (exit
4); `--apply` writes the Overview document into `annotations.sqlite` and
numbering follows the project's document counter.

```console
$ expnote new analysis --title "Clip vs trust region so far" \
    --results RES-PLAN-001 --project ppo --json
{"command": "new analysis", "ok": true, "data": {"applied": false, "created": [{"path": "@docs/Analysis--Clip vs trust region so far.md", …}], "dryRun": true, "leftoverPlaceholders": [], "results": ["RES-PLAN-001"], "title": "Clip vs trust region so far", "writing": {"template": "**How to write this page** …", "rules": []}}, …}
```

Adding `--apply` on the fresh sample writes the same Analysis as
`DOC-0010` (`@docs/DOC-0010.md`) with the Results table linking
`RES-PLAN-001` (`confirmed`), `PLAN-001`, and the open sections for synthesis,
methodology consequences and open questions.

An Analysis may belong to one Plan, as Evidence and Results do: pass `--plan` when you
create it, or use `expnote analysis set-plan` later. The Plan page then lists it under
Analyses, and the Analysis page names its Plan. The Results it draws on may still come
from other Plans, and it never affects the Plan's status or gates.

{doc}`/tutorials/research-next-cycle` writes the cross-Result Analysis over
`RES-PLAN-001` and the confirmed `RES-PLAN-002` from the second Plan: it asks
whether the follow-up evidence changes the next arm or the trust-region
interpretation.

## Three things called Analysis

```text
Run field Analysis       per Run, narrative commentary in a run row
Run Registry analysis doc collection-level Markdown/citations over several Runs
Research Analysis         project-level synthesis across several confirmed Results
```

The Run field is not a Result. A Run Registry analysis document can cite
several Run records but does not prove a Plan verdict. See
{doc}`/concepts/run-registry`.

## Findings are neither EV nor RES nor Analysis

A Finding is a sourced statement or interpretation linked to a Decision,
Ruling, Question or Risk. It can come from EV, from a RES, or from synthesized
Analysis, but it is a separate Methodology record. Every Finding produced by a
Plan must be resolved before the Plan closes.
