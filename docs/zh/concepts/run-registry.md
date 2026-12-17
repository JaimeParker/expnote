(zh-run-registry)=

# run 登记库

run 登记库把一个问题回答好：*我们试过什么，它们怎么比？* 它是一个结构固定的
SQLite 数据库。

## 结构

```text
工作区
└── 合集           一组有名字的 topic（“Control experiments”）
    └── topic      一个实验问题（“Pendulum reproduction”）
        └── run    一次执行：一个 seed、一份配置、一个结果（“sac00001”）
            ├── artifact    这次 run 产出的文件
            ├── relation    “compare with [[sac00001]]”
            └── metadata    algo=sac、env_id=Pendulum-v1、seed=1

工作区
├── 分析文档        覆盖多个 run 的总结，带图表
└── benchmark      任务（行）× 算法（列），每个格子链接一次 run
```

一次 run 只属于一个 topic，一个 topic 只属于一个合集。层级就到这里，这是故意的：
再往下叠，就等于把目录树编码进数据库，以后想从别的角度看都不方便。

## 一次 run 的字段

| 字段 | 该写什么 | 例子 |
| --- | --- | --- |
| `Purpose` | 这次 run 要回答的那个具体问题 | “Check whether SAC reaches the target on Pendulum-v1” |
| `Relation` | 和什么比，用 `[[run_id]]` 链接 | “Baseline for [[ppo00001]]” |
| `Result` | 主要数字**和**评估口径 | “Mean return -168 over 10 evaluation episodes” |
| `Analysis` | 你的观察，可以随时间追加 | “Synthetic example; matched protocol for PPO.” |
| `Metadata` | 以后要查询的机器可读键 | `algo=sac`、`env_id=Pendulum-v1`、`seed=1` |
| `Status` | `running`、`finished` 或 `failed` | `finished` |

给每次 run 一个你能手打出来的稳定 id：用某个训练跟踪平台时，直接用它的 run id
最省事（`expnote run add --run-id …`）。不同 seed 就分开记录，跨 seed 的总结写进
分析文档，而不是去改某一条记录。

`[[sac00001]]` 这种方括号写法会在 Web UI 里渲染成指向该 run 的链接，于是
Relation 一栏不只是说明，还能当导航用。

```bash
expnote run add --workspace my-runs --collection-id main --topic "Pendulum reproduction" \
  --run-id sac00001 --purpose "Check whether SAC reaches the target on Pendulum-v1" \
  --status running --meta algo=sac --meta env_id=Pendulum-v1 --meta-json seed=1

expnote run update sac00001 --workspace my-runs --status finished \
  --result "Mean return -168 over 10 evaluation episodes" \
  --append-analysis "Same evaluation setup for both arms."

expnote run query --workspace my-runs --status finished \
  --where "metadata.env_id = 'Pendulum-v1'" --json
```

`run query` 按状态、topic、合集和 metadata 过滤；`run stats` 做汇总；`run diff`
逐字段比较两条记录。`run refresh` 会去训练跟踪平台重读一次状态，`run delete`
只是把记录藏起来而不销毁：被删除的 run 会从列表、查询、benchmark 矩阵和投影中
消失。

## 模板：同一种记录，不同的领域

每个 topic 都可以指定一个**运行模板**（`expnote topic add … --template ID`）。上面的
记录结构不变；模板只是增加类型化的 metadata 字段、选择 run 页面显示哪些区块，并替换
部分用词。没有指定模板的 topic 使用默认的 `ml-rl`，也就是现在的页面。例如机器人评测
会把成功率记成带置信区间的 `k/n`、把控制指标连同它们的定义一起记录，并引用带版本的
rig。见 {doc}`../guides/run-templates`。

## 分析文档

分析文档是存在登记库里的跨 run 总结：Markdown 正文、关联的 run，以及**用数据
定义的**图表（而不是图片）。

```bash
expnote doc add --workspace my-runs --doc-id two-arms --collection-id main \
  --title "Two-arm analysis" --run-id sac00001 --run-id ppo00001 \
  --body-file body.md
```

正文里 `{{ chart:returns }}` 标出画图的位置。图表在工作区的
`doc-assets/<doc-id>/charts.json` 里声明：

```json
[
  {
    "id": "returns",
    "title": "Episode return",
    "type": "series",
    "source": "returns.csv",
    "x": "step",
    "y": ["sac", "ppo"]
  }
]
```

`series` 读同目录下的 CSV。因为图表是数据，图背后的数字和文档一起被版本化，渲染
也不依赖任何绘图库。`expnote demo init` 自带一个例子：文档 `t2p-analysis`，配
`returns.csv` 和 `kl.csv`。

## benchmark

benchmark 就是矩阵：**任务是行，算法是列**，每个有内容的格子链接一次 run。

```bash
expnote benchmark add --workspace my-runs --benchmark-id suite --title "Control suite"
expnote benchmark task add suite --workspace my-runs --title Pendulum-v1
expnote benchmark algo add suite --workspace my-runs --title SAC
expnote benchmark link suite sac00001 --workspace my-runs \
  --task Pendulum-v1 --algo SAC
expnote benchmark matrix suite --workspace my-runs
```

两个行为值得记住：

- 一个格子只放一次 run。往同一个格子里再链一次会**替换**掉原来的链接，所以格子
  里永远是你要的那一次。
- 空格子本身就是信息：那是你还没做的对照。内置示例里 `Adaptive-KL` 那一列就是
  空的。

## 工作区

一个工作区就是一个登记库：一个数据库、一份审计日志、一套文档资源，位于
`~/.local/share/expnote/workspaces/<name>/`。按项目分，或者按你实际关心的范围分；
一个科研项目可以按名字关联多个工作区。

```bash
expnote workspace list
expnote workspace use my-runs        # 之后的命令默认用它
expnote run list                     # 不需要再写 --workspace
expnote workspace pack my-runs.tar.gz    # 搬到另一台机器
```

`--workspace <name>` 和 `--workspace-dir <path>` 可以在任何命令上覆盖活跃工作区，
脚本里应该这样写，而不是依赖状态。

## Web UI

`expnote web` 在 `/` 提供这个登记库：run 列表与筛选、单个 run 的页面、带图表的
文档页，以及可以点格子的 benchmark 矩阵。它是同一批行之上的视图——它提供的每个
动作背后都有命令，`--json` 输出的就是同一份数据。

## 接下来

- {doc}`../tutorials/experiments` —— 一次坐下来把它从头搭一遍。
- {doc}`records-and-stores` —— 登记库如何与 vault 相接。
- {doc}`../guides/web-ui-runs` —— runs 界面导览。
