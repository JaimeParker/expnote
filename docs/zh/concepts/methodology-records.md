(zh-methodology-records)=

# 方法论记录

方法记录库是 expnote 里记住*为什么工作会变成现在这样*的那部分：已经生效的原则、
已经定下的设计点、还没解决的问题、发现了什么、什么可能出错，以及用户做决定时说的
话。

里面的每一样东西都是**记录**：一行数据，有种类、有 id、有状态，并带有指向其它
记录的带类型链接。读记录用 `expnote methodology`，或者在项目的方法记录页上看。

## 种类

下表区分核心记录种类，并说明谁能给它们赋予含义。RUL 和 DSN 承载最持久的方法论
选择。

| 种类 | 前缀 | 是什么 | 谁能改 |
| --- | --- | --- | --- |
| Ruling | {bdg-primary}`RUL-` | 项目级原则，分四组：subject、constraints、main-line、evaluation | agent 提议；只有用户批准某个文本，它才**生效** |
| Decision | {bdg-primary}`DSN-` | 一个设计点：问题、选项、选中的选项、理由 | 用户回答；agent 可以按公开方法决定次要的点 |
| Question | {bdg-info}`QST-` | 还没解决的问题，由 Finding 来回答 | 谁都可以提出；用户放弃；由 Finding 回答，或转成 Decision |
| Finding | {bdg-success}`FND-` | 一句陈述、一个等级、至少一个来源 | agent 记录 |
| Risk | {bdg-warning}`RSK-` | 已知风险及其兜底方案 | agent |
| 协作约定 | {bdg-secondary}`WA-` | 这个项目怎么协作（“先跑双臂对照，再扩到第三组”） | agent 提议；用户同意 |
| 术语 | {bdg-secondary}`TERM-` | 共同的定义 | agent 提议；用户同意 |

这些种类出现在闭环的不同部分：QST 记录来自第 1–2 步，讨论产出 RUL 和 DSN，以及
TERM 与 QST 的更新，Risk 和 Finding 链接到 Plan 和 Result，而下一轮会重新打开、
修改或取代它们。Glossary 功能见 {doc}`glossary-terms`；它与文档里的术语表是两
回事。

来源和链接也算记录，因为它们是可以被引用、被审计的行；下面分别说明。

## Ruling

Ruling 是最重的记录：它是项目的共识，只能通过用户改变。

- 每条 Ruling 属于一个分组（`subject`、`constraints`、`main-line`、
  `evaluation`），并带一个**文本**。被提议的文本并不生效：它只是一条待用户批准
  或驳回的提案。
- 修订 Ruling 会产生新文本；废止需要理由。两者都是 agent 的提议，直到用户批准
  他看到的**那一段确切的文本**——`ruling approve RUL-0003 --text-id 3 --agent <model> --quote "…" --apply`
  （或 `--choice` 里原样包含该文本），否则得到 `CHOICE_TEXT_MISMATCH`。
- 生效的 Ruling 有 15 条的软上限（`METHOD.RULING_SOFT_LIMIT` 只是警告，不会拒绝）：
  一小组原则有用，一长串就变成没人读的第二套规则手册。

```bash
expnote methodology ruling list --project ppo --all
expnote methodology ruling propose --project ppo --agent analyst-model \
  --set constraints --title "No new second-order solver" \
  --topic 20260119_clip-vs-kl --text-file ruling.md --apply
```

## Decision

Decision 是一个设计点，形状就是一个带选项的问题：

```text
DSN-0001  第一次对照检验哪种更新规则？
  clip   带信赖域目标的裁剪代理目标          （选中）
  trpo   KL 约束的信赖域步
```

- 至少两个选项（个别情况用 `--allow-single`）。
- 用户的回答连同他用的原话一起存下来：
  `decision answer DSN-0001 --option clip --project ppo --agent <model> --quote
  "Use the clipped surrogate for the first comparison, with TRPO as the other
  arm." --apply`。在 Web UI 上你在页面里选；由 CLI 转述时命令指明 agent 并带上
  你的话。选择必须指明对话框展示过的选项，否则记录库拒绝（`CHOICE_MISMATCH`）。
- agent 可以用 `decision default --option … --method-ref … --reasons …` 结束一个
  *次要* 的点。这类 Decision 会单独列成 `agent-default`，用户可以随时重开。
- 检验某条 Decision 的计划被确认后，这条 Decision 进入 `review`。`decision keep`
  结束 review；`decision change` 重新决定；`decision flag` 请求 review，若该
  Decision 是用户定的，则必须带一个 Finding。
- `decision withdraw`（用户）和 `superseded`（被另一条 Decision 取代）是终态；
  什么都不会被删除。

## Question、Finding、Risk

**Question** 保存还没解决的问题。它从某份文档、某个 topic 或某条 Decision 里
提出（`--raised-in`），由已记录的 Finding 回答（`question answer QST-0001
--answer "…" --finding FND-0001 --project ppo --agent <model> --apply`），或转成
Decision（`question convert QST-0002 --to DSN-0003 --project ppo --agent <model>
--apply`，这条 Decision 会取代该 Question）。

**Finding** 是工作产出的东西。每条有陈述、等级和至少一个来源：

| 等级 | 含义 |
| --- | --- |
| `real-training` | 来自真实训练 run，并引用了相应的 run |
| `toy` | 来自玩具或合成设置 |
| `derivation` | 论证而来，不是测出来的 |
| `literature` | 取自已发表工作 |

工作产出但什么也没改变的 Finding，可以标成
`finding no-consequence FND-0002 --reason "…" --project ppo --agent <model> --apply`
——明确说出来胜过沉默。写错的 Finding 用 `finding retract --reason "…"` 撤回；
它仍然可读，但之后对它的链接会被拒绝（`FINDING_RETRACTED`）。

**Risk** 带一个已知的失败情形和它的后备方案，可以挂在 Decision 上
（`--depends-on`）。某条 Risk 变成 `realized` 时，它依赖的每条 Decision 都会进入
review：在那个假设下做出的设计点值得再看一遍。

## 来源

来源只是指针，不是副本：

| 种类 | 指向 |
| --- | --- |
| `plan-material` | 一份计划及其某个部分：`plan`、`evidence`、`result`、`analysis` |
| `document` | 一份方法文档，可带版本和锚点 |
| `markdown` | 一个绝对 `.md` 路径（读取它的标题和 sha256） |
| `zotero` | 一个 Zotero 条目 key，标题和引用由你手填 |
| `obsidian` | 研究文件夹内的相对笔记路径 |

`source refresh` 重新读取目标；`methodology check` 会报 `SOURCE.CHANGED`、
`SOURCE.MISSING` 和 `SOURCE.NEWER_VERSION`。一条 Finding 至少要留一个来源
（`FINDING_NEEDS_SOURCE` 是拒绝，不是警告）。

## 链接

七种关系，它们才是记录库的实质：

| 关系 | 从 → 到 |
| --- | --- |
| `supports`、`contradicts` | Finding → Decision、Ruling、Question 或 Risk |
| `tests` | 计划 → Decision 或 Question |
| `produced` | 计划 → Finding |
| `supersedes` | 一条记录 → 它取代的那条 |
| `depends-on` | Risk 或 Decision → 它依赖的东西 |
| `raised-in` | 一条记录 → 它出现的那个位置 |

链接从不删除，只标记为已移除，所以 `trace` 永远能显示历史。种类之间不合理的
链接会被拒绝（`LINK_RULE_VIOLATED`），自链接也一样。

## 读记录

```bash
expnote methodology status --project ppo       # 采用状态与计数
expnote methodology decisions --project ppo    # open、decided 与 review 中
expnote methodology questions --project ppo --status all
expnote methodology risks --project ppo
expnote methodology ruling list --project ppo --all
expnote methodology trace DSN-0001 --project ppo
expnote methodology map --project ppo --format mermaid
expnote methodology check --project ppo
```

- `trace` 从一条记录向外扩散：它的话、来源、支持与反对的 Finding、检验它的计划，
  以及所有依赖它的记录。
- `map` 由有效链接现算生成——节点带分组和来源数量，孤立记录会列出来而不是藏
  起来。它从不被存储，所以也不会过期。
- `check` 找结构问题，带分级：`FAIL` 会让退出码为 1，`WARN` 和 `INFO` 不会。
  `--apply` 还会把每个来源的状态记下来。

## 归档

运行 `methodology adopt` 之后，旧模型下的记录——老的 ruling、`DQ-` 决策、topic
地图、路线图、主决策——会变成只读的归档记录。它们仍然能通过 `show` 读到（JSON
里 `"archived": true`），也仍然显示在页面折起的归档区，但没有任何命令能改它们。
见 {doc}`../guides/upgrade-and-rollback`。

## 接下来

- {doc}`authorship` —— agent 的提议和用户的批准有什么区别。
- {doc}`state-machines` —— 上面每个状态，集中在一张表里。
- {doc}`/guides/discussion-agent-guide` —— 面向 agent 的完整命令面。
