(zh-state-machines)=

# 状态机

expnote 里每种记录的状态空间都很小：一条命令把它推到下一个状态，不允许的移动会被
拒绝。这一页把它们集中起来，这样看到一个 id 和状态，你就知道下一步可能是什么。

两条规则处处适用：

- **写入先预演。** 不带 `--apply` 的命令是 dry run，退出码 4。
- **拒绝就是错误。** 被拒绝的移动什么都不写，并返回退出码 5（冲突或闸门），除非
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

- **审批**需要一条方法链接：`methodology plan link … --tests DSN-…` 或
  `methodology plan request … --quote …`。没有就是 `LOOP.PLAN_UNLINKED`（5）。
  在 v14 迁移时就存在的计划豁免。
- **`GATE_FAILED`（退出码 1）** 表示这一步还没准备好，输出里会列出缺什么。
- **`confirmed`** 需要该计划有一份已确认的结论。
- **结题**在这份计划产出的任何 Finding 还没落实时会被拒绝（`LOOP.NO_FINDING`、
  `LOOP.FINDING_UNRESOLVED`），`--force` 不跳过这个闸门。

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
| `rendered` | 页面已生成，等待打标签 | `ev label set`、`ev label commit`（用户动作） |
| `labelled` | 用户给图和端点表打过标签 | 终态 |
| `label-na` | 不适用打标签，并已说明 | 终态 |

打标签的步骤需要用户授权；`ev label show` 会打印标签表和作为 compare-and-swap 基准
的 sha256。

## 结论

| 状态 | 含义 | 由什么推动 |
| --- | --- | --- |
| `draft` | agent 的初稿，还没被读 | `res submit` |
| `first-read` | 可以给用户看了 | `res review --verdict pass` 或 `--verdict return` |
| `confirmed` | 用户确认了这份解读 | 终态（计划可以结题） |
| `superseded` / `withdrawn` | 被取代或撤回 | 终态 |

`res review` 是用户动作，需要 `--authorization` 带上用户原话（没有就退出码 7）。
确认时会为计划检验过的方法记录写 review 标记，并把那些 Decision 移到 `review`；
如果提交之后写标记失败，结论仍是已确认，同时得到 `LOOP.REVIEW_MARK_MISSING`
（用 `methodology review --sync --apply` 修）。

## 方法 Decision

| 状态 | 含义 | 由什么推动 |
| --- | --- | --- |
| `open` | 等用户决定 | `decision answer`（用户原话），或 `decision default`（agent 按公开方法） |
| `decided` | 已选定某个选项 | `decision flag`（用户定的需带 Finding），或计划结论被确认 |
| `review` | 正在重新审视这个选择 | `decision keep`、`decision change` |
| `superseded` | 被另一条 Decision 取代 | 终态 |
| `withdrawn` | 用户撤回 | 终态 |

选了哪个选项是数据而不是状态：`decidedBy` 记录 `user` 还是 `agent-default`，
所以 agent 决定的点永远看得出来，也永远可以重开。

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

| 状态 | 含义 | 由什么推动 |
| --- | --- | --- |
| 已发布、无指令 | 用户发布了，但没记下指令 | `batch instruct` |
| 已下令 | 批次带着用户选择的选项 | `batch deliver` |
| 已交付 | agent 交付了对应类型的记录 | 终态 |
| 历史批次 | 在对话框出现之前发布的 | 终态，什么都不要求 |

## run（登记库）

| 状态 | 由什么推动 |
| --- | --- |
| `running` → `finished` / `failed` | `run update --status …`、`run refresh`，或 `sync wandb-status --apply` |
| 任意 → 已删除 | `run delete` 打上删除时间戳；行还在，列表和矩阵不再显示它 |

## 接下来看什么

- {doc}`research-loop` —— 这些状态按你会遇到的顺序排列。
- {doc}`methodology-records` —— 每种记录的含义。
- {doc}`../reference/errors-and-exit-codes` —— 每次拒绝对应的错误码。
