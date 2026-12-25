# Run templates and the shared component registry — contract

> MOC was renamed to Collection (see the [upgrade note](../guides/collection-rename.md)).

- **Status**: Implementation contract, `v1` (Phase 0 of the plan in §13).
- **Scope**: the run record (`expnote/*.py`) and the Runs Web UI (`expnote/research/static/runs/`).
- **Audience**: the agents implementing the lanes in §13. Follow this page literally.
  Where it says **must**, a deviation needs an amendment to this page first.
- **Inputs**: two research reports (architecture, robotics). Their conclusions are folded in; they are not repeated.
- **Examples are tested.** The `json template=<id>` blocks below are parsed and
  loaded by the product validator and resolver in `tests/test_run_templates_resolve.py`
  and `tests/test_run_templates_schema.py`; keep them valid when editing.

Run data stays synthetic in every example and test (fixture project id `mockid`).

---

## 1. Decisions (final, from the user)

| # | Decision |
|---|---|
| D1 | A template attaches **per topic**: `topics.template`, nullable. `NULL`/`''` means `ml-rl`. Existing workspaces behave exactly as today. |
| D2 | The base "class" is today's run record: Purpose, Relation, Result, Analysis, Metadata, status. A template is declarative JSON with `extends`. It adds typed fields (flat keys in `metadata_json`), hides or relabels fields (labels only), chooses list columns, maps sections to components, and may declare statuses. DB, CLI and projection keys are never renamed. |
| D3 | Resolution is **project (workspace) > user (`config_home()`) > built-in**, read at call time, like `themes.py`. |
| D4 | Robotics = one abstract `robotics` section library + three presets. The presets share platform, software, setup, media, safety, data. Success rate is stored as `k/n` with a CI computed at render time. Control metrics are stored with their definitions. |
| D5 | A **versioned rig record** (rig id + revision) is shared; runs reference id + revision. |
| D6 | Large data (video, bag/MCAP, logs) is **referenced by path + hash, never copied**. A confined same-origin route serves registered image/video/PDF artifacts with HTTP Range. Remote URLs are links only. No CSP relaxation. |
| D7 | The registry used by built-ins is the public extension API (Python side, JS side, declarative specs, opt-in user JS later). |
| D8 | Statuses: a template may declare them with tones; free text remains valid. |
| D9 | Benchmark matrix stays; its row/column labels come from the template. |
| D10 | Vault Markdown projection is unchanged for `ml-rl`. Other templates may add sections but never break `expnote:` markers or the Analysis round-trip. |

Decisions made while writing this page (confirm or amend — see §14): flat dotted metadata keys (not nested objects); template ids `robotics`, `robotics-policy-eval`, `robotics-control-tuning`, `robotics-field-trial`; Wilson as the default CI; `SCHEMA_VERSION` stays `6`.

---

## 2. Storage

### 2.1 Run data: flat, namespaced keys in `metadata_json`

`run query --where "metadata.x = …"` compiles to `json_extract(runs.metadata_json, '$."x"')`
(`cli.py` `_RUN_QUERY_FIELDS` area). The key is **quoted**, so a flat key containing dots works
and a nested object does not. Therefore:

- Template fields are **flat top-level keys** whose name is `<namespace>.<name>`, for example
  `robotics.git_commit`. Structured values (tables, kv blocks) are JSON values under that one key.
- `ml-rl` has no namespace (its keys are the legacy `seed`, `algo`, `env_id`, `wandb_url`, `tensorboard_dir`, `total_steps`).
- Key grammar: `^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*$`. Names equal to a base field (`purpose`, `relation`, `result`, `analysis`, `status`, `id`) are forbidden.
- Types **validate and format; they never rewrite stored values.** `--meta seed=1` still stores the string `"1"`.
- Writes go through the existing `--meta k=v`, `--meta-json k=<json>`, `--metadata-json`, `--unset-meta`. Typed values need `--meta-json`.

### 2.2 DDL (all of it lands in `db.py`, lane A, in the skeleton step)

`migrate()` stays idempotent (`CREATE TABLE IF NOT EXISTS` + `_add_column_if_missing`). `SCHEMA_VERSION` stays **6**
(changing it would alter `init --json`).

```sql
-- additive columns
ALTER TABLE topics    ADD COLUMN template      TEXT;                          -- NULL => ml-rl
ALTER TABLE artifacts ADD COLUMN sha256        TEXT;                          -- lowercase hex, NULL = not recorded
ALTER TABLE artifacts ADD COLUMN size_bytes    INTEGER;                       -- bytes at record time
ALTER TABLE artifacts ADD COLUMN metadata_json TEXT NOT NULL DEFAULT '{}';    -- label, camera, t_start, t_end, ...

-- rigs: the shared, versioned setup record
CREATE TABLE IF NOT EXISTS rigs (
    id          TEXT PRIMARY KEY,                 -- user slug, ^[a-z0-9][a-z0-9._-]{0,63}$
    title       TEXT NOT NULL,
    summary     TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    deleted_at  TEXT
);
CREATE TABLE IF NOT EXISTS rig_revisions (
    id           TEXT PRIMARY KEY,                -- rigrev_<12 hex>
    rig_id       TEXT NOT NULL REFERENCES rigs(id),
    rev          INTEGER NOT NULL,                -- 1, 2, 3 ...; monotonic; never reused
    content_json TEXT NOT NULL,                   -- canonical JSON object (see 5.1)
    content_hash TEXT NOT NULL,                   -- "sha256:" + hex of content_json (UTF-8)
    note         TEXT NOT NULL DEFAULT '',        -- why this revision (recalibration, new gripper ...)
    created_at   TEXT NOT NULL,
    UNIQUE(rig_id, rev)
);
```

**Omit-when-empty rule** (keeps every pinned `--json` byte-identical): `row_to_dict` output of a
`topics` row has a `template` key only when it is non-NULL; an `artifacts` row has `sha256` /
`size_bytes` only when non-NULL and `metadata` only when it is not `{}`. The web layer adds
`template_id` instead (§7). The `artifacts.metadata_json` column maps to the key `metadata` through the existing `row_to_dict` conversion.

---

## 3. Template document (schema v1)

### 3.1 Shape

```text
kind            "expnote-run-template"                      required
schema_version  1                                           required
id              ^[a-z][a-z0-9_-]{0,47}$  == file stem       required
version         integer >= 1 (bump when content changes)    required
label           Label                                       required
description     Label                                       optional
extends         template id | null                          default null
abstract        bool: only usable through extends           default false
preset          string tag, informational (e.g. "policy_eval")
namespace       metadata key prefix for this template's own fields | null
validation      "warn" | "off"                              default "warn"
labels          { base-field: Label }  relabel purpose|relation|result|analysis|metadata|status
hide            [base-field]           hide from view/edit/list (data stays)
statuses        [ {id, label?, tone?} ] | null              null = legacy (running|finished|failed + free text)
fields          [FieldDef]
list            { columns: [ColumnDef] }
sections        [SectionDef]
benchmark       { row_label: Label, col_label: Label } | null
projection      { moc_columns?: [...], extra_sections?: [...] }   (implemented in Phase 2)
rig             { fields: [FieldDef] }   what a rig record of this domain holds (§5)
x-*             anything; reserved for third parties, ignored by core
```

Unknown top-level keys (not `x-*`) are **rejected** at load, like `themes.normalize_tokens`. These keys are reserved and must be absent or `null` in v1: `compare`, `adapters`, `field_types`.

**Label** is one of: a literal string; `"@runs.run.purpose"` (a catalog key, resolved with `t()`); `["English", "中文"]` (shorthand);
`{"en": …, "zh": …, "mixed": …}`. Resolution for language `L`: object → `obj[L]`, else (`L == "mixed"`) `obj.mixed ?? obj.en`, else `obj.en`, else the first value.
Array → `[0]` for `en`/`mixed`, `[1] ?? [0]` for `zh`. Built-in templates use inline arrays for template-specific words (no catalog churn) and `@keys` only for the base fields.

**FieldDef**

```text
key       flat metadata key (grammar in 2.1); must start with "<namespace>." when the template has a namespace
type      a field type id (§4)
label     Label
help      Label, optional
unit      string, optional (display; qty/number types)
values    enum: [string | {id, label}]
item      list: the item type id
columns   table | kv: [ {key, type, label, unit?, values?} ]
required  bool, default false. Missing required key => warning (never an error) on run add/update/validate
requires  [key]: if this key is present, those keys should be too (warning otherwise)
```

**ColumnDef** (run list): `{id, source, label, col, render}`. `source` is one of `id`, `status`, `purpose`, `relation`, `result`, `started_at`, `updated_at`, `topic`, `metadata:<flat key>`.
`col` is the table-component hint `id|fit|num|text`. `render` is `run-link`, `status`, `math-text` (use the server `*_html`), `text`, or a field type id. `id` becomes `data-cell`.

**SectionDef**

```text
id         unique within the template; ^[a-z][a-z0-9_-]*$
component  a registry id (§9)
v          optional required component version; mismatch => "unavailable" placeholder
title      Label | null
region     "main" (inside .run-sections, default) | "after"
dom_id     optional DOM id of the <section> (ml-rl keeps "wandb-panel", "tensorboard-panel")
when       predicate (below), default always
editable   bool: this base text field appears in the edit form
edit       { rows: int }
options    component options (validated against the component's `accepts`)
use        child templates only: id of a parent section to inherit (see 3.2)
```

**Predicate** (`when`): `{"present": key}`, `{"absent": key}`, `{"equals": [key, value]}`, `{"any": [p…]}`, `{"all": [p…]}`. `key` is a base field or a flat metadata key.

### 3.2 `extends` merge rules

Resolved with the child's own layer or lower layers only (a built-in never extends a user template). Depth ≤ 8; a cycle is a load error for that template only.

| Key | Rule |
|---|---|
| scalars (`label`, `description`, `namespace`, `validation`, `preset`, `version`) | child replaces |
| `abstract` | never inherited |
| `labels` | merged by base-field key |
| `hide` | union |
| `statuses`, `list.columns`, `benchmark`, `projection` | child replaces when present |
| `fields` | merged by `key`: same key => child props override; new keys appended; order = parent then new |
| `sections` | the child list **replaces** the parent's. An entry with `"use": "<parent section id>"` is that parent section with the entry's other props shallow-merged over it (`options` merged one level). Parent sections not mentioned are dropped. |
| `rig.fields` | merged by `key` |

This is how a library + presets work: `robotics` (abstract) declares every field and a section library; each preset lists the sections it shows, in order, with `use`.

### 3.3 Resolution and files

| Layer | Directory | Precedence |
|---|---|---|
| project | `<workspace_dir>/run-templates/<id>.json` | 1 (wins) |
| user | `config_home()/run-templates/<id>.json` | 2 |
| built-in | package `expnote/run_templates/data/<id>.json` | 3 |

Rules: read at **call time**, no module cache (so `RealHomeUnderTest` holds and edits show up at once). A broken file never raises: it is listed under `errors` (§7.1) and
skipped; resolution falls to the next layer. A topic whose template id cannot be resolved renders as `ml-rl` and the API says so (`template_error`). A user or project file may shadow a built-in id (the API reports `shadows`).
Safe default: no template is ever executable code. Templates are data, so a packed workspace may carry `run-templates/` safely (JS components are different, §9.6).

### 3.4 Built-in templates

`ml-rl` reproduces today's page, list and statuses exactly. The `json template=…` blocks are normative.

```json template=ml-rl
{
  "kind": "expnote-run-template",
  "schema_version": 1,
  "id": "ml-rl",
  "version": 1,
  "label": ["ML / RL training", "ML / RL 训练"],
  "extends": null,
  "namespace": null,
  "validation": "off",
  "statuses": null,
  "fields": [
    {"key": "algo", "type": "scalar", "label": "algo"},
    {"key": "env_id", "type": "scalar", "label": "env_id"},
    {"key": "seed", "type": "scalar", "label": "seed"},
    {"key": "total_steps", "type": "scalar", "label": "total_steps"},
    {"key": "wandb_url", "type": "scalar", "label": "wandb_url"},
    {"key": "tensorboard_dir", "type": "scalar", "label": "tensorboard_dir"}
  ],
  "list": {"columns": [
    {"id": "run", "source": "id", "label": "@runs.table.run", "col": "id", "render": "run-link"},
    {"id": "status", "source": "status", "label": "@runs.table.status", "col": "fit", "render": "status"},
    {"id": "purpose", "source": "purpose", "label": "@runs.table.purpose", "col": "text", "render": "math-text"},
    {"id": "relation", "source": "relation", "label": "@runs.table.relation", "col": "text", "render": "math-text"},
    {"id": "result", "source": "result", "label": "@runs.table.result", "col": "text", "render": "math-text"}
  ]},
  "sections": [
    {"id": "purpose", "component": "text", "title": "@runs.run.purpose", "options": {"field": "purpose"}, "editable": true, "edit": {"rows": 4}},
    {"id": "relation", "component": "text", "title": "@runs.run.relation", "options": {"field": "relation"}, "editable": true, "edit": {"rows": 4}},
    {"id": "result", "component": "text", "title": "@runs.run.result", "options": {"field": "result"}, "editable": true, "edit": {"rows": 3}},
    {"id": "metadata", "component": "metadata", "title": "@runs.run.metadata", "options": {}},
    {"id": "wandb", "component": "metrics", "title": "@runs.wandb.heading", "dom_id": "wandb-panel", "when": {"present": "wandb_url"}, "options": {"source": "wandb"}},
    {"id": "tensorboard", "component": "metrics", "title": "@runs.tensorboard.heading", "dom_id": "tensorboard-panel", "when": {"present": "tensorboard_dir"}, "options": {"source": "tensorboard"}},
    {"id": "analysis", "component": "markdown", "title": "@runs.run.analysis", "options": {"field": "analysis"}, "editable": true, "edit": {"rows": 12}},
    {"id": "docs", "component": "docs", "title": "@runs.run.relatedDocs", "region": "after", "options": {}}
  ],
  "benchmark": null
}
```

`robotics` is the abstract section library (all fields and section blocks). The three presets pick sections in order.
`namespace` is `robotics`, so every field key starts with `robotics.`.

```json template=robotics
{
  "kind": "expnote-run-template",
  "schema_version": 1,
  "id": "robotics",
  "version": 1,
  "label": ["Robotics (section library)", "机器人（章节库）"],
  "abstract": true,
  "extends": null,
  "namespace": "robotics",
  "validation": "warn",
  "labels": {"purpose": ["Question", "研究问题"]},
  "statuses": [
    {"id": "planned", "label": ["planned", "计划中"], "tone": "neutral"},
    {"id": "running", "label": "@enum.run.running", "tone": "info"},
    {"id": "finished", "label": "@enum.run.finished", "tone": "ok"},
    {"id": "failed", "label": "@enum.run.failed", "tone": "bad"},
    {"id": "aborted", "label": ["aborted", "已中止"], "tone": "warn"}
  ],
  "fields": [
    {"key": "robotics.rig", "type": "ref-rig", "label": ["Rig", "试验台"]},
    {"key": "robotics.rig_overrides", "type": "table", "label": ["Per-run deviations", "本次偏离"], "columns": [
      {"key": "key", "type": "text", "label": ["Item", "项"]}, {"key": "value", "type": "text", "label": ["Value", "值"]}, {"key": "reason", "type": "text", "label": ["Reason", "原因"]}]},
    {"key": "robotics.payload", "type": "qty", "label": ["Payload", "负载"]},
    {"key": "robotics.battery_start", "type": "qty", "label": ["Battery at start", "起始电量"]},
    {"key": "robotics.battery_end", "type": "qty", "label": ["Battery at end", "结束电量"]},
    {"key": "robotics.git_commit", "type": "text", "label": ["Git commit", "Git 提交"]},
    {"key": "robotics.git_dirty", "type": "bool", "label": ["Working tree dirty", "工作区有未提交修改"]},
    {"key": "robotics.ros_distro", "type": "text", "label": ["ROS distro", "ROS 发行版"]},
    {"key": "robotics.sim_version", "type": "text", "label": ["Simulator version", "仿真器版本"]},
    {"key": "robotics.firmware", "type": "table", "label": ["Firmware / drivers", "固件 / 驱动"], "columns": [
      {"key": "name", "type": "text", "label": ["Name", "名称"]}, {"key": "version", "type": "text", "label": ["Version", "版本"]}]},
    {"key": "robotics.seeds", "type": "list", "item": "int", "label": ["Seeds", "随机种子"]},
    {"key": "robotics.calibration_date", "type": "date", "label": ["Calibration date", "标定日期"]},
    {"key": "robotics.calibration_residual", "type": "kv", "label": ["Calibration residual", "标定残差"], "columns": [
      {"key": "trans_mm", "type": "float", "label": ["Translation", "平移"], "unit": "mm"}, {"key": "rot_deg", "type": "float", "label": ["Rotation", "旋转"], "unit": "deg"}]},
    {"key": "robotics.time_sync", "type": "enum", "values": ["ok", "unknown", "drift"], "label": ["Time sync", "时间同步"]},
    {"key": "robotics.operator", "type": "text", "label": ["Operator(s)", "操作员"]},
    {"key": "robotics.policy", "type": "kv", "label": ["Policy", "策略"], "columns": [
      {"key": "model", "type": "text", "label": ["Model", "模型"]}, {"key": "checkpoint", "type": "path", "label": ["Checkpoint", "检查点"]},
      {"key": "step", "type": "int", "label": ["Step", "步数"]}, {"key": "selection_rule", "type": "text", "label": ["Selection rule", "选取规则"]},
      {"key": "training_run", "type": "ref-run", "label": ["Training run", "训练记录"]}, {"key": "dataset", "type": "text", "label": ["Dataset id@rev", "数据集 id@版本"]}]},
    {"key": "robotics.task", "type": "text", "label": ["Task / instruction", "任务 / 指令"]},
    {"key": "robotics.success_criteria", "type": "longtext", "label": ["Success criteria (written before trials)", "成功判据（试验前写定）"]},
    {"key": "robotics.scene", "type": "kv", "label": ["Scene", "场景"], "columns": [
      {"key": "description", "type": "text", "label": ["Description", "描述"]}, {"key": "object_set", "type": "list", "item": "text", "label": ["Objects", "物体"]},
      {"key": "initial_condition_policy", "type": "text", "label": ["Initial conditions", "初始条件"]}]},
    {"key": "robotics.distribution", "type": "enum", "values": ["in_dist", "ood", "mixed"], "label": ["Distribution", "分布"]},
    {"key": "robotics.n_trials_planned", "type": "int", "label": ["Planned trials", "计划试验数"]},
    {"key": "robotics.ordering", "type": "enum", "values": ["interleaved", "blocked", "one_session", "multi_day"], "label": ["Ordering", "试验顺序"]},
    {"key": "robotics.blinding", "type": "enum", "values": ["none", "operator_blind", "double_blind"], "label": ["Blinding", "盲法"]},
    {"key": "robotics.reset", "type": "kv", "label": ["Reset procedure", "复位方式"], "columns": [
      {"key": "type", "type": "enum", "values": ["manual", "auto", "policy"], "label": ["Type", "类型"]}, {"key": "avg_time_s", "type": "float", "label": ["Avg time", "平均耗时"], "unit": "s"}]},
    {"key": "robotics.infra_fault_policy", "type": "enum", "values": ["exclude_and_log", "count_as_failure"], "label": ["Infrastructure faults", "基础设施故障处理"]},
    {"key": "robotics.trial_timeout", "type": "qty", "label": ["Trial timeout", "单次试验时限"]},
    {"key": "robotics.failure_taxonomy", "type": "list", "item": "text", "label": ["Failure categories", "失败类别"]},
    {"key": "robotics.success", "type": "ratio", "label": ["Success rate", "成功率"]},
    {"key": "robotics.progress_mean", "type": "kv", "label": ["Progress score", "进度得分"], "columns": [
      {"key": "mean", "type": "float", "label": ["Mean", "均值"]}, {"key": "sd", "type": "float", "label": ["SD", "标准差"]}]},
    {"key": "robotics.comparison", "type": "kv", "label": ["A/B comparison", "A/B 对比"], "columns": [
      {"key": "vs", "type": "ref-run", "label": ["Versus", "对比对象"]}, {"key": "method", "type": "text", "label": ["Method", "方法"]},
      {"key": "only_a", "type": "int", "label": ["Only A", "仅 A 成功"]}, {"key": "only_b", "type": "int", "label": ["Only B", "仅 B 成功"]},
      {"key": "both", "type": "int", "label": ["Both", "都成功"]}, {"key": "neither", "type": "int", "label": ["Neither", "都失败"]}]},
    {"key": "robotics.controller", "type": "kv", "label": ["Controller", "控制器"], "columns": [
      {"key": "type", "type": "text", "label": ["Type", "类型"]}, {"key": "ts", "type": "qty", "label": ["Sample time Ts", "采样周期 Ts"]},
      {"key": "u_max", "type": "qty", "label": ["Saturation", "饱和限幅"]}]},
    {"key": "robotics.controller_params", "type": "table", "label": ["Controller parameters", "控制器参数"], "columns": [
      {"key": "name", "type": "text", "label": ["Name", "名称"]}, {"key": "value", "type": "float", "label": ["Value", "值"]}, {"key": "unit", "type": "text", "label": ["Unit", "单位"]}]},
    {"key": "robotics.plant_model", "type": "kv", "label": ["Plant model", "被控对象模型"], "columns": [
      {"key": "form", "type": "enum", "values": ["tf", "ss", "fit"], "label": ["Form", "形式"]}, {"key": "fit_run", "type": "ref-run", "label": ["sysID run", "辨识记录"]},
      {"key": "fit_pct", "type": "float", "label": ["Fit", "拟合度"], "unit": "%"}]},
    {"key": "robotics.reference_signal", "type": "kv", "label": ["Reference signal", "参考信号"], "columns": [
      {"key": "type", "type": "text", "label": ["Type", "类型"]}, {"key": "amplitude", "type": "qty", "label": ["Amplitude", "幅值"]}, {"key": "duration", "type": "qty", "label": ["Duration", "时长"]}]},
    {"key": "robotics.disturbance_tests", "type": "table", "label": ["Disturbance tests", "扰动测试"], "columns": [
      {"key": "type", "type": "text", "label": ["Type", "类型"]}, {"key": "magnitude", "type": "qty", "label": ["Magnitude", "幅度"]}, {"key": "t", "type": "qty", "label": ["Time", "时刻"]}]},
    {"key": "robotics.repeats", "type": "int", "label": ["Repeats", "重复次数"]},
    {"key": "robotics.definitions", "type": "kv", "label": ["Metric definitions", "指标定义"], "columns": [
      {"key": "rise_low_pct", "type": "float", "label": ["Rise: low", "上升下限"], "unit": "%"}, {"key": "rise_high_pct", "type": "float", "label": ["Rise: high", "上升上限"], "unit": "%"},
      {"key": "settle_band_pct", "type": "float", "label": ["Settling band", "调节带"], "unit": "%"}, {"key": "sse_window_samples", "type": "int", "label": ["Steady-state window", "稳态窗口"], "unit": "samples"}]},
    {"key": "robotics.step_response", "type": "kv", "requires": ["robotics.definitions"], "label": ["Step response", "阶跃响应"], "columns": [
      {"key": "rise_time", "type": "qty", "label": ["Rise time", "上升时间"]}, {"key": "overshoot_pct", "type": "float", "label": ["Overshoot", "超调"], "unit": "%"},
      {"key": "settling_time", "type": "qty", "label": ["Settling time", "调节时间"]}, {"key": "sse", "type": "qty", "label": ["Steady-state error", "稳态误差"]}]},
    {"key": "robotics.tracking", "type": "kv", "label": ["Tracking error", "跟踪误差"], "columns": [
      {"key": "rmse", "type": "qty", "label": ["RMSE", "RMSE"]}, {"key": "iae", "type": "qty", "label": ["IAE", "IAE"]}, {"key": "itae", "type": "qty", "label": ["ITAE", "ITAE"]}]},
    {"key": "robotics.control_effort", "type": "kv", "label": ["Control effort", "控制量"], "columns": [
      {"key": "peak_u", "type": "qty", "label": ["Peak u", "峰值"]}, {"key": "rms_u", "type": "qty", "label": ["RMS u", "均方根"]}]},
    {"key": "robotics.margins", "type": "kv", "label": ["Margins", "裕度"], "columns": [
      {"key": "gain_margin_db", "type": "float", "label": ["Gain margin", "增益裕度"], "unit": "dB"}, {"key": "phase_margin_deg", "type": "float", "label": ["Phase margin", "相位裕度"], "unit": "deg"},
      {"key": "bandwidth_hz", "type": "float", "label": ["Bandwidth", "带宽"], "unit": "Hz"}]},
    {"key": "robotics.route", "type": "kv", "label": ["Route / mission", "路线 / 任务"], "columns": [
      {"key": "map_id", "type": "text", "label": ["Map", "地图"]}, {"key": "waypoints_file", "type": "path", "label": ["Waypoints", "路点文件"]},
      {"key": "length", "type": "qty", "label": ["Length", "长度"]}, {"key": "goal_radius", "type": "qty", "label": ["Goal radius", "到达半径"]}]},
    {"key": "robotics.environment", "type": "table", "label": ["Environment", "环境条件"], "columns": [
      {"key": "key", "type": "text", "label": ["Condition", "条件"]}, {"key": "value", "type": "text", "label": ["Value", "值"]}]},
    {"key": "robotics.loops_planned", "type": "int", "label": ["Planned loops / legs", "计划圈数 / 段数"]},
    {"key": "robotics.localization", "type": "kv", "label": ["Localization", "定位"], "columns": [
      {"key": "ate_rmse", "type": "qty", "label": ["ATE RMSE", "ATE RMSE"]}, {"key": "rpe_rmse", "type": "qty", "label": ["RPE RMSE", "RPE RMSE"]},
      {"key": "rpe_delta", "type": "qty", "label": ["RPE delta", "RPE 间隔"]}, {"key": "align_mode", "type": "text", "label": ["Alignment", "对齐方式"]}]},
    {"key": "robotics.navigation", "type": "kv", "label": ["Navigation", "导航"], "columns": [
      {"key": "spl", "type": "float", "label": ["SPL", "SPL"]}, {"key": "distance", "type": "qty", "label": ["Distance", "里程"]}, {"key": "duration", "type": "qty", "label": ["Duration", "时长"]},
      {"key": "collisions", "type": "text", "label": ["Collisions (n, per)", "碰撞（次数，分母）"]}, {"key": "interventions", "type": "text", "label": ["Interventions (n, per)", "接管（次数，分母）"]}]},
    {"key": "robotics.incidents", "type": "table", "label": ["Incidents", "事件"], "columns": [
      {"key": "time", "type": "text", "label": ["Time", "时间"]}, {"key": "type", "type": "enum", "values": ["estop", "collision", "fault", "takeover", "other"], "label": ["Type", "类型"]},
      {"key": "severity", "type": "enum", "values": ["low", "medium", "high"], "label": ["Severity", "严重度"]}, {"key": "trial", "type": "text", "label": ["Trial", "试验"]}, {"key": "note", "type": "text", "label": ["Note", "备注"]}]},
    {"key": "robotics.damage_wear", "type": "longtext", "label": ["Damage / wear", "损伤 / 磨损"]},
    {"key": "robotics.safety_config", "type": "longtext", "label": ["Safety configuration", "安全配置"]},
    {"key": "robotics.dataset", "type": "text", "label": ["Dataset id@rev", "数据集 id@版本"]},
    {"key": "robotics.viewer_links", "type": "table", "label": ["Viewer links", "查看器链接"], "columns": [
      {"key": "tool", "type": "enum", "values": ["foxglove", "rerun", "wandb", "other"], "label": ["Tool", "工具"]}, {"key": "label", "type": "text", "label": ["Label", "说明"]},
      {"key": "url", "type": "url", "label": ["URL", "链接"]}]},
    {"key": "robotics.data_notes", "type": "longtext", "label": ["Data notes", "数据备注"]}
  ],
  "list": {"columns": [
    {"id": "run", "source": "id", "label": "@runs.table.run", "col": "id", "render": "run-link"},
    {"id": "status", "source": "status", "label": "@runs.table.status", "col": "fit", "render": "status"},
    {"id": "purpose", "source": "purpose", "label": "@runs.table.purpose", "col": "text", "render": "math-text"},
    {"id": "result", "source": "result", "label": "@runs.table.result", "col": "text", "render": "math-text"}
  ]},
  "sections": [
    {"id": "purpose", "component": "text", "title": "@runs.run.purpose", "options": {"field": "purpose"}, "editable": true, "edit": {"rows": 4}},
    {"id": "relation", "component": "text", "title": "@runs.run.relation", "options": {"field": "relation"}, "editable": true, "edit": {"rows": 4}},
    {"id": "result", "component": "text", "title": "@runs.run.result", "options": {"field": "result"}, "editable": true, "edit": {"rows": 3}},
    {"id": "platform", "component": "rig-card", "title": ["Platform / hardware", "平台 / 硬件"], "options": {"field": "robotics.rig"}},
    {"id": "platform_extra", "component": "kv", "title": ["Run-specific hardware state", "本次硬件状态"], "options": {"fields": ["robotics.rig_overrides", "robotics.payload", "robotics.battery_start", "robotics.battery_end", "robotics.calibration_date", "robotics.calibration_residual", "robotics.time_sync"]}},
    {"id": "software", "component": "kv", "title": ["Software and versions", "软件与版本"], "options": {"fields": ["robotics.git_commit", "robotics.git_dirty", "robotics.ros_distro", "robotics.sim_version", "robotics.firmware", "robotics.seeds"]}},
    {"id": "policy", "component": "kv", "title": ["Policy under test", "被测策略"], "options": {"fields": ["robotics.policy", "robotics.dataset"]}},
    {"id": "task", "component": "kv", "title": ["Task and scene", "任务与场景"], "options": {"fields": ["robotics.task", "robotics.success_criteria", "robotics.scene", "robotics.distribution"]}},
    {"id": "protocol", "component": "kv", "title": ["Protocol", "试验协议"], "options": {"fields": ["robotics.n_trials_planned", "robotics.ordering", "robotics.blinding", "robotics.reset", "robotics.infra_fault_policy", "robotics.trial_timeout", "robotics.operator", "robotics.failure_taxonomy"]}},
    {"id": "controller", "component": "kv", "title": ["Controller and plant", "控制器与被控对象"], "options": {"fields": ["robotics.controller", "robotics.controller_params", "robotics.plant_model", "robotics.reference_signal", "robotics.disturbance_tests", "robotics.repeats"]}},
    {"id": "mission", "component": "kv", "title": ["Route and environment", "路线与环境"], "options": {"fields": ["robotics.route", "robotics.environment", "robotics.loops_planned", "robotics.operator"]}},
    {"id": "trials", "component": "table", "title": ["Per-trial outcomes", "逐次试验结果"], "options": {"artifact_kind": "trials", "columns": [
      {"key": "trial_id", "type": "text", "label": ["Trial", "试验"]},
      {"key": "condition", "type": "text", "label": ["Condition", "条件"]},
      {"key": "outcome", "type": "enum", "values": ["success", "partial", "failure", "aborted_safety", "invalid_infra"], "label": ["Outcome", "结果"]},
      {"key": "progress", "type": "float", "label": ["Progress", "进度"]},
      {"key": "failure_category", "type": "text", "label": ["Failure", "失败类别"]},
      {"key": "duration_s", "type": "float", "label": ["Duration (s)", "耗时 (s)"]},
      {"key": "interventions", "type": "int", "label": ["Interventions", "接管"]},
      {"key": "note", "type": "text", "label": ["Note", "备注"]}]}},
    {"id": "success", "component": "kv", "title": ["Success", "成功率"], "options": {"fields": ["robotics.success", "robotics.progress_mean", "robotics.comparison"]}},
    {"id": "control_metrics", "component": "kv", "title": ["Control metrics", "控制指标"], "options": {"fields": ["robotics.definitions", "robotics.step_response", "robotics.tracking", "robotics.control_effort", "robotics.margins"]}},
    {"id": "field_metrics", "component": "kv", "title": ["Localization and navigation", "定位与导航"], "options": {"fields": ["robotics.success", "robotics.localization", "robotics.navigation"]}},
    {"id": "media", "component": "media", "title": ["Media", "影像与图表"], "options": {"artifact_kinds": ["video", "image", "plot", "pdf"], "layout": "grid"}},
    {"id": "safety", "component": "kv", "title": ["Safety and incidents", "安全与事件"], "options": {"fields": ["robotics.incidents", "robotics.damage_wear", "robotics.safety_config"]}},
    {"id": "data", "component": "files", "title": ["Data and logs", "数据与日志"], "options": {"artifact_kinds": ["bag", "dataset", "checkpoint", "log", "calibration", "trials", "plot-data", "viewer-link"], "fields": ["robotics.viewer_links", "robotics.data_notes"]}},
    {"id": "metadata", "component": "metadata", "title": "@runs.run.metadata", "options": {"exclude_prefixes": ["robotics."]}},
    {"id": "analysis", "component": "markdown", "title": "@runs.run.analysis", "options": {"field": "analysis"}, "editable": true, "edit": {"rows": 12}},
    {"id": "docs", "component": "docs", "title": "@runs.run.relatedDocs", "region": "after", "options": {}}
  ],
  "benchmark": {"row_label": ["Task", "任务"], "col_label": ["Controller / policy", "控制器 / 策略"]},
  "rig": {"fields": [
    {"key": "platform", "type": "kv", "label": ["Platform", "平台"], "columns": [
      {"key": "name", "type": "text", "label": ["Name", "名称"]}, {"key": "serial", "type": "text", "label": ["Serial", "序列号"]}]},
    {"key": "end_effector", "type": "kv", "label": ["End effector", "末端执行器"], "columns": [
      {"key": "model", "type": "text", "label": ["Model", "型号"]}, {"key": "fingertips", "type": "text", "label": ["Fingertips", "指尖"]}, {"key": "wear", "type": "text", "label": ["Wear", "磨损"]}]},
    {"key": "sensors", "type": "table", "label": ["Sensors", "传感器"], "columns": [
      {"key": "id", "type": "text", "label": ["Id", "编号"]}, {"key": "model", "type": "text", "label": ["Model", "型号"]}, {"key": "serial", "type": "text", "label": ["Serial", "序列号"]}]},
    {"key": "versions", "type": "table", "label": ["Firmware / drivers", "固件 / 驱动"], "columns": [
      {"key": "name", "type": "text", "label": ["Name", "名称"]}, {"key": "version", "type": "text", "label": ["Version", "版本"]}]},
    {"key": "calibration", "type": "table", "label": ["Calibration", "标定"], "columns": [
      {"key": "name", "type": "text", "label": ["Item", "项"]}, {"key": "file", "type": "path", "label": ["File", "文件"]}, {"key": "date", "type": "date", "label": ["Date", "日期"]},
      {"key": "residual", "type": "text", "label": ["Residual", "残差"]}]},
    {"key": "safety", "type": "longtext", "label": ["Safety configuration", "安全配置"]},
    {"key": "workspace_photo", "type": "path", "label": ["Workspace photo", "工作区照片"]}
  ]}
}
```

Presets only choose sections (and tighten `required`). Everything else is inherited.

```json template=robotics-policy-eval
{
  "kind": "expnote-run-template", "schema_version": 1, "id": "robotics-policy-eval", "version": 1,
  "label": ["Robotics: policy evaluation", "机器人：策略评测"], "extends": "robotics", "preset": "policy_eval",
  "fields": [
    {"key": "robotics.rig", "required": true}, {"key": "robotics.git_commit", "required": true},
    {"key": "robotics.policy", "required": true}, {"key": "robotics.task", "required": true},
    {"key": "robotics.success_criteria", "required": true}, {"key": "robotics.n_trials_planned", "required": true},
    {"key": "robotics.ordering", "required": true}, {"key": "robotics.infra_fault_policy", "required": true},
    {"key": "robotics.success", "required": true}, {"key": "robotics.operator", "required": true}
  ],
  "sections": [
    {"use": "purpose"}, {"use": "relation"}, {"use": "result"}, {"use": "platform"}, {"use": "platform_extra"},
    {"use": "software"}, {"use": "policy"}, {"use": "task"}, {"use": "protocol"}, {"use": "success"},
    {"use": "trials"}, {"use": "media"}, {"use": "safety"}, {"use": "data"},
    {"use": "metadata"}, {"use": "analysis"}, {"use": "docs"}
  ]
}
```

```json template=robotics-control-tuning
{
  "kind": "expnote-run-template", "schema_version": 1, "id": "robotics-control-tuning", "version": 1,
  "label": ["Robotics: control tuning", "机器人：控制调参"], "extends": "robotics", "preset": "control_tuning",
  "fields": [
    {"key": "robotics.controller", "required": true}, {"key": "robotics.controller_params", "required": true},
    {"key": "robotics.plant_model", "required": true}, {"key": "robotics.reference_signal", "required": true},
    {"key": "robotics.definitions", "required": true}, {"key": "robotics.step_response", "required": true},
    {"key": "robotics.control_effort", "required": true}
  ],
  "sections": [
    {"use": "purpose"}, {"use": "relation"}, {"use": "result"}, {"use": "platform"},
    {"use": "software"}, {"use": "controller"}, {"use": "control_metrics"},
    {"use": "media", "options": {"artifact_kinds": ["plot", "image", "video"]}}, {"use": "data"},
    {"use": "metadata"}, {"use": "analysis"}, {"use": "docs"}
  ]
}
```

```json template=robotics-field-trial
{
  "kind": "expnote-run-template", "schema_version": 1, "id": "robotics-field-trial", "version": 1,
  "label": ["Robotics: field trial", "机器人：现场试验"], "extends": "robotics", "preset": "field_trial",
  "fields": [
    {"key": "robotics.rig", "required": true}, {"key": "robotics.route", "required": true},
    {"key": "robotics.environment", "required": true}, {"key": "robotics.success", "required": true},
    {"key": "robotics.navigation", "required": true}, {"key": "robotics.incidents", "required": true}
  ],
  "sections": [
    {"use": "purpose"}, {"use": "relation"}, {"use": "result"}, {"use": "platform"}, {"use": "platform_extra"},
    {"use": "software"}, {"use": "mission"}, {"use": "field_metrics"},
    {"use": "trials", "title": ["Per-leg outcomes", "逐段结果"]}, {"use": "media"}, {"use": "safety"}, {"use": "data"},
    {"use": "metadata"}, {"use": "analysis"}, {"use": "docs"}
  ]
}
```

(A preset section that sets `title` overrides only the title; `use` keeps `component` and `options` from the parent.)

---

## 4. Field types

Python: `expnote/run_templates/fields.py`. JS twin: `static/runs/field-types.js`. Both expose the same table; both must give the same text for the same value (a shared fixture in each lane's tests).

| id | Stored JSON | Notes |
|---|---|---|
| `scalar` | string \| number \| bool | never warns (used by `ml-rl`) |
| `text`, `longtext` | string | `longtext` renders as a paragraph, `text` inline |
| `int`, `float` | number (a numeric string is **accepted** and shown as a number, not rewritten) | |
| `bool` | boolean | |
| `enum` | string in `values` | unknown value => warning, still shown |
| `date` | `YYYY-MM-DD` or ISO-8601 | |
| `url` | `http(s)://…` string | rendered as a link (`rel="noreferrer"`, never `javascript:`) |
| `path` | string | display only; not checked on write |
| `qty` | `{"value": number, "unit": string}` | text `"{value} {unit}"` |
| `ratio` | `{"k": int, "n": int, "ci_method"?: "wilson", "ci_level"?: 0.90\|0.95\|0.99}` | k/n stored; CI rendered, never stored |
| `list` | array of `item` type | |
| `kv` | object keyed by `columns[].key` | unknown extra keys shown after known ones |
| `table` | array of row objects with `columns` | |
| `ref-rig` | `{"id": string, "rev": int}` | §5 |
| `ref-run` | run id, or `[[run-id]]` | links to the run page |
| `json` | anything | escape hatch, shown as code |

Registry API (Python):

```python
def register_field_type(ft: FieldType) -> None   # raises on duplicate id; ids are ^[a-z][a-z0-9-]*$
def get_field_type(type_id: str) -> FieldType    # unknown id => the "json" type + a template problem
def field_types() -> list[FieldType]
@dataclass(frozen=True)
class FieldType:
    id: str
    validate: Callable[[Any, FieldDef], list[str]]   # human-readable problems, [] = ok
    format: Callable[[Any, FieldDef, str], str]      # plain text for lang en|zh|mixed (projection, CLI, tests)
```

Third parties add types with `register_field_type` (in-repo contributors) or, later, the `expnote.run_field_types` entry-point group; Phase 2.

### 4.1 Success-rate CI (`ratio`)

Default and only Phase 1 method: **Wilson score interval**, level 0.95. Why: closed form (no iterative solver, so the Python
and JS twins agree byte for byte), well behaved at small `n` and at `k = 0` or `k = n` where the normal approximation fails, and its output is deterministic.
Clopper–Pearson (exact, wider) needs an incomplete-beta inverse; it is accepted in storage later but not rendered in v1 (the value shows as plain `k/n`).

```text
z = 1.644854 | 1.959964 | 2.575829 for level 0.90 | 0.95 | 0.99;   p = k/n;   d = 1 + z²/n
centre = (p + z²/(2n)) / d;   half = z·sqrt(p(1−p)/n + z²/(4n²)) / d
interval = [max(0, centre−half), min(1, centre+half)]
text     = "{k}/{n} = {100p:.1f}% (Wilson {level·100:.0f}% CI {100lo:.1f}–{100hi:.1f}%)"
```

`n = 0` renders `0/0`; `k > n` is a validation problem. Reference values (also asserted by the contract test):

| k/n | lo–hi % |
|---|---|
| 14/20 | 48.1–85.5 |
| 11/20 | 34.2–74.2 |
| 0/10 | 0.0–27.8 |
| 10/10 | 72.2–100.0 |
| 5/5 | 56.6–100.0 |
| 45/50 | 78.6–95.7 |

### 4.2 Control metrics

Definitions are data. A `step_response` value without `robotics.definitions` triggers the `requires` warning. Rise time defaults are **not** assumed: the definitions record
`rise_low_pct`/`rise_high_pct` (for example 10 and 90), `settle_band_pct` (for example 2), `sse_window_samples`. The `kv` component prints the definitions block directly above the metrics in the same section group.

---

## 5. Rig / setup record

### 5.1 Content

`content_json` is one JSON object, ≤ 256 KB canonical. Its recommended keys are the template's `rig.fields` (robotics: `platform`, `end_effector`, `sensors`, `versions`, `calibration`, `safety`, `workspace_photo`). Unknown keys are kept and shown.
**Canonical JSON**: `json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))`; `content_hash = "sha256:" + sha256(canonical_utf8).hexdigest()`.

### 5.2 Semantics

- A revision is **immutable**. Editing calibration (or anything) creates revision `n+1`; an edit that produces the same `content_hash` as the current revision creates nothing.
- `rigs.updated_at` moves with each revision. Deleting a rig is a soft delete; its revisions stay readable and runs that point at it still resolve (`deleted: true`).
- A run stores `robotics.rig = {"id": "rig-arm-a", "rev": 3}`. The component shows that revision and, when `current_rev > rev`, a "newer revision exists" note with a link to the diff.
- `rig` is a template-independent record kind; the template only describes what the domain puts in it.

### 5.3 CLI (module `expnote/rigs/cli.py`; every mutating command appends to the workspace `events.jsonl`)

```text
expnote rig add ID --title T [--summary S] (--content-json J | --content-file PATH) [--note N] [--json]   -> rev 1        event rig.add
expnote rig revise ID (--content-json J | --content-file PATH | --set key=<json> ...) [--note N] [--json]  -> rev n+1    event rig.revise
expnote rig list [--json]
expnote rig show ID [--rev N] [--json]                        default: current revision
expnote rig history ID [--json]
expnote rig diff ID --from A --to B [--json]                  top-level key diff
expnote rig delete ID [--json]                                soft delete                                event rig.delete
expnote run add|update ... --rig ID[@REV]                     sets the template's first ref-rig field; REV omitted = current rev now (pinned)
```

Standard options `--workspace`, `--workspace-dir` as everywhere. `--json` output is deterministic (sorted keys). Event payload = the full row (`rigs` row + `rev`, `content_hash`, `note`, `content`).
`run add|update --rig` fails with exit 2 and a clear message when the topic's template has no `ref-rig` field.

---

## 6. Artifacts and the media route

### 6.1 Registering (existing `artifact add`, extended by lane A)

`artifact add RUN_ID URI [--kind K] [--note N] [--sha256 HEX | --hash] [--meta-json J]`

- `--hash` streams the local file and records `sha256` and `size_bytes`; `--sha256 HEX` records a given digest. Neither copies the file.
- `--meta-json` is an object saved to `artifacts.metadata_json` (`label`, `camera`, `fps`, `t_start`, `t_end`, `trial_id` …).
- `artifact verify RUN_ID [--artifact-id ID] [--json]` (read-only; lane B module) reports per artifact `ok | missing | changed | no-hash | remote | unsupported`; `changed` = size or digest differs.
- Event payloads of `artifact.add` include `sha256`, `size_bytes`, `metadata` when set (omit-when-empty rule of §2.2).
- Artifact kinds are free text. Conventions the built-in components use: `video`, `image`, `plot`, `pdf`, `plot-data`, `trials`, `bag`, `dataset`, `checkpoint`, `log`, `calibration`, `viewer-link`, `file`.
- `uri` is one of: a local file path, a local **directory** path (a directory artifact; rows or media inside it are addressed by `?path=`), `file:///…`, or `http(s)://…` (a link, never served).

### 6.2 Routes (module `expnote/run_media/web.py`, lane B)

| Route | Purpose |
|---|---|
| `GET /api/runs/{run_id}/artifacts/{artifact_id}/file[?path=REL][&ws=KEY]` | serve one registered local file (image/video/pdf) |
| `GET /api/runs/{run_id}/artifacts/{artifact_id}/info[?verify=1][&ws=KEY]` | `{exists, size, mtime, mime, kind, sha256, hash_ok?}`; `verify=1` re-hashes (only when a digest is recorded) |
| `GET /api/runs/{run_id}/artifacts/{artifact_id}/rows?offset=0&limit=500[&ws=KEY]` | parsed `.jsonl` / `.csv` rows for the `table` component |

The client never names a path on its own: it names a **registered artifact id**. `?path=` is only valid for directory artifacts.

### 6.3 Confinement (all must hold; any failure is a `404` with the same body, no path in the message)

1. The run exists, is not soft-deleted, and the artifact id belongs to that run and is not soft-deleted.
2. `uri` is a local path (`file:` scheme or none). `http(s)` and any other scheme: `404` (the UI shows a link instead).
3. A relative `uri` resolves against the workspace **root** (the notes root of that workspace).
4. If `?path=` is given: the artifact is a directory; `path` is relative, has no `..`, no NUL, no leading `/`, no drive letter; it is joined to the directory.
5. The final path is `Path.resolve(strict=True)` (symlinks followed). It must be a **regular file** and lie under one of the **allowed roots** (`os.path.commonpath`, not a string prefix).
6. Allowed roots = the workspace root, the workspace dir, plus the user-level roots in `config_home()/run-media.json` (§6.5). `config_home()` itself and its children are never servable. A linked read-only workspace uses its own implicit roots plus the user-level roots.
7. The extension (lower-cased) must be in the allowlist below. The MIME type comes from the table, never from the file or the client.

| Extension | MIME |
|---|---|
| `.png` `.jpg` `.jpeg` `.webp` `.gif` `.svg` | `image/png`, `image/jpeg`, `image/jpeg`, `image/webp`, `image/gif`, `image/svg+xml` |
| `.mp4` `.m4v` `.webm` `.mov` `.ogv` | `video/mp4`, `video/mp4`, `video/webm`, `video/quicktime`, `video/ogg` |
| `.pdf` | `application/pdf` |

Everything else (bags, MCAP, HDF5, logs, CSV, JSON, YAML) is **not served** by `/file`: it appears as a file chip (path, size, hash, copy path). `/rows` reads only `.jsonl` and `.csv` (≤ 16 MiB, ≤ 2000 rows per page; larger → `413`).

### 6.4 Response headers and Range

| Header | Image, video | PDF |
|---|---|---|
| `Content-Type` | from the table | `application/pdf` |
| `X-Content-Type-Options` | `nosniff` | `nosniff` |
| `Content-Security-Policy` | `default-src 'none'; sandbox` (same as doc assets, `web.py` `api_doc_asset`) | none (a sandboxed document breaks the viewers); the UI opens it in a new tab with `rel="noopener"` and never embeds it in the app page |
| `Content-Disposition` | `inline` | `inline` |
| `Cross-Origin-Resource-Policy` | `same-origin` | `same-origin` |
| `Cache-Control` | `private, no-cache` | `private, no-cache` |
| `ETag`, `Last-Modified` | yes; conditional GET honoured (`304`) | yes |
| `Accept-Ranges` | `bytes` | `bytes` |

Range (video needs it): `bytes=a-b`, `bytes=a-`, `bytes=-n` → `206` + `Content-Range`; unsatisfiable → `416` + `Content-Range: bytes */size`;
multiple ranges → ignore the header and send `200`. `HEAD` supported. The page CSP stays `default-src 'self'; img-src 'self' data:` (`media-src` falls back to `'self'`, so same-origin video plays); **no CSP change anywhere**.

### 6.5 User-level media roots

`config_home()/run-media.json`: `{"kind": "expnote-run-media", "schema_version": 1, "roots": ["/abs/dir", …]}`, written atomically. A root must be an existing absolute directory at least two path components deep and not the home directory, not `/`, not under `config_home()`.

```text
expnote run-media roots [--json]
expnote run-media add-root PATH [--json]       audit event run-media.root.add    -> config_home()/events.jsonl
expnote run-media remove-root PATH [--json]    audit event run-media.root.remove -> config_home()/events.jsonl
```

Workspace-level settings never add roots (a packed workspace must not widen file access).

### 6.6 Viewers

The image viewer (`image-viewer.js`) trusts URLs through `isTrustedLocalImage`; lane D adds exactly one pattern to `LOCAL_IMAGE_PATTERNS` in `ui.js`:
`/^\/api\/runs\/[^/?#]+\/artifacts\/[^/?#]+\/file/`. Videos use `<video controls preload="metadata">`. Deep links to Foxglove/Rerun are plain `<a>` links from `viewer-link` artifacts or the `robotics.viewer_links` table (`http(s)` and `foxglove://` only; `rel="noreferrer noopener"`).

---

## 7. HTTP API

All GETs accept `?ws=<key>` (a linked, read-only workspace) as today. Every new GET is added to `docs/scripts/export_demo_app.py` `_seeds` (lane E) except the file/rows/info routes (media is not part of the static demo).

### 7.1 `GET /api/run-templates`

```json
{
  "schema_version": 1,
  "default": "ml-rl",
  "templates": [
    {
      "id": "ml-rl", "version": 1, "label": ["ML / RL training", "ML / RL 训练"],
      "description": null, "abstract": false, "preset": null,
      "source": "builtin", "shadows": null, "extends": null, "topics": 3,
      "problems": [],
      "resolved": { "…": "the merged template: every key of §3.1 except `abstract`/`extends`, with `use` entries expanded" }
    }
  ],
  "field_types": [{"id": "ratio"}, {"id": "qty"}],
  "errors": [{"id": "my-broken", "source": "user", "message": "unknown key 'colour'"}]
}
```

- `source`: `builtin | user | project`. `shadows`: the lower layer this entry hides, or `null`. `topics`: live topics in this workspace that use it.
- Sorted by `id`. `abstract` templates are listed (with `"abstract": true`) so editors can extend them. The response is deterministic for the same files.
- `label` is returned as written (the UI resolves the language).

### 7.2 Additions to existing payloads (additive only; nothing is removed or renamed)

| Endpoint | New key | Value |
|---|---|---|
| `GET /api/runs/{id}` | `template_id` | the topic's resolved template id (`"ml-rl"` when NULL or unresolvable) |
| | `template_error` | only when the topic names an unresolvable template: `{"requested": "x", "message": "…"}` |
| | `artifacts[]` extra keys | `sha256`, `size_bytes`, `metadata` (when set), and `media` (below) |
| `GET /api/runs`, `GET /api/topics/{id}/runs` | `template_id` | per row |
| `GET /api/mocs/{id}` → `topics[]`, `GET /api/mocs/{id}/topics` | `template_id` | per topic (the raw `template` column is not exposed) |
| `GET /api/benchmarks/{id}` | `template_id` | the one template all linked runs share, else `null` (computed, no column) |

`artifacts[].media` is present only for a local artifact whose extension is in the allowlist (or a directory artifact):
`{"url": "/api/runs/<run>/artifacts/<id>/file", "mime": "video/mp4", "kind": "video"}` (`?ws=<key>` appended for linked workspaces), or `{"link": "<http(s) uri>"}` for a remote one. No `stat` is done while building the payload.

`PATCH /api/runs/{id}` is **unchanged** in Phase 1 (four text fields + `expected_updated_at`, `409` on a stale write).

### 7.3 Rig routes (module `expnote/rigs/web.py`)

```text
GET /api/rigs                      -> [{id, title, summary, current_rev, updated_at, deleted_at}]
GET /api/rigs/{id}                 -> {id, title, summary, current_rev, deleted, revisions: [{rev, content_hash, note, created_at}]}
GET /api/rigs/{id}/revisions/{rev} -> {id, rev, content_hash, note, created_at, content: {...}}
```

Unknown rig or revision → `404`. Read-only (rigs are written by the CLI in Phase 1).

---

## 8. CLI surface and audit events

| Command (module) | Behaviour | Event(s) in the workspace `events.jsonl` |
|---|---|---|
| `topic add TITLE [--template ID]` (cli.py, A) | unknown id → exit 2, message lists available ids | `topic.add` (payload gains `template` only when given) |
| `topic update TITLE [--template ID \| --clear-template]` (A) | | `topic.update`; `topic_history` fields may include `template` |
| `topic list --json` (A) | `template` key only for topics that have one (§2.2) | — |
| `run-template list \| show ID \| validate [PATH] [--json]` (A, read-only) | `list`: id, source, shadows, topics, abstract. `show`: the resolved template. `validate`: load problems; exit 1 on errors | — |
| `run add\|update` (A) | when `validation != "off"`: type/required/requires problems go to **stderr** as `Warning: …`, same channel as the topic-schema warning; stdout and `--json` are unchanged; exit code unchanged | — |
| `validate` (A) | also reports template field problems under a `templates` key **only if** a topic has a non-default template | — |
| `rig …` (R) | §5.3 | `rig.add`, `rig.revise`, `rig.delete` |
| `artifact add [--sha256\|--hash] [--meta-json]` (A) | §6.1 | `artifact.add` |
| `artifact verify` (B) | read-only | — |
| `run-media roots\|add-root\|remove-root` (B) | §6.5 | `run-media.root.add\|remove` in `config_home()/events.jsonl` |
| *(Phase 2)* `run-template new\|export\|import\|reset`, `run-components …` (§9.6) | | `run-template.*`, `run-components.*` in `config_home()/events.jsonl` |

Rules: mutating commands write the audit event (AGENTS.md); `--json` is deterministic; a template-less workspace produces exactly today's output.
The agent guide (`_render_agent_guide` in `cli.py`) and `docs/guides/discussion-agent-guide.md` (untouched: it is the methodology guide) follow the command surface; lane A updates `_render_agent_guide` and the test that pins it.

### 8.1 Python module map (public surface)

```text
expnote/run_templates/__init__.py   DEFAULT_TEMPLATE_ID, list_templates(workspace_dir), resolve_template(id|None, workspace_dir),
                                    template_for_topic(conn, topic_id, workspace_dir), validate_metadata(resolved, metadata) -> [str]
expnote/run_templates/schema.py     load + validate one document (unknown keys rejected, cycle check)
expnote/run_templates/resolve.py    layered lookup + extends/use merge (§3.2, §3.3)
expnote/run_templates/fields.py     FieldType registry (§4)
expnote/run_templates/cli.py        `run-template` Typer app; `register(app, groups)`
expnote/run_templates/web.py        `build_router(ctx)` for §7.1; `annotate_*` helpers for §7.2
expnote/run_templates/data/*.json   built-ins (ml-rl: lane A; robotics*: lane R)
expnote/rigs/{store,cli,web}.py     §5, §7.3
expnote/run_media/{roots,serve,rows,hashing,cli,web}.py   §6
expnote/ext_cli.py, expnote/ext_web.py   the two registration hooks (lane A), below
```

**Hooks** (the only edits other lanes need in shared files, made once in the skeleton step):

```python
# cli.py (one added line after the typer registrations)
from expnote.ext_cli import register_extensions; register_extensions(app, groups={"artifact": artifact_app, "topic": topic_app, "run": run_app})

# web.py (one added line at the end of create_app, before `return app`)
from expnote.ext_web import mount_extensions; mount_extensions(app, ExtContext(root, state_dir, state_root, workspace_for, workspace_name))
```

`ext_cli.register_extensions` calls `register(app, groups)` of `run_templates.cli`, `rigs.cli`, `run_media.cli`. `ext_web.mount_extensions` calls `build_router(ctx)` of `run_templates.web`, `rigs.web`, `run_media.web`. `ExtContext` is a frozen dataclass; `workspace_for(ws) -> (root, state_dir, key)` is the existing closure (404 on a bad key).

---

## 9. Web components (JS)

### 9.1 Layers (the C++ analogy)

| Layer | What | Files |
|---|---|---|
| 1. Static helpers | pure functions, no instance | existing `ui.js` (`h`, `prose`, `isTrustedLocalImage`), `table.js` (`enhanceTables`, `fitTable`), `image-viewer.js` (`wireImageViewer`), `diagram-canvas.js` (`createDiagramCanvas`, `openDiagramDialog`), `mermaid-view.js`, `math.js`, `runs/charts.js` (`renderPlot`, `ensurePlotly`), `runs/api.js`, `runs/layout.js` (`statusBadge`, `paint`) — **unchanged**, now documented as the toolbox |
| 2. Base | `RunComponent` class + `defineComponent` + the registry + `TemplatePage` | `registry.js`, `component.js`, `template-page.js`, `template-api.js`, `field-types.js` |
| 3. Concrete | built-in components; extend `RunComponent` or just call helpers | `components/*.js` |
| 4. Declarative | a section whose `options` configure a built-in (`table`, `kv`, `media`, `files`); no JS | template JSON |
| 5. User JS | opt-in, same-origin ES module (§9.6) | `config_home()/run-components/` |

### 9.2 Component contract

```js
// static/runs/components/<id>.js — the module's default export is the definition
export default {
  id: "kv",                  // ^[a-z][a-z0-9-]*$ built-in; third parties must contain a dot: "acme.heatmap"
  version: 1,                // integer; sections may pin it with `v`
  accepts: {                 // JSON-schema subset for section.options (types: string|number|boolean|enum|string[]|object[])
    fields: { type: "string[]", required: true },
  },
  needs: [],                 // capability flags: "live" = only in the current (writable) workspace, e.g. W&B fetch
  render(el, ctx) {          // el: an empty <div class="section-body"> owned by the component
    return { update(ctx) {}, refit() {}, destroy() {} };   // all three optional; the return value itself may be omitted or a Promise
  },
};
```

`ctx` (frozen; replaced by `update(ctx)` after a save or language change):

| Member | Meaning |
|---|---|
| `ctx.run` | the run detail object (`GET /api/runs/{id}`) |
| `ctx.template`, `ctx.section`, `ctx.options` | resolved template, this section, its options with defaults applied |
| `ctx.value(key)` | base field or flat metadata value; `ctx.fieldDef(key)` the template's field |
| `ctx.t(key, params)`, `ctx.label(Label)`, `ctx.lang` | i18n |
| `ctx.format(key \| def, value)` | field-type text/HTML formatting (twin of the Python one) |
| `ctx.ws`, `ctx.readonly` | linked-workspace key or `null`; read-only flag |
| `ctx.api` | `{get(path, opts), url(path)}`; adds `?ws=` and the abort signal |
| `ctx.signal` | `AbortSignal` ended when the page goes away |
| `ctx.helpers` | `{ esc, h, prose, copyText, copyMessage, enhanceTables, fitTable, refitTable, openImage, createDiagramCanvas, openDiagramDialog, typesetMath, renderPlot, statusBadge }` |
| `ctx.theme` | `{ palette(), onChange(cb) -> off }` |
| `ctx.emit(name, detail)` | bubbles a `CustomEvent` from `el`; names `expnote:refit`, `expnote:changed` |

Rules (the existing CSP rules apply to every file under `static/runs/**`, nested ones included): no inline `style`/`onclick`, no `eval`/`new Function`, no external URLs; text through text nodes or `esc`; measured sizes through CSSOM (`withStyle`);
markup uses `data-i18n` or `bind` for language switches; math through `typesetMath`; theme through CSS variables / `ctx.theme`. Components never write data in Phase 1.

### 9.3 Base class and registry

```js
// component.js
export class RunComponent {
  static id; static version = 1; static accepts = {}; static needs = [];
  constructor(ctx) { this.ctx = ctx; }
  render(el) {}                              // override
  update(ctx) { this.ctx = ctx; }            // default: remember; override to redraw
  refit() {} destroy() {}
}
export function defineComponent(classOrDef) → def   // normalises a class into the plain definition object

// registry.js
define(def, { replace = false })   // throws on a duplicate id unless replace; validates the id grammar and `accepts`
get(id) → def | null
list() → [{ id, version, origin: "builtin" | "user", accepts, needs }]
mount(section, el, ctx) → Promise<{ destroy() }>   // never throws: unknown id → placeholder `.run-unavailable` (runs.tpl.unavailable);
                                                    // a version mismatch → runs.tpl.unavailableVersion; an exception → runs.tpl.componentError
                                                    // a `live` component in a read-only workspace → not mounted
```

`components/index.js` is the only file that lists built-ins (`import … ; registry.define(…)` per component). Adding a built-in = a new `components/<id>.js` + one line there.

### 9.4 Page

`TemplatePage extends RunsPage`: fetches `GET /api/runs/{id}`, resolves the template from `/api/run-templates` (cached per workspace; re-read on a template error), builds the hero, then for each section whose `when` holds: a `<section class="markdown">`
with an `<h2>` from the title and the component body (`region: "after"` goes after `.run-sections`). It owns the edit form (fields = sections with `editable`, order = section order, `edit.rows`), the dirty guard, the `409` banner and `expected_updated_at`, exactly as `RunRecordPage` does today.
`hide` removes sections whose `options.field` is hidden. `labels` override the `<h2>` of base-field sections. For `ml-rl` the produced markup must equal the baseline (`tests/research/js/runs_baseline.mjs`).

### 9.5 Built-in components

| id | `accepts` (options) | Data |
|---|---|---|
| `text` | `field` | base field, server `*_html` (the `data-math-text` paragraph of today) |
| `markdown` | `field` | `analysis_html` through `prose()` (KaTeX, Mermaid, figures) |
| `metadata` | `exclude_prefixes?`, `only_prefixes?` | `metadata` object; keeps the `wandb_url` link behaviour of today |
| `metrics` | `source: "wandb" \| "tensorboard"` (`needs: ["live"]`) | existing `/api/runs/{id}/wandb`, `/tensorboard`; keeps today's element ids (`wandbFetch`, …) |
| `kv` | `fields: string[]` | template field defs + values; typed formatting (qty, ratio+CI, enum, list, table, ref-*, url) |
| `table` | `field` **or** `artifact_kind`; `columns` | a `table` field, or `/rows` of an artifact; sort, filter, outcome chips; media cells via `base_artifact` (directory artifact) |
| `media` | `artifact_kinds`, `layout: "grid" \| "list"` | `artifacts[].media`; image → viewer, video → `<video>`, pdf → link, remote → link; missing file → a "missing" state |
| `files` | `artifact_kinds`, `fields?` | file chips: path, size, hash state, copy path, viewer links |
| `rig-card` | `field` | `/api/rigs/{id}/revisions/{rev}`; "newer revision" note |
| `docs` | — | related-docs table (today's `docTable`) |

Not in Phase 1 (reserved ids): `chart` (declarative Plotly spec from CSV/artifact), `compare`, `matrix`, `outcome-grid`, `zoom-panel`, `relations`.

### 9.6 User components (Phase 3, opt-in; the contract is fixed now)

- Location: `config_home()/run-components/<file>.js` only. **Never** read from a workspace directory, a template, or a pack.
- Opt-in setting `config_home()/run-components.json`: `{"kind": "expnote-run-components", "schema_version": 1, "enabled": false, "components": [{"id": "acme.heatmap", "file": "heatmap.js", "sha256": "<hex>"}]}` — `enabled` defaults to `false`, like `custom_css_enabled`.
- The server serves `/research/run-components/<file>` only when `enabled`, the file is listed, and its digest still matches (re-hashed on every serve); otherwise `404`. Same CSP as everything else (`script-src` falls back to `'self'`, so no CSP change).
- Settings lists each file with its hash; CLI `run-components list|enable|disable|trust FILE|reset` with audit events `run-components.*` in `config_home()/events.jsonl`; safe mode `?safe_components=1`.
- A user module's default export is the same definition object (§9.2), registered with `origin: "user"` and a **dotted id**. It runs with full page privileges: this is the same trust level as `custom.css` and doc-chart `python` scripts, and it is documented as such.
- Templates reference user components like any other: `"component": "acme.heatmap"`. When the opt-in is off, the section shows the "unavailable" placeholder.

### 9.7 File layout

```text
static/runs/
  index.js                   route table (owner C). Adds `/research/runs/components/index.js` import once
  registry.js  component.js  template-page.js  template-api.js  field-types.js  user-components.js (stub in Phase 1)
  components/
    index.js                 imports and registers every built-in + loads components.css once
    components.css           @layer runs { .runs-view … } rules for components (same rules as runs.css)
    text.js markdown.js metadata.js metrics.js kv.js table.js media.js files.js rig-card.js docs.js
```

The static router already serves nested files of `static/runs/` (`rglob`), so no router change.

---

## 10. i18n

- Existing catalogs: `i18n-runs-{en,zh,mixed}.js`, golden `tests/research/js/i18n-runs.golden.json` (keys that `mixed` overrides).
- Template-specific words live **inline in the template** (§3.1 Label). Catalog keys are for UI chrome only, under these namespaces (lane E adds exactly this set in en/zh/mixed; lanes C/D use only these keys):

| Key | English |
|---|---|
| `runs.tpl.unavailable` | `Component "{id}" is not available.` |
| `runs.tpl.unavailableVersion` | `Component "{id}" needs version {v}.` |
| `runs.tpl.componentError` | `Component "{id}" failed: {message}` |
| `runs.tpl.templateFallback` | `Template "{id}" was not found; showing the default.` |
| `runs.tpl.rowLabel` / `runs.tpl.colLabel` | `Rows` / `Columns` (benchmark corner when a template gives none) |
| `runs.cmp.empty` | `Nothing recorded.` |
| `runs.cmp.kv.definitions` | `Definitions` |
| `runs.cmp.table.empty` | `No rows.` |
| `runs.cmp.table.truncated` | `Showing {shown} of {total} rows.` |
| `runs.cmp.table.filter` | `Filter` |
| `runs.cmp.table.tooLarge` | `This table is too large to show.` |
| `runs.cmp.media.empty` | `No media attached.` |
| `runs.cmp.media.missing` | `File not found` |
| `runs.cmp.media.outside` | `File is outside the allowed folders` |
| `runs.cmp.media.remote` | `Open link` |
| `runs.cmp.media.openPdf` | `Open PDF` |
| `runs.cmp.files.empty` | `No files recorded.` |
| `runs.cmp.files.copyPath` | `Copy path` |
| `runs.cmp.files.hashOk` / `.hashChanged` / `.hashNone` | `Hash matches` / `File changed` / `No hash recorded` |
| `runs.cmp.files.size` | `{size}` (formatted bytes) |
| `runs.cmp.rig.revision` | `Rig {id} · revision {rev}` |
| `runs.cmp.rig.newer` | `A newer revision ({rev}) exists.` |
| `runs.cmp.rig.missing` | `Rig {id} was not found.` |
| `runs.cmp.rig.deleted` | `This rig was deleted.` |
| `runs.field.ratio.ci` | `{method} {level}% CI` |
| `runs.field.ratio.noCi` | `CI method not available` |
| `runs.field.bool.yes` / `.no` | `yes` / `no` |

Status labels: `enum.run.<status>` stays; a template's `statuses[].label` wins when present.

---

## 11. Back-compat rules and the Phase 0 baseline

1. **No behaviour change for `ml-rl`.** CLI `--json` of `run add|show|list`, `topic add|list`, `artifact add|list`, the run note and MOC Markdown, the run page markup, the run list columns, the status badge markup, the status filter, and `events.jsonl` types stay byte-identical (the omit-when-empty rule of §2.2).
2. New web payload keys are additive (§7.2). The baseline checks a **superset** of the documented keys for web and **exact** keys for CLI and Markdown.
3. Soft-deleted runs/artifacts/rigs never appear in lists, queries, projections or file routes.
4. Older expnote builds open newer workspaces (extra columns/tables are ignored) and ignore `metadata` keys they do not know. Newer builds open old workspaces unchanged (`topics.template` NULL).
5. Projection for non-default templates may add `## <heading>` blocks inside the existing `expnote:managed` block between `## Metadata` and `## Related Docs`; the `## Analysis` block with its `expnote:analysis` markers is never moved or renamed; `expnote:moc-table` markers are untouched. Phase 2.
6. Template read errors never break a page, a CLI command, or the server: fallback to `ml-rl`, report in `errors`/`template_error`.
7. Tests use temp homes (`conftest.py`), synthetic ids (`mockid`), and never the real config/data homes.

**The baseline (Phase 0, frozen until the switch-over PR, §13):**

| File | Pins |
|---|---|
| `tests/test_run_templates_baseline.py` | CLI JSON shapes and event types; run note + MOC projection (exact text, timestamp-normalised); Analysis round-trip; soft-delete hiding; web payload keys; PATCH contract; run-list/status/section source facts; nested-static-file rules |
| `tests/research/js/runs_baseline.mjs` | `paintView` section order, i18n keys, panel ids, edit-form dirty fields, list columns and `data-col`/`data-cell` hints, status badge markup |
| `tests/test_run_templates_contract_doc.py` | parses this page's JSON examples for the other tests; robotics presets share one library |
| `tests/test_run_templates_resolve.py` | every JSON example resolves through the product code like the reference merge |

---

## 12. How others extend this (summary)

| Goal | Do this | Needs code? |
|---|---|---|
| New domain, existing components | add `run-templates/<id>.json` (project or user dir) with `extends: "ml-rl"` or any other | no |
| Relabel/hide base fields, list columns, statuses | edit `labels`, `hide`, `list`, `statuses` | no |
| New field type (in-repo) | `register_field_type(...)` + JS twin entry | yes |
| New built-in component (in-repo) | `components/<id>.js` + one line in `components/index.js` | yes |
| Own component, not in the repo | user JS module (§9.6), opt-in | yes, trusted |
| Per-domain record kind | follow the rig pattern (§5): table + CLI + routes behind the two hooks | yes |

---

## 13. Phase plan, lanes and file ownership

### 13.1 Phases

- **Phase 0 (this change)**: this page + the baseline tests. No behaviour change.
- **Phase 1 (this contract's target)**: templates as data (`ml-rl`, `robotics*`), `topics.template`, rig record, artifacts end to end (media route, hash, rows), the component registry + the built-ins of §9.5, template-driven run page/list/status/benchmark labels, `/api/run-templates`, docs and i18n.
- **Phase 2**: source-agnostic compare and `compare`/`matrix`/`outcome-grid`/`zoom-panel` components; `run-template new|export|import|reset`, Settings editor, template-driven projection (`markdown.py`), `chart` component, derived (declarative) field types, `expnote.run_field_types` / `expnote.run_templates` entry points, editing template fields in the Web UI, Clopper–Pearson.
- **Phase 3**: user JS components (§9.6); adapter registry for non-ML data sources.

### 13.2 Phase 1 order

1. **Skeleton (lane A, merges first, small).** Creates every file below as an importable stub (empty Typer apps, empty routers, a registry that defines nothing, an empty `components/index.js`), the DDL of §2.2, the two hooks of §8.1, and empty `data/*.json` placeholders. After this merge each lane edits only its own files.
2. **Lanes A, B, R, C, D, E in parallel** on the skeleton.
3. **Switch-over (lane C, last).** Replaces the old inline sections of `run-page.js` with `TemplatePage` for all templates, deletes the extracted code, and replaces `runs_baseline.mjs` with an equivalent that asserts the same facts on the new DOM. Lane D's components land before it.
4. Merge order: skeleton → A → B → R → D → E → C (switch-over). Lanes rebase on `main`; a lane never edits a file another lane owns.

### 13.3 Lanes and exclusive ownership

| Lane | Scope | Owns (exclusive) |
|---|---|---|
| **A** Python core | schema, layered resolution, `extends`, field types, topic attach, CLI glue, web payload additions, DDL, hooks, agent guide | `expnote/db.py`, `expnote/cli.py`, `expnote/web.py`, `expnote/ext_cli.py`, `expnote/ext_web.py`, `expnote/run_templates/{__init__,schema,resolve,fields,cli,web}.py`, `expnote/run_templates/data/ml-rl.json`, `tests/test_run_templates_{schema,resolve,fields,cli,api}.py`, `tests/test_topic_template.py`, `tests/test_artifact_hash.py` |
| **B** Media backend | file/info/rows routes, confinement, Range, roots config, `artifact verify`, `run-media` CLI | `expnote/run_media/**`, `tests/test_run_media_*.py` |
| **R** Rig + robotics | rig store/CLI/routes; the four robotics template files | `expnote/rigs/**`, `expnote/run_templates/data/robotics.json`, `…/robotics-policy-eval.json`, `…/robotics-control-tuning.json`, `…/robotics-field-trial.json`, `tests/test_rigs*.py`, `tests/test_run_templates_robotics.py` |
| **C** JS framework + pages | registry, base class, `TemplatePage`, template API client, JS field types, route table, run page, list pages, status, benchmark labels, the switch-over | `static/runs/{index,registry,component,template-page,template-api,field-types,user-components,run-page,layout,list-pages,benchmark-page,page,runs}.{js,css}`, `tests/research/js/{runs_registry,runs_template_page,runs_list_columns}.mjs`, `tests/research/test_runs_template_js.py` |
| **D** Components | built-in components, component CSS, the one trusted-image pattern | `static/runs/components/**`, `expnote/research/static/ui.js` (**one added line**: the §6.6 pattern), `tests/research/js/components_*.mjs`, `tests/research/test_run_components_js.py` |
| **E** i18n, docs, demo | catalogs and golden, user docs (en + zh parity), demo export seeds | `expnote/research/static/i18n-runs-{en,zh,mixed}.js`, `tests/research/js/i18n-runs.golden.json`, `docs/scripts/export_demo_app.py`, `docs/**` **except** `docs/design/run-templates.md` |

Shared-file rules: `db.py`, `cli.py`, `web.py` have **one** owner (A). B, R and the template CLI/web modules plug in only through `register(app, groups)` / `build_router(ctx)`. `runs/index.js` has one owner (C). `ui.js` takes the single line from D. `runs.css` is C's; component styles go in `components/components.css` (D).

### 13.4 Files nobody may touch in Phase 1

`expnote/markdown.py` (projection, Phase 2); `expnote/research/themes.py`, `web_routes.py`, `app_shell.py`, `research.html`, `research.css`, `research.js`; `table.js`, `image-viewer.js`, `diagram-canvas.js`, `mermaid-view.js`, `page-view.js`, `math.js`, `i18n-core-*`, `i18n-common-*`; `expnote/wandb_live.py`, `tensorboard_live.py`, `doc_charts.py`, `adapters/`; the whole `expnote/research/` Python package other than what is listed above; `docs/design/*` other than this page; the three baseline files of §11 (until the switch-over PR); the other pinned tests (`tests/test_cli.py`, `test_web.py`, `test_runs_shell.py`, `test_markdown.py`, `test_runs_markdown.py`) — they must stay green unmodified.

### 13.5 Per-lane acceptance

Every lane: focused tests for its files; the baseline and the pinned tests stay green; `ruff check .` clean; synthetic data only; new CLI commands have `--json`, deterministic output and audit events where mutating.

- **A**: `ml-rl` and the three presets load and resolve; `extends`/`use`/cycle/unknown-key/shadow tests; a topic with `--template` round-trips and `topic list --json` is byte-identical when unset; `/api/run-templates` matches §7.1 and is deterministic; `template_id` additions per §7.2; `artifact add --hash`.
- **B**: every confinement rule of §6.3 has a negative test (`..`, symlink out, absolute path outside roots, `http` uri, wrong extension, deleted artifact, other run's artifact, directory `?path=` escape); Range cases of §6.4; headers asserted; roots CLI + audit event; the doc-asset route is unchanged.
- **R**: rig revisions immutable, same-hash revise is a no-op, canonical hash stable, soft delete keeps revisions readable, events written; the four JSON files are the §3.4 blocks verbatim and pass lane A's validator.
- **D**: each component has a Node test with the DOM shim; `ctx` contract used only through the documented members; no CSP-unsafe constructs (the static-rules test covers `components/**`).
- **C**: registry tests (duplicate id, placeholder paths, version mismatch, error isolation); `ml-rl` page and list equal the baseline; read-only workspace hides `live` sections; a template error renders the default.
- **E**: the §10 key set exists in all three catalogs; golden updated; zh docs mirror the English ones (`docs/scripts/check_parity.py` passes); `_seeds` has `/api/run-templates`.

### 13.6 Allowed changes to the baseline

Phase 1 may change a baseline assertion only for what this page documents: the additive web keys of §7.2, the `artifacts` extra keys, and the switch-over replacement of `runs_baseline.mjs`. Anything else is a regression.

---

## 14. For the user to confirm

1. **Flat dotted keys** (`robotics.success`) instead of nested objects: required by `run query --where`; structured values still nest inside one key.
2. **Template ids**: `robotics` (abstract), `robotics-policy-eval`, `robotics-control-tuning`, `robotics-field-trial`; the names `policy_eval`/`control_tuning`/`field_trial` are kept as `preset` tags.
3. **Wilson 95 %** as the only Phase 1 CI method; Clopper–Pearson later.
4. **Media roots**: files outside the workspace need a user-level root (`run-media add-root`); workspaces cannot widen it.
5. **`SCHEMA_VERSION` stays 6**; the migration is additive.
6. **PDF** is served without a sandbox CSP and opened in a new tab; revisit if a viewer misbehaves.
7. Template fields are edited through the CLI in Phase 1 (the Web `PATCH` is unchanged); Web editing is Phase 2.
8. The per-trial table is an artifact of kind `trials` (`.jsonl` or `.csv`); the success `k/n` is stored in metadata and not derived from it (a consistency warning is Phase 2).
