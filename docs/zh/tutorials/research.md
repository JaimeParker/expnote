(zh-tutorial-research)=

# 开展一个研究项目

在 expnote 里，研究是一个循环，每一步都留下可追溯的记录：你记录**方法论**，
一个**计划**检验某个 Decision，你**冻结**执行规则，**run** 产生**证据**，证据支撑
**结论**，结论产生 **Finding**，Finding 又回到**方法论**。任何一步都不依赖记忆：
每一步都是下一步可以引用的记录。

**适合谁：** 拥有这个项目的研究者。大部分记录由你的 agent 写；批准、回答和标注
由你来做。
**用时：** 在内置样例上 15 分钟。

```{note}
开始之前先记住三件实际的事：

1. 你自己写的科研循环笔记（`PLAN`、`exec`、`EV`、`RES`）以普通 Markdown
   文件存放在你选择的任何本地文件夹里，用任何编辑器都能改；Obsidian 只是
   可选项，不需要任何 `.obsidian/` 文件夹（这个文件夹也可以顺带是 Obsidian
   vault）。
2. 方法论文档和记录存放在 SQLite（`annotations.sqlite`）中。
3. 本篇教程只用 Research Web UI 和 CLI，零 `.obsidian/` 配置。
```

```{tip}
想先不运行任何东西就看一眼？{doc}`../start/live-demo` 页面内嵌了示例的真实
Web UI——方法记录、计划、证据、run、Plotly 图表和 benchmark 矩阵——
是一个可以直接在浏览器里看的只读预览。
```

## 一眼看清循环

```{figure} /_static/img/plan-loop.svg
:alt: 从计划到结论的闭环：方法记录、“检验什么”闸门、PLAN、EXEC 冻结、run 与证据、RES、Finding，以及回到方法记录的结题闸门。
:width: 100%

每一步都引用它之前的那条记录，而两道闸门正是 expnote 不允许跳过的步骤。
```

```text
方法论 → 计划 → 冻结执行 → Run + 证据 → 结论 → Finding → 方法论
   ↑                                                       |
   └──────────────── Finding 反过来改变方法 ────────────────┘
```

| 步骤 | 你 | 你的 agent |
|---|---|---|
| 方法论 | 批准或拒绝某条 Ruling 的确切文本；回答 Decision | 提议 Ruling、Decision、Question、Risk、工作约定、术语 |
| 计划 | 批准这次比较的计划 | 提交计划，链接它检验的对象，写下预测 |
| 冻结执行 | 读一遍规则摘要，然后冻结 | 写执行计划及其规则哈希 |
| Run 与证据 | 读过图之后标注端点表 | 登记 run，渲染证据页和它的附录 |
| 结论 | 通过或退回读解 | 围绕预注册的判定标准写读解 |
| Finding | —— | 记录每条 Finding 及其等级和来源，链接它或标为无影响 |

### 两种 Decision

这两类东西容易混淆，而它们是完全不同的记录，职责也不同。

| | 方法论 Decision | 计划批准 |
|---|---|---|
| 例子 | `DSN-0001`、`DSN-0002` | `PPO-DEC-0001` … `PPO-DEC-0004` |
| 问的是 | 一个设计点：用哪种更新规则、下一个用哪个臂 | 这个计划和这个阶段可以继续吗？ |
| 存在哪 | 方法论库 | 项目的决策日志（`ops/decisions.jsonl`） |
| 你如何操作 | 在方法论页面选择它的一个选项 | 在 **Waiting on you** 里批准或拒绝 |
| 改变什么 | 项目要做什么 | 项目可以开始什么 |

实际差别见 {doc}`../concepts/methodology-records` 和
{doc}`../concepts/state-machines`。

## 启动样例

```console
$ expnote demo init
sample ready: <data home>/expnote/demos/trpo-to-ppo
project: ppo  workspace: ppo-runs
next: expnote check --project ppo ; expnote web --demo

$ expnote web --demo
expnote demo: <data home>/expnote/demos/trpo-to-ppo
expnote web: http://localhost:8765
```

样例是一份完整的 TRPO 对 PPO-clip 研究，只留给你十分钟的工作量。打开
`http://localhost:8765/research/#/p/ppo` 并保持这个标签页；下面会说明看哪里、点什么。

## 走一遍已经完成的循环

### 方法论轮次

topic **TRPO to PPO**（`#/p/ppo/methodology/topic/20260105_trpo-to-ppo`）里有一个
已关闭的轮次和两份文档。`DOC-0001` *Update rule: TRPO or PPO-clip* 有两个版本：
版本 1 是 agent 发布的，版本 2 是你发布批注批次 `BAT-0001` 之后的改写。你在版本 1
上的两条批注 —— *"Both arms should sit in one plan, not two."* 和
*"State the KL target before the run."* —— 分别成为 `RUL-0001` 和 `RUL-0002`，两者
都已生效。打开文档页面 `#/p/ppo/methodology/doc/DOC-0001`，使用版本选择器和 diff：
批注留在它被写下时的那一版上，改写带有变更说明
*"Both arms in one plan; KL target stated."*。

这一轮还提出了 `DSN-0001`（第一次比较用哪种更新规则）。你用 clipped surrogate
回答了它，`QST-0001` 则追问这种 clipped 目标是否留在 trust region 之内。

### 计划与冻结的阶段

`PLAN-001` *TRPO vs PPO-clip baseline* 已经批准、执行、读解并关闭。有两点让它能
作为证据使用：

- 它由 `PPO-DEC-0001` 批准 —— 那是计划批准决策，不是方法论 Decision。
- 它的阶段 `PLAN-001-S1` 在你读过 **Rules summary**（两个臂、两个 seed、同一预算、
  KL 目标 0.015，以及“跑坏的 run 记为偏差”这条规则）之后，由 `PPO-DEC-0002` 冻结。
  执行计划 frontmatter 里的规则哈希，使“我们事后没有改规则”这件事可以核对。

### 证据

`EV--PLAN-001 Two-arm comparison` 展示图 `trpo-vs-ppo.svg` 和端点表。它的附录逐行
镜像这张表，并列出四条已登记 run 的臂、seed 和 `synthetic` 标记。图是你标注的 ——
TRPO 为参考臂，PPO-clip 为 *not worse within seed spread* —— 标注之后证据才进入
`labelled` 状态，观察记录是在你的标注之后写的，绝不会在之前。数字（平均回报 3.75
与 3.72，平均 KL 0.007 与 0.012）都是合成的。

### 结论、Finding，以及回到循环

`RES-PLAN-001` 经你审阅后确认，这也把 `DSN-0001` 推进到 **review**：它产出的结论
值得对照它检验的那个 Decision 重新检查一遍。两条 Finding 收束循环：

- `FND-0001` 支持 `QST-0001`，它也正是回答该问题的那条 Finding：在玩具任务上，
  clipped 臂的回报在 TRPO 的 seed 波动范围内与之一致。问题的回答补充说，其平均 KL
  仍低于 trust-region 目标。它同时支持 `DSN-0001` 和 `RUL-0001`。
- `FND-0002` 陈述两个臂之间的差距完全由 seed 波动解释，并支持 `RUL-0002`。

两条 Finding 都有归宿之后，`PLAN-001` 关闭。下一个计划 `PLAN-002`
*Clip epsilon ablation* 仍是草稿，方法论里还留着未解决的 `QST-0002`、未关闭的风险
`RSK-0001`、提议中的 Ruling `RUL-0003`，以及提议中的工作约定 `WA-0001`。

## 等你处理的三个条目

样例留下的所有待办都在同一个页面：`#/p/ppo/methodology`。页面头部用三行统计你的
队列 —— *Ruling 待批文字*、*待你决定的 Decision*、*待重看的 Decision* —— 下面的面板
就是这些条目。自上而下：

1. **Rulings · 裁定 → Constraints · 约束 → `RUL-0003`** 处于 *proposed*，页面给出
   它的文本、理由和来源 topic。读文本后点 **批准**（或 **驳回**）。在你操作之前它
   不生效 —— agent 只能提议。
2. **Decisions · 决定 → 待你决定 → `DSN-0002`** 问*下一次比较跑哪个臂？*：`eps3`
   （在三段 clip 范围上做 epsilon 扫描，推荐项）或 `klpen`（自适应 KL 惩罚变体）。
   按钮是 **选 eps3** 和 **选 klpen**，还有一个可以补一句说明的输入框。你的点击和
   你的话会一起存下来。
3. **Decisions · 决定 → 待重看 → `DSN-0001`** 因为结论被确认而被推回审阅。选择
   **维持**、**改选 → 改为 trpo**（换成另一个选项），或 **重开**（重新变成开放的
   Decision）。如果你不操作，这条审阅会一直留在这里。

还有一个条目不在方法论页，而在项目主页 `#/p/ppo`：**Waiting on you →
Decisions to approve** 里列出 `PPO-DEC-0004` *Choose the next arm for PLAN-002*。
打开它，读理由，可填写 **Note**，然后点 **Approve**，预览里再点 **Apply**。这是把
关下一阶段的计划批准决策；在它仍是 `proposed` 时，引用它的计划推进会被
`DEC.NOT_CONFIRMED` 这道门拒绝，所以 `PLAN-002` 无法推进。批准它就清掉这道门；
具体跑哪个臂则由上面的 `DSN-0002` 决定。

```{tip}
页面上的每个操作都会记录“页面当时展示了什么”。如果卡片在你加载之后变过，写入会被
当作过期拒绝（`PAGE_STALE`），并提示你刷新。不会有人替你重复提交。
```

## 在终端里读项目

审阅不必用终端，但用终端看“还有什么在等”和“记录是否自洽”最快。

```console
$ expnote methodology status --project ppo
Adoption: not adopted
Rulings: inForce=2, proposed=1, pendingTexts=1
Decisions: open=1, decided=0, review=1, agentDefault=0
Questions: open=1
Risks: open=1
Batches: open=0, uninstructed=0

$ expnote next --project ppo --owner user
1. [plan-awaiting-approval] draft plan PLAN-002 waits for a decision: PPO-DEC-0004
2. [decision-proposed] PPO-DEC-0004 is proposed and waits for the user
...
waiting on agent: 0 item(s)
```

`next --owner user` 按顺序列出你的队列，每一项都指出需要你的那条记录。样例还会为
`PPO-DEC-0001` … `PPO-DEC-0003` 列出三条 `discussion-ruling-confirmation`：样例的
种子数据里已经把它们记为批准，但没有页面上的确认记录，所以 `next` 仍会提醒。它们
不会改变任何东西；在你自己的项目里，只要在页面上逐条确认，这些条项就会消失。用不带
`--owner` 的 `expnote next --project ppo` 查看 agent 的队列。

两个检查回答不同的问题：

```console
$ expnote methodology check --project ppo
methodology check: clean

$ expnote check --project ppo
INFO LINK.ORPHAN_IMAGES Attachments/trpo: images dir holds 1 files, 0 unreferenced inside the project
WARN DEC.NO_OPTIONS #1: no 'Options' section listing considered options
WARN DEC.NO_OPTIONS #3: no 'Options' section listing considered options
INFO DEC.NO_OPTIONS #2: no 'Options' section listing considered options
FAIL 0  WARN 0  INFO 1
```

`methodology check` 读方法论记录及其来源；`clean` 表示没有 FAIL 行。
`expnote check` 还会读 vault 笔记和决策日志。这里它以 0 退出：`DEC.NO_OPTIONS`
只是说样例导出的决策没有 *Options* 小节，而 WARN 不会让这两个命令失败。真正失败时，
检查会指出记录和修复方式，例如 FAIL `LOOP.REVIEW_MARK_MISSING`，由
`expnote methodology review --sync --apply` 修复。完整的代码表见
{doc}`../reference/errors-and-exit-codes`。

想追踪单条记录而不是整个项目：

```bash
expnote methodology show DSN-0001 --project ppo
expnote methodology trace DSN-0001 --project ppo
expnote methodology ruling list --project ppo
```

`show` 打印记录的字段、用户原话、来源和链接；`trace` 从 Decision 出发，走过它的
计划、Finding 和依赖者；`ruling list` 按组列出 Ruling，并单独显示每条待批准的文本。

## 接下来做什么

样例停在一个干净的边界：一个循环已关闭，一个计划是草稿，一个 Decision 仍开放。
要往下走，你会回答 `DSN-0002`，让 agent 用预测把 `PLAN-002` 链到它上面，跑两个臂，
再重复“证据 → 结论 → Finding”的路径。这一轮需要的 agent 命令见
{doc}`agent-round`。

收工时，方法论库的完整备份就是导出包；{doc}`../guides/backup-and-restore` 讲它，
{doc}`../guides/upgrade-and-rollback` 讲如何把更旧的项目迁移到当前版本。

## 进一步阅读

- {doc}`../concepts/research-loop` —— 把循环看成一组状态和门。
- {doc}`../concepts/methodology-records` —— 每种记录的编号前缀，以及谁可以改。
- {doc}`../concepts/authorship` —— 为什么用户原话要逐字保存。
- {doc}`../guides/web-ui-research` —— research UI 的每个页面和控件。
- {doc}`../templates/plan-exec-evidence-result` —— 计划、阶段、证据和结论的模板。
