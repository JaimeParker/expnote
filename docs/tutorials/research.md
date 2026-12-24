(en-tutorial-research)=

# Read a finished research cycle

This tour reads the built-in TRPO-to-PPO sample in loop order. The finished
first cycle is under `PLAN-001`; it is not a command sequence to replay.

**Audience:** a researcher who owns or is reviewing a study.
**Time:** 15 minutes.

The page and CLI paths below are read-only except where the page explicitly
says **you act**.

## Prepare the sample

Use a fresh temporary home for every CLI run:

```console
$ T=$(mktemp -d)
$ export EXPNOTE_DATA_HOME=$T/data EXPNOTE_CONFIG_HOME=$T/config
$ expnote demo init
sample ready: …/expnote/demos/trpo-to-ppo
project: ppo  workspace: ppo-runs
next: expnote check --project ppo ; expnote web --demo
$ expnote web --demo
expnote demo: …/expnote/demos/trpo-to-ppo
expnote web: http://localhost:8765
```

`expnote web --demo` uses the default port 8765 and prints
`http://localhost:8765`; the Research UI is served at
`http://localhost:8765/research/`. Keep the browser open while you work through
the stops below. Each Web UI route below is a hash route on that Research UI.

The loop has a separate question and Methodology phase before it reaches a
plan. See {doc}`/concepts/research-loop` for the states, gates and the step
names used in the stop headings.

## Stop 0 · loop step 0: Read the Blueprint

**Open:** `#/p/ppo/methodology/blueprint`

```console
$ expnote methodology blueprint show --project ppo --json
{"command": "methodology blueprint show", "ok": true, "data": {"current": {"seq": 1, "status": "approved", "version": 1}, "attention": ["next-arm"], "allRecords": {"counts": {"now": 6, "later": 1, "principle": 1}}, "proposal": {"revision": 2, "proposedBy": "agent:demo-agent", "reason": "Add the write-up step and a later longer-runs step, and tighten the update-rule wording"}, …}, …}
```

The approved v1 maps the study's phases and links its live Rulings, Decisions,
Questions and Risks. Revision 2 is a waiting proposal: it adds a write-up step
and a later longer-runs step, and tightens the update-rule wording (see
Stop 9). Notice that the Blueprint describes progress without storing step
status: the UI computes it from the linked records.

See {doc}`/concepts/blueprint` for the Blueprint model.

## Stop 1 · loop step 1: Read the question and topic

**Open:** `#/p/ppo/methodology/topic/20260105_trpo-to-ppo`

```console
$ expnote methodology topic list --project ppo --json
{"command": "methodology topic list", "ok": true, "data": {"items": [{"topic_id": "20260105_trpo-to-ppo", "title": "TRPO to PPO", "status": "open", "doc_count": 2, "docs": [{"doc_id": "DOC-0001", "title": "Update rule: TRPO or PPO-clip", "current_version_seq": 2}, {"doc_id": "DOC-0002", "title": "Round summary: update rule", "current_version_seq": 1}], …}, {"topic_id": "20260119_clip-vs-kl", "title": "Epsilon or KL-penalty", "status": "open", "doc_count": 1, …}], …}, …}
```

This is the first Methodology discussion topic. `20260105_trpo-to-ppo` is a
dated conversation container, not a Run Registry topic. Its round 1 is closed;
`DOC-0001` v2 and `DOC-0002` belong to it. `QST-0001` is raised in `DOC-0001` and
answered from `FND-0001`. The second topic has the open round and `DOC-0003`.

See {doc}`/concepts/documents-and-rounds` and
{doc}`/concepts/blueprint`.

## Stop 2 · loop step 2: Read the document rewrite and its annotations

**Open:** `#/p/ppo/methodology/doc/DOC-0001?v=2` (use the version selector, or
`?v=1` for the first version and its annotations)

```console
$ expnote methodology doc versions DOC-0001 --project ppo --json
{"command": "methodology doc versions", "ok": true, "data": {"items": [{"version_seq": 1, "annotation_count": 2, "change_note": "", …}, {"version_seq": 2, "annotation_count": 0, "change_note": "Both arms in one plan; KL target stated.", …}], …}, …}
$ expnote methodology doc show DOC-0001 --version 1 --annotations --project ppo --json
{"command": "methodology doc show", "ok": true, "data": {"doc_id": "DOC-0001", "versionSeq": 1, "annotations": [{"address": "DOC-0001/ANN-1", "body": "Both arms should sit in one plan, not two.", "status": "settled", "batchId": "BAT-0001"}, {"address": "DOC-0001/ANN-2", "body": "State the KL target before the run.", "status": "settled", "batchId": "BAT-0001"}], "batches": [{"batchId": "BAT-0001", "state": "delivered", "delivered": {"doc": "DOC-0001", "versionSeq": 2}, …}], …}, …}
$ expnote methodology show RUL-0001 --project ppo --json
{"command": "methodology show", "ok": true, "data": {"record": {"id": "RUL-0001", "kind": "ruling", "title": "One plan per comparison", "state": "in-force", "text": "Each method comparison is one pre-registered plan with both arms in it.", …}, …}, …}
$ expnote methodology show RUL-0002 --project ppo --json
{"command": "methodology show", "ok": true, "data": {"record": {"id": "RUL-0002", "kind": "ruling", "title": "State the KL target first", "state": "in-force", "text": "The KL target is written in the plan before the run.", …}, …}, …}
```

`DOC-0001` records the update-rule question. v1 became v2 after
`BAT-0001` carried two user annotations:
"Both arms should sit in one plan, not two." became `RUL-0001`, and
"State the KL target before the run." became `RUL-0002`. Both Rulings were
approved and are in force.

Notice that the exact anchor and originating version remain audit material:
this is how a rewrite stays tied to the words that caused it, rather than
becoming an anonymous summary.

## Stop 3 · loop step 2: Read the first Decision

**Open:** `#/p/ppo/m/DSN-0001`

```console
$ expnote methodology decisions --project ppo --json
{"command": "methodology decisions", "ok": true, "data": {"decisions": [{"id": "DSN-0001", "title": "Update rule: clip vs trpo", "question": "Which update rule does the first comparison test?", "chosen": {"label": "clip", "text": "A clipped surrogate with a trust-region target"}, "status": "review", "options": [{"label": "clip", …}, {"label": "trpo", …}], "plans": [{"id": "PLAN-001", …}], "reviewMarks": [{"mark": 1, …}], …}, {"id": "DSN-0002", "title": "Next arm: eps3 sweep or klpen", "chosen": null, "status": "open", "options": [{"label": "eps3", …}, {"label": "klpen", …}], "plans": [{"id": "PLAN-002", …}], …}], …}, …}
```

`DSN-0001` asks which update rule the first comparison tests. The user chose
the clipped surrogate; TRPO remains the other arm and the comparison
reference. The user's answer is stored with their words ("Use the clipped
surrogate for the first comparison, with TRPO as the other arm."). The
confirmed Result puts `DSN-0001` under review (Stop 9).

See {doc}`/concepts/methodology-records`.

## Stop 4 · loop step 3: Read the approved Plan and test link

**Open:** `#/p/ppo/plan/PLAN-001`

```console
$ expnote decision show PPO-DEC-0001 --project ppo --json
{"command": "decision show", "ok": true, "data": {"decision": {"id": "PPO-DEC-0001", "title": "Approve PLAN-001", "layer": "research", "status": "confirmed", "confirmedBy": "agent-for-user", "confirmedOn": "2026-12-09", "authorization": "Approve PLAN-001 and run the baseline as written.", "plans": ["PLAN-001"], …}, …}, …}
$ expnote plan show PLAN-001 --project ppo --json
{"command": "plan show", "ok": true, "data": {"plan": {"id": "PLAN-001", "title": "TRPO vs PPO-clip baseline", "status": "closed", "result": "RES-PLAN-001", "approvedDecision": "PPO-DEC-0001", "closedDecision": "PPO-DEC-0003", "strictWorkflow": true, "workflow": {"approval": 1, "deliverables": {"comparison": {"review": "user", "files": ["curve"], "criteria": "Final mean return and mean KL on the toy task"}}, "checklist": {"PLAN-001-S1": {"status": "done", "deliverables": ["comparison"]}}, …}, …}, "gates": {"current": "closed", "known": true, "currentUnmet": []}, …}, …}
$ expnote methodology trace DSN-0001 --project ppo --json
{"command": "methodology trace", "ok": true, "data": {"decision": {"id": "DSN-0001", "status": "review", …}, "plans": [{"id": "PLAN-001", "prediction": "PPO-clip final mean return is within the seed spread of TRPO while its mean KL stays below the trust-region target.", "produced": ["FND-0001", "FND-0002"], …}], "findings": [{"id": "FND-0001", …}, {"id": "FND-0002", …}], …}, …}
```

`PLAN-001` is a pre-registration that tests `DSN-0001`: the trace shows the
recorded prediction and the two Findings the plan produced. The plan names
both arms, the synthetic task, the seeds, the readout, and the "not worse"
verdict before execution.

The plan is enrolled in the strict workflow: it was submitted with a workflow
contract for one `comparison` deliverable (`review: user`, files `curve`,
criteria final mean return and mean KL) and approved by the confirmed research
decision `PPO-DEC-0001` (`confirmedBy: agent-for-user`, with the synthetic
authorization "Approve PLAN-001 and run the baseline as written.").
`PPO-DEC-0003` later closed it.

The approval link matters: a Plan cannot move past the approval gate without
testing a live Methodology Decision or Question or recording a direct user
request.

## Stop 5 · loop step 4: Read the frozen execution stage and bound Runs

**Open:** `#/p/ppo/plan/PLAN-001`

```console
$ expnote exec show PLAN-001-S1 --project ppo --json
{"command": "exec show", "ok": true, "data": {"exec": {"id": "PLAN-001-S1", "plan": "PLAN-001", "stage": "S1", "status": "done", "frozen": true, "frozenOn": "2026-12-09", "rulesDecision": "PPO-DEC-0002", "rulesSha256Computed": "9042cbe1fae074f4b93943180982c50a5e9292521c76711faf4f330fda94217d", "rulesSha256Stored": "9042cbe1fae074f4b93943180982c50a5e9292521c76711faf4f330fda94217d", "rulesShaMatches": true, "runBinding": {"approval": 1, "planRevision": "4c9d0b841343815f9e8d6e06d23fa7f318915e09b1238763715625b5a08c8157", "execRevision": "b254aed8a4285161b236ffc77bb6dff8bfd294e52af9e0aa4a62c6966f04e8df", "runs": {"t2p-ppo-s1": "ppo-runs", "t2p-ppo-s2": "ppo-runs", "t2p-trpo-s1": "ppo-runs", "t2p-trpo-s2": "ppo-runs"}}, …}, …}, …}
```

`PLAN-001-S1` is frozen under the confirmed engineering decision
`PPO-DEC-0002` (`confirmedBy: agent-for-user`, authorization "Confirm the
rules summary for the first stage; freeze it."). Its stored and computed rules
hashes match, and `runBinding` maps all four run ids to workspace `ppo-runs`.
The exec note itself is `#/p/ppo/note/exec--PLAN-001 Two-arm comparison`.
A rule change would require a deviation and re-freeze; freezing is what
separates a planned method from a later rewrite.

Open the four Run Registry pages too:

- `#/run/t2p-trpo-s1`
- `#/run/t2p-trpo-s2`
- `#/run/t2p-ppo-s1`
- `#/run/t2p-ppo-s2`

```console
$ expnote run show t2p-trpo-s1 --workspace ppo-runs --json
{"id": "t2p-trpo-s1", "status": "finished", "purpose": "TRPO arm, seed 1", "metadata": {"arm": "trpo", "seed": "1", "synthetic": "true"}, …}
$ expnote run show t2p-ppo-s1 --workspace ppo-runs --json
{"id": "t2p-ppo-s1", "status": "finished", "purpose": "PPO arm, seed 1", "metadata": {"arm": "ppo", "seed": "1", "synthetic": "true"}, …}
```

The stage is bound to two seeds for each arm. In the Run Registry, the four
runs belong to the `Default` collection and the `Two-arm baseline` topic in
workspace `ppo-runs`; the `run show` results report `status: finished` and
`metadata.synthetic: true`. A bound Run belongs to the stage; `exec advance`
does not create or launch it.

## Stop 6 · loop step 5: Read the Evidence

**Open:** `#/p/ppo/ev/EV--PLAN-001 Two-arm comparison`

```console
$ expnote ev list --project ppo --json
{"command": "ev list", "ok": true, "data": {"ev": [{"id": "EV-PLAN-001-1", "stem": "EV--PLAN-001 Two-arm comparison", "recordId": "record-a1091d879286502fa9e2c6bfbb08e27d", "status": "labelled", "labelState": "filled", "labelledBy": "agent-for-user", "labelAuthorization": "These are my labels for the two arms; commit them.", "plan": "PLAN-001", "execPlan": "exec--PLAN-001 Two-arm comparison", "figures": ["trpo-vs-ppo.svg"], "runs": ["t2p-trpo-s1", "t2p-trpo-s2", "t2p-ppo-s1", "t2p-ppo-s2"], "path": "@docs/DOC-0006.md", "appendix": {"stem": "appendix--EV--PLAN-001 Two-arm comparison", "path": "@docs/DOC-0007.md"}, …}], …}, …}
$ expnote methodology doc show "EV--PLAN-001 Two-arm comparison" --project ppo --json
{"command": "methodology doc show", "ok": true, "data": {"doc_id": "DOC-0006", "file_key": "@docs/DOC-0006.md", "sha256": "36e4185aff4c39f80c1de5413efa3d1b73445f0e75a5a829be2cad1f5beef166", "text": "1: ---\n2: schema: 3\n…", "versionSeq": 2}, …}
```

The Evidence page contains the endpoint table and `trpo-vs-ppo.svg`.
`EV--PLAN-001` cites the four bound Runs and was rendered before the
observation was written. Its id is `EV-PLAN-001-1`
and its appendix is `EV-PLAN-001-1-A`,
mirroring the endpoint table row for row. It was registered from the
`comparison` deliverable file `evidence/curve.json`, and the agent labelled it for the user
(`labelledBy: agent-for-user`): TRPO is the reference arm and PPO-clip is not
worse within the seed spread.

Evidence is not yet a Result: its job is to present labelled observations;
the user confirms the labels when reviewing the Result.

See {doc}`/concepts/evidence-result-analysis`.

## Stop 7 · loop step 5: Read the Result

**Open:** `#/p/ppo/note/RES--PLAN-001 Two-arm readout`

```console
$ expnote res list --project ppo --json
{"command": "res list", "ok": true, "data": {"results": [{"id": "RES-PLAN-001", "stem": "RES--PLAN-001 Two-arm readout", "plan": "PLAN-001", "status": "confirmed", "statusRaw": "confirmed", "deviationImpact": "none", "evidence": ["EV--PLAN-001 Two-arm comparison"], "path": "@docs/DOC-0008.md", …}], …}, …}
$ expnote methodology doc show "RES-PLAN-001" --project ppo --json
{"command": "methodology doc show", "ok": true, "data": {"doc_id": "DOC-0008", "file_key": "@docs/DOC-0008.md", "sha256": "e118edce9b52c219803d9e45a070e62ba833b122e7e5cc48ff24c9b7f98c0851", "text": "1: ---\n2: schema: 3\n…", "versionSeq": 2}, …}
```

`RES-PLAN-001` confirms the pre-registered not-worse verdict for the synthetic
toy task: PPO-clip's mean return stayed inside the TRPO seed spread and its
mean KL stayed below the target. Its SQLite-carried document is `DOC-0008`
(`@docs/DOC-0008.md`). The user reviewed and confirmed it: the note page shows
`reviewed_by: agent-for-user`, `reviewed_on: 2026-12-09`, status `confirmed`,
`deviation_impact: none`, and
`review_authorization: "Pass the two-arm readout; the pre-registered verdicts hold."`

The Result is the Plan's verdict. It is not Evidence itself, and it is not
a cross-plan research Analysis.

## Stop 8 · loop step 6: Read the Findings

**Open:** `#/p/ppo/m/FND-0001` and `#/p/ppo/m/FND-0002`

```console
$ expnote methodology show FND-0001 --project ppo --json
{"command": "methodology show", "ok": true, "data": {"record": {"id": "FND-0001", "kind": "finding", "grade": "toy", "statement": "On the toy task the clipped arm matches the TRPO arm's return inside the seed spread.", "status": "recorded", "noConsequence": null, …}, …}, …}
$ expnote methodology show FND-0002 --project ppo --json
{"command": "methodology show", "ok": true, "data": {"record": {"id": "FND-0002", "kind": "finding", "grade": "toy", "statement": "Seed variance alone explains the gap between the two arms.", "status": "recorded", "noConsequence": "It bounds the interpretation but changes no method choice.", …}, …}, …}
```

`FND-0001` supports the answer to `QST-0001` and the clip choice.
`FND-0002` records the seed-variance explanation and is explicitly
no-consequence for the method.

Notice that Findings close the interpretation gap left by a Result; they do
not replace the Result or silently change a Decision. The second topic's
literature notes produce `FND-0003` and `FND-0004`, which support `QST-0002`,
`RSK-0001` and the proposed `RUL-0003`.

## Stop 9 · loop step 7: Read the feedback waiting for the next round

**Open:** `#/p/ppo/methodology`

The confirmed Result puts `DSN-0001` under review. The separate
`DSN-0002` is open: "Which arm does the next comparison run?"

```console
$ expnote methodology decisions --project ppo --json
{"command": "methodology decisions", "ok": true, "data": {"decisions": [{"id": "DSN-0001", "status": "review", …}, {"id": "DSN-0002", "status": "open", "options": [{"label": "eps3", …}, {"label": "klpen", …}], "plans": [{"id": "PLAN-002", …}], …}], …}, …}
```

Open the remaining stops:

- `DSN-0002`: `#/p/ppo/m/DSN-0002`
- `PLAN-002`: `#/p/ppo/plan/PLAN-002`
- `PPO-DEC-0004`, proposed for `PLAN-002`:
  `#/p/ppo/decision/PPO-DEC-0004`
- Blueprint v2 proposal: `#/p/ppo/methodology/blueprint`

```console
$ expnote plan show PLAN-002 --project ppo --json
{"command": "plan show", "ok": true, "data": {"plan": {"id": "PLAN-002", "title": "Clip epsilon ablation", "status": "draft", …}, "gates": {"current": "draft", …}, …}, …}
$ expnote decision list --project ppo --json
{"command": "decision list", "ok": true, "data": {"decisions": [{"id": "PPO-DEC-0001", "title": "Approve PLAN-001", "status": "confirmed", "confirmedBy": "agent-for-user", "plans": ["PLAN-001"], …}, {"id": "PPO-DEC-0002", "title": "Confirm the rules summary of PLAN-001 S1", "status": "confirmed", "confirmedBy": "agent-for-user", "plans": ["PLAN-001"], …}, {"id": "PPO-DEC-0003", "title": "Close PLAN-001", "status": "confirmed", "confirmedBy": "agent-for-user", "plans": ["PLAN-001"], …}, {"id": "PPO-DEC-0004", "title": "Choose the next arm for PLAN-002", "status": "proposed", "plans": ["PLAN-002"], …}], …}, …}
```

`PLAN-002`, "Clip epsilon ablation", is a draft that tests `DSN-0002`.
The workflow decision `PPO-DEC-0004`, "Choose the next arm for PLAN-002", is
still proposed; `PPO-DEC-0001` to `PPO-DEC-0003` call the confirmed approval,
rules freeze and close of `PLAN-001`. The Blueprint's proposed revision 2 is
waiting beside it: it adds a write-up step and a later longer-runs step, and
tightens the update-rule wording.

Notice that feedback is not a new design by implication: a confirmed Result
marks the old Decision for review, a draft Plan names the next test, and a
Blueprint proposal explains the changed overall work plan.

## Stop 10 · loop step 2: Read the Glossary proposals

**Open:** `#/p/ppo/methodology/topic/20260119_clip-vs-kl` (the Glossary panel;
the Methodology index `#/p/ppo/methodology` also shows the project terms)

```console
$ expnote methodology glossary list --project ppo --project-wide --json
{"command": "methodology glossary list", "ok": true, "data": {"items": [{"id": "TERM-0001", "term": "trust-region target", "level": "project", "status": "proposed", "topic": null, …}, {"id": "TERM-0002", "term": "clip range", "level": "topic", "status": "proposed", "topic": "20260119_clip-vs-kl", …}, {"id": "TERM-0003", "term": "KL-penalty variant", "level": "topic", "status": "proposed", "topic": "20260119_clip-vs-kl", …}], "topic": null, …}, …}
```

All three terms are proposals, not settled vocabulary. One is project-wide;
two are specific to the second Methodology topic.

**You act:** open the Glossary panel and read one proposed term. Select
**Agree** to put a term in force, or **Reject** or **Edit and agree** according
to the definition you intend to use. An agent proposed the term; only your act
changes its status. See {doc}`/concepts/glossary-terms`.

## What is waiting for you

- Blueprint revision 2, proposing a write-up step and a later longer-runs step:
  `#/p/ppo/methodology/blueprint`
- `DSN-0001`, under review after the confirmed Result:
  `#/p/ppo/m/DSN-0001`
- `DSN-0002`, open with `eps3` and `klpen`:
  `#/p/ppo/m/DSN-0002`
- `PPO-DEC-0004`, proposed for `PLAN-002`:
  `#/p/ppo/decision/PPO-DEC-0004`
- `QST-0002`, open:
  `#/p/ppo/m/QST-0002`
- `RUL-0003`, proposed: "No new second-order solver":
  `#/p/ppo/m/RUL-0003`
- `WA-0001`, proposed: "Run the two-arm comparison before widening to a third
  arm.": `#/p/ppo/m/WA-0001`
- `TERM-0001..3`, all proposed in the Glossary
- the agent-recorded confirmations of `PPO-DEC-0001` to `PPO-DEC-0003` that
  `expnote next --project ppo --owner user` still lists

These waits preserve the boundary of authorship: the agent prepared candidates
and consequences, while you approve, answer or agree.

## Next

- Continue the unfinished study in
  {doc}`/tutorials/research-next-cycle`.
- Run the collaboration turn in {doc}`/tutorials/agent-round`.
