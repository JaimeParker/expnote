(zh-tutorials-index)=

# 教程

这四篇教程都是动手教程，全部运行在**内置样例项目**上：不需要真实数据、GPU 或服务器。
`expnote demo init` 会把你自己的数据目录里写出一份合成的 TRPO→PPO 研究
（四条玩具 run、一个 benchmark 矩阵、一份分析文档，以及含一个已关闭轮次的方法论库）。

样例里的每个数字都是合成的。曲线只呈现两种更新规则的教科书形状，不是训练输出；
图和表在自己的标题里也这样写明。

```{list-table}
:header-rows: 1

* - 教程
  - 你会做到
  - 适合谁
  - 用时
* - {doc}`experiments`
  - 登记四条 run，建立任务 × 算法的 benchmark，阅读由 CSV 支撑图表的跨 run
    分析文档，并做查询、对比、校验和打包。
  - 记录实验的人；负责登记 run 的 agent
  - 10–15 分钟
* - {doc}`research`
  - 走一遍已经关闭的方法论循环，然后处理样例留给你在 Web UI 里的三个待办。
  - 做计划的研究者；负责写记录的 agent
  - 15 分钟
* - {doc}`agent-round`
  - 完成一个完整的人机协作轮次：inbox、文档、`respond` YAML、dry run、apply、
    turn check、交回。
  - agent；与 agent 协作的研究者
  - 10–15 分钟
* - {doc}`migrate-from-obsidian`
  - 可选：把已有的 Obsidian 笔记 / 旧版 expnote vault 先备份，再迁移到当前
    schema 和模型。全新项目请直接看标准的 Research 教程——普通本地文件夹，
    不需要 Obsidian。
  - 已有 vault 的用户
  - 5–10 分钟
```

## 开始之前

使用 Python 3.11 或更新版本和 Bash。在
[expnote 仓库](https://github.com/JaimeParker/expnote) 的检出目录中，安装
research 与图表依赖：

```bash
python -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[research,charts]'
```

后续命令都在同一个 shell 中运行。样例的内置文件与 SQLite 状态只写进你的
`EXPNOTE_DATA_HOME`；样例项目与工作区的注册信息写进 `EXPNOTE_CONFIG_HOME`。
它绝不会写入你已有的 vault 或本地文件夹。

```{tip}
`expnote demo init` 不会覆盖任何东西：如果项目 id `ppo` 已注册到别的目录，它会以
`PROJECT_ID_TAKEN` 停止；它不会把自带的 run 工作区设成你的活跃工作区，但当你还没有
配置活跃项目时，它的科研项目会成为你的活跃项目。
```

完成后，`expnote demo remove` 会删除样例、它的状态和注册信息。如果你改动过样例，
`expnote demo reset` 会从包内资源重新构建。

第一次使用 expnote？先读 {doc}`../start/mental-model`，再回来。

```{toctree}
:hidden:

experiments
research
agent-round
migrate-from-obsidian
```
