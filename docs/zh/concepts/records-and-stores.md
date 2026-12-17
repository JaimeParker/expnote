(zh-records-and-stores)=

# 记录与存储

expnote 把实验的**记录**放在 SQLite，把关于实验的**笔记**放在 Markdown。这个切分
是刻意的：记录需要查询、链接和约束；笔记需要能被任何编辑器打开，也需要手工改。

```{figure} /_static/img/three-stores.svg
:alt: 三个存储并排：workspaces/<name>/ 下的 run 工作区 SQLite 库，projects/<project>/ 下包含 annotations.sqlite、decisions.sqlite 与作为旧版兼容缓存的 revisions/ 的科研状态 SQLite 库，以及普通本地 Markdown 文件夹（Obsidian 可选），其中有 plans/、evidence/、results/ 和派生的 ops/decisions.jsonl 备份；导出与备份走分开的路线：run 用 workspace pack，方法记录用 methodology export，手写 Markdown 笔记由你自己复制或用 Git。
:width: 100%

三个存储，一条规则：任何 SQLite 文件都不住进研究文件夹，所以笔记在没装 expnote 的
机器上照样能读。
```

## 什么放在哪里

| 事实 | 存储 | 以谁为准 | 用什么改 |
| --- | --- | --- | --- |
| 一次 run，及其 purpose、result、metadata | run 登记库（`expnote.sqlite`） | SQLite | `expnote run add/update`、runs 界面 |
| topic、合集、artifact、run 之间的关系 | run 登记库 | SQLite | `expnote topic`、`expnote collection`、`expnote artifact` |
| 覆盖多个 run 的分析文档 | run 登记库 | SQLite（正文 + 图表定义） | `expnote doc add/update`、文档页 |
| benchmark 的任务、算法与格子 | run 登记库 | SQLite | `expnote benchmark` |
| 计划、执行计划、证据页、结论、偏差 | 研究文件夹（`vault`；任何普通本地目录；不需要 `.obsidian/`） | 它在磁盘上的那个 Markdown 文件 | 你的编辑器，然后 `expnote check` |
| 审批、规则冻结、结题 | 决策库（`decisions.sqlite`，并带一份派生的 `ops/decisions.jsonl` 备份） | SQLite，写入即导出 | `expnote plan`、`expnote exec`、`expnote decision` |
| Ruling、Decision、Question、Finding、Risk、协作约定、术语 | 方法记录库（`annotations.sqlite`） | SQLite | `expnote methodology`、方法记录页 |
| 方法文档及其版本 | 方法记录库 | SQLite | `methodology doc new/publish` |
| 谁在什么时候写了什么 | 每个库旁边的 `events.jsonl` | 只追加的文件 | 不用改，读它 |

由此有两条规则，它们回答了大部分“为什么会出现这个结果”的问题：

1. **记录不是文件。** 通过 CLI 改 run 的 result，不会碰到任何笔记。手工改计划
   的 front matter 是修改计划的唯一办法，因为计划本来就住在 vault 里。
2. **方法文档也不是文件。** 发布（`methodology doc new` / `doc publish` /
   `publish`）把它的正文和每一个版本都存进 `annotations.sqlite`（`doc_texts`），
   不会在磁盘上创建 Markdown 文档文件。可读文件只在明确运行 `doc export`、
   `methodology export` 或仅限用户执行的 `promote` 时才会出现。
3. **每项事实只有一个事实来源，从不双向同步。** 方法记录讨论和文档直接存在
   SQLite（`annotations.sqlite`）里，而手写的科研循环笔记（`PLAN-*`、`exec--*`、
   `EV--*`、`RES--*`）以普通 Markdown 文件保存在本地项目目录，expnote 按路径
   读取和索引——对选择使用 Obsidian 或 Obsidian MCP 的用户同样方便。expnote
   没有通用的外部渠道导入器：你可以在 Web UI 里原生审阅，或者直接在终端里把
   反馈或决定告诉 agent，由 agent 用支持该动作的命令通过 `--quote` / `--choice`
   把你的原话逐字记录下来；`methodology doc import-comments` 只从一份 Markdown
   副本中导入明确的 `by user:` 片段。导出到 Obsidian/Markdown 是可选的，也不需要
   `.obsidian/` 目录。

## 两套 id 空间

expnote 生成短而好读的 id，并且永不复用。

| 前缀 | 种类 | 谁生成 |
| --- | --- | --- |
| `PLAN-001`、`PLAN-001-S1` | 计划、执行阶段 | `expnote plan next-id`、`expnote new plan` |
| `EV--PLAN-001 …`、`RES-PLAN-001` | 证据页、结论 | `expnote new ev`、`expnote new res` |
| `<PROJECT>-DEC-0001` | 计划执行决策 | `expnote decision new`，前缀来自 profile 的 `decisions.id_prefix` |
| `RUL-0001`、`DSN-0001`、`QST-0001`、`FND-0001`、`RSK-0001` | 方法记录 | 方法记录库 |
| `WA-0001`、`TERM-0001` | 协作约定、术语 | 方法记录库 |
| `DOC-0001`、`DOC-0001/ANN-1`、`ANN-0001`、`BAT-0001` | 文档、批注地址、批注（旧编号）、批次 | 方法记录库 |
| `<topic>#1` | 某个话题下的一轮 | `methodology round open` |
| `run00001`、`t2p-ppo-s1` | run | 你，或者工作区 |

`<PROJECT>-DEC-` 这一族独立存在，正是 {doc}`../start/mental-model` 要把两种
Decision 分开的原因：`DSN-` 回答*方法是什么*，`<PROJECT>-DEC-` 记录*某一步执行被
授权*。

## 磁盘上的布局

```text
~/.config/expnote/
├── config.toml                  # 工作区，以及活跃工作区
└── projects.toml                # 科研项目、vault 根目录

~/.local/share/expnote/
├── workspaces/<name>/           # 一个 run 登记库
│   ├── expnote.sqlite
│   ├── events.jsonl
│   ├── analyses/  notes/  doc-assets/
└── research/
    ├── projects/<project>/      # 一个科研项目
    │   ├── annotations.sqlite   # 方法记录库
    │   ├── decisions.sqlite     # 决策库
    │   ├── events.jsonl
    │   └── backups/
    └── index/<vault-id>/        # 可重建的笔记索引

<你的 vault>/
└── Research/<project>/          # 笔记：profile、plans、ops、evidence、results
```

研究文件夹就是个普通文件夹，可以放进你已经在用的版本控制或同步工具。expnote 从不
调用 `git`；同步研究文件夹也不会写存储——它是*读*研究文件夹并建索引。

## 手写、生成、导出

| 种类 | 例子 | 谁能改 |
| --- | --- | --- |
| 手写 | `PLAN-001--….md`、项目 profile | 你；expnote 只读 |
| 原地生成 | `_expnote/FEEDBACK.md`、`GLOSSARY.md`、`DIAGRAMS.md` | expnote；别手改 |
| 导出 | `METHODOLOGY.md`、`topics/<topic>/…md`、`doc export` 的输出 | expnote 写，你来提交 |

运行 `methodology adopt` 之后，更早的那些生成文件（`ROADMAP.md`、
`CONSENSUS.md`、`DECISIONS.md`、`main-decisions.jsonl`）不再重新生成，会停留在
adopt 那一刻的内容。

## 别把库放进 vault

没有任何 SQLite 文件在研究文件夹里：库在 expnote 的数据目录，研究文件夹只有 Markdown。
这样备份、同步和 git 都还算讲得通，也意味着即使没装 expnote，研究文件夹也能照常打开、
阅读和 diff。

## 接下来

- {doc}`run-registry` —— 记录实验时真正会碰到的那套结构。
- {doc}`documents-and-rounds` —— 唯一一处“文档”不等于“文件”的地方。
- {doc}`../reference/storage-layout` —— 同样的布局，但每个文件都点了名。
