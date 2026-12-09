(zh-research-loop)=

# 科研闭环

一份科研计划就是一次“预注册”：在数据出现**之前**说清楚将测什么、结果怎么读、
什么算失败。expnote 把这个闭环显式化，并且不允许跳过其中的闸门。

```{figure} /_static/img/plan-loop.svg
:alt: 从计划到结论的闭环：方法记录、“检验什么”闸门、PLAN 由 draft 到 approved 到 running、EXEC 冻结、run 与证据、RES、Finding，以及回到方法记录的结题闸门。
:width: 100%

闭环与它的两道闸门：计划在审批前必须说明它检验什么；只要计划产出的 Finding
还没落实，结题就会被拒绝。
```

```text
PLAN ──► EXEC（冻结规则）──► EV（打标签）──► RES（审阅）──► Finding ──► 结题
  ▲                                                          │
  └──────────────── 方法记录：DSN / QST ◄───────────────────┘
```

## 1. 计划（Plan）

计划是研究文件夹（`vault`：一个普通本地 Markdown 文件夹，可用任何文本或
Markdown 编辑器编辑——Obsidian 可选，不需要 `.obsidian/` 目录；`vault` /
`split` 布局术语见 {doc}`术语表 <../reference/glossary>`）里的 Markdown 笔记，
带 YAML front matter，章节固定：问题、范围与非目标、测什么、结果怎么读、备选方案与既有证据。

```yaml
---
schema: 3
type: plan
id: "PLAN-001"
title: "TRPO vs PPO-clip baseline"
status: draft
created: "2026-12-01"
owner: "demo"
approved_decision: "PPO-DEC-0001"
result: "[[RES--PLAN-001 Two-arm readout]]"
closed_decision: "PPO-DEC-0003"
---
```

“结果怎么读”这一节就是整件事的重点：它在任何人可能被数字带偏之前，把判定标准
先写下来。

## 2. 审批，以及审批现在要求什么

`expnote plan submit` 把笔记绑定到一条待确认的 `<PROJECT>-DEC-` 决策；用户确认后，
`expnote plan advance PLAN-001 --to approved` 把计划推进。

计划还必须说明**它在检验什么**。审批之前要记录两者之一：

- `methodology plan link PLAN-001 --tests DSN-0001 --prediction "…"` —— 计划检验
  一条方法 Decision（或 Question），并写下预测；
- `methodology plan request PLAN-001 --quote "<用户的原话>"` —— 用户直接要了这份
  计划。

两者都没有时，审批失败：`LOOP.PLAN_UNLINKED`（退出码 5），报错里会给出这两条
命令。项目迁移到 schema v14 时就已存在的计划属于豁免范围。

## 3. 执行：冻结规则

`expnote exec freeze PLAN-001-S1` 会存下这一阶段规则摘要的哈希，并把阶段标为
frozen。从这时起，改动这些规则属于偏差（deviation），不再是一次编辑。

- `--rules-decision <id>` 依据一条用户确认的规则决策来冻结。
- `--self-approve --no-new-rules` 是“这一阶段没有新增判断规则”时的 agent 路径；
  它会把这句话本身记成一条决策。

冻结让“我们没在看到数据之后改评分口径”变成可检验的：哈希在笔记里，
`expnote check` 会比对。

## 4. 证据：先打标签，再读

证据页收集某一阶段的图和端点表，并列出背后的 run。

```yaml
type: evidence
plan: "[[PLAN-001--TRPO vs PPO-clip baseline]]"
exec_plan: "[[exec--PLAN-001 Two-arm comparison]]"
status: labelled
figures: ["trpo-vs-ppo.svg"]
runs: ["t2p-trpo-s1", "t2p-trpo-s2", "t2p-ppo-s1", "t2p-ppo-s2"]
appendix: "[[appendix--EV--PLAN-001 Two-arm comparison]]"
labelled_by: agent-for-user
labelled_on: 2026-12-09
```

在写观察之前，先由用户给图和端点表打标签（`expnote ev label …`）。附录逐行镜像了
这些数字，所以来源核查可以逐行比对。把 run 注册到证据页上，正是把研究文件夹和登记库接起来的那一步。

## 5. 结论：草稿、初读、审阅

结论笔记写清楚：问题、预注册的判定、探索性分析、研究局限，以及任何偏差。

```text
res publish  → draft
res submit   → first-read          （agent 的解读，准备好给用户看）
res review --verdict pass|return   （用户的动作，要带用户原话）
```

`expnote res review --verdict pass` 需要 `--authorization` 带上用户原话（否则退出码
7）；确认结论时，它会给计划检验过的方法记录写下 review 标记，并把那些 Decision
从 `decided` 移到 `review`。`--verdict return` 带 remarks 把结论退回草稿。

## 6. Finding：计划发现了什么

Finding 由三部分组成：一句陈述、一个等级、至少一个来源。对于计划产出的 Finding，
来源必须引用该计划的结论，或引用与之关联的分析：

```bash
expnote methodology finding add --agent analyst-model --project ppo \
  --statement "PPO-clip matches TRPO's return inside the seed spread." \
  --grade toy \
  --source '{"kind": "plan-material", "target": "RES-PLAN-001", "plan_part": "result"}' \
  --supports DSN-0001 --plan PLAN-001 --apply
```

之后每个产出的 Finding 必须要么链接到方法（`supports`、`contradicts`，或以
`raised-in` 指向某个 Decision / Question / Risk），要么明确标成
`finding no-consequence --reason "…"`。

## 7. 结题，以及结题闸门

`expnote plan close PLAN-001 --reason "…" --authorization "<用户原话>"` 记下一条已
确认的结题决策，并让计划落定。只要有产出的 Finding 还没落实，闸门就会拒绝
（`LOOP.NO_FINDING`、`LOOP.FINDING_UNRESOLVED`），`--force` 也不跳过它。用户直接
要求、没有 `tests` 链接的计划，结题时只给一条提醒，不设闸门。

结题不是这条线索的终点：它检验过的 Decision 现在处于 review，而
`methodology trace DSN-0001` 会显示原话、结论、支持与反对的 Finding，以及所有依赖
记录。

## 偏差

任何偏离冻结规则的事情都写进偏差登记表，并标出影响程度（`none`、`weak`、
`moderate`、`affects`）。这个影响会带进结论笔记，于是读者不必读完整段历史，就能
分辨这是不是一次干净的解读。

## 当前状态

```bash
expnote next --project ppo                 # agent 的下一步（有序）
expnote next --project ppo --owner user    # 用户要做的
expnote plan list --project ppo            # 每份计划的状态及其结论
expnote plan bundle PLAN-002 --project ppo # 一次取回全部材料
expnote check --project ppo                # 结构与一致性检查
```

## 接下来

- {doc}`methodology-records` —— 计划链接到的那些记录。
- {doc}`state-machines` —— 每个状态，以及推动它的命令。
- {doc}`../tutorials/research` —— 在内置示例上把闭环走完。
