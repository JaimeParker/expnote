(zh-concepts-index)=

# 工作原理

这一组页面讲 expnote 两大功能背后共通的部件：一项事实住在哪里、谁可以写它，
以及记录如何在状态之间变化。

一段话总结：expnote 有**两大功能**——**Run 登记库**（功能一，记录 run、分析
文档和 benchmark 矩阵）和**科研 SOP**（功能二，管理 Blueprint、讨论轮次、方法
记录、带闸门的计划、证据、结果和分析）。两者中的记录都保存在本地 SQLite 存储里；
你手写的科研循环笔记（`PLAN`、`exec`、`EV`、`RES`）是本地研究文件夹里的普通
Markdown 文件。一切都是链接起来的：run 属于某个 topic，计划检验某条 Decision，
证据引用 run，结果引用证据，Finding 回流进方法论。会修改数据的命令默认只预演，
需要 `--apply`；署名是显式的：agent 的动作指明 agent，用户动作带上用户本人的话。

| 页面 | 回答什么 |
| --- | --- |
| {doc}`records-and-stores` | 哪个库存哪项事实、两套 id 空间、磁盘布局，以及哪些内容是手写、生成或导出的？ |
| {doc}`authorship` | agent 能写什么、什么必须用用户本人的话，以及如何强制执行？ |
| {doc}`state-machines` | 每种记录的状态，以及是哪条命令推动它。 |

各功能专属的概念住在各自的功能入口下：

- 功能一：{doc}`run-registry`，入口 {doc}`../runs/index`。
- 功能二：{doc}`research-loop`、{doc}`documents-and-rounds`、
  {doc}`methodology-records`、{doc}`blueprint`、{doc}`glossary-terms`、
  {doc}`annotations` 和 {doc}`evidence-result-analysis`，入口
  {doc}`../sop/index`。

## 接下来读什么

- 刚接触这个工具：先读 {doc}`../start/mental-model`，再读
  {doc}`../start/quickstart`。
- 想动手：{doc}`../tutorials/index`。
- 逐条查命令：{doc}`../reference/cli`。
