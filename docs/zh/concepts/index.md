(zh-concepts-index)=

# 核心概念

这一组页面讲 expnote 是怎么搭起来的：某个事实该放进哪个存储，记录如何在状态之间
流动，以及人与 agent 的边界画在哪里。刚上手的话按下面顺序读；只关心某个具体问题
的话，每一页都能单独看。

| 页面 | 回答什么 |
| --- | --- |
| {doc}`records-and-stores` | 三个存储各存什么，某个事实以谁为准？ |
| {doc}`run-registry` | MOC、topic、run、分析文档、benchmark 矩阵怎么拼在一起？ |
| {doc}`research-loop` | 计划如何变成执行、证据、结论和 Finding？每一步的闸门是什么？ |
| {doc}`methodology-records` | Ruling、Decision、Question、Finding、Risk、协作约定、术语分别是什么，怎么连？ |
| {doc}`documents-and-rounds` | 文档正文存在哪里，版本是什么，批注批次和轮次怎么运作？ |
| {doc}`authorship` | agent 能写什么，什么必须用用户的原话，如何强制执行？ |
| {doc}`state-machines` | 每种记录的状态，以及是哪条命令把它推过去的。 |

## 一页版总结

- **记录是 SQLite。** run 登记库、方法记录库、决策库都是数据库；Web UI 和 CLI
  读写的是同一批行。
- **笔记是 Markdown。** 计划、执行计划、证据页、结论是普通本地研究文件夹
  （`vault`——这是历史上 CLI/配置里对这个普通本地 Markdown 根目录的叫法，它
  *可以可选地*是一个 Obsidian vault；不需要 `.obsidian/` 目录。布局术语见
  {doc}`术语表 <../reference/glossary>`）里手写的文件。
  expnote 校验并索引它们，不会偷偷改写。
- **一切都是链接。** run 属于 topic；计划检验某个 Decision；证据引用 run；结论
  引用证据；Finding 引用来源。链接就是数据本身：`methodology trace` 和思维导图
  都是现算出来的。
- **写入先预演。** 每个会写数据的命令在加 `--apply` 之前都是 dry run，退出码 4。
- **署名是显式的。** agent 的动作署名到 agent，用户的动作带上用户的原话。被拒绝
  是错误，不是警告。

## 接下来读什么

- 刚接触：{doc}`../start/quickstart` 和 {doc}`../start/mental-model`。
- 想动手：{doc}`../tutorials/index`。
- 逐条查命令：{doc}`../reference/cli`。

```{toctree}
:hidden:

records-and-stores
run-registry
research-loop
methodology-records
documents-and-rounds
authorship
state-machines
```
