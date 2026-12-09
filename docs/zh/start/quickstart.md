(zh-quickstart)=

# 快速上手：内置示例

十分钟、一条命令、不需要你自己的数据。expnote 自带一个小的科研项目——TRPO 与
PPO-clip 的合成对照——里面有四次 run、一个 benchmark 矩阵、一份已结题的计划，
以及一个还有三项在等你处理的方法记录库。里面所有数字都是合成的，并且在标题和
正文里都写明了这一点。

所有命令都在同一个 shell 里执行，位置是你在 {doc}`install` 里装好的仓库。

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

它会把示例写到 expnote 的数据目录，并注册两样东西：

- 科研项目 **`ppo`**（"TRPO to PPO"），在普通本地 Markdown 文件夹
  `.../demos/trpo-to-ppo/vault` 上——那是个普通文件夹，可以顺带用 Obsidian
  打开，不要求有 `.obsidian/`；
- run 工作区 **`ppo-runs`**，含四次 run、一份分析文档、一个 benchmark。

它不会覆盖已有项目（已注册的 `ppo` 会得到 `PROJECT_ID_TAKEN`），也不会把自己
设成你的活跃项目或活跃工作区。`expnote demo init --json` 用稳定的键打印路径和
计数。`expnote demo reset` 重建它，`expnote demo remove` 删掉它。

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

命令会打印 `http://127.0.0.1:8765/` 并打开浏览器。一个服务，两个应用：

| 路径 | 提供什么 |
| --- | --- |
| `/` | run 与 benchmark：实验登记库 |
| `/research/` | 科研与方法记录：计划、证据、结论，以及方法记录页 |

`expnote demo open` 等价。看完按 **Ctrl+C** 退出。

值得点一点的地方：

- **Runs** —— `t2p-trpo-s1`、`t2p-trpo-s2`、`t2p-ppo-s1`、`t2p-ppo-s2`：两个
  实验组、每组两个 seed，metadata 里都有 `synthetic=true`。
- **Benchmarks** —— `trpo-vs-ppo`：一个任务、两个算法已链接，`Adaptive-KL` 那
  一列还是空的，Web UI 就是用这种方式告诉你“这组对照还没做”。
- **分析文档** `t2p-analysis` —— 跨 run 的总结，两张图来自标准库画出的 CSV
  数据 `returns.csv` 和 `kl.csv`。
- **科研项目 `ppo`** —— 话题 `20260105_trpo-to-ppo` 下的 `DOC-0001`（在一批批注
  之后改写到了 v2）、已结题的 `PLAN-001`，以及方法记录页：`RUL-0003` 待批准、
  `DSN-0002` 待决定、`DSN-0001` 在结论被确认后进入 review。

## 3. 用 CLI 读同一份状态

每个页面背后都有一条命令。这正是 expnote 的设计：Web UI 是视图，记录本身才是
事实来源。

```bash
expnote check --project ppo
expnote methodology status --project ppo
expnote methodology inbox --project ppo
expnote methodology trace DSN-0001 --project ppo
expnote plan list --project ppo
```

`expnote check` 检查项目的科研笔记和跨记录链接。`methodology status` 打印迁移状态与计数。
`methodology inbox` 就是 agent 在一轮开始时该读的东西：上一个游标之后用户给出
的回答，以及正在 review 的记录。`methodology trace` 顺着一条 Decision 追下去：
它的话、来源、支持与反对的 Finding、检验它的计划，以及所有依赖它的记录。

任何一条命令加 `--json` 都会得到稳定的信封（`ok`、`command`、`data`、
`warnings`）；当前项目不是活跃项目时加 `--project ppo`。

## 4. 以用户身份做一次修改

属于用户的动作必须带上用户本人的话。这是刻意的：agent 可以转述决定，但不能
替人决定。先看看这道闸门：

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
写入；用 `methodology show DSN-0002 --project ppo` 再读回来。同样的规则
适用于所有用户动作：`--quote`（一句话）、`--choice`（终端对话框的 JSON）或
`--choice-file`。原因见 {doc}`../concepts/authorship`。

## 5. 清理

```bash
expnote demo remove
```

它会删掉示例目录、状态和注册信息。你自己的项目与工作区不受影响。

## 接下来去哪里

| 我想…… | 从这里开始 |
| --- | --- |
| 记录自己的训练并做对照 | {doc}`../tutorials/experiments` |
| 用科研项目走完从计划到 Finding 的闭环 | {doc}`../tutorials/research` |
| 先弄懂各个部件再动手 | {doc}`mental-model` |
| 让 AI agent 操作同一份记录 | {doc}`../guides/agent-protocol` |
| 备份，或者把工作区搬到另一台机器 | {doc}`../guides/backup-and-restore` |
