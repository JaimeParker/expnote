# 指南

操作型指南。每篇只讲一件事，从开始到结束：浏览某个 Web UI、转述用户的话、
做备份、升级数据库，或者查清一条命令为什么被拒绝。

如果你是第一次使用 expnote，先读 {doc}`../tutorials/index`。这些页面假定你已经
知道 run 记录、methodology 记录和 document 分别是什么
（{doc}`../concepts/records-and-stores`）。

## 指南

| 指南 | 回答的问题 |
| --- | --- |
| {doc}`web-ui-runs` | 怎么读和改 `/` 上的 Run Registry？合集、run、doc、benchmark、图表。 |
| {doc}`web-ui-research` | 怎么读和用 `/research/` 上的 Research Web UI？总览、Methodology、记录页、发布对话框。 |
| {doc}`run-templates` | 怎么给 topic 选模板、记录机器人评测、附加视频和日志、维护带版本的 rig？ |
| {doc}`run-templates-extending` | 怎么写自己的模板、字段类型或页面组件？ |
| {doc}`agent-protocol` | agent 能做什么、用哪些参数、一个回合按什么顺序做？ |
| {doc}`backup-and-restore` | 哪种备份是完整的、哪种是部分的，各自怎么恢复？ |
| {doc}`upgrade-and-rollback` | 库怎么迁移，怎么安全地回到旧代码？ |
| {doc}`collection-rename` | MOC 改名为合集：改了什么、自动迁移做了什么、要重启或更新什么？ |
| {doc}`doc-links` | `[[文档]]` 与 `[[标题]]` 链接和反向链接怎么用？schema 7 到 8 的迁移会对我的工作区做什么？ |
| {doc}`troubleshooting` | `validate`、`check`、`methodology check` 或 `doctor` 为什么报警，接下来该跑什么？ |

前两篇写给用浏览器的人；两篇运行模板指南讲一个 topic 记录什么、以及怎样扩展它。`agent-protocol` 写给运行 `expnote methodology` 的模型。
后四篇写给要把项目维持几个月的人。

## 这些指南怎么配合

用户在浏览器里工作，agent 在终端里工作，两边写同一批 SQLite 库：

- Run Registry（`/`）读 run 工作区：合集、topic、run、分析文档和 benchmark 矩阵。
- Research Web UI（`/research/`）读研究项目：plan、exec plan、evidence、result、
  execution decision、TODO，以及用户真正动手的 methodology 页面。
- agent 把用户的话记进 methodology 库，页面把它们显示出来。页面上没有任何东西
  在等一次事后的“确认”。

{doc}`web-ui-runs` 与 {doc}`web-ui-research` 讲每个页面显示什么；
{doc}`agent-protocol` 讲同一个循环的终端一侧。

## 模板

有两篇是可复用的起点，而不是叙述：

- {doc}`../templates/training-record-example` —— 一条写完的 run 记录：
  purpose、relation、result、metadata 和 analysis，外加一篇跨 run 文档和一张图表。
- {doc}`../templates/plan-exec-evidence-result` —— 一个 plan 走过的四类研究笔记
  （plan、exec plan、evidence 及其附录、result），与 schema 3 对齐。

复制它们，换掉 id 和数字，删掉用不上的部分。

## 每篇指南都遵循的约定

- 命令需要项目时，`expnote` 用 `--project`、`--workspace` 或当前活动项目；
  指南里写出的命令都可以直接运行。
- 每个写操作都先预演：不加 `--apply` 时它打印将要做的修改并以 **4** 退出。
  `--apply` 才提交，同时把审计事件写进 `events.jsonl`，并以 0 退出。
- 要解析输出就加 `--json`。所有命令的信封相同，见 {doc}`../reference/json-envelope`。
- 退出码是稳定的：0 成功，1 有 finding，2 用法错误，3 未找到，4 预演有待写改动，
  5 冲突或被拒绝，6 环境问题，7 缺用户原话或原话不匹配
  （{doc}`../reference/errors-and-exit-codes`）。
- 每个错误都带一行 `remediation`。先照着做，再往下读本指南：大多数拒绝都直接
  点出了能解开它的那条命令。

:::{note}
`docs/guides/discussion-agent-guide.md` 是 `expnote methodology` 的长篇协议参考，
包含 adopt 之前的（`discuss`）模型、完整的 `respond` 文件和旧的 ruling 命令。
这里几篇是面向任务的简版；两者若有出入，以你在读的这几篇为准，因为它们描述的
是当前模型。
:::

## 接下来去哪

- 用合成数据走一遍整个循环：{doc}`../tutorials/index`。
- 每条命令的全部参数：{doc}`../reference/cli`。
- 不认识的 id、错误码和术语：{doc}`../reference/glossary`。

```{toctree}
:maxdepth: 1
:hidden:

web-ui-runs
web-ui-research
run-templates
run-templates-extending
agent-protocol
backup-and-restore
upgrade-and-rollback
collection-rename
doc-links
troubleshooting
```
