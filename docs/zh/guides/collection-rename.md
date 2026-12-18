# 升级说明：MOC 改名为合集

run 登记库的第一层分组以前叫 **MOC**（“内容地图”），现在叫**合集**（collection）：
一组有名字的主题。这条记录、命令、选项、JSON 键、Web 路由和 SQLite 模式一起改了名。
本页列出改了什么、已有工作区第一次被打开时会发生什么，以及哪些事要手工做。

这是**彻底改名**：旧的命令、选项、JSON 键和 API 名字都已移除，没有别名。使用它们的
脚本和 agent 提示词在更新之前会失效。

## 改了什么

| 旧 | 新 |
| --- | --- |
| `expnote moc add` / `list` / `show` / `update` / `delete` | `expnote collection add` / `list` / `show` / `update` / `delete` |
| `expnote moc topic add` / `list` | `expnote collection topic add` / `list` |
| `--moc-id`（所有接受它的命令） | `--collection-id` |
| `markdown table … --moc-path`（手工维护的笔记） | `markdown table … --collection-path` |
| `init --moc-path`、`workspace unpack --moc-path`（旧的自动索引文件） | `--index-path` |
| `config.toml` 的 `moc_path` 键（旧的自动索引） | `index_path`；没有 `index_path` 时仍会读取旧键 |
| `run query --where moc_id=… / moc_title=…` | `--where collection_id=… / collection_title=…` |
| `--json` 键 `moc_id`、`moc_title`、`moc_path`、`curated_moc_sections`、`moc` | `collection_id`、`collection_title`、`collection_path`、`curated_collection_sections`、`collection` |
| 能力键 `moc.add` … `moc.topic.list`、`create_moc` | `collection.add` … `collection.topic.list`、`create_collection` |
| `/api/mocs`、`/api/mocs/{id}`、`/api/mocs/{id}/topics` | `/api/collections`、`/api/collections/{id}`、`/api/collections/{id}/topics` |
| `/api/runs` 与 `/api/docs` 的查询参数 `?moc_id=` | `?collection_id=` |
| 载荷键 `moc_id`、`moc_title` | `collection_id`、`collection_title` |
| 错误 `MOC not found` | `Collection not found` |
| Web 路由 `#/mocs`、`#/moc/<id>` | `#/collections`、`#/collection/<id>` |
| SQLite 表 `mocs`、`moc_entries`；列 `topics.moc_id`、`docs.moc_id`、`moc_entries.moc_path` | `collections`、`collection_entries`；`collection_id`；`collection_entries.collection_path` |
| Markdown 标记 `<!-- expnote:moc-table:start/end -->` | `<!-- expnote:collection-table:start/end -->` |
| 生成的标题 `# Experiment MOC` | `# Experiment Collections` |
| 文档笔记受管行 `- moc: <title>` | `- collection: <title>` |
| 审计事件 `moc.add` / `moc.update` / `moc.delete`，载荷 `moc_id` | `collection.add` / `collection.update` / `collection.delete`，载荷 `collection_id` |

有三样东西是有意保持可用的，因为它们是用户已经拥有的数据：

- 已有 `config.toml` 里的旧 `moc_path` 键；
- Markdown 文件里旧的 `expnote:moc-table` 标记，它会被当作合集表读取；
- 旧的 `#/mocs` 或 `#/moc/<id>` 书签，会重定向到新路由。

你自己起的 id 和标题不会被改动：叫 `baseline-moc` 的合集仍然是这个 id。新合集的 id
用 `collection` 前缀生成；已有的 id 保持不变。预置的 `default` 合集的摘要
`Migrated default MOC.` 会变成 `Migrated default collection.`（仅当它仍然是这句原文时）。

研究层里对你自己的 Obsidian 枢纽笔记的引用（`*MOC.md` 文件、笔记类型
`project-moc`）是另一回事，没有改动。

## 已有工作区会发生什么

数据库在**任何**命令或 Web 服务器第一次打开这个工作区时自动迁移：模式版本 6 变为 7。
只读命令（如 `run list`、`validate`、`expnote web`）也一样。顺序如下：

1. 检测到旧结构后，在改动任何东西之前，先把数据库（通过 SQLite 备份 API）复制到
   `expnote.sqlite` **同一目录**下的 `expnote.pre-collection-<UTC yyyymmddTHHMMSSZ>.sqlite`。
   每次迁移只做一次，从不覆盖已有文件。
2. 表和列在一个事务里改名。这一步可以被打断后重跑：每个改名都会先对照实际结构检查。
3. 向工作区的 `events.jsonl` 追加一条审计事件 `schema.migrate`（`from: 6`、`to` 为当前
   schema 版本、`backup: <path>`）。之后的 schema（8 增加了文档链接，见 {doc}`doc-links`）
   在同一次打开里一并应用。

只读命令只会为迁移短暂地以写模式打开文件。如果文件不可写，命令会停下，并给出一条
指明解决办法的错误。

迁移本身不会写 vault，也不会写 Markdown。Markdown 只在你显式运行同步时才变化
（见下）。

## 要做什么

1. **重启 `expnote web`。** 升级前启动的服务器仍在提供旧路由和旧页面代码。停掉它再
   启动新的（`expnote web --restart`），然后刷新已打开的浏览器标签页。
2. **更新脚本和 agent 提示词**，按上表改命令、`--collection-id`、
   `--where collection_id=…`，以及任何从 `--json` 输出或 REST API 里读取 `moc_id`
   的代码。
3. **可选：转换 Markdown 表。** 下一次对仍含 `expnote:moc-table` 块的小节显式运行
   `expnote markdown table sync`（或 `sync all`）时，那两行标记会就地换成
   `expnote:collection-table`，不会追加第二个块。`expnote markdown sync` 会把自动索引里的
   `# Experiment MOC` 改成 `# Experiment Collections`，并把每个文档笔记里的
   `- moc:` 行改成 `- collection:`（只在受管块内）。读取时不会做任何转换。

## 不要在已迁移的工作区上使用旧版 expnote

早于本版本的 expnote 不认识模式 7。旧代码打开已迁移的工作区时，可能会在新表旁边又
建出旧的 `mocs` 表，并往那里写。当前版本会在下次打开时合并在这类残留表里找到的行，
但不要依赖它。如果必须退回：

1. 停掉 `expnote web` 和这个工作区上所有其他 expnote 进程；
2. 把 `expnote.sqlite`（连同 `-wal`、`-shm` 文件）挪到一边；
3. 把 `expnote.pre-collection-<stamp>.sqlite` 复制为 `expnote.sqlite`；
4. 启动旧版本。

迁移之后写入的内容会随这份副本一起丢失；vault 和 `events.jsonl` 会保留它们。

## 审计日志

`events.jsonl` 只追加，从不改写。升级前写入的行保留旧名字（`moc.add`、`moc.update`、
`moc.delete`，以及 `moc_id` 这样的载荷键）；升级后写入的行使用 `collection.add`、
`collection.update`、`collection.delete`、`schema.migrate` 和 `collection_id`。需要同时
读两段日志的程序必须两种都接受。`markdown.table.*` 事件名没有变，只有它们的载荷键
`moc_path` 现在是 `collection_path`。

## 另见

- 模型：{doc}`../concepts/run-registry`。
- 存储与审计文件：{doc}`../reference/storage-layout`。
- methodology 库自己的迁移与回滚：{doc}`upgrade-and-rollback`。
- run 工作区的备份：{doc}`backup-and-restore`。
