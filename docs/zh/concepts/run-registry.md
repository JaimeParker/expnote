(zh-run-registry)=

# Run 登记库

Run 登记库把一个问题回答好：*我们试过什么，它们怎么比？* 它是一个 SQLite 数据库，
结构小而固定，而且单独就能用——不需要科研项目、方法记录库或 vault。

## 形状：ER 图

```text
Workspace（一个 expnote.sqlite）
├── Collection 1 ──< Topic 1 ──< Run
│   │                   │
│   │                   └── 0..1 Run 模板（默认：ml-rl）
│   └──< Analysis doc ── 引用 0..* Run（同一 Collection 内）
└── Benchmark（工作区级，不属于任何 collection）
    ├── Task        （行）
    ├── Algorithm   （列）
    └── Cell        （一个 Task × 一个 Algorithm）──0..1 Run（finished 或 failed）
```

## 基数与作用域

| 关系 | 基数 | 规则在哪里强制执行 |
| --- | --- | --- |
| Workspace → Collection | 一对零或多 | collection 住在同一个工作区数据库里 |
| Collection → Topic | 一对零或多 | 每个 topic 有一个 `collection_id` 外键 |
| Topic → Run | 一对零或多 | 每条 run 有一个 `topic_id` 外键；run 通过 topic 继承 collection |
| Run → Collection | 多对一（经由它的 topic） | run 没有单独的 collection 归属 |
| Topic → Run 模板 | 每个 topic 零或一个（默认 `ml-rl`） | 在 topic 上选择模板 |
| Analysis doc → Collection | 多对一（每篇文档恰好属于一个 collection） | `docs.collection_id`；`expnote doc add` 需要 `--collection-id` |
| Analysis doc ↔ Run | 多对多，但仅限文档所属 collection 内的 run | `doc_runs` 连接表（`UNIQUE(doc_id, run_id)`）；CLI 拒绝引用其他 collection 的 run |
| Benchmark → Task / Algorithm | 一个 benchmark 有多行和多列 | benchmark 是工作区级的，没有 `collection_id` |
| Cell → Run | 每个 `(benchmark, task, algorithm)` 格子至多放一条 run；再链一条会替换原链接 | `benchmark_cells` 有 `UNIQUE(benchmark_id, task_id, algo_id)`，CLI 只接受 `finished` 或 `failed` 的 run |
| Run ↔ Cell | 同一条 run 可以出现在多个格子里 | 数据库 schema 不禁止 |

**空格子**本身也是信息：它是你还没跑的那组对照。**一条 run 恰好属于一个 topic**，
**一个 topic 恰好属于一个 collection**；更深层的嵌套是故意没有的。

## 一条 run 的五个字段

`Purpose`、`Relation`、`Result`、`Analysis` 和 `Metadata` 是 `expnote.sqlite`
里 run 行上的列或 JSON。`Status`（`running`、`finished`、`failed`）是单独的列。
方法论里的 Plan/Evidence/Result 流程不会自动填写这些字段。

| 字段 | 住在哪里 | 谁来写 |
| --- | --- | --- |
| `Purpose` | SQLite 里的 `runs.purpose` | 通过 `expnote run add/update` 记录或修改 run 的人（用户或 agent），或在 Web UI 的 run 页上编辑 |
| `Relation` | `runs.relation` | 同上；`[[run_id]]` 引用会渲染成指向该 run 的链接 |
| `Result` | `runs.result` | 同上；一个头条指标加上它的评测口径 |
| `Analysis` | `runs.analysis` | 同上；逐 run 的观察，可用 `--append-analysis` 随时间追加 |
| `Metadata` | `runs.metadata_json` | 同上；通过 `--meta key=value` 或 `--meta-json` 写入带类型的 JSON；模板负责校验和展示它 |

示例：

```bash
expnote run add --workspace my-runs --collection-id main \
  --topic "Pendulum reproduction" --run-id sac00001 \
  --purpose "Check whether SAC reaches the target on Pendulum-v1" \
  --relation "Baseline for the PPO run" --status running \
  --meta arm=sac --meta env_id=Pendulum-v1 --meta seed=1

expnote run update sac00001 --workspace my-runs --status finished \
  --result "Mean return -168 over 10 evaluation episodes" \
  --append-analysis "Same evaluation setup for PPO."
```

`run query` 按状态、topic、collection 和 metadata 过滤；`run stats` 做汇总；
`run diff` 逐字段比较两条记录。`run delete` 是软删除：记录从列表、查询、
benchmark 和投影里消失，而行本身留着，供审计。

## 分析文档与图表

**分析文档**是存在登记库里的跨 run 总结。它属于**一个 collection**，可以引用
**同一 collection 里**的零个或多个 run；同一条 run 也可以被多篇文档引用。

```bash
expnote doc add --workspace my-runs --doc-id two-arms --collection-id main \
  --title "Two-arm analysis" --run-id sac00001 --run-id ppo00001 \
  --body-file body.md
```

Markdown 正文存在 SQLite 里。正文里的图表占位符写作 `{{ chart:<id> }}`，而图表
定义和数据住在工作区目录下文档旁边的 `doc-assets` 里：

```text
<workspace-dir>/doc-assets/<doc-id>/
  charts.json
  returns.csv
  kl.csv
```

`charts.json` 是一个 JSON 数组，里面是图表对象。`series` 图表读取 `.csv` 或
`.npz` 数据源，并指定 `x` 和 `y` 列；数据由 Web UI 渲染（CSV 序列不需要任何
绘图库；`.npz` 需要 numpy）。内置示例自带 `t2p-analysis`：一篇 collection 级
文档，引用它的四次玩具 run，并用 `returns.csv` 与 `kl.csv` 画图。

## Benchmark

**benchmark** 是工作区级的矩阵：**任务是行，算法是列**，每个有内容的格子链接
一条 run。

```bash
expnote benchmark add --workspace my-runs --benchmark-id suite --title "Control suite"
expnote benchmark task add suite --workspace my-runs --title Pendulum-v1
expnote benchmark algo add suite --workspace my-runs --title SAC
expnote benchmark link suite sac00001 --workspace my-runs \
  --task Pendulum-v1 --algo SAC
expnote benchmark matrix suite --workspace my-runs
```

- 格子只接受 `finished` 或 `failed` 的 run。
- 再往同一个格子里链一条 run 会**替换**原链接，所以格子里永远是你要的那条。
- 空格子表示“还没跑”。内置示例的 `trpo-vs-ppo` 有两个任务 × 三个算法，两个
  格子填了，四个空着。

benchmark 没有 collection：它作用于整个工作区。相比之下，文档属于一个 collection。

## Run 模板

topic 可以选择一个 **run 模板**（`expnote topic add ... --template ID`；默认是
`ml-rl`）。模板会改变带类型 metadata 的校验，以及 run 页显示哪些区块、列表列和
状态标签；它不会改变一条 run 的五个基础字段。示例里的第二个 topic 给它那两次
机器人 run 应用了 `robotics-policy-eval`。如何选模板见
{doc}`../guides/run-templates`，如何写自己的模板见
{doc}`../guides/run-templates-extending`。

:::{note}
**两种 topic。** **Runs 的 topic**（本页所讲）是一个 collection 内对 run 的分组，
存在 run 工作区里。**方法论讨论 topic**（discussion topic）是科研项目里一个带日期
的容器（`YYYYMMDD_<slug>`），保存轮次、文档和批注，存在方法记录库里。两者从不
共用 id 或表。见 {doc}`documents-and-rounds`。
:::

:::{note}
**三种叫做 Analysis 的东西。** （1）run 行上的逐 run `Analysis` 字段（对那次执行
的评论）。（2）**Runs 分析文档**——上面讲的 collection 级、带图表的总结。
（3）**研究汇总 Analysis**——科研 SOP 里跨 Result 综合的项目级总览文档。见
{doc}`evidence-result-analysis`。
:::

## 工作区

一个工作区就是一个登记库：`expnote.sqlite`、`events.jsonl` 以及文档资源，位于
`~/.local/share/expnote/workspaces/<name>/`。

```bash
expnote init --workspace my-runs
expnote workspace list
expnote workspace use my-runs        # 之后的命令默认用它
expnote run list                     # 不需要再写 --workspace
expnote workspace pack my-runs.tar.gz    # 搬到另一台机器
expnote workspace unpack my-runs.tar.gz
```

`--workspace <name>` 和 `--workspace-dir <path>` 可以在任何命令上覆盖活跃工作区，
脚本里应该这样写，而不是依赖状态。工作区不需要别的东西：科研项目可以稍后按
名字关联它（`expnote project init --workspace my-runs`），不必搬动任何 run 记录。
SOP 的执行步骤用 `expnote exec advance EXEC --to running --run RUN_ID` 绑定
已存在的 run；见 {doc}`../sop/index`。

## Web UI

`expnote web` 在 `/` 提供这个登记库：collection、topic、run、带图表的分析文档，
以及可点击格子的 benchmark 矩阵。它是同一批 SQLite 行之上的视图——它提供的每个
动作背后都有命令，`--json` 打印的是同一份数据。导览见
{doc}`../guides/web-ui-runs`；文件放在哪里见
{doc}`../reference/storage-layout`。

## 接下来

- {doc}`../tutorials/experiments` —— 从零记录一项小型研究，再和示例对比。
- {doc}`../runs/index` —— 功能一的入口。
- {doc}`records-and-stores` —— 登记库如何和研究存储相接。
- {doc}`../guides/run-templates` —— 模板、rig 与媒体。
