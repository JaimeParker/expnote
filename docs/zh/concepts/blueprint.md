(zh-concept-blueprint)=

# Blueprint

Blueprint 是整项研究唯一的一张地图。它让你看到这项研究想达成什么、哪些工作已经
落定、哪些还开着、哪些还在后面。

在创建第一份 Plan 之前先认识 Blueprint。它从属于这项研究的 Ruling、Decision、
Question 和 Risk 记录里生长出来，每一行都显示那部分计划里该有什么证据或行动。

每项研究保留一份。它不是第二个任务追踪器：它的阶段和步骤状态随着关联的方法记录
自动更新。当某条 Decision 被回答或进入 review，或者某条 Ruling 生效，Blueprint
会自动显示新的状态。

## 版本与提议

已批准的 Blueprint 版本是一份可读的快照：后来的工作不会改写它。修改已批准的
结构会产生一份提议，而不是改动已批准的版本。expnote 同一时刻至多保留一份等待中
的提议。如果 agent 在一份提议等待时又提出替代方案，两份提议都留在历史里，但只有
最新那份在等你决定。只有你能批准或驳回它。批准会创建下一个已批准版本，并且绝不
悄悄修改关联的 RUL、DSN、QST 或 RSK 记录。

内置的 `ppo` 示例有已批准的 v1 和一份等待中的 v2 提议。用
`methodology blueprint show --version 1` 读 v1，用 `blueprint show` 查看当前已
批准版本或等待中的提议。

## CLI

想在一个 Web UI 之外导出和审阅地图时，CLI 很有用。先读取已批准或等待中的结构，
编辑一份模板副本，再让 propose 命令在改动项目之前校验文件。

```bash
expnote methodology blueprint show [--version N] [--format markdown|json] [--json]
expnote methodology blueprint export-template [--proposal] [--out FILE] [--json]
expnote methodology blueprint propose FILE [--reason "…"] [--apply] --agent <model> [--json]
expnote methodology blueprint approve --revision N --agent <model> --quote "…" --apply
expnote methodology blueprint reject --revision N --agent <model> --quote "…" --apply
expnote methodology blueprint diff [--from V] [--to V] [--json]
```

`export-template` 为已批准或等待中的版本写出一份提议形状的文件。`propose` 不带
`--apply` 时预演语义差异；带 `--apply` 时存入等待中的提议。`approve` 和 `reject`
需要确切的等待中修订号和用户本人的话。它们是**你的**动作：你在 Web 页面上批准
或驳回。CLI 形式是给转述你的话的 agent 用的，所以它会指明 agent
（`--agent <model>`）并原样带上你的话（`--quote`、`--choice` 或 `--choice-file`）；
见 {doc}`authorship`。

## 为新研究开始一份 Blueprint

按这个编号顺序做。

1. **导出模板。** 运行
   `expnote methodology blueprint export-template --out blueprint.yml`。
   还没有 Blueprint 时，这会创建一份起始结构。不带 `--apply`，提议类命令都只是
   预演。
2. **编辑文件。** 按研究顺序保留阶段。添加部分和步骤，并在每一步的链接里放入
   RUL、DSN、QST 或 RSK id。写简短的标题和摘要，让另一个读者也能看懂。
3. **预演提议。** 运行
   `expnote methodology blueprint propose blueprint.yml --agent <model> --reason "Initial study map"`。
   它会打印逐步差异。不带 `--apply`，不会改动项目。
4. **应用提议。** 预演没问题后加上 `--apply`：
   `expnote methodology blueprint propose blueprint.yml --agent <model> --reason "Initial study map" --apply`。
   提议会等待你处理。
5. **批准它（你）。** 在 `#/p/<project>/methodology/blueprint` 审阅差异并选择
   **Approve** 或 **Reject**。如果你改为告诉 agent，由它转述你的话：
   `expnote methodology blueprint approve --revision N --agent <model> --quote "Approve this Blueprint" --apply`
   （或者 `blueprint reject` 带同样的参数）。

## Web 页面

打开 `#/p/<project>/methodology/blueprint`。页面展示阶段 × 部分的视图、流程
大纲、等待中提议的差异，以及按是否属于某个步骤分组的全部有效记录。编辑一个步骤
会开启一份提议，或更新等待中的提议。**Approve** 和 **Reject** 是用户动作。

## 示例里的进度

`ppo` 示例使用三个阶段和三个部分：

```text
                         Frame the comparison  Run the comparison  Tune and follow up
Objective                ● State KL target     ↻ Update rule        –
Evidence                 ● One plan            ● Toy check  ◇ Seed  –
                                                      spread
Tuning                   –                     –                    ○ Choose next arm
                                                                    ◷ Adaptive KL-penalty variant (later)
```

这张网格是 `METHODOLOGY.md` 的紧凑视图：第一阶段里，目标和证据都有已落定的
步骤；第一次比较正在 review；下一步实验组的决策开着；自适应 KL 惩罚变体是一个
更靠后的步骤，在该决策作出前显示为推迟。

## 状态图例

下面的符号由 `methodology_blueprint.py` 每次读取页面时计算。按“关注优先”列表里
第一个适用的状态决定该步骤的主符号。

| 符号 | 状态 | 什么时候适用 |
| --- | --- | --- |
| ● | 已落定（Settled） | 关联的 Ruling 已生效、Decision 由用户选定，或 Question 已回答或已转化。 |
| ◐ | 已落定但未确认（Settled but unconfirmed） | 关联的 Decision 由 agent 的默认方法选定，或来自迁移的决策库；它可能需要用户确认。 |
| ↻ | 审阅中（Under review） | 关联的 Decision 处于 review 状态，或重开的 Decision 又回到 open。 |
| ○ | 打开（Open） | 该步骤有一条打开的 Decision 或 Question，或有一条尚未生效的提议中 Ruling。 |
| ≠ | 冲突（In conflict） | 已批准或已提议的步骤文本里包含分歧。 |
| ✕ | 缺失（Missing） | 该步骤既没有有效记录，也没有解释它的文档。 |
| ◇ | 仅在文档里（Only in a document） | 该步骤有链接的文档，但还没有让它落定的方法记录。 |
| ◷ | 已推迟（Postponed） | 该步骤处于 `later` 范围，无论其它记录状态如何。 |
| – | 没有步骤（No step） | 该阶段与该部分的交集为空。 |

判断顺序是：冲突、审阅中、打开、已落定但未确认、已落定、仅在文档里，最后是
缺失。处于 later 的步骤始终显示为已推迟。

## 结果如何修订 Blueprint

一份 Plan 结题后，已确认的 Result 可能改变一条被检验的 DSN、产生新的 Finding，
或暴露一个缺失或推迟的部分。agent 会提议一次 Blueprint 修订，记录这个结果以及
接下来的阶段或步骤。用户审阅并批准或驳回这份提议，它才成为已批准版本。下一个
方法论轮次可以在那次修订上开始，而新的 Plan 可以检验改动后的 Decision 或
Question。
