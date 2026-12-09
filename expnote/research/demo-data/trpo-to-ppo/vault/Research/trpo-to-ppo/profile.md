---
type: project-profile
schema: "3"
project_id: "ppo"
images:
  required_prefix: ""
  dir: "Attachments/trpo"
headings:
  rules: "Rules summary (needs confirmation)"
  labels: ["Figure labels", "User remarks"]
  observation: "Observation"
  decision_required: ["Decision", "Rationale"]
  decision_options: "Options"
  decision_consequences: "Consequences"
prose:
  number_allow_regexes: ["\\b0\\.2\\b", "\\bS\\d+\\b"]
decisions:
  id_prefix: "PPO-DEC"
  strict_from: "1"
  layers: ["research", "engineering"]
  options_warn_layers: ["research"]
paths:
  deviation_register: "ops/deviations.md"
  decision_export: "ops/decisions.jsonl"
  todo_export: "ops/todos.jsonl"
runs:
  id_regex: '^t2p-[a-z0-9-]+$'
scan:
  skip_dirs: []
  template_dirs: ["templates"]
  archive_dir_names: ["archive"]
  ignore_globs: []
templates:
  doc_markers: ["<!-- template-doc:start -->", "<!-- template-doc:end -->"]
labels:
  value_columns: ["1"]
  remark_prefix: "Remark"
deviation:
  id_regex: 'D-\d+'
  columns:
    id: "ID"
    date: "Date"
    experiment: "Experiment"
    content: "Deviation"
    impact: "Impact on validity"
    disposition: "Disposition"
    cards: "Related notes"
    status: "Status"
    found: "Found at"
  found_values: ["before data", "after data", "not applicable"]
  closed_marker: "closed"
ids:
  plan_regex: '^[A-Za-z][A-Za-z0-9]*-[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*$'
  exec_regex: '^[A-Za-z][A-Za-z0-9]*-[A-Za-z0-9]+-S\d+$'
  res_prefix: "RES-"
names:
  plan: "{id}--{title}"
  exec: "exec--{pid} {title}"
  ev: "EV--{pid} {title}"
  appendix: "appendix--{stem}"
  res: "RES--{pid} {title}"
folders:
  plan: "plans"
  exec: "ops"
  ev: "evidence"
  appendix: "ops"
  res: "results"
---
# TRPO to PPO: expnote profile

Project conventions for the expnote research layer: the frontmatter is the configuration, and the tool reads this note but never rewrites it. Edit it here (or with your own editor) when the project's conventions change.
