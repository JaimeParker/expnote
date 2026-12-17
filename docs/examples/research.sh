# start project
demo_dir=$(mktemp -d)
export EXPNOTE_CONFIG_HOME="$demo_dir/config"
export EXPNOTE_DATA_HOME="$demo_dir/data"

vault="$demo_dir/research-vault"
project_dir="$vault/Research/warmup"
images="$vault/Attachments/warmup"
mkdir -p "$project_dir" "$images"

expnote init --workspace warmup-runs
expnote project init --id warmup --name "Warmup study" \
  --vault-root "$vault" \
  --project-dir "$project_dir" --images-dir "$images" \
  --profile-note "$project_dir/expnote-profile.md" --workspace warmup-runs --apply
expnote check
# end project

# start discussion
# The methodology records and the documents themselves live in SQLite:
# publishing (`doc new`) stores the document text in SQLite (`doc_texts`)
# and creates no Markdown file for the document. A readable Markdown file
# exists only after you explicitly run `doc export`.
expnote methodology topic new 20261207_warmup-method --title "Warmup methodology" --apply

# Placeholders for the user's own words. This walkthrough is synthetic: in a real
# study the user types these sentences (in the Web UI, or in a terminal dialog
# you show) and you record them verbatim. Never put words in the user's mouth.
answer_words='Use the peak over the first five steps.'
approve_words='Go ahead with the peak comparison.'
label_words='Those are the values I read off the figure.'
review_words='The readout is what I asked for; pass it.'
close_words='Close it, the readout is settled.'

cat > "$demo_dir/readout.md" <<'NOTE'
# Warmup readout plan

- Model: example-agent
- Dispatcher: tutorial
- Date: 2026-12-02
- Status: draft

Compare the peak loss over the first five steps of each trace. The arm with
the lower peak wins; equal peaks are a tie.
NOTE
expnote methodology doc new --from "$demo_dir/readout.md" --kind report \
  --slug readout --title "Warmup readout plan" \
  --topic 20261207_warmup-method --agent example-agent --apply
expnote methodology doc show DOC-0001 --lines 1:8
# Publishing stored the document text in SQLite and created no Markdown
# file for it; `doc export` is the explicit command that writes a file.
expnote methodology doc export DOC-0001 --apply

# A Decision is one design point the user decides. A Question stays open until
# a Finding answers it, and it is what a plan can be linked to.
expnote methodology decision new --title "Readout rule" \
  --question "Which value decides the demonstration?" \
  --option peak='The peak over the first five steps' \
  --option final='The value at the last step' --recommend peak \
  --topic 20261207_warmup-method --agent example-agent --apply
expnote methodology decision answer DSN-0001 --option peak \
  --quote "$answer_words" --agent example-agent --apply
expnote methodology question new \
  --text "Does linear warmup reduce the early loss peak?" \
  --raised-in DOC-0001 --agent example-agent --apply

# An agent only proposes a Ruling, a working agreement or a term: it is in force
# only after the user approves that exact text.
cat > "$demo_dir/ruling.md" <<'NOTE'
Compare the two arms on the peak synthetic loss over steps 1–5; equal peaks are a tie, not a win.
NOTE
expnote methodology ruling propose --set evaluation --title "Readout rule" \
  --text-file "$demo_dir/ruling.md" --topic 20261207_warmup-method \
  --reason "Restates the answered Decision as a project principle." \
  --agent example-agent --apply
expnote methodology agreement propose \
  --text "Call the synthetic loss values synthetic in every readout." \
  --note "From the demonstration's scope note." --agent example-agent --apply
expnote methodology risk add \
  --statement "The synthetic traces hide real training noise." \
  --fallback "Repeat the comparison on a recorded run before relying on it." \
  --agent example-agent --apply

expnote methodology status
expnote methodology decisions
expnote methodology questions

# The export bundle is written outside the vault, and a round close writes it.
expnote methodology export-dir --set "$demo_dir/methodology-export" --apply
expnote methodology round close \
  --note "Readout rule settled for the demonstration." \
  --quote "$close_words" --topic 20261207_warmup-method \
  --agent example-agent --apply
# end discussion

# start plan
# Exit status 4 indicates a pending write.
expnote new plan --id PLAN-001 --title "Warmup study" || test "$?" -eq 4
expnote new plan --id PLAN-001 --title "Warmup study" --apply

# Keep the generated frontmatter and replace the empty section headings.
plan="$project_dir/plans/PLAN-001--Warmup study.md"
awk '1; /^---$/ && ++delimiters == 2 { exit }' "$plan" > "$demo_dir/frontmatter"
{
  cat "$demo_dir/frontmatter"
  cat <<'NOTE'
# PLAN-001: Warmup study

## 1. Question

Does linear warmup reduce early loss spikes?

## 2. Scope and non-goals

One demonstration with two synthetic loss traces.

## 3. What to test

Compare an arm with no warmup and an arm with linear warmup.

## 4. How to read the results

Compare peak loss over the first five steps. The arm with the lower peak
wins this demonstration. Equal peaks count as a tie.
NOTE
} > "$plan"

# A non-exempt plan needs a link to what it tests (a Decision or a Question)
# before it can be approved; the link also records the agent's prediction.
expnote methodology plan link PLAN-001 --tests QST-0001 \
  --prediction "The linear-warmup arm has the lower peak loss over steps 1-5." \
  --agent example-agent --apply

expnote decision new --title "Approve the warmup study" --layer research \
  --decided "Compare peak loss across the two arms." \
  --reason "The question has a defined comparison and a fixed readout." \
  --options "A schedule sweep would answer a broader question." \
  --plans PLAN-001 --apply
expnote next --owner user
# end plan

# start execution
# The user approves that decision in the Research UI. On the command line the
# same act needs the user's own words; the quote here is the placeholder above.
expnote decision set WARMUP-DEC-0001 --status confirmed \
  --authorization "$approve_words" --apply
expnote plan advance PLAN-001 --to approved --decision WARMUP-DEC-0001 --no-quiet --apply
expnote new exec --plan PLAN-001 --stage S1 --title "Compare traces" --apply

execution="$project_dir/ops/exec--PLAN-001 Compare traces.md"
awk '1; /^---$/ && ++delimiters == 2 { exit }' "$execution" > "$demo_dir/frontmatter"
{
  cat "$demo_dir/frontmatter"
  cat <<'NOTE'
# Execution plan: Compare traces

## 1. Stages

Compare two five-step synthetic loss traces.

## 2. Materials and commands

Generate the fixed traces with Python and plot both on the same axes.

## Rules summary (needs confirmation)

Use the peak over steps 1–5 for each arm. The arm with the lower peak wins.
Equal peaks count as a tie. This restates the approved plan.

## 3. Risks and resources

Synthetic loss values demonstrate the workflow. A real study would
use a training protocol, recorded seeds, and measured loss values.
NOTE
} > "$execution"

expnote exec freeze PLAN-001-S1 --self-approve --no-new-rules --no-quiet --apply
expnote plan advance PLAN-001 --to running --no-quiet --apply
expnote exec advance PLAN-001-S1 --to running --no-quiet --apply
# end execution

# start runs
expnote collection add --workspace warmup-runs --collection-id warmup --title "Warmup study"
expnote topic add "Peak loss" --workspace warmup-runs --collection-id warmup

expnote run add --workspace warmup-runs --collection-id warmup --topic "Peak loss" \
  --run-id warm0001 --purpose "Demonstrate the no-warmup arm" --status finished \
  --result "Peak synthetic loss 1.20 over steps 1–5" --meta arm=none
expnote run add --workspace warmup-runs --collection-id warmup --topic "Peak loss" \
  --run-id warm0002 --purpose "Demonstrate the linear-warmup arm" --status finished \
  --result "Peak synthetic loss 0.67 over steps 1–5" --meta arm=linear

MPLBACKEND=Agg python - "$images/warmup-loss.png" <<'PY'
import sys

import matplotlib.pyplot as plt

steps = range(1, 6)
plt.plot(steps, [0.8, 1.2, 0.6, 0.4, 0.25], marker="o", label="No warmup")
plt.plot(steps, [0.67, 0.58, 0.49, 0.36, 0.25], marker="o", label="Linear warmup")
plt.title("Synthetic training traces")
plt.xticks(steps)
plt.xlabel("Step")
plt.ylabel("Loss")
plt.legend()
plt.tight_layout()
plt.savefig(sys.argv[1])
PY
# end runs

# start evidence
expnote new ev --plan PLAN-001 --exec PLAN-001-S1 --title "Peak loss" --apply
evidence="$project_dir/evidence/EV--PLAN-001 Peak loss.md"
appendix="$project_dir/ops/appendix--EV--PLAN-001 Peak loss.md"
today=$(date +%F)

cat > "$evidence" <<NOTE
---
schema: 3
type: evidence
created: "$today"
plan: "[[PLAN-001--Warmup study]]"
exec_plan: "[[exec--PLAN-001 Compare traces]]"
question: "Does linear warmup reduce early loss spikes?"
status: rendered
figures: ["warmup-loss.png"]
runs: ["warm0001", "warm0002"]
appendix: "[[appendix--EV--PLAN-001 Peak loss]]"
---
# Peak loss

Run identity and provenance: [[appendix--EV--PLAN-001 Peak loss]].

## Figures

![[warmup-loss.png]]

## Endpoint table

| Arm | Peak synthetic loss over steps 1–5 |
|---|---:|
| No warmup | 1.20 |
| Linear warmup | 0.67 |

## Figure labels

| Arm | Value |
|---|---|
| No warmup | |
| Linear warmup | |

## Observation

Both traces end at 0.25. The pre-registered comparison uses their peaks.
NOTE

cat > "$appendix" <<NOTE
---
schema: 3
type: evidence-appendix
created: "$today"
parent: "[[EV--PLAN-001 Peak loss]]"
plan: "[[PLAN-001--Warmup study]]"
runs: ["warm0001", "warm0002"]
---
# Peak loss appendix

Evidence page: [[EV--PLAN-001 Peak loss]].

## Run identity

warm0001 is the no-warmup arm. warm0002 is the linear-warmup arm.

## Tables

| Arm | Peak synthetic loss over steps 1–5 |
|---|---:|
| No warmup | 1.20 |
| Linear warmup | 0.67 |

| Arm | Synthetic losses at steps 1–5 |
|---|---|
| No warmup | 0.80, 1.20, 0.60, 0.40, 0.25 |
| Linear warmup | 0.67, 0.58, 0.49, 0.36, 0.25 |

## Checks

Both traces have five steps. The table and figure use the same values.
NOTE

# The label table is the user's. On the command line the same act as
# Save and mark labelled in the Research UI needs the user's own words.
ev="EV--PLAN-001 Peak loss"
expnote ev label set "$ev" --row "No warmup" --value Value=1.20 \
  --authorization "$label_words" --no-quiet --apply
expnote ev label set "$ev" --row "Linear warmup" --value Value=0.67 \
  --authorization "$label_words" --no-quiet --apply
expnote ev label commit "$ev" --authorization "$label_words" --no-quiet --apply

expnote next --owner user
# end evidence

# start result
expnote new res --plan PLAN-001 --title "Warmup readout" --apply
result="$project_dir/results/RES--PLAN-001 Warmup readout.md"

cat > "$result" <<NOTE
---
schema: 3
type: result
id: "RES-PLAN-001"
plan: "[[PLAN-001--Warmup study]]"
status: draft
evidence: ["[[EV--PLAN-001 Peak loss]]"]
decisions: []
reviewed_by: ""
created: "$today"
---
# Warmup readout

## 1. Question and summary

Does linear warmup reduce early loss spikes?

## 2. Pre-registered verdicts

The linear-warmup arm has the lower peak in [[EV--PLAN-001 Peak loss]]
and wins by the rule in [[exec--PLAN-001 Compare traces]].

## 3. Exploratory analysis

Both traces end at the same value.

## 4. Scope and limits

The verdict covers these two synthetic traces.

## 5. Deviations

The demonstration followed the frozen comparison.
NOTE

expnote res submit RES-PLAN-001 --deviation-impact none --no-quiet --apply
# Passing the review is the user's act. It also writes the review marks on the
# records the plan tests (`methodology review --sync --apply` repairs them after a crash).
expnote res review RES-PLAN-001 --verdict pass \
  --authorization "$review_words" --no-quiet --apply

# A Finding cites the plan's result analysis, and is linked to what it answers.
expnote methodology finding add --plan PLAN-001 \
  --statement "Linear warmup lowered the peak synthetic loss in this demonstration (1.20 to 0.67)." \
  --grade toy \
  --source '{"kind":"plan-material","planPart":"result","target":"RES-PLAN-001"}' \
  --supports QST-0001 --agent example-agent --apply
expnote methodology finding add --plan PLAN-001 \
  --statement "Both traces end at the same loss, so warmup changes the path, not the endpoint." \
  --grade toy \
  --source '{"kind":"plan-material","planPart":"result","target":"RES-PLAN-001"}' \
  --agent example-agent --apply
# A Finding that changes no decision is marked with a reason instead of a link.
expnote methodology finding no-consequence FND-0002 \
  --reason "The shared endpoint is outside the pre-registered comparison." \
  --agent example-agent --apply

expnote methodology question answer QST-0001 \
  --answer "Yes, in this demonstration: the linear-warmup arm had the lower peak." \
  --finding FND-0001 --agent example-agent --apply

expnote next --owner user
# end result

# start close
# Before a Finding exists, closing fails with LOOP.NO_FINDING (exit 5); a Finding
# left unlinked fails with LOOP.FINDING_UNRESOLVED and names the Findings.
# `plan close --force` skips the lifecycle gates, never this close gate.
expnote plan advance PLAN-001 --to read-out --no-quiet --apply
# `plan advance PLAN-001 --to closed` runs the same close gate as `plan close`.
expnote plan advance PLAN-001 --to confirmed --no-quiet --apply
# The close gate needs a recorded Finding and no unresolved one.
expnote plan close PLAN-001 --reason "Close after the confirmed readout." \
  --authorization "$close_words" --apply

expnote methodology export --apply
expnote methodology check
expnote check
# end close
