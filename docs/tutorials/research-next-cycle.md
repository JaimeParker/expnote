(en-tutorials-research-next-cycle)=

# Run the next research cycle yourself

{doc}`Read a finished research cycle </tutorials/research>` walked through the
finished first cycle, `PLAN-001`. Here you run the second cycle of the same
built-in sample hands-on: approve the
waiting `Blueprint` v2, settle `DSN-0002`, approve and execute `PLAN-002`, read
its `Evidence` and `Result`, close it, write a summary `Analysis`, and feed the
outcome back into the `Blueprint` and a new Methodology round.

**Audience:** the researcher who owns the project. **Time:** 25–30 minutes.
Every CLI command below is also run by `docs/examples/research.sh` (except
`expnote web --demo`, which starts the browser UI).

```{note}
Writes are previews unless you add `--apply`. Methodology writes also name the
acting agent with `--agent`; this tutorial uses `--agent reader`. That name is
attribution only: **your** acts are authorized by your own words in `--quote`,
`--authorization` or a Web UI click. The acts only you can do are marked
**Your act**.

The sample is a standalone project: its plans, exec plans, evidence, results
and analyses are carried in SQLite under the project state directory, not in a
vault. `expnote methodology doc edit` replaces the body of a plan, exec-plan or
analysis (plan and exec-plan while draft; an analysis unless frozen); the Web
UI **Edit** button does the same. `ev publish` and `res publish` write evidence
and result bodies. All of them take the body **without** its `---` frontmatter
block. `--expected-sha256` is the document's current `sha256`; a stale value is
refused with `CONFLICT`, so a write cannot overwrite a newer version. The `sha`
and `ev_sha` helpers below read those hashes.
```

## Start from the sample

Use throwaway homes so nothing touches your real configuration or data:

```bash
T=$(mktemp -d)
export EXPNOTE_DATA_HOME="$T/data"
export EXPNOTE_CONFIG_HOME="$T/config"

expnote demo init
expnote methodology status --project ppo

PROJECT_DIR="$EXPNOTE_DATA_HOME/expnote/research/projects/ppo"
IMAGES="$PROJECT_DIR/images"
EVIDENCE="$PROJECT_DIR/evidence"

sha() {
  expnote methodology doc show "$1" --project ppo --json \
    | python -c 'import sys,json; print(json.load(sys.stdin)["data"]["sha256"])'
}
ev_sha() {
  expnote ev label show "$1" --project ppo --json \
    | python -c 'import sys,json; print(json.load(sys.stdin)["data"]["ev"]["sha256"])'
}
```

```console
$ expnote demo init
sample ready: …/expnote/demos/trpo-to-ppo
project: ppo  workspace: ppo-runs
next: expnote check --project ppo ; expnote web --demo
$ expnote methodology status --project ppo
Adoption: not adopted
Rulings: inForce=2, proposed=1, pendingTexts=1
Decisions: open=1, decided=0, review=1, agentDefault=0
Questions: open=1
Risks: open=1
Batches: open=0, uninstructed=0
```

The sample state lives under
`$EXPNOTE_DATA_HOME/expnote/research/projects/ppo` (`profile.md`, `images/`,
`evidence/`, `ops/`). There is no vault. The starting state of this cycle is:

| Object | State at the start |
| --- | --- |
| `Blueprint` | v1 approved; revision 2 (write-up step + longer-runs step) waiting |
| `DSN-0002` | open: *Which arm does the next comparison run?* (`eps3` recommended, `klpen`) |
| `DSN-0001` | under review after the confirmed `RES-PLAN-001` |
| `PLAN-002` | draft `DOC-0009` *Clip epsilon ablation*, linked to `DSN-0002` with a prediction |
| `PPO-DEC-0004` | proposed plan-approval decision for `PLAN-002` |
| `RES-PLAN-001` | confirmed; `EV--PLAN-001` labelled |
| Glossary | `TERM-0001` project-level; `TERM-0002`/`TERM-0003` topic-level, all proposed |

Start the Web UI in another terminal and keep these base addresses:

```bash
expnote web --demo
```

- Research UI: `http://127.0.0.1:8765/research/#/p/ppo`
- Run Registry: `http://127.0.0.1:8765/#/collections`

## Step 1 — Blueprint: approve the waiting v2 proposal

**Why:** the `Blueprint` is the map of the whole study, and an approved version
is an immutable snapshot. The agent may propose a revision, but only you turn
it into the next approved version. See {doc}`/concepts/blueprint`.

**Who acts:** the proposal was drafted by the agent; **Your act** is to read the
diff and approve it. **Web UI:**
`#/p/ppo/methodology/blueprint` (waiting diff with **Approve** / **Reject**).

```bash
expnote methodology blueprint show --project ppo
expnote methodology blueprint diff --to proposal --project ppo
expnote methodology blueprint approve --revision 2 \
  --quote "Approve Blueprint revision 2; record the write-up and longer-runs steps." \
  --agent reader --project ppo --apply
```

```console
$ expnote methodology blueprint diff --to proposal --project ppo
Blueprint diff: version 1 -> proposal revision 2
2 added, 0 removed, 0 moved, 1 reworded, 0 state changed, 0 records changed; 6 unchanged
- update-rule: reworded
    from: Clipped surrogate against the TRPO step [compare/objective, under_review] …
    to: Clipped surrogate against the TRPO step [compare/objective, under_review] The first comparison runs the clipped surrogate against the …
- write-up: added
    to: Write the comparison note [tune/evidence, missing] Write one note that reads both arms against the stated KL target.
- longer-runs: added
    to: Longer runs with a drifting clip range [tune/objective, postponed] Re-run the clipped arm on longer runs and watch whether the clip range drifts from the trust region.
$ expnote methodology blueprint approve --revision 2 ... --apply
{"applied": true, "blueprint": {"approvedVersion": 2, "basedOnVersion": 1, "seq": 2, "status": "approved", "versionId": 2}, "revision": 2, "status": "approved", "version": 2, ...}
```

The approval stores the waiting revision exactly; if another proposal replaced
revision 2, the command refuses rather than approving the wrong one.

## Step 2 — Question / Methodology: settle DSN-0002 and agree a Glossary term

**Why:** a design choice belongs to you, not to an agent. The answer is
recorded with your own words and the chosen option, so the plan and readout can
point at it. The project's Glossary (`TERM-` records) fixes shared wording; it
is not the documentation's term list. See {doc}`/concepts/methodology-records`
and {doc}`/concepts/glossary-terms`.

**Who acts:** the options were proposed by the agent; **Your act** is to choose
one and to agree a glossary definition. **Web UI:** the decision is on
`#/p/ppo/methodology` and `#/p/ppo/m/DSN-0002`; the project term is in the
Glossary on `#/p/ppo/methodology`.

```bash
expnote methodology decision answer DSN-0002 --option eps3 \
  --quote "Run the epsilon sweep over three clip ranges." \
  --agent reader --project ppo --apply
expnote methodology glossary agree TERM-0001 --expected-version 1 \
  --quote "Agree: the trust-region target is the mean KL the update is not meant to exceed." \
  --agent reader --project ppo --apply
```

```console
$ expnote methodology decision answer DSN-0002 --option eps3 ... --apply
{"applied": true, "decision": {"answerText": "Run the epsilon sweep over three clip ranges.", "chosen": {"label": "eps3", "text": "An epsilon sweep over three clip ranges"}, "decidedBy": "user", "id": "DSN-0002", "status": "decided", "version": 2}, ...}
$ expnote methodology glossary agree TERM-0001 --expected-version 1 ... --apply
{"applied": true, "term": {"basisQuote": "Agree: the trust-region target is the mean KL the update is not meant to exceed.", "id": "TERM-0001", "level": "project", "status": "agreed", "term": "trust-region target", "version": 2}, ...}
```

```{note}
`TERM-0002` ("clip range") and `TERM-0003` ("KL-penalty variant") are
topic-level terms. The CLI agrees project-level terms only; trying
`expnote methodology glossary agree TERM-0002 --expected-version 1 --quote "Agree: clip range is the epsilon." --agent reader --project ppo --apply`
refuses with `USAGE_BAD_OPTION: TERM-0002 is a term of topic
20260119_clip-vs-kl; the methodology glossary agrees project-level terms only`.
Agree a topic term on the topic page
`#/p/ppo/methodology/topic/20260119_clip-vs-kl` instead.
```

## Step 3 — Plan: author PLAN-002, submit it, and confirm PPO-DEC-0004

**Why:** a Plan is pre-registration: before data exists it states the question,
scope, prediction and readout. Approval is gated by the live test link and
prediction already recorded for `PLAN-002` against `DSN-0002`, and by a
confirmed plan-approval decision. See {doc}`/concepts/authorship`.

**Who acts:** the draft is the agent's (or yours); **Your act** is to confirm
`PPO-DEC-0004`. **Web UI:** the plan is `#/p/ppo/plan/PLAN-002` (**Edit** while
draft) and the decision is `#/p/ppo/decision/PPO-DEC-0004`.

The `PLAN-002` draft already has the other sections; change section 3 so it
records the chosen arm. Write the body (without the `---` frontmatter block) to
`$T/plan2-body.md`:

```markdown
## 3. What to test

The user chose the epsilon sweep (`eps3`, DSN-0002). The sweep runs three clip
ranges on the same seeds and update budget as the baseline; the KL-penalty
variant remains the alternative.
```

```bash
expnote methodology doc edit PLAN-002 --from "$T/plan2-body.md" \
  --expected-sha256 "$(sha PLAN-002)" \
  --note "Record the chosen eps3 arm" \
  --agent reader --project ppo --apply
```

```console
$ expnote methodology doc edit PLAN-002 ... --apply
{"applied": true, "beforeSha256": "e06cf3…", "docId": "DOC-0009", "kind": "plan", "sha256": "16e65e…", "versionSeq": 3}
```

Write the workflow contract that `plan submit` binds to the plan, then submit
and confirm the decision:

```bash
cat > "$T/contract.json" <<'JSON'
{
  "deliverables": [
    {
      "id": "sweep",
      "question": "Does the epsilon sweep keep the mean KL below the trust-region target with one fixed clip range?",
      "files": ["readout"],
      "criteria": "Mean KL below the trust-region target and mean return inside the baseline seed spread",
      "review": "user"
    }
  ]
}
JSON
expnote plan submit PLAN-002 --decision PPO-DEC-0004 \
  --workflow "$T/contract.json" --project ppo --apply
expnote decision set PPO-DEC-0004 --status confirmed \
  --authorization "Confirm PPO-DEC-0004: approve PLAN-002 to run the epsilon sweep." \
  --project ppo --apply
expnote plan list --project ppo
```

```console
$ expnote plan submit PLAN-002 --decision PPO-DEC-0004 --workflow "$T/contract.json" ... --apply
plan-submit  decisions.sqlite  [PLAN-002]
Submit 16e65eb6c0e3bf04e0f42e571ee198c96353cd05bfa73576134530926a5d4528
applied 2 change(s)
$ expnote decision set PPO-DEC-0004 --status confirmed ... --apply
decision-set  decisions.sqlite  [decision:PPO-DEC-0004]
-status: proposed
+status: confirmed
+confirmed_by: agent-for-user
+authorization: Confirm PPO-DEC-0004: approve PLAN-002 to run the epsilon sweep.
applied 2 change(s)
$ expnote plan list --project ppo
PLAN-001	closed	confirmed	TRPO vs PPO-clip baseline
PLAN-002	approved		Clip epsilon ablation
```

Confirming the decision activates the submission and makes `PLAN-002`
`approved`; no separate `plan advance --to approved` is needed. The `sweep`
deliverable has `review: "user"`, so the labels of its evidence must be committed
before the Result can be submitted; you confirm them when you review it.

## Step 4 — EXEC: freeze the rules and bind the Runs

**Why:** the execution stage freezes the rules hash before data is read, so a
later rules change cannot silently rewrite the method. The Runs themselves are
registered in the Run Registry; the research project points at them. The EXEC
stage is a plan member, not a Run.

**Who acts:** the exec draft and Run registration are the agent (or you);
**Your act** is to confirm the rules summary in `PPO-DEC-0005`. **Web UI:** the
exec plan is on `#/p/ppo/plan/PLAN-002` (or its note page) and the decision is
`#/p/ppo/decision/PPO-DEC-0005`.

Create the exec plan, then author its rules summary:

```bash
expnote new exec --plan PLAN-002 --stage S1 --title "Clip epsilon ablation" \
  --project ppo --apply
```

Write the body (without the `---` frontmatter block) to `$T/exec-body.md`:

```markdown
## 1. Stages

One stage: run the epsilon sweep over clip ranges 0.1, 0.2 and 0.3 on the same
toy task and seed set as PLAN-001, then render one evidence page and its
appendix.

## 2. Materials and commands

Synthetic toy runs only. The two new Run Registry records are registered under
the Runs topic "Clip epsilon ablation" in workspace ppo-runs.

## Rules summary (needs confirmation)

- **Arms**: epsilon sweep with clip ranges 0.1, 0.2 and 0.3, same seeds and
  update budget as PLAN-001.
- **Verdict**: the sweep keeps mean KL below the trust-region target of 0.015
  with one fixed clip range.
- **Deviation impact**: a broken run is reported as a deviation before the
  labels are read.

## 3. Risks and resources

Synthetic toy task only; no real training run.
```

```bash
expnote methodology doc edit PLAN-002-S1 --from "$T/exec-body.md" \
  --expected-sha256 "$(sha PLAN-002-S1)" \
  --note "Author the S1 rules summary" \
  --agent reader --project ppo --apply
```

```console
$ expnote methodology doc edit PLAN-002-S1 ... --apply
{"applied": true, "beforeSha256": "974cf9…", "docId": "DOC-0010", "kind": "plan", "sha256": "2d2a36…", "versionSeq": 2}
```

Confirm the rules, freeze the stage, freeze the checklist and start the plan:

```bash
expnote decision new --title "Confirm the rules summary of PLAN-002 S1" \
  --layer engineering \
  --decided "Freeze the S1 execution rules as summarized in the exec plan." \
  --reason "The rules hash freezes the sweep rules before the synthetic runs are read." \
  --plans PLAN-002 --targets "exec--PLAN-002 Clip epsilon ablation" \
  --project ppo --apply
expnote decision set PPO-DEC-0005 --status confirmed \
  --authorization "Confirm the PLAN-002 S1 rules summary and freeze it." \
  --project ppo --apply
expnote exec freeze PLAN-002-S1 --rules-decision PPO-DEC-0005 \
  --no-quiet --project ppo --apply
cat > "$T/checklist.json" <<'JSON'
{"PLAN-002-S1": {"deliverables": ["sweep"]}}
JSON
expnote plan checklist PLAN-002 --from-file "$T/checklist.json" \
  --project ppo --apply
expnote plan advance PLAN-002 --to running --no-quiet --project ppo --apply
```

```console
$ expnote exec freeze PLAN-002-S1 --rules-decision PPO-DEC-0005 ... --apply
workflow  decisions.sqlite  [PLAN-002-S1]
exec freeze: PLAN-002-S1
applied 1 change(s)
$ expnote plan advance PLAN-002 --to running ... --apply
workflow  decisions.sqlite  [PLAN-002]
plan advance: PLAN-002
applied 1 change(s)
```

Now register two obviously synthetic Runs in the `ppo-runs` workspace under a
new **Runs topic** "Clip epsilon ablation" in collection `default`. This is a
Run Registry topic, not the Methodology discussion topic.

```bash
expnote topic add "Clip epsilon ablation" --workspace ppo-runs \
  --collection-id default --summary "Synthetic epsilon sweep for PLAN-002" --json
expnote run add --workspace ppo-runs --collection-id default \
  --topic "Clip epsilon ablation" --run-id t2p-eps3-s1 \
  --purpose "Synthetic epsilon sweep, clip range 0.1, seed 1" --status running \
  --meta arm=eps3 --meta seed=1 --meta synthetic=true
expnote run add --workspace ppo-runs --collection-id default \
  --topic "Clip epsilon ablation" --run-id t2p-eps3-s2 \
  --purpose "Synthetic epsilon sweep, clip range 0.1, seed 2" --status running \
  --meta arm=eps3 --meta seed=2 --meta synthetic=true
expnote exec advance PLAN-002-S1 --to running \
  --run t2p-eps3-s1 --run t2p-eps3-s2 --no-quiet --project ppo --apply
expnote run update t2p-eps3-s1 --workspace ppo-runs --status finished \
  --result "Mean return 3.74; mean KL 0.009 (synthetic)" \
  --relation "Same toy task and budget as PLAN-001 baseline"
expnote run update t2p-eps3-s2 --workspace ppo-runs --status finished \
  --result "Mean return 3.70; mean KL 0.013 (synthetic)" \
  --relation "Same toy task and budget as PLAN-001 baseline"
```

```console
$ expnote topic add "Clip epsilon ablation" ... --json
{"collection_id": "default", "id": "topic_a81c638d92a8", "summary": "Synthetic epsilon sweep for PLAN-002", "title": "Clip epsilon ablation"}
$ expnote exec advance PLAN-002-S1 --to running --run t2p-eps3-s1 --run t2p-eps3-s2 ... --apply
workflow  decisions.sqlite  [PLAN-002-S1]
exec advance: PLAN-002-S1
applied 1 change(s)
$ expnote run update t2p-eps3-s2 --workspace ppo-runs --status finished ...
{"id": "t2p-eps3-s2", ..., "result": "Mean return 3.70; mean KL 0.013 (synthetic)", "status": "finished", ...}
```

Runs must be `running` when `exec advance --run` binds them, so register them
as `running`, bind, then mark them `finished`. In the Run Registry open
`#/run/t2p-eps3-s1`, `#/run/t2p-eps3-s2`, the new Runs topic
`#/topic/topic_a81c638d92a8` (the id printed by `topic add`) and the collection
`#/collection/default`.

The stage stays `running` until its evidence is registered and labelled in
Step 5; `exec advance --to done` refuses a stage with unregistered evidence.

## Step 5 — EV + RES: publish and label Evidence, then review the Result

**Why:** `Evidence` is the observation for one stage; its labels record how the
figures read before the full readout. The `Result` is one
Plan's verdict; you review and confirm or return it. See
{doc}`/concepts/evidence-result-analysis`.

**Who acts:** the EV and RES bodies are written by the agent (or you);
**Your act** is to review the RES, which also confirms the labels. The agent fills
and commits the labels, citing your words (as here) or a confirmed decision that
delegates them; you may also fill them yourself.
**Web UI:** the evidence is
`#/p/ppo/ev/EV--PLAN-002%20Epsilon%20sweep%20readout`, the result is
`#/p/ppo/note/RES--PLAN-002%20Epsilon%20sweep%20readout`, and the exec plan is
on the `PLAN-002` page.

Create the evidence page and its appendix, then write the synthetic output
files and publish both bodies:

```bash
expnote new ev --plan PLAN-002 --exec PLAN-002-S1 --title "Epsilon sweep readout" \
  --project ppo --apply
# Write a small synthetic SVG to "$IMAGES/eps3-kl.svg", and the readout data:
cat > "$EVIDENCE/eps3.json" <<'JSON'
{"mean_return": [3.74, 3.70], "mean_kl": [0.009, 0.013]}
JSON
```

Write `$T/ev.md` with the endpoint table, figure embed, empty label table and
observation (the observation text stays out of the pre-label read), and
`$T/appendix.md` with the matching run-identity and endpoint tables; the exact
bodies are in `docs/examples/research.sh`. Then publish both, registering the
output file and binding the two runs:

```bash
EV="EV--PLAN-002 Epsilon sweep readout"
expnote ev publish "$EV" --from-file "$T/ev.md" \
  --expected-sha256 "$(sha "$EV")" --project ppo --apply
APPENDIX="appendix--EV--PLAN-002 Epsilon sweep readout"
expnote ev publish "$APPENDIX" --from-file "$T/appendix.md" \
  --expected-sha256 "$(sha "$APPENDIX")" --project ppo --apply
cat > "$T/outputs.json" <<'JSON'
{"sweep": {"readout": "evidence/eps3.json"}}
JSON
expnote ev register "$EV" --exec PLAN-002-S1 \
  --from-file "$T/outputs.json" --project ppo --apply
```

```console
$ expnote ev publish "$EV" --from-file "$T/ev.md" --expected-sha256 "$(sha "$EV")" ... --apply
Publish document
replace  EV-PLAN-002-1  [published-body]
figures: ["images/eps3-kl.svg"]
runs: ["t2p-eps3-s1", "t2p-eps3-s2"]
applied 2 change(s)
$ expnote ev register "$EV" --exec PLAN-002-S1 --from-file "$T/outputs.json" ... --apply
ev register: PLAN-002, record-a295e027d7a05cde811c2002e6a09f42
applied 1 change(s)
```

Read the label table, fill each row, and commit:

```bash
expnote ev label set "$EV" --row "eps3 seed 1" \
  --value "Reading=mean KL 0.009, below target" \
  --authorization "The figure is synthetic; label seed 1 mean KL below target." \
  --expected-sha256 "$(ev_sha "$EV")" --no-quiet --project ppo --apply
expnote ev label set "$EV" --row "eps3 seed 2" \
  --value "Reading=mean KL 0.013, below target" \
  --authorization "The figure is synthetic; label seed 2 mean KL below target." \
  --expected-sha256 "$(ev_sha "$EV")" --no-quiet --project ppo --apply
expnote ev label commit "$EV" \
  --authorization "I have labelled both synthetic sweep rows; mark the evidence labelled." \
  --expected-sha256 "$(ev_sha "$EV")" --no-quiet --project ppo --apply
```

```console
$ expnote ev label set "$EV" --row "eps3 seed 1" ... --apply
edit-row  EV-PLAN-002-1  [label-row:eps3 seed 1]
-| eps3 seed 1 |  |
+| eps3 seed 1 | mean KL 0.009, below target |
applied 2 change(s)
$ expnote ev label commit "$EV" ... --apply
ev label commit: record-a295e027d7a05cde811c2002e6a09f42
applied 1 change(s)
```

The stage can now finish. Then create the Result, publish its body, submit it
and confirm it as the user:

```bash
expnote exec advance PLAN-002-S1 --to done --no-quiet --project ppo --apply
expnote new res --plan PLAN-002 --title "Epsilon sweep readout" \
  --project ppo --apply
expnote res publish RES-PLAN-002 --from-file "$T/res.md" \
  --expected-sha256 "$(sha "RES--PLAN-002 Epsilon sweep readout")" --project ppo --apply
expnote res submit RES-PLAN-002 --deviation-impact none --no-quiet \
  --project ppo --apply
expnote res review RES-PLAN-002 --verdict pass \
  --authorization "Pass the synthetic epsilon sweep readout; the pre-registered verdict holds." \
  --no-quiet --project ppo --apply
```

```console
$ expnote exec advance PLAN-002-S1 --to done ... --apply
workflow  decisions.sqlite  [PLAN-002-S1]
exec advance: PLAN-002-S1
applied 1 change(s)
$ expnote res submit RES-PLAN-002 --deviation-impact none ... --apply
res submit: RES-PLAN-002, PLAN-002
applied 1 change(s)
$ expnote res review RES-PLAN-002 --verdict pass ... --apply
res review: RES-PLAN-002, PLAN-002
applied 1 change(s)
```

`res submit` moves the Result to `first-read` and the Plan to `read-out`;
`res review --verdict pass` confirms the Result and the Plan together.

## Step 6 — Findings and Analysis: close PLAN-002, then synthesise

**Why:** a `Result` verdict is not yet a consequence for the method. Findings
carry specific sourced claims into Decisions and Rulings, and the close gate
refuses a Plan whose Findings are unresolved. An `Analysis` is an optional
synthesis across confirmed Results; **you decide whether to write one**.

**Who acts:** the Finding and the Analysis draft are the agent (or you);
**Your act** is to resolve the Finding's consequence, close `PLAN-002`, and
decide to write the summary Analysis. **Web UI:** the Finding is on
`#/p/ppo/m/FND-0005`, the Plan on `#/p/ppo/plan/PLAN-002`, and the Analysis on
`#/p/ppo/note/Analysis--Clip%20epsilon%20sweep%20synthesis`.

Record the Finding without a consequence link first, so you see the close gate,
then link it to `DSN-0002` and close:

```bash
expnote methodology finding add --plan PLAN-002 \
  --statement "On the synthetic toy task, clip range 0.1 keeps mean KL below the 0.015 trust-region target for both seeds." \
  --grade toy \
  --source '{"kind":"plan-material","planPart":"result","target":"RES-PLAN-002"}' \
  --agent reader --project ppo --apply
expnote plan close PLAN-002 \
  --reason "Close after the confirmed epsilon sweep readout." \
  --authorization "Close PLAN-002; the synthetic readout is confirmed." \
  --project ppo --apply
expnote methodology link add FND-0005 supports DSN-0002 \
  --note "Supports keeping eps3 as the next arm." \
  --agent reader --project ppo --apply
expnote plan close PLAN-002 \
  --reason "Close after the confirmed epsilon sweep readout." \
  --authorization "Close PLAN-002; the synthetic readout is confirmed." \
  --no-quiet --project ppo --apply
```

```console
$ expnote methodology finding add ... --apply
{"applied": true, "finding": {"grade": "toy", "id": "FND-0005", "statement": "On the synthetic toy task, clip range 0.1 keeps mean KL below the 0.015 trust-region target for both seeds.", "status": "recorded", "supports": []}, ...}
$ expnote plan close PLAN-002 ... --apply
LOOP.FINDING_UNRESOLVED: PLAN-002 has unresolved Findings: FND-0005
  try: link each Finding to methodology or run expnote methodology finding no-consequence <finding> --reason <why> --apply
$ expnote methodology link add FND-0005 supports DSN-0002 ... --apply
{"applied": true, "link": {"dst": "DSN-0002", "rel": "supports", "src": "FND-0005", ...}}
$ expnote plan close PLAN-002 ... --apply
plan close: PLAN-002
applied 2 change(s)
```

Now the user decides to write a summary Analysis across the two confirmed
Results. `new analysis` refuses any Result that is not confirmed:

```bash
expnote new analysis --title "Clip epsilon sweep synthesis" \
  --results RES-PLAN-001 --results RES-PLAN-002 --project ppo --apply
```

```console
$ expnote new analysis --title "Clip epsilon sweep synthesis" --results RES-PLAN-001 --results RES-PLAN-002 ... --apply
create  @docs/DOC-0014.md  [new-file]
+| [[RES--PLAN-001 Two-arm readout]] | [[PLAN-001--TRPO vs PPO-clip baseline]] | confirmed |
+| [[RES--PLAN-002 Epsilon sweep readout]] | [[PLAN-002--Clip epsilon ablation]] | confirmed |
applied 1 change(s)
```

Write the synthesis as the Analysis body (without the `---` frontmatter block)
to `$T/analysis-body.md`: keep the `Results compared` table the command
generated and fill the other sections. The command also prints how to write each
section (`how to write this page`) and your writing rules, if you added any; read
them first.

```markdown
# Clip epsilon sweep synthesis

## 1. Introduction

PLAN-001 compared TRPO with PPO-clip, and PLAN-002 swept the clip range of
PPO-clip. This page asks whether the sweep changes how the trust-region target
should be read for the next comparison. It does not: in both cycles the mean KL
stays below the target.

**Results compared**

| Result | Plan | Verdict/status |
|---|---|---|
| [[RES--PLAN-001 Two-arm readout]] | [[PLAN-001--TRPO vs PPO-clip baseline]] | confirmed |
| [[RES--PLAN-002 Epsilon sweep readout]] | [[PLAN-002--Clip epsilon ablation]] | confirmed |

## 2. Preliminary

### 2.1 Names and symbols

| Name or symbol | Meaning |
|---|---|
| $\bar D$ | the mean KL of one policy update, Eq. (1) |
| trust-region target | the pre-registered upper limit of $\bar D$ |

### 2.2 Equations

$$
\bar D = \mathbb E_t\left[\mathrm{KL}\left(\pi_{\rm old}(\cdot\mid s_t)\,\Vert\,\pi_{\rm new}(\cdot\mid s_t)\right)\right] \tag{1}
$$

## 3. Main Conclusion

The trust-region target reads as a stable pre-registered threshold: it held when
the algorithm changed and when the clip range changed. Both Results are
synthetic toy readouts, so this describes these runs only.

### 3.1 The target holds across algorithms

PPO-clip stays inside the TRPO seed spread, with $\bar D$ below the target
(RES-PLAN-001).

### 3.2 The target holds across the clip range

The eps3 sweep keeps $\bar D$ below the target too (RES-PLAN-002). It covers one
clip range.

## 4. Discussion and Future Work

### 4.1 Consequences for existing methods

The outcome supports keeping `DSN-0001` and `DSN-0002` decided and recording the
next-arm outcome on the Blueprint (revision 3). `RSK-0001` stays open: a fixed
clip range may still drift on longer runs.

### 4.2 Open questions

Does a fixed clip range drift from the trust region on longer runs? The next
cycle tests this as `QST-0003`.

## 5. Appendix

Nothing to add.

## 6. Changes

- First version.
```

```bash
expnote methodology doc edit "Analysis--Clip epsilon sweep synthesis" \
  --from "$T/analysis-body.md" \
  --expected-sha256 "$(sha "Analysis--Clip epsilon sweep synthesis")" \
  --note "Write the cross-Result synthesis" \
  --agent reader --project ppo --apply
```

```console
$ expnote methodology doc edit "Analysis--Clip epsilon sweep synthesis" ... --apply
{"applied": true, "beforeSha256": "d51408…", "docId": "DOC-0014", "kind": "analysis", "sha256": "785d47…", "versionSeq": 2}
```

Then read it back:

```bash
expnote methodology doc show "Analysis--Clip epsilon sweep synthesis" \
  --project ppo --lines 1:10
```

```console
$ expnote methodology doc show "Analysis--Clip epsilon sweep synthesis" --project ppo --lines 1:10
{
  "doc_id": "DOC-0014",
  "file_key": "@docs/DOC-0014.md",
  "text": "1: ---\n2: schema: 3\n3: type: research-analysis\n...\n10: ## 1. Introduction\n...",
  "versionSeq": 2
}
```

**What EV, RES and Analysis are for:**

| | Evidence (EV) | Result (RES) | Research Analysis |
| --- | --- | --- | --- |
| Scope | One EXEC stage | One Plan cycle | Across several confirmed Results |
| Who writes | The agent renders and registers it | The agent writes and submits it | The agent drafts only when the user decides |
| Required user act | None of its own: its labels are confirmed with the Result | **Review and confirm or return** | **Decide whether to write one at all** |
| State | `rendered` → `labelled` or `label-na` | `draft` → `first-read` → `confirmed` | Overview document state |
| Command | `expnote new ev --plan PLAN --exec EXEC --title "..." --apply` | `expnote new res --plan PLAN --title "..." --apply` | `expnote new analysis --title "..." --results RES-A --results RES-B --apply` |
| Feeds | Labelled observations for a stage | The Plan's verdict and tested Decisions | Methodology change and the next round |

`EV--PLAN-002 Epsilon sweep readout` is the labelled stage-level
observation. `RES-PLAN-002` is one Plan's verdict against its pre-registered
prediction, which you reviewed and confirmed. The Analysis is the user-decided
synthesis across `RES-PLAN-001` and `RES-PLAN-002`. See
{doc}`/concepts/evidence-result-analysis`.

## Step 7 — Feedback: review Decisions, Blueprint v3, next round

**Why:** the loop only matters if it changes what happens next. Confirmed
Results move the tested Decisions into review; you keep or change them, the
Blueprint records the outcome, and the next round or Question starts the next
cycle.

**Who acts:** the agent (or you) drafts the feedback records; **Your act** is to
answer the reviewed Decisions and approve Blueprint revision 3. **Web UI:** the
Decisions are on `#/p/ppo/methodology` and `#/p/ppo/m/DSN-0001`,
`#/p/ppo/m/DSN-0002`; the Blueprint is
`#/p/ppo/methodology/blueprint`; the round and Question are on
`#/p/ppo/methodology/topic/20260119_clip-vs-kl` and `#/p/ppo/m/QST-0003`.

Both Decisions tested by the two Plans are `review`. Answer each with your own
words; choosing the same option keeps it:

```bash
expnote methodology decision answer DSN-0001 --option clip \
  --quote "Keep the clipped surrogate as the update rule; the toy result supports it." \
  --agent reader --project ppo --apply
expnote methodology decision answer DSN-0002 --option eps3 \
  --quote "Keep eps3; the synthetic sweep stayed below the KL target." \
  --agent reader --project ppo --apply
```

Export the approved Blueprint, edit the steps the outcome touches (settle
`next-arm` on `DSN-0002` and reword `klpen-variant` after the sweep readout),
then propose and approve revision 3:

```bash
expnote methodology blueprint export-template --out "$T/blueprint.yml" --project ppo
# Edit $T/blueprint.yml: next-arm title/summary/records (settles DSN-0002), and
# reword klpen-variant after the epsilon sweep readout.
expnote methodology blueprint propose "$T/blueprint.yml" --agent reader \
  --reason "Record the confirmed PLAN-002 epsilon sweep outcome on the next-arm step." \
  --project ppo --apply
expnote methodology blueprint approve --revision 3 \
  --quote "Approve Blueprint revision 3; record the confirmed epsilon sweep outcome." \
  --agent reader --project ppo --apply
```

```console
$ expnote methodology blueprint propose "$T/blueprint.yml" --agent reader ... --apply
Proposed Blueprint revision 3 (stored, waiting for approval).
Blueprint diff: version 2 -> proposal revision 3
0 added, 0 removed, 0 moved, 2 reworded, 2 state changed, 1 records changed; 6 unchanged
- update-rule: state changed
    from: Clipped surrogate against the TRPO step [compare/objective, under_review]
    to: Clipped surrogate against the TRPO step [compare/objective, settled]
- klpen-variant: reworded
    from: Adaptive KL-penalty variant [tune/tuning, postponed] Try the adaptive KL-penalty variant once the next arm is chosen.
    to: Adaptive KL-penalty variant [tune/tuning, postponed] Try the adaptive KL-penalty variant after the epsilon sweep readout.
- next-arm: reworded, state changed, records changed
    from: Choose the next arm [tune/tuning, open] Pick between an epsilon sweep and the adaptive KL-penalty variant for the follow-up run.
    to: Choose and run the next arm [tune/tuning, settled] Run the epsilon sweep over three clip ranges and check mean KL against the trust-region target; PLAN-002 confirmed the …
$ expnote methodology blueprint approve --revision 3 ... --apply
{"applied": true, "blueprint": {"approvedVersion": 3, "basedOnVersion": 2, "seq": 3, "status": "approved", "versionId": 3}, "revision": 3, "status": "approved", "version": 3, ...}
```

Close the current round on your words, open the next round, and raise the
Question for the longer-runs step:

```bash
expnote methodology round close --topic 20260119_clip-vs-kl \
  --quote "Close round 1; the epsilon sweep owned the next arm." \
  --note "PLAN-002 confirmed the synthetic eps3 readout." \
  --agent reader --project ppo --apply
expnote methodology round open --topic 20260119_clip-vs-kl --mode documents \
  --note "Next cycle: test whether longer runs drift the clip range." \
  --project ppo --apply
expnote methodology question new \
  --text "Does a fixed clip range drift from the trust region on longer runs?" \
  --raised-in 20260119_clip-vs-kl --step longer-runs \
  --agent reader --project ppo --apply
expnote methodology link add QST-0003 depends-on DSN-0001 \
  --note "Longer-run drift test builds on the chosen clipped update rule." \
  --agent reader --project ppo --apply
```

```console
$ expnote methodology round close --topic 20260119_clip-vs-kl ... --apply
"round": {"close_note": "PLAN-002 confirmed the synthetic eps3 readout.", "round_no": 1, "status": "closed", ...}
warning: EXPORT_DIR_UNSET: the round is closed and no export directory is set; run `expnote methodology export --apply` after `export-dir --set`
$ expnote methodology round open --topic 20260119_clip-vs-kl --mode documents ... --apply
{"round": {"mode": "documents", "open_note": "Next cycle: test whether longer runs drift the clip range.", "round_no": 2, "status": "open", ...}}
$ expnote methodology question new ... --apply
{"applied": true, "question": {"id": "QST-0003", "raisedIn": ["20260119_clip-vs-kl"], "status": "open", ...}}
$ expnote methodology link add QST-0003 depends-on DSN-0001 ... --apply
{"applied": true, "link": {"dst": "DSN-0001", "rel": "depends-on", "src": "QST-0003", ...}}
```

```{note}
`round close` warns `EXPORT_DIR_UNSET` when no export directory is set. The
round still closes; set one with `expnote methodology export-dir --set DIR
--apply` and run `expnote methodology export --apply` if you want the bundle.
```

Finally, trace the chain for the next-arm Decision and confirm both stores are
consistent:

```bash
expnote methodology trace DSN-0002 --project ppo
expnote methodology check --project ppo
expnote check --project ppo
```

```console
$ expnote methodology trace DSN-0002 --project ppo
{
  "decision": {"answerText": "Keep eps3; the synthetic sweep stayed below the KL target.",
    "chosen": {"label": "eps3"}, "id": "DSN-0002", "status": "decided", ...},
  "findings": [{"id": "FND-0005", "rel": "supports", "status": "recorded", ...}],
  "plans": [{"id": "PLAN-002", "produced": ["FND-0005"], ...}],
  "raisedIn": [{"id": "20260119_clip-vs-kl", "kind": "topic"}],
  ...
}
$ expnote methodology check --project ppo
methodology check: clean
$ expnote check --project ppo
INFO LINK.ORPHAN_IMAGES images: images dir holds 2 files, 0 unreferenced inside the project
...
FAIL 0  WARN 0  INFO 1
```

Clean up the throwaway homes with `rm -rf "$T"`. The next cycle starts from the
new round and `QST-0003`; keep Blueprint revision 3 as the map to revise again
after the next confirmed Result.

## Next

- {doc}`/concepts/research-loop`
- {doc}`/concepts/evidence-result-analysis`
- {doc}`/concepts/blueprint`
- {doc}`/concepts/authorship`
- {doc}`/guides/discussion-agent-guide`
