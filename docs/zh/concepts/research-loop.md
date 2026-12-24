(zh-research-loop)=

# 科研闭环：从问题到下一轮

科研 SOP 是一种让研究保持可回答的方式。它不只记录数字，还记录问题、产出这些
数字所用的规则、用户对结果的解读，以及这些结果对下一次尝试的影响。

当你开始一项研究或开启一轮后续循环时，就跟着这个闭环走。内置的 TRPO 到 PPO 示例
展示了完整的第一轮循环，并为第二轮留下了一份草稿。

```text
0 Blueprint ──► 1 问题/topic ──► 2 方法论轮次 ──► 3 Plan
                                                    │
                                                    v
4 EXEC + Runs ──► 5 EV + RES ──► 6 Finding/Analysis
        ▲                                  │
        │                                  v
        └────────── 7 下一轮 ◄─────────────┘
             │
             ├──► 2 新的方法论轮次
             └──► 0 Blueprint 修订
```

下面的表是命令地图，不是完整状态模型。每个状态与转移见
{doc}`state-machines`。在 CLI 里，agent 每次写入都署上自己的名字
（`--agent <model>`）；agent 转述的用户动作原样带上用户的话（方法论动作带
`--quote` 或 `--choice`，工作流动作如 `ev label`、`decision set`、`res review`
和 `plan close` 带 `--authorization`）。用户自己的路径是 Web UI。

## 0. 从 Blueprint 开始

**这一步为什么存在：** 一项新研究可能在产出一个结果之前先冒出许多决策。Blueprint
是整项研究的简单进度地图，团队能看清哪些已经定了、哪些还开着、哪些还在后面。
建议先做它，因为它会随着关联记录一起变化，而不是变成一张无关的清单。

这一步产出并读取如下对象：

| 产出 | 动作 | CLI | Web UI |
| --- | --- | --- | --- |
| Blueprint v1（已批准） | agent（或你）提议；你批准 | `expnote methodology blueprint show`、`export-template`、`propose`、`approve`、`reject` | `#/p/ppo/methodology/blueprint` |

Blueprint 把有序的阶段和步骤各部分映射到 RUL、DSN、QST 和 RSK 记录。步骤状态是
计算出来的，不是存下来的。内置示例里，v1 已批准，v2 提议正在等待。见
{doc}`blueprint`。

## 1. 定义或发现问题

**这一步为什么存在：** 一个 topic、一份文档或一次对话不应悄悄变成问题。一条
`QST-` 记录给这个开放问题一个稳定的名字，而一个带日期的方法论 topic 给这个问题
一个讨论的地方。把两者分开，后来的决策就能指向问题本身。

用下面这张表区分 Question 记录和讨论 topic：

| 产出 | 动作 | CLI | Web UI |
| --- | --- | --- | --- |
| QST-0001，或一个带日期的方法论 topic | agent 或用户提出问题；用户可以回答/放弃 | `expnote methodology question new --text "..." --apply` | `#/p/ppo/methodology` |
| Topic `20260105_trpo-to-ppo` | agent 创建；用户设检查点 | `expnote methodology topic new 20260105_trpo-to-ppo --title "TRPO vs PPO"` | `#/p/ppo/methodology/topic/20260105_trpo-to-ppo` |

topic 是一个带日期的对话容器，不是问题记录。

## 2. 在方法论中讨论

**这一步为什么存在：** 讨论把零散的阅读和反馈变成可复用的方法记录。Ruling
陈述原则，Decision 敲定设计点，Question 保存开放问题，Risk 指出失败情形，
Finding 总结证据。文档和批注则保留确切的措辞以及它们所指的版本。

下表说明讨论的产出以及谁可以改动它们：

| 产出 | 动作 | CLI | Web UI |
| --- | --- | --- | --- |
| RUL-0001、DSN-0001、TERM-0001、QST-0002、RSK-0001、FND-0001 | agent 提议/记录；**你批准、回答或同意** | `expnote methodology round open\|close`、`ruling`、`decision`、`glossary`、`finding`、`question` | `#/p/ppo/methodology/topic/20260105_trpo-to-ppo` |
| DOC-0001 及其版本；BAT-0001 批注 | 你批注并发布；agent 回复 | `expnote methodology doc new\|publish\|show`；`reply`；`confirm-delivered` | 方法论文档页 |

文档、版本和按小节锚定的批注保留确切的措辞和目标版本。见
{doc}`documents-and-rounds` 和 {doc}`annotations`。

## 3. 制定并批准 Plan

**这一步为什么存在：** Plan 就是预注册。在数据出现之前，它就说清楚问题、范围、
预测、测量方式和判定标准。这样才能把计划好的读解和事后编的故事区分开。

**审批链接闸门：** 一份 Plan 必须说明它检验哪条方法论 Decision 或 Question，
或者必须记录是你本人直接要求的。`methodology plan link` 命令给 Plan 一条检验
链接和写下的预测。没有这样的链接或请求，审批会拒绝继续。

Plan 与审批动作如下：

| 产出 | 动作 | CLI | Web UI |
| --- | --- | --- | --- |
| PLAN-001，链接到 DSN-0001 或 QST-0001 | agent 起草；**你批准** | `expnote new plan --id PLAN-001 --title "..." --apply`；`expnote methodology plan link PLAN-001 --tests DSN-0001 --prediction "..." --agent <model> --apply` | `#/p/ppo/plan/PLAN-001` |

审批是有闸门的：计划必须检验一条仍然有效的 DSN 或 QST，或者包含一条已记录的
用户请求。内置示例的 `PLAN-001` 检验 `DSN-0001`。`expnote methodology plan
request` 记录一条直接的用户请求。

## 4. 执行并登记 Runs

**这一步为什么存在：** 训练或实验可以在 expnote 之外发生，但研究必须记录哪些
Run 登记库的 run 属于它。EXEC 阶段先冻结规则，这样后来的改动就不能悄悄改写
方法。

执行有两个相连的部分：先冻结一个 EXEC 阶段，再绑定已存在的 Run：

| 产出 | 动作 | CLI | Web UI |
| --- | --- | --- | --- |
| PLAN-001-S1、已冻结的规则哈希 | agent 准备；用户确认规则 | `expnote new exec --plan PLAN-001 --stage S1 --title "Two-arm comparison" --apply`；`expnote exec freeze PLAN-001-S1 --rules-decision PPO-DEC-0002 --apply` | `#/p/ppo/plan/PLAN-001` |
| 已登记的 Run 行 `t2p-trpo-s1`，绑定到 EXEC | agent 登记/结束 Run；用户不批准规则改动 | `expnote run add`、`expnote run update`；`expnote exec advance <EXEC> --to running --run t2p-trpo-s1 --apply` | Run 登记库 `#/run/t2p-trpo-s1` |

EXEC 冻结会在 run 开始前固定规则哈希。改规则需要有偏差记录并重新冻结。run
登记是分开的：`exec advance --run` 绑定一条已存在的 Run 记录；它不创建也不
启动训练。

## 5. 呈现 Evidence 并写 Result

**这一步为什么存在：** 读者一旦看到结果，就容易偏向想要的答案。Evidence 标签在完整
读解之前记下图看起来怎样，用的是 Plan 在有数据之前就声明的列。

**结题闸门：** 光有 Result 还不够给 Plan 结题。你要审阅并确认判定，而且该 Plan
产出的每个 Finding 都必须落实，或给出明确的无后果理由。

Evidence 和 Result 各有自己的 actor 与闸门：

| 产出 | 动作 | CLI | Web UI |
| --- | --- | --- | --- |
| EV--PLAN-001 Two-arm comparison，先渲染再打标签 | agent 渲染并打标签，引用你的原话或已确认的 decision | `expnote new ev --plan PLAN-001 --exec PLAN-001-S1 --title "Two-arm comparison" --apply`；`expnote ev label ...` | `#/p/ppo/ev/EV--PLAN-001 Two-arm comparison` |
| RES-PLAN-001，已确认 | agent 提交；**你审阅并确认或退回** | `expnote new res --plan PLAN-001 --title "..." --apply`；`expnote res submit`；`expnote res review --verdict pass --authorization "..." --apply` | `#/p/ppo/note/RES--PLAN-001 Two-arm readout` |

EV 按 EXEC 阶段划分，只能引用绑定到该阶段的 Run。RES 每个 Plan 循环一份，说明
针对预测的判定。确认 Result 是用户动作，同时也确认了标签。见
{doc}`evidence-result-analysis`。

## 6. 记录 Finding 并决定要不要 Analysis

**这一步为什么存在：** 判定还不等于对方法的影响。Finding 把具体主张和结果分开，
并把它们连到 Ruling、Decision、Question 或 Risk 上。Analysis 是可选的、跨多个
Result 的更大综合；是否要写这种综合由你决定。

这一阶段的产出和动作如下：

| 产出 | 动作 | CLI | Web UI |
| --- | --- | --- | --- |
| FND-0001 / FND-0002，链接到 PLAN-001 和 DSN-0001 | agent 提议；用户决定如何处置 | `expnote methodology finding add ... --apply`；`finding no-consequence` | `#/p/ppo/methodology` |
| 可选的研究 Analysis | **你决定要不要写**；agent 起草 | `expnote new analysis --title "..." --results RES-A --results RES-B --apply` | `#/p/ppo/methodology/doc/<DOC-id>` |

Analysis 命令是新增的，会故意拒绝未确认的 Result。每个 Plan 循环仍然只有一份
最终 Result。Finding 与 Evidence 和 Analysis 都不同：Finding 是一条有来源的主张
或解释，链接进方法论。

## 7. 回流并开启下一轮

**这一步为什么存在：** 只有当闭环改变下一项研究时，它才真正有用。已确认的
Result 把 Decision 推到 review，Finding 可以创建或回答方法记录，Blueprint 提议
可以修订整份工作计划。新的一轮或新 Plan 把这些影响变成下一次检验。

反馈这一侧可以产出若干相连的改动：

| 产出 | 动作 | CLI | Web UI |
| --- | --- | --- | --- |
| review 中的 DSN、新的 RUL/QST/RSK、Finding | agent 准备；**你保留或修改决策** | `expnote methodology trace DSN-0001`；`expnote methodology round open\|close` | 方法论索引页/topic 页 |
| Blueprint 修订提议 v2 | agent 提议；**你批准或驳回** | `expnote methodology blueprint propose FILE --agent <model> --apply`；`expnote methodology blueprint approve --revision N --agent <model> --quote "..." --apply` | `#/p/ppo/methodology/blueprint` |
| PLAN-002 和一轮新的讨论 | agent 起草；用户批准新计划 | `expnote new plan --id PLAN-002 --title "..." --apply` | `#/p/ppo/plan/PLAN-002` |

结题闸门需要一份已确认的 Result，并且该 Plan 产出的每个 Finding 都已处置。
`expnote plan close ... --authorization "..." --apply` 不能用 `--force` 绕过
未落实的 Finding。

## 示例里的这个闭环

内置的 `ppo` 项目是独立的（`layout: managed`、`carrier: sqlite`）；它的文档存在
SQLite 里，各自以自己的 id（如 `PLAN-001`）显示。它从方法论 topic
`20260105_trpo-to-ppo` 开始。第 1 轮是一个 documents 模式的轮次，包含 `DOC-0001`
（“Update rule”），其第一版被审阅并重写为 v2，以及轮次总结 `DOC-0002`。

发布 `BAT-0001` 时，两条用户批注被挂到确切的文档上：“Both arms should sit in one
plan, not two.” 成为 `RUL-0001`，“State the KL target before the run.” 成为
`RUL-0002`。agent 交付了 `DOC-0001` v2，两条批注就此落定。`RUL-0001` 和
`RUL-0002` 被批准为生效的 ruling。

讨论还产出了 `DSN-0001`：“Which update rule does the first comparison test?” 用户
用这句话选了 `clip`：“Use the clipped surrogate for the first comparison, with
TRPO as the other arm.”

经用户批准的链条随后变成 `PLAN-001`。它提交时带了一份严格工作流约定：一个
`comparison` 交付物（`review: user`，文件 `curve`，标准为最终平均 return 和平均
KL），并由已确认的科研决策 `PPO-DEC-0001` 批准（`confirmedBy: agent-for-user`，
合成的授权语为 “Approve PLAN-001 and run the baseline as written.”）。该 Plan
检验 `DSN-0001`，并预先注册：当 PPO-clip 的 return 落在 TRPO 的 seed 波动范围内、
且平均 KL 低于目标时，它不逊于 TRPO。

执行之前，`PLAN-001-S1` 在已确认的工程决策 `PPO-DEC-0002` 下冻结
（`confirmedBy: agent-for-user`；授权语为 “Confirm the rules summary for the first
stage; freeze it.”）。它存储的与计算出的规则哈希一致，并绑定到工作区 `ppo-runs`
里、topic “Two-arm baseline” 下的四条已有 Run 登记库记录：`t2p-trpo-s1`、
`t2p-trpo-s2`、`t2p-ppo-s1` 和 `t2p-ppo-s2`。这些 run 都是 `finished`，并带有
`metadata.synthetic: true` 标签。

证据笔记 `EV--PLAN-001 Two-arm comparison`（`DOC-0006`，附录 `DOC-0007`）从
`evidence/curve.json` 注册，展示端点表和 `trpo-vs-ppo.svg`；agent 替用户给它打了标签
（`labelledBy: agent-for-user`）：TRPO 是对照组，PPO-clip 在 seed 波动范围内
不逊于它。

`RES-PLAN-001`（`DOC-0008`）确认了针对合成玩具任务的预注册判定。用户审阅并
确认了它（`reviewed_by: agent-for-user`；授权语为 “Pass the two-arm readout; the
pre-registered verdicts hold.”）。随后有两条 Finding：`FND-0001` 说裁剪后的
实验组在 seed 波动范围内与 TRPO 相当，`FND-0002` 说 seed 方差解释了那个差距。
`FND-0002` 被标为无后果，因为它不改变任何方法选择。`PPO-DEC-0003`
（`confirmedBy: agent-for-user`；授权语为 “Close the baseline plan; the readout is
confirmed.”）给 `PLAN-001` 结了题。

第二个 topic `20260119_clip-vs-kl`（“Epsilon or KL-penalty”）有一个打开的
轮次，里面是 `DOC-0003`、开放问题 `QST-0002`、风险 `RSK-0001`、Finding
`FND-0003` 和 `FND-0004`，以及提议中的约束 `RUL-0003`。

已确认的 Result 让 `DSN-0001` 进入 review。另有一条独立的 Decision `DSN-0002`
开着：“Which arm does the next comparison run?” 它的选项是 epsilon 扫描或自适应的
KL 惩罚变体。`PLAN-002`（名为 “Clip epsilon ablation”）是检验 `DSN-0002` 的
草稿，工作流决策 `PPO-DEC-0004`（“Choose the next arm for PLAN-002”）已提议。
Blueprint 的 v2 提议正在等你批准或驳回；它增加了一个撰写步骤和一个更靠后的
长跑步骤。协作约定 `WA-0001`、提议中的 ruling `RUL-0003` 以及三个术语也都等着
用户处理。

## 偏差

任何偏离已冻结 EXEC 规则的事都写进偏差登记表，并标出影响：`none`、`weak`、
`moderate` 或 `affects`。把这个影响带进 Result，后来的读者才能判断这是一次不是
打了折扣的读解。

## 接下来

- {doc}`evidence-result-analysis`
- {doc}`methodology-records`
- {doc}`state-machines`
- {doc}`../tutorials/research`
