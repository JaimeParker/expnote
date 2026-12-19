(zh-tutorials-index)=

# 教程

这些教程都是动手教程，按 expnote 的两项功能分组。它们运行在**内置样例**上，
或者运行在你自己新建的工作区上，因此永远不需要真实数据、GPU 或服务器：
`expnote demo init` 会写出一份合成的 TRPO→PPO 研究——两个 topic 下的六条 run
（四条玩具 run 加两条机器人评测 run）、一个两任务 × 三算法 benchmark、一份
分析文档，以及一个方法论库，其中有三个提议中的 Glossary 术语和一个 Blueprint，
它的已批准 v1 旁边还等着一个 v2 提案。

样例里的每个数字都是合成的。曲线遵循两种更新规则的教科书形状；它们不是训练
输出，图和表在自己的标题里也这样写明。

## 功能 1 —— 实验与训练日志

```{list-table}
:header-rows: 1

* - 教程
  - 你会做到
  - 适合谁
  - 用时
* - {doc}`experiments`
  - 从零记录一个小型训练研究（init、合集、topic、run、带 CSV 图表的分析文档、
    benchmark 矩阵），查询/对比/校验它，再与样例比较。
  - 记录实验的人；负责登记 run 的 agent
  - 10–15 分钟
```

## 功能 2 —— 研究 SOP

`research` 读一个已经结束的研究循环。`research-next-cycle` 让你自己跑下一轮
循环。`agent-round` 是一个完整的人机协作回合。

```{list-table}
:header-rows: 1

* - 教程
  - 你会做到
  - 适合谁
  - 用时
* - {doc}`research`
  - 读样例上一个已经结束的循环——Blueprint、讨论轮次、PLAN-001、证据、
    已确认结果、Finding，以及三样等你处理的条目（一条提议中的 Ruling、一个
    开放 Decision、一份草稿 Plan）。
  - 跑计划的研究者；负责写记录的 agent
  - 15 分钟
* - {doc}`research-next-cycle`
  - 自己跑样例上的下一轮循环——回答 `DSN-0002`、修订 Blueprint、创建
    `PLAN-002`、记录 run、标注证据、审阅结果，并写出可选的总结 Analysis。
  - 研究者；与他们协作的 agent
  - 20–30 分钟
* - {doc}`agent-round`
  - 跑一个完整的人机协作回合：inbox、文档、`respond` YAML、dry run、apply、
    turn check、交回。
  - agent；与 agent 协作的研究者
  - 10–15 分钟
```

## 可选迁移

```{list-table}
:header-rows: 1

* - 教程
  - 你会做到
  - 适合谁
  - 用时
* - {doc}`migrate-from-obsidian`
  - 可选：先备份，再把已有的 Obsidian 笔记 / 旧版 expnote vault 迁移到当前
    schema 和模型。全新项目请改看功能 1 或功能 2 的教程——普通的本地文件夹
    不需要 Obsidian（{doc}`../start/faq`）。
  - 已有 vault 的用户
  - 5–10 分钟
```

## 开始之前

使用 Python 3.11 或更新版本和 Bash。在
[expnote 仓库](https://github.com/JaimeParker/expnote) 的检出目录中，安装
research 附加依赖（内置样例和每篇教程都需要它）：

```bash
python -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[research]'
```

`tutorials/experiments` 里的 CSV 图表不需要绘图库；只有某一步用到 Python 图表
脚本或 `.npz` 图表源时，才需要加装 `charts` 附加依赖。完整的附加依赖表见
{doc}`../start/install`。

后续命令都在同一个 shell 中运行。样例的内置文件和 SQLite 状态只写入你的
`EXPNOTE_DATA_HOME`；注册样例项目和工作区会把它们的注册信息写进
`EXPNOTE_CONFIG_HOME`。它绝不会写入你已有的 vault 或本地文件夹。

```{tip}
`expnote demo init` 拒绝覆盖任何东西：如果项目 id `ppo` 已注册到另一个目录，
它会以 `PROJECT_ID_TAKEN` 停止。如果已经设置了活跃项目或工作区，它绝不会把
自己设为活跃的那个。
```

完成后，`expnote demo remove` 会删除样例、它的状态和注册信息。如果你改动过
样例，`expnote demo reset` 会从包内资源重新构建它。

第一次使用 expnote？先读 {doc}`../start/mental-model`，再回来。

```{toctree}
:hidden:

migrate-from-obsidian
```
