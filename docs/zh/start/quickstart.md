(zh-quickstart)=

# 快速上手：内置示例

十分钟、一条命令、不需要你自己的数据。expnote 自带一个小型科研项目——一项合成的
TRPO 到 PPO-clip 对照，包含分布在两个 topic 下的六次 run、一个 benchmark 矩阵、
一份已结题的计划、一份已批准的 Blueprint v1 外加一个等待中的 v2 提议，以及一个
还有三个待批术语等着用户的方法记录库。里面每个数字都是合成的，并且都标明是合成的。

请在同一个 shell 里运行这些命令，位置是你在 {doc}`install` 里装好的仓库。

## 1. 生成示例

::::{tab-set}

:::{tab-item} 命令

```bash
expnote demo init
```

:::

:::{tab-item} 预期输出

```text
sample ready: <data home>/expnote/demos/trpo-to-ppo
project: ppo  workspace: ppo-runs
next: expnote check --project ppo ; expnote web --demo
```

:::

::::

它会把示例写到 expnote 数据 home 下，并注册两样东西：

- 科研项目 **`ppo`**（“TRPO to PPO”），一个独立的（`layout: managed`、
  `carrier: sqlite`）项目：它的 `profile.md`、插图 `trpo-vs-ppo.svg`、
  `evidence/curve.json`、`ops/` 备份和 SQLite 库都在
  `<data home>/expnote/research/projects/ppo` 下；示例根目录
  `.../demos/trpo-to-ppo` 放着标记和恢复用的 methodology bundle 副本，没有 vault
  文件夹；
- run 登记库工作区 **`ppo-runs`**，含六次 run、两个 topic、一篇分析文档和一个
  benchmark，位于 `<data home>/expnote/workspaces/ppo-runs` 下。

它绝不覆盖已有项目（已注册的 `ppo` 会得到 `PROJECT_ID_TAKEN`），也不会把自己
设成你的活跃项目或活跃工作区。`expnote demo init --json` 用稳定的键打印路径和
计数。`expnote demo reset` 重建它；`expnote demo remove` 删掉它。

## 2. 打开两个 Web UI

::::{tab-set}

:::{tab-item} 命令

```bash
expnote web --demo
```

:::

:::{tab-item} 预期输出

```text
expnote demo: <data home>/expnote/demos/trpo-to-ppo
expnote web: http://localhost:8765
```

:::

::::

命令会打印 `http://localhost:8765` 并打开它。一个服务，两个应用：

| 路径 | 提供什么 |
| --- | --- |
| `/` | run 与 benchmark：实验登记库 |
| `/research/` | 科研与方法论：计划、证据、结果、方法记录页、Blueprint |

`expnote demo open` 是同一件事。看完按 **Ctrl+C** 退出。

值得点一点的地方：

- **Runs** —— 两个 topic 下的六次已结束 run：四次玩具 run
  （`t2p-trpo-s1`、`t2p-trpo-s2`、`t2p-ppo-s1`、`t2p-ppo-s2`，两个实验组 ×
  两个 seed，metadata 里 `synthetic=true`），以及 topic *Arm policy evaluation
  (robotics)* 下的两次机器人评估 run（`rt-eval-a`、`rt-eval-b`），后者使用
  `robotics-policy-eval` 模板，并固定了 rig `demo-arm` 的修订 1 和 2。
- **Benchmarks** —— `trpo-vs-ppo`：两个任务行（*Toy locomotion*、*Adaptive-KL*）
  × 三个算法列（TRPO、PPO-clip、Adaptive-KL）。*Toy locomotion* 的 TRPO 和
  PPO-clip 两格链接到 `t2p-trpo-s2` 和 `t2p-ppo-s2`；其余四格是空的，UI 就是
  这样显示哪些还没跑。
- **分析文档** `t2p-analysis` —— *Two-arm analysis*，链接到四次玩具 run，带两张
  由标准库生成的 CSV 序列 `returns.csv` 和 `kl.csv` 画出的图表。
- **科研项目 `ppo`** —— topic `20260105_trpo-to-ppo`（一个已关闭的轮次，里面的
  `DOC-0001` 在一批批注之后重写为 v2，`DOC-0002` 是轮次总结），外加打开着的
  topic *Epsilon or KL-penalty*（`DOC-0003`，文献笔记）。`PLAN-001` 已结题：
  由 `PPO-DEC-0001` 批准，`PLAN-001-S1` 在 `PPO-DEC-0002` 下冻结并绑定了四次已
  结束 run，`EV--PLAN-001` 从 `evidence/curve.json` 注册并打过标签，
  `RES-PLAN-001` 已审阅并确认，`PPO-DEC-0003` 给计划结了题。`PLAN-002` 是草稿，
  `PPO-DEC-0004` 是为它提出的。方法记录页显示 `RUL-0003` 提议中、`QST-0002`
  打开着、`WA-0001` 提议中、`DSN-0002` 打开着、`DSN-0001` 审阅中，以及术语表里
  三个待批术语（`TERM-0001` … `TERM-0003`）。
- **Blueprint** 在 `#/p/ppo/methodology/blueprint` —— 已批准的 v1（三个阶段 ×
  三个部分上的七个步骤）外加一个等待中的 v2 提议，它增加了撰写步骤和一个更靠后
  的长跑步骤，并收紧了更新规则的措辞。队列里有指向它的链接，批准这个提议是用户
  动作。

## 3. 用 CLI 读同一份状态

每个页面背后都有一条命令。这正是 expnote 的设计：Web UI 是视图，记录本身才是
事实来源。

```bash
expnote check --project ppo
expnote methodology status --project ppo
expnote methodology inbox --project ppo
expnote methodology trace DSN-0001 --project ppo
expnote methodology blueprint show --project ppo --format markdown
expnote methodology glossary list --project ppo
expnote plan list --project ppo
```

`expnote check` 检查项目的科研笔记和跨记录链接。`methodology status` 打印采用
细节与计数。`methodology inbox` 就是 agent 在一轮开始时该读的东西：上一个游标
之后用户的回答，以及正在 review 的记录。`methodology trace` 顺着一条 Decision
追下去：它的话、来源、支持与反对的 Finding、检验它的计划，以及所有依赖它的
记录。`methodology blueprint show` 打印已批准的 Blueprint 和等待中的提议。
`methodology glossary list` 显示三个待批术语。

任何一条命令加 `--json` 都会得到稳定的信封（`ok`、`command`、`data`、
`warnings`）；当前项目不是活跃项目时加 `--project ppo`。

## 4. 以用户身份做一次修改

用户本人的路径是 Web UI。当 agent 在 CLI 里转述你的话时，它会用 `--agent <model>`
署上自己的名字，并原样带上那些话。这是刻意的：agent 可以转录决定，但不能编造
决定。先看看这道闸门：

```bash
expnote methodology decision answer DSN-0002 --option eps3 --project ppo \
  --agent demo-agent
```

会被拒绝，报 `USER_WORDS_REQUIRED`，退出码 7。现在把用户的话带上——注意这仍然
只是预演：

```bash
expnote methodology decision answer DSN-0002 --option eps3 --project ppo \
  --agent demo-agent \
  --quote "Go with the epsilon sweep for the next comparison."
```

退出码 4、`"applied": false`：改动只是被预演了，没有写入。加 `--apply` 才真正
写入，再用 `methodology show DSN-0002 --project ppo` 读回来。同样的规则适用于
所有用户动作：`--quote`（一句话）、`--choice`（终端对话框的 JSON）或
`--choice-file`。工作流动作如 `decision set`、`res review` 和 `plan close` 用
`--authorization` 带上用户的话。见 {doc}`../concepts/authorship`。

## 5. 清理

```bash
expnote demo remove
```

它会删掉示例目录、它的状态和注册信息。你自己的项目与工作区不受影响。

## 接下来去哪里

| 我想…… | 从这里开始 |
| --- | --- |
| 记录自己的训练 run 并做对比 | {doc}`../tutorials/experiments` |
| 弄懂两大功能以及它们如何衔接 | {doc}`mental-model` |
| 用科研项目读一遍从计划到 Finding 的完整闭环 | {doc}`../tutorials/research` |
| 让 AI agent 操作同一批记录 | {doc}`../guides/agent-protocol` |
| 做备份，或者把工作区搬到另一台机器 | {doc}`../guides/backup-and-restore` |
