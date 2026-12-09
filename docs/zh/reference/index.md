(zh-reference-index)=

# 参考

这些页面描述 expnote 的实际实现，而不是教程里的简化说法。需要确切的选项名、退出码、
错误码、JSON 字段、环境变量或路径时，查这里。

```{toctree}
:hidden:

cli
json-envelope
errors-and-exit-codes
storage-layout
env-vars
glossary
```

{doc}`命令参考 <cli>`
: 按六层能力分组的全部命令，以及项目采用新模式后退役的命令。

{doc}`JSON 信封 <json-envelope>`
: `--json` 打印的信封、试运行约定，以及 `respond`、`--choice` 和 `--source`
  接受的 YAML 与 JSON 结构。

{doc}`错误与退出码 <errors-and-exit-codes>`
: 八个退出码及其 HTTP 映射，并按类别列出错误码与警告码。

{doc}`存储布局 <storage-layout>`
: 配置目录、数据目录、各项目的 SQLite 库、导出包，以及 `_expnote/` 中的文件。

{doc}`环境变量 <env-vars>`
: 用于改换主目录、指明执行 agent、关闭浏览器的变量，以及仅供测试使用的变量。

{doc}`术语 <glossary>`
: 命令行、库和页面共用的编号与术语。

具体任务见 {doc}`快速上手 <../start/quickstart>`、
{doc}`核心概念 <../concepts/index>`、{doc}`教程 <../tutorials/index>` 和
{doc}`操作指南 <../guides/index>`。
