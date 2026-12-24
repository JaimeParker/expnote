(zh-state-machines)=

# 状态机

expnote 里每种记录的状态空间都很小：有一条命令把它推到下一个状态，也有对不允许
转移的拒绝。这一页把它们集中起来，这样你从 id 和状态就能看出下一步可能发生什么。

两条规则处处适用：

- **写入先预演。** 不带 `--apply` 的命令是 dry run，退出码 4。
- **拒绝就是错误。** 被拒绝的转移什么都不写，并返回退出码 5（冲突或闸门），除非
  下表另有说明。

## 计划

| 状态 | 含义 | 由什么推动 |
| --- | --- | --- |
| `draft` | 写好了，还没批准 | `plan submit`，然后 `plan advance --to approved` |
| `approved` | 已授权可以执行 | `plan advance --to running` |
| `running` | 正在产出数据 | `plan advance --to read-out` |
| `read-out` | 正在写证据和结论 | `plan advance --to confirmed` |
| `confirmed` | 结论已被确认 | `plan advance --to closed` 或 `plan close` |
| `closed` | 结束 | `plan reopen` 开始新的一轮 |
| `withdrawn` | 用户叫停 | 终态 |
| `superseded` | 被另一份计划取代 | 终态 |

路上的闸门：

- **审批**需要一条方法论链接：`methodology plan link … --tests DSN-…` 或
  `methodology plan request … --quote …`。没有就是 `LOOP.PLAN_UNLINKED`（5）。
  在 v14 迁移时就存在的计划豁免。
- **`GATE_FAILED`（退出码 1）** 表示这一步还没准备好；输出里会列出缺什么。
- **`confirmed`** 需要该计划有一份已确认的结论。
- **结题**在这份计划产出的任何 Finding 还没落实时会被拒绝（`LOOP.NO_FINDING`、
  `LOOP.FINDING_UNRESOLVED`），`--force` 不跳过这个闸门。

过了 `draft` 的计划，正文只能通过用户批准的修订来改（`plan revise`，或计划页上的
**以修订方式编辑**）：

| 修订 | 何时 | 批准后的效果 |
| --- | --- | --- |
| 正文 | 下游什么都不变 | 页面显示新正文；所有状态不变 |
| 约定 | 影响清单写明已完成的工作如何处理 | 计划处于 `running`；沿用的阶段保留清单；已确认的结论回到 `draft` |

`closed` 的计划要先重新打开。同一时间只能有一个待批准的修订。

## 执行阶段

`PLAN-001-S1` 是一份计划的一个阶段。

| 状态 | 含义 | 由什么推动 |
| --- | --- | --- |
| `draft` | 规则摘要写好了 | `exec freeze …` |
| `frozen` | 规则哈希已存；改动它们算偏差 | `exec advance --to running` |
| `running` | 阶段正在执行 | `exec advance --to done` |
| `done` | 完成 | 终态（新阶段用新 id） |
| `aborted` | 提前终止 | 终态 |

冻结要么依据用户确认的规则决策（`--rules-decision`），要么在“本阶段没有新增判断
规则”时走 agent 路径 `--self-approve --no-new-rules`。`--amend` 依据一条已登记的
偏差重新冻结，规则的变化因此始终可见。

## 证据

| 状态 | 含义 | 由什么推动 |
| --- | --- | --- |
| `rendered` | 页面已生成，等待打标签 | `ev label set`、`ev label commit`（agent 执行，需要授权） |
| `labelled` | 看图标签已填写并提交 | 终态；页面改动后要重新登记并提交 |
| `label-na` | 没有适用的标签；原因在 `label_na_reason`（`ev label commit --not-applicable`） | 终态；同上 |

打标签的步骤需要授权：用户的原话，或把打标签交给 agent 的已确认 decision。用户在通过
结论时确认标签，也可以自己在 Web UI 里填。`ev label show` 会打印标签表和作为
compare-and-swap 基准的 sha256。

## 结论

| 状态 | 含义 | 由什么推动 |
| --- | --- | --- |
| `draft` | agent 的初稿，还没被读 | `res submit` |
| `first-read` | 可以给用户看了 | `res review --verdict pass` 或 `--verdict return` |
| `confirmed` | 用户确认了这份读解 | 终态（计划可以结题） |
| `superseded` / `withdrawn` | 被取代或撤回 | 终态 |

`res review` 是用户动作，需要 `--authorization` 带上用户本人的话（没有就退出码
7）。确认时会为计划检验过的方法记录写 review 标记，并把那些 Decision 移到
`review`；如果提交之后写标记失败，结论仍是已确认，同时得到
`LOOP.REVIEW_MARK_MISSING`（用 `methodology review --sync --apply` 修）。

## 方法论 Decision

| 状态 | 含义 | 由什么推动 |
| --- | --- | --- |
| `open` | 等用户决定 | `decision answer`（用户的话），或 `decision default`（agent 按已发布方法） |
| `decided` | 已选定某个选项 | `decision flag`（用户定的需带 Finding），或计划结论被确认 |
| `review` | 正在重新审视这个选择 | `decision keep`、`decision change` |
| `superseded` | 被另一条 Decision 取代 | 终态 |
| `withdrawn` | 用户撤回 | 终态 |

选了哪个选项是数据而不是状态：`decidedBy` 记录 `user` 还是 `agent-default`，
所以 agent 决定的点永远看得出来，也永远可以重开。

## 方法论轮次

每个方法论讨论 topic 都有编号的轮次（`<topic>#<n>`），`status` 为 `open` 或
`closed`；每个 topic 至多有一个打开的轮次。

| 状态 | 含义 | 由什么推动 |
| --- | --- | --- |
| `open` | topic 当前的轮次；它的文档、批注和批次都属于它 | `round close <topic> --quote "<用户的话>"`（用户动作） |
| `closed` | 已结束；文档和批注留在这一轮上，打开的 Decision 会带到下一轮 | 终态；`round open <topic>` 开启 `<topic>#<n+1>` |

## Blueprint 版本与提议

已批准的版本是带顺序编号的不可变快照。同一时刻至多一份提议在等待；一份新提议
或步骤编辑会把等待中的那份标成 `replaced`，并插入一个新的 `proposed` 版本。

| 状态 | 含义 | 由什么推动 |
| --- | --- | --- |
| `proposed` | 等待中的提议 | `blueprint approve --revision N` 或 `blueprint reject --revision N`（用户动作），或被更新的提议取代 |
| `approved` | 不可变的已批准版本 | 后来的提议基于它；它永远不会被编辑 |
| `rejected` | 用户驳回了这份提议 | 终态 |
| `replaced` | 等待期间被更新的提议取代 | 终态 |

步骤状态（`settled`、`settled_unconfirmed`、`only_in_document`、`open`、
`under_review`、`in_conflict`、`missing`、`postponed`）每次读取时由关联的
Ruling、Decision、Question 和 Risk 计算，从不存储。

## Question

| 状态 | 由什么推动 |
| --- | --- |
| `open` → `answered` | `question answer QST-… --answer … --finding FND-…`（必须有已记录的 Finding） |
| `open` → `converted` | `question convert QST-… --to DSN-…`（那条 Decision 取代该 Question） |
| `open` → `dropped` | `question drop` —— 用户的动作 |

## Risk

| 状态 | 由什么推动 |
| --- | --- |
| `open` → `realized` | `risk set RSK-… --status realized`（带 `--evidence`）；它依赖的每条 Decision 进入 `review` |
| `open` → `retired` | `risk set … --status retired`（风险不再适用） |

## Ruling

| 状态 | 含义 | 由什么推动 |
| --- | --- | --- |
| `proposed` | 待批准的文本，尚未生效 | `ruling approve` / `ruling reject`（用户） |
| `in force` | 已批准的文本就是这个项目的原则 | `ruling amend`（新文本，作为提议）、`ruling retire --reason` |
| `retired` / `withdrawn` | 不再生效 | 终态 |

批准时会校验用户看到的那个文本 id；`--choice` 里的文本不一致就是
`CHOICE_TEXT_MISMATCH`，什么都不写。

## 协作约定与术语

| 状态 | 由什么推动 |
| --- | --- |
| `proposed` → `agreed` | `agreement approve --expected-text …`、`glossary agree --expected-version …`（用户） |
| `agreed` → `retired` | `agreement retire`、`glossary retire` |
| `proposed` → `retired` | 同样的命令；对术语来说，这被记录为一次驳回 |

## Finding

| 状态 | 由什么推动 |
| --- | --- |
| 已记录 | `finding no-consequence --reason …` 标为不改变任何事 |
| 已记录 | `finding retract --reason … [--superseded-by FND-…]` |

被撤回的 Finding 仍然可读；新的链接指向它会被拒绝（`FINDING_RETRACTED`）。

## 批注批次

批次是 `review_batches` 里的一行，`status` 为 `draft` 或 `published`；它的指令
（`batch_instructions`）为 `open` 或 `closed`；每条批注的 `status` 为 `draft`、
`open`、`needs_research`、`answered`、`settled` 或 `dismissed`。

| 种类/状态 | 含义 | 由什么推动 |
| --- | --- | --- |
| 批次 `draft` | 旧版本的草稿遗留；还没发出 | 审阅完成时发送 |
| 批次 `published` | 带着用户的指令或发布请求发布 | 对批次行来说是终态（永不回退） |
| 指令 `open` | 等待 agent | `batch deliver`、`doc publish --for-batch`、`doc new --for-batch`，或 `batch instruct`（用户的话）；`note` 批次在发布时即关闭 |
| 指令 `closed` | 已交付，或用户的笔记立即关闭了它 | 终态 |
| 批注 `open` | 已保存：agent 可读可回复；审阅完成后才修改文档 | 用户保存它（旧 `draft` 发送时变为 `open`） |
| 批注 `needs_research` → `answered` | 需要调查，然后记录了 agent 的满足 | 回复或交付记录结果；在 workflow-v2 批注上，满足性的结果会让它保持 `answered`（已交付，没有人必须操作） |
| 批注 `settled` | 已结掉 | 用户，或交付后可选的 `confirm-delivered`（agent 依据）；除非用户重开，否则是终态 |
| 批注 `dismissed` | 带着 agent 或用户依据被搁置 | 除非用户重开，否则是终态 |

只有用户能重开一条 `settled` 或 `dismissed` 批注。已发布但指令行还不存在的批次
会显示为 `uninstructed`，直到 `batch instruct` 记录用户的话。

## run（登记库）

| 状态 | 由什么推动 |
| --- | --- |
| `running` → `finished` / `failed` | `run update --status …`、`run refresh`，或 `sync wandb-status --apply` |
| 任意 → 已删除 | `run delete` 打上删除时间戳；行还在，列表和矩阵不再显示它 |

## 接下来看什么

- {doc}`research-loop` —— 这些状态按你会遇到的顺序排列。
- {doc}`methodology-records` —— 每种记录的含义。
- {doc}`../reference/errors-and-exit-codes` —— 每次拒绝对应的错误码。
