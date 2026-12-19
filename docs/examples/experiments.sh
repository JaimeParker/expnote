#!/usr/bin/env bash
set -euo pipefail

# Run from a checkout; all state stays in a fresh temporary home.
repo_root=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
demo_dir=$(mktemp -d)
trap 'rm -rf "$demo_dir"' EXIT

export EXPNOTE_CONFIG_HOME="$demo_dir/config"
export EXPNOTE_DATA_HOME="$demo_dir/data"
export PYTHONPATH="$repo_root${PYTHONPATH:+:$PYTHONPATH}"

expnote() {
  python -m expnote.cli "$@"
}

# start workspace
expnote init --workspace training-demo
expnote collection add --workspace training-demo --collection-id control \
  --title "Control experiments"
expnote topic add "Pendulum reproduction" --workspace training-demo \
  --collection-id control --summary "SAC and PPO on one protocol"
# end workspace

# start runs
expnote run add --workspace training-demo --collection-id control \
  --topic "Pendulum reproduction" --run-id sac00001 \
  --purpose "Check whether SAC reaches the target on Pendulum-v1" \
  --relation "Baseline for the PPO run" --status running \
  --meta arm=sac --meta env_id=Pendulum-v1 --meta seed=1

expnote run add --workspace training-demo --collection-id control \
  --topic "Pendulum reproduction" --run-id ppo00001 \
  --purpose "Evaluate PPO on Pendulum-v1 with the same protocol" \
  --relation "Compare with [[sac00001]]" --status running \
  --meta arm=ppo --meta env_id=Pendulum-v1 --meta seed=1

expnote run update sac00001 --workspace training-demo --status finished \
  --result "Mean return -168 over 10 evaluation episodes" \
  --append-analysis "Same evaluation setup for PPO."

expnote run update ppo00001 --workspace training-demo --status finished \
  --result "Mean return -202 over 10 evaluation episodes" \
  --append-analysis "Same evaluation setup as SAC."
# end runs

# start analysis
cat > "$demo_dir/body.md" <<'NOTE'
# SAC vs PPO control readout

Both arms share the task and evaluation protocol. Curves are synthetic.

## Return curve

{{ chart:returns }}

## Mean KL

{{ chart:kl }}
NOTE

expnote doc add --workspace training-demo --doc-id control-analysis \
  --collection-id control --title "SAC vs PPO control readout" \
  --run-id sac00001 --run-id ppo00001 \
  --body-file "$demo_dir/body.md"

workspace_dir=$(expnote workspace list --json \
  | python -c 'import json,sys; print(next(w["workspace_dir"] for w in json.load(sys.stdin) if w["name"] == "training-demo"))')
assets="$workspace_dir/doc-assets/control-analysis"
mkdir -p "$assets"
printf 'step,sac,ppo\n0,0.00,0.00\n10000,0.35,0.30\n20000,0.92,0.95\n' > "$assets/returns.csv"
printf 'step,sac,ppo\n0,0.0000,0.0000\n10000,0.0120,0.0100\n20000,0.0070,0.0115\n' > "$assets/kl.csv"
cat > "$assets/charts.json" <<'JSON'
[
  {"id": "returns", "title": "Synthetic data: episode return (SAC vs PPO)",
   "type": "series", "source": "returns.csv", "x": "step",
   "y": ["sac", "ppo"]},
  {"id": "kl", "title": "Synthetic data: mean KL (SAC vs PPO)",
   "type": "series", "source": "kl.csv", "x": "step",
   "y": ["sac", "ppo"]}
]
JSON
# end analysis

# start benchmark
expnote benchmark add --workspace training-demo \
  --benchmark-id control-suite --title "Control reproduction" \
  --summary "Two tasks, two algorithms, two linked cells"
expnote benchmark task add control-suite --workspace training-demo --title Pendulum-v1
expnote benchmark task add control-suite --workspace training-demo --title MountainCarContinuous-v0
expnote benchmark algo add control-suite --workspace training-demo --title SAC
expnote benchmark algo add control-suite --workspace training-demo --title PPO

expnote benchmark link control-suite sac00001 --workspace training-demo \
  --task Pendulum-v1 --algo SAC
expnote benchmark link control-suite ppo00001 --workspace training-demo \
  --task Pendulum-v1 --algo PPO
expnote benchmark matrix control-suite --workspace training-demo
# end benchmark

# start query
expnote run query --workspace training-demo --status finished \
  --where "metadata.env_id = 'Pendulum-v1'" --json
expnote run diff sac00001 ppo00001 --workspace training-demo
expnote run stats --workspace training-demo
expnote validate --workspace training-demo
# end query

# start sample
expnote demo init
expnote validate --workspace ppo-runs
expnote benchmark matrix trpo-vs-ppo --workspace ppo-runs
# end sample
