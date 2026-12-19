#!/usr/bin/env bash
# Run docs/tutorials/research-next-cycle.md end to end against
# the worktree code, in throwaway EXPNOTE_DATA_HOME / EXPNOTE_CONFIG_HOME.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PYTHON="${PYTHON:-python}"
expnote() { PYTHONPATH="$REPO" "$PYTHON" -m expnote.cli "$@"; }

T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
export EXPNOTE_DATA_HOME="$T/data"
export EXPNOTE_CONFIG_HOME="$T/config"

# The built-in standalone sample: ppo / ppo-runs, PLAN-001 closed, PLAN-002 draft.
expnote demo init
expnote methodology status --project ppo

PROJECT_DIR="$EXPNOTE_DATA_HOME/expnote/research/projects/ppo"
IMAGES="$PROJECT_DIR/images"
EVIDENCE="$PROJECT_DIR/evidence"

# `sha` is the stored-document sha256 used by `methodology doc edit` and by
# `ev publish` / `res publish`; `ev_sha` is the EV label CAS base from
# `ev label show`.
sha() {
  expnote methodology doc show "$1" --project ppo --json \
    | "$PYTHON" -c 'import sys,json; print(json.load(sys.stdin)["data"]["sha256"])'
}
ev_sha() {
  expnote ev label show "$1" --project ppo --json \
    | "$PYTHON" -c 'import sys,json; print(json.load(sys.stdin)["data"]["ev"]["sha256"])'
}

# ---- step 1 (loop step 0): approve the waiting Blueprint v2 proposal ---------
expnote methodology blueprint show --project ppo
expnote methodology blueprint diff --to proposal --project ppo
expnote methodology blueprint approve --revision 2 \
  --quote "Approve Blueprint revision 2; record the write-up and longer-runs steps." \
  --agent reader --project ppo --apply

# ---- step 2: settle DSN-0002 and agree a project Glossary term ---------------
expnote methodology decision answer DSN-0002 --option eps3 \
  --quote "Run the epsilon sweep over three clip ranges." \
  --agent reader --project ppo --apply
expnote methodology glossary agree TERM-0001 --expected-version 1 \
  --quote "Agree: the trust-region target is the mean KL the update is not meant to exceed." \
  --agent reader --project ppo --apply
# TERM-0002 is a topic-level term; the CLI agrees project-level terms only.
if expnote methodology glossary agree TERM-0002 --expected-version 1 \
    --quote "Agree: clip range is the epsilon." \
    --agent reader --project ppo --apply 2>/dev/null; then
  echo "expected USAGE_BAD_OPTION for a topic-level term" >&2
  exit 1
fi

# ---- step 3: author PLAN-002, submit it, and confirm PPO-DEC-0004 ------------
cat > "$T/plan2-body.md" <<'NOTE'
# PLAN-002: Clip epsilon ablation

## 1. Question

Does an epsilon sweep (several clip ranges) or a KL-penalty variant keep the
clipped objective inside the trust region with less tuning on the same toy task?

## 2. Scope and non-goals

In scope: one toy task, an epsilon sweep and the KL-penalty variant as two arms.
Non-goals: no new second-order solver, no real training run, and no claim beyond
the toy setting.

## 3. What to test

The user chose the epsilon sweep (`eps3`, DSN-0002). The sweep runs three clip
ranges on the same seeds and update budget as the baseline; the KL-penalty
variant remains the alternative.

## 4. How to read the results

The readout compares mean return and mean KL against the trust-region target and
reports where each arm crosses it.

## 5. Alternatives and prior evidence

The baseline readout is RES-PLAN-001. The literature notes in DOC-0003 cover the
KL-penalty variant; DSN-0002 records the user's choice of the epsilon sweep.
NOTE
expnote methodology doc edit PLAN-002 --from "$T/plan2-body.md" \
  --expected-sha256 "$(sha PLAN-002)" \
  --note "Record the chosen eps3 arm" \
  --agent reader --project ppo --apply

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

# ---- step 4: EXEC stage, confirm the rules, freeze, register and bind runs ---
expnote new exec --plan PLAN-002 --stage S1 --title "Clip epsilon ablation" \
  --project ppo --apply
cat > "$T/exec-body.md" <<'NOTE'
# Execution plan: PLAN-002 Clip epsilon ablation

Plan: [[PLAN-002--Clip epsilon ablation]].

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
NOTE
expnote methodology doc edit PLAN-002-S1 --from "$T/exec-body.md" \
  --expected-sha256 "$(sha PLAN-002-S1)" \
  --note "Author the S1 rules summary" \
  --agent reader --project ppo --apply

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

# Register the two synthetic runs in the ppo-runs workspace under a Runs topic
# (not the Methodology discussion topic).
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

# ---- step 5: EV (publish, register, label), stage done, RES (publish, review) -
expnote new ev --plan PLAN-002 --exec PLAN-002-S1 --title "Epsilon sweep readout" \
  --project ppo --apply
cat > "$IMAGES/eps3-kl.svg" <<'SVG'
<svg xmlns="http://www.w3.org/2000/svg" width="420" height="200" viewBox="0 0 420 200">
  <rect width="420" height="200" fill="#ffffff"/>
  <text x="16" y="28" font-family="sans-serif" font-size="14">Synthetic epsilon sweep: mean KL by clip range</text>
  <rect x="60" y="120" width="60" height="40" fill="#4c72b0"/>
  <rect x="170" y="110" width="60" height="50" fill="#dd8452"/>
  <rect x="280" y="100" width="60" height="60" fill="#55a868"/>
  <text x="70" y="180" font-family="sans-serif" font-size="12">0.1</text>
  <text x="180" y="180" font-family="sans-serif" font-size="12">0.2</text>
  <text x="290" y="180" font-family="sans-serif" font-size="12">0.3</text>
</svg>
SVG
cat > "$EVIDENCE/eps3.json" <<'JSON'
{"mean_return": [3.74, 3.70], "mean_kl": [0.009, 0.013]}
JSON
cat > "$T/ev.md" <<'NOTE'
---
schema: 3
type: evidence
created: "2026-12-19"
plan: "[[PLAN-002--Clip epsilon ablation]]"
exec_plan: "[[exec--PLAN-002 Clip epsilon ablation]]"
question: "Does the epsilon sweep keep the clipped objective inside the trust region with less tuning?"
figures: ["eps3-kl.svg"]
runs: ["t2p-eps3-s1", "t2p-eps3-s2"]
appendix: "[[appendix--EV--PLAN-002 Epsilon sweep readout]]"
---
# EV--PLAN-002 Epsilon sweep readout

Numbers, run identity and provenance: see the appendix [[appendix--EV--PLAN-002 Epsilon sweep readout]].

## Figures

![[eps3-kl.svg]]

**Synthetic data.** Two synthetic runs with clip range 0.1; the bars are
illustrative, not training output.

## Endpoint table

| Arm | Final mean return | Mean KL |
|---|---|---|
| eps3 seed 1 | 3.74 | 0.009 |
| eps3 seed 2 | 3.70 | 0.013 |

## Figure labels

| Arm | Reading |
|---|---|
| eps3 seed 1 |  |
| eps3 seed 2 |  |

## Observation

Synthetic epsilon sweep with clip range 0.1. Both seeds report mean KL below
the trust-region target of 0.015 while mean return stays close to the baseline.
NOTE
EV="EV--PLAN-002 Epsilon sweep readout"
expnote ev publish "$EV" --from-file "$T/ev.md" \
  --expected-sha256 "$(sha "$EV")" --project ppo --apply

cat > "$T/appendix.md" <<'NOTE'
---
schema: 3
type: evidence-appendix
created: "2026-12-19"
parent: "[[EV--PLAN-002 Epsilon sweep readout]]"
plan: "[[PLAN-002--Clip epsilon ablation]]"
runs: ["t2p-eps3-s1", "t2p-eps3-s2"]
expnote_snapshot: ""
generated_by: "agent:reader"
---
# appendix--EV--PLAN-002 Epsilon sweep readout

Evidence page: [[EV--PLAN-002 Epsilon sweep readout]].

## Run identity

| Run | Arm | Seed | Synthetic |
|---|---|---|---|
| t2p-eps3-s1 | eps3 | 1 | true |
| t2p-eps3-s2 | eps3 | 2 | true |

## Tables

| Arm | Final mean return | Mean KL |
|---|---|---|
| eps3 seed 1 | 3.74 | 0.009 |
| eps3 seed 2 | 3.70 | 0.013 |

## Checks

The two synthetic runs use clip range 0.1, the same toy task and seed set as
the PLAN-001 baseline. The figure lives in the project images directory as
`eps3-kl.svg`.
NOTE
APPENDIX="appendix--EV--PLAN-002 Epsilon sweep readout"
expnote ev publish "$APPENDIX" --from-file "$T/appendix.md" \
  --expected-sha256 "$(sha "$APPENDIX")" --project ppo --apply

cat > "$T/outputs.json" <<'JSON'
{"sweep": {"readout": "evidence/eps3.json"}}
JSON
expnote ev register "$EV" --exec PLAN-002-S1 \
  --from-file "$T/outputs.json" --project ppo --apply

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

# The stage can move to done once its evidence is registered and labelled.
expnote exec advance PLAN-002-S1 --to done --no-quiet --project ppo --apply

expnote new res --plan PLAN-002 --title "Epsilon sweep readout" \
  --project ppo --apply
cat > "$T/res.md" <<'NOTE'
---
schema: 3
type: result
id: "RES-PLAN-002"
plan: "[[PLAN-002--Clip epsilon ablation]]"
evidence: ["[[EV--PLAN-002 Epsilon sweep readout]]"]
decisions: []
created: "2026-12-19"
---
# RES--PLAN-002 Epsilon sweep readout

## 1. Question and summary

Does the epsilon sweep with one fixed clip range keep the clipped objective
inside the trust region with less tuning? On the synthetic toy task both seeds
report mean KL below the trust-region target while mean return stays close to
the baseline.

## 2. Pre-registered verdicts

The pre-registered prediction was that one of the two arms keeps the mean KL
below the trust-region target with a single setting. The eps3 sweep with one
clip range holds for both synthetic seeds: mean KL stays below the target for
both.

## 3. Exploratory analysis

Mean return stays inside the seed spread of the baseline toy task. The sweep was
not run on real training and no clip range beyond the chosen one is reported.

## 4. Scope and limits

The data is synthetic and covers one toy task and two seeds. The verdict is a
synthetic exercise only.

## 5. Deviations

No deviations from the frozen rules.
NOTE
expnote res publish RES-PLAN-002 --from-file "$T/res.md" \
  --expected-sha256 "$(sha "RES--PLAN-002 Epsilon sweep readout")" --project ppo --apply
expnote res submit RES-PLAN-002 --deviation-impact none --no-quiet \
  --project ppo --apply
expnote res review RES-PLAN-002 --verdict pass \
  --authorization "Pass the synthetic epsilon sweep readout; the pre-registered verdict holds." \
  --no-quiet --project ppo --apply

# ---- step 6: Finding, close PLAN-002, and the user-decided summary Analysis --
expnote methodology finding add --plan PLAN-002 \
  --statement "On the synthetic toy task, clip range 0.1 keeps mean KL below the 0.015 trust-region target for both seeds." \
  --grade toy \
  --source '{"kind":"plan-material","planPart":"result","target":"RES-PLAN-002"}' \
  --agent reader --project ppo --apply
# The close gate refuses while the Finding has no consequence link.
if expnote plan close PLAN-002 \
    --reason "Close after the confirmed epsilon sweep readout." \
    --authorization "Close PLAN-002; the synthetic readout is confirmed." \
    --project ppo --apply; then
  echo "expected the close gate to refuse an unresolved Finding" >&2
  exit 1
fi
expnote methodology link add FND-0005 supports DSN-0002 \
  --note "Supports keeping eps3 as the next arm." \
  --agent reader --project ppo --apply
expnote plan close PLAN-002 \
  --reason "Close after the confirmed epsilon sweep readout." \
  --authorization "Close PLAN-002; the synthetic readout is confirmed." \
  --no-quiet --project ppo --apply

expnote new analysis --title "Clip epsilon sweep synthesis" \
  --results RES-PLAN-001 --results RES-PLAN-002 --project ppo --apply
cat > "$T/analysis-body.md" <<'NOTE'
# Analysis: Clip epsilon sweep synthesis

## Question this analysis answers

Does the epsilon sweep change how the trust-region target should be read for the
next comparison?

## Results compared

| Result | Plan | Verdict/status |
|---|---|---|
| [[RES--PLAN-001 Two-arm readout]] | [[PLAN-001--TRPO vs PPO-clip baseline]] | confirmed |
| [[RES--PLAN-002 Epsilon sweep readout]] | [[PLAN-002--Clip epsilon ablation]] | confirmed |

## Synthesis

Both confirmed Results are synthetic toy readouts. RES-PLAN-001 kept PPO-clip
inside the TRPO seed spread with mean KL below the trust-region target.
RES-PLAN-002 repeated the check for the eps3 sweep with one clip range and again
kept mean KL below the target. Across the two cycles the trust-region target
reads as a stable pre-registered threshold, not a quantity that moved when the
arm changed.

## Consequences for methodology

The outcome supports keeping `DSN-0001` and `DSN-0002` decided and recording the
next-arm outcome on the Blueprint (revision 3). `RSK-0001` stays open: a fixed
clip range may still drift on longer runs, so the next cycle tests `QST-0003`.

## Open questions

Does a fixed clip range drift from the trust region on longer runs?
NOTE
expnote methodology doc edit "Analysis--Clip epsilon sweep synthesis" \
  --from "$T/analysis-body.md" \
  --expected-sha256 "$(sha "Analysis--Clip epsilon sweep synthesis")" \
  --note "Write the cross-Result synthesis" \
  --agent reader --project ppo --apply
expnote methodology doc show "Analysis--Clip epsilon sweep synthesis" \
  --project ppo --lines 1:24

# ---- step 7: review Decisions, Blueprint v3, next round and Question ----------
expnote methodology decision answer DSN-0001 --option clip \
  --quote "Keep the clipped surrogate as the update rule; the toy result supports it." \
  --agent reader --project ppo --apply
expnote methodology decision answer DSN-0002 --option eps3 \
  --quote "Keep eps3; the synthetic sweep stayed below the KL target." \
  --agent reader --project ppo --apply

expnote methodology blueprint export-template --out "$T/blueprint.yml" --project ppo
"$PYTHON" - "$T/blueprint.yml" <<'PY'
import sys
import yaml

path = sys.argv[1]
data = yaml.safe_load(open(path, encoding="utf-8"))
for step in data["steps"]:
    if step["key"] == "next-arm":
        step["title"] = "Choose and run the next arm"
        step["summary"] = (
            "Run the epsilon sweep over three clip ranges and check mean KL "
            "against the trust-region target; PLAN-002 confirmed the synthetic readout."
        )
        step["records"] = [
            {
                "id": "DSN-0002",
                "role": "settles",
                "note": "User chose eps3; PLAN-002 synthetic readout confirmed.",
            }
        ]
    if step["key"] == "klpen-variant":
        step["summary"] = (
            "Try the adaptive KL-penalty variant after the epsilon sweep readout."
        )
yaml.safe_dump(data, open(path, "w", encoding="utf-8"), sort_keys=False)
PY
expnote methodology blueprint propose "$T/blueprint.yml" --agent reader \
  --reason "Record the confirmed PLAN-002 epsilon sweep outcome on the next-arm step." \
  --project ppo --apply
expnote methodology blueprint approve --revision 3 \
  --quote "Approve Blueprint revision 3; record the confirmed epsilon sweep outcome." \
  --agent reader --project ppo --apply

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

expnote methodology trace DSN-0002 --project ppo
expnote methodology check --project ppo
expnote check --project ppo
