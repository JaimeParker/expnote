(zh-tutorial-experiments)=

# 记录实验与 benchmark

这篇教程是 expnote **功能 1**：**Run Registry** 的完整示例。你从零记录一个小型
训练研究——run、一份带 CSV 图表源的分析文档，以及一个任务 × 算法 benchmark
矩阵——然后查询、对比、校验它，最后把你的工作区与内置样例比较。

Run Registry 独立工作：不需要研究项目、方法论库或 vault。如果你只需要一份
可查询的运行记录，就停在这一层。

**适合谁：** 记录实验的人，以及负责登记实验的 agent。
**用时：** 10–15 分钟。

```{note}
内置样例是**合成数据**。六条 run 都带 `"synthetic": "true"` 标记（四条玩具 run
加两条机器人 run）；曲线遵循两种更新规则的教科书形状。玩具数字只用来走通流程，
说明不了任何真实训练的结果。
```

## 几个组成部分

- **工作区（workspace）** —— 一个 SQLite 登记库（`expnote.sqlite`）、它的
  `events.jsonl` 审计日志和 `config.toml`。用 `--workspace NAME` 选择已注册的
  工作区。
- **合集（Collection）** —— 一组有名字的 topic，最外层的分组。
- **Topic** —— 把回答同一个实验问题的 run 分到一组，例如
  *Pendulum reproduction*。
- **Run** —— 一条训练或评测记录：`Purpose`、`Relation`、`Result`、
  `Analysis`、带类型的 `Metadata` 以及一个状态。
- **分析文档** —— 合集层面的跨 run 文档，正文存在 SQLite 里；它的图表读取工作区
  `doc-assets/` 目录下的 CSV 或 NPZ 序列。
- **Benchmark** —— 工作区层面的任务 × 算法矩阵。每个单元格最多放一条
  finished/failed run；空格表示“还没跑”。

关系与基数表见 {doc}`../concepts/run-registry`；哪类事实存在哪个库里见
{doc}`../concepts/records-and-stores`。

## 从零搭建一个小型训练研究

用你自己的名字建一个工作区（`training-demo`），这样不会碰到别的东西。这项
研究在 `Pendulum-v1` 上比较 SAC 和 PPO，每个臂一条 run。

### 1. 初始化，分进合集，再加一个 topic

```console
$ expnote init --workspace training-demo
{"workspace": "training-demo", "workspace_dir": "…/workspaces/training-demo", …}

$ expnote collection add --workspace training-demo --collection-id control \
    --title "Control experiments"
{"id": "control", "title": "Control experiments", "summary": "", …}

$ expnote topic add "Pendulum reproduction" --workspace training-demo \
    --collection-id control --summary "SAC and PPO on one protocol"
{"id": "topic_…", "collection_id": "control", "title": "Pendulum reproduction", …}
```

`init` 也会创建一个默认合集；这里我们额外加一个命名合集（`control`），让分组
更明确。topic 之后可以选用一个 run 模板（{doc}`../guides/run-templates`）；这一个
用的是默认的 `ml-rl`。

### 2. 登记 run，再把它们更新为 finished 并写上结果

run 开始时先记为 `running`，结束时记下主要结果。每个 seed 单独一条 run。把
主要指标写进 `Result`，把解读写进 `Analysis`。

```console
$ expnote run add --workspace training-demo --collection-id control \
    --topic "Pendulum reproduction" --run-id sac00001 \
    --purpose "Check whether SAC reaches the target on Pendulum-v1" \
    --relation "Baseline for the PPO run" --status running \
    --meta arm=sac --meta env_id=Pendulum-v1 --meta seed=1
{"id": "sac00001", "topic_id": "topic_…", "purpose": "…", "relation": "Baseline for the PPO run", "result": "", "status": "running", "analysis": "", "metadata": {"arm": "sac", "env_id": "Pendulum-v1", "seed": "1"}, …}

$ expnote run add --workspace training-demo --collection-id control \
    --topic "Pendulum reproduction" --run-id ppo00001 \
    --purpose "Evaluate PPO on Pendulum-v1 with the same protocol" \
    --relation "Compare with [[sac00001]]" --status running \
    --meta arm=ppo --meta env_id=Pendulum-v1 --meta seed=1
Warning: this topic already has runs; consider `run add --from sac00001` …
{"id": "ppo00001", "topic_id": "topic_…", "status": "running", …, "metadata": {"arm": "ppo", "env_id": "Pendulum-v1", "seed": "1"}}

$ expnote run update sac00001 --workspace training-demo --status finished \
    --result "Mean return -168 over 10 evaluation episodes" \
    --append-analysis "Same evaluation setup for PPO."
{"id": "sac00001", …, "result": "Mean return -168 over 10 evaluation episodes", "status": "finished", "analysis": "Same evaluation setup for PPO.", …}

$ expnote run update ppo00001 --workspace training-demo --status finished \
    --result "Mean return -202 over 10 evaluation episodes" \
    --append-analysis "Same evaluation setup as SAC."
{"id": "ppo00001", …, "result": "Mean return -202 over 10 evaluation episodes", "status": "finished", "analysis": "Same evaluation setup as SAC.", …}
```

第二条 `run add` 的警告只是建议用 `run add --from sac00001` 复用 metadata；它不是
错误。`Relation` 里的 `[[sac00001]]` 在 Web UI 里会渲染成指向那条 run 的链接。

### 3. 添加一份由 CSV 支撑图表的分析文档

把 Markdown 正文写到一个临时文件。`{{ chart:… }}` 行是 Web UI 在读取时填入的
占位符。

```bash
cat > /tmp/training-body.md <<'NOTE'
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
  --body-file /tmp/training-body.md
```

输出确认了文档、它所属的合集和它引用的两条 run：

```text
{"id": "control-analysis", "collection_id": "control", "title": "SAC vs PPO control readout", …, "runs": [{"run_id": "sac00001", …}, {"run_id": "ppo00001", …}]}
```

一份分析文档属于**一个合集**，并且只能引用该合集里的 run。图表数据不在 SQLite
里，而在工作区目录下的 `doc-assets/<doc-id>/`：

```bash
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
```

每张图的 `source` 相对于该文档的资源目录；`x` 和 `y` 里的每一列都必须是数值。
CSV series 图不需要绘图库，序列过长时会自动降采样。只有当 `charts.json` 定义了
匹配的 `{{ chart:<id> }}` 占位符时，文档才会显示对应图表。

### 4. 建一个任务 × 算法 benchmark

声明两个任务和两个算法，把已完成的 run 链到对应单元格，然后打印矩阵：

```bash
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
```

最后一条命令的真实输出：

```text
                          SAC       PPO
Pendulum-v1               sac00001  ppo00001
MountainCarContinuous-v0  —         —
```

两个 `—` 单元格都是空的：那组比较还没跑。把别的 run 链到已占用的单元格会替换
原来的链接，而且只有 `finished` 或 `failed` 的 run 才能链接。

### 5. 查询、对比与校验

`run query` 接受作用于 run 列和 metadata 的受限 `--where` 条件，以及
`--order-by` 和 `--limit`：

```console
$ expnote run query --workspace training-demo --status finished \
    --where "metadata.env_id = 'Pendulum-v1'" --json
[{"id": "sac00001", …, "status": "finished", "metadata": {"arm": "sac", "env_id": "Pendulum-v1", "seed": "1"}, …}, {"id": "ppo00001", …}]
```

逐字段对比两条 run：

```console
$ expnote run diff sac00001 ppo00001 --workspace training-demo
Run A: sac00001
Run B: ppo00001
Fields:
  purpose: 'Check whether SAC reaches the target on Pendulum-v1' -> 'Evaluate PPO on Pendulum-v1 with the same protocol'
  relation: 'Baseline for the PPO run' -> 'Compare with [[sac00001]]'
  result: 'Mean return -168 over 10 evaluation episodes' -> 'Mean return -202 over 10 evaluation episodes'
  analysis: 'Same evaluation setup for PPO.' -> 'Same evaluation setup as SAC.'
Metadata:
  arm: 'sac' -> 'ppo'
```

按状态计数来自 `run stats`；`validate` 是只读的，检查登记库的结构：

```console
$ expnote run stats --workspace training-demo
group (status)  count
finished  2

$ expnote validate --workspace training-demo
{"ok": true, "counts": {"topics": 1, "runs": 2, "artifacts": 0, "benchmarks": 1}, "projection_conflicts": [], "stale_running_runs": [], "missing_required_metadata": []}
```

`"ok": true` 且各列表为空，说明登记库是一致的。

### 6. 在 Web UI 里打开它

```bash
expnote web --workspace training-demo --no-open
```

然后打开它打印的地址（默认 `http://localhost:8765/`）。有用的位置（把 hash 加
到该 URL 后面）：

- `#/collection/control` —— 合集和它下面的 topic *Pendulum reproduction*。
- `#/run/sac00001` —— 单条 run 页面：Purpose、Relation、Result、Analysis 以及
  带类型的 metadata。
- `#/doc/control-analysis` —— 分析文档和两张由 CSV 支撑的图表。
- `#/benchmarks`，再进 `#/benchmark/control-suite` —— 上面的矩阵；点已填充的
  单元格会跳到对应 run。

按 `Ctrl+C` 停止服务。各类文件的存放位置见
{doc}`../reference/storage-layout`，搬移工作区见
{doc}`../guides/backup-and-restore`。

## 与内置样例比较

`expnote demo init` 会在你的数据主目录下写出样例工作区 `ppo-runs`（以及独立的
研究项目 `ppo`，在 Research SOP 教程中介绍）。它的登记库比我们从零搭的研究
更大：

```console
$ expnote demo init
sample ready: <data home>/expnote/demos/trpo-to-ppo
project: ppo  workspace: ppo-runs
next: expnote check --project ppo ; expnote web --demo

$ expnote validate --workspace ppo-runs
{"ok": true, "counts": {"topics": 2, "runs": 6, "artifacts": 2, "benchmarks": 1}, "projection_conflicts": [], "stale_running_runs": [], "missing_required_metadata": [], "templates": [{"topic_id": "topic-arm-policy-eval", "template": "robotics-policy-eval", "error": null, "runs": []}]}

$ expnote benchmark matrix trpo-vs-ppo --workspace ppo-runs
                TRPO         PPO-clip    Adaptive-KL
Toy locomotion  t2p-trpo-s2  t2p-ppo-s2  —
Adaptive-KL     —            —           —
```

样例多出来的东西：

- **两个 topic、六条已完成的 run**（不是一个 topic、四条 run）：
  *Two-arm baseline* 带四条 `t2p-*` 玩具 run；*Arm policy evaluation
  (robotics)* 使用 `robotics-policy-eval` 模板，带 `rt-eval-a` 和 `rt-eval-b`
  —— 总共六条 run 和两个 artifact。
- **一个两任务 × 三算法的 benchmark**（`trpo-vs-ppo`）：行是 *Toy
  locomotion* 和 *Adaptive-KL*；列是 TRPO、PPO-clip 和 Adaptive-KL。只有
  *Toy locomotion* 行里 TRPO 和 PPO-clip 两格被链接；其余四格为空。它存储的
  summary 是 "Synthetic matrix: 2 tasks × 3 algorithms, 4 open cells"。
- **一份分析文档** `t2p-analysis`（"Two-arm analysis"），链接到四条玩具 run，
  带同样两张 CSV 序列图（`returns.csv`、`kl.csv`）。

样例那个独立的研究项目属于功能 2：一个 Blueprint，已批准 v1 旁边等着 v2 提案，
三个提议中的 Glossary 术语，已关闭的 `PLAN-001`（已批准、已冻结并绑定、已标注
证据、已确认结果）和草稿 `PLAN-002`，以及它第二个讨论 topic 里的开放轮次。那一
侧请从 {doc}`../sop/index` 开始。

`expnote demo reset` 重建样例；`expnote demo remove` 删除它和它的注册信息。

## 下一步

- {doc}`../concepts/run-registry` —— 基数、五个字段、模板，以及与研究工作区
  的命名冲突。
- {doc}`../guides/web-ui-runs` —— Run Registry 的每个页面、图表和编辑控件。
- {doc}`../guides/run-templates` —— 选择模板、rig、媒体和日志。
- {doc}`../runs/index` —— 功能 1 的入口。
