(zh-mental-model)=

# 总览：两大功能

expnote 干两件事，而且你可以只用其中一件，不用另一件：

1. **实验与训练日志（Run 登记库）** —— 一份可查询的 SQLite 记录，记下你跑了什么、
   得分如何、怎么对比。
2. **科研 SOP（方法论）** —— 一项研究的方法如何演进的完整痕迹：方法论 →
   Plan → Runs → Evidence/Result → Analysis → 回到方法论。

## 功能一：实验与训练日志

当你想记住一次实验或训练 run 时就用它：它的目的、和什么对比、头条结果、笔记
以及带类型的 metadata。把 run 归进合集里的一个 topic，写跨 run 的**分析文档**，
其图表由 CSV 或 NPZ 数据支撑；再在任务 × 算法的 **benchmark 矩阵**里比较各组，
空格就表示“还没跑”。

它完全可以单独使用：`expnote init --workspace my-runs`、`run`、`benchmark`、
`doc` 以及 `/` 上的 Web UI，都不需要科研项目、方法记录库或 vault。很多项目就
停在这里。

细节见：{doc}`../runs/index`（功能入口）、{doc}`../concepts/run-registry`（对象
关系与字段）、{doc}`../tutorials/experiments`（动手示例）。

## 功能二：科研 SOP

当一项研究需要的不只是一份日志——需要被记住的方法、待决事项、批准，以及能追溯到
预先注册的计划的证据——就用它。科研项目保存整份方法的 **Blueprint**；讨论 topic
与轮次把问题变成 Decision 和 Ruling；**Plan** 在动手前先说明它检验什么，执行步骤
先冻结再绑定 run，接着是打上标签的 **Evidence** 和经确认的 **Result**，然后是
Finding 和可选的汇总 **Analysis**，它们回流进方法论，开启下一轮。项目可以使用
自己的本地 Markdown 文件夹，也可以是独立模式（`layout: managed`，文档存在 SQLite
里）；两种都不需要 vault。

它住在 `/research/` 上的 Research Web UI 和 `expnote methodology` 命令组里。

细节见：{doc}`../sop/index`（功能入口）、{doc}`../concepts/research-loop`（七步
闭环）、{doc}`../tutorials/research`（读一个走完的轮次）。

## 两者如何衔接

```text
科研 SOP（科研项目）                            Run 登记库（run 工作区）
──────────────────────────                     ──────────────────────────
Blueprint → 讨论 topic → 轮次                   collection → topic → run
        ↓                                                 ▲
      Plan（预注册，说明它检验什么）                        │
        ↓                                                 │
   EXEC 阶段 ── expnote exec advance EXEC --to running --run RUN_ID
        ↓
   Evidence ── 只引用绑定到该 EXEC 的 run ──────────► Result → Finding
        ↓
   可选的汇总 Analysis ──► 回到方法论（下一轮、Blueprint）
```

Run 登记库单独运转，永远不需要科研项目。科研项目可以按名字关联一个或多个 run
工作区，连接是显式的：执行步骤用 `expnote exec advance EXEC --to running --run
RUN_ID` 绑定已存在的登记库 run。Evidence 只能引用绑定到该执行步骤的 run；SOP
从不创建、启动或修改 run。

## 谁做什么

expnote 为“一个人和一个 agent 一起干活”而设计，而且这个分工是被强制执行的：

| 谁 | 做什么 |
| --- | --- |
| **用户（你）** | 拍板那些带有你判断的动作：回答 Decision、批准或驳回 Ruling 文本或 Blueprint 修订、同意或废止术语与协作约定、放弃 Question、审阅/确认 Result（同时确认它的 Evidence 标签）、结束轮次或计划，以及把一轮提升进研究文件夹。 |
| **Agent** | 读状态（`methodology inbox`、`expnote next`）、记录发现、起草文档、计划、证据（包括标签）和结果、提议 Ruling/术语/风险/问题，并把计划链接到它检验的东西上。 |

Agent 在每次写入时署上自己的名字（`--agent <model>`）。用户动作原样带上你自己的
话（方法论动作带 `--quote` 或 `--choice`；工作流动作如 `decision set`、`res
review` 和 `plan close` 带 `--authorization`；或者在 Web UI 上点一下）。没有这些
话，命令会被拒绝，报 `USER_WORDS_REQUIRED`（退出码 7）。写入默认只预演，需要
`--apply` 才生效。完整协议见 {doc}`../concepts/authorship`。

## 两个 Web 应用，一个服务器

`expnote web` 在 `127.0.0.1` 上同时提供两个应用：

| 路径 | 提供什么 |
| --- | --- |
| `/` | **Run 登记库** —— run、带图表的分析文档和 benchmark 矩阵。 |
| `/research/` | **科研 SOP** —— 项目、总览、方法论、Blueprint、讨论 topic、文档与批注、计划、证据与结果。 |

两者都是同一批本地存储之上的视图：页面上展示的，命令都能打印；命令写入的，下次
打开页面就能看到。

## 事实住在哪里

Run 登记库、方法记录和决策库都是 SQLite 数据库。手写的科研循环文档（`PLAN`、
`exec`、`EV`、`RES`、Analysis）要么作为 Markdown 文件保存在项目的本地研究文件夹
里（`vault` 或 `split` 布局），要么在独立的 `managed` 项目里作为行存在
`annotations.sqlite` 中，以各自的 id（`PLAN-001`、`EV-PLAN-001-1`）显示。

内置示例项目 `ppo` 是独立的（`layout: managed`、`carrier: sqlite`）：它的状态在
`$EXPNOTE_DATA_HOME/expnote/research/projects/ppo`（`profile.md`、
`images/trpo-vs-ppo.svg`、`evidence/curve.json`、`ops/` 备份以及 SQLite 库），
它的工作区是 `$EXPNOTE_DATA_HOME/expnote/workspaces/ppo-runs`，示例根目录
`$EXPNOTE_DATA_HOME/expnote/demos/trpo-to-ppo` 放着标记和 methodology bundle。
不涉及 vault 文件夹。

vault 项目的研究文件夹就是一个普通的本地 Markdown 文件夹——Obsidian 可选；
关于 Obsidian、普通文件夹与导入器的完整回答见 {doc}`faq`。哪个库存哪个事实、
两套 id 空间以及磁盘布局，见 {doc}`../concepts/records-and-stores`。

## 接下来

- {doc}`quickstart` —— 十分钟，用内置示例走一遍。
- {doc}`../runs/index` —— 从实验与训练日志开始。
- {doc}`../sop/index` —— 从科研 SOP 开始。
- {doc}`../reference/glossary` —— 简短定义，包括两种 topic 和三种叫做 Analysis
  的东西。
